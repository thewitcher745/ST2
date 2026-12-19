import logging
from typing import Literal
from math import isfinite
from pandas import DataFrame, Timestamp
from numpy import where

from src.data_provider import KLinesData
from src.config import Config
from .block import Block
from .block_factory import BlockFactory
from ..structure.leg import Leg
from ..structure.msb import MSBIdentifier
from ..structure.pine_detector import BlockFormation, PineBlockDetector
from ..structure.zigzag import Zigzag
from ..position.position import Position

config = Config()
logger = logging.getLogger("[BlockManager]")


def is_block_atr_valid(block: Block) -> bool:
    """Apply the optional ATR height filter and require usable ATR for ATR exits."""
    coeff = config.block_atr_filter_coeff
    if not isfinite(coeff) or coeff < 0:
        raise ValueError("block_atr_filter_coeff must be finite and nonnegative.")
    if coeff == 0 and config.stoploss_setup_function != "atr":
        return True
    base_candle_atr = block.base_candle_atr
    if base_candle_atr is None or not isfinite(base_candle_atr) or base_candle_atr <= 0:
        return False
    return coeff == 0 or block.height > base_candle_atr * coeff


def is_block_height_percentage_valid(block: Block):
    """
    Checks if the height percentage of a block (of any type, OB/BB/MB) is within
    the range specified by min_block_height_percentage and max_block_height_percentage.
    """
    return (
        config.min_block_height_percentage
        <= block.height_percentage
        <= config.max_block_height_percentage
    )


def is_block_formation_valid_vs_price_action(
    block: Block, klines_data: KLinesData, start_index: int
):
    """
    Checks if the candle right at the block's base has pierced it at formation time.
    """
    return True
    start_index = block.start_index
    if block.direction == "bullish":
        return klines_data.low[start_index] > block.high
    else:
        return klines_data.high[start_index] < block.low


def is_block_preformation_valid(
    block: Block,
    klines_data: KLinesData,
    check_start_index: int,
    check_end_index: int,
) -> bool:
    """Return whether price avoids the configured invalidation level before formation."""
    return (
        _preformation_omission_reason(
            block, klines_data, check_start_index, check_end_index
        )
        is None
    )


def _preformation_omission_reason(
    block: Block,
    klines_data: KLinesData,
    check_start_index: int,
    check_end_index: int,
) -> str | None:
    method = config.block_preformation_check_method
    if not method or str(method).lower() in ("none", "false", "0", "no"):
        return None

    if method == "level_stoploss":
        # Build the normal position only to reuse its configured first-stop calculation.
        theoretical_position = Position(block, add_to_block=False)
        invalidation_level = theoretical_position.stoplosses[0]
    elif method == "level_block":
        # A long invalidates at the block bottom; a short invalidates at its top.
        invalidation_level = block.low if block.direction == "bullish" else block.high
    else:
        raise ValueError(
            "block_preformation_check_method must be none-like, "
            "'level_stoploss', or 'level_block'."
        )

    price_window = (
        klines_data.low[check_start_index : check_end_index + 1]
        if block.direction == "bullish"
        else klines_data.high[check_start_index : check_end_index + 1]
    )

    # A wick touching the invalidation level is enough to reject the block.
    invalidating_offsets = (
        where(price_window <= invalidation_level)[0]
        if block.direction == "bullish"
        else where(price_window >= invalidation_level)[0]
    )
    if len(invalidating_offsets):
        offset = invalidating_offsets[0]
        candle_index = check_start_index + offset
        wick = "low" if block.direction == "bullish" else "high"
        return (
            f"preformation check ({method}) failed: candle at "
            f"{klines_data.time[candle_index]} (index {candle_index}) had a "
            f"{wick} of {price_window[offset]:.8g}, touching or crossing "
            f"invalidation level {invalidation_level:.8g} "
            f"(checked indices {check_start_index} through {check_end_index})"
        )
    return None


class BlockManager:
    """The 'Orchestrator' that manages the block list."""

    def __init__(self):
        self.factory = BlockFactory()
        self._symbol: str | None = None
        self._logged_omissions: set[tuple[str | None, str, str]] = set()
        self._structure_engine: str | None = None
        self.all_blocks: dict[str, list[Block]] = {"bullish": [], "bearish": []}
        # Potential blocks are ALL blocks being posted regardless of the check conditions
        # They are used for cancellations
        self.all_potential_blocks: dict[str, list[Block]] = {
            "bullish": [],
            "bearish": [],
        }
        self.active_blocks: dict[str, list[Block]] = {"bullish": [], "bearish": []}
        # The timestamp of the first active block's forming MSB
        # This is used for the forward test and before this timestamp MSB's aren't added to all blocks.
        # It's just an optimization step to avoid repeating old, ended blocks.
        self._first_active_block_msb_index: dict[str, None | int] = {
            "bullish": None,
            "bearish": None,
        }

    def reset_blocks(self):
        self.all_blocks = {"bullish": [], "bearish": []}
        self.active_blocks = {"bullish": [], "bearish": []}

    def _log_omission(self, block: Block, reason: str, *args: object) -> None:
        timeframe = config.timeframe
        key = (self._symbol, timeframe, block.id)
        if key in self._logged_omissions or not logger.isEnabledFor(logging.INFO):
            return
        self._logged_omissions.add(key)
        logger.info(
            "[%s %s] Skipping block %s (formed at %s): " + reason,
            self._symbol or "unknown symbol",
            timeframe,
            block.id,
            block.start_time,
            *args,
        )

    @property
    def all_active_blocks_aslist(self) -> list[Block]:
        """Returns the active blocks as a list without direction separation."""
        return self.active_blocks["bullish"] + self.active_blocks["bearish"]

    @property
    def all_blocks_aslist(self) -> list[Block]:
        """Returns all blocks as a list without direction separation."""
        return self.all_blocks["bullish"] + self.all_blocks["bearish"]

    def calculate_structure(
        self,
        klines_data: KLinesData,
        zigzag: Zigzag,
        msb_identifier: MSBIdentifier,
        *,
        symbol: str | None = None,
    ) -> tuple[DataFrame, DataFrame]:
        self._symbol = symbol
        engine = config.structure_engine
        if engine not in ("bulk", "pine_replay"):
            raise ValueError("structure_engine must be 'bulk' or 'pine_replay'.")
        if self._structure_engine is not None and engine != self._structure_engine:
            self.all_potential_blocks = {"bullish": [], "bearish": []}
            self._first_active_block_msb_index = {"bullish": None, "bearish": None}
        self._structure_engine = engine

        if engine == "pine_replay":
            result = PineBlockDetector(config.lag, config.fib_factor).calculate(
                klines_data
            )
            self._update_detected_blocks(result.formations, klines_data)
            return result.zigzag_df, result.msbs_df

        zigzag_df = zigzag.calculate(klines_data)
        msbs_df = msb_identifier.find_all_matches(
            zigzag_df["pivot_type"].tolist(),
            zigzag_df["kline_index"].tolist(),
            zigzag_df["pivot_value"].tolist(),
            zigzag_df["pivot_formation_index"].tolist(),
        )
        self.update_blocks(msbs_df, zigzag_df, klines_data)
        return zigzag_df, msbs_df

    def _update_detected_blocks(
        self, formations: list[BlockFormation], klines_data: KLinesData
    ) -> None:
        self.reset_blocks()
        self.all_potential_blocks = {"bullish": [], "bearish": []}
        self._first_active_block_msb_index = {"bullish": None, "bearish": None}
        for formation in sorted(
            formations, key=lambda item: (item.formation_index, item.block_type == "OB")
        ):
            direction = formation.direction
            if config.direction == "long" and direction == "bearish":
                continue
            if config.direction == "short" and direction == "bullish":
                continue
            if (
                config.block_types is not None
                and formation.block_type not in config.block_types
            ):
                continue
            base_index = formation.base_candle_index
            block = Block(
                base_candle_index=base_index,
                base_candle_time=klines_data.time[base_index],
                msb_kline_index=formation.msb_kline_index,
                direction=direction,
                block_type=formation.block_type,
                low=float(klines_data.low[base_index]),
                high=float(klines_data.high[base_index]),
                start_index=formation.formation_index,
                start_time=klines_data.time[formation.formation_index],
                invalidation_price=formation.invalidation_price,
            )
            self._add_candidate_block(
                block,
                klines_data,
                formation.preformation_check_start_index,
                formation.formation_index,
            )
        self._update_block_lifetimes(klines_data)

    def _add_candidate_block(
        self,
        block: Block,
        klines_data: KLinesData,
        check_start_index: int,
        formation_index: int,
    ) -> None:
        """Prepare and filter candidates identically for both structure engines."""
        block.base_candle_atr = klines_data.calculate_base_candle_atr(
            block.base_candle_index
        )
        atr_valid = is_block_atr_valid(block)
        # Stop-based preformation needs a position; retain structural history when
        # its ATR is unavailable. Other preformation checks can still run normally.
        atr_preformation = (
            config.block_preformation_check_method == "level_stoploss"
            and config.stoploss_setup_function == "atr"
        )
        if block.base_candle_atr is None and atr_preformation:
            self.all_potential_blocks[block.direction].append(block)
            self._log_omission(
                block,
                "preformation check (level_stoploss) requires a usable base-candle "
                "ATR to calculate the initial stop; ATR unavailable at base index %s",
                block.base_candle_index,
            )
            return
        preformation_omission = _preformation_omission_reason(
            block, klines_data, check_start_index, formation_index
        )
        if preformation_omission is not None:
            self._log_omission(block, "%s", preformation_omission)
            return
        self.all_potential_blocks[block.direction].append(block)
        if not atr_valid:
            atr = block.base_candle_atr
            coeff = config.block_atr_filter_coeff
            if atr is None or not isfinite(atr) or atr <= 0:
                atr_requirement = (
                    "ATR stop setup" if config.stoploss_setup_function == "atr"
                    else "ATR height filter"
                )
                self._log_omission(
                    block,
                    "%s requires positive finite base-candle ATR; "
                    "ATR=%s at base index %s, coefficient=%.8g",
                    atr_requirement,
                    atr,
                    block.base_candle_index,
                    coeff,
                )
            else:
                self._log_omission(
                    block,
                    "height %.8g must be greater than %.8g "
                    "(base-candle ATR %.8g × coefficient %.8g)",
                    block.height,
                    atr * coeff,
                    atr,
                    coeff,
                )
        elif not is_block_height_percentage_valid(block):
            self._log_omission(
                block,
                "height %.8g%% is outside the allowed range [%.8g%%, %.8g%%]",
                block.height_percentage,
                config.min_block_height_percentage,
                config.max_block_height_percentage,
            )
        elif not is_block_formation_valid_vs_price_action(
            block, klines_data, block.start_index
        ):
            wick = "low" if block.direction == "bullish" else "high"
            wick_price = (
                klines_data.low[block.start_index]
                if block.direction == "bullish"
                else klines_data.high[block.start_index]
            )
            self._log_omission(
                block,
                "formation candle %s %.8g touches or pierces the block [%.8g, %.8g]",
                wick,
                wick_price,
                block.low,
                block.high,
            )
        else:
            self.all_blocks[block.direction].append(block)

    def update_blocks(
        self, msbs_df: DataFrame, zigzag_df: DataFrame, klines_data: KLinesData
    ) -> None:
        """
        This is the iteration logic. It processes the MSB signals and populates the block list.
        """
        self.reset_blocks()
        for _, row in msbs_df.iterrows():
            direction: Literal["bullish", "bearish"] = row["direction"]  # type: ignore[assignment]

            # If a direction is specified, ignore the MSB's in other directions
            if config.direction == "long" and direction == "bearish":
                continue
            if config.direction == "short" and direction == "bullish":
                continue

            # If the MSB being processed has a KLine index earlier than that of the first active block found in
            # older iterations of the forward test, completely skip adding it to the list. Only do this if
            # the first active block msb index is registered already.
            truncation_index = self._first_active_block_msb_index[direction]
            msb_kline_index = row["kline_index"]
            assert isinstance(msb_kline_index, int)
            if truncation_index is not None:
                if msb_kline_index < truncation_index:
                    continue

            # Slice the leg before the break
            # "before" is the leg that ends at the MSB, "after" is the leg that starts with the MSB
            start_before, end_before = row["leg_before"]
            start_after, end_after = row["leg_after"]

            leg_before_data = Leg(start_before, end_before, klines_data)
            leg_after_data = Leg(start_after, end_after, klines_data)

            # The block's start index/time is set to whenever the MSB forms.
            start_index = row["formation_index"]
            start_time = klines_data.time[start_index]
            assert isinstance(start_time, Timestamp)

            # Initially when the block forms, its invalidation price level should be the price value of the pivot
            # succeeding the pivot which the MSB is located. If a candle "CLOSES" above/below this price, the block is
            # deemed invalid.
            if direction == "bullish":
                invalidation_price = klines_data.low[
                    zigzag_df.iloc[row["pivot_index"] + 1].kline_index
                ]
            else:
                invalidation_price = klines_data.high[
                    zigzag_df.iloc[row["pivot_index"] + 1].kline_index
                ]
            assert isinstance(invalidation_price, float)

            formation_index = row["formation_index"]
            assert isinstance(formation_index, int)

            # Start at p3, two pivots after the MSB pivot, through MSB confirmation.
            preformation_check_start_index = zigzag_df.iloc[
                row["pivot_index"] + 2
            ].kline_index

            msb_kline_index = row["kline_index"]
            assert isinstance(msb_kline_index, int)

            ob = None
            if "OB" in config.block_types or config.block_types is None:
                ob = self.factory.find_order_block_in_leg(
                    msb_kline_index,
                    leg_after_data,
                    klines_data,
                    direction,
                    start_index,
                    start_time,
                    invalidation_price,
                )
            # The BB/MB property of the block depends on if the pivot after the MSB pivot is a lower low
            # or a higher low. A lower low results in a BB and a higher low results in an MB.
            msb_next_pivot_structure = zigzag_df.iloc[row["pivot_index"] + 1].structure
            bb = None
            mb = None
            if msb_next_pivot_structure == "LL" or msb_next_pivot_structure == "HH":
                if "BB" in config.block_types or config.block_types is None:
                    bb = self.factory.find_breaker_mitigation_block_in_leg(
                        msb_kline_index,
                        leg_before_data,
                        klines_data,
                        direction,
                        start_index,
                        start_time,
                        invalidation_price,
                        type="BB",
                    )
            else:
                if "MB" in config.block_types or config.block_types is None:
                    mb = self.factory.find_breaker_mitigation_block_in_leg(
                        msb_kline_index,
                        leg_before_data,
                        klines_data,
                        direction,
                        start_index,
                        start_time,
                        invalidation_price,
                        type="MB",
                    )

            # Since BB/MB's come before OB's, it's better to add them first for good measure.
            # Also check if the blocks are in the valid range, as defined by config variables
            # min_block_height_percentage and max_block_height_percentage
            for block in (bb, mb, ob):
                if block is not None:
                    self._add_candidate_block(
                        block,
                        klines_data,
                        preformation_check_start_index,
                        formation_index,
                    )

        self._update_block_lifetimes(klines_data)

    def _update_block_lifetimes(self, klines_data: KLinesData) -> None:
        self.update_block_end_times(klines_data)
        waiting_method = config.block_formation_waiting_method
        if waiting_method is not None and waiting_method.lower() not in ("", "none"):
            self.update_block_start_times(klines_data)

    def update_block_end_times(self, klines_data: KLinesData):
        """
        This method updates each block's end time.
        The logic is that whenever a the pivot after the MSB is broken by a candle closing above/below it,
        the block AND ANY BLOCK OF THE SAME DIRECTION BEFORE IT is considered "ended".
        """

        # Iterate through all blocks, using a while loop.
        # Since the list containing the blocks is modified, using a for loop is not good practice.
        for direction in ["bullish", "bearish"]:
            # block_counter = 0
            # while block_counter < len(self.all_blocks[direction]):
            #     current_invalidation_price = self.all_blocks[direction][block_counter]

            for block_counter, block in enumerate(self.all_potential_blocks[direction]):
                # ------------- Uses shadows for cancellations -------------
                # end_check_window = (
                #     klines_data.high
                #     if block.direction == "bearish"
                #     else klines_data.low
                # )
                # current_end_index = block.check_end_candle(end_check_window)

                # ------------- Uses fully closed candles for cancellations -------------
                end_check_window = klines_data.close
                # It's +1 since in an actual forward test scenario we would wait for th candle to fully close first
                current_end_index = block.check_end_candle(end_check_window)
                if current_end_index:
                    # If the end index found (with the +1 added) is larger than the klines_data length (which would pretty
                    # much only happen in forward test scenario) we just wait longer for the next candle to form.
                    current_end_index += 1
                    if current_end_index >= klines_data.length:
                        continue

                if current_end_index:
                    current_end_time = klines_data.time[current_end_index]
                    # Set the end index and end time for the current block.
                    block.end_index = current_end_index
                    assert isinstance(current_end_time, Timestamp)
                    block.end_time = current_end_time

                    # If we are checking the first block (of each direction), since there are no blocks before
                    # it, only set the block's own end time and index and continue to the next iteration to
                    # prevent unnecessary complications.
                    if block_counter == 0:
                        continue

                    # For the old blocks, if the old block doesn't have an end time, or has an end time
                    # after the current end time, set its end time to the current.
                    for old_block in self.all_blocks[direction]:
                        # Skip the block if it has a more recent start index. Basically only do this for
                        # older boxes
                        if not old_block.start_index <= block.start_index:
                            continue

                        if (
                            not old_block.end_index
                            or old_block.end_index > current_end_index
                        ):
                            old_block.end_index = current_end_index
                            old_block.end_time = current_end_time

                        # Remove the old block from the list of active blocks, if there, aka update the list of active blocks.
                        if old_block in self.active_blocks[direction]:
                            self.active_blocks[direction].remove(old_block)

                # If no end index is found, it means the block has not ended yet, meaning it is still active.
                # This is only useful for the forward test basically.
                else:
                    if block in self.all_blocks[direction]:
                        self.active_blocks[direction].append(block)

            # At the end, register the MSB index of the earliest active block. This is used for the forward test.
            if len(self.active_blocks[direction]) > 0:
                self._first_active_block_msb_index[direction] = self.active_blocks[
                    direction
                ][0].msb_kline_index

    def update_block_start_times(self, klines_data: KLinesData):
        """
        Updates the block's start times based on price level.
        For start times:
            For bullish boxes, the block waits for the price to reach above the block before starting.
            For bearish boxes, the inverse is true.
        The search starts from the MSB formation index and stops before the first candle
        whose wick hits the initial stoploss of a theoretical position for the block.
        If the stoploss is never hit, search through the available candles.
        If no suitable start candle is found, remove the block from the list of all blocks.
        """
        for direction in ["bullish", "bearish"]:
            for block in list(self.all_blocks[direction]):
                # price_reach waiting method uses the shadows of candles to determine if a block is valid to send.
                if config.block_formation_waiting_method == "price_reach":
                    if direction == "bullish":
                        entry_search_price_level = klines_data.high
                    else:
                        entry_search_price_level = klines_data.low
                # price_close waiting method uses the closes of candles to determine if a block is valid to send.
                elif config.block_formation_waiting_method == "price_close":
                    entry_search_price_level = klines_data.close

                theoretical_position = Position(block, add_to_block=False)
                stoploss = theoretical_position.stoplosses[0]
                if direction == "bullish":
                    stoploss_hit_offsets = where(
                        klines_data.low[block.start_index : block.end_index] <= stoploss
                    )[0]
                else:
                    stoploss_hit_offsets = where(
                        klines_data.high[block.start_index : block.end_index]
                        >= stoploss
                    )[0]

                search_end_index = (
                    block.start_index + stoploss_hit_offsets[0]
                    if len(stoploss_hit_offsets)
                    else klines_data.length
                )
                start_search_window = entry_search_price_level[
                    block.start_index : search_end_index
                ]

                # window_local_start_index is the index of the start of the block relative to the sliced
                # search window.
                if direction == "bullish":
                    window_local_start_indexes = where(
                        start_search_window > block.high
                    )[0]
                else:
                    window_local_start_indexes = where(start_search_window < block.low)[
                        0
                    ]

                if len(window_local_start_indexes) > 0:
                    window_local_start_index = window_local_start_indexes[0]
                    block_start_index = block.start_index + window_local_start_index

                    if config.block_formation_waiting_method == "price_reach":
                        block_start_index = block.start_index + window_local_start_index

                    elif config.block_formation_waiting_method == "price_close":
                        # The +1 is there because a "closed" candle in a forward test scenario
                        # basically means the second-to-last candle so we need to delay it as much
                        # in the historical data calculations. Otherwise a live candle can "close"
                        # above/below the activation threshold and go back down/up and it would become
                        # a shadow in the historical data. Basically we only count completely closed, dead
                        # candles as our criteria.

                        block_start_index = (
                            block.start_index + window_local_start_index + 1
                        )

                    if block_start_index >= search_end_index:
                        self._log_activation_omission(
                            block,
                            klines_data,
                            stoploss,
                            search_end_index,
                            "the candle after the qualifying close falls outside the search window",
                        )
                        self.all_blocks[direction].remove(block)
                        continue

                    block.start_index = block_start_index
                    block.start_time = klines_data.time[block_start_index]

                # If no good start candle is found, remove the block
                else:
                    self._log_activation_omission(
                        block,
                        klines_data,
                        stoploss,
                        search_end_index,
                        "no candle met the activation threshold in the search window",
                    )
                    self.all_blocks[direction].remove(block)

            retained_blocks = set(self.all_blocks[direction])
            self.active_blocks[direction] = [
                block
                for block in self.active_blocks[direction]
                if block in retained_blocks
            ]

    def _log_activation_omission(
        self,
        block: Block,
        klines_data: KLinesData,
        stoploss: float,
        search_end_index: int,
        reason: str,
    ) -> None:
        bullish = block.direction == "bullish"
        method = config.block_formation_waiting_method
        price = "close" if method == "price_close" else ("high" if bullish else "low")
        boundary = (
            f"stop touched at {klines_data.time[search_end_index]}"
            if search_end_index < klines_data.length
            else "end of available data"
        )
        self._log_omission(
            block,
            "activation check (%s) failed: %s; requires a %s strictly %s %.8g, "
            "searched indices [%s, %s) (%s; initial stop %.8g)",
            method,
            reason,
            price,
            "above" if bullish else "below",
            block.high if bullish else block.low,
            block.start_index,
            search_end_index,
            boundary,
            stoploss,
        )

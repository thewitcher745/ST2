"""
This module will contain small factories which return a list of stoplosses using a method given by a string.
The methods can be configured to return dynamic or trailing stoplosses after each target. The outputs are ndarrays,
the size of the target array, which is one stoploss for each target except the last, plus ont for the entry. The
output shows where the stoploss is after each target has been hit.
"""

from __future__ import annotations
from math import isfinite
from typing import TYPE_CHECKING
from numpy import float64, array
from numpy.typing import NDArray

from src.config import Config

if TYPE_CHECKING:
    from src.logic import Position

config = Config()


class StoplossProvider:
    @staticmethod
    def atr(position: Position) -> NDArray[float64]:
        """Set a fixed ATR stop, optionally correcting distances inside the block."""
        if config.atr_correction:
            correction_factor = config.atr_correction_factor
            if not isfinite(correction_factor) or correction_factor <= 0:
                raise ValueError(
                    "atr_correction_factor must be finite and greater than 0."
                )
        distance = position.base_block.base_candle_atr * config.stoploss_coeff
        if not isfinite(distance) or distance <= 0:
            raise ValueError("ATR stop distance must be finite and positive.")
        if config.atr_correction and distance < position.base_block.height:
            distance = position.base_block.height * correction_factor
            if not isfinite(distance):
                raise ValueError("Corrected ATR stop distance must be finite.")
        stop = (
            position.entry - distance
            if position.type == "long"
            else position.entry + distance
        )
        return array([stop] * config.target_count, dtype=float64)

    @staticmethod
    def _get_refined_base_height(position: Position) -> float:
        height_percentage = position.base_block.height_percentage

        if 0 <= height_percentage < config.refined_block_height_percentage:
            return (
                config.refined_block_height_percentage
                / 100
                * (position.base_block.high + position.base_block.low)
                / 2
            )

        return position.base_block.height

    @staticmethod
    def get_stoplosses(position: Position) -> NDArray[float64]:
        if config.target_count < 1:
            raise ValueError("target_count must be a positive integer.")
        method = config.stoploss_setup_function
        return getattr(StoplossProvider, method)(position)

    @staticmethod
    def default(position: Position) -> NDArray[float64]:
        """
        No trailing stoploss configuration. Fixed stoploss all the way.
        """
        base_height = position.base_block.height
        stoploss_coeff = config.stoploss_coeff
        # Length is number of targets - 1, plus one for the entry, so length of targets
        sl_array_length = config.target_count

        # sl_0 is the stoploss as calculated from the block height and stoploss_coeff, no
        # other modification applied.
        if position.type == "long":
            sl_0 = position.entry - stoploss_coeff * base_height
        else:
            sl_0 = position.entry + stoploss_coeff * base_height

        stoplosses = array([sl_0] * sl_array_length)

        return stoplosses

    @staticmethod
    def trailing_breakeven_t1(position: Position) -> NDArray[float64]:
        """
        Trailing stoploss, moved to entry on target 1
        """
        base_height = position.base_block.height
        stoploss_coeff = config.stoploss_coeff
        # Length is number of targets - 1, plus one for the entry, so length of targets
        sl_array_length = config.target_count

        # sl_0 is the stoploss as calculated from the block height and stoploss_coeff, no
        # other modification applied.
        if position.type == "long":
            sl_0 = position.entry - stoploss_coeff * base_height
        else:
            sl_0 = position.entry + stoploss_coeff * base_height

        stoplosses = array([sl_0] + [position.entry] * (sl_array_length - 1))

        return stoplosses

    @staticmethod
    def trailing_breakeven_t2(position: Position) -> NDArray[float64]:
        """
        Trailing stoploss, moved to entry on target 2
        """
        base_height = position.base_block.height
        stoploss_coeff = config.stoploss_coeff
        # Length is number of targets - 1, plus one for the entry, so length of targets
        sl_array_length = config.target_count

        # sl_0 is the stoploss as calculated from the block height and stoploss_coeff, no
        # other modification applied.
        if position.type == "long":
            sl_0 = position.entry - stoploss_coeff * base_height
        else:
            sl_0 = position.entry + stoploss_coeff * base_height

        initial_count = min(2, sl_array_length)
        stoplosses = array(
            [sl_0] * initial_count
            + [position.entry] * (sl_array_length - initial_count)
        )

        return stoplosses

    @staticmethod
    def small_blocks_refined_no_trailing(
        position: Position,
    ) -> NDArray[float64]:
        """
        Small blocks under the configured threshold don't use the base block
        height for the stoploss, and instead use a configured percentage of the
        average block price as the base height.
        """
        stoploss_coeff = config.stoploss_coeff

        sl_array_length = config.target_count
        base_height = StoplossProvider._get_refined_base_height(position)

        if position.type == "long":
            sl_0 = position.entry - stoploss_coeff * base_height
        else:
            sl_0 = position.entry + stoploss_coeff * base_height

        stoplosses = array([sl_0] * sl_array_length)

        return stoplosses

    @staticmethod
    def small_blocks_refined_trailing_breakeven_t1(
        position: Position,
    ) -> NDArray[float64]:
        """
        Small blocks under the configured threshold don't use the base block
        height for the stoploss, and instead use a configured percentage of the
        average block price as the base height. This function also utilizes
        trailing-breakeven stoploss setup, moving the stoploss to the entry
        after the first target is hit.
        """
        stoploss_coeff = config.stoploss_coeff

        sl_array_length = config.target_count
        base_height = StoplossProvider._get_refined_base_height(position)

        if position.type == "long":
            sl_0 = position.entry - stoploss_coeff * base_height
        else:
            sl_0 = position.entry + stoploss_coeff * base_height

        stoplosses = array([sl_0] + [position.entry] * (sl_array_length - 1))

        return stoplosses

    @staticmethod
    def small_blocks_refined_trailing_breakeven_t2(
        position: Position,
    ) -> NDArray[float64]:
        """
        Small blocks under the configured threshold don't use the base block
        height for the stoploss, and instead use a configured percentage of the
        average block price as the base height. This function also utilizes
        trailing-breakeven stoploss setup, moving the stoploss to the entry
        after the second target is hit.
        """
        stoploss_coeff = config.stoploss_coeff

        sl_array_length = config.target_count
        base_height = StoplossProvider._get_refined_base_height(position)

        if position.type == "long":
            sl_0 = position.entry - stoploss_coeff * base_height
        else:
            sl_0 = position.entry + stoploss_coeff * base_height

        initial_count = min(2, sl_array_length)
        stoplosses = array(
            [sl_0] * initial_count
            + [position.entry] * (sl_array_length - initial_count)
        )

        return stoplosses

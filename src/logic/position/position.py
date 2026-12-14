from __future__ import annotations
from typing import Literal, Optional
from numpy import float64, array, int64
from numpy.typing import NDArray
from pandas import Timestamp

from .stoploss_provider import StoplossProvider
from .target_provider import TargetProvider
from .utils import get_leverage, get_margin_usdt
from ..blocks.block import Block
from src.utils import isoformat_none_or_timestamp


class Position:
    def __init__(self, base_block: Block, bounce_id: int = 0, add_to_block=True):
        """
        Forms a position object and adds it to the list of positions of a block, if
        add_to_block=False.
        """
        self.base_block = base_block
        self.start_time = base_block.start_time
        self.type: Literal["short", "long"] = "long"

        if base_block.direction == "bullish":
            self.entry = base_block.high
        else:
            self.type = "short"
            self.entry = base_block.low

        self.stoplosses: NDArray[float64] = array([])
        self.targets: NDArray[float64] = array([])
        self.target_quantity_weights: NDArray[float64] = array([])

        self.entry_time: Optional[Timestamp] = None
        self.entry_index: Optional[int] = None
        self.target_times: list[Timestamp] = []
        self.target_indices: NDArray[int64] = array([])
        self.stop_time: Optional[Timestamp] = None
        self.stop_index: Optional[int] = None
        self.stop_price: Optional[float] = None
        self.exit_time: Optional[Timestamp] = None
        self.exit_type: Optional[str] = None

        self.entered: bool = False
        self.exited: bool = False
        self.net_profit: float = 0
        self.percent_profit: float = 0
        self.highest_target: int = 0
        self.full_target: bool = False
        # Indicates which bounce of the base block this position belongs to.
        self.bounce_id = bounce_id

        # This ID is only used to compare positions
        self.id = self.base_block.id + f"_{self.bounce_id}"

        # Add the position to its base block's positions list if add_to_block=True
        if add_to_block:
            self.base_block.positions.append(self)

        self.setup_stoplosses()
        self.setup_targets()

        self.leverage = get_leverage(self)
        self.margin_usdt = get_margin_usdt(self)

    def __eq__(self, other):
        if not isinstance(other, Position):
            return False
        return self.id == other.id

    def __hash__(self):
        return hash(self.id)

    def setup_targets(self):
        """
        This method uses an external module to set up the targets.
        """
        target_plan = TargetProvider.get_target_plan(self)
        self.targets = target_plan.prices
        self.target_quantity_weights = target_plan.quantity_weights

    def setup_stoplosses(self):
        """Set one stop per target before calculating target prices."""
        self.stoplosses = StoplossProvider.get_stoplosses(self)

    def to_dict(self) -> dict:
        return {
            "base_block_id": self.base_block.id,
            "type": self.type,
            "entered": self.entered,
            "exited": self.exited,
            "exit_type": self.exit_type,
            "base_block_height_percentage": self.base_block.height_percentage,
            "highest_target": self.highest_target,
            "net_profit": self.net_profit,
            "percent_profit": self.percent_profit,
            "full_target": self.full_target,
            "entry": self.entry,
            "leverage": self.leverage,
            "margin_usdt": self.margin_usdt,
            "targets": self.targets,
            "target_quantity_weights": self.target_quantity_weights,
            "stoplosses": self.stoplosses,
            "entry_time": isoformat_none_or_timestamp(self.entry_time),
            "exit_time": isoformat_none_or_timestamp(self.exit_time),
            "target_times": [
                isoformat_none_or_timestamp(target_time)
                for target_time in self.target_times
            ],
            "stop_time": isoformat_none_or_timestamp(self.stop_time),
            "stop_price": self.stop_price,
        }

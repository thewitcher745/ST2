"""
Random, small utilities and constants.
"""

from __future__ import annotations

from math import ceil, isfinite
from typing import TYPE_CHECKING

from src.config import Config

if TYPE_CHECKING:
    from .position import Position


def get_leverage(position: Position) -> float:
    """Select leverage from the initial stop distance, or use the fixed setting."""
    config = Config()
    if (
        not config.dynamic_atr_leverage
        or position.entry <= 0
        or len(position.stoplosses) == 0
    ):
        return config.leverage

    stop_percent = round(
        abs(position.entry - position.stoplosses[0]) / position.entry * 100, 10
    )
    if not isfinite(stop_percent) or stop_percent <= 0:
        return config.leverage

    return min(100.0, 5.0 * ceil((30.0 / stop_percent) / 5.0))


# This dict defines which direction each level is. The correct direction of the level
# is then determined by subtracting them. If the sign of deducing the first event from the
# second is negative, that means the order should be reversed.
change_directions_dict = {
    "long": {"target": 1, "entry": 0, "stop": -1},
    "short": {"target": -1, "entry": 0, "stop": 1},
}

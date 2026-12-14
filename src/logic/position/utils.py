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
        not config.dynamic_leverage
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


def get_margin_usdt(position: Position) -> float:
    """Return the position margin, based on the initial stop when sizing dynamically."""
    config = Config()
    base_capital = config.base_capital_usdt
    if base_capital is None or not isfinite(base_capital) or base_capital <= 0:
        raise ValueError("base_capital_usdt must be finite and positive.")
    if not config.dynamic_capital:
        return base_capital
    if config.dynamic_leverage:
        raise ValueError("dynamic_capital requires dynamic_leverage=false.")

    risk_percent = config.stop_loss_percent_of_base_capital
    for name, value in (
        ("stop_loss_percent_of_base_capital", risk_percent),
        ("leverage", position.leverage),
    ):
        if value is None or not isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and positive.")

    entry = float(position.entry)
    stop = float(position.stoplosses[0]) if len(position.stoplosses) else 0.0
    if not isfinite(entry) or not isfinite(stop) or min(entry, stop) <= 0:
        raise ValueError("dynamic_capital requires a finite, positive entry and stop.")
    stop_distance = entry - stop if position.type == "long" else stop - entry
    if stop_distance <= 0:
        raise ValueError(
            "dynamic_capital requires an initial stop on the loss side of entry."
        )

    leveraged_stop_fraction = (stop_distance / entry) * position.leverage
    if not isfinite(leveraged_stop_fraction) or leveraged_stop_fraction <= 0:
        raise ValueError("Leveraged stop distance must be finite and positive.")
    margin = base_capital * (risk_percent / 100) / leveraged_stop_fraction
    if not isfinite(margin) or margin <= 0:
        raise ValueError("Position margin must be finite and positive.")
    return margin


# This dict defines which direction each level is. The correct direction of the level
# is then determined by subtracting them. If the sign of deducing the first event from the
# second is negative, that means the order should be reversed.
change_directions_dict = {
    "long": {"target": 1, "entry": 0, "stop": -1},
    "short": {"target": -1, "entry": 0, "stop": 1},
}

"""Build evenly spaced targets from the position's initial stop."""

from __future__ import annotations
from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING
from numpy import float64, array, ones
from numpy.typing import NDArray

from src.config import Config

if TYPE_CHECKING:
    from src.logic import Position

config = Config()


@dataclass(frozen=True)
class TargetPlan:
    prices: NDArray[float64]
    quantity_weights: NDArray[float64]


class TargetProvider:
    @staticmethod
    def get_target_plan(position: Position) -> TargetPlan:
        count = config.target_count
        risk = abs(position.entry - position.stoplosses[0])
        spacing = risk * config.rr
        if not isfinite(spacing) or spacing <= 0:
            raise ValueError("Target spacing must be finite and positive.")

        step = spacing if position.type == "long" else -spacing
        prices = array(
            [position.entry + index * step for index in range(1, count + 1)],
            dtype=float64,
        )
        return TargetPlan(prices, ones(count, dtype=float64))

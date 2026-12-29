"""Pure math helpers shared across collector layers without upward dependencies."""

from __future__ import annotations

import math


def percentile_linear(sorted_values: list[float], p: float) -> float:
    """Compute percentile with linear interpolation on a sorted list."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = (len(sorted_values) - 1) * p
    low, high = math.floor(pos), math.ceil(pos)
    if low == high:
        return sorted_values[low]
    return sorted_values[low] * (high - pos) + sorted_values[high] * (pos - low)


__all__ = ["percentile_linear"]

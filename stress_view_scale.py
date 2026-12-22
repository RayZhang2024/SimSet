"""Colour-scale ranges and numeric labels for the 3D stress viewer."""
from __future__ import annotations

import math
import numpy as np


def scale_range(values, manual_bounds=None, zero_centered=False):
    values = np.asarray(values, dtype=float)
    finite = values[np.isfinite(values)]
    if manual_bounds is None:
        if not finite.size:
            raise ValueError("No finite values for the colour scale.")
        low, high = float(finite.min()), float(finite.max())
    else:
        low, high = map(float, manual_bounds)
        if not (math.isfinite(low) and math.isfinite(high) and low < high):
            raise ValueError("Colour limits must be finite, with minimum less than maximum.")
    if zero_centered:
        extent = max(abs(low), abs(high))
        low, high = -extent, extent
    if low == high:
        pad = abs(low) * 0.001 if low else 1.0
        low, high = low - pad, high + pad
    return low, high


def scale_format(low, high, ticks=5):
    """Return a VTK printf format with enough precision to distinguish ticks."""
    step = (high - low) / max(1, ticks - 1)
    magnitude = max(abs(low), abs(high))
    if not math.isfinite(step) or step <= 0 or not math.isfinite(magnitude):
        raise ValueError("Colour scale must have a finite positive span.")
    decimals = max(0, math.ceil(-math.log10(step)) + 1)
    if magnitude >= 1e5 or (0 < magnitude < 1e-3) or decimals > 10:
        precision = max(1, math.ceil(math.log10(magnitude) - math.log10(step)) + 1)
        return "%." + str(min(16, precision)) + "e"
    return "%." + str(min(15, decimals)) + "f"


def metric_label(label, column):
    """The Stress table stores lattice lengths in Å, strain in µε and stress in MPa."""
    unit = "Å" if 2 <= column <= 13 else "µε" if 14 <= column <= 19 else "MPa" if 20 <= column <= 25 else ""
    return f"{label} ({unit})" if unit else label

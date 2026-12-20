"""Symmetric angular sampling for diffraction path averages."""
from functools import lru_cache
import math
import numpy as np

# Fine reproduces the original calculation; Balanced is the application default.
DEFAULT_PATH_SAMPLING_STEP = 2.0
PATH_SAMPLING_PRESETS = (("Fine (1 degree)", 1.0), ("Balanced (about 2 degrees)", 2.0),
                         ("Fast (about 3 degrees)", 3.0))

@lru_cache(maxsize=16)
def diffraction_sampling_axes(step_degrees=DEFAULT_PATH_SAMPLING_STEP, horizontal_half=14.0, vertical_half=21.0):
    if not math.isfinite(step_degrees) or step_degrees <= 0:
        raise ValueError("Path sampling interval must be positive and finite.")
    axes = []
    for half in (horizontal_half, vertical_half):
        if not math.isfinite(half) or half <= 0:
            raise ValueError("Detector half angle must be positive and finite.")
        # Odd grid sizes include both detector limits and the centre ray.
        count = 2 * int(math.ceil(half / step_degrees)) + 1
        axis = np.linspace(-half, half, count)
        axis.setflags(write=False)
        axes.append(axis)
    return tuple(axes)


def sampling_ray_count(step_degrees):
    horizontal, vertical = diffraction_sampling_axes(step_degrees)
    return 2 * len(horizontal) * len(vertical)

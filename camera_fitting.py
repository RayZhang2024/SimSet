"""Fit a camera to sample bounds in the requested viewing direction."""
import itertools
import math
import numpy as np


def fit_sample_camera(bounds, direction, view_up, aspect, view_angle=30.0, padding=1.15):
    """Return position, focal point and parallel scale, with a viewport margin.

    Direction points from the sample towards the camera. Bounds are in world
    coordinates; fitting the eight bounding-box corners also covers the mesh.
    """
    bounds = np.asarray(bounds, dtype=float).reshape(3, 2)
    if not np.all(np.isfinite(bounds)) or np.any(bounds[:, 1] < bounds[:, 0]):
        raise ValueError("Camera fitting needs finite, ordered sample bounds.")
    aspect = float(aspect)
    if not math.isfinite(aspect) or aspect <= 0:
        aspect = 1.0
    back = np.asarray(direction, dtype=float)
    back /= np.linalg.norm(back)
    right = np.cross(np.asarray(view_up, dtype=float), back)
    right /= np.linalg.norm(right)
    up = np.cross(back, right)
    focus = bounds.mean(axis=1)
    corners = np.array(list(itertools.product(*bounds))) - focus
    x, y, z = corners @ right, corners @ up, corners @ back
    # Keep flat or tiny models usable, including when viewed edge-on.
    minimum = max(float(np.linalg.norm(bounds[:, 1] - bounds[:, 0])) * 0.005, 1e-6)
    half_height = np.maximum(np.abs(y), np.abs(x) / aspect) * padding
    scale = max(float(half_height.max()), minimum)
    tangent = math.tan(math.radians(float(view_angle)) / 2.0)
    distance = max(float(np.max(z + np.maximum(half_height, minimum) / tangent)),
                   float(z.max()) + minimum)
    return focus + back * distance, focus, scale

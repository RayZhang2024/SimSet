"""Small numerical helpers for inspecting rendered stress sections."""
import numpy as np


def triangle_value(points, values, position):
    """Evaluate a linear triangular surface at a picked world position."""
    points = np.asarray(points, dtype=float)
    values = np.asarray(values, dtype=float)
    if points.shape != (3, 3) or values.shape != (3,):
        raise ValueError("Expected a triangle with three scalar values.")
    basis = (points[1:] - points[0]).T
    weights, _, rank, _ = np.linalg.lstsq(basis, np.asarray(position) - points[0], rcond=None)
    if rank < 2:
        raise ValueError("Cannot inspect a degenerate triangle.")
    return float(values[0] + weights @ (values[1:] - values[0]))


def nearest_screen_point(projected, x, y, radius):
    """Return the index of a visible projected point, favouring frontmost ties."""
    projected = np.asarray(projected, dtype=float).reshape(-1, 3)
    if not len(projected):
        return None
    distance = (projected[:, 0] - x)**2 + (projected[:, 1] - y)**2
    valid = np.flatnonzero(np.isfinite(projected).all(axis=1) &
                          (projected[:, 2] >= 0) & (projected[:, 2] <= 1) & (distance <= radius**2))
    if not len(valid):
        return None
    best_distance = distance[valid].min()
    tied = valid[np.isclose(distance[valid], best_distance, rtol=0, atol=1e-6)]
    return int(tied[np.argmin(projected[tied, 2])])

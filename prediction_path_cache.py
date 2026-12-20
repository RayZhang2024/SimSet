"""Small scalar-only path cache for one prediction geometry configuration."""
import numpy as np


def array_key(value):
    value = np.asarray(value, dtype=np.float64)
    if np.any(value == 0):
        value = value.copy()
        value[value == 0] = 0.0  # +0 and -0 describe the same physical pose.
    return value.shape, value.tobytes()


def path_geometry_key(mesh, rotation, translation, pivot, slit_origin, banks, angles):
    """Include every input used by the diffraction path calculation.

    Material, uncertainty, gauge volume, display settings and optimisation
    objective do not change the ray paths and deliberately are not included.
    """
    geometry = tuple(tuple(array_key(bank[key]) for key in ('center','normal','right','up'))
                     + (float(bank['width']),float(bank['height'])) for bank in banks)
    return (id(mesh),mesh.GetMTime(),array_key(rotation),array_key(translation),
            array_key(pivot),array_key(slit_origin),geometry,tuple(array_key(a) for a in angles))


class PredictionPathCache:
    """Retain both bank averages per pose without storing large ray maps."""
    def __init__(self, context):
        self.context = context
        self.paths = {}

    @staticmethod
    def pose_key(stage_readout, omega):
        return array_key(stage_readout), float(omega) % 360.0

    def get(self, stage_readout, omega):
        return self.paths.get(self.pose_key(stage_readout, omega))

    def put(self, stage_readout, omega, paths):
        self.paths[self.pose_key(stage_readout, omega)] = tuple(float(p) for p in paths)

"""Select complete prediction poses while avoiding small exposure-driven switches."""
from dataclasses import dataclass
import math
from typing import Optional


def normalise_omega(angle: float) -> float:
    angle = float(angle)
    if not math.isfinite(angle):
        raise ValueError("Omega must be finite.")
    wrapped = (angle + 180.0) % 360.0 - 180.0
    if wrapped == -180.0 and angle > 0:
        return 180.0
    return 0.0 if wrapped == 0.0 else wrapped


def omega_pair(current: float) -> tuple[float, float]:
    current = normalise_omega(current)
    return current, normalise_omega(current + 180.0)


def same_omega(first: float, second: float) -> bool:
    return abs((first - second + 180.0) % 360.0 - 180.0) < 1e-8


@dataclass(frozen=True)
class PredictionPose:
    omega: float
    paths: tuple[float, float]
    exposures: tuple[Optional[float], Optional[float]]
    errors: tuple[str, str] = ("", "")

    def required_exposure(self, banks=(1, 2)) -> float:
        if not banks or any(bank not in (1, 2) for bank in banks):
            raise ValueError("Select calibrated banks before path optimisation.")
        values = [self.exposures[bank - 1] for bank in banks]
        if any(value is None or not math.isfinite(value) or value <= 0 for value in values):
            return math.inf
        return max(values)


def choose_prediction_pose(current: PredictionPose, alternative: PredictionPose,
                           previous_omega: float, banks=(1, 2), tolerance=1.0) -> PredictionPose:
    """Use raw UAmp; within tolerance retain the previous physical orientation."""
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("Exposure tolerance must be finite and non-negative.")
    scores = [pose.required_exposure(banks) for pose in (current, alternative)]
    if all(math.isinf(score) for score in scores):
        reasons = "; ".join(dict.fromkeys(error for pose in (current, alternative) for error in pose.errors if error))
        raise ValueError("Path optimisation has no valid exposure at either Omega. " + reasons)
    if math.isinf(scores[0]):
        return alternative
    if math.isinf(scores[1]):
        return current
    if abs(scores[0] - scores[1]) <= tolerance + 1e-9:
        return alternative if same_omega(previous_omega, alternative.omega) else current
    return current if scores[0] < scores[1] else alternative


OPTIMISATION_TARGETS = (("Both paths", "both"), ("Path 1 only", "path1"), ("Path 2 only", "path2"))


def optimisation_banks(target, available_banks=(1, 2)):
    """Resolve the decision objective without changing the other bank's results."""
    if target == "both":
        if not available_banks:
            raise ValueError("Assign and fit the material's calibration banks before path optimisation.")
        return tuple(available_banks)
    if target not in ("path1", "path2"):
        raise ValueError("Choose Both paths, Path 1 only, or Path 2 only.")
    bank = 1 if target == "path1" else 2
    if bank not in available_banks:
        raise ValueError(f"Path {bank} optimisation requires a Bank {bank} material calibration.")
    return (bank,)

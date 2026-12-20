from __future__ import annotations

import math
import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Optional, Sequence

import numpy as np


@dataclass(frozen=True)
class AcquisitionObservation:
    label: str
    path_length_mm: float
    gauge_volume_mm3: float
    exposure_uamp: float
    uncertainty: float
    bank: Optional[int] = None
    slit_distance_mm: Optional[float] = None
    chopper_frequency_hz: Optional[float] = None
    jaw_1_size_mm: Optional[str] = None
    jaw_2_size_mm: Optional[str] = None

    def __post_init__(self) -> None:
        if self.bank not in (None, 1, 2):
            raise ValueError("Calibration bank must be Bank 1 or Bank 2.")
        # Historical storage key retained for existing projects; position is signed.
        for field, label in (("slit_distance_mm", "Slit position"), ("chopper_frequency_hz", "Chopper frequency")):
            value = getattr(self, field)
            if value is not None and str(value).strip() == "":
                object.__setattr__(self, field, None)
                continue
            if value is not None:
                number = float(value)
                if not math.isfinite(number):
                    raise ValueError(f"{label} must be finite when recorded.")
                if field == "chopper_frequency_hz" and number < 0:
                    raise ValueError(f"{label} must be non-negative when recorded.")
                object.__setattr__(self, field, number)
        for field in ("jaw_1_size_mm", "jaw_2_size_mm"):
            value = getattr(self, field)
            if value is not None:
                object.__setattr__(self, field, str(value).strip() or None)

        for name, value in (
            ("path length", self.path_length_mm),
            ("gauge volume", self.gauge_volume_mm3),
            ("exposure", self.exposure_uamp),
            ("uncertainty", self.uncertainty),
        ):
            if not math.isfinite(float(value)):
                raise ValueError(f"Calibration {name} must be finite.")
        if self.path_length_mm < 0.0:
            raise ValueError("Calibration path length cannot be negative.")
        if self.gauge_volume_mm3 <= 0.0:
            raise ValueError("Calibration gauge volume must be positive.")
        if self.exposure_uamp <= 0.0:
            raise ValueError("Calibration exposure must be positive.")
        if self.uncertainty <= 0.0:
            raise ValueError("Calibration uncertainty must be positive.")

    def normalized_log_exposure(self) -> float:
        return float(
            math.log(
                float(self.exposure_uamp)
                * float(self.gauge_volume_mm3)
                * float(self.uncertainty) ** 2
            )
        )

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "bank": self.bank,
            "slit_distance_mm": self.slit_distance_mm,
            "chopper_frequency_hz": self.chopper_frequency_hz,
            "jaw_1_size_mm": self.jaw_1_size_mm,
            "jaw_2_size_mm": self.jaw_2_size_mm,
            "path_length_mm": float(self.path_length_mm),
            "gauge_volume_mm3": float(self.gauge_volume_mm3),
            "exposure_uamp": float(self.exposure_uamp),
            "uncertainty": float(self.uncertainty),
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "AcquisitionObservation":
        return cls(
            label=str(payload.get("label", "")),
            bank=payload.get("bank"),
            slit_distance_mm=payload.get("slit_distance_mm"),
            chopper_frequency_hz=payload.get("chopper_frequency_hz"),
            jaw_1_size_mm=payload.get("jaw_1_size_mm"),
            jaw_2_size_mm=payload.get("jaw_2_size_mm"),
            path_length_mm=float(payload["path_length_mm"]),
            gauge_volume_mm3=float(payload["gauge_volume_mm3"]),
            exposure_uamp=float(payload["exposure_uamp"]),
            uncertainty=float(payload["uncertainty"]),
        )


@dataclass(frozen=True)
class MaterialAcquisitionProfile:
    name: str
    uncertainty_metric: str
    bank_scope: str
    exposure_unit: str
    observations: tuple[AcquisitionObservation, ...]
    mode: str
    mu_per_mm: Optional[float]
    log_scale: Optional[float]
    rms_log_residual: Optional[float]
    bank_profiles: tuple["MaterialAcquisitionProfile", ...] = ()
    requires_bank_assignment: bool = False
    material_info: dict[str, str] = field(default_factory=dict)
    calibration_settings: dict = field(default_factory=dict)

    @property
    def available_banks(self) -> tuple[int, ...]:
        if self.requires_bank_assignment:
            return ()
        if self.bank_profiles:
            return tuple(sorted(int(profile.bank_scope[-1]) for profile in self.bank_profiles))
        return (int(self.bank_scope[-1]),) if self.bank_scope in ("Bank 1", "Bank 2") else ()

    def for_bank(self, bank: Optional[int] = None) -> "MaterialAcquisitionProfile":
        if self.requires_bank_assignment:
            raise ValueError(f"{self.name}: assign legacy calibration measurements to banks in Manage Materials and refit before use.")
        if bank is None:
            if len(self.available_banks) != 1:
                raise ValueError("Select Bank 1 or Bank 2 for this material.")
            bank = self.available_banks[0]
        if bank not in (1, 2):
            raise ValueError("Select Bank 1 or Bank 2.")
        if self.bank_profiles:
            for profile in self.bank_profiles:
                if profile.bank_scope == f"Bank {bank}":
                    return profile
        elif self.bank_scope == f"Bank {bank}":
            return self
        raise ValueError(f"{self.name} has no Bank {bank} calibration.")

    @property
    def path_range_mm(self) -> tuple[float, float]:
        paths = [float(observation.path_length_mm) for observation in self.observations]
        return min(paths), max(paths)

    def required_uamp(
        self,
        path_length_mm: float,
        gauge_volume_mm3: float,
        target_uncertainty: float,
        *, bank: Optional[int] = None,
    ) -> float:
        calibration = self.for_bank(bank)
        if calibration is not self:
            return calibration.required_uamp(path_length_mm, gauge_volume_mm3, target_uncertainty)
        path_length_mm = float(path_length_mm)
        gauge_volume_mm3 = float(gauge_volume_mm3)
        target_uncertainty = float(target_uncertainty)
        if not math.isfinite(path_length_mm) or path_length_mm < 0.0:
            raise ValueError("Prediction path length must be finite and non-negative.")
        if not math.isfinite(gauge_volume_mm3) or gauge_volume_mm3 <= 0.0:
            raise ValueError("Prediction gauge volume must be positive.")
        if not math.isfinite(target_uncertainty) or target_uncertainty <= 0.0:
            raise ValueError("Target uncertainty must be positive.")

        if self.mu_per_mm is None or self.log_scale is None:
            reference_path = float(self.observations[0].path_length_mm)
            if not math.isclose(path_length_mm, reference_path, rel_tol=0.0, abs_tol=1e-6):
                raise ValueError(
                    f"{self.name} has a single-path calibration at {reference_path:g} mm. "
                    "Add a distinct path length or supply effective mu before predicting other paths."
                )
            normalized_logs = [observation.normalized_log_exposure() for observation in self.observations]
            log_value = float(np.mean(normalized_logs))
        else:
            log_value = float(self.log_scale) + float(self.mu_per_mm) * path_length_mm
        return float(math.exp(log_value) / (gauge_volume_mm3 * target_uncertainty**2))

    def normalized_log_exposure_for_path(self, path_length_mm: float, *, bank: Optional[int] = None) -> float:
        calibration = self.for_bank(bank)
        if calibration is not self:
            return calibration.normalized_log_exposure_for_path(path_length_mm)
        path_length_mm = float(path_length_mm)
        if not math.isfinite(path_length_mm) or path_length_mm < 0.0:
            raise ValueError("Path length must be finite and non-negative.")
        if self.mu_per_mm is None or self.log_scale is None:
            reference_path = float(self.observations[0].path_length_mm)
            if not math.isclose(path_length_mm, reference_path, rel_tol=0.0, abs_tol=1e-6):
                raise ValueError(
                    f"{self.name} has a single-path calibration at {reference_path:g} mm. "
                    "Add a distinct path length or supply effective mu before estimating other paths."
                )
            return float(np.mean([observation.normalized_log_exposure() for observation in self.observations]))
        return float(self.log_scale) + float(self.mu_per_mm) * path_length_mm

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "schema_version": 2,
            "material_info": dict(self.material_info),
            "calibration_settings": dict(self.calibration_settings),
            "bank_profiles": [profile.to_dict() for profile in self.bank_profiles],
            "requires_bank_assignment": self.requires_bank_assignment,
            "uncertainty_metric": self.uncertainty_metric,
            "bank_scope": self.bank_scope,
            "exposure_unit": self.exposure_unit,
            "observations": [observation.to_dict() for observation in self.observations],
            "mode": self.mode,
            "mu_per_mm": self.mu_per_mm,
            "log_scale": self.log_scale,
            "rms_log_residual": self.rms_log_residual,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "MaterialAcquisitionProfile":
        material_info = payload.get("material_info", {})
        if not isinstance(material_info, dict) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in material_info.items()
        ):
            raise ValueError("Material information must contain text fields.")
        settings = payload.get("calibration_settings", {})
        keys = ("slit_distance_mm", "chopper_frequency_hz", "jaw_1_size_mm", "jaw_2_size_mm")
        if not isinstance(settings, dict) or any(key not in keys for key in settings):
            raise ValueError("Unsupported shared calibration settings.")
        normalized = AcquisitionObservation("settings", 0, 1, 1, 1, **settings)
        settings = {key: getattr(normalized, key) for key in keys if getattr(normalized, key) is not None}
        observations = tuple(
            AcquisitionObservation.from_dict(item) for item in payload.get("observations", [])
        )
        if not observations:
            raise ValueError("A material acquisition profile must contain observations.")
        scope = str(payload.get("bank_scope", "Both banks independently")).strip()
        legacy = payload.get("schema_version", 1) < 2
        if legacy and scope in ("Bank 1", "Bank 2"):
            observations = tuple(replace(item, bank=int(scope[-1])) for item in observations)
        needs_assignment = bool(payload.get("requires_bank_assignment", False)) or (legacy and scope not in ("Bank 1", "Bank 2"))
        children = tuple(cls.from_dict(item) for item in payload.get("bank_profiles", []))
        if not legacy and scope == "Both banks independently" and not children:
            needs_assignment = True
        return cls(
            material_info=dict(material_info),
            calibration_settings=settings,
            bank_profiles=children,
            requires_bank_assignment=needs_assignment,
            name=str(payload["name"]).strip(),
            uncertainty_metric=str(payload.get("uncertainty_metric", "Microstrain uncertainty")).strip(),
            bank_scope=str(payload.get("bank_scope", "Both banks independently")).strip(),
            exposure_unit=str(payload.get("exposure_unit", "uAmp")).strip(),
            observations=observations,
            mode=str(payload.get("mode", "single_path")),
            mu_per_mm=(
                None if payload.get("mu_per_mm") is None else float(payload["mu_per_mm"])
            ),
            log_scale=(
                None if payload.get("log_scale") is None else float(payload["log_scale"])
            ),
            rms_log_residual=(
                None
                if payload.get("rms_log_residual") is None
                else float(payload["rms_log_residual"])
            ),
        )


def fit_material_acquisition_profile(
    name: str,
    observations: Sequence[AcquisitionObservation],
    *,
    uncertainty_metric: str = "Microstrain uncertainty",
    bank_scope: str = "Bank 1",
    exposure_unit: str = "uAmp",
    supplied_mu_per_mm: Optional[float] = None,
    supplied_mu_by_bank: Optional[dict[int, Optional[float]]] = None,
) -> MaterialAcquisitionProfile:
    material_name = str(name).strip()
    if not material_name:
        raise ValueError("Material name is required.")
    values = tuple(observations)
    if not values:
        raise ValueError("Add at least one calibration measurement.")
    if bank_scope not in ("Both banks independently", "Bank 1", "Bank 2"):
        raise ValueError("Choose Bank 1, Bank 2, or Both banks independently. Combined fit is no longer supported.")
    if bank_scope == "Both banks independently":
        if any(item.bank not in (1, 2) for item in values):
            raise ValueError("Assign a Bank to every calibration measurement before fitting.")
        if supplied_mu_per_mm is not None:
            raise ValueError("Supply effective mu separately for each bank.")
        children = []
        for bank in (1, 2):
            selected = tuple(item for item in values if item.bank == bank)
            if not selected:
                raise ValueError(f"Add at least one Bank {bank} calibration measurement.")
            children.append(fit_material_acquisition_profile(
                material_name, selected, uncertainty_metric=uncertainty_metric,
                bank_scope=f"Bank {bank}", exposure_unit=exposure_unit,
                supplied_mu_per_mm=(supplied_mu_by_bank or {}).get(bank)))
        return MaterialAcquisitionProfile(
            material_name, uncertainty_metric, bank_scope, exposure_unit, values,
            "bank_specific", None, None, None, tuple(children))
    bank = int(bank_scope[-1])
    if any(item.bank not in (None, bank) for item in values):
        raise ValueError(f"A Bank {bank} material cannot contain measurements from the other bank.")
    values = tuple(replace(item, bank=bank) for item in values)
    if supplied_mu_by_bank is not None:
        supplied_mu_per_mm = supplied_mu_by_bank.get(bank)
    if supplied_mu_per_mm is not None:
        supplied_mu_per_mm = float(supplied_mu_per_mm)
        if not math.isfinite(supplied_mu_per_mm) or supplied_mu_per_mm < 0.0:
            raise ValueError("Supplied effective mu must be finite and non-negative.")

    x_values = np.asarray([item.path_length_mm for item in values], dtype=float)
    y_values = np.asarray([item.normalized_log_exposure() for item in values], dtype=float)
    distinct_paths = np.unique(np.round(x_values, decimals=9))

    if distinct_paths.size >= 2:
        design = np.column_stack((np.ones(x_values.size, dtype=float), x_values))
        coefficients, _residuals, _rank, _singular_values = np.linalg.lstsq(design, y_values, rcond=None)
        log_scale = float(coefficients[0])
        mu_per_mm = float(coefficients[1])
        fitted_values = log_scale + mu_per_mm * x_values
        rms_log_residual = float(np.sqrt(np.mean((y_values - fitted_values) ** 2)))
        mode = "two_point_fit" if len(values) == 2 else "multi_point_fit"
    elif supplied_mu_per_mm is not None:
        mu_per_mm = supplied_mu_per_mm
        log_scale = float(np.mean(y_values - mu_per_mm * x_values))
        fitted_values = log_scale + mu_per_mm * x_values
        rms_log_residual = float(np.sqrt(np.mean((y_values - fitted_values) ** 2)))
        mode = "supplied_mu"
    else:
        mu_per_mm = None
        log_scale = None
        rms_log_residual = None
        mode = "single_path"

    return MaterialAcquisitionProfile(
        name=material_name,
        uncertainty_metric=str(uncertainty_metric).strip() or "Microstrain uncertainty",
        bank_scope=str(bank_scope).strip() or "Both banks independently",
        exposure_unit=str(exposure_unit).strip() or "uAmp",
        observations=values,
        mode=mode,
        mu_per_mm=mu_per_mm,
        log_scale=log_scale,
        rms_log_residual=rms_log_residual,
    )


def estimate_missing_acquisition_value(
    profile: MaterialAcquisitionProfile,
    *,
    path_length_mm: Optional[float],
    gauge_volume_mm3: Optional[float],
    exposure_uamp: Optional[float],
    uncertainty: Optional[float],
    bank: Optional[int] = None,
) -> tuple[str, float]:
    profile = profile.for_bank(bank)
    values = {
        "path_length_mm": path_length_mm,
        "gauge_volume_mm3": gauge_volume_mm3,
        "exposure_uamp": exposure_uamp,
        "uncertainty": uncertainty,
    }
    missing = [name for name, value in values.items() if value is None]
    if len(missing) != 1:
        raise ValueError("Exactly one of path length, gauge volume, exposure, or uncertainty must be blank.")

    def positive(name: str, value: Optional[float]) -> float:
        if value is None:
            raise ValueError(f"{name} is required.")
        number = float(value)
        allow_zero = name == "Path length"
        if not math.isfinite(number) or (number < 0.0 if allow_zero else number <= 0.0):
            requirement = "non-negative" if allow_zero else "positive"
            raise ValueError(f"{name} must be {requirement}.")
        return number

    missing_name = missing[0]
    if missing_name == "exposure_uamp":
        return (
            missing_name,
            profile.required_uamp(
                positive("Path length", path_length_mm),
                positive("Gauge volume", gauge_volume_mm3),
                positive("Uncertainty", uncertainty),
            ),
        )

    if missing_name == "path_length_mm":
        if profile.mu_per_mm is None or profile.log_scale is None or abs(float(profile.mu_per_mm)) < 1e-12:
            raise ValueError("Estimating path length requires a fitted or supplied non-zero effective mu.")
        target_log = math.log(
            positive("Exposure", exposure_uamp)
            * positive("Gauge volume", gauge_volume_mm3)
            * positive("Uncertainty", uncertainty) ** 2
        )
        path_length = (target_log - float(profile.log_scale)) / float(profile.mu_per_mm)
        if path_length < 0.0:
            raise ValueError("Estimated path length is negative; check the input values.")
        return missing_name, float(path_length)

    log_value = profile.normalized_log_exposure_for_path(positive("Path length", path_length_mm))
    normalized_value = math.exp(log_value)
    if missing_name == "gauge_volume_mm3":
        return (
            missing_name,
            normalized_value
            / (positive("Exposure", exposure_uamp) * positive("Uncertainty", uncertainty) ** 2),
        )
    if missing_name == "uncertainty":
        return (
            missing_name,
            math.sqrt(
                normalized_value
                / (positive("Exposure", exposure_uamp) * positive("Gauge volume", gauge_volume_mm3))
            ),
        )
    raise ValueError(f"Unsupported acquisition estimate field: {missing_name}")


def load_material_acquisition_profiles(path: Path) -> dict[str, MaterialAcquisitionProfile]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    profile_payloads = payload.get("profiles", []) if isinstance(payload, dict) else payload
    profiles = [MaterialAcquisitionProfile.from_dict(item) for item in profile_payloads]
    return {profile.name: profile for profile in profiles}


def save_material_acquisition_profiles(
    path: Path,
    profiles: Sequence[MaterialAcquisitionProfile],
) -> None:
    payload = {
        "version": 2,
        "profiles": [profile.to_dict() for profile in sorted(profiles, key=lambda item: item.name.casefold())],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def predict_bank_exposures(profile, path_lengths_mm, gauge_volume_mm3, target_uncertainty):
    """Return each bank's exposure and an explanation for unavailable values."""
    values, errors = [], []
    for bank, path in enumerate(path_lengths_mm, 1):
        try:
            value = profile.required_uamp(path, gauge_volume_mm3, target_uncertainty, bank=bank)
        except ValueError as exc:
            values.append(None)
            errors.append(str(exc))
        else:
            values.append(value)
            errors.append("")
    return tuple(values), tuple(errors)


def required_exposure_both_banks(profile, bank_1_path_mm, bank_2_path_mm, gauge_volume_mm3, target_uncertainty):
    """Independent targets with a shared exposure; never a combined fit."""
    values = tuple(profile.required_uamp(path, gauge_volume_mm3, target_uncertainty, bank=bank)
                   for bank, path in enumerate((bank_1_path_mm, bank_2_path_mm), 1))
    return values, max(values)


def ceil_exposure_uamp(value: float) -> float:
    """Round a predicted exposure up to 0.1 UAmp, ignoring float round-off."""
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError("Exposure must be finite and non-negative.")
    scaled = value * 10.0
    nearest = round(scaled)
    if math.isclose(scaled, nearest, rel_tol=1e-12, abs_tol=1e-9):
        scaled = float(nearest)
    return math.ceil(scaled) / 10.0


def format_exposure_uamp(value) -> str:
    """Preserve empty/unavailable cells; format numeric forecasts to one decimal."""
    text = "" if value is None else str(value).strip()
    if text in ("", "N/A"):
        return text
    try:
        return f"{ceil_exposure_uamp(float(text)):.1f}"
    except ValueError:
        return text


def exposure_with_margin(value: float) -> float:
    """Add the planning margin once; calibration measurements remain unchanged."""
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError("Exposure must be finite and non-negative.")
    return value * 1.05


def planned_exposure_uamp(value: float) -> float:
    return ceil_exposure_uamp(exposure_with_margin(value))

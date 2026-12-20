"""Export focused ENGIN-X banks without clipping to a reference's TOF grid."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Callable

import numpy as np

from .focusing import FOCUSING_CONVENTION_VERSION, focus_enginx_bank
from .models import InstrumentCalibration
from .nexus import RawEnginXNexusRun, read_enginx_histogram_nexus
from .raw_workflow import (
    RawCalibrationBundle, apply_saved_reference_response, bundle_fingerprint,
    file_identity, validate_raw_calibration_bundle,
)

EXPORT_FORMAT = "SimSet bank spectrum"
EXPORT_VERSION = 2


@dataclass(frozen=True)
class ExportOptions:
    banks: tuple[int, ...] = (1, 2)
    delimiter: str = ","
    period_index: int = 0
    corrected: bool = False
    extrapolate: bool = False

    def validate(self, bundle: RawCalibrationBundle | None) -> None:
        if not self.banks or len(set(self.banks)) != len(self.banks) or any(b not in (1, 2) for b in self.banks):
            raise ValueError("Select at least one diffraction bank.")
        if self.delimiter not in (",", "\t") or self.period_index < 0:
            raise ValueError("Invalid export format or period.")
        if (self.corrected or self.extrapolate) and bundle is None:
            raise ValueError("Reference correction and d-spacing extrapolation require calibration.")
        if bundle is not None:
            validate_raw_calibration_bundle(bundle)
            if bundle.processing_version != FOCUSING_CONVENTION_VERSION:
                raise ValueError("Calibration uses a different focusing convention.")
            for bank in self.banks:
                bundle.bank(bank)


def physical_d_spacing(tof: np.ndarray, calibration: InstrumentCalibration) -> np.ndarray:
    """Positive increasing branch of TOF(d), evaluated independently per bin."""
    tof = np.asarray(tof, dtype=float)
    a, b, c = calibration.difa, calibration.difc, calibration.tzero
    if not np.all(np.isfinite((a, b, c))) or b <= 0:
        raise ValueError("Calibration must have finite coefficients and positive DIFC.")
    result = np.full(tof.shape, np.nan)
    delta = tof - c
    if abs(a) <= 1e-12:
        values = delta / b
    else:
        discriminant = b*b + 4*a*delta
        root = np.sqrt(np.where(discriminant > 0, discriminant, np.nan))
        # Stable root connected to d=0, with positive dTOF/dd=sqrt(discriminant).
        values = 2*delta / (b + root)
    valid = np.isfinite(values) & (values > 0) & ((b + 2*a*values) > 0)
    result[valid] = values[valid]
    return result


def prepare_bank_export(run: RawEnginXNexusRun, bank: int, options: ExportOptions,
                        bundle: RawCalibrationBundle | None = None) -> tuple[list[str], np.ndarray, dict]:
    options.validate(bundle)
    record = None if bundle is None else bundle.bank(bank)
    kwargs = {}
    if record is not None:
        kwargs = dict(
            masked_spectrum_ids=record.focusing.get("masked_spectrum_ids", []),
            target_geometric_difc=float(record.focusing["target_geometric_difc"]),
            pixel_geometric_difc_by_spectrum={int(k): float(v) for k, v in record.focusing["pixel_geometric_difc_by_spectrum"].items()},
        )
    # Deliberately keep the sample edge grid, including its unsupported boundary bins.
    focused, _ = focus_enginx_bank(run, bank, target_edges_us=run.tof_edges_us, **kwargs)
    coverage = np.asarray(focused.metadata["detector_coverage_fraction"], dtype=float)
    supported = coverage >= 1 - 1e-10
    if options.corrected:
        response_valid = np.asarray(record.response_valid_mask, dtype=bool) & (
            np.asarray(record.response_coverage_fraction) >= 1-1e-10
        )
        response_record = replace(record, response_valid_mask=tuple(bool(v) for v in response_valid))
        try:
            spectrum = apply_saved_reference_response(focused, response_record)
        except ValueError as exc:
            if "no bins with full shared detector coverage" not in str(exc):
                raise
            # Keep full-grid masks here; the writer reports an error if no rows survive.
            spectrum = replace(focused, y=np.full(focused.y.shape, np.nan), e=np.full(focused.y.shape, np.nan))
    else:
        spectrum = focused
    intensity = np.where(supported, spectrum.y, np.nan)
    error = np.where(supported, spectrum.e, np.nan)
    tof = focused.x_centres
    columns = ["TOF_us"]
    arrays = [tof]
    calibration_info = None
    if record is not None:
        calibration = InstrumentCalibration(difc=record.difc, difa=record.difa, tzero=record.tzero)
        d = physical_d_spacing(tof, calibration)
        low, high = record.usable_tof_range_us
        in_range = (tof >= low) & (tof <= high)
        if not options.extrapolate:
            d[~in_range] = np.nan
        columns.append("d_spacing_A")
        arrays.append(d)
        calibration_info = {
            "coefficients": asdict(calibration), "bundle_fingerprint": bundle_fingerprint(bundle),
            "usable_tof_range_us": list(record.usable_tof_range_us),
            "range_definition": "Bundle usable range: finite reference-corrected CeO2 bin centres; not independently validated peak-fit coverage.",
            "scientific_status": bundle.scientific_status,
            "extrapolation_enabled": options.extrapolate,
            "extrapolated_mask": ((~in_range) & np.isfinite(d)).tolist(),
            "d_spacing_valid_mask": np.isfinite(d).tolist(),
            "reference_valid_mask": list(record.response_valid_mask),
            "reference_bin_edges_us": list(record.response_bin_edges_us),
        }
    columns += ["intensity", "intensity_error"]
    arrays += [intensity, error]
    metadata = {
        "format": EXPORT_FORMAT, "version": EXPORT_VERSION, "columns": columns,
        "source_path": str(run.source_path), "run_number": run.run_number,
        "bank_number": bank, "bank_name": focused.bank_name, "period_index": run.period_index,
        "proton_charge": run.proton_charge_uah, "proton_charge_units": "uAh",
        "tof_bin_edges_us": focused.x.tolist(), "detector_coverage_fraction": coverage.tolist(),
        "intensity_valid_mask": (np.isfinite(intensity) & np.isfinite(error)).tolist(),
        "intensity_mode": "reference_corrected" if options.corrected else "focused_counts",
        "intensity_definition": "(sample counts / sample uAh) / (saved reference counts / reference uAh)" if options.corrected else "Focused counts per histogram bin; not charge normalized",
        "intensity_units": "dimensionless sample/reference" if options.corrected else "counts",
        "uncertainty": "One standard deviation; overlap Poisson thinning, split-bin covariance ignored. Reference uncertainty applied once when corrected; calibration coefficient and smoothing-model uncertainties excluded.",
        "tof_definition": "Bank-equivalent focused TOF bin centre, microseconds",
        "d_spacing_units": "angstrom", "calibration": calibration_info,
        "focusing": focused.metadata,
        "coverage_policy": "Process the full sample grid; incomplete detector support masks intensity and error. Numeric output omits nonfinite rows and records their original-grid index map. Never extrapolate reference response.",
    }
    return columns, np.column_stack(arrays), metadata


def output_paths(sources: list[Path], folder: Path, options: ExportOptions) -> list[tuple[Path, Path, int]]:
    """Plan all outputs before writing any. Treat filename collisions as Windows does."""
    if not sources:
        raise ValueError("Choose at least one NeXus file.")
    if not folder.is_dir():
        raise ValueError("Choose an existing output folder.")
    source_keys = {str(p.resolve()).casefold() for p in sources}
    if len(source_keys) != len(sources):
        raise ValueError("The same input file was selected more than once.")
    used = set()
    existing = {p.name.casefold() for p in folder.iterdir()}
    extension = ".csv" if options.delimiter == "," else ".txt"
    plan = []
    for source in sources:
        for bank in options.banks:
            path = folder / f"{source.stem}_bank{bank}{extension}"
            sidecar = path.with_suffix(path.suffix + ".json")
            for item in (path, sidecar):
                key = item.name.casefold()
                if key in used or key in existing or str(item.resolve()).casefold() in source_keys:
                    raise ValueError(f"Output already exists or has a duplicate name: {item.name}")
                used.add(key)
            plan.append((source, path, bank))
    return plan


def write_export_pair(path: Path, columns: list[str], values: np.ndarray, metadata: dict, delimiter: str) -> None:
    """Publish metadata first and numeric data last, without replacing either file.

    On ordinary failures remove our published sidecar. A hard interruption can leave
    an orphan sidecar, but cannot expose numeric data without completed metadata.
    """
    values = np.asarray(values, dtype=float)
    if values.ndim != 2 or values.shape[1] != len(columns):
        raise ValueError("Export values must match the selected columns.")
    row_indices = np.flatnonzero(np.all(np.isfinite(values), axis=1))
    if not row_indices.size:
        raise ValueError("No valid rows remain after removing NaN or infinite values. Check TOF coverage and calibration settings.")
    payload = dict(metadata)
    payload["version"] = EXPORT_VERSION
    payload["exported_row_indices"] = row_indices.tolist()
    payload["original_row_count"] = int(values.shape[0])
    payload["omitted_row_count"] = int(values.shape[0] - row_indices.size)
    payload["row_policy"] = "Numeric output contains only rows finite in every selected column. Indices map to the original full-grid bin edges and masks."
    sidecar = path.with_suffix(path.suffix + ".json")
    temporary = []
    linked_metadata = False
    try:
        with tempfile.NamedTemporaryFile(mode="w", newline="", encoding="utf-8", dir=path.parent, prefix=".simset-export-", delete=False) as handle:
            temporary.append(Path(handle.name))
            writer = csv.writer(handle, delimiter=delimiter)
            writer.writerow(columns)
            writer.writerows([[format(float(v), ".17g") for v in row] for row in values[row_indices]])
            handle.flush()
            os.fsync(handle.fileno())
        payload["data_sha256"] = hashlib.sha256(temporary[0].read_bytes()).hexdigest()
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=".simset-export-", delete=False) as handle:
            temporary.append(Path(handle.name))
            json.dump(payload, handle, indent=2, allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary[1], sidecar)
        linked_metadata = True
        os.link(temporary[0], path)
    except Exception:
        if linked_metadata:
            sidecar.unlink(missing_ok=True)
        raise
    finally:
        for item in temporary:
            item.unlink(missing_ok=True)


def export_nexus_files(sources: list[Path], folder: Path, options: ExportOptions,
                       bundle: RawCalibrationBundle | None = None,
                       progress: Callable[[int, int, str], None] | None = None,
                       cancelled: Callable[[], bool] | None = None) -> dict:
    options.validate(bundle)
    plan = output_paths(sources, folder, options)
    saved, failures = [], []
    completed = 0
    for source in sources:
        if cancelled and cancelled():
            break
        targets = [(path, bank) for src, path, bank in plan if src == source]
        try:
            run = read_enginx_histogram_nexus(source, period_index=options.period_index)
            identity = file_identity(source)
        except Exception as exc:
            failures.append(f"{source.name}: {exc}")
            completed += len(targets)
            if progress:
                progress(completed, len(plan), failures[-1])
            continue
        for path, bank in targets:
            if cancelled and cancelled():
                return {"saved": saved, "failures": failures, "cancelled": True}
            try:
                columns, values, metadata = prepare_bank_export(run, bank, options, bundle)
                metadata["source_identity"] = identity
                if cancelled and cancelled():
                    return {"saved": saved, "failures": failures, "cancelled": True}
                write_export_pair(path, columns, values, metadata, options.delimiter)
                saved.append(str(path))
            except Exception as exc:
                failures.append(f"{source.name}, Bank {bank}: {exc}")
            completed += 1
            if progress:
                progress(completed, len(plan), path.name)
    return {"saved": saved, "failures": failures, "cancelled": bool(cancelled and cancelled())}

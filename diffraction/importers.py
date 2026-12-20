from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Iterable, Optional

import numpy as np

from .models import AXIS_D_SPACING, AXIS_TOF, FocusedSpectrum, InstrumentCalibration


def _load_named_export(path: Path) -> Optional[FocusedSpectrum]:
    """Recognise the explicit export schema before the legacy positional reader."""
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        first = handle.readline().strip()
        delimiter = "," if "," in first else "\t"
        columns = [value.strip() for value in first.split(delimiter)]
        expected = ["TOF_us", "intensity", "intensity_error"]
        if columns not in (expected, ["TOF_us", "d_spacing_A", "intensity", "intensity_error"]):
            return None
        reader = csv.reader(handle, delimiter=delimiter)
        rows = []
        for row in reader:
            if not row or all(not value.strip() for value in row):
                continue
            if len(row) != len(columns):
                raise ValueError("Export row does not match its named columns.")
            rows.append([float(value) for value in row])
    if not rows:
        raise ValueError("Export contains no spectrum rows.")
    values = np.asarray(rows, dtype=float)
    tof, y, e = values[:, 0], values[:, -2], values[:, -1]
    if np.any(~np.isfinite(tof)) or np.any(np.diff(tof) <= 0):
        raise ValueError("Export TOF centres must be finite and strictly increasing.")
    if np.any(np.isfinite(e) & (e < 0)):
        raise ValueError("Export intensity errors cannot be negative.")
    metadata = {"spectrum_export": True}
    calibration = None
    x, edges = tof, False
    sidecar = path.with_suffix(path.suffix + ".json")
    if sidecar.exists():
        payload = json.loads(sidecar.read_text(encoding="utf-8"))
        if payload.get("format") != "SimSet bank spectrum" or payload.get("version") not in (1, 2):
            raise ValueError("Unsupported spectrum export metadata.")
        if payload.get("data_sha256") != hashlib.sha256(path.read_bytes()).hexdigest():
            raise ValueError("Spectrum file no longer matches its metadata sidecar.")
        if payload.get("columns") != columns:
            raise ValueError("Spectrum metadata columns do not match the data.")
        candidate = np.asarray(payload["tof_bin_edges_us"], dtype=float)
        if candidate.ndim != 1 or candidate.size < 2 or np.any(~np.isfinite(candidate)) or np.any(np.diff(candidate) <= 0):
            raise ValueError("Invalid spectrum bin edges in metadata.")
        original_count = candidate.size - 1
        if payload.get("version") == 2:
            raw_indices = np.asarray(payload.get("exported_row_indices", []))
            if (raw_indices.shape != tof.shape or raw_indices.dtype.kind not in "iu"
                    or np.any(raw_indices < 0) or np.any(raw_indices >= original_count)
                    or np.any(np.diff(raw_indices) <= 0)
                    or payload.get("original_row_count") != original_count):
                raise ValueError("Invalid exported-row index map in metadata.")
            row_indices = raw_indices.astype(np.int64)
        else:
            row_indices = np.arange(original_count)
        if row_indices.size != tof.size or not np.allclose((0.5*(candidate[1:]+candidate[:-1]))[row_indices], tof, rtol=1e-12, atol=1e-9):
            raise ValueError("Metadata bin edges do not match exported TOF centres.")
        if np.array_equal(row_indices, np.arange(original_count)):
            x, edges = candidate, True
        # Filtered rows can have interior gaps. Keep their centres as point data;
        # attaching the full edge array would pair intensities with the wrong bins.
        metadata.update(payload)
        metadata["spectrum_export"] = True
        if payload.get("calibration"):
            calibration = InstrumentCalibration(**payload["calibration"]["coefficients"])
            metadata["calibration_application_count"] = 1
    if "d_spacing_A" in columns:
        # Preserve exported NaN/extrapolation decisions even when switching plot axes.
        metadata["exported_d_spacing"] = values[:, 1].tolist()
    return FocusedSpectrum(
        source_path=path, x=x, y=y, e=e, x_is_edges=edges, native_axis=AXIS_TOF,
        calibration=calibration, metadata=metadata, run_number=metadata.get("run_number"),
        bank_number=metadata.get("bank_number"), bank_name=metadata.get("bank_name"),
        x_label="Time-of-Flight (microsecond)", y_label=metadata.get("intensity_definition", "Intensity"),
    )
from .open_genie_his import read_his_spectrum


class UnsupportedDiffractionFormatError(ValueError):
    pass


def _numeric_rows_from_lines(lines: Iterable[str]) -> np.ndarray:
    rows = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "!", ";")):
            continue
        parts = stripped.replace(",", " ").split()
        if len(parts) < 2:
            continue
        try:
            rows.append([float(part) for part in parts[:3]])
        except ValueError:
            continue
    if not rows:
        raise ValueError("No numeric diffraction data rows were found.")
    width = max(len(row) for row in rows)
    output = np.full((len(rows), width), np.nan, dtype=float)
    for row_index, row in enumerate(rows):
        output[row_index, : len(row)] = row
    return output


def _load_delimited_text(path: Path) -> FocusedSpectrum:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    rows = _numeric_rows_from_lines(text.splitlines())
    e = rows[:, 2] if rows.shape[1] >= 3 else None
    return FocusedSpectrum(
        source_path=path,
        x=rows[:, 0],
        y=rows[:, 1],
        e=e,
        native_axis=AXIS_TOF,
        x_is_edges=False,
        x_label="Time-of-Flight",
        y_label="Intensity",
    )


def _column_by_names(fieldnames: list[str], candidates: tuple[str, ...]) -> Optional[str]:
    normalized = {field.strip().lower(): field for field in fieldnames}
    for candidate in candidates:
        if candidate in normalized:
            return normalized[candidate]
    return None


def _load_csv(path: Path) -> FocusedSpectrum:
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        sample = handle.read(2048)
        handle.seek(0)
        has_header = csv.Sniffer().has_header(sample) if sample.strip() else False
        if has_header:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                raise ValueError(f"{path.name} does not contain a CSV header.")
            x_key = _column_by_names(reader.fieldnames, ("tof", "x", "time-of-flight", "d", "d_spacing", "d-spacing"))
            y_key = _column_by_names(reader.fieldnames, ("y", "counts", "intensity", "neutron counts"))
            e_key = _column_by_names(reader.fieldnames, ("e", "error", "sigma", "uncertainty"))
            if x_key is None or y_key is None:
                raise ValueError(f"{path.name} is missing x/tof and y/counts columns.")
            x_values = []
            y_values = []
            e_values = []
            for row in reader:
                x_values.append(float(row[x_key]))
                y_values.append(float(row[y_key]))
                if e_key is not None and row.get(e_key, "").strip():
                    e_values.append(float(row[e_key]))
            native_axis = AXIS_D_SPACING if x_key.strip().lower() in {"d", "d_spacing", "d-spacing"} else AXIS_TOF
            e = np.asarray(e_values, dtype=float) if len(e_values) == len(y_values) else None
            return FocusedSpectrum(
                source_path=path,
                x=np.asarray(x_values, dtype=float),
                y=np.asarray(y_values, dtype=float),
                e=e,
                native_axis=native_axis,
                x_is_edges=False,
                x_label="d-spacing" if native_axis == AXIS_D_SPACING else "Time-of-Flight",
                y_label="Intensity",
            )
    return _load_delimited_text(path)


def load_focused_spectrum(path: str | Path) -> FocusedSpectrum:
    source_path = Path(path)
    suffix = source_path.suffix.lower()
    if suffix in {".csv", ".txt", ".dat", ".xye"}:
        exported = _load_named_export(source_path)
        if exported is not None:
            return exported
    if suffix == ".his":
        return read_his_spectrum(source_path)
    if suffix == ".csv":
        return _load_csv(source_path)
    if suffix in {".xye", ".dat", ".txt"}:
        return _load_delimited_text(source_path)
    if suffix in {".gss", ".gsa"}:
        raise UnsupportedDiffractionFormatError(
            "GSAS histogram import is reserved for a follow-up once a representative .gss/.gsa file is available."
        )
    raise UnsupportedDiffractionFormatError(f"Unsupported diffraction file format: {suffix or source_path.name}")

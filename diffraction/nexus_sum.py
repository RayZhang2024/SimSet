"""Sum compatible ENGIN-X raw histogram runs without calibration."""
from __future__ import annotations

import json
import os
import re
import tempfile
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence

import h5py
import numpy as np

from .nexus import (
    DEFAULT_ENGINX_PROFILE, _decoded_scalar, _required, _units, _validate_edges,
    read_enginx_histogram_nexus,
)


@dataclass(frozen=True)
class NexusSource:
    path: Path
    run: str
    charges: tuple[float, ...]
    shape: tuple[int, ...]


def inspect_source(path: str | Path) -> NexusSource:
    """Validate histogram metadata without reading or decompressing counts.

    Count values are checked in bounded blocks by sum_nexus_runs when saving.
    """
    path = Path(path).resolve(strict=True)
    with h5py.File(path, "r") as handle:
        if "raw_data_1" not in handle:
            raise ValueError("Unsupported NXS layout: missing /raw_data_1.")
        root = handle["raw_data_1"]
        counts = _required(root, "detector_1/counts")
        shape = tuple(counts.shape)
        if counts.ndim != 3 or any(size <= 0 for size in shape):
            raise ValueError("Detector counts must be nonempty period × spectrum × TOF-bin histograms.")
        if counts.dtype.kind not in "iu":
            raise ValueError("Raw counts must have an integer data type.")
        if _units(counts).lower() not in {"", "counts"}:
            raise ValueError(f"{path.name}: expected raw count units.")
        tof = _required(root, "detector_1/time_of_flight")
        if _units(tof).lower() not in {"microsecond", "microseconds", "us", "µs"}:
            raise ValueError("Unsupported time_of_flight units.")
        edges = np.asarray(tof, dtype=float)
        _validate_edges(edges)
        if edges.size != shape[2] + 1:
            raise ValueError("NXS time_of_flight must contain histogram edges (counts bins + 1).")
        ids_dataset = _required(root, "detector_1/spectrum_index")
        if ids_dataset.dtype.kind not in "iu":
            raise ValueError("Spectrum IDs must have an integer data type.")
        ids = np.asarray(ids_dataset, dtype=np.int64)
        if ids.shape != (shape[1],) or np.unique(ids).size != shape[1]:
            raise ValueError("NXS spectrum_index must contain one unique ID per histogram row.")
        geometry = {}
        for field, units in (("distance", {"metre", "meter", "m"}),
                             ("polar_angle", {"degree", "degrees", "deg"}),
                             ("azimuthal_angle", {"degree", "degrees", "deg"})):
            dataset = _required(root, f"instrument/detector_1/{field}")
            if _units(dataset).lower() not in units:
                raise ValueError(f"Unsupported detector {field} units.")
            values = np.asarray(dataset, dtype=float)
            if values.shape != (shape[1],) or not np.all(np.isfinite(values)):
                raise ValueError(f"{path.name}: detector {field} must have one finite value per spectrum.")
            geometry[field] = values
        for bank, first_id, last_id, _name in DEFAULT_ENGINX_PROFILE.bank_spectrum_ranges:
            mask = (ids >= first_id) & (ids <= last_id)
            if np.count_nonzero(mask) != last_id - first_id + 1:
                raise ValueError(f"ENGIN-X bank {bank} requires spectrum IDs {first_id}-{last_id}.")
            angles = geometry["polar_angle"][mask]
            if (np.any(np.sign(angles) != (1 if bank == 1 else -1))
                    or np.any(np.abs(angles) < 75) or np.any(np.abs(angles) > 105)):
                raise ValueError(f"Bank {bank} does not have the expected diffraction angles.")
            if np.any(geometry["distance"][mask] <= 0):
                raise ValueError(f"Bank {bank} contains invalid sample-to-detector distances.")
        first_id, last_id = DEFAULT_ENGINX_PROFILE.transmission_spectrum_range
        transmission = (ids >= first_id) & (ids <= last_id)
        if np.any(transmission) and not np.all(np.isclose(np.abs(geometry["polar_angle"][transmission]), 180.)):
            raise ValueError("Configured transmission spectrum IDs are not at 180 degrees.")
        charge_dataset = _required(root, "periods/proton_charge")
        if _units(charge_dataset).lower() not in {"uah", "µah"}:
            raise ValueError("Unsupported proton-charge units.")
        charges = np.asarray(charge_dataset, dtype=float).reshape(-1)
        if charges.size != shape[0]:
            raise ValueError("NXS periods/proton_charge does not match the number of periods.")
        if not np.all(np.isfinite(charges) & (charges > 0)):
            raise ValueError(f"{path.name}: every period must have positive finite charge.")
        if "source_detector_distance" in root["instrument/detector_1"]:
            value = np.asarray(root["instrument/detector_1/source_detector_distance"], dtype=float).reshape(-1)
            if value.size == 0 or not np.isfinite(value[0]):
                raise ValueError("Invalid source_detector_distance metadata.")
        run_dataset = _required(root, "run_number")
        if run_dataset.size < 1:
            raise ValueError("NXS run_number is empty.")
        run_number = _decoded_scalar(run_dataset)
    return NexusSource(path, run_number, tuple(charges), shape)


def output_path(folder: str | Path, name: str) -> Path:
    if not str(folder).strip():
        raise ValueError("Choose an output folder.")
    folder = Path(folder).resolve()
    if not folder.is_dir():
        raise ValueError("Choose an existing output folder.")
    if (not name or name != name.strip() or name in {".", ".."}
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or not name.lower().endswith(".nxs") or name.endswith(" .nxs")):
        raise ValueError("Enter a valid .nxs file name without a folder path.")
    if name.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(1, 10)], *[f"LPT{i}" for i in range(1, 10)]}:
        raise ValueError("This output name is reserved by Windows.")
    if name.casefold() in {p.name.casefold() for p in folder.iterdir()}:
        raise ValueError(f"Output already exists: {name}")
    return folder / name


def validate_groups(folder: str | Path, groups: Sequence[tuple[str, Sequence[Path]]]) -> list[Path]:
    if not groups:
        raise ValueError("Add at least one group.")
    outputs = [output_path(folder, name) for name, _ in groups]
    if len({p.name.casefold() for p in outputs}) != len(outputs):
        raise ValueError("Output file names must be unique.")
    sources = set()
    for _name, paths in groups:
        if len(paths) < 2:
            raise ValueError("Each group needs at least two source files.")
        identities = [str(Path(p).resolve(strict=True)).casefold() for p in paths]
        if len(set(identities)) != len(identities):
            raise ValueError("A source file appears twice in a group.")
        # Catch different path names referring to the same file as well.
        if len({(Path(p).stat().st_dev, Path(p).stat().st_ino) for p in paths}) != len(paths):
            raise ValueError("A source file appears twice in a group.")
        sources.update(identities)
    if any(str(p).casefold() in sources for p in outputs):
        raise ValueError("An output path refers to an input file.")
    return outputs


_FIELDS = ("detector_1/time_of_flight", "detector_1/spectrum_index",
           "instrument/detector_1/distance", "instrument/detector_1/polar_angle",
           "instrument/detector_1/azimuthal_angle")


def compatibility_metadata(source: NexusSource) -> dict:
    """Read only the axes and detector metadata used to compare runs."""
    with h5py.File(source.path, "r") as handle:
        root = handle["raw_data_1"]
        fields = list(_FIELDS)
        if "source_detector_distance" in root["instrument/detector_1"]:
            fields.append("instrument/detector_1/source_detector_distance")
        data = {field: (root[field][...], dict(root[field].attrs)) for field in fields}
        data["detector_1/counts"] = (source.shape, {"units": root["detector_1/counts"].attrs.get("units", "counts")})
        return data


def check_compatible(first: dict, other: dict) -> None:
    if first.keys() != other.keys():
        raise ValueError("Incompatible detector geometry fields.")
    for field, (values, attrs) in first.items():
        candidate, other_attrs = other[field]
        if (not np.array_equal(values, candidate) or attrs.keys() != other_attrs.keys()
                or any(not np.array_equal(attrs[key], other_attrs[key]) for key in attrs)):
            detail = "periods or detector shape/units" if field == "detector_1/counts" else field
            raise ValueError(f"Incompatible {detail}; matching rows, geometry, units and TOF bins are required.")


def combined_charges(sources: Sequence[NexusSource]) -> np.ndarray:
    charges = np.sum([source.charges for source in sources], axis=0, dtype=float)
    if not np.all(np.isfinite(charges)) or not np.isfinite(charges.sum()):
        raise ValueError("Total proton charge overflowed.")
    return charges


def _publish(temporary: Path, destination: Path) -> None:
    if os.name == "nt":
        # Windows rename is atomic and fails if destination already exists.
        os.rename(temporary, destination)
    else:
        # POSIX rename replaces existing files, so use exclusive link instead.
        os.link(temporary, destination)


def sum_nexus_runs(paths: Sequence[Path], destination: Path,
                   progress: Callable[[str], None] | None = None) -> Path:
    """Write a minimal derived NeXus compatible with SimSet. Never overwrite."""
    paths = [Path(p) for p in paths]
    destination = Path(destination)
    validate_groups(destination.parent, [(destination.name, paths)])
    notify = progress or (lambda _message: None)
    sources = []
    for path in paths:
        notify(f"Checking {path.name}")
        sources.append(inspect_source(path))
    first = sources[0]
    reference_metadata = compatibility_metadata(first)
    for source in sources[1:]:
        check_compatible(reference_metadata, compatibility_metadata(source))
    charges = combined_charges(sources)
    with h5py.File(first.path, "r") as reference:
        base = reference["raw_data_1"]
        fd, temporary_name = tempfile.mkstemp(prefix=".simset-sum-", suffix=".tmp", dir=destination.parent)
        os.close(fd)
        temporary = Path(temporary_name)
        try:
            with h5py.File(temporary, "w") as target:
                root = target.create_group("raw_data_1")
                root.attrs["NX_class"] = "NXentry"
                for group in ("detector_1", "instrument/detector_1", "periods"):
                    root.require_group(group)
                for field in _FIELDS:
                    base.copy(field, root[field.rsplit("/", 1)[0]], name=field.rsplit("/", 1)[1])
                if "source_detector_distance" in base["instrument/detector_1"]:
                    base.copy("instrument/detector_1/source_detector_distance", root["instrument/detector_1"])
                chunk_rows = min(16, first.shape[1])
                chunk_bins = min(2048, first.shape[2])
                counts = root["detector_1"].create_dataset(
                    "counts", shape=first.shape, dtype="u8",
                    chunks=(1, chunk_rows, chunk_bins), compression="gzip",
                    compression_opts=4, shuffle=True,
                )
                counts.attrs["units"] = "counts"
                # Finish each output chunk before writing it once. Rewriting
                # compressed chunks after every source can fragment the file.
                # Keep input caches bounded as the number of sources increases.
                with ExitStack() as inputs:
                    histograms = [inputs.enter_context(h5py.File(source.path, "r", rdcc_nbytes=256 * 1024))[
                        "raw_data_1/detector_1/counts"] for source in sources]
                    for period in range(first.shape[0]):
                        for row in range(0, first.shape[1], chunk_rows):
                            notify(f"Summing period {period + 1}/{first.shape[0]}, detector rows {row + 1}–{min(row + chunk_rows, first.shape[1])}")
                            for bin_start in range(0, first.shape[2], chunk_bins):
                                index = (period, slice(row, row + chunk_rows), slice(bin_start, bin_start + chunk_bins))
                                total = np.zeros((min(chunk_rows, first.shape[1] - row), min(chunk_bins, first.shape[2] - bin_start)), dtype=np.uint64)
                                for raw in histograms:
                                    values = raw[index]
                                    if values.dtype.kind not in "iu" or np.any(values < 0):
                                        raise ValueError("Raw counts must be nonnegative integers.")
                                    values = values.astype(np.uint64)
                                    if np.any(values > np.iinfo(np.uint64).max - total):
                                        raise ValueError("Combined counts exceed uint64 capacity.")
                                    total += values
                                counts[index] = total
                root["periods"].create_dataset("proton_charge", data=charges).attrs["units"] = "uAh"
                root.create_dataset("proton_charge", data=[float(charges.sum())]).attrs["units"] = "uAh"
                text_type = h5py.string_dtype("utf-8")
                root.create_dataset("run_number", data=[destination.stem], dtype=text_type)
                root.create_dataset("title", data=[f"SimSet sum of {len(sources)} runs"], dtype=text_type)
                provenance = {
                    "format": "SimSet derived ENGIN-X histogram sum", "version": 1,
                    "created_utc": datetime.now(timezone.utc).isoformat(),
                    "method": "Sum raw counts by matching period, spectrum row and TOF bin; sum period charges.",
                    "sources": [{"path": str(s.path), "run": s.run, "period_charges_uah": s.charges} for s in sources],
                    "metadata_policy": "Only detector histogram axes, geometry and charges retained. Monitor data, duration, acquisition times, sample logs and other ancillary metadata omitted. Output identifier is a derived filename, not an acquired ISIS run number.",
                }
                root.create_dataset("simset_summation", data=json.dumps(provenance), dtype=text_type)
                root.attrs["simset_derived"] = True
            # Validate our output with the existing loader before publishing it.
            read_enginx_histogram_nexus(temporary)
            _publish(temporary, destination)
            return destination
        finally:
            temporary.unlink(missing_ok=True)

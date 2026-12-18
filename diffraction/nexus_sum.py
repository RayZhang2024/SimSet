"""Sum compatible ENGIN-X raw histogram runs without calibration."""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence

import h5py
import numpy as np

from .nexus import read_enginx_histogram_nexus


@dataclass(frozen=True)
class NexusSource:
    path: Path
    run: str
    charges: tuple[float, ...]
    shape: tuple[int, ...]


def inspect_source(path: str | Path) -> NexusSource:
    path = Path(path).resolve(strict=True)
    # Reuse the reader's instrument, units, layout and bank validation.
    run = read_enginx_histogram_nexus(path)
    with h5py.File(path, "r") as handle:
        root = handle["raw_data_1"]
        charges = np.asarray(root["periods/proton_charge"], dtype=float).reshape(-1)
        shape = tuple(root["detector_1/counts"].shape)
        unit = root["detector_1/counts"].attrs.get("units", "counts")
        if isinstance(unit, bytes):
            unit = unit.decode("ascii")
        if str(unit).lower() != "counts":
            raise ValueError(f"{path.name}: expected raw count units.")
        if not np.all(np.isfinite(charges) & (charges > 0)):
            raise ValueError(f"{path.name}: every period must have positive finite charge.")
        for field in ("polar_angle", "azimuthal_angle", "distance"):
            if not np.all(np.isfinite(root[f"instrument/detector_1/{field}"][:])):
                raise ValueError(f"{path.name}: nonfinite detector geometry.")
    return NexusSource(path, run.run_number, tuple(charges), shape)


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


def _same_dataset(left, right, field: str) -> None:
    if field not in right:
        raise ValueError(f"Missing compatible field: {field}")
    a, b = left[field], right[field]
    if (a.shape != b.shape or not np.array_equal(a[...], b[...])
            or set(a.attrs) != set(b.attrs)
            or any(not np.array_equal(a.attrs[key], b.attrs[key]) for key in a.attrs)):
        raise ValueError(f"Incompatible {field}; matching rows, geometry, units and TOF bins are required.")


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
    fields = ("detector_1/time_of_flight", "detector_1/spectrum_index",
              "instrument/detector_1/distance", "instrument/detector_1/polar_angle",
              "instrument/detector_1/azimuthal_angle")
    charges = np.zeros(first.shape[0], dtype=float)
    with h5py.File(first.path, "r") as reference:
        base = reference["raw_data_1"]
        for source in sources:
            if source.shape != first.shape:
                raise ValueError(f"{source.path.name}: incompatible periods or detector shape.")
            with h5py.File(source.path, "r") as handle:
                other = handle["raw_data_1"]
                for field in fields:
                    _same_dataset(base, other, field)
                if base["detector_1/counts"].attrs.get("units", "counts") != other["detector_1/counts"].attrs.get("units", "counts"):
                    raise ValueError("Incompatible detector count units.")
            charges += np.asarray(source.charges)
        if not np.all(np.isfinite(charges)) or not np.isfinite(charges.sum()):
            raise ValueError("Total proton charge overflowed.")
        fd, temporary_name = tempfile.mkstemp(prefix=".simset-sum-", suffix=".tmp", dir=destination.parent)
        os.close(fd)
        temporary = Path(temporary_name)
        try:
            with h5py.File(temporary, "w") as target:
                root = target.create_group("raw_data_1")
                root.attrs["NX_class"] = "NXentry"
                for group in ("detector_1", "instrument/detector_1", "periods"):
                    root.require_group(group)
                for field in fields:
                    base.copy(field, root[field.rsplit("/", 1)[0]], name=field.rsplit("/", 1)[1])
                if "source_detector_distance" in base["instrument/detector_1"]:
                    base.copy("instrument/detector_1/source_detector_distance", root["instrument/detector_1"])
                counts = root["detector_1"].create_dataset("counts", shape=first.shape, dtype="u8", chunks=(1, min(16, first.shape[1]), first.shape[2]))
                counts.attrs["units"] = "counts"
                # Read small blocks; retain every row, including transmission spectra.
                for source in sources:
                    notify(f"Summing {source.path.name}")
                    with h5py.File(source.path, "r") as handle:
                        raw = handle["raw_data_1/detector_1/counts"]
                        for period in range(first.shape[0]):
                            for row in range(0, first.shape[1], 16):
                                index = (period, slice(row, row + 16), slice(None))
                                values = raw[index]
                                if values.dtype.kind not in "iu" or np.any(values < 0):
                                    raise ValueError("Raw counts must be nonnegative integers.")
                                values = values.astype(np.uint64)
                                previous = counts[index]
                                if np.any(values > np.iinfo(np.uint64).max - previous):
                                    raise ValueError("Combined counts exceed uint64 capacity.")
                                counts[index] = previous + values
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

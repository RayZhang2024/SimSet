"""Resolve editable table cells and validate one snapshot of a summation plan."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

from .nexus_sum import (
    check_compatible, combined_charges, compatibility_metadata, inspect_source,
    output_path, validate_groups,
)


def filename(text: str, *, source: bool) -> str:
    name = text.strip()
    stem = name[:-4] if name.lower().endswith(".nxs") else name
    if not stem or stem in (".", "..") or re.search(r'[<>:"/\\|?*\x00-\x1f]', stem):
        raise ValueError("Enter a file name without a folder path.")
    if source and re.fullmatch("[0-9]+", stem):
        if len(stem) > 8:
            raise ValueError("Use up to eight digits for an ENGIN-X run number.")
        return f"ENGINX{stem.zfill(8)}.nxs"
    return name if name.lower().endswith(".nxs") else name + ".nxs"


@dataclass
class Row:
    destination: Path | None = None
    paths: list[Path] = field(default_factory=list)
    errors: dict[int, str] = field(default_factory=dict)


def validate_rows(source_folder, output_folder, rows, notify):
    """Validate editable rows only; never open a detector histogram for reading."""
    source_dir = Path(source_folder).resolve()
    if not source_folder.strip() or not source_dir.is_dir():
        raise ValueError("Choose an existing source folder.")
    if not output_folder.strip() or not Path(output_folder).is_dir():
        raise ValueError("Choose an existing output folder.")
    cache = {}
    names = {}
    result = {}
    for index, values in rows.items():
        row = result[index] = Row()
        try:
            name = filename(values[0], source=False)
            row.destination = output_path(output_folder, name)
            key = name.casefold()
            if key in names:
                row.errors[0] = result[names[key]].errors[0] = "Duplicate output name."
            names[key] = index
        except (ValueError, OSError) as exc:
            row.errors[0] = str(exc)

        entries = [(i, v) for i, v in enumerate(values[1:], 1) if v]
        if len(entries) < 2:
            row.errors.setdefault(1 if not entries or entries[0][0] != 1 else 2,
                                  "Enter at least two different datasets.")
        seen = {}
        sources = []
        first = None
        for col, text in entries:
            try:
                path = (source_dir / filename(text, source=True)).resolve(strict=True)
                if path.parent != source_dir or not path.is_file():
                    raise ValueError("Select a file inside the source folder.")
                info = path.stat()
                key = (info.st_dev, info.st_ino) if info.st_ino else path
                if key in seen:
                    row.errors[seen[key]] = row.errors[col] = "Duplicate source in row."
                    continue
                seen[key] = col
                if key not in cache:
                    notify(f"Checking {path.name}")
                    try:
                        source = inspect_source(path)
                        cache[key] = source, compatibility_metadata(source)
                    except Exception as exc:
                        cache[key] = str(exc)
                if isinstance(cache[key], str):
                    raise ValueError(cache[key])
                source, metadata = cache[key]
                if first is None:
                    first = metadata
                else:
                    check_compatible(first, metadata)
                sources.append(source)
                row.paths.append(path)
            except FileNotFoundError:
                row.errors[col] = f"File missing: {text}"
            except (OSError, RuntimeError, ValueError) as exc:
                row.errors[col] = f"{text}: {exc}"
        if not row.errors:
            try:
                validate_groups(output_folder, [(row.destination.name, row.paths)])
                combined_charges(sources)
            except (OSError, ValueError) as exc:
                row.errors[0] = str(exc)
    return result

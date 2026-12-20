"""Prediction CSV and project compatibility helpers, independent of Qt."""
import csv
import math
from pathlib import Path
from path_optimisation import normalise_omega
from diffraction.acquisition import format_exposure_uamp

PREDICTION_TABLE_HEADERS = ["Label", "Model X", "Model Y", "Model Z", "Stage X", "Stage Y", "Stage Z", "Omega", "Path 1", "Path 2", "UAmp1", "UAmp2"]
PREDICTION_CSV_HEADERS = ["label", "model_x", "model_y", "model_z", "stage_x", "stage_y", "stage_z", "omega", "path_1", "path_2", "uamp1", "uamp2"]
PREDICTION_OMEGA_COLUMN = 7
PREDICTION_PATH_COLUMNS = (8, 9)
PREDICTION_UAMP_COLUMNS = (10, 11)
PREDICTION_READ_ONLY_COLUMNS = frozenset(range(7, 12))


def load_prediction_csv_rows(path: Path, format_numeric=str, *, include_target=False):
    rows = []
    result_targets = set()
    with path.open('r', newline='', encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"{path.name} does not contain a CSV header.")
        fields = {key.strip().lower().replace(' ', '_'): key for key in reader.fieldnames}
        missing = [key for key in ('model_x','model_y','model_z') if key not in fields]
        if missing:
            raise ValueError(f"{path.name} is missing required columns: {', '.join(missing)}")
        for index, source in enumerate(reader, 2):
            def text(key):
                return (source.get(fields.get(key), '') or '').strip()
            def numeric(key, required=False):
                value = text(key)
                if not value:
                    if required:
                        raise ValueError(f"Row {index} is missing {key}.")
                    return ''
                if key in ('uamp1','uamp2') and value.upper() == 'N/A':
                    return 'N/A'
                try:
                    number = float(value)
                except ValueError as exc:
                    raise ValueError(f"Row {index}: {key} is not numeric.") from exc
                if not math.isfinite(number):
                    raise ValueError(f"Row {index}: {key} must be finite.")
                if key.startswith('path_') and number < 0 or key.startswith('uamp') and number <= 0:
                    raise ValueError(f"Row {index}: invalid {key}.")
                if key == 'omega':
                    number = normalise_omega(number)
                return format_exposure_uamp(number) if key in ("uamp1", "uamp2") else format_numeric(number)
            row = [text('label') or f'G{index-1}', *(numeric(key, True) for key in ('model_x','model_y','model_z'))]
            # Legacy CSV files lack an orientation for their generated values.
            # Keep model inputs and require regeneration rather than guess it.
            generated = [numeric(key) for key in PREDICTION_CSV_HEADERS[4:]] if text('omega') else [''] * 8
            if text('omega'):
                target = text('optimisation_target') or 'both'
                if target not in ('both', 'path1', 'path2'):
                    raise ValueError(f"Row {index}: unsupported optimisation target.")
                result_targets.add(target)
                if target == 'path1':
                    generated[-1] = 'N/A'
                elif target == 'path2':
                    generated[-2] = 'N/A'
            rows.append(tuple(row + generated))
    if len(result_targets) > 1:
        raise ValueError("Prediction CSV contains mixed optimisation targets. Import one target at a time or regenerate a single scan plan.")
    target = next(iter(result_targets), None)
    return (rows, target) if include_target else rows


def migrate_project_prediction_rows(rows, saved_omega):
    restored = []
    for source in rows:
        row = dict(source)
        if row.get('Omega') in (None, '') and any(row.get(key) not in (None, '') for key in ('Stage X','Stage Y','Stage Z')):
            row['Omega'] = normalise_omega(saved_omega)
        restored.append(row)
    return restored

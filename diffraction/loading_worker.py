"""Load spectra off the UI thread, stopping between files."""
from __future__ import annotations

from pathlib import Path
import threading

from PyQt5.QtCore import QObject, pyqtSignal

from .importers import load_focused_spectrum
from .normalization import apply_vanadium_normalization
from .raw_workflow import analyze_sample_nexus


class SpectrumLoadWorker(QObject):
    # Each result is delivered to the UI in file order before progress advances.
    file_loaded = pyqtSignal(object)
    file_failed = pyqtSignal(str)
    progress = pyqtSignal(int, int)
    finished = pyqtSignal(bool)

    def __init__(self, paths, raw_calibration, normalization_calibration, vanadium, cancel_event: threading.Event):
        super().__init__()
        self.paths = tuple(Path(p) for p in paths)
        self.raw_calibration = raw_calibration
        self.normalization_calibration = normalization_calibration
        self.vanadium = vanadium
        self.cancel_event = cancel_event

    def run(self):
        try:
            for completed, path in enumerate(self.paths, 1):
                if self.cancel_event.is_set():
                    break
                try:
                    if path.suffix.lower() == '.nxs':
                        if self.raw_calibration is None:
                            raise ValueError('Load a compatible calibration JSON before analysing NeXus data.')
                        spectra = analyze_sample_nexus(path, self.raw_calibration)
                        entries = []
                        for spectrum in spectra:
                            warning = None
                            if spectrum.metadata.get("calibration_extrapolated"):
                                low, high = spectrum.metadata["calibration_accepted_peak_range_us"]
                                warning = (
                                    f"{path.name}, bank {spectrum.bank_number}: calibration extrapolates beyond "
                                    f"accepted CeO2 peaks ({low:.1f}–{high:.1f} µs)."
                                )
                            entries.append((spectrum, None, warning))
                    else:
                        spectrum = load_focused_spectrum(path)
                        result, warning = None, None
                        if self.normalization_calibration is not None and self.vanadium is not None:
                            try:
                                result = apply_vanadium_normalization(spectrum, self.vanadium, self.normalization_calibration)
                            except Exception as exc:
                                warning = f'Auto-correction failed for {path.name}: {exc}'
                        entries = [(spectrum, result, warning)]
                    self.file_loaded.emit(entries)
                except Exception as exc:
                    self.file_failed.emit(f'Failed to load {path.name}: {exc}')
                self.progress.emit(completed, len(self.paths))
        finally:
            self.finished.emit(self.cancel_event.is_set())


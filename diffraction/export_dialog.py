"""Standalone NeXus spectrum export dialog, independent of fitting state."""
from __future__ import annotations

import threading
from pathlib import Path

from PyQt5.QtCore import QObject, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton,
    QRadioButton, QSpinBox, QTextEdit, QVBoxLayout, QWidget,
)

from .raw_workflow import load_raw_calibration_bundle
from .spectrum_export import ExportOptions, export_nexus_files, output_paths


def inspect_inputs(paths: list[Path], period: int) -> list[dict]:
    """Read only header datasets, not detector counts, for the coverage selector."""
    import h5py
    import numpy as np
    summaries = []
    for path in paths:
        try:
            with h5py.File(path, "r") as handle:
                root = handle["raw_data_1"]
                counts = root["detector_1/counts"]
                if counts.ndim != 3 or period >= counts.shape[0]:
                    raise ValueError(f"Period {period + 1} is unavailable")
                edges = np.asarray(root["detector_1/time_of_flight"], dtype=float)
                if edges.ndim != 1 or edges.size != counts.shape[2]+1 or np.any(np.diff(edges) <= 0):
                    raise ValueError("Invalid TOF bin edges")
                units = root["detector_1/time_of_flight"].attrs.get("units", "")
                if isinstance(units, bytes):
                    units = units.decode()
                if str(units).lower() not in ("microsecond", "microseconds", "us", "µs"):
                    raise ValueError("Unsupported TOF units")
                summaries.append({"path": str(path), "range": (float(edges[0]), float(edges[-1]))})
        except Exception as exc:
            summaries.append({"path": str(path), "error": str(exc)})
    return summaries


class ExportWorker(QObject):
    finished = pyqtSignal(object)
    progress = pyqtSignal(int, int, str)

    def __init__(self, job, stop):
        super().__init__()
        self.job, self.stop = job, stop

    def run(self):
        try:
            if self.job[0] == "inspect":
                result = inspect_inputs(*self.job[1:])
            else:
                result = export_nexus_files(*self.job[1:], progress=self.progress.emit, cancelled=self.stop.is_set)
        except Exception as exc:
            result = {"error": str(exc)}
        self.finished.emit(result)


class ExportNexusDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export NeXus Data")
        self.resize(900, 640)
        self.paths = []
        self.bundle = None
        self._thread = None
        self._worker = None
        self._stop = threading.Event()
        self.summaries = []
        layout = QVBoxLayout(self)
        self.controls = QWidget()
        form = QFormLayout(self.controls)

        self.files_edit = QLineEdit()
        self.files_edit.setReadOnly(True)
        choose = QPushButton("Choose files…")
        choose.clicked.connect(self.choose_files)
        form.addRow("NeXus files", self._row(self.files_edit, choose))
        self.folder_edit = QLineEdit()
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.choose_folder)
        form.addRow("Output folder", self._row(self.folder_edit, browse))

        self.format_combo = QComboBox()
        self.format_combo.addItem("CSV (.csv, comma-separated)", ",")
        self.format_combo.addItem("Tab-separated TXT (.txt, no commas)", "\t")
        self.bank1 = QCheckBox("Bank 1")
        self.bank2 = QCheckBox("Bank 2")
        self.bank1.setChecked(True)
        self.bank2.setChecked(True)
        self.period_spin = QSpinBox()
        self.period_spin.setRange(1, 100000)
        self.period_spin.setToolTip("Export this period from each input file. Periods are never summed.")
        form.addRow("Format / banks", self._row(self.format_combo, self.bank1, self.bank2, QLabel("Period"), self.period_spin))

        intensity_box = QGroupBox("Intensity")
        intensity_layout = QVBoxLayout(intensity_box)
        self.counts_radio = QRadioButton("Focused counts")
        self.corrected_radio = QRadioButton("Reference-corrected intensity")
        self.counts_radio.setChecked(True)
        intensity_layout.addWidget(self._row(self.counts_radio, self.corrected_radio))
        intensity_layout.addWidget(QLabel("Reference correction requires a calibration file. Errors are propagated standard uncertainties."))
        form.addRow(intensity_box)

        calibration_box = QGroupBox("Calibration (optional)")
        calibration_layout = QVBoxLayout(calibration_box)
        self.include_calibration = QCheckBox("Include calibration")
        calibration_layout.addWidget(self.include_calibration)
        self.calibration_edit = QLineEdit()
        self.calibration_edit.setReadOnly(True)
        self.calibration_edit.setPlaceholderText("Select calibration JSON…")
        self.calibration_browse = QPushButton("Browse…")
        self.calibration_browse.clicked.connect(self.choose_calibration)
        self.calibration_clear = QPushButton("Clear")
        self.calibration_clear.clicked.connect(self.clear_calibration)
        calibration_layout.addWidget(self._row(self.calibration_edit, self.calibration_browse, self.calibration_clear))
        self.calibration_hint = QLabel("Enable calibration to include d-spacing.")
        self.calibration_hint.setWordWrap(True)
        calibration_layout.addWidget(self.calibration_hint)
        form.addRow(calibration_box)

        self.coverage_source = QComboBox()
        self.coverage_bank = QComboBox()
        self.coverage_bank.addItems(["Bank 1", "Bank 2"])
        form.addRow("Coverage for", self._row(self.coverage_source, self.coverage_bank))
        self.coverage_label = QLabel()
        self.coverage_label.setWordWrap(True)
        form.addRow(self.coverage_label)
        self.extrapolate = QCheckBox("Extrapolate d-spacing outside the calibration usable range")
        form.addRow(self.extrapolate)
        self.columns_label = QLabel()
        form.addRow(self.columns_label)
        form.addRow(QLabel("Rows containing NaN or infinite values in any exported column are omitted."))
        form.addRow(QLabel("One file per source and bank, e.g. ENGINX800001_bank1.csv, plus a JSON metadata file."))
        layout.addWidget(self.controls)
        self.progress_bar = QProgressBar()
        layout.addWidget(self.progress_bar)
        self.status = QTextEdit()
        self.status.setReadOnly(True)
        self.status.setMaximumHeight(90)
        layout.addWidget(self.status)
        self.cancel_button = QPushButton("Cancel")
        self.export_button = QPushButton("Export")
        self.summary_label = QLabel()
        self.cancel_button.clicked.connect(self.reject)
        self.export_button.clicked.connect(self.start_export)
        layout.addWidget(self._row(self.summary_label, self.cancel_button, self.export_button))

        self.include_calibration.toggled.connect(self._calibration_toggled)
        self.coverage_source.currentIndexChanged.connect(self._refresh_coverage)
        self.coverage_bank.currentIndexChanged.connect(self._refresh_coverage)
        self.period_spin.valueChanged.connect(self.inspect_files)
        self.bank1.toggled.connect(self._refresh_summary)
        self.bank2.toggled.connect(self._refresh_summary)
        self._calibration_toggled(False)
        self._refresh_summary()
        for label in self.findChildren(QLabel):
            label.setWordWrap(True)

    def _refresh_summary(self, *_args):
        banks = int(self.bank1.isChecked()) + int(self.bank2.isChecked())
        self.summary_label.setText(f"{len(self.paths)} input files · {banks} banks · {len(self.paths)*banks} output files")

    @staticmethod
    def _row(*widgets):
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        for item in widgets:
            layout.addWidget(item)
        return widget

    def choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose NeXus files", "", "NeXus files (*.nxs)")
        if paths:
            self.paths = [Path(p) for p in paths]
            self.files_edit.setText(f"{len(paths)} files selected")
            self.files_edit.setToolTip("\n".join(paths))
            self._refresh_summary()
            self.inspect_files()

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose output folder", self.folder_edit.text())
        if folder:
            self.folder_edit.setText(folder)

    def choose_calibration(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose calibration", "", "Calibration JSON (*.json)")
        if not path:
            return
        self.clear_calibration()
        try:
            self.bundle = load_raw_calibration_bundle(path)
            self.calibration_edit.setText(path)
        except Exception as exc:
            self.status.setPlainText(f"Calibration could not be loaded: {exc}")
        self._refresh_calibration()

    def clear_calibration(self):
        self.bundle = None
        self.calibration_edit.clear()
        self.extrapolate.setChecked(False)
        self.counts_radio.setChecked(True)
        self._refresh_calibration()

    def _calibration_toggled(self, checked):
        if not checked:
            self.clear_calibration()
        self._refresh_calibration()

    def _refresh_calibration(self):
        enabled = self.include_calibration.isChecked()
        for control in (self.calibration_edit, self.calibration_browse, self.calibration_clear):
            control.setEnabled(enabled)
        loaded = enabled and self.bundle is not None
        self.corrected_radio.setEnabled(loaded)
        self.extrapolate.setEnabled(loaded)
        self.columns_label.setText("Columns: TOF, d-spacing, intensity, intensity error" if loaded else "Columns: TOF, intensity, intensity error")
        self.calibration_hint.setText("Bundle usable range is CeO2 data coverage, not independently validated peak-fit coverage." if loaded else "Enable calibration and select a JSON file to include d-spacing.")
        self._refresh_coverage()

    def _refresh_coverage(self, *_args):
        index = self.coverage_source.currentIndex()
        sample = "—"
        if 0 <= index < len(self.summaries):
            entry = self.summaries[index]
            sample = entry.get("error", "") or f"{entry['range'][0]:,.0f}–{entry['range'][1]:,.0f} µs"
        calibration, reference = "—", "—"
        if self.bundle is not None:
            import numpy as np
            try:
                record = self.bundle.bank(self.coverage_bank.currentIndex()+1)
                calibration = f"{record.usable_tof_range_us[0]:,.0f}–{record.usable_tof_range_us[1]:,.0f} µs (bundle usable coverage)"
                valid = np.asarray(record.response_valid_mask) & (np.asarray(record.response_coverage_fraction) >= 1-1e-10)
                indices = np.flatnonzero(valid)
                if indices.size:
                    edges = record.response_bin_edges_us
                    reference = f"{edges[indices[0]]:,.0f}–{edges[indices[-1]+1]:,.0f} µs (may contain masked gaps)"
            except ValueError as exc:
                calibration = str(exc)
        self.coverage_label.setText(f"Sample TOF range: {sample}\nCalibration range: {calibration}\nReference coverage: {reference}")

    def inspect_files(self, *_args):
        if self.paths and self._thread is None:
            self._start_job(("inspect", list(self.paths), self.period_spin.value()-1))

    def _start_job(self, job):
        self._stop.clear()
        self.controls.setEnabled(False)
        self.export_button.setEnabled(False)
        self.progress_bar.setRange(0, 0)
        self._thread = QThread(self)
        self._worker = ExportWorker(job, self._stop)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._progress)
        self._worker.finished.connect(lambda result: self._finished(job[0], result))
        self._worker.finished.connect(self._thread.quit)
        self._worker.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.finished.connect(self._thread_finished)
        self._thread.start()

    def _progress(self, completed, total, name):
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(completed)
        self.status.setPlainText(f"Exporting {completed}/{total}: {name}")

    def _finished(self, kind, result):
        if isinstance(result, dict) and "error" in result:
            self.status.setPlainText(result["error"])
        elif kind == "inspect":
            self.summaries = result
            self.coverage_source.blockSignals(True)
            self.coverage_source.clear()
            for item in result:
                self.coverage_source.addItem(Path(item["path"]).name)
            self.coverage_source.blockSignals(False)
            self._refresh_coverage()
            self.status.setPlainText("\n".join(f"{Path(x['path']).name}: {x['error']}" for x in result if "error" in x))
        else:
            lines = [f"Saved {len(result['saved'])} data file(s), each with JSON metadata."]
            lines += result["saved"] + result["failures"]
            if result["cancelled"]:
                lines.append("Export cancelled. Completed files are retained.")
            self.status.setPlainText("\n".join(lines))

    def _thread_finished(self):
        self._thread = self._worker = None
        self.controls.setEnabled(True)
        self.export_button.setEnabled(True)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self._refresh_calibration()

    def start_export(self):
        try:
            if self.include_calibration.isChecked() and self.bundle is None:
                raise ValueError("Choose a valid calibration JSON or uncheck Include calibration.")
            options = ExportOptions(
                banks=tuple(b for b, control in ((1, self.bank1), (2, self.bank2)) if control.isChecked()),
                delimiter=self.format_combo.currentData(), period_index=self.period_spin.value()-1,
                corrected=self.corrected_radio.isChecked(), extrapolate=self.extrapolate.isChecked(),
            )
            options.validate(self.bundle)
            folder = Path(self.folder_edit.text())
            if not self.folder_edit.text().strip():
                raise ValueError("Choose an output folder.")
            plan = output_paths(self.paths, folder, options)
            self.status.setPlainText(f"Exporting {len(plan)} bank spectra…")
            self._start_job(("export", list(self.paths), folder, options, self.bundle))
        except Exception as exc:
            self.status.setPlainText(str(exc))

    def reject(self):
        if self._thread is not None:
            self._stop.set()
            self.status.setPlainText("Stopping after the current read/focusing operation…")
            return
        super().reject()

    def closeEvent(self, event):
        if self._thread is not None:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)

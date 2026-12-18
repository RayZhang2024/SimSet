"""Manual groups for raw NeXus summation."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QFileDialog, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .nexus_sum import inspect_source, sum_nexus_runs, validate_groups


@dataclass
class SumGroup:
    name: str
    paths: list[Path] = field(default_factory=list)
    status: str = "Add files"


class _Task(QThread):
    progress = pyqtSignal(str)

    def __init__(self, operation, parent):
        super().__init__(parent)
        self.operation = operation
        self.outcome = (None, "Operation did not complete.")

    def run(self):
        try:
            value = self.operation(self.progress.emit)
            self.outcome = (value, None)
        except Exception as exc:
            self.outcome = (None, str(exc))


class NexusSumDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Sum NeXus Runs")
        self.resize(1000, 720)
        self.groups: list[SumGroup] = []
        self.sources = {}
        self.source_errors = {}
        self._task = None
        self.saved_paths: list[Path] = []
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Create a group for each set of repeated measurements."))
        folder = QHBoxLayout()
        folder.addWidget(QLabel("Output folder"))
        self.folder_edit = QLineEdit()
        self.folder_edit.textChanged.connect(self._update_save)
        folder.addWidget(self.folder_edit, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse_folder)
        folder.addWidget(browse)
        layout.addLayout(folder)
        layout.addWidget(QLabel("All combined .nxs files will be saved in this folder."))
        self.group_table = QTableWidget(0, 4)
        self.group_table.setHorizontalHeaderLabels(["Output file name", "NeXus files", "Total charge (µAh)", "Status"])
        self.group_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.group_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.group_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.group_table.itemSelectionChanged.connect(self._show_files)
        self.group_table.itemChanged.connect(self._name_changed)
        layout.addWidget(self.group_table, 2)
        buttons = QHBoxLayout()
        self.mutation_buttons = [browse]
        for label, callback in (("Add group", self.add_group), ("Remove group", self.remove_group), ("Duplicate group", self.duplicate_group)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            buttons.addWidget(button)
            self.mutation_buttons.append(button)
        buttons.addStretch()
        layout.addLayout(buttons)
        self.files_title = QLabel("Files in selected group")
        layout.addWidget(self.files_title)
        self.file_table = QTableWidget(0, 2)
        self.file_table.setHorizontalHeaderLabels(["File", "Charge (µAh)"])
        self.file_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.file_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.file_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.file_table, 2)
        files_buttons = QHBoxLayout()
        for label, callback in (("Add files…", self.choose_files), ("Remove file", self.remove_files)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            files_buttons.addWidget(button)
            self.mutation_buttons.append(button)
        files_buttons.addStretch()
        layout.addLayout(files_buttons)
        self.confirm = QCheckBox("I confirm the runs in each group have the same sample position and conditions.")
        self.confirm.toggled.connect(self._update_save)
        layout.addWidget(self.confirm)
        note = QLabel("Raw counts and proton charges are summed.\nOutputs retain detector data and geometry; monitor data and experimental logs are omitted.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.validation_message = QLabel()
        self.validation_message.setWordWrap(True)
        layout.addWidget(self.validation_message)
        footer = QHBoxLayout()
        self.summary = QLabel()
        footer.addWidget(self.summary, 1)
        self.cancel_button = QPushButton("Close")
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)
        self.save_button = QPushButton("Sum and save")
        self.save_button.clicked.connect(self.save_groups)
        footer.addWidget(self.save_button)
        layout.addLayout(footer)
        self.add_group()

    def _next_name(self):
        names = {g.name.casefold() for g in self.groups}
        number = 800001
        while f"ENGINX{number}.nxs".casefold() in names:
            number += 1
        return f"ENGINX{number}.nxs"

    def add_group(self):
        self.groups.append(SumGroup(self._next_name()))
        self._refresh(len(self.groups) - 1)

    def remove_group(self):
        row = self.group_table.currentRow()
        if row >= 0:
            self.groups.pop(row)
            self._refresh(min(row, len(self.groups) - 1))

    def duplicate_group(self):
        row = self.group_table.currentRow()
        if row >= 0:
            self.groups.append(SumGroup(self._next_name(), list(self.groups[row].paths), "Ready to check"))
            self._refresh(len(self.groups) - 1)

    def _browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Output folder", self.folder_edit.text())
        if folder:
            self.folder_edit.setText(folder)

    def _name_changed(self, item):
        if item.column() == 0:
            self.groups[item.row()].name = item.text()
            self._show_files()
            self._update_save()

    def _refresh(self, selected=None):
        from PyQt5.QtCore import Qt
        row = self.group_table.currentRow() if selected is None else selected
        self.group_table.blockSignals(True)
        self.group_table.setRowCount(len(self.groups))
        for index, group in enumerate(self.groups):
            charge = sum(sum(self.sources[p].charges) for p in group.paths if p in self.sources)
            for col, value in enumerate((group.name, f"{len(group.paths)} files", f"{charge:.4g}", group.status)):
                item = QTableWidgetItem(value)
                if col:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.group_table.setItem(index, col, item)
            choose = QPushButton(f"{len(group.paths)} files · Choose…")
            choose.clicked.connect(lambda _checked=False, group_row=index: self._choose_group_files(group_row))
            self.group_table.setCellWidget(index, 1, choose)
        self.group_table.blockSignals(False)
        if row >= 0:
            self.group_table.selectRow(row)
        self._show_files()
        self._update_save()

    def _show_files(self):
        row = self.group_table.currentRow()
        group = self.groups[row] if 0 <= row < len(self.groups) else None
        self.files_title.setText(f"Files in {group.name}" if group else "Files in selected group")
        self.file_table.setRowCount(len(group.paths) if group else 0)
        if group:
            for index, path in enumerate(group.paths):
                item = QTableWidgetItem(path.name)
                item.setToolTip(str(path))
                self.file_table.setItem(index, 0, item)
                charge = f"{sum(self.sources[path].charges):.4g}" if path in self.sources else self.source_errors.get(path, "Checking…")
                self.file_table.setItem(index, 1, QTableWidgetItem(charge))

    def choose_files(self):
        row = self.group_table.currentRow()
        if row < 0:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "Add NeXus files", "", "NeXus files (*.nxs)")
        if paths:
            self.add_files(row, [Path(p).resolve() for p in paths])

    def _choose_group_files(self, row):
        self.group_table.selectRow(row)
        self.choose_files()

    def add_files(self, row, paths):
        group = self.groups[row]
        known = {str(p).casefold() for p in group.paths}
        for path in paths:
            if str(path).casefold() not in known:
                group.paths.append(path)
                known.add(str(path).casefold())
        group.status = "Checking files"
        self._refresh(row)

        def inspect(notify):
            results = {}
            for position, path in enumerate(group.paths, start=1):
                notify(f"Checking {position}/{len(group.paths)}: {path.name}")
                try:
                    results[path] = (inspect_source(path), None)
                except Exception as exc:
                    results[path] = (None, str(exc))
            return results

        def finished(results):
            for path, (source, error) in results.items():
                if source:
                    self.sources[path] = source
                    self.source_errors.pop(path, None)
                else:
                    self.sources.pop(path, None)
                    self.source_errors[path] = error
            errors = [(p, self.source_errors[p]) for p in group.paths if p in self.source_errors]
            group.status = "Invalid file" if errors else "Files checked"
            self._refresh(row)
            if errors:
                self.message.setText("\n".join(f"{p.name}: {error}" for p, error in errors))
            else:
                self.message.setText(f"Checked {len(results)} files. File inspection complete.")

        self._run(inspect, finished)

    def remove_files(self):
        row = self.group_table.currentRow()
        if row >= 0:
            group = self.groups[row]
            for index in sorted({i.row() for i in self.file_table.selectedIndexes()}, reverse=True):
                group.paths.pop(index)
            group.status = "Ready to check" if len(group.paths) >= 2 else "Add files"
            self._refresh(row)

    def _update_save(self):
        if not hasattr(self, "save_button"):
            return
        error = ""
        try:
            validate_groups(self.folder_edit.text(), [(g.name, g.paths) for g in self.groups])
            for group in self.groups:
                for path in group.paths:
                    if path in self.source_errors:
                        raise ValueError(f"{path.name}: {self.source_errors[path]}")
                    if path not in self.sources:
                        raise ValueError(f"{path.name}: file has not been checked.")
        except (ValueError, OSError) as exc:
            error = str(exc)
        self.save_button.setEnabled(not error and self.confirm.isChecked() and self._task is None)
        self.save_button.setToolTip(error or "")
        reason = error or ("Confirm that the files represent the same measurement conditions." if not self.confirm.isChecked() else "Ready to sum and save.")
        self.validation_message.setText("Checking files or saving…" if self._task is not None else reason)
        self.summary.setText(f"{len(self.groups)} groups • {sum(len(g.paths) for g in self.groups)} file entries • {len(self.groups)} output files")

    def _run(self, operation, callback):
        self._task = _Task(operation, self)
        self._task.progress.connect(self.message.setText)

        def finished():
            task = self._task
            self._task = None
            for widget in [*self.mutation_buttons, self.group_table, self.folder_edit, self.confirm, self.cancel_button]:
                widget.setEnabled(True)
            task.deleteLater()
            value, error = task.outcome
            try:
                if error:
                    self.message.setText(error)
                else:
                    callback(value)
            except Exception as exc:
                self.message.setText(f"Could not update the dialog: {exc}")
            finally:
                self._update_save()

        self._task.finished.connect(finished)
        for widget in [*self.mutation_buttons, self.group_table, self.folder_edit, self.confirm, self.cancel_button, self.save_button]:
            widget.setEnabled(False)
        self._update_save()
        self._task.start()

    def save_groups(self):
        if not self.save_button.isEnabled():
            return
        folder = Path(self.folder_edit.text()).resolve()
        groups = [(g.name, list(g.paths)) for g in self.groups]
        try:
            validate_groups(folder, groups)
        except (ValueError, OSError) as exc:
            self.message.setText(str(exc))
            self._update_save()
            return

        def save(notify):
            results = []
            for name, paths in groups:
                try:
                    path = sum_nexus_runs(paths, folder / name, notify)
                    results.append((path, None))
                except Exception as exc:
                    results.append((folder / name, str(exc)))
            return results

        def finished(results):
            lines = []
            for group, (path, error) in zip(self.groups, results):
                group.status = f"Failed: {error}" if error else "Saved"
                if not error:
                    self.saved_paths.append(path)
                lines.append(f"{path.name}: {error or 'Saved'}")
            self._refresh()
            self.message.setText("\n".join(lines))

        self._run(save, finished)

    def reject(self):
        if self._task is None:
            super().reject()

    def closeEvent(self, event):
        if self._task is not None:
            event.ignore()
        else:
            super().closeEvent(event)

"""Spreadsheet entry for manual NeXus summation."""
from __future__ import annotations

import csv
from io import StringIO
from pathlib import Path

from PyQt5 import sip
from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import QColor, QKeySequence
from PyQt5.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .nexus_sum import sum_nexus_runs
from .nexus_sum_plan import validate_rows


class RunGrid(QTableWidget):
    edited = pyqtSignal()

    def __init__(self):
        super().__init__(7, 6)
        self.verticalHeader().setDefaultSectionSize(27)
        self.horizontalHeader().setDefaultSectionSize(145)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.setColumnWidth(0, 180)
        self._headers()
        self.setCurrentCell(0, 0)
        self.itemChanged.connect(lambda _: self.edited.emit())

    @property
    def status(self):
        return self.columnCount() - 1

    def _headers(self):
        self.setHorizontalHeaderLabels(
            ["Output file name"] + [f"Dataset {i}" for i in range(1, self.status)] + ["Status"])
        self.setColumnWidth(self.status, 185)
        for i in range(self.rowCount()):
            item = QTableWidgetItem()
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.setItem(i, self.status, item)

    def value(self, row, col):
        item = self.item(row, col)
        return item.text().strip() if item else ""

    def rows(self):
        result = {}
        for row in range(self.rowCount()):
            values = tuple(self.value(row, col) for col in range(self.status))
            if any(values):
                result[row] = values[:max(i for i, value in enumerate(values) if value) + 1]
        return result

    def change(self, operation):
        previous = self.blockSignals(True)
        try:
            operation()
            self._headers()
        finally:
            self.blockSignals(previous)
        self.edited.emit()

    def add_column(self):
        self.insertColumn(self.status)

    def remove_columns(self):
        for col in sorted({i.column() for i in self.selectedIndexes()}, reverse=True):
            if 0 < col < self.status and self.status > 3:
                self.removeColumn(col)

    def remove_rows(self):
        for row in sorted({i.row() for i in self.selectedIndexes()}, reverse=True):
            self.removeRow(row)
        if not self.rowCount():
            self.setRowCount(1)

    def paste(self, text):
        start = max(0, self.currentColumn())
        row = max(0, self.currentRow())
        if start == self.status or not text:
            return
        lines = list(csv.reader(StringIO(text, newline=""), delimiter="\t"))
        if not lines:
            return

        def insert():
            self.setRowCount(max(self.rowCount(), row + len(lines)))
            while self.status < start + max(map(len, lines)):
                self.add_column()
            for offset, fields in enumerate(lines):
                for col, value in enumerate(fields or [""], start):
                    self.setItem(row + offset, col, QTableWidgetItem(value.strip()))

        self.change(insert)

    def copy(self):
        cells = {(i.row(), i.column()) for i in self.selectedIndexes() if i.column() < self.status}
        if not cells:
            return
        rows, cols = zip(*cells)
        output = StringIO()
        writer = csv.writer(output, delimiter="\t")
        for row in range(min(rows), max(rows) + 1):
            writer.writerow([self.value(row, col) if (row, col) in cells else ""
                             for col in range(min(cols), max(cols) + 1)])
        QApplication.clipboard().setText(output.getvalue())

    def delete_cells(self):
        for i in self.selectedIndexes():
            if i.column() < self.status:
                self.takeItem(i.row(), i.column())

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Paste):
            self.paste(QApplication.clipboard().text())
        elif event.matches(QKeySequence.Copy):
            self.copy()
        elif event.matches(QKeySequence.SelectAll):
            self.selectAll()
        elif event.key() == Qt.Key_Delete:
            self.change(self.delete_cells)
        else:
            super().keyPressEvent(event)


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
        self.resize(1030, 520)
        self._task = None
        self.saved_paths: list[Path] = []
        self._saved = set()
        self._checked = {}
        self._revision = 0
        self._errors = []
        layout = QVBoxLayout(self)
        self.source_edit = QLineEdit()
        self.folder_edit = QLineEdit()
        self.controls = [self.source_edit, self.folder_edit]
        for label, edit in (("Source folder", self.source_edit), ("Output folder", self.folder_edit)):
            line = QHBoxLayout()
            title = QLabel(label)
            title.setMinimumWidth(105)
            line.addWidget(title)
            line.addWidget(edit, 1)
            browse = QPushButton("Browse…")
            browse.clicked.connect(lambda _, e=edit: self.browse(e))
            edit.textChanged.connect(self.invalidate)
            line.addWidget(browse)
            self.controls.append(browse)
            layout.addLayout(line)
        layout.addWidget(QLabel("Paste from Excel (Ctrl+V) without headers. Enter file names without .nxs "
                                "or numeric source runs. Each row creates one summed file."))
        table = self.group_table = RunGrid()
        table.edited.connect(self.invalidate)
        self.controls.append(table)
        toolbar = QHBoxLayout()
        for label, action in (
            ("Add row", lambda: table.insertRow(table.rowCount())),
            ("Remove rows", table.remove_rows), ("Add column", table.add_column),
            ("Remove columns", table.remove_columns), ("Clear table", table.clearContents),
        ):
            button = QPushButton(label)
            button.clicked.connect(lambda _, op=action: table.change(op))
            toolbar.addWidget(button)
            self.controls.append(button)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        layout.addWidget(table, 1)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        footer = QHBoxLayout()
        self.summary = QLabel()
        footer.addWidget(self.summary, 1)
        self.validate_button = QPushButton("Validate")
        self.validate_button.clicked.connect(self.validate)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        self.controls.extend([self.validate_button, self.close_button])
        self.save_button = QPushButton("Sum and save")
        self.save_button.clicked.connect(self.save_groups)
        for button in (self.validate_button, self.close_button, self.save_button):
            footer.addWidget(button)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        layout.addLayout(footer)
        self.invalidate()

    def browse(self, edit):
        folder = QFileDialog.getExistingDirectory(self, "Select folder", edit.text())
        if folder:
            edit.setText(folder)

    def _snapshot(self):
        return self.source_edit.text().strip(), self.folder_edit.text().strip(), self.group_table.rows()

    def invalidate(self):
        self._revision += 1
        self._checked = {}
        self.message.setText("Validate the table before saving.")
        self._render()

    def _render(self):
        src, out, rows = self._snapshot()
        table = self.group_table
        pending = ready = 0
        previous = table.blockSignals(True)
        try:
            for item in self._errors:
                if not sip.isdeleted(item):
                    item.setData(Qt.BackgroundRole, None)
                    item.setToolTip("")
            self._errors.clear()
            for row in range(table.rowCount()):
                status = table.item(row, table.status)
                state = ""
                if row in rows:
                    if (src, out, rows[row]) in self._saved:
                        state = "Saved"
                    else:
                        pending += 1
                        state = "Needs validation"
                        plan = self._checked.get(row)
                        if plan and plan.errors:
                            state = " • ".join(dict.fromkeys(plan.errors.values()))
                            for col, error in plan.errors.items():
                                cell = table.item(row, col)
                                if cell is None:
                                    cell = QTableWidgetItem()
                                    table.setItem(row, col, cell)
                                cell.setBackground(QColor("#ffdede"))
                                cell.setToolTip(error)
                                self._errors.append(cell)
                        elif plan:
                            state = "Ready"
                            ready += 1
                status.setText(state)
                status.setToolTip(state)
                status.setForeground(QColor("#16703c" if state in ("Ready", "Saved") else "#333333"))
        finally:
            table.blockSignals(previous)
        entries = sum(sum(bool(v) for v in row[1:]) for row in rows.values())
        self.summary.setText(f"{len(rows)} summations • {entries} source entries • {ready} ready")
        self.save_button.setEnabled(self._task is None and pending > 0 and pending == ready)
        self.validate_button.setEnabled(self._task is None and pending > 0)

    def validate(self):
        src, out, rows = self._snapshot()
        pending = {i: cells for i, cells in rows.items() if (src, out, cells) not in self._saved}
        self._checked = {}
        self._run(lambda notify: validate_rows(src, out, pending, notify), "Validating…")

    def save_groups(self):
        if not self.save_button.isEnabled():
            return
        plans = self._checked.copy()

        def save(notify):
            for row, plan in plans.items():
                try:
                    sum_nexus_runs(plan.paths, plan.destination,
                                   lambda msg: notify(f"Row {row + 1}: {msg}"))
                except Exception as exc:
                    plan.errors[0] = f"Save failed: {exc}"
            return plans

        self._run(save, "Saving…", saving=True)

    def _run(self, operation, message, saving=False):
        if self._task is not None:
            return
        revision = self._revision
        src, out, rows = self._snapshot()
        task = self._task = _Task(operation, self)
        self.message.setText(message)
        for widget in [*self.controls, self.save_button]:
            widget.setEnabled(False)

        def progress(text):
            if self._task is task and self._revision == revision:
                self.message.setText(text)

        def finished():
            self._task = None
            for widget in self.controls:
                widget.setEnabled(True)
            result, error = task.outcome
            task.deleteLater()
            if saving and result:
                for row, plan in result.items():
                    if not plan.errors:
                        self.saved_paths.append(plan.destination)
                        self._saved.add((src, out, rows[row]))
            if self._revision == revision:
                self._checked = result or {}
                errors = [f"Row {i+1}: {next(iter(plan.errors.values()))}"
                          for i, plan in self._checked.items() if plan.errors]
                if errors:
                    error = f"{len(errors)} row(s) need attention. {errors[0]}"
                self.message.setText(error or ("Summation complete." if saving else "Validation complete. Ready to sum and save."))
            self._render()

        task.progress.connect(progress)
        task.finished.connect(finished)
        task.start()

    def reject(self):
        if self._task is None:
            super().reject()

    def closeEvent(self, event):
        if self._task is None:
            super().closeEvent(event)
        else:
            event.ignore()

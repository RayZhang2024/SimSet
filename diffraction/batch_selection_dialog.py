"""Choose which loaded spectra to include in the next batch fit."""

from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)


class BatchSpectraDialog(QDialog):
    def __init__(self, spectra, selected_indices: set[int], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Batch fitting spectra")
        self.resize(560, 500)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Choose which loaded spectra Fit batch will process."))

        shortcuts = QHBoxLayout()
        for label, bank in (("Bank 1", 1), ("Bank 2", 2)):
            button = QPushButton(label)
            button.clicked.connect(lambda _checked=False, number=bank: self.select_bank(number))
            shortcuts.addWidget(button)
        all_button = QPushButton("Select all")
        all_button.clicked.connect(self.select_all)
        shortcuts.addWidget(all_button)
        clear_button = QPushButton("Clear")
        clear_button.clicked.connect(self.clear_selection)
        shortcuts.addWidget(clear_button)
        layout.addLayout(shortcuts)

        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QAbstractItemView.NoSelection)
        for index, spectrum in enumerate(spectra):
            label = parent._spectrum_label(spectrum) if parent is not None else spectrum.source_path.name
            bank = spectrum.bank_number
            bank_label = f"Bank {bank}" if bank is not None else "Unknown bank"
            item = QListWidgetItem(f"{label}    |    {bank_label}")
            item.setToolTip(str(spectrum.source_path))
            item.setData(Qt.UserRole, index)
            item.setData(Qt.UserRole + 1, bank)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if index in selected_indices else Qt.Unchecked)
            self.list_widget.addItem(item)
        self.list_widget.itemChanged.connect(self._update_count)
        layout.addWidget(self.list_widget)

        self.count_label = QLabel()
        layout.addWidget(self.count_label)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.save_button = buttons.button(QDialogButtonBox.Save)
        self.save_button.setText("Save selection")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._update_count()

    def selected_indices(self) -> set[int]:
        return {
            int(item.data(Qt.UserRole))
            for row in range(self.list_widget.count())
            if (item := self.list_widget.item(row)).checkState() == Qt.Checked
        }

    def _set_checked(self, predicate) -> None:
        self.list_widget.blockSignals(True)
        try:
            for row in range(self.list_widget.count()):
                item = self.list_widget.item(row)
                item.setCheckState(Qt.Checked if predicate(item) else Qt.Unchecked)
        finally:
            self.list_widget.blockSignals(False)
        self._update_count()

    def select_bank(self, bank: int) -> None:
        self._set_checked(lambda item: item.data(Qt.UserRole + 1) == bank)

    def select_all(self) -> None:
        self._set_checked(lambda _item: True)

    def clear_selection(self) -> None:
        self._set_checked(lambda _item: False)

    def _update_count(self, _item=None) -> None:
        count = len(self.selected_indices())
        self.count_label.setText(f"{count} of {self.list_widget.count()} selected")
        self.save_button.setEnabled(count > 0)
        self.save_button.setToolTip("Select at least one spectrum." if count == 0 else "")

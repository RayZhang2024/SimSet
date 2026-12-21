"""UI and state checks for selectable diffraction batch fitting."""

from __future__ import annotations

import os
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QDialog

from diffraction.batch_selection_dialog import BatchSpectraDialog
from diffraction.importers import load_focused_spectrum
from diffraction.models import AXIS_D_SPACING
from diffraction.tab import DiffractionTab


SAMPLE = Path(__file__).resolve().parents[1] / "Hist" / "ENGINX373922_1.his"


class BatchSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tab = DiffractionTab()
        original = load_focused_spectrum(SAMPLE)
        for index, bank in enumerate((1, 2, None, 1)):
            self.tab.add_processed_spectrum(replace(
                original, bank_number=bank, source_path=Path(f"sample_{index}.his")
            ), update=False)

    def tearDown(self):
        self.tab.close()
        self.app.processEvents()

    def test_bank_shortcuts_and_manual_subset(self):
        dialog = BatchSpectraDialog(self.tab.spectra, set(self.tab._selected_batch_indices()), self.tab)
        self.assertEqual(dialog.selected_indices(), {0, 1, 2, 3})
        dialog.select_bank(1)
        self.assertEqual(dialog.selected_indices(), {0, 3})
        dialog.select_bank(2)
        self.assertEqual(dialog.selected_indices(), {1})
        dialog.list_widget.item(2).setCheckState(Qt.Checked)
        self.assertEqual(dialog.selected_indices(), {1, 2})
        self.assertIn("Unknown bank", dialog.list_widget.item(2).text())
        dialog.clear_selection()
        self.assertFalse(dialog.save_button.isEnabled())
        dialog.select_all()
        self.assertTrue(dialog.save_button.isEnabled())
        dialog.close()

    def test_saved_selection_survives_loading_and_removal(self):
        self.tab._batch_selected_indices = {1, 3}
        self.tab.add_processed_spectrum(replace(self.tab.spectra[0], source_path=Path("new.his")), update=False)
        self.assertEqual(self.tab._selected_batch_indices(), [1, 3, 4])
        self.tab.remove_spectrum_indices([0, 2])
        self.assertEqual(self.tab._selected_batch_indices(), [0, 1, 2])
        self.assertEqual([s.source_path.name for s in self.tab.spectra],
                         ["sample_1.his", "sample_3.his", "new.his"])

    def test_cancel_keeps_selection_and_empty_set_blocks_batch(self):
        self.tab._batch_selected_indices = {1}
        dialog = BatchSpectraDialog(self.tab.spectra, {1}, self.tab)
        dialog.select_bank(1)
        dialog.reject()
        self.assertEqual(self.tab._selected_batch_indices(), [1])
        self.tab._batch_selected_indices = set()
        self.tab.fit_batch()
        self.assertIsNone(self.tab._batch_thread)
        self.assertIn("Select at least one", self.tab.status_label.text())

    def test_settings_dialog_commits_only_when_accepted(self):
        self.tab._batch_selected_indices = {0}

        def choose_bank_two(dialog):
            dialog.select_bank(2)
            return QDialog.Accepted

        with patch.object(BatchSpectraDialog, "exec_", choose_bank_two):
            self.tab.open_batch_spectra_dialog()
        self.assertEqual(self.tab._selected_batch_indices(), [1])
        self.assertIn("1 of 4 selected", self.tab.batch_selection_button.toolTip())

        def cancel_after_change(dialog):
            dialog.select_bank(1)
            return QDialog.Rejected

        with patch.object(BatchSpectraDialog, "exec_", cancel_after_change):
            self.tab.open_batch_spectra_dialog()
        self.assertEqual(self.tab._selected_batch_indices(), [1])

    def test_blank_batch_range_uses_first_selected_spectrum(self):
        self.tab.spectra[1] = replace(self.tab.spectra[1], x=self.tab.spectra[1].x + 10000)
        self.tab.spectrum_combo.setCurrentIndex(1)
        self.tab.range_min_edit.clear()
        self.tab.range_max_edit.clear()
        self.tab._batch_selected_indices = {0}
        low, high = self.tab._selected_fit_range(self.tab._selected_batch_indices()[0])
        first_x = self.tab.spectra[0].axis_values(self.tab._selected_axis())
        preview_x = self.tab.spectra[1].axis_values(self.tab._selected_axis())
        self.assertLess(low, float(preview_x.min()))
        self.assertEqual(low, self.tab._default_view_min(first_x, self.tab.spectra[0]))
        self.assertGreaterEqual(high, float(first_x.max()))

    def test_separate_bank_batches_pass_only_selected_original_indices(self):
        self.tab.axis_combo.setCurrentIndex(self.tab.axis_combo.findData(AXIS_D_SPACING))
        self.tab.range_min_edit.setText("1.95")
        self.tab.range_max_edit.setText("2.1")
        self.tab._batch_process_isolation = False
        self.tab.fitting_settings.batch_sequential_initialisation = False
        received = []
        self.tab._append_fit_record = received.append

        with patch("diffraction.tab.fit_spectrum", side_effect=lambda request, **_kwargs: request.spectrum_index):
            for selected in ({0, 3}, {1}):
                self.tab._batch_selected_indices = selected
                self.tab.fit_batch()
                deadline = time.monotonic() + 10
                while self.tab._batch_thread is not None and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.01)
                self.assertIsNone(self.tab._batch_thread)

        self.assertEqual(received, [0, 3, 1])
        self.assertEqual(self.tab.batch_progress.maximum(), 1)


if __name__ == "__main__":
    unittest.main()

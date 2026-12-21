import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication, QFileDialog

from diffraction.tab import DiffractionTab


class CalibrationButtonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_load_rows_and_cancel_preserves_calibration(self):
        tab = DiffractionTab()
        self.addCleanup(tab.close)
        tab.resize(1000, 700)
        tab.show()
        self.app.processEvents()
        panel = tab.controls_panel
        calibration_position = tab.calibration_button.mapTo(panel, tab.calibration_button.rect().topLeft())
        phase_position = tab.phase_button.mapTo(panel, tab.phase_button.rect().topLeft())
        calibration_file_position = tab.calibration_status_edit.mapTo(panel, tab.calibration_status_edit.rect().topLeft())
        phase_value_position = tab.phase_status_edit.mapTo(panel, tab.phase_status_edit.rect().topLeft())
        self.assertEqual(calibration_position.y(), calibration_file_position.y())
        self.assertEqual(phase_position.y(), phase_value_position.y())
        self.assertLess(calibration_position.x(), calibration_file_position.x())
        self.assertLess(phase_position.x(), phase_value_position.x())
        self.assertLess(calibration_position.y(), phase_position.y())
        self.assertTrue(tab.calibration_status_edit.isReadOnly())
        self.assertTrue(tab.phase_status_edit.isReadOnly())

        calibration = object()
        tab.active_raw_calibration = calibration
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")) as dialog:
            tab.calibration_button.click()
        dialog.assert_called_once()
        self.assertIs(tab.active_raw_calibration, calibration)


    def test_loaded_calibration_filename_is_displayed(self):
        from pathlib import Path
        tab = DiffractionTab()
        self.addCleanup(tab.close)
        self.assertEqual(tab.calibration_status_edit.text(), "")
        tab.active_raw_calibration = object()
        tab.active_raw_calibration_path = Path("calibrations/bank.json")
        tab._refresh_status_fields()
        self.assertEqual(tab.calibration_status_edit.text(), "bank.json")
        self.assertEqual(tab.calibration_status_edit.toolTip(), str(tab.active_raw_calibration_path))


if __name__ == "__main__":
    unittest.main()

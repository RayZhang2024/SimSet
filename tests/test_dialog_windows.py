import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import ast
from pathlib import Path
import unittest
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QDialog, QMainWindow, QVBoxLayout
from dialog_windows import fit_dialog, show_tool_dialog


class DialogWindowsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_fits_parent_screen_and_has_native_controls(self):
        parent = QMainWindow()
        parent.show()
        dialog = QDialog(parent)
        QVBoxLayout(dialog)
        fit_dialog(dialog, 10000, 10000)
        screen = QApplication.screenAt(parent.mapToGlobal(parent.rect().center()))
        screen = screen or QApplication.primaryScreen()
        self.assertLessEqual(dialog.width(), screen.availableGeometry().width())
        self.assertLessEqual(dialog.height(), screen.availableGeometry().height())
        self.assertTrue(dialog.windowFlags() & Qt.WindowMaximizeButtonHint)
        parent.close()

    def test_modeless_close_and_reopen(self):
        parent = QMainWindow()
        parent.show()
        for _ in range(2):
            dialog = QDialog(parent)
            show_tool_dialog(dialog, 400, 300)
            self.app.processEvents()
            self.assertFalse(dialog.isModal())
            self.assertTrue(parent.isEnabled())
            dialog.close()
            from PyQt5.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(parent._open_tool_dialogs)
        parent.close()

    def test_stress_plan_uses_prediction_table(self):
        source = Path(__file__).resolve().parents[1] / "gui_app.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        method = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "open_stress_3d_view")
        attrs = {n.attr for n in ast.walk(method) if isinstance(n, ast.Attribute)}
        self.assertIn("prediction_table", attrs)
        self.assertNotIn("measurement_table", attrs)
        self.assertNotIn("measurement_source_text", attrs)


if __name__ == "__main__":
    unittest.main()


import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication, QWidget

from stress_view_3d import Stress3DDialog, read_measurement_points


class StressDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_csv_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "points.csv"
            path.write_text("label,model_x,model_y,model_z,stage_x\nP01,1,2,3,9\n", encoding="utf-8")
            self.assertEqual(read_measurement_points(path), [("P01", "1", "2", "3")])
            path.write_text("label,x,y,z\nP01,1,2,3\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "model_x"):
                read_measurement_points(path)

    def test_column_change_invalidates_results(self):
        class FakePlotter(QWidget):
            def clear(self):
                pass
            def render(self):
                pass
            def close(self):
                return super().close()

        parent = QWidget()
        with patch("stress_view_3d.QtInteractor", lambda *args, **kwargs: FakePlotter()):
            dialog = Stress3DDialog(parent, [(2, "Stress 1"), (3, "Stress 2")],
                                    {2: [("P1", 1)], 3: [("P1", 2)]}, 2,
                                    lambda _: None, initial_points=[("P1", 1, 2, 3)])
            self.assertEqual(dialog.column.currentData(), 2)
            dialog.values = [1]
            dialog.column.setCurrentIndex(1)
            self.assertEqual(len(dialog.values), 0)
            self.assertIn("Update", dialog.status.text())
            dialog.close()
        parent.close()


if __name__ == "__main__":
    unittest.main()

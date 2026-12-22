import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt5.QtWidgets import QApplication, QWidget

from stress_view_3d import Stress3DDialog
from stress_view_geometry import pixel_map
from stress_view_hover import nearest_screen_point, triangle_value


class HoverMathTests(unittest.TestCase):
    def test_triangle_interpolation_in_rotated_plane(self):
        points = np.array([[0, 0, 1], [2, 0, 3], [0, 2, 3]])
        self.assertAlmostEqual(triangle_value(points, [0, 4, 8], [0.5, 0.5, 2]), 3)
        with self.assertRaises(ValueError):
            triangle_value([[0, 0, 0], [1, 0, 0], [2, 0, 0]], [1, 2, 3], [0, 0, 0])

    def test_screen_hit_radius_and_depth(self):
        points = [[10, 10, .8], [10, 10, .2], [40, 40, .4], [10, 10, 2]]
        self.assertEqual(nearest_screen_point(points, 10, 10, 5), 1)
        self.assertIsNone(nearest_screen_point(points, 25, 25, 5))
        self.assertIsNone(nearest_screen_point([], 0, 0, 5))

    def test_pixel_triangles_keep_source_ownership(self):
        xy = np.array([[0, 0], [2, 0], [0, 2], [2, 2]], dtype=float)
        section = np.array([[[-2, -2], [4, -2], [4, 4]], [[-2, -2], [4, 4], [-2, 4]]])
        vertices, faces, values, owners = pixel_map(xy, np.array([10, 20, 30, 40]), section, return_owners=True)
        self.assertEqual(len(faces), len(owners))
        self.assertGreater(len(owners), 0)
        for face, owner in zip(faces, owners):
            np.testing.assert_allclose(values[face], [10, 20, 30, 40][owner])
            centre = vertices[face].mean(axis=0)
            self.assertEqual(np.argmin(np.linalg.norm(xy - centre, axis=1)), owner)


class PlanInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_defaults_and_restore_plan_inputs(self):
        class FakePlotter(QWidget):
            def clear(self):
                pass
            def render(self):
                pass

        points = [("P1", 0, 0, 0)]
        with patch("stress_view_3d.QtInteractor", lambda *args, **kwargs: FakePlotter()):
            dialog = Stress3DDialog(None, [(0, "Stress")], {0: [("P1", 1)]}, 0,
                                   lambda _: None, initial_points=points)
            self.assertEqual(dialog.points, points)
            self.assertIsNot(dialog.points, points)
            dialog.points = [("Other", 1, 2, 3)]
            dialog.points_path.setText("other.csv")
            dialog.use_plan_data()
            self.assertEqual(dialog.points, points)
            self.assertEqual(dialog.points_path.text(), "Plan measurements")
            dialog.close()


if __name__ == "__main__":
    unittest.main()

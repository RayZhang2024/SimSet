import unittest

import numpy as np

from stress_view_geometry import _inside, _signed_area, pixel_map
from stress_view_scale import metric_label, scale_format, scale_range


def rectangle(x0, y0, x1, y1):
    return np.array([[[x0, y0], [x1, y0], [x1, y1]],
                     [[x0, y0], [x1, y1], [x0, y1]]], dtype=float)


class PixelScaleTests(unittest.TestCase):
    def test_regular_cells_are_flat_and_touch(self):
        xy = np.array([[0, 0], [2, 0], [0, 2], [2, 2]], dtype=float)
        vertices, faces, values = pixel_map(xy, [1, 2, 3, 4], rectangle(0, 0, 2, 2))
        area = sum(abs(_signed_area(vertices[f])) for f in faces)
        self.assertAlmostEqual(area, 4)
        self.assertEqual(set(values), {1, 2, 3, 4})
        for face in faces:
            self.assertEqual(len(set(values[face])), 1)
            centre = vertices[face].mean(axis=0)
            nearest = np.argmin(np.linalg.norm(xy-centre, axis=1)) + 1
            self.assertEqual(values[face[0]], nearest)

    def test_irregular_spacing_holes_and_isolated_points(self):
        section = np.concatenate([rectangle(0, 0, 4, 1), rectangle(0, 3, 4, 4),
                                  rectangle(0, 1, 1, 3), rectangle(3, 1, 4, 3)])
        xy = np.array([[0, 0], [0.5, 0], [4, 0], [0, 4], [4, 4], [2, 0.5]])
        vertices, faces, values = pixel_map(xy, np.arange(6), section)
        for face in faces:
            centre = vertices[face].mean(axis=0)
            self.assertFalse(1 < centre[0] < 3 and 1 < centre[1] < 3)
        with self.assertRaisesRegex(ValueError, "overlap"):
            pixel_map([[0, 0], [1, 0], [0, 1], [0, 1]], [1, 2, 3, 4], section)
        sparse = np.array([[0, 0], [1, 0], [0, 1], [30, 30]], dtype=float)
        v, f, s = pixel_map(sparse, [1, 2, 3, 4], rectangle(-1, -1, 31, 31))
        self.assertTrue(np.max(np.linalg.norm(v[s == 4]-sparse[-1], axis=1)) < 3.0)

    def test_anisotropic_grid_cells_touch_and_extend_half_pixel(self):
        xy = np.array([(x, y) for x in (0, 10, 20, 30) for y in (0, 1, 2, 3)], dtype=float)
        vertices, faces, values = pixel_map(xy, np.arange(len(xy)), rectangle(-5, -.5, 35, 3.5))
        area = sum(abs(_signed_area(vertices[f])) for f in faces)
        self.assertAlmostEqual(area, 40 * 4, places=5)
        for face in faces:
            self.assertEqual(len(set(values[face])), 1)

    def test_scale_precision_and_units(self):
        for lo, hi in [(2.8796, 2.8804), (1e-8, 3e-8), (-300, 300), (1e7, 3e7)]:
            fmt = scale_format(lo, hi)
            labels = [fmt % x for x in np.linspace(lo, hi, 5)]
            self.assertEqual(len(set(labels)), 5)
        self.assertIn("e", scale_format(1e-8, 3e-8))
        self.assertEqual(scale_range([np.nan, -2, 4], zero_centered=True), (-4, 4))
        self.assertEqual(scale_range([2], (1, 3)), (1, 3))
        self.assertLess(*scale_range([1e-8, 1e-8]))
        with self.assertRaises(ValueError):
            scale_range([1], (3, 2))
        with self.assertRaises(ValueError):
            scale_range([np.nan])
        self.assertEqual(metric_label("Stress 1", 20), "Stress 1 (MPa)")
        self.assertEqual(metric_label("Strain 1", 14), "Strain 1 (µε)")
        self.assertEqual(metric_label("Lattice parameter 1", 2), "Lattice parameter 1 (Å)")


if __name__ == "__main__":
    unittest.main()

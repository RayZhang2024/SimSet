import unittest

import numpy as np

from stress_view_geometry import (
    _inside, _signed_area, clipped_map, detect_planes, fit_plane, match_measurements,
    plane_basis, section_triangles,
)


class StressGeometryTests(unittest.TestCase):
    def test_match_by_label_and_exclude_ambiguity(self):
        points = [("P2", 2, 3, 4), ("P1", 1, 2, 3), ("D", 0, 0, 0),
                  ("D", 1, 1, 1), ("X", "nan", 0, 0)]
        rows = [("P1", 80), ("P2", 120), ("D", 20), ("X", 30),
                ("missing", 1), ("R", 4), ("R", 5)]
        labels, xyz, values, skipped = match_measurements(points, rows)
        self.assertEqual(labels, ["P1", "P2"])
        np.testing.assert_allclose(xyz, [[1, 2, 3], [2, 3, 4]])
        np.testing.assert_allclose(values, [80, 120])
        self.assertEqual(skipped, 5)

    def test_rotated_plane_and_collinear(self):
        u, v = plane_basis([1, 2, 3])
        origin = np.array([2, 4, 6])
        points = np.array([origin, origin+u, origin+v, origin+2*u+3*v])
        _, normal, maximum, rms = fit_plane(points)
        self.assertAlmostEqual(abs(normal @ np.array([1, 2, 3]) / np.sqrt(14)), 1)
        self.assertLess(maximum, 1e-10)
        self.assertLess(rms, 1e-10)
        with self.assertRaises(ValueError):
            fit_plane([origin, origin+u, origin+2*u])

    def test_parallel_sections_and_manual_normal(self):
        rng = np.random.default_rng(42)
        u, v = plane_basis([1, 2, 3])
        normal = np.cross(u, v)
        points = np.vstack([rng.normal(size=(12, 1))*u + rng.normal(size=(12, 1))*v + h*normal
                            for h in (0., 5., 10.)])
        groups, detected, ambiguous = detect_planes(points, .01, normal)
        self.assertEqual([len(g) for g in groups], [12, 12, 12])
        self.assertFalse(ambiguous)
        np.testing.assert_allclose(detected, normal)
        groups, _, ambiguous = detect_planes(points, .01)
        self.assertFalse(ambiguous)
        self.assertEqual(sorted(map(len, groups)), [12, 12, 12])

    def test_map_linear_and_collinear_fallback(self):
        section = np.array([[[0, 0], [2, 0], [2, 2]], [[0, 0], [2, 2], [0, 2]]])
        xy = np.array([[.1, .1], [1.9, .1], [.1, 1.9], [1.9, 1.9]])
        z = 2*xy[:, 0] + 3*xy[:, 1]
        vertices, faces, values = clipped_map(xy, z, section)
        self.assertGreater(len(faces), 0)
        np.testing.assert_allclose(values, 2*vertices[:, 0]+3*vertices[:, 1], atol=1e-8)
        with self.assertRaises(ValueError):
            clipped_map(np.array([[0, 0], [1, 1], [2, 2]]), [0, 1, 2], section)

    def test_no_interpolation_across_hole(self):
        # Four rectangles form a ring around the central square hole.
        rects = [(0, 0, 3, 1), (0, 2, 3, 3), (0, 1, 1, 2), (2, 1, 3, 2)]
        section = []
        for x0, y0, x1, y1 in rects:
            section.extend([[[x0, y0], [x1, y0], [x1, y1]],
                            [[x0, y0], [x1, y1], [x0, y1]]])
        with self.assertRaises(ValueError):
            clipped_map(np.array([[.5, .5], [2.5, .5], [1.5, 2.5]]), [1, 2, 3], section)

    def test_coincident_projected_points_do_not_choose_arbitrary_values(self):
        section = np.array([[[0, 0], [2, 0], [2, 2]], [[0, 0], [2, 2], [0, 2]]])
        for separation in (0., 1e-11):
            xy = np.array([[.1, .1], [1.9, .1], [.1, 1.9], [.1+separation, .1]])
            with self.subTest(separation=separation), self.assertRaisesRegex(ValueError, "overlap"):
                clipped_map(xy, [1, 2, 3, 99], section)

    def test_mesh_sections_with_holes_and_open_mesh(self):
        try:
            import pyvista as pv
        except ImportError:
            self.skipTest("PyVista unavailable")
        outer = pv.Cube(bounds=(-2, 2, -2, 2, -1, 1)).clean().triangulate()
        inner = pv.Cube(bounds=(-1, 1, -1, 1, -1, 1)).clean().triangulate()
        mesh = pv.merge([outer, inner]).clean()
        u, v = plane_basis([0, 0, 1])
        section = section_triangles(mesh, np.zeros(3), np.array([0, 0, 1]), u, v)
        self.assertAlmostEqual(sum(abs(_signed_area(t)) for t in section), 12., places=5)
        self.assertFalse(any(_inside([0, 0], tri) for tri in section))
        with self.assertRaisesRegex(ValueError, "closed"):
            section_triangles(pv.Plane().triangulate(), np.zeros(3), np.array([0, 0, 1]), u, v)


if __name__ == "__main__":
    unittest.main()

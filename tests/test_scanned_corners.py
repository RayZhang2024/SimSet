from pathlib import Path
import unittest
import numpy as np
import pyvista as pv
from scipy.spatial import cKDTree
from corner_detection import detect_surface_corners

class ScannedExtrusionCornerTests(unittest.TestCase):
    @staticmethod
    def c_profile(noise=0.0):
        theta = np.linspace(-np.pi / 2, np.pi / 2, 65)
        arc = np.column_stack((12.5 - 12.5 * np.cos(theta), 12.5 * np.sin(theta)))
        xy = np.vstack(([[-12.5, -25], [12.5, -25]], arc, [[12.5, 25], [-12.5, 25]]))
        points = np.column_stack((xy, np.full(len(xy), -9.0)))
        mesh = pv.PolyData(points, np.r_[len(points), np.arange(len(points))]).triangulate()
        mesh = mesh.extrude([0, 0, 18], capping=True).triangulate().clean().subdivide(2)
        if noise:
            mesh.points += np.random.default_rng(42).uniform(-noise, noise, mesh.points.shape)
        expected_xy = np.array([[-12.5,-25],[12.5,-25],[12.5,-12.5],[12.5,12.5],[12.5,25],[-12.5,25]])
        expected = np.vstack([np.column_stack((expected_xy, np.full(6,z))) for z in (-9.,9.)])
        return mesh, expected

    def check_corners(self, mesh, expected):
        corners = detect_surface_corners(mesh)
        self.assertEqual(len(corners), 12)
        distances, ids = cKDTree(corners).query(expected)
        self.assertEqual(len(set(ids)), 12)
        self.assertLess(float(distances.max()), 0.7)
        self.assertLess(float(cKDTree(mesh.points).query(corners)[0].max()), 1e-8)

    def test_concave_profile_keeps_cutout_ends(self):
        self.check_corners(*self.c_profile())

    def test_noisy_profile_keeps_twelve_surface_landmarks(self):
        self.check_corners(*self.c_profile(noise=0.025))

    def test_rotated_noisy_profile(self):
        mesh, expected = self.c_profile(noise=0.025)
        cloud = pv.PolyData(expected)
        for obj in (mesh, cloud):
            obj.rotate_x(19, inplace=True)
            obj.rotate_y(-33, inplace=True)
            obj.rotate_z(52, inplace=True)
            obj.translate([100,-20,50], inplace=True)
        self.check_corners(mesh, cloud.points)

    def test_scanned_plate_and_bent_models_cover_all_corner_regions(self):
        model_dir = Path(__file__).resolve().parents[1] / "model"
        fixtures = {
            "big5_local_frame_2.stl": np.array([
                [x, y, z] for x, y in [(-10,12),(9,12),(-7,-161),(12,-161)]
                for z in [0,95]
            ]),
            "bent2_1_local_frame.stl": np.array([
                [x,y,z] for x,z in [(70,95),(74,91),(72,-98),(76,-94)]
                for y in [-1,42]
            ]),
        }
        for name, expected in fixtures.items():
            for rotated in (False, True):
                with self.subTest(model=name, rotated=rotated):
                    mesh = pv.read(model_dir / name)
                    targets = pv.PolyData(expected.astype(float))
                    if rotated:
                        for obj in (mesh, targets):
                            obj.rotate_x(23, inplace=True)
                            obj.rotate_y(-31, inplace=True)
                            obj.rotate_z(47, inplace=True)
                            obj.translate([100,-20,50], inplace=True)
                    corners = detect_surface_corners(mesh)
                    self.assertEqual(len(corners), 8)
                    distances, ids = cKDTree(corners).query(targets.points)
                    self.assertEqual(len(set(ids)), 8)
                    self.assertLess(float(distances.max()), 3.0)
                    self.assertLess(float(cKDTree(mesh.points).query(corners)[0].max()), 1e-8)

if __name__ == '__main__':
    unittest.main()

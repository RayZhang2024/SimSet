import itertools
import unittest
from unittest.mock import Mock
import numpy as np
from camera_fitting import fit_sample_camera

class CameraFittingTests(unittest.TestCase):
    def test_all_axis_and_isometric_views_fit_wide_and_tall_viewports(self):
        bounds=(80,180,-30,10,250,255)
        corners=np.array(list(itertools.product(*np.array(bounds).reshape(3,2))))
        for direction in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0),(0,0,1),(0,0,-1),(1,-1,1)):
            up=(0,1,0) if direction[2] and not direction[0] else (0,0,1)
            for aspect in (.35,1,3):
                with self.subTest(direction=direction,aspect=aspect):
                    position,focus,scale=fit_sample_camera(bounds,direction,up,aspect)
                    back=(position-focus)/np.linalg.norm(position-focus)
                    right=np.cross(up,back);right/=np.linalg.norm(right);vertical=np.cross(back,right)
                    rel=corners-focus;depth=(position-corners)@back
                    self.assertTrue(np.all(depth>0))
                    tangent=np.tan(np.radians(15))
                    px=np.abs(rel@right)/(depth*tangent*aspect)
                    py=np.abs(rel@vertical)/(depth*tangent)
                    self.assertLessEqual(max(px.max(),py.max()),1/1.15+1e-8)
                    self.assertAlmostEqual(max(px.max(),py.max()),1/1.15)
                    self.assertLessEqual(np.abs(rel@right).max(),scale*aspect)
                    self.assertLessEqual(np.abs(rel@vertical).max(),scale)
                    self.assertTrue(np.allclose(focus,(130,-10,252.5)))
    def test_degenerate_and_invalid_bounds(self):
        for bounds in ((0,0,0,0,0,0),(0,100,0,0,0,0)):
            position,focus,scale=fit_sample_camera(bounds,(1,0,0),(0,0,1),1)
            self.assertTrue(np.all(np.isfinite(position)));self.assertGreater(scale,0)
        for bounds in ((1,0,0,1,0,1),(0,float('nan'),0,1,0,1)):
            with self.assertRaises(ValueError):fit_sample_camera(bounds,(1,0,0),(0,0,1),1)

class CameraPresetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt5.QtWidgets import QApplication
        cls.app=QApplication.instance() or QApplication([])
    def test_toolbar_fits_sample_and_preserves_theodolite(self):
        import pyvista as pv
        from gui_app import MainWindow
        w=MainWindow(enable_3d=False)
        try:
            model=pv.Box(bounds=(80,180,-30,10,250,255))
            w.build_current_model_world_mesh=Mock(return_value=model)
            plotter=Mock();plotter.camera=pv.Camera();plotter.renderer.GetTiledAspectRatio.return_value=.5
            w.plotter=plotter;w.enable_3d=True
            for parallel in (False,True):
                w.parallel_projection_enabled=parallel
                w.set_camera_preset('+x')
                position,focus,up=plotter.camera_position
                self.assertTrue(np.allclose(focus,model.center))
                self.assertGreater(position[0],focus[0]);self.assertAlmostEqual(position[1],focus[1])
                self.assertAlmostEqual(plotter.camera.GetParallelScale(),46)
            w.set_camera_preset('theodolite')
            self.assertTrue(np.allclose(plotter.camera_position[0],[w.theodolite_x.value(),w.theodolite_y.value(),w.theodolite_z.value()]))
            w.build_current_model_world_mesh.return_value=None
            w.set_camera_preset('+z')
            self.assertTrue(np.all(np.isfinite(plotter.camera_position[0])))
        finally:
            w.enable_3d=False;w.plotter=None;w.close()

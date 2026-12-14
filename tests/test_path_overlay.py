import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import unittest
from unittest.mock import Mock,patch
import numpy as np
import pyvista as pv
from PyQt5.QtWidgets import QApplication
from gui_app import MainWindow

class PathOverlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.w=MainWindow(enable_3d=False)
        self.w.model_mesh=pv.Cube(x_length=10,y_length=8,z_length=6).triangulate()
        self.w.current_model_to_stage_transform=lambda:(np.eye(3),np.zeros(3),'manual')
        self.w.diffraction_angle_axes=lambda:(np.array([-1.,0.,1.]),np.array([-1.,0.,1.]))
        self.plotter=pv.Plotter(off_screen=True);self.plotter.render=Mock()
        self.w.plotter=self.plotter;self.w.enable_3d=True
        self.plotter.add_point_labels=Mock(wraps=self.plotter.add_point_labels)
    def tearDown(self):
        self.w.enable_3d=False;self.w.close();self.plotter.close()
    def labels(self):
        return {c.kwargs['name']:c.args[1][0] for c in self.plotter.add_point_labels.call_args_list
                if c.kwargs.get('name') in ('diffraction_path_bank_1_label','diffraction_path_bank_2_label')}
    def finish(self):
        task=self.w._live_path_task
        for _ in range(200):
            if task.iterator is None:return
            task.step()
        self.fail('Live path calculation did not finish')
    def test_toolbar_toggle_removes_and_restores_cached_paths_without_detector_dependency(self):
        w=self.w;button=w.show_path_lengths_checkbox
        self.assertIsNotNone(button.parentWidget())
        self.assertGreaterEqual(button.parentWidget().layout().indexOf(button),0)
        w.update_scene();self.finish()
        self.assertEqual(len(self.labels()),2)
        self.assertTrue(all('pending' not in text for text in self.labels().values()))
        self.assertIn('diffraction_path_bank_1_label-labels',self.plotter.renderer.actors)
        self.assertIsNone(w._live_path_task.iterator)
        button.setChecked(False)
        self.assertIsNone(w._live_path_key)
        self.assertIsNone(w._live_path_task.iterator)
        for name in ('beam_inside','diffraction_incident_path','diffraction_path_bank_1','diffraction_path_bank_2','diffraction_path_bank_1_label','diffraction_path_bank_2_label'):
            self.assertFalse(any(actor.startswith(name) for actor in self.plotter.renderer.actors),name)
        w.show_diffraction_detectors_checkbox.setChecked(False)
        self.plotter.add_point_labels.reset_mock();button.setChecked(True)
        self.assertTrue(all('pending' not in text for text in self.labels().values()))
        self.assertEqual(len(self.labels()),2)
    def test_bank_values_survive_missing_centre_ray_without_artificial_lines(self):
        w=self.w;w.model_world_mesh=w.model_mesh.copy()
        pivot=np.zeros(3);slit=np.array([-20.,0,0]);segment=(np.array([-5.,0,0]),pivot)
        geometries=[('diffraction_bank_1_path_mesh',{'center':np.array([0.,20,0])},'diffraction_path_bank_1','diffraction_path_bank_1_label','Bank 1 path','red','red'),
                    ('diffraction_bank_2_path_mesh',{'center':np.array([0.,-20,0])},'diffraction_path_bank_2','diffraction_path_bank_2_label','Bank 2 path','red','red')]
        with patch('gui_app.trace_material_route',side_effect=[[segment],[],[]]):
            w._update_diffraction_path_visuals(True,pivot,slit,geometries,[{'average_length':7.25},{'average_length':9.5}])
        self.assertEqual(self.labels(),{'diffraction_path_bank_1_label':'Bank 1 path: 7.2 mm','diffraction_path_bank_2_label':'Bank 2 path: 9.5 mm'})
        self.assertIsNone(w.diffraction_bank_1_path_mesh);self.assertIsNone(w.diffraction_bank_2_path_mesh)
        self.assertNotIn('diffraction_path_bank_1',self.plotter.renderer.actors)
        self.assertNotIn('diffraction_path_bank_2',self.plotter.renderer.actors)
        self.assertFalse(any(name.endswith('_gaps') for name in self.plotter.renderer.actors))
        self.assertIn('diffraction_path_bank_1_label-labels',self.plotter.renderer.actors)
        self.assertIn('diffraction_incident_path',self.plotter.renderer.actors)
        w._update_diffraction_path_visuals(False,pivot,slit,geometries)
        self.assertNotIn('diffraction_path_bank_1_label-labels',self.plotter.renderer.actors)
    def test_surface_routes_remain_visible_when_gauge_point_is_on_a_face(self):
        w=self.w;w.model_world_mesh=w.model_mesh.copy()
        pivot=np.array([0.,0,3]);slit=np.array([-20.,0,3])
        geometries=[('diffraction_bank_1_path_mesh',{'center':np.array([0.,20,3])},'diffraction_path_bank_1','diffraction_path_bank_1_label','Bank 1 path','red','red'),
                    ('diffraction_bank_2_path_mesh',{'center':np.array([0.,-20,3])},'diffraction_path_bank_2','diffraction_path_bank_2_label','Bank 2 path','purple','purple')]
        w._update_diffraction_path_visuals(True,pivot,slit,geometries,[{'average_length':9.1},{'average_length':9.2}])
        for name in ('diffraction_incident_path','diffraction_path_bank_1','diffraction_path_bank_2'):
            self.assertIn(name,self.plotter.renderer.actors)
            points=self.plotter.renderer.actors[name].GetMapper().GetInput().GetPoints()
            self.assertGreater(points.GetNumberOfPoints(),0)
            for index in range(points.GetNumberOfPoints()):
                self.assertAlmostEqual(points.GetPoint(index)[2],3,places=4)
        self.assertEqual(self.labels()['diffraction_path_bank_1_label'],'Bank 1 path: 9.1 mm')

    def test_pose_change_replaces_average_and_off_cancels_pending_refresh(self):
        w=self.w
        def states(stage,omega):
            yield
            return ({'average_length':10+float(stage[0])},{'average_length':20+float(stage[0])})
        w._iter_diffraction_bank_states_for_pose=states
        w.update_scene();self.assertTrue(all('pending' in t for t in self.labels().values()));self.finish()
        self.assertIn('10.0 mm',self.labels()['diffraction_path_bank_1_label'])
        w.pose_x.setValue(1);self.finish()
        self.assertIn('11.0 mm',self.labels()['diffraction_path_bank_1_label'])
        w.pose_x.setValue(2);w.show_path_lengths_checkbox.setChecked(False)
        w._live_path_task.step()
        self.assertNotIn('diffraction_path_bank_1_label-labels',self.plotter.renderer.actors)
        w.show_path_lengths_checkbox.setChecked(True);self.finish()
        self.assertIn('12.0 mm',self.labels()['diffraction_path_bank_1_label'])
if __name__=='__main__':unittest.main()

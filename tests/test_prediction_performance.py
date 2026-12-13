"""Regression coverage for cancellable prediction calculations and scene reuse."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import unittest
from unittest.mock import Mock
import numpy as np
import pyvista as pv
from PyQt5.QtWidgets import QApplication, QTableWidget
from gui_app import MainWindow
from scene_tasks import SceneTask

class PredictionPerformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.window=MainWindow(enable_3d=False)
        self.window.model_mesh=pv.Cube(x_length=10,y_length=8,z_length=6).triangulate()
        self.window.current_model_to_stage_transform=lambda:(np.eye(3),np.zeros(3),'manual')
        self.window.diffraction_angle_axes=lambda:(np.array([-1.,0.,1.]),np.array([-1.,0.,1.]))

    def tearDown(self):
        if getattr(self.window,'_prediction_job',None):
            self.window._cancel_prediction_job()
        self.window.close()

    def test_world_mesh_cache_tracks_pose_placement_and_mesh_edits(self):
        w=self.window
        a=w.build_model_world_mesh_for_pose(np.zeros(3),0)
        self.assertIs(a,w.build_model_world_mesh_for_pose(np.zeros(3),0))
        b=w.build_model_world_mesh_for_pose(np.array([1.,0,0]),0)
        self.assertIsNot(a,b)
        np.testing.assert_allclose(b.points-a.points,np.tile([1,0,0],(a.n_points,1)))
        w.model_mesh.points += [0.,1.,0.]
        self.assertIsNot(b,w.build_model_world_mesh_for_pose(np.array([1.,0,0]),0))
        w.current_model_to_stage_transform=lambda:(np.eye(3),np.array([0.,0.,2.]),'manual')
        c=w.build_model_world_mesh_for_pose(np.array([1.,0,0]),0)
        np.testing.assert_allclose(c.points-b.points,np.tile([0,1,2],(c.n_points,1)))

    def test_incremental_maps_match_synchronous_maps(self):
        w=self.window
        expected=w.compute_diffraction_bank_states_for_pose(np.zeros(3),0)
        task=SceneTask(w)
        done=[];task.finished.connect(lambda key,value:done.append(value))
        task.request('pose',lambda:w._iter_diffraction_bank_states_for_pose(np.zeros(3),0))
        steps=0
        while task.iterator is not None:
            task.step();steps+=1
            self.assertLess(steps,200)
        self.assertEqual(len(done),1)
        for a,b in zip(expected,done[0]):
            np.testing.assert_allclose(a['path_map'],b['path_map'])
            self.assertEqual(a['average_length'],b['average_length'])
        self.assertIs(task.request('pose',lambda: (_ for _ in [])),done[0])

    def test_replacement_discards_stale_results_and_cancel_preserves_cache(self):
        task=SceneTask(self.window);done=[]
        task.finished.connect(lambda k,v:done.append((k,v)))
        def old():
            while True: yield
        def new():
            yield
            return 42
        task.request('old',old);task.step()
        task.request('new',new)
        while task.iterator is not None: task.step()
        self.assertEqual(done,[('new',42)])
        task.request('old',old);task.cancel()
        self.assertIsNone(task.iterator)
        self.assertEqual(task.request('new',new),42)

    def test_auto_move_selection_refreshes_once(self):
        w=self.window;w.update_scene=Mock()
        w.auto_move_to_pivot_enabled=lambda:True
        w.move_selected_prediction_point_to_pivot=Mock(side_effect=lambda **kwargs:(w.update_scene(),True)[1])
        w.on_prediction_selection_changed()
        self.assertEqual(w.update_scene.call_count,1)

    def test_prediction_generation_finishes_atomically(self):
        w=self.window
        w.populate_table_rows(w.prediction_table,[('G1','0','0','0',*(['']*8))],w.prediction_table.read_only_columns)
        w.generate_prediction_outputs()
        self.assertIsNotNone(w._prediction_job)
        for _ in range(200):
            if w._prediction_job is None: break
            w._prediction_job.step()
        self.assertIsNone(w._prediction_job)
        self.assertNotEqual(w.prediction_table.item(0,8).text(),'')
        self.assertNotEqual(w.prediction_table.item(0,10).text(),'')

    def test_prediction_generation_cancellation_keeps_existing_outputs(self):
        w=self.window
        values=('G1','0','0','0',*(['old']*8))
        w.populate_table_rows(w.prediction_table,[values],w.prediction_table.read_only_columns)
        w.generate_prediction_outputs();w._cancel_prediction_job()
        self.assertEqual(w.prediction_table.item(0,8).text(),'old')
        self.assertIsNone(w._prediction_job)

    def test_large_point_list_keeps_points_and_reuses_selected_label(self):
        w = self.window
        plotter = pv.Plotter(off_screen=True)
        plotter.render = Mock()
        w.plotter = plotter
        w.enable_3d = True
        try:
            w.show_path_lengths_checkbox.blockSignals(True)
            w.show_path_lengths_checkbox.setChecked(False)
            rows = [(f"G{i}", str(i * .01), "0", "0", *([""] * 8)) for i in range(51)]
            w.populate_table_rows(w.prediction_table, rows, w.prediction_table.read_only_columns)
            w.prediction_table.blockSignals(True)
            w.prediction_table.setCurrentCell(0, 1)
            w.prediction_table.blockSignals(False)
            original = plotter.add_point_labels
            plotter.add_point_labels = Mock(wraps=original)
            w.update_scene()
            calls = [c for c in plotter.add_point_labels.call_args_list
                     if c.kwargs.get("name") == "prediction_labels"]
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0].args[1], ["G0"])
            self.assertEqual(w.prediction_points_mesh.n_points, 51)
            w.update_scene()
            calls = [c for c in plotter.add_point_labels.call_args_list
                     if c.kwargs.get("name") == "prediction_labels"]
            self.assertEqual(len(calls), 1)
            # Exactly 50 points still display every label.
            w.populate_table_rows(w.prediction_table, rows[:50], w.prediction_table.read_only_columns)
            w.update_scene()
            calls = [c for c in plotter.add_point_labels.call_args_list
                     if c.kwargs.get("name") == "prediction_labels"]
            self.assertEqual(len(calls[-1].args[1]), 50)
        finally:
            w.enable_3d = False
            plotter.close()

    def test_adding_prediction_batches_cell_updates(self):
        w = self.window
        w.update_scene = Mock()
        w.add_prediction_row(model_point=[1, 2, 3])
        self.assertEqual(w.update_scene.call_count, 1)
        self.assertFalse(w.prediction_table.signalsBlocked())

    def test_obsolete_failure_does_not_cancel_replacement(self):
        task = SceneTask(self.window)
        done = []
        task.finished.connect(lambda key, value: done.append((key, value)))
        def replacement():
            yield
            return 42
        def obsolete():
            task.request("new", replacement)
            raise ValueError("obsolete failure")
            yield
        task.request("old", obsolete)
        for _ in range(10):
            if task.iterator is None:
                break
            task.step()
        self.assertEqual(done, [("new", 42)])

if __name__=='__main__':unittest.main()

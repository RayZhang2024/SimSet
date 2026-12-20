import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import unittest
from unittest.mock import Mock,patch
import numpy as np
import pyvista as pv
from PyQt5.QtWidgets import QApplication
from gui_app import RIETVELD_COUNT_TIME_LAWS,MainWindow

class PredictionPathReuseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.w=MainWindow(enable_3d=False);w=self.w
        w.model_mesh=pv.Cube().triangulate()
        w.current_model_to_stage_transform=lambda:(np.eye(3),np.zeros(3),'manual')
        w.custom_acquisition_profiles={};w.show_error=Mock();self.calls=[]
        # Exercise planning for a legacy project explicitly; new projects no longer have defaults.
        self.w.legacy_project_material_laws={'Al':RIETVELD_COUNT_TIME_LAWS['Al'].tolist()}
        self.w.refresh_count_time_material_items('Al')
        def paths(stage,omega):
            self.calls.append((tuple(stage),omega))
            yield
            a,b=(5.004,30.006) if omega==-45 else (20.007,8.008)
            return ({'average_length':a+abs(stage[0])},{'average_length':b+abs(stage[0])})
        w._iter_diffraction_bank_states_for_pose=paths
        w.pose_omega.setValue(-45)
        w.populate_table_rows(w.prediction_table,[(f'G{i}',str(i),'0','0',*(['']*8)) for i in range(2)],w.prediction_table.read_only_columns)
        self.exposures=patch('gui_app.enginx_rietveld_count_time_minutes',side_effect=lambda path,*_,**kwargs:path)
        self.exposures.start()
    def tearDown(self):self.exposures.stop();self.w.close()
    def finish(self):
        for _ in range(200):
            if self.w._prediction_job is None:break
            self.w._prediction_job.step()
        self.assertIsNone(self.w._prediction_job);self.w.show_error.assert_not_called()
    def generate(self):self.w.generate_prediction_outputs();self.finish()
    def values(self):
        t=self.w.prediction_table
        return [[t.item(r,c).text() for c in range(4,12)] for r in range(t.rowCount())]
    def target(self,target):
        combo=self.w.path_optimisation_target_combo
        combo.setCurrentIndex(combo.findData(target));self.finish()
    def test_toggle_adds_only_missing_omega_then_all_targets_reuse_both_paths(self):
        w=self.w;self.generate();self.assertEqual(len(self.calls),2)
        w.path_optimisation_checkbox.setChecked(True);self.finish();self.assertEqual(len(self.calls),4)
        self.target('path1');self.assertEqual(w.prediction_table.item(0,11).text(),'N/A')
        self.target('path2');self.assertEqual(w.prediction_table.item(0,10).text(),'N/A')
        self.target('both');self.assertNotEqual(w.prediction_table.item(0,10).text(),'N/A')
        self.assertEqual(len(self.calls),4)
        cached=self.values();del w._prediction_path_cache;self.generate()
        self.assertEqual(len(self.calls),8);self.assertEqual(self.values(),cached)
        w.path_optimisation_checkbox.setChecked(False);self.finish();self.assertEqual(len(self.calls),8)
        self.assertEqual(float(w.prediction_table.item(0,7).text()),-45)
    def test_uses_raw_cached_paths_and_recomputes_exposure_without_margin_accumulation(self):
        w=self.w;w.path_optimisation_checkbox.setChecked(True);self.generate()
        cache=w._prediction_path_cache;raw=cache.get(np.zeros(3),-45)
        self.assertEqual(raw,(5.004,30.006))
        original=self.values()
        for _ in range(3):self.generate()
        self.assertEqual(self.values(),original);self.assertEqual(len(self.calls),4)
        w.target_uncertainty.setValue(w.target_uncertainty.value()+.1);self.generate()
        self.assertIs(w._prediction_path_cache,cache);self.assertEqual(len(self.calls),4)
        w.slit_width.setValue(w.slit_width.value()+1);self.generate()
        self.assertIs(w._prediction_path_cache,cache);self.assertEqual(len(self.calls),4)
    def test_geometry_sampling_and_mesh_changes_cannot_reuse_stale_paths(self):
        w=self.w;w.path_optimisation_checkbox.setChecked(True);self.generate();count=4
        for change in [lambda:w.slit_x.setValue(w.slit_x.value()+1),
                       lambda:w.path_sampling_combo.setCurrentIndex((w.path_sampling_combo.currentIndex()+1)%w.path_sampling_combo.count()),
                       lambda:w.pivot_z.setValue(w.pivot_z.value()+1),
                       lambda:setattr(w.model_mesh,'points',w.model_mesh.points+np.array([0,0,.1])),
                       lambda:setattr(w,'current_model_to_stage_transform',lambda:(np.eye(3),np.array([0,1.,0]),'manual'))]:
            old=w._prediction_path_cache;change();self.generate();count+=4
            self.assertEqual(len(self.calls),count);self.assertIsNot(w._prediction_path_cache,old)
    def test_editing_one_point_only_traces_that_point_and_duplicate_rows_share_paths(self):
        w=self.w;w.path_optimisation_checkbox.setChecked(True);self.generate()
        w.prediction_table.item(1,1).setText('2');self.generate();self.assertEqual(len(self.calls),6)
        w.prediction_table.item(1,1).setText('0');self.generate();self.assertEqual(len(self.calls),6)
        self.assertEqual(w.prediction_table.item(0,8).text(),w.prediction_table.item(1,8).text())
if __name__=='__main__':unittest.main()

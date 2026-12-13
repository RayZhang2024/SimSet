import os,tempfile,unittest
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import numpy as np
from pathlib import Path
from PyQt5.QtWidgets import QApplication
from unittest.mock import Mock
from path_sampling import diffraction_sampling_axes,sampling_ray_count,PATH_SAMPLING_PRESETS
from gui_app import MainWindow

class RaySamplingTests(unittest.TestCase):
    def test_fine_matches_original_axes_exactly(self):
        h,v=diffraction_sampling_axes(1)
        np.testing.assert_array_equal(h,np.arange(-14,15,1))
        np.testing.assert_array_equal(v,np.arange(-21,22,1))
        self.assertEqual(sampling_ray_count(1),2494)
    def test_presets_cover_full_detector_symmetrically_with_centre(self):
        for step,count in [(1,2494),(2,690),(3,330)]:
            h,v=diffraction_sampling_axes(step)
            self.assertEqual(2*len(h)*len(v),count)
            for axis,half in [(h,14),(v,21)]:
                self.assertEqual(axis[0],-half);self.assertEqual(axis[-1],half)
                np.testing.assert_allclose(axis,-axis[::-1],atol=1e-12)
                self.assertIn(0,axis)
                self.assertLessEqual(float(np.diff(axis).max()),step+1e-12)
                self.assertFalse(axis.flags.writeable)
    def test_invalid_sampling_rejected(self):
        for value in (0,-1,float('nan'),float('inf')):
            with self.assertRaisesRegex(ValueError,'positive and finite'):
                diffraction_sampling_axes(value)

class RaySamplingGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):self.w=MainWindow(enable_3d=False)
    def tearDown(self):self.w.close()
    def test_default_and_changed_sampling_are_used(self):
        self.assertEqual(self.w.path_sampling_step(),2)
        self.assertEqual(self.w.path_sampling_combo.count(),3)
        self.assertEqual(self.w.path_sampling_combo.findData(4.),-1)
        self.assertEqual(2*len(self.w.diffraction_angle_axes()[0])*len(self.w.diffraction_angle_axes()[1]),690)
        self.w.path_sampling_combo.setCurrentIndex(self.w.path_sampling_combo.findData(1.))
        axes=self.w.diffraction_angle_axes()
        self.assertEqual(2*len(axes[0])*len(axes[1]),2494)
    def test_change_invalidates_generated_rows_and_maps(self):
        w=self.w;w.add_prediction_row(model_point=[0,0,0],stage_readout=[0,0,0],omega=45,path_values=[1,2],uamp_values=[3,4])
        w.detector_map_state={'old':True};w.diffraction_bank_1_map_state={'old':True}
        w._live_path_task=Mock()
        w.path_sampling_combo.setCurrentIndex(w.path_sampling_combo.findData(3.))
        w._live_path_task.cancel.assert_called()
        self.assertIsNone(w.detector_map_state);self.assertIsNone(w.diffraction_bank_1_map_state)
        self.assertTrue(all(w.prediction_table.item(0,c).text()=='' for c in range(4,12)))
    def test_project_preserves_sampling_without_clearing_restored_rows(self):
        w=self.w;w.path_sampling_combo.setCurrentIndex(w.path_sampling_combo.findData(3.))
        w.add_prediction_row(model_point=[0,0,0],stage_readout=[0,0,0],omega=45,path_values=[1,2],uamp_values=[3,4])
        w.save_material_acquisition_library=Mock()
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'sampling.simsetup';w.save_project(path)
            w.path_sampling_combo.setCurrentIndex(w.path_sampling_combo.findData(1.))
            w.load_project(path)
        self.assertEqual(w.path_sampling_step(),3)
        self.assertEqual(float(w.prediction_table.item(0,7).text()),45)
        self.assertEqual(float(w.prediction_table.item(0,11).text()),4)

    def test_removed_preview_project_falls_back_to_balanced_and_clears_results(self):
        import json, zipfile
        from gui_app import PROJECT_MANIFEST_NAME
        w=self.w
        w.add_prediction_row(model_point=[0,0,0],stage_readout=[0,0,0],omega=45,path_values=[1,2],uamp_values=[3,4])
        w.save_material_acquisition_library=Mock()
        payload=w.build_project_payload()
        with tempfile.TemporaryDirectory() as folder:
            for saved_step in (4.0,None):
                if saved_step is None:
                    payload['setup'].pop('path_sampling_step_deg',None)
                else:
                    payload['setup']['path_sampling_step_deg']=saved_step
                path=Path(folder)/'legacy.simsetup'
                with zipfile.ZipFile(path,'w') as archive:
                    archive.writestr(PROJECT_MANIFEST_NAME,json.dumps(payload))
                w.load_project(path)
                self.assertEqual(w.path_sampling_step(),2)
                self.assertTrue(all(w.prediction_table.item(0,c).text()=='' for c in range(4,12)))

if __name__=='__main__':unittest.main()

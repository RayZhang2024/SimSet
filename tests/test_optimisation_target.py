import os,unittest,tempfile
from pathlib import Path
from unittest.mock import patch,Mock
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import numpy as np,pyvista as pv
from PyQt5.QtWidgets import QApplication,QDialog,QComboBox
from gui_app import RIETVELD_COUNT_TIME_LAWS,MainWindow
from path_optimisation import optimisation_banks
from prediction_io import load_prediction_csv_rows

class OptimisationTargetTests(unittest.TestCase):
    def test_target_bank_mapping_and_missing_calibration(self):
        self.assertEqual(optimisation_banks('both'),(1,2))
        self.assertEqual(optimisation_banks('path1'),(1,))
        self.assertEqual(optimisation_banks('path2'),(2,))
        self.assertEqual(optimisation_banks('both',(2,)),(2,))
        with self.assertRaisesRegex(ValueError,'Bank 1 material calibration'):
            optimisation_banks('path1',(2,))
        with self.assertRaises(ValueError):optimisation_banks('other')
    def test_csv_rejects_mixed_targets_instead_of_guessing_export_bank(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'mixed.csv'
            path.write_text('model_x,model_y,model_z,omega,uamp1,uamp2,optimisation_target\n0,0,0,45,10,N/A,path1\n0,0,0,45,N/A,20,path2\n')
            with self.assertRaisesRegex(ValueError,'mixed optimisation targets'):
                load_prediction_csv_rows(path,include_target=True)

class OptimisationTargetGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.w=MainWindow(enable_3d=False);self.w.model_mesh=pv.Cube().triangulate()
        self.w.current_model_to_stage_transform=lambda:(np.eye(3),np.zeros(3),'manual')
        self.w.custom_acquisition_profiles={};self.w.show_error=Mock();self.w.save_material_acquisition_library=Mock()
        # Exercise planning for a legacy project explicitly; new projects no longer have defaults.
        self.w.legacy_project_material_laws={'Al':RIETVELD_COUNT_TIME_LAWS['Al'].tolist()}
        self.w.refresh_count_time_material_items('Al')
    def tearDown(self):self.w.close()
    def generate(self,target):
        w=self.w;w.pose_omega.setValue(-45)
        w.path_optimisation_target_combo.setCurrentIndex(w.path_optimisation_target_combo.findData(target))
        w.path_optimisation_checkbox.setChecked(True)
        def paths(stage,omega):
            yield
            a,b=(5.,30.) if omega==-45 else (20.,8.)
            return ({'average_length':a},{'average_length':b})
        w._iter_diffraction_bank_states_for_pose=paths
        w.populate_table_rows(w.prediction_table,[('G1','0','0','0',*(['']*8))],w.prediction_table.read_only_columns)
        with patch('gui_app.enginx_rietveld_count_time_minutes',side_effect=lambda path,*_,**kwargs:path):
            w.generate_prediction_outputs()
            for _ in range(100):
                if w._prediction_job is None:break
                w._prediction_job.step()
        w.show_error.assert_not_called();self.assertIsNone(w._prediction_job)
        w.update_prediction_time_estimate()
    def test_selector_is_enabled_only_with_optimisation(self):
        w=self.w
        self.assertFalse(w.path_optimisation_target_combo.isEnabled())
        self.assertEqual(w.path_optimisation_target_combo.currentData(),'both')
        w.path_optimisation_checkbox.setChecked(True)
        self.assertTrue(w.path_optimisation_target_combo.isEnabled())
    def test_path1_only_masks_other_bank_and_time_uses_uamp1(self):
        self.generate('path1');w=self.w;t=w.prediction_table
        self.assertEqual(float(t.item(0,7).text()),-45)
        self.assertEqual([t.item(0,c).text() for c in (10,11)],['5.3','N/A'])
        self.assertIn('Excluded',t.item(0,11).toolTip())
        self.assertEqual([float(t.item(0,c).text()) for c in (8,9)],[5,30])
        self.assertIn('0.07 h',w.prediction_time_label.text())
        self.assertIn('5.3 total UAmp',w.prediction_time_label.toolTip())
    def test_path2_only_masks_other_bank_and_time_uses_uamp2(self):
        self.generate('path2');w=self.w;t=w.prediction_table
        self.assertEqual(float(t.item(0,7).text()),135)
        self.assertEqual([t.item(0,c).text() for c in (10,11)],['N/A','8.4'])
        self.assertEqual([float(t.item(0,c).text()) for c in (8,9)],[20,8])
        self.assertIn('8.4 total UAmp',w.prediction_time_label.toolTip())
    def test_both_keeps_shared_objective_and_both_exposures(self):
        self.generate('both');w=self.w
        self.assertEqual(float(w.prediction_table.item(0,7).text()),135)
        self.assertEqual([w.prediction_table.item(0,c).text() for c in (10,11)],['21.0','8.4'])
        self.assertIn('21.0 total UAmp',w.prediction_time_label.toolTip())
    def test_changed_target_invalidates_generated_results(self):
        self.generate('path1');w=self.w
        w.path_optimisation_target_combo.setCurrentIndex(w.path_optimisation_target_combo.findData('path2'))
        self.assertIsNone(w._prediction_result_target)
        self.assertTrue(all(w.prediction_table.item(0,c).text()=='' for c in range(4,12)))
    def test_scan_export_follows_generated_target_not_visible_control(self):
        for target,bank,exposure in [('path1',1,5.3),('path2',2,8.4)]:
            self.generate(target);w=self.w
            w.path_optimisation_target_combo.blockSignals(True)
            w.path_optimisation_target_combo.setCurrentIndex(w.path_optimisation_target_combo.findData('both'))
            w.path_optimisation_target_combo.blockSignals(False)
            w.prompt_scan_file_options=Mock(return_value=('single','Both banks'))
            with tempfile.TemporaryDirectory() as folder:
                path=Path(folder)/'scan.txt'
                with patch('gui_app.QFileDialog.getSaveFileName',return_value=(str(path),'')):
                    w.create_prediction_scan_file()
                w.show_error.assert_not_called()
                self.assertEqual(float(path.read_text().splitlines()[3].split()[4]),exposure)
            w.prompt_scan_file_options.assert_called_once_with(fixed_bank=bank)
            w.update_prediction_time_estimate()
            self.assertIn(f'{exposure:.1f} total UAmp',w.prediction_time_label.toolTip())
    def test_csv_and_project_preserve_generated_target_and_exclusion(self):
        self.generate('path1');w=self.w
        with tempfile.TemporaryDirectory() as folder:
            csv_path=Path(folder)/'single.csv';project_path=Path(folder)/'single.simsetup'
            with patch('gui_app.QFileDialog.getSaveFileName',return_value=(str(csv_path),'')):
                w.save_prediction_csv_dialog()
            self.assertIn('optimisation_target',csv_path.read_text().splitlines()[0])
            w.path_optimisation_checkbox.setChecked(False);w.load_prediction_csv(csv_path)
            self.assertEqual(w._prediction_result_target,'path1')
            self.assertEqual(w.prediction_table.item(0,11).text(),'N/A')
            w.update_prediction_time_estimate();self.assertIn('5.3 total UAmp',w.prediction_time_label.toolTip())
            w.path_optimisation_checkbox.blockSignals(True);w.path_optimisation_checkbox.setChecked(True);w.path_optimisation_checkbox.blockSignals(False)
            w.save_project(project_path);w.clear_prediction_generated_values();w.load_project(project_path)
            self.assertEqual(w._prediction_result_target,'path1')
            self.assertTrue(w.path_optimisation_target_combo.isEnabled())
            self.assertEqual(w.path_optimisation_target_combo.currentData(),'path1')
            self.assertEqual(w.prediction_table.item(0,11).text(),'N/A')
    def test_export_dialog_fixed_bank_cannot_be_changed(self):
        def inspect(dialog):
            combo=dialog.findChild(QComboBox)
            self.assertEqual(combo.count(),1);self.assertEqual(combo.currentText(),'Bank 2')
            self.assertFalse(combo.isEnabled())
            return QDialog.Accepted
        with patch.object(QDialog,'exec_',inspect):
            self.assertEqual(self.w.prompt_scan_file_options(fixed_bank=2),('scan_file','Bank 2'))

if __name__=='__main__':unittest.main()

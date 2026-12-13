import os,unittest,tempfile,math
from pathlib import Path
from unittest.mock import Mock
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PyQt5.QtWidgets import QApplication
from prediction_summary import estimate_prediction_time
from gui_app import MainWindow
from diffraction.acquisition import fit_material_acquisition_profile,AcquisitionObservation

class PredictionTimeTests(unittest.TestCase):
    def test_shared_exposure_is_max_per_row_then_total_divided_by_rate(self):
        value=estimate_prediction_time([('80','120'),('160','40')])
        self.assertEqual(value.total_uamp,280)
        self.assertEqual(value.hours,3.5)
    def test_single_bank_and_adjustable_divisor(self):
        value=estimate_prediction_time([('N/A','120'),('N/A','160')],divisor=40,banks=(2,))
        self.assertEqual(value.hours,7)
    def test_incomplete_rows_do_not_show_a_partial_total_as_overall(self):
        for bad in ('','N/A','nan','inf','-1','0'):
            value=estimate_prediction_time([('80','120'),('10',bad)])
            self.assertIsNone(value.hours);self.assertEqual(value.incomplete_rows,1)
        self.assertEqual(estimate_prediction_time([]).hours,0)
    def test_invalid_divisor_rejected(self):
        for rate in (0,-1,math.inf,math.nan):
            with self.assertRaises(ValueError):estimate_prediction_time([],rate)

class PredictionTimeGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.w=MainWindow(enable_3d=False);self.w.custom_acquisition_profiles={}
        self.w.save_material_acquisition_library=Mock()
    def tearDown(self):self.w.close()
    def flush(self):self.app.processEvents()
    def test_bulk_population_updates_right_hand_toolbar_label(self):
        w=self.w
        self.assertEqual(w.prediction_time_label.text(),'Estimated overall time: 0.00 h')
        w.populate_table_rows(w.prediction_table,[('G1','0','0','0','0','0','0','45','1','2','80','120'),('G2','0','0','0','0','0','0','45','1','2','160','40')],w.prediction_table.read_only_columns)
        self.flush()
        self.assertEqual(w.prediction_time_label.text(),'Estimated overall time: 3.50 h')
        self.assertIn('280.0 total UAmp',w.prediction_time_label.toolTip())
        bar=w.prediction_time_label.parentWidget()
        self.assertIs(bar.layout().itemAt(bar.layout().count()-1).widget(),w.prediction_time_label)
    def test_divisor_changes_only_the_estimate(self):
        w=self.w;w.add_prediction_row(model_point=[0,0,0],omega=45,uamp_values=[80,120]);self.flush()
        w.update_scene=Mock();w.compute_diffraction_bank_states_for_pose=Mock()
        w.time_estimate_divisor.setValue(40)
        self.assertEqual(w.prediction_time_label.text(),'Estimated overall time: 3.00 h')
        self.assertEqual(w.prediction_table.item(0,10).text(),'80.0')
        w.update_scene.assert_not_called();w.compute_diffraction_bank_states_for_pose.assert_not_called()
    def test_clearing_outputs_and_removing_rows_refresh_the_total(self):
        w=self.w;w.add_prediction_row(uamp_values=[80,120]);self.flush()
        self.assertIn('1.50 h',w.prediction_time_label.text())
        w.clear_prediction_generated_values();self.flush()
        self.assertIn('— h',w.prediction_time_label.text())
        w.prediction_table.removeRow(0);self.flush()
        self.assertIn('0.00 h',w.prediction_time_label.text())
    def test_single_bank_material_ignores_the_other_unavailable_bank(self):
        w=self.w
        p=fit_material_acquisition_profile('Only 2',[AcquisitionObservation('a',10,8,10,10,2)],bank_scope='Bank 2')
        w.custom_acquisition_profiles={p.name:p};w.refresh_count_time_material_items(p.name)
        w.populate_table_rows(w.prediction_table,[('G1','0','0','0','0','0','0','45','1','2','N/A','120')],w.prediction_table.read_only_columns)
        self.flush()
        self.assertIn('1.50 h',w.prediction_time_label.text())
    def test_project_preserves_divisor_and_restores_estimate(self):
        w=self.w;w.time_estimate_divisor.setValue(40);w.add_prediction_row(omega=45,uamp_values=[80,120])
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'time.simsetup';w.save_project(path)
            w.time_estimate_divisor.setValue(80);w.load_project(path)
        self.flush()
        self.assertEqual(w.time_estimate_divisor.value(),40)
        self.assertIn('3.00 h',w.prediction_time_label.text())

if __name__=='__main__':unittest.main()

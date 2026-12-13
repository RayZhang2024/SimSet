import os,math,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import numpy as np
import pyvista as pv
from PyQt5.QtWidgets import QApplication,QDialog,QComboBox,QLineEdit,QTableWidget,QPlainTextEdit,QPushButton
from gui_app import MainWindow
from test_bank_acquisition import both_profile,bank_observations
from diffraction.acquisition import fit_material_acquisition_profile,MaterialAcquisitionProfile

class BankAcquisitionGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.w=MainWindow(enable_3d=False)
        self.w.save_material_acquisition_library=Mock()
        self.w.show_error=Mock()
        p=both_profile();self.w.custom_acquisition_profiles={p.name:p}
        self.w.refresh_count_time_material_items(p.name)
    def tearDown(self):self.w.close()
    @staticmethod
    def button(d,text):return next(b for b in d.findChildren(QPushButton) if b.text()==text)
    def test_material_dialog_rows_and_fits_stay_bank_specific(self):
        def inspect(d):
            if d.windowTitle()!='Manage Material Acquisition Calibrations':return QDialog.Rejected
            scope=d.findChild(QComboBox,'materialBankScope')
            self.assertNotIn('Combined fit',[scope.itemText(i) for i in range(scope.count())])
            table=d.findChild(QTableWidget,'calibrationMeasurements')
            self.assertEqual(table.columnCount(),6)
            self.assertEqual([table.cellWidget(r,5).currentData() for r in range(table.rowCount())],[1,1,2,2])
            self.button(d,'Fit Calibration').click()
            summary=d.findChild(QPlainTextEdit,'calibrationSummary').toPlainText()
            self.assertIn('Bank 1:',summary);self.assertIn('Bank 2:',summary)
            self.button(d,'Save Material').click()
            self.w.show_error.assert_not_called()
            self.assertAlmostEqual(self.w.custom_acquisition_profiles['Two banks'].for_bank(2).mu_per_mm,.08)
            return QDialog.Rejected
        with patch.object(QDialog,'exec_',inspect):self.w.open_material_acquisition_calibration_dialog()
    def test_scope_change_does_not_silently_reassign_other_bank_measurements(self):
        def inspect(d):
            scope = d.findChild(QComboBox, 'materialBankScope')
            table = d.findChild(QTableWidget, 'calibrationMeasurements')
            scope.setCurrentText('Bank 1')
            self.assertEqual(table.cellWidget(2,5).currentData(),2)
            self.button(d,'Save Material').click()
            self.w.show_error.assert_called()
            self.assertIn('other bank',self.w.show_error.call_args.args[1])
            return QDialog.Rejected
        with patch.object(QDialog,'exec_',inspect):
            self.w.open_material_acquisition_calibration_dialog()

    def test_legacy_both_remains_unassigned_in_editor(self):
        p=self.w.custom_acquisition_profiles['Two banks'].for_bank(1).to_dict()
        for key in ('schema_version','bank_profiles','requires_bank_assignment'):p.pop(key,None)
        p['bank_scope']='Combined fit'
        for row in p['observations']:row.pop('bank',None)
        self.w.custom_acquisition_profiles={'Two banks':MaterialAcquisitionProfile.from_dict(p)}
        def inspect(d):
            table=d.findChild(QTableWidget,'calibrationMeasurements')
            self.assertTrue(all(table.cellWidget(r,5).currentData() is None for r in range(table.rowCount())))
            self.assertIn('Legacy calibration',d.findChild(QPlainTextEdit,'calibrationSummary').toPlainText())
            self.button(d,'Save Material').click()
            self.w.show_error.assert_called()
            self.assertTrue(self.w.custom_acquisition_profiles['Two banks'].requires_bank_assignment)
            return QDialog.Rejected
        with patch.object(QDialog,'exec_',inspect):self.w.open_material_acquisition_calibration_dialog()
    def test_estimation_uses_selected_bank(self):
        def inspect(d):
            t=d.findChild(QTableWidget,'acquisitionEstimates')
            for col,value in [(1,'8'),(2,'15'),(4,'10')]:t.item(0,col).setText(value)
            t.cellWidget(0,5).setCurrentIndex(t.cellWidget(0,5).findData(2))
            self.button(d,'Estimate Missing').click()
            self.assertAlmostEqual(float(t.item(0,3).text()),3*math.exp(.08*15),places=5)
            return QDialog.Rejected
        with patch.object(QDialog,'exec_',inspect):self.w.open_acquisition_estimation_dialog()
    def test_paired_estimation_reports_shared_maximum(self):
        def inspect(d):
            if d.windowTitle()=='Required exposure for both banks':
                for i,value in enumerate(['15','25','8','10']):d.findChild(QLineEdit,f'bothBankInput{i}').setText(value)
                return QDialog.Accepted
            self.button(d,'Required exposure for both banks').click()
            t=d.findChild(QTableWidget,'acquisitionEstimates')
            self.assertEqual([t.cellWidget(i,5).currentData() for i in (1,2)],[1,2])
            text=d.findChild(QPlainTextEdit,'estimationStatus').toPlainText()
            self.assertIn('Shared exposure: 23 uAmp',text);self.assertIn('controlled by Bank 2',text)
            return QDialog.Rejected
        with patch.object(QDialog,'exec_',inspect):self.w.open_acquisition_estimation_dialog()
    def generate(self,profile):
        w=self.w;w.model_mesh=pv.Cube().triangulate()
        w.custom_acquisition_profiles={profile.name:profile};w.refresh_count_time_material_items(profile.name)
        w.target_uncertainty.setValue(10);w.slit_width.setValue(2);w.slit_height.setValue(2)
        w.collimator.setCurrentText('2')
        def paths(*args):
            yield
            return ({'average_length':15.},{'average_length':25.})
        w._iter_diffraction_bank_states_for_pose=paths
        w.populate_table_rows(w.prediction_table,[('G1','0','0','0',*(['']*7))],w.prediction_table.read_only_columns)
        w.generate_prediction_outputs()
        for _ in range(100):
            if w._prediction_job is None:break
            w._prediction_job.step()
        self.assertIsNone(w._prediction_job);w.show_error.assert_not_called()
    def test_prediction_uamp_columns_use_different_calibrations(self):
        self.generate(both_profile())
        self.assertEqual(self.w.prediction_table.item(0,9).text(),'2')
        self.assertEqual(self.w.prediction_table.item(0,10).text(),'23')
    def test_single_bank_prediction_and_scan_validation(self):
        p=fit_material_acquisition_profile('Only 2',[o for o in bank_observations() if o.bank==2],bank_scope='Bank 2')
        self.generate(p)
        self.assertEqual(self.w.prediction_table.item(0,9).text(),'N/A')
        self.assertIn('no Bank 1',self.w.prediction_table.item(0,9).toolTip())
        self.w.prompt_scan_file_options=lambda:('scan','Bank 2')
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'scan.txt'
            with patch('gui_app.QFileDialog.getSaveFileName',return_value=(str(path),'')):
                self.w.create_prediction_scan_file()
            self.w.show_error.assert_not_called();self.assertTrue(path.exists())
        self.w.prompt_scan_file_options=lambda:('scan','Both banks')
        self.w.create_prediction_scan_file()
        self.assertIn('UAmp1 is unavailable',self.w.show_error.call_args.args[1])

if __name__=='__main__':unittest.main()

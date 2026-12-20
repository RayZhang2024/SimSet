import os,tempfile,unittest,csv
from pathlib import Path
from unittest.mock import Mock,patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import numpy as np
import pyvista as pv
from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt
from gui_app import RIETVELD_COUNT_TIME_LAWS,MainWindow,stage_local_to_world
from prediction_io import PREDICTION_TABLE_HEADERS, PREDICTION_OMEGA_COLUMN as OMEGA, PREDICTION_PATH_COLUMNS as PATHS, PREDICTION_UAMP_COLUMNS as UAMP

class PathOptimisationGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.w=MainWindow(enable_3d=False)
        self.w.model_mesh=pv.Cube().triangulate()
        self.w.current_model_to_stage_transform=lambda:(np.eye(3),np.zeros(3),'manual')
        self.w.show_error=Mock()
        self.w.custom_acquisition_profiles={}
        # Exercise planning for a legacy project explicitly; new projects no longer have defaults.
        self.w.legacy_project_material_laws={'Al':RIETVELD_COUNT_TIME_LAWS['Al'].tolist()}
        self.w.refresh_count_time_material_items('Al')
        self.calls=[]
    def tearDown(self):self.w.close()
    def generate(self,optimise=True,angle=-45):
        w=self.w;w.pose_omega.setValue(angle)
        w.path_optimisation_checkbox.setChecked(optimise)
        values=[(20.,20.8),(22.,21.4),(25.,22.),(23.,23.7)]
        def paths(stage,omega):
            self.calls.append((stage.copy(),omega))
            yield
            row=int(round(-stage[0]));index=0 if omega==angle else 1
            required=values[row][index]
            return ({'average_length':required/2},{'average_length':required})
        w._iter_diffraction_bank_states_for_pose=paths
        w.populate_table_rows(w.prediction_table,[(f'G{i}',str(i),'0','0',*(['']*8)) for i in range(4)],w.prediction_table.read_only_columns)
        with patch('gui_app.enginx_rietveld_count_time_minutes',side_effect=lambda path,*args,**kwargs:path):
            w.generate_prediction_outputs()
            for _ in range(500):
                if w._prediction_job is None:break
                w._prediction_job.step()
        self.assertIsNone(w._prediction_job);w.show_error.assert_not_called()
    def test_checkbox_default_and_omega_position(self):
        self.assertFalse(self.w.path_optimisation_checkbox.isChecked())
        self.assertEqual(PREDICTION_TABLE_HEADERS[6:9],['Stage Z','Omega','Path 1'])
        self.assertIn(OMEGA,self.w.prediction_table.read_only_columns)
    def test_generation_selects_full_pose_with_previous_row_tolerance(self):
        self.generate()
        w=self.w;t=w.prediction_table
        self.assertEqual(len(self.calls),8)
        self.assertEqual([float(t.item(r,OMEGA).text()) for r in range(4)],[-45,-45,135,135])
        self.assertEqual(float(t.item(3,PATHS[1]).text()),23.7)
        self.assertEqual([t.item(3,c).text() for c in UAMP],['12.5','24.9'])
        self.assertFalse(t.item(0,OMEGA).flags() & Qt.ItemIsEditable)
        for r in range(4):
            readout=np.array([float(t.item(r,c).text()) for c in (4,5,6)])
            angle=float(t.item(r,OMEGA).text())
            np.testing.assert_allclose(stage_local_to_world(np.array([[r,0,0]]),readout,angle,np.zeros(3)),[[0,0,0]],atol=1e-12)
    def test_disabled_only_calculates_current_omega(self):
        self.generate(False,45)
        self.assertEqual(len(self.calls),4)
        self.assertEqual([float(self.w.prediction_table.item(r,OMEGA).text()) for r in range(4)],[45]*4)
    def test_optimisation_compares_margin_adjusted_unrounded_exposures(self):
        w = self.w
        w.pose_omega.setValue(-45)
        w.path_optimisation_checkbox.setChecked(True)
        def paths(stage, omega):
            yield
            value = 10.0 if omega == -45 else 9.04
            return ({"average_length": value}, {"average_length": value})
        w._iter_diffraction_bank_states_for_pose = paths
        w.populate_table_rows(w.prediction_table, [("G1", "0", "0", "0", *([""] * 8))], w.prediction_table.read_only_columns)
        with patch("gui_app.enginx_rietveld_count_time_minutes", side_effect=lambda path,*args,**kwargs: path):
            w.generate_prediction_outputs()
            for _ in range(100):
                if w._prediction_job is None:
                    break
                w._prediction_job.step()
        w.show_error.assert_not_called()
        # 0.96 raw difference becomes 1.008 with margin, so switching is justified.
        self.assertEqual(float(w.prediction_table.item(0, OMEGA).text()), 135)
        self.assertEqual(w.prediction_table.item(0, UAMP[1]).text(), "9.5")

    def test_scan_export_uses_each_row_not_current_viewer_omega(self):
        self.generate();w=self.w
        w.pose_omega.blockSignals(True);w.pose_omega.setValue(77);w.pose_omega.blockSignals(False)
        w.prompt_scan_file_options=lambda:('Optimised','Both banks')
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'scan.txt'
            with patch('gui_app.QFileDialog.getSaveFileName',return_value=(str(path),'')):
                w.create_prediction_scan_file()
            w.show_error.assert_not_called()
            rows=[line.split() for line in path.read_text().splitlines()[3:]]
            self.assertEqual([float(row[3]) for row in rows],[-45,-45,135,135])
            self.assertEqual([float(row[4]) for row in rows],[21.0,23.1,23.1,24.9])
    def test_row_preview_uses_saved_omega_without_clearing_predictions(self):
        self.generate();w=self.w
        w.prediction_table.blockSignals(True);w.prediction_table.setCurrentCell(2,1);w.prediction_table.blockSignals(False)
        self.assertTrue(w.move_selected_prediction_point_to_pivot())
        self.assertEqual(w.pose_omega.value(),135)
        self.assertEqual(float(w.prediction_table.item(0,OMEGA).text()),-45)
    def test_edit_invalidates_later_optimisation_decisions(self):
        self.generate();t=self.w.prediction_table
        t.item(1,1).setText('9')
        self.assertEqual(float(t.item(0,OMEGA).text()),-45)
        self.assertTrue(all(t.item(r,OMEGA).text()=='' for r in range(1,4)))
    def test_csv_round_trip_preserves_generated_omegas(self):
        self.generate();w=self.w
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'predictions.csv'
            with patch('gui_app.QFileDialog.getSaveFileName',return_value=(str(path),'')):
                w.save_prediction_csv_dialog()
            w.load_prediction_csv(path)
        self.assertEqual([float(w.prediction_table.item(r,OMEGA).text()) for r in range(4)],[-45,-45,135,135])
        self.assertEqual(w.prediction_table.item(3,UAMP[1]).text(),'24.9')
    def test_project_round_trip_preserves_checkbox_and_row_omegas(self):
        self.generate();w=self.w
        # Do not persist any real user's custom material library during the test.
        w.save_material_acquisition_library=Mock()
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'example.simsetup';w.save_project(path)
            w.path_optimisation_checkbox.setChecked(False)
            w.load_project(path)
        self.assertTrue(w.path_optimisation_checkbox.isChecked())
        self.assertEqual([float(w.prediction_table.item(r,OMEGA).text()) for r in range(4)],[-45,-45,135,135])
        self.assertEqual(w.prediction_table.item(3,UAMP[1]).text(),'24.9')
    def test_toggle_invalidates_old_generated_results(self):
        self.generate();self.w.path_optimisation_checkbox.setChecked(False)
        self.assertTrue(all(self.w.prediction_table.item(r,OMEGA).text()=='' for r in range(4)))

if __name__=='__main__':unittest.main()

import os,math,tempfile,unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import Mock,patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PyQt5.QtWidgets import QApplication,QDialog,QTableWidget,QPushButton
from diffraction.acquisition import AcquisitionObservation,fit_material_acquisition_profile,save_material_acquisition_profiles,load_material_acquisition_profiles
from test_bank_acquisition import bank_observations,both_profile
from gui_app import MainWindow

class CalibrationRecordTests(unittest.TestCase):
    def test_optional_records_round_trip_and_do_not_change_fitting(self):
        observations=bank_observations()
        recorded=[replace(o,slit_distance_mm=500.,chopper_frequency_hz=25.,jaw_1_size_mm='4 x 4',jaw_2_size_mm='3.5') for o in observations]
        original=both_profile()
        profile=fit_material_acquisition_profile('Recorded',recorded,bank_scope='Both banks independently')
        for bank in (1,2):
            self.assertAlmostEqual(profile.required_uamp(15,8,10,bank=bank),original.required_uamp(15,8,10,bank=bank))
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'materials.json';save_material_acquisition_profiles(path,[profile]);restored=load_material_acquisition_profiles(path)['Recorded']
        for item in list(restored.observations)+[o for child in restored.bank_profiles for o in child.observations]:
            self.assertEqual(item.slit_distance_mm,500)
            self.assertEqual(item.chopper_frequency_hz,25)
            self.assertEqual(item.jaw_1_size_mm,'4 x 4')
            self.assertEqual(item.jaw_2_size_mm,'3.5')
    def test_older_measurements_and_blank_records_remain_valid(self):
        old=dict(label='old',path_length_mm=10,gauge_volume_mm3=8,exposure_uamp=2,uncertainty=10)
        item=AcquisitionObservation.from_dict(old)
        self.assertIsNone(item.slit_distance_mm);self.assertIsNone(item.chopper_frequency_hz)
        self.assertIsNone(item.jaw_1_size_mm);self.assertIsNone(item.jaw_2_size_mm)
        item=AcquisitionObservation.from_dict(dict(old,slit_distance_mm='',chopper_frequency_hz=' ',jaw_1_size_mm=' '))
        self.assertIsNone(item.slit_distance_mm);self.assertIsNone(item.chopper_frequency_hz);self.assertIsNone(item.jaw_1_size_mm)
    def test_numeric_records_are_validated_and_zero_preserved(self):
        base=bank_observations()[0]
        self.assertEqual(replace(base,slit_distance_mm=0,chopper_frequency_hz=0).to_dict()['chopper_frequency_hz'],0)
        for key in ('slit_distance_mm','chopper_frequency_hz'):
            for value in (-1,math.inf,math.nan):
                with self.assertRaises(ValueError):replace(base,**{key:value})

class CalibrationRecordGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_edit_save_and_reload_optional_record_fields(self):
        w=MainWindow(enable_3d=False);profile=both_profile();w.custom_acquisition_profiles={profile.name:profile}
        w.refresh_count_time_material_items(profile.name);w.show_error=Mock();w.save_material_acquisition_library=Mock()
        def inspect(dialog):
            table=dialog.findChild(QTableWidget,'calibrationMeasurements')
            self.assertEqual(table.columnCount(),10)
            self.assertEqual([table.item(0,c).text() for c in range(6,10)],['']*4)
            for column,text in enumerate(['500','25','4 x 4','3.5'],6):table.item(0,column).setText(text)
            next(b for b in dialog.findChildren(QPushButton) if b.text()=='Save Material').click()
            w.show_error.assert_not_called()
            item=w.custom_acquisition_profiles[profile.name].observations[0]
            self.assertEqual(item.slit_distance_mm,500);self.assertEqual(item.chopper_frequency_hz,25)
            self.assertEqual(item.jaw_1_size_mm,'4 x 4');self.assertEqual(item.jaw_2_size_mm,'3.5')
            self.assertEqual(table.item(0,6).text(),'500.0');self.assertEqual(table.item(0,8).text(),'4 x 4')
            self.assertTrue(all(getattr(w.custom_acquisition_profiles[profile.name].observations[1],name) is None for name in ('slit_distance_mm','chopper_frequency_hz','jaw_1_size_mm','jaw_2_size_mm')))
            return QDialog.Rejected
        try:
            with patch.object(QDialog,'exec_',inspect):w.open_material_acquisition_calibration_dialog()
        finally:w.close()

if __name__=='__main__':unittest.main()

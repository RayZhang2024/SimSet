import os,math,tempfile,unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import Mock,patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PyQt5.QtWidgets import QApplication,QDialog,QTableWidget,QPushButton,QLineEdit
from diffraction.acquisition import AcquisitionObservation,fit_material_acquisition_profile,save_material_acquisition_profiles,load_material_acquisition_profiles
from test_bank_acquisition import bank_observations,both_profile
from gui_app import MainWindow

class CalibrationRecordTests(unittest.TestCase):
    def test_material_information_round_trip_and_legacy_defaults(self):
        from diffraction.acquisition import MaterialAcquisitionProfile
        from diffraction.material_library import MaterialRecord, MaterialLibrary, checked_profile
        original=both_profile()
        information={'alloy_name':'IN718','manufacturing':'Forged','heat_treatment':'Aged',
                     'created_by':'Scientist','created_date':'2026-12-20','edited_by':'Reviewer',
                     'edited_date':'2026-12-20','notes':'Lot 42','future_field':'Preserved'}
        settings={'slit_distance_mm':-300.,'chopper_frequency_hz':25.,'jaw_1_size_mm':'4 x 4','jaw_2_size_mm':'3'}
        profile=replace(original,material_info=information,calibration_settings=settings)
        record=MaterialRecord.local(profile)
        restored=MaterialRecord.from_dict(record.to_dict())
        self.assertEqual(restored.profile.material_info,information)
        self.assertEqual(restored.profile.calibration_settings,settings)
        self.assertEqual(checked_profile(profile.to_dict(),publish=True).material_info,information)
        with tempfile.TemporaryDirectory() as folder:
            library=MaterialLibrary(Path(folder)/'materials.json')
            library.save_local(profile)
            reloaded=MaterialLibrary(Path(folder)/'materials.json')
            self.assertEqual(next(iter(reloaded.personal.values())).profile.material_info,information)
            self.assertEqual(next(iter(reloaded.personal.values())).profile.calibration_settings,settings)
            library.install_shared([record])
            self.assertEqual(library.shared[record.id].profile.material_info,information)
            self.assertEqual(library.shared[record.id].profile.calibration_settings,settings)
        for bank in (1,2):
            self.assertEqual(profile.required_uamp(15,8,10,bank=bank),original.required_uamp(15,8,10,bank=bank))
        old=original.to_dict();old.pop('material_info')
        self.assertEqual(MaterialAcquisitionProfile.from_dict(old).material_info,{})
        for bad in (None,[],{'notes':42}):
            with self.assertRaises(ValueError):MaterialAcquisitionProfile.from_dict(dict(old,material_info=bad))
        old.pop('calibration_settings')
        self.assertEqual(MaterialAcquisitionProfile.from_dict(old).calibration_settings,{})
        for bad in (None,[],{'unknown':42},{'slit_distance_mm':math.nan},{'chopper_frequency_hz':-1}):
            with self.assertRaises(ValueError):MaterialAcquisitionProfile.from_dict(dict(old,calibration_settings=bad))
    def test_optional_records_round_trip_and_do_not_change_fitting(self):
        observations=bank_observations()
        recorded=[replace(o,slit_distance_mm=-500.,chopper_frequency_hz=25.,jaw_1_size_mm='4 x 4',jaw_2_size_mm='3.5') for o in observations]
        original=both_profile()
        profile=fit_material_acquisition_profile('Recorded',recorded,bank_scope='Both banks independently')
        from diffraction.material_library import MaterialRecord, checked_profile
        checked=checked_profile(MaterialRecord.from_dict(MaterialRecord.local(profile).to_dict()).profile.to_dict(),publish=True)
        self.assertEqual(checked.observations[0].slit_distance_mm,-500)
        for bank in (1,2):
            self.assertAlmostEqual(profile.required_uamp(15,8,10,bank=bank),original.required_uamp(15,8,10,bank=bank))
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'materials.json';save_material_acquisition_profiles(path,[profile]);restored=load_material_acquisition_profiles(path)['Recorded']
        for item in list(restored.observations)+[o for child in restored.bank_profiles for o in child.observations]:
            self.assertEqual(item.slit_distance_mm,-500)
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
            for value in ((-1,math.inf,math.nan) if key=='chopper_frequency_hz' else (math.inf,math.nan)):
                with self.assertRaises(ValueError):replace(base,**{key:value})

class CalibrationRecordGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_mixed_legacy_settings_preserved_until_explicit_replacement(self):
        original=both_profile()
        observations=[replace(o,slit_distance_mm=(-5 if i==0 else 10),chopper_frequency_hz=25)
                      for i,o in enumerate(original.observations)]
        profile=fit_material_acquisition_profile(original.name,observations,bank_scope='Both banks independently')
        w=MainWindow(enable_3d=False);w.custom_acquisition_profiles={profile.name:profile}
        w.refresh_count_time_material_items(profile.name);w.show_error=Mock();w.save_material_acquisition_library=Mock()
        def inspect(dialog):
            field=dialog.findChild(QLineEdit,'calibrationSetting_slit_distance_mm')
            self.assertEqual(field.text(),'Mixed legacy values')
            save=next(b for b in dialog.findChildren(QPushButton) if b.text()=='Save Material')
            save.click();w.show_error.assert_not_called()
            saved=w.custom_acquisition_profiles[profile.name]
            self.assertEqual([o.slit_distance_mm for o in saved.observations],[-5]+[10]*(len(observations)-1))
            self.assertEqual(saved.calibration_settings,{'chopper_frequency_hz':25.})
            self.assertNotIn('slit_distance_mm',saved.calibration_settings)
            for bank in (1,2):self.assertEqual(saved.required_uamp(15,8,10,bank=bank),profile.required_uamp(15,8,10,bank=bank))
            field.setText('-12.5');save.click();w.show_error.assert_not_called()
            saved=w.custom_acquisition_profiles[profile.name]
            self.assertEqual(saved.calibration_settings['slit_distance_mm'],-12.5)
            self.assertTrue(all(o.slit_distance_mm is None for o in saved.observations))
            field.clear();save.click();self.assertNotIn('slit_distance_mm',w.custom_acquisition_profiles[profile.name].calibration_settings)
            return QDialog.Rejected
        try:
            with patch.object(QDialog,'exec_',inspect):w.open_material_acquisition_calibration_dialog()
        finally:w.close()
    def test_edit_save_and_reload_optional_record_fields(self):
        w=MainWindow(enable_3d=False);profile=both_profile();w.custom_acquisition_profiles={profile.name:profile}
        w.refresh_count_time_material_items(profile.name);w.show_error=Mock();w.save_material_acquisition_library=Mock()
        def inspect(dialog):
            table=dialog.findChild(QTableWidget,'calibrationMeasurements')
            self.assertEqual(table.columnCount(),6)
            self.assertGreaterEqual(table.minimumHeight(),210)
            from PyQt5.QtWidgets import QScrollArea
            scroll=dialog.findChild(QScrollArea,'materialCalibrationScroll')
            self.assertIsNotNone(scroll)
            self.assertTrue(scroll.widgetResizable())
            self.assertLess(sum(table.columnWidth(i) for i in range(6)),600)
            from PyQt5.QtWidgets import QHBoxLayout
            buttons=[next(b for b in dialog.findChildren(QPushButton) if b.text()==label)
                     for label in ('Add Measurement','Remove Selected','Fit Calibration','Save Material','Close')]
            dialog.resize(780,600);dialog.show();self.app.processEvents()
            self.assertGreater(scroll.verticalScrollBar().maximum(),0)
            self.assertLessEqual(table.geometry().bottom(),buttons[0].geometry().top())
            self.assertTrue(any(all(layout.indexOf(button)>=0 for button in buttons)
                                for layout in dialog.findChildren(QHBoxLayout)))
            keys=('slit_distance_mm','chopper_frequency_hz','jaw_1_size_mm','jaw_2_size_mm')
            for key,text in zip(keys,['-500','25','4 x 4','3.5']):
                dialog.findChild(QLineEdit,'calibrationSetting_'+key).setText(text)
            next(b for b in dialog.findChildren(QPushButton) if b.text()=='Save Material').click()
            w.show_error.assert_not_called()
            saved=w.custom_acquisition_profiles[profile.name]
            self.assertEqual(saved.calibration_settings,dict(zip(keys,[-500.,25.,'4 x 4','3.5'])))
            self.assertEqual(dialog.findChild(QLineEdit,'calibrationSetting_slit_distance_mm').text(),'-500.0')
            from diffraction.material_library import MaterialRecord,checked_profile
            self.assertEqual(checked_profile(MaterialRecord.from_dict(MaterialRecord.local(saved).to_dict()).profile.to_dict(),publish=True).calibration_settings,saved.calibration_settings)
            self.assertTrue(all(getattr(w.custom_acquisition_profiles[profile.name].observations[1],name) is None for name in ('slit_distance_mm','chopper_frequency_hz','jaw_1_size_mm','jaw_2_size_mm')))
            return QDialog.Rejected
        try:
            with patch.object(QDialog,'exec_',inspect):w.open_material_acquisition_calibration_dialog()
        finally:w.close()

    def test_simplified_editor_preserves_legacy_settings_and_material_information(self):
        from diffraction.acquisition import fit_material_acquisition_profile
        profile=fit_material_acquisition_profile('Legacy',bank_observations()[:1],bank_scope='Bank 1',
                    supplied_mu_per_mm=0.123456789,uncertainty_metric='Legacy metric')
        profile=replace(profile,material_info={'created_by':'Original','created_date':'2020-01-02','future':'Keep'})
        w=MainWindow(enable_3d=False);w.custom_acquisition_profiles={profile.name:profile}
        w.refresh_count_time_material_items(profile.name);w.show_error=Mock();w.save_material_acquisition_library=Mock()
        def inspect(dialog):
            for name in ('materialUncertaintyMetric','materialExposureUnit','bank1Mu','bank2Mu'):
                self.assertTrue(dialog.findChild(QLineEdit,name).isHidden())
            table=dialog.findChild(QTableWidget,'calibrationMeasurements')
            self.assertEqual(table.horizontalHeaderItem(4).text().replace('\n',' '),'Fitting uncertainty (microstrain)')
            self.assertLess(sum(table.columnWidth(i) for i in range(6)),600)
            dialog.findChild(QLineEdit,'materialInfo_alloy_name').setText('IN718')
            dialog.findChild(QLineEdit,'materialInfo_edited_by').setText('Editor')
            next(b for b in dialog.findChildren(QPushButton) if b.text()=='Save Material').click()
            w.show_error.assert_not_called()
            saved=w.custom_acquisition_profiles[profile.name]
            self.assertEqual(saved.material_info['created_by'],'Original')
            self.assertEqual(saved.material_info['created_date'],'2020-01-02')
            self.assertEqual(saved.material_info['alloy_name'],'IN718')
            self.assertEqual(saved.material_info['edited_by'],'Editor')
            self.assertEqual(saved.material_info['future'],'Keep')
            self.assertTrue(saved.material_info['edited_date'])
            self.assertEqual(saved.uncertainty_metric,'Legacy metric')
            self.assertEqual(saved.exposure_unit,'uAmp')
            self.assertAlmostEqual(saved.mu_per_mm,profile.mu_per_mm,places=7)
            return QDialog.Rejected
        try:
            with patch.object(QDialog,'exec_',inspect):w.open_material_acquisition_calibration_dialog()
        finally:w.close()

if __name__=='__main__':unittest.main()

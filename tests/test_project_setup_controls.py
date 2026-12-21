import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import Qt, QRect
from PyQt5.QtGui import QFontMetrics
from PyQt5.QtWidgets import QApplication, QComboBox, QDoubleSpinBox, QFormLayout, QSizePolicy
from diffraction.acquisition import AcquisitionObservation, fit_material_acquisition_profile
from gui_app import MainWindow, PlanningMaterialComboBox


class ProjectSetupControlsTests(unittest.TestCase):
    def test_plan_fields_expand_and_labels_end_near_fields(self):
        window=self.window()
        setup=window.count_time_material_proxy.parentWidget()
        for group,field in ((setup,window.count_time_material_proxy),
                            (window.manual_tx.parentWidget(),window.manual_tx),
                            (window.pose_x.parentWidget(),window.pose_x)):
            group.setParent(None);self.addCleanup(group.close)
            layout=group.layout()
            layout.setGeometry(QRect(0,0,1000,600))
            self.assertEqual(layout.fieldGrowthPolicy(),QFormLayout.AllNonFixedFieldsGrow)
            self.assertEqual(field.sizePolicy().horizontalPolicy(),QSizePolicy.Expanding)
            self.assertGreaterEqual(field.width(),120)
            label=layout.labelForField(field)
            self.assertLessEqual(field.geometry().left()-label.geometry().right(),4)
            initial=field.width()
            layout.setGeometry(QRect(0,0,1200,600))
            self.assertGreater(field.width(),initial)
            layout.setGeometry(QRect(0,0,280,600))
            self.assertGreaterEqual(field.geometry().left(),0)
            self.assertLess(field.geometry().right(),280)

    def test_material_popup_and_selected_name_remain_accessible(self):
        window=self.window()
        name='IN718 LPBF aged r123'
        window.custom_acquisition_profiles[name]=fit_material_acquisition_profile(
            name,[AcquisitionObservation('a',10,8,10,10,1)],bank_scope='Bank 1')
        window.refresh_count_time_material_items(name)
        combo=window.count_time_material_proxy
        self.assertIsInstance(combo,PlanningMaterialComboBox)
        self.assertEqual(combo.toolTip(),name)
        self.assertGreater(combo.maximumWidth(),150)
        combo.showPopup();self.app.processEvents()
        text_width=QFontMetrics(combo.font()).horizontalAdvance(name)
        self.assertGreaterEqual(combo.view().minimumWidth(),text_width+48)
        combo.hidePopup()
        very_long='Alloy '+('long description '*100)
        combo.addItem(very_long);combo.setCurrentText(very_long)
        combo.showPopup();self.app.processEvents()
        self.assertEqual(combo.toolTip(),very_long)
        self.assertEqual(combo.view().textElideMode(),Qt.ElideNone)
        self.assertEqual(combo.view().horizontalScrollBarPolicy(),Qt.ScrollBarAsNeeded)
        self.assertLessEqual(combo.view().minimumWidth(),combo.screen().availableGeometry().width()-24)
        combo.hidePopup()
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self):
        window = MainWindow(enable_3d=False)
        self.addCleanup(window.close)
        window.save_material_acquisition_library = Mock()
        window.custom_acquisition_profiles = {}
        window.refresh_count_time_material_items("Al")
        return window

    @staticmethod
    def quick_controls(window):
        group = window.count_time_material_proxy.parentWidget()
        width, height, uncertainty = group.findChildren(QDoubleSpinBox)
        collimator, material = group.findChildren(QComboBox)
        return width, height, uncertainty, collimator, material

    def test_saved_settings_match_display_and_calculation_controls_after_reopening(self):
        source = self.window()
        custom = fit_material_acquisition_profile(
            "Project alloy", [AcquisitionObservation("a", 10, 8, 10, 10, 2)], bank_scope="Bank 2"
        )
        nickel = fit_material_acquisition_profile(
            "Nickel calibration", [AcquisitionObservation("n", 10, 8, 10, 10, 1)], bank_scope="Bank 1"
        )
        source.custom_acquisition_profiles[nickel.name] = nickel
        source.custom_acquisition_profiles[custom.name] = custom
        source.refresh_count_time_material_items()
        width, height, uncertainty, collimator, material = self.quick_controls(source)
        width.setValue(3)
        height.setValue(5)
        uncertainty.setValue(237)
        collimator.setCurrentText("2")
        with tempfile.TemporaryDirectory() as folder:
            for name in (nickel.name, custom.name):
                with self.subTest(material=name):
                    material.setCurrentText(name)
                    path = Path(folder) / "setup.simsetup"
                    source.save_project(path)
                    restored = self.window()
                    visible = self.quick_controls(restored)
                    changes = []
                    for control in visible:
                        signal = control.valueChanged if isinstance(control, QDoubleSpinBox) else control.currentTextChanged
                        signal.connect(changes.append)
                    restored.load_project(path)
                    self.app.processEvents()
                    self.assertEqual(changes, [])
                    underlying = (restored.slit_width, restored.slit_height, restored.target_uncertainty,
                                  restored.collimator, restored.count_time_material)
                    for w, h, u, c, m in (visible, underlying):
                        self.assertEqual((w.value(), h.value(), u.value(), c.currentText(), m.currentText()),
                                         (3, 5, 237, "2", name))
                    visible[2].setValue(175)
                    self.assertEqual(restored.target_uncertainty.value(), 175)
                    restored.count_time_material.setCurrentText(nickel.name)
                    self.assertEqual(visible[4].currentText(), nickel.name)

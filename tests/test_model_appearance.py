import os,sys,tempfile,unittest,zipfile,json
from pathlib import Path
from unittest.mock import Mock,patch
os.environ['QT_QPA_PLATFORM']='offscreen'
import pyvista as pv
from PyQt5.QtWidgets import QApplication
from PyQt5.QtGui import QColor
from gui_app import MainWindow,PROJECT_MANIFEST_NAME
class AppearanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):self.w=MainWindow(enable_3d=False)
    def tearDown(self):self.w.close()
    def test_updates_actor_without_scene_or_prediction_recalculation(self):
        w=self.w;actor=pv.Actor(mapper=pv.DataSetMapper(dataset=pv.Cube()))
        plotter=Mock();plotter.renderer.actors={'sample_model':actor};w.plotter=plotter
        w.update_scene=Mock();w.clear_prediction_generated_values=Mock()
        with patch('gui_app.QColorDialog.getColor',return_value=QColor('#336699')):w.choose_model_colour()
        w.model_transparency_spin.setValue(65)
        self.assertAlmostEqual(actor.GetProperty().GetOpacity(),0.35)
        self.assertEqual(tuple(round(x,2) for x in actor.GetProperty().GetColor()),(.2,.4,.6))
        w.update_scene.assert_not_called();w.clear_prediction_generated_values.assert_not_called()
        w.plotter=None
    def test_cancel_colour_and_project_roundtrip_and_legacy_defaults(self):
        w=self.w
        self.assertEqual(w.model_colour,'#89b4fa');self.assertEqual(w.model_transparency_spin.value(),70)
        with patch('gui_app.QColorDialog.getColor',return_value=QColor()):w.choose_model_colour()
        self.assertEqual(w.model_colour,'#89b4fa')
        w.model_colour='#123456';w.model_transparency_spin.setValue(42)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'appearance.simsetup';w.save_project(path)
            w.model_colour='#ffffff';w.model_transparency_spin.setValue(0);w.load_project(path)
            self.assertEqual(w.model_colour,'#123456');self.assertEqual(w.model_transparency_spin.value(),42)
            payload=w.build_project_payload();payload['view'].pop('model_colour');payload['view'].pop('model_transparency_percent')
            with zipfile.ZipFile(path,'w') as archive:archive.writestr(PROJECT_MANIFEST_NAME,json.dumps(payload))
            w.load_project(path)
            self.assertEqual(w.model_colour,'#89b4fa');self.assertEqual(w.model_transparency_spin.value(),70)
if __name__=='__main__':unittest.main()

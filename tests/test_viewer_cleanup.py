import ast,os,unittest
from pathlib import Path
from unittest.mock import Mock
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PyQt5.QtGui import QCloseEvent
from PyQt5.QtWidgets import QApplication
import gui_app

class ViewerCleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_main_window_has_one_shutdown_handler(self):
        tree=ast.parse(Path(gui_app.__file__).read_text(encoding='utf-8'))
        main=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='MainWindow')
        self.assertEqual(sum(isinstance(n,ast.FunctionDef) and n.name=='closeEvent' for n in main.body),1)
    def test_tasks_stop_before_viewers_close_and_cleanup_is_idempotent(self):
        w=gui_app.MainWindow(enable_3d=False);order=[]
        w._live_path_key='pending'
        w._live_path_task=Mock();w._live_path_task.cancel.side_effect=lambda:order.append('live stop')
        w._prediction_job=Mock();job=w._prediction_job;job.cancel.side_effect=lambda:order.append('prediction stop')
        w._prediction_progress=Mock()
        picker=Mock();picker.cleanup_plotter.side_effect=lambda:order.append('picker close')
        w.point_picker_panel=picker
        plotter=Mock();plotter.close.side_effect=lambda:order.append('viewer close');w.plotter=plotter
        w.closeEvent(QCloseEvent())
        self.assertEqual(order,['live stop','prediction stop','picker close','viewer close'])
        self.assertIsNone(w._live_path_key);self.assertIsNone(w.plotter);self.assertIsNone(w._prediction_job)
        w.closeEvent(QCloseEvent());plotter.close.assert_called_once()
        w.close()
    def test_late_refresh_does_not_touch_a_closing_viewer(self):
        w=gui_app.MainWindow(enable_3d=False)
        w._closing_scene=True;w.enable_3d=True;plotter=Mock();w.plotter=plotter
        w.update_scene()
        self.assertEqual(plotter.mock_calls,[])
        w.enable_3d=False;w.close()

if __name__=='__main__':unittest.main()

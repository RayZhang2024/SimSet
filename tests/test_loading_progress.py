import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from pathlib import Path
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PyQt5.QtWidgets import QApplication

from diffraction.models import FocusedSpectrum
from diffraction.tab import DiffractionTab


def spectrum(name='sample.his', bank=1):
    return FocusedSpectrum(Path(name), np.arange(10., 30.), np.ones(20), bank_number=bank)


class LoadingProgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tab = DiffractionTab()
        self.addCleanup(self.tab.close)
        self.tab.update_plot = lambda: None

    def wait_done(self):
        deadline = time.monotonic() + 10
        while self.tab._load_thread is not None and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.005)
        self.assertIsNone(self.tab._load_thread)

    def test_stop_after_current_file_keeps_results_and_restores_controls(self):
        started, release = threading.Event(), threading.Event()
        calls = []
        def load(path):
            calls.append(path.name)
            started.set()
            release.wait(5)
            return spectrum(path.name)
        with patch('diffraction.loading_worker.load_focused_spectrum', side_effect=load):
            try:
                self.tab.load_spectrum_paths([Path('a.his'), Path('b.his'), Path('c.his')])
                deadline = time.monotonic() + 5
                while not started.is_set() and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(.005)
                self.assertTrue(started.is_set())
                self.assertEqual(self.tab.cancel_batch_button.text(), 'Stop loading')
                self.assertEqual(self.tab.batch_progress.format(), '%v / %m')
                self.assertFalse(self.tab.batch_fit_button.isEnabled())
                self.tab.fit_batch()
                self.tab.cancel_batch_fit()
            finally:
                release.set()
            self.wait_done()
        self.assertEqual(calls, ['a.his'])
        self.assertEqual(len(self.tab.spectra), 1)
        self.assertEqual(self.tab.batch_progress.value(), 1)
        self.assertTrue(self.tab.batch_fit_button.isEnabled())
        self.assertTrue(self.tab.load_button.isEnabled())
        self.assertEqual(self.tab.cancel_batch_button.text(), 'Cancel batch')

    def test_failed_file_multibank_and_normalization(self):
        self.tab.active_raw_calibration = object()
        self.tab.calibration_result = object()
        self.tab.vanadium_spectrum = object()
        corrected = spectrum('corrected.his')
        def load(path):
            if path.name == 'bad.his':
                raise ValueError('bad data')
            return spectrum(path.name)
        with patch('diffraction.loading_worker.load_focused_spectrum', side_effect=load), \
             patch('diffraction.loading_worker.analyze_sample_nexus', return_value=[spectrum('raw.nxs', 1), spectrum('raw.nxs', 2)]), \
             patch('diffraction.loading_worker.apply_vanadium_normalization', return_value=SimpleNamespace(corrected_spectrum=corrected)):
            self.tab.load_spectrum_paths([Path('bad.his'), Path('raw.nxs'), Path('good.his')])
            self.wait_done()
        self.assertEqual(self.tab.batch_progress.value(), 3)
        self.assertEqual(len(self.tab.spectra), 3)
        self.assertEqual(len(self.tab._load_errors), 1)
        self.assertIsNone(self.tab.corrected_spectra[0])
        self.assertIs(self.tab.corrected_spectra[2], corrected)
        self.assertTrue(self.tab.fit_button.isEnabled())

    def test_missing_nexus_calibration_does_not_discard_other_files(self):
        with patch('diffraction.loading_worker.load_focused_spectrum', return_value=spectrum()):
            self.tab.load_spectrum_paths([Path('raw.nxs'), Path('good.his')])
            self.wait_done()
        self.assertEqual(len(self.tab.spectra), 1)
        self.assertIn('calibration JSON', self.tab._load_errors[0])

    def test_shutdown_waits_for_active_read_without_starting_next_file(self):
        started, release = threading.Event(), threading.Event()
        calls = []
        def load(path):
            calls.append(path.name)
            started.set()
            release.wait(5)
            return spectrum(path.name)
        with patch('diffraction.loading_worker.load_focused_spectrum', side_effect=load):
            self.tab.load_spectrum_paths([Path('a.his'), Path('b.his')])
            self.assertTrue(started.wait(5))
            timer = threading.Timer(.05, release.set)
            timer.start()
            try:
                self.tab._shutdown_loading()
            finally:
                release.set()
                timer.join()
            self.wait_done()
        self.assertEqual(calls, ['a.his'])


if __name__ == '__main__':
    unittest.main()

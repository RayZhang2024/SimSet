from dataclasses import replace
import os
from pathlib import Path
import unittest

import numpy as np

from diffraction.batch_fitting import SpectrumFitRecord, SpectrumFitRequest, fit_spectrum
from diffraction.gsas_exp import generate_phase_reflections
from diffraction.models import (
    AXIS_D_SPACING, FIT_SCOPE_PATTERN, PAWLEY_WIDTH_CONSTANT, FitQuality, FittingSettings, FocusedSpectrum,
    PeakComponentResult, PeakFitResult, PhaseModel,
)
from diffraction.profiles import PROFILE_PSEUDO_VOIGT, evaluate_peak_profile
from diffraction.sequential_fitting import acceptable, compatibility_key, run_with_seed, seed_from_record


def request(bank=1):
    x = np.linspace(1.8, 2.2, 301)
    y = 10 + 100 * np.exp(-4 * np.log(2) * ((x - 2.0) / 0.025) ** 2)
    spectrum = FocusedSpectrum(Path('sample.his'), x, y, native_axis=AXIS_D_SPACING, bank_number=bank)
    settings = FittingSettings(peak_profile_key=PROFILE_PSEUDO_VOIGT, polynomial_order=0,
                               batch_sequential_initialisation=True)
    return SpectrumFitRequest(0, spectrum, settings, None, AXIS_D_SPACING, 'raw', (1.8, 2.2))


def record(req, rwp):
    component = PeakComponentResult(2.0, 0.025, 100, 2.5, 0.4)
    result = PeakFitResult('Pseudo-Voigt', 2.0, None, 0.025, None, 100, 2.5, 0.4, (10,),
                           FitQuality(rwp * rwp, 1, rwp, 301), {'eta': 0.4}, (component,))
    return SpectrumFitRecord(0, req.spectrum, req.settings, AXIS_D_SPACING, AXIS_D_SPACING,
                             'raw', req.selected_range, result, None, None, None)


class SequentialFittingTests(unittest.TestCase):
    def test_settings_dialog_uses_defaults_and_retains_explicit_changes(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PyQt5.QtWidgets import QApplication
        from diffraction.tab import DiffractionTab, FittingSettingsDialog
        app = QApplication.instance() or QApplication([])
        type(self).app = app
        tab = DiffractionTab()
        self.addCleanup(tab.close)
        dialog = FittingSettingsDialog(tab)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.background_order_spin.value(), 3)
        self.assertTrue(dialog.use_uncertainties_check.isChecked())
        self.assertTrue(dialog.sequential_check.isChecked())
        dialog.background_order_spin.setValue(1)
        dialog.use_uncertainties_check.setChecked(False)
        dialog.sequential_check.setChecked(False)
        dialog.apply_settings()
        reopened = FittingSettingsDialog(tab)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.background_order_spin.value(), 1)
        self.assertFalse(reopened.use_uncertainties_check.isChecked())
        self.assertFalse(reopened.sequential_check.isChecked())
        app.processEvents()

    def test_pawley_reuses_lattice_and_shape_on_next_spectrum(self):
        phase = PhaseModel(1, 'Cubic', 4, 4, 4, 90, 90, 90, 'F m -3 m')
        settings = FittingSettings(fit_scope=FIT_SCOPE_PATTERN, pattern_profile_key=PROFILE_PSEUDO_VOIGT,
                                   polynomial_order=0, use_uncertainties=False,
                                   pawley_width_model=PAWLEY_WIDTH_CONSTANT, max_evaluations=5000,
                                   pawley_reflection_margin_percent=0, batch_sequential_initialisation=True)
        def make_request(a, index):
            actual = replace(phase, a=a, b=a, c=a)
            x = np.linspace(1.75, 2.5, 700)
            y = np.full_like(x, 3.0)
            for reflection in generate_phase_reflections(actual, x.min(), x.max()):
                y += 100 * evaluate_peak_profile(PROFILE_PSEUDO_VOIGT, x, reflection.d_spacing, 0.008, eta=0.4)
            spectrum = FocusedSpectrum(Path(f'run{index}.xye'), x, y, native_axis=AXIS_D_SPACING, bank_number=1)
            return SpectrumFitRequest(index, spectrum, settings, phase, AXIS_D_SPACING, 'raw', (1.75, 2.5))
        first = fit_spectrum(make_request(3.999, 0))
        seed = seed_from_record(first)
        self.assertAlmostEqual(seed.lattice['a'], 3.999, delta=0.0005)
        self.assertIn('eta', seed.profile)
        second = fit_spectrum(replace(make_request(4.001, 1), seed=seed))
        self.assertTrue(acceptable(second))
        self.assertAlmostEqual(second.result.lattice_parameters['a'], 4.001, delta=0.0005)
        self.assertLess(second.result.quality.rwp_percent, 1)

    def test_unknown_hkl_seed_does_not_move_peak_guesses(self):
        phase = PhaseModel(1, 'Cubic', 4, 4, 4, 90, 90, 90, 'F m -3 m')
        req = request()
        x = np.linspace(1.75, 2.5, 700)
        y = np.full_like(x, 3.0)
        for reflection in generate_phase_reflections(phase, x.min(), x.max()):
            y += 100 * evaluate_peak_profile(PROFILE_PSEUDO_VOIGT, x, reflection.d_spacing, 0.008, eta=0.4)
        req = replace(req, phase=phase, spectrum=replace(req.spectrum, x=x, y=y), selected_range=(1.75, 2.5))
        first = fit_spectrum(req)
        seed = seed_from_record(first)
        self.assertTrue(seed.centres)
        self.assertNotIn((99, 99, 99), seed.centres)
        unrelated = replace(seed, centres={(99, 99, 99): 2.0}, profile={}, width=None)
        standard = fit_spectrum(req)
        result = fit_spectrum(replace(req, seed=unrelated))
        self.assertAlmostEqual(result.result.quality.rwp_percent, standard.result.quality.rwp_percent, places=7)

    def test_seed_and_real_fit(self):
        req = request()
        first = fit_spectrum(req)
        seed = seed_from_record(first)
        second = fit_spectrum(replace(req, seed=seed))
        self.assertTrue(acceptable(second))
        self.assertAlmostEqual(second.result.centre, 2.0, places=3)
        self.assertLess(second.result.quality.rwp_percent, 0.1)

    def test_retry_prefers_standard_and_keeps_seed_on_failure(self):
        req = request()
        previous = record(req, 4)
        attempts = []
        results = iter([('result', record(req, 15)), ('result', record(req, 5))])
        def attempt(r):
            attempts.append(r.seed)
            return next(results)
        status, result, seed = run_with_seed(req, previous, attempt, lambda: False)
        self.assertEqual(status, 'result')
        self.assertIsNotNone(attempts[0])
        self.assertIsNone(attempts[1])
        self.assertEqual(result.initialisation, 'Standard retry')
        self.assertIs(seed, result)
        results = iter([('result', record(req, 15)), ('error', 'failed')])
        status, result, seed = run_with_seed(req, previous, attempt, lambda: False)
        self.assertEqual(status, 'result')
        self.assertTrue(result.quality_note)
        self.assertIs(seed, previous)

    def test_cancel_never_retries_and_bank_keys_are_separate(self):
        req = request()
        calls = []
        def attempt(r):
            calls.append(r)
            return 'cancelled', 'cancelled'
        self.assertEqual(run_with_seed(req, record(req, 3), attempt, lambda: True)[0], 'cancelled')
        self.assertEqual(len(calls), 1)
        self.assertNotEqual(compatibility_key(req), compatibility_key(request(2)))
        self.assertTrue(FittingSettings().batch_sequential_initialisation)
        self.assertTrue(FittingSettings().use_uncertainties)
        self.assertEqual(FittingSettings().polynomial_order, 3)


if __name__ == '__main__':
    unittest.main()

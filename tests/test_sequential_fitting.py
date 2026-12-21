from dataclasses import replace
from pathlib import Path
import unittest

import numpy as np

from diffraction.batch_fitting import SpectrumFitRecord, SpectrumFitRequest, fit_spectrum
from diffraction.models import (
    AXIS_D_SPACING, FitQuality, FittingSettings, FocusedSpectrum, PeakComponentResult, PeakFitResult,
)
from diffraction.profiles import PROFILE_PSEUDO_VOIGT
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
        self.assertFalse(FittingSettings().batch_sequential_initialisation)


if __name__ == '__main__':
    unittest.main()

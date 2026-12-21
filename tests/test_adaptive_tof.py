import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from diffraction.calibration import _find_valid_peaks, resolve_ceo2_tof_range
from diffraction.models import FocusedSpectrum
from diffraction.raw_workflow import (
    apply_bundle_calibration, create_raw_calibration_bundle, load_raw_calibration_bundle, save_raw_calibration_bundle,
)


def spectrum(high):
    return FocusedSpectrum(
        Path("synthetic.nxs"),
        np.array([10000., 16000., 22000., 30000., high, high + 5000.]),
        np.array([1., 2., 3., 4., 5., np.nan]),
        e=np.array([1., 1., 1., 1., 1., np.nan]),
        metadata={"target_geometric_difc": 18000., "pixel_geometric_difc_by_spectrum": {"1": 18000.}},
    )


class AdaptiveTofTests(unittest.TestCase):
    def test_peak_detection_ignores_segment_edges_and_gaps(self):
        # High values at a range boundary or beside a gap are not peaks.
        y = np.array([999., 50., 0., 4., 0., 100., np.nan, 100., 0., 8., 0., 2., 0., 70., 999.])
        valid = np.ones(y.shape, dtype=bool)
        valid[[0, 6, 14]] = False
        peaks, prominences = _find_valid_peaks(y, valid, prominence=1., distance=1)
        np.testing.assert_array_equal(peaks, [3, 9, 11])
        np.testing.assert_allclose(prominences, [4., 8., 2.])
        self.assertTrue(np.all(np.isfinite(prominences)))
        peaks, prominences = _find_valid_peaks(y, np.zeros_like(valid), prominence=1.)
        self.assertEqual(peaks.size, 0)
        self.assertEqual(prominences.size, 0)

    def test_automatic_ignores_invalid_tail_and_adapts(self):
        self.assertEqual(resolve_ceo2_tof_range(spectrum(59000)), (15978.6, 59000.))
        self.assertEqual(resolve_ceo2_tof_range(spectrum(38000)), (15978.6, 38000.))

    def test_custom_and_invalid_limits(self):
        self.assertEqual(resolve_ceo2_tof_range(spectrum(59000), 20000., 70000.), (20000., 59000.))
        self.assertEqual(resolve_ceo2_tof_range(spectrum(59000), 20000., 40000.), (20000., 40000.))
        for low, high in [(30000., 20000.), (float("nan"), 40000.), (60000., 70000.),
                          (20000., float("inf")), (23000., 25000.)]:
            with self.subTest(low=low, high=high), self.assertRaises(ValueError):
                resolve_ceo2_tof_range(spectrum(59000), low, high)

    def test_per_bank_limits_reach_fit_and_are_persisted(self):
        run = SimpleNamespace(run_number="1", title="test", proton_charge_uah=1., tof_edges_us=np.arange(6.))
        phase = SimpleNamespace(name="CeO2", a=5.4)
        def focus(_run, bank, **_kwargs):
            return spectrum(59000. if bank == 1 else 50000.), {}
        def fit(*_args, **_kwargs):
            return SimpleNamespace(peak_results=[
                SimpleNamespace(accepted=True, fitted_tof=20000.),
                SimpleNamespace(accepted=True, fitted_tof=49000.),
                SimpleNamespace(accepted=False, fitted_tof=58000.),
            ])
        with patch("diffraction.raw_workflow.read_enginx_histogram_nexus", return_value=run), \
             patch("diffraction.raw_workflow.focus_enginx_bank", side_effect=focus), \
             patch("diffraction.raw_workflow._reference_response", return_value=(np.ones(5),) * 4), \
             patch("diffraction.raw_workflow.apply_saved_reference_response", side_effect=lambda s, r: s), \
             patch("diffraction.raw_workflow.refine_raw_ceo2_bank_calibration", side_effect=fit) as refine, \
             patch("diffraction.raw_workflow._bank_record_from_result"), \
             patch("diffraction.raw_workflow.file_identity", return_value={}), \
             patch("diffraction.raw_workflow.validate_raw_calibration_bundle"):
            bundle, _ = create_raw_calibration_bundle("ref.nxs", "ceo2.nxs", phase)
            self.assertEqual([call.kwargs["tof_max"] for call in refine.call_args_list], [59000., 50000.])
            selection = bundle.ceo2_standard["tof_selection"]
            self.assertEqual(selection["mode"], "automatic")
            self.assertEqual(selection["banks"]["2"]["accepted_peak_range_us"], [20000., 49000.])
            refine.reset_mock()
            custom, _ = create_raw_calibration_bundle("ref.nxs", "ceo2.nxs", phase, tof_range_us=(18000., 55000.))
            self.assertEqual([call.kwargs["tof_max"] for call in refine.call_args_list], [55000., 50000.])
            self.assertEqual(custom.ceo2_standard["tof_selection"]["requested_range_us"], [18000., 55000.])

    def test_dialog_custom_validation(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication, QWidget
        from diffraction.raw_dialog import CreateCalibrationDialog
        app = QApplication.instance() or QApplication([])
        parent = QWidget()
        dialog = CreateCalibrationDialog(parent)
        self.assertIsNone(dialog._tof_range())
        self.assertFalse(dialog.tof_min.isEnabled())
        dialog.custom_tof_range.setChecked(True)
        self.assertTrue(dialog.tof_max.isEnabled())
        dialog.tof_min.setText("20000")
        dialog.tof_max.setText("55000")
        self.assertEqual(dialog._tof_range(), (20000., 55000.))
        dialog.tof_max.setText("nan")
        with self.assertRaises(ValueError):
            dialog._tof_range()
        dialog.close()
        parent.close()
        app.processEvents()

    def test_saved_range_and_extrapolation_warning(self):
        from test_raw_nexus import _bundle
        bundle = _bundle()
        selection = {
            "mode": "custom", "requested_range_us": [0., 3.],
            "banks": {"1": {"effective_range_us": [0., 3.], "accepted_peak_range_us": [1., 2.]}},
        }
        bundle = replace(bundle, ceo2_standard={**bundle.ceo2_standard, "tof_selection": selection})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calibration.json"
            save_raw_calibration_bundle(bundle, path)
            loaded = load_raw_calibration_bundle(path)
        self.assertEqual(loaded.ceo2_standard["tof_selection"], selection)
        sample = FocusedSpectrum(
            Path("sample.nxs"), np.array([0.5, 1.5, 2.5]), np.ones(3),
            bank_number=1, metadata={
                "processing_version": loaded.processing_version, "target_geometric_difc": 18000.,
            },
        )
        with self.assertWarnsRegex(UserWarning, "extrapolated"):
            calibrated = apply_bundle_calibration(sample, loaded)
        self.assertTrue(calibrated.metadata["calibration_extrapolated"])


if __name__ == "__main__":
    unittest.main()

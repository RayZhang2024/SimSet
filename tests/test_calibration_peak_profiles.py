import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from diffraction.calibration import CALIBRATION_PEAK_PROFILES, refine_raw_ceo2_bank_calibration, validate_calibration_peak_profile
from diffraction.models import FocusedSpectrum, InstrumentCalibration
from diffraction.profiles import PROFILE_EXP_VOIGT, PROFILE_PSEUDO_VOIGT, evaluate_peak_profile
from diffraction.raw_previews import _fitted_peak_maximum
from diffraction.raw_workflow import create_raw_calibration_bundle, load_raw_calibration_bundle, save_raw_calibration_bundle


class PeakProfileTests(unittest.TestCase):
    def test_profile_validation_and_sampled_maximum(self):
        for key, _ in CALIBRATION_PEAK_PROFILES:
            self.assertEqual(validate_calibration_peak_profile(key), key)
        with self.assertRaises(ValueError):
            validate_calibration_peak_profile("unknown")
        x = np.linspace(-200., 200., 401)
        symmetric = evaluate_peak_profile(PROFILE_PSEUDO_VOIGT, x, 0., 40., eta=.5)
        self.assertEqual(_fitted_peak_maximum(x, symmetric), 0.)
        asymmetric = evaluate_peak_profile(PROFILE_EXP_VOIGT, x, 0., 40., eta=.5, tail=30.)
        self.assertGreater(_fitted_peak_maximum(x, asymmetric), 0.)
        self.assertIsNone(_fitted_peak_maximum(x, np.ones_like(x)))
        self.assertIsNone(_fitted_peak_maximum(x, x))

    def test_both_calibration_passes_receive_profile(self):
        spectrum = FocusedSpectrum(Path("ceo2.nxs"), np.arange(10.), np.ones(10),
                                   calibration=InstrumentCalibration(18000.))
        first = SimpleNamespace(single_peak_calibration=InstrumentCalibration(18001.))
        for profile, _ in CALIBRATION_PEAK_PROFILES:
            with self.subTest(profile=profile), patch(
                "diffraction.calibration.refine_ceo2_calibration", side_effect=[first, RuntimeError("stop")]
            ) as refine:
                with self.assertRaisesRegex(RuntimeError, "stop"):
                    refine_raw_ceo2_bank_calibration(spectrum, object(), peak_profile=profile)
                self.assertEqual([call.kwargs["peak_profile"] for call in refine.call_args_list], [profile, profile])

    def test_profile_reaches_both_banks_and_is_saved(self):
        from test_raw_nexus import _bundle
        bundle = _bundle()
        run = SimpleNamespace(run_number="1", title="test", proton_charge_uah=1., tof_edges_us=np.arange(6.))
        phase = SimpleNamespace(name="CeO2", a=5.4)

        def focus(_run, bank, **_kwargs):
            s = FocusedSpectrum(Path("test.nxs"), np.arange(6.), np.ones(5), x_is_edges=True,
                                bank_number=bank, metadata={"target_geometric_difc": 18000.,
                                "pixel_geometric_difc_by_spectrum": {"1": 18000.}})
            return s, {}

        def fit(*_args, **_kwargs):
            return SimpleNamespace(peak_results=[SimpleNamespace(accepted=True, fitted_tof=3.)])

        # Substitute only the ToF resolver because these synthetic bins are below the default lower bound.
        with patch("diffraction.raw_workflow.read_enginx_histogram_nexus", return_value=run), \
             patch("diffraction.raw_workflow.focus_enginx_bank", side_effect=focus), \
             patch("diffraction.raw_workflow._reference_response", return_value=(np.ones(5),) * 4), \
             patch("diffraction.raw_workflow.apply_saved_reference_response", side_effect=lambda s, r: s), \
             patch("diffraction.raw_workflow.resolve_ceo2_tof_range", return_value=(1., 4.)), \
             patch("diffraction.raw_workflow.refine_raw_ceo2_bank_calibration", side_effect=fit) as refine, \
             patch("diffraction.raw_workflow._bank_record_from_result", side_effect=list(bundle.banks)), \
             patch("diffraction.raw_workflow.file_identity", return_value={}), \
             patch("diffraction.raw_workflow.validate_raw_calibration_bundle"):
            result, _ = create_raw_calibration_bundle("ref.nxs", "ceo2.nxs", phase, peak_profile=PROFILE_PSEUDO_VOIGT)
        self.assertEqual([call.kwargs["peak_profile"] for call in refine.call_args_list], [PROFILE_PSEUDO_VOIGT] * 2)
        self.assertEqual(result.ceo2_standard["peak_profile"], PROFILE_PSEUDO_VOIGT)
        result = replace(bundle, ceo2_standard={**bundle.ceo2_standard, "peak_profile": PROFILE_PSEUDO_VOIGT})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calibration.json"
            save_raw_calibration_bundle(result, path)
            self.assertEqual(load_raw_calibration_bundle(path).ceo2_standard["peak_profile"], PROFILE_PSEUDO_VOIGT)

    def test_dialog_selection_invalidates_result(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication, QWidget
        from diffraction.raw_dialog import CreateCalibrationDialog
        app = QApplication.instance() or QApplication([])
        parent = QWidget()
        dialog = CreateCalibrationDialog(parent)
        self.assertEqual(dialog.peak_profile.currentData(), PROFILE_EXP_VOIGT)
        dialog.bundle = object()
        dialog.save_button.setEnabled(True)
        dialog.peak_profile.setCurrentIndex(1)
        self.assertIsNone(dialog.bundle)
        self.assertFalse(dialog.save_button.isEnabled())
        dialog.close()
        parent.close()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()

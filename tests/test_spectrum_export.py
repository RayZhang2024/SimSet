from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import h5py
import numpy as np
from PyQt5.QtWidgets import QApplication

from diffraction.export_dialog import ExportNexusDialog, inspect_inputs
from diffraction.focusing import focus_enginx_bank
from diffraction.importers import load_focused_spectrum
from diffraction.models import AXIS_D_SPACING, InstrumentCalibration
from diffraction.nexus import read_enginx_histogram_nexus
from diffraction.raw_workflow import analyze_sample_nexus, save_raw_calibration_bundle
from diffraction.spectrum_export import (
    ExportOptions, export_nexus_files, output_paths, physical_d_spacing,
    prepare_bank_export, write_export_pair,
)
from tests.test_raw_nexus import _bundle, _record, _write_synthetic_nexus


def sample(path: Path, periods=1):
    _write_synthetic_nexus(path, reordered=False)
    with h5py.File(path, "r+") as handle:
        root = handle["raw_data_1"]
        ids = root["detector_1/spectrum_index"][:]
        distance = root["instrument/detector_1/distance"]
        angle = root["instrument/detector_1/polar_angle"]
        distance[ids <= 2400] = 1.5
        angle[ids <= 1200] = 90
        angle[(ids > 1200) & (ids <= 2400)] = -90
        detector = root["detector_1"]
        del detector["time_of_flight"]
        detector.create_dataset("time_of_flight", data=[15000,20000,30000,40000,45000,52000]).attrs["units"] = "us"
        del detector["counts"]
        counts = np.tile([1,2,3,4,5], (periods, len(ids), 1))
        for period in range(periods):
            counts[period] *= period+1
        detector.create_dataset("counts", data=counts)
        del root["periods/proton_charge"]
        root["periods"].create_dataset("proton_charge", data=[12.5*(i+1) for i in range(periods)]).attrs["units"] = "uAh"


def calibration(run):
    records = []
    for bank in (1,2):
        focused, _ = focus_enginx_bank(run, bank)
        records.append(replace(
            _record(bank), focusing=focused.metadata,
            difc=10000.0+bank*100, difa=0, tzero=0,
            usable_tof_range_us=(10000,40000),
            response_bin_edges_us=(10000,20000,30000,40000),
            response_values_per_uah=(100,200,300),
            response_uncertainties_per_uah=(1,2,3),
        ))
    return replace(_bundle(), banks=tuple(records))


class SpectrumExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.path = self.folder / "ENGINX800001.nxs"
        sample(self.path, periods=2)
        self.run = read_enginx_histogram_nexus(self.path)
        self.bundle = calibration(self.run)

    def tearDown(self):
        self.temp.cleanup()

    def test_raw_full_range_counts_errors_and_period(self):
        cols, data, meta = prepare_bank_export(self.run, 1, ExportOptions())
        self.assertEqual(cols, ["TOF_us", "intensity", "intensity_error"])
        np.testing.assert_allclose(data[:,0], [17500,25000,35000,42500,48500])
        np.testing.assert_allclose(data[:,1], 1200*np.arange(1,6))
        np.testing.assert_allclose(data[:,2], np.sqrt(1200*np.arange(1,6)))
        self.assertIsNone(meta["calibration"])
        period2 = read_enginx_histogram_nexus(self.path, period_index=1)
        _, data2, _ = prepare_bank_export(period2, 1, ExportOptions(period_index=1))
        np.testing.assert_allclose(data2[:,1], data[:,1]*2)
        self.assertIn("error", inspect_inputs([self.path], 2)[0])

    def test_calibration_range_and_reference_masking_are_independent(self):
        _, data, meta = prepare_bank_export(self.run, 2, ExportOptions(), self.bundle)
        np.testing.assert_allclose(data[:3,1], data[:3,0]/10200)
        self.assertTrue(np.isnan(data[3:,1]).all())
        self.assertTrue(np.isfinite(data[:,2:]).all())
        _, extra, _ = prepare_bank_export(self.run, 2, ExportOptions(extrapolate=True), self.bundle)
        self.assertTrue(np.isfinite(extra[:,1]).all())
        _, corrected, _ = prepare_bank_export(self.run, 2, ExportOptions(corrected=True, extrapolate=True), self.bundle)
        self.assertTrue(np.isfinite(corrected[:,1]).all())
        self.assertTrue(np.isnan(corrected[3:,2:]).all())
        counts = 1200*np.arange(1,4)
        response = np.array([50,200,300])  # First target bin is half a reference bin.
        response_variance = np.array([0.5,4,9])
        rate = counts/12.5
        np.testing.assert_allclose(corrected[:3,2], rate/response)
        expected_error = np.sqrt(counts/(12.5*response)**2 + rate**2*response_variance/response**4)
        np.testing.assert_allclose(corrected[:3,3], expected_error)
        # Existing path shares bin support at 20–40k and must give identical correction.
        previous = analyze_sample_nexus(self.path, self.bundle)[1]
        np.testing.assert_allclose(previous.y[1:], corrected[1:3,2])
        np.testing.assert_allclose(previous.e[1:], corrected[1:3,3])
        self.assertIn("not independently validated", meta["calibration"]["range_definition"])

    def test_turning_point_and_invalid_bins_do_not_abort_conversion(self):
        d = physical_d_spacing(np.array([-1,10,20,25,26,40]), InstrumentCalibration(difc=10,difa=-1))
        self.assertTrue(np.isnan(d[[0,3,4,5]]).all())
        self.assertTrue(np.isfinite(d[[1,2]]).all())
        np.testing.assert_allclose(10*d[1:3]-d[1:3]**2, [10,20])

    def test_geometry_rejected_and_partial_detector_coverage_masked(self):
        banks = dict(self.run.banks)
        bank = banks[1]
        distances = bank.detector_distance_m.copy()
        distances[0] *= 3
        banks[1] = replace(bank, detector_distance_m=distances)
        run = replace(self.run, banks=banks)
        with self.assertRaisesRegex(ValueError, "geometry is incompatible"):
            prepare_bank_export(run,1,ExportOptions(),self.bundle)
        _, data, metadata = prepare_bank_export(run,1,ExportOptions())
        invalid = np.asarray(metadata["detector_coverage_fraction"]) < 1-1e-10
        self.assertTrue(invalid.any())
        self.assertTrue(np.isnan(data[invalid,1:]).all())

    def test_csv_txt_roundtrip_and_no_sidecar_named_columns(self):
        for delimiter, extension in ((",", ".csv"), ("\t", ".txt")):
            options = ExportOptions(banks=(1,), delimiter=delimiter)
            cols, values, meta = prepare_bank_export(self.run,1,options,self.bundle)
            path = self.folder / ("export"+extension)
            write_export_pair(path,cols,values,meta,delimiter)
            kept = np.flatnonzero(np.isfinite(values).all(axis=1))
            expected = values[kept]
            loaded = load_focused_spectrum(path)
            np.testing.assert_allclose(loaded.y,expected[:,2])
            np.testing.assert_allclose(loaded.e,expected[:,3])
            np.testing.assert_allclose(loaded.axis_values(AXIS_D_SPACING),expected[:,1])
            np.testing.assert_allclose(loaded.x,expected[:,0])
            self.assertFalse(loaded.x_is_edges)
            np.testing.assert_allclose(loaded.metadata["tof_bin_edges_us"],self.run.tof_edges_us)
            self.assertEqual(loaded.metadata["exported_row_indices"],kept.tolist())
            self.assertNotIn("nan",path.read_text().lower())
            if delimiter == "\t":
                self.assertNotIn(",",path.read_text())
            self.assertEqual(loaded.bank_number,1)
            self.assertEqual(loaded.metadata["proton_charge_units"], "uAh")
            sidecar = path.with_suffix(extension+".json")
            sidecar.unlink()
            plain = load_focused_spectrum(path)
            np.testing.assert_allclose(plain.y, expected[:,2])
            np.testing.assert_allclose(plain.e, expected[:,3])
            np.testing.assert_allclose(plain.axis_values(AXIS_D_SPACING),expected[:,1])
        # Legacy three-column text keeps positional interpretation.
        old = self.folder/"legacy.txt"
        old.write_text("100 20 2\n200 30 3\n")
        np.testing.assert_array_equal(load_focused_spectrum(old).e,[2,3])

    def test_filtered_internal_gaps_preserve_full_grid_map_and_reject_invalid_map(self):
        cols, values, meta = prepare_bank_export(self.run,1,ExportOptions())
        values[1,1] = np.nan
        values[3,2] = np.inf
        path = self.folder/"gaps.csv"
        write_export_pair(path,cols,values,meta,",")
        sidecar = path.with_suffix(".csv.json")
        saved = json.loads(sidecar.read_text())
        self.assertEqual(saved["exported_row_indices"],[0,2,4])
        self.assertEqual(saved["omitted_row_count"],2)
        self.assertEqual(saved["original_row_count"],5)
        loaded = load_focused_spectrum(path)
        self.assertFalse(loaded.x_is_edges)
        np.testing.assert_allclose(loaded.x,values[[0,2,4],0])
        np.testing.assert_allclose(loaded.y,values[[0,2,4],1])
        saved["exported_row_indices"] = [0,2,9]
        sidecar.write_text(json.dumps(saved))
        with self.assertRaisesRegex(ValueError,"index map"):
            load_focused_spectrum(path)

    def test_all_invalid_rows_do_not_create_files_and_legacy_full_grid_still_imports(self):
        cols, values, meta = prepare_bank_export(self.run,1,ExportOptions())
        path = self.folder/"empty.csv"
        with self.assertRaisesRegex(ValueError,"No valid rows"):
            write_export_pair(path,cols,np.full_like(values,np.nan),meta,",")
        self.assertFalse(path.exists())
        self.assertFalse(path.with_suffix(".csv.json").exists())
        path = self.folder/"full.csv"
        write_export_pair(path,cols,values,meta,",")
        loaded = load_focused_spectrum(path)
        self.assertTrue(loaded.x_is_edges)
        np.testing.assert_allclose(loaded.x,self.run.tof_edges_us)
        sidecar = path.with_suffix(".csv.json")
        payload = json.loads(sidecar.read_text())
        payload["version"] = 1
        payload.pop("exported_row_indices")
        sidecar.write_text(json.dumps(payload))
        self.assertTrue(load_focused_spectrum(path).x_is_edges)

    def test_metadata_hash_tamper_and_pair_failure_cleanup(self):
        cols, data, meta = prepare_bank_export(self.run,1,ExportOptions())
        path = self.folder/"data.csv"
        real_link = os.link
        calls = []
        def fail_second(src,dst):
            calls.append(dst)
            if len(calls)==2:
                raise OSError("simulated publication failure")
            return real_link(src,dst)
        with patch("diffraction.spectrum_export.os.link", side_effect=fail_second):
            with self.assertRaisesRegex(OSError,"simulated"):
                write_export_pair(path,cols,data,meta,",")
        self.assertFalse(path.exists())
        self.assertFalse(path.with_suffix(".csv.json").exists())
        self.assertFalse(list(self.folder.glob(".simset-export-*")))
        write_export_pair(path,cols,data,meta,",")
        before = path.read_bytes()
        with self.assertRaises(FileExistsError):
            write_export_pair(path,cols,data,meta,",")
        self.assertEqual(path.read_bytes(),before)
        path.write_bytes(before+b"\n")
        with self.assertRaisesRegex(ValueError,"no longer matches"):
            load_focused_spectrum(path)

    def test_batch_plan_collisions_errors_and_cancellation(self):
        output = self.folder/"output"
        output.mkdir()
        missing = self.folder/"missing.nxs"
        result = export_nexus_files([self.path, missing],output,ExportOptions(banks=(2,),period_index=1))
        self.assertEqual(len(result["saved"]),1)
        self.assertEqual(len(result["failures"]),1)
        loaded = load_focused_spectrum(Path(result["saved"][0]))
        self.assertEqual(loaded.metadata["period_index"],1)
        with self.assertRaisesRegex(ValueError,"more than once"):
            output_paths([self.path,self.path],output,ExportOptions())
        with self.assertRaisesRegex(ValueError,"already exists"):
            output_paths([self.path],output,ExportOptions(banks=(2,)))
        with self.assertRaisesRegex(ValueError,"duplicate name"):
            output_paths([self.path,self.folder/"another"/self.path.name],self.folder,ExportOptions())
        empty = self.folder/"cancelled"
        empty.mkdir()
        result = export_nexus_files([self.path],empty,ExportOptions(),cancelled=lambda:True)
        self.assertTrue(result["cancelled"])
        self.assertEqual(list(empty.iterdir()),[])

    def test_completely_disjoint_reference_produces_nan_corrected_rows(self):
        records = tuple(replace(r,response_bin_edges_us=(100,200,300,400)) for r in self.bundle.banks)
        _, values, _ = prepare_bank_export(self.run,1,ExportOptions(corrected=True),replace(self.bundle,banks=records))
        self.assertTrue(np.isnan(values[:,2:]).all())


class ExportDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_checkbox_clears_calibration_and_resets_dependent_controls(self):
        dialog = ExportNexusDialog()
        try:
            self.assertFalse(dialog.include_calibration.isChecked())
            self.assertFalse(dialog.calibration_edit.isEnabled())
            self.assertFalse(dialog.corrected_radio.isEnabled())
            dialog.include_calibration.setChecked(True)
            self.assertTrue(dialog.calibration_edit.isEnabled())
            dialog.bundle = _bundle()
            dialog.calibration_edit.setText("calibration.json")
            dialog._refresh_calibration()
            dialog.corrected_radio.setChecked(True)
            dialog.extrapolate.setChecked(True)
            dialog.include_calibration.setChecked(False)
            self.assertIsNone(dialog.bundle)
            self.assertEqual(dialog.calibration_edit.text(),"")
            self.assertFalse(dialog.extrapolate.isChecked())
            self.assertTrue(dialog.counts_radio.isChecked())
            dialog.include_calibration.setChecked(True)
            self.assertIsNone(dialog.bundle)
            self.assertFalse(dialog.corrected_radio.isEnabled())
        finally:
            dialog.close()

    def test_worker_exports_without_fit_and_reports_saved_files(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            path = folder/"ENGINX800001.nxs"
            sample(path)
            dialog = ExportNexusDialog()
            try:
                dialog.paths = [path]
                dialog.folder_edit.setText(str(folder))
                dialog.bank2.setChecked(False)
                dialog.start_export()
                deadline = time.monotonic()+15
                while dialog._thread is not None and time.monotonic()<deadline:
                    self.app.processEvents()
                    time.sleep(.01)
                self.assertIsNone(dialog._thread)
                self.assertIn("Saved 1",dialog.status.toPlainText())
                self.assertTrue((folder/"ENGINX800001_bank1.csv").exists())
            finally:
                dialog.close()


if __name__ == "__main__":
    unittest.main()

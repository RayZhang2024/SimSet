from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import h5py
import numpy as np
from PyQt5.QtWidgets import QApplication, QCheckBox, QLabel
from PyQt5.QtCore import QTimer, Qt
from PyQt5.QtTest import QTest

from diffraction.focusing import focus_enginx_bank
from diffraction.nexus import read_enginx_histogram_nexus
from diffraction.nexus_sum import inspect_source, output_path, sum_nexus_runs, validate_groups
from diffraction.nexus_sum_dialog import NexusSumDialog
from diffraction.raw_workflow import analyze_sample_nexus
from tests.test_raw_nexus import _bundle, _write_synthetic_nexus


class NexusSumTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parents[1] / ".codex-temp"
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.folder = Path(self.temp.name)
        self.paths = [self.folder / f"ENGINX{i:06}.nxs" for i in (1, 2, 7)]
        for index, path in enumerate(self.paths):
            _write_synthetic_nexus(path)
            with h5py.File(path, "r+") as handle:
                root = handle["raw_data_1"]
                root["detector_1/counts"][:] *= index + 1
                root["periods/proton_charge"][:] = 10 * (index + 1)
                root["run_number"][:] = (1, 2, 7)[index]
        self.output = self.folder / "ENGINX800001.nxs"

    def tearDown(self):
        self.temp.cleanup()

    def test_arbitrary_and_overlapping_groups_sum_all_rows(self):
        groups = [("ENGINX800001.nxs", [self.paths[0], self.paths[2]]),
                  ("ENGINX800002.nxs", [self.paths[0], self.paths[1], self.paths[2]])]
        outputs = validate_groups(self.folder, groups)
        for (_, paths), destination in zip(groups, outputs):
            sum_nexus_runs(paths, destination)
            with h5py.File(destination, "r") as combined:
                counts = combined["raw_data_1/detector_1/counts"][:]
                expected = np.zeros_like(counts)
                for path in paths:
                    with h5py.File(path, "r") as source:
                        expected += source["raw_data_1/detector_1/counts"][:].astype(np.uint64)
                np.testing.assert_array_equal(counts, expected)
                self.assertEqual(counts.dtype, np.dtype("uint64"))
                metadata = json.loads(combined["raw_data_1/simset_summation"][()])
                self.assertEqual(len(metadata["sources"]), len(paths))
                self.assertIn("omitted", metadata["metadata_policy"])
                self.assertNotIn("start_time", combined["raw_data_1"])
            run = read_enginx_histogram_nexus(destination)
            self.assertEqual(run.run_number, destination.stem)
            self.assertEqual(run.proton_charge_uah, sum(inspect_source(p).charges[0] for p in paths))

    def test_periods_and_large_counts(self):
        for path in self.paths[:2]:
            with h5py.File(path, "r+") as handle:
                root = handle["raw_data_1"]
                data = root["detector_1/counts"][:].astype(np.uint64)
                data[:] = np.iinfo(np.uint32).max
                del root["detector_1/counts"]
                root["detector_1"].create_dataset("counts", data=np.concatenate([data, data * 2]))
                del root["periods/proton_charge"]
                root["periods"].create_dataset("proton_charge", data=[10., 20.]).attrs["units"] = "uAh"
        sum_nexus_runs(self.paths[:2], self.output)
        self.assertEqual(read_enginx_histogram_nexus(self.output, period_index=1).proton_charge_uah, 40.)
        with h5py.File(self.output, "r") as handle:
            self.assertEqual(handle["raw_data_1/detector_1/counts"][1, 0, 0], 4 * np.iinfo(np.uint32).max)

    def test_sparse_compressed_inputs_keep_output_compact_and_exact(self):
        # Full ENGIN-X row count with many sparse TOF bins. Deliberately cross
        # both chunk boundaries and the final partial row/bin chunks.
        bins = 4099
        expected = None
        for number, path in enumerate(self.paths[:2]):
            with h5py.File(path, "r+") as handle:
                detector = handle["raw_data_1/detector_1"]
                rows = detector["counts"].shape[1]
                values = np.zeros((1, rows, bins), dtype=np.uint32)
                rng = np.random.default_rng(530 + number)
                positions = rng.choice(values.size, size=values.size // 500, replace=False)
                values.reshape(-1)[positions] = rng.integers(1, 20, size=positions.size)
                values[0, -1, -1] = 11 + number
                expected = values.astype(np.uint64) if expected is None else expected + values
                del detector["counts"]
                detector.create_dataset("counts", data=values, compression="gzip", compression_opts=4, shuffle=True)
                del detector["time_of_flight"]
                detector.create_dataset("time_of_flight", data=np.linspace(5000., 45000., bins + 1)).attrs["units"] = "microsecond"
        sum_nexus_runs(self.paths[:2], self.output)
        with h5py.File(self.output, "r") as handle:
            counts = handle["raw_data_1/detector_1/counts"]
            self.assertEqual(counts.compression, "gzip")
            self.assertEqual(counts.compression_opts, 4)
            self.assertTrue(counts.shuffle)
            self.assertEqual(counts.dtype, np.dtype("uint64"))
            self.assertLessEqual(np.prod(counts.chunks) * counts.dtype.itemsize, 256 * 1024)
            np.testing.assert_array_equal(counts[:], expected)
            self.assertLess(counts.id.get_storage_size(), expected.nbytes // 20)
        source_bytes = sum(p.stat().st_size for p in self.paths[:2])
        output_bytes = self.output.stat().st_size
        # A generous bound avoids tying the test to a particular zlib version,
        # but fails decisively for the old uncompressed uint64 writer.
        self.assertLess(output_bytes, 4 * source_bytes)
        self.assertLess(output_bytes, expected.nbytes // 20)
        self.assertEqual(read_enginx_histogram_nexus(self.output).proton_charge_uah, 30.)
        print(f"Sparse compression regression: inputs={source_bytes} bytes, output={output_bytes} bytes, uncompressed uint64={expected.nbytes} bytes")

    def _write_large_compressed_sources(self):
        paths = self.paths + [self.folder / "ENGINX00383281.nxs"]
        _write_synthetic_nexus(paths[-1])
        for path in paths:
            with h5py.File(path, "r+") as handle:
                detector = handle["raw_data_1/detector_1"]
                rows = detector["counts"].shape[1]
                del detector["counts"]
                counts = detector.create_dataset("counts", shape=(1, rows, 10000), dtype="u4",
                    chunks=(1, 16, 2048), compression="gzip", shuffle=True)
                counts[0, 0, 0] = 4
                counts[0, -1, -1] = 7
                counts.attrs["units"] = "counts"
                del detector["time_of_flight"]
                detector.create_dataset("time_of_flight", data=np.linspace(5000., 45000., 10001)).attrs["units"] = "microsecond"
        return paths

    def test_inspection_validates_metadata_without_reading_large_counts(self):
        paths = self._write_large_compressed_sources()
        original_getitem = h5py.Dataset.__getitem__

        def no_counts(dataset, key, *args, **kwargs):
            if dataset.name == "/raw_data_1/detector_1/counts":
                raise AssertionError("File inspection must not decompress counts.")
            return original_getitem(dataset, key, *args, **kwargs)

        started = time.perf_counter()
        with patch.object(h5py.Dataset, "__getitem__", no_counts):
            for path in paths:
                source = inspect_source(path)
                self.assertEqual(source.shape, (1, 2509, 10000))
        print(f"Metadata inspection: four 100 MB logical histogram files checked in {time.perf_counter() - started:.3f}s without any count reads")
        modifications = [
            ("detector_1/spectrum_index", lambda ds: ds.__setitem__(0, ds[1])),
            ("instrument/detector_1/polar_angle", lambda ds: ds.__setitem__(0, np.nan)),
            ("instrument/detector_1/azimuthal_angle", lambda ds: ds.attrs.__setitem__("units", "radian")),
        ]
        for field, modify in modifications:
            _write_synthetic_nexus(self.paths[0])
            with h5py.File(self.paths[0], "r+") as handle:
                modify(handle["raw_data_1/" + field])
            with self.subTest(field=field), self.assertRaises(ValueError):
                inspect_source(self.paths[0])
        _write_synthetic_nexus(self.paths[0])
        with h5py.File(self.paths[0], "r+") as handle:
            detector = handle["raw_data_1/detector_1"]
            shape = detector["counts"].shape
            del detector["counts"]
            detector.create_dataset("counts", shape=shape, dtype="f8")
        with self.assertRaisesRegex(ValueError, "integer data type"):
            inspect_source(self.paths[0])

    def test_combined_analysis_intensity_and_shared_reference_error(self):
        run = read_enginx_histogram_nexus(self.paths[0])
        records = []
        for old in _bundle().banks:
            focused, _ = focus_enginx_bank(run, old.bank_number)
            size = focused.y.size
            records.append(replace(old,
                focusing=focused.metadata,
                usable_tof_range_us=(5000., 45000.),
                response_bin_edges_us=tuple(focused.x),
                response_values_per_uah=(2.,) * size,
                response_uncertainties_per_uah=(0.1,) * size,
                response_valid_mask=(True,) * size,
                response_coverage_fraction=(1.,) * size))
        bundle = replace(_bundle(), banks=tuple(records))
        sum_nexus_runs(self.paths[:2], self.output)
        summed = analyze_sample_nexus(self.output, bundle)
        original = analyze_sample_nexus(self.paths[0], bundle)
        # Counts and charges scale together, so intensities agree. Sample
        # variance improves by three, while the shared reference term stays.
        for combined, single in zip(summed, original):
            np.testing.assert_allclose(combined.y, single.y, equal_nan=True)
            reference_variance = (single.y * 0.1 / 2.) ** 2
            expected_variance = (single.e ** 2 - reference_variance) / 3 + reference_variance
            np.testing.assert_allclose(combined.e ** 2, expected_variance, equal_nan=True, rtol=1e-10)

    def test_compatibility_errors_write_no_output(self):
        modifications = [
            ("detector_1/time_of_flight", lambda ds: ds.__setitem__(0, 4999.)),
            ("detector_1/spectrum_index", lambda ds: ds.__setitem__(slice(None), ds[:][::-1])),
            ("instrument/detector_1/distance", lambda ds: ds.__setitem__(0, ds[0] + 1)),
            ("periods/proton_charge", lambda ds: ds.__setitem__(0, 0.)),
            ("periods/proton_charge", lambda ds: ds.attrs.__setitem__("units", "C")),
        ]
        for field, modify in modifications:
            with self.subTest(field=field):
                _write_synthetic_nexus(self.paths[1])
                with h5py.File(self.paths[1], "r+") as handle:
                    modify(handle["raw_data_1/" + field])
                with self.assertRaises(ValueError):
                    sum_nexus_runs(self.paths[:2], self.output)
                self.assertFalse(self.output.exists())
                self.assertFalse(list(self.folder.glob(".simset-sum-*")))

    def test_duplicate_names_paths_and_overwrites(self):
        with self.assertRaises(ValueError):
            validate_groups(self.folder, [(self.output.name, [self.paths[0], self.paths[0]])])
        with self.assertRaises(ValueError):
            validate_groups(self.folder, [(self.output.name, self.paths), (self.output.name.lower(), self.paths)])
        for bad in ("../evil.nxs", "C:\\evil.nxs", "a.txt", "CON.nxs"):
            with self.subTest(name=bad), self.assertRaises(ValueError):
                output_path(self.folder, bad)
        self.output.write_bytes(b"keep")
        with self.assertRaises(ValueError):
            sum_nexus_runs(self.paths, self.output)
        self.assertEqual(self.output.read_bytes(), b"keep")

    def test_overflow_and_publish_failure_cleanup(self):
        with patch("diffraction.nexus_sum._publish", side_effect=OSError("disk error")):
            with self.assertRaisesRegex(OSError, "disk error"):
                sum_nexus_runs(self.paths, self.output)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.folder.glob(".simset-sum-*")))
        for path in self.paths[:2]:
            with h5py.File(path, "r+") as handle:
                root = handle["raw_data_1/detector_1"]
                data = root["counts"][:].astype(np.uint64)
                data[:] = np.iinfo(np.uint64).max
                del root["counts"]
                root.create_dataset("counts", data=data)
        with self.assertRaisesRegex(ValueError, "capacity"):
            sum_nexus_runs(self.paths[:2], self.output)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.folder.glob(".simset-sum-*")))


class NexusSumDialogTests(unittest.TestCase):
    setUp = NexusSumTests.setUp
    tearDown = NexusSumTests.tearDown
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _wait(self, dialog):
        deadline = time.monotonic() + 20
        while dialog._task is not None and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.01)
        self.assertIsNone(dialog._task)

    def test_four_large_files_complete_and_reenable_save(self):
        paths = NexusSumTests._write_large_compressed_sources(self)
        dialog = NexusSumDialog()
        dialog.folder_edit.setText(str(self.folder))
        fourth_started = threading.Event()
        release_fourth = threading.Event()
        timer = QTimer()
        ticks = []
        timer.timeout.connect(lambda: ticks.append(1))
        timer.start(5)
        original_getitem = h5py.Dataset.__getitem__

        def no_counts(dataset, key, *args, **kwargs):
            if dataset.name == "/raw_data_1/detector_1/counts":
                raise AssertionError("Inspection must not read counts.")
            return original_getitem(dataset, key, *args, **kwargs)

        def inspect(path):
            if path == paths[-1]:
                fourth_started.set()
                if not release_fourth.wait(5):
                    raise RuntimeError("Test release timed out.")
            return inspect_source(path)

        try:
            with patch.object(h5py.Dataset, "__getitem__", no_counts), patch("diffraction.nexus_sum_plan.inspect_source", side_effect=inspect):
                dialog.source_edit.setText(str(self.folder))
                dialog.group_table.paste("result\t" + "\t".join(p.name for p in paths))
                dialog.validate()
                deadline = time.monotonic() + 5
                while not fourth_started.is_set() and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(.01)
                self.app.processEvents()
                self.assertTrue(fourth_started.is_set())
                self.assertIn(paths[-1].name, dialog.message.text())
                self.assertFalse(dialog.save_button.isEnabled())
                self.assertTrue(ticks, "The GUI event loop should remain responsive.")
                release_fourth.set()
                self._wait(dialog)
            self.assertTrue(dialog.save_button.isEnabled(), dialog.message.text())
            self.assertTrue(dialog.group_table.isEnabled())
            self.assertEqual(dialog.group_table.value(0, dialog.group_table.status), "Ready")
            self.assertIn("Validation complete", dialog.message.text())
            self.assertNotIn("Calibration is applied", " ".join(label.text() for label in dialog.findChildren(QLabel)))
        finally:
            release_fourth.set()
            self._wait(dialog)
            timer.stop()
            dialog.close()

    def dialog(self):
        dialog = NexusSumDialog()
        self.addCleanup(dialog.close)
        dialog.source_edit.setText(str(self.folder))
        dialog.folder_edit.setText(str(self.folder))
        return dialog

    def test_excel_paste_expands_from_active_cell_and_preserves_status(self):
        d = self.dialog()
        grid = d.group_table
        matrix = [[f"ENGINX{800000+i}"] + [str(383279+i+j*100) for j in range(8)] for i in range(100)]
        clipboard = self.app.clipboard()
        clipboard.setText("\r\n".join("\t".join(row) for row in matrix) + "\r\n")
        QTest.keyClick(grid, Qt.Key_V, Qt.ControlModifier)
        self.assertEqual((grid.rowCount(), grid.status), (100, 9))
        self.assertEqual(grid.horizontalHeaderItem(9).text(), "Status")
        self.assertEqual(grid.rows(), {i: tuple(row) for i, row in enumerate(matrix)})
        self.assertIn("800 source entries", d.summary.text())
        self.assertFalse(grid.item(99, 9).flags() & Qt.ItemIsEditable)
        grid.setCurrentCell(99, 7)
        grid.paste("1\t\t3\n4\t5\n")
        self.assertEqual(grid.rows()[99], (*matrix[-1][:7], "1", "", "3"))
        self.assertEqual(grid.rows()[100], ("",)*7 + ("4", "5"))
        self.assertEqual(grid.status, 10)
        grid.setCurrentCell(99, 10)
        grid.paste("ignored")
        self.assertEqual(grid.value(99, 10), "Needs validation")
        QTest.keyClick(grid, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClick(grid, Qt.Key_C, Qt.ControlModifier)
        self.assertNotIn("Needs validation", clipboard.text())
        self.assertEqual(clipboard.text().splitlines()[0].split("\t")[:9], matrix[0])
        QTest.keyClick(grid, Qt.Key_Delete)
        self.assertFalse(grid.rows())
        self.assertFalse(d.validate_button.isEnabled())
        grid.selectAll()
        grid.change(grid.remove_columns)
        self.assertEqual(grid.status, 3)
        grid.selectAll()
        grid.change(grid.remove_rows)
        self.assertEqual(grid.rowCount(), 1)
        self.assertEqual(grid.horizontalHeaderItem(0).text(), "Output file name")

    def test_validation_aliases_names_and_compatibility(self):
        d = self.dialog()
        grid = d.group_table
        self.paths[0].rename(self.folder / "ENGINX00383279.nxs")
        grid.paste("out\t383279\tENGINX00383279.nxs\nOUT.nxs\t383279\tmissing\n../bad\t../bad\t383279")
        d.validate()
        self._wait(d)
        self.assertFalse(d.save_button.isEnabled())
        for row, col, term in [(0, 0, "Duplicate"), (1, 0, "Duplicate"), (0, 2, "Duplicate"),
                               (1, 2, "missing"), (2, 0, "folder"), (2, 1, "folder")]:
            self.assertIn(term, grid.item(row, col).toolTip())
        grid.change(grid.clearContents)
        grid.paste("out\t383279\tENGINX000002\nsecond\t383279\tENGINX000007")
        with h5py.File(self.paths[1], "r+") as f:
            f["raw_data_1/detector_1/time_of_flight"][0] -= 1
        with patch("diffraction.nexus_sum_plan.inspect_source", wraps=inspect_source) as check:
            d.validate()
            self._wait(d)
            self.assertEqual(check.call_count, 3)
        self.assertIn("time_of_flight", grid.item(0, 2).toolTip())
        self.assertEqual(grid.value(1, grid.status), "Ready")
        self.assertFalse(d.save_button.isEnabled())

    def test_invalidation_and_existing_output(self):
        d = self.dialog()
        grid = d.group_table
        grid.paste("ENGINX800001\tENGINX000001\tENGINX000002")
        d.validate()
        grid.item(0, 2).setText("missing")
        self._wait(d)
        self.assertFalse(d.save_button.isEnabled())
        self.assertEqual(grid.value(0, grid.status), "Needs validation")
        grid.item(0, 2).setText("ENGINX000002")
        d.validate()
        self._wait(d)
        self.assertTrue(d.save_button.isEnabled())
        d.folder_edit.clear()
        self.assertFalse(d.save_button.isEnabled())
        d.folder_edit.setText(str(self.folder))
        self.output.write_bytes(b"existing")
        d.validate()
        self._wait(d)
        self.assertFalse(d.save_button.isEnabled())
        self.assertIn("Output already exists", d.message.text())

    def test_manual_groups_save_and_partial_failure(self):
        dialog = self.dialog()
        grid = dialog.group_table
        self.assertFalse(dialog.findChildren(QCheckBox))
        dialog.show()
        self.app.processEvents()
        self.assertLessEqual(dialog.height(), 600)
        initial = grid.height()
        dialog.resize(1100, 720)
        self.app.processEvents()
        self.assertGreater(grid.height(), initial)
        grid.paste("ENGINX800001\tENGINX000001\t\tENGINX000007\n"
                   "ENGINX800002.nxs\tENGINX000001.nxs\tENGINX000002\tENGINX000007")
        dialog.validate()
        self._wait(dialog)
        self.assertTrue(dialog.save_button.isEnabled(), dialog.message.text())

        def fail_second(paths, output, progress):
            if output.name.endswith("2.nxs"):
                raise ValueError("simulated failure")
            return sum_nexus_runs(paths, output, progress)

        with patch("diffraction.nexus_sum_dialog.sum_nexus_runs", side_effect=fail_second):
            dialog.save_groups()
            self.assertFalse(grid.isEnabled())
            dialog.reject()
            self._wait(dialog)
        self.assertEqual(grid.value(0, grid.status), "Saved")
        self.assertIn("simulated failure", grid.value(1, grid.status))
        self.assertEqual(dialog.saved_paths, [self.output])
        first = self.output.read_bytes()
        grid.item(1, 0).setText("retry")
        dialog.validate()
        self._wait(dialog)
        self.assertTrue(dialog.save_button.isEnabled(), dialog.message.text())
        dialog.save_groups()
        self._wait(dialog)
        self.assertEqual(self.output.read_bytes(), first)
        self.assertEqual(dialog.saved_paths, [self.output, self.folder / "retry.nxs"])
        for path, expected_charge, count, scale in zip(dialog.saved_paths, [40, 60], [2, 3], [4, 6]):
            run = read_enginx_histogram_nexus(path)
            self.assertEqual(run.proton_charge_uah, expected_charge)
            with h5py.File(path) as f, h5py.File(self.paths[0]) as src:
                key = "raw_data_1/detector_1/counts"
                np.testing.assert_array_equal(f[key][:], src[key][:] * scale)
                meta = json.loads(f["raw_data_1/simset_summation"][()])
                self.assertEqual(len(meta["sources"]), count)

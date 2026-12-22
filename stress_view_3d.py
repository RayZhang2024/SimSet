"""Interactive, model-coordinate stress section viewer."""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pyvista as pv
from pyvistaqt import QtInteractor
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QSlider, QVBoxLayout, QWidget,
)

from stress_view_geometry import (
    clipped_map, detect_planes, match_measurements, match_warnings, pixel_map, plane_basis, section_triangles,
)
from stress_view_scale import metric_label, scale_format, scale_range


def read_measurement_points(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = {name.strip().lower(): name for name in (reader.fieldnames or [])}
        required = ("label", "model_x", "model_y", "model_z")
        if any(key not in fields for key in required):
            raise ValueError("CSV requires label, model_x, model_y and model_z columns.")
        return [tuple(row.get(fields[key], "") for key in required) for row in reader]


class Stress3DDialog(QDialog):
    def __init__(self, parent, columns, rows_by_column, selected_column, mesh_loader,
                 mesh=None, mesh_path=None, points_path=None, initial_points=None):
        super().__init__(parent)
        self.setWindowTitle("3D Stress View")
        self.resize(1100, 740)
        self.mesh_loader = mesh_loader
        self.mesh = mesh
        self.points = list(initial_points or [])
        self.rows_by_column = rows_by_column
        self.sections = []
        self.xyz = np.empty((0, 3))
        self.values = np.empty(0)
        self._camera_initialized = False
        self._scale_bounds = None
        root = QVBoxLayout(self)
        form = QFormLayout()
        root.addLayout(form)
        self.model_path = QLineEdit(str(mesh_path or ""))
        self.points_path = QLineEdit("Current Plan measurements" if self.points else str(points_path or ""))
        self.model_path.setReadOnly(True)
        self.points_path.setReadOnly(True)
        for label, field, callback in (("Model", self.model_path, self.browse_model),
                                       ("Measurement CSV", self.points_path, self.browse_points)):
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(field, 1)
            button = QPushButton("Browse…")
            button.clicked.connect(callback)
            layout.addWidget(button)
            form.addRow(label, row)
        self.column = QComboBox()
        for key, label in columns:
            self.column.addItem(label, key)
        index = self.column.findData(selected_column)
        if index >= 0:
            self.column.setCurrentIndex(index)
        form.addRow("Result column", self.column)
        self.tolerance = QDoubleSpinBox()
        self.tolerance.setDecimals(3)
        self.tolerance.setRange(0.001, 1000)
        self.tolerance.setValue(0.1)
        self.tolerance.setSuffix(" mm")
        form.addRow("Plane tolerance", self.tolerance)
        self.manual = QCheckBox("Use manual normal")
        self.normal_fields = []
        normal_row = QWidget()
        normal_layout = QHBoxLayout(normal_row)
        normal_layout.setContentsMargins(0, 0, 0, 0)
        normal_layout.addWidget(self.manual)
        for value in (0, 0, 1):
            box = QDoubleSpinBox()
            box.setDecimals(4)
            box.setRange(-1000, 1000)
            box.setValue(value)
            box.setEnabled(False)
            self.manual.toggled.connect(box.setEnabled)
            self.normal_fields.append(box)
            normal_layout.addWidget(box)
        form.addRow("Plane normal XYZ", normal_row)
        controls = QHBoxLayout()
        self.plane = QComboBox()
        self.plane.addItem("All planes")
        self.mode = QComboBox()
        self.mode.addItems(["Interpolated map", "Pixel map (nearest point)", "Points only"])
        self.spacing = QDoubleSpinBox()
        self.spacing.setDecimals(1)
        self.spacing.setRange(0.1, 20.0)
        self.spacing.setValue(2.0)
        self.spacing.setSingleStep(0.5)
        self.spacing.setToolTip("Maximum cell radius in units of local/median point spacing.")
        form.addRow("Pixel spacing limit ×", self.spacing)
        self.manual_scale = QCheckBox("Manual colour range")
        self.scale_min = QLineEdit()
        self.scale_max = QLineEdit()
        self.scale_min.setPlaceholderText("Minimum")
        self.scale_max.setPlaceholderText("Maximum")
        self.scale_min.setEnabled(False)
        self.scale_max.setEnabled(False)
        self.zero_scale = QCheckBox("Centre on zero")
        scale_row = QWidget()
        scale_layout = QHBoxLayout(scale_row)
        scale_layout.setContentsMargins(0, 0, 0, 0)
        scale_layout.addWidget(self.manual_scale)
        scale_layout.addWidget(self.scale_min)
        scale_layout.addWidget(self.scale_max)
        scale_layout.addWidget(self.zero_scale)
        apply_scale = QPushButton("Apply scale")
        scale_layout.addWidget(apply_scale)
        form.addRow("Colour scale", scale_row)
        self.scale_status = QLabel("")
        form.addRow("", self.scale_status)
        self.show_points = QCheckBox("Show points")
        self.show_points.setChecked(True)
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(35)
        self.opacity.setMaximumWidth(130)
        controls.addWidget(QLabel("Plane"))
        controls.addWidget(self.plane)
        controls.addWidget(self.mode)
        controls.addWidget(self.show_points)
        controls.addWidget(QLabel("Model opacity"))
        controls.addWidget(self.opacity)
        update = QPushButton("Update")
        update.clicked.connect(self.update_data)
        reset = QPushButton("Reset camera")
        reset.clicked.connect(self.reset_camera)
        controls.addWidget(update)
        controls.addWidget(reset)
        root.addLayout(controls)
        self.status = QLabel("Load a model and measurement CSV, then select Update.")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.plotter = QtInteractor(self, auto_update=False)
        root.addWidget(self.plotter, 1)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        root.addWidget(close)
        self.plane.currentIndexChanged.connect(self.render_view)
        self.mode.currentIndexChanged.connect(self.render_view)
        self.spacing.valueChanged.connect(self.invalidate_data)
        self.manual_scale.toggled.connect(self._toggle_manual_scale)
        self.zero_scale.toggled.connect(self.apply_scale)
        apply_scale.clicked.connect(self.apply_scale)
        self.show_points.toggled.connect(self.render_view)
        self.opacity.valueChanged.connect(self.render_view)
        self.column.currentIndexChanged.connect(self._column_changed)
        self.tolerance.valueChanged.connect(self.invalidate_data)
        self.manual.toggled.connect(self.invalidate_data)
        for box in self.normal_fields:
            box.valueChanged.connect(self.invalidate_data)
        if not self.points and points_path and Path(points_path).is_file():
            try:
                self.points = read_measurement_points(points_path)
            except (OSError, ValueError) as exc:
                self.status.setText(str(exc))
        if self.mesh is not None:
            self.render_view()

    def _toggle_manual_scale(self, checked):
        self.scale_min.setEnabled(checked)
        self.scale_max.setEnabled(checked)
        if checked and len(self.values):
            low, high = scale_range(self.values)
            self.scale_min.setText(f"{low:.16g}")
            self.scale_max.setText(f"{high:.16g}")
        self.apply_scale()

    def _column_changed(self, *_args):
        # Bounds can have different units after changing the metric.
        self.manual_scale.setChecked(False)
        self.scale_min.clear()
        self.scale_max.clear()
        self.invalidate_data()

    def apply_scale(self, *_args):
        try:
            bounds = None
            if self.manual_scale.isChecked():
                try:
                    bounds = (float(self.scale_min.text()), float(self.scale_max.text()))
                except ValueError as exc:
                    raise ValueError("Enter numeric minimum and maximum colour limits.") from exc
                scale_range([], bounds)
            self._scale_bounds = bounds
            self.scale_status.setText("")
            self.render_view()
        except ValueError as exc:
            self.scale_status.setText(str(exc))

    def invalidate_data(self, *_args):
        self.sections = []
        self.xyz = np.empty((0, 3))
        self.values = np.empty(0)
        self.plane.blockSignals(True)
        self.plane.clear()
        self.plane.addItem("All planes", -1)
        self.plane.blockSignals(False)
        self.status.setText("Settings changed. Select Update to recalculate the map.")
        self.render_view()

    def browse_model(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Load sample mesh", self.model_path.text() or str(Path.cwd()),
            "Mesh/CAD files (*.stl *.sat *.ply *.obj *.off *.glb *.gltf);;All files (*.*)")
        if path:
            try:
                mesh = self.mesh_loader(Path(path))
            except Exception as exc:
                self.status.setText(f"Could not load model: {exc}")
                return
            self.mesh = mesh
            self.model_path.setText(path)
            self._camera_initialized = False
            self.invalidate_data()
            self.status.setText("Model loaded. Select Update to calculate the map.")

    def browse_points(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Load measurement CSV", self.points_path.text() or str(Path.cwd()),
            "CSV files (*.csv);;All files (*.*)")
        if path:
            try:
                points = read_measurement_points(path)
            except (OSError, ValueError, csv.Error) as exc:
                self.status.setText(f"Could not load CSV: {exc}")
                return
            self.points = points
            self.points_path.setText(path)
            self.invalidate_data()
            self.status.setText("Measurement CSV loaded. Select Update to match values.")

    def update_data(self):
        self.sections = []
        self.xyz = np.empty((0, 3))
        self.values = np.empty(0)
        try:
            if self.mesh is None or not self.points:
                raise ValueError("Load a model and measurement CSV first.")
            rows = self.rows_by_column.get(self.column.currentData(), [])
            labels, self.xyz, self.values, skipped = match_measurements(self.points, rows)
            if not len(self.xyz):
                raise ValueError("No unambiguous numeric matches between Point ID and CSV label.")
            normal = [box.value() for box in self.normal_fields] if self.manual.isChecked() else None
            groups, normal, ambiguous = detect_planes(self.xyz, self.tolerance.value(), normal)
            notes = [f"{len(labels)} matched; {skipped} unmatched, duplicate or invalid row(s) skipped."]
            notes.extend(match_warnings(self.points, rows))
            if ambiguous:
                notes.append("Plane grouping is ambiguous. Enter a manual normal to map sections.")
            elif not groups:
                notes.append("No noncollinear plane detected. Showing points only.")
            elif normal is not None:
                u, v = plane_basis(normal)
                for ids in groups:
                    origin = self.xyz[ids].mean(axis=0)
                    deviation = np.abs((self.xyz[ids] - origin) @ normal)
                    section = {"ids": ids, "origin": origin, "mesh": None, "pixel_mesh": None}
                    try:
                        section_xy = section_triangles(self.mesh, origin, normal, u, v)
                        xy = np.column_stack(((self.xyz[ids]-origin) @ u, (self.xyz[ids]-origin) @ v))
                        for key, builder in (("mesh", clipped_map), ("pixel_mesh", pixel_map)):
                            try:
                                if key == "pixel_mesh":
                                    vertices, faces, values = builder(xy, self.values[ids], section_xy, self.spacing.value())
                                else:
                                    vertices, faces, values = builder(xy, self.values[ids], section_xy)
                                xyz = origin + vertices[:, :1]*u + vertices[:, 1:]*v
                                faces = np.column_stack((np.full(len(faces), 3), faces)).ravel()
                                surface = pv.PolyData(xyz, faces)
                                surface["value"] = values
                                section[key] = surface
                            except (ValueError, RuntimeError, np.linalg.LinAlgError) as exc:
                                name = "Pixel" if key == "pixel_mesh" else "Interpolated"
                                notes.append(f"Section {len(self.sections)+1} {name} map: {exc}")
                    except (ValueError, RuntimeError) as exc:
                        notes.append(f"Section {len(self.sections)+1}: {exc} Points remain available.")
                    self.sections.append(section)
                    notes.append(f"Section {len(self.sections)}: {len(ids)} points, "
                                 f"max deviation {deviation.max():.3g} mm, "
                                 f"RMS {np.sqrt(np.mean(deviation**2)):.3g} mm.")
            if groups and sum(map(len, groups)) < len(self.xyz):
                notes.append("Some points could not be grouped; they are shown as markers.")
            if len(self.xyz):
                bounds = self.mesh.bounds
                lower, upper = np.array(bounds)[::2], np.array(bounds)[1::2]
                if np.any(np.any((self.xyz < lower-1e-6) | (self.xyz > upper+1e-6), axis=1)):
                    notes.append("Some points lie outside the model bounds. Check coordinate frames.")
            self.status.setText(" ".join(notes))
        except (ValueError, RuntimeError, np.linalg.LinAlgError) as exc:
            self.status.setText(str(exc))
        self.plane.blockSignals(True)
        self.plane.clear()
        self.plane.addItem("All planes", -1)
        for i in range(len(self.sections)):
            self.plane.addItem(f"Section {i+1}", i)
        self.plane.blockSignals(False)
        self.render_view()

    def render_view(self, *_args):
        if not hasattr(self, "plotter"):
            return
        self.plotter.clear()
        if self.mesh is not None:
            self.plotter.add_mesh(self.mesh, color="lightgray", opacity=self.opacity.value()/100,
                                  name="model", reset_camera=False, render=False)
        if len(self.values):
            low, high = scale_range(self.values, self._scale_bounds, self.zero_scale.isChecked())
            label = metric_label(self.column.currentText(), self.column.currentData())
            selected = self.plane.currentData()
            visible = [s for i, s in enumerate(self.sections) if selected in (-1, i, None)]
            mode = self.mode.currentIndex()
            key = "pixel_mesh" if mode == 1 else "mesh"
            mapped = False
            if mode != 2:
                for i, section in enumerate(visible):
                    if section.get(key) is not None:
                        self.plotter.add_mesh(section[key], scalars="value", cmap="viridis",
                                              clim=(low, high), show_scalar_bar=False, lighting=False,
                                              name=f"section{i}",
                                              reset_camera=False, render=False)
                        mapped = True
            ids = np.array([], dtype=int)
            if self.show_points.isChecked() or mode == 2 or not visible:
                ids = np.arange(len(self.xyz)) if selected in (-1, None) or not visible else visible[0]["ids"]
            else:
                # Failed sections and ungrouped measurements must remain visible
                # even if other sections have maps and Show points is unchecked.
                failed = [s["ids"] for s in visible if s.get(key) is None]
                if selected in (-1, None):
                    grouped = np.concatenate([s["ids"] for s in self.sections]) if self.sections else np.array([], dtype=int)
                    failed.append(np.setdiff1d(np.arange(len(self.xyz)), grouped))
                if failed:
                    ids = np.unique(np.concatenate(failed)).astype(int)
            if len(ids):
                points = pv.PolyData(self.xyz[ids])
                points["value"] = self.values[ids]
                self.plotter.add_mesh(points, scalars="value", cmap="viridis", clim=(low, high),
                                      point_size=9, render_points_as_spheres=True,
                                      show_scalar_bar=False, reset_camera=False, render=False)
                mapped = True
            if mapped:
                self.plotter.add_scalar_bar(title=label, fmt=scale_format(low, high), n_labels=5)
        if not self._camera_initialized and (self.mesh is not None or len(self.xyz)):
            self.plotter.reset_camera()
            self._camera_initialized = True
        self.plotter.render()

    def reset_camera(self):
        self.plotter.reset_camera()

    def closeEvent(self, event):
        self.plotter.close()
        super().closeEvent(event)

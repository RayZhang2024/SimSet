"""Interactive, model-coordinate stress section viewer."""
from __future__ import annotations

import csv
from pathlib import Path
from html import escape

import numpy as np
import pyvista as pv
from pyvistaqt import QtInteractor
from PyQt5.QtCore import Qt, QEvent, QPoint, QTimer
from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QSlider, QVBoxLayout, QWidget,
    QScrollArea, QGroupBox, QInputDialog,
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
        self._plan_mesh, self._plan_mesh_path = mesh, mesh_path
        self._plan_points, self._plan_points_path = list(self.points), points_path
        self.rows_by_column = rows_by_column
        self.sections = []
        self.labels = []
        self.xyz = np.empty((0, 3))
        self.values = np.empty(0)
        self._camera_initialized = False
        self._scale_bounds = None
        self._pick_surfaces = {}
        self._model_actor = None
        self._visible_points = np.array([], dtype=int)
        self._dragging = False
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        body = QHBoxLayout()
        root.addLayout(body, 1)
        self.sidebar = QScrollArea()
        self.sidebar.setWidgetResizable(True)
        self.sidebar.setMinimumWidth(245)
        self.sidebar.setMaximumWidth(305)
        panel = QWidget()
        self.sidebar.setWidget(panel)
        side = QVBoxLayout(panel)
        side.setContentsMargins(5, 5, 5, 5)
        body.addWidget(self.sidebar)

        def group(title):
            box = QGroupBox(title)
            layout = QFormLayout(box)
            layout.setContentsMargins(6, 5, 6, 5)
            layout.setHorizontalSpacing(5)
            layout.setVerticalSpacing(4)
            side.addWidget(box)
            return layout

        data = group("Data")
        self.model_path = QLineEdit(str(mesh_path or ""))
        self.points_path = QLineEdit("Plan measurements" if self.points else "")
        self.model_path.setReadOnly(True)
        self.points_path.setReadOnly(True)
        for label, field, callback in (("Model", self.model_path, self.browse_model),
                                       ("Points", self.points_path, self.browse_points)):
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(field, 1)
            button = QPushButton("…")
            button.setToolTip("Browse for " + label.lower())
            button.clicked.connect(callback)
            layout.addWidget(button)
            data.addRow(label, row)
        self.use_plan = QPushButton("Use Plan data")
        self.use_plan.clicked.connect(self.use_plan_data)
        data.addRow(self.use_plan)
        display = group("Display")
        self.column = QComboBox()
        for key, label in columns:
            self.column.addItem(label, key)
        index = self.column.findData(selected_column)
        if index >= 0:
            self.column.setCurrentIndex(index)
        display.addRow("Column", self.column)
        self.mode = QComboBox()
        self.mode.addItems(["Interpolated map", "Pixel map (nearest point)", "Points only"])
        display.addRow("Mode", self.mode)
        self.plane = QComboBox()
        self.plane.addItem("All planes", -1)
        display.addRow("Section", self.plane)
        self.show_points = QCheckBox("Show points")
        self.show_points.setChecked(True)
        self.hover_enabled = QCheckBox("Hover details")
        self.hover_enabled.setChecked(True)
        toggles = QWidget()
        toggle_row = QHBoxLayout(toggles)
        toggle_row.setContentsMargins(0, 0, 0, 0)
        toggle_row.addWidget(self.show_points)
        toggle_row.addWidget(self.hover_enabled)
        display.addRow(toggles)
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(35)
        display.addRow("Opacity", self.opacity)
        self.update_button = QPushButton("Update view")
        self.update_button.clicked.connect(self.update_data)
        display.addRow(self.update_button)

        advanced_toggle = QPushButton("Advanced ▸")
        advanced_toggle.setCheckable(True)
        side.addWidget(advanced_toggle)
        advanced_box = QWidget()
        advanced = QFormLayout(advanced_box)
        advanced.setContentsMargins(4, 3, 4, 3)
        advanced.setHorizontalSpacing(5)
        advanced.setVerticalSpacing(4)
        side.addWidget(advanced_box)
        advanced_box.hide()
        advanced_toggle.toggled.connect(advanced_box.setVisible)
        advanced_toggle.toggled.connect(lambda on: advanced_toggle.setText("Advanced ▾" if on else "Advanced ▸"))
        self.tolerance = QDoubleSpinBox()
        self.tolerance.setDecimals(3)
        self.tolerance.setRange(0.001, 1000)
        self.tolerance.setValue(0.1)
        self.tolerance.setSuffix(" mm")
        advanced.addRow("Tolerance", self.tolerance)
        self.manual = QCheckBox("Manual normal")
        advanced.addRow(self.manual)
        self.normal_fields = []
        normal_row = QWidget()
        normal_layout = QHBoxLayout(normal_row)
        normal_layout.setContentsMargins(0, 0, 0, 0)
        for value in (0, 0, 1):
            box = QDoubleSpinBox()
            box.setDecimals(4)
            box.setRange(-1000, 1000)
            box.setValue(value)
            box.setEnabled(False)
            self.manual.toggled.connect(box.setEnabled)
            self.normal_fields.append(box)
            normal_layout.addWidget(box)
        advanced.addRow("Normal XYZ", normal_row)
        self.spacing = QDoubleSpinBox()
        self.spacing.setDecimals(1)
        self.spacing.setRange(0.1, 20.0)
        self.spacing.setValue(2.0)
        self.spacing.setSingleStep(0.5)
        advanced.addRow("Pixel limit ×", self.spacing)
        self.manual_scale = QCheckBox("Manual colour range")
        self.scale_min = QLineEdit()
        self.scale_max = QLineEdit()
        self.scale_min.setPlaceholderText("Minimum")
        self.scale_max.setPlaceholderText("Maximum")
        self.scale_min.setEnabled(False)
        self.scale_max.setEnabled(False)
        self.zero_scale = QCheckBox("Centre on zero")
        advanced.addRow(self.manual_scale)
        advanced.addRow("Min", self.scale_min)
        advanced.addRow("Max", self.scale_max)
        advanced.addRow(self.zero_scale)
        apply_scale = QPushButton("Apply scale")
        advanced.addRow(apply_scale)
        self.scale_status = QLabel("")
        self.scale_status.setWordWrap(True)
        advanced.addRow(self.scale_status)
        self.status = QLabel("Load a model and measurement CSV, then select Update.")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        side.addWidget(self.status)
        side.addStretch(1)

        viewer = QWidget()
        view_layout = QVBoxLayout(viewer)
        view_layout.setContentsMargins(0, 0, 0, 0)
        toolbar = QHBoxLayout()
        self.panel_toggle = QPushButton("Settings")
        self.panel_toggle.setCheckable(True)
        self.panel_toggle.setChecked(True)
        self.panel_toggle.toggled.connect(self.sidebar.setVisible)
        toolbar.addWidget(self.panel_toggle)
        reset = QPushButton("Reset camera")
        reset.clicked.connect(self.reset_camera)
        toolbar.addWidget(reset)
        self.normal_view = QPushButton("View normal to section")
        self.normal_view.clicked.connect(self.view_normal)
        toolbar.addWidget(self.normal_view)
        toolbar.addStretch(1)
        view_layout.addLayout(toolbar)
        self.plotter = QtInteractor(viewer, auto_update=False)
        view_layout.addWidget(self.plotter, 1)
        body.addWidget(viewer, 1)
        footer = QHBoxLayout()
        footer.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        footer.addWidget(close)
        root.addLayout(footer)
        self._tooltip = QLabel(None, Qt.ToolTip)
        self._tooltip.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._tooltip.setTextFormat(Qt.RichText)
        self._tooltip.setMargin(5)
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(35)
        self._hover_timer.timeout.connect(self._show_hover)
        self._hover_position = None
        self.plotter.setMouseTracking(True)
        self.plotter.installEventFilter(self)
        self.plane.currentIndexChanged.connect(self.render_view)
        self.mode.currentIndexChanged.connect(self.render_view)
        self.spacing.valueChanged.connect(self.invalidate_data)
        self.manual_scale.toggled.connect(self._toggle_manual_scale)
        self.zero_scale.toggled.connect(self.apply_scale)
        apply_scale.clicked.connect(self.apply_scale)
        self.show_points.toggled.connect(self.render_view)
        self.hover_enabled.toggled.connect(lambda on: None if on else self._tooltip.hide())
        self.opacity.valueChanged.connect(self.render_view)
        self.column.currentIndexChanged.connect(self._column_changed)
        self.tolerance.valueChanged.connect(self.invalidate_data)
        self.manual.toggled.connect(self.invalidate_data)
        for box in self.normal_fields:
            box.valueChanged.connect(self.invalidate_data)
        if not self.points and points_path and Path(points_path).is_file():
            try:
                self.points = read_measurement_points(points_path)
                self._plan_points = list(self.points)
                self.points_path.setText("Plan measurements")
            except (OSError, ValueError, csv.Error) as exc:
                self.status.setText(str(exc))
        self.model_path.setToolTip(str(mesh_path or "No Plan model loaded"))
        self.points_path.setToolTip(str(points_path or "Current Plan measurement table"))
        self.render_view()
        if self.mesh is not None and self.points:
            QTimer.singleShot(0, self.update_data)

    def use_plan_data(self):
        self.mesh = self._plan_mesh
        self.points = list(self._plan_points)
        self.model_path.setText(str(self._plan_mesh_path or ("Plan model" if self.mesh is not None else "")))
        self.points_path.setText("Plan measurements" if self.points else "")
        self.model_path.setToolTip(str(self._plan_mesh_path or "No Plan model loaded"))
        self.points_path.setToolTip(str(self._plan_points_path or "Current Plan measurement table"))
        self._camera_initialized = False
        self.invalidate_data()
        if self.mesh is not None and self.points:
            self.update_data()
        else:
            self.status.setText("Load the missing model or measurement CSV.")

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
        self._tooltip.hide()
        self.sections = []
        self.labels = []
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
            self.model_path.setToolTip(path)
            self._camera_initialized = False
            self.invalidate_data()
            self.status.setText("Model loaded. Select Update to calculate the map.")
            if self.points:
                self.update_data()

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
            self.points_path.setToolTip(path)
            self.invalidate_data()
            self.status.setText("Measurement CSV loaded. Select Update to match values.")
            if self.mesh is not None:
                self.update_data()

    def update_data(self):
        self._tooltip.hide()
        self.sections = []
        self.labels = []
        self.xyz = np.empty((0, 3))
        self.values = np.empty(0)
        try:
            if self.mesh is None or not self.points:
                raise ValueError("Load a model and measurement CSV first.")
            rows = self.rows_by_column.get(self.column.currentData(), [])
            labels, self.xyz, self.values, skipped = match_measurements(self.points, rows)
            self.labels = labels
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
                    section = {"ids": ids, "origin": origin, "normal": normal,
                               "number": len(self.sections) + 1,
                               "mesh": None, "pixel_mesh": None}
                    try:
                        section_xy = section_triangles(self.mesh, origin, normal, u, v)
                        xy = np.column_stack(((self.xyz[ids]-origin) @ u, (self.xyz[ids]-origin) @ v))
                        for key, builder in (("mesh", clipped_map), ("pixel_mesh", pixel_map)):
                            try:
                                if key == "pixel_mesh":
                                    vertices, faces, values, owners = builder(
                                        xy, self.values[ids], section_xy, self.spacing.value(), return_owners=True)
                                else:
                                    vertices, faces, values = builder(xy, self.values[ids], section_xy)
                                xyz = origin + vertices[:, :1]*u + vertices[:, 1:]*v
                                faces = np.column_stack((np.full(len(faces), 3), faces)).ravel()
                                surface = pv.PolyData(xyz, faces)
                                surface["value"] = values
                                if key == "pixel_mesh":
                                    surface.cell_data["measurement_index"] = ids[owners]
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
        self._hide_hover()
        self._pick_surfaces = {}
        self._visible_points = np.array([], dtype=int)
        self._model_actor = None
        self.plotter.clear()
        if self.mesh is not None:
            self._model_actor = self.plotter.add_mesh(self.mesh, color="lightgray", opacity=self.opacity.value()/100,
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
                        actor = self.plotter.add_mesh(section[key], scalars="value", cmap="viridis",
                                              clim=(low, high), show_scalar_bar=False, lighting=False,
                                              name=f"section{i}",
                                              reset_camera=False, render=False)
                        self._pick_surfaces[actor.GetAddressAsString("")] = (
                            actor, "pixel" if mode == 1 else "interpolated", section)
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
                self._visible_points = ids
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

    def view_normal(self):
        if not self.sections:
            self.status.setText("Calculate a measurement section first.")
            return
        selected = self.plane.currentData()
        if selected in (-1, None):
            if len(self.sections) > 1:
                names = [f"Section {s['number']}" for s in self.sections]
                choice, ok = QInputDialog.getItem(self, "View normal", "Section", names, 0, False)
                if not ok:
                    return
                selected = names.index(choice)
            else:
                selected = 0
            self.plane.setCurrentIndex(selected + 1)
        section = self.sections[selected]
        normal = np.asarray(section["normal"], dtype=float)
        _, up = plane_basis(normal)
        camera = self.plotter.camera
        distance = np.linalg.norm(np.asarray(camera.position) - np.asarray(camera.focal_point))
        distance = max(float(distance), 1.0)
        origin = section["origin"]
        camera.position = origin + normal * distance
        camera.focal_point = origin
        camera.up = up
        self.plotter.renderer.ResetCameraClippingRange()
        self.plotter.render()

    def _hide_hover(self):
        self._hover_timer.stop()
        self._hover_position = None
        self._tooltip.hide()

    def eventFilter(self, watched, event):
        if watched is getattr(self, "plotter", None):
            kind = event.type()
            if kind in (QEvent.Leave, QEvent.MouseButtonPress, QEvent.Wheel):
                self._dragging = kind == QEvent.MouseButtonPress
                self._hide_hover()
            elif kind == QEvent.MouseButtonRelease:
                self._dragging = False
                self._hide_hover()
            elif kind == QEvent.MouseMove:
                if self._dragging or event.buttons() != Qt.NoButton or not self.hover_enabled.isChecked():
                    self._hide_hover()
                else:
                    self._hover_position = (event.pos().x(), event.pos().y(),
                                            event.globalPos().x(), event.globalPos().y())
                    if not self._hover_timer.isActive():
                        self._hover_timer.start()
        return super().eventFilter(watched, event)

    def _show_hover(self):
        if not self._hover_position or not self.hover_enabled.isChecked() or not len(self.values):
            self._tooltip.hide()
            return
        x, y, gx, gy = self._hover_position
        width, height = self.plotter.render_window.GetSize()
        if not width or not height or not self.plotter.width() or not self.plotter.height():
            self._tooltip.hide()
            return
        px = x * width / self.plotter.width()
        py = height - 1 - y * height / self.plotter.height()
        details = self.hover_details(px, py, width / self.plotter.width())
        if details is None:
            self._tooltip.hide()
            return
        title, value, section = details
        metric = metric_label(self.column.currentText(), self.column.currentData())
        self._tooltip.setText(
            f"<b>{escape(title)}</b><br>{escape(metric)}: {value:.9g}<br>{escape(section)}")
        self._tooltip.adjustSize()
        self._tooltip.move(QPoint(gx + 14, gy + 18))
        self._tooltip.show()

    def hover_details(self, px, py, pixel_ratio=1.0):
        """Return a measured or explicitly interpolated value under the cursor."""
        from stress_view_hover import nearest_screen_point, triangle_value
        from vtkmodules.vtkRenderingCore import vtkCellPicker
        renderer = self.plotter.renderer
        selected = self.plane.currentData()
        visible = [s for s in self.sections if selected in (-1, None, s["number"] - 1)]
        # Screen-space picking gives small markers a usable hit target.
        projected = []
        for idx in self._visible_points:
            renderer.SetWorldPoint(*self.xyz[idx], 1.0)
            renderer.WorldToDisplay()
            projected.append(renderer.GetDisplayPoint())
        hit = nearest_screen_point(projected, px, py, 10.0 * pixel_ratio)
        picker = vtkCellPicker()
        picker.SetTolerance(0.0005)
        picker.PickFromListOn()
        for actor, _kind, _section in self._pick_surfaces.values():
            picker.AddPickList(actor)
        if self._model_actor is not None and self.opacity.value() >= 99:
            picker.AddPickList(self._model_actor)
        picked = picker.Pick(px, py, 0, renderer) if picker.GetPickList().GetNumberOfItems() else False
        actor = picker.GetActor() if picked else None
        picked_depth = None
        if picked:
            renderer.SetWorldPoint(*picker.GetPickPosition(), 1.0)
            renderer.WorldToDisplay()
            picked_depth = renderer.GetDisplayPoint()[2]
        if hit is not None and (picked_depth is None or projected[hit][2] <= picked_depth + 1e-5):
            closest = int(self._visible_points[hit])
            section = next((f"Section {s['number']}" for s in visible if closest in s["ids"]), "Ungrouped")
            return f"Point {self.labels[closest]}", float(self.values[closest]), section
        if not picked or not actor or picker.GetCellId() < 0:
            return None
        entry = self._pick_surfaces.get(actor.GetAddressAsString("")) if actor else None
        if not entry:
            return None
        _actor, kind, section = entry
        data, cell_id = picker.GetDataSet(), picker.GetCellId()
        if kind == "pixel":
            owner = int(data.GetCellData().GetArray("measurement_index").GetTuple1(cell_id))
            return f"Point {self.labels[owner]}", float(self.values[owner]), f"Section {section['number']}"
        cell = data.GetCell(cell_id)
        ids = [cell.GetPointId(i) for i in range(cell.GetNumberOfPoints())]
        array = data.GetPointData().GetArray("value")
        value = triangle_value([data.GetPoint(i) for i in ids],
                               [array.GetTuple1(i) for i in ids], picker.GetPickPosition())
        return "Interpolated value", value, f"Section {section['number']}"

    def closeEvent(self, event):
        self._hide_hover()
        self._tooltip.close()
        self.plotter.close()
        super().closeEvent(event)

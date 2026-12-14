# SimSet Plan Tab User Manual

This manual covers only the Plan tab in SimSet. The Plan tab is used to load a sample model, fit the model position from measured feature points, inspect the sample in the instrument view, estimate path lengths and exposure values, and create placement output files.

## Start the App

From the project folder, start the GUI with:

```powershell
.\.venv\Scripts\python .\gui_app.py
```

You can also load files at startup:

```powershell
.\.venv\Scripts\python .\gui_app.py --csv .\example_measurements.csv --mesh .\model\2_thin_pipe.stl
```

## Plan Tab Layout

The Plan tab contains:

- A left control panel for files, setup values, manual placement, and live stage pose.
- A 3D instrument view for the sample, stage, beam, detectors, points, and path overlays.
- An Alignment points table for fitted feature-point correspondences.
- A Measurement points table for target model points, calculated stage readouts, path lengths, and exposure estimates.

## Basic Workflow

1. Load a sample mesh or supported SAT model.
2. Enter the setup geometry values.
3. Load or enter measured feature-point correspondences.
4. Run Fit placement.
5. Check the residuals and 3D view.
6. Load or enter prediction points.
7. Generate stage readouts, path lengths, and exposure estimates.
8. Save the project or export output files.

## Load a Sample Model

Use File > Load mesh/SAT or the Load mesh/SAT toolbar button.

Supported inputs include STL and common mesh formats such as PLY, OBJ, OFF, GLB, and GLTF. Simple polyhedral ACIS SAT files can also load. Curved or complex SAT files must be converted to STL first because the Plan tab needs triangle mesh geometry for ray tracing, clipping, and path-length calculations.

After loading a model, the 3D view shows the sample in the current placement state. If no fit or manual placement is active, the model is shown in its model-coordinate position.

## Setup Geometry

Open the setup/instrument controls from the Plan tab settings if you need to edit full geometry values.

Important values:

- Pivot X/Y/Z: the fixed measurement point in world coordinates. This is the point where the beam, gauge volume, and measurement target are centered.
- Theodolite X/Y/Z: the theodolite or sight-line origin used by the theodolite view and sight-line overlay.
- Slit X/Y/Z, slit width, slit height: the imaging beam slit position and aperture.
- Beam length: the visual and ray-tracing extent for the incoming beam.
- Detector dimensions: the imaging detector display and map extents.
- Collimator: the gauge-volume depth used for exposure and gauge-volume calculations.
- Material: the material model used for exposure estimates.
- Target uncertainty: the target uncertainty used when a calibrated custom material profile is selected.

Changing setup values updates the 3D view and invalidates detector/path calculations that depend on the old geometry.

## Measurement Table

The measurement table is used to fit the model-to-stage transform. Each row is one measured feature point.

Columns:

- Label: point name.
- Model X/Y/Z: point coordinates in the CAD or mesh model coordinate system.
- Stage X/Y/Z: stage readout when that physical point was moved to the pivot.

You can load a CSV with:

```csv
label,model_x,model_y,model_z,stage_x,stage_y,stage_z
```

Use the measurement toolbar to load, save, add, delete, clear, fit, move selected points to the pivot, and control automatic point-to-pivot behavior.

## Fit Placement

After entering at least enough measured point correspondences, click Fit placement.

The app computes the rigid transform from model coordinates to the stage frame. The fit report shows translation, rotation, and residuals. Use the residuals to check whether the entered model points and stage readouts are consistent.

If residuals are unexpectedly large, check:

- Model coordinates are in the same units as the stage readouts.
- Each row pairs the correct model feature with the corresponding measured stage readout.
- Stage X/Y/Z values were recorded when the feature point was at the pivot.
- The mesh is loaded in the expected model coordinate system.

## Manual Sample Placement

Use Manual Sample Placement when you want to bypass the fitted transform or inspect a known transform manually.

Controls:

- Enable manual placement: uses manual values instead of the fitted transform.
- Model->Stage X/Y/Z: manual translation from model coordinates to stage coordinates.
- Local Rot X/Y/Z: manual local rotations.
- Load transform: copies the current fitted transform into the manual controls.

The Live Stage Pose controls still apply on top of either fitted placement or manual placement.

## Live Stage Pose

The Live Stage Pose controls simulate the current stage readout.

- Stage X/Y/Z: current stage translations in the stage-local coordinate frame.
- Omega: current stage rotation about the pivot.
- Reset pose: returns the live stage pose to zero.

Selecting a measurement or prediction row can move that point to the pivot when Auto move on select is enabled. This updates the live stage pose so the selected point is centered at the measurement position.

## 3D View Controls

Use the view toolbar or View menu to inspect the setup.

Common controls:

- Isometric and axis views: jump to standard camera directions.
- Theodolite view: look from the theodolite position toward the pivot.
- Parallel projection: switch between perspective and orthographic view.
- Show Stage, Beam, Gauge Volume, Detectors, Feature Points, Prediction Points, Sample Triad, Sight Line, Diffraction Vectors, and Path Length Overlays: turn scene elements on or off.
- Compute detector map: calculate the imaging detector path-length map for the current setup.
- Export detector map: save the current detector map as FITS or TIFF.

## Measurement Points Table

The Measurement points tab contains the table of planned measurement points.

The right end of the prediction toolbar shows **Estimated overall time** in hours: total planned UAmp divided by the **Time estimate divisor** (default 80 UAmp/hour) in Settings > Prediction time estimate. Both-bank scans use the larger bank exposure for each point because the banks collect simultaneously; a single-bank material uses its calibrated bank. The total uses the displayed planned exposures, including the 5% margin. The divisor is saved in the project, and changing it updates the estimate without recalculating predictions. If any required row exposure is missing or unavailable, the overall estimate shows a dash until valid predictions are available.


Columns:

- Label: target point name.
- Model X/Y/Z: target point in model coordinates.
- Stage X/Y/Z: calculated stage readout that moves the target point to the pivot.
- Omega: the angle used for that row, between -180 and +180 degrees, shown between Stage Z and Path 1.
- Path 1 and Path 2: calculated diffraction path lengths for the two banks.
- UAmp1 and UAmp2: estimated exposure values for the two banks.

Typical prediction workflow:

1. Load or enter prediction model points.
2. Generate stage readouts.
3. Generate path lengths.
4. Estimate UAmp.
5. Create scan file.

Generating stage readouts requires a fitted transform or enabled manual placement. Generating path lengths also requires a loaded mesh and a valid placed sample.

**Path Optimisation**, beside Create scan file, is off by default. When enabled, Generate readouts, paths & UAmp compares the current Omega and its 180-degree counterpart (for example -45/135 or 45/-135) for every point. It selects one complete pose per row: paths and bank-specific exposures always belong to the same angle. The target selector beside the checkbox offers **Both paths**, **Path 1 only**, and **Path 2 only**. Both paths uses the larger exposure across calibrated banks; a single-bank material uses its calibrated bank. Path 1 only chooses Omega using UAmp1, while Path 2 only uses UAmp2. An explicitly selected bank must have a calibration. Both path lengths still come from one selected angle, so improving the chosen bank may worsen the other bank. For Path 1 only, UAmp2 is shown as N/A; for Path 2 only, UAmp1 is N/A. Scan export fixes the bank to the generated single-path target, and the overall time estimate sums only that bank's planned exposures. These choices are attached to generated results and preserved in CSV/project files, rather than inferred from a subsequently changed UI control. The target is saved with the project; changing it with optimisation enabled automatically updates existing predictions.

If the difference between the two requirements is **1 UAmp or less**, the row retains the previous row's selected Omega. The first row retains the current Omega within that tolerance. Larger differences select the lower required exposure. The calculation adds a 5% planning margin to each bank's predicted exposure. The optimisation comparison uses those margin-adjusted values before rounding; the table and scan exposure values are then rounded up to the next 0.1 UAmp and shown with one decimal place. Saving, loading and exporting existing results do not apply the margin again. This follows table order and reduces unnecessary rotations rather than globally optimising the scan sequence.

**Settings > Path calculation > Angular sampling** controls the number of directions used for each diffraction path average. Fine (1 degree) retains the original 2,494 rays across both banks per point and Omega. Balanced is the default and uses 690 rays; Fast uses 330. Preview is no longer offered. Every grid includes the centre direction and both detector limits. Path Optimisation evaluates two Omegas, doubling these counts. Sampling also applies to live path averages and diffraction maps, is stored in the project, and defaults to Balanced. Projects with a saved Fine, Balanced or Fast choice retain it. Older projects without a sampling choice, or saved with the removed Preview option, switch to Balanced and require regeneration of their prediction results.

Coarser grids are approximations and can miss narrow features near edges, cutouts, or thin walls. Compare important results with Fine before finalising a scan; exposure differences depend on the material calibration, and sampling can affect angle choices near the 1 UAmp switching threshold. Changing sampling clears generated prediction results so they must be regenerated.


Selecting a generated prediction with auto-move enabled previews its stored Omega. Scan export always uses the angle in each row, regardless of the current viewer angle. CSV and project files retain Omega. Older CSV files without Omega import their model points but require regeneration of derived values; older projects use their saved stage Omega for existing generated rows. Changing the optimisation checkbox clears derived results, as do point edits for that row and subsequent rows while optimisation is enabled. Regenerate after changing points, row order, or calculation settings.


## Exposure Estimates

The Estimate UAmp command uses the current material, collimator, slit width, slit height, and path lengths.

For built-in reference materials, the estimate uses the built-in Rietveld count-time law. For calibrated custom materials, it uses the material acquisition profile and Target uncertainty.

Custom material calibrations are bank-specific. In **Setting > Manage Materials**, choose Bank 1, Bank 2, or Both banks independently. Each measurement has optional slit distance (mm), chopper frequency (Hz), Jaw 1 size (mm), and Jaw 2 size (mm) records. Jaw sizes accept a single opening or width x height. Blank records are allowed; these fields are saved with each measurement and do not alter fitting or exposure predictions. Scroll the calibration table horizontally to reach these optional columns. Each measurement has a Bank selector; each bank is fitted separately and has its own optional effective mu, path range, and residual. Both-bank profiles require measurements for both banks. UAmp1 uses only Bank 1's calibration and Path 1; UAmp2 uses only Bank 2's calibration and Path 2. An unavailable bank result appears as N/A with an explanation in its tooltip. Scan export requires valid exposure values only for the banks selected; Both banks requires both and uses the larger exposure.

In **Acquisition Estimation**, choose the bank on each row and leave exactly one numeric quantity blank. Use that bank's path length. **Required exposure for both banks** accepts two paths, a gauge volume and target uncertainty, adds a result for each bank, and reports the shared exposure needed to meet both independent targets. It adds the 5% planning margin to each bank's requirement and uses the larger result, rounded up to the next 0.1 UAmp. Estimated missing exposures also include this margin. Calibration observations, fitted curves, and estimates of other missing quantities retain their original numerical values. Paths are prefilled from the selected prediction row when available.

Older Bank 1/Bank 2 materials retain their assigned bank. Older profiles marked Both banks independently or Combined fit need their measurements assigned to banks and refitted before use. They remain available for review; no bank is guessed from their exposure values. Combined fit is no longer offered for new calibrations.


If Estimate UAmp fails, check that Path 1 and Path 2 have already been generated and that the material setup is valid.

## Save and Export

Available Plan outputs:

- Save Project: saves the current setup, mesh, placement, tables, view settings, and profiles to a `.simsetup` project.
- Load Project: restores a saved `.simsetup` project.
- Export Fit JSON: saves the fitted transform and residual report.
- Save measurement CSV: saves measured feature points.
- Save prediction CSV: saves prediction points and generated values.
- Create scan file: creates a scan command file from prediction rows.
- Export detector map: saves the detector path-length map as FITS or TIFF.

Project files embed the current mesh as STL, even if the original model was loaded from another supported format.

## Common Errors

Failed to load mesh:

- The file is not a supported mesh.
- A SAT file contains curved ACIS geometry. Export it as STL from the CAD/source tool.

Fit failed:

- Not enough valid point correspondences.
- Non-numeric table values.
- Mismatched model and stage points.

Move to pivot failed:

- No fitted transform is available and manual placement is disabled.
- The selected row does not contain valid model coordinates.

Path or detector map failed:

- No mesh is loaded.
- Placement has not been fitted or manually enabled.
- The selected point is outside the model or the ray path does not intersect the mesh as expected.

Create scan file failed:

- Prediction stage readouts are missing.
- UAmp values are missing. Run Estimate UAmp first.

**Settings > Appearance** lets you choose the sample model colour and transparency (0% opaque, 100% invisible). The default is light blue with 70% transparency, consistently across placement methods. Changes apply immediately without recalculating paths or predictions. Appearance is saved with the project; older projects use these defaults.

The placement toolbar axis views (+/-X, +/-Y, +/-Z) and isometric view automatically centre and fit the sample to the current viewport, including perspective and parallel projection. Stage, beam and detector extents do not shrink the sample. Without a model the overview remains available; the theodolite view retains its physical camera position.

Navigation tabs are **Plan**, **Model**, **Fitting**, and **Stress**. Plan contains **Alignment points** and **Measurement points**. The selected tab has a light blue background, bold dark blue text, and a blue accent border.

The **L** button on the Plan view toolbar toggles path lines and labels (also available in View > Show Path Length Overlays). Incoming paths are orange, Bank 1 red, and Bank 2 purple. Lines are world-anchored foreground overlays, visible through the sample surface and updated as the camera or sample moves. Only solid in-material centre-ray segments are drawn. Routes lying on a sample face are retained using surface-intersection tracing with a small mesh-precision tolerance. Air gaps and directions outside the material are omitted. If a centre ray misses material, its numerical bank label can still be shown without drawing a route. The incoming route ends at the measurement point. Labels remain **Bank 1 path** and **Bank 2 path** and report total incident-plus-outgoing angular-average lengths. Temporary centre-path values are marked “average pending” until calculation finishes. Detector visibility is independent of path visibility.

New projects use a default stage offset Z of **-300 mm**. Loading a project retains its saved stage offset and transparency.

Prediction path averages are cached at full precision for each point and Omega during the session. Changing Path Optimisation or its target automatically updates existing predictions and reuses these paths. Enabling optimisation for the first time calculates only any missing 180-degree counterparts. Changing material, uncertainty or gauge volume recalculates exposures from the cached paths. Mesh geometry, placement, pivot, slit position, detector geometry or angular sampling changes require new path calculations. The cache contains scalar averages rather than full detector maps; it is not restored from rounded CSV/table values or saved across app sessions.

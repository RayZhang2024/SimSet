# Export NeXus bank spectra

Open **File > Export NeXus Data…** in the Diffraction Fitting tab. Choose one or
more ENGIN-X histogram `.nxs` files, an existing output folder, CSV or
tab-separated TXT, the banks and a period. The period is numbered from 1 in the
dialog and is selected separately from every input. Periods are never summed.
No peak fit is needed. The supported histogram layout is the same as the raw
NeXus analysis workflow. Compatible derived NeXus files can also be selected.

Choose **Tab-separated TXT (.txt, no commas)** for columns separated by tabs.
The **CSV (.csv, comma-separated)** option uses commas according to its format.
Both numeric formats omit any row containing a `NaN` or infinite value in an
exported column. An export with no valid rows reports an error without creating
an empty spectrum file.

Each source and bank creates a file such as `ENGINX800001_bank1.csv` together
with `ENGINX800001_bank1.csv.json`. The JSON is metadata, not another spectrum.
Existing outputs or ambiguous duplicate names are rejected. Successful outputs
are retained if another file fails, with paths and errors listed in the dialog.
Cancel stops between reads/focusing/publication operations. The dialog remains
responsive while those operations run in a worker thread.

## Intensity and calibration

With **Include calibration** unchecked, the columns are `TOF_us`, `intensity`,
and `intensity_error`. The export contains geometry-focused counts per bin and
propagated counting errors. It is not charge normalized. Relative focusing uses
the nominal 50 m primary flight path and detector geometry, with each bank's
median geometric DIFC as its target. Transmission spectra are excluded.

Checking **Include calibration** enables the calibration JSON selector.
Selecting a valid raw calibration bundle adds `d_spacing_A`, uses that bank's
saved focusing basis and masks, and enables reference-corrected intensity.
Unchecking clears the file and loaded calibration, resets extrapolation and
reference correction, and disables the input. Rechecking requires selecting a
file again. Calibration coefficients must be finite with positive DIFC and
compatible with the current focusing convention and sample geometry.

Reference-corrected intensity is `(sample counts / sample charge) / (saved
reference counts / reference charge)`. Both counting and saved reference
uncertainty are propagated, applying the shared reference uncertainty once.
Intensity error is one standard deviation. Calibration coefficient, smoothing
model and cross-bin covariance uncertainties are not included. The existing
overlap-rebinning convention uses Poisson thinning variance and ignores
correlations between pieces of a split source bin.

## TOF coverage and d-spacing

The export uses the selected sample period's complete TOF edge grid as the
bank-equivalent focused target grid. It does not clip the grid to the saved
reference range. Each row reports the TOF bin centre and the d-spacing of that
same centre. Counts remain bin integrals when the d-spacing column is added.
These are focused bank TOFs, rather than the original individual detector TOFs.

Focusing can give incomplete detector support at boundary bins. Processing keeps
the full grid and marks intensity and error as `NaN` where coverage is incomplete.
The numeric export omits those rows. The JSON retains the original bin edges and
per-bin coverage. Reference-corrected intensity and error are also invalid where
the saved response is invalid, missing, or lacks full coverage. The reference
response is never extrapolated. A completely disjoint reference therefore
produces no valid corrected rows and reports an error.

By default, d-spacing is invalid outside the bundle's `usable_tof_range_us`, so
those rows are omitted when exporting the d-spacing column.
That range currently records the finite reference-corrected CeO2 bin centres.
It is not the span of accepted fitted peaks and does not establish independent
calibration accuracy. The dialog therefore calls it **bundle usable coverage**.
**Extrapolate d-spacing** permits conversion outside that range on the positive,
increasing quadratic branch connected to zero d-spacing. Invalid discriminants,
turning points and nonpositive d-spacings stay `NaN` individually. This option
does not extend reference-response coverage. The metadata records which rows
were extrapolated, and carries the calibration's scientific status. To retain
additional TOF rows, export focused counts without calibration, or explicitly
enable d-spacing extrapolation where appropriate. Invalid detector support or
invalid quadratic conversion still excludes a row.

The coverage selector displays one input and bank at a time, so different input
ranges are not collapsed into an apparently common range. Reference coverage
is an envelope and may contain masked gaps. The exact mask is in the metadata.

## Metadata and reimport

The CSV/TXT begins with named numeric columns and has no prose preamble.
The versioned JSON sidecar records source identity, run, bank, zero-based period,
charge, bin edges, focusing basis, coverage/masks, units, intensity definition,
uncertainty convention and calibration details. Numeric values use 17
significant digits. TOF is in microseconds and d-spacing is in angstroms.

Version 2 metadata also records `exported_row_indices`, mapping numeric rows to
the original full-grid bins, and the original and omitted row counts. The full
coverage and calibration masks refer to that original grid. These records allow
inspection of omitted bin positions without filling the numeric file with NaNs.

SimSet recognises these headers in both CSV and TXT. When the sidecar is
present it verifies the data hash and row mapping and restores calibration
metadata. If rows were omitted, it imports the retained TOF centres as point
data rather than attaching the full edge grid to fewer intensity values. The
original full edges remain in metadata. An unfiltered export restores histogram
edges as before. Version 1 metadata files remain readable. Without a
sidecar, the named intensity/error columns and any supplied d-spacing values
remain readable, but source, bank, charge and original bin edges are unavailable.
Legacy positional two/three-column text and existing CSV inputs remain supported.

Data and metadata are staged before publication. Metadata is published first,
and the numeric file is published last using exclusive hard links, so it is
never silently replaced and cannot appear before completed metadata. Ordinary
publication failures remove the new sidecar. A hard interruption can leave an
orphan sidecar, which should be removed before retrying. File systems that do
not support hard links report an error and require an output folder that does.

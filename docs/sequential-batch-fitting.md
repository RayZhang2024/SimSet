# Sequential batch fitting

In Diffraction → Fitting Settings, enable **Use previous fit in batch**. The
default is on. Uncheck it to fit spectra independently. Fit Batch processes the selected spectra in their displayed
order. Each bank and compatible fitting configuration has its own previous
acceptable result. Spectra with unknown banks are isolated by source path.

The first spectrum uses the standard initialisation. Later fits reuse compatible
profile shape parameters and, where available, HKL-matched peak centres or
Pawley lattice parameters. Intensities and background are estimated from the
current spectrum. Seeds outside the current bounds are skipped or bounded.

An error or a rise in Rwp above 1.5 times the previous accepted Rwp (with a
floor of one percentage point) triggers an independent retry. The lower valid
Rwp is preferred. A warm fit that still looks suspect is marked **Review** and
is not passed on. Each attempt has its own fit timeout, and cancellation stops
the batch without retrying. Results and JSON export record the initialisation
and any review note.

Rwp is a heuristic, not proof of a correct fit. Inspect residuals, uncertainties,
and reflection assignments, especially for weak peaks, abrupt changes, or
changing phases. Reorder the input spectra or turn sequential fitting off when
neighbouring spectra are not comparable.

# Sum repeated NeXus runs

In the Diffraction Fitting tab, choose **File > Sum NeXus Runs…**. Choose an
existing output folder, then add files to each manual group. Edit its output
name, for example `ENGINX800001.nxs`. The name identifies a derived dataset and
does not represent an acquired ISIS run number. The lower table shows each
source file and its charge summed across all periods.

Use **Add group**, **Remove group**, or **Duplicate group** to prepare arbitrary
combinations such as `[1,7]`, `[2,8]`, or `[1,2,7]`. A source may occur in several
groups, which means their results share data and are statistically correlated.
Duplicate paths within one group are ignored by the file picker and rejected by
the summation service. Confirm that every group represents the same sample
position and physical condition, then choose **Sum and save**.

Reading and summation run in a background thread. The dialog cannot close while
the operation is active. It reports individual saved files and failures. A
successful group remains saved when another group fails. Recreate or edit the
remaining groups to retry them. Outputs are never silently overwritten.

Adding files checks the layout, data type, histogram dimensions, spectrum IDs,
TOF edges, detector geometry, units and charges using metadata only. It does not
read or decompress the detector count arrays. Count values and cross-file
compatibility are checked while summing, before an output is published. After
inspection the dialog shows a completion message and restores its controls.
A visible message explains any remaining reason **Sum and save** is disabled,
such as an existing output name, an invalid file, or an unselected confirmation.

## Processing

No calibration is needed to sum raw histograms. Each period's detector counts
and proton charge are summed independently. Every histogram row is retained,
including transmission rows. The service requires identical TOF edges, spectrum
row order, geometry, units and period dimensions. Reordered spectra are explicitly
rejected in this version. Counts must be nonnegative integers and are accumulated
in uint64 storage with an overflow check. Block processing limits working memory.

Counts are saved using lossless HDF5 gzip compression (level 4) with byte shuffle.
Chunks cover one period, up to 16 detector rows and up to 2,048 TOF bins (at most
256 KiB before compression). Each output chunk is accumulated across the inputs
and written once to avoid repeated compressed-chunk rewrites and file fragmentation.
The uint64 count storage preserves overflow safety, while shuffle allows its
mostly zero upper bytes to compress efficiently for ordinary neutron counts.

File size depends on the count distribution and input compression. A sparse
combined histogram should remain compact, although combining runs can fill more
bins and require more bits per count. Dense or irregular data can compress less
well and the output may exceed individual sources. Its size is not expected to
equal either one input or the sum of the input file sizes. Compression changes
storage only and preserves every count exactly.

The output contains both diffraction banks and can be opened through **File >
Load Spectrum** with a compatible calibration JSON active. SimSet's existing
analysis uses the first period, just as for ordinary inputs. All summed periods
remain available in the file and through the reader's `period_index` argument.
Charge normalization uses the combined period charge and shared reference
uncertainty is applied once during analysis.

## Derived file convention and limits

The writer produces a minimal ENGIN-X histogram NeXus using the existing
`/raw_data_1` layout. It retains detector counts, spectrum IDs, TOF edges,
detector geometry, period charges, and total charge. The output run identifier
is the output filename stem and the title explicitly identifies a SimSet sum.
`/raw_data_1/simset_summation` records the contributing paths, source run
numbers, period charges, creation time and processing method as JSON.

Monitor histograms, durations, acquisition timestamps, sample environment logs,
and other ancillary metadata are omitted. They are not copied from the first
run, since that would misrepresent the combined experiment. Geometry is retained
from the first file only after the compatibility checks succeed. This output is
tested for SimSet's reader and analysis pipeline. Compatibility with Mantid,
Open GENIE and other external software has not been established.

Each group is written to a temporary file in the output folder and validated
before exclusive publication to its final name. A failure removes its temporary
file and leaves source files untouched. The service performs no automatic
rebinning, focusing, normalization, calibration, or grouping.

# Sum repeated NeXus runs

Choose **File > Sum NeXus Runs** in the diffraction tab. Select an existing
source folder and output folder. In Excel, copy a rectangle without headings
and press **Ctrl+V** on the first output cell. The table grows in both
directions automatically. For example:

| Output file name | Dataset 1 | Dataset 2 | Dataset 3 |
| --- | --- | --- | --- |
| ENGINX800001 | ENGINX00383279 | ENGINX00383285 | |
| ENGINX800002 | 383280 | 383286 | 383292 |

Numeric input 383280 refers to `ENGINX00383280.nxs`. Source and output
names may include or omit `.nxs`. The output stem is preserved as typed.
Use file names only, without directories. Each output identifies a derived
dataset. Combine at least two distinct runs acquired under the same conditions
at the same sample position. Runs shared across rows produce correlated results.

Paste into any editable cell to replace a block. Blank cells in the pasted
rectangle clear existing entries. Empty rows and gaps between datasets are
ignored. Use **Ctrl+C**, **Ctrl+A**, **Delete**, or the row and column buttons
to edit the plan. The first and last columns are protected against removal.

**Validate** checks the files and compatibility in the background using
metadata only. Hover over a highlighted cell or status for details. After edits
or a folder change, validate again before **Sum and save**. During saving the
service rechecks each group and verifies detector counts. If one row fails,
correct it and validate again. Unchanged saved rows are skipped on retry.
Existing files are protected against replacement. The dialog stays open
until background work finishes.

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

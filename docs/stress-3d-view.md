# 3D Stress View

In the Stress tab, select a result column and click **3D View**. The dialog
uses the currently loaded Plan mesh and measurement table when available.
Browse to replace either input within the dialog. The Plan and Stress tables
remain unchanged. Select a result column, then click **Update**.
When both Plan inputs are available the view is calculated automatically.
**Use Plan data** restores the inputs captured when the dialog opened, including
the current Plan measurement table. Browsing changes only the dialog inputs.

The measurement CSV uses the Plan format with `label,model_x,model_y,model_z`
headers. Coordinates are in model space, in mm. Additional stage columns are
ignored. Each Stress **Point ID** must match one unique CSV **label** after
trimming whitespace. IDs are case-sensitive and leading zeros are significant.
Duplicate IDs, missing matches and non-finite values are excluded. Run numbers
and row order are never used for matching.

The viewer fits a plane to the matched coordinates and can identify parallel
sections. Plane tolerance is the maximum perpendicular deviation in mm.
Ambiguous groupings require a manual normal, expressed in model coordinates.
The normal defines parallel sections; it cannot describe arbitrarily oriented
planes. Maximum and RMS deviations are shown after updating.

The map linearly interpolates between measured points within their convex hull.
It uses the mesh-plane intersection to determine material boundaries,
including holes. Triangles that span a void or extend outside the section are
discarded, which can leave gaps near concave edges or holes. No edge
extrapolation is performed. An open or non-manifold mesh cannot reliably
define a filled section. Too few noncollinear points, unsuitable geometry or
ambiguous grouping result in coloured point markers instead of an inferred map.
Coincident projected measurement positions also disable interpolation for that
section. Resolve duplicate positions before updating the map.

Use the plane selector to display all sections or one section. The colour scale
is shared across sections. Adjust model opacity to see internal maps, toggle
measurement markers, or select **Points only**. Rotate and zoom with the
PyVista controls and use **Reset camera** to restore the view.

## Viewer controls

Hide the settings sidebar with **Settings** to give the viewer more space.
**View normal to section** points the camera perpendicular to the selected
section. If all sections are shown, choose a section when prompted.
The advanced settings contain plane detection, pixel spacing and colour limits.

With **Hover details** enabled, hover over a measurement marker or pixel to
see its Point ID and measured value. Pixel cells report the measurement that
owns the cell. Hovering over an interpolated surface reports an interpolated
value without assigning it a measurement ID. Hover details are hidden while
rotating or zooming.

## Pixel map

Select **Pixel map (nearest point)** for flat-colour cells. Every cell uses
the measured value of its nearest point in the section plane. Cells follow
unequal spacing and may be polygons. They are clipped to the material
section, including holes, and to a modest expansion of the measurement convex
hull. Each hull edge uses half the observed spacing perpendicular to that
edge, bounded by the typical directional spacing. This gives outer grid points
approximately a half-pixel of support beyond the edge.

For each point, directional spacing is estimated from the shortest Delaunay
edge that makes a meaningful angle with its nearest edge. The radius is
limited to the spacing factor times the smaller of that local estimate and
the median directional spacing. This accommodates elongated grids while
limiting isolated measurements. Irregular layouts, abrupt changes in spacing
and sparse data can still produce gaps or oversized cells. Increase or decrease the
**Pixel spacing limit** and select **Update** to recalculate. The cells represent
nearest-point assignments and do not measure stress throughout their area.
Coincident projected points and unsuitable sections fall back to markers.

## Colour scale

The automatic range uses finite matched values across all sections, regardless
of the displayed section. Tick precision adapts to the range and switches to
scientific notation for very small or large values. The scale title includes
the selected column and its units where known. Constant data receive a small
nonzero range. Use **Manual colour range** and **Apply scale** to compare
datasets with the same units and limits. Values beyond those limits use the
end colours. **Centre on zero** makes the range symmetric about zero, useful
for signed stress and strain values.

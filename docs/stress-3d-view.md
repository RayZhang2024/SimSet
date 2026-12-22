# 3D Stress View

In the Stress tab, select a result column and click **3D View**. The dialog
uses the currently loaded Plan mesh and measurement table when available.
Browse to replace either input within the dialog. The Plan and Stress tables
remain unchanged. Select a result column, then click **Update**.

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

"""Geometry and matching for planar stress maps. Coordinates are model-space mm."""
from __future__ import annotations

from collections import Counter
from itertools import combinations

import numpy as np
from scipy.spatial import ConvexHull, Delaunay, QhullError, cKDTree


def match_measurements(points, rows):
    """Match exact, stripped IDs. Ambiguous IDs are excluded on either side."""
    point_counts = Counter(str(p[0]).strip() for p in points)
    row_counts = Counter(str(r[0]).strip() for r in rows)
    lookup = {str(p[0]).strip(): p[1:] for p in points if point_counts[str(p[0]).strip()] == 1}
    coords, values, labels = [], [], []
    skipped = 0
    for label, value in rows:
        label = str(label).strip()
        if not label or point_counts[label] != 1 or row_counts[label] != 1 or label not in lookup:
            skipped += 1
            continue
        try:
            xyz = np.asarray(lookup[label], dtype=float)
            value = float(value)
            if xyz.shape != (3,) or not np.all(np.isfinite(xyz)) or not np.isfinite(value):
                raise ValueError()
        except (TypeError, ValueError):
            skipped += 1
            continue
        labels.append(label)
        coords.append(xyz)
        values.append(value)
    return labels, np.asarray(coords, dtype=float).reshape(-1, 3), np.asarray(values), skipped


def match_warnings(points, rows):
    point_counts = Counter(str(p[0]).strip() for p in points)
    row_counts = Counter(str(r[0]).strip() for r in rows)
    duplicates = sorted({key for key, count in point_counts.items() if key and count > 1} |
                        {key for key, count in row_counts.items() if key and count > 1})
    missing = sorted(key for key in row_counts if key and key not in point_counts)
    notes = []
    for label, ids in (("Duplicate IDs", duplicates), ("IDs missing from CSV", missing)):
        if ids:
            notes.append(f"{label}: {', '.join(ids[:5])}" + ("…" if len(ids) > 5 else "") + ".")
    return notes


def fit_plane(points):
    p = np.asarray(points, dtype=float)
    if len(p) < 3 or not np.all(np.isfinite(p)):
        raise ValueError("At least three finite points are needed.")
    origin = p.mean(axis=0)
    _, s, vh = np.linalg.svd(p - origin, full_matrices=False)
    if s.size < 2 or s[1] <= max(1e-10, s[0] * 1e-8):
        raise ValueError("Points are collinear or coincident.")
    normal = vh[-1]
    if normal[np.argmax(np.abs(normal))] < 0:
        normal = -normal
    distances = (p - origin) @ normal
    return origin, normal, float(np.max(np.abs(distances))), float(np.sqrt(np.mean(distances**2)))


def plane_basis(normal):
    n = np.asarray(normal, dtype=float)
    if not np.all(np.isfinite(n)) or np.linalg.norm(n) < 1e-12:
        raise ValueError("Plane normal must be finite and nonzero.")
    n = n / np.linalg.norm(n)
    axis = np.eye(3)[np.argmin(np.abs(n))]
    u = np.cross(n, axis)
    u /= np.linalg.norm(u)
    return u, np.cross(n, u)


def _parallel_groups(points, normal, tolerance):
    heights = points @ normal
    order = np.argsort(heights)
    groups = []
    start = 0
    for end in range(1, len(order) + 1):
        if end < len(order) and heights[order[end]] - heights[order[start]] <= 2 * tolerance:
            continue
        ids = order[start:end]
        start = end
        if len(ids) < 3:
            continue
        h = heights[ids]
        if np.max(np.abs(h - h.mean())) > tolerance:
            continue
        try:
            fit_plane(points[ids])
        except ValueError:
            continue
        groups.append(ids)
    return groups


def detect_planes(points, tolerance=0.1, normal=None):
    """Return (index groups, common normal, ambiguous). Ambiguity requires a user normal."""
    p = np.asarray(points, dtype=float)
    if tolerance <= 0 or not np.isfinite(tolerance):
        raise ValueError("Plane tolerance must be positive.")
    if len(p) < 3:
        return [], None, False
    if normal is not None:
        n = np.asarray(normal, dtype=float)
        plane_basis(n)
        n /= np.linalg.norm(n)
        return _parallel_groups(p, n, tolerance), n, False
    try:
        _, n, maximum, _ = fit_plane(p)
        if maximum <= tolerance:
            return [np.arange(len(p))], n, False
    except ValueError:
        return [], None, False
    candidates = list(np.eye(3))
    rng = np.random.default_rng(7)
    triples = list(combinations(range(len(p)), 3)) if len(p) <= 15 else [
        rng.choice(len(p), 3, replace=False) for _ in range(400)
    ]
    for a, b, c in triples:
        n = np.cross(p[b] - p[a], p[c] - p[a])
        length = np.linalg.norm(n)
        if length > 1e-10:
            candidates.append(n / length)
    best, best_score, ties = [], (-1, -1), []
    for n in candidates:
        groups = _parallel_groups(p, n, tolerance)
        score = (sum(map(len, groups)), -len(groups))
        if score > best_score:
            best, best_score, ties = groups, score, [n]
        elif score == best_score:
            ties.append(n)
    if not best:
        return [], None, False
    n = ties[0]
    ambiguous = any(abs(float(n @ other)) < np.cos(np.deg2rad(5)) for other in ties[1:])
    return best, n, ambiguous


def _signed_area(poly):
    return 0.5 * float(np.sum(poly[:, 0] * np.roll(poly[:, 1], -1)
                              - poly[:, 1] * np.roll(poly[:, 0], -1)))


def _inside(point, polygon):
    x, y = point
    a, b = polygon, np.roll(polygon, -1, axis=0)
    crossing = (a[:, 1] > y) != (b[:, 1] > y)
    idx = np.flatnonzero(crossing)
    return bool(np.count_nonzero(x < a[idx, 0] + (y-a[idx, 1]) *
                                (b[idx, 0]-a[idx, 0]) / (b[idx, 1]-a[idx, 1])) % 2)


def section_triangles(mesh, origin, normal, u, v):
    """Slice a closed mesh, triangulating nested contours with VTK. Return 2D triangles."""
    import pyvista as pv
    from vtkmodules.vtkFiltersGeneral import vtkContourTriangulator

    edges = mesh.extract_feature_edges(boundary_edges=True, non_manifold_edges=True,
                                       feature_edges=False, manifold_edges=False)
    if edges.n_cells:
        raise ValueError("Model is not closed and manifold; section fill is unavailable.")
    cut = mesh.slice(normal=normal, origin=origin).clean()
    if not cut.n_points or not cut.n_lines:
        raise ValueError("The plane does not intersect the model.")
    lines = np.asarray(cut.lines)
    adjacency = {}
    i = 0
    while i < len(lines):
        count = int(lines[i])
        ids = lines[i+1:i+1+count]
        for a, b in zip(ids[:-1], ids[1:]):
            if a != b:
                adjacency.setdefault(int(a), set()).add(int(b))
                adjacency.setdefault(int(b), set()).add(int(a))
        i += count + 1
    if not adjacency or any(len(neighbours) != 2 for neighbours in adjacency.values()):
        raise ValueError("Section contours are open or intersecting.")
    xy = np.column_stack(((cut.points - origin) @ u, (cut.points - origin) @ v))
    loops, remaining = [], set(adjacency)
    while remaining:
        start = min(remaining)
        loop, previous, current = [], None, start
        while True:
            if current in loop:
                raise ValueError("Invalid section contour.")
            loop.append(current)
            remaining.discard(current)
            following = sorted(adjacency[current] - ({previous} if previous is not None else set()))[0]
            previous, current = current, following
            if current == start:
                break
        if len(loop) < 3 or abs(_signed_area(xy[loop])) < 1e-12:
            raise ValueError("Degenerate section contour.")
        loops.append(loop)
    expected_area = 0.0
    oriented = []
    for loop in loops:
        poly = xy[loop]
        depth = sum(_inside(poly[0], xy[other]) for other in loops if other is not loop)
        area = abs(_signed_area(poly))
        expected_area += (-1 if depth % 2 else 1) * area
        if (_signed_area(poly) > 0) != (depth % 2 == 0):
            loop = list(reversed(loop))
        oriented.append(loop)
    planar = pv.PolyData(np.column_stack((xy, np.zeros(len(xy)))))
    planar.lines = np.concatenate([np.asarray([len(loop)+1, *loop, loop[0]], dtype=np.int64)
                                   for loop in oriented])
    triangulator = vtkContourTriangulator()
    triangulator.SetInputData(planar)
    triangulator.Update()
    result = pv.wrap(triangulator.GetOutput()).triangulate()
    if not len(result.faces):
        raise ValueError("Section contours could not be triangulated.")
    faces = result.faces.reshape(-1, 4)[:, 1:]
    triangles = np.asarray(result.points)[faces, :2]
    area = sum(abs(_signed_area(t)) for t in triangles)
    if expected_area <= 0 or not np.isclose(area, expected_area, rtol=1e-4, atol=1e-8):
        raise ValueError("Section contours could not be filled reliably.")
    return triangles


def _clip_triangle(subject, clip):
    """Convex polygon intersection in 2D, using oriented half planes."""
    clip = np.asarray(clip)
    if _signed_area(clip) < 0:
        clip = clip[::-1]
    out = list(subject)
    for a, b in zip(clip, np.roll(clip, -1, axis=0)):
        old, out = out, []
        if not old:
            break
        def side(p):
            edge, delta = b-a, p-a
            return float(edge[0]*delta[1] - edge[1]*delta[0])
        previous = old[-1]
        sp = side(previous)
        for current in old:
            sc = side(current)
            if (sc >= -1e-10) != (sp >= -1e-10):
                out.append(previous + (current-previous) * (sp / (sp-sc)))
            if sc >= -1e-10:
                out.append(current)
            previous, sp = current, sc
    return np.asarray(out)


def clipped_map(xy, values, section):
    """Return vertices, triangle indices and values within material and the data hull."""
    xy, values = np.asarray(xy), np.asarray(values)
    if len(xy) < 3:
        raise ValueError("At least three noncollinear points are required.")
    # Qhull may silently omit coincident vertices, assigning an arbitrary value
    # when distinct measurement IDs project to the same location.
    scale = max(1.0, float(np.linalg.norm(np.ptp(xy, axis=0))))
    if cKDTree(xy).query_pairs(r=max(1e-9, scale * 1e-10)):
        raise ValueError("Measurement points overlap in the section plane. "
                         "Resolve duplicate positions before interpolating; showing points only.")
    try:
        delaunay = Delaunay(xy)
    except QhullError as exc:
        raise ValueError("Measurement points are collinear or coincident.") from exc
    vertices, triangles, scalars = [], [], []
    section = np.asarray(section)
    lo, hi = section.min(axis=1), section.max(axis=1)
    for ids in delaunay.simplices:
        tri = xy[ids]
        # Discard triangles spanning voids, so values never interpolate across holes.
        possible = np.flatnonzero(np.all(hi >= tri.min(axis=0), axis=1) &
                                  np.all(lo <= tri.max(axis=0), axis=1))
        pieces = []
        for j in possible:
            poly = _clip_triangle(tri, section[j])
            if len(poly) >= 3 and abs(_signed_area(poly)) > 1e-12:
                pieces.append(poly)
        covered = sum(abs(_signed_area(poly)) for poly in pieces)
        area = abs(_signed_area(tri))
        if not np.isclose(covered, area, rtol=1e-5, atol=1e-9):
            continue
        matrix = np.column_stack((tri, np.ones(3)))
        coefficients = np.linalg.solve(matrix, values[ids])
        for poly in pieces:
            offset = len(vertices)
            vertices.extend(poly)
            scalars.extend(np.column_stack((poly, np.ones(len(poly)))) @ coefficients)
            triangles.extend((offset, offset+k, offset+k+1) for k in range(1, len(poly)-1))
    if not triangles:
        raise ValueError("No measurement triangles lie entirely within the material section.")
    return np.asarray(vertices), np.asarray(triangles, dtype=np.int64), np.asarray(scalars)


def _clip_halfplane(poly, anchor, normal):
    """Keep points on the nonpositive side of the oriented line."""
    if not len(poly):
        return poly
    out = []
    previous = poly[-1]
    previous_side = float((previous - anchor) @ normal)
    for current in poly:
        side = float((current - anchor) @ normal)
        if (side <= 0) != (previous_side <= 0):
            out.append(previous + (current - previous) * previous_side / (previous_side - side))
        if side <= 0:
            out.append(current)
        previous, previous_side = current, side
    return np.asarray(out)


def _clip_bisector(poly, point, other):
    """Keep the half-plane closer to point than to other."""
    normal = other - point
    return _clip_halfplane(poly, point + normal / 2, normal)


def _directional_spacing(xy):
    """Estimate local 2-D spacing from short, nonparallel Delaunay edges.

    The nearest neighbour alone underestimates pixel extent for elongated grids.
    Use the shortest edge making a meaningful angle with the nearest edge.
    """
    try:
        triangulation = Delaunay(xy)
    except QhullError as exc:
        raise ValueError("Measurement points are collinear or coincident.") from exc
    offsets, neighbours = triangulation.vertex_neighbor_vertices
    spacing = []
    for i, point in enumerate(xy):
        vectors = xy[neighbours[offsets[i]:offsets[i+1]]] - point
        lengths = np.linalg.norm(vectors, axis=1)
        order = np.argsort(lengths)
        if not len(order) or lengths[order[0]] <= 0:
            raise ValueError("Measurement points overlap in the section plane.")
        first = order[0]
        direction = vectors[first] / lengths[first]
        cross = np.abs(direction[0]*vectors[:, 1] - direction[1]*vectors[:, 0])
        transverse = [j for j in order if cross[j] >= 0.25 * lengths[j]]
        spacing.append(float(lengths[transverse[0]] if transverse else lengths[first]))
    return np.asarray(spacing)


def pixel_map(xy, values, section, spacing_factor=2.0, *, return_owners=False):
    """Clip flat nearest-point cells to the supported hull and material triangles.

    Cell radii are capped using local directional spacing and its median.
    This accommodates elongated grids while limiting isolated points.
    """
    xy, values, section = (np.asarray(x, dtype=float) for x in (xy, values, section))
    if len(xy) < 3 or xy.shape != (len(values), 2) or not np.all(np.isfinite(xy)) or not np.all(np.isfinite(values)):
        raise ValueError("At least three finite, noncollinear measurement points are required.")
    if not np.isfinite(spacing_factor) or spacing_factor <= 0:
        raise ValueError("Pixel spacing limit must be positive.")
    scale = max(1.0, float(np.linalg.norm(np.ptp(xy, axis=0))))
    tree = cKDTree(xy)
    if tree.query_pairs(r=max(1e-9, scale * 1e-10)):
        raise ValueError("Measurement points overlap in the section plane. Resolve duplicate positions before mapping.")
    try:
        hull = xy[ConvexHull(xy).vertices]
    except QhullError as exc:
        raise ValueError("Measurement points are collinear or coincident.") from exc
    distances = tree.query(xy, k=2)[0][:, 1]
    directional = _directional_spacing(xy)
    typical = float(np.median(directional))
    typical_nearest = float(np.median(distances))
    # Estimate half-pixel support normal to each hull edge. In a rectangular
    # grid this gives different margins along the long and short grid axes.
    margins = []
    for a, b in zip(hull, np.roll(hull, -1, axis=0)):
        edge = b - a
        outward = np.array([edge[1], -edge[0]]) / np.linalg.norm(edge)
        depths = (a - xy) @ outward
        positive = depths[depths > max(scale * 1e-9, typical_nearest * 1e-6)]
        depth = float(positive.min()) if positive.size else typical_nearest
        margins.append(0.5 * min(max(depth, typical_nearest), typical))
    margin = max(margins)
    low, high = xy.min(axis=0) - 2*margin, xy.max(axis=0) + 2*margin
    support = np.array([[low[0], low[1]], [high[0], low[1]],
                        [high[0], high[1]], [low[0], high[1]]])
    for (a, b), edge_margin in zip(zip(hull, np.roll(hull, -1, axis=0)), margins):
        edge = b - a
        outward = np.array([edge[1], -edge[0]]) / np.linalg.norm(edge)
        support = _clip_halfplane(support, a + edge_margin*outward, outward)
    section_low, section_high = section.min(axis=1), section.max(axis=1)
    vertices, triangles, scalars, owners = [], [], [], []
    angles = np.arange(32) * (2 * np.pi / 32)
    circle = np.column_stack((np.cos(angles), np.sin(angles)))
    for i, point in enumerate(xy):
        radius = spacing_factor * min(float(directional[i]), typical)
        cell = _clip_triangle(support, point + radius * circle)
        if len(cell) < 3:
            continue
        # Beyond twice the radius a neighbour cannot cut this cell.
        for j in tree.query_ball_point(point, 2 * radius):
            if i != j:
                cell = _clip_bisector(cell, point, xy[j])
                if len(cell) < 3:
                    break
        if len(cell) < 3:
            continue
        candidates = np.flatnonzero(np.all(section_high >= cell.min(axis=0), axis=1) &
                                    np.all(section_low <= cell.max(axis=0), axis=1))
        for j in candidates:
            piece = _clip_triangle(cell, section[j])
            if len(piece) < 3 or abs(_signed_area(piece)) <= 1e-12:
                continue
            offset = len(vertices)
            vertices.extend(piece)
            scalars.extend([values[i]] * len(piece))
            for k in range(1, len(piece)-1):
                if abs(_signed_area(piece[[0, k, k+1]])) > 1e-12:
                    triangles.append((offset, offset+k, offset+k+1))
                    owners.append(i)
    if not triangles:
        raise ValueError("No pixel cells overlap the material section.")
    result = (np.asarray(vertices), np.asarray(triangles, dtype=np.int64), np.asarray(scalars))
    return (*result, np.asarray(owners, dtype=np.int64)) if return_owners else result

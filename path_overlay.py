"""World-anchored beam route overlays drawn above the model surface."""
import numpy as np
import pyvista as pv
from vtkmodules.vtkRenderingCore import vtkActor2D, vtkCoordinate, vtkPolyDataMapper2D


def trace_material_route(mesh, origin, end, *, signed_distance_evaluator=None):
    """Find material intervals, including centre rays lying on mesh faces.

    Pair crossings along a complete line from outside both sides, then clip
    to the requested route. Coplanar triangle edges are not surface crossings.
    Tiny parallel probes handle float rounding at a face; only intervals whose
    original ray is inside/on the surface within mesh precision are accepted.
    """
    if mesh is None or not mesh.n_points:
        return []
    origin, end = np.asarray(origin, float), np.asarray(end, float)
    distance = float(np.linalg.norm(end - origin))
    if distance < 1e-12:
        return []
    direction = (end - origin) / distance
    bounds = np.asarray(mesh.bounds).reshape(3, 2)
    low = np.where(direction >= 0, bounds[:, 0], bounds[:, 1])
    high = np.where(direction >= 0, bounds[:, 1], bounds[:, 0])
    scale = float(mesh.length)
    tolerance = max(scale * 1e-6, 1e-6,
                    float(np.max(np.abs(bounds))) * np.finfo(mesh.points.dtype).eps * 4)
    merge_tolerance = max(scale * 1e-8, 1e-7)
    margin = max(scale * 0.01, tolerance * 10)
    start = float((low - origin) @ direction) - margin
    stop = float((high - origin) @ direction) + margin

    def intervals(offset):
        anchor = origin + offset
        points, cells = mesh.ray_trace(anchor + direction * start,
                                       anchor + direction * stop, first_point=False)
        raw = []
        for point, cell_id in zip(points, cells):
            vertices = np.asarray(mesh.get_cell(int(cell_id)).points, float)
            normal = np.sum(np.cross(vertices - vertices[0],
                                     np.roll(vertices, -1, axis=0) - vertices[0]), axis=0)
            if abs(float(normal @ direction)) > np.linalg.norm(normal) * 1e-9:
                raw.append(float((point - anchor) @ direction))
        crossings = []
        for t in sorted(raw):
            if not crossings or t - crossings[-1] > merge_tolerance:
                crossings.append(t)
        result = []
        for entry, exit in zip(crossings[::2], crossings[1::2]):
            a, b = max(0., entry), min(distance, exit)
            if b > a + merge_tolerance:
                result.append((a,b))
        return result

    found = intervals(np.zeros(3))
    if signed_distance_evaluator is None:
        from vtkmodules.vtkFiltersCore import vtkImplicitPolyDataDistance
        evaluator = vtkImplicitPolyDataDistance()
        evaluator.SetInput(mesh)
        signed_distance_evaluator = evaluator.EvaluateFunction
    # Ordinary interior rays need no boundary probes.
    boundary = (abs(float(signed_distance_evaluator(origin))) <= tolerance
                or abs(float(signed_distance_evaluator(end))) <= tolerance)
    if not found or boundary:
        axis = np.eye(3)[int(np.argmin(np.abs(direction)))]
        u = np.cross(direction, axis);u /= np.linalg.norm(u)
        v = np.cross(direction, u)
        for offset in (u,-u,v,-v):
            for a,b in intervals(offset * tolerance):
                midpoint = origin + direction * ((a+b)*0.5)
                if float(signed_distance_evaluator(midpoint)) <= tolerance:
                    found.append((a,b))
    merged = []
    for a,b in sorted(found):
        if merged and a <= merged[-1][1] + merge_tolerance:
            merged[-1] = (merged[-1][0],max(b,merged[-1][1]))
        else:
            merged.append((a,b))
    return [(origin + direction*a, origin + direction*b) for a,b in merged]


def set_world_path_lines(plotter, name, segments, colour, width=4):
    """Use the VTK overlay pass, with world coordinates following the camera.

    This is a true foreground overlay; ordinary 3D lines can be obscured by
    opaque or translucent sample faces. Actors and input datasets are reused.
    """
    if not segments:
        plotter.remove_actor(name,render=False)
        return None
    points=np.asarray(segments,float).reshape(-1,3)
    cells=np.column_stack((np.full(len(segments),2),np.arange(0,len(points),2),np.arange(1,len(points),2)))
    mesh=pv.PolyData(points,lines=cells.ravel())
    actor=plotter.renderer.actors.get(name)
    if actor is None:
        coordinate=vtkCoordinate();coordinate.SetCoordinateSystemToWorld()
        mapper=vtkPolyDataMapper2D();mapper.SetTransformCoordinate(coordinate)
        mapper.SetInputData(mesh)
        actor=vtkActor2D();actor.SetMapper(mapper)
        plotter.add_actor(actor,name=name,reset_camera=False,render=False,pickable=False)
    else:
        existing=actor.GetMapper().GetInput()
        existing.DeepCopy(mesh);existing.Modified()
        mesh=pv.wrap(existing)
    actor.GetProperty().SetColor(pv.Color(colour).float_rgb)
    actor.GetProperty().SetOpacity(1.)
    actor.GetProperty().SetLineWidth(width)
    actor.GetProperty().SetDisplayLocationToForeground()
    return mesh

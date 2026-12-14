import unittest
import numpy as np
import pyvista as pv
from path_overlay import trace_material_route

class MaterialRouteTests(unittest.TestCase):
    def test_flat_face_has_incoming_and_both_outgoing_material_routes(self):
        mesh=pv.Cube(x_length=20,y_length=14,z_length=8).triangulate()
        pivot=np.array([0.,0,4])
        for a,b,expected in [([-50,0,4],pivot,10),(pivot,[0,50,4],7),(pivot,[0,-50,4],7)]:
            segments=trace_material_route(mesh,a,b)
            self.assertAlmostEqual(sum(np.linalg.norm(y-x) for x,y in segments),expected,places=4)
            self.assertTrue(all(np.allclose([x[2],y[2]],4) for x,y in segments))
    def test_rotated_translated_surface_route_handles_float_rounding(self):
        mesh=pv.Cube(x_length=20,y_length=14,z_length=8).triangulate()
        points=pv.PolyData(np.array([[-50,0,4],[0,0,4],[0,50,4],[0,-50,4]],float))
        for obj in (mesh,points):
            obj.rotate_x(19,inplace=True);obj.rotate_y(33,inplace=True);obj.rotate_z(45,inplace=True)
            obj.translate([105,-20,50],inplace=True)
        for a,b,expected in [(points.points[0],points.points[1],10),(points.points[1],points.points[2],7),(points.points[1],points.points[3],7)]:
            segments=trace_material_route(mesh,a,b)
            self.assertAlmostEqual(sum(np.linalg.norm(y-x) for x,y in segments),expected,places=3)
    def test_surface_routes_do_not_bridge_holes_or_show_air(self):
        a=pv.Box(bounds=(-4,-2,-1,1,-1,1)).triangulate()
        b=pv.Box(bounds=(2,4,-1,1,-1,1)).triangulate()
        mesh=a.merge(b)
        segments=trace_material_route(mesh,[-10,0,1],[10,0,1])
        self.assertEqual(len(segments),2)
        np.testing.assert_allclose(segments,[[[-4,0,1],[-2,0,1]],[[2,0,1],[4,0,1]]],atol=1e-4)
        self.assertEqual(trace_material_route(mesh,[-10,0,1.01],[10,0,1.01]),[])
    def test_material_inside_endpoints_and_reversed_normals(self):
        mesh=pv.Cube().triangulate()
        mesh.faces=np.asarray(mesh.faces).reshape(-1,4)[:,[0,3,2,1]].ravel()
        for a,b in [([-2,0,0],[0,0,0]),([0,0,0],[2,0,0])]:
            segments=trace_material_route(mesh,a,b)
            self.assertAlmostEqual(sum(np.linalg.norm(y-x) for x,y in segments),.5)
if __name__=='__main__':unittest.main()

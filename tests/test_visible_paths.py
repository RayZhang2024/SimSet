import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import unittest
import numpy as np
import pyvista as pv
from vtkmodules.vtkRenderingCore import vtkActor2D
from path_overlay import set_world_path_lines

class VisiblePathTests(unittest.TestCase):
    def test_overlay_actor_and_dataset_reused_and_removed(self):
        p=pv.Plotter(off_screen=True)
        try:
            set_world_path_lines(p,'path',[((0,0,0),(1,0,0))],'red')
            actor=p.renderer.actors['path'];self.assertIsInstance(actor,vtkActor2D)
            dataset=actor.GetMapper().GetInput()
            set_world_path_lines(p,'path',[((0,0,0),(0,2,0))],'purple')
            self.assertIs(p.renderer.actors['path'],actor)
            self.assertIs(actor.GetMapper().GetInput(),dataset)
            self.assertEqual(actor.GetMapper().GetTransformCoordinate().GetCoordinateSystemAsString(),'World')
            self.assertFalse(actor.GetPickable())
            np.testing.assert_allclose(pv.wrap(dataset).points,[[0,0,0],[0,2,0]])
            set_world_path_lines(p,'path',[],'red');self.assertNotIn('path',p.renderer.actors)
        finally:p.close()
    def test_rendered_lines_remain_visible_inside_opaque_sample_after_camera_rotation(self):
        p=pv.Plotter(off_screen=True,window_size=(500,400));p.set_background('white')
        try:
            p.add_mesh(pv.Cube(x_length=20,y_length=14,z_length=8),color='#89b4fa',opacity=1.)
            routes=[('incoming',[((-10,0,0),(0,0,0))],'#e67700'),('bank1',[((0,0,0),(0,7,0))],'#d62728'),('bank2',[((0,0,0),(0,-7,0))],'#8b1fa9')]
            for name,segments,colour in routes:set_world_path_lines(p,name,segments,colour,5)
            for parallel in (True,False):
                for position in ((26,-34,35),(-24,-28,30)):
                    with self.subTest(parallel=parallel,position=position):
                        p.camera_position=[position,(0,0,0),(0,0,1)]
                        p.camera.parallel_projection=parallel;p.camera.parallel_scale=14
                        pixels=p.screenshot(return_img=True).astype(float)
                        for name,_,colour in routes:
                            rgb=np.array(pv.Color(colour).int_rgb)
                            self.assertGreater(np.count_nonzero(np.max(np.abs(pixels[:,:,:3]-rgb),axis=2)<4),60,name)
        finally:p.close()
if __name__=='__main__':unittest.main()

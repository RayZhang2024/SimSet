import math, tempfile, unittest
from pathlib import Path
from path_optimisation import PredictionPose, normalise_omega, omega_pair, choose_prediction_pose
from prediction_io import load_prediction_csv_rows, migrate_project_prediction_rows


def pose(omega, exposure1, exposure2, paths=(10.,20.)):
    return PredictionPose(omega, paths, (exposure1,exposure2))

class PathOptimisationTests(unittest.TestCase):
    def test_angle_pairs_and_range(self):
        for angle, expected in [(-45,(-45,135)),(45,(45,-135)),(0,(0,180)),(180,(180,0)),(-180,(-180,0)),(405,(45,-135))]:
            self.assertEqual(omega_pair(angle),expected)
        with self.assertRaisesRegex(ValueError,'finite'):normalise_omega(float('nan'))

    def test_one_uamp_boundary_keeps_previous_angle(self):
        first=pose(-45,20,20)
        second=pose(135,20,21)
        self.assertIs(choose_prediction_pose(first,second,135),second)
        self.assertIs(choose_prediction_pose(first,second,-45),first)
        self.assertIs(choose_prediction_pose(first,pose(135,20,21.00001),135),first)

    def test_raw_values_not_rounded_before_deciding(self):
        first=pose(-45,10,20.01)
        second=pose(135,10,21.02)
        self.assertIs(choose_prediction_pose(first,second,135),first)

    def test_sequence_uses_shared_exposure_and_preserves_whole_pose(self):
        previous=-45;chosen=[]
        for e1,e2 in [(20,20.8),(22,21.4),(25,22),(23,23.7)]:
            a=pose(-45,e1/2,e1,(1,2));b=pose(135,e2/2,e2,(3,4))
            selected=choose_prediction_pose(a,b,previous)
            chosen.append(selected);previous=selected.omega
        self.assertEqual([p.omega for p in chosen],[-45,-45,135,135])
        self.assertEqual(chosen[-1].paths,(3,4))
        self.assertEqual(chosen[-1].exposures,(23.7/2,23.7))
        # A small Bank 1 value cannot conceal the other bank's larger requirement.
        self.assertEqual(choose_prediction_pose(pose(-45,12,30),pose(135,20,22),-45).omega,135)

    def test_only_calibrated_bank_controls_single_bank_material(self):
        a=pose(-45,50,10);b=pose(135,2,14)
        self.assertIs(choose_prediction_pose(a,b,135,banks=(2,)),a)
        self.assertIs(choose_prediction_pose(a,b,-45,banks=(1,)),b)

    def test_missing_calibration_never_wins_as_zero(self):
        a=pose(-45,10,None);b=pose(135,15,20)
        self.assertIs(choose_prediction_pose(a,b,-45),b)
        with self.assertRaisesRegex(ValueError,'no valid exposure'):
            choose_prediction_pose(a,pose(135,None,2),-45)
        with self.assertRaisesRegex(ValueError,'calibrated banks'):
            choose_prediction_pose(a,b,-45,banks=())

    def test_csv_preserves_omega_and_generated_columns_without_shifting(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'points.csv'
            path.write_text('label,model_x,model_y,model_z,stage_x,stage_y,stage_z,omega,path_1,path_2,uamp1,uamp2\nG1,1,2,3,-1,-2,-3,225,14,15,10,N/A\n',encoding='utf-8')
            row=load_prediction_csv_rows(path)[0]
            self.assertEqual(float(row[7]),-135)
            self.assertEqual([float(v) for v in row[8:11]],[14,15,10])
            self.assertEqual(row[11],'N/A')
            path.write_text('model_x,model_y,model_z,path_1,uamp1\n1,2,3,14,10\n',encoding='utf-8')
            row=load_prediction_csv_rows(path)[0]
            self.assertEqual(row[4:],('',)*8)
            path.write_text('model_x,model_y,model_z,omega\n1,2,3,nan\n',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'finite'):load_prediction_csv_rows(path)

    def test_legacy_project_uses_its_saved_omega(self):
        source=[{'Model X':'1','Stage X':'0','Path 1':'14','UAmp1':'5'}]
        result=migrate_project_prediction_rows(source,225)
        self.assertEqual(result[0]['Omega'],-135)
        self.assertEqual(result[0]['Path 1'],'14')
        self.assertNotIn('Omega',source[0])
        self.assertEqual(migrate_project_prediction_rows([{'Omega':0,'Stage X':0}],135)[0]['Omega'],0)
        self.assertEqual(migrate_project_prediction_rows([{'Omega':135,'Stage X':0}],-45)[0]['Omega'],135)

if __name__=='__main__':unittest.main()

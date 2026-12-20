import math, tempfile, unittest
from pathlib import Path
from diffraction.acquisition import (
    AcquisitionObservation, MaterialAcquisitionProfile, fit_material_acquisition_profile,
    estimate_missing_acquisition_value, required_exposure_both_banks,
    predict_bank_exposures, save_material_acquisition_profiles, load_material_acquisition_profiles,
)

def bank_observations():
    # Bank 2 has a different scale AND attenuation slope to catch cross-routing.
    return [AcquisitionObservation(f'b{bank}-{path}',path,8.,scale*math.exp(mu*path),10.,bank)
            for bank,scale,mu in [(1,1.,.02),(2,3.,.08)] for path in (10.,20.)]

def both_profile():
    return fit_material_acquisition_profile('Two banks', bank_observations(), bank_scope='Both banks independently')

class BankAcquisitionTests(unittest.TestCase):
    def test_independent_fits_and_prediction_routing(self):
        p=both_profile()
        self.assertEqual(p.available_banks,(1,2))
        self.assertAlmostEqual(p.for_bank(1).mu_per_mm,.02)
        self.assertAlmostEqual(p.for_bank(2).mu_per_mm,.08)
        values,errors=predict_bank_exposures(p,(15.,25.),8.,10.)
        self.assertEqual(errors,('',''))
        self.assertAlmostEqual(values[0],math.exp(.02*15))
        self.assertAlmostEqual(values[1],3*math.exp(.08*25))
        with self.assertRaisesRegex(ValueError,'Select Bank'):
            p.required_uamp(15,8,10)

    def test_missing_bank_is_not_substituted(self):
        p=fit_material_acquisition_profile('Only 2',[o for o in bank_observations() if o.bank==2],bank_scope='Bank 2')
        values,errors=predict_bank_exposures(p,(15,25),8,10)
        self.assertIsNone(values[0]);self.assertIn('no Bank 1',errors[0])
        self.assertAlmostEqual(values[1],3*math.exp(.08*25))
        with self.assertRaisesRegex(ValueError,'no Bank 1'):
            required_exposure_both_banks(p,15,25,8,10)

    def test_both_requires_assigned_measurements_from_each_bank(self):
        with self.assertRaisesRegex(ValueError,'Assign a Bank'):
            fit_material_acquisition_profile('New',[AcquisitionObservation('a',10,8,10,10)],bank_scope='Both banks independently')
        with self.assertRaisesRegex(ValueError,'Bank 2 calibration'):
            fit_material_acquisition_profile('New',[o for o in bank_observations() if o.bank==1],bank_scope='Both banks independently')
        with self.assertRaisesRegex(ValueError,'Combined fit'):
            fit_material_acquisition_profile('New',bank_observations(),bank_scope='Combined fit')

    def test_estimation_routes_all_four_missing_fields(self):
        p=both_profile()
        for bank,exposure in [(1,math.exp(.02*15)),(2,3*math.exp(.08*15))]:
            values=dict(path_length_mm=15.,gauge_volume_mm3=8.,exposure_uamp=exposure,uncertainty=10.)
            for field,expected in values.items():
                inputs=dict(values);inputs[field]=None
                name,result=estimate_missing_acquisition_value(p,bank=bank,**inputs)
                self.assertEqual(name,field);self.assertAlmostEqual(result,expected)

    def test_shared_exposure_meets_independent_targets(self):
        exposures,shared=required_exposure_both_banks(both_profile(),15,25,8,10)
        self.assertEqual(shared,max(exposures))
        self.assertGreater(shared,exposures[0])

    def test_mu_is_per_bank_and_single_path_limit_is_per_bank(self):
        obs=[AcquisitionObservation('1',10,8,1,10,1),AcquisitionObservation('2',20,8,2,10,2)]
        p=fit_material_acquisition_profile('Single paths',obs,bank_scope='Both banks independently',supplied_mu_by_bank={1:.1,2:None})
        self.assertAlmostEqual(p.required_uamp(20,8,10,bank=1),math.e)
        self.assertAlmostEqual(p.required_uamp(20,8,10,bank=2),2)
        with self.assertRaisesRegex(ValueError,'single-path'):
            p.required_uamp(10,8,10,bank=2)

    def test_bank_library_round_trip_and_legacy_migration(self):
        p=both_profile()
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'materials.json';save_material_acquisition_profiles(path,[p]);r=load_material_acquisition_profiles(path)[p.name]
        self.assertEqual(r.available_banks,(1,2))
        self.assertEqual([o.bank for o in r.observations],[o.bank for o in p.observations])
        self.assertAlmostEqual(r.required_uamp(15,8,10,bank=2),p.required_uamp(15,8,10,bank=2))
        one=p.for_bank(1).to_dict()
        for key in ('schema_version','bank_profiles','requires_bank_assignment'):one.pop(key,None)
        for o in one['observations']:o.pop('bank',None)
        migrated=MaterialAcquisitionProfile.from_dict(one)
        self.assertEqual(migrated.available_banks,(1,));self.assertTrue(all(o.bank==1 for o in migrated.observations))
        for scope in ('Both banks independently','Combined fit'):
            old=dict(one,bank_scope=scope)
            legacy=MaterialAcquisitionProfile.from_dict(old)
            self.assertTrue(legacy.requires_bank_assignment)
            self.assertEqual(len(legacy.observations),len(one['observations']))
            again=MaterialAcquisitionProfile.from_dict(legacy.to_dict())
            self.assertTrue(again.requires_bank_assignment)
            with self.assertRaisesRegex(ValueError,'assign legacy'):
                legacy.required_uamp(15,8,10,bank=1)

if __name__=='__main__':unittest.main()

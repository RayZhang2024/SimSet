import unittest,math
from diffraction.acquisition import ceil_exposure_uamp,planned_exposure_uamp,exposure_with_margin,format_exposure_uamp

class UampPrecisionTests(unittest.TestCase):
    def test_margin_then_round_up_to_one_decimal(self):
        for raw,expected in [(10,10.5),(22.17,23.3),(1,1.1),(23.7,24.9)]:
            self.assertAlmostEqual(exposure_with_margin(raw),raw*1.05)
            self.assertEqual(planned_exposure_uamp(raw),expected)
    def test_floating_noise_does_not_add_another_tenth(self):
        for value in (0.3,0.1+0.2,23.7,10.5):
            self.assertEqual(ceil_exposure_uamp(value),round(value,1))
        self.assertEqual(ceil_exposure_uamp(23.700001),23.8)
    def test_formatting_never_reapplies_margin(self):
        planned=planned_exposure_uamp(22.17)
        for _ in range(5):
            planned=format_exposure_uamp(planned)
            self.assertEqual(planned,'23.3')
        self.assertEqual(format_exposure_uamp(10),'10.0')
        self.assertEqual(format_exposure_uamp(''),'')
        self.assertEqual(format_exposure_uamp('N/A'),'N/A')
    def test_invalid_values_rejected(self):
        for value in (-1,math.nan,math.inf):
            with self.assertRaises(ValueError):planned_exposure_uamp(value)

if __name__=='__main__':unittest.main()

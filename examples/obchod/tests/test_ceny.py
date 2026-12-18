"""Testy výpočtů cen. Spuštění: python -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from obchod import ceny                      # noqa: E402
from obchod.aplikace import UKAZKOVY_NAKUP, nakup   # noqa: E402


class CenyTest(unittest.TestCase):
    def test_dan(self):
        self.assertEqual(ceny.cena_s_dph(100), 121.0)

    def test_sleva_az_od_hranice(self):
        self.assertEqual(ceny.sleva_pro(999), 0.0)
        self.assertEqual(ceny.sleva_pro(1000), 50.0)

    def test_doprava(self):
        self.assertEqual(ceny.cena_dopravy("osobně"), 0.0)
        self.assertEqual(ceny.cena_dopravy("poštou"), 107.69)

    def test_text_ceny(self):
        self.assertEqual(ceny.text_ceny(42), "42,00 Kč")


class NakupTest(unittest.TestCase):
    def test_ukazkovy_nakup(self):
        kosik = nakup(UKAZKOVY_NAKUP)
        self.assertEqual(kosik.soucet(), 1563.0)
        self.assertEqual(kosik.sleva(), 78.15)


if __name__ == "__main__":
    unittest.main()

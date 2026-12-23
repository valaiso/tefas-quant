"""BES geçmiş testinin sitede gösterilen sayıları: 2 aylık dönemde yıllık oynaklık, günlük düşüş, yıl yıl PPF kıyası."""
import re
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

import tests  # noqa: F401  (yol ayarı)
from quant import bes
from quant.simulation import _stats

ROOT = Path(__file__).resolve().parents[1]


class TwoMonthPeriods(unittest.TestCase):
    def setUp(self):
        self.rets = pd.Series([0.10, -0.02, 0.06, 0.01], index=pd.to_datetime(["2025-03-01", "2025-05-01", "2025-07-01", "2025-09-01"]))
        self.level = pd.concat([pd.Series([100.0], index=[pd.Timestamp("2025-01-01")]), (1 + self.rets).cumprod() * 100])

    def test_volatility_uses_six_periods_a_year(self):
        st = _stats(self.level, self.rets, None, None, 12 / bes.PERIOD_MONTHS)
        self.assertAlmostEqual(st["vol"], float(self.rets.std() * np.sqrt(6) * 100), places=2)

    def test_monthly_series_are_unchanged(self):
        self.assertAlmostEqual(_stats(self.level, self.rets, None)["vol"], float(self.rets.std() * np.sqrt(12) * 100), places=2)

    def test_site_uses_the_same_number_of_periods(self):
        js = (ROOT / "assets/js/views/bes.js").read_text(encoding="utf-8")
        used = re.findall(r"windowStats\(d, windowed\(series\[k\], i0\), null, (\d+)\)", js)
        self.assertEqual(used, [str(12 // bes.PERIOD_MONTHS)])


class YearByYear(unittest.TestCase):
    def test_years_and_rest_after_the_first(self):
        days = pd.to_datetime(["2023-01-02", "2023-12-29", "2024-12-31", "2025-06-30"])
        y = bes._yearly(pd.Series([100, 180, 198, 217.8], index=days), pd.Series([100, 130, 195, 234.0], index=days))
        self.assertEqual(y["years"], [{"y": 2023, "model": 80.0, "ppf": 30.0}, {"y": 2024, "model": 10.0, "ppf": 50.0}, {"y": 2025, "model": 10.0, "ppf": 20.0}])
        self.assertEqual(y["afterFirst"], {"from": 2024, "model": 21.0, "ppf": 80.0})  # toplamda önde, ilk yıl çıkınca geride

    def test_single_year_has_no_rest(self):
        days = pd.to_datetime(["2025-01-02", "2025-06-30"])
        self.assertNotIn("afterFirst", bes._yearly(pd.Series([100, 110.0], index=days), pd.Series([100, 120.0], index=days)))

    def test_without_ppf(self):
        self.assertIsNone(bes._yearly(pd.Series([100, 110.0], index=pd.to_datetime(["2025-01-02", "2025-06-30"])), None))


if __name__ == "__main__":
    unittest.main()

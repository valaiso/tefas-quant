"""BES modeli kuralları: trend kuralı (para piyasasına geçiş), Koruyucu sınırları, 3 yıllık reel getiri, sabit test başlangıcı."""
import sqlite3
import unittest
from unittest import mock

import numpy as np
import pandas as pd

import tests  # noqa: F401  (yol ayarı)
from quant import bes, scoring


def _px(n=300, **growth):
    """Yıllık büyüme oranlarından günlük fiyat tablosu."""
    idx = pd.bdate_range("2024-01-01", periods=n)
    return pd.DataFrame({c: 100 * (1 + g) ** (np.arange(n) / 252) for c, g in growth.items()}, index=idx)


def _universe(rows):
    m = pd.DataFrame(rows).set_index("code")
    for col, val in (("befas_no", None), ("tech", False), ("foreign", False), ("vol", 0.2)):
        if col not in m:
            m[col] = val
    return m


class Trend(unittest.TestCase):
    def setUp(self):
        # Altın fonları yılda %10, hisse fonları %80 büyüyor; para piyasası yılda %45
        self.px = _px(GA1=0.10, GA2=0.10, HS1=0.80, HS2=0.80)
        self.rf = _px(PPF=0.45)["PPF"]
        self.m = _universe([
            {"code": "GA1", "category": "Kıymetli Madenler"}, {"code": "GA2", "category": "Kıymetli Madenler"},
            {"code": "HS1", "category": "Hisse Senedi"}, {"code": "HS2", "category": "Hisse Senedi"},
        ])
        self.prof = {"excluded": set(), "min_vol": 0.0}
        self.picks = [{"code": "GA1", "w": 0.5, "bucket": "Altın / kıymetli maden"},
                      {"code": "HS1", "w": 0.5, "bucket": "Yerli hisse"}]

    def run_trend(self, picks=None, i=None):
        with mock.patch.object(bes.model, "_spike_reason", return_value=None):
            return bes._trend(self.m, picks or self.picks, self.prof, self.px, self.rf, i or len(self.px) - 1)

    def test_lagging_class_moves_to_money_market(self):
        out = self.run_trend()
        codes = {f["code"]: f["w"] for f in out}
        self.assertEqual(set(codes), {"HS1", bes.PPF_CODE})
        self.assertAlmostEqual(codes[bes.PPF_CODE], 0.5)
        self.assertAlmostEqual(sum(codes.values()), 1.0)
        ppf = [f for f in out if f["code"] == bes.PPF_CODE][0]
        self.assertIn("Altın / kıymetli maden", ppf["trend"]["lagging"])
        self.assertAlmostEqual(ppf["trend"]["ppf"], 0.45, places=2)

    def test_leading_classes_stay(self):
        self.rf = _px(PPF=0.05)["PPF"]
        self.assertEqual(self.run_trend(), self.picks)

    def test_not_enough_history_keeps_basket(self):
        self.assertEqual(self.run_trend(i=100), self.picks)

    def test_later_prices_do_not_matter(self):
        i = 270
        before = self.run_trend(i=i)
        self.assertIn(bes.PPF_CODE, {f["code"] for f in before})
        self.px, self.rf = self.px.copy(), self.rf.copy()
        self.px.iloc[i + 1:] *= [9, 9, 0.1, 0.1]
        self.rf.iloc[i + 1:] *= 5
        self.assertEqual(self.run_trend(i=i), before)

    def test_whole_basket_can_move(self):
        self.rf = _px(PPF=0.95)["PPF"]
        out = self.run_trend()
        self.assertEqual([(f["code"], f["w"]) for f in out], [(bes.PPF_CODE, 1.0)])


class Koruyucu(unittest.TestCase):
    def test_profile_limits(self):
        k = bes.BES_PROFILES["koruyucu"]
        self.assertEqual(k["max_funds"], 3)
        self.assertEqual(k["min_score"], 0.0)
        self.assertNotIn("max_funds", bes.BES_PROFILES["dengeli"])
        self.assertEqual(bes.MIN_SCORE, 40.0)

    def test_pick_respects_limits(self):
        codes = [f"K{k}" for k in range(8)]
        # iki varlık sınıfı (sınıf başına en fazla 2 fon kuralı sonucu sınırlamasın)
        m = _universe([{"code": c, "category": "Borçlanma Araçları", "company": f"Şirket {k}", "vol": 0.03, "foreign": k % 2 == 1}
                       for k, c in enumerate(codes)])
        rng = np.random.default_rng(0)
        wk = pd.DataFrame(rng.normal(size=(50, len(codes))), columns=codes)
        scores = pd.Series(np.linspace(30, 5, len(codes)), index=codes)  # hepsi 40'ın altında
        with mock.patch.object(bes.model, "_spike_reason", return_value=None), \
             mock.patch.object(bes, "_score", side_effect=lambda b: scores.reindex(b.index)):
            kor = bes._pick(m, wk, None, befas=True, prof=bes.BES_PROFILES["koruyucu"])
            den = bes._pick(m, wk, None, befas=True, prof={"excluded": set(), "min_vol": 0.0, "per_cat": 9, "tilt": 0})
        self.assertEqual([f["code"] for f in kor], ["K0", "K1", "K2"])  # eşik yok, en fazla 3 fon
        self.assertEqual([f["code"] for f in den], ["K0"])               # eşik 40: yalnızca en az 1 fon
        self.assertAlmostEqual(sum(f["w"] for f in kor), 1.0)


class RealReturn(unittest.TestCase):
    def test_real_3y_uses_three_year_inflation(self):
        n = 800
        px = _px(n, F1=0.50)
        rf = _px(n, PPF=0.40)["PPF"]
        tufe = pd.Series(100 * 1.30 ** (np.arange(n) / 252), index=px.index)   # yılda %30 enflasyon
        m = bes._metrics(px, rf, tufe)
        self.assertAlmostEqual(m.at["F1", "real_3y"], 1.50 / 1.30 - 1, places=3)


class FixedStart(unittest.TestCase):
    def test_panel_can_start_from_a_fixed_day(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE bes_prices (date TEXT, code TEXT, price REAL, shares REAL, investors REAL, size REAL)")
        days = pd.bdate_range("2019-01-01", "2026-12-14")
        conn.executemany("INSERT INTO bes_prices VALUES (?, 'AAA', 1, 1000, 1, 1000)", [(d.strftime("%Y-%m-%d"),) for d in days])
        default = scoring.load_panel(conn, "bes_prices")["price"]
        fixed = scoring.load_panel(conn, "bes_prices", start="2020-03-02")["price"]
        self.assertGreater(default.index[0], pd.Timestamp("2021-11-01"))
        self.assertEqual(fixed.index[0], pd.Timestamp("2020-03-02"))
        self.assertEqual(fixed.index[-1], default.index[-1])


if __name__ == "__main__":
    unittest.main()

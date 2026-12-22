"""Model geçmiş testinin sitede gösterilen sayıları: günlük düşüş, gerçek satış sayısı, 12 yenileme ayı."""
import json
import unittest

import numpy as np
import pandas as pd

import tests  # noqa: F401  (yol ayarı)
from quant import model, robust
from quant.simulation import _stats

DAYS = pd.bdate_range("2025-08-01", periods=61)


def prices(**cols) -> pd.DataFrame:
    return pd.DataFrame(cols, index=DAYS)


def rising(rate=0.001):
    return 100 * (1 + rate) ** np.arange(len(DAYS))


def realistic(px, hist):
    funds = pd.DataFrame({"category": "Para Piyasası", "name": "X", "stopaj": 17.5}, index=px.columns)
    ppf = pd.Series(rising(), index=DAYS)
    return model._realistic([{"i": i, "funds": [{"code": c, "w": w} for c, w in b.items()]} for i, b in hist], DAYS, px, ppf, funds)


class DailyDrawdown(unittest.TestCase):
    def test_drop_inside_the_month_is_seen(self):
        a = rising()
        a[28:33] *= 0.80  # kurulum noktaları arasında düşüp toparlanıyor
        net = realistic(prices(A=a), [(0, {"A": 1.0}), (20, {"A": 1.0}), (40, {"A": 1.0})])
        points = DAYS[[1, 21, 41, 60]]
        lvl = pd.Series(net["values"], index=points)
        day = pd.Series({DAYS[k]: v for k, v in net["days"].items()})
        self.assertEqual(_stats(lvl, lvl.pct_change().dropna(), None)["mdd"], 0.0)
        self.assertLess(_stats(lvl, lvl.pct_change().dropna(), None, day)["mdd"], -15)

    def test_every_day_has_a_value_and_points_agree(self):
        px = prices(A=rising(), B=rising(0.002))
        net = realistic(px, [(0, {"A": 1.0}), (20, {"B": 1.0}), (40, {"A": 0.5, "B": 0.5})])
        self.assertEqual(sorted(net["days"]), list(range(1, 61)))
        for k, v in zip((1, 21, 41, 60), net["values"]):
            self.assertAlmostEqual(net["days"][k], v, places=9)

    def test_waiting_cash_earns_nothing(self):
        px = prices(A=rising(), B=rising())
        funds = pd.DataFrame({"category": "Hisse Senedi", "name": "X", "stopaj": 0.0}, index=px.columns)
        hist = [{"i": 0, "funds": [{"code": "A", "w": 1.0}]}, {"i": 20, "funds": [{"code": "B", "w": 1.0}]}]
        days = model._realistic(hist, DAYS, px, pd.Series(rising(), index=DAYS), funds)["days"]
        self.assertAlmostEqual(days[22], days[21], places=9)  # valör 2 gün: para boşta
        self.assertGreater(days[24], days[23])


class SaleCount(unittest.TestCase):
    def test_small_weight_corrections_are_not_sales(self):
        px = prices(A=rising(0.001), B=rising(0.0012))  # ağırlıklar ayda binde birkaç kayar
        net = realistic(px, [(0, {"A": .6, "B": .4}), (20, {"A": .6, "B": .4}), (40, {"A": .6, "B": .4})])
        self.assertEqual((net["exits"], net["trims"]), (0, 0))
        self.assertGreater(net["taxPaid"], 0)  # satış sayılmasa da stopajı ödenir

    def test_exits_and_trims(self):
        px = prices(A=rising(), B=rising(), C=rising())
        net = realistic(px, [(0, {"A": .6, "B": .4}), (20, {"A": .6, "C": .4}), (40, {"A": .3, "C": .7})])
        self.assertEqual((net["exits"], net["trims"]), (1, 1))


class RefreshMonths(unittest.TestCase):
    def test_all_other_months_are_tried(self):
        tried = [cfg["REBALANCE_MONTH"] for g, cfg, _ in robust.NEIGHBORS if g == robust.MONTH_GROUP]
        self.assertEqual(sorted([*tried, model.REBALANCE_MONTH]), list(range(1, 13)))

    def test_rank_and_range(self):
        rows = [("Bugünkü ayar", "bugün", 150.0, 160.0), (robust.MONTH_GROUP, "Mart", 200.0, 0), (robust.MONTH_GROUP, "Temmuz", 110.0, 0), ("Risk sınırı", "dar", 900.0, 0)]
        s = robust.month_summary(rows)
        self.assertEqual((s["n"], s["now"], s["rank"], s["median"]), (3, "Aralık", 2, 150.0))
        self.assertEqual((s["min"], s["max"]), ({"m": "Temmuz", "net": 110.0}, {"m": "Mart", "net": 200.0}))

    def test_result_can_be_written_as_json(self):
        rows = [("Bugünkü ayar", "bugün", np.float64(150), 0), (robust.MONTH_GROUP, "Mart", np.float64(200), 0)]
        self.assertEqual(json.loads(json.dumps(robust.month_summary(rows)))["rank"], 2)

    def test_profile_without_a_yearly_refresh(self):
        self.assertIsNone(robust.month_summary([("Bugünkü ayar", "bugün", 150.0, 0), (robust.MONTH_GROUP, "Mart", 150.0, 0)]))


if __name__ == "__main__":
    unittest.main()

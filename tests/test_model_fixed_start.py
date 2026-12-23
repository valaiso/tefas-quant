"""Model Portföyler testinin sabit başlangıcı: gün geçtikçe testin başı ve geçmiş sepetler kaymaz."""
import sqlite3
import unittest

import numpy as np
import pandas as pd

import tests  # noqa: F401
import validate_site as v
from quant import bes, db, model, report, scoring


def archive(last):
    """2021-11-15'ten `last` gününe kadar iki fonluk fiyat arşivi."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(db.SCHEMA)
    for k, code in enumerate(("AAA", "BBB")):
        conn.execute("INSERT INTO funds (code, name, category) VALUES (?, ?, ?)", (code, f"{code} FONU", "Para Piyasası"))
        conn.executemany("INSERT INTO prices VALUES (?, ?, ?, 1000, 1500, 2e8)",
                         [(d.strftime("%Y-%m-%d"), code, 1.001 ** i * (k + 1))
                          for i, d in enumerate(pd.bdate_range("2021-11-15", last))])
    return conn


FUNDS = pd.DataFrame({"name": ["AAA FONU", "BBB FONU"], "category": ["Para Piyasası", "Hisse Senedi"],
                      "founder": ["X PORTFÖY", "Y PORTFÖY"]}, index=["AAA", "BBB"])


class FixedStart(unittest.TestCase):
    def first_formation(self, price):
        return next(price.index[i] for i in model.formation_days(price.index) if i >= model.EARLY_HISTORY)

    def test_start_does_not_move_with_time(self):
        fixed, sliding = set(), set()
        for last in ("2026-12-18", "2027-01-29", "2027-12-31"):
            conn = archive(last)
            fixed.add(self.first_formation(model.test_panel(conn, FUNDS)["price"]))
            sliding.add(self.first_formation(scoring.load_panel(conn)["price"]))
        self.assertEqual(len(fixed), 1)
        self.assertEqual(next(iter(fixed)).strftime("%Y-%m"), "2023-11")
        self.assertGreater(len(sliding), 1)   # son 5 yıllık pencere ileri kayar: eski davranış

    def test_panel_keeps_early_warnings(self):
        self.assertIn("early_warnings", model.test_panel(archive("2024-06-28"), FUNDS))

    def test_fund_and_bes_tests_share_the_start(self):
        self.assertEqual(bes.TEST_START, model.TEST_START)

    def test_report_covers_the_first_day(self):
        days = pd.bdate_range("2023-12-01", "2026-12-18")
        pts = [d.strftime("%Y-%m-%d") for d in days[::21]]
        bench = pd.DataFrame({"ppf": 1.001 ** np.arange(len(days))}, index=days)
        bt = {"available": True, "dates": pts, "series": {"model": list(np.linspace(100, 300, len(pts)))}}
        out = report.build({"asOf": pts[-1], "profiles": {"atak": {"label": "Atak", "backtest": bt}}}, None, bench)
        self.assertEqual(out["models"][0]["dates"][0], "2023-12-01")
        self.assertEqual(out["models"][0]["series"]["ppf"][0], 100)


class Validator(unittest.TestCase):
    def run_(self, first, start="2021-11-26"):
        return v.check_test_start({"testStart": start}, "atak", {"backtest": {"dates": [first, "2026-12-18"]}})

    def test_full_archive_is_silent(self):
        self.assertEqual(self.run_("2023-12-01"), [])

    def test_late_start_is_reported(self):
        self.assertIn("arşivi eksik", self.run_("2024-01-02")[0])

    def test_old_file_without_start_is_silent(self):
        self.assertEqual(self.run_("2024-01-02", start=None), [])


if __name__ == "__main__":
    unittest.main()

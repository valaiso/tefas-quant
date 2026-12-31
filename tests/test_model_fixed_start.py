"""Geçmiş testlerin sabit başlangıcı: gün geçtikçe testin başı ve geçmiş sepetler kaymaz."""
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

import tests  # noqa: F401
import validate_site as v
from quant import backtest, bes, db, model, report, scoring, simulation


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


class AplusTests(unittest.TestCase):
    """A+ testi (Quant / Backtest) ve A+ Sepeti Simülasyonu."""

    def test_past_signals_stay_when_time_passes(self):
        def test(last):
            conn = archive(last)
            funds = scoring.load_funds(conn)
            return backtest.run(model.test_panel(conn, funds), funds)

        early, late = test("2022-06-10"), test("2022-08-19")
        self.assertGreater(len(late["signalDates"]), len(early["signalDates"]))
        self.assertEqual(late["signalDates"][:len(early["signalDates"])], early["signalDates"])
        self.assertTrue(early["_baskets"][0]["universe"])   # boş listeler karşılaştırılmasın
        for a, b in zip(early["_baskets"], late["_baskets"]):
            self.assertEqual((a["signal"], a["universe"]), (b["signal"], b["universe"]))

    def test_simulation_starts_on_the_same_day(self):
        starts = set()
        for last in ("2026-12-18", "2027-12-31"):
            price = model.test_panel(archive(last), FUNDS)["price"]
            baskets = [{"signal": i, **{k: ["BBB"] for k in ("aplus", "aplus_public", "universe", "universe_public")}}
                       for i in scoring.month_ends(price.index) if i >= 252]
            sim = simulation.run(price, baskets, pd.DataFrame({"ppf": price["AAA"]}))
            starts.add(sim["dates"][0])
        self.assertEqual(starts, {"2022-12-01"})

    def test_daily_run_never_uses_the_sliding_window_for_tests(self):
        src = (Path(__file__).resolve().parent.parent / "scripts" / "update.py").read_text(encoding="utf-8")
        for call in ("backtest.run", "simulation.run", "model.run", "robust.attach"):
            args = re.findall(re.escape(call) + r"\((.*)\)", src)
            self.assertEqual(len(args), 1, call)
            self.assertIn("test_panel", args[0], call)
            self.assertNotIn('result["panel"]', args[0], call)


class Validator(unittest.TestCase):
    def run_(self, first, start="2021-11-26"):
        return v.check_test_start({"testStart": start}, "atak", {"backtest": {"dates": [first, "2026-12-18"]}})

    def test_full_archive_is_silent(self):
        self.assertEqual(self.run_("2023-12-01"), [])

    def test_late_start_is_reported(self):
        self.assertIn("arşivi eksik", self.run_("2024-01-02")[0])

    def test_bes_starts_after_one_year(self):
        lag = v.MAX_TEST_LAG_MONTHS["bes_model"]
        run = lambda first: v.check_test_start({"testStart": "2021-11-26"}, "dengeli", {"backtest": {"dates": [first]}}, lag)
        self.assertEqual(run("2023-01-02"), [])
        self.assertTrue(run("2023-03-01"))

    def test_late_start_stops_publication(self):
        """Hata listesine düşer (yayın durur), uyarı listesine değil."""
        for name in ("model", "bes_model"):
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "data").mkdir()
                doc = {"rules": {"testStart": "2021-11-26"},
                       "profiles": {"x": {"basket": [{"c": "A", "w": 100, "bank": True}], "backtest": {"dates": ["2024-03-01", "2026-12-18"]}}}}
                (Path(d) / "data" / f"{name}.json").write_text(json.dumps(doc), encoding="utf-8")
                res = v.validate(Path(d))
            self.assertTrue(any("arşivi eksik" in e for e in res["errors"]), name)
            self.assertFalse(any("arşivi eksik" in w for w in res["warnings"]), name)

    def test_old_file_without_start_is_silent(self):
        self.assertEqual(self.run_("2024-01-02", start=None), [])


if __name__ == "__main__":
    unittest.main()

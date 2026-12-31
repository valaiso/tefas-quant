"""Yayın öncesi denetim: eksik TÜFE, kısalan geçmiş, köklü sınırı."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401
import validate_site as v


def weeks(a, b):
    d, out = dt.date.fromisoformat(a), []
    while d <= dt.date.fromisoformat(b):
        out.append(d.isoformat())
        d += dt.timedelta(days=7)
    return out


class History(unittest.TestCase):
    def run_(self, first, last="2026-12-11", days=None):
        return v.check_history({"firstDataDate": first, "lastDataDate": last}, {"X": {"d": days or weeks(first, last)}})

    def test_full(self):
        self.assertEqual(self.run_("2021-11-22"), ([], []))

    def test_short(self):
        self.assertTrue(self.run_("2025-06-01")[0])
        e, w = self.run_("2022-12-01")
        self.assertTrue(not e and w)

    def test_hole(self):
        days = [d for d in weeks("2021-11-22", "2026-12-11") if not "2024-03-01" < d < "2024-04-20"]
        self.assertIn("boşluk", self.run_("2021-11-22", days=days)[0][0])


class Cpi(unittest.TestCase):
    def bench(self, known="2026-11", **edit):
        d = weeks("2021-11-26", "2026-12-11")
        x = [100.0 + i for i in range(len(d))]
        for i, val in edit.get("at", {}).items():
            x[i] = val
        return {"d": d, "cpiKnownTo": known, "s": {"tufe": {"v": x}}}

    def test_ok(self):
        self.assertEqual(v.check_cpi(self.bench(), "2026-12-11"), ([], []))
        self.assertEqual(v.check_cpi(self.bench("2026-10"), "2026-12-03"), ([], []))   # henüz açıklanmadı

    def test_stale(self):
        e, w = v.check_cpi(self.bench("2026-10"), "2026-12-11")
        self.assertTrue(not e and w)
        self.assertTrue(v.check_cpi(self.bench("2026-08"), "2026-12-11")[0])

    def test_hole_and_missing_start(self):
        self.assertTrue(v.check_cpi(self.bench(at={100: None, 101: None}), "2026-12-11")[0])
        self.assertTrue(v.check_cpi(self.bench(at={i: None for i in range(30)}), "2026-12-11")[0])

    def test_absent(self):
        self.assertTrue(v.check_cpi({"d": [], "s": {}}, "2026-12-11")[0])


class ClosedFounder(unittest.TestCase):
    def run_(self, grade):
        fund = {"c": "KHA", "n": "X", "k": "Hisse Senedi", "s": 33.3, "g": grade, "sig": "İZLE", "fd": "PARDUS  PORTFÖY"}
        meta = {"lastDataDate": dt.date.today().isoformat(), "fundCount": 1, "founderWarnings": {"closed": {"PARDUS PORTFÖY": {}}}}
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "data").mkdir()
            for name, value in (("meta", meta), ("funds", [fund])):
                (Path(d) / "data" / f"{name}.json").write_text(json.dumps(value), encoding="utf-8")
            return [e for e in v.validate(Path(d))["errors"] if "kapatılan" in e]

    def test_only_d_is_accepted(self):
        self.assertEqual(self.run_("D"), [])
        self.assertIn("KHA B", self.run_("B")[0])


class BankRule(unittest.TestCase):
    R = {"bankMin": 0.5, "nonbankMax": 0.2}

    def b(self, *rows):
        return {"basket": [{"c": c, "w": w, "bank": bank, "cash": False} for c, w, bank in rows], "rules": self.R}

    def test_limits(self):
        self.assertEqual(v.check_bank_rule("atak", self.b(("A", 35, True), ("B", 45, True), ("X", 20, False))), [])
        self.assertTrue(v.check_bank_rule("atak", self.b(("A", 35, True), ("B", 35, True), ("X", 30, False))))
        self.assertTrue(v.check_bank_rule("atak", self.b(("A", 35, True), ("X", 20, False), ("Y", 20, False), ("Z", 20, False))))

    def test_sleeves(self):
        p = self.b(("A", 80, True), ("X", 20, False))
        p["policy"] = {"type": "sleeves"}
        self.assertTrue(v.check_bank_rule("dengeli", p))
        p["basket"][1]["cash"] = True
        self.assertEqual(v.check_bank_rule("dengeli", p), [])


if __name__ == "__main__":
    unittest.main()

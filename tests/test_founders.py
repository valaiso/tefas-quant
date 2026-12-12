"""Kurucu uyarıları: kapatılan şirketler (süresiz) ve erken uyarı (12 ay)."""
import unittest

import numpy as np
import pandas as pd

import tests  # noqa: F401
from quant import config, founders, model


class Closed(unittest.TestCase):
    def test_starts_on_the_decision_day_and_never_lapses(self):
        self.assertEqual(founders.closed_at("2026-09-16"), set())
        self.assertEqual(len(founders.closed_at("2026-09-17")), 7)
        self.assertEqual(len(founders.closed_at("2035-01-01")), 7)

    def test_flag_ignores_spacing(self):
        s = pd.Series({"A": "PARDUS  PORTFÖY ", "B": "AK PORTFÖY", "C": None})
        self.assertEqual(list(founders.closed_flag(s, "2027-06-01")), [True, False, False])

    def test_no_bank_founder_is_listed(self):
        self.assertFalse(set(config.CLOSED_FOUNDERS) & model.BANK_FOUNDERS)


class Early(unittest.TestCase):
    """Üç kurucu, 12'şer fon: biri normal, biri aşırı getiri yazan, biri aşırı getiri yazan köklü kurucu."""

    def setUp(self):
        dates = pd.bdate_range("2022-01-03", periods=900)
        rng = np.random.default_rng(3)
        cols, rows = {}, {}
        for who, hot in (("NORMAL PORTFÖY", 0), ("SICAK PORTFÖY", 3), ("AK PORTFÖY", 3), ("DİĞER PORTFÖY", 0)):
            for k in range(12):
                c = f"{who[:2]}{k}"
                yearly = 0.40 + rng.normal(0, 0.01)
                path = np.full(len(dates), np.log1p(yearly) / 252)
                if k < hot:
                    path[300:420] += np.log(2.5) / 120     # 120 günde 2,5 kat fazladan, sonra normale döner
                cols[c] = np.exp(np.cumsum(path))
                rows[c] = {"founder": who, "category": "Değişken"}
        self.price, self.funds = pd.DataFrame(cols, index=dates), pd.DataFrame(rows).T

    def test_warning_duration_and_bank_exemption(self):
        w = founders.early_warnings(self.price, self.funds)
        names = set().union(*(set(x) for x in w.values()))
        self.assertEqual(names, {"SICAK PORTFÖY"})
        on = [i for i in sorted(w) if w[i]]
        last_hit = max(i for i in on if w[i]["SICAK PORTFÖY"]["date"] == self.price.index[i].strftime("%Y-%m-%d"))
        ends = sorted(w)
        self.assertEqual(ends.index(on[-1]) - ends.index(last_hit), config.FOUNDER_WARNING["months"] - 1)
        self.assertFalse(w[ends[-1]], "süre dolunca uyarı kalkmalı")

    def test_uses_only_past_prices(self):
        full = founders.early_warnings(self.price, self.funds)
        cut = founders.early_warnings(self.price.iloc[:500], self.funds)
        self.assertTrue(cut)
        self.assertTrue(all(full[i] == cut[i] for i in cut))

    def test_current(self):
        w = {5: {"X PORTFÖY": {"share": 0.2, "date": "2026-08-31"}}}
        got = founders.current(w, pd.Timestamp("2026-12-11"))
        self.assertEqual(got["early"]["X PORTFÖY"]["until"], "2027-08-31")
        self.assertIn("PARDUS PORTFÖY", got["closed"])


if __name__ == "__main__":
    unittest.main()

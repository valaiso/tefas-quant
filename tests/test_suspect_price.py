"""Hatalı görünen fiyat (scoring.hold_suspect_prices): bir günde katlanan fiyat doğrulanana kadar hesaba girmez."""
import unittest

import numpy as np
import pandas as pd

import tests  # noqa: F401  (yol ayarı)
from quant import config, scoring


def panel(prices, shares=1000.0):
    days = pd.bdate_range("2026-01-05", periods=len(prices))
    price = pd.DataFrame({"X": prices, "Y": np.linspace(1, 1.2, len(prices))}, index=days, dtype=float)
    sh = pd.DataFrame({"X": shares, "Y": 1000.0}, index=days, dtype=float)
    return {"price": price, "shares": sh, "size": price * sh, "investors": sh * 0 + 90}


NORMAL = list(np.linspace(1.0, 1.05, 80))


class SuspectPrice(unittest.TestCase):
    def test_last_day_jump_waits(self):
        """SGK, 22.12.2026: 1,01 -> 6,74; pay adedi ve yatırımcı sayısı aynı."""
        p = panel(NORMAL + [7.0])
        ev = scoring.hold_suspect_prices(p)
        self.assertEqual([(e["code"], e["state"], e["days"]) for e in ev], [("X", "bekliyor", 1)])
        self.assertTrue(np.isnan(p["price"]["X"].iloc[-1]) and np.isnan(p["size"]["X"].iloc[-1]))
        self.assertEqual(p["price"]["X"].iloc[:-1].tolist(), NORMAL)
        self.assertFalse(p["price"]["Y"].isna().any())

    def test_corrected_price_drops_only_the_wrong_days(self):
        p = panel(NORMAL + [7.0, 7.1, 1.06, 1.07])
        ev = scoring.hold_suspect_prices(p)
        self.assertEqual([(e["state"], e["days"]) for e in ev], [("geçici", 2)])
        self.assertEqual(p["price"]["X"].dropna().tolist(), NORMAL + [1.06, 1.07])

    def test_second_error_after_a_correction_is_also_held(self):
        p = panel(NORMAL + [7.0, 1.06, 7.2])
        self.assertEqual([e["state"] for e in scoring.hold_suspect_prices(p)], ["geçici", "bekliyor"])

    def test_price_that_stays_is_accepted(self):
        prices = NORMAL + [7.0] * config.JUMP_CONFIRM_DAYS
        p = panel(prices)
        self.assertEqual(scoring.hold_suspect_prices(p), [])
        self.assertEqual(p["price"]["X"].tolist(), prices)

    def test_recovery_after_a_collapse_is_not_an_error(self):
        prices = NORMAL + [0.01] * 5 + [0.03, 0.09]
        p = panel(prices)
        self.assertEqual(scoring.hold_suspect_prices(p), [])
        self.assertEqual(p["price"]["X"].tolist(), prices)

    def test_change_in_share_count_is_left_to_the_split_rule(self):
        p = panel(NORMAL + [7.0], shares=[1000.0] * 80 + [100.0])
        self.assertEqual(scoring.hold_suspect_prices(p), [])

    def test_ordinary_large_move_is_kept(self):
        p = panel(NORMAL + [1.9])
        self.assertEqual(scoring.hold_suspect_prices(p), [])


if __name__ == "__main__":
    unittest.main()

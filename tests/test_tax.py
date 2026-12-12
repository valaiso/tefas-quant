"""Stopaj: alış tarihine göre oran ve ilk giren ilk çıkar (FIFO)."""
import unittest

import tests  # noqa: F401
from quant import tax


class Tax(unittest.TestCase):
    def test_schedule(self):
        for day, rate in (("2024-04-30", 0.0), ("2024-05-01", 0.075), ("2024-11-01", 0.10), ("2025-02-01", 0.15),
                          ("2025-07-08", 0.15), ("2025-07-09", 0.175), ("2026-12-12", 0.175)):
            self.assertEqual(tax.general_rate(day), rate, day)

    def test_equity_fund_is_free(self):
        self.assertEqual(tax.rate(0.0, "2026-12-12"), 0.0)
        self.assertEqual(tax.rate(17.5, "2024-04-30"), 0.0)

    def test_fifo(self):
        lots = tax.Lots(17.5)
        lots.buy(10, 100, "2024-04-01")   # %0
        lots.buy(10, 100, "2026-01-05")   # %17,5
        gross, paid = lots.sell(10, 20)
        self.assertEqual((gross, paid), (200, 0.0))
        gross, paid = lots.sell(10, 20)
        self.assertAlmostEqual(paid, 100 * 0.175)
        self.assertAlmostEqual(lots.units, 0)


if __name__ == "__main__":
    unittest.main()

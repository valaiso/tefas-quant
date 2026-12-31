"""Dönem düğmeleri: seçilen dönem, aylık noktalarda da adına yakın uzunlukta ölçülür."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

import pandas as pd

import tests  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent / "assets/js"
CODE = "\n".join(re.search(rf"export (function {name}\(.*?\n\}})", (ROOT / path).read_text(encoding="utf-8"), re.S).group(1)
                 for path, name in (("util.js", "addMonths"), ("views/simulation.js", "startIndex")))


@unittest.skipUnless(shutil.which("node"), "node yok")
class StartIndex(unittest.TestCase):
    def length(self, dates: list[str], months: int) -> float:
        script = f"{CODE}\nconsole.log(startIndex({json.dumps(dates)}, {months}))"
        i = int(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
        return (pd.Timestamp(dates[-1]) - pd.Timestamp(dates[i])).days / 30.44

    def test_monthly_points(self):
        # Her ayın ilk iş günü ve ortadan kesilen son ay: 1Y eskiden 11,3 ay, 1A yalnızca 10 gün ölçüyordu
        first = [d.strftime("%Y-%m-%d") for d in pd.date_range("2022-12-01", "2026-12-01", freq="BMS")]
        for last in ("2026-12-04", "2026-12-11", "2026-12-18", "2026-12-30"):
            for months in (1, 3, 6, 12, 24, 36):
                with self.subTest(son=last, ay=months):
                    self.assertAlmostEqual(self.length([*first, last], months), months, delta=0.6)

    def test_daily_points_at_month_end(self):
        # 31.12'den bir ay geri 30.11'dir (eskiden 1 Aralık'a taşıyordu)
        days = [d.strftime("%Y-%m-%d") for d in pd.date_range("2026-08-01", "2026-12-31")]
        for months, day in ((1, "2026-11-30"), (3, "2026-09-30")):
            with self.subTest(ay=months):
                self.assertAlmostEqual(self.length(days, months), (pd.Timestamp("2026-12-31") - pd.Timestamp(day)).days / 30.44)

    def test_short_history_starts_at_the_first_point(self):
        self.assertAlmostEqual(self.length(["2026-10-01", "2026-11-02", "2026-12-11"], 60), 2.33, places=1)


if __name__ == "__main__":
    unittest.main()

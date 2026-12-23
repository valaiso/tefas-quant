"""A+ Sepeti Simülasyonu: aynı kategori kıyası, vergi sonrası çizgiler ve kategori yargısı."""
import re
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

import tests  # noqa: F401
from quant import scoring, simulation

DAYS = pd.bdate_range("2023-06-01", "2025-12-31")


def level(yearly):
    return 100 * (1 + yearly) ** (np.arange(len(DAYS)) / 252)


# Hisse: H1 %80, H2 %40, H3 %0 · Para piyasası: P1 %50, P2 %30
PRICE = pd.DataFrame({"H1": level(.8), "H2": level(.4), "H3": level(0.0), "P1": level(.5), "P2": level(.3)}, index=DAYS)
CATEGORY = pd.Series({"H1": "Hisse Senedi", "H2": "Hisse Senedi", "H3": "Hisse Senedi", "P1": "Para Piyasası", "P2": "Para Piyasası"})
BENCH = pd.DataFrame({"ppf": level(.4)}, index=DAYS)
FUNDS = pd.DataFrame({"name": list(PRICE), "category": CATEGORY, "stopaj": np.nan})


def run(aplus, funds=None):
    every = list(PRICE)
    baskets = [{"signal": i, "aplus": aplus, "aplus_public": aplus, "universe": every, "universe_public": every}
               for i in scoring.month_ends(DAYS)]
    return simulation.run(PRICE, baskets, BENCH, CATEGORY, funds)


class Edge(unittest.TestCase):
    def test_steady_lead_works(self):
        e = simulation._edge(pd.Series([.004, .006, .005, .004, .006, .005, .005, .004]))
        self.assertEqual((e["verdict"], e["mean"], e["hit"]), ("works", 0.49, 100.0))

    def test_noisy_lead_is_unclear(self):
        self.assertEqual(simulation._edge(pd.Series([.05, -.04, .06, -.05, .04, -.03, .05, -.04]))["verdict"], "unclear")

    def test_lead_in_one_half_only_is_unclear(self):
        e = simulation._edge(pd.Series([-.001] * 6 + [.02, .021, .02, .022, .02, .021]))
        self.assertLess(e["first"], 0)
        self.assertEqual(e["verdict"], "unclear")

    def test_no_lead(self):
        self.assertEqual(simulation._edge(pd.Series([-.01, .004, -.02, .003, -.01]))["verdict"], "none")

    def test_too_short(self):
        e = simulation._edge(pd.Series([.01, np.nan, .01]))
        self.assertEqual((e["verdict"], e["mean"]), ("unclear", None))


class SameCategory(unittest.TestCase):
    def test_peer_keeps_the_basket_mix(self):
        """Sepetin tamamı para piyasasıysa kıyas da yalnızca para piyasasıdır; hisse fonları karışmaz."""
        sim = run(["P1"])
        months = [pd.Timestamp(d) for d in sim["dates"]]
        r = PRICE.loc[months].pct_change().iloc[1:]
        expected = 100 * (1 + r[["P1", "P2"]].mean(axis=1)).prod()
        self.assertAlmostEqual(sim["series"]["peer_public"]["v"][-1], expected, places=2)
        self.assertNotAlmostEqual(sim["series"]["universe_public"]["v"][-1], expected, places=0)

    def test_each_fund_counts_with_its_own_category(self):
        """İki hisse, bir para piyasası fonu: kıyasta hisse 2/3, para piyasası 1/3."""
        sim = run(["H1", "H2", "P1"])
        months = [pd.Timestamp(d) for d in sim["dates"]]
        r = PRICE.loc[months].pct_change().iloc[1:]
        mix = r[["H1", "H2", "H3"]].mean(axis=1) * 2 / 3 + r[["P1", "P2"]].mean(axis=1) / 3
        self.assertAlmostEqual(sim["series"]["peer_public"]["v"][-1], 100 * (1 + mix).prod(), places=2)

    def test_verdict_per_category(self):
        sim = run(["H1", "P2"])
        self.assertGreater(sim["byCategory"]["Hisse Senedi"]["edge"]["mean"], 0)
        self.assertEqual(sim["byCategory"]["Para Piyasası"]["edge"]["verdict"], "none")


class AfterTax(unittest.TestCase):
    def test_tax_and_settlement_lower_the_result(self):
        s = run(["H1", "P1"], FUNDS)["stats"]
        self.assertLess(s["aplus_public_net"]["total"], s["aplus_public"]["total"])

    def test_buy_and_hold_ppf_bought_before_may_2024_pays_no_tax(self):
        s = run(["H1"], FUNDS)["stats"]
        self.assertAlmostEqual(s["ppf_net"]["total"], s["ppf"]["total"], places=1)

    def test_lines_share_the_dates(self):
        sim = run(["H1", "P1"], FUNDS)
        self.assertEqual({len(x["v"]) for x in sim["series"].values()}, {len(sim["dates"])})

    def test_without_fund_table_there_is_no_after_tax_line(self):
        self.assertFalse([k for k in run(["H1"])["series"] if k.endswith("_net")])


class Page(unittest.TestCase):
    def test_every_verdict_has_a_text(self):
        root = Path(__file__).resolve().parent.parent
        verdicts = set(re.findall(r'"(works|none|unclear)"', (root / "quant" / "simulation.py").read_text(encoding="utf-8")))
        block = re.search(r"const VERDICT = \{(.*)\};", (root / "assets/js/views/simulation.js").read_text(encoding="utf-8")).group(1)
        self.assertEqual(verdicts, set(re.findall(r"(\w+): \[", block)))


if __name__ == "__main__":
    unittest.main()

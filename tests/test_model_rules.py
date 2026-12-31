"""Model seçim kuralları: köklü kurucu sınırı, enflasyon şartı, eldeki fonu tutma, yayımlanmış sepetten devam."""
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

import tests  # noqa: F401  (yol ayarı)
from quant import anchor, founders, model


def fund(code, w, bank, cash=False, sleeve=None):
    return {"code": code, "w": w, "bank": bank, "cash": cash, "sleeve": sleeve, "category": "Değişken", "vol": 0.2}


SAFE = {"funds": [fund("BPF", 0.6, True), fund("NPF", 0.4, False)]}


class BankRule(unittest.TestCase):
    def test_rule_itself_is_fixed(self):
        """Köklü kurucu listesi ve sınırları değişmez (kullanıcı kuralı). Bu test bozulursa değişiklik geri alınmalı."""
        self.assertEqual(model.BANK_FOUNDERS, {
            "ZİRAAT PORTFÖY", "VAKIF PORTFÖY", "HALK PORTFÖY", "İŞ PORTFÖY", "AK PORTFÖY", "GARANTİ PORTFÖY",
            "YAPI KREDİ PORTFÖY", "QNB PORTFÖY", "KUVEYT TÜRK PORTFÖY"})
        P = model.PROFILES
        self.assertEqual((P["guvenli"]["bank_min"], P["guvenli"]["bank_max"], P["guvenli"]["nonbank_max"]), (0.6, 0.60, 0.40))
        self.assertEqual((P["dengeli"]["bank_min"], P["dengeli"]["nonbank_max"]), (0.5, 0.15))
        self.assertEqual((P["atak"]["bank_min"], P["atak"]["nonbank_max"], model.MAX_W), (0.5, 0.20, 0.35))
        self.assertEqual(model.BANK_BONUS, 2.0)

    def check(self, res, prof):
        fl = res["funds"]
        self.assertAlmostEqual(sum(f["w"] for f in fl), 1.0, places=9)
        self.assertTrue(all(f["w"] >= 0 for f in fl))
        other = [f["w"] for f in fl if not f["bank"]]
        self.assertTrue(all(w <= prof["nonbank_max"] + 1e-9 for w in other), fl)
        self.assertLessEqual(sum(other), 1 - prof["bank_min"] + 1e-9)
        self.assertTrue(all(f["w"] <= model.MAX_W + 1e-9 for f in fl if f["bank"] and not f["cash"]), fl)

    def test_three_funds_cannot_lift_the_limit(self):
        # 35 + 35 + 20 = 90: eski yazılım bu durumda sınırı kaldırıp köklü olmayan fona %30-35 veriyordu
        res = model._enforce_bank({"funds": [fund("A", .35, True), fund("B", .35, True), fund("X", .30, False)]}, model.PROFILES["atak"], SAFE)
        self.check(res, model.PROFILES["atak"])
        self.assertAlmostEqual(next(f["w"] for f in res["funds"] if f["code"] == "BPF"), 0.10)

    def test_empty_month_moves_to_bank_money_market(self):
        res = model._enforce_bank({"funds": [fund("BPF", .6, True, cash=True), fund("NPF", .4, False, cash=True)]}, model.PROFILES["atak"], SAFE)
        self.assertEqual({f["code"]: round(f["w"], 9) for f in res["funds"]}, {"BPF": 0.8, "NPF": 0.2})

    def test_yearly_refresh_without_candidates_is_all_money_market(self):
        """Model Portföyler sayfası bunu yazar: hiç uygun fon yoksa Atak'ın tamamı para piyasasına geçer."""
        prof, m = model.PROFILES["atak"], pd.DataFrame({"vol": [0.2]}, index=["A"])
        dates = pd.DatetimeIndex(["2026-11-30", "2026-12-31"])
        none = (pd.Series(False, index=m.index), pd.Series(None, index=m.index, dtype=object))
        with mock.patch.object(model, "_gate", return_value=none):
            res = model.pick(m, None, prof, ["A"], safe=SAFE)
        prev = {"i": 0, "funds": [fund("A", 1.0, True)]}
        res = model._enforce_bank(model._hold(res, prev, m, 1, dates), prof, SAFE)
        self.assertEqual({f["code"]: round(f["w"], 9) for f in res["funds"]}, {"BPF": 0.8, "NPF": 0.2})
        self.assertTrue(all(f["cash"] for f in res["funds"]))
        self.assertEqual(res["pool"], 0)

    def test_random_baskets_always_respect_the_limits(self):
        rng = np.random.default_rng(7)
        for _ in range(500):
            n = int(rng.integers(1, 8))
            w = rng.dirichlet(np.ones(n))
            fl = [fund(f"F{k}", float(w[k]), bool(rng.integers(0, 2)), cash=bool(rng.random() < 0.15)) for k in range(n)]
            self.check(model._enforce_bank({"funds": fl}, model.PROFILES["atak"], SAFE), model.PROFILES["atak"])

    def test_basket_inside_the_limits_is_untouched(self):
        fl = [fund("A", .35, True), fund("B", .30, True), fund("X", .20, False), fund("Y", .15, False)]
        res = model._enforce_bank({"funds": fl}, model.PROFILES["atak"], SAFE)
        self.assertEqual({f["code"]: f["w"] for f in res["funds"]}, {f["code"]: f["w"] for f in fl})


class Inflation(unittest.TestCase):
    def table(self, nets, tufe=(0.3, 0.3, 0.3)):
        m = pd.DataFrame(nets, columns=["net_1y", "net_2y", "net_3y"], index=list("ABCD")[:len(nets)])
        m.attrs["bench"] = {k: {"tufe": t, "ppf_net": 0.3} for k, t in zip(("1y", "2y", "3y"), tufe)}
        m.attrs["windows"] = ["1y", "2y", "3y"]
        return m

    def test_two_of_three(self):
        m = self.table([(.4, .4, .4), (.4, .4, .2), (.4, .2, .2), (.2, .2, .2)])
        self.assertEqual(list(model._beats(m, "tufe_2of3")), [True, True, False, False])
        self.assertEqual(list(model._beats(m, "tufe_all")), [True, False, False, False])

    def test_missing_window(self):
        m = self.table([(.4, .2, .4), (.2, .2, .4)], tufe=(0.3, 0.3, np.nan))   # iki dönemden biri yeter
        self.assertEqual(list(model._beats(m, "tufe_2of3")), [True, False])
        m = self.table([(.1, .1, .1)], tufe=(np.nan,) * 3)
        self.assertEqual(list(model._beats(m, "tufe_2of3")), [True])

    def test_atak_uses_it(self):
        self.assertEqual(model.PROFILES["atak"]["beat"], "tufe_2of3")


class Keep(unittest.TestCase):
    def setUp(self):
        rows = {  # fon: (kategori, ad, not, anomali, kuyruk, sıcak para, kurucu riski)
            "P_OK": ("Para Piyasası", "P", "A", 0, False, False, False), "P_C": ("Para Piyasası", "P", "C", 0, False, False, False),
            "P_HOT": ("Para Piyasası", "P", "A", 0, False, True, False), "P_FR": ("Para Piyasası", "P", "A", 0, False, True, True),
            "P_AN": ("Para Piyasası", "P", "C", 5, False, False, False),
            "G_C": ("Kıymetli Madenler", "X ALTIN FONU", "C", 0, True, False, False),
            "H_C": ("Hisse Senedi", "H", "C", 0, False, False, False), "H_HOT": ("Hisse Senedi", "H", "A", 0, False, True, False),
            "H_TAIL": ("Hisse Senedi", "H", "B", 0, True, False, False), "H_NA": ("Hisse Senedi", "H", None, 0, False, False, False)}
        self.funds = pd.DataFrame({c: {"category": r[0], "name": r[1]} for c, r in rows.items()}).T
        self.scores = pd.DataFrame({c: dict(zip(("grade", "p_anomaly", "flag_tail", "flag_hot", "founder_risk"), r[2:])) for c, r in rows.items()}).T

    def get(self, *keep):
        return model.allowed(self.scores, self.funds, keep)

    def test_buying_rule_is_strict(self):
        self.assertEqual(self.get(), {"P_OK"})

    def test_relative_signals_do_not_force_a_sale(self):
        self.assertEqual(self.get("ppf"), {"P_OK", "P_C", "P_HOT"})
        self.assertEqual(self.get("ppf", "sleeve"), {"P_OK", "P_C", "P_HOT", "G_C"})
        self.assertEqual(self.get("flags"), {"P_OK", "P_HOT", "H_HOT", "H_TAIL"})

    def test_real_risk_always_sells(self):
        self.assertFalse(self.get(*model.KEEP) & {"P_FR", "P_AN", "H_NA", "H_C"})


class Excluded(unittest.TestCase):
    """Elle hariç tutulan kurucu: kural yazıldığı günden başlar, daha önceki geçmiş sepetlere uygulanmaz."""

    def test_the_rule_starts_on_the_day_it_was_written(self):
        self.assertEqual(model.excluded_founders_at("2026-10-17"), set())
        self.assertEqual(model.excluded_founders_at("2026-10-18"), {"TERA PORTFÖY"})

    def test_universe_before_and_after(self):
        days = pd.bdate_range("2023-10-02", periods=830)
        price = pd.DataFrame({c: 1.001 ** np.arange(830) * (1 + 0.001 * k * np.sin(np.arange(830))) for k, c in enumerate(("TRA", "AKB"), 1)}, index=days)
        flat = lambda v: pd.DataFrame(v, index=days, columns=price.columns)
        funds = pd.DataFrame({"name": "X", "category": "Değişken", "founder": ["TERA  PORTFÖY", "AK PORTFÖY"], "qualified": 0, "private": False,
                              "fee": 1.0, "stopaj": 17.5}, index=price.columns)
        ppf = pd.Series(1.0012 ** np.arange(830), index=days)
        at = lambda day: set(model.universe(price, {"size": flat(5e8), "investors": flat(5000)}, funds, ppf, None, days.get_loc(day), None)[0].index)
        self.assertEqual(at("2026-10-16"), {"TRA", "AKB"})
        self.assertEqual(at("2026-10-19"), {"AKB"})

    def test_site_text_gives_the_date(self):
        js = (Path(model.__file__).parents[1] / "assets/js/views/model.js").read_text(encoding="utf-8")
        line = next(x for x in js.split("<li>") if x.startswith("<b>Hariç tutulan kurucular"))
        self.assertIn("dateTR(x.since)", line)
        self.assertTrue(all({"since", "why"} <= set(x) for x in model.EXCLUDED_FOUNDERS.values()))


class Published(unittest.TestCase):
    def test_weights_and_days(self):
        for day, baskets in anchor.PUBLISHED.items():
            self.assertEqual(set(baskets), set(model.PROFILES))
            for rows in baskets.values():
                self.assertEqual(sum(r[1] for r in rows), 100)
                self.assertTrue(all(r[2] <= day for r in rows))

    def test_lookup_and_entry_days(self):
        self.assertIsNone(anchor.published("2026-10-30", "atak"))
        self.assertIsNone(anchor.published("2026-12-31", "atak"))
        dates = pd.bdate_range("2024-07-01", "2026-12-11")
        funds = pd.DataFrame({"category": "Değişken", "founder": "QNB PORTFÖY", "fee": 1.0, "stopaj": 17.5}, index=["OJK", "MET", "YZC"])
        res = model._published(pd.Timestamp("2026-11-30"), "atak", [pd.DataFrame()], funds, dates)
        self.assertEqual([(f["code"], f["w"]) for f in res["funds"]], [("OJK", .35), ("MET", .35), ("YZC", .30)])
        self.assertTrue(res["funds"][0]["bank"])
        self.assertEqual(dates[res["entries"]["YZC"]], pd.Timestamp("2026-10-01"))
        hist = [{"i": 1, "funds": [{"code": "OJK"}]}, {"i": 600, "funds": res["funds"], "entries": res["entries"]},
                {"i": 620, "funds": [{"code": "YZC"}, {"code": "NEW"}]}]
        self.assertEqual(model._entries(hist), {"YZC": res["entries"]["YZC"], "NEW": 621})


class Weights(unittest.TestCase):
    def test_round_weights(self):
        w = model._round_weights(pd.Series({"A": 3.0, "B": 2.0, "C": 1.0, "D": 1.0}))
        self.assertAlmostEqual(w.sum(), 1.0)
        self.assertTrue((w <= model.MAX_W + 1e-9).all() and (w >= model.MIN_W - 1e-9).all())

    def test_int_weights_sum_to_100(self):
        self.assertEqual(sum(model._int_weights([1 / 3, 1 / 3, 1 / 3])), 100)


if __name__ == "__main__":
    unittest.main()

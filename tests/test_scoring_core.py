"""Puanlama çekirdeği (scoring): ölçüler elle hesaplanan değerlerle, puan ve not kuralları sınır değerleriyle denetlenir."""
import contextlib
import io
import sqlite3
import unittest
from unittest import mock

import numpy as np
import pandas as pd

import tests  # noqa: F401  (yol ayarı)
from quant import backtest, config, db, kap, scoring


def make_panel(prices: dict, shares: dict | None = None, investors: dict | None = None) -> dict:
    """prices: {kod: fiyat listesi}. Pay adedi verilmezse her gün biraz değişir (sabit kalırsa fon "donmuş" sayılır)."""
    n = max(len(v) for v in prices.values())
    days = pd.bdate_range("2024-01-01", periods=n)
    price = pd.DataFrame({c: [np.nan] * (n - len(v)) + list(v) for c, v in prices.items()}, index=days, dtype=float)
    sh = pd.DataFrame({c: (shares or {}).get(c, 1e6 + np.arange(n)) for c in prices}, index=days, dtype=float)
    inv = pd.DataFrame({c: (investors or {}).get(c, 5000 + np.arange(n)) for c in prices}, index=days, dtype=float)
    return {"price": price, "shares": sh, "investors": inv, "size": price * sh}


def make_funds(codes, category="Hisse Senedi", **cols) -> pd.DataFrame:
    f = pd.DataFrame({"name": [f"{c} PORTFÖY FONU" for c in codes], "category": category, "trading_active": np.nan,
                      "private": False, "fee": 2.0, "stopaj": 0.0, "founder": "X PORTFÖY"}, index=list(codes))
    for k, v in cols.items():
        f[k] = pd.Series(v).reindex(f.index).combine_first(f[k]) if isinstance(v, dict) else v
    return f


def scoring_funds(name) -> pd.DataFrame:
    """PriceRepairs veritabanındaki fonların tablosu."""
    return make_funds(["X", *(f"D{k}" for k in range(1, 6))], name={"X": name})


def walk(seed, n=300, drift=0.001, vol=0.01):
    return 10 * np.exp(np.cumsum(np.random.default_rng(seed).normal(drift, vol, n)))


def metrics(panel, funds):
    with np.errstate(invalid="ignore"):   # sabit getirili para piyasası fonunda otokorelasyon tanımsızdır
        return scoring.compute_metrics(panel, funds, light=True)


class Returns(unittest.TestCase):
    def test_windows_use_the_price_n_trading_days_ago(self):
        p = walk(1)
        m, _, _ = metrics(make_panel({"A": p}), make_funds(["A"]))
        for label, n in (("1a", 21), ("3a", 63), ("6a", 126), ("1y", 252)):
            self.assertAlmostEqual(m.at["A", f"raw_r_{label}"], (p[-1] / p[-1 - n] - 1) * 100, places=9)
        self.assertAlmostEqual(m.at["A", "r_1g"], (p[-1] / p[-2] - 1) * 100, places=9)

    def test_young_fund_shows_nothing_but_borrows_the_shorter_window_in_the_score(self):
        m, _, _ = metrics(make_panel({"A": walk(1), "Y": walk(2, 100)}), make_funds(["A", "Y"]))
        self.assertTrue(np.isnan(m.at["Y", "raw_r_6a"]) and np.isnan(m.at["Y", "raw_r_1y"]))
        self.assertEqual(m.at["Y", "r_1y"], m.at["Y", "raw_r_3a"])

    def test_short_gap_is_filled_and_does_not_change_the_return(self):
        p = walk(1)
        gap = p.copy()
        gap[-4:-1] = np.nan
        a = metrics(make_panel({"A": p}), make_funds(["A"]))[0]
        b = metrics(make_panel({"A": gap}), make_funds(["A"]))[0]
        self.assertAlmostEqual(a.at["A", "raw_r_1y"], b.at["A", "raw_r_1y"])


class Risk(unittest.TestCase):
    def test_drawdown_is_measured_from_the_peak(self):
        # 100 -> 200 -> 150 -> 180: en büyük düşüş %25; son 3 ayın tepesi 200, bugün 180: %10
        p = np.concatenate([np.linspace(100, 200, 260), np.linspace(200, 150, 21)[1:], np.linspace(150, 180, 21)[1:]])
        m, _, _ = metrics(make_panel({"A": p}), make_funds(["A"]))
        self.assertAlmostEqual(m.at["A", "mdd"], 0.25)
        self.assertAlmostEqual(m.at["A", "dd3m"], 10.0)

    def test_sharpe_and_sortino_use_money_market_return(self):
        ppf = {f"P{k}": 1.002 ** np.arange(300) for k in range(5)}
        p = walk(3)
        funds = make_funds(["A", *ppf], category={c: "Para Piyasası" for c in ppf})
        m, _, rf = metrics(make_panel({"A": p, **ppf}), funds)
        self.assertAlmostEqual(rf, 1.002 ** 252 - 1)   # %65,4: para piyasası fonunun kendi 1 yıllık getirisi (basit toplam: %50,4)
        self.assertAlmostEqual(rf * 100, m.at["P0", "raw_r_1y"])
        r = pd.Series(p).pct_change().iloc[-252:]
        excess = r - 0.002
        self.assertAlmostEqual(m.at["A", "volatility"], r.std() * np.sqrt(252))
        self.assertAlmostEqual(m.at["A", "sharpe"], excess.mean() * 252 / (r.std() * np.sqrt(252)))
        self.assertAlmostEqual(m.at["A", "sortino"], excess.mean() * 252 / (excess[excess < 0].std() * np.sqrt(252)))

    def test_annual_risk_free_rate_is_compounded(self):
        # 100 -> 121: iki gün %10. Uzun seride yalnızca son 252 getiri, kısa seride yıla tamamlanmış hız
        s = lambda *r: pd.Series([np.nan, *r]).bfill()
        self.assertAlmostEqual(scoring.annual_risk_free(s(*[0.0] * 300, 0.10, 0.10)), 0.21)
        self.assertAlmostEqual(scoring.annual_risk_free(s(*[0.05] * 10, *[0.0] * 251, 0.10)), 0.10)
        self.assertAlmostEqual(scoring.annual_risk_free(s(*[0.001] * 126)), 1.001 ** 252 - 1)
        self.assertEqual(scoring.annual_risk_free(s(0.001), const=0.35), 0.35)

    def test_too_few_money_market_funds_fall_back_to_the_fixed_rate(self):
        ppf = {f"P{k}": 1.002 ** np.arange(300) for k in range(4)}
        funds = make_funds(["A", *ppf], category={c: "Para Piyasası" for c in ppf})
        self.assertAlmostEqual(metrics(make_panel({"A": walk(3), **ppf}), funds)[2], config.RISK_FREE_FALLBACK)


class Flow(unittest.TestCase):
    def test_flow_is_share_change_times_price(self):
        n = 300
        sh = np.full(n, 1000.0)
        sh[-30:], sh[-10:], sh[-3:] = 1100, 1050, 1250   # 3 ay içinde +100, 1 ay içinde -50, son haftada +200
        m, _, _ = metrics(make_panel({"A": np.full(n, 2.0)}, shares={"A": sh}), make_funds(["A"]))
        self.assertAlmostEqual(m.at["A", "flow_1w"], 400)
        self.assertAlmostEqual(m.at["A", "flow_1m"], 300)
        self.assertAlmostEqual(m.at["A", "flow_3m"], 500)
        self.assertAlmostEqual(m.at["A", "flow_ratio"], (500 * 0.6 + 300 * 0.3 + 400 * 0.1) / 2500 * 100)
        self.assertAlmostEqual(m.at["A", "flow_3m_ratio"], 20.0)


class Excluded(unittest.TestCase):
    """Skorlanmayan fonlar: her biri nedeniyle listelenir, sağlam fon etkilenmez."""

    def run_(self, code_price=None, shares=None, investors=None, **cols):
        prices = {"OK": walk(1), "X": walk(2) if code_price is None else code_price}
        m, ex, _ = metrics(make_panel(prices, shares, investors), make_funds(["OK", "X"], **cols))
        self.assertIn("OK", m.index)
        return "X" in m.index, next((e["reason"] for e in ex if e["code"] == "X"), None), m

    def test_healthy_fund_is_scored(self):
        self.assertEqual(self.run_()[:2], (True, None))

    def test_price_no_longer_published(self):
        p = walk(2)
        p[-8:] = np.nan
        self.assertEqual(self.run_(p)[:2], (False, "Fiyat yayımlanmıyor"))

    def test_halted_after_a_crash(self):
        p = walk(2)
        p[-20:] *= 0.3
        scored, reason, _ = self.run_(p, trading_active={"X": 0})
        self.assertFalse(scored)
        self.assertIn("İşlemleri durdurulmuş", reason)

    def test_halt_flag_alone_does_not_exclude(self):
        self.assertTrue(self.run_(trading_active={"X": 0})[0])

    def test_frozen_shares_and_investors(self):
        sh, inv = 1e6 + np.arange(300.0), 5000 + np.arange(300.0)
        sh[-10:], inv[-10:] = sh[-11], inv[-11]
        scored, reason, _ = self.run_(shares={"X": sh}, investors={"X": inv})
        self.assertFalse(scored)
        self.assertIn("10 gündür değişmiyor", reason)
        self.assertTrue(self.run_(shares={"X": sh})[0], "yatırımcı sayısı değişiyorsa fon donmuş değildir")

    def test_private_fund_is_only_counted(self):
        scored, reason, m = self.run_(private={"X": True})
        self.assertEqual((scored, reason, m.attrs["private_skipped"]), (False, None, 1))

    def test_minimum_history(self):
        self.assertFalse(self.run_(walk(2, config.MIN_HISTORY_DAYS - 1))[0])
        self.assertTrue(self.run_(walk(2, config.MIN_HISTORY_DAYS))[0])


def table(n=20, category="Hisse Senedi", seed=0) -> pd.DataFrame:
    """compute_metrics çıktısı yerine: hiçbir ceza ve bayrak doğurmayan sıradan bir kategori."""
    rng = np.random.default_rng(seed)
    spread = lambda lo, hi: rng.permutation(np.linspace(lo, hi, n))
    idx = [f"{category[:1]}{k:02d}" for k in range(n)]
    m = pd.DataFrame({
        "category": category, "r_1a": spread(1, 5), "r_3a": spread(5, 15), "r_6a": spread(10, 30), "r_1y": spread(30, 60),
        "sharpe": spread(0, 2), "sortino": spread(0, 3), "mdd": spread(0.05, 0.2), "smoothness": spread(-0.1, 0.1),
        "aum_growth_1m": spread(-3, 3), "flow_3m_ratio": spread(-3, 3), "flow_ratio": 0.0, "flow_1m_ratio": 0.0,
        "investor_growth_1m": 1.0, "fee": spread(1, 3), "aum": spread(2e8, 9e8), "investors": 1500.0, "confidence": 50.0,
        "dd3m": 2.0, "cvar5": -2.0, "history_days": 800,
    }, index=idx)
    m["raw_r_1y"], m["raw_r_6a"] = m["r_1y"], m["r_6a"]
    return m


BEST = {"r_1a": 6, "r_3a": 16, "r_6a": 31, "r_1y": 61, "sharpe": 3, "sortino": 4, "mdd": 0.01, "smoothness": -0.2,
        "aum_growth_1m": 4, "flow_3m_ratio": 4, "fee": 0.5, "aum": 1e9}


def with_best(n=40, **change) -> pd.DataFrame:
    """Her ölçüde birinci olan bir fon ("BEST") içeren kategori."""
    m = table(n)
    row = {**m.iloc[0].to_dict(), **BEST, **change}
    row.setdefault("raw_r_1y", row["r_1y"])
    m.loc["BEST"] = {**row, "raw_r_1y": change.get("raw_r_1y", row["r_1y"]), "raw_r_6a": row["r_6a"]}
    return m


def good_months(m, months=2):
    return [pd.Series("A", index=m.index)] * months


class Score(unittest.TestCase):
    def test_weights_sum_to_one(self):
        for w in (config.COMPONENT_WEIGHTS.values(), config.INVESTOR_METRICS.values(),
                  [x for _, x in config.PERFORMANCE_WINDOWS.values()], [x for x, _ in config.RISK_METRICS.values()]):
            self.assertAlmostEqual(sum(w), 1.0)

    def test_percentile_and_missing_values(self):
        got = scoring._pct_rank(pd.Series([10.0, 30.0, np.nan, 20.0]))
        self.assertEqual(list(got), [25.0, 100.0, 62.5, 62.5])   # eksik değer ortanca (20) sayılır
        self.assertEqual(list(scoring._pct_rank(pd.Series([np.nan, None]))), [50.0, 50.0])

    def test_best_everywhere_gets_full_points(self):
        s = scoring.score_funds(with_best())
        self.assertEqual(s.index[0], "BEST")
        for part in ("performance", "risk", "investor", "cost", "portfolio"):
            self.assertAlmostEqual(s.at["BEST", f"s_{part}"], 100.0, msg=part)

    def test_total_is_the_weighted_sum_minus_penalties(self):
        m = table()
        m.loc["H03", ["investors", "flow_ratio", "confidence", "dd3m"]] = [450, -12, 80, 13]
        s = scoring.score_funds(m, founder_flag=pd.Series({"H03": True}))
        r = s.loc["H03"]
        parts = sum(r[f"s_{k}"] * w for k, w in config.COMPONENT_WEIGHTS.items())
        # yatırımcı < 500: 10 puan; çıkış -%12: 3/2; güven 80: +3; 500 altı yatırımcı: -3; kurucu 10; sert düşüş 3
        self.assertAlmostEqual(r["score"], parts - 10 - 1.5 + 3 - 3 - 10 - 3)

    def test_improving_one_measure_never_lowers_the_score(self):
        better = {"r_1a": 1, "r_3a": 1, "r_6a": 1, "r_1y": 1, "sharpe": 1, "sortino": 1, "mdd": -1, "smoothness": -1,
                  "aum_growth_1m": 1, "flow_3m_ratio": 1, "fee": -1, "aum": 1, "investors": 1, "flow_ratio": 1, "confidence": 1}
        m = table(seed=4)
        base = scoring.score_funds(m)["score"]
        for col, sign in better.items():
            for code in m.index[:3]:
                x = m.copy()
                x.loc[code, col] += sign * abs(x.at[code, col] or 1) * 0.3
                self.assertGreaterEqual(scoring.score_funds(x).at[code, "score"], base[code] - 1e-9, f"{col} {code}")

    def test_categories_do_not_affect_each_other(self):
        a, b = table(20), table(12, "Karma", seed=7)
        alone = scoring.score_funds(a)
        b[["r_1y", "raw_r_1y", "cvar5", "dd3m"]] *= 5
        both = scoring.score_funds(pd.concat([a, b]))
        for col in ("score", "rank", "percentile", "base_grade"):
            pd.testing.assert_series_equal(alone[col].sort_index(), both.loc[a.index, col].sort_index())

    def test_order_of_funds_does_not_matter(self):
        m = table()
        a, b = scoring.score_funds(m), scoring.score_funds(m.iloc[::-1])
        pd.testing.assert_series_equal(a["score"].sort_index(), b["score"].sort_index())

    def test_missing_fees_are_neutral(self):
        s = scoring.score_funds(table().assign(fee=np.nan))
        self.assertTrue((s["s_cost"] == 50).all())
        self.assertTrue(s["score"].notna().all())


class Penalties(unittest.TestCase):
    def test_limits(self):
        for f, cases in ((scoring.investor_penalty, {99: 15, 100: 10, 499: 10, 500: 5, 999: 5, 1000: 0, np.nan: 5}),
                         (scoring.outflow_penalty, {-31: 8, -30: 5, -20: 3, -10: 1, -5: 0, 3: 0, np.nan: 0}),
                         (scoring.stability_adjustment, {99: -5, 100: -3, 500: -1, 1000: 0, 2000: 1, 5000: 2, 10000: 3, np.nan: 0})):
            for value, points in cases.items():
                self.assertEqual(f(value), points, f"{f.__name__}({value})")

    def test_anomaly(self):
        flat = table(21)["r_1y"]
        iqr = flat.quantile(0.75) - flat.quantile(0.25)
        def pen(z, size=21, **cols):
            g = pd.DataFrame({"r_1y": np.linspace(30, 60, size)})
            g.loc[size] = g["r_1y"].median() + z * iqr
            return scoring.anomaly_penalty(g.assign(**cols)).iloc[-1]
        self.assertEqual(pen(2), 0)
        self.assertGreater(pen(5), 0)
        self.assertLess(pen(5), pen(7))
        self.assertEqual(pen(50), config.ANOMALY_MAX_PENALTY)
        self.assertEqual(pen(50, size=config.MIN_CATEGORY_SIZE - 2), 0)   # küçük kategoride ölçülmez

    def test_young_fund_jump_is_compared_with_six_month_returns(self):
        # 6 aylık %40: diğerlerinin 1 yıllığının (%30-60) ortasında ama 6 aylıklarının (%10-30) belirgin üstünde
        g = table(30)
        g.loc["YENI"] = {**g.iloc[0].to_dict(), "r_6a": 80.0, "raw_r_6a": 80.0, "r_1y": 80.0, "raw_r_1y": np.nan}
        old = g.copy()
        old.loc["YENI", "raw_r_1y"] = 80.0
        self.assertGreater(scoring.anomaly_penalty(g)["YENI"], 0)
        self.assertEqual(scoring.anomaly_penalty(old)["YENI"], 0)


class Grades(unittest.TestCase):
    def test_bands(self):
        for value, grade in ((100, "A+"), (90.1, "A+"), (90, "A"), (67.5, "B"), (32.5, "C"), (10, "D"), (1, "D")):
            self.assertEqual(scoring.rating(value, 0, 20)[0], grade, value)
        for score, grade in ((86, "A+"), (85, "A"), (75, "B"), (65, "C"), (55, "D")):   # küçük kategori: sabit eşik
            self.assertEqual(scoring.rating(100, score, config.MIN_CATEGORY_SIZE - 1)[0], grade, score)

    def grade(self, months=2, founder=False, qualified=0, concentration=None, prev=None, **change):
        m = with_best(**change)
        s = scoring.score_funds(m, founder_flag=pd.Series({"BEST": founder}), prev_grades=good_months(m, months) if prev is None else prev,
                                qualified=pd.Series({"BEST": qualified}), concentration=concentration)
        self.assertEqual(s.at["BEST", "base_grade"], "A+")
        self.assertEqual(s.at["BEST", "signal"], scoring.GRADE_SIGNAL[s.at["BEST", "grade"]])
        return s.at["BEST", "grade"]

    def test_all_conditions_met(self):
        self.assertEqual(self.grade(), "A+")

    def test_each_missing_condition_blocks_the_top_grade(self):
        for change in ({"investors": 999}, {"aum": 99e6}, {"flow_1m_ratio": 31.0}, {"cvar5": -9.0}, {"months": 1}, {"months": 0}):
            self.assertEqual(self.grade(**change), "A", change)

    def test_streak_needs_both_months(self):
        m = with_best()
        good, bad = pd.Series("A", index=m.index), pd.Series("B", index=m.index)
        self.assertEqual(self.grade(prev=[bad, good, good]), "A+")   # yalnızca son iki ay sayılır
        self.assertEqual(self.grade(prev=[good, good, bad]), "A")
        self.assertEqual(self.grade(prev=[good, good.drop("BEST")]), "A")

    def test_funds_that_cannot_be_recommended_stop_at_b(self):
        for change in ({"founder": True}, {"qualified": 1}, {"history_days": 251}):
            self.assertEqual(self.grade(**change), "B", change)

    def test_concentration(self):
        kap = lambda **x: pd.DataFrame([{"max_w": 10.0, "top3": 25.0, "coverage": 1.0, **x}], index=["BEST"])
        self.assertEqual(self.grade(concentration=kap()), "A+")
        self.assertEqual(self.grade(concentration=kap(max_w=20.1)), "B")
        self.assertEqual(self.grade(concentration=kap(top3=45.1)), "B")
        self.assertEqual(self.grade(concentration=kap(max_w=60.0, coverage=0.5)), "A+")   # rapor eksik okunmuş: karar yok

    def test_closed_founder_gets_d_from_the_decision_day(self):
        """Kapatılan kurucunun fonu D / UZAK DUR olur; puanı, sırası ve öteki fonlar kurucu cezasındakiyle aynı kalır."""
        m = with_best()
        capped = scoring.score_funds(m, founder_flag=pd.Series({"BEST": True, "H05": True}), prev_grades=good_months(m))
        closed = scoring.score_funds(m, founder_flag=pd.Series({"H05": True}), closed_flag=pd.Series({"BEST": True}), prev_grades=good_months(m))
        self.assertEqual(tuple(capped.loc["BEST", ["grade", "signal"]]), ("B", "İZLE"))
        self.assertEqual(tuple(closed.loc["BEST", ["grade", "signal"]]), ("D", "UZAK DUR"))
        self.assertEqual((closed.at["BEST", "founder_risk"], closed.at["BEST", "p_founder"]), (True, config.FOUNDER_RISK["penalty"]))
        self.assertEqual(list(closed.index[closed["founder_closed"]]), ["BEST"])   # iki neden ayrı kalır
        same = ["score", "rank", "percentile", "overall_rank", "base_grade", "p_founder", "sb_streak"]
        pd.testing.assert_frame_equal(capped[same], closed[same])
        rest = closed.index != "BEST"
        pd.testing.assert_frame_equal(capped.loc[rest, ["grade", "signal"]], closed.loc[rest, ["grade", "signal"]])
        self.assertEqual(scoring.score_funds(m, closed_flag=pd.Series({"BEST": True})).at["BEST", "grade"], "D")

    def test_caps_never_raise_a_grade(self):
        m = table(40)
        plain = scoring.score_funds(m, prev_grades=good_months(m))["grade"]
        s = scoring.score_funds(m, prev_grades=good_months(m), qualified=pd.Series(1, index=m.index))["grade"]
        order = scoring.GRADE_ORDER.index
        self.assertTrue(all(order(s[c]) >= max(order(plain[c]), order("B")) for c in m.index))


class ClosedFounderOverTime(unittest.TestCase):
    """Kapatma kararı geriye yürümez: D notu ve bozulan süreklilik yalnızca karar gününden sonradır."""

    @classmethod
    def setUpClass(cls):
        codes = [f"F{k:02d}" for k in range(12)]
        cls.panel = make_panel({c: walk(k, 420) for k, c in enumerate(codes)})
        cls.funds = make_funds(codes, qualified=0, founder={"F00": "KAPANAN  PORTFÖY", "F01": "KAPANAN PORTFÖY"})
        cls.days = cls.panel["price"].index
        ends = [i for i in scoring.month_ends(cls.days) if i >= 300]
        cls.i = ends[1]
        cls.since = {"KAPANAN PORTFÖY": {"since": cls.days[cls.i].strftime("%Y-%m-%d"), "why": "deneme"}}

    def grades(self):
        got = backtest.run(self.panel, self.funds)["_baskets"]
        return {b["signal"]: b["scores"] for b in got}

    def test_backtest_and_streak(self):
        free = self.grades()
        with mock.patch.dict(config.CLOSED_FOUNDERS, self.since):
            got = self.grades()
            base = {i: scoring.base_grades_at(self.panel, self.funds, i) for i in (self.i - 1, self.i)}
        for i, s in got.items():
            if i < self.i:
                pd.testing.assert_frame_equal(s, free[i])
                continue
            self.assertEqual(list(s.loc[["F00", "F01"], "grade"]), ["D", "D"])
            self.assertTrue(s.loc[["F00", "F01"], "founder_risk"].all())
        self.assertGreater(sum(i >= self.i for i in got), 1)
        self.assertEqual(list(base[self.i][["F00", "F01"]]), ["D", "D"])
        plain = scoring.base_grades_at(self.panel, self.funds, self.i - 1)
        pd.testing.assert_series_equal(base[self.i - 1], plain)

    def test_daily_scores(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.executescript(db.SCHEMA)
        conn.executescript(kap.SCHEMA)
        p, sh = self.panel["price"].round(6), self.panel["shares"]
        for c in p:
            founder = "KAPANAN PORTFÖY" if c in ("F00", "F01") else "DİĞER PORTFÖY"
            conn.execute("INSERT INTO funds (code, name, category) VALUES (?, ?, 'Hisse Senedi')", (c, f"{founder} HİSSE FONU"))
            conn.executemany("INSERT INTO prices VALUES (?, ?, ?, ?, ?, ?)",
                             [(d.strftime("%Y-%m-%d"), c, a, b, 5000 + i, a * b) for i, (d, a, b) in enumerate(zip(self.days, p[c], sh[c]))])
        with contextlib.redirect_stdout(io.StringIO()):
            before = scoring.run(conn)["scored"]
            with mock.patch.dict(config.CLOSED_FOUNDERS, self.since):
                res = scoring.run(conn)
        s = res["scored"]
        self.assertEqual({tuple(x) for x in s.loc[["F00", "F01"], ["grade", "signal"]].to_numpy()}, {("D", "UZAK DUR")})
        self.assertEqual(sorted(res["founder_warnings"]["closed"]), ["KAPANAN PORTFÖY"])
        self.assertFalse(s.loc[["F00", "F01"], "sb_streak"].any())
        self.assertFalse(before["founder_risk"].any())
        stored = dict(conn.execute("SELECT code, signal FROM scores"))
        self.assertEqual((stored["F00"], stored["F01"]), ("UZAK DUR", "UZAK DUR"))


class FounderRisk(unittest.TestCase):
    def run_(self, bad, total):
        codes = [f"F{k}" for k in range(total)]
        funds = make_funds(codes)
        return scoring.founder_risk(funds, codes[bad:], [{"code": c} for c in codes[:bad]])

    def test_needs_both_count_and_share(self):
        self.assertEqual(self.run_(3, 10), {"X PORTFÖY": {"problem": 3, "total": 10}})
        self.assertEqual(self.run_(2, 4), {})     # 3 fondan az
        self.assertEqual(self.run_(3, 11), {})    # %30'dan az

    def test_founder_name(self):
        for name, want in (("PARDUS PORTFÖY İKİNCİ HİSSE FONU", "PARDUS PORTFÖY"), ("Ak Portfoy Para Piyasası", "AK PORTFÖY"),
                           ("ABC PYŞ DEĞİŞKEN FON", "ABC PORTFÖY"), (None, "")):
            self.assertEqual(scoring.founder_of(name), want)


class Months(unittest.TestCase):
    def test_running_month_is_left_out(self):
        days = pd.bdate_range("2026-01-01", "2026-04-15")
        self.assertEqual([days[i].strftime("%m-%d") for i in scoring.month_ends(days)], ["01-30", "02-27", "03-31"])


class PriceRepairs(unittest.TestCase):
    """Pay bölünmesi, yapısal kırılma ve kâr payı: veritabanından load_panel ile okunur."""

    N = 120

    def load(self, name="X HİSSE FONU", price=None, shares=None):
        n = self.N
        conn = sqlite3.connect(":memory:")
        conn.executescript(db.SCHEMA)
        days = pd.bdate_range("2026-01-05", periods=n).strftime("%Y-%m-%d")
        price = np.full(n, 10.0) if price is None else price
        shares = np.full(n, 1e6) if shares is None else shares
        for k in range(6):
            p, sh, title = (price, shares, name) if k == 0 else (1 + 0.001 * np.arange(n), np.full(n, 1e6), "DİĞER HİSSE FONU")
            code = "X" if k == 0 else f"D{k}"
            conn.execute("INSERT INTO funds (code, name, category) VALUES (?, ?, 'Hisse Senedi')", (code, title))
            conn.executemany("INSERT INTO prices VALUES (?, ?, ?, ?, 5000, ?)",   # NaN fiyat: o gün yayımlanmamış, satırı yok
                             [(d, code, float(a), float(b), float(a * b)) for d, a, b in zip(days, p, sh) if not np.isnan(a)])
        self.addCleanup(conn.close)
        return scoring.load_panel(conn)

    def test_split_is_not_a_loss(self):
        price, sh = np.full(self.N, 1000.0), np.full(self.N, 1e3)
        price[80:], sh[80:] = 0.101, 1e7                      # 10.000'e bölünme ve aynı gün %1 artış
        p = self.load(price=price, shares=sh)
        self.assertEqual([(e["code"], e["factor"]) for e in p["splits"]], [("X", 10000)])
        self.assertAlmostEqual(p["price"]["X"].iloc[80] / p["price"]["X"].iloc[79] - 1, 0.01)
        self.assertAlmostEqual(p["shares"]["X"].iloc[79], 1e7)   # eski pay adedi de çevrilir: sahte para girişi oluşmaz

    def reverse_split(self, ratio, gap=0, growth=1.0):
        """80. günde `ratio` paya 1 birleşme: fiyat x ratio, pay / ratio, büyüklük aynı. Her gün 50 pay (yeni pay cinsinden) girer."""
        after = np.arange(self.N) >= 80
        old = 2.0 * np.where(after, growth, 1.0)
        price, sh = np.where(after, old * ratio, old), (1e6 + 50.0 * np.arange(self.N)) * np.where(after, 1.0, ratio)
        price[80 - gap:80] = np.nan
        return self.load(price=price, shares=sh)

    def test_reverse_split_is_neither_a_gain_nor_an_outflow(self):
        for ratio, gap in ((10, 0), (100, 0), (100, 3), (25, 0)):   # 25: 10'un kuvveti değil
            p = self.reverse_split(ratio, gap)
            self.assertEqual([(e["code"], "kind" in e) for e in p["splits"]], [("X", False)], (ratio, gap))
            self.assertAlmostEqual(p["splits"][0]["factor"], 1 / ratio, places=4)
            price, sh = p["price"]["X"].dropna(), p["shares"]["X"].dropna()
            self.assertTrue(np.allclose(price, 2.0 * ratio), (ratio, gap))
            self.assertAlmostEqual(sh.iloc[0] / 1e6, 1.0, places=3)
            m = metrics(p, scoring_funds("X HİSSE FONU"))[0]
            want = p["shares"]["X"].ffill().diff().iloc[-63:].sum() * 2.0 * ratio   # yalnızca gerçekten giren para
            self.assertAlmostEqual(m.at["X", "flow_3m"] / want, 1.0, places=2, msg=(ratio, gap))
            self.assertGreater(m.at["X", "flow_ratio"], 0)
            self.assertEqual(scoring.outflow_penalty(m.at["X", "flow_ratio"]), 0)

    def test_reverse_split_keeps_the_return_of_the_day(self):
        p = self.reverse_split(10, growth=1.02)["price"]["X"]
        self.assertAlmostEqual(p.iloc[80] / p.iloc[79] - 1, 0.02)

    def test_reverse_split_of_a_rounded_price(self):
        """MT8, Aralık 2026: fiyat 0,000001'e yuvarlanmış; oran fiyattan 193, pay adedinden 531 görünür. Büyüklük aynı: para çıkmadı."""
        price, sh = np.full(self.N, 1e-6), np.full(self.N, 5.31e9)
        price[80:], sh[80:] = 0.000193, 1e7
        size = np.where(np.arange(self.N) < 80, 1930.0, 0.000193 * 1e7)
        days = pd.bdate_range("2026-01-05", periods=self.N)
        panel = {k: pd.DataFrame({"X": v}, index=days) for k, v in (("price", price), ("shares", sh), ("size", size), ("flow_price", price.copy()))}
        events = scoring.adjust_splits(panel)
        self.assertEqual([(e["factor"], "kind" in e) for e in events], [(0.001883, False)])
        self.assertAlmostEqual(panel["price"]["X"].iloc[80] / panel["price"]["X"].iloc[79], 1.0)
        self.assertAlmostEqual((panel["shares"]["X"].diff() * panel["flow_price"]["X"]).abs().max(), 0.0, places=6)

    def test_split_after_days_without_a_price(self):
        for gap in (1, 4):
            price, sh = np.full(self.N, 1000.0), np.full(self.N, 1e3)
            price[80:], sh[80:] = 0.101, 1e7
            price[80 - gap:80] = np.nan
            p = self.load(price=price, shares=sh)
            self.assertEqual([(e["code"], e["factor"]) for e in p["splits"]], [("X", 10000)], gap)
            self.assertAlmostEqual(p["price"]["X"].iloc[80] / p["price"]["X"].iloc[79 - gap] - 1, 0.01)
            self.assertAlmostEqual(p["price"]["X"].iloc[0], 0.1)
            self.assertAlmostEqual(p["shares"]["X"].iloc[79 - gap], 1e7)

    def test_two_splits_and_a_gap(self):
        """İkinci olay, birincinin düzelttiği günlere değil arada kalan güne göre ölçülür; ikisi de eski fiyatlara uygulanır."""
        day = np.arange(self.N)
        price = np.select([day < 40, day < 80], [1000.0, 10.0], 100.0)       # önce 1'e 100 bölünme, sonra 10'a 1 birleşme
        sh = np.select([day < 40, day < 80], [1e3, 1e5], 1e4)
        price[[38, 39, 78, 79]] = np.nan
        p = self.load(price=price, shares=sh)
        self.assertEqual([e["factor"] for e in p["splits"]], [100, 0.1])
        for col, value in (("price", 100.0), ("flow_price", 100.0), ("shares", 1e4)):
            self.assertTrue(np.allclose(p[col]["X"].dropna(), value), col)

    def test_price_of_an_empty_fund_is_not_a_crash(self):
        """KPS, Ocak 2026: bütün paylar satılınca fiyat 43 yerine 1, pay adedi 0,01 yazıldı; fon aylar sonra 47,7'den sürdü."""
        price, sh = np.linspace(40.0, 48.0, self.N), np.full(self.N, 1e6)
        want = price.copy()
        for at, dummy, units in ((slice(60, 63), 1.0, 0.01), (slice(80, 81), 0.01, 1.0)):
            price[at], sh[at], want[at] = dummy, units, np.nan
        p = self.load(price=price, shares=sh)
        for col in ("price", "flow_price"):
            np.testing.assert_allclose(p[col]["X"], want)
        for col in ("shares", "size", "investors"):
            self.assertEqual(p[col]["X"].isna().tolist(), np.isnan(want).tolist(), col)
        self.assertEqual((p["splits"], p["suspects"]), ([], []))
        m = metrics(p, scoring_funds("X HİSSE FONU"))[0].loc["X"]
        self.assertEqual(m["mdd"], 0)
        self.assertGreater(m["cvar5"], 0)
        self.assertAlmostEqual(m["flow_3m"], 0)             # çıkıp geri giren pay yok

    def test_few_or_missing_shares_do_not_hide_a_price(self):
        price, sh = np.full(self.N, 10.0), np.full(self.N, 1e6)
        price[80:], sh[80:] = 2.0, 2.0                        # neredeyse boş fonun kaybı gerçektir
        self.assertAlmostEqual(self.load(price=price, shares=sh)["price"]["X"].iloc[-1], 2.0)
        for missing in (0.0, np.nan):                         # pay adedi yazılmamış, fiyat doğru (NBH, 05.03.2026)
            price, sh = np.linspace(10, 11, self.N), np.full(self.N, 1e6)
            sh[80] = missing
            self.assertAlmostEqual(self.load(price=price, shares=sh)["price"]["X"].iloc[80], price[80])

    def test_real_crash_stays_a_loss(self):
        price = np.full(self.N, 10.0)
        price[80:] = 1.0                                      # pay adedi aynı: bölünme değil
        p = self.load(price=price)
        self.assertEqual(p["splits"], [])
        self.assertAlmostEqual(p["price"]["X"].iloc[-1] / p["price"]["X"].iloc[0], 0.1)

    def test_structural_break_is_not_a_gain(self):
        price, sh = np.full(self.N, 1.0), np.full(self.N, 1e6)
        price[80:], sh[80:] = 30.0, 1e3                       # fon boşalmış, fiyat 30 kat
        p = self.load(price=price, shares=sh)
        self.assertEqual([e["kind"] for e in p["splits"]], ["kırılma"])
        self.assertAlmostEqual(p["price"]["X"].iloc[-1] / p["price"]["X"].iloc[0], 1.0)

    def test_break_is_still_a_break_with_a_round_ratio_or_after_a_gap(self):
        """Fiyat tam 100 kat, ama pay adedi 10.000'de bire indi: büyüklük %99 eridi, birleşme değildir; para gerçekten çıkmıştır."""
        for gap in (0, 3):
            price, sh = np.full(self.N, 1.0), np.full(self.N, 1e8)
            price[80:], sh[80:] = 100.0, 1e4 + np.arange(self.N - 80)
            price[80 - gap:80] = np.nan
            p = self.load(price=price, shares=sh)
            self.assertEqual([(e["kind"], e["factor"]) for e in p["splits"]], [("kırılma", 0.01)], gap)
            self.assertAlmostEqual(p["price"]["X"].iloc[-1] / p["price"]["X"].iloc[0], 1.0)
            self.assertEqual(p["shares"]["X"].iloc[0], 1e8)
            self.assertEqual(p["flow_price"]["X"].iloc[0], 1.0)
            self.assertEqual(metrics(p, scoring_funds("X HİSSE FONU"))[0].at["X", "flow_ratio"], -100)

    def drops(self, days, size=0.05):
        price = np.full(self.N, 10.0)
        for d in days:
            price[d:] *= 1 - size
        return price

    def test_distribution_is_added_back(self):
        p = self.load(name="X KAR PAYI ÖDEYEN HİSSE FONU", price=self.drops([80]))
        self.assertEqual(len(p["distributions"]), 1)
        self.assertAlmostEqual(p["distributions"][0]["pct"], 5.1, delta=0.1)   # kategori o gün ~%0,1 arttı
        self.assertAlmostEqual(p["price"]["X"].iloc[-1] / p["price"]["X"].iloc[0], 1.0, places=2)

    def test_flow_uses_the_price_really_paid(self):
        """Kâr payı, kırılma ve bölünme düzeltmesi son 3 ayın net akışını (₺) değiştirmez."""
        n = self.N
        grow, after = 1e6 + 50.0 * np.arange(n), np.arange(n) >= 80
        cases = {"kâr payı": ("X KAR PAYI ÖDEYEN HİSSE FONU", self.drops([80]), grow, "distributions"),
                 "bölünme": ("X HİSSE FONU", np.where(after, 0.01, 10.0), np.where(after, grow * 1000, grow), "splits"),
                 "kırılma": ("X HİSSE FONU", np.where(after, 300.0, 10.0), np.where(after, grow / 1000, grow), "splits")}
        for label, (name, price, sh, kind) in cases.items():
            p = self.load(name=name, price=price, shares=sh)
            self.assertEqual(len(p[kind]), 1, label)
            paid = np.diff(sh) * price[1:]                       # her gün: pay adedi değişimi x o günün yayımlanan fiyatı
            if label == "bölünme":
                paid[79] = 50.0 * price[79]                      # bölünme günü: pay 1000 katına çıkar, giren para yalnızca 50 pay
            m = metrics(p, scoring_funds(name))[0]
            self.assertAlmostEqual(m.at["X", "flow_3m"] / paid[-63:].sum(), 1.0, places=6, msg=label)

    def test_drops_that_are_not_distributions(self):
        name = "X KAR PAYI ÖDEYEN HİSSE FONU"
        for label, kw in {"adı dağıtım fonu değil": {"price": self.drops([80])},
                          "çöküş olabilir": {"name": name, "price": self.drops([80], 0.3)},
                          "çok sık": {"name": name, "price": self.drops([20, 40, 60, 80, 100])},
                          "pay adedi değişti": {"name": name, "price": self.drops([80]),
                                                "shares": np.where(np.arange(self.N) < 80, 1e6, 0.9e6)}}.items():
            self.assertEqual(self.load(**kw)["distributions"], [], label)


if __name__ == "__main__":
    unittest.main()

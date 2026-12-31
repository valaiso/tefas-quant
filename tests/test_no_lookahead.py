"""Geleceğe bakış denetimi: geçmiş testlerde bir günün kararı yalnızca o güne kadarki veriye bağlı olmalı.

Yöntem: aynı geçmişe iki ayrı gelecek eklenir. İkincisinde fiyatlar, büyüklük ve kıyaslar bambaşka bir yola girer, fonların bir
kısmı kapanır, veri daha erken biter. Kesim gününe kadarki notlar, sepetler ve test sonuçları birebir aynı çıkmalıdır.
Yeni bir kural sonradan bilinen bir bilgiyi kullanırsa bu testler düşer. Fon tablosu (kategori, ücret, stopaj) bugünkü
değerdir ve bilinen sınırdır (bkz. backtest.py); burada denetlenmez.
"""
import sqlite3
import unittest
from unittest import mock

import numpy as np
import pandas as pd

import tests  # noqa: F401  (yol ayarı)
from quant import backtest, benchmarks, bes, config, db, model, robust, scoring, simulation

DAYS = pd.bdate_range(model.TEST_START, "2024-08-02")   # ilk fon sepeti Kasım 2023
CUT = DAYS.get_loc("2024-06-28")                        # fon ve BES sepetlerinin birlikte kurulduğu ay sonu: sonrası "gelecek"
CUT_DAY = "2024-06-28"
FIRST_SIGNAL = {"fon": 440, "bes": 400}                 # daha eski ay sonları denetlenmez (süre için)

# (ad, kategori, fon sayısı, yıllık getiri aralığı, günlük oynaklık)
FUND_KINDS = [
    ("PARA PİYASASI FONU", "Para Piyasası", 6, (0.38, 0.56), 0.0002),
    ("ALTIN FONU", "Kıymetli Madenler", 6, (0.45, 0.75), 0.009),
    ("YABANCI HİSSE SENEDİ FONU", "Hisse Senedi", 6, (0.45, 0.85), 0.011),
    ("HİSSE SENEDİ FONU", "Hisse Senedi", 6, (0.30, 0.90), 0.014),
    ("DEĞİŞKEN FON", "Değişken", 8, (0.35, 0.90), 0.008),
    ("BORÇLANMA ARAÇLARI FONU", "Borçlanma Araçları", 6, (0.35, 0.70), 0.002),
]
FOUNDERS = ["AK PORTFÖY", "DENİZ PORTFÖY", "İŞ PORTFÖY", "ATA PORTFÖY", "GARANTİ PORTFÖY", "ŞEKER PORTFÖY"]
BES_KINDS = [
    ("PARA PİYASASI EMEKLİLİK YATIRIM FONU", 5, (0.44, 0.50), 0.0002),
    ("ALTIN KATILIM EMEKLİLİK YATIRIM FONU", 6, (0.45, 0.75), 0.009),
    ("HİSSE SENEDİ EMEKLİLİK YATIRIM FONU", 7, (0.30, 0.90), 0.014),
    ("TEKNOLOJİ SEKTÖRÜ DEĞİŞKEN EMEKLİLİK YATIRIM FONU", 5, (0.45, 0.85), 0.011),
    ("DEĞİŞKEN EMEKLİLİK YATIRIM FONU", 7, (0.35, 0.90), 0.008),
    ("BORÇLANMA ARAÇLARI EMEKLİLİK YATIRIM FONU", 6, (0.35, 0.70), 0.002),
]
COMPANIES = ["ANADOLU HAYAT EMEKLİLİK A.Ş.", "AGESA HAYAT VE EMEKLİLİK A.Ş.", "GARANTİ EMEKLİLİK VE HAYAT A.Ş.",
             "QNB SAĞLIK HAYAT", "KATILIM EMEKLİLİK", "BEREKET EMEKLİLİK", "AXA HAYAT VE EMEKLİLİK"]


def market(specs, seed) -> dict:
    """specs: [(kod, yıllık getiri aralığı, oynaklık), ...]. Getiri hızı 4 ayda bir değişir: liderler ve sepetler de değişsin."""
    rng = np.random.default_rng(seed)
    n, cols = len(DAYS), {}
    for code, (lo, hi), vol in specs:
        rate = np.repeat(rng.uniform(lo, hi, n // 84 + 1), 84)[:n]
        cols[code] = 5 * np.exp(np.cumsum(np.log1p(rate) / 252 + rng.normal(0, vol, n)))
    price = pd.DataFrame(cols, index=DAYS)
    move = lambda start, sd: start * np.exp(np.cumsum(rng.normal(0, sd, price.shape), axis=0))
    shares = pd.DataFrame(move(rng.uniform(5e7, 2e8, len(cols)), 0.004), index=DAYS, columns=price.columns)
    investors = pd.DataFrame(move(rng.uniform(4e3, 4e4, len(cols)), 0.002), index=DAYS, columns=price.columns).round()
    return {"price": price, "shares": shares, "investors": investors, "size": price * shares}


def other_future(panel: dict, i: int) -> dict:
    """i. günden sonrası bambaşka: sıralama tersine döner, para ve yatırımcı oynar, her üç fondan biri kapanır, veri erken biter."""
    out = {k: v.iloc[: i + 15].copy() for k, v in panel.items()}
    price = out["price"]
    n = len(price) - i - 1
    rng = np.random.default_rng(99)
    past = np.log(price.iloc[i] / price.iloc[i - 252])
    path = rng.normal(0, 0.03, (n, price.shape[1])) - past.to_numpy() / 100
    price.iloc[i + 1:] = price.iloc[i].to_numpy() * np.exp(np.cumsum(path, axis=0))
    out["shares"].iloc[i + 1:] *= rng.uniform(0.05, 3, price.shape[1])
    out["investors"].iloc[i + 1:] *= rng.uniform(0.1, 3, price.shape[1])
    out["size"].iloc[i + 1:] = (price * out["shares"]).iloc[i + 1:]
    for frame in out.values():
        frame.iloc[i + 5:, ::3] = np.nan
    return out


def recent_month_ends(first: int):
    """Yalnızca `first` satırından sonraki ay sonlarını denetler; testin süresini kısaltır, kuralları değiştirmez."""
    every = scoring.month_ends
    return mock.patch.object(scoring, "month_ends", lambda index: [i for i in every(index) if i >= first])


def bench_for(price: pd.DataFrame, category: pd.Series, wild: bool) -> pd.DataFrame:
    rng, n = np.random.default_rng(5), len(DAYS)
    b = pd.DataFrame({"gold": 100 * np.exp(np.cumsum(rng.normal(0.0018, 0.009, n))),
                      "usd": 20 * np.exp(np.cumsum(rng.normal(0.0012, 0.004, n))),
                      "tufe": 100 * 1.45 ** (np.arange(n) // 21 / 12)}, index=DAYS)
    if wild:
        b.iloc[CUT + 1:] *= [0.3, 5.0, 4.0]
    b = b.loc[price.index]
    b["ppf"] = benchmarks.ppf_index(price, category)
    return b


def scored_today(baskets: list[dict], funds: pd.DataFrame) -> pd.DataFrame:
    """Günün skor tablosu: model yalnızca bugünkü sepetin uyarı notları için kullanır, seçim için değil."""
    return baskets[-1]["scores"].join(funds[["founder"]])


def past(rows):
    """Kesim gününe kadarki kayıtlar (date alanına göre)."""
    return [r for r in rows if r["date"] <= CUT_DAY]


def past_values(dates, values):
    return {d: v for d, v in zip(dates, values) if d <= CUT_DAY}


class Funds(unittest.TestCase):
    """A+ testi, A+ simülasyonu ve Güvenli / Dengeli / Atak."""

    @classmethod
    def setUpClass(cls):
        rows, specs = {}, []
        for title, cat, count, rates, vol in FUND_KINDS:
            for k in range(count):
                code = f"{title[:2]}{len(rows):02d}"
                founder = FOUNDERS[k % len(FOUNDERS)]
                rows[code] = {"name": f"{founder} {title}", "category": cat, "founder": founder, "fee": 1 + 0.25 * k,
                              "stopaj": 0.0 if title.startswith("HİSSE") else 17.5, "trading_active": np.nan, "private": False, "qualified": 0}
                specs.append((code, rates, vol))
        cls.funds = pd.DataFrame(rows).T
        cls.panel = market(specs, seed=8)
        with recent_month_ends(FIRST_SIGNAL["fon"]):
            cls.real, cls.other = (cls.run_all(p, wild) for p, wild in ((cls.panel, False), (other_future(cls.panel, CUT), True)))

    @classmethod
    def run_all(cls, panel, wild):
        bench = bench_for(panel["price"], cls.funds["category"], wild)
        # Kesimden sonra kurucular sorun çıkarır (ikisi kapatılır, biri erken uyarı alır, biri elle hariç tutulur): önceki
        # sepetlerden silinmemeli
        warned = {i: {"DENİZ PORTFÖY": {}} if wild and i > CUT else {} for i in range(len(panel["price"]))}
        closed = {"ŞEKER PORTFÖY": {"since": "2024-07-01"}, "AK PORTFÖY": {"since": "2024-07-01"}} if wild else {}
        excluded = {"ATA PORTFÖY": {"since": "2024-07-01", "why": "deneme"}} if wild else {}
        with mock.patch.dict(config.CLOSED_FOUNDERS, closed), mock.patch.dict(model.EXCLUDED_FOUNDERS, excluded):
            bt = backtest.run(panel, cls.funds)
            baskets = bt["_baskets"]
            return {"bt": bt, "baskets": baskets, "sim": simulation.run(panel["price"], baskets, bench, cls.funds["category"], cls.funds),
                    "model": model.run({**panel, "early_warnings": warned}, cls.funds, scored_today(baskets, cls.funds), bench, baskets)}

    def test_grades(self):
        base, other = ([b for b in r["baskets"] if b["signal"] <= CUT] for r in (self.real, self.other))
        self.assertGreaterEqual(len(base), 11)
        self.assertEqual(base[-1]["signal"], CUT)   # kesim günü de karar günü: ertesi günün verisi sızmamalı
        self.assertGreater(len({tuple(b["aplus"]) for b in base}), 5)   # notlar değişmiyorsa denetim bir şey ölçmez
        self.assertEqual(len(other), len(base))
        for a, b in zip(base, other):
            for key in ("signal", "aplus", "aplus_public", "universe", "universe_public"):
                self.assertEqual(a[key], b[key], f"{DAYS[a['signal']].date()} {key}")
            pd.testing.assert_frame_equal(a["scores"], b["scores"])

    def test_model_baskets(self):
        for key, prof in self.real["model"]["profiles"].items():
            base, other = past(prof["history"]), self.other["model"]["profiles"][key]
            self.assertEqual((len(base), base[-1]["date"]), (8, CUT_DAY), key)
            self.assertTrue(all(h["items"] for h in base), key)
            self.assertGreater(len({str(h["items"]) for h in base}), 1, f"{key}: sepet hiç değişmiyorsa denetim bir şey ölçmez")
            self.assertEqual(past(other["history"]), base, key)
            self.assertEqual(past(other["taxKeeps"]), past(prof["taxKeeps"]), key)
        self.assertTrue(any(past(p["taxKeeps"]) for p in self.real["model"]["profiles"].values()), "vergi kuralı hiç çalışmadı")

    def test_excluded_founder_was_in_past_baskets(self):
        """Hariç tutulan kurucunun fonu kesimden önceki sepetlerde vardır; yoksa üstteki kıyas o kuralı denetlemez."""
        items = {c for p in self.real["model"]["profiles"].values() for h in past(p["history"]) for c, _ in h["items"]}
        self.assertIn("ATA PORTFÖY", set(self.funds["founder"].reindex(list(items))))

    def test_model_results(self):
        for key, prof in self.real["model"]["profiles"].items():
            bt, other = prof["backtest"], self.other["model"]["profiles"][key]["backtest"]
            for line in ("model", "modelNet", "peer", "ppf", "ppfNet", "gold"):
                a = past_values(bt["dates"], bt["series"][line])
                self.assertEqual(len(a), 7)
                self.assertEqual(past_values(other["dates"], other["series"][line]), a, f"{key} {line}")

    def test_simulation(self):
        sim, other = self.real["sim"], self.other["sim"]
        self.assertEqual(past(other["holdings"]), past(sim["holdings"]))
        for line in ("aplus_public", "peer_public", "universe_public", "aplus_public_net", "ppf"):
            a = past_values(sim["dates"], sim["series"][line]["v"])
            self.assertGreaterEqual(len(a), 8)
            self.assertEqual(past_values(other["dates"], other["series"][line]["v"]), a, line)

    def test_buying_happens_on_the_next_trading_day(self):
        """Not ve sepet T gününün kapanışıyla çıkar; o fiyattan alınamaz, alış T+1 fiyatındandır."""
        price = self.panel["price"]
        for d in self.real["bt"]["byDate"][:3]:
            i = DAYS.get_loc(d["date"])
            for code, _cat, month, *_ in d["funds"]:
                self.assertAlmostEqual(month, (price[code].iloc[i + 22] / price[code].iloc[i + 1] - 1) * 100, delta=0.006)
        starts = {"sim": (self.real["sim"]["holdings"], self.real["sim"]["dates"])}
        starts.update({k: (p["history"], p["backtest"]["dates"]) for k, p in self.real["model"]["profiles"].items()})
        for key, (rows, days) in starts.items():
            self.assertEqual(days[0], DAYS[DAYS.get_loc(rows[0]["date"]) + 1].strftime("%Y-%m-%d"), key)

    def test_the_check_notices_a_leak(self):
        """Denetimin kendisi çalışıyor mu: not hesabına bir haftalık gelecek sızdırılınca sonuç farklı çıkmalı."""
        def grades(panel):
            leaky = {k: v.shift(-5) for k, v in panel.items()}
            return scoring.base_grades_at(leaky, self.funds, CUT)

        self.assertFalse(grades(self.panel).sort_index().equals(grades(other_future(self.panel, CUT)).sort_index()))


class Bes(unittest.TestCase):
    """Koruyucu / Dengeli / Büyüme."""

    @classmethod
    def setUpClass(cls):
        names, specs = {}, []
        for title, count, rates, vol in BES_KINDS:
            for k in range(count):
                code = f"E{len(names):02d}"
                names[code] = f"{COMPANIES[k % len(COMPANIES)]} {title}"
                specs.append((code, rates, vol))
        with mock.patch.object(bes.pd, "read_sql", return_value=pd.DataFrame({"code": list(names), "name": list(names.values())})):
            cls.funds = bes.load_funds(None)
        panel = market(specs, seed=6)
        with recent_month_ends(FIRST_SIGNAL["bes"]):
            cls.real, cls.other = (cls.run_all(p, wild) for p, wild in ((panel, False), (other_future(panel, CUT), True)))

    @classmethod
    def run_all(cls, panel, wild):
        scored = scoring.score_funds(scoring.compute_metrics(panel, cls.funds, light=True)[0])
        return bes.model_run({"panel": panel, "funds": cls.funds, "scored": scored},
                             bench_for(panel["price"], cls.funds["category"], wild))["profiles"]

    def test_baskets_and_results(self):
        self.assertEqual(set(self.real), set(bes.BES_PROFILES))
        for key, prof in self.real.items():
            base, other = past(prof["history"]), self.other[key]
            self.assertEqual((len(base), base[-1]["date"]), (7, CUT_DAY), key)
            self.assertGreater(len({str(h["items"]) for h in base}), 2, key)
            self.assertEqual(past(other["history"]), base, key)
            bt, bt2 = prof["backtest"], other["backtest"]
            self.assertEqual(past_values(bt2["dates"], bt2["series"]["model"]), past_values(bt["dates"], bt["series"]["model"]), key)

    def test_buying_happens_on_the_next_trading_day(self):
        for key, p in self.real.items():
            first = DAYS.get_loc(p["history"][0]["date"])
            self.assertEqual(p["backtest"]["dates"][0], DAYS[first + 1].strftime("%Y-%m-%d"), key)

    def test_trend_rule_is_exercised(self):
        """Para piyasasına geçiş kuralı da denetlensin: örnek veride en az bir kez çalışmış olmalı."""
        self.assertIn(bes.PPF_CODE, {c for p in self.real.values() for h in past(p["history"]) for c, _ in h["items"]})


class PriceRepairs(unittest.TestCase):
    """Fiyat düzeltmeleri (load_panel) bütün geçmişe birden uygulanır. Bir günün puanı, veritabanı o gün bitse çıkacak puanla
    aynı olmalı: sonradan olan bir bölünme ya da kâr payı geçmiş ayların puanını değiştirmemeli.

    expectedFailure: bilinen küçük sızıntılar. Düzeltilince test "beklenmedik başarı" verir; o zaman işaret kaldırılmalı."""

    N, DAY = 220, 150          # puan DAY gününde ölçülür, olay ondan sonradır
    PAYER = "X PORTFÖY KAR PAYI ÖDEYEN HİSSE FONU"

    def measures(self, name="X PORTFÖY HİSSE FONU", price=None, shares=None):
        """(o gün bilinen veriyle, bütün veriden geriye bakınca) DAY gününün puanları ve puana giren ölçüler."""
        rng = np.random.default_rng(8)
        days = pd.bdate_range("2025-01-06", periods=self.N).strftime("%Y-%m-%d")
        funds, rows = [], []
        for k in range(25):
            p = 10 * np.exp(np.cumsum(rng.normal(0.001, 0.008, self.N)))
            sh = 1e7 * np.exp(np.cumsum(rng.normal(0.001, 0.004, self.N)))
            if k == 0:
                p, sh = price(p) if price else p, shares(sh) if shares else sh
            funds.append((f"F{k:02d}", name if k == 0 else f"{k} PORTFÖY HİSSE FONU"))
            rows += [(d, f"F{k:02d}", float(a), float(b), 5000 + i, float(a * b)) for i, (d, a, b) in enumerate(zip(days, p, sh))]
        out = []
        for last in (days[self.DAY], days[-1]):
            conn = sqlite3.connect(":memory:")
            conn.executescript(db.SCHEMA)
            conn.executemany("INSERT INTO funds (code, name, category) VALUES (?, ?, 'Hisse Senedi')", funds)
            conn.executemany("INSERT INTO prices VALUES (?, ?, ?, ?, ?, ?)", [r for r in rows if r[0] <= last])
            panel, table = scoring.load_panel(conn), scoring.load_funds(conn)
            conn.close()
            sub = {k: v.iloc[: self.DAY + 1] for k, v in panel.items() if isinstance(v, pd.DataFrame)}
            s = scoring.score_funds(scoring.compute_metrics(sub, table, light=True)[0]).sort_index()
            out.append(s[["score", *(f"r_{k}" for k in config.PERFORMANCE_WINDOWS), *config.RISK_METRICS, *config.INVESTOR_METRICS,
                          "flow_ratio", "flow_1m_ratio", "aum", "investors", "dd3m", "cvar5", "p_anomaly"]])
        self.assertEqual(len(out[0]), 25)
        return out

    def check(self, **kw):
        then, now = self.measures(**kw)
        pd.testing.assert_frame_equal(then, now, check_dtype=False)   # boş günü olan sütun tam sayı yerine ondalıklı okunur

    @staticmethod
    def from_day(day, factor):
        return lambda v: np.where(np.arange(len(v)) >= day, v * factor, v)

    def test_later_days_alone(self):
        self.check()

    def test_later_split(self):
        self.check(price=self.from_day(180, 1 / 1000), shares=self.from_day(180, 1000))

    def test_later_wrong_price(self):
        self.check(price=lambda v: np.where(np.arange(len(v)) == 180, v * 6, v))

    def test_later_empty_fund(self):
        """Fon sonradan boşalıp yer tutucu fiyat yazsa da (scoring.drop_empty_days) geçmiş günler aynı kalır."""
        empty = lambda v: (np.arange(len(v)) >= 180) & (np.arange(len(v)) < 190)
        self.check(price=lambda v: np.where(empty(v), 1.0, v), shares=lambda v: np.where(empty(v), 0.01, v))

    def test_later_distribution(self):
        """Eski fiyatlar getiri için kâr payı kadar küçültülür; net akış bundan etkilenmemeli (scoring: flow_price)."""
        self.check(name=self.PAYER, price=self.from_day(180, 0.93))

    def test_later_structural_break(self):
        """Aynı durum, daha büyük oran (OSF, Eylül 2025: net akış oranı %11 yerine %100 görünüyordu)."""
        self.check(price=self.from_day(180, 15), shares=self.from_day(180, 0.001))

    @unittest.expectedFailure
    def test_later_frequent_drops(self):
        """Yılda 4'ten çok düşüş görülünce fonun eski kâr payı düzeltmeleri de kalkar (FBC, Eylül-Ekim 2026)."""
        self.check(name=self.PAYER, price=lambda v: v * np.prod([self.from_day(d, 0.93)(np.ones(len(v)))
                                                               for d in (100, 160, 170, 180, 190)], axis=0))

    @unittest.expectedFailure
    def test_later_confirmation_of_a_jump(self):
        """Bekletilen fiyat 10 gün sonra gerçek sayılınca, bekleme günlerinin puanı da yeni fiyatla hesaplanır."""
        self.check(price=self.from_day(self.DAY - 2, 3))


class TaxRule(unittest.TestCase):
    """Vergi duyarlı geçiş (model._tax_aware): satış maliyeti kurulum gününe kadarki kazançtan hesaplanır."""

    def kept(self, px, i=250):
        dates, codes = px.index, ["ESKI", "YENI"]
        m = pd.DataFrame({"cagr_1y": [0.50, 0.55], "bank": True, "category": "Değişken"}, index=codes)
        fund = lambda c: {"code": c, "w": 1.0, "bank": True, "category": "Değişken"}
        ppf = pd.Series(1.45 ** (np.arange(len(dates)) / 252), index=dates)
        return model._tax_aware({"funds": [fund("YENI")]}, {"funds": [fund("ESKI")]}, {"ESKI": 5}, {"ESKI"}, i, dates, px, ppf,
                                pd.Series(np.nan, index=codes), m, pd.DataFrame({"name": codes, "category": "Değişken"}, index=codes))

    def test_only_the_gain_so_far_counts(self):
        days = pd.bdate_range("2025-09-01", periods=300)
        px = pd.DataFrame({c: 1.6 ** (np.arange(300) / 252) for c in ("ESKI", "YENI")}, index=days)
        res, log = self.kept(px)
        self.assertEqual(([f["code"] for f in res["funds"]], len(log)), (["ESKI"], 1))   # vergi, beklenen farktan büyük: tutulur
        later, sooner = px.copy(), px.copy()
        later.iloc[251:] *= 0.2
        sooner.iloc[200:] *= 0.5      # kurulumdan önce değer kaybetseydi vergi çıkmaz, geçiş yapılırdı
        self.assertEqual(self.kept(later)[1], log)
        self.assertEqual([f["code"] for f in self.kept(sooner)[0]["funds"]], ["YENI"])


class WalkForward(unittest.TestCase):
    """İleriye doğru test (robust.walk_forward): ayar, sonraki ayın sonucu bilinmeden seçilir."""

    def total(self, monthly):
        runs = [{"profiles": {"x": {"monthly": np.array(m), "dates": [str(k) for k in range(len(m) + 1)]}}} for m in monthly]
        return robust.walk_forward(runs, "x")

    def test_next_month_is_not_used_to_choose(self):
        n = robust.LOOKBACK + 6
        steady, late = np.full(n, 0.02), np.full(n, 0.01)
        late[robust.LOOKBACK] = 0.50   # ilk seçim ayının kendi sonucu: önceden bilinemez
        got = self.total([steady, late])
        want = 1.02 * 1.01 ** 5        # o ay ilk ayar seçilir, sıçrama görüldükten sonra ikincisine geçilir
        self.assertAlmostEqual(got["total"], (want - 1) * 100, places=2)
        self.assertEqual(got["switches"], 1)


if __name__ == "__main__":
    unittest.main()

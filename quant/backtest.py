"""QuantBacktest: geçmişte A+ (GÜÇLÜ AL) notu alan fonların sonraki getirileri.

Her ay sonunda skorlar *yalnızca o güne kadar bilinen veriyle* yeniden üretilir
(point-in-time). O tarihte A+ olan her fon için T+1 alış fiyatından sonraki
1A / 3A / 6A / 1Y / 2Y / 3Y getirisi ölçülür. Fon sonradan not kaybetse,
çökse ya da listeden çıksa da o tarihteki A+ gözlemi sayılır; kayıp dahil.

Kıyas: aynı tarihte, aynı kategorideki tüm skorlanan fonların *medyan*
getirisi (ortalama, birkaç aşırı fonla şişebiliyor; ör. +%2.600). "İsabet" =
A+ fonun kendi kategori medyanını geçme oranı.

Sınırlar
--------
* Yönetim ücreti ve kategori bugünkü değerdir (geçmiş kopyası yok).
* FVT'nin işlem durumu bayrağı geçmişte bilinemeyeceği için kullanılmaz.
* A+ canlı skorla aynı sıkı kuralla verilir (üst %5, kalite kapıları, 2 ay
  süreklilik, kurucu riski yok); ilk iki ayda süreklilik ölçülemediği için A+ yok.
* Fiyat yayımı duran bir fon son yayımlanan fiyatla değerlenir (gerçekte
  çıkış mümkün olmayabilir; kayıp eksik ölçülebilir).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config, founders, scoring

HORIZONS = {"1a": 21, "3a": 63, "6a": 126, "1y": 252, "2y": 504, "3y": 756}
MIN_HISTORY = 63  # ilk sinyal için evrende gereken işlem günü


GRADES = ["A+", "A", "B", "C", "D"]
PERSIST_MONTHS = (3, 6, 12)
PERSIST_MIN_CAT = 8  # çeyrek ayrımı için kategoride gereken en az fon


def persistence(data: pd.DataFrame) -> dict:
    """Süreklilik karnesi (point-in-time aylık skorlardan).

    quartile[k]: bir ay sonunda kategorisinin üst çeyreğindeki (skora göre) fonların k ay sonra hâlâ üst çeyrekte olma
    oranı. Sıralama rastgele olsaydı beklenti %25'tir. gone: k ay sonra artık skorlanmayan (kapanan, fiyatı duran) payı.
    bottom[k]: alt çeyrekteki fonların k ay sonra hâlâ alt çeyrekte olma oranı (aynı kıyas).
    transition: 12 ay sonraki notun dağılımı (satır: başlangıç notu; "out": artık skorlanmıyor)."""
    d = data[["date", "code", "category", "grade", "score"]].dropna(subset=["score"]).copy()
    d = d[d.groupby(["date", "category"])["score"].transform("size") >= PERSIST_MIN_CAT]
    q = d.groupby(["date", "category"])["score"].rank(pct=True)
    d["top"], d["bottom"] = q > 0.75, q <= 0.25
    sig = sorted(d["date"].unique())
    pos = {t: k for k, t in enumerate(sig)}
    by = {t: g.set_index("code") for t, g in d.groupby("date")}
    out: dict = {"quartile": {}, "bottom": {}, "transition": {}, "random": 25.0}
    for k in PERSIST_MONTHS:
        for key, col in (("quartile", "top"), ("bottom", "bottom")):
            stay = gone = n = 0
            series = []
            for t in sig:
                j = pos[t] + k
                if j >= len(sig):
                    break
                a, b = by[t], by[sig[j]]
                sel = a.index[a[col]]
                if not len(sel):
                    continue
                later = b[col].reindex(sel)
                n_t, s_t, g_t = len(sel), int(later.fillna(False).astype(bool).sum()), int(later.isna().sum())
                n, stay, gone = n + n_t, stay + s_t, gone + g_t
                series.append([pd.Timestamp(t).strftime("%Y-%m-%d"), round(s_t / n_t * 100, 1)])
            out[key][str(k)] = {"stay": round(stay / n * 100, 1) if n else None, "gone": round(gone / n * 100, 1) if n else None,
                                "n": n, "series": series}
    # 12 ay sonraki not (tüm skorlanan fonlar)
    allg = data[["date", "code", "grade"]].copy()
    sig_all = sorted(allg["date"].unique())
    by_all = {t: g.set_index("code")["grade"] for t, g in allg.groupby("date")}
    counts = {g: {h: 0 for h in GRADES + ["out"]} for g in GRADES}
    for k, t in enumerate(sig_all):
        if k + 12 >= len(sig_all):
            break
        a, b = by_all[t], by_all[sig_all[k + 12]]
        later = b.reindex(a.index).fillna("out")
        for g0, g1 in zip(a.values, later.values):
            if g0 in counts:
                counts[g0][g1 if g1 in counts[g0] else "out"] += 1
    out["transition"] = {g0: {"n": sum(r.values()), **{g1: round(v / max(sum(r.values()), 1) * 100, 1) for g1, v in r.items()}}
                         for g0, r in counts.items()}
    out["months"] = len(sig)
    return out


def grade_check(data: pd.DataFrame, h: str = "1y") -> dict:
    """Notun kazananı göstermediği kategorilerde (config.WEAK_GRADE_CATEGORIES) iyi ve kötü notlu fonların `h` sonra
    kategori ortancasını geçme oranı: {kategori: {"top": {"hit", "n"}, "low": {...}, "months"}}."""
    out = {}
    for cat in config.WEAK_GRADE_CATEGORIES:
        d = data[data["category"] == cat].dropna(subset=[h, f"{h}_cat"])
        if d.empty:
            continue
        won = d[h] > d[f"{h}_cat"]
        part = lambda g: {"hit": round(float(won[d["grade"].isin(g)].mean() * 100), 1), "n": int(d["grade"].isin(g).sum())}
        if d["grade"].isin(("A+", "A")).any() and d["grade"].isin(("C", "D")).any():
            x = {"top": part(("A+", "A")), "low": part(("C", "D")), "months": int(d["date"].nunique())}
            if x["top"]["hit"] < config.WEAK_GRADE_MAX_HIT:
                out[cat] = x
    return out


def run(panel: dict, funds: pd.DataFrame, grade: str = "A+") -> dict:
    price = panel["price"]
    dates = price.index
    px = price.ffill()  # yayımı duran fon son fiyatıyla değerlenir
    funds_pit = funds.copy()
    funds_pit["trading_active"] = np.nan  # geçmişte bilinemeyen bayrak

    obs = []
    baskets = []  # portföy simülasyonu için her ayın sepetleri
    prev_base: list[pd.Series] = []  # önceki ay sonlarının temel notları (süreklilik şartı)
    signal_dates = [i for i in scoring.month_ends(dates) if i >= MIN_HISTORY and i + 1 < len(dates)]
    for i in signal_dates:
        sub = {k: v.iloc[: i + 1] for k, v in panel.items() if isinstance(v, pd.DataFrame)}
        m, excluded_then, _rf = scoring.compute_metrics(sub, funds_pit, light=True)
        # Canlı skorla aynı kurallar: o tarihteki kurucu riski + sıkı GÜÇLÜ AL
        risky = scoring.founder_risk(funds, m.index, excluded_then)
        founder = funds["founder"].reindex(m.index)
        s = scoring.score_funds(m, founder_flag=founder.isin(risky), prev_grades=prev_base, qualified=funds["qualified"],
                                closed_flag=founders.closed_flag(founder, dates[i]))  # karar gününden sonrası için
        prev_base.append(scoring.with_closed(scoring.score_funds(m)["base_grade"], funds, dates[i]))
        qualified = funds["qualified"].reindex(s.index).fillna(0).astype(bool)
        baskets.append({
            "signal": i,
            "aplus": list(s.index[s["grade"] == "A+"]),
            "aplus_public": list(s.index[(s["grade"] == "A+") & ~qualified]),
            "universe": list(s.index),
            "universe_public": list(s.index[~qualified]),
            # model portföy: o günkü skor, not ve risk bayrakları
            "scores": s[["score", "grade", "p_anomaly", "flag_tail", "flag_hot", "founder_risk"]].copy(),
        })
        entry = i + 1  # T+1: emir ertesi işlem günü fiyatından gerçekleşir
        p0 = px.iloc[entry].reindex(s.index)
        row = {"date": dates[i], "code": s.index, "category": s["category"].values,
               "grade": s["grade"].values, "score": s["score"].values}
        df = pd.DataFrame(row).set_index("code")
        for h, n in HORIZONS.items():
            j = entry + n
            df[h] = (px.iloc[j].reindex(s.index) / p0 - 1).values * 100 if j < len(dates) else np.nan
        obs.append(df.reset_index())
    data = pd.concat(obs, ignore_index=True)

    # Kategori medyanı (aynı tarih, aynı kategori, tüm skorlanan fonlar)
    for h in HORIZONS:
        data[f"{h}_cat"] = data.groupby(["date", "category"])[h].transform("median")

    sel = data[data["grade"] == grade]

    def summary(frame: pd.DataFrame) -> dict:
        out = {}
        for h in HORIZONS:
            x = frame[[h, f"{h}_cat"]].dropna()
            if x.empty:
                out[h] = None
                continue
            out[h] = {
                "mean": round(float(x[h].mean()), 2),
                "median": round(float(x[h].median()), 2),
                "cat": round(float(x[f"{h}_cat"].median()), 2),
                "excess": round(float((x[h] - x[f"{h}_cat"]).median()), 2),
                # Aynı gözlemlerde eşleştirilmiş kıyas: A+ ortalaması - kategori medyanlarının ortalaması.
                # Ortalama ile aynı ölçekte olduğu için kartlardaki renk ve fark buna göre verilir.
                "catMean": round(float(x[f"{h}_cat"].mean()), 2),
                "excessMean": round(float((x[h] - x[f"{h}_cat"]).mean()), 2),
                "hit": round(float((x[h] > x[f"{h}_cat"]).mean() * 100), 1),
                "pos": round(float((x[h] > 0).mean() * 100), 1),
                "n": int(len(x)),
                "dates": int(frame.loc[x.index, "date"].nunique()),
            }
        return out

    by_cat = {cat: summary(g) for cat, g in sel.groupby("category")}
    # Doğrulama: tüm notların aynı ölçülerle karşılaştırması
    by_grade = {g: summary(data[data["grade"] == g]) for g in GRADES}
    by_date = []
    for d, g in sel.groupby("date"):
        cats = data[(data["date"] == d) & data["category"].isin(g["category"].unique())].groupby("category")[
            [f"{h}_cat" for h in HORIZONS]].first()
        by_date.append({
            "date": d.strftime("%Y-%m-%d"),
            "n": int(len(g)),
            # aynı tarih, aynı kategorideki tüm fonların medyan getirisi (vade sırasıyla)
            "cat": {k: [None if pd.isna(v) else round(float(v), 2) for v in r] for k, r in zip(cats.index, cats.values)},
            "funds": [
                [c, k, *[None if pd.isna(v) else round(float(v), 2) for v in r]]
                for c, k, r in zip(g["code"], g["category"], g[list(HORIZONS)].values)
            ],
        })
    return {
        "grade": grade,
        "entry": "T+1",
        "horizons": HORIZONS,
        "signalDates": [dates[i].strftime("%Y-%m-%d") for i in signal_dates],
        "overall": summary(sel),
        "byCategory": by_cat,
        "byGrade": by_grade,
        "byDate": by_date,
        "persistence": persistence(data),
        "gradeCheck": grade_check(data),
        "observations": int(len(sel)),
        "_baskets": baskets,  # dışa yazılmaz; simulation.run kullanır
    }

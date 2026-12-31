"""Portföy şirketi (kurucu) uyarıları: fonları kapatılan şirketler ve aşırı getiri yazan kurucular.

İki uyarı vardır; köklü kurucular (model.BANK_FOUNDERS) ikisinden de etkilenmez.

1. Kapatılan kurucular (config.CLOSED_FOUNDERS): SPK'nın fonlarını tasfiye ettiği şirketler. Uyarı süresizdir,
   listeden elle çıkarılana kadar kalır: fon "kurucu riski" cezası alır, notu D / UZAK DUR olur ve modellere girmez.
   (Listede olmayan ama fonlarının en az %30'u duran kurucuda not sınırı B'dir: scoring.founder_risk.)
   scoring.founder_risk yalnızca son 63 işlem gününe baktığı için aynı şirketlerin uyarısı kendiliğinden silinirdi.
   Uyarı ve not karar gününden önceki geçmiş testte kullanılmaz (o gün bilinmiyordu).

2. Erken uyarı (config.FOUNDER_WARNING): bir kurucunun fonlarının belirgin bir bölümü 1 yılda kendi kategorisinin çok
   üstünde getiri yazdıysa kurucu işaretlenir ve uyarı 12 ay sürer. Yalnızca o gün bilinen fiyatlar kullanılır.
   Ağustos 2026 sonunda, kapanıştan önce, yedi şirketin beşini işaretliyordu; köklü olmayan ~29 kurucudan ikisi boşuna
   uyarı aldı. Kural kriz görüldükten sonra yazıldığı için kanıtı zayıftır: fonun notunu değiştirmez, yalnızca fon
   sayfasında gösterilir ve fonun modellere girmesini engeller.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config, scoring


def clean(founder) -> str:
    return " ".join(str(founder).split()) if isinstance(founder, str) else ""


def closed_at(day) -> set[str]:
    """`day` günü itibarıyla fonları kapatılmış olan kurucular."""
    day = pd.Timestamp(day)
    return {name for name, x in config.CLOSED_FOUNDERS.items() if pd.Timestamp(x["since"]) <= day}


def closed_flag(founder: pd.Series, day) -> pd.Series:
    names = closed_at(day)
    return founder.map(lambda x: clean(x) in names).astype(bool)


def _shares(price: pd.DataFrame, category: pd.Series, founder: pd.Series, i: int) -> pd.Series:
    """i. günde kurucu başına, 1 yıllık getirisi kategorisinin çok üstünde olan fonların payı (en az min_funds fon)."""
    cfg = config.FOUNDER_WARNING
    r = price.iloc[i] / price.iloc[i - 252] - 1
    d = pd.DataFrame({"r": r, "cat": category, "fo": founder}).dropna(subset=["r"])
    excess = d["r"] - d.groupby("cat")["r"].transform("median")
    spread = excess.abs().groupby(d["cat"]).transform("median") * 1.4826  # ortanca mutlak sapma (aşırı değerden etkilenmez)
    d["high"] = (excess / spread.replace(0, np.nan) > cfg["spreads"]) & (excess > cfg["excess"])
    g = d.groupby("fo")["high"].agg(["size", "mean"])
    return g.loc[g["size"] >= cfg["min_funds"], "mean"]


def early_warnings(price: pd.DataFrame, funds: pd.DataFrame) -> dict[int, dict[str, dict]]:
    """Her tamamlanmış ay sonu (satır numarası) için uyarılı kurucular: {i: {kurucu: {"share", "date"}}}.

    share / date: uyarıyı veren en yeni ay sonu. Köklü kurucular çıkarılır."""
    from .model import is_bank

    cfg = config.FOUNDER_WARNING
    px = price.ffill(limit=10)
    founder = funds["founder"].map(clean)
    ends = [i for i in scoring.month_ends(px.index) if i >= 252]
    hits = []
    for i in ends:
        s = _shares(px, funds["category"], founder, i)
        day = px.index[i].strftime("%Y-%m-%d")
        hits.append({name: {"share": round(float(v), 4), "date": day}
                     for name, v in s[s >= cfg["min_share"]].items() if name and not is_bank(name)})
    out = {}
    for k, i in enumerate(ends):
        merged: dict[str, dict] = {}
        for h in hits[max(0, k - cfg["months"] + 1): k + 1]:
            merged.update(h)
        out[i] = merged
    return out


def current(warn: dict[int, dict], day) -> dict:
    """`day` günü geçerli uyarılar (site için): {"closed": {ad: {...}}, "early": {ad: {"share", "date", "until"}}}.

    warn: early_warnings çıktısı."""
    early = warn[max(warn)] if warn else {}
    until = lambda d: (pd.Timestamp(d) + pd.DateOffset(months=config.FOUNDER_WARNING["months"])).strftime("%Y-%m-%d")
    return {"closed": {n: config.CLOSED_FOUNDERS[n] for n in sorted(closed_at(day))},
            "early": {n: {**x, "until": until(x["date"])} for n, x in sorted(early.items())}}

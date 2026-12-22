"""Statik site için küçük JSON dosyaları üretir (dist/data)."""
from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .db import ROOT

SITE_FILES = ["index.html", "assets", "sw.js", "manifest.webmanifest"]


def _clean(value):
    if isinstance(value, (float, np.floating)):
        return None if not math.isfinite(value) else float(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return value


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_clean(value), ensure_ascii=False, separators=(",", ":"), allow_nan=False),
        encoding="utf-8",
    )


def _r(x, nd=2):
    return None if x is None or pd.isna(x) else round(float(x), nd)


def _fund_record(code: str, f: pd.Series) -> dict:
    return {
        "c": code,
        "n": f["name"],
        "k": f["category"],
        "q": int(f["qualified"]) if not pd.isna(f["qualified"]) else 0,
        "s": _r(f["score"], 1),
        "g": f["grade"],
        "sig": f["signal"],
        "rk": int(f["rank"]),
        "ct": int(f["cat_size"]),
        "pc": _r(f["percentile"], 1),
        "or": int(f["overall_rank"]),
        "cf": _r(f["confidence"], 0),
        "abs": _r(f["absolute"], 1),
        "b": {k: _r(f[f"s_{k}"], 1) for k in config.COMPONENT_WEIGHTS},
        "p": {
            "investor": _r(f["p_investor"], 1),
            "outflow": _r(f["p_outflow"], 1),
            "anomaly": _r(f["p_anomaly"], 1),
            "founder": _r(f.get("p_founder", 0), 1),
            "drawdown": _r(f.get("p_drawdown", 0), 1),
        },
        "adj": {"confidence": _r(f["adj_confidence"], 1), "stability": _r(f["adj_stability"], 1)},
        "r": {"1g": _r(f["r_1g"]), **{k: _r(f[f"raw_r_{k}"]) for k in config.DISPLAY_WINDOWS}},
        "m": {
            "vol": _r(f["volatility"] * 100),
            "mdd": _r(f["mdd"] * 100),
            "sharpe": _r(f["sharpe"]),
            "sortino": _r(f["sortino"]),
            "calmar": _r(f["calmar"]),
            "beta": _r(f["beta"]),
            "alpha": _r(f["alpha"] * 100),
            "ir": _r(f["information_ratio"]),
            "cagr": _r(f["cagr"] * 100),
            "ac1": _r(f["smoothness"]),
        },
        "aum": _r(f["aum"], 0),
        "inv": None if pd.isna(f["investors"]) else int(f["investors"]),
        "ig": _r(f["investor_growth_1m"]),
        "ivd": {k: (None if pd.isna(f.get(f"investor_delta_{k}")) else int(f[f"investor_delta_{k}"])) for k in ("1w", "1m")},
        "ivp": {k: _r(f.get(f"investor_pct_{k}")) for k in ("1w", "1m")},
        "fr": _r(f["flow_ratio"]),
        "fr3": _r(f["flow_3m_ratio"]),
        "ag": _r(f["aum_growth_1m"]),
        "fl": {k: _r(f[f"flow_{k}"], 0) for k in ("1w", "1m", "3m")},
        "fee": _r(f["fee"]),
        "fd": f["founder"] if isinstance(f.get("founder"), str) else None,
        "fk": bool(f.get("founder_risk", False)),
        "cap": {"young": bool(f.get("cap_young", False)), "qualified": bool(f.get("cap_qualified", False)),
                "concentration": bool(f.get("cap_concentration", False))},
        "kap": ({"n": int(f["kap_n_stocks"]), "eq": _r(f["kap_equity"]), "max": _r(f["kap_max_w"]), "top3": _r(f["kap_top3"]),
                 "top5": _r(f["kap_top5"]), "name": f.get("kap_top_name"), "per": f.get("kap_period"), "date": f.get("kap_publish_date")}
                if not pd.isna(f.get("kap_n_stocks", np.nan)) else None),
        "sb": {k: bool(f[f"sb_{k}"]) for k in ("top", "history", "investors", "aum", "anomaly", "streak",
                                                "founder", "tail", "hot") if f"sb_{k}" in f},
        "rk2": {
            "dd3m": _r(f.get("dd3m")), "ddRel": _r(f.get("dd_rel")), "cvar5": _r(f.get("cvar5")),
            "flow1m": _r(f.get("flow_1m_ratio")), "tail": bool(f.get("flag_tail", False)),
            "hot": bool(f.get("flag_hot", False)), "conc": bool(f.get("flag_concentration", False)),
        },
        "st": _r(f["stopaj"]),
        # KAP Fon Toplam Gider Oranı: son bildirim, yıllığa çevrilmiş (yıl başından birikimli oran x 12 / ay)
        "tgo": ({"y": _r(f["ter_y"]), "p": f.get("ter_period")} if not pd.isna(f.get("ter_y", np.nan)) else None),
        "d0": f["first_date"],
        "hd": int(f["history_days"]),
    }


def _weekly(series: pd.Series) -> pd.Series:
    """Haftanın son fiyatı (cuma ya da haftanın son işlem günü)."""
    s = series.dropna()
    last_rows = ~s.index.to_period("W-FRI").duplicated(keep="last")
    return s[last_rows]


def write_backtest(bt: dict, out_dir: Path = ROOT / "dist") -> None:
    _write(out_dir / "data" / "backtest.json", bt)
    _write(out_dir / "data" / "grade_check.json", bt.get("gradeCheck", {}))  # sıralama ve fon sayfası için küçük dosya


def write_json(path: Path, value) -> None:
    _write(path, value)


HOLDINGS_MAX_AGE_DAYS = 120  # daha eski KAP raporu çakışma hesabına girmez


def holdings_json(hold: dict, codes: set) -> dict:
    """KAP hisse listeleri (yalnızca skorlanan fonlar, son HOLDINGS_MAX_AGE_DAYS gün içindeki raporlar).
    {"s": [[anahtar (ISIN), ad], ...], "f": {fon: {"d": rapor tarihi, "eq": hisse payı %, "h": [[hisse no, FPD %], ...]}}}"""
    cut = pd.Timestamp.now() - pd.Timedelta(days=HOLDINGS_MAX_AGE_DAYS)
    stocks: dict[str, int] = {}
    names: list[list] = []
    out: dict = {}
    for code, d in sorted(hold.items()):
        if code not in codes or not d["h"]:
            continue
        pub = pd.to_datetime(d.get("date"), format="%d.%m.%Y %H:%M:%S", errors="coerce")
        if pd.isna(pub) or pub < cut:
            continue
        rows = []
        for key, name, w in d["h"]:
            if key not in stocks:
                stocks[key] = len(names)
                names.append([key, name or key])
            rows.append([stocks[key], round(float(w), 2)])
        out[code] = {"d": pub.strftime("%Y-%m-%d"), "eq": _r(d.get("equity")), "h": rows}
    return {"s": names, "f": out}


def add_meta(out_dir: Path, extra: dict) -> None:
    """meta.json'a sonradan hesaplanan alanları ekler (ör. kıyaslardan gelen mutlak bağlam)."""
    p = out_dir / "data" / "meta.json"
    meta = json.loads(p.read_text(encoding="utf-8"))
    meta.update(extra)
    _write(p, meta)


BENCH_LABELS = {"usd": "Dolar/TL", "gold": "Gram altın", "tufe": "TÜFE", "ppf": "PPF ortalaması", "sp500": "S&P 500 (TL)"}


def write_benchmarks(bench: pd.DataFrame, out_dir: Path = ROOT / "dist") -> None:
    """Haftalık kıyas serileri (fon grafiği için): {"d": [...], "s": {anahtar: {label, v}}}."""
    weekly = bench[~bench.index.to_period("W-FRI").duplicated(keep="last")]
    from .benchmarks import CPI_VIEW, view_col
    out = {"d": [d.strftime("%Y-%m-%d") for d in weekly.index], "s": {}, "cpiKnownTo": bench.attrs.get("cpiKnownTo")}
    for col in weekly.columns:
        if col == CPI_VIEW:
            continue
        src = view_col(weekly, col)  # TÜFE: ölçüldüğü aya göre gösterim serisi
        if weekly[src].notna().any():
            out["s"][col] = {"label": BENCH_LABELS.get(col, col),
                             "v": [None if pd.isna(x) else round(float(x), 4) for x in weekly[src]]}
    _write(out_dir / "data" / "benchmarks.json", out)


def write_bes(res: dict, out_dir: Path = ROOT / "dist") -> dict:
    """BES fonları: kendi dosyası (bes.json); yatırım fonu sayfaları etkilenmez."""
    scored, funds = res["scored"], res["funds"]
    records = []
    for code, f in scored.iterrows():
        rec = _fund_record(code, f)
        rec.update({
            "co": funds.at[code, "company"], "ch": funds.at[code, "channel"],
            "ax": funds.at[code, "access"] or None, "fx": bool(funds.at[code, "foreign"]),
            "tk": bool(funds.at[code, "tech"]), "bf": funds.at[code, "befas_no"],
        })
        records.append(rec)
    price = res["panel"]["price"]
    meta = {
        "lastDataDate": res["as_of"], "firstDataDate": res["first_date"], "fundCount": len(records),
        "excluded": res["excluded"], "founderRisk": res.get("founder_risk", {}),
        "riskFree": round(res["risk_free"] * 100, 2),
        "periods": {key: {"from": price.index[-1 - n].strftime("%Y-%m-%d"), "to": price.index[-1].strftime("%Y-%m-%d")}
                    for key, n in (("1w", 5), ("1m", 21)) if len(price) > n},
    }
    _write(out_dir / "data" / "bes.json", {"meta": meta, "funds": records})
    # Fon detayındaki kategori çizgisi: kategori içi eşit ağırlıklı haftalık endeks
    rets = price[scored.index].pct_change(fill_method=None).clip(-0.5, 1.0)
    cats = {}
    for cat, codes in scored.groupby("category").groups.items():
        idx = (1 + rets[list(codes)].mean(axis=1).fillna(0)).cumprod() * 100
        wk = _weekly(idx)
        cats[cat] = {"d": [d.strftime("%Y-%m-%d") for d in wk.index], "v": [round(float(v), 3) for v in wk.values]}
    _write(out_dir / "data" / "bes_categories.json", cats)
    # Portföy karşılaştırma aracı için fon başına haftalık fiyat (5 yıla kadar)
    for code in price.columns:
        w = _weekly(price[code])
        if len(w) >= 2:
            _write(out_dir / "data" / "bes_history" / f"{code}.json",
                   {"d": [d.strftime("%Y-%m-%d") for d in w.index], "p": [round(float(v), 6) for v in w.values]})
    return meta


def build(result: dict, out_dir: Path = ROOT / "dist") -> dict:
    scored: pd.DataFrame = result["scored"]
    price: pd.DataFrame = result["panel"]["price"]
    if out_dir.exists():
        shutil.rmtree(out_dir)
    data_dir = out_dir / "data"

    funds = [_fund_record(code, f) for code, f in scored.iterrows()]
    dist = {}
    for ev in result["panel"].get("distributions", []):
        dist.setdefault(ev["code"], []).append(ev)
    for rec in funds:  # kâr payı dağıtımı (fiyattan tahmin; getiriler yeniden yatırım varsayımıyla)
        evs = dist.get(rec["c"])
        if evs:
            rec["kp"] = {"n": len(evs), "last": evs[-1]["date"], "lastPct": evs[-1]["pct"],
                         "y1": round(sum(e["pct"] for e in evs if e["date"] >= (price.index[-1] - pd.Timedelta(days=365)).strftime("%Y-%m-%d")), 2)}
    held = {e["code"]: e for e in result["panel"].get("suspects", []) if e["state"] == "bekliyor"}
    for rec in funds:  # hatalı görünen, hesaba alınmayan son fiyat
        if rec["c"] in held:
            rec["sp"] = {k: held[rec["c"]][k] for k in ("date", "price", "last", "ratio")}
    _write(data_dir / "funds.json", funds)

    # Fon başına haftalık kapanış serisi (detay ve karşılaştırma grafiği)
    for code in scored.index:
        w = _weekly(price[code])
        _write(data_dir / "history" / f"{code}.json",
               {"d": [d.strftime("%Y-%m-%d") for d in w.index], "p": [round(float(v), 6) for v in w.values]})

    # Kategori ortalaması: eşit ağırlıklı haftalık endeks (100 tabanlı)
    rets = price[scored.index].pct_change(fill_method=None).clip(-0.5, 1.0)
    categories = {}
    for cat, codes in scored.groupby("category").groups.items():
        idx = (1 + rets[list(codes)].mean(axis=1).fillna(0)).cumprod() * 100
        w = _weekly(idx)
        categories[cat] = {"d": [d.strftime("%Y-%m-%d") for d in w.index], "v": [round(float(v), 3) for v in w.values]}
    _write(data_dir / "categories.json", categories)

    signals = scored["signal"].value_counts().to_dict()
    meta = {
        "lastDataDate": result["as_of"],
        # Rapor dönemleri: akış ve yatırımcı değişimi bu iki gün arasında ölçülür
        "periods": {
            key: {"from": price.index[-1 - n].strftime("%Y-%m-%d"), "to": price.index[-1].strftime("%Y-%m-%d")}
            for key, n in (("1w", 5), ("1m", 21)) if len(price) > n
        },
        "firstDataDate": result["first_date"],
        "generated": result["generated"],
        "fundCount": len(funds),
        "riskFree": round(result["risk_free"] * 100, 2),
        "signals": signals,
        "excluded": result["excluded"],
        "privateSkipped": result["private_skipped"],
        "splits": result["splits"],
        "suspects": result["panel"].get("suspects", []),
        "founderRisk": result.get("founder_risk", {}),
        "founderWarnings": result.get("founder_warnings", {"closed": {}, "early": {}}),
        "config": {
            "model": config.MODEL_VERSION,
            "historyYears": config.HISTORY_YEARS,
            "riskWindowDays": config.RISK_WINDOW_DAYS,
            "riskMetrics": {k: w for k, (w, _) in config.RISK_METRICS.items()},
            "investorMetrics": config.INVESTOR_METRICS,
            "weights": config.COMPONENT_WEIGHTS,
            "performanceWindows": {k: {"days": d, "weight": w} for k, (d, w) in config.PERFORMANCE_WINDOWS.items()},
            "anomaly": {
                "z": config.ANOMALY_Z_THRESHOLD,
                "perZ": config.ANOMALY_PENALTY_PER_Z,
                "max": config.ANOMALY_MAX_PENALTY,
            },
            "investorPenalties": config.INVESTOR_PENALTIES,
            "outflowPenalties": config.OUTFLOW_PENALTIES,
            "stalePriceDays": config.STALE_PRICE_DAYS,
            "ratingMode": config.RATING_MODE,
            "strongBuy": config.STRONG_BUY,
            "founderRisk": config.FOUNDER_RISK,
            "founderWarning": config.FOUNDER_WARNING,
            "concentration": config.CONCENTRATION,
            "riskFlags": config.RISK_FLAGS,
        },
    }
    _write(data_dir / "meta.json", meta)

    for name in SITE_FILES:
        src = ROOT / name
        if src.is_dir():
            shutil.copytree(src, out_dir / name)
        elif src.exists():
            shutil.copy2(src, out_dir / name)
    _version_assets(out_dir)
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    return meta


def _version_assets(out_dir: Path) -> None:
    """Önbellek kırıcı: JS/CSS'i ve yazı tiplerini içerik özetli klasöre kopyalar ve index.html'i ona yönlendirir.

    GitHub Pages dosyaları ~10 dk önbellekte tutar; yeni index.html eski app.js ile
    açılmasın diye her değişiklikte farklı bir yol kullanılır. ES modül içe
    aktarmaları göreli olduğu için alt modüller de aynı sürüm klasöründen gelir.
    Görseller ve veri dosyaları kök yollarında kalır.
    """
    import hashlib

    assets = out_dir / "assets"
    digest = hashlib.sha1()
    for f in sorted(assets.rglob("*")):
        if f.is_file() and f.suffix in (".js", ".css", ".woff2"):
            digest.update(f.relative_to(assets).as_posix().encode())
            digest.update(f.read_bytes())
    version = digest.hexdigest()[:10]
    target = out_dir / "v" / version / "assets"
    shutil.copytree(assets, target, ignore=shutil.ignore_patterns("img"))
    index = out_dir / "index.html"
    html = index.read_text(encoding="utf-8")
    for attr, path in (("href", "assets/css/style.css"), ("href", "assets/css/themes.css"), ("src", "assets/js/app.js")):
        html = html.replace(f'{attr}="{path}"', f'{attr}="v/{version}/{path}"')
    index.write_text(html, encoding="utf-8")

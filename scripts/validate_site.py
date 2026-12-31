"""Üretilen site verisinin denetimi (yayından önce).

    python scripts/validate_site.py [--out dist] [--max-age-days 6]

Hata (errors): yayın durdurulur (çıkış kodu 1), eski site yerinde kalır.
Uyarı (warnings): yayın sürer; sitedeki ↻ düğmesi ve dist/data/checks.json gösterir.
Denetimler: dosyalar okunuyor mu, NaN / Infinity / boş alan, skor 0–100, not / sinyal geçerli mi, fon kodları tekil mi,
son fiyat günü taze mi, olağan dışı günlük getiri, fon sayısı makul mü, model sepetlerinde ağırlık toplamı 100 mü,
sepetteki fonlar sıralamada var mı, günlük ve aylık seriler sıralı mı, TÜFE eksiksiz ve güncel mi, fiyat geçmişi yeterince
uzun ve kesintisiz mi, geçmiş testler sabit günlerinden başlıyor mu, sepetler köklü kurucu sınırlarına uyuyor mu, fonları kapatılan şirketlerin notu D mi.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from pathlib import Path

GRADES = {"A+", "A", "B", "C", "D"}
SIGNALS = {"GÜÇLÜ AL", "AL", "İZLE", "ZAYIF", "UZAK DUR"}


def _bad_numbers(obj, path="", out=None, limit=20):
    """JSON içinde NaN / Infinity (json.load bunları float olarak okur)."""
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(obj, float) and not math.isfinite(obj):
        out.append(path)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _bad_numbers(v, f"{path}.{k}", out, limit)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:5000]):
            _bad_numbers(v, f"{path}[{i}]", out, limit)
    return out


MIN_HISTORY_YEARS = 3.2    # 3 yıllık getiri (756 işlem günü) ölçülemezse modeller farklı kuralla kurulur
WARN_HISTORY_YEARS = 4.8   # skorlar ve testler 5 yıllık pencereye göre
MAX_GAP_DAYS = 21          # haftalık noktalar arası; en uzun bayram tatilinde 14 gün


def _months(a: str, b: str) -> int:
    """"2026-09", "2026-11" -> 2."""
    return (int(b[:4]) - int(a[:4])) * 12 + int(b[5:7]) - int(a[5:7])


def check_history(meta: dict, categories: dict) -> tuple[list[str], list[str]]:
    """Fiyat geçmişinin uzunluğu ve sürekliliği (önbellek kaybolursa geçmiş sessizce kısalır)."""
    errors, warnings = [], []
    first, last = (dt.date.fromisoformat(meta[k]) for k in ("firstDataDate", "lastDataDate"))
    years = (last - first).days / 365.25
    text = f"fiyat geçmişi {years:.1f} yıl ({first:%d.%m.%Y} – {last:%d.%m.%Y})"
    if years < MIN_HISTORY_YEARS:
        errors.append(f"{text}; modeller için en az {MIN_HISTORY_YEARS} yıl gerekir")
    elif years < WARN_HISTORY_YEARS:
        warnings.append(f"{text}; 5 yıllık pencere dolmamış")
    days = sorted({d for c in (categories or {}).values() for d in c.get("d") or []})
    gaps = [(a, b) for a, b in zip(days, days[1:]) if (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days > MAX_GAP_DAYS]
    if gaps:
        errors.append(f"fiyat geçmişinde boşluk: {', '.join(f'{a} – {b}' for a, b in gaps[:3])}")
    return errors, warnings


def check_cpi(benchmarks: dict, last_day: str) -> tuple[list[str], list[str]]:
    """TÜFE serisi eksiksiz ve güncel mi? Bayat TÜFE yerinde sayar, enflasyonu geçme şartı fark edilmeden kolaylaşır."""
    errors, warnings = [], []
    s = ((benchmarks or {}).get("s") or {}).get("tufe")
    if not s:
        return ["TÜFE serisi yok"], warnings
    v = s.get("v") or []
    filled = [i for i, x in enumerate(v) if x is not None]
    if not filled:
        return ["TÜFE serisi boş"], warnings
    holes = [benchmarks["d"][i] for i in range(filled[0], len(v)) if v[i] is None]
    if holes:
        errors.append(f"TÜFE serisinde {len(holes)} haftalık boşluk var (ilki {holes[0]})")
    if filled[0] > 8:
        errors.append(f"TÜFE serisi {benchmarks['d'][filled[0]]} gününde başlıyor; fiyat geçmişinin başı eksik")
    known = benchmarks.get("cpiKnownTo")
    if not known:
        errors.append("TÜFE'nin açıklanan son ayı belirlenemedi")
        return errors, warnings
    # Biten ayın TÜFE'si izleyen ayın 3'ünde (hafta sonuysa ilk iş günü) açıklanır; 6'sına kadar gecikme olağan
    late = _months(known, last_day) - (1 if int(last_day[8:10]) > 6 else 2)
    if late >= 2:
        errors.append(f"TÜFE {known} ayında kalmış ({late} ay eksik)")
    elif late == 1:
        warnings.append(f"TÜFE {known} ayında kalmış; açıklanan son ay gelmemiş olabilir")
    return errors, warnings


def check_bank_rule(key: str, p: dict) -> list[str]:
    """Köklü kurucu sınırları (1 puan yuvarlama payıyla). Kuralın kendisi quant/model.py PROFILES'ta sabittir."""
    basket, rules = p.get("basket") or [], p.get("rules") or {}
    out = []
    if (p.get("policy") or {}).get("type") == "sleeves":   # Dengeli: altın ve yabancı hisse dilimi yalnızca köklü kurucudan
        bad = [b["c"] for b in basket if not b.get("cash") and not b.get("bank")]
        return [f"{key}: köklü olmayan dilim fonu {', '.join(bad)}"] if bad else []
    other = [b for b in basket if not b.get("bank")]
    cap, least = rules.get("nonbankMax"), rules.get("bankMin")
    if cap is not None:
        out += [f"{key}: köklü olmayan {b['c']} %{b['w']:g}, sınır %{cap * 100:g}" for b in other if b["w"] > cap * 100 + 1]
    total = sum(b["w"] for b in other)
    if least is not None and basket and total > (1 - least) * 100 + 1:
        out.append(f"{key}: köklü kurucuların payı %{100 - total:g}, en az %{least * 100:g} olmalı")
    return out


# Sabit başlangıç gününden ilk alışa: fon modelleri 2 yıllık ilk geçmişle (Kasım 2021 → Aralık 2023), BES modelleri 1 yıllık ilk
# geçmiş ve çift ay kurulumuyla (Kasım 2021 → Ocak 2023)
MAX_TEST_LAG_MONTHS = {"model": 25, "bes_model": 14}


def check_test_start(rules: dict, key: str, p: dict, max_lag: int = MAX_TEST_LAG_MONTHS["model"]) -> list[str]:
    """Fiyat arşivinin eski ucu kaybolursa test sessizce daha geç başlar ve yayımlanmış geçmiş değişir: yayın durur."""
    start, days = (rules or {}).get("testStart"), (p.get("backtest") or {}).get("dates") or []
    if not start or not days or _months(start[:7], days[0][:7]) <= max_lag:
        return []
    return [f"{key}: geçmiş test {days[0]} gününde başlıyor; {start} başlangıçlı fiyat arşivi eksik. TEFAS o günleri artık vermiyor: "
            "depo yedekten geri yüklenmeli (scripts/backup_db.py), hiçbir yedekte yoksa model.TEST_START bilerek ileri alınmalı"]


def _sorted_dates(dates) -> bool:
    return all(a < b for a, b in zip(dates, dates[1:]))


def validate(out: Path, max_age_days: int = 6) -> dict:
    data = out / "data"
    errors, warnings = [], []
    files = {}
    for name in ["meta", "funds", "categories", "backtest", "benchmarks", "simulation", "model", "model_report", "bes", "bes_model"]:
        p = data / f"{name}.json"
        if not p.exists():
            (errors if name in ("meta", "funds", "categories") else warnings).append(f"{name}.json yok")
            continue
        try:
            files[name] = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}.json okunamadı: {e}")
            continue
        bad = _bad_numbers(files[name])
        if bad:
            errors.append(f"{name}.json geçersiz sayı (NaN/Infinity): {', '.join(bad[:3])}")

    meta, funds = files.get("meta"), files.get("funds")
    if meta and funds is not None:
        funds = funds["funds"] if isinstance(funds, dict) else funds
        last = dt.date.fromisoformat(meta["lastDataDate"])
        age = (dt.date.today() - last).days
        if age > max_age_days:
            warnings.append(f"son fiyat günü {last:%d.%m.%Y} ({age} gün önce); TEFAS verisi güncellenmemiş olabilir")
        if not 600 <= len(funds) <= 3000:
            errors.append(f"fon sayısı olağan dışı: {len(funds)}")
        if meta.get("fundCount") != len(funds):
            warnings.append(f"meta.fundCount ({meta.get('fundCount')}) ile fon listesi ({len(funds)}) farklı")
        codes = [f.get("c") for f in funds]
        dup = {c for c in codes if codes.count(c) > 1}
        if dup:
            errors.append(f"tekrarlanan fon kodu: {', '.join(sorted(dup)[:5])}")
        bad_score = [f["c"] for f in funds if not isinstance(f.get("s"), (int, float)) or not 0 <= f["s"] <= 100]
        if bad_score:
            errors.append(f"skoru 0–100 dışında / boş fon: {', '.join(bad_score[:5])} ({len(bad_score)})")
        bad_grade = [f["c"] for f in funds if f.get("g") not in GRADES or f.get("sig") not in SIGNALS]
        if bad_grade:
            errors.append(f"geçersiz not / sinyal: {', '.join(bad_grade[:5])}")
        no_name = [f["c"] for f in funds if not f.get("n") or not f.get("k")]
        if no_name:
            warnings.append(f"adı ya da kategorisi boş fon: {', '.join(no_name[:5])} ({len(no_name)})")
        jump = [f"{f['c']} %{f['r']['1g']:.1f}" for f in funds if abs((f.get("r") or {}).get("1g") or 0) > 25]
        if jump:
            warnings.append(f"günlük getirisi ±%25'i aşan fon (bölünme / hatalı fiyat olabilir): {', '.join(jump[:5])}")
        held = [f"{e['code']} ×{e['ratio']}" for e in meta.get("suspects") or [] if e.get("state") == "bekliyor"]
        if held:
            warnings.append(f"fiyatı hatalı görünen, hesaba alınmayan fon: {', '.join(held[:5])} ({len(held)})")
        top = [f for f in funds if f.get("g") in ("A+", "A")]
        if not top:
            errors.append("hiç A / A+ fon yok")
        risky = [f["c"] for f in top if f.get("q") or (f.get("cap") or {}).get("young") or (f.get("cap") or {}).get("concentration")]
        if risky:
            errors.append(f"önerilmemesi gereken fon A / A+ almış: {', '.join(risky[:5])}")
        closed = set((meta.get("founderWarnings") or {}).get("closed") or {})
        listed = [f"{f['c']} {f.get('g')}" for f in funds if f.get("g") != "D" and " ".join((f.get("fd") or "").split()) in closed]
        if listed:
            errors.append(f"fonları kapatılan şirketin fonu D dışında not almış: {', '.join(listed[:5])}")
        hist_dir = data / "history"
        missing = [c for c in codes[:2000] if not (hist_dir / f"{c}.json").exists()]
        if missing:
            warnings.append(f"geçmiş fiyat dosyası eksik: {', '.join(missing[:5])} ({len(missing)})")

    if meta and "categories" in files:
        e, w = check_history(meta, files["categories"])
        errors += e
        warnings += w
    if meta and "benchmarks" in files:
        e, w = check_cpi(files["benchmarks"], meta["lastDataDate"])
        errors += e
        warnings += w

    by = {f["c"]: f for f in (funds or [])}
    for key, label in (("model", "fon modeli"), ("bes_model", "BES modeli")):
        m = files.get(key)
        if not m:
            continue
        for pk, p in (m.get("profiles") or {}).items():
            basket = p.get("basket") or []
            if not basket:
                warnings.append(f"{label} {pk}: sepet boş")
                continue
            tot = sum(b.get("w") or 0 for b in basket)
            if abs(tot - 100) > 0.6:
                errors.append(f"{label} {pk}: ağırlık toplamı %{tot:g}")
            if key == "model":
                gone = [b["c"] for b in basket if b["c"] not in by]
                if gone:
                    warnings.append(f"{label} {pk}: sıralamada olmayan fon {', '.join(gone)}")
                errors += [f"{label} {x}" for x in check_bank_rule(pk, p)]
            errors += [f"{label} {x}" for x in check_test_start(m.get("rules"), pk, p, MAX_TEST_LAG_MONTHS[key])]
            bt = p.get("backtest") or {}
            # TÜFE (hepsi ya da bir dönemi) eksikse Atak'ın "enflasyonu geçmiş" şartı sessizce gevşer, sepet değişir
            if key == "model" and pk != "guvenli":
                bench = {k: v or {} for k, v in (p.get("bench") or {}).items()}
                lost = [k.upper() for k, v in bench.items() if v.get("tufe") is None and v.get("ppf") is not None]
                if lost or not bench:
                    errors.append(f"{label} {pk}: TÜFE kıyası eksik ({', '.join(lost) or 'hepsi'}); sepet eksik enflasyon şartıyla kurulmuş olur")
            if bt.get("available") and not _sorted_dates(bt.get("dates") or []):
                errors.append(f"{label} {pk}: geçmiş test tarihleri sıralı değil")

    rep = files.get("model_report")
    if rep and rep.get("daily"):
        d = rep["daily"]
        if not _sorted_dates(d.get("dates") or []):
            errors.append("model raporu günlük seri tarihleri sıralı değil")
        for k, v in (d.get("series") or {}).items():
            if len(v) != len(d["dates"]):
                errors.append(f"model raporu günlük seri uzunluğu farklı: {k}")

    return {"ok": not errors, "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "lastDataDate": (meta or {}).get("lastDataDate"), "errors": errors, "warnings": warnings}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="dist")
    ap.add_argument("--max-age-days", type=int, default=6)
    a = ap.parse_args()
    res = validate(Path(a.out), a.max_age_days)
    (Path(a.out) / "data" / "checks.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    for e in res["errors"]:
        print(f"HATA: {e}")
    for w in res["warnings"]:
        print(f"uyarı: {w}")
    print(f"[denetim] {'geçti' if res['ok'] else 'BAŞARISIZ'} · {len(res['errors'])} hata · {len(res['warnings'])} uyarı")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

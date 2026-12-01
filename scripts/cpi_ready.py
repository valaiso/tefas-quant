#!/usr/bin/env python3
"""Aylık e-posta için biten ayın TÜFE'si yayında mı?

TÜİK bir ayın TÜFE'sini ertesi ayın 3'ünde 10:00'da açıklar (hafta sonu da). Aylık rapor e-postası
ayın 3'ünde gider ve biten ayın enflasyonunu göstermelidir; iki kaynak da güncel olmalı:

  * TEFAS Quant model_report.json  cpiKnownTo  (Model Rapor PDF'i)
  * Analiz benchmarks.json         TUFE        (Kişisel Portföy Raporu)

Hazır değilse e-posta bu çalışmada gönderilmez, ertesi günün çalışması yeniden bakar. Ayın 5'inde
(ya da daha sonra) TÜFE yine yoksa rapor beklemeden gönderilir; o ay "tahmini" olarak işaretlenir.
Sonuç GitHub Actions'a `ready=true|false` olarak yazılır.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import urllib.request
from zoneinfo import ZoneInfo

TR = ZoneInfo("Europe/Istanbul")
ANALIZ = "https://valaiso.github.io/Analiz/data/"
LAST_WAIT_DAY = 5


def get_json(url: str):
    req = urllib.request.Request(f"{url}?t={dt.datetime.now().timestamp():.0f}",
                                 headers={"Cache-Control": "no-cache", "User-Agent": "tefas-quant/ci"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def analiz_known(prev_month: str) -> bool:
    """Analiz'in TÜFE serisi açıklama gününe hizalıdır: biten ayın endeksi bu ay içinde bir değişim olarak görünür."""
    cal, bench = get_json(ANALIZ + "calendar.json"), get_json(ANALIZ + "benchmarks.json")
    values = (bench.get("TUFE") or {}).get("values") or []
    this_month = (dt.date.fromisoformat(prev_month + "-01") + dt.timedelta(days=40)).strftime("%Y-%m")
    last = None
    for day, v, p in zip(cal[1:], values[1:], values[:-1]):
        if v and p and abs(v - p) > 1e-9:
            last = day
    print(f"Analiz TÜFE son değişim günü: {last}")
    return bool(last and last[:7] >= this_month)


def tq_known(site_url: str, prev_month: str) -> bool:
    known = get_json(site_url.rstrip("/") + "/data/model_report.json").get("cpiKnownTo")
    print(f"TEFAS Quant TÜFE açıklanan son ay: {known}")
    return bool(known and known >= prev_month)


def emit(ready: bool, reason: str) -> int:
    print(f"{'HAZIR' if ready else 'BEKLE'}: {reason}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"ready={'true' if ready else 'false'}\n")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site-url", default=os.environ.get("SITE_URL", ""))
    args = ap.parse_args()
    today = dt.datetime.now(TR).date()
    prev_month = (today.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
    try:
        ok_tq, ok_az = tq_known(args.site_url, prev_month), analiz_known(prev_month)
    except Exception as exc:  # noqa: BLE001
        print(f"TÜFE durumu okunamadı: {exc}")
        ok_tq = ok_az = False
    if ok_tq and ok_az:
        return emit(True, f"{prev_month} TÜFE'si iki kaynakta da yayında")
    if today.day >= LAST_WAIT_DAY:
        return emit(True, f"{prev_month} TÜFE'si hâlâ eksik (TEFAS Quant {ok_tq}, Analiz {ok_az}); ayın {today.day}'i, rapor beklemeden gidiyor")
    return emit(False, f"{prev_month} TÜFE'si eksik (TEFAS Quant {ok_tq}, Analiz {ok_az}); ertesi günün çalışması yeniden bakacak")


if __name__ == "__main__":
    raise SystemExit(main())

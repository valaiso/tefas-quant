"""Tahvil faizleri ve Türkiye CDS'i (aylık Kişisel Portföy Raporu'ndaki "Tahvil faizleri ve CDS" tablosu için).

    python scripts/market_yields.py --out piyasa.json      # yerel deneme: verileri dosyaya yazar

portfolio_pdf.py PDF'i basarken collect()'i çağırır ve sonucu sayfaya window.__TQ_YIELDS__ olarak verir; siteye ya da
depoya yazılmaz. Rapor ayını sayfa seçtiği için burada son ~26 ayın gözlemleri tarih-değer listeleri olarak toplanır;
sayfa her gösterge için rapor ayıyla biten 24 ayın her birinde ayın son değerini alır.

Kaynaklar (hepsi herkese açık, giriş gerektirmez):
  TR2Y    Türkiye 2 yıllık gösterge tahvil faizi: İş Yatırım SGMK sayfasındaki grafiğin günlük verisi
  US2Y    ABD 2 yıllık hazine faizi: ABD Hazinesi günlük faiz eğrisi (CSV)
  EURO2Y  Türkiye eurobond 2 yıllık faizi ve
  CDS5Y   Türkiye 5 yıllık CDS'i: İş Yatırım'ın günlük "Uluslararası Piyasalar Kapanış Raporu" ve haftalık "Eurotahvil
          Piyasasında Neler Oluyor" yazılarının herkese açık özet metni (sitenin RSS akışı). Metin serbest yazıldığı için
          her yazıda bu değerler bulunmaz; değer okunamayan yazı atlanır.
Bir kaynağa ulaşılamazsa o seri boş kalır; rapor yine basılır, tabloda "—" görünür.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import email.utils
import html
import io
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

TR = dt.timezone(dt.timedelta(hours=3))
UA = "Mozilla/5.0"
ISY = "https://www.isyatirim.com.tr"
ARASTIRMA = "https://arastirma.isyatirim.com.tr"
TREASURY = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
            "{y}/all?type=daily_treasury_yield_curve&field_tdr_date_value={y}&page&_format=csv")
CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
MAX_BYTES = 8 << 20
LOOKBACK_DAYS = 800  # rapor ayıyla biten 24 ay: rapor ayın 3-5'inde basılır, 24 ay öncesinin başı ~765 gün geride


def _get(url: str, headers: dict | None = None, timeout: int = 40) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("yanıt beklenenden büyük")
    return data


def _num(s: str) -> float:
    """Ondalık sayı: "235,75" ve eski yazılardaki "235.75" aynı okunur (faiz ve CDS'te binlik ayırıcı yazılmaz)."""
    return float(s.replace(",", "."))


def _series(points) -> list[list]:
    """Tarihe göre sıralı, tarih başına tek değer (aynı güne ikinci değer gelirse ilki kalır)."""
    seen: dict[str, float] = {}
    for d, v in points:
        seen.setdefault(d, v)
    return [[d, seen[d]] for d in sorted(seen)]


# ------------------------------------------------------------------ günlük seriler

def tr2y(start: dt.date, end: dt.date) -> list[list]:
    """İş Yatırım "TAHVIL" (2 yıllık gösterge) serisi; zaman damgası İstanbul gece yarısıdır."""
    q = urllib.parse.urlencode({"period": 1440, "from": start.strftime("%Y%m%d000000"), "to": end.strftime("%Y%m%d235959"),
                                "endeks": "TAHVIL"})
    raw = _get(f"{ISY}/_Layouts/15/IsYatirim.Website/Common/ChartData.aspx/IndexHistoricalAll?{q}",
               {"Referer": f"{ISY}/tr-tr/analiz/Sayfalar/sgmk.aspx", "X-Requested-With": "XMLHttpRequest"})
    out = []
    for ms, v in json.loads(raw.decode("utf-8")).get("data") or []:
        if v is None or not 1 <= float(v) <= 200:
            continue
        out.append((dt.datetime.fromtimestamp(ms / 1000, TR).date().isoformat(), round(float(v), 4)))
    return _series(out)


def us2y(start: dt.date, end: dt.date) -> list[list]:
    """ABD Hazinesi günlük faiz eğrisinin "2 Yr" sütunu (yıl başına bir CSV)."""
    out = []
    for year in range(start.year, end.year + 1):
        text = _get(TREASURY.format(y=year)).decode("utf-8-sig")
        for row in csv.DictReader(io.StringIO(text)):
            try:
                day = dt.datetime.strptime((row.get("Date") or "").strip(), "%m/%d/%Y").date()
                v = float(row.get("2 Yr") or "")
            except ValueError:
                continue
            if start <= day <= end and 0 < v < 30:
                out.append((day.isoformat(), v))
    return _series(out)


# ------------------------------------------------------------------ İş Yatırım yazıları (RSS)

_CUT = ("Üye ve Müşterilere Özel İçerik", "yazısı ilk önce İş Yatırım")


def _plain(body: str) -> str:
    """Yazının HTML'inden düz metin; üyelere özel kısım ve RSS dipnotu atılır."""
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", body or "", flags=re.S | re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    text = re.sub(r"\s+", " ", text).strip()
    for marker in _CUT:
        i = text.find(marker)
        if i >= 0:
            text = text[:i]
    return text.strip()


def _post_date(title: str, pub: str | None) -> str | None:
    """Verinin günü: başlıktaki tarih (ör. "– 15.12.2026", "6/11/2026"), yoksa yayın zamanı (İstanbul)."""
    m = re.search(r"(\d{1,2})[./](\d{1,2})[./](20\d\d)", title or "")
    if m:
        try:
            return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            pass
    try:
        return email.utils.parsedate_to_datetime(pub).astimezone(TR).date().isoformat() if pub else None
    except (TypeError, ValueError):
        return None


def posts(query: str, since: dt.date, max_pages: int, title_prefix: str) -> list[dict]:
    """Sitenin arama akışından (yeniden eskiye) başlığı title_prefix ile başlayan yazılar; since'ten eskiye inince durur."""
    out: list[dict] = []
    for page in range(1, max_pages + 1):
        url = f"{ARASTIRMA}/?" + urllib.parse.urlencode({"s": query, "feed": "rss2", "paged": page})
        try:
            root = ET.fromstring(_get(url))
        except urllib.error.HTTPError as e:
            if e.code == 404:   # sonuç sayfaları bitti
                break
            raise
        items = root.findall("./channel/item")
        if not items:
            break
        oldest = None
        for it in items:
            title = html.unescape(it.findtext("title") or "").strip()
            day = _post_date(title, it.findtext("pubDate"))
            if day:
                oldest = min(oldest or day, day)
            if day and title.startswith(title_prefix):
                out.append({"date": day, "title": title, "text": _plain(it.findtext(CONTENT) or it.findtext("description") or "")})
        if oldest and oldest < since.isoformat():
            break
    return out


# ------------------------------------------------------------------ metinden değer okuma

def _sentences(text: str) -> list[str]:
    text = text.replace("Eurotahvil Piyasaları", " ")   # günlük raporda bölüm başlığı; cümleye karışmasın
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-ZÇĞİÖŞÜ0-9])", text) if s.strip()]


# Türkiye'yle ilgili kısım başka bir ülke geçtiği yerde biter. Günlük raporlar karşılaştırmayı aynı cümlede yazar:
# "Türkiye'nin 5 yıllık CDS'i 218 seviyesinde yatay kalırken, Brezilya CDS'i … 112 seviyesine geriledi".
# Bilinen ülke adları ve her ülkenin iyelik hâli ("Bahreyn'in") kesme noktasıdır; "Fed'in" ülke değildir.
_OTHER = re.compile(r"(?<![\w’'])(?!Türkiye|Fed[’'])[A-ZÇĞİÖŞÜ][a-zçğıöşü]+[’'](?:n[ıiuü]n|[ıiuü]n)(?!\w)")
_COUNTRIES = ("Brezilya", "Güney Afrika", "Meksika", "Kolombiya", "Bahreyn", "Mısır", "Endonezya", "Arjantin", "Şili", "Peru",
              "Polonya", "Macaristan", "Romanya", "Rusya", "Çin", "Hindistan", "Suudi Arabistan", "Katar", "Nijerya", "Ukrayna",
              "İtalya", "Fransa", "Almanya", "Yunanistan", "İspanya", "Filipinler", "Malezya", "Tayland", "Pakistan",
              "Kazakistan", "Umman", "Panama", "Ekvador", "Gana", "Fas", "İsrail", "Japonya", "İngiltere", "ABD")
_OTHER_NAMED = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, _COUNTRIES)) + r")(?!\w)")
# Seviye bildiren sayı: "294 baz puan seviyesinde", "235,75 baz puana düşerken", "257 baz puanda", "230,096 seviyesinde".
# "… seviyesinden başladı", "… seviyesini test etti", "… baz puana kadar", "… baz puanlık", "… baz puan yükselerek" ve
# "%7,58 seviyesinde" (faiz) seviye değildir.
_LEVEL = re.compile(r"(?<![%\d.,])(\d{1,4}(?:[.,]\d+)?)\s*(baz puan\s*)?"
                    r"(seviyesinde|seviyesine|civarında|civarına|düzeyinde|düzeyine|baz puana|baz puanda)(?![a-zçğıöşü])(?!\s*kadar)")
_NOT_FIVE = re.compile(r"(?<![\w,])(?:1|2|3|7|10|bir|iki|üç|yedi|on) yıl(?:lık| vadeli)")


def cds_level(text: str) -> float | None:
    """Türkiye 5 yıllık CDS seviyesi (baz puan); metinde birden çok geçerse sonuncusu (dönem sonu)."""
    found = None
    for s in _sentences(text):
        i = s.find("Türkiye")
        if i < 0:
            continue
        seg = s[i:]
        cuts = [m.start() for m in (_OTHER.search(seg, 1), _OTHER_NAMED.search(seg, 1)) if m]
        if cuts:
            seg = seg[:min(cuts)]
        c = seg.find("CDS")
        if c < 0 or _NOT_FIVE.search(seg[:c]):
            continue
        # Kur ya da endeks seviyesi (ör. "dolar/TL 51,27 seviyesinde") CDS aralığının dışında kalır
        vals = [v for v in (_num(m.group(1)) for m in _LEVEL.finditer(seg, c)) if 80 <= v <= 2000]
        if vals:
            found = vals[-1]
    return found


_PCT = re.compile(r"%\s?(\d{1,2}(?:[.,]\d+)?)")
_FROM = re.compile(r"[’']?(?:d|t)[ae]n(?!\w)")   # "%6,1'den %6,3'e": ilk sayı başlangıç değeridir
# Vade sayıları bir yüzdenin parçası olamaz ("%5.02, 10 yıllıklar" içindeki "02, 10 yıl" vade listesi değildir)
_TENOR_LIST = re.compile(r"(?<![\d.,%])((?:\d{1,2}, )*\d{1,2} ve \d{1,2}) yıl(?:lık| vadeli)")
_TWO = re.compile(r"(?<![\w.,%])(?:2|İki|iki) yıl(?:lık| vadeli)")
_ANY_TENOR = re.compile(r"(?<![\d.,%])\d{1,2}(?:, \d{1,2})*(?: ve \d{1,2})? yıl")


def _level_pcts(text: str, pos: int = 0) -> list:
    """Metindeki yüzde değerleri; "'den/'dan" ekli başlangıç değerleri atlanır."""
    return [m for m in _PCT.finditer(text, pos) if not _FROM.match(text, m.end())]


def euro2y(text: str) -> float | None:
    """Türkiye eurobond (Hazine eurotahvili) 2 yıllık getirisi (%); metinde birden çok geçerse sonuncusu."""
    found = None
    for s in _sentences(text):
        low = s.lower()
        if "eurotahvil" not in low and "eurobond" not in low:
            continue
        if "gelişmekte olan" in low and "Türkiye" not in s:
            continue
        val = None
        # 1) Liste: "2, 5, 10 ve 20 yıl vadeli eurotahvil getirileri sırasıyla … %6,43, %7,62, %8,10 ve %8,52 seviyelerinde"
        for m in _TENOR_LIST.finditer(s):
            tenors = [int(x) for x in re.findall(r"\d{1,2}", m.group(1))]
            pcts = _level_pcts(s, m.end())
            if 2 not in tenors or len(pcts) < len(tenors):
                continue
            ctx = s[max(0, m.start() - 60):pcts[0].start()].lower()
            if ("eurotahvil" in ctx or "eurobond" in ctx) and "ABD" not in s[m.start():pcts[0].start()]:
                val = _num(pcts[tenors.index(2)].group(1))
                break
        # 2) Tek: "İki yıllık eurotahvil getirisi … %6,005 seviyesine", "… ve 2 yıllık tahvil getirisi … %5,940 seviyesine"
        if val is None:
            for m in _TWO.finditer(s):
                b = max(s.rfind(",", 0, m.start()), s.rfind(";", 0, m.start()), s.rfind(" ve ", 0, m.start()))
                rest = s[m.end():]
                stop = _ANY_TENOR.search(rest)
                rest = rest[:stop.start()] if stop else rest
                pcts = _level_pcts(rest)
                if pcts and "ABD" not in s[b + 1:m.start()] + rest[:pcts[0].start()]:
                    val = _num(pcts[0].group(1))
                    break
        if val is not None and 0.5 <= val <= 25:
            found = val
    return found


def from_posts(items: list[dict], reader) -> list[list]:
    """Yazılardan tarih-değer serisi; aynı günde günlük kapanış raporu haftalık yazıdan önce gelir."""
    ranked = sorted(items, key=lambda p: (p["date"], 0 if "Kapanış" in p["title"] else 1))
    pts = []
    for p in ranked:
        v = reader(p["text"])
        if v is not None:
            pts.append((p["date"], round(v, 4)))
    return _series(pts)


# ------------------------------------------------------------------ hepsi

def collect(today: dt.date | None = None) -> dict:
    """Dört seri ve kaynak bilgisi; ulaşılamayan kaynak boş seri ve "errors" satırı olarak döner."""
    today = today or dt.datetime.now(TR).date()
    since = today - dt.timedelta(days=LOOKBACK_DAYS)
    out = {"asOf": today.isoformat(), "series": {}, "errors": []}

    def run(key, fn):
        try:
            return fn()
        except Exception as e:  # ağ/biçim hatası raporu durdurmaz
            out["errors"].append(f"{key}: {type(e).__name__}: {str(e)[:120]}")
            return []

    out["series"]["TR2Y"] = run("TR2Y", lambda: tr2y(since, today))
    out["series"]["US2Y"] = run("US2Y", lambda: us2y(since, today))
    # Arama akışı sayfa başına 10 yazı verir; 26 ay için günlük raporlarda ~45, haftalık yazılarda ~12 sayfa gerekir
    weekly = "Eurotahvil Piyasasında Neler Oluyor"
    daily = "Uluslararası Piyasalar Kapanış Raporu"
    items = run("İş Yatırım haftalık", lambda: posts(weekly, since, 30, weekly))
    items += run("İş Yatırım günlük", lambda: posts(daily, since, 90, daily))
    out["series"]["EURO2Y"] = from_posts(items, euro2y)
    out["series"]["CDS5Y"] = from_posts(items, cds_level)
    out["posts"] = len(items)
    return out


def summary(data: dict) -> str:
    s = data.get("series") or {}
    parts = [f"{k} {len(s.get(k) or [])} gözlem" + (f" (son {s[k][-1][0]}: {s[k][-1][1]})" if s.get(k) else "")
             for k in ("TR2Y", "EURO2Y", "US2Y", "CDS5Y")]
    return "Tahvil faizleri ve CDS: " + "; ".join(parts) + (f" · hatalar: {data['errors']}" if data.get("errors") else "")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="piyasa.json")
    ap.add_argument("--today", help="YYYY-AA-GG (deneme için)")
    args = ap.parse_args()
    data = collect(dt.date.fromisoformat(args.today) if args.today else None)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print(summary(data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

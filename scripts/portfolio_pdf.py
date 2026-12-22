"""Kişisel Portföy Raporu PDF'i (aylık e-posta için, yalnızca CI'da).

    python scripts/portfolio_pdf.py --site-url https://valaiso.github.io/tefas-quant --out portfoy-rapor.pdf

Portföy Analiz'in Supabase'indeki portfolio_state satırından okunur (Analiz'in aylık raporunun kullandığı kayıtlar ve bankadaki
tahvil / eurobond dekontları) ve yayındaki sitenin
#/portfoyrapor sayfasına tarayıcıda (window.__TQ_PORTFOLIO__) verilir; hiçbir dosyaya ya da
siteye yazılmaz, yalnızca PDF'e basılır. Günlüğe pozisyon bilgisi yazdırılmaz.

Tahvil faizleri ve Türkiye CDS'i (4. sayfa, son 24 ay) market_yields.py ile aynı anda toplanır ve sayfaya
window.__TQ_YIELDS__ olarak verilir; bir kaynağa ulaşılamazsa o göstergede "—" görünür, rapor yine basılır.

Ortam değişkenleri (GitHub Actions secret):
    SUPABASE_SERVICE_ROLE_KEY  Analiz Supabase projesinin service role anahtarı
    PORTFOLIO_USER_ID          (isteğe bağlı) portföy sahibinin kullanıcı kimliği; yoksa en son güncellenen satır
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request

SUPABASE_URL = "https://jqmfvinbzgqyitqquzdc.supabase.co"

# Baskı düzeninde her sayfanın taşması (px): sayfa taşanı kesip gizlediği için PDF'e bakmadan anlaşılmaz.
# İçeriğin alt kenarı altbilgiyi, altbilgi de sayfayı aşmamalı (bulten.js pageGap ile aynı ölçü).
FIT_JS = """[...document.querySelectorAll('.rp-page')].map((pg) => {
  const foot = pg.querySelector(':scope > footer');
  if (!foot) return 0;
  const bottom = Math.max(...[...pg.querySelectorAll(':scope > :not(footer), .bl-lc')].map((el) => el.getBoundingClientRect().bottom));
  const f = foot.getBoundingClientRect();
  return Math.ceil(Math.max(0, bottom - f.top, f.bottom - pg.getBoundingClientRect().bottom) - 0.5);
})"""


def fit_warnings(overflow: list[int]) -> list[str]:
    """Taşan her sayfa için GitHub Actions uyarısı; rapor yine gönderilir. Portföy bilgisi içermez."""
    return [f"::warning title=Portföy raporu::Sayfa {i} içeriği {px} px taşıyor; alt kısmı PDF'te kesilmiş olabilir"
            for i, px in enumerate(overflow, 1) if px > 0]


def read_state() -> dict:
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not key:
        raise SystemExit("SUPABASE_SERVICE_ROLE_KEY tanımlı değil; portföy raporu atlandı")
    q = {"select": "state_json,updated_at", "order": "updated_at.desc", "limit": "1"}
    uid = os.environ.get("PORTFOLIO_USER_ID", "").strip()
    if uid:
        q["user_id"] = f"eq.{uid}"
    req = urllib.request.Request(f"{SUPABASE_URL}/rest/v1/portfolio_state?{urllib.parse.urlencode(q)}",
                                 headers={"apikey": key, "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        rows = json.loads(r.read().decode("utf-8"))
    if not rows or not rows[0].get("state_json"):
        raise SystemExit("portfolio_state satırı bulunamadı")
    state = rows[0]["state_json"]
    snaps = {k: v for k, v in (state.get("monthlySnapshots") or {}).items() if (v or {}).get("rows")}
    if not snaps:
        raise SystemExit("Hesapta aylık pozisyon fotoğrafı yok (Analiz Panel'i bir kez açılmalı)")
    # Rapor için gerekenler: aylık fotoğraflar (son 3 ay), günlük değer kaydı, para giriş/çıkışları, temettüler,
    # tahviller (değer, kupon ve alış hareketleri sayfada Analiz Panel'deki gibi hesaplanır) ve kupon stopajı ayarı
    keep = sorted(snaps)[-3:]
    settings = state.get("settings") or {}
    return {"monthlySnapshots": {k: snaps[k] for k in keep}, "valueHistory": state.get("valueHistory") or {},
            "cashflows": state.get("cashflows") or [], "dividends": state.get("dividends") or [],
            "bonds": state.get("bonds") or [], "settings": {"bondCouponTaxPct": settings.get("bondCouponTaxPct", 0)}}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--site-url", required=True)
    ap.add_argument("--out", default="portfoy-rapor.pdf")
    ap.add_argument("--state-file", help="yerel deneme: Supabase yerine bu JSON (monthlySnapshots içeren durum)")
    ap.add_argument("--channel", help="yerel deneme: kurulu tarayıcı (ör. msedge)")
    ap.add_argument("--month", help="rapor ayı YYYY-AA (varsayılan: biten son ay)")
    ap.add_argument("--yields-file", help="yerel deneme: tahvil faizleri ve CDS bu JSON'dan (market_yields.py --out ile)")
    ap.add_argument("--no-yields", action="store_true", help="tahvil faizleri ve CDS tablosu olmadan bas")
    args = ap.parse_args()
    slim = json.load(open(args.state_file, encoding="utf-8")) if args.state_file else read_state()

    yields = None
    if not args.no_yields:
        try:
            import market_yields
            if args.yields_file:
                with open(args.yields_file, encoding="utf-8") as f:
                    yields = json.load(f)
            else:
                yields = market_yields.collect()
            print(market_yields.summary(yields))
        except Exception as e:  # piyasa verisi raporu durdurmaz
            print(f"Tahvil faizleri ve CDS alınamadı ({type(e).__name__}); tablo boş kalır", file=sys.stderr)

    from playwright.sync_api import sync_playwright

    init = f"window.__TQ_PORTFOLIO__ = {json.dumps(slim, ensure_ascii=False)};"
    if yields is not None:
        init += f"\nwindow.__TQ_YIELDS__ = {json.dumps(yields, ensure_ascii=False)};"
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=args.channel) if args.channel else p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 1600})
        page.add_init_script(init)
        page.goto(f"{args.site_url.rstrip('/')}/?t={os.getpid()}#/portfoyrapor{'?ay=' + args.month if args.month else ''}", wait_until="networkidle", timeout=90_000)
        page.wait_for_function("window.__TQ_READY__ === true && document.querySelectorAll('.rp-page').length > 0", timeout=90_000)
        page.wait_for_timeout(1500)
        page.emulate_media(media="print")
        page.wait_for_timeout(300)  # sayfa baskı düzenine göre yeniden sığdırılır (bulten.js autoFit)
        for line in fit_warnings(page.evaluate(FIT_JS)):
            print(line)
        page.pdf(path=args.out, format="A4", print_background=True, prefer_css_page_size=True,
                 margin={"top": "0", "right": "0", "bottom": "0", "left": "0"})
        n = page.evaluate("document.querySelectorAll('.rp-page').length")
        browser.close()
    print(f"Portföy raporu basıldı: {n} sayfa → {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

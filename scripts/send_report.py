"""Aylık Model Rapor e-postası: resmi yazı + PDF eki + siteye bağlantı.

    python scripts/send_report.py --site-url https://valaiso.github.io/tefas-quant --pdf model-rapor.pdf \
        [--portfolio-pdf portfoy-rapor.pdf]

Gönderim bilgileri ortam değişkenlerinden (GitHub Actions secret) okunur, depoda tutulmaz:
    MAIL_USER          gönderen Gmail adresi
    MAIL_APP_PASSWORD  o hesabın Gmail uygulama şifresi
    MAIL_TO            alıcı adres(ler)i, virgülle ayrılmış
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import smtplib
import ssl
import sys
import urllib.request
from email.message import EmailMessage
from pathlib import Path

import mail_template as mt

MONTHS = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


def _today_tr() -> dt.date:
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=3)).date()


def _last_full(dates: list[str]) -> int:
    """Son tamamlanmış ayın bitiş noktası (rapor sayfasıyla aynı kural)."""
    n = len(dates) - 1
    prev, cur = dates[n - 1][:7], dates[n][:7]
    if (cur != prev and int(dates[n][8:10]) <= 4) or cur < _today_tr().isoformat()[:7]:
        return n
    return n - 1


def _ok_pdf(path: str | None) -> bool:
    return bool(path) and Path(path).exists() and Path(path).stat().st_size > 10_000


def _subject(label: str) -> str:
    return f"TEFAS Quant | {label} Model Performans Raporu"


def _file_names(label: str) -> tuple[str, str]:
    """Eklerin dosya adları: model raporu, kişisel portföy raporu."""
    tag = label.replace(" ", "-")
    return f"TEFAS-Quant-Model-Raporu-{tag}.pdf", f"TEFAS-Quant-Portfoy-Raporu-{tag}.pdf"


def _letter(rep: dict, site_url: str, with_portfolio: bool = False) -> tuple[str, str, str]:
    """Resmi yazı: konu etiketi, HTML gövde (mail_template, "Aylık rapor" eşlemesi) ve düz metin gövde
    (tablo yok; ayrıntılar PDF ekinde)."""
    models = rep["models"]
    ref = next((m for m in models if m["kind"] == "fon"), models[0])
    e = _last_full(ref["dates"])
    month = ref["dates"][e - 1]
    label = f"{MONTHS[int(month[5:7]) - 1]} {month[:4]}"
    today = _today_tr()
    date_txt = f"{today.day} {MONTHS[today.month - 1]} {today.year}"
    link = f"{site_url}/#/modelrapor"
    paras = [
        "Sayın İlgili,",
        f"TEFAS Quant model portföylerinin {label} dönemine ait aylık performans raporu ekte bilgilerinize sunulmuştur.",
        "Raporda Güvenli, Dengeli ve Atak fon modelleri ile BES Koruyucu, Dengeli ve Büyüme modellerinin aylık getirileri; para piyasası fonları "
        "ortalaması (PPF), TÜFE, gram altın, dolar/TL ve S&P 500 (TL) ile karşılaştırmalı olarak yer almaktadır. Özet "
        "bölümünde son 12 aylık dönemsel getiriler ve aylık getiri ısı haritası, model sayfalarında ise birikimli getiri, "
        "kıyaslara göre farklar ve son 24 ayın aylık getiri tabloları bulunmaktadır.",
        *(["Ekte ayrıca kişisel portföyünüzün aynı döneme ait raporu ayrı bir dosya olarak yer almaktadır. Analiz'in aylık "
            "portföy raporu esas alınarak hazırlanan bu raporda para giriş ve çıkışlarından arındırılmış aylık getiriniz, reel "
            "getiriniz, değer köprüsü, dağılım, pozisyonlar ve risk göstergeleri TEFAS Quant model portföyleriyle (Güvenli, "
            "Dengeli, Atak ve üç BES modeli) ve kıyaslarla birlikte sunulmaktadır.",
           "Bankadaki TL tahvil ve eurobondlar portföy değerine, dağılıma ve getiriye dahil edilmiştir; kupon ve anapara "
            "ödemeleri ödeme günlerinde yazılmış, eurobondlar ile dolar nakit her günün kuruyla Türk lirasına çevrilmiştir. "
            "Türk lirası ve dolar nakit raporda ayrı kalemler olarak yer almaktadır. Son sayfada ayrıca Türkiye ve ABD 2 yıllık "
            "tahvil faizleri, Türkiye eurobond 2 yıllık faizi ve Türkiye 5 yıllık CDS'inin son 24 aylık ay sonu değerleri "
            "grafik ve tabloyla verilmektedir."] if with_portfolio else []),
        "Raporun güncel hâline aşağıdaki bağlantıdan da ulaşabilirsiniz.",
        "Bilgilerinize sunar, iyi çalışmalar dileriz.",
    ]
    note = ("Model getirileri fon fiyatlarından, vergi öncesi ve geriye dönük test olarak hesaplanmıştır; geçmiş getiri "
            "gelecekteki sonuçların göstergesi değildir. Bu e-posta ve eki yatırım tavsiyesi niteliği taşımaz.")
    ek = [f"TEFAS Quant Model Performans Raporu – {label} (PDF)"]
    if with_portfolio:
        ek.append(f"TEFAS Quant Kişisel Portföy Raporu – {label} (PDF)")

    # HTML: konu ve tarih başlığa ve künyeye taşınır; ekler imzadan sonra numarasız listede (dosya adlarıyla)
    files = [(f"TEFAS Quant Model Performans Raporu – {label}", _file_names(label)[0])]
    if with_portfolio:
        files.append((f"TEFAS Quant Kişisel Portföy Raporu – {label}", _file_names(label)[1]))
    body = [mt.paragraph(paras[0], top=26), *(mt.paragraph(t) for t in paras[1:-1]),
            mt.button("Raporu sitede aç", link),
            mt.paragraph(paras[-1], top=24), mt.signoff(top=16), mt.attachments(files)]
    html = mt.document(
        subject=_subject(label),
        preheader=f"{label} Model Performans Raporu{' ve Kişisel Portföy Raporu' if with_portfolio else ''} ektedir.",
        doc_type="Aylık Rapor",
        title=f"{label} Model Performans Raporu",
        dek=("Model raporu ve kişisel portföy raporu ekte sunulmuştur" if with_portfolio
             else "Model raporu ekte sunulmuştur"),
        meta=[("Dönem", label), ("Tarih", mt.dmy(today)), ("Ekler", f"{len(files)} PDF")],
        body=body, disclaimer=note, site_url=site_url)
    text = (f"{date_txt}\n\nKonu: {label} Model Performans Raporu\n\n" + "\n\n".join(paras)
            + f"\n\nRaporu sitede aç: {link}\n\nSaygılarımızla,\nTEFAS Quant\n\nEkler:\n" + "\n".join(f"{i + 1}. {e}" for i, e in enumerate(ek)) + f"\n{note}\n")
    return label, html, text


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--site-url", required=True)
    ap.add_argument("--pdf", default=None, help="Model Rapor PDF'i")
    ap.add_argument("--portfolio-pdf", default=None, help="Kişisel Portföy Raporu PDF'i (yoksa yalnızca model raporu gider)")
    ap.add_argument("--dry-run", action="store_true", help="göndermeden HTML'i yazdır")
    args = ap.parse_args()
    site = args.site_url.rstrip("/")

    with urllib.request.urlopen(f"{site}/data/model_report.json?t={dt.datetime.now().timestamp():.0f}", timeout=60) as r:
        rep = json.loads(r.read().decode("utf-8"))
    if not rep.get("models"):
        print("model_report.json boş; e-posta gönderilmedi", file=sys.stderr)
        return 1
    label, html, text = _letter(rep, site, with_portfolio=_ok_pdf(args.portfolio_pdf))
    if args.dry_run:
        print(html)
        return 0

    user = os.environ.get("MAIL_USER", "").strip()
    pw = os.environ.get("MAIL_APP_PASSWORD", "").replace(" ", "").strip()
    to = [a.strip() for a in os.environ.get("MAIL_TO", "").split(",") if a.strip()]
    if not (user and pw and to):
        print("MAIL_USER, MAIL_APP_PASSWORD ve MAIL_TO secret'ları tanımlı olmalı", file=sys.stderr)
        return 1

    msg = EmailMessage()
    msg["Subject"] = _subject(label)
    msg["From"] = f"TEFAS Quant <{user}>"
    msg["To"] = ", ".join(to)
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    for path, name in zip((args.pdf, args.portfolio_pdf), _file_names(label)):
        if _ok_pdf(path):
            msg.add_attachment(Path(path).read_bytes(), maintype="application", subtype="pdf", filename=name)
        elif path:
            print(f"{path} bulunamadı; bu ek gönderilmiyor", file=sys.stderr)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=60) as s:
        s.login(user, pw)
        s.send_message(msg)
    print(f"Gönderildi: {label} → {len(to)} alıcı")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

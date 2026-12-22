"""TEFAS Quant e-posta şablonu ("Kurumsal Bülten"): aylık rapor ve BES yenileme e-postalarının ortak HTML'i.

    html = document(subject=..., preheader=..., doc_type="Aylık Rapor", title=..., dek=...,
                    meta=[("Dönem", "Kasım 2026"), ("Tarih", "03.12.2026"), ("Ekler", "2 PDF")],
                    body=[paragraph("Sayın İlgili,", top=26), section(1, "Dengeli"), fund_table(rows),
                          button("Raporu sitede aç", link), signoff(), attachments(files)],
                    disclaimer=..., site_url="https://valaiso.github.io/tefas-quant")

Yapı (yukarıdan aşağı): gizli önizleme metni · lacivert antet (logo 24 px, TEFAS Quant, belge türü) ve altında 2 px
altın çizgi · serif başlık ve dek · künye şeridi (3 sütun) · paragraflar, numaralı bölümler, booktabs tablolar, düğme,
kapanış, numarasız "Ekler" listesi · yasal not ve site bağlantısı.

E-posta istemcilerinde güvenli HTML: yalnızca tablo düzeni ve satır içi stil. <style>, CSS değişkeni, flex/grid,
text-transform, arka plan görseli ve web fontu yok; renkler 6 haneli hex, her zemin hem bgcolor hem background-color
ile; Outlook için 640 px "hayalet" tablo. Büyük harf etiketler Türkçe kuralla düz metin yazılır (tr_upper): Gmail
lang="tr"yi attığı için text-transform "ÖNCEKI" yazardı. Yazı tipi yığınında Arial önde (Outlook masaüstü ilk yazı
tipini bulamazsa bütün metni Times'a düşürür); serif yalnızca başlıkta.
Karanlık mod: color-scheme light (Apple Mail açık sürümü gösterir); Gmail/Outlook kendi ters çevirmesini yapsa da her
metnin zemini açıkça verildiği, görselde yazı olmadığı ve anlam renge değil işarete/sözcüğe bağlı olduğu için metin
okunur kalır. Logo dekoratiftir (alt=""): görseller engelliyse marka yazısı canlı metin olarak kalır.

Saf fonksiyonlar, yalnızca standart kütüphane. Metin alan her parametre HTML'de kaçırılır; document(body=...) yalnızca
bu modülün ürettiği parçaları (kart tablosunun <tr> satırları) alır.
"""
from __future__ import annotations

import datetime as dt
import html as _html
from collections.abc import Iterable, Sequence

# Renkler (SPEC §2): altın yalnızca antet çizgisi ve bölüm numaraları; yeşil/kırmızı yalnızca işaretli değişimde
NAVY, GOLD, INK, DIM, MUTE = "#0b2545", "#b08d57", "#16202e", "#5f6b7a", "#8a95a3"
MID, HAIR, UP, DOWN = "#8f9bab", "#d3d9e1", "#1d6b47", "#a33a2f"
BG, WHITE, BAND_TEXT = "#eef1f4", "#ffffff", "#c3cad5"
SANS = "Arial,Helvetica,sans-serif"
SERIF = "'Times New Roman',Times,Georgia,serif"  # PDF başlıklarıyla aynı; Georgia'nın rakamları (2026) satırda oynar
SITE = "https://valaiso.github.io/tefas-quant"
LOGO_PATH = "/assets/img/logo-64.png"  # opak kare PNG (64 px), 24 px gösterilir
WIDTH = 640  # kart genişliği (px)
PAD = 28     # kart iç yan boşluğu (px): telefonda içerik ≈ 310 px
MINUS = "\u2212"
# Önizleme metninden sonra gövdenin ilk satırları gelen kutusunda görünmesin diye boş karakter dolgusu
_PREHEADER_FILL = "&zwnj;&nbsp;" * 90


# ------------------------------------------------------------------ metin yardımcıları
def esc(value) -> str:
    """HTML'de kaçırılmış metin (None -> boş)."""
    return _html.escape("" if value is None else str(value), quote=True)


def tr_upper(text: str) -> str:
    """Türkçe büyük harf: i -> İ, ı -> I, sonra upper() ("Değişim" -> "DEĞİŞİM", "Önceki" -> "ÖNCEKİ")."""
    return str(text).replace("i", "İ").replace("ı", "I").upper()


def pct(weight) -> str:
    """Ağırlık: yüzde işareti önde, ondalık virgül (%65 · %12,5)."""
    v = float(weight)
    return f"%{v:.0f}" if v.is_integer() else f"%{v:.1f}".replace(".", ",")


def dmy(value: str | dt.date | None) -> str | None:
    """Künye tarihi gg.aa.yyyy ('2026-08-31' ya da date -> '31.08.2026'); boşsa None."""
    if not value:
        return None
    d = value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value)[:10])
    return f"{d.day:02d}.{d.month:02d}.{d.year}"


def join_tr(items: Sequence[str]) -> str:
    """Türkçe sıralama: 'A', 'A ve B', 'A, B ve C'."""
    items = list(items)
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} ve {items[-1]}"


def _font(size: int, line: int, color: str, extra: str = "", family: str = SANS) -> str:
    return (f"font-family:{family};font-size:{size}px;line-height:{line}px;color:{color};"
            f"mso-line-height-rule:exactly;{extra}")


def _row(inner: str, top: int = 0, bottom: int = 0) -> str:
    """Kartın bir satırı: yan boşluklar PAD, üst/alt boşluk verilen kadar."""
    return f'<tr><td style="padding:{top}px {PAD}px {bottom}px {PAD}px;">{inner}</td></tr>\n'


def _table(inner: str, style: str = "") -> str:
    st = f' style="{style}"' if style else ""
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"{st}>{inner}</table>'


# ------------------------------------------------------------------ gövde parçaları
def paragraph(text: str, top: int = 16) -> str:
    """Gövde paragrafı 15/24 mürekkep; `top` bir önceki parçadan uzaklık (selamdan önce 26)."""
    return _row(f'<p style="margin:0;{_font(15, 24, INK)}">{esc(text)}</p>', top)


def note(text: str, top: int = 8) -> str:
    """Tablo altı kısa not, 12/18 soluk."""
    return _row(f'<p style="margin:0;{_font(12, 18, DIM)}">{esc(text)}</p>', top)


def section(no: int | None, title: str, aside: str = "", top: int = 28) -> str:
    """Bölüm başlığı: altın iki haneli numara (01, 02 …; None = numarasız) · kalın lacivert başlık · sağda yan not."""
    num = "" if no is None else (
        f'<td width="28" valign="baseline" style="width:28px;{_font(13, 20, GOLD, "font-weight:bold;letter-spacing:1px;")}">'
        f"{no:02d}</td>")
    side = (f'<td align="right" valign="baseline" style="padding-left:12px;{_font(12, 18, DIM, "white-space:nowrap;")}">'
            f"{esc(aside)}</td>") if aside else ""
    head = f'<td valign="baseline" style="{_font(16, 20, NAVY, "font-weight:bold;")}">{esc(title)}</td>'
    return _row(_table(f"<tr>{num}{head}{side}</tr>"), top)


def _booktabs(head: Sequence[tuple[str, str, int | None]], body_rows: str, top: int = 8) -> str:
    """Üç çizgili tablo: üstte 1 px lacivert, başlık altında 1 px gri, sonda 10 px boşluk ve 1 px lacivert.
    head: (başlık, hizalama, genişlik px | None) — başlıklar Türkçe büyük harfe çevrilir."""
    cells = []
    for label, align, width in head:
        w_attr, w_css = (f' width="{width}"', f"width:{width}px;") if width else ("", "")
        cells.append(
            f'<td align="{align}" valign="bottom"{w_attr} style="{w_css}border-top:1px solid {NAVY};'
            f'border-bottom:1px solid {MID};padding:8px 0 6px 0;'
            f'{_font(10, 14, DIM, "font-weight:bold;letter-spacing:1.5px;white-space:nowrap;")}">{esc(tr_upper(label))}</td>')
    end = (f'<tr><td colspan="{len(head)}" height="10" style="height:10px;border-bottom:1px solid {NAVY};'
           f'font-size:0;line-height:0;">&nbsp;</td></tr>')
    return _row(_table(f"<tr>{''.join(cells)}</tr>\n{body_rows}{end}", "border-collapse:collapse;"), top)


def change_html(tag: str) -> str:
    """Sepet değişimi: '+15 puan' yeşil, '−5 puan' kırmızı (işaret her zaman yazılı), 'yeni' kalın lacivert, 'aynı' soluk."""
    t = str(tag or "")
    if t.startswith("+"):
        return f'<span style="color:{UP};">{esc(t)}</span>'
    if t.startswith((MINUS, "-")):
        return f'<span style="color:{DOWN};">{esc(t)}</span>'
    if t == "yeni":
        return f'<span style="color:{NAVY};font-weight:bold;">yeni</span>'
    return f'<span style="color:{DIM};">{esc(t)}</span>'


def fund_table(rows: Iterable[dict], change: bool = True) -> str:
    """Booktabs fon tablosu; her fon iki satır: (1) kod · oran · değişim, (2) resmi fon adı bütün genişlikte (telefonda
    sarar, sütunları daraltmaz). rows: {"c": kod, "n": ad, "w": yüzde, "tag": "+15 puan" | "−5 puan" | "yeni" | "aynı"}.
    change=False: değişim sütunu yok (önceki sepet yoksa, ilk kurulum)."""
    head: list[tuple[str, str, int | None]] = [("Fon", "left", None), ("Oran", "right", 64)]
    if change:
        head.append(("Değişim", "right", 96))
    out = []
    for i, r in enumerate(rows):
        top = 9 if i == 0 else 10
        cells = [
            f'<td valign="baseline" style="padding:{top}px 0 0 0;'
            f'{_font(14, 20, NAVY, "font-weight:bold;letter-spacing:0.5px;")}">{esc(r["c"])}</td>',
            f'<td align="right" valign="baseline" width="64" style="width:64px;padding:{top}px 0 0 0;'
            f'{_font(14, 20, INK, "font-weight:bold;white-space:nowrap;")}">{esc(pct(r["w"]))}</td>']
        if change:
            cells.append(f'<td align="right" valign="baseline" width="96" style="width:96px;padding:{top}px 0 0 0;'
                         f'{_font(13, 20, INK, "white-space:nowrap;")}">{change_html(r.get("tag", ""))}</td>')
        out.append(f"<tr>{''.join(cells)}</tr>\n")
        name = r.get("n")
        if name and name != r["c"]:
            out.append(f'<tr><td colspan="{len(head)}" style="padding:1px 0 0 0;{_font(12, 17, DIM)}">{esc(name)}</td></tr>\n')
    return _booktabs(head, "".join(out))


def removed_line(removed: Iterable[dict], label: str = "Sepetten çıkan") -> str:
    """Tablonun altında tek soluk satır: 'Sepetten çıkan: KEH (%15) · BNO (%15)'. Boşsa hiçbir şey."""
    items = [f"{r['c']} ({pct(r['w'])})" for r in removed]
    return note(f"{label}: {' · '.join(items)}") if items else ""


def button(label: str, href: str, top: int = 24) -> str:
    """Köşesiz lacivert düğme; bağlantı kalın beyaz, sonunda ok."""
    return _row(
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
        f'<td bgcolor="{NAVY}" style="background-color:{NAVY};padding:12px 22px;">'
        f'<a href="{esc(href)}" target="_blank" style="{_font(14, 20, WHITE, "font-weight:bold;text-decoration:none;display:inline-block;")}">'
        f"{esc(label)}&nbsp;&rarr;</a></td></tr></table>", top)


def signoff(name: str = "TEFAS Quant", top: int = 26) -> str:
    """Kapanış: 'Saygılarımızla,' ve kalın lacivert imza."""
    return _row(f'<p style="margin:0;{_font(15, 24, INK)}">Saygılarımızla,<br>'
                f'<strong style="font-weight:bold;color:{NAVY};">{esc(name)}</strong></p>', top)


def attachments(files: Iterable[tuple[str, str]], title: str = "Ekler") -> str:
    """Numarasız "Ekler" bölümü (imzadan sonra, resmi yazışma düzeni): # · belge adı kalın + dosya adı ikinci satırda ·
    TÜR (dosya uzantısı). files: (belge adı, dosya adı)."""
    out = []
    for i, (name, file) in enumerate(files, 1):
        top = 9 if i == 1 else 10
        kind = file.rsplit(".", 1)[-1].upper() if "." in file else ""
        out.append(
            f'<tr><td width="22" valign="baseline" style="width:22px;padding:{top}px 0 0 0;{_font(13, 20, MUTE)}">{i}</td>'
            f'<td valign="baseline" style="padding:{top}px 0 0 0;{_font(14, 20, INK, "font-weight:bold;")}">{esc(name)}</td>'
            f'<td align="right" valign="baseline" width="44" style="width:44px;padding:{top}px 0 0 0;'
            f'{_font(12, 20, DIM, "letter-spacing:1px;")}">{esc(kind)}</td></tr>\n'
            f'<tr><td width="22" style="width:22px;font-size:0;line-height:0;">&nbsp;</td>'
            f'<td colspan="2" style="padding:1px 0 0 0;{_font(12, 17, DIM)}">{esc(file)}</td></tr>\n')
    return section(None, title) + _booktabs([("#", "left", 22), ("Belge", "left", None), ("Tür", "right", 44)], "".join(out))


# ------------------------------------------------------------------ belge
def _masthead(doc_type: str, logo: str) -> str:
    """Lacivert antet: logo 24 px · TEFAS Quant · sağda belge türü (Türkçe büyük harf); altında 2 px altın çizgi."""
    return (
        f'<tr><td bgcolor="{NAVY}" style="background-color:{NAVY};border-bottom:2px solid {GOLD};padding:12px {PAD}px;">'
        + _table(
            '<tr><td width="34" valign="middle" style="width:34px;">'
            f'<img src="{esc(logo)}" width="24" height="24" alt="" style="display:block;width:24px;height:24px;'
            f'border:0;outline:none;text-decoration:none;color:{NAVY};background-color:{NAVY};"></td>'
            f'<td valign="middle" style="{_font(15, 20, WHITE, "font-weight:bold;white-space:nowrap;")}">TEFAS Quant</td>'
            f'<td align="right" valign="middle" style="padding-left:16px;'
            f'{_font(10, 14, BAND_TEXT, "font-weight:bold;letter-spacing:1.8px;")}">{esc(tr_upper(doc_type))}</td></tr>')
        + "</td></tr>\n")


def _title(title: str, dek: str) -> str:
    return _row(f'<h1 style="margin:0;{_font(27, 32, NAVY, "font-weight:normal;", SERIF)}">{esc(title)}</h1>'
                f'<p style="margin:6px 0 0 0;{_font(14, 20, DIM)}">{esc(dek)}</p>', 28)


def _meta(items: Sequence[tuple[str, str | None]]) -> str:
    """Künye şeridi: eşit sütunlar, her birinin üstünde 1 px lacivert çizgi; etiket büyük harf, değer lacivert.
    Değer None ise soluk '—'."""
    if not items:
        return ""
    share = 96 // len(items)
    cells = []
    for i, (label, value) in enumerate(items):
        if i:
            cells.append('<td width="14" style="width:14px;font-size:0;line-height:0;">&nbsp;</td>')
        shown = (f'<div style="{_font(14, 20, NAVY, "padding-top:2px;")}">{esc(value)}</div>' if value
                 else f'<div style="{_font(14, 20, MUTE, "padding-top:2px;")}">&mdash;</div>')
        cells.append(
            f'<td valign="top" width="{share}%" style="width:{share}%;border-top:1px solid {NAVY};padding:7px 0 0 0;">'
            f'<div style="{_font(10, 14, DIM, "font-weight:bold;letter-spacing:1.5px;")}">{esc(tr_upper(label))}</div>'
            f"{shown}</td>")
    return _row(_table(f"<tr>{''.join(cells)}</tr>"), 22)


def _footer(disclaimer: str, site: str) -> str:
    shown = site.split("://", 1)[-1]
    return _row(_table(
        f'<tr><td style="border-top:1px solid {HAIR};padding-top:12px;{_font(12, 18, DIM)}">{esc(disclaimer)}<br>'
        f'<a href="{esc(site)}/" target="_blank" style="color:{NAVY};text-decoration:underline;">{esc(shown)}</a></td></tr>'),
        32, 28)


def document(*, subject: str, preheader: str, doc_type: str, title: str, dek: str,
             meta: Sequence[tuple[str, str | None]], body: Iterable[str], disclaimer: str,
             site_url: str = SITE, logo_url: str | None = None) -> str:
    """Bütün e-posta (HTML). body: bu modülün parça fonksiyonlarının çıktıları, sırayla."""
    site = (site_url or SITE).rstrip("/")
    logo = logo_url or f"{site}{LOGO_PATH}"
    rows = _masthead(doc_type, logo) + _title(title, dek) + _meta(meta) + "".join(body) + _footer(disclaimer, site)
    return f"""<!DOCTYPE html>
<html lang="tr" dir="ltr" xmlns="http://www.w3.org/1999/xhtml" xmlns:o="urn:schemas-microsoft-com:office:office" style="color-scheme:light;">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="X-UA-Compatible" content="IE=edge">
<meta name="x-apple-disable-message-reformatting">
<meta name="format-detection" content="telephone=no, date=no, address=no, email=no, url=no">
<meta name="color-scheme" content="light">
<meta name="supported-color-schemes" content="light">
<title>{esc(subject)}</title>
<!--[if mso]><xml><o:OfficeDocumentSettings><o:AllowPNG/><o:PixelsPerInch>96</o:PixelsPerInch></o:OfficeDocumentSettings></xml><![endif]-->
</head>
<body bgcolor="{BG}" style="margin:0;padding:0;width:100%;background-color:{BG};-webkit-text-size-adjust:100%;-ms-text-size-adjust:100%;">
<div style="display:none;font-size:1px;line-height:1px;max-height:0;max-width:0;opacity:0;overflow:hidden;mso-hide:all;color:{BG};">{esc(preheader)}{_PREHEADER_FILL}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{BG}" style="background-color:{BG};">
<tr><td align="center" style="padding:24px 12px;">
<!--[if mso]><table role="presentation" width="{WIDTH}" align="center" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->
<table role="presentation" lang="tr" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{WHITE}" style="max-width:{WIDTH}px;background-color:{WHITE};">
{rows}</table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr>
</table>
</body>
</html>
"""

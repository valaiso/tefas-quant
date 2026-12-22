"""TEFAS Quant e-posta şablonu: gönderilen bütün rapor e-postaları (aylık rapor, BES yenileme) aynı düz, resmî yazıdır;
raporun kendisi ekteki PDF'tir. Yapıyı sahibi seçti: grafik, tablo, afiş başlık ve künye şeridi yok; her konu kendi
paragrafında; konular arasında bol boşluk, aynı konunun cümleleri arasında boşluk yok. Ayrıntıyı yazıya değil rapora koy.

    html, text = letter(subject=..., preheader=..., doc_type="Model Portföy Raporu", date="3 Aralık 2026",
                        konu="Kasım 2026 Model Performans Raporu", paras=["Sayın İlgili,", ...], link=...,
                        closing="Bilgilerinize sunar, ...", files=["TEFAS Quant ... (PDF)"], note=...)

Yapı (yukarıdan aşağı): gizli önizleme metni · TEFAS Quant ve belge türü, altında 2 px altın çizgi · sağda tarih ·
Konu · paragraflar · siteye bağlantı düğmesi · kapanış cümlesi · Saygılarımızla / TEFAS Quant · Ekler ve yasal not.
HTML ve düz metin aynı paragraflardan üretilir.

E-posta istemcilerinde güvenli HTML: yalnızca tablo düzeni ve satır içi stil. <style>, CSS değişkeni, flex/grid,
text-transform, görsel ve web fontu yok; renkler 6 haneli hex, zemin hem bgcolor hem background-color ile; Outlook için
640 px "hayalet" tablo. Büyük harf etiket Türkçe kuralla düz metin yazılır (tr_upper): Gmail lang="tr"yi attığı için
text-transform "PORTFÖYLERI" yazardı. Yazı tipi yığınında Segoe UI önde: PDF'lerdeki Noto Sans'a en yakın sistem yazı
tipi (Outlook masaüstü ilk yazı tipini bulamazsa bütün metni Times'a düşürür; Segoe UI her Windows'ta var).
Segoe UI olmayan cihazda Arial / Helvetica görünür.

Saf fonksiyonlar, yalnızca standart kütüphane. Metin alan her parametre HTML'de kaçırılır.
"""
from __future__ import annotations

import html as _html
from collections.abc import Sequence

NAVY, GOLD, INK, DIM, HAIR, WHITE = "#0b2545", "#b08d57", "#16202e", "#5f6b7a", "#d3d9e1", "#ffffff"
SANS = "'Segoe UI',Arial,Helvetica,sans-serif"
WIDTH = 640  # yazının genişliği (px)
SIZE, LINE = 17, 29  # yazı boyu ve satır yüksekliği (px)
GAP = 48  # paragraflar arasındaki boşluk (px): yaklaşık bir buçuk boş satır (sahibinin isteği: ferah yazı)
# Önizleme metninden sonra gövdenin ilk satırları gelen kutusunda görünmesin diye boş karakter dolgusu
_PREHEADER_FILL = "&zwnj;&nbsp;" * 90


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


def join_tr(items: Sequence[str]) -> str:
    """Türkçe sıralama: 'A', 'A ve B', 'A, B ve C'."""
    items = list(items)
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} ve {items[-1]}"


def _font(size: int, line: int, color: str, extra: str = "") -> str:
    return (f"font-family:{SANS};font-size:{size}px;line-height:{line}px;color:{color};"
            f"mso-line-height-rule:exactly;{extra}")


def _row(inner: str, top: int = 0, align: str = "left") -> str:
    return f'<tr><td align="{align}" style="padding:{top}px 0 0 0;">{inner}</td></tr>\n'


def _p(inner: str, size: int = SIZE, line: int = LINE, color: str = INK) -> str:
    return f'<p style="margin:0;{_font(size, line, color)}">{inner}</p>'


def _para(t: str) -> str:
    """Yazının bir paragrafı: \\n aynı paragrafta yeni satır açar; "PPF %100" satır sonunda bölünmez."""
    return _p(esc(t).replace(" %", "&nbsp;%").replace("\n", "<br>"))


def _button(label: str, href: str) -> str:
    return ('<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td bgcolor="{NAVY}" style="background-color:{NAVY};padding:10px 20px;">'
            f'<a href="{esc(href)}" target="_blank" style="{_font(16, 24, WHITE, "font-weight:bold;text-decoration:none;display:inline-block;")}">'
            f"{esc(label)}&nbsp;&rarr;</a></td></tr></table>")


def letter(*, subject: str, preheader: str, doc_type: str, date: str, konu: str,
           paras: Sequence[str], link: str, closing: str, files: Sequence[str], note: str, link_label: str = "Raporu sitede aç",
           sign: str = "TEFAS Quant") -> tuple[str, str]:
    """Resmî yazı: (HTML, düz metin). paras selamla başlar; files ek PDF'lerin adları (boşsa "Ekler" yazılmaz)."""
    ekler = "".join(_row(_p(f"{i}. {esc(f)}", 14, 22, DIM), 8) for i, f in enumerate(files, 1))
    rows = "".join([
        f'<tr><td style="border-bottom:2px solid {GOLD};padding:0 0 14px 0;">'
        f'<div style="{_font(21, 28, NAVY, "font-weight:bold;")}">TEFAS Quant</div>'
        f'<div style="{_font(12, 18, DIM, "letter-spacing:1.5px;")}">{esc(tr_upper(doc_type))}</div></td></tr>\n',
        _row(_p(esc(date), color=DIM), 28, "right"),
        _row(_p(f'<strong style="font-weight:bold;">Konu:</strong> {esc(konu)}'), 28),
        *(_row(_para(t), GAP) for t in paras),
        _row(_button(link_label, link), GAP),
        _row(_p(esc(closing)), GAP),
        _row(_p(f'Saygılarımızla,<br><strong style="font-weight:bold;">{esc(sign)}</strong>'), GAP),
        f'<tr><td height="{GAP}" style="height:{GAP}px;border-bottom:1px solid {HAIR};font-size:0;line-height:0;">&nbsp;</td></tr>\n',
        _row(_p('<strong style="font-weight:bold;">Ekler:</strong>', 14, 22, DIM), 24) + ekler if files else "",
        _row(_p(esc(note), 13, 22, DIM), 24),
    ])
    body_html = f"""<!DOCTYPE html>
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
<body bgcolor="{WHITE}" style="margin:0;padding:0;width:100%;background-color:{WHITE};-webkit-text-size-adjust:100%;-ms-text-size-adjust:100%;">
<div style="display:none;font-size:1px;line-height:1px;max-height:0;max-width:0;opacity:0;overflow:hidden;mso-hide:all;color:{WHITE};">{esc(preheader)}{_PREHEADER_FILL}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{WHITE}" style="background-color:{WHITE};">
<tr><td align="left" style="padding:20px 16px 28px 16px;">
<!--[if mso]><table role="presentation" width="{WIDTH}" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->
<table role="presentation" lang="tr" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{WHITE}" style="max-width:{WIDTH}px;background-color:{WHITE};">
{rows}</table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr>
</table>
</body>
</html>
"""
    ek_text = "Ekler:\n" + "\n".join(f"{i}. {f}" for i, f in enumerate(files, 1)) + "\n\n" if files else ""
    body_text = (f"{date}\n\nKonu: {konu}\n\n" + "\n\n".join(paras) + f"\n\n{link_label}: {link}\n\n{closing}\n\n"
                 f"Saygılarımızla,\n{sign}\n\n{ek_text}{note}\n")
    return body_html, body_text

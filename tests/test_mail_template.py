"""E-posta şablonu (scripts/mail_template.py) ve iki e-posta: resmî yazı düzeni, kaçırma, istemci güvenliği, Türkçe büyük
harf, örnek veriden derleme, düz metin ve telefon bildirimi sınırları (ağa çıkmaz, göndermez)."""
import datetime as dt
import re
import unittest
from unittest import mock

import tests  # noqa: F401
import bes_notify as bn
import mail_template as mt
import send_report as sr

GMAIL_CLIP = 102 * 1024  # Gmail bu boyutun üstündeki HTML'i keser ("İletinin tamamını görüntüle")


def bes_model():
    def prof(label, history):
        return {"label": label, "formed": "2026-12-31", "entry": "2027-01-04", "history": history,
                "basket": [{"c": c, "w": w, "n": f"{c} EMEKLİLİK FONU"} for c, w in history[-1]["items"]]}
    return {"asOf": "2027-01-04", "nextRebalance": "2027-02-26", "profiles": {
        "koruyucu": prof("Koruyucu", [{"date": "2026-10-30", "items": [["PPF", 100]]},
                                      {"date": "2026-12-31", "items": [["PPF", 100]]}]),
        "dengeli": prof("Dengeli", [{"date": "2026-10-30", "items": [["GCN", 20], ["CFA", 15], ["PPF", 65]]},
                                    {"date": "2026-12-31", "items": [["GCN", 25], ["KEH", 25], ["PPF", 50]]}]),
        "buyume": prof("Büyüme", [{"date": "2026-12-31", "items": [["GCN", 50], ["A&B", 50]]}]),
    }}


def monthly(with_portfolio=True):
    rep = {"models": [{"kind": "fon", "dates": ["2026-10-01", "2026-11-02", "2026-12-01", "2026-12-02"]}]}
    with mock.patch.object(sr, "_today_tr", return_value=dt.date(2026, 12, 3)):
        return sr._letter(rep, "https://example.org/tefas-quant", with_portfolio=with_portfolio)


def styles(html):
    return re.findall(r'style="([^"]*)"', html)


class Text(unittest.TestCase):
    def test_turkish_uppercase(self):
        self.assertEqual(mt.tr_upper("Değişim"), "DEĞİŞİM")
        self.assertEqual(mt.tr_upper("Önceki yenileme"), "ÖNCEKİ YENİLEME")
        self.assertEqual(mt.tr_upper("ılık iş"), "ILIK İŞ")
        self.assertEqual(mt.tr_upper("Tür"), "TÜR")

    def test_formats(self):
        self.assertEqual(mt.pct(65), "%65")
        self.assertEqual(mt.pct(100.0), "%100")
        self.assertEqual(mt.pct(12.5), "%12,5")
        self.assertEqual(mt.join_tr(["Koruyucu", "Dengeli", "Büyüme"]), "Koruyucu, Dengeli ve Büyüme")
        self.assertEqual(mt.join_tr(["Dengeli"]), "Dengeli")


class Escaping(unittest.TestCase):
    def test_every_text_input_is_escaped(self):
        html, text = mt.letter(
            subject="A&B konu", preheader="A&B önizleme", doc_type="A&B tür", date="A&B gün", konu="A&B <konu>",
            paras=["A&B selam", "A&B paragraf"], link="https://example.org/?a=1&b=2", link_label="A&B düğme",
            closing="A&B kapanış", files=["A&B belge (PDF)"], note="A&B not", sign="A&B imza")
        self.assertNotIn("A&B", html)
        self.assertIn("A&amp;B &lt;konu&gt;", html)
        self.assertIn('href="https://example.org/?a=1&amp;b=2"', html)
        self.assertEqual(html.count("A&amp;B"), 12)
        self.assertIn("Konu: A&B <konu>", text)  # düz metin olduğu gibi


def bes_mail(with_pdf=True, model=None):
    with mock.patch.object(bn, "today_tr", return_value=dt.date(2027, 1, 4)):
        return bn.email_parts(bn.notice(model or bes_model()), "https://example.org/tefas-quant/", with_pdf)


class FormalLetter(unittest.TestCase):
    """Gönderilen her rapor e-postası aynı düz, resmî yazıdır; ayrıntı ekteki PDF'tedir."""
    def setUp(self):
        self.mails = {"bes": bes_mail()[1:], "aylık": monthly()[1:]}

    def test_no_css_that_mail_clients_drop(self):
        for html, _ in self.mails.values():
            low = html.lower()
            for bad in ("<style", "text-transform", "@font-face", "@import", "fonts.googleapis", "var(--",
                        "background-image", "<link", "<script", "<img"):
                self.assertNotIn(bad, low)
            for st in styles(html):
                self.assertNotRegex(st, r"\b(flex|grid)\b", st)
            for fam in re.findall(r"font-family:([^;\"]*)", html):
                self.assertTrue(fam.startswith("'Segoe UI',Arial,"), fam)  # Outlook: ilk yazı tipi Windows'ta olmalı
            self.assertIn('<meta name="color-scheme" content="light">', html)
            self.assertIn("<!--[if mso]><table", html)                 # Outlook hayalet tablosu
            self.assertIn("mso-hide:all", html)                        # gizli önizleme metni
            self.assertIn(f"border-bottom:2px solid {mt.GOLD}", html)  # başlığın altında 2 px altın çizgi
            self.assertLess(len(html.encode("utf-8")), GMAIL_CLIP)

    def test_letter_order(self):
        for name, (html, text) in self.mails.items():
            for body in (html[html.index("<table"):], text):
                parts = ["Konu:", "Sayın İlgili,", "ekte bilgilerinize sunulmuştur", "Raporu sitede aç", "Bilgilerinize sunar",
                         "Saygılarımızla,", "Ekler:", "(PDF)", "yatırım tavsiyesi"]
                at = [body.find(p) for p in parts]
                self.assertNotIn(-1, at, (name, parts[at.index(-1)] if -1 in at else ""))
                self.assertEqual(at, sorted(at), name)
            self.assertNotIn("<h1", html)  # afiş başlık yok

    def test_paragraphs_stay_short_and_airy(self):
        for name, (html, text) in self.mails.items():
            body = text[text.index("Sayın İlgili,"):text.index("Raporu sitede aç")]
            for para in body.strip().split("\n\n"):
                self.assertLessEqual(len(para), 400, (name, para))  # uzun paragraf telefonda duvar gibi görünür
            self.assertLessEqual(len(body), 1200, name)
            self.assertIn(f"font-size:{mt.SIZE}px;line-height:{mt.LINE}px", html)
            self.assertGreaterEqual(html.count(f"padding:{mt.GAP}px 0 0 0;"), 6, name)

    def test_doc_type_is_uppercase_in_turkish(self):
        self.assertIn(">BES MODEL PORTFÖYLERİ<", self.mails["bes"][0])
        self.assertIn(">MODEL PORTFÖY RAPORU<", self.mails["aylık"][0])


class Emails(unittest.TestCase):
    def test_monthly_letter(self):
        label, html, text = monthly()
        self.assertEqual(label, "Kasım 2026")
        self.assertIn(">3 Aralık 2026<", html)
        self.assertIn("S&amp;P 500", html)
        self.assertIn('href="https://example.org/tefas-quant/#/modelrapor"', html)
        self.assertEqual(sr._subject(label), "TEFAS Quant | Kasım 2026 Model Performans Raporu")
        self.assertTrue(text.startswith("3 Aralık 2026\n\nKonu: Kasım 2026 Model Performans Raporu\n\nSayın İlgili,"))
        self.assertIn("Raporu sitede aç: https://example.org/tefas-quant/#/modelrapor", text)
        for body in (html, text):
            self.assertIn("1. TEFAS Quant Model Performans Raporu – Kasım 2026 (PDF)", body)
            self.assertIn("2. TEFAS Quant Kişisel Portföy Raporu – Kasım 2026 (PDF)", body)
            self.assertIn("ekte yer almaktadır. Kişisel portföy raporunda", body)  # kişisel portföy tek paragraf (sahibinin isteği)
            self.assertIn("birlikte sunulmaktadır. Bankadaki TL tahvil", body)

    def test_monthly_letter_without_portfolio(self):
        _, html, text = monthly(with_portfolio=False)
        for body in (html, text):
            self.assertIn("1. TEFAS Quant Model Performans Raporu", body)
            self.assertNotIn("Kişisel Portföy Raporu", body)

    def test_bes_letter(self):
        subject, html, text = bes_mail()
        self.assertEqual(subject, "TEFAS Quant | BES Model Portföyleri Yenileme Raporu – 31 Aralık 2026")
        self.assertTrue(text.startswith("4 Ocak 2027\n\nKonu: BES Model Portföyleri Yenileme Raporu – 31 Aralık 2026\n\nSayın İlgili,"))
        for fact in ("(Koruyucu, Dengeli ve Büyüme) 31 Aralık 2026 kapanış fiyatlarıyla yeniden kurulmuştur",
                     "Koruyucu modelinin sepeti değişmemiştir: PPF %100.",
                     "Dengeli modelinin yeni sepeti: PPF %50, GCN %25, KEH %25. Sepete giren: KEH. Sepetten çıkan: CFA (%15).",
                     "Büyüme modelinin sepeti ilk kez kurulmuştur: A&B %50, GCN %50.",
                     "bir önceki yenilemeye (30 Ekim 2026) göre", "Bir sonraki yenileme 26 Şubat 2027",
                     "https://example.org/tefas-quant/#/besrapor",
                     "1. TEFAS Quant BES Model Portföyleri Yenileme Raporu – 31 Aralık 2026 (PDF)"):
            self.assertIn(fact, text)
            self.assertIn(mt.esc(fact), html.replace("&nbsp;%", " %"))
        self.assertIn("PPF %100.\nDengeli modelinin yeni sepeti", text)  # her model kendi satırında, arada boşluk yok (sahibinin isteği)
        self.assertIn("&nbsp;%100.<br>Dengeli modelinin yeni sepeti", html)
        self.assertIn("GCN %50.\nPPF, kendi emeklilik şirketinizin", text)

    def test_bes_letter_without_pdf_says_so(self):
        _, html, text = bes_mail(with_pdf=False)
        for body in (html, text):
            self.assertIn("PDF dosyası bu kez hazırlanamadığı için", body)
            self.assertNotIn("ekte bilgilerinize", body)
            self.assertNotIn("Ekler:", body)
            self.assertNotIn("ve eki", body)

    def test_first_ever_formation(self):
        m = bes_model()
        for p in m["profiles"].values():
            p["history"] = p["history"][-1:]
        _, _, text = bes_mail(model=m)
        self.assertEqual(text.count("sepeti ilk kez kurulmuştur"), 3)
        self.assertIn("kapanış fiyatlarıyla kurulmuştur.", text)
        self.assertNotIn("bir önceki yenilemeye", text)


class Push(unittest.TestCase):
    def test_bes_push_within_limits(self):
        p = bn.push_message(bn.notice(bes_model()))
        self.assertLessEqual(len(p["title"]), 45)
        self.assertLessEqual(len(f"[Deneme] {p['title']}"), 45)
        lines = p["body"].split("\n")
        self.assertEqual(lines[0], "31 Aralık 2026 yenilemesi")
        self.assertEqual(lines[-1], "Sonraki yenileme: 26 Şubat 2027")
        self.assertIn("Büyüme: A&B %50 · GCN %50", lines)
        self.assertTrue(all(len(line) <= bn.PUSH_LINE for line in lines), lines)
        self.assertEqual((p["tag"], p["url"]), ("tq-bes-2026-12-31", "/tefas-quant/#/bes?tab=model"))

    def test_long_basket_breaks_between_funds(self):
        funds = ["PPF %40", "GCN %20", "KEH %15", "BNO %15", "CFA %10"]
        lines = bn._basket_lines("Dengeli", funds)
        self.assertEqual(lines, ["Dengeli: PPF %40 · GCN %20 ·", "KEH %15 · BNO %15 · CFA %10"])
        self.assertTrue(all(len(line) <= bn.PUSH_LINE for line in lines))
        self.assertEqual(bn._basket_lines("Dengeli", ["PPF %65", "CFA %20", "GCN %15"]),
                         ["Dengeli: PPF %65 · CFA %20 · GCN %15"])  # tam 36 karakter: tek satır
        self.assertEqual(bn._basket_lines("Koruyucu", ["PPF %100"], " (değişmedi)"), ["Koruyucu: PPF %100 (değişmedi)"])


if __name__ == "__main__":
    unittest.main()

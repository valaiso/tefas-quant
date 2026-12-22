"""E-posta şablonu (scripts/mail_template.py) ve iki e-posta: kaçırma, istemci güvenliği, Türkçe büyük harf, örnek
veriden derleme, düz metin ve telefon bildirimi sınırları (ağa çıkmaz, göndermez)."""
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
        self.assertEqual(mt.dmy("2026-08-31"), "31.08.2026")
        self.assertEqual(mt.dmy(dt.date(2027, 1, 4)), "04.01.2027")
        self.assertIsNone(mt.dmy(None))
        self.assertEqual(mt.join_tr(["Koruyucu", "Dengeli", "Büyüme"]), "Koruyucu, Dengeli ve Büyüme")
        self.assertEqual(mt.join_tr(["Dengeli"]), "Dengeli")

    def test_change_colours_keep_the_sign(self):
        self.assertIn(mt.UP, mt.change_html("+15 puan"))
        self.assertIn(mt.DOWN, mt.change_html("−5 puan"))
        self.assertIn(">−5 puan<", mt.change_html("−5 puan"))
        self.assertIn("font-weight:bold", mt.change_html("yeni"))
        self.assertIn(mt.DIM, mt.change_html("aynı"))


class Escaping(unittest.TestCase):
    def test_every_text_input_is_escaped(self):
        rows = [{"c": "A&B", "n": "A&B <EMEKLİLİK> FONU", "w": 50, "tag": "yeni"}]
        html = mt.document(
            subject="A&B konu", preheader="A&B önizleme", doc_type="A&B tür", title="A&B başlık", dek="A&B dek",
            meta=[("A&B", "A&B değer")], disclaimer="A&B not", site_url="https://example.org/a&b",
            body=[mt.paragraph("A&B paragraf"), mt.section(1, "A&B bölüm", "A&B yan not"), mt.fund_table(rows),
                  mt.removed_line([{"c": "A&B", "w": 15}]), mt.button("A&B düğme", "https://example.org/?a=1&b=2"),
                  mt.signoff("A&B"), mt.attachments([("A&B belge", "A&B.pdf")])])
        self.assertNotIn("A&B", html)
        self.assertNotIn("<EMEKLİLİK>", html)
        self.assertIn("A&amp;B &lt;EMEKLİLİK&gt; FONU", html)
        self.assertIn('href="https://example.org/?a=1&amp;b=2"', html)
        self.assertGreaterEqual(html.count("A&amp;B"), 16)

    def test_bes_fund_code_and_name_escaped(self):
        _, html, _ = bn.email_parts(bn.notice(bes_model()), "https://example.org/tefas-quant/")
        self.assertIn("A&amp;B EMEKLİLİK FONU", html)
        self.assertNotIn("A&B", html)


class EmailSafe(unittest.TestCase):
    def setUp(self):
        self.bes = bn.email_parts(bn.notice(bes_model(), {"CFA": "CFA ALTIN EMEKLİLİK FONU"}), "https://example.org/tefas-quant")[1]
        self.month = monthly()[1]

    def test_no_css_that_mail_clients_drop(self):
        for html in (self.bes, self.month):
            low = html.lower()
            for bad in ("<style", "text-transform", "@font-face", "@import", "fonts.googleapis", "var(--",
                        "background-image", "<link", "<script"):
                self.assertNotIn(bad, low)
            for st in styles(html):
                self.assertNotRegex(st, r"\b(flex|grid)\b", st)
            for fam in re.findall(r"font-family:([^;\"]*)", html):
                self.assertTrue(fam.startswith(("Arial,", "'Times New Roman',")), fam)  # Outlook: ilk yazı tipi Windows'ta olmalı

    def test_structure(self):
        for html in (self.bes, self.month):
            self.assertIn('<meta name="color-scheme" content="light">', html)
            self.assertIn("<!--[if mso]><table", html)                 # Outlook hayalet tablosu
            self.assertIn("max-width:640px", html)
            self.assertIn("mso-hide:all", html)                        # gizli önizleme metni
            self.assertIn(f"border-bottom:2px solid {mt.GOLD}", html)  # antet altında 2 px altın çizgi
            self.assertRegex(html, r'<img src="https://example\.org/tefas-quant/assets/img/logo-64\.png" width="24" height="24" alt=""')
            self.assertIn('href="https://example.org/tefas-quant/"', html)
            self.assertLess(len(html.encode("utf-8")), GMAIL_CLIP)

    def test_uppercase_labels_are_written_in_turkish(self):
        for word in ("BES MODEL PORTFÖYLERİ", "YENİLEME", "ÖNCEKİ", "SONRAKİ", "DEĞİŞİM", "ORAN", "FON"):
            self.assertIn(f">{word}<", self.bes)
        for word in ("AYLIK RAPOR", "DÖNEM", "TARİH", "EKLER", "BELGE", "TÜR"):
            self.assertIn(f">{word}<", self.month)
        self.assertNotRegex(self.bes + self.month, r"ÖNCEKI\b|DEĞIŞIM|YENILEME|TARIH\b")


class Emails(unittest.TestCase):
    def test_monthly_letter(self):
        label, html, text = monthly()
        self.assertEqual(label, "Kasım 2026")
        self.assertIn(">Kasım 2026 Model Performans Raporu</h1>", html)
        self.assertIn(">03.12.2026<", html)
        self.assertIn(">2 PDF<", html)
        self.assertIn("TEFAS-Quant-Model-Raporu-Kasım-2026.pdf", html)
        self.assertIn("TEFAS-Quant-Portfoy-Raporu-Kasım-2026.pdf", html)
        self.assertIn("S&amp;P 500", html)
        self.assertIn('href="https://example.org/tefas-quant/#/modelrapor"', html)
        self.assertNotIn("Konu:", html)  # konu başlığa taşındı
        self.assertEqual(sr._subject(label), "TEFAS Quant | Kasım 2026 Model Performans Raporu")
        # düz metin bugünkü gibi
        self.assertTrue(text.startswith("3 Aralık 2026\n\nKonu: Kasım 2026 Model Performans Raporu\n\nSayın İlgili,"))
        self.assertIn("Raporu sitede aç: https://example.org/tefas-quant/#/modelrapor", text)
        self.assertIn("1. TEFAS Quant Model Performans Raporu – Kasım 2026 (PDF)", text)
        self.assertIn("2. TEFAS Quant Kişisel Portföy Raporu – Kasım 2026 (PDF)", text)

    def test_monthly_letter_without_portfolio(self):
        _, html, text = monthly(with_portfolio=False)
        self.assertIn(">1 PDF<", html)
        self.assertIn("Model raporu ekte sunulmuştur", html)
        self.assertNotIn("Portfoy-Raporu", html)
        self.assertNotIn("Kişisel Portföy Raporu", text)

    def test_bes_email(self):
        n = bn.notice(bes_model(), {"CFA": "CFA ALTIN EMEKLİLİK FONU"})
        _, html, text = bn.email_parts(n, "https://example.org/tefas-quant")
        self.assertIn(">BES model portföyleri güncellendi</h1>", html)
        for value in ("31.12.2026", "30.10.2026", "26.02.2027"):  # künye: yenileme, önceki, sonraki
            self.assertIn(f">{value}<", html)
        self.assertIn(">01</td>", html)
        self.assertIn(">Sepet değişmedi<", html)
        self.assertIn(">İlk kurulum<", html)            # Büyüme'nin önceki sepeti yok
        self.assertIn(">+5 puan<", html)
        self.assertIn(">−15 puan<", html)
        self.assertIn("Sepetten çıkan: CFA (%15)", html)
        self.assertIn("Dengeli sepeti güncellendi", html)  # önizleme metni
        # düz metin: kilit bilgiler
        for fact in ("31 Aralık 2026", "PPF  %100", "KEH  %25  yeni", "Sepetten çıkan: CFA (%15)", "26 Şubat 2027",
                     "bir önceki yenilemeye (30 Ekim 2026)", "https://example.org/tefas-quant/#/bes?tab=model"):
            self.assertIn(fact, text)

    def test_first_ever_formation(self):
        m = bes_model()
        for p in m["profiles"].values():
            p["history"] = p["history"][-1:]
        _, html, text = bn.email_parts(bn.notice(m), "https://example.org/tefas-quant")
        self.assertEqual(html.count(">İlk kurulum<"), 3)
        self.assertNotIn(">DEĞİŞİM<", html)
        self.assertIn("kapanış fiyatlarıyla kuruldu", html)
        self.assertIsNotNone(re.search(rf'color:{mt.MUTE};[^"]*">&mdash;</div>', html))  # önceki yenileme yok
        self.assertIn("kapanış fiyatlarıyla kurulmuştur. Yeni sepetler aşağıda", text)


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

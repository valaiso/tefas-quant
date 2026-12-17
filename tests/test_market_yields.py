"""Tahvil faizleri ve CDS: İş Yatırım yazılarından değer okuma, tarih ve hata davranışı (ağa çıkmadan).

Cümleler sitedeki yazıların yapısını taklit eden örneklerdir (aynı kalıplar, farklı sözcükler ve sayılar).
"""
import datetime as dt
import unittest
from unittest import mock

import tests  # noqa: F401
import market_yields as M


class Euro2y(unittest.TestCase):
    def test_tenor_list(self):
        t = ("Türkiye Hazine eurotahvillerinde alımlar sürerken, 2, 5, 10 ve 20 yıl vadeli eurotahvil getirileri sırasıyla "
             "11, 13, 9 ve 10 baz puan gerileyerek %6,41, %7,60, %8,12 ve %8,50 seviyelerinde işlem gördü.")
        self.assertEqual(M.euro2y(t), 6.41)

    def test_single_then_other_tenors(self):
        t = ("İki yıllık eurotahvil getirisi haftalık bazda 6 baz puan gerileyerek %6,015 seviyesine inerken, 5, 10 ve 20 "
             "yıllık getiriler sırasıyla 10, 8 ve 7 baz puan yükselerek %7,170, %7,740 ve %8,280 seviyelerinde gerçekleşti.")
        self.assertEqual(M.euro2y(t), 6.015)

    def test_single_after_ve_with_abd_elsewhere(self):
        t = ("Türkiye Hazine eurotahvilleri, ABD tahvillerindeki toparlanmayla haftayı olumlu kapattı ve 2 yıllık tahvil "
             "getirisi 20 baz puan gerileyerek %5,950 seviyesine indi.")
        self.assertEqual(M.euro2y(t), 5.95)

    def test_suffix_e_and_from_value(self):
        self.assertEqual(M.euro2y("Haftalık bazda 2 yıllık Türkiye Hazine Eurotahvil getirisi 5 baz puan artarak %5,80’e, "
                                  "5 yıllık getiri 9 baz puan yükselerek %6,70’e ulaştı."), 5.80)
        self.assertEqual(M.euro2y("2 yıllık Türkiye eurotahvil getirisi %6,10'dan %6,30'a yükseldi."), 6.30)

    def test_old_posts_with_decimal_point(self):
        # Eski günlük raporlar ondalığı noktayla yazar; "%5.08, 10 yıllıklar" bir vade listesi değildir
        t = ("Türk eurobondlarında alıcılı bir gün yaşandı; getirilerde 2 yıllıklar 3.1 puan düşüşle %5.08, 10 yıllıklar "
             "5.2 puan düşüşle %7.41 seviyesinde işlem gördü.")
        self.assertEqual(M.euro2y(t), 5.08)
        t = "Türkiye eurotahvillerinde satış vardı. 2 yıllık Eurotahvil getirileri 2.8 baz puan artarak %4.812, 10 yıllıklar %7.104 oldu."
        self.assertEqual(M.euro2y(t), 4.812)

    def test_us_treasury_sentence_is_ignored(self):
        t = "ABD tahvil piyasasında alımlar öne çıkarken, 2 yıl vadeli tahvil getirisi 6 baz puan düşüşle %4,70 seviyesine geriledi."
        self.assertIsNone(M.euro2y(t))
        t = "Eurotahvil Piyasaları ABD Hazine tahvillerinde satış görüldü ve 2 yıllık getiri %4,75 seviyesine çıktı."
        self.assertIsNone(M.euro2y(t))


class Cds(unittest.TestCase):
    def test_levels(self):
        cases = {
            "Türkiye’nin 5 yıl vadeli CDS primi haftalık bazda yataya yakın bir seyirle 291 baz puan seviyesinde işlem "
            "görürken, ay başından bu yana yaklaşık 20 baz puanlık yükselişini korudu.": 291,
            "Türkiye’nin 5 yıllık USD CDS primi haftalık bazda 12,5 baz puan gerileyerek 236,25 baz puana düşerken, "
            "Bahreyn’in CDS primi 20,1 baz puanlık düşüşle 280,40 baz puana geriledi.": 236.25,
            "Türkiye 5 yıllık CDS’i haftaya 220 baz puan seviyesinden başladıktan sonra hafta ortasında 239 baz puana kadar "
            "yükseldi ve cuma günü 231 baz puan seviyesine geriledi.": 231,
            "Türkiye’nin 5 yıllık CDS primi yaklaşık 4,8 baz puan yükselerek 236,7 baz puana çıkarken, gün içinde 238,4 baz "
            "puan seviyesini test etti.": 236.7,
            "Türkiye 5 yıllık CDS primi 0,2 baz puan yükselişle 231,096 seviyesinde günü tamamladı.": 231.096,
            "Türkiye CDS primi 290 baz puana gerilerken dolar/TL 51,27 seviyesinde yatay seyretti.": 290,
            "Türkiye’nin 5 yıllık CDS primi, Fed’in kararının ardından 3 baz puan yükselerek 240 baz puana çıktı.": 240,
            "5 yıllık Türkiye CDS’i yaklaşık 236–255 baz puan aralığında yükselirken cuma günü 255 baz puanda işlem görüyor.": 255,
        }
        for text, want in cases.items():
            with self.subTest(text=text[:40]):
                self.assertEqual(M.cds_level(text), want)

    def test_other_country_in_same_sentence(self):
        # Günlük raporlar Brezilya ve Güney Afrika'yı aynı cümlede verir: onların seviyesi Türkiye'ninki sanılmamalı
        cases = {
            "Türkiye’nin 5 yıllık CDS’i 219 seviyesinde yatay kalırken, Brezilya CDS’i 5 baz puan düşüşle 115 seviyesine geriledi.": 219,
            "Türkiye 5 yıllık CDS primi 224 baz puanda yatay kalırken, Brezilya 2 baz puan artışla 141, Güney Afrika 150 baz puanda kaldı.": 224,
            "Türkiye’nin 5 yıllık CDS primi 12.40 baz puanlık düşüşle 251.35 seviyesine gerilerken, Brezilya CDS’i 0.31 baz puan "
            "düşüşle 131.20, Güney Afrika CDS’i ise 152.75 seviyesinde kapandı.": 251.35,
        }
        for text, want in cases.items():
            with self.subTest(text=text[:40]):
                self.assertEqual(M.cds_level(text), want)

    def test_other_country_and_last_value_wins(self):
        self.assertIsNone(M.cds_level("Kolombiya’nın 5 yıl vadeli CDS primi 19 baz puan genişledi."))
        t = "Pazartesi Türkiye CDS primi 280 baz puan seviyesinde açıldı. Cuma günü Türkiye CDS primi 296 baz puan civarında kapandı."
        self.assertEqual(M.cds_level(t), 296)


class Posts(unittest.TestCase):
    def test_dates_and_plain_text(self):
        self.assertEqual(M._post_date("Eurotahvil Piyasasında Neler Oluyor 6/11/2026", None), "2026-11-06")
        self.assertEqual(M._post_date("Uluslararası Piyasalar Kapanış Raporu – 15.12.2026", None), "2026-12-15")
        self.assertEqual(M._post_date("Başlıkta tarih yok", "Fri, 11 Dec 2026 21:38:17 +0000"), "2026-12-12")
        text = M._plain("<p>Açık kısım &amp; özet.</p><p>Üye ve Müşterilere Özel İçerik Yazının devamı</p>")
        self.assertEqual(text, "Açık kısım & özet.")

    def test_feed_filter_and_series(self):
        rss = """<?xml version="1.0"?><rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
          <item><title>Uluslararası Piyasalar Kapanış Raporu – 27.11.2026</title><pubDate>Fri, 27 Nov 2026 21:00:00 +0000</pubDate>
            <content:encoded><![CDATA[<p>Türkiye 5 yıllık CDS primi 2 baz puan artışla 262 baz puana yükseldi.</p>]]></content:encoded></item>
          <item><title>Eurotahvil Piyasasında Neler Oluyor 27/11/2026</title><pubDate>Fri, 27 Nov 2026 15:00:00 +0000</pubDate>
            <content:encoded><![CDATA[<p>Türkiye CDS primi haftayı 260 baz puan civarında tamamladı.</p>]]></content:encoded></item>
          <item><title>Başka bir rapor 27.11.2026</title><pubDate>Fri, 27 Nov 2026 10:00:00 +0000</pubDate>
            <content:encoded><![CDATA[<p>Türkiye CDS primi 999 baz puana çıktı.</p>]]></content:encoded></item>
        </channel></rss>""".encode("utf-8")
        with mock.patch.object(M, "_get", return_value=rss):
            daily = M.posts("x", dt.date(2026, 11, 1), 1, "Uluslararası Piyasalar Kapanış Raporu")
            weekly = M.posts("x", dt.date(2026, 11, 1), 1, "Eurotahvil Piyasasında Neler Oluyor")
        self.assertEqual([p["date"] for p in daily + weekly], ["2026-11-27", "2026-11-27"])
        # aynı gün: günlük kapanış raporu haftalık yazıdan önce gelir
        self.assertEqual(M.from_posts(weekly + daily, M.cds_level), [["2026-11-27", 262.0]])


class Collect(unittest.TestCase):
    def test_sources_down_never_raise(self):
        with mock.patch.object(M, "_get", side_effect=OSError("ağ yok")):
            out = M.collect(dt.date(2026, 12, 4))
        self.assertEqual(out["series"], {"TR2Y": [], "US2Y": [], "EURO2Y": [], "CDS5Y": []})
        self.assertEqual(len(out["errors"]), 4)
        self.assertIn("TR2Y 0 gözlem", M.summary(out))


if __name__ == "__main__":
    unittest.main()

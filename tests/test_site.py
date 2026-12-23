"""Site metinleri ile veri hattı birbirini tutuyor mu: menü, sayfalar, kural adları, not uyarısı."""
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import pandas as pd

import tests  # noqa: F401
from quant import backtest, config, export, model

ROOT = Path(__file__).resolve().parent.parent
read = lambda p: (ROOT / p).read_text(encoding="utf-8")


class Menu(unittest.TestCase):
    def setUp(self):
        self.menu = re.findall(r'data-view="(\w+)"', read("index.html"))
        body = re.search(r"const VIEWS = \{(.*?)\n\};", read("assets/js/app.js"), re.S).group(1)
        self.views = {k: rest for k, rest in re.findall(r"^  (\w+): \{(.*)\},?$", body, re.M)}

    def test_every_menu_link_opens_a_page(self):
        self.assertEqual([v for v in self.menu if v not in self.views], [])

    def test_every_page_is_in_the_menu_or_under_another(self):
        self.assertEqual([k for k, rest in self.views.items() if "nav:" not in rest and k not in self.menu], [])

    def test_page_titles_are_unique(self):
        titles = [re.search(r'title: "([^"]+)"', rest).group(1) for rest in self.views.values()]
        self.assertEqual(len(titles), len(set(titles)))


class ReportFont(unittest.TestCase):
    def test_font_files_are_published_next_to_the_versioned_css(self):
        """style.css'teki yazı tipi yolları, export'un sürüm klasöründe de (dist/v/<özet>/assets) var olan dosyalara gider."""
        urls = re.findall(r'url\("(\.\./fonts/[^"]+)"\)', (ROOT / "assets/css/style.css").read_text(encoding="utf-8"))
        self.assertEqual(len(urls), 2)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            shutil.copytree(ROOT / "assets", out / "assets")
            shutil.copy2(ROOT / "index.html", out)
            export._version_assets(out)
            css = out / re.search(r'href="(v/[^"]+/style\.css)"', (out / "index.html").read_text(encoding="utf-8")).group(1)
            for u in urls:
                self.assertEqual((css.parent / u).read_bytes()[:4], b"wOF2", u)


class RuleTexts(unittest.TestCase):
    def test_every_inflation_or_ppf_rule_has_a_text(self):
        js = read("assets/js/views/model.js")
        for p in model.PROFILES.values():
            self.assertRegex(js, rf"\n  {p['beat']}: ")


class GradeCheck(unittest.TestCase):
    def test_counts_who_beat_the_category(self):
        cat = config.WEAK_GRADE_CATEGORIES[0]
        rows = [("A+", 12, 10), ("A", 8, 10), ("C", 9, 10), ("D", 7, 10), ("B", 11, 10), ("A", None, 10)]
        d = pd.DataFrame([{"date": pd.Timestamp("2025-01-31"), "category": cat, "grade": g, "1y": r, "1y_cat": c} for g, r, c in rows])
        self.assertEqual(backtest.grade_check(d), {cat: {"top": {"hit": 50.0, "n": 2}, "low": {"hit": 0.0, "n": 2}, "months": 1}})

    def test_no_note_when_good_grades_win(self):
        rows = [("A+", 12, 10), ("A", 11, 10), ("C", 9, 10)]
        d = pd.DataFrame([{"date": pd.Timestamp("2025-01-31"), "category": "Karma", "grade": g, "1y": r, "1y_cat": c} for g, r, c in rows])
        self.assertEqual(backtest.grade_check(d), {})

    def test_every_listed_category_gets_its_own_note(self):
        rows = [("A+", 12, 10), ("A", 8, 10), ("C", 9, 10), ("D", 11, 10)]
        d = pd.DataFrame([{"date": pd.Timestamp("2025-01-31"), "category": cat, "grade": g, "1y": r, "1y_cat": c}
                          for cat in (*config.WEAK_GRADE_CATEGORIES, "Para Piyasası") for g, r, c in rows])
        self.assertEqual(set(backtest.grade_check(d)), {"Hisse Senedi", "Karma", "Değişken"})

    def test_other_categories_are_left_out(self):
        d = pd.DataFrame([{"date": pd.Timestamp("2025-01-31"), "category": "Para Piyasası", "grade": g, "1y": 1.0, "1y_cat": 0.5} for g in ("A", "C")])
        self.assertEqual(backtest.grade_check(d), {})


if __name__ == "__main__":
    unittest.main()

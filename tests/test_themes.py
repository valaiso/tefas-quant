"""Renk temaları: dört seçenek, açılıştaki ilk çizim, aynı değişkenler, okunur yazılar, birbirinden ayrılan çizgiler."""
import re
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401
from quant import export

ROOT = Path(__file__).resolve().parent.parent
read = lambda p: (ROOT / p).read_text(encoding="utf-8")
CSS, JS, HTML = read("assets/css/themes.css"), read("assets/js/theme.js"), read("index.html")
BLACK = ("grafit", "yesil", "mor")
THEMES = re.findall(r'\{ key: "(\w+)", label: "([^"]+)", bar: "(#\w{6})" \}', JS)


def variables(selector_start: str) -> dict:
    block = CSS[CSS.index(selector_start):]
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", block[:block.index("}")]))


COMMON = variables('html[data-theme="dark"][data-palette] {')
PALETTES = {k: variables(f'html[data-theme="dark"][data-palette="{k}"]') for k in BLACK}


def contrast(a: str, b: str) -> float:
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        return sum(w * (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4) for w, x in zip((0.2126, 0.7152, 0.0722), c))
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class Themes(unittest.TestCase):
    def test_four_options_and_graphite_is_the_default(self):
        self.assertEqual([label for _, label, _ in THEMES], ["Grafit", "Mavi", "Yeşil", "Mor"])
        self.assertIn('<html lang="tr" data-theme="dark" data-palette="grafit">', HTML)

    def test_first_paint_reads_what_the_picker_saves(self):
        key = re.search(r'THEME_KEY = "([^"]+)"', JS).group(1)
        self.assertIn(f'localStorage.getItem("{key}")', HTML)
        for theme in ("yesil", "mor", "mavi"):
            self.assertIn(f'saved[0] === "{theme}"', HTML)

    def test_picker_is_the_last_card_of_the_method_page(self):
        self.assertRegex(read("assets/js/views/method.js"), r"\$\{themeCardHtml\(\)\}`;\s+bindThemeCard\(app\);\s+\}\s*$")

    def test_black_themes_define_the_same_variables(self):
        for k in BLACK:
            self.assertEqual(sorted(PALETTES[k]), sorted(PALETTES["grafit"]), k)

    def test_every_dark_colour_of_the_blue_theme_is_replaced(self):
        css = read("assets/css/style.css")
        block = css[css.index('\nhtml[data-theme="dark"], .theme-preview'):]
        blue = set(re.findall(r"(--[\w-]+):", block[:block.index("}")]))
        self.assertEqual(blue - set(PALETTES["grafit"]) - set(COMMON), set())

    def test_text_is_readable(self):
        for k in BLACK:
            p = PALETTES[k]
            for ink in ("--text", "--text-dim", "--accent", "--up", "--down", "--warn", "--pc-mid", "--pc-risk"):
                for ground in ("--bg", "--surface", "--surface-2"):
                    self.assertGreaterEqual(contrast(p[ink], p[ground]), 4.5, f"{k}: {ink} / {ground}")
            for ink, ground in (("--accent", "--accent-soft"), ("--up", "--up-soft"), ("--down", "--down-soft"), ("--warn", "--warn-soft"), ("--on-accent", "--accent-fill")):
                self.assertGreaterEqual(contrast(p[ink], p[ground]), 4.5, f"{k}: {ink} / {ground}")
            for i in range(1, 9):
                self.assertGreaterEqual(contrast(p[f"--s{i}"], "#000000"), 4.5, f"{k}: dilim {i}")

    def test_chart_lines_stand_out(self):
        for k in BLACK:
            lines = {**{n: PALETTES[k][n] for n in ("--brand-3", *(f"--c{i}" for i in range(1, 9)))}, **{n: COMMON[n] for n in ("--p-safe", "--p-mid", "--p-risk")}}
            for name, colour in lines.items():
                self.assertGreaterEqual(contrast(colour, PALETTES[k]["--surface"]), 3, f"{k}: {name}")

    def test_top_bar_matches_the_page(self):
        bars = {k: bar for k, _, bar in THEMES}
        for k in BLACK:
            self.assertEqual(bars[k], PALETTES[k]["--bg"])
        self.assertIn(f'<meta name="theme-color" content="{bars["grafit"]}">', HTML)

    def test_both_style_files_are_versioned(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for name in ("css", "js"):
                (out / "assets" / name).mkdir(parents=True)
            (out / "assets/css/themes.css").write_text(CSS, encoding="utf-8")
            (out / "index.html").write_text(HTML, encoding="utf-8")
            export._version_assets(out)
            html = (out / "index.html").read_text(encoding="utf-8")
        for path in ("css/style.css", "css/themes.css", "js/app.js"):
            self.assertRegex(html, rf'"v/\w{{10}}/assets/{re.escape(path)}"')


if __name__ == "__main__":
    unittest.main()

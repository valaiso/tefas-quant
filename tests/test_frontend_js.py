"""Arayüzün ortak JavaScript yardımcıları: gerçek modüller node ile çalıştırılır (tarayıcı gerekmez)."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import pandas as pd

import tests  # noqa: F401

SOURCE = Path(__file__).resolve().parent.parent / "assets/js"


@unittest.skipUnless(shutil.which("node"), "node yok")
class FrontendJs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Modüller .js uzantılı: node'un ES modülü sayması için "type": "module" olan bir klasöre kopyalanır
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.dir = Path(tmp.name)
        shutil.copytree(SOURCE, cls.dir / "js")
        (cls.dir / "package.json").write_text('{"type": "module"}', encoding="utf-8")

    def js(self, code: str):
        """Kodu çalıştırır; `out(değer)` ile yazılanı döndürür."""
        script = self.dir / "t.js"
        script.write_text("const out = (v) => console.log(JSON.stringify(v ?? null));\n" + code, encoding="utf-8")
        r = subprocess.run(["node", str(script)], cwd=self.dir, capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_total_penalty_counts_all_five(self):
        got = self.js("""import { totalPenalty } from "./js/util.js";
          out([{ p: { investor: 1, outflow: 1.5, anomaly: 2, founder: 10, drawdown: 3 } }, { p: { investor: 1 } }].map(totalPenalty));""")
        self.assertEqual(got, [17.5, 1])

    def test_search_is_blind_to_the_turkish_i(self):
        got = self.js("""import { searchKey, searchFunds } from "./js/util.js";
          const F = [{ c: "ABC", n: "TI2 İZLEYEN FON", s: 99 }, { c: "TI2", n: "İŞ PORTFÖY IŞIK FONU", s: 10 }, { c: "ATI", n: "Ziraat", s: 50 }];
          const find = (q) => searchFunds(F, q).map((f) => f.c);
          out({ keys: ["ti2", "tı2", "TI2", " Tİ2 ", null].map(searchKey), code: ["ti2", "tı2", "Tİ2", "TI2"].map(find),
            order: find("ti"), name: ["iş", "ış", "İŞ", "ışık", "işik", "izle", "ziraat", "ZIRAAT"].map(find) });""")
        self.assertEqual(got["keys"], ["TI2"] * 4 + [""])
        self.assertEqual(got["code"], [["TI2", "ABC"]] * 4)  # kodu eşleşen, skoru düşük olsa da önce
        self.assertEqual(got["order"], ["TI2", "ATI", "ABC"])
        self.assertEqual(got["name"], [["TI2"]] * 5 + [["ABC"]] + [["ATI"]] * 2)

    def test_month_labels_are_evenly_spaced(self):
        got = self.js("""import { monthTicks } from "./js/chart.js";
          const W = [270, 660, 1100], R = [["2026-07-20", "2026-11-05"], ["2025-11-05", "2026-11-05"], ["2023-11-01", "2026-11-05"],
            ["2021-11-05", "2026-11-05"], ["2015-01-02", "2026-11-05"]];
          const first = (a) => monthTicks(Date.parse(a), Date.parse("2026-12-01"), 1100)[0];
          out({ first: [first("2026-01-02"), first("2026-01-20")], rows: R.flatMap(([a, b]) => W.map((w) => ({ a, b, w, d: monthTicks(Date.parse(a), Date.parse(b), w) }))) });""")
        for r in got["rows"]:
            with self.subTest(**{k: r[k] for k in "abw"}):
                idx = [int(d[:4]) * 12 + int(d[5:7]) for d in r["d"]]
                steps = {b - a for a, b in zip(idx, idx[1:])}
                self.assertEqual(len(steps), 1, r["d"])  # hep aynı sayıda ay
                step = steps.pop()
                self.assertTrue(step % 12 == 0 or 12 % step == 0, r["d"])
                days = (pd.Timestamp(r["b"]) - pd.Timestamp(r["a"])).days
                self.assertGreaterEqual(step * 30.44 / days * r["w"], 48)
                self.assertTrue(2 <= len(idx) <= 11, r["d"])
        # Ayın ilk iş günü başlayan seride o ayın etiketi serinin başındadır; ay ortasında başlayanda sonraki aydan başlar
        self.assertEqual(got["first"], ["2026-01-02", "2026-02-01"])


if __name__ == "__main__":
    unittest.main()

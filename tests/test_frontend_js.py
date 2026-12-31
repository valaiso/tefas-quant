"""Arayüzün ortak JavaScript yardımcıları: gerçek modüller node ile çalıştırılır (tarayıcı gerekmez)."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()

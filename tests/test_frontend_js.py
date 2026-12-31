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

    def test_months_back_stay_in_the_target_month(self):
        got = self.js("""import { addMonths } from "./js/util.js"; import { isoMinus } from "./js/views/personal.js";
          out([addMonths("2026-12-31", -1), addMonths("2024-02-29", -12), addMonths("2026-01-15", -1), addMonths("2026-11-30", 3),
            isoMinus("2026-12-31", { months: 1 }), isoMinus("2026-03-31", { months: 13 }), isoMinus("2026-01-03", { days: 7 })]);""")
        self.assertEqual(got, ["2026-11-30", "2023-02-28", "2025-12-15", "2027-02-28", "2026-11-30", "2025-02-28", "2025-12-27"])

    def test_period_return_starts_from_the_last_close_before_it(self):
        got = self.js("""import { spanRet } from "./js/views/personal.js";
          const ds = { dates: ["2026-11-27", "2026-12-01", "2026-12-15", "2026-12-31"] }, full = [100, 110, 120, 132];
          const r = (v, a, b) => { const x = spanRet(ds, v, a, b); return x == null ? null : +x.toFixed(4); };
          out([r(full, "2026-11-30", "2026-12-31"), r(full, "2026-12-01", "2026-12-31"), r([null, null, 120, 132], "2026-11-30", "2026-12-31"),
            r(full, "2026-12-16", "2026-12-20"), r([100, 110, null, null], "2026-12-10", "2026-12-31")]);""")
        # 30 Kasım'ın kapanışı 27 Kasım'ınkidir; sonradan başlayan seri ilk değerinden ölçülür; dönemde değer yoksa boş
        self.assertEqual(got, [32, 20, 10, None, None])

    def test_failed_download_is_not_kept(self):
        got = self.js("""import { fundHistory, benchData } from "./js/portfolio.js";
          let mode = "ağ", calls = 0;
          globalThis.fetch = async () => {
            calls += 1;
            if (mode === "ağ") throw new TypeError("Failed to fetch");
            return { ok: mode === 200, status: mode, json: async () => ({ d: ["2026-12-31"], p: [1] }) };
          };
          const tryIt = (code, kind) => fundHistory(code, kind).then((h) => (h ? "veri" : "yok"), () => "hata");
          const seen = [await tryIt("TI2"), await benchData()];
          mode = 503; seen.push(await tryIt("TI2"));
          mode = 200; seen.push(await tryIt("TI2"), Boolean(await benchData()));
          const before = calls; seen.push(await tryIt("TI2"), calls - before);
          mode = 404; seen.push(await tryIt("YOK", "bes"));
          out(seen);""")
        self.assertEqual(got, ["hata", None, "hata", "veri", True, "veri", 0, "yok"])

    def test_suffix_follows_the_spoken_number(self):
        cases = {
            "possessive": ["7,2'si", "40'ı", "50'si", "5'i", "9'u", "6'sı", "100'ü", "0'ı", "3'ü", "20'si", "30'u", "12,02'si", "7,0'ı", "11,40'ı",
                           "1.000'i", "250.000'i", "2.000.000'u", "+35,2%'si"],
            "genitive": ["6'nın", "2'nin", "10'un", "1.000'in"],
            "ablative": ["26.11.2021'den", "30.12.2022'den", "01.11.2023'ten", "31.12.2024'ten", "02.01.2025'ten", "05.11.2026'dan", "40'tan", "1.000'den"],
            "locative": ["01.11.2022'de", "31.12.2024'te", "05.11.2026'da"],
            "possessiveLocative": ["30'unda", "60'ında", "50'sinde", "100'ünde"],
        }
        for kind, want in cases.items():
            plain = [w.split("'")[0] for w in want]
            got = self.js(f"""import {{ withSuffix }} from "./js/util.js"; out({json.dumps(plain)}.map((x) => withSuffix(x, "{kind}")));""")
            self.assertEqual(got, want)
        self.assertEqual(self.js("""import { withSuffix } from "./js/util.js"; out(withSuffix("—", "ablative"));"""), "—")


if __name__ == "__main__":
    unittest.main()

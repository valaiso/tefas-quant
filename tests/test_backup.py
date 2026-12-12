"""Veritabanı yedeği: sıkıştır, geri aç, karşılaştır; tanınmayan tabloyu yedekleme; eski yedekleri seç."""
import datetime as dt
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
import backup_db as b
from quant.db import open_db


class Backup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.db = self.dir / "src" / "tefas.sqlite"
        conn = open_db(self.db)
        conn.executemany("INSERT INTO prices VALUES (?, ?, ?, ?, ?, ?)", [(f"2026-12-{d:02d}", "AAA", 1.0 + d, 10, 5, 100.0) for d in range(1, 12)])
        conn.execute("INSERT INTO funds (code, name) VALUES ('AAA', 'X PORTFÖY')")
        conn.execute("INSERT INTO scores VALUES ('2026-12-11', 'AAA', 80, 'AL', 'Değişken')")
        conn.commit()
        conn.close()

    def test_round_trip(self):
        packed = b.make(self.db, self.dir / "out", dt.date(2026, 12, 12))
        self.assertEqual(packed.name, "tefas-2026-12-12.sqlite.xz")
        got = b.unpack(packed, self.dir / "geri" / "tefas.sqlite")
        self.assertEqual(b.inspect(got), b.inspect(self.db))
        self.assertEqual(b.inspect(got)["to"], "2026-12-11")

    def test_schema_is_listed(self):
        """Yeni bir tablo eklenirse bu test düşer: yedek herkese açık, listeye bilerek eklenmeli."""
        from quant import kap
        conn = sqlite3.connect(":memory:")
        from quant.db import SCHEMA
        conn.executescript(SCHEMA)
        conn.executescript(kap.SCHEMA)
        for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            self.assertEqual({r[1] for r in conn.execute(f"PRAGMA table_info({t})")}, b.TABLES[t], t)

    def test_unknown_table_stops_the_backup(self):
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE holdings (user TEXT, amount REAL)")
        conn.commit()
        conn.close()
        with self.assertRaises(ValueError):
            b.inspect(self.db)

    def test_damaged_file(self):
        bad = self.dir / "bad.sqlite"
        bad.write_bytes(b"bu bir veritabani degil" * 100)
        with self.assertRaises(sqlite3.DatabaseError):
            b.inspect(bad)

    def test_restore_skips_a_damaged_backup(self):
        packed = b.make(self.db, self.dir / "out", dt.date(2026, 12, 5))
        (self.dir / "out" / "tefas-2026-12-12.sqlite.xz").write_bytes(b"bozuk")
        target = self.dir / "yeni" / "tefas.sqlite"
        with mock.patch.object(b, "remote_names", lambda: ["tefas-2026-12-12.sqlite.xz", packed.name]), \
                mock.patch.object(b, "download", lambda name, _d: self.dir / "out" / name):
            self.assertEqual(b.restore(target), 0)
            self.assertEqual(b.inspect(target), b.inspect(self.db))
            before = target.stat().st_mtime_ns
            b.restore(target)   # dosya varsa dokunulmaz
            self.assertEqual(target.stat().st_mtime_ns, before)

    def test_weekly_run(self):
        """Uçtan uca: yükle, geri indir, karşılaştır, eskileri sil (GitHub yerine yerel bir klasör)."""
        remote = self.dir / "uzak"
        remote.mkdir()
        for k in range(1, 12):
            (remote / f"tefas-2026-01-{k:02d}.sqlite.xz").write_bytes(b"eski")

        def gh(*a, check=True):
            if a[:2] == ("release", "view"):
                out = b.json.dumps({"assets": [{"name": f.name} for f in remote.iterdir()]})
                return mock.Mock(returncode=0, stdout=out)
            if a[1] == "upload":
                b.shutil.copy(a[3], remote)
            elif a[1] == "download":
                b.shutil.copy(remote / a[4], a[6])
            elif a[1] == "delete-asset":
                (remote / a[3]).unlink()
            return mock.Mock(returncode=0, stdout="")

        with mock.patch.object(b, "_gh", gh):
            self.assertEqual(b.run(self.db, force=False), 0)
            left = sorted(f.name for f in remote.iterdir())
            self.assertEqual(len(left), 9)                       # son 8 + ocak ayının ilki
            self.assertTrue(left[-1] > "tefas-2026-12")
            self.assertEqual(b.run(self.db, force=False), 0)     # yeni yedek var: atlanır
            self.assertEqual(sorted(f.name for f in remote.iterdir()), left)
            with self.assertRaises(ValueError):
                b.run(self.dir / "yok.sqlite", force=True)

    def test_rotation(self):
        days = [dt.date(2026, 1, 3) + dt.timedelta(days=7 * k) for k in range(60)]
        names = [f"tefas-{d}.sqlite.xz" for d in days] + ["notlar.txt"]
        gone = b.expired(names)
        left = [n for n in names if n not in gone]
        self.assertIn("notlar.txt", left)
        self.assertTrue(set(names[52:60]) <= set(left))
        self.assertEqual(len(left) - 1, 8 + 12 - 2)   # son iki ayın ilk yedeği zaten son 8'in içinde
        self.assertEqual(b.expired(left), [])


if __name__ == "__main__":
    unittest.main()

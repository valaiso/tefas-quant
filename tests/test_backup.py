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
        with mock.patch.object(b, "remote_names", side_effect=AssertionError("dosya sağlamsa GitHub'a sorulmaz")):
            self.assertEqual(b.restore(target), 0)
            self.assertEqual(target.stat().st_mtime_ns, before)

    def gh_says(self, *answers):
        """Sırayla verilen (çıkış kodu, stdout, stderr) yanıtları döndüren sahte gh."""
        rows = iter(answers)
        return mock.patch.object(b, "_gh", lambda *_a, **_k: mock.Mock(**dict(zip(("returncode", "stdout", "stderr"), next(rows)))))

    def test_missing_release_is_not_the_same_as_a_failed_listing(self):
        with self.gh_says((1, "", "release not found\n"), (0, '[{"tagName": "v1"}]', "")):
            self.assertIsNone(b.remote_names())
        with self.gh_says((0, '{"assets": []}', "")):
            self.assertEqual(b.remote_names(), [])
        for answers in (((1, "", "HTTP 401: Bad credentials"),), ((1, "", "error connecting to api.github.com"),), ((4, "", ""),),
                        # depoya erişilemiyor: gh aynı metni yazar ama sürüm listesi de okunamaz ya da etiketi gösterir
                        ((1, "", "release not found"), (1, "", "Could not resolve to a Repository")),
                        ((1, "", "release not found"), (0, f'[{{"tagName": "{b.TAG}"}}]', ""))):
            with self.gh_says(*answers), self.assertRaisesRegex(ValueError, "yedek listesi okunamadı"):
                b.remote_names()

    def test_failed_listing_stops_restore_and_backup(self):
        target = self.dir / "yeni" / "tefas.sqlite"
        for argv in (["restore", "--db", str(target)], ["run", "--db", str(self.db)]):
            with self.gh_says((1, "", "HTTP 502: Bad Gateway")), mock.patch("sys.argv", ["backup_db.py", *argv]), \
                    mock.patch("sys.stderr"):
                self.assertEqual(b.main(), 1, argv)
        self.assertFalse(target.parent.exists(), "yarım ya da boş depo bırakılmamalı")

    def test_first_run_starts_from_scratch(self):
        target = self.dir / "yeni" / "tefas.sqlite"
        for names in (None, [], ["notlar.txt"]):
            with mock.patch.object(b, "remote_names", lambda: names):
                self.assertEqual(b.restore(target), 0)
                self.assertFalse(target.exists())

    def test_backups_that_cannot_be_opened_are_an_error(self):
        target = self.dir / "yeni" / "tefas.sqlite"
        bad = self.dir / "tefas-2026-12-12.sqlite.xz"
        bad.write_bytes(b"bozuk")
        with mock.patch.object(b, "remote_names", lambda: [bad.name]), mock.patch.object(b, "download", lambda *_a: bad):
            with self.assertRaisesRegex(ValueError, "hiçbiri"):
                b.restore(target)
        with mock.patch.object(b, "remote_names", lambda: [bad.name]), \
                mock.patch.object(b, "download", side_effect=b.subprocess.CalledProcessError(1, "gh", stderr="kesinti")):
            with self.assertRaisesRegex(ValueError, "hiçbiri"):
                b.restore(target)
        self.assertFalse(target.exists())

    def test_damaged_or_empty_cache_falls_back_to_the_backup(self):
        packed = b.make(self.db, self.dir / "out", dt.date(2026, 12, 12))
        target = self.dir / "yeni" / "tefas.sqlite"
        target.parent.mkdir()
        target.write_bytes(b"bu bir veritabani degil" * 100)
        target.with_name("tefas.sqlite-wal").write_bytes(b"artik")
        out = self.dir / "gh.txt"
        with mock.patch.object(b, "remote_names", lambda: [packed.name]), mock.patch.object(b, "download", lambda *_a: packed), \
                mock.patch.dict("os.environ", GITHUB_OUTPUT=str(out)):
            b.restore(target)
            self.assertEqual(b.inspect(target), b.inspect(self.db))
            self.assertEqual(sorted(f.name for f in target.parent.iterdir()), ["tefas.sqlite"])
            target.unlink()
            open_db(target).close()   # şema var, fiyat yok
            b.restore(target)
            self.assertEqual(b.inspect(target), b.inspect(self.db))
        self.assertEqual(out.read_text(encoding="utf-8"), 'starts={"prices": "2026-12-01"}\n' * 2)
        target.write_bytes(b"bozuk" * 1000)
        with mock.patch.object(b, "remote_names", lambda: None), self.assertRaises(ValueError):
            b.restore(target)

    def test_check_before_saving(self):
        self.assertEqual(b.check(self.db), 0)
        self.assertEqual(b.check(self.db, '{"prices": "2026-12-01"}'), 0)
        for before in ('{"prices": "2026-11-30"}', '{"prices": "2026-12-01", "bes_prices": "2021-11-15"}'):
            with self.assertRaisesRegex(ValueError, "eksilmiş"):
                b.check(self.db, before)
        empty = self.dir / "bos.sqlite"
        open_db(empty).close()
        for path in (empty, self.dir / "yok.sqlite"):
            with self.assertRaises(ValueError):
                b.check(path)

    def test_shortened_archive_is_never_backed_up(self):
        """Eski günleri eksik bir depo, --force ile bile yüklenmez; aynı ya da daha eski başlangıç yüklenir."""
        remote = self.dir / "uzak"
        remote.mkdir()
        b.make(self.db, remote, dt.date(2026, 12, 12))
        (remote / "tefas-2026-12-19.sqlite.xz").write_bytes(b"bozuk")   # açılamayan atlanır, bir öncekiyle karşılaştırılır
        conn = open_db(self.db)
        conn.execute("DELETE FROM prices WHERE date = '2026-12-01'")
        conn.commit()
        with mock.patch.object(b, "_gh", self.remote_gh(remote)):
            for force in (False, True):
                with self.assertRaisesRegex(ValueError, "prices 2026-12-02 .önceki 2026-12-01"):
                    b.run(self.db, force=force)
            self.assertEqual(len(list(remote.iterdir())), 2)
            conn.execute("INSERT INTO prices VALUES ('2021-11-15', 'AAA', 1, 1, 1, 1)")
            conn.commit()
            conn.close()
            self.assertEqual(b.run(self.db, force=True), 0)
            self.assertEqual(len(list(remote.iterdir())), 3)

    def test_unreadable_backups_stop_the_backup_and_say_what_to_do(self):
        remote = self.dir / "uzak"
        remote.mkdir()
        (remote / "tefas-2026-12-12.sqlite.xz").write_bytes(b"bozuk")
        with mock.patch.object(b, "_gh", self.remote_gh(remote)):
            with self.assertRaisesRegex(ValueError, "veri-yedek sürümünden silin"):
                b.run(self.db, force=True)
            self.assertEqual([f.name for f in remote.iterdir()], ["tefas-2026-12-12.sqlite.xz"])

    def test_workflow_saves_only_a_checked_database(self):
        """update.yml: depo ancak `check` geçerse önbelleğe yazılır ve `check` restore'un bildirdiği başlangıçla çalışır."""
        wf = (Path(b.__file__).parents[1] / ".github/workflows/update.yml").read_text(encoding="utf-8")
        step = {s.splitlines()[0].strip(): s for s in wf.split("- name: ")[1:]}
        self.assertRegex(step["Önbellek yoksa yedekten geri yükle"], r"id: depo\n[\s\S]*backup_db\.py restore")
        check = step["Depo kaydedilebilir mi?"]
        self.assertRegex(check, r"id: saglam\n\s+if: always\(\) && ")
        self.assertIn("ONCEKI: ${{ steps.depo.outputs.starts }}", check)
        self.assertIn('backup_db.py check --db data/tefas.sqlite --before "${ONCEKI}"', check)
        self.assertRegex(step["Veri deposunu kaydet"], r"if: always\(\) && steps\.saglam\.outcome == 'success'\n")

    def test_first_backup_creates_the_release(self):
        calls, remote = [], self.dir / "uzak"
        remote.mkdir()
        inner = self.remote_gh(remote)

        def gh(*a, check=True):
            calls.append(a[1])
            if a[1] == "view" and "create" not in calls:
                return mock.Mock(returncode=1, stdout="", stderr="release not found")
            return mock.Mock(returncode=0, stdout="[]") if a[1] == "list" else inner(*a, check=check)

        with mock.patch.object(b, "_gh", gh):
            self.assertEqual(b.run(self.db, force=False), 0)
        self.assertEqual(calls, ["view", "list", "create", "upload", "download", "view"])

    @staticmethod
    def remote_gh(remote):
        """GitHub yerine yerel bir klasör."""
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
        return gh

    def test_weekly_run(self):
        """Uçtan uca: son yedekle karşılaştır, yükle, geri indir, karşılaştır, eskileri sil."""
        remote = self.dir / "uzak"
        remote.mkdir()
        for k in range(1, 12):
            (remote / f"tefas-2026-01-{k:02d}.sqlite.xz").write_bytes(b"eski")
        b.make(self.db, remote, dt.date(2026, 1, 11))

        with mock.patch.object(b, "_gh", self.remote_gh(remote)):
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

"""TEFAS bakımdayken yayın: kod değişikliği kayıtlı fiyatlarla çıkar, fiyat turu durur."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
from quant import fetch, tefas
from quant.db import open_db

ROOT = Path(__file__).resolve().parent.parent
TODAY = dt.date.today()


class FakeTefas:
    """down: bakımda olan fon tipleri; fail_from: bu tarihten sonra başlayan pencereler hata verir."""

    def __init__(self, down=(), fail_from=None):
        self.down, self.fail_from, self.calls = down, fail_from, []

    def prices(self, kind, start, end):
        self.calls.append((kind, start, end))
        if kind in self.down or (self.fail_from and start >= self.fail_from):
            raise tefas.TefasError("bakım")
        yield {"date": end.isoformat(), "code": f"{kind}1", "price": 2.0, "name": kind, "shares": 1, "investors": 1, "size": 1}


class FullRefresh(unittest.TestCase):
    """--full: TEFAS'ın verdiği 5 yıl üstüne yazılır; daha eski arşiv ve henüz sırası gelmeyen günler yerinde kalır."""

    def test_archive_is_kept_and_an_interrupted_refresh_continues(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        conn = open_db(Path(folder.name) / "tefas.sqlite")
        self.addCleanup(conn.close)
        old, middle = "2015-01-05", (TODAY - dt.timedelta(days=1000)).isoformat()
        for d in (old, middle, (TODAY - dt.timedelta(days=2)).isoformat()):
            conn.execute("INSERT INTO prices (date, code, price) VALUES (?, 'YAT1', 1.5)", (d,))
        conn.commit()

        class Client(FakeTefas):
            stop_at = TODAY - dt.timedelta(days=600)

            def prices(self, kind, start, end):
                if self.stop_at and start < self.stop_at:
                    raise tefas.TefasError("süre doldu")
                self.calls.append((kind, start, end))
                for d in (start, *((dt.date.fromisoformat(middle),) if start <= dt.date.fromisoformat(middle) <= end else ())):
                    yield {"date": d.isoformat(), "code": f"{kind}1", "price": 2.0, "name": kind, "shares": 1, "investors": 1, "size": 1}

        def update(client, **options):
            with mock.patch.object(fetch, "Tefas", return_value=client), mock.patch("builtins.print"), \
                    mock.patch.object(fetch, "sync_categories"), mock.patch.object(fetch, "sync_fvt"):
                fetch.update(conn, **options)
            return [c for c in client.calls if c[0] == "YAT"]

        price = lambda d: conn.execute("SELECT price FROM prices WHERE date = ?", (d,)).fetchone()[0]
        first = update(Client(), full=True)
        self.assertEqual((price(old), price(middle)), (1.5, 1.5))      # yarıda kaldı: eski kayıtlar duruyor
        second = Client()
        second.stop_at = None
        rest = update(second)                                           # olağan günlük çalışma kaldığı yerden sürer
        self.assertEqual((price(old), price(middle)), (1.5, 2.0))
        self.assertLess(max(e for _k, _s, e in rest[1:]), min(s for _k, s, _e in first))
        self.assertEqual(conn.execute("SELECT MIN(date) FROM prices").fetchone()[0], old)
        third = Client()
        third.stop_at = None
        self.assertEqual(len(update(third)), 1)                         # bitti: yalnızca güncel günler çekilir


class Outage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.conn = open_db(Path(folder.name) / "tefas.sqlite")
        self.addCleanup(self.conn.close)
        # Ağa çıkan diğer adımlar bu testin konusu değil
        for name in ("sync_categories", "sync_fvt", "_backfill"):
            p = mock.patch.object(fetch, name)
            p.start()
            self.addCleanup(p.stop)

    def store(self, days_ago):
        day = (TODAY - dt.timedelta(days=days_ago)).isoformat()
        self.conn.execute("INSERT INTO prices (date, code, price) VALUES (?, 'YAT1', 1.5)", (day,))
        self.conn.commit()
        return day

    def dates(self):
        return [r[0] for r in self.conn.execute("SELECT date FROM prices ORDER BY date")]

    def update(self, client, **options):
        with mock.patch.object(fetch, "Tefas", return_value=client), mock.patch("builtins.print"):
            return fetch.update(self.conn, **options)

    def test_code_change_is_published_with_stored_prices(self):
        day = self.store(3)
        client = FakeTefas(down=("YAT", "EMK"))
        self.assertFalse(self.update(client, stored_ok=True))
        self.assertEqual(self.dates(), [day])
        self.assertEqual(len(client.calls), 1, "TEFAS kapalıyken başka istek denenmemeli")
        fetch.sync_categories.assert_not_called()

    def test_scheduled_run_still_fails(self):
        self.store(3)
        with self.assertRaises(tefas.TefasError):
            self.update(FakeTefas(down=("YAT",)))

    def test_empty_store_fails(self):
        with self.assertRaises(tefas.TefasError):
            self.update(FakeTefas(down=("YAT",)), stored_ok=True)

    def test_full_refresh_never_falls_back(self):
        # --full bilerek istenir: TEFAS'a ulaşılamıyorsa "çekildi" sanılmasın diye hata verir
        self.store(3)
        with self.assertRaises(tefas.TefasError):
            self.update(FakeTefas(fail_from=TODAY - dt.timedelta(days=60)), full=True, stored_ok=True)

    def test_windows_fetched_before_the_outage_are_kept(self):
        self.store(50)
        self.assertFalse(self.update(FakeTefas(fail_from=TODAY - dt.timedelta(days=40)), stored_ok=True))
        self.assertEqual(len(self.dates()), 2)

    def test_open_tefas_writes_new_prices(self):
        self.store(3)
        self.assertTrue(self.update(FakeTefas(), stored_ok=True))
        self.assertEqual(self.dates()[-1], TODAY.isoformat())

    def test_maintenance_page_gives_a_clear_error(self):
        page = mock.MagicMock()
        page.__enter__.return_value = page
        page.read.return_value = "<html>planlı çalışma</html>".encode("utf-16")
        page.headers = {}
        with mock.patch("urllib.request.urlopen", return_value=page), self.assertRaisesRegex(tefas.TefasError, "bakim"):
            tefas._post(tefas.INFO_URL, {})

    def test_only_pushes_may_use_stored_prices(self):
        yml = (ROOT / ".github/workflows/update.yml").read_text(encoding="utf-8")
        self.assertEqual(yml.count("&& '--stored-ok'"), 1)
        self.assertIn("${{ github.event_name == 'push' && '--stored-ok' || '' }}", yml)


if __name__ == "__main__":
    unittest.main()

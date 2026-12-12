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
        # --full eski fiyatları sildiği için yarım depoyla yayın yapılmamalı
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

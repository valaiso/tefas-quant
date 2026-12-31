"""BES yenileme bildirimi: ne zaman gider, sepet farkları ve mesaj içerikleri (ağa çıkmaz, göndermez)."""
import contextlib
import datetime as dt
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
import bes_notify as bn


def profile(label, history, formed="2026-12-31", entry="2027-01-04", basket=None):
    return {"label": label, "formed": formed, "entry": entry, "history": history,
            "basket": basket or [{"c": c, "w": w, "n": f"{c} EMEKLİLİK FONU"} for c, w in history[-1]["items"]]}


def model():
    return {
        "asOf": "2027-01-04", "nextRebalance": "2027-02-26",
        "profiles": {
            "koruyucu": profile("Koruyucu", [{"date": "2026-10-30", "items": [["PPF", 100]]},
                                             {"date": "2026-12-31", "items": [["PPF", 100]]}]),
            "dengeli": profile("Dengeli", [{"date": "2026-10-30", "items": [["GCN", 20], ["CFA", 15], ["PPF", 65]]},
                                           {"date": "2026-12-31", "items": [["GCN", 25], ["KEH", 25], ["PPF", 50]]}]),
            "buyume": profile("Büyüme", [{"date": "2026-12-31", "items": [["GCN", 50], ["A&B", 50]]}]),
        },
    }


class WhenDue(unittest.TestCase):
    def test_latest_formation_and_entry(self):
        m = model()
        m["profiles"]["koruyucu"]["formed"] = "2026-10-30"
        self.assertEqual(bn.latest(m), ("2026-12-31", "2027-01-04"))

    def test_due_from_entry_day_for_ten_days(self):
        m = model()
        self.assertTrue(bn.is_due(m, dt.date(2027, 1, 4)))
        self.assertTrue(bn.is_due(m, dt.date(2027, 1, 14)))
        self.assertFalse(bn.is_due(m, dt.date(2027, 1, 15)))

    def test_old_formation_is_not_announced(self):
        m = model()
        for p in m["profiles"].values():
            p["formed"], p["entry"] = "2026-10-30", "2026-11-02"
        self.assertFalse(bn.is_due(m, dt.date(2026, 12, 20)))

    def test_no_profiles(self):
        self.assertEqual(bn.latest({"profiles": {}}), (None, None))
        self.assertFalse(bn.is_due({}, dt.date(2027, 1, 4)))


class Changes(unittest.TestCase):
    def test_added_removed_changed(self):
        ch = bn.changes([["GCN", 20], ["CFA", 15], ["PPF", 65]], [["GCN", 25], ["KEH", 25], ["PPF", 50]])
        self.assertEqual(ch["added"], ["KEH"])
        self.assertEqual(ch["removed"], [("CFA", 15)])
        self.assertEqual(ch["changed"], {"GCN": 5, "PPF": -15})
        self.assertFalse(ch["same"])

    def test_same_and_first(self):
        self.assertTrue(bn.changes([["PPF", 100]], [["PPF", 100]])["same"])
        first = bn.changes(None, [["GCN", 100]])
        self.assertTrue(first["first"])
        self.assertFalse(first["same"])


class Messages(unittest.TestCase):
    def setUp(self):
        self.n = bn.notice(model(), {"CFA": "CFA ALTIN EMEKLİLİK FONU"})

    def test_rows_are_tagged_against_the_previous_basket(self):
        d = next(p for p in self.n["profiles"] if p["key"] == "dengeli")
        self.assertEqual([(r["c"], r["w"], r["tag"]) for r in d["rows"]],
                         [("PPF", 50, "−15 puan"), ("GCN", 25, "+5 puan"), ("KEH", 25, "yeni")])
        self.assertEqual(d["removed"], [{"c": "CFA", "n": "CFA ALTIN EMEKLİLİK FONU", "w": 15}])
        self.assertEqual(d["prevDate"], "2026-10-30")
        self.assertEqual(d["rows"][0]["n"], bn.PPF_NAME)

    def test_unchanged_and_first_baskets(self):
        k = next(p for p in self.n["profiles"] if p["key"] == "koruyucu")
        self.assertTrue(k["same"])
        self.assertEqual([r["tag"] for r in k["rows"]], ["aynı"])
        b = next(p for p in self.n["profiles"] if p["key"] == "buyume")
        self.assertEqual({r["tag"] for r in b["rows"]}, {"yeni"})
        self.assertIsNone(b["prevDate"])

    def test_profiles_in_fixed_order(self):
        self.assertEqual([p["key"] for p in self.n["profiles"]], ["koruyucu", "dengeli", "buyume"])

    def test_push_message(self):
        p = bn.push_message(self.n)
        self.assertEqual(p["title"], "BES model portföyleri güncellendi")
        self.assertIn("31 Aralık 2026 yenilemesi", p["body"])
        self.assertIn("Koruyucu: PPF %100 (değişmedi)", p["body"])
        self.assertIn("Dengeli: PPF %50 · GCN %25 · KEH %25", p["body"])
        self.assertEqual(p["tag"], "tq-bes-2026-12-31")
        self.assertEqual(p["url"], "/tefas-quant/#/bes?tab=model")


class Attachment(unittest.TestCase):
    """E-postanın eki: yalnızca bu yenilemeye ait, düzgün basılmış rapor eklenir."""
    def pdf(self, d, title="TEFAS Quant BES Yenileme Raporu 2026-12-31", size=20_000):
        f = Path(d) / "bes-rapor.pdf"
        f.write_bytes(b"%PDF-1.4\n/Title (" + title.encode() + b")\n" + b"0" * size)
        return str(f)

    def test_only_this_renewals_report(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(bn.pdf_ok(self.pdf(d), "2026-12-31"))
            self.assertFalse(bn.pdf_ok(self.pdf(d), "2026-10-30"))                      # başka yenilemenin raporu
            self.assertFalse(bn.pdf_ok(self.pdf(d, title="TEFAS Quant"), "2026-12-31"))  # sayfa açılamadı
            self.assertFalse(bn.pdf_ok(self.pdf(d, size=10), "2026-12-31"))
            self.assertFalse(bn.pdf_ok(str(Path(d) / "yok.pdf"), "2026-12-31"))
        self.assertFalse(bn.pdf_ok(None, "2026-12-31"))

    def test_page_title_is_the_one_checked_here(self):
        js = (Path(bn.__file__).parents[1] / "assets/js/views/besreport.js").read_text(encoding="utf-8")
        self.assertIn("document.title = `TEFAS Quant BES Yenileme Raporu ${formed}`", js)

    def test_mail_carries_the_letter_and_the_pdf(self):
        smtp = mock.MagicMock()
        env = {"MAIL_USER": "a@example.org", "MAIL_APP_PASSWORD": "x", "MAIL_TO": "b@example.org"}
        n = bn.notice(model())
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(bn.smtplib, "SMTP_SSL", smtp), contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(bn.send_mail(*bn.email_parts(n, "https://example.org/tefas-quant"), (self.pdf(d), bn.pdf_name(n))))
        msg = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        self.assertEqual([(a.get_content_type(), a.get_filename()) for a in msg.iter_attachments()],
                         [("application/pdf", "TEFAS-Quant-BES-Yenileme-Raporu-31-Aralık-2026.pdf")])
        self.assertIn("ekte bilgilerinize sunulmuştur", msg.get_body(("html",)).get_content())


class Sending(unittest.TestCase):
    def run_main(self, *argv, env=None):
        out = io.StringIO()
        with mock.patch.object(bn, "fetch_json", side_effect=lambda url: model() if "bes_model" in url else {"funds": []}), \
                mock.patch.object(bn, "today_tr", return_value=dt.date(2027, 1, 4)), \
                mock.patch.dict(os.environ, env or {}, clear=True), \
                mock.patch("sys.argv", ["bes_notify.py", *argv, "--site-url", "https://example.org/tefas-quant"]), \
                contextlib.redirect_stdout(out):
            code = bn.main()
        return code, out.getvalue()

    def test_check_writes_github_output(self):
        with tempfile.TemporaryDirectory() as d:
            gh = Path(d) / "out.txt"
            code, _ = self.run_main("check", env={"GITHUB_OUTPUT": str(gh)})
            self.assertEqual(code, 0)
            self.assertEqual(gh.read_text(encoding="utf-8"), "formed=2026-12-31\ndue=true\n")

    def test_dry_run_sends_nothing(self):
        code, out = self.run_main("send", "--dry-run", "--test")
        self.assertEqual(code, 0)
        self.assertIn("Konu: [Deneme] TEFAS Quant | BES Model", out)
        self.assertIn("Ek: yok", out)  # --pdf verilmedi: yazı eksiz gider ve günlükte uyarı kalır
        self.assertIn("::warning::BES Yenileme Raporu PDF'i yok", out)
        self.assertIn("[Deneme] BES model portföyleri güncellendi", out)

    def test_without_secrets_nothing_is_sent_and_no_flag(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(bn, "FLAG", Path(d) / "flag"):
            code, out = self.run_main("send")
            self.assertEqual(code, 1)
            self.assertFalse((Path(d) / "flag").exists())
        self.assertIn("E-posta gönderilmedi", out)
        self.assertIn("Telefon bildirimi gönderilmedi", out)

    def test_flag_written_once_something_is_sent(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(bn, "FLAG", Path(d) / "flag"), \
                mock.patch.object(bn, "send_mail", return_value=True), mock.patch.object(bn, "send_push", return_value=False):
            code, _ = self.run_main("send")
            self.assertEqual(code, 0)
            self.assertEqual((Path(d) / "flag").read_text(encoding="utf-8"), "2026-12-31 e-posta=True telefon=False\n")

    def test_push_crash_after_the_mail_keeps_the_flag_and_is_visible(self):
        """E-posta gitti, bildirim beklenmeyen bir hata verdi: işaret yazılır (yazı ikinci kez gitmez), çalışma kırmızı biter."""
        seen = []

        def crash(_payload):
            seen.append(bn.FLAG.exists())   # işaret bildirimden önce yazılmış olmalı (iş o anda kesilse bile)
            raise ValueError("bozuk anahtar")

        with tempfile.TemporaryDirectory() as d, mock.patch.object(bn, "FLAG", Path(d) / "flag"), \
                mock.patch.object(bn, "send_mail", return_value=True), mock.patch.object(bn, "send_push", side_effect=crash):
            code, out = self.run_main("send")
            self.assertEqual((Path(d) / "flag").read_text(encoding="utf-8"), "2026-12-31 e-posta=True telefon=False\n")
        self.assertEqual((seen, code), ([True], 1))
        self.assertIn("::error::Telefon bildirimi gönderilemedi: ValueError: bozuk anahtar", out)

    def test_push_crash_without_a_mail_is_tried_again(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(bn, "FLAG", Path(d) / "flag"), \
                mock.patch.object(bn, "send_mail", return_value=False), mock.patch.object(bn, "send_push", side_effect=KeyError("x")):
            self.assertEqual(self.run_main("send")[0], 1)
            self.assertFalse((Path(d) / "flag").exists())

    def test_workflow_saves_the_flag_even_when_sending_fails(self):
        wf = (Path(bn.__file__).parents[1] / ".github/workflows/bes-bildirim.yml").read_text(encoding="utf-8")
        step = wf.split("- name: Gönderildi işaretini kaydet")[1]
        self.assertRegex(step.strip().splitlines()[0], r"^if: always\(\) && .*hashFiles\('bes-notified\.flag'\) != ''")

    def test_one_failing_device_does_not_stop_the_others(self):
        class WebPushException(Exception):
            response = mock.Mock(status_code=410)
        sent = []

        def webpush(subscription_info, **_kw):
            if subscription_info["endpoint"] != "c":
                raise {"a": ConnectionError("ağ yok"), "b": WebPushException("süresi doldu")}[subscription_info["endpoint"]]
            sent.append("c")

        rows = [{"endpoint": e, "subscription": {"app": bn.APP, "endpoint": e}} for e in "abc"]
        supabase = lambda method, _params: bn.json.dumps(rows).encode() if method == "GET" else (_ for _ in ()).throw(OSError("silinemedi"))
        with mock.patch.dict("sys.modules", pywebpush=mock.Mock(WebPushException=WebPushException, webpush=webpush)), \
                mock.patch.object(bn, "_supabase", supabase), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.dict(os.environ, {"SUPABASE_SERVICE_ROLE_KEY": "x", "VAPID_PRIVATE_KEY": "y"}):
            self.assertTrue(bn.send_push({"title": "t"}))
        self.assertEqual(sent, ["c"])

    def test_ordinary_push_failure_after_the_mail_is_visible(self):
        """E-posta gitti, bildirim denendi ama hiçbir cihaza gitmedi: işaret yazılır, çalışma kırmızı biter. Abone yoksa hata değildir."""
        class WebPushException(Exception):
            def __init__(self, status):
                super().__init__(f"HTTP {status}")
                self.response = mock.Mock(status_code=status)

        rows = [{"endpoint": e, "subscription": {"app": bn.APP, "endpoint": e}} for e in "ab"]
        cases = {"liste okunamadı": (OSError("HTTP 401"), None, 1), "anahtar geçersiz": (rows, WebPushException(403), 1),
                 "ağ yok": (rows, ConnectionError("ağ yok"), 1), "abone yok": ([], None, 0), "süresi dolmuş": (rows, WebPushException(410), 0)}
        for name, (listing, push, want) in cases.items():
            def supabase(method, _params, listing=listing):
                if isinstance(listing, Exception):
                    raise listing
                return bn.json.dumps(listing).encode()

            with self.subTest(name), tempfile.TemporaryDirectory() as d, mock.patch.object(bn, "FLAG", Path(d) / "flag"), \
                    mock.patch.object(bn, "send_mail", return_value=True), mock.patch.object(bn, "_supabase", supabase), \
                    mock.patch.dict("sys.modules", pywebpush=mock.Mock(WebPushException=WebPushException, webpush=mock.Mock(side_effect=push))):
                code, out = self.run_main("send", env={"SUPABASE_SERVICE_ROLE_KEY": "x", "VAPID_PRIVATE_KEY": "y"})
                self.assertEqual(code, want, out)
                self.assertEqual("::error::" in out, bool(want))
                self.assertTrue((Path(d) / "flag").exists())

    def test_test_run_leaves_no_flag(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(bn, "FLAG", Path(d) / "flag"), \
                mock.patch.object(bn, "send_mail", return_value=True), mock.patch.object(bn, "send_push", return_value=True):
            code, _ = self.run_main("send", "--test")
            self.assertEqual(code, 0)
            self.assertFalse((Path(d) / "flag").exists())


if __name__ == "__main__":
    unittest.main()

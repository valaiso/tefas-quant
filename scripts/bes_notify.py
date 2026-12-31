"""BES model portföyleri yenilenince e-posta (resmî yazı + PDF eki) ve telefon bildirimi.

    python scripts/bes_notify.py check --site-url https://valaiso.github.io/tefas-quant
    python scripts/bes_notify.py send  --site-url https://valaiso.github.io/tefas-quant --pdf bes-rapor.pdf [--test] [--dry-run]

BES modelleri (Koruyucu, Dengeli, Büyüme) iki ayda bir, çift ayların son işlem gününde yeniden kurulur (bes.py,
PERIOD_MONTHS). Yeni sepet ertesi iş gününün fiyatı gelince siteye çıkar. Günlük yayın her bittiğinde
.github/workflows/bes-bildirim.yml bu betiği çalıştırır:

  check  yayındaki bes_model.json'dan son yenileme gününü okur; GITHUB_OUTPUT'a formed=<gün> ve due=true|false
         yazar. due yalnızca yenilemenin giriş günü üzerinden NOTIFY_DAYS günden az geçtiyse true olur; böylece
         eski bir yenileme (ilk kurulumda ya da önbellek kaybolunca) yeniden bildirilmez.
  send   resmî yazıyı ekinde BES Yenileme Raporu PDF'iyle (sitedeki #/besrapor sayfası; iş akışı basar) e-postayla,
         kısa özetini telefona (TEFAS Quant ana ekran uygulamasına Web Push) gönderir. PDF yoksa ya da başka bir
         yenilemeye aitse yazı eksiz gider ve bunu söyler. En az biri giderse bes-notified.flag yazar (--test hariç);
         iş akışı bunu önbelleğe kaydeder ve aynı yenileme için tekrar göndermez. İşaret e-posta gider gitmez, telefon
         bildiriminden önce yazılır: bildirimdeki bir hata e-postayı yeniden göndermez, çalışma kırmızı biter.

Ortam değişkenleri (GitHub Actions secret, depoda tutulmaz):
    MAIL_USER, MAIL_APP_PASSWORD, MAIL_TO        e-posta (aylık rapor e-postasıyla ortak)
    SUPABASE_SERVICE_ROLE_KEY, VAPID_PRIVATE_KEY telefon bildirimi (Analiz'in bildirim işiyle aynı anahtarlar);
                                                 VAPID_PRIVATE_KEY yoksa yalnızca e-posta gider
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import smtplib
import ssl
import tempfile
import urllib.parse
import urllib.request
from email.message import EmailMessage
from pathlib import Path

import mail_template as mt

TR = dt.timezone(dt.timedelta(hours=3))  # Türkiye, yaz saati yok
NOTIFY_DAYS = 10          # yenilemenin giriş gününden bu kadar gün sonrasına kadar bildirilir
PUSH_LINE = 36            # telefon bildiriminde satır başına en çok karakter (kilit ekranında kesilmesin)
FLAG = Path("bes-notified.flag")
SUPABASE_URL = "https://jqmfvinbzgqyitqquzdc.supabase.co"  # Analiz'in Supabase projesi (abonelikler orada)
APP = "tefas-quant"
VAPID_SUBJECT = "mailto:valaiso@users.noreply.github.com"
ORDER = ("koruyucu", "dengeli", "buyume")
PPF_NAME = "Para piyasası fonu (kendi emeklilik şirketinin)"
MONTHS = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


def tarih(iso: str | None) -> str:
    """'2026-12-31' -> '31 Aralık 2026'."""
    if not iso:
        return "—"
    d = dt.date.fromisoformat(iso[:10])
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def today_tr() -> dt.date:
    return dt.datetime.now(TR).date()


# ------------------------------------------------------------------ veri
def latest(model: dict) -> tuple[str | None, str | None]:
    """Son yenilemenin kurulum ve giriş günü (profiller arasında en yenisi)."""
    profiles = [p for p in (model.get("profiles") or {}).values() if p and p.get("formed")]
    if not profiles:
        return None, None
    p = max(profiles, key=lambda x: x["formed"])
    return p["formed"], p.get("entry")


def is_due(model: dict, today: dt.date, days: int = NOTIFY_DAYS) -> bool:
    """Son yenileme bildirilecek kadar yeni mi: giriş günü (yoksa kurulum günü) bugünden en çok `days` gün önce."""
    formed, entry = latest(model)
    if not formed:
        return False
    since = (today - dt.date.fromisoformat((entry or formed)[:10])).days
    return 0 <= since <= days


def changes(prev: list | None, cur: list) -> dict:
    """Önceki ve yeni sepet ([[kod, ağırlık], ...]) arasındaki fark: eklenen, çıkan ve ağırlığı değişen fonlar."""
    old = {c: w for c, w in (prev or [])}
    new = {c: w for c, w in cur}
    return {
        "first": prev is None,
        "added": [c for c in new if c not in old],
        "removed": [(c, old[c]) for c in old if c not in new],
        "changed": {c: new[c] - old[c] for c in new if c in old and new[c] != old[c]},
        "same": prev is not None and old == new,
    }


def notice(model: dict, names: dict[str, str] | None = None) -> dict:
    """Bildirimin içeriği: her profil için yeni sepet (kod, ad, oran, değişim) ve çıkan fonlar."""
    names = names or {}
    formed, entry = latest(model)
    out = []
    for key in ORDER:
        p = (model.get("profiles") or {}).get(key)
        if not p:
            continue
        hist = p.get("history") or []
        idx = next((i for i in range(len(hist) - 1, -1, -1) if hist[i].get("date") == p.get("formed")), len(hist) - 1)
        cur = hist[idx]["items"] if hist else [[b["c"], b["w"]] for b in p.get("basket", [])]
        prev = hist[idx - 1]["items"] if idx > 0 else None
        ch = changes(prev, cur)
        basket_names = {b["c"]: b.get("n") for b in p.get("basket", [])}

        def name(c: str) -> str:
            return PPF_NAME if c == "PPF" else (basket_names.get(c) or names.get(c) or c)

        rows = []
        for c, w in sorted(cur, key=lambda x: (-x[1], x[0])):
            if ch["first"] or c in ch["added"]:
                tag = "yeni"
            elif c in ch["changed"]:
                d = ch["changed"][c]
                tag = f"{'+' if d > 0 else '−'}{abs(d)} puan"
            else:
                tag = "aynı"
            rows.append({"c": c, "n": name(c), "w": w, "tag": tag})
        out.append({
            "key": key, "label": p.get("label", key.title()), "rows": rows, "same": ch["same"],
            "removed": [{"c": c, "n": name(c), "w": w} for c, w in ch["removed"]],
            "prevDate": hist[idx - 1]["date"] if idx > 0 else None,
        })
    return {"formed": formed, "entry": entry, "next": model.get("nextRebalance"), "profiles": out}


# ------------------------------------------------------------------ mesajlar
def _basket_lines(label: str, funds: list[str], suffix: str = "", limit: int = PUSH_LINE) -> list[str]:
    """Bildirimde bir profilin sepeti: 'Dengeli: PPF %65 · CFA %20 · GCN %15'. Satır `limit` karakteri aşacaksa fon
    sınırında alt satıra geçilir, kalan satırın sonunda ' ·' durur (tek fon bile sığmıyorsa satır uzun kalır)."""
    def text(i: int, items: list[str], last: bool) -> str:
        return (f"{label}: " if i == 0 else "") + " · ".join(items) + (suffix if last else " ·")

    if not funds:
        return [f"{label}: —{suffix}"]
    lines: list[list[str]] = [[]]
    for k, fund in enumerate(funds):
        more = k < len(funds) - 1
        if lines[-1] and len(text(len(lines) - 1, lines[-1] + [fund], not more)) > limit:
            lines.append([])
        lines[-1].append(fund)
    return [text(i, items, i == len(lines) - 1) for i, items in enumerate(lines)]


def push_message(n: dict) -> dict:
    """Telefon bildirimi (düz metin; sistem uygulama adını ve logoyu kendisi gösterir). Başlık '{konu} {durum}';
    gövde: yenileme günü, her profilin sepeti (fon ayracı ' · ', satır ≤ PUSH_LINE karakter), son satırda sonraki
    yenileme."""
    lines = [f"{tarih(n['formed'])} yenilemesi"]
    for p in n["profiles"]:
        lines += _basket_lines(p["label"], [f"{r['c']} {mt.pct(r['w'])}" for r in p["rows"]],
                               " (değişmedi)" if p["same"] else "")
    if n.get("next"):
        lines.append(f"Sonraki yenileme: {tarih(n['next'])}")
    return {
        "title": "BES model portföyleri güncellendi",
        "body": "\n".join(lines),
        "tag": f"tq-bes-{n['formed']}",
        "url": "/tefas-quant/#/bes?tab=model",
    }


def _preheader(n: dict) -> str:
    """Gelen kutusu önizlemesi: '31 Ağustos 2026 yenilemesi: Koruyucu sepeti değişmedi; Dengeli ve Büyüme sepetleri
    güncellendi.' (gruplar profil sırasıyla)."""
    groups: dict[str, list[str]] = {}
    for p in n["profiles"]:
        state = "same" if p["same"] else "changed" if p["prevDate"] else "first"
        groups.setdefault(state, []).append(p["label"])
    verb = {"same": "değişmedi", "changed": "güncellendi", "first": "ilk kez kuruldu"}
    parts = [f"{mt.join_tr(labels)} {'sepeti' if len(labels) == 1 else 'sepetleri'} {verb[state]}"
             for state, labels in groups.items()]
    return f"{tarih(n['formed'])} yenilemesi" + (f": {'; '.join(parts)}." if parts else ".")


def _profile_line(p: dict) -> str:
    """Yazıda bir modelin tek cümlelik özeti (ayrıntı PDF'te)."""
    basket = ", ".join(f"{r['c']} {mt.pct(r['w'])}" for r in p["rows"])
    if not p["prevDate"]:
        return f"{p['label']} modelinin sepeti ilk kez kurulmuştur: {basket}."
    if p["same"]:
        return f"{p['label']} modelinin sepeti değişmemiştir: {basket}."
    added = mt.join_tr([r["c"] for r in p["rows"] if r["tag"] == "yeni"])
    removed = mt.join_tr([f"{r['c']} ({mt.pct(r['w'])})" for r in p["removed"]])
    return (f"{p['label']} modelinin yeni sepeti: {basket}." + (f" Sepete giren: {added}." if added else "")
            + (f" Sepetten çıkan: {removed}." if removed else ""))


def pdf_name(n: dict) -> str:
    """Ekin dosya adı: TEFAS-Quant-BES-Yenileme-Raporu-31-Aralık-2026.pdf (aylık raporun ekleriyle aynı düzen)."""
    return f"TEFAS-Quant-BES-Yenileme-Raporu-{tarih(n['formed']).replace(' ', '-')}.pdf"


def pdf_ok(path: str | None, formed: str) -> bool:
    """Basılan PDF bu yenilemenin raporu mu: boş değil ve başlığı 'BES Yenileme Raporu <gün>' (besreport.js yazar).
    Sayfa açılamadıysa ya da site eski veriyi gösterdiyse başlık tutmaz; yanlış rapor eklenmez."""
    if not path or not Path(path).exists():
        return False
    data = Path(path).read_bytes()
    return len(data) > 10_000 and f"BES Yenileme Raporu {formed}".encode() in data


def email_parts(n: dict, site_url: str, with_pdf: bool = True) -> tuple[str, str, str]:
    """E-posta: konu, HTML ve düz metin gövde (mail_template.letter; tablo yok, ayrıntılar PDF ekinde)."""
    when = tarih(n["formed"])
    prev = next((p["prevDate"] for p in n["profiles"] if p["prevDate"]), None)
    konu = f"BES Model Portföyleri Yenileme Raporu – {when}"
    models = mt.join_tr([p["label"] for p in n["profiles"]])
    ppf = any(r["c"] == "PPF" for p in n["profiles"] for r in p["rows"])  # para piyasası payı yalnızca trend kuralıyla gelir
    paras = [
        "Sayın İlgili,",
        f"TEFAS Quant BES model portföyleri ({models}) {when} kapanış fiyatlarıyla {'yeniden ' if prev else ''}kurulmuştur. "
        + ("Yenilemeye ait rapor ekte bilgilerinize sunulmuştur." if with_pdf
           else "Yenileme raporunun PDF dosyası bu kez hazırlanamadığı için yazıya eklenememiştir."),
        "\n".join([*(_profile_line(p) for p in n["profiles"]),  # her model kendi satırında, arada boşluk yok
                   *(["PPF, kendi emeklilik şirketinizin para piyasası fonudur."] if ppf else [])]),
        "Raporda her modelin yeni sepeti"
        + (f", bir önceki yenilemeye ({tarih(prev)}) göre değişiklikler" if prev else "")
        + (", trend kuralının etkisi" if ppf else "") + ", kıyaslarla karşılaştırmalı dönem getirileri ve son yenilemelerin sepetleri yer almaktadır.",
        (f"Bir sonraki yenileme {tarih(n['next'])} kapanışıyla yapılacaktır. " if n.get("next") else "")
        + "BES'te fon dağılımı yılda 12 kez değiştirilebilir; iki aylık yenileme bunun 6'sını kullanır.",
        f"Rapora aşağıdaki bağlantıdan {'da ' if with_pdf else ''}ulaşabilirsiniz.",
    ]
    subject = f"TEFAS Quant | {konu}"
    body_html, body_text = mt.letter(
        subject=subject, preheader=_preheader(n), doc_type="BES Model Portföyleri", date=tarih(today_tr().isoformat()),
        konu=konu, paras=paras, link=f"{site_url.rstrip('/')}/#/besrapor",
        closing="Bilgilerinize sunar, iyi çalışmalar dileriz.",
        files=[f"TEFAS Quant {konu} (PDF)"] if with_pdf else [],
        note=("Model sepetleri geçmiş fiyatlardan kurallı olarak oluşturulur; geçmiş getiri gelecekteki sonuçların "
              f"göstergesi değildir. Bu e-posta{' ve eki' if with_pdf else ''} yatırım tavsiyesi niteliği taşımaz."))
    return subject, body_html, body_text


# ------------------------------------------------------------------ gönderim
def fetch_json(url: str) -> dict:
    sep = "&" if "?" in url else "?"
    with urllib.request.urlopen(f"{url}{sep}t={dt.datetime.now().timestamp():.0f}", timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def send_mail(subject: str, body_html: str, body_text: str, pdf: tuple[str, str] | None = None) -> bool:
    """pdf: (dosya yolu, ekteki adı)."""
    user = os.environ.get("MAIL_USER", "").strip()
    pw = os.environ.get("MAIL_APP_PASSWORD", "").replace(" ", "").strip()
    to = [a.strip() for a in os.environ.get("MAIL_TO", "").split(",") if a.strip()]
    if not (user and pw and to):
        print("::warning::E-posta gönderilmedi: MAIL_USER, MAIL_APP_PASSWORD ve MAIL_TO secret'ları tanımlı olmalı")
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"TEFAS Quant <{user}>"
    msg["To"] = ", ".join(to)
    msg.set_content(body_text)
    msg.add_alternative(body_html, subtype="html")
    if pdf:
        msg.add_attachment(Path(pdf[0]).read_bytes(), maintype="application", subtype="pdf", filename=pdf[1])
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=60) as s:
            s.login(user, pw)
            s.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        print(f"::warning::E-posta gönderilemedi: {e}")
        return False
    print(f"E-posta gönderildi: {len(to)} alıcı")
    return True


def _supabase(method: str, params: dict) -> bytes:
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    req = urllib.request.Request(f"{SUPABASE_URL}/rest/v1/push_subscriptions?{urllib.parse.urlencode(params)}",
                                 method=method, headers={"apikey": key, "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


class PushError(RuntimeError):
    """Bildirim denendi ama hiçbir cihaza gitmedi (abonelik listesi okunamadı, anahtar geçersiz, ağ yok)."""


def send_push(payload: dict) -> bool:
    """TEFAS Quant ana ekran uygulamasına abone cihazlara Web Push (Analiz'in tq_report_push.py'si ile aynı yol).

    Gönderilecek bir şey yoksa (secret ya da abone yok, aboneliklerin süresi dolmuş) False döner; denenip hiçbir cihaza
    gidemezse PushError verir."""
    if not (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") and os.environ.get("VAPID_PRIVATE_KEY")):
        print("::warning::Telefon bildirimi gönderilmedi: SUPABASE_SERVICE_ROLE_KEY ve VAPID_PRIVATE_KEY secret'ları tanımlı olmalı")
        return False
    from pywebpush import WebPushException, webpush  # yalnızca gönderimde gerekir (iş akışı kurar)

    try:
        rows = json.loads(_supabase("GET", {"select": "endpoint,subscription"}))
    except OSError as e:
        raise PushError(f"abonelikler okunamadı: {e}") from e
    subs = [r for r in rows if (r.get("subscription") or {}).get("app") == APP]
    if not subs:
        print("::warning::TEFAS Quant bildirim aboneliği yok (telefonda uygulamadan zil ile açılmalı)")
        return False
    with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as key_file:
        key_file.write(os.environ["VAPID_PRIVATE_KEY"].replace("\\n", "\n"))
    sent, failed = 0, None
    try:
        for sub in subs:
            info = {k: v for k, v in sub["subscription"].items() if k != "app"}
            try:
                webpush(subscription_info=info, data=json.dumps(payload, ensure_ascii=False),
                        vapid_private_key=key_file.name, vapid_claims={"sub": VAPID_SUBJECT}, ttl=24 * 3600, timeout=30)
                sent += 1
            except WebPushException as error:
                if getattr(error.response, "status_code", None) in (404, 410):
                    try:
                        _supabase("DELETE", {"endpoint": f"eq.{sub['endpoint']}"})
                        print("süresi dolmuş abonelik silindi")
                    except OSError as e:
                        print(f"::warning::Süresi dolmuş abonelik silinemedi: {e}")
                else:
                    failed = error
                    print(f"::warning::Bildirim gönderilemedi: {error}")
            except OSError as error:  # ağ hatası (requests hataları da buradan türer): öteki cihazlar denenmeye devam eder
                failed = error
                print(f"::warning::Bildirim gönderilemedi: {error}")
    finally:
        os.unlink(key_file.name)
    print(f"Telefon bildirimi: {sent}/{len(subs)} cihaz")
    if failed is not None and not sent:
        raise PushError(f"hiçbir cihaza gitmedi: {failed}") from failed
    return sent > 0


# ------------------------------------------------------------------ giriş
def _output(**kv) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    lines = [f"{k}={v}" for k, v in kv.items()]
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    print(" · ".join(lines))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=("check", "send"))
    ap.add_argument("--site-url", required=True)
    ap.add_argument("--pdf", default=None, help="e-postanın eki: basılmış BES Yenileme Raporu")
    ap.add_argument("--test", action="store_true", help="deneme: başlığa [Deneme] eklenir, işaret yazılmaz")
    ap.add_argument("--dry-run", action="store_true", help="göndermeden içeriği yazdır")
    ap.add_argument("--html-out", default=None, help="--dry-run ile e-posta HTML'ini bu dosyaya yaz")
    args = ap.parse_args()
    site = args.site_url.rstrip("/")

    try:
        model = fetch_json(f"{site}/data/bes_model.json")
    except (OSError, ValueError) as e:
        print(f"::warning::bes_model.json okunamadı: {e}")
        if args.action == "check":
            _output(formed="", due="false")
            return 0
        return 1
    formed, entry = latest(model)

    if args.action == "check":
        due = is_due(model, today_tr())
        print(f"Son BES yenilemesi {formed} (giriş {entry}); bildirim zamanı {'evet' if due else 'değil'}")
        _output(formed=formed or "", due=str(due).lower())
        return 0

    if not formed:
        print("::warning::bes_model.json'da yenileme yok; bildirim gönderilmedi")
        return 1
    try:
        names = {f["c"]: f.get("n") for f in fetch_json(f"{site}/data/bes.json").get("funds", [])}
    except (OSError, ValueError):
        names = {}  # çıkan fonların adı yerine kodu yazılır
    n = notice(model, names)
    with_pdf = pdf_ok(args.pdf, formed)
    if not with_pdf:
        print(f"::warning::BES Yenileme Raporu PDF'i yok ya da {formed} yenilemesine ait değil; e-posta eksiz gidiyor")
    subject, body_html, body_text = email_parts(n, site, with_pdf)
    push = push_message(n)
    if args.test:
        subject = f"[Deneme] {subject}"
        push = {**push, "title": f"[Deneme] {push['title']}", "tag": f"{push['tag']}-deneme"}
    if args.dry_run:
        print(f"Konu: {subject}\nEk: {pdf_name(n) if with_pdf else 'yok'}\n\n{body_text}\n--- telefon ---\n{json.dumps(push, ensure_ascii=False, indent=1)}")
        if args.html_out:
            Path(args.html_out).write_text(body_html, encoding="utf-8")
        return 0

    mailed = send_mail(subject, body_html, body_text, (args.pdf, pdf_name(n)) if with_pdf else None)
    pushed, push_error = False, False

    def mark():
        if (mailed or pushed) and not args.test:
            FLAG.write_text(f"{formed} e-posta={mailed} telefon={pushed}\n", encoding="utf-8")

    mark()  # e-posta gitti: bundan sonra ne olursa olsun aynı yazı ikinci kez gitmemeli
    try:
        pushed = send_push(push)
    except Exception as e:  # noqa: BLE001 - beklenmeyen hata da işareti engellememeli; çalışma kırmızı biter, gizlenmez
        push_error = True
        print(f"::error::Telefon bildirimi gönderilemedi: {type(e).__name__}: {e}")
    mark()
    return 0 if (mailed or pushed) and not push_error else 1


if __name__ == "__main__":
    raise SystemExit(main())

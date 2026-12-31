#!/usr/bin/env python3
"""Veri deposunun (data/tefas.sqlite) haftalık yedeği ve geri yüklenmesi.

Depo yalnızca GitHub Actions önbelleğinde durur; 7 gün kullanılmayan önbellek silinir. Fiyatlar TEFAS'tan yeniden
çekilebilir, ama yayımlanmış notların, ücretlerin ve kategorilerin geçmişi geri gelmez. Yedekler "veri-yedek" adlı
GitHub sürümünün (release) ekleri olarak saklanır.

    python scripts/backup_db.py run --db data/tefas.sqlite       # yedek al, yükle, geri indirip dene, eskileri sil
    python scripts/backup_db.py restore --db data/tefas.sqlite   # en yeni yedeği geri yükle (dosya yoksa ya da bozuksa)
    python scripts/backup_db.py check --db data/tefas.sqlite     # dosya sağlam mı, fiyat arşivi kısalmış mı (önbelleğe kaydetmeden)

TEFAS 5 yıldan eski günleri artık vermiyor: geçmiş testlerin başı (model.TEST_START) yalnızca bu depoda ve yedeklerde durur. Bu
yüzden "yedek yok" ile "yedek listesi okunamadı" ayrı şeylerdir, eski günleri eksik bir depo da ne kaydedilir ne yedeklenir.

Depo herkese açık olduğu için yedek de herkese açıktır: yalnızca TABLES listesindeki (herkese açık fon verisi) tablo ve
sütunlar yedeklenir; listede olmayan bir tablo ya da sütun görülürse yedek alınmaz.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import lzma
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

TAG = "veri-yedek"
NAME_RE = re.compile(r"^tefas-(\d{4}-\d{2}-\d{2})\.sqlite\.xz$")
KEEP_WEEKLY, KEEP_MONTHLY = 8, 12   # son 8 yedek + son 12 ayın ilk yedekleri
MIN_AGE_DAYS = 5                    # bundan yeni yedek varsa zamanlanmış ikinci deneme atlanır

TABLES = {
    "prices": {"date", "code", "price", "shares", "investors", "size"},
    "bes_prices": {"date", "code", "price", "shares", "investors", "size"},
    "funds": {"code", "name", "category", "category_src", "fee", "stopaj", "trading_active", "is_serbest", "fvt_updated"},
    "bes_funds": {"code", "name"},
    "scores": {"date", "code", "score", "signal", "category"},
    "fee_history": {"code", "date", "fee", "stopaj"},
    "category_history": {"code", "date", "category", "src"},
    "kap_portfolio": {"code", "disclosure_index", "period", "publish_date", "n_stocks", "equity", "max_w", "top3", "top5",
                      "top_name", "coverage", "checked_at", "holdings_v"},
    "kap_holdings": {"code", "key", "name", "w"},
    "kap_ter": {"code", "period", "months", "ter", "ter_net", "max_ter", "mgmt_share", "publish_date", "disclosure_index"},
    "meta": {"key", "value"},
}
REQUIRED = ("prices", "funds", "scores")   # boş olamaz
ARCHIVE = ("prices", "bes_prices")         # eski günleri TEFAS'tan yeniden çekilemeyen tablolar
RESET_HINT = ("Eksiksiz depo son yedekte: Actions önbelleğindeki tefas-quant-db-… kayıtlarını silin, sonraki günlük iş "
              "yedekten devam eder.")


def inspect(path: Path) -> dict:
    """Dosya sağlamlığı ve içerik özeti: {"rows": {tablo: satır}, "from", "to"}. Sorun varsa ValueError."""
    conn = sqlite3.connect(f"file:{Path(path).resolve().as_posix()}?mode=ro", uri=True)
    try:
        res = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if res != "ok":
            raise ValueError(f"veritabanı bozuk: {res}")
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        rows = {}
        for t in names:
            cols = {r[1] for r in conn.execute(f'PRAGMA table_info("{t}")')}
            extra = cols - TABLES.get(t, set())
            if t not in TABLES or extra:
                raise ValueError(f"listede olmayan tablo ya da sütun: {t} {sorted(extra)}; yedek herkese açık olduğu için durduruldu")
            rows[t] = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        empty = [t for t in REQUIRED if not rows.get(t)]
        if empty:
            raise ValueError(f"boş ya da eksik tablo: {', '.join(empty)}")
        lo, hi = conn.execute("SELECT MIN(date), MAX(date) FROM prices").fetchone()
        return {"rows": rows, "from": lo, "to": hi}
    finally:
        conn.close()


def starts(path: Path) -> dict:
    """Fiyat arşivinin başı: {tablo: en eski gün}; boş ya da olmayan tablo yazılmaz. Dosya bozuksa hata."""
    conn = sqlite3.connect(f"file:{Path(path).resolve().as_posix()}?mode=ro", uri=True)
    try:
        res = conn.execute("PRAGMA quick_check").fetchone()[0]
        if res != "ok":
            raise ValueError(f"veritabanı bozuk: {res}")
        have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        first = {t: conn.execute(f"SELECT MIN(date) FROM {t}").fetchone()[0] for t in ARCHIVE if t in have}
        return {t: d for t, d in first.items() if d}
    finally:
        conn.close()


def shortened(now: dict, before: dict) -> list[str]:
    """Başı ileri kaymış (ya da boşalmış) tablolar; `before` boşsa kıyas yoktur (ilk kurulum)."""
    return [f"{t} {now.get(t) or 'boş'} (önceki {d})" for t, d in before.items() if not now.get(t) or now[t] > d]


def make(db: Path, out_dir: Path, day: dt.date) -> Path:
    """Veritabanının tutarlı, sıkıştırılmış kopyası: tefas-YYYY-AA-GG.sqlite.xz."""
    if not Path(db).exists():
        raise ValueError(f"veritabanı yok: {db}")
    out_dir.mkdir(parents=True, exist_ok=True)
    raw = out_dir / f"tefas-{day:%Y-%m-%d}.sqlite"
    raw.unlink(missing_ok=True)
    conn = sqlite3.connect(db)
    try:
        conn.execute("VACUUM INTO ?", (str(raw),))
    finally:
        conn.close()
    packed = raw.with_name(raw.name + ".xz")
    with open(raw, "rb") as src, lzma.open(packed, "wb", preset=4) as dst:
        shutil.copyfileobj(src, dst, 1 << 20)
    raw.unlink()
    return packed


def unpack(packed: Path, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    with lzma.open(packed, "rb") as src, open(target, "wb") as dst:
        shutil.copyfileobj(src, dst, 1 << 20)
    return target


def dated(names: list[str]) -> list[tuple[str, str]]:
    """[(tarih, dosya adı)], en yeni önce; yedek adına uymayanlar atlanır."""
    return sorted(((m.group(1), n) for n in names if (m := NAME_RE.match(n))), reverse=True)


def expired(names: list[str], weekly: int = KEEP_WEEKLY, monthly: int = KEEP_MONTHLY) -> list[str]:
    """Silinecek yedekler: son `weekly` yedek ve son `monthly` ayın ilk yedeği dışındakiler."""
    items = dated(names)
    keep = {n for _, n in items[:weekly]}
    first = {}
    for d, n in reversed(items):
        first.setdefault(d[:7], n)
    keep |= {first[m] for m in sorted(first, reverse=True)[:monthly]}
    return [n for _, n in items if n not in keep]


# ---------------------------------------------------------------- GitHub sürümü (gh komutu)

def _gh(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], check=check, capture_output=True, text=True, encoding="utf-8")


def remote_names() -> list[str] | None:
    """Sürümdeki dosya adları; sürüm hiç yoksa None. Liste okunamazsa (ağ, yetki, GitHub kesintisi) hata: "yedek yok" sanılırsa
    depo sessizce baştan, eski günler olmadan kurulur."""
    r = _gh("release", "view", TAG, "--json", "assets", check=False)
    if r.returncode == 0:
        return [a["name"] for a in json.loads(r.stdout)["assets"]]
    why = (r.stderr or "").strip()
    if why == "release not found":
        # gh depoya erişemeyince de (HTTP 404) aynı metni yazar; sürüm listesi okunuyor ve etiket orada yoksa gerçekten yoktur
        r = _gh("release", "list", "--limit", "100", "--json", "tagName", check=False)
        if r.returncode == 0 and TAG not in {x["tagName"] for x in json.loads(r.stdout)}:
            return None
        why = (r.stderr or "").strip() or why
    raise ValueError(f"yedek listesi okunamadı: {why or 'gh hata verdi'}")


def download(name: str, out_dir: Path) -> Path:
    _gh("release", "download", TAG, "--pattern", name, "--dir", str(out_dir), "--clobber")
    return out_dir / name


def fetch_newest(have: list[tuple[str, str]], out_dir: Path) -> tuple[str, Path] | None:
    """En yeni açılabilen yedek: (tarih, açılmış dosya). Bozuk olan atlanır; hiç yedek yoksa None, hepsi bozuksa hata."""
    for day, name in have:
        try:
            got = unpack(download(name, out_dir), out_dir / "tefas.sqlite")
            inspect(got)
            return day, got
        except (ValueError, OSError, EOFError, lzma.LZMAError, sqlite3.DatabaseError, subprocess.CalledProcessError) as exc:
            print(f"[yedek] {name} kullanılamadı ({getattr(exc, 'stderr', '') or exc}); bir öncekine bakılıyor")
    if have:
        raise ValueError(f"{len(have)} yedek var ama hiçbiri indirilip açılamadı")
    return None


def run(db: Path, force: bool) -> int:
    """force yalnızca "son yedek yeni" kontrolünü atlar; kısalmış arşiv hiçbir durumda yedeklenmez."""
    today = dt.datetime.now(dt.timezone.utc).date()
    names = remote_names()
    have = dated(names or [])
    if have and not force and (today - dt.date.fromisoformat(have[0][0])).days < MIN_AGE_DAYS:
        print(f"[yedek] son yedek {have[0][0]}, yenisine gerek yok")
        return 0
    if not Path(db).exists():
        raise ValueError(f"veritabanı yok: {db} (önbellek geri yüklenememiş)")
    before = inspect(db)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        # Son yedek indirilip arşivin başı karşılaştırılır (haftada bir ~40 MB). Kısalmış depo yedeklenirse eski günleri taşıyan
        # yedekler zamanla silinir ve o günler bir daha bulunamaz.
        old_dir = tmp / "onceki"
        old_dir.mkdir()
        try:
            old = fetch_newest(have, old_dir)
        except ValueError as exc:
            raise ValueError(f"{exc}; arşivin başı karşılaştırılamadığı için yeni yedek alınmadı. Sorun geçici değilse açılmayan "
                             f"dosyaları {TAG} sürümünden silin, sonraki yedek karşılaştırmasız alınır.") from exc
        lost = shortened(starts(db), starts(old[1])) if old else []
        if lost:
            raise ValueError(f"fiyat arşivinin başı {old[0]} yedeğine göre eksik: {', '.join(lost)}; yedek alınmadı. {RESET_HINT}")
        packed = make(db, tmp, today)
        print(f"[yedek] {packed.name}: {packed.stat().st_size / 1e6:.1f} MB · fiyat {before['from']} – {before['to']} · satır {before['rows']}")
        if names is None:
            _gh("release", "create", TAG, "--prerelease", "--title", "Veri yedeği",
                "--notes", "Haftalık veritabanı yedekleri (herkese açık TEFAS ve KAP fon verisi). scripts/backup_db.py yönetir.")
        _gh("release", "upload", TAG, str(packed), "--clobber")
        # Geri yükleme denemesi: yüklenen dosya geri indirilip açılır, içeriği kaynakla karşılaştırılır
        check_dir = tmp / "deneme"
        check_dir.mkdir()
        after = inspect(unpack(download(packed.name, check_dir), check_dir / "tefas.sqlite"))
        if after != before:
            raise ValueError(f"geri yüklenen yedek kaynakla aynı değil: {after} != {before}")
        print("[yedek] geri yükleme denemesi geçti: satır sayıları ve tarihler kaynakla aynı")
    for name in expired(remote_names() or []):
        _gh("release", "delete-asset", TAG, name, "--yes")
        print(f"[yedek] eski yedek silindi: {name}")
    return 0


def _output(first: dict) -> None:
    """GitHub Actions'a arşivin başını bildirir; `check --before` bununla karşılaştırır."""
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"starts={json.dumps(first)}\n")


def restore(db: Path) -> int:
    """Veritabanı yoksa, boşsa ya da bozuksa en yeni sağlam yedeği yerine koyar; sağlam olana dokunmaz. Yedek hiç yoksa
    (ilk kurulum) veriler baştan çekilir. Yedek listesi okunamazsa ya da yedeklerin hiçbiri açılmazsa hata verir."""
    damaged = False
    if db.exists():
        try:
            first = starts(db)
        except (ValueError, sqlite3.DatabaseError) as exc:
            damaged = True
            print(f"::warning::Önbellekteki depo açılamadı ({exc}); yedeğe dönülüyor")
        else:
            if first.get("prices"):
                print(f"[yedek] {db} zaten var, dokunulmadı · fiyat arşivi {first['prices']} gününden başlıyor")
                _output(first)
                return 0
    with tempfile.TemporaryDirectory() as tmp:
        got = fetch_newest(dated(remote_names() or []), Path(tmp))
        if got:
            info = inspect(got[1])
            db.parent.mkdir(parents=True, exist_ok=True)
            part = db.with_name(db.name + ".yeni")   # yarım kalan kopya depo sanılmasın
            shutil.copyfile(got[1], part)
            for old in (db.with_name(db.name + "-wal"), db.with_name(db.name + "-shm")):
                old.unlink(missing_ok=True)
            os.replace(part, db)
            _output(starts(db))
            print(f"[yedek] {got[0]} yedeği geri yüklendi · fiyat {info['from']} – {info['to']}")
            return 0
    if damaged:
        raise ValueError(f"{db} bozuk ve yerine konacak yedek yok. Baştan kurmak için Actions önbelleğindeki tefas-quant-db-… "
                         "kayıtlarını silin.")
    print("[yedek] hiç yedek yok (ilk kurulum); veriler TEFAS'tan baştan çekilecek")
    return 0


def check(db: Path, before: str = "") -> int:
    """Günlük işten sonra, önbelleğe kaydetmeden önce: dosya sağlam, fiyat tablosu dolu ve arşivin başı yerinde mi?
    before: restore'un yazdığı başlangıçlar (JSON); boşsa (ilk kurulum) yalnızca sağlamlığa bakılır."""
    if not db.exists():
        raise ValueError(f"veritabanı yok: {db}")
    first = starts(db)
    if not first.get("prices"):
        raise ValueError("fiyat tablosu boş")
    lost = shortened(first, json.loads(before or "{}"))
    if lost:
        raise ValueError(f"fiyat arşivinin başı eksilmiş: {', '.join(lost)}")
    print(f"[yedek] depo sağlam · arşiv {first}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=("run", "restore", "check"))
    ap.add_argument("--db", type=Path, default=Path("data/tefas.sqlite"))
    ap.add_argument("--force", action="store_true", help="son yedek yeni olsa da al (kısalmış arşiv yine yedeklenmez)")
    ap.add_argument("--before", default="", help="check: restore'un bildirdiği arşiv başlangıcı (JSON)")
    a = ap.parse_args()
    try:
        return run(a.db, a.force) if a.action == "run" else check(a.db, a.before) if a.action == "check" else restore(a.db)
    except (ValueError, sqlite3.DatabaseError, subprocess.CalledProcessError) as exc:
        print(f"HATA: {getattr(exc, 'stderr', '') or exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

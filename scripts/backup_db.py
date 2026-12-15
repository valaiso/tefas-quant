#!/usr/bin/env python3
"""Veri deposunun (data/tefas.sqlite) haftalık yedeği ve geri yüklenmesi.

Depo yalnızca GitHub Actions önbelleğinde durur; 7 gün kullanılmayan önbellek silinir. Fiyatlar TEFAS'tan yeniden
çekilebilir, ama yayımlanmış notların, ücretlerin ve kategorilerin geçmişi geri gelmez. Yedekler "veri-yedek" adlı
GitHub sürümünün (release) ekleri olarak saklanır.

    python scripts/backup_db.py run --db data/tefas.sqlite       # yedek al, yükle, geri indirip dene, eskileri sil
    python scripts/backup_db.py restore --db data/tefas.sqlite   # en yeni yedeği geri yükle (dosya yoksa)

Depo herkese açık olduğu için yedek de herkese açıktır: yalnızca TABLES listesindeki (herkese açık fon verisi) tablo ve
sütunlar yedeklenir; listede olmayan bir tablo ya da sütun görülürse yedek alınmaz.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import lzma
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


def remote_names() -> list[str]:
    r = _gh("release", "view", TAG, "--json", "assets", check=False)
    return [a["name"] for a in json.loads(r.stdout)["assets"]] if r.returncode == 0 else []


def download(name: str, out_dir: Path) -> Path:
    _gh("release", "download", TAG, "--pattern", name, "--dir", str(out_dir), "--clobber")
    return out_dir / name


def run(db: Path, force: bool) -> int:
    today = dt.datetime.now(dt.timezone.utc).date()
    have = dated(remote_names())
    if have and not force and (today - dt.date.fromisoformat(have[0][0])).days < MIN_AGE_DAYS:
        print(f"[yedek] son yedek {have[0][0]}, yenisine gerek yok")
        return 0
    if not Path(db).exists():
        raise ValueError(f"veritabanı yok: {db} (önbellek geri yüklenememiş)")
    before = inspect(db)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        packed = make(db, tmp, today)
        print(f"[yedek] {packed.name}: {packed.stat().st_size / 1e6:.1f} MB · fiyat {before['from']} – {before['to']} · satır {before['rows']}")
        if _gh("release", "view", TAG, check=False).returncode != 0:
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
    for name in expired(remote_names()):
        _gh("release", "delete-asset", TAG, name, "--yes")
        print(f"[yedek] eski yedek silindi: {name}")
    return 0


def restore(db: Path) -> int:
    """Önbellek yoksa en yeni sağlam yedeği yerine koyar. Veritabanı zaten varsa dokunmaz."""
    if db.exists():
        print(f"[yedek] {db} zaten var, dokunulmadı")
        return 0
    for day, name in dated(remote_names()):
        with tempfile.TemporaryDirectory() as tmp:
            try:
                got = unpack(download(name, Path(tmp)), Path(tmp) / "tefas.sqlite")
                info = inspect(got)
            except (ValueError, OSError, EOFError, lzma.LZMAError, sqlite3.DatabaseError, subprocess.CalledProcessError) as exc:
                print(f"[yedek] {name} kullanılamadı ({exc}); bir öncekine bakılıyor")
                continue
            db.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(got, db)
            print(f"[yedek] {day} yedeği geri yüklendi · fiyat {info['from']} – {info['to']}")
            return 0
    print("[yedek] kullanılabilir yedek yok; veriler TEFAS'tan baştan çekilecek")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=("run", "restore"))
    ap.add_argument("--db", type=Path, default=Path("data/tefas.sqlite"))
    ap.add_argument("--force", action="store_true", help="son yedek yeni olsa da al")
    a = ap.parse_args()
    try:
        return run(a.db, a.force) if a.action == "run" else restore(a.db)
    except (ValueError, sqlite3.DatabaseError, subprocess.CalledProcessError) as exc:
        print(f"HATA: {getattr(exc, 'stderr', '') or exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

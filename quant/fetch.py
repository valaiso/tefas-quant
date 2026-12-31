"""TEFAS ve FVT'den veri çekme, kategori eşleme ve 5 yıllık budama."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import sqlite3
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import config
from .db import meta_get, meta_set
from .tefas import UNAVAILABLE, Tefas

KIND = "YAT"  # TEFAS Quant yatırım fonlarını sıralar
BES_KIND = "EMK"  # bireysel emeklilik fonları (BES sekmesi)
# Fon tipine göre fiyat ve fon tabloları
TABLES = {"YAT": ("prices", "funds"), "EMK": ("bes_prices", "bes_funds")}


CHUNK_DAYS = 28  # TEFAS tek istekte ~1 ay döndürüyor
REFETCH = "yeniden_"  # meta anahtarı (+ fon tipi): --full sürüyor, bu günden öncesi yeniden çekilecek


def fetch_window(conn: sqlite3.Connection, client: Tefas, start: dt.date, end: dt.date, kind: str = KIND) -> int:
    """Tek bir ≤28 günlük pencerenin tüm fon kayıtlarını (YAT ya da EMK) yazar ve hemen kaydeder.

    Her pencereden sonra commit edildiği için iş yarıda kesilse de (zaman aşımı,
    hız sınırı) o ana kadar çekilenler kaybolmaz; cache'e kaydedilip sonraki
    çalışmada kalınan yerden devam edilir.
    """
    price_table, fund_table = TABLES[kind]
    rows, names = [], {}
    for rec in client.prices(kind, start, end):
        rows.append((rec["date"], rec["code"], rec["price"], rec["shares"], rec["investors"], rec["size"]))
        names[rec["code"]] = rec["name"]
    conn.executemany(
        f"INSERT OR REPLACE INTO {price_table} (date, code, price, shares, investors, size)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.executemany(
        f"INSERT INTO {fund_table} (code, name) VALUES (?, ?)"
        " ON CONFLICT(code) DO UPDATE SET name = excluded.name",
        list(names.items()),
    )
    conn.commit()
    return len(rows)


def _windows(start: dt.date, end: dt.date, newest_first: bool):
    spans, cur = [], start
    while cur <= end:
        stop = min(cur + dt.timedelta(days=CHUNK_DAYS - 1), end)
        spans.append((cur, stop))
        cur = stop + dt.timedelta(days=1)
    return reversed(spans) if newest_first else spans


def sync_categories(conn: sqlite3.Connection, client: Tefas, end: dt.date, force: bool = False) -> int:
    """TEFAS'ın resmî şemsiye fon türlerini fonlara eşler (haftada bir)."""
    # Resmî listede olmayan fonların kategorisi ünvandan çıkarılır (categorize),
    # bu yüzden boş kategori tek başına yeniden eşleme sebebi değildir.
    last = meta_get(conn, "category_sync")
    if (not force and last
            and (end - dt.date.fromisoformat(last)).days < config.CATEGORY_REFRESH_DAYS):
        print("[kategori] yakın zamanda eşlendi, atlanıyor", flush=True)
        return 0

    try:
        types = client.fund_types(KIND)
        all_codes = client.codes_for_type(KIND, None, end)
    except Exception as exc:  # TEFAS geçici hatası skorlamayı durdurmasın
        print(f"[kategori] hata: {exc}", flush=True)
        return 0

    matched = {}
    for t in types:
        code, name = t.get("sfonTuru"), (t.get("sfonTurAciklama") or "").strip()
        if not code or not name:
            continue
        try:
            codes = client.codes_for_type(KIND, code, end)
        except Exception:
            continue
        # Filtre çalışmazsa API tüm fonları döndürür; o türü yok say.
        if codes and codes != all_codes:
            label = name.replace(" Şemsiye Fonu", "").strip()
            for c in codes:
                matched[c] = label

    if matched:
        conn.executemany(
            "UPDATE funds SET category = ?, category_src = 'tefas' WHERE code = ?",
            [(label, c) for c, label in matched.items()],
        )
        conn.commit()
        meta_set(conn, "category_sync", end.isoformat())
    print(f"[kategori] {len(matched)} fon eşlendi", flush=True)
    return len(matched)


# ------------------------------------------------------------------- FVT

FVT_URL = "https://fvt.com.tr/api/funds/{code}"
# FVT'nin depoya giren küçük kopyası. GitHub Actions sunucularından FVT'ye
# ulaşılamayabiliyor; o durumda ücret/stopaj/işlem durumu buradan gelir.
FVT_SNAPSHOT = Path(__file__).resolve().parent / "fund_info.json"
FVT_FIELDS = ("fee", "stopaj", "trading_active", "is_serbest", "fvt_updated")


def save_fvt_snapshot(conn: sqlite3.Connection) -> int:
    rows = conn.execute(
        f"SELECT code, {', '.join(FVT_FIELDS)} FROM funds WHERE fvt_updated IS NOT NULL ORDER BY code"
    ).fetchall()
    data = {r[0]: dict(zip(FVT_FIELDS, r[1:])) for r in rows}
    FVT_SNAPSHOT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return len(data)


def load_fvt_snapshot(conn: sqlite3.Connection) -> int:
    """Depodaki kopyayı, FVT bilgisi olmayan fonlara uygular."""
    if not FVT_SNAPSHOT.exists():
        return 0
    data = json.loads(FVT_SNAPSHOT.read_text(encoding="utf-8"))
    cur = conn.executemany(
        f"UPDATE funds SET {', '.join(f'{k} = ?' for k in FVT_FIELDS)} WHERE code = ? AND fvt_updated IS NULL",
        [tuple(v.get(k) for k in FVT_FIELDS) + (code,) for code, v in data.items()],
    )
    conn.commit()
    return cur.rowcount


def _fvt_fund(code: str) -> dict | None:
    req = urllib.request.Request(
        FVT_URL.format(code=code),
        headers={"Accept": "application/json", "User-Agent": "tefas-quant/1.0"},
    )
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return (data.get("data") or {}).get("fund") or None
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            pass
        time.sleep(1.0 + attempt)
    return None


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def sync_fvt(conn: sqlite3.Connection, end: dt.date, force: bool = False,
             workers: int = 6, budget_s: float = 180) -> int:
    """Yönetim ücreti, stopaj, TEFAS işlem durumu ve serbest fon bayrağı (haftada bir).

    Fiyat, yatırımcı ve büyüklük TEFAS'tan geldiği için FVT yalnızca bu
    seyrek değişen alanlar için kullanılır. Hata olursa eski değerler kalır.
    Süre bütçesi ve devre kesici var: FVT yavaşsa ya da yanıt vermiyorsa
    derlemeyi bekletmeden bırakılır, kalanlar sonraki çalışmada denenir.
    """
    last = meta_get(conn, "fvt_sync")
    if not force and last and (end - dt.date.fromisoformat(last)).days < config.FVT_REFRESH_DAYS:
        print("[fvt] yakın zamanda güncellendi, atlanıyor", flush=True)
        return 0

    # Son 60 günde fiyatı olan fonlar (yeni askıya alınanlar da dahil);
    # en uzun süredir güncellenmeyenler önce.
    since = (end - dt.timedelta(days=60)).isoformat()
    codes = [r[0] for r in conn.execute(
        "SELECT p.code FROM (SELECT DISTINCT code FROM prices WHERE date >= ?) p"
        " LEFT JOIN funds f ON f.code = p.code ORDER BY f.fvt_updated IS NOT NULL, f.fvt_updated",
        (since,),
    )]
    updated = failed = 0
    deadline = time.monotonic() + budget_s
    now = dt.datetime.now().isoformat(timespec="seconds")
    pool = ThreadPoolExecutor(max_workers=workers)
    futures = {pool.submit(_fvt_fund, c): c for c in codes}
    try:
        for fut in as_completed(futures):
            fund = fut.result()
            if not fund:
                failed += 1
                # Devre kesici: ilk 40 denemenin hepsi başarısızsa FVT erişilemez say
                if updated == 0 and failed >= 40:
                    print("[fvt] erişilemiyor, bu çalışmada atlanıyor", flush=True)
                    break
                continue
            if time.monotonic() > deadline:
                print("[fvt] süre bütçesi doldu, kalanlar sonraki çalışmada", flush=True)
                break
            conn.execute(
                "UPDATE funds SET fee = ?, stopaj = ?, trading_active = ?, is_serbest = ?,"
                " fvt_updated = ? WHERE code = ?",
                (
                    _num(fund.get("yonetimUcret")),
                    _num(fund.get("stopaj")),
                    int(fund["islem"]) if fund.get("islem") is not None else None,
                    int(fund["serbest"]) if fund.get("serbest") is not None else None,
                    now,
                    futures[fut],
                ),
            )
            fee_, st_ = _num(fund.get("yonetimUcret")), _num(fund.get("stopaj"))
            last = conn.execute("SELECT fee, stopaj FROM fee_history WHERE code = ? ORDER BY date DESC LIMIT 1",
                                (futures[fut],)).fetchone()
            if last is None or last[0] != fee_ or last[1] != st_:
                conn.execute("INSERT OR REPLACE INTO fee_history (code, date, fee, stopaj) VALUES (?, ?, ?, ?)",
                             (futures[fut], now[:10], fee_, st_))
            updated += 1
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    conn.commit()
    # Fonların çoğu güncellendiyse haftalık tur tamam sayılır ve kopya yenilenir
    if codes and updated >= len(codes) * 0.8:
        meta_set(conn, "fvt_sync", end.isoformat())
        print(f"[fvt] depo kopyası yenilendi: {save_fvt_snapshot(conn)} fon", flush=True)
    print(f"[fvt] {updated}/{len(codes)} fon güncellendi", flush=True)
    filled = load_fvt_snapshot(conn)
    if filled:
        print(f"[fvt] {filled} fon için bilgi depo kopyasından alındı", flush=True)
    return updated


def prune(conn: sqlite3.Connection, today: dt.date) -> int:
    """Eskiden HISTORY_YEARS yıldan eski fiyatları siliyordu. Artık ham fiyatlar, BES fiyatları ve skor fotoğrafları
    arşiv olarak saklanır (ileride daha uzun geçmiş testi için); skorlama yalnızca son HISTORY_YEARS yılı okur
    (scoring.load_panel). Yalnızca arşivin boyutunu yazar."""
    cutoff = today - dt.timedelta(days=config.HISTORY_YEARS * 365 + config.RETENTION_BUFFER_DAYS)
    old = conn.execute("SELECT COUNT(*) FROM prices WHERE date < ?", (cutoff.isoformat(),)).fetchone()[0]
    print(f"[arşiv] {cutoff} öncesi {old} fiyat satırı saklanıyor (skorlamaya girmez)", flush=True)
    return 0


def archive_categories(conn: sqlite3.Connection, today: dt.date) -> int:
    """Kategorisi değişen (ya da ilk kez görülen) fonları category_history'ye bugünün tarihiyle yazar."""
    last = dict(conn.execute(
        "SELECT h.code, h.category FROM category_history h JOIN (SELECT code, MAX(date) d FROM category_history GROUP BY code) m"
        " ON m.code = h.code AND m.d = h.date").fetchall())
    rows = [(c, today.isoformat(), cat, src) for c, cat, src in conn.execute("SELECT code, category, category_src FROM funds")
            if c not in last or last[c] != cat]
    conn.executemany("INSERT OR REPLACE INTO category_history (code, date, category, src) VALUES (?, ?, ?, ?)", rows)
    conn.commit()
    if rows:
        print(f"[arşiv] {len(rows)} fonun kategorisi kaydedildi", flush=True)
    return len(rows)


def _recent(conn: sqlite3.Connection, client: Tefas, kind: str, today: dt.date, cutoff: dt.date) -> dt.date:
    """Son kayıttan (ya da boşsa son 4 haftadan) bugüne çeker; başlangıç gününü döndürür."""
    table = TABLES[kind][0]
    hi = conn.execute(f"SELECT MAX(date) FROM {table}").fetchone()[0]
    start = (max(dt.date.fromisoformat(hi) - dt.timedelta(days=config.OVERLAP_DAYS), cutoff)
             if hi else today - dt.timedelta(days=CHUNK_DAYS * 4))  # skor için ≥60 işlem günü
    for s, e in _windows(start, today, newest_first=False):
        n = fetch_window(conn, client, s, e, kind)
        print(f"[fiyat {kind}] {s} -> {e}: {n} kayıt", flush=True)
    return start


def _backfill(conn: sqlite3.Connection, client: Tefas, kind: str, cutoff: dt.date, fallback: dt.date,
              out_of_time) -> bool:
    """En eski kayıttan geriye, saklama penceresinin başına kadar. Süre biterse False.

    --full başlatılmışsa (REFETCH işareti) bugünden geriye bütün pencere yeniden çekilir; her parçada işaret geriye alınır,
    süre yetmezse sonraki çalışma kaldığı yerden sürer. Daha eski arşiv günlerine dokunulmaz."""
    table = TABLES[kind][0]
    # TEFAS 5 yıldan eski başlangıç tarihini reddediyor; daha gerisi istenmez
    today = dt.date.today()
    try:
        tefas_floor = today.replace(year=today.year - 5) + dt.timedelta(days=2)
    except ValueError:  # 29 Şubat
        tefas_floor = today.replace(year=today.year - 5, day=28) + dt.timedelta(days=2)
    cutoff = max(cutoff, tefas_floor)
    lo = conn.execute(f"SELECT MIN(date) FROM {table}").fetchone()[0]
    oldest = dt.date.fromisoformat(lo) if lo else fallback
    refetch = meta_get(conn, REFETCH + kind)
    upto = dt.date.fromisoformat(refetch) if refetch else oldest
    if upto <= cutoff + dt.timedelta(days=7):
        print(f"[geçmiş {kind}] saklama penceresi tamam", flush=True)
        if refetch:
            meta_set(conn, REFETCH + kind, "")
        return True
    for s, e in _windows(cutoff, upto - dt.timedelta(days=1), newest_first=True):
        if out_of_time():
            print(f"[geçmiş {kind}] süre bütçesi doldu; {e} öncesi sonraki çalışmada", flush=True)
            return False
        try:
            n = fetch_window(conn, client, s, e, kind)
        except Exception as exc:  # noqa: BLE001
            # Geçmiş eksikliği siteyi durdurmasın: güncel veriyle yayınla, sonra devam et.
            print(f"[geçmiş {kind}] {s} -> {e} alınamadı ({exc}); sonraki çalışmada devam", flush=True)
            return False
        if refetch:
            meta_set(conn, REFETCH + kind, s.isoformat())
        print(f"[geçmiş {kind}] {s} -> {e}: {n} kayıt", flush=True)
    if refetch:
        meta_set(conn, REFETCH + kind, "")
    return True


def update(conn: sqlite3.Connection, delay: float = 3.0, full: bool = False,
           budget_min: float | None = None, stored_ok: bool = False) -> bool:
    """Önce güncel günleri, sonra eksik geçmişi (yeniden eskiye) çeker.

    Yatırım fonları (YAT) önce gelir; BES (EMK) fonları onun ardından ve
    hatası siteyi durdurmadan çekilir. budget_min verilirse geçmiş doldurma bu
    süre dolunca durur; site yine de güncel fiyatla yayınlanır, kalan geçmiş
    sonraki çalışmalarda tamamlanır.

    full: TEFAS'ın verdiği son 5 yıl yeniden çekilip var olan kayıtların üstüne yazılır. Önce silinmez: TEFAS 5 yıldan eski
    günleri vermediği için silinen arşiv (geçmiş testlerin başı) bir daha bulunamaz, yarım kalan çekimde de delik oluşurdu.

    stored_ok: TEFAS'a ulaşılamazsa (bakım, kesinti) hata yerine False döner ve site
    kayıtlı son fiyatlarla üretilir. Yalnızca kod değişikliği yayınlanırken kullanılır;
    fiyat turlarında verilmez, yoksa eski fiyat yeni gibi yayınlanır. Depo boşsa hata yükselir.
    """
    started = time.monotonic()
    out_of_time = lambda: budget_min is not None and time.monotonic() - started > budget_min * 60  # noqa: E731

    today = dt.date.today()
    cutoff = today - dt.timedelta(days=config.HISTORY_YEARS * 365 + config.RETENTION_BUFFER_DAYS)
    if full:
        for kind, (table, _) in TABLES.items():
            if conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():   # boş depoda olağan geçmiş doldurma yeter
                meta_set(conn, REFETCH + kind, today.isoformat())
    client = Tefas(delay=delay)

    # 1) Güncel günler. Her pencere tek seferde yazıldığı için kesintide yarım gün kalmaz.
    last = conn.execute(f"SELECT MAX(date) FROM {TABLES[KIND][0]}").fetchone()[0]
    try:
        recent = _recent(conn, client, KIND, today, cutoff)
    except UNAVAILABLE as exc:
        if full or not (stored_ok and last):
            raise
        last = conn.execute(f"SELECT MAX(date) FROM {TABLES[KIND][0]}").fetchone()[0]
        print(f"::warning::TEFAS'a ulaşılamadı ({exc}); site kayıtlı son fiyatlarla ({last}) üretiliyor.", flush=True)
        return False
    try:
        bes_recent = _recent(conn, client, BES_KIND, today, cutoff)
    except Exception as exc:  # noqa: BLE001
        print(f"[fiyat {BES_KIND}] alınamadı ({exc}); BES sekmesi önceki veriyle kalır", flush=True)
        bes_recent = None

    # 2) Geçmiş doldurma: önce yatırım fonları, süre kalırsa BES
    if _backfill(conn, client, KIND, cutoff, recent, out_of_time) and bes_recent is not None:
        _backfill(conn, client, BES_KIND, cutoff, bes_recent, out_of_time)

    sync_categories(conn, client, today, force=full)
    archive_categories(conn, today)
    sync_fvt(conn, today, force=full)
    prune(conn, today)
    return True

"""TEFAS Quant puanlama ve cezalandırma motoru.

Adımlar
-------
1. Son HISTORY_YEARS yılın fiyat / pay / yatırımcı / büyüklük panelini yükle.
2. Fiyatı bayatlamış (askıdaki, tasfiyedeki) fonları dışla.
3. Her fon için getiri, risk ve akış metriklerini hesapla.
4. Kategori içinde 5 bileşen skoru üret: performans, risk, yatırımcı/akış,
   maliyet, portföy kalitesi -> ağırlıklı mutlak skor.
5. Cezalar ve ayarlar: az yatırımcı, net nakit çıkışı, getiri anomalisi,
   veri güveni, yatırımcı istikrarı.
6. Kategori içi sıra ve göreli not (A+ ... D).
"""
from __future__ import annotations

import datetime as dt
import re
import sqlite3

import numpy as np
import pandas as pd

from . import config
from . import kap
from .categorize import categorize

TRADING_DAYS = 252
MIN_HISTORY_FOR_GRADES = 63  # not üretmek için evrende gereken işlem günü
QUALIFIED_RE = re.compile(r"SERBEST|N[İI]TEL[İI]KL[İI]|G[İI]R[İI][ŞS][İI]M SERMAYES[İI]|GAYR[İI]MENKUL")


# =================================================================== veri

def load_panel(conn: sqlite3.Connection, table: str = "prices", start: str | None = None) -> dict[str, pd.DataFrame]:
    """Son HISTORY_YEARS yıl (+ tampon). Daha eski fiyatlar veritabanında arşiv olarak durur, skora girmez.
    start verilirse pencere o günden başlar (sabit başlangıçlı geçmiş testleri arşivi de okur)."""
    hi = conn.execute(f"SELECT MAX(date) FROM {table}").fetchone()[0]
    if start is not None:
        lo = start
    else:
        lo = ((pd.Timestamp(hi) - pd.Timedelta(days=config.HISTORY_YEARS * 365 + config.RETENTION_BUFFER_DAYS)).strftime("%Y-%m-%d")
              if hi else "0000-00-00")
    df = pd.read_sql(f"SELECT date, code, price, shares, investors, size FROM {table} WHERE date >= ?", conn, params=(lo,))
    df = drop_empty_days(df)
    df["date"] = pd.to_datetime(df["date"])
    panel = {
        col: df.pivot(index="date", columns="code", values=col).sort_index()
        for col in ("price", "shares", "investors", "size")
    }
    # Para akışının fiyatı (compute_metrics): payların o gün gerçekten alınıp satıldığı fiyat. Pay bölünmesi düzeltilir (pay adedi
    # de çevrildiği için), kâr payı ve yapısal kırılma düzeltilmez: onlar yalnızca getiri içindir. Akış düzeltilmiş fiyatla
    # hesaplanınca sonradan olan bir dağıtım ya da kırılma geçmiş ayların akış oranını değiştiriyordu (ör. OSF: %11 yerine %100).
    panel["flow_price"] = panel["price"].copy()
    panel["splits"] = adjust_splits(panel)
    panel["suspects"] = hold_suspect_prices(panel)
    panel["distributions"] = adjust_distributions(panel, conn) if table == "prices" else []
    panel["flow_price"] = panel["flow_price"].where(panel["price"].notna())  # beklemeye alınan fiyat akışta da kullanılmaz
    return panel


def drop_empty_days(df: pd.DataFrame) -> pd.DataFrame:
    """Boş fonun günlerini çıkarır: o gün fiyat yayımlanmamış sayılır.

    Bütün payları satılan (ya da henüz satışa çıkmamış) fonda TEFAS 0,01 - 1 pay ve 1, 0,01, 10 gibi yer tutucu bir fiyat yazar; fon
    yeniden satılınca fiyat eski düzeyinden sürer. Örnek: KPS, Ocak 2026: 43,13 -> 1 (0,01 pay), Ağustos'ta 47,73; azami düşüş %97,7
    görünüyordu. Her satıra yalnızca kendi pay adediyle bakılır, sonraki günler kullanılmaz. Pay adedi tam 0 ya da boşsa satır kalır:
    o günlerde fiyat doğru, pay adedi eksiktir (ör. NBH, 05.03.2026)."""
    return df[~((df["shares"] > 0) & (df["shares"] <= config.EMPTY_FUND_SHARES))]


# Kâr payı dağıtımı: TEFAS fiyatı dağıtım günü kâr payı kadar düşer, pay adedi değişmez. Düzeltilmezse dağıtım kayıp
# sayılır (ör. her Temmuz %3-9 düşen kâr payı ödeyen hisse fonları; One Portföy FBC sık dağıtımda yılda -%20 görünüyordu).
# TEFAS'ta dağıtım verisi olmadığı için olay fiyattan tahmin edilir: adında dağıtım ifadesi geçen fonda, pay adedi
# değişmeden fiyat kategorisinden belirgin daha fazla düşmüşse fark kâr payı sayılır ve önceki fiyatlar ölçeklenir
# (kâr payı fona yeniden yatırılmış gibi; toplam getiri). Büyük düşüşler (çöküş olabilir) düzeltilmez.
DISTRIBUTION_WORDS = ("KAR PAYI", "KÂR PAYI", "TEMETTÜ ÖDEYEN", "DAĞITAN")
DIST_MIN_DROP, DIST_MIN_EXCESS, DIST_MAX_DROP, DIST_SHARE_TOL = -0.015, -0.02, -0.20, 0.01
DIST_MAX_PER_YEAR = 4   # yılda bundan sık görünen düşüşler kâr payı sayılmaz (gerçek kayıp olabilir)


def adjust_distributions(panel: dict[str, pd.DataFrame], conn: sqlite3.Connection) -> list[dict]:
    price, shares = panel["price"], panel["shares"]
    funds = load_funds(conn)
    names = funds["name"].fillna("").str.upper()
    codes = [c for c in price.columns if any(w in names.get(c, "") for w in DISTRIBUTION_WORDS)]
    if not codes:
        return []
    ret = price.pct_change(fill_method=None)
    cat = funds["category"].reindex(price.columns)
    med = ret.T.groupby(cat).median().T  # kategorinin günlük ortanca getirisi
    events = []
    for c in codes:
        r = ret[c]
        m = med[cat[c]].reindex(r.index).fillna(0.0) if cat.get(c) in med else pd.Series(0.0, index=r.index)
        shr = shares[c] / shares[c].shift(1)
        hit = (r <= DIST_MIN_DROP) & (r > DIST_MAX_DROP) & (r - m <= DIST_MIN_EXCESS) & ((shr - 1).abs() < DIST_SHARE_TOL)
        days = list(r.index[hit.fillna(False)])
        # Kâr payı yılda en fazla birkaç kez dağıtılır. Bir yıl içinde daha sık "dağıtım" görünüyorsa düşüşler büyük olasılıkla
        # gerçek değer kaybıdır (ör. FBC Eylül-Ekim 2026'da birkaç günde bir -%2-3): bu fon hiç düzeltilmez.
        if any(sum(1 for d2 in days if d <= d2 < d + pd.Timedelta(days=365)) > DIST_MAX_PER_YEAR for d in days):
            continue
        for day in days:
            i = price.index.get_loc(day)
            factor = float((1 + r[day]) / (1 + m[day]))  # dağıtım payı: fonun kategoriye göre fazladan düşüşü
            before = price.index[:i]
            price.loc[before, c] = price.loc[before, c] * factor
            events.append({"code": c, "date": day.strftime("%Y-%m-%d"), "pct": round((1 - factor) * 100, 2)})
    return events


def adjust_splits(panel: dict[str, pd.DataFrame]) -> list[dict]:
    """Pay bölünmesi / birleşmesini geriye dönük düzeltir (yerinde).

    Bölünmede fon büyüklüğü değişmez; fiyat 10'un bir kuvvetine bölünür, pay
    adedi aynı oranda artar (ör. İş Portföy TI2: 1003,6 -> 0,102, pay ×10.000).
    Düzeltilmezse -%99,99 sahte getiri oluşur. Pay birleşmesi (ters bölünme, ör. PTE Mayıs 2025: fiyat ×100, pay ÷100)
    aynı düzeltmenin tersidir. Gerçek çöküşte (ör. Pardus, Ekim 2026) pay adedi değişmez, büyüklük de çöker: o durum
    düzeltilmez. Pay adedi ve büyüklük çökerken fiyatın 5 katından fazla sıçradığı yapısal kırılmalar da geriye doğru
    ölçeklenir. Kıyas, fonun fiyatı olan son güne göredir: arada fiyatsız gün olsa da bölünme kaçmaz.
    """
    price, shares, size = panel["price"], panel["shares"], panel["size"]
    ratio = price / price.ffill().shift(1)
    candidates = ratio.stack()
    candidates = candidates[(candidates < 0.2) | (candidates > 5)]
    splits = []
    for (day, code), r in candidates.items():
        i = price.index.get_loc(day)
        j = price.index.get_loc(price[code].iloc[:i].last_valid_index())   # fiyatı olan son gün
        k = 10 ** round(np.log10(1 / r))           # bölünme oranı: 10, 100, 1000, ... (birleşmede 0,1, 0,01, ...)
        sh_ratio = shares[code].iloc[i] / shares[code].iloc[j]
        size_ratio = size[code].iloc[i] / size[code].iloc[j]
        same_size = 0.8 < size_ratio < 1.25
        before = price.index[:i]
        if same_size and abs(np.log10(1 / r) - np.log10(k)) <= 0.05 and 0.7 < sh_ratio / k < 1.3:
            price.loc[before, code] = price.loc[before, code] / k
            splits.append({"code": code, "date": day.strftime("%Y-%m-%d"), "factor": k})
        elif r > 5 and sh_ratio < 0.2:
            # Yapısal kırılma (ör. OSF Eylül 2025): pay adedi ve büyüklük çökerken fiyat sıçrar; bu bir piyasa
            # getirisi değildir (fon yeniden yapılandırılmış / boşalmıştır). Önceki fiyatlar sıçrama oranıyla
            # ölçeklenir, böylece kırılmayı kapsayan dönem getirileri sahte yükselişi içermez.
            price.loc[before, code] = price.loc[before, code] * r
            if not same_size:
                splits.append({"code": code, "date": day.strftime("%Y-%m-%d"), "factor": round(float(1 / r), 6), "kind": "kırılma"})
                continue
            # Büyüklük aynıysa kırılma değil, oranı 10'un kuvveti olmayan (ör. 25'e 1) ya da çok küçük fiyatın yuvarlanması
            # yüzünden fiyattan okunamayan (MT8, Aralık 2026) birleşmedir: para çıkmamıştır, oran pay adedinden bulunur.
            k = float(sh_ratio / size_ratio)
            splits.append({"code": code, "date": day.strftime("%Y-%m-%d"), "factor": round(k, 6)})
        else:
            continue
        shares.loc[before, code] = shares.loc[before, code] * k
        if "flow_price" in panel:
            panel["flow_price"].loc[before, code] /= k
    return splits


def hold_suspect_prices(panel: dict[str, pd.DataFrame]) -> list[dict]:
    """Hatalı görünen fiyatı hesaptan çıkarır (yerinde): o günlerin fiyatı ve büyüklüğü "yayımlanmamış" sayılır.

    Örnek: SGK, 22.12.2026. Fiyat bir günde 1,01'den 6,74'e çıktı; pay adedi aynıydı, artışın tamamı yabancı hisse satırındaydı
    (Londra'da peniyle yazılan iki hissenin sterlin sayılmasıyla uyumlu). Fon bir günde performans puanında 100'e çıkmıştı.

    Kural: pay adedi değişmeden fiyat bir günde JUMP_RATIO katını aşar ve son JUMP_PEAK_DAYS günün en yükseğini de belirgin
    geçerse (çökmüş fonun toparlanması değilse) beklemeye alınır. Fiyat JUMP_CONFIRM_DAYS işlem gününden önce eski düzeyine
    dönerse o günler hata sayılıp atlanır ("geçici"); dönmezse fiyat gerçek kabul edilir ve veriye dokunulmaz. Süre dolmadan
    veri biterse fiyat beklemede kalır ("bekliyor"). TEFAS kaydı düzeltirse son günler yeniden çekildiği için kural kendiliğinden kalkar."""
    price, shares, size = panel["price"], panel["shares"], panel["size"]
    jump = (price / price.ffill().shift(1)) > config.JUMP_RATIO
    lo, hi = config.JUMP_SHARE_RANGE
    events = []
    for code in price.columns[jump.any()]:
        s, sh = price[code].dropna(), shares[code].ffill()
        v, days, k = s.to_numpy(copy=True), s.index, 1
        base = v[0]  # beklemeye alınan günler atlanınca kalan son geçerli fiyat
        while k < len(v):
            sh_ratio = sh[days[k]] / sh[days[k - 1]] if sh[days[k - 1]] else np.inf
            if not (v[k] > config.JUMP_RATIO * base and lo < sh_ratio < hi
                    and v[k] > config.JUMP_BACK * np.nanmax(v[max(0, k - config.JUMP_PEAK_DAYS):k])):
                base, k = v[k], k + 1
                continue
            end = k
            while end < len(v) and v[end] > config.JUMP_BACK * base:
                end += 1
            if end - k >= config.JUMP_CONFIRM_DAYS:  # yeni düzeyde kaldı: gerçek
                base, k = v[k], k + 1
                continue
            held = days[k:end]
            price.loc[held, code] = np.nan
            size.loc[held, code] = np.nan
            events.append({"code": code, "date": held[0].strftime("%Y-%m-%d"), "price": round(float(v[end - 1]), 6), "last": round(float(base), 6),
                           "ratio": round(float(v[k] / base), 2), "days": len(held), "state": "bekliyor" if end == len(v) else "geçici"})
            v[k:end], k = np.nan, end
    return events


# TEFAS'ın "Serbest" şemsiyesi para piyasasından hisseye her stratejiyi tek
# kovada topluyor (~1.200 fon). Adil kıyas için ünvandan alt sınıf çıkarılır.
SERBEST_SUBTYPES = [
    ("Para Piyasası", re.compile(r"PARA P[İI]YASASI|KISA VADEL[İI]|L[İI]K[İI]T")),
    ("Döviz", re.compile(r"D[ÖO]V[İI]Z|EUROBOND|DOLAR|USD|EURO|YABANCI PARA")),
    ("Kıymetli Madenler", re.compile(r"ALTIN|G[ÜU]M[ÜU][ŞS]|KIYMETL[İI]")),
    ("Hisse Senedi", re.compile(r"H[İI]SSE")),
    ("Katılım", re.compile(r"KATILIM|K[İI]RA SERT")),
    ("Fon Sepeti", re.compile(r"FON SEPET[İI]")),
]


def refine_category(category: str, name: str) -> str:
    if category != "Serbest":
        return category
    text = (name or "").upper()
    for label, pattern in SERBEST_SUBTYPES:
        if pattern.search(text):
            return f"Serbest · {label}"
    return "Serbest · Çoklu Varlık"


FOUNDER_RE = re.compile(r"^(.*?\b(?:PORTFÖY|PORTFOY|PYŞ|PYS)\b)", re.IGNORECASE)


def founder_of(name) -> str:
    """Ünvandan portföy şirketi: "PARDUS PORTFÖY İKİNCİ ..." -> "PARDUS PORTFÖY"."""
    text = str(name or "").upper().strip()
    m = FOUNDER_RE.match(text)
    if not m:
        return " ".join(text.split()[:2])
    return m.group(1).replace("PYŞ", "PORTFÖY").replace("PYS", "PORTFÖY").replace("PORTFOY", "PORTFÖY").strip()


def load_funds(conn: sqlite3.Connection) -> pd.DataFrame:
    funds = pd.read_sql(
        "SELECT code, name, category, category_src, fee, stopaj, trading_active, is_serbest FROM funds",
        conn,
    ).set_index("code")
    # FVT'de 0 görünen ücret çoğunlukla eksik veri; "en ucuz" sayılmasın
    funds.loc[funds["fee"] <= 0, "fee"] = np.nan
    funds["category"] = funds["category"].fillna(funds["name"].map(categorize))
    # Özel fon: tek / birkaç yatırımcıya kurulmuş, halka açık değil
    funds["private"] = funds["name"].fillna("").str.upper().str.contains("ÖZEL FON", regex=False)
    funds["founder"] = funds["name"].map(founder_of)
    is_serbest_cat = funds["category"] == "Serbest"
    funds["category"] = [refine_category(c, n) for c, n in zip(funds["category"], funds["name"])]
    name_upper = funds["name"].fillna("").str.upper().str.replace("ÖZEL SEKTÖR", "", regex=False)
    funds["qualified"] = (
        (funds["is_serbest"] == 1)
        | is_serbest_cat
        | name_upper.str.contains(QUALIFIED_RE)
    ).astype(int)
    return funds


# ================================================================ metrikler

def _trailing_return(prices: pd.DataFrame, n: int) -> pd.Series:
    """Son fiyatın n işlem günü önceki fiyata göre getirisi (%)."""
    if len(prices) <= n:
        return pd.Series(np.nan, index=prices.columns)
    return (prices.iloc[-1] / prices.iloc[-1 - n] - 1) * 100


def annual_risk_free(rf_daily: pd.Series, const: float | None = None) -> float:
    """Sitede gösterilen yıllık risksiz faiz: son 1 yılın günlük getirilerinin bileşiği. Fonların 1 yıllık getirisi de 252 günlük
    getirinin bileşiğidir (_trailing_return); basit toplam yüksek faizde belirgin düşük kalır (Aralık 2026: %37 yerine %45).
    1 yıldan kısa veride aynı hızla yıla tamamlanır; sabit faiz verildiyse (const) o sayı olduğu gibi yazılır.
    Sharpe ve Sortino bu sayıyı değil, rf_daily'yi kullanır."""
    r = rf_daily.iloc[1:].iloc[-TRADING_DAYS:]   # ilk günün getirisi yoktur (önceki fiyat bilinmiyor)
    if const is not None or r.empty:
        return float(const if const is not None else config.RISK_FREE_FALLBACK)
    return float((1 + r).prod() ** (TRADING_DAYS / len(r)) - 1)


def compute_metrics(panel: dict[str, pd.DataFrame], funds: pd.DataFrame,
                    light: bool = False) -> tuple[pd.DataFrame, list, float]:
    """light=True: skorda kullanılmayan beta/alfa/bilgi oranı atlanır (backtest hızı). Son değer: yıllık risksiz faiz (gösterim)."""
    price = panel["price"]
    universe_last = price.index[-1]
    last_seen = price.apply(pd.Series.last_valid_index)
    first_seen = price.apply(pd.Series.first_valid_index)
    n_obs = price.notna().sum()

    # ---- dışlananlar
    stale_cutoff = universe_last - pd.Timedelta(days=config.STALE_PRICE_DAYS)
    # Son 3 ayda tepeden bugüne kayıp (bölünmeler düzeltildikten sonra)
    recent = price.iloc[-63:].ffill()
    recent_loss = 1 - recent.iloc[-1] / recent.max()
    size_recent = panel["size"].iloc[-63:].ffill()
    size_loss = 1 - size_recent.iloc[-1] / size_recent.max()
    # Pay adedi ve yatırımcı sayısı son 10 işlem gününde hiç değişmemiş ama önceki
    # 50 günde hareketliyse alım-satım fiilen durmuştur. FVT'nin işlem bayrağı
    # gecikebildiği için (Ekim 2026'da Pardus/Hedef/Atlas/Bulls fonları "işlemde"
    # görünüyordu) bu kural bayraktan bağımsız uygulanır.
    sh = panel["shares"].ffill()
    inv_all = panel["investors"].ffill()
    frozen = ((sh.iloc[-10:].nunique() <= 1) & (sh.iloc[-60:-10].nunique() > 1)
              & (inv_all.iloc[-10:].nunique() <= 1))
    held = {e["code"]: e for e in panel.get("suspects", []) if e["state"] == "bekliyor"}
    excluded = []
    keep = []
    private_skipped = 0
    for code in price.columns:
        known = code in funds.index
        name = funds.at[code, "name"] if known else code
        halted = known and funds.at[code, "trading_active"] == 0
        if known and funds.at[code, "private"]:
            private_skipped += 1
            continue
        if last_seen[code] < stale_cutoff:
            excluded.append({
                "code": code, "name": name, "lastDate": last_seen[code].strftime("%Y-%m-%d"),
                "reason": ("TEFAS işlemi durdurulmuş" if halted else
                           "Yayımlanan fiyat hatalı görünüyor (bir günde iki katını aştı), doğrulanması bekleniyor" if code in held else
                           "Fiyat yayımlanmıyor"),
            })
        elif (halted and (recent_loss.get(code, 0) > 0.5 or size_loss.get(code, 0) > 0.9)) or frozen.get(code, False):
            # İşleme kapalı fonlar (ör. SPK kararıyla durdurulan Pardus/A1 Capital, Ekim 2026):
            # alınıp satılamadığı için sıralamaya alınmaz ama nedeniyle listede görünür.
            if halted and recent_loss.get(code, 0) > 0.5:
                reason = f"İşlemleri durdurulmuş, son 3 ayda %{recent_loss[code] * 100:.0f} değer kaybı"
            elif halted and size_loss.get(code, 0) > 0.9:
                reason = f"İşlemleri durdurulmuş, büyüklük son 3 ayda %{size_loss[code] * 100:.0f} eridi"
            else:
                reason = "Pay adedi ve yatırımcı sayısı 10 gündür değişmiyor (alım-satım durmuş olabilir)"
            excluded.append({
                "code": code, "name": name, "lastDate": last_seen[code].strftime("%Y-%m-%d"),
                "reason": reason,
            })
        elif n_obs[code] >= config.MIN_HISTORY_DAYS:
            keep.append(code)

    # Kısa tatilleri doldur (fon bazlı tatil / geç yayın), uzun boşlukları değil
    px = price[keep].ffill(limit=5)
    rets = price[keep].pct_change(fill_method=None).clip(-0.5, 1.0)
    category = funds["category"].reindex(keep).fillna("Diğer")

    m = pd.DataFrame(index=keep)
    m["category"] = category
    m.attrs["private_skipped"] = private_skipped

    # ---- getiriler
    # Ekranda gösterilen: yeterli geçmiş yoksa boş
    for label, n in config.DISPLAY_WINDOWS.items():
        m[f"raw_r_{label}"] = _trailing_return(px, n)
    # Skorda kullanılan: eksik uzun dönem bir kısa dönemle doldurulur
    prev = None
    for label, (n, _w) in config.PERFORMANCE_WINDOWS.items():
        r = _trailing_return(px, n)
        if prev is not None:
            r = r.fillna(m[prev])
        m[f"r_{label}"] = r
        prev = f"r_{label}"
    m["r_1g"] = (px.iloc[-1] / px.iloc[-2] - 1) * 100

    # ---- risksiz faiz: para piyasası fonlarının günlük medyan getirisi
    mm_cols = category[category == "Para Piyasası"].index
    mm = rets[mm_cols]
    rf_daily = mm.median(axis=1)[mm.notna().sum(axis=1) >= 5].clip(-0.01, 0.01)
    const = config.RISK_FREE_RATE if config.RISK_FREE_RATE is not None else (config.RISK_FREE_FALLBACK if rf_daily.empty else None)
    if const is not None:
        rf_daily = pd.Series(const / TRADING_DAYS, index=rets.index)
    rf_daily = rf_daily.reindex(rets.index).ffill().bfill()
    rf_annual = annual_risk_free(rf_daily, const)

    # ---- risk: son RISK_WINDOW_DAYS işlem günü (v2 testindeki pencere)
    w = config.RISK_WINDOW_DAYS
    r_win = rets.iloc[-w:]
    excess = r_win.sub(rf_daily.iloc[-w:], axis=0)
    vol = r_win.std() * np.sqrt(TRADING_DAYS)
    m["volatility"] = vol
    m["sharpe"] = (excess.mean() * TRADING_DAYS) / vol.replace(0, np.nan)
    downside = excess.where(excess < 0).std() * np.sqrt(TRADING_DAYS)
    m["sortino"] = (excess.mean() * TRADING_DAYS) / downside.replace(0, np.nan)
    px_win = px.iloc[-(w + 1):]
    m["mdd"] = 1 - (px_win / px_win.cummax()).min()
    # Pürüzsüzlük: günlük getirilerin 1. derece otokorelasyonu (Getmansky-Lo-Makarov).
    # Değerlemesi zor / likit olmayan varlık taşıyan fonlarda yüksek çıkar.
    m["smoothness"] = r_win.apply(lambda s: s.autocorr(1) if s.notna().sum() > 30 else np.nan)
    # Kuyruk riski: son 1 yılın en kötü %5 günlerinin ortalama getirisi (%, negatif)
    m["cvar5"] = r_win.apply(lambda s: s[s <= s.quantile(0.05)].mean() if s.notna().sum() > 60 else np.nan) * 100
    # Son 3 ayda tepeden bugüne düşüş (%)
    px3 = px.iloc[-63:]
    m["dd3m"] = (1 - px3.iloc[-1] / px3.max()) * 100

    obs = rets.notna().sum()
    first_px = px.apply(lambda s: s.dropna().iloc[0])
    m["cagr"] = (px.iloc[-1] / first_px) ** (TRADING_DAYS / obs.clip(lower=1)) - 1
    m["calmar"] = (m["r_1y"] / 100 / m["mdd"].replace(0, np.nan)).clip(-10, 10)

    # ---- kategori benchmark'ı: eşit ağırlıklı günlük getiri
    beta, alpha, info = {}, {}, {}
    for cat, codes in ({} if light else category.groupby(category).groups).items():
        bench = rets[list(codes)].mean(axis=1)
        for code in codes:
            pair = pd.concat([rets[code], bench, rf_daily], axis=1, keys=["f", "b", "rf"]).dropna()
            if len(pair) < 30 or pair["b"].var() == 0:
                beta[code], alpha[code], info[code] = 1.0, 0.0, 0.0
                continue
            b = pair["f"].cov(pair["b"]) / pair["b"].var()
            beta[code] = b
            alpha[code] = ((pair["f"] - pair["rf"]).mean() - b * (pair["b"] - pair["rf"]).mean()) * TRADING_DAYS
            active = pair["f"] - pair["b"]
            te = active.std() * np.sqrt(TRADING_DAYS)
            info[code] = (active.mean() * TRADING_DAYS / te) if te > 0 else 0.0
    m["beta"], m["alpha"], m["information_ratio"] = pd.Series(beta), pd.Series(alpha), pd.Series(info)

    # ---- yatırımcı, büyüklük, akış (TEFAS pay adedi değişimi x fiyat)
    inv = panel["investors"][keep].ffill(limit=5)
    size = panel["size"][keep].ffill(limit=5)
    shares = panel["shares"][keep].ffill(limit=5)
    m["investors"] = inv.iloc[-1]
    m["aum"] = size.iloc[-1]
    m["investor_growth_1m"] = (inv.iloc[-1] / inv.iloc[-22] - 1) * 100 if len(inv) > 22 else np.nan
    m["aum_growth_1m"] = (size.iloc[-1] / size.iloc[-22] - 1) * 100 if len(size) > 22 else np.nan
    # Rapor için: haftalık (5 işlem günü) ve aylık (21) yatırımcı değişimi, kişi ve %
    for key, n in (("1w", 5), ("1m", 21)):
        if len(inv) > n:
            m[f"investor_delta_{key}"] = inv.iloc[-1] - inv.iloc[-1 - n]
            m[f"investor_pct_{key}"] = (inv.iloc[-1] / inv.iloc[-1 - n] - 1) * 100
        else:
            m[f"investor_delta_{key}"] = np.nan
            m[f"investor_pct_{key}"] = np.nan
    flow = shares.diff() * panel.get("flow_price", price)[keep].ffill(limit=5)
    m["flow_1w"] = flow.iloc[-5:].sum(min_count=1)
    m["flow_1m"] = flow.iloc[-21:].sum(min_count=1)
    m["flow_3m"] = flow.iloc[-63:].sum(min_count=1)
    weighted = m["flow_3m"].fillna(0) * 0.6 + m["flow_1m"].fillna(0) * 0.3 + m["flow_1w"].fillna(0) * 0.1
    m["flow_ratio"] = (weighted / m["aum"].replace(0, np.nan) * 100).clip(-100, 100)
    m["flow_3m_ratio"] = (m["flow_3m"] / m["aum"].replace(0, np.nan) * 100).clip(-100, 100)
    m["flow_1m_ratio"] = (m["flow_1m"] / m["aum"].replace(0, np.nan) * 100).clip(-100, 1000)

    # ---- maliyet
    fee = funds["fee"].reindex(keep)
    m["fee"] = fee.fillna(fee.groupby(category).transform("median")).fillna(fee.median())
    m["stopaj"] = funds["stopaj"].reindex(keep)

    # ---- veri güveni (0-100)
    days_since = (universe_last - last_seen[keep]).dt.days
    span_days = price.index.get_indexer(last_seen[keep]) - price.index.get_indexer(first_seen[keep]) + 1
    density = (n_obs[keep] / pd.Series(span_days, index=keep)).clip(upper=1) * 100
    age = (n_obs[keep] / (config.CONFIDENCE_FULL_YEARS * TRADING_DAYS) * 100).clip(upper=100)
    recency = np.where(days_since <= 3, 100, np.maximum(100 - days_since * 5, 10))
    maturity = pd.cut(n_obs[keep], [-1, 20, 62, 125, 251, 10**6], labels=[10, 25, 50, 75, 100]).astype(float)
    m["confidence"] = (age * 0.35 + density * 0.25 + recency * 0.20 + maturity * 0.20).round(1)
    m["history_days"] = n_obs[keep]
    m["first_date"] = first_seen[keep].dt.strftime("%Y-%m-%d")

    return m, excluded, rf_annual


# ================================================================== skorlar

def _pct_rank(s: pd.Series) -> pd.Series:
    """Kategori içi yüzdelik (0-100]; eksik değer kategori medyanı sayılır.

    Kategoride hiç değer yoksa (ör. FVT'ye ulaşılamadı, ücret yok) herkes nötr 50 alır.
    """
    s = pd.to_numeric(s, errors="coerce")
    if s.notna().sum() == 0:
        return pd.Series(50.0, index=s.index)
    return s.fillna(s.median()).rank(pct=True) * 100


def performance_score(g: pd.DataFrame) -> pd.Series:
    total = sum(w for _, w in config.PERFORMANCE_WINDOWS.values())
    return sum(_pct_rank(g[f"r_{k}"]) * w for k, (_, w) in config.PERFORMANCE_WINDOWS.items()) / total


def risk_score(g: pd.DataFrame) -> pd.Series:
    """Sharpe, maksimum düşüş, Sortino, pürüzsüzlük — kategori içi yüzdelik."""
    total = sum(w for w, _ in config.RISK_METRICS.values())
    parts = []
    for key, (w, higher_better) in config.RISK_METRICS.items():
        pct = _pct_rank(g[key])
        parts.append((pct if higher_better else 100 - pct + 100 / len(g)) * w)
    return sum(parts) / total


def investor_score(g: pd.DataFrame) -> pd.Series:
    """Büyüklük değişimi ve net akış — kategori içi yüzdelik."""
    total = sum(config.INVESTOR_METRICS.values())
    return sum(_pct_rank(g[k]) * w for k, w in config.INVESTOR_METRICS.items()) / total


def cost_score(g: pd.DataFrame) -> pd.Series:
    """Yönetim ücreti: kategorideki en ucuz fon ~100, en pahalı ~0."""
    if g["fee"].notna().sum() == 0:
        return pd.Series(50.0, index=g.index)
    return 100 - _pct_rank(g["fee"]) + 100 / len(g)


def portfolio_score(g: pd.DataFrame) -> pd.Series:
    """Fon büyüklüğü (kategori içi yüzdelik)."""
    return _pct_rank(g["aum"])


def anomaly_penalty(g: pd.DataFrame) -> pd.Series:
    if len(g) < config.MIN_CATEGORY_SIZE:
        return pd.Series(0.0, index=g.index)
    def zscore(r):
        iqr = r.quantile(0.75) - r.quantile(0.25)
        return (r - r.median()) / max(iqr, 1e-6)
    # Skordaki r_1y, 1 yıllık geçmişi olmayan fonda 6 aylık getiriyle doldurulur; 6 aylık getiriyi diğer fonların
    # 1 yıllığıyla kıyaslamak sıçramayı gizler. Bu fonlarda 6 aylık getiri, kategorinin 6 aylıklarıyla kıyaslanır.
    z = zscore(g["r_1y"])
    if "raw_r_1y" in g and "raw_r_6a" in g:
        z = z.where(g["raw_r_1y"].notna(), zscore(g["raw_r_6a"]))
    return ((z - config.ANOMALY_Z_THRESHOLD).clip(lower=0) * config.ANOMALY_PENALTY_PER_Z).clip(
        upper=config.ANOMALY_MAX_PENALTY
    ).fillna(0)


def investor_penalty(n) -> float:
    if pd.isna(n):
        return 5.0
    for limit, pts in config.INVESTOR_PENALTIES:
        if n < limit:
            return float(pts)
    return 0.0


def outflow_penalty(ratio) -> float:
    if pd.isna(ratio):
        return 0.0
    for limit, pts in config.OUTFLOW_PENALTIES:
        if ratio < limit:
            return float(pts)
    return 0.0


def stability_adjustment(n) -> float:
    if pd.isna(n):
        return 0.0
    for limit, pts in [(100, -5), (500, -3), (1000, -1), (2000, 0), (5000, 1), (10000, 2)]:
        if n < limit:
            return float(pts)
    return 3.0


def rating(percentile: float, score: float, category_size: int) -> tuple[str, str]:
    """Göreli mod: kategori içi dağılım (%10 / %22.5 / %35 / %22.5 / %10).
    Küçük kategorilerde ya da "absolute" modda sabit skor eşikleri."""
    if config.RATING_MODE == "relative" and category_size >= config.MIN_CATEGORY_SIZE:
        value, bands = percentile, [(90, "A+", "GÜÇLÜ AL"), (67.5, "A", "AL"), (32.5, "B", "İZLE"), (10, "C", "ZAYIF")]
    else:
        value, bands = score, [(85, "A+", "GÜÇLÜ AL"), (75, "A", "AL"), (65, "B", "İZLE"), (55, "C", "ZAYIF")]
    for limit, grade, signal in bands:
        if value > limit:
            return grade, signal
    return "D", "UZAK DUR"


def founder_risk(funds: pd.DataFrame, scored_codes, excluded: list) -> dict:
    """Halka açık fonlarının en az %30'u (en az 3) sorunlu olan portföy şirketleri.

    Sorunlu: işleme kapalı, çökmüş, alım-satımı donmuş ya da fiyatı durmuş (dışlanan).
    """
    cfg = config.FOUNDER_RISK
    bad = {x["code"] for x in excluded}
    public = set(scored_codes) | bad
    founder = funds["founder"].reindex(list(public))
    out = {}
    for name, codes in founder.groupby(founder).groups.items():
        k = sum(c in bad for c in codes)
        if k >= cfg["min_funds"] and k / len(codes) >= cfg["min_share"]:
            out[name] = {"problem": int(k), "total": int(len(codes))}
    return out


def score_funds(m: pd.DataFrame, founder_flag: pd.Series | None = None,
                prev_grades: list[pd.Series] | None = None, qualified: pd.Series | None = None,
                concentration: pd.DataFrame | None = None, closed_flag: pd.Series | None = None) -> pd.DataFrame:
    """founder_flag: kurucu riski taşıyan fonlar (True); prev_grades: önceki ay
    sonlarının temel notları (süreklilik şartı için). İkisi de verilmezse
    yalnızca temel (göreli) notlar üretilir.
    closed_flag: kurucusunun fonları o gün kapatılmış olanlar (True, founders.closed_flag). Kurucu riski cezasını da alırlar ve
    notları doğrudan D olur; puan ve sıra yalnızca cezadan etkilenir, bu yüzden öteki fonların yüzdeliği değişmez."""
    parts = []
    for _cat, g in m.groupby("category"):
        g = g.copy()
        g["s_performance"] = performance_score(g)
        g["s_risk"] = risk_score(g)
        g["s_investor"] = investor_score(g)
        g["s_cost"] = cost_score(g)
        g["s_portfolio"] = portfolio_score(g)
        g["p_anomaly"] = anomaly_penalty(g)
        parts.append(g)
    s = pd.concat(parts)

    w = config.COMPONENT_WEIGHTS
    s["absolute"] = sum(s[f"s_{k}"] * v for k, v in w.items())
    s["p_investor"] = s["investors"].map(investor_penalty)
    s["p_outflow"] = s["flow_ratio"].map(outflow_penalty) * 0.5
    s["adj_confidence"] = (s["confidence"] / 100 - 0.5) * 10
    s["adj_stability"] = s["investors"].map(stability_adjustment)
    s["score"] = (
        s["absolute"] - s["p_investor"] - s["p_outflow"] - s["p_anomaly"]
        + s["adj_confidence"] + s["adj_stability"]
    ).clip(0, 100)
    # Hesaplanamayan skor (eksik veri) nötr 50 sayılır; iş çökmesin, fon listeden düşmesin
    s["score"] = s["score"].fillna(50.0)
    as_flag = lambda x: x.reindex(s.index).fillna(False).astype(bool) if x is not None else pd.Series(False, index=s.index)
    s["founder_closed"] = as_flag(closed_flag)
    flag = as_flag(founder_flag) | s["founder_closed"]
    s["founder_risk"] = flag
    s["p_founder"] = np.where(flag, config.FOUNDER_RISK["penalty"], 0.0)

    # Risk bayrakları (kategori içi): sert düşüş cezası, kuyruk riski, sıcak para, yoğunlaşma notu
    rf = config.RISK_FLAGS
    cat = s.groupby("category")
    s["dd_rel"] = s["dd3m"] - cat["dd3m"].transform("median")
    s["p_drawdown"] = np.where(s["dd_rel"] > rf["drawdown_rel_points"], rf["drawdown_penalty"], 0.0)
    tail_cut = cat["cvar5"].transform(lambda x: x.quantile(rf["tail_quantile"]) if x.notna().sum() >= 10 else np.nan)
    s["flag_tail"] = (s["cvar5"] < tail_cut).fillna(False)
    s["flag_hot"] = (s["flow_1m_ratio"] > rf["hot_money_flow_pct"]).fillna(False)
    s["flag_concentration"] = ((s["investor_growth_1m"] < rf["concentration_investor_pct"])
                               & (s["flow_1m_ratio"] > rf["concentration_flow_pct"])).fillna(False)

    s["score"] = (s["score"] - s["p_founder"] - s["p_drawdown"]).clip(0, 100)

    s["rank"] = s.groupby("category")["score"].rank(ascending=False, method="min").astype(int)
    s["cat_size"] = s.groupby("category")["score"].transform("count").astype(int)
    s["percentile"] = (s["cat_size"] - s["rank"] + 1) / s["cat_size"] * 100
    graded = [rating(p, sc, n) for p, sc, n in zip(s["percentile"], s["score"], s["cat_size"])]
    s["base_grade"] = [g for g, _ in graded]
    s["grade"] = s["base_grade"]
    s["signal"] = [sig for _, sig in graded]
    s["qualified_fund"] = (qualified.reindex(s.index).fillna(0).astype(bool)
                           if qualified is not None else pd.Series(False, index=s.index))
    # KAP Portföy Dağılım Raporu: hisse yoğunlaşması (yalnızca güncel notlar; geçmiş raporlar saklanmaz)
    cc = config.CONCENTRATION
    kp = concentration.reindex(s.index) if concentration is not None and len(concentration) else None
    for col in ("n_stocks", "equity", "max_w", "top3", "top5", "top_name", "period", "publish_date", "coverage"):
        s[f"kap_{col}"] = kp[col] if kp is not None and col in kp else np.nan
    # Fon sepetleri yabancı ETF'leri hisse bölümünde gösterebilir (ETF kendi içinde dağınıktır): kural uygulanmaz.
    # Okunan satırlar raporun kendi hisse toplamının en az %90'ı değilse (ayrıştırma eksik) karar verilmez.
    reliable = s["kap_coverage"].astype(float).between(cc["min_coverage"], 1.05) & ~s["category"].astype(str).str.contains("Fon Sepeti")
    s["cap_concentration"] = (reliable & ((s["kap_max_w"].astype(float) > cc["max_single"])
                                          | (s["kap_top3"].astype(float) > cc["top3"]))).fillna(False)
    if prev_grades is not None:
        apply_strong_buy(s, prev_grades)
    s["grade"] = s["grade"].mask(s["founder_closed"], CLOSED_GRADE)
    s["signal"] = s["signal"].mask(s["founder_closed"], GRADE_SIGNAL[CLOSED_GRADE])
    s["overall_rank"] = s["score"].rank(ascending=False, method="min").astype(int)
    return s.sort_values("score", ascending=False)


GRADE_SIGNAL = {"A+": "GÜÇLÜ AL", "A": "AL", "B": "İZLE", "C": "ZAYIF", "D": "UZAK DUR"}
GRADE_ORDER = ["A+", "A", "B", "C", "D"]
CLOSED_GRADE = config.CLOSED_FOUNDER_GRADE


def apply_strong_buy(s: pd.DataFrame, prev_grades: list[pd.Series]) -> None:
    """A+ / GÜÇLÜ AL için ek şartlar; sağlamayan üst fonlar A / AL olur.
    Kurucu riski olan fonların notu en fazla B / İZLE olabilir; fonları kapatılan kurucununki score_funds'ta D yapılır.
    (Yerinde değiştirir.)"""
    cfg = config.STRONG_BUY
    s["sb_top"] = s["percentile"] > cfg["top_percentile"]
    s["sb_history"] = s["history_days"] >= cfg["min_history_days"]
    s["sb_investors"] = s["investors"].fillna(0) >= cfg["min_investors"]
    s["sb_aum"] = s["aum"].fillna(0) >= cfg["min_aum"]
    s["sb_anomaly"] = s["p_anomaly"] <= 0
    streak = pd.Series(len(prev_grades) >= cfg["streak_months"], index=s.index)
    for g in prev_grades[-cfg["streak_months"]:]:
        streak &= g.reindex(s.index).isin(["A+", "A"])
    s["sb_streak"] = streak
    s["sb_founder"] = ~s["founder_risk"]
    s["sb_tail"] = ~s["flag_tail"]
    s["sb_hot"] = ~s["flag_hot"]
    ok = (s["sb_top"] & s["sb_history"] & s["sb_investors"] & s["sb_aum"]
          & s["sb_anomaly"] & s["sb_streak"] & s["sb_founder"] & s["sb_tail"] & s["sb_hot"])
    grade = s["base_grade"].where(s["base_grade"] != "A+", "A")
    grade = grade.mask(ok, "A+")
    cap = config.FOUNDER_RISK["max_grade"]
    capped = s["founder_risk"] & grade.map(GRADE_ORDER.index).lt(GRADE_ORDER.index(cap))
    grade = grade.mask(capped, cap)
    # Önerilemeyen fonlar (config.RECOMMEND_CAPS): nitelikli / serbest ve 1 yıldan kısa geçmişli
    rc = config.RECOMMEND_CAPS
    s["cap_young"] = s["history_days"] < rc["min_history_days"]
    s["cap_qualified"] = s["qualified_fund"] if rc["qualified"] else False
    above = grade.map(GRADE_ORDER.index).lt(GRADE_ORDER.index(rc["max_grade"]))
    grade = grade.mask((s["cap_young"] | s["cap_qualified"] | s["cap_concentration"]) & above, rc["max_grade"])
    s["grade"] = grade
    s["signal"] = grade.map(GRADE_SIGNAL)


def month_ends(index: pd.DatetimeIndex) -> list[int]:
    """Her tamamlanmış ayın son işlem gününün satır numarası (son, süren ay hariç)."""
    pos = pd.Series(range(len(index)), index=index)
    last = pos.groupby(index.to_period("M")).max()
    return [int(i) for i in last.values[:-1]]


def base_grades_at(panel: dict, funds: pd.DataFrame, i: int) -> pd.Series:
    """i. işlem gününde yalnızca o güne kadarki veriyle temel (göreli) notlar; o gün kurucusu kapatılmış fon D sayılır."""
    sub = {k: v.iloc[: i + 1] for k, v in panel.items() if isinstance(v, pd.DataFrame)}
    m, _, _ = compute_metrics(sub, funds, light=True)
    return with_closed(score_funds(m)["base_grade"], funds, panel["price"].index[i])


def with_closed(grades: pd.Series, funds: pd.DataFrame, day) -> pd.Series:
    from . import founders  # founders bu modülü kullanır; döngüsel içe aktarma olmasın
    return grades.mask(founders.closed_flag(funds["founder"].reindex(grades.index), day), CLOSED_GRADE)


GRADE_OF = {"GÜÇLÜ AL": "A+", "AL": "A", "İZLE": "B", "ZAYIF": "C", "UZAK DUR": "D"}
GRADE_RANK = {"A+": 0, "A": 1, "B": 2, "C": 3, "D": 4}


def grade_changes(conn: sqlite3.Connection, weeks: int = 8) -> dict:
    """Haftalık not değişiklikleri (scores tablosundaki günlük fotoğraflardan): her hafta, haftanın son skor günü ile
    bir önceki haftanın son skor günü arasında notu değişen fonlar. En yeni hafta önce."""
    rows = conn.execute("SELECT DISTINCT date FROM scores ORDER BY date").fetchall()
    days = [pd.Timestamp(r[0]) for r in rows]
    if len(days) < 2:
        return {"weeks": []}
    s = pd.Series(days, index=days)
    ends = list(s.groupby(s.dt.to_period("W-FRI")).max().values)[-(weeks + 1):]
    ends = [pd.Timestamp(x) for x in ends]
    if len(ends) < 2:
        ends = days[-2:]
    names = dict(conn.execute("SELECT code, name FROM funds").fetchall())

    def snap(d):
        return {c: (sig, sc, cat) for c, sig, sc, cat in conn.execute(
            "SELECT code, signal, score, category FROM scores WHERE date = ?", (d.strftime("%Y-%m-%d"),))}

    out = []
    prev = snap(ends[0])
    for d in ends[1:]:
        cur = snap(d)
        items = []
        for c, (sig, sc, cat) in cur.items():
            if c not in prev or prev[c][0] == sig:
                continue
            g0, g1 = GRADE_OF.get(prev[c][0]), GRADE_OF.get(sig)
            if not g0 or not g1:
                continue
            items.append({"c": c, "n": names.get(c, c), "k": cat, "from": g0, "to": g1,
                          "s0": round(float(prev[c][1]), 1), "s1": round(float(sc), 1),
                          "dir": 1 if GRADE_RANK[g1] < GRADE_RANK[g0] else -1})
        items.sort(key=lambda x: (-x["dir"], GRADE_RANK[x["to"]] if x["dir"] > 0 else -GRADE_RANK[x["to"]], -x["s1"]))
        out.append({"from": ends[ends.index(d) - 1].strftime("%Y-%m-%d"), "to": d.strftime("%Y-%m-%d"),
                    "up": sum(1 for x in items if x["dir"] > 0), "down": sum(1 for x in items if x["dir"] < 0), "items": items})
        prev = cur
    return {"weeks": out[::-1]}


def run(conn: sqlite3.Connection) -> dict:
    from . import founders  # founders bu modülü kullanır; döngüsel içe aktarma olmasın

    panel = load_panel(conn)
    funds = load_funds(conn)
    last_day = panel["price"].index[-1]
    panel["early_warnings"] = founders.early_warnings(panel["price"], funds)  # model.run da bunu kullanır
    metrics, excluded, rf = compute_metrics(panel, funds)

    # Süreklilik: önceki tamamlanmış ay sonlarındaki temel notlar (o günün verisiyle;
    # FVT işlem bayrağı geçmişte bilinemeyeceği için kullanılmaz)
    funds_pit = funds.copy()
    funds_pit["trading_active"] = np.nan
    ends = [i for i in month_ends(panel["price"].index) if i >= MIN_HISTORY_FOR_GRADES]
    prev = [base_grades_at(panel, funds_pit, i) for i in ends[-config.STRONG_BUY["streak_months"]:]]

    risky = founder_risk(funds, metrics.index, excluded)
    founder = funds["founder"].reindex(metrics.index)
    scored = score_funds(metrics, founder_flag=founder.isin(risky), prev_grades=prev, qualified=funds["qualified"],
                         closed_flag=founders.closed_flag(founder, last_day),  # kapatılan şirketin notu süresiz D'dir
                         concentration=kap.recent(conn, config.CONCENTRATION["max_age_days"]))
    scored = scored.join(funds[["name", "qualified", "category_src", "founder"]], how="left")
    ter = kap.load_ter(conn)  # KAP toplam gider oranı (bilgi amaçlı; skora girmez)
    scored["ter_y"] = ter["ter_y"].reindex(scored.index) if len(ter) else np.nan
    scored["ter_period"] = ter["period"].reindex(scored.index) if len(ter) else None

    as_of = panel["price"].index[-1].strftime("%Y-%m-%d")
    conn.executemany(
        "INSERT OR REPLACE INTO scores (date, code, score, signal, category) VALUES (?, ?, ?, ?, ?)",
        [(as_of, c, float(r.score), r.signal, r.category) for c, r in scored.iterrows()],
    )
    conn.commit()
    print(f"[skor] {as_of}: {len(scored)} fon skorlandı, {len(excluded)} dışlandı,"
          f" {metrics.attrs['private_skipped']} özel fon alınmadı, {len(panel['splits'])} pay bölünmesi düzeltildi,"
          f" {len(panel.get('distributions', []))} kâr payı dağıtımı düzeltildi,"
          f" {sum(e['state'] == 'bekliyor' for e in panel.get('suspects', []))} fonun fiyatı beklemede,"
          f" rf=%{rf*100:.1f}", flush=True)
    return {
        "as_of": as_of,
        "first_date": panel["price"].index[0].strftime("%Y-%m-%d"),
        "scored": scored,
        "excluded": excluded,
        "risk_free": rf,
        "founder_risk": risky,
        "founder_warnings": founders.current(panel["early_warnings"], last_day),
        "private_skipped": metrics.attrs["private_skipped"],
        "splits": panel["splits"],
        "panel": panel,
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }

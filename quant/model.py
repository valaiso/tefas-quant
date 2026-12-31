"""Model portföyler: Güvenli, Dengeli ve Atak profilde 3-10 fonluk ağırlıklı sepetler.

Amaç her kategoriden fon vermek değil; son 1-2-3 yılda vergi sonrası istikrarlı
getiri vermiş, TEFAS Quant skoru destekleyen ve getirisi tek bir sıçramaya
dayanmayan az sayıda fondan kompakt bir sepet kurmak.

Dönem
-----
Sepetler her ay (ayın son işlem günü) kurulur, ertesi işlem günü (T+1) alınır
ve bir ay tutulur. Sepetten çıkan fon profile hâlâ uygunsa ve yenisinin beklenen
avantajı satışın vergisini karşılamıyorsa tutulur (vergi duyarlı geçiş).

Adımlar (her profil için)
-------------------------
1. Aday havuzu: halka açık (nitelikli/özel değil), ≥3 yıl geçmiş, ≥100m TL,
   ≥1000 yatırımcı, fiyatı güncel; o günkü TEFAS Quant notu A+/A/B (C ve D
   alınmaz) ve o gün getiri anomalisi, kuyruk riski, sıcak para ya da kurucu
   riski bayrağı yok; yönetici riski listesindeki kurucuların (ör. Tera
   Portföy) fonları listeye girdikleri günden sonra hiç alınmaz. SPK'nın fonlarını kapattığı şirketler ve erken
   uyarı alan kurucular da havuza girmez (founders.py).
   Eldeki fon için satış şartı daha dardır (bkz. KEEP): para piyasası fonunun ya
   da Dengeli'nin altın / yabancı hisse diliminin notunun düşmesi ve kategoriye
   göreli uyarılar (kuyruk riski, sıcak para) tek başına satış nedeni değildir.
2. Sıçrama filtresi: 2 yıllık getirinin büyük kısmı tek aydan geliyorsa, son
   3 ay kendi geçmişine göre aşırıysa, tek günde aşırı hareket varsa ya da son
   1 yıl getirisi aşırı yüksekse (profil sınırı) fon alınmaz.
3. Profil kapısı: 1 yıllık oynaklık ve 2 yıllık azami düşüş profil aralığında;
   vergi (stopaj) sonrası getiri profilin kıyas şartını sağlamalı.
4. Puan (havuz içinde yüzdelik): vergi sonrası getiri (1Y/2Y/3Y), istikrar
   (12 aylık dönemlerde PPF'yi geçme oranı), Sharpe, düşüş, TEFAS Quant skoru,
   yatırımcı sayısı ve yönetim ücreti; köklü kurucuya (devlet / büyük özel banka) +2.
   Vergi duyarlı geçiş (_tax_aware): çıkan fonun satış stopajı (alış tarihindeki oran),
   yeni payın daha yüksek oranı ve valör kaybı, yeni fonun beklenen avantajından büyükse
   fon değiştirilmez.
5. Seçim: puan sırasıyla; kategori başına sınır, aynı portföy şirketinden tek
   fon, seçilmiş fonla haftalık korelasyonu > 0,85 olan fon alınmaz; en az 3,
   en fazla 10 fon (tavan).
6. Ağırlık ∝ 1 / oynaklık (ters oynaklık; puan seçimde kullanılır, ağırlıkta değil);
   her fon %5-%35, 5'in katlarına yuvarlanır. Testte (Kas 2023 – Eki 2026) puan² / oynaklık
   ağırlığından Atak'ta daha yüksek getiri ve daha düşük azami düşüş verdi.
   Köklü kurucu dışındaki fon Atak'ta en fazla %20, Dengeli'de %15 alır
   (tek bir yöneticinin çöküşü sepeti batırmasın; ör. Pardus, Ekim 2026).
   Sınırlar aday azken de her ay uygulanır (_enforce_bank): artan pay önce seçilmiş
   köklü fonlara, yer kalmazsa Güvenli'nin köklü para piyasası fonuna gider.
   Güvenli 2 fonla kurulur (compact): köklü payı (%60) tek köklü fona, kalan %40
   tek diğer fona verilir. PPF'ler birbirine çok benzer getirir; 5 fona yaymak
   getiriyi sulandırır (3 yıllık testte 5 fon %248, 2 fon %252).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import anchor, founders, scoring, tax
from .simulation import _stats
from .benchmarks import view_col

MIN_FUNDS, MAX_FUNDS = 3, 10
MIN_HISTORY = 756          # 3 yıl işlem günü (1Y/2Y/3Y getirisi ölçülebilsin)
# Geçmiş test 2 yıllık veriyle başlar: verinin ilk yıllarında 3 yıllık pencere henüz yoktur, o dönemlerde
# getiri kuralları ve puan mevcut pencerelerle (1Y, 2Y) verilir. Bugünkü sepet her zaman 3 yıllık kuralla kurulur.
EARLY_HISTORY = 504
# Bütün geçmiş testler (A+ testi, simülasyon, modeller, BES) bu günden başlayan veriyle kurulur (arşivde saklanır). Son 5 yıllık pencere kullanılırken testin başı her ay
# bir ay ileri kayıyor, ilk ay hesaptan çıkıyor ve sepetler birbirine bağlı olduğu için geçmiş sepetler de değişiyordu
# (23 Aralık 2026: Atak'ın 36 ortak sepetinden 12'si). Bugünkü puanlar bundan etkilenmez: en uzun ölçü 3 yıldır.
TEST_START = "2021-11-26"
RISK_DAYS = 504            # Sharpe, düşüş ve sıçrama ölçüleri: son 2 yıl
MIN_AUM, MIN_INVESTORS = 100e6, 1000
OK_GRADES = ("A+", "A", "B")
MAX_CORR = 0.85
MIN_W, MAX_W, STEP = 0.05, 0.35, 0.05
SPIKE_SHARE, SPIKE_Z, SPIKE_DAY = 0.40, 2.5, 0.15
PERIOD_MONTHS = 1
BANK_BONUS = 2.0
# Süreklilik puanı (önceki sepetteki fona +puan) kaldırıldı; yerini vergi duyarlı geçiş (TAX_AWARE) aldı.
# Test (vergi ve valör sonrası, Kas 2023 – Kas 2026): +10 puan G %237,6 D %215,4 A %178,3; puansız ve kuralsız
# G %218,0; puansız + vergi kuralı G %238,7 D %217,2 A %188,2 (TAX_PERSIST 0,3-0,7 / TAX_HORIZON 0,5-2 aralığında
# G %238,7-240,1, D %212,0-217,2, A %188,1-188,2).
STAY_BONUS = 0.0
PPF_STOPAJ = tax.CURRENT_GENERAL   # bugün alınan PPF payının stopajı; geçmiş alışlarda tax.general_rate(tarih)
# Vergi duyarlı geçiş: sepetten çıkan ama profile hâlâ uygun fonun satışı, beklenen getiri farkı vergi maliyetini
# karşılamıyorsa yapılmaz. Beklenen fark = TAX_PERSIST x (yeni fonun 1Y getirisi - eski fonun) x TAX_HORIZON yıl.
# Maliyet = satışta ödenecek stopaj (eski payın alış tarihindeki oranla) + yeni payın daha yüksek oranının
# TAX_HORIZON boyunca kazanca etkisi + valör günlerinde boşta kalan para.
TAX_AWARE = True
TAX_PERSIST = 0.5   # kategori içi getiri farkının ileriye taşınan payı (geçmiş testte ~yarısı)
TAX_HORIZON = 1.0   # yıl
PPF_TOLERANCE = 0.02     # Güvenli: vergi sonrası yıllık getiri PPF'nin en fazla 2 puan altında
RET_WINDOWS = {"1y": (252, 0.3), "2y": (504, 0.4), "3y": (756, 0.3)}
CASH_CATEGORY = "Para Piyasası"
# Eldeki fonu tutma kuralları (PROFILES[...]["keep"]): alım şartı değişmez, yalnızca satış kararı gevşer.
#   "ppf"    -> para piyasası fonu C/D notu, kuyruk riski ya da sıcak para yüzünden satılmaz
#   "sleeve" -> Dengeli'nin altın ve yabancı hisse dilimi için aynısı (aynı varlıkta fon değiştirmek riski azaltmaz)
#   "flags"  -> kuyruk riski ve sıcak para hiçbir fonda satış nedeni değildir (not şartı durur)
# Getiri anomalisi, kurucu riski / uyarısı, fiyatın durması ve hariç tutulan kurucu her zaman satış nedenidir.
# Test (vergi ve valör sonrası, 10 başlangıç ve 12 yenileme ayı, Kas 2023 – Eki 2026): üç yeni kural birlikte yılda
# Güvenli +1,1, Dengeli +2,1, Atak +6,5 puan (bugünkü %17,5 stopajla); senaryoların 10/10, 12/12 ve 33/36'sında iyi.
KEEP = ("ppf", "sleeve", "flags")
RELATIVE_FLAGS = ("flag_tail", "flag_hot")   # kategoriye / son aya göreli uyarılar

# ---------------------------------------------------------------- gerçekçi geçmiş test
# Satış valörü (işlem günü): satılan fonun parası bu kadar gün sonra yeni fona geçer, arada getiri yoktur.
# TEFAS verisinde fon bazında valör yok; kategoriye göre yaklaşık değerler kullanılır.
VALOR_DAYS = {"Para Piyasası": 0, "Borçlanma Araçları": 1, "Katılım": 1}
VALOR_DEFAULT = 2                                   # hisse, değişken, karma, fon sepeti, kıymetli madenler
VALOR_FOREIGN, FOREIGN_WORDS = 3, ("YABANCI", "EUROBOND", "DÖVİZ")
LOCK_DAYS = 5          # fiyatı bu kadar işlem günü değişmeyen fon satılamaz (işleme kapalı / tasfiyede): para kilitli kalır
TRIM_MIN = 0.01        # fonun payı portföyün en az bu kadarı azalırsa "satış" sayılır; altı ağırlık düzeltmesidir
PPF_KEY = "__PPF__"    # sepet boş kalan dönemde para PPF ortalamasında bekler

# ---------------------------------------------------------------- kategoriye göre puan
# Kategori içi test (Haz 2022 – Eki 2026): hangi ölçüt sonraki 6-12 ayın getirisini gerçekten öngörüyor?
#  * Para piyasası: geçmiş getiri (sıra korelasyonu +0,67) ve düşük ücret (+0,36) çok güçlü; Sharpe ve düşüş ~0 (gürültü).
#  * Borçlanma: geçmiş getiri +0,51, Sharpe +0,39 işe yarıyor; düşüş katkı vermiyor.
#  * Katılım: Sharpe ters çalışıyor (-0,24; pürüzsüz fiyatlı fonlar sonra geride kalıyor).
#  * Hisse / değişken: TEFAS Quant skoru kazananı seçmiyor (+0,03 / +0,10; A notluların isabeti ~%50), yalnızca
#    kötüleri eliyor (C/D zaten havuza alınmaz); skor ağırlığı risk ölçülerine aktarılır.
#  * Kıymetli madenler: fonlar aynı varlığı tutar, fark ücretten gelir (1Y'de +0,23).
# (kaynak ölçü, aktarılan pay, hedef ölçüler)
CATEGORY_SCORE_SHIFT = {
    "Para Piyasası": [("sharpe", 1.0, ("ret", "fee")), ("mdd", 1.0, ("ret", "fee"))],
    "Borçlanma Araçları": [("mdd", 1.0, ("ret",))],
    "Katılım": [("sharpe", 1.0, ("ret",))],
    "Hisse Senedi": [("quant", 1.0, ("sharpe", "mdd"))],
    "Değişken": [("quant", 1.0, ("sharpe", "mdd"))],
    "Kıymetli Madenler": [("ret", 0.5, ("fee",))],
}


def _cat_weights(w: dict, cat) -> dict:
    """Profil puan ağırlıklarını fonun kategorisine göre kaydırır (toplam değişmez)."""
    rules = CATEGORY_SCORE_SHIFT.get(cat)
    if not rules:
        return w
    w = dict(w)
    for src, share, dsts in rules:
        moved = w.get(src, 0) * share
        if not moved:
            continue
        w[src] -= moved
        for d in dsts:
            w[d] = w.get(d, 0) + moved / len(dsts)
    return w


def _valor(code, funds: pd.DataFrame) -> int:
    if code == PPF_KEY:
        return 0
    name = str(funds["name"].get(code, "")).upper() if "name" in funds else ""
    if any(k in name for k in FOREIGN_WORDS):
        return VALOR_FOREIGN
    return VALOR_DAYS.get(funds["category"].get(code), VALOR_DEFAULT)


def _realistic(hist: list[dict], dates: pd.DatetimeIndex, px: pd.DataFrame, ppf: pd.Series, funds: pd.DataFrame) -> dict:
    """Sepet geçmişini gerçek bir yatırımcı gibi uygular: fon satışında kazanç üzerinden stopaj ödenir, satılan
    fonun parası valör günü kadar boşta bekler, fiyatı duran (işleme kapalı) fon satılamaz. Değer, her noktada
    "bugün hepsini satsam eline geçen" (birikmiş stopaj düşülmüş) tutardır. Getiri kıyası vergi sonrası PPF iledir.

    Stopaj payın alış tarihindeki orana göre (tax.GENERAL_SCHEDULE: 30.04.2024'e kadar alınan pay %0 ...), aynı fonun
    farklı tarihli payları FIFO ile satılır (tax.Lots).

    values: kurulum noktalarındaki değer; days: {satır no: o günkü değer} (ay içi düşüş için).
    exits: tümüyle satılan fon sayısı; trims: payı portföyün en az TRIM_MIN'i kadar azaltılan fon sayısı. Daha küçük
    satışlar aylık ağırlık düzeltmesidir: stopajı ödenir ama satış sayılmaz."""
    cur_pct = funds["stopaj"] if "stopaj" in funds else pd.Series(dtype=float)
    new_lots = lambda c: tax.Lots(np.nan if c == PPF_KEY else cur_pct.get(c, np.nan))
    cols = {c: k for k, c in enumerate(px.columns)}
    P, PP = px.values, ppf.values

    def price(c, k):
        return float(PP[k]) if c == PPF_KEY else float(P[k, cols[c]]) if c in cols else float("nan")

    def stale(c, k):
        if c == PPF_KEY or c not in cols or k < LOCK_DAYS:
            return False
        win = P[k - LOCK_DAYS:k + 1, cols[c]]
        return bool(np.all(win == win[-1]))

    def liquid(pos, cash, k):
        return cash + sum(L.units * price(c, k) - L.tax_if_sold(price(c, k)) for c, L in pos.items())

    pos, cash, vals, days, tax_paid, lag_days, locked_n, exits, trims = {}, 100.0, [], {}, 0.0, [], 0, 0, 0
    for k, h in enumerate(hist):
        ka = h["i"] + 1
        ke = hist[k + 1]["i"] + 1 if k + 1 < len(hist) else len(dates) - 1
        if ke <= ka:
            continue
        if not vals:
            vals.append(100.0)
            days[ka] = 100.0
        w = {f["code"]: f["w"] for f in h["funds"]} or {PPF_KEY: 1.0}
        cur = {c: L.units * price(c, ka) for c, L in pos.items()}
        V = cash + sum(cur.values())
        locked = {c for c in pos if stale(c, ka)}
        locked_n += len(locked)
        free = V - sum(cur[c] for c in locked)
        tw = sum(v for c, v in w.items() if c not in locked)
        tgt = {c: v / tw * free for c, v in w.items() if c not in locked} if tw > 0 else {}
        lag = 0
        for c in list(pos):
            if c in locked:
                continue
            val, t = cur[c], tgt.get(c, 0.0)
            if val > t + 1e-9:
                gross, paid = pos[c].sell((val - t) / price(c, ka), price(c, ka))
                cash += gross - paid
                tax_paid += paid
                if pos[c].units <= 1e-12:
                    del pos[c]
                lag = max(lag, _valor(c, funds))
                if t <= 0:
                    exits += 1
                elif val - t >= TRIM_MIN * V:
                    trims += 1
        kb = min(ka + lag, ke)
        if lag:
            lag_days.append(kb - ka)
        for d in range(ka + 1, kb):  # satış parası valörde beklerken
            days[d] = liquid(pos, cash, d)
        need = {c: t - (pos[c].units * price(c, ka) if c in pos else 0.0) for c, t in tgt.items()}
        need = {c: n for c, n in need.items() if n > 1e-9 and np.isfinite(price(c, kb)) and price(c, kb) > 0}
        tot = sum(need.values())
        if tot > 0 and cash > 0:
            spend = cash
            for c, n in need.items():
                amt = spend * n / tot
                pos.setdefault(c, new_lots(c)).buy(amt / price(c, kb), amt, dates[kb])
                cash -= amt
        for d in range(max(kb, ka + 1), ke + 1):
            days[d] = liquid(pos, cash, d)
        vals.append(days[ke])
    return {"values": vals, "days": days, "taxPaid": tax_paid, "locked": locked_n, "exits": exits, "trims": trims,
            "avgLag": float(np.mean(lag_days)) if lag_days else 0.0}

# Köklü kurucular: devlet bankaları ve büyük özel bankaların portföy şirketleri
BANK_FOUNDERS = {
    "ZİRAAT PORTFÖY", "VAKIF PORTFÖY", "HALK PORTFÖY",            # devlet bankası kökenli
    "İŞ PORTFÖY", "AK PORTFÖY", "GARANTİ PORTFÖY", "YAPI KREDİ PORTFÖY",
    "QNB PORTFÖY", "KUVEYT TÜRK PORTFÖY",                           # büyük özel bankalar
}

# Profil kuralları. beat: vergi sonrası getirinin geçmesi gereken kıyas
#   "ppf_all"  -> 1Y, 2Y, 3Y'nin hepsinde PPF (vergi sonrası)
#   "ppf_near" -> 1Y, 2Y, 3Y'nin hepsinde PPF'ye yakın (en fazla PPF_TOLERANCE altında)
#   "ppf_3y"   -> 3Y yıllıkta PPF ve 1Y/2Y'de TÜFE
#   "tufe_all" -> 1Y, 2Y, 3Y'nin hepsinde TÜFE (reel getiri pozitif)
#   "tufe_2of3" -> 1Y, 2Y, 3Y'nin en az ikisinde TÜFE (ölçülebilen pencere 2'den azsa en az yarısında)
# safe_share: Dengeli sepetin Güvenli sepete ayrılan payı (oynaklık çapası)
PROFILES = {
    "guvenli": {
        "label": "Güvenli", "vol": (0.0, 0.06), "mdd": -0.05, "beat": "ppf_near", "win": 0.0,
        "max_1y": 1.0, "per_cat": 3, "min_score": 40, "nonbank_max": 0.40, "bank_min": 0.6,
        "bank_max": 0.60, "compact": True, "min_funds": 2,  # 2 fon: köklü %60 + diğer %40
        "keep": ("ppf", "flags"),
        "max_corr": None,  # düşük oynaklıklı fonlar faizle birlikte hareket eder; çeşitlilik kurucu ile sağlanır
        "weights": {"ret": 25, "win": 25, "sharpe": 15, "mdd": 10, "quant": 10, "inv": 5, "fee": 10},
    },
    "dengeli": {
        "label": "Dengeli",
        # Sabit dilimler, yılda bir dengeleme (bkz. REBALANCE_MONTH). Altında en düşük ücretli, yabancı hissede en büyük
        # köklü fon (testte puana göre seçimden iyi). Aşağıdaki seçim kuralları yalnızca "sleeves" kaldırılırsa kullanılır.
        "sleeves": {"ppf": 0.6, "altın": 0.2, "yabancı": 0.2}, "sleeve_pick": {"altın": "fee", "yabancı": "size"},
        "keep": ("ppf", "sleeve"),
        "vol": (0.04, 0.20), "mdd": -0.20, "beat": "tufe_all", "win": 0.3,
        "trend": True,  # 200g ort. altı ya da 6 ayda PPF gerisindeki fon alınmaz (testte iki yarıda da daha iyi)
        "max_1y": 1.5, "per_cat": 2, "min_score": 40, "safe_share": 0.4, "nonbank_max": 0.15, "bank_min": 0.5,
        "weights": {"ret": 30, "win": 15, "sharpe": 20, "mdd": 10, "quant": 10, "inv": 5, "fee": 10},
    },
    "atak": {
        # Enflasyon şartı üç dönemin ikisinde: üçü birden istenince aylık aday ortalama 19, ikisi yetince 28.
        "label": "Atak", "vol": (0.08, 0.35), "mdd": -0.35, "beat": "tufe_2of3", "win": 0.3,
        "trend": True, "keep": ("flags",),
        "max_1y": 2.0, "per_cat": 2, "min_score": 40, "min_risky": 0.8, "bank_min": 0.5, "nonbank_max": 0.20,
        # Ayar taraması (vergi ve valör sonrası, Kas 2023 – Eki 2026): Atak'ta 0,75-0,85 aynı düzlükte (%135-143),
        # 0,90'da %120'ye, 0,95'te %111'e düşüyor; düzlüğün ortası seçildi (aynı zamanda daha fazla çeşitlendirme).
        "max_corr": 0.80,
        "hold": True,  # sepetteki fon uygun kaldıkça satılmaz; REBALANCE_MONTH'ta tam yenileme
        "weights": {"ret": 35, "win": 10, "sharpe": 20, "mdd": 10, "quant": 10, "inv": 5, "fee": 10},
    },
}


# Yönetici riski nedeniyle hiçbir profile alınmayan kurucular (ad -> kuralın yazıldığı gün ve neden).
# Fon dağılımı ve çarpan (F/K, PD/DD) verisi tutulmadığı için bu tür riskler
# elle işaretlenir. since'ten önceki geçmiş sepetlere uygulanmaz: o gün bilinmiyordu (founders.closed_at gibi).
EXCLUDED_FOUNDERS = {
    "TERA PORTFÖY": {"since": "2026-10-18",
                     "why": "grup şirketlerinin hisselerini alarak fiyatını yükselten, çarpanları (F/K, PD/DD) aşırı hisselere yoğunlaşan fonlar"},
}


def excluded_founders_at(day) -> set[str]:
    """`day` günü itibarıyla hariç tutulan kurucular."""
    day = pd.Timestamp(day)
    return {name for name, x in EXCLUDED_FOUNDERS.items() if pd.Timestamp(x["since"]) <= day}


def is_bank(founder) -> bool:
    return isinstance(founder, str) and " ".join(founder.split()) in BANK_FOUNDERS


def _cagr(px: pd.DataFrame, n: int) -> pd.Series:
    if len(px) <= n:
        return pd.Series(np.nan, index=px.columns)
    return (px.iloc[-1] / px.iloc[-1 - n]) ** (252 / n) - 1


def _metrics(px: pd.DataFrame, ppf: pd.Series, tufe: pd.Series | None, stopaj: pd.Series) -> pd.DataFrame:
    """px: adayların fiyatları (son satır = bugün). ppf/tufe aynı tarihlerde.

    Vergi sonrası getiri, son satırın tarihinde (o gün) alınan payın stopaj oranıyla hesaplanır (point-in-time)."""
    out = pd.DataFrame(index=px.columns)
    as_of = px.index[-1] if len(px.index) else pd.Timestamp.today()
    rate_now = tax.rates_at(stopaj.reindex(px.columns), as_of)
    ppf_rate = tax.general_rate(as_of)
    bench = {}
    windows = [k for k, (n, _) in RET_WINDOWS.items() if len(px) > n]
    for k, (n, _) in RET_WINDOWS.items():
        if k not in windows:
            out[f"cagr_{k}"] = out[f"net_{k}"] = np.nan
            bench[k] = {"ppf": np.nan, "ppf_net": np.nan, "tufe": np.nan}
            continue
        gross = _cagr(px, n)
        out[f"cagr_{k}"] = gross
        # Stopaj kazanç üzerinden: toplam kazanç × (1 - oran), sonra yıllığa çevrilir
        total = (1 + gross) ** (n / 252) - 1
        out[f"net_{k}"] = (1 + total * (1 - rate_now)) ** (252 / n) - 1
        p_tot = float(ppf.iloc[-1] / ppf.iloc[-1 - n] - 1) if len(ppf) > n else np.nan
        t_tot = (float(tufe.iloc[-1] / tufe.iloc[-1 - n] - 1)
                 if tufe is not None and len(tufe) > n and pd.notna(tufe.iloc[-1 - n]) else np.nan)
        bench[k] = {
            "ppf": (1 + p_tot) ** (252 / n) - 1,
            "ppf_net": (1 + p_tot * (1 - ppf_rate)) ** (252 / n) - 1,
            "tufe": (1 + t_tot) ** (252 / n) - 1 if pd.notna(t_tot) else np.nan,
        }

    last2 = px.iloc[-RISK_DAYS - 1:]
    rets = last2.pct_change(fill_method=None).iloc[1:]
    ppf_r = ppf.iloc[-RISK_DAYS - 1:].pct_change().iloc[1:]
    out["sharpe"] = rets.sub(ppf_r, axis=0).mean() / rets.std() * np.sqrt(252)
    out["mdd"] = (last2 / last2.cummax() - 1).min()
    out["vol"] = rets.iloc[-252:].std() * np.sqrt(252)

    # 12 aylık dönemlerde PPF'yi geçme oranı (aylık kaydırmalı, son 2 yıl)
    wins, cnt = pd.Series(0.0, index=px.columns), pd.Series(0.0, index=px.columns)
    for k in range(13):
        e = len(px) - 1 - k * 21
        s = e - 252
        if s < 0:
            break
        fr = px.iloc[e] / px.iloc[s] - 1
        br = ppf.iloc[e] / ppf.iloc[s] - 1
        ok = fr.notna()
        wins += ((fr > br) & ok).astype(float)
        cnt += ok.astype(float)
    out["win"] = wins / cnt.replace(0, np.nan)

    # Sıçrama ölçüleri
    blocks = last2.iloc[::-21][::-1]
    mlog = np.log(blocks / blocks.shift(1)).iloc[1:]
    total_log = mlog.sum()
    out["spike_share"] = (mlog.max() / total_log).where(total_log > 0)
    q = np.log(last2.iloc[::-63][::-1])
    q = (q - q.shift(1)).iloc[1:]
    prev = q.iloc[:-1]
    out["recent_z"] = (q.iloc[-1] - prev.mean()) / prev.std().replace(0, np.nan)
    out["max_day"] = rets.iloc[-252:].abs().max()
    # Trend (zaman serisi momentumu): 200 günlük ortalamaya uzaklık ve 6 aylık PPF üstü getiri
    out["sma_gap"] = px.iloc[-1] / px.iloc[-200:].mean() - 1 if len(px) >= 200 else np.nan
    if len(px) > 126:
        out["mom6x"] = (px.iloc[-1] / px.iloc[-127] - 1) - float(ppf.iloc[-1] / ppf.iloc[-127] - 1)
    else:
        out["mom6x"] = np.nan
    out.attrs["bench"] = bench
    out.attrs["windows"] = windows
    return out


def _spike_reason(r: pd.Series, max_1y: float) -> str | None:
    if r["spike_share"] > SPIKE_SHARE:
        return f"2 yıllık getirinin %{r['spike_share'] * 100:.0f}'i tek aydan"
    if r["recent_z"] > SPIKE_Z:
        return f"son 3 ay kendi geçmişine göre aşırı (z={r['recent_z']:.1f})"
    if r["max_day"] > SPIKE_DAY:
        return f"son 1 yılda tek günde %{r['max_day'] * 100:.0f} hareket"
    if r["cagr_1y"] > max_1y:
        return f"1 yıllık getiri %{r['cagr_1y'] * 100:.0f}: aşırı yükseliş"
    return None


def _beats(m: pd.DataFrame, rule: str) -> pd.Series:
    b = m.attrs["bench"]
    wins = m.attrs.get("windows", list(RET_WINDOWS))  # ölçülebilen pencereler
    if rule == "ppf_all":
        return np.logical_and.reduce([m[f"net_{k}"] > b[k]["ppf_net"] for k in wins])
    if rule == "ppf_near":  # PPF'ye yakın: her pencerede en fazla PPF_TOLERANCE altında
        return np.logical_and.reduce([m[f"net_{k}"] > b[k]["ppf_net"] - PPF_TOLERANCE for k in wins])
    if rule == "ppf_3y":
        longest = wins[-1]
        tufe_ok = [m[f"net_{k}"] > b[k]["tufe"] for k in ("1y", "2y") if k in wins and pd.notna(b[k]["tufe"])]
        return np.logical_and.reduce([m[f"net_{longest}"] > b[longest]["ppf_net"], *tufe_ok])
    tufe_ok = [m[f"net_{k}"] > b[k]["tufe"] for k in wins if pd.notna(b[k]["tufe"])]
    if rule == "tufe_2of3" and tufe_ok:
        return sum(x.astype(int) for x in tufe_ok) >= (2 if len(tufe_ok) >= 3 else (len(tufe_ok) + 1) // 2)
    return np.logical_and.reduce(tufe_ok) if tufe_ok else pd.Series(True, index=m.index)


def _pct(s: pd.Series, higher=True) -> pd.Series:
    return s.rank(pct=True, ascending=higher) * 100


def _score(m: pd.DataFrame, w: dict) -> pd.Series:
    wins = m.attrs.get("windows", list(RET_WINDOWS))
    tw = sum(wt for k, (_, wt) in RET_WINDOWS.items() if k in wins) or 1.0
    ret = sum(_pct(m[f"net_{k}"]).fillna(50) * wt for k, (_, wt) in RET_WINDOWS.items() if k in wins) / tw
    parts = {
        "ret": ret,
        "win": _pct(m["win"]).fillna(50),
        "sharpe": _pct(m["sharpe"]).fillna(50),
        "mdd": _pct(m["mdd"]).fillna(50),
        "quant": _pct(m["quant"]).fillna(50),
        "inv": _pct(np.log(m["investors"].clip(lower=1))).fillna(50),
        "fee": _pct(m["fee"], higher=False).fillna(50),
    }
    if not CATEGORY_SCORE_SHIFT or "category" not in m:
        return sum(parts[k] * w[k] for k in w) / sum(w.values())
    W = pd.DataFrame([_cat_weights(w, c) for c in m["category"]], index=m.index).fillna(0.0)
    return sum(parts[k] * W[k] for k in W.columns if k in parts) / W.sum(axis=1)


def _round_weights(raw: pd.Series, caps: pd.Series | None = None) -> pd.Series:
    """Ağırlıkları %5-üst sınır aralığına sıkıştırıp 5'in katlarına yuvarlar. caps: fon başına üst sınır."""
    caps = (caps if caps is not None else pd.Series(MAX_W, index=raw.index)).reindex(raw.index).fillna(MAX_W)
    if caps.sum() < 1 - 1e-9:  # sınırlarla %100'e ulaşılamıyorsa genel sınıra dön
        caps = pd.Series(MAX_W, index=raw.index)
        if caps.sum() < 1:
            caps[:] = 1.0
    w = raw / raw.sum()
    for _ in range(50):
        w = w.clip(lower=MIN_W).clip(upper=caps)
        excess = 1 - w.sum()
        free = w < caps - 1e-12
        if abs(excess) < 1e-9 or not free.any():
            break
        w[free] += excess * w[free] / w[free].sum()
    units = int(round(1 / STEP))
    cap_u = np.floor(caps * units + 1e-9).astype(int)
    base = np.minimum(np.floor(w * units).astype(int).clip(lower=1), cap_u)
    rest = units - base.sum()
    order = (w * units - np.floor(w * units)).sort_values(ascending=False).index
    while rest > 0:
        moved = False
        for c in order:
            if rest <= 0:
                break
            if base[c] < cap_u[c]:
                base[c] += 1
                rest -= 1
                moved = True
        if not moved:
            break
    while rest < 0:
        c = base.idxmax()
        base[c] -= 1
        rest += 1
    return base * STEP


def allowed(scores: pd.DataFrame, funds: pd.DataFrame, keep=()) -> set[str]:
    """O günkü not ve uyarı şartını geçen fonlar. keep boşsa alım şartı; KEEP adlarıyla eldeki fonu tutma şartı."""
    ok = scores["grade"].isin(OK_GRADES)
    hard = scores["p_anomaly"].fillna(0) > 0       # getiri anomalisi ve kurucu riski her zaman elenir
    if "founder_risk" in scores:
        hard |= scores["founder_risk"].fillna(False).astype(bool)
    soft = pd.Series(False, index=scores.index)
    for col in RELATIVE_FLAGS:
        if col in scores:
            soft |= scores[col].fillna(False).astype(bool)
    same = pd.Series(False, index=scores.index)    # göreli notu ve uyarısı satış nedeni sayılmayan fonlar
    if "ppf" in keep:
        same |= funds["category"].reindex(scores.index) == CASH_CATEGORY
    if "sleeve" in keep:
        same |= pd.Series([c in funds.index and sleeve_of(c, funds) is not None for c in scores.index], index=scores.index)
    if "flags" in keep:
        soft &= False
    return set(scores.index[~hard & (ok | (same & scores["grade"].isin(("C", "D")))) & (~soft | same)])


def subset(m: pd.DataFrame, codes: set) -> pd.DataFrame:
    """Aday tablosunun `codes` içindeki satırları (kıyas bilgisi korunur)."""
    if m.empty:
        return m
    out = m[m.index.isin(codes)]
    if out.empty:
        return pd.DataFrame()
    out.attrs = dict(m.attrs)
    return out


def universe(price: pd.DataFrame, panel: dict, funds: pd.DataFrame, ppf: pd.Series, tufe: pd.Series | None,
             i: int, scores: pd.DataFrame | None, keep=(), blocked: set | frozenset = frozenset()) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """i. gün (dahil) bilinen veriyle tüm profillerin ortak aday tablosu.

    keep: tutma kurallarıyla genişletilmiş tablo istenirse KEEP adları (run, alım tablosunu bundan subset ile ayırır).
    blocked: o gün uyarılı kurucular (kapatılan şirket, erken uyarı); fonları hiç alınmaz ve tutulmaz. O gün listede olan
    hariç tutulan kurucular (EXCLUDED_FOUNDERS) her zaman eklenir."""
    blocked = set(blocked) | excluded_founders_at(price.index[i])
    px_all = price.iloc[: i + 1]
    size, inv = panel["size"].iloc[i], panel["investors"].iloc[i]
    public = ~(funds["qualified"].fillna(0).astype(bool) | funds["private"].fillna(False))
    public = set(funds.index[public])
    hist = px_all.iloc[-min(MIN_HISTORY, len(px_all) - 1) - 1]  # erken dönemde verinin başı
    recent = px_all.iloc[-10:]
    fresh = recent.notna().any() & (recent.max() != recent.min())
    grades = scores["grade"] if scores is not None else pd.Series(dtype=object)
    ok = allowed(scores, funds, keep) if scores is not None else None
    elig = [c for c in px_all.columns
            if c in public and pd.notna(hist.get(c)) and pd.notna(px_all[c].iloc[-1]) and fresh.get(c, False)
            and size.get(c, 0) >= MIN_AUM and inv.get(c, 0) >= MIN_INVESTORS
            and founders.clean(funds["founder"].get(c)) not in blocked
            and (ok is None or c in ok)]
    if not elig:
        return pd.DataFrame(), None
    px = px_all[elig].ffill()
    m = _metrics(px, ppf.iloc[: i + 1], tufe.iloc[: i + 1] if tufe is not None else None, funds["stopaj"])
    m["category"] = funds["category"].reindex(m.index)
    m["founder"] = funds["founder"].reindex(m.index)
    m["bank"] = m["founder"].map(is_bank)
    m["fee"] = funds["fee"].reindex(m.index)
    m["stopaj"] = funds["stopaj"].reindex(m.index)
    m["investors"] = inv.reindex(m.index)
    m["aum"] = size.reindex(m.index)
    m["quant"] = scores["score"].reindex(m.index) if scores is not None else np.nan
    m["grade"] = grades.reindex(m.index) if scores is not None else None
    weekly = px.iloc[-253:].iloc[::5].pct_change().iloc[1:]
    return m, weekly


def _gate(m: pd.DataFrame, profile: dict) -> tuple[pd.Series, pd.Series]:
    lo, hi = profile["vol"]
    spike = m.apply(lambda r: _spike_reason(r, profile["max_1y"]), axis=1)
    gate = (m["vol"] > lo) & (m["vol"] <= hi) & (m["mdd"] >= profile["mdd"]) & spike.isna()         & _beats(m, profile["beat"]) & (m["win"].fillna(0) >= profile["win"])
    if profile.get("trend"):  # düşüş trendindeki fon alınmaz (fiyat < 200g ort. ya da 6 ayda PPF gerisinde)
        gate &= (m["sma_gap"].fillna(0) > 0) & (m["mom6x"].fillna(0) > 0)
    return gate, spike


def _cap(bank: bool, profile: dict) -> float:
    """Köklü kurucu dışındaki fonun ağırlık sınırı (yönetici / operasyon riski)."""
    return profile.get("bank_max", MAX_W) if bank else profile.get("nonbank_max", MAX_W)


def _choose(pool: pd.DataFrame, wk: pd.DataFrame, profile: dict, limit: int, taken=(),
            founders=(), cap_room: float = 1.0, enough: int | None = None, against=()) -> list[str]:
    """cap_room: seçilen fonların ağırlık sınırları toplamının ulaşması gereken pay.
    enough: bu kadar fon seçilip sınırlar yettiğinde dur (tamamlama modu).
    against: korelasyon kontrolüne dahil edilecek, başka ayakta seçilmiş fonlar."""
    chosen, per_cat, used = [], {}, set(founders)
    caps = 0.0
    for c in pool.sort_values("score", ascending=False).index:
        if len(chosen) >= limit or (enough is not None and len(chosen) >= enough and caps >= cap_room - 1e-9):
            break
        if c in taken:
            continue
        cat, fd = pool.at[c, "category"], pool.at[c, "founder"]
        if per_cat.get(cat, 0) >= profile["per_cat"]:
            continue
        if isinstance(fd, str) and fd in used:  # aynı portföy şirketinden tek fon
            continue
        max_corr = profile.get("max_corr", MAX_CORR)
        peers = [x for x in (*against, *chosen) if x in wk.columns]
        if peers and max_corr is not None and wk[peers].corrwith(wk[c]).max() > max_corr:
            continue
        if len(chosen) >= profile.get("min_funds", MIN_FUNDS) and caps >= cap_room - 1e-9 and pool.at[c, "score"] < profile["min_score"]:
            break
        chosen.append(c)
        per_cat[cat] = per_cat.get(cat, 0) + 1
        used.add(fd)
        caps += _cap(bool(pool.at[c, "bank"]), profile)
    return chosen


def pick(m: pd.DataFrame, wk: pd.DataFrame | None, profile: dict, prev: list[str] | None = None,
         safe: dict | None = None) -> dict:
    """Bir profilin sepetini aday tablosundan seçer.

    safe: Güvenli profilin sonucu. Dengeli profilde sepetin `safe_share` kadarı
    Güvenli sepetin fonlarına ayrılır; Atak'ta yalnızca fon sayısı 3'ün altında
    kalırsa nakit ayağı olarak kullanılır.
    """
    if m.empty:
        return {"funds": [], "pool": 0}
    gate, spike = _gate(m, profile)
    pool = m[gate].copy()
    pool["score"] = (_score(pool, profile["weights"]) + pool["bank"] * BANK_BONUS) if len(pool) else []
    if prev and len(pool):
        pool.loc[pool.index.isin(prev), "score"] += STAY_BONUS
    if len(pool):
        pool["score"] = pool["score"].clip(upper=100)

    share = profile.get("safe_share", 0.0)
    safe_funds = [f for f in (safe or {}).get("funds", [])][:3] if share > 0 else []
    taken = {f["code"] for f in safe_funds}
    founders = {f.get("founder") for f in safe_funds}
    bank_min = profile.get("bank_min", 0.0)
    legs = {}  # fon -> ayağın sepetteki payı içindeki grup ("bank" / "all")
    if bank_min and len(pool) and pool["bank"].any():
        # Güvenli: sepetin en az bank_min'i köklü kurucuların fonlarında (karşı taraf / yönetici riski)
        compact = bool(profile.get("compact"))
        b_pool = pool[pool["bank"]]
        # compact: köklü payını karşılayacak kadar köklü fon (fazlası alınmaz)
        risky_b = _choose(b_pool, wk, profile, MAX_FUNDS - len(safe_funds), taken=taken, founders=founders,
                          cap_room=bank_min * (1 - share), against=list(taken), enough=1 if compact else None)
        n_pool = pool[~pool["bank"]]
        # compact: diğer fonlar yalnızca köklü fonların sınırlarının dolduramadığı payı alır
        n_room = (max(0.0, (1 - share) - len(risky_b) * _cap(True, profile)) if compact
                  else (1 - bank_min) * (1 - share))
        risky_n = _choose(n_pool, wk, profile, MAX_FUNDS - len(safe_funds) - len(risky_b), taken=taken | set(risky_b),
                          founders=founders | {pool.at[c, "founder"] for c in risky_b},
                          cap_room=n_room, enough=1,
                          against=risky_b + list(taken)) if len(n_pool) and (n_room > 1e-9 or not compact) else []
        min_n = profile.get("min_funds", MIN_FUNDS)
        if compact and len(risky_b) + len(risky_n) < min_n:  # en az fon sayısı: eksik kalanı köklü fonlarla tamamla
            risky_b += _choose(b_pool, wk, profile, min_n - len(risky_b) - len(risky_n), taken=taken | set(risky_b) | set(risky_n),
                               founders=founders | {pool.at[c, "founder"] for c in risky_b + risky_n},
                               cap_room=0.0, against=risky_b + risky_n + list(taken))
        risky = risky_b + risky_n
        legs = {**{c: "bank" for c in risky_b}, **{c: "all" for c in risky_n}}
    else:
        risky = _choose(pool, wk, profile, MAX_FUNDS - len(safe_funds), taken=taken,
                        founders=founders, cap_room=1 - share) if len(pool) else []

    # Güvenli profil 3 fona ulaşamazsa: kapıyı geçemeyen ama düşük oynaklıklı, sıçramasız en iyi fonlar
    if profile.get("fill_low_vol") and len(risky) < MIN_FUNDS:
        extra = m[(m["vol"] <= profile["vol"][1]) & spike.isna() & ~m.index.isin(risky)].copy()
        if len(extra):
            extra["score"] = _score(extra, profile["weights"]) * 0.8 + extra["bank"] * BANK_BONUS
            room = 1 - sum(_cap(bool(pool.at[c, "bank"]), profile) for c in risky)
            for c in _choose(extra, wk, profile, MAX_FUNDS - len(risky), taken=set(risky),
                             founders={pool.at[c, "founder"] for c in risky}, cap_room=room,
                             enough=MIN_FUNDS - len(risky)):
                pool.loc[c] = extra.loc[c]
                risky.append(c)

    cash = []
    if share == 0 and len(risky) < MIN_FUNDS and safe and safe.get("funds"):
        cash = [f["code"] for f in safe["funds"] if f["code"] not in risky][: MIN_FUNDS - len(risky)]

    rows = {c: pool.loc[c].to_dict() for c in risky}
    raw = pd.Series({c: 1.0 / max(rows[c]["vol"], 0.02) for c in risky}, dtype=float)  # ters oynaklık
    if legs and any(v == "all" for v in legs.values()) and any(v == "bank" for v in legs.values()):
        grp = pd.Series(legs)
        b_share = bank_min
        if profile.get("compact"):  # diğer fonlar sınırları kadar, kalan köklü fonlara
            b_share = max(bank_min, 1 - sum(_cap(False, profile) for c in grp.index[grp == "all"]))
        raw = pd.concat([raw[grp == "bank"] / raw[grp == "bank"].sum() * b_share,
                         raw[grp == "all"] / raw[grp == "all"].sum() * (1 - b_share)])
    if safe_funds or cash:
        sf = {f["code"]: f for f in (safe["funds"] if safe else [])}
        legs = safe_funds if safe_funds else [sf[c] for c in cash]
        leg_w = pd.Series({f["code"]: f["w"] for f in legs})
        leg_share = share if safe_funds else 1 - profile.get("min_risky", 0.8)
        if raw.empty:
            leg_share = 1.0
        raw = (raw / raw.sum() * (1 - leg_share)) if not raw.empty else raw
        raw = pd.concat([raw, leg_w / leg_w.sum() * leg_share])
        for f in legs:
            rows[f["code"]] = {**{k: v for k, v in f.items() if k not in ("code", "w")}, "cash": True}
    if raw.empty:
        return {"funds": [], "pool": int(len(pool)), "spiky": spike}
    caps = pd.Series({c: _cap(bool(rows[c].get("bank")), profile) for c in raw.index})
    weights = _round_weights(raw, caps)
    return {
        "funds": [{"code": c, "w": float(weights[c]), **{"cash": False, **rows[c]}}
                  for c in weights.sort_values(ascending=False).index],
        "pool": int(gate.sum()),
        "spiky": spike,
    }


# ---------------------------------------------------------------- yıllık yenileme, dilimler, "tut" kuralı
# Gerçekçi testte (stopaj her satışta, valör; Kas 2023 – Eki 2026) aylık fon değişimi Dengeli ve Atak'ta vergi öncesi
# kazancı aşan stopaj ve valör kaybı yarattı (Dengeli 142, Atak 122 satış). Bu yüzden:
#  * Dengeli sabit dilimlerle kurulur (PPF / altın / yabancı hisse) ve yılda bir yeniden dengelenir; arada yalnızca
#    uygunluğunu kaybeden fon değişir. Testte 12 farklı dengeleme ayının hepsinde aylık seçimden iyi (ortanca %192 / %175).
#  * Atak her ay seçilir ama seçilmiş riskli fon ortak aday havuzunda kaldıkça satılmaz; yılda bir tam yenilenir.
#    Sonuç yenileme ayına çok bağlı ve ayların sırası veri uzadıkça değişiyor (18 Ara 2026: %115 – %225, ortanca %161,
#    Aralık 12 ay içinde 7.); 12 ayın hepsi her çalışmada denenir ve sitede gösterilir (robust.py).
REBALANCE_MONTH = 12   # Aralık sonu kurulum (Ocak başı alış): Dengeli dilimleri ve Atak'ın tam yenilemesi
SLEEVE_LABELS = {"ppf": "Para piyasası (Güvenli sepetinin fonları)", "altın": "Altın", "yabancı": "Yabancı hisse"}


def sleeve_of(code, funds: pd.DataFrame) -> str | None:
    name = str(funds["name"].get(code, "")).upper() if "name" in funds else ""
    cat = funds["category"].get(code)
    if cat == "Kıymetli Madenler" and "ALTIN" in name and "GÜMÜŞ" not in name:
        return "altın"
    if cat == "Hisse Senedi" and "YABANCI" in name:
        return "yabancı"
    return None


def _row(m: pd.DataFrame, c, **extra) -> dict:
    d = m.loc[c].to_dict()
    d.update(extra)
    return d


def _pick_sleeve(m: pd.DataFrame, funds: pd.DataFrame, sleeve: str, how: str):
    """Dilimin fonu: köklü kurucunun ortak havuzdaki fonları arasından en düşük ücretli (eşitse büyük) ya da en büyük."""
    idx = [c for c in m.index if sleeve_of(c, funds) == sleeve and bool(m.at[c, "bank"])]
    if not idx:
        return None
    c = m.loc[idx]
    if how == "fee":
        return c.sort_values(["fee", "aum"], ascending=[True, False]).index[0]
    return c["aum"].idxmax()


def _drift(prev_funds: list[dict], px: pd.DataFrame, i_from: int, i_to: int) -> dict:
    """Önceki dönemin ağırlıklarının bugüne kadarki fiyat hareketiyle aldığı hâl (yalnızca bilinen fiyatlar)."""
    v = {}
    for f in prev_funds:
        c = f["code"]
        p0 = px[c].iloc[i_from] if c in px else np.nan
        p1 = px[c].iloc[i_to] if c in px else np.nan
        v[c] = f["w"] * (float(p1 / p0) if pd.notna(p0) and pd.notna(p1) and p0 > 0 else 1.0)
    s = sum(v.values()) or 1.0
    return {c: x / s for c, x in v.items()}


def _sleeves(m, prof, safe, prev, i, dates, px, funds, held: pd.DataFrame | None = None) -> dict:
    """Dengeli: sabit dilimler, yılda bir (REBALANCE_MONTH) yeniden dengeleme; arada ağırlıklar serbest kalır.

    held: eldeki fonun tutma şartlarını sağlayan fonların tablosu (bkz. KEEP); verilmezse alım tablosu kullanılır."""
    held = m if held is None else held
    if m.empty:
        return {"funds": [], "pool": 0}
    mix, how = prof["sleeves"], prof.get("sleeve_pick", {})
    safe_funds = (safe or {}).get("funds", [])
    out = {}

    def add(c, w, row):
        if c in out:
            out[c][0] += w
        else:
            out[c] = [w, row]

    def add_ppf(wt):
        for f in safe_funds:
            add(f["code"], wt * f["w"], {**{k: v for k, v in f.items() if k not in ("code", "w")}, "sleeve": "ppf", "cash": True})

    def swap_ppf(wt, old):
        """Çıkan para piyasası fonunun payı aynı türden fona geçer (köklü -> köklü, diğer -> diğer). Her satışta yeniden
        60/40 bölünse köklü olmayan fonun payı ay ay büyür (ör. 2024 ilk yarı: hedef %24, ulaşılan %52)."""
        same = [f for f in safe_funds if bool(f.get("bank")) == bool(old.get("bank"))]
        if not same:
            return add_ppf(wt)
        tot = sum(f["w"] for f in same)
        for f in same:
            add(f["code"], wt * f["w"] / tot, {**{k: v for k, v in f.items() if k not in ("code", "w")}, "sleeve": "ppf", "cash": True})

    rebalance = not prev or not prev["funds"] or dates[i].month == REBALANCE_MONTH
    if rebalance:
        add_ppf(mix["ppf"])
        for s in ("altın", "yabancı"):
            c = _pick_sleeve(m, funds, s, how.get(s, "size"))
            if c:
                add(c, mix[s], _row(m, c, score=m.at[c, "quant"], sleeve=s, cash=False))
            else:
                add_ppf(mix[s])
    else:
        rows = {f["code"]: f for f in prev["funds"]}
        for c, wt in _drift(prev["funds"], px, prev["i"] + 1, i).items():
            if c in held.index:  # tutma şartlarını hâlâ sağlıyor
                add(c, wt, {**_row(held, c), "score": rows[c].get("score"), "sleeve": rows[c].get("sleeve"), "cash": rows[c].get("cash", False)})
                continue
            s = rows[c].get("sleeve")
            alt = _pick_sleeve(m, funds, s, how.get(s, "size")) if s in ("altın", "yabancı") else None
            if alt:
                add(alt, wt, _row(m, alt, score=m.at[alt, "quant"], sleeve=s, cash=False))
            else:
                swap_ppf(wt, rows[c])
    pool = sum(1 for c in m.index if sleeve_of(c, funds) and bool(m.at[c, "bank"]))
    fl = [{**row, "code": c, "w": w} for c, (w, row) in out.items()]
    return {"funds": sorted(fl, key=lambda f: -f["w"]), "pool": pool}


def _hold(res: dict, prev, m: pd.DataFrame, i: int, dates) -> dict:
    """Atak: seçilmiş riskli fon tutma şartlarını (m: tutma tablosu, bkz. KEEP) sağladıkça satılmaz; çıkanın yerine yeni
    sepetin fonu girer.
    Az aday çıkan ayda eklenen PPF park fonu (cash) tutulmaz, her ay yeniden değerlendirilir (profil agresif kalsın).
    REBALANCE_MONTH'ta sepet tam yenilenir."""
    if not prev or not prev["funds"] or not res["funds"] or dates[i].month == REBALANCE_MONTH:
        return res
    new = {f["code"]: f for f in res["funds"]}
    rows = {f["code"]: f for f in prev["funds"]}
    keep = {f["code"]: f["w"] for f in prev["funds"] if not f.get("cash") and f["code"] in m.index}
    free = 1 - sum(keep.values())
    adds = [c for c in sorted(new, key=lambda c: (bool(new[c].get("cash")), -new[c]["w"])) if c not in keep]
    if free > 1e-9 and adds:
        aw = {c: new[c]["w"] for c in adds[:max(1, len(prev["funds"]) - len(keep))]}
        s = sum(aw.values())
        keep.update({c: free * w / s for c, w in aw.items()})
    elif free > 1e-9:
        s = sum(keep.values())
        keep = {c: w / s for c, w in keep.items()} if s else {c: f["w"] for c, f in new.items()}
    fl = []
    for c, w in keep.items():
        base = new[c] if c in new else {**_row(m, c), "score": rows[c].get("score"), "cash": rows[c].get("cash", False)}
        fl.append({**{k: v for k, v in base.items() if k not in ("code", "w")}, "code": c, "w": w})
    return {**res, "funds": sorted(fl, key=lambda f: -f["w"])}


def _enforce_bank(res: dict, prof: dict, safe: dict | None) -> dict:
    """Köklü kurucu sınırlarını aday az olsa da uygular: köklü olmayan tek fon en çok nonbank_max, hepsi en çok 1 - bank_min,
    köklü tek fon en çok bank_max. Artan pay önce sepetteki köklü fonların boş yerine, kalmazsa Güvenli sepetinin köklü
    para piyasası fonuna gider (o fon için üst sınır yoktur). Sınırların kendisi PROFILES'ta durur ve değişmez.

    Gerekçe: Atak'ta üç fon seçilince sınırların toplamı %90'dır; _round_weights bu durumda sınırı bütünüyle kaldırıyordu
    ve sınır 37 ayın 17'sinde aşılmıştı. _hold da tutulan fonların payını yeniden denetlemiyordu."""
    fl = res.get("funds") or []
    bank_ppf = [f for f in (safe or {}).get("funds", []) if f.get("bank")]
    if not fl or not bank_ppf:
        return res
    out = {f["code"]: dict(f) for f in fl}
    cap_n, cap_b = _cap(False, prof), _cap(True, prof)
    for f in out.values():
        if not f.get("bank"):
            f["w"] = min(f["w"], cap_n)
        elif not f.get("cash"):
            f["w"] = min(f["w"], cap_b)
    other, limit = sum(f["w"] for f in out.values() if not f.get("bank")), 1 - prof.get("bank_min", 0.0)
    if other > limit + 1e-9:
        for f in out.values():
            if not f.get("bank"):
                f["w"] *= limit / other
    free = 1 - sum(f["w"] for f in out.values())
    while free > 1e-9:
        room = [f for f in out.values() if f.get("bank") and not f.get("cash") and f["w"] < cap_b - 1e-9]
        if not room:
            break
        step = min(free / len(room), min(cap_b - f["w"] for f in room))
        for f in room:
            f["w"] += step
        free -= step * len(room)
    if free > 1e-9:
        b = max(bank_ppf, key=lambda f: f["w"])
        if b["code"] in out:
            out[b["code"]]["w"] += free
        else:
            out[b["code"]] = {**b, "w": free, "cash": True}
    return {**res, "funds": sorted(out.values(), key=lambda f: -f["w"])}


def _published(day, key: str, tables: list[pd.DataFrame], funds: pd.DataFrame, dates: pd.DatetimeIndex) -> dict | None:
    """Yayımlanmış sepet (anchor.py) varsa modelin kullandığı biçimde: {"funds": [...], "entries": {fon: alış günü}}."""
    rows = anchor.published(day, key)
    if not rows:
        return None
    out, entries = [], {}
    for c, w, since, sleeve, cash in rows:
        m = next((t for t in tables if not t.empty and c in t.index), None)
        base = _row(m, c, score=m.at[c, "quant"]) if m is not None else {
            "category": funds["category"].get(c), "founder": funds["founder"].get(c),
            "bank": is_bank(funds["founder"].get(c)), "fee": funds["fee"].get(c), "stopaj": funds["stopaj"].get(c)}
        out.append({**base, "sleeve": sleeve, "cash": cash, "code": c, "w": w / 100})
        entries[c] = min(int(dates.searchsorted(pd.Timestamp(since), side="right")), len(dates) - 1)
    return {"funds": out, "entries": entries}


def _entries(hist_key: list[dict]) -> dict:
    """Sepette kesintisiz duran her fonun ilk alış günü (kurulumun ertesi işlem günü, indeks)."""
    out: dict = {}
    for h in hist_key:
        if h.get("entries"):   # yayımlanmış sepet: alış günleri sitedeki geçmişten
            out = dict(h["entries"])
            continue
        out = {f["code"]: out.get(f["code"], h["i"] + 1) for f in h["funds"]}
    return out


def _tax_aware(res: dict, prev: dict | None, entries: dict, ok: set, i: int, dates, px: pd.DataFrame,
               ppf: pd.Series, stopaj_cur: pd.Series, m: pd.DataFrame, funds: pd.DataFrame) -> tuple[dict, list]:
    """Sepetten çıkarılan ama profile hâlâ uygun (ok) fonu, satış + vergi maliyeti beklenen getiri farkından büyükse
    tutar: yerine girecek fonun (aynı dilim, yoksa aynı köklü/kategori, yoksa aynı köklü olan) ağırlığını alır.
    Döndürür: (yeni sonuç, [(tutulan, yerine girmeyen, maliyet, fayda), ...])."""
    if not TAX_AWARE or not prev or not prev["funds"] or not res["funds"]:
        return res, []
    prev_codes = {f["code"] for f in prev["funds"]}
    new = {f["code"]: f for f in res["funds"]}
    dropped = [f for f in prev["funds"] if f["code"] not in new and not f.get("cash") and f["code"] in ok
               and f["code"] in entries and f["code"] in px]
    added = [f for f in res["funds"] if f["code"] not in prev_codes and not f.get("cash")]
    if not dropped or not added:
        return res, []
    g = float(ppf.iloc[i] / ppf.iloc[max(0, i - 252)] - 1)      # beklenen yıllık getiri ölçüsü: PPF 1Y
    buy_day = dates[min(i + 1, len(dates) - 1)]
    rate_new = tax.rates_at(stopaj_cur, buy_day)
    cagr = m["cagr_1y"] if "cagr_1y" in m else pd.Series(dtype=float)
    out, log = dict(new), []
    for d in sorted(dropped, key=lambda f: -f["w"]):
        c = d["code"]
        pool = [a for a in added if a["code"] in out]
        tiers = ([a for a in pool if d.get("sleeve") and a.get("sleeve") == d.get("sleeve")],
                 [a for a in pool if bool(a.get("bank")) == bool(m.at[c, "bank"]) and a.get("category") == m.at[c, "category"]],
                 [a for a in pool if bool(a.get("bank")) == bool(m.at[c, "bank"])])
        cand = next((t for t in tiers if t), [])
        if not cand:
            continue
        a = max(cand, key=lambda x: x["w"])
        ei = entries[c]
        p0, p1 = px[c].iloc[ei], px[c].iloc[i]
        gain = float(p1 / p0 - 1) if pd.notna(p0) and pd.notna(p1) and p0 > 0 else 0.0
        r_old = tax.rate(stopaj_cur.get(c, np.nan), dates[ei])
        r_new = float(rate_new.get(a["code"], tax.general_rate(buy_day)))
        cost = (r_old * max(gain, 0.0) / (1 + gain) + max(r_new - r_old, 0.0) * g * TAX_HORIZON
                + _valor(c, funds) / 252 * g)
        c_new, c_old = cagr.get(a["code"], np.nan), cagr.get(c, np.nan)
        benefit = TAX_PERSIST * float(c_new - c_old) * TAX_HORIZON if pd.notna(c_new) and pd.notna(c_old) else np.inf
        if benefit >= cost:
            continue
        w = out.pop(a["code"])["w"]
        out[c] = {**_row(m, c), "score": d.get("score"), "sleeve": d.get("sleeve"), "cash": False, "taxKeep": True, "w": w, "code": c}
        log.append((c, a["code"], round(cost * 100, 2), round(benefit * 100, 2)))
    if not log:
        return res, []
    fl = sorted(out.values(), key=lambda f: -f["w"])
    return {**res, "funds": fl}, log


def _int_weights(ws: list[float]) -> list[int]:
    """Ağırlıkları toplamı tam 100 olan tam sayılara çevirir (en büyük kalan yöntemi)."""
    raw = [w * 100 for w in ws]
    base = [int(np.floor(x)) for x in raw]
    for k in sorted(range(len(raw)), key=lambda k: raw[k] - base[k], reverse=True)[: max(0, 100 - sum(base))]:
        base[k] += 1
    return base


def formation_days(dates: pd.DatetimeIndex) -> list[int]:
    """Yeniden kurulum günleri: her PERIOD_MONTHS ayda bir, ayın son işlem günü."""
    return [i for i in scoring.month_ends(dates) if dates[i].month % PERIOD_MONTHS == 0]


def _r(x, nd=2, mult=100):
    return None if x is None or pd.isna(x) else round(float(x) * mult, nd)


def test_panel(conn, funds: pd.DataFrame) -> dict:
    """Geçmiş testin fiyat paneli: her çalışmada aynı günden (TEST_START) başlar, sonu veriyle uzar."""
    panel = scoring.load_panel(conn, start=TEST_START)
    panel["early_warnings"] = founders.early_warnings(panel["price"], funds)
    return panel


def run(panel: dict, funds: pd.DataFrame, scored: pd.DataFrame, bench: pd.DataFrame,
        baskets: list[dict] | None = None) -> dict:
    price = panel["price"]
    dates = price.index
    ppf = bench["ppf"].reindex(dates).ffill()
    tufe = bench["tufe"].reindex(dates).ffill() if "tufe" in bench and bench["tufe"].notna().any() else None
    px = price.ffill()
    scores_at = {b["signal"]: b["scores"] for b in (baskets or []) if "scores" in b}

    # Kıyas: aynı kategorilerin ortancası (fon seçimi katkısını ayırmak için) ve hisse fonu ortancası
    size_p = panel["size"].reindex(columns=px.columns).ffill()
    inv_p = panel["investors"].reindex(columns=px.columns).ffill()
    is_public = ~(funds["qualified"].fillna(0).astype(bool) | funds["private"].fillna(False))
    is_public = is_public.reindex(px.columns).fillna(False)
    cat_all = funds["category"].reindex(px.columns)
    med_cache, dist_cache = {}, {}
    stopaj_cur = funds["stopaj"].reindex(px.columns)

    def fund_dist(a, e):
        """Aynı dönemde (a alış, e son) büyük halka açık fonları alıp tutmanın vergi sonrası toplam getirisi (%)."""
        if (a, e) not in dist_cache:
            r = px.loc[e] / px.loc[a] - 1
            ok = r.notna() & (r.abs() < 20) & is_public & (size_p.loc[a] >= MIN_AUM) & (inv_p.loc[a] >= MIN_INVESTORS)
            dist_cache[(a, e)] = (r * (1 - tax.rates_at(stopaj_cur, a)))[ok] * 100
        return dist_cache[(a, e)]

    def cat_medians(i, a, e):
        if (a, e) not in med_cache:
            r = px.loc[e] / px.loc[a] - 1
            ok = r.notna() & (r.abs() < 3) & is_public & (size_p.iloc[i] >= MIN_AUM) & (inv_p.iloc[i] >= MIN_INVESTORS)
            med_cache[(a, e)] = r[ok].groupby(cat_all[ok]).median().to_dict()
        return med_cache[(a, e)]

    # Her dönem kurulan sepetler (point-in-time), son kurulan = bugünkü sepet
    forms = [i for i in formation_days(dates) if i >= EARLY_HISTORY and i + 1 < len(dates) and (not scores_at or i in scores_at)]
    history = {k: [] for k in PROFILES}
    tax_keeps = {k: [] for k in PROFILES}
    last = {}
    warned = panel.get("early_warnings")
    if warned is None:
        warned = founders.early_warnings(price, funds)
    for i in forms:
        scores = scores_at.get(i)
        blocked = founders.closed_at(dates[i]) | set(warned.get(i, {}))
        wide, wk = universe(price, panel, funds, ppf, tufe, i, scores, keep=KEEP, blocked=blocked)
        m = subset(wide, allowed(scores, funds)) if scores is not None else wide
        held = {k: subset(wide, allowed(scores, funds, p.get("keep", ()))) if scores is not None else wide for k, p in PROFILES.items()}
        safe_pick = None
        for key, prof in PROFILES.items():
            prev_entry = history[key][-1] if history[key] else None
            prev = [f["code"] for f in prev_entry["funds"]] if prev_entry else None
            hm = held[key]
            if prof.get("sleeves"):
                res = _sleeves(m, prof, safe_pick, prev_entry, i, dates, px, funds, held=hm)
                ok = set(hm.index)
            else:
                res = pick(m, wk, prof, prev, safe=safe_pick if key != "guvenli" else None)
                if prof.get("hold"):
                    res = _enforce_bank(_hold(res, prev_entry, hm, i, dates), prof, safe_pick)
                ok = set(hm.index[_gate(hm, prof)[0]]) if not hm.empty else set()
            pub = _published(dates[i], key, [m, hm, wide], funds, dates)
            if pub:
                res, kept = {**res, "funds": pub["funds"]}, []
            else:
                res, kept = _tax_aware(res, prev_entry, _entries(history[key]), ok, i, dates, px, ppf, stopaj_cur, hm, funds)
            tax_keeps[key].extend((dates[i].strftime("%Y-%m-%d"), *k) for k in kept)
            if key == "guvenli":
                safe_pick = res
            history[key].append({"i": i, "funds": res["funds"], "pool": res["pool"], **({"entries": pub["entries"]} if pub else {})})
            last[key] = (res, m)

    def fund_out(f, now_flags, w_int):
        c = f["code"]
        sc = f.get("score")
        return {
            "c": c, "n": funds.at[c, "name"] if c in funds.index else c, "k": f.get("category"),
            "w": w_int, "score": None if sc is None or pd.isna(sc) else round(float(sc), 1), "bank": bool(f.get("bank")),
            "sleeve": f.get("sleeve"),
            "cash": bool(f.get("cash")), "fd": f.get("founder"), "g": f.get("grade"),
            "gNow": scored.at[c, "grade"] if c in scored.index else None,
            "r": {k: _r(f.get(f"cagr_{k}")) for k in RET_WINDOWS},
            "net": {k: _r(f.get(f"net_{k}")) for k in RET_WINDOWS},
            "st": _r(f.get("stopaj"), 1, 1), "fee": _r(f.get("fee"), 2, 1),
            "inv": None if pd.isna(f.get("investors")) else int(f["investors"]),
            "win": _r(f.get("win"), 0), "sharpe": _r(f.get("sharpe"), 2, 1),
            "mdd": _r(f.get("mdd")), "vol": _r(f.get("vol")),
            "warn": now_flags.get(c),
        }

    # Bugün: dönem içindeki uyarılar (sepet değişmez, bilgi verilir)
    flags = {}
    warned_now = set(warned[max(warned)]) if warned else set()
    for c, f in scored.iterrows():
        if (f.get("p_anomaly") or 0) > 0:
            flags[c] = "getiri anomalisi"
        elif f.get("founder_risk"):
            flags[c] = "kurucu riski"
        elif founders.clean(f.get("founder")) in warned_now:
            flags[c] = "kurucu erken uyarısı"
        elif f.get("flag_tail") or f.get("flag_hot"):
            flags[c] = "kuyruk riski / sıcak para"
        elif f.get("grade") in ("C", "D"):
            flags[c] = f"notu {f['grade']} seviyesine düştü"
    for c in {f["code"] for k in history for h in history[k][-1:] for f in h["funds"]}:
        if c not in scored.index:
            flags[c] = "artık skorlanmıyor"

    profiles_out, bench_daily = {}, {}
    for key, prof in PROFILES.items():
        hist = history[key]
        if not hist:
            continue
        cur = hist[-1]
        i0 = cur["i"]
        entry = dates[i0 + 1]
        basket = [fund_out(f, flags, w) for f, w in zip(cur["funds"], _int_weights([f["w"] for f in cur["funds"]]))]
        port = {}
        for k in RET_WINDOWS:
            for field in ("r", "net"):
                vals = [(b["w"], b[field][k]) for b in basket if b[field][k] is not None]
                tw = sum(w for w, _ in vals)
                port[f"{field}_{k}"] = round(sum(w * v for w, v in vals) / tw, 2) if tw else None
        vols = [(b["w"], b["vol"]) for b in basket if b["vol"] is not None]
        port["vol"] = round(sum(w * v for w, v in vols) / 100, 2) if vols else None
        # Dönem başından bugüne sepet getirisi
        if basket:
            w = pd.Series({b["c"]: b["w"] / 100 for b in basket})
            r = (px.iloc[-1][w.index] / px.loc[entry, w.index] - 1).fillna(0)
            since = round(float((r * w).sum()) * 100, 2)
        else:
            since = None
        res, m = last[key]
        spiky = []
        if res.get("spiky") is not None and not m.empty:
            sp = m[res["spiky"].notna() & (m["vol"] <= prof["vol"][1])]
            for c, row in sp.sort_values("net_2y", ascending=False).head(6).iterrows():
                spiky.append({"c": c, "n": funds.at[c, "name"] if c in funds.index else c, "k": row["category"],
                              "r1": _r(row["cagr_1y"]), "why": res["spiky"][c]})

        # Geçmiş performans: her dönem T+1 alış, bir sonraki kuruluma kadar tutuş
        rets, points, items, peer_r, eq_r = [], [], [], [], []
        daily_d, daily_v, lvl_now = [], [], 100.0  # günlük seviye (Portföyüm ve Modeller ve kişisel rapor için)
        for k, h in enumerate(hist):
            a = dates[h["i"] + 1]
            e = dates[hist[k + 1]["i"] + 1] if k + 1 < len(hist) else dates[-1]
            items.append({"date": dates[h["i"]].strftime("%Y-%m-%d"), "pool": h["pool"],
                          "items": [[f["code"], w] for f, w in zip(h["funds"], _int_weights([f["w"] for f in h["funds"]]))]})
            if e <= a:
                continue
            if h["funds"]:
                w = pd.Series({f["code"]: f["w"] for f in h["funds"]})
                r = (px.loc[e, w.index] / px.loc[a, w.index] - 1).clip(-0.95, 5).fillna(0)
                ret = float((r * w).sum())
                path = ((px.loc[a:e, w.index] / px.loc[a, w.index] - 1).clip(-0.95, 5).fillna(0) * w).sum(axis=1)
            else:
                ret = float(ppf.loc[e] / ppf.loc[a] - 1)
                path = ppf.loc[a:e] / ppf.loc[a] - 1
            if not daily_d:
                daily_d.append(a)
                daily_v.append(lvl_now)
            for d_, x_ in path.iloc[1:].items():
                daily_d.append(d_)
                daily_v.append(lvl_now * (1 + float(x_)))
            lvl_now = daily_v[-1]
            if not points:
                points.append(a)
            rets.append(ret)
            points.append(e)
            med = cat_medians(h["i"], a, e)
            p_ret = float(ppf.loc[e] / ppf.loc[a] - 1)
            if h["funds"]:
                cw = pd.Series({f["code"]: f["w"] for f in h["funds"]}).groupby(funds["category"].reindex(w.index)).sum()
                peer_r.append(float(sum(v * med.get(c, p_ret) for c, v in cw.items()) / cw.sum()))
            else:
                peer_r.append(p_ret)
            eq_r.append(med.get("Hisse Senedi", np.nan))
        backtest = {"available": False}
        if len(rets) >= 2:
            rs = pd.Series(rets, index=points[1:])
            lvl = pd.concat([pd.Series([100.0], index=[points[0]]), (1 + rs).cumprod() * 100])
            series, stats = {"model": [round(float(x), 3) for x in lvl.values]}, {}
            ppf_l = ppf.reindex(points)
            ppf_p = (ppf_l / ppf_l.iloc[0] * 100).pct_change().dropna()
            day_idx = pd.DatetimeIndex(daily_d)
            stats["model"] = _stats(lvl, rs, ppf_p, pd.Series(daily_v, index=day_idx))
            for b in ("ppf", "gold", "tufe", "usd"):
                if b not in bench or bench[b].isna().all():
                    continue
                s = bench[view_col(bench, b)].reindex(points).ffill()  # TÜFE: ölçüldüğü aya göre (gösterim)
                s = s / s.iloc[0] * 100
                series[b] = [None if pd.isna(x) else round(float(x), 3) for x in s.values]
                stats[b] = _stats(s, s.pct_change().dropna(), ppf_p if b != "ppf" else None,
                                  bench[view_col(bench, b)].reindex(day_idx).ffill())
            # Kıyaslar: seçilen kategorilerin ortancası ve hisse fonu ortancası (stopaj öncesi)
            for name, rr in (("peer", pd.Series(peer_r, index=points[1:])), ("equity", pd.Series(eq_r, index=points[1:]))):
                if rr.notna().all():
                    lv = pd.concat([pd.Series([100.0], index=[points[0]]), (1 + rr).cumprod() * 100])
                    series[name] = [round(float(x), 3) for x in lv.values]
                    stats[name] = _stats(lv, rr, ppf_p)
            # Gerçekçi test: stopaj (her satışta), valör, işleme kapalı fon; kıyası vergi sonrası PPF
            net = _realistic(hist, dates, px, ppf, funds)
            costs, net_day = None, None
            if len(net["values"]) == len(points):
                lv_net = pd.Series(net["values"], index=points)
                net_day = pd.Series({dates[d]: v for d, v in net["days"].items()}).reindex(day_idx)
                ppf_keep = lambda s: 100 * (1 + (s / s.iloc[0] - 1) * (1 - tax.general_rate(points[0])))
                ppf_net = ppf_keep(ppf_l)
                pn_m = ppf_net.pct_change().dropna()
                series["modelNet"] = [round(float(x), 3) for x in lv_net.values]
                series["ppfNet"] = [round(float(x), 3) for x in ppf_net.values]
                stats["modelNet"] = _stats(lv_net, lv_net.pct_change().dropna(), pn_m, net_day)
                ppf_net_day = ppf_keep(ppf.reindex(day_idx))
                stats["ppfNet"] = _stats(ppf_net, pn_m, None, ppf_net_day)
                if not bench_daily:  # bütün profillerin testi aynı günleri kapsar; kıyaslar bir kez yazılır
                    lines = {"ppfNet": ppf_net_day, **{b: bench[b].reindex(day_idx).ffill() for b in ("ppf", "gold", "usd") if b in stats}}
                    bench_daily = {"dates": [d.strftime("%Y-%m-%d") for d in day_idx],
                                   **{b: [None if pd.isna(x) else round(float(x), 3) for x in s / s.dropna().iloc[0] * 100] for b, s in lines.items()}}
                costs = {"taxPaid": round(net["taxPaid"], 2), "exits": net["exits"], "trims": net["trims"], "locked": net["locked"],
                         "avgLag": round(net["avgLag"], 2)}
            # Bağlam: dolar ve enflasyon bazında sonuç; aynı dönemde fonları alıp tutanlar arasındaki yeri
            context = None
            if "modelNet" in series:
                net_tot = series["modelNet"][-1] / 100 - 1
                dist = fund_dist(points[0], points[-1])
                context = {"from": points[0].strftime("%Y-%m-%d"), "to": points[-1].strftime("%Y-%m-%d"), "net": round(net_tot * 100, 2)}
                for b in ("usd", "tufe"):
                    if series.get(b) and series[b][0] and series[b][-1]:
                        context["usdBased" if b == "usd" else "real"] = round(((1 + net_tot) / (series[b][-1] / series[b][0]) - 1) * 100, 2)
                if len(dist) >= 20:
                    context.update({"fundPct": round(float((dist < net_tot * 100).mean() * 100), 1), "fundN": int(len(dist)),
                                    "fundMedian": round(float(dist.median()), 1), "fundP90": round(float(dist.quantile(0.9)), 1),
                                    "fundMax": round(float(dist.max()), 1)})
            backtest = {"available": True, "dates": [d.strftime("%Y-%m-%d") for d in points],
                        "series": series, "stats": stats, "costs": costs, "context": context,
                        "daily": {"dates": [d.strftime("%Y-%m-%d") for d in daily_d], "model": [round(float(x), 3) for x in daily_v],
                                  **({"net": [round(float(x), 3) for x in net_day]} if net_day is not None else {})}}

        bm = m.attrs.get("bench", {}) if not m.empty else {}
        if prof.get("sleeves"):
            policy = {"type": "sleeves", "month": REBALANCE_MONTH,
                      "sleeves": [{"key": k, "label": SLEEVE_LABELS.get(k, k), "w": round(v * 100)} for k, v in prof["sleeves"].items()],
                      "pick": prof.get("sleeve_pick", {})}
        elif prof.get("hold"):
            policy = {"type": "hold", "month": REBALANCE_MONTH}
        else:
            policy = {"type": "monthly"}
        if policy["type"] != "monthly":
            lf = dates[forms[-1]]
            y = lf.year if lf.month < REBALANCE_MONTH else lf.year + 1
            policy["nextFull"] = (pd.Timestamp(year=y, month=REBALANCE_MONTH, day=1) + pd.offsets.BMonthEnd(0)).strftime("%Y-%m-%d")
        profiles_out[key] = {
            "label": prof["label"], "policy": policy,
            "formed": dates[i0].strftime("%Y-%m-%d"),
            "entry": entry.strftime("%Y-%m-%d"),
            "basket": basket, "portfolio": port, "sinceEntry": since, "pool": cur["pool"],
            "bench": {k: {"ppf": _r(v["ppf"]), "ppfNet": _r(v["ppf_net"]), "tufe": _r(v["tufe"])} for k, v in bm.items()},
            "spiky": spiky, "history": items, "backtest": backtest,
            "taxKeeps": [{"date": d, "kept": c, "skipped": a, "cost": co, "benefit": None if not np.isfinite(b) else b}
                         for d, c, a, co, b in tax_keeps[key]],
            "rules": {"vol": prof["vol"], "mdd": prof["mdd"], "beat": prof["beat"], "win": prof["win"],
                      "maxCorr": prof.get("max_corr", MAX_CORR),
                      "bankMin": prof.get("bank_min"), "bankMax": prof.get("bank_max", MAX_W),
                      "nonbankMax": prof.get("nonbank_max", MAX_W), "compact": bool(prof.get("compact")),
                      "trend": bool(prof.get("trend")),
                      "max1y": prof["max_1y"], "perCat": prof["per_cat"], "weights": prof["weights"]},
        }

    nxt = None
    if forms:
        last_form = dates[forms[-1]]
        y, mth = last_form.year, last_form.month + PERIOD_MONTHS
        if mth > 12:
            y, mth = y + 1, mth - 12
        nxt = (pd.Timestamp(year=y, month=mth, day=1) + pd.offsets.BMonthEnd(0)).strftime("%Y-%m-%d")
    return {
        "asOf": dates[-1].strftime("%Y-%m-%d"),
        "nextRebalance": nxt,
        "candidates": int(len(last["guvenli"][1])) if "guvenli" in last else 0,
        "profiles": profiles_out,
        "benchDaily": bench_daily,  # günlük kıyaslar (en büyük düşüş için)
        "rules": {
            "testStart": TEST_START,
            "minFunds": MIN_FUNDS, "maxFunds": MAX_FUNDS, "minHistoryDays": MIN_HISTORY,
            "minAum": MIN_AUM, "minInvestors": MIN_INVESTORS, "okGrades": OK_GRADES, "maxCorr": MAX_CORR,
            "minW": MIN_W, "maxW": MAX_W, "spikeShare": SPIKE_SHARE, "spikeZ": SPIKE_Z, "spikeDay": SPIKE_DAY,
            "change": anchor.CHANGE,
            "periodMonths": PERIOD_MONTHS, "bankBonus": BANK_BONUS, "stayBonus": STAY_BONUS,
            "taxAware": {"on": TAX_AWARE, "persist": TAX_PERSIST, "horizon": TAX_HORIZON},
            "ppfStopaj": PPF_STOPAJ, "stopajSchedule": tax.schedule_text(), "banks": sorted(BANK_FOUNDERS),
            "excludedFounders": [{"name": k, "why": x["why"], "since": x["since"], "funds": int((funds["founder"].map(founders.clean) == k).sum())}
                                 for k, x in EXCLUDED_FOUNDERS.items()],
            "retWindows": {k: w for k, (_, w) in RET_WINDOWS.items()},
            "valor": {**VALOR_DAYS, "diğer": VALOR_DEFAULT, "yabancı / döviz": VALOR_FOREIGN}, "lockDays": LOCK_DAYS,
            "categoryShift": {c: [[s, sh, list(d)] for s, sh, d in r] for c, r in CATEGORY_SCORE_SHIFT.items()},
        },
    }

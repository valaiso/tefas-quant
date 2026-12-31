"""TEFAS Quant ayarları: veri saklama, puanlama ağırlıkları ve cezalar."""

# ------------------------------------------------------------------ veri
# Saklanan geçmiş (yıl). Tüm metrikler ve skorlar bu pencereden hesaplanır.
HISTORY_YEARS = 5
# Veri güveninde "geçmiş uzunluğu" bu kadar yılda tam puan alır (saklama süresinden bağımsız)
CONFIDENCE_FULL_YEARS = 3
# Budama sırasında pencerenin başına eklenen tampon (3Y getirisi için 756.
# işlem gününden önceki fiyat da gerekir).
RETENTION_BUFFER_DAYS = 20
# Artımlı güncellemede geriye dönük tekrar çekilen gün (TEFAS geç düzeltmeleri).
OVERLAP_DAYS = 7
# Resmî kategori eşlemesi ve FVT ücret/stopaj bilgisi bu kadar günde bir yenilenir.
CATEGORY_REFRESH_DAYS = 7
FVT_REFRESH_DAYS = 7

# ------------------------------------------------------------- evren
# Skorlanacak fon için gereken en az işlem günü.
MIN_HISTORY_DAYS = 60
# Son fiyatı evrenin son gününden bu kadar takvim günü eski olan fonlar
# (askıya alınmış / tasfiyedeki / kapanmış) skorlanmaz.
STALE_PRICE_DAYS = 7
# Hatalı görünen fiyat (scoring.hold_suspect_prices): pay adedi değişmeden bir günde bu katı aşan fiyat, son JUMP_PEAK_DAYS işlem
# gününün en yükseğini de JUMP_BACK kat geçiyorsa beklemeye alınır. Eski düzeye dönmezse JUMP_CONFIRM_DAYS işlem günü sonra gerçek sayılır.
JUMP_RATIO, JUMP_BACK = 2.0, 1.5
JUMP_SHARE_RANGE = (0.7, 1.3)
JUMP_PEAK_DAYS, JUMP_CONFIRM_DAYS = 60, 10
# Boş fon kaydı (scoring.drop_empty_days): dolaşımdaki pay 0'dan büyük ama en fazla bu kadarsa o günün fiyatı yer tutucudur.
EMPTY_FUND_SHARES = 1.0
# Göreli notlama ve anomali için kategoride gereken en az fon.
MIN_CATEGORY_SIZE = 5

# ------------------------------------------------------------- skor (model v2)
# v2, 3 yıllık TEFAS verisinde point-in-time test edildi (2024-10 – 2026-07,
# 22 ay, kategori içi rank IC, 3 aylık ileri getiri, T+2 giriş): v1 0,243 ->
# v2 0,273. Bütün alt metrikler kategori içi yüzdeliğe çevrilir.
MODEL_VERSION = "v2"

# Nihai kalite skoru ağırlıkları (toplam 1.0)
COMPONENT_WEIGHTS = {
    "performance": 0.40,
    "risk": 0.30,
    "cost": 0.15,
    "investor": 0.10,
    "portfolio": 0.05,
}

# Performans: işlem günü penceresi -> ağırlık. Testte 6A ve 1Y getiri en güçlü
# öngörücüydü; 2A ve 3Y ek bilgi katmadı (3Y yalnızca gösterilir).
PERFORMANCE_WINDOWS = {
    "1a": (21, 0.10),
    "3a": (63, 0.20),
    "6a": (126, 0.35),
    "1y": (252, 0.35),
}
# Ekranda gösterilen getiri dönemleri (skora girmeyenler dahil)
DISPLAY_WINDOWS = {"1a": 21, "2a": 42, "3a": 63, "6a": 126, "1y": 252, "3y": 756, "5y": 1240}  # 5Y: 5 yıllık veri penceresi ~1250 işlem günü

# Risk (son 252 işlem günü): metrik -> (ağırlık, yüksek değer iyi mi)
RISK_METRICS = {
    "sharpe": (0.40, True),
    "mdd": (0.30, False),      # maksimum düşüş: düşük iyi
    "sortino": (0.20, True),
    "smoothness": (0.10, False),  # günlük getiri otokorelasyonu: pürüzsüz fiyat şüpheli
}
RISK_WINDOW_DAYS = 252

# Yatırımcı & akış: testte zayıf öngörücü (akış geçmiş getiriyi kovalıyor),
# bu yüzden düşük ağırlık; büyük çıkışlar ayrıca ceza olarak işlenir.
INVESTOR_METRICS = {
    "aum_growth_1m": 0.50,   # 1 aylık büyüklük değişimi
    "flow_3m_ratio": 0.50,   # 3 aylık net akış / büyüklük
}

# Risksiz faiz: None ise para piyasası fonlarının günlük medyan getirisi
# (zamanla değişen, TLREF'e yakın) kullanılır. Sabit vermek için ör. 0.40.
# Sitede yazan yıllık oran günlük getirilerin bileşiğidir (scoring.annual_risk_free); sabit oran olduğu gibi yazılır.
RISK_FREE_RATE = None
RISK_FREE_FALLBACK = 0.40

# ------------------------------------------------------------- cezalar
# Kategori içi 1Y getiri anomalisi: robust z = (r - medyan) / IQR.
# Pürüzsüz ama kategorisinin çok üstünde getiri yazan fonlar (ör. Eylül 2026
# Tera Portföy fonları) risk metriklerinde "kusursuz" göründüğü için eklendi.
ANOMALY_Z_THRESHOLD = 3.0
ANOMALY_PENALTY_PER_Z = 2.0
ANOMALY_MAX_PENALTY = 15.0

# Yatırımcı sayısı cezası (üst sınır: yatırımcı < eşik -> puan)
INVESTOR_PENALTIES = [(100, 15), (500, 10), (1000, 5)]

# Net nakit çıkışı / büyüklük oranı (%) -> ceza puanı (ham skorun yarısı düşülür)
OUTFLOW_PENALTIES = [(-30, 8), (-20, 5), (-10, 3), (-5, 1)]

# "relative": notlar kategori içi dağılımla verilir (Morningstar benzeri
# %10 / %22.5 / %35 / %22.5 / %10). "absolute": sabit eşikler (85/75/65/55).
RATING_MODE = "relative"

# ------------------------------------------------------------- GÜÇLÜ AL
# A+ / GÜÇLÜ AL yalnızca şu şartların hepsini sağlayan fonlara verilir; diğer
# kategori üst %10 fonları A / AL olur. Backtest (Ara 2023 – Eyl 2026, nitelikli
# fonlar hariç): ayda ~60 yerine ~24 fon, 6A'da kategori medyanını geçme %63 ->
# %70, 1Y'de %65 -> %72, 1 yılda %20'den fazla kaybettiren A+ oranı %0,25 -> %0.
STRONG_BUY = {
    "top_percentile": 95,     # kategori içi yüzdelik > 95 (üst %5)
    "min_history_days": 252,  # en az 1 yıllık fiyat geçmişi
    "min_investors": 1000,
    "min_aum": 100e6,         # en az 100 mn ₺ büyüklük
    "streak_months": 2,       # önceki 2 ay sonunda da A veya A+
}

# ------------------------------------------------------------- kurucu riski
# Bir portföy şirketinin halka açık fonlarının en az %30'u (en az 3 fon)
# işleme kapalı / çökmüş / fiyatı durmuşsa, şirketin kalan fonları işaretlenir,
# ceza alır ve notu İZLE'nin (B) üstüne çıkamaz. Ekim 2026'da Tera, Pardus,
# A1 Capital, Hedef, Atlas ve Bulls fonları grup halinde durdu; aynı kurucunun
# işlem gören fonları da sıçrama (spillover) riski taşır.
FOUNDER_RISK = {"min_share": 0.30, "min_funds": 3, "penalty": 10.0, "max_grade": "B"}

# SPK'nın 17 Eylül 2026'da fonlarını tasfiye etme kararı aldığı portföy şirketleri. Yukarıdaki kural son 63 işlem gününe
# baktığı için bu şirketlerin uyarısı Ocak 2027'de kendiliğinden silinecekti; burada süresiz tutulur. Aynı ceza uygulanır, fonları
# modellere girmez ve notları karar gününden (since) başlayarak D / UZAK DUR olur: not kategori içi sıraya dayandığı için %99 değer
# kaybetmiş bir fon bile B ya da C alabiliyordu. Bir şirketi listeden çıkarmak elle verilen bir karardır.
CLOSED_FOUNDER_GRADE = "D"
_CLOSED = {"since": "2026-09-17", "why": "SPK 17.09.2026'da bu şirketin fonları için tasfiye kararı aldı"}
CLOSED_FOUNDERS = {name: _CLOSED for name in (
    "TERA PORTFÖY", "PUSULA PORTFÖY", "HEDEF PORTFÖY", "ATLAS PORTFÖY", "A1 CAPİTAL PORTFÖY", "PARDUS PORTFÖY",
    "BULLS PORTFÖY")}

# Kurucu erken uyarısı (founders.py): en az min_funds fonu olan ve köklü olmayan bir kurucunun fonlarının en az
# min_share'i, 1 yıllık getiride kategori ortancasını hem `spreads` yayılma (ortanca mutlak sapma) hem `excess` kadar
# aştıysa kurucu `months` ay uyarı alır. Uyarılı kurucunun fonu modellere girmez; notu değişmez.
FOUNDER_WARNING = {"min_funds": 5, "min_share": 0.15, "spreads": 5.0, "excess": 0.30, "months": 12}

# Notun kazananı göstermediği kategoriler: A+ / A alan fonlar 12 ay sonra kategori ortancasını yaklaşık yarı yarıya geçti
# (backtest.grade_check). Sıralama ve fon sayfalarında bu not düşülür; ölçüm her çalışmada yenilenir.
# Değişken 23 Aralık 2026'da eklendi (A+ / A %52,9; testin iki yarısında da %55'in altında). Aynı gün ölçülüp eklenmeyenler:
# Fon Sepeti %60,1 (not bilgi taşıyor); Katılım %54,3 (sınırda; 3 ve 6 aylık sürede %58).
WEAK_GRADE_CATEGORIES = ("Hisse Senedi", "Karma", "Değişken")
WEAK_GRADE_MAX_HIT = 55.0   # iyi notluların geçme oranı (%) bunun üstüne çıkarsa not artık bilgi taşıyordur, uyarı gösterilmez

# Önerilemeyen fonlar: notu en fazla B / İZLE (AL ve GÜÇLÜ AL verilmez).
#  - Nitelikli yatırımcı / serbest fonlar: standart fonlardaki çeşitlendirme sınırları (bir ihraççıya en fazla
#    %10, %5'i aşanların toplamı en fazla %40; III-52.1 m.17) bu fonlarda uygulanmayabilir; portföy 1-2 hisseye
#    yoğunlaşabilir (ör. BS1, Ekim 2026). TEFAS hisse bazında dağılım vermediği için yoğunlaşma ölçülemez.
#  - 1 yıldan kısa geçmişli fonlar: kısa geçmişte yüksek getiri tek bir sıçramadan gelebilir.
RECOMMEND_CAPS = {"min_history_days": 252, "qualified": True, "max_grade": "B"}

# Hisse yoğunlaşması (KAP Portföy Dağılım Raporu, fon portföy değerine göre %): tek bir hisse max_single'ı ya da
# en büyük 3 hisse top3'ü aşarsa not en fazla B. Standart fonlarda yasal sınır tek ihraççı %10, %5'i aşanların
# toplamı %40 (III-52.1 m.17); eşikler bunun belirgin üstünde, fiyat hareketiyle oluşan küçük aşımları cezalandırmaz.
# Rapor en fazla max_age_days eski olmalı (serbest fonlar haftalık, diğerleri aylık yayımlar).
CONCENTRATION = {"max_single": 20.0, "top3": 45.0, "max_age_days": 75, "min_coverage": 0.9, "max_grade": "B"}

# ------------------------------------------------------------- risk bayrakları
# Point-in-time test (Eki 2024 – Eyl 2026, 24 ay, ~28 bin fon-ay gözlemi):
# * Son 3 ayda tepeden kategorisinden 10 puandan fazla düşüş: sonraki 1 yılda
#   kategoriye göre ~−4 puan, 1 yılda >%20 kaybettirme oranı ~5 kat -> küçük ceza.
# * Kuyruk riski (son 1 yılın en kötü %5 günlerinin ortalaması kategorinin en
#   kötü %10'unda): büyük kayıp oranı ~5 kat -> GÜÇLÜ AL engeli.
# * Sıcak para (1 ayda büyüklüğün %30'undan fazla net giriş): büyük kayıp oranı
#   ~3 kat -> GÜÇLÜ AL engeli.
# * Yoğunlaşma (yatırımcı azalırken para girişi, ör. TMG): sonraki getiriyi
#   düşürmedi -> ceza yok, yalnızca bilgi notu.
RISK_FLAGS = {
    "drawdown_rel_points": 10.0,   # son 3 ay tepeden düşüş, kategori medyanı + bu kadar puan
    "drawdown_penalty": 3.0,
    "tail_quantile": 0.10,         # CVaR %5 kategorinin en kötü %10'u
    "hot_money_flow_pct": 30.0,    # 1 aylık net giriş / büyüklük
    "concentration_investor_pct": -2.0,  # bilgi notu: 1A yatırımcı değişimi bunun altında
    "concentration_flow_pct": 5.0,       # ... ve 1A net giriş bunun üstünde
}

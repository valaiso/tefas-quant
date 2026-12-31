# TEFAS Quant

TEFAS yatırım fonlarını (~1.170) ve BES emeklilik fonlarını (~400) her iş günü kendi kurallarıyla kategori içinde
puanlayan (A+…D), model portföyler kurup geçmiş testlerini çalıştıran statik bir analiz sitesi.
Yayın: https://valaiso.github.io/tefas-quant/ (GitHub Pages). Sunucu yok; bütün iş GitHub Actions'ta.

## Yapı

| Yol | Ne |
|---|---|
| `quant/` | Python veri hattı: `fetch`/`tefas` (TEFAS API), `kap` (KAP PDF'leri), `benchmarks` (dolar, altın, S&P 500, TÜFE, PPF), `scoring`, `backtest`, `model` (Güvenli/Dengeli/Atak), `robust`, `bes`, `simulation`, `report`, `tax`, `founders`, `anchor` (yayımlanmış sepetler: kural değişikliği tek başına satış çıkarmasın), `categorize`, `export` |
| `quant/config.py` | Puan ağırlıkları, pencereler, cezalar, A+ şartları. **Dikkat:** model/BES ayarlarının bir kısmı `model.py`, `bes.py`, `scoring.py` içinde sabit olarak duruyor |
| `scripts/update.py` | Günlük hattın tamamı: çek → skorla → `dist/` üret (sırası dosyanın içinde) |
| `scripts/` | `validate_site` (yayın öncesi veri denetimi), `check_fresh` (yeni kapanış var mı), `backup_db` (yedek/geri yükleme), `cpi_ready`, `send_report`, `portfolio_pdf` (sayfası taşarsa Actions uyarısı yazar), `market_yields`, `bes_notify` (BES yenileme e-postası + telefon bildirimi), `mail_template` (iki e-postanın ortak şablonu) |
| `.github/workflows/` | `update.yml` (günlük derleme ve yayın), `backup.yml` (haftalık yedek), `monthly-report.yml` (aylık rapor e-postası), `bes-bildirim.yml` (her yayından sonra: yeni BES yenilemesi varsa bir kez e-posta + Web Push) |
| `index.html`, `assets/`, `sw.js`, `manifest.webmanifest` | Site kaynakları (vanilla JS, build adımı yok) |
| `tests/` | `unittest`, ağa ve gerçek veritabanına çıkmaz |
| `data/`, `dist/` | **gitignore'da.** Veritabanı ve üretilen site |

## Komutlar

```
python -m unittest discover -s tests          # tüm testler (CI'daki komut), ~45 sn (çoğu test_no_lookahead); tek dosya: python -m unittest tests.test_scoring_core
python scripts/update.py --skip-fetch         # veri çekmeden skorla + dist/ üret (data/tefas.sqlite gerekir)
python scripts/validate_site.py --out dist    # üretilen sitenin veri denetimi
python -m http.server 8765 --directory dist   # dist/'i yerelde aç (.claude/launch.json: tefas-dist)
python scripts/backup_db.py restore --db data/tefas.sqlite   # en yeni yedeği indir (gh girişi gerekir)
```

CI ayrıca her JS dosyasını `.mjs` olarak kopyalayıp `node --check` ile sözdizimini denetler.

## Nereye bakmalı

| İş | Dosya |
|---|---|
| Fon puanı, ceza, not sınırı | `quant/config.py` (ağırlıklar), `quant/scoring.py`: `compute_metrics` → `*_score` → `score_funds` → `apply_strong_buy` |
| Pay bölünmesi, kâr payı, hatalı ve yer tutucu fiyat | `scoring.py`: `adjust_splits`, `adjust_distributions`, `hold_suspect_prices`, `drop_empty_days` (hepsi `load_panel` içinde, yani her hesaptan önce) |
| Güvenli / Dengeli / Atak sepeti | `quant/model.py`: `universe` → `_gate` → `pick`; vergi `_tax_aware`, köklü kurucu sınırı `_enforce_bank`, test `run` ve `_realistic`, testin sabit başlangıcı `TEST_START` / `test_panel` |
| A+ testi ve simülasyonu | `quant/backtest.py`: `run`; `quant/simulation.py`: `run` (aynı kategori kıyası, vergi ve valör sonrası çizgiler), kategori yargısı `_edge` |
| BES modelleri | `quant/bes.py`: `model_run`, `_pick`, `_trend` |
| Puanlama testleri, geleceğe bakış denetimi | `tests/test_scoring_core.py` (elle hesaplanan ölçüler, not ve ceza sınırları), `tests/test_no_lookahead.py` (gelecek değişince geçmiş not, sepet ve sonuçlar değişmemeli) |
| Yayını durduran denetim | `scripts/validate_site.py` (`errors` durdurur, `warnings` yalnızca gösterilir) |
| Sayfa → dosya | `app.js`'teki `VIEWS`. Adı farklı olanlar: genel → `overview`, siralama → `ranking`, fon → `fund`, karsilastir → `compare`, hisse → `stocks`, simulasyon → `simulation`, metodoloji → `method`, portfoykarsilastir ve portfoyrapor → `personal`, rapor → `report`, modelrapor → `modelreport`, besrapor → `besreport` |

`style.css` (~105 KB), `model.py`, `personal.js`, `model.js` ve `bes.js` büyüktür: baştan sona okuma, fonksiyon ya da `/* ---- bölüm */` adıyla ara.

## Kritik kurallar

- **`main`'e push = canlı yayın.** `update.yml`, `index.html`, `assets/`, `quant/`, `scripts/`, `tests/`, `requirements.txt`
  değişince push'ta derleyip GitHub Pages'e yayınlar. Değişiklikleri dalda yap; main'e yalnızca kullanıcı isteyince.
- **Yereldeki `data/` ve `dist/` eski olabilir.** Üretim veritabanı yalnızca Actions önbelleğinde ve herkese açık
  `veri-yedek` sürümünde (release) durur. Güncel durum için canlı siteye bak ya da `backup_db.py restore` kullan.
- **Fiyat arşivinin başı yeniden çekilemez.** TEFAS 5 yıldan eskiyi vermiyor, `model.TEST_START` ise daha eski: o günler yalnızca depoda ve
  yedeklerde. Eski fiyatları silen kod yazma (`--full` da silmez, üstüne yazar). Arşivi kısalmış depo önbelleğe kaydedilmez
  (`backup_db.py check`), `--force` ile bile yedeklenmez, testin başı kayarsa yayın durur. Yedek listesi okunamazsa iş hata verir; yalnızca
  sürüm gerçekten yoksa baştan kurulur. Hiç yedeksiz bir kurulumda (ör. fork) yayın için `TEST_START` bilerek ileri alınmalıdır.
- **`export.build(out_dir)` çıktı klasörünü önce siler** (`shutil.rmtree`). `--out` olarak asla depo kökünü verme.
- **Geleceğe bakış yok.** Backtest, model ve BES testleri her tarihte yalnızca o güne kadarki veriyi kullanmalı
  (point-in-time). Yeni bir kural eklerken bunun geçmişe nasıl uygulandığını açıkça düşün; sitedeki kural metinleri
  "kurallar X tarihinde değişti" notlarıyla bunu kullanıcıya söylüyor. Elle girilen kurucu listeleri (`config.CLOSED_FOUNDERS`,
  `model.EXCLUDED_FOUNDERS`) `since` günüyle yazılır ve daha önceki aylara uygulanmaz. `tests/test_no_lookahead.py` bunu denetler. Bilinen küçük
  sızıntılar orada `expectedFailure` olarak durur (`load_panel`: yılda 4'ten sık kâr payı kuralı, bekletilen fiyatın onayı);
  biri düzeltilince "unexpected success" çıkar, işareti kaldır.
- **Para akışı `panel["flow_price"]` ile hesaplanır**, `panel["price"]` ile değil: `price` getiri için kâr payı ve yapısal kırılmada geriye
  doğru ölçeklenir, `flow_price` yalnızca pay bölünmesi ve birleşmesinde (büyüklük aynı kalır; büyüklük de çökerse yapısal kırılmadır).
- **Site metinleri veriyle tutarlı olmalı.** `tests/test_site.py`, `index.html` menüsünü ve `app.js`'teki `VIEWS`
  nesnesini regex ile okur (`const VIEWS = {` … `\n};`, her satır `  ad: { … },`). Bu biçimi koru. Model kural metinleri
  `assets/js/views/model.js`'te; Python tarafındaki kural değişince metni de güncelle.
- **Fonları kapatılan kurucu** (`config.CLOSED_FOUNDERS`): `since` gününden başlayarak fonlarının notu D (`scoring.score_funds`, `closed_flag`);
  puan ve sıra değişmez. Listede olmayıp fonlarının %30'u duran kurucuda (`scoring.founder_risk`) not sınırı B'dir.
- **Hatalı görünen fiyat bekletilir** (`hold_suspect_prices`, `config.JUMP_*`): pay adedi belirgin değişmeden bir günde iki katını aşan fiyat
  10 işlem günü hesaba girmez; eski düzeyine dönerse o günler atlanır, dönmezse gerçek sayılır. Fon kaydında `sp`, `meta.json`'da `suspects`.
- **Boş fonun fiyatı sayılmaz** (`drop_empty_days`, `config.EMPTY_FUND_SHARES`): pay adedi 0'dan büyük ve en fazla 1 olan günün fiyatı yer tutucudur,
  satır `load_panel`'de atlanır. Pay adedi tam 0 olan satır kalır (fiyat doğru, pay eksik).
- Bağımlılıklar `requirements.txt`'te sabit (pandas, numpy, pypdfium2). Ağ çağrıları `urllib` ile yapılıyor.

## Veri hattı (scripts/update.py)

1. `fetch.update`: TEFAS'tan yeni günler (YAT, EMK), eski geçmişi süre bütçesiyle doldurma, kategoriler, FVT (ücret/stopaj).
2. `kap.update` / `kap.update_ter`: KAP Portföy Dağılım Raporları (hata siteyi durdurmaz).
3. `scoring.run` → `export.build` (`funds.json`, `history/`, `categories.json`, `meta.json`, site dosyaları).
4. `backtest.run` → `backtest.json`, `changes.json`; `benchmarks.collect` → `benchmarks.json`; `simulation.json`.
5. `model.run` + `robust.attach` → `model.json`; `bes.run` + `bes.model_run` → `bes.json`, `bes_model.json`. Bütün geçmiş testler
   (A+ testi, simülasyon, fon ve BES modelleri) sabit günden (`model.TEST_START`) başlayan paneli (`model.test_panel`) ve kıyasları kullanır; yalnızca sıralama ve skorlar son 5 yıllık penceredir.
6. `report.build` → `model_report.json`.

SQLite şeması `quant/db.py`'de (`prices`, `funds`, `scores`, `bes_prices`, `bes_funds`, `meta`, …); KAP tabloları
`kap.py` içinde oluşturulur. `funds.json` kısa anahtarlar kullanır (`c`, `n`, `k`, `s`, `g`, `sig`…): anlamları için
`quant/export.py` içindeki `_fund_record`'a bak.

## Frontend

- Native ES modülleri, framework ve paketleyici yok. Giriş `assets/js/app.js`: `VIEWS` haritası, hash yönlendirme
  (`#/görünüm/arg?param`), global `store` (meta, funds, byCode, categories, `history(code)`, `benchmarks()`).
- Her görünüm `assets/js/views/*.js` içinde `render(el, route, store)` dışa aktarır.
  - Yalnızca kendisine verilen `el`'e yazar (her render'a yeni bir kap verilir).
  - `store.history(code)` ağ hatasında hata verir (saklanmaz, sonraki açılış yeniden dener): görünüm yakalar, sayfayı bırakıp yalnızca
    grafik alanına kısa mesaj yazar (`portfolio.js` → `HISTORY_ERROR`). `store.benchmarks()` hatada null döner.
  - `await` sonrasında `el.isConnected` false ise kullanıcı başka sayfaya geçmiştir: global bir şeye (başlık vb.) dokunmadan dön.
- Grafikler kendi SVG kodu (`assets/js/chart.js`); harici grafik kütüphanesi yok.
- Önbellek kırma: `export._version_assets` JS/CSS'i `dist/v/<sha1>/assets/` altına kopyalar ve `index.html`'i yeniden yazar.
- **Rapor ailesi (lacivert-altın, kurumsal ve sade).** İki ayrı stil vardır, birbirine karıştırma:
  - Model Raporu: `modelreport.js` + `style.css` içindeki `.rp-formal`. Tasarımı sahibinin isteğiyle değişmez (yazı tipi ortaktır).
  - Fon Akış ve Kişisel Portföy raporları: ortak parçalar `views/bulten.js` (antet, KPI, tablo, çubuk, çizgi grafik), stil `.rp-bulten`.
    Her `.rp-page` tam bir A4'tür ve taşanı **gizler**: içerik değişince altbilgiye kalan boşluğu ölç (`pageGap`), gözle bakma.
    `fitPages` uzun içerikte grafiği kısaltır, sonra aralıkları daraltır; yazıyı küçültmez. Renkler sabittir, site temasından etkilenmez.
  - Baskıda sayfa sabit A4'tür; **ekranda içerik sığmazsa sayfa uzar** (`.rp-page { overflow: clip }`). Rapor düzeni değişince 375, 780, 901, 960,
    1024 ve 1200 px genişlikte hem yatay taşmayı hem sayfanın altından kesilmeyi ölç: kenar çubuğu 901 px'te açılır, en dar sayfa oradadır.
  - Üç raporun yazı tipi **Noto Sans** (sahibinin seçimi): `assets/fonts/*.woff2`, `style.css`'teki `--rp-font`. Baskı ve ölçüm
    `util.js` → `loadReportFont()`'u bekler; beklemeyen yeni bir baskı yolu PDF'i yedek yazı tipiyle (Arial) çıkarabilir.
    E-postalar web fontu kullanamaz: `mail_template.py` `'Segoe UI', Arial` ile basar.
- Temalar: Grafit (varsayılan), Mavi (açık/koyu), Yeşil, Mor; `assets/css/themes.css` + `assets/js/theme.js`.
- Kişisel portföy (`personal.js`, `portfolio*.js`) ve bildirimler (`push.js`) kardeş proje **Analiz**'in Supabase
  projesini kullanır. Koddaki Supabase anahtarı herkese açık türdendir; veri koruması Analiz'deki RLS'e bağlıdır.

## Dış bağımlılıklar ve secret'lar

- Kaynaklar: TEFAS (belgesiz JSON API), KAP, FVT (resmi değil, Actions'tan çoğu zaman erişilemez; yedek:
  `quant/fund_info.json`), Yahoo chart API, TCMB EVDS (yoksa Analiz sitesindeki TÜFE serisi).
- Analiz projesi: TÜFE yedeği, Supabase ve iş akışlarını tetikleyen dış zamanlayıcı.
- Secret adları: `EVDS_API_KEY`, `MAIL_USER`, `MAIL_APP_PASSWORD`, `MAIL_TO`, `SUPABASE_SERVICE_ROLE_KEY`, `PORTFOLIO_USER_ID`,
  `VAPID_PRIVATE_KEY` (Web Push; Analiz'deki anahtarın aynısı).
- Telefon bildirimleri: abonelikler Analiz Supabase'inde `push_subscriptions` (`subscription.app == "tefas-quant"`).
  Aylık rapor bildirimlerini Analiz deposundaki `tq-report-push.yml` gönderir; BES yenileme bildirimini bu depodaki
  `bes-bildirim.yml` gönderir: gönderildi işareti e-postadan hemen sonra yazılır, bildirim hatası çalışmayı kırmızı bitirir ama
  e-postayı yineletmez. Gösterimi `sw.js` yapar (`{title, body, tag, url}`).

## Sık karşılaşılan durumlar

- **Yerelde `validate_site.py` üç TÜFE hatası verir** (seri 2023-12-08'de başlıyor; Dengeli ve Atak 3Y kıyası eksik). `EVDS_API_KEY` yalnızca
  Actions'ta olduğu için yedek kısa seri kullanılır; kod hatası değildir. Bunların dışındaki her hata gerçektir.
- **"Fiyat arşivi eksik / eksilmiş" hatası:** Actions önbelleğindeki `tefas-quant-db-…` kayıtlarını sil (`bes-bildirim-…` kalsın), günlük işi
  yeniden çalıştır: depo son yedekten kurulur.
- **Actions'ta "Veri denetimi" adımı düşerse** yeni sürüm yayınlanmaz, eski site yerinde kalır. Neden dış veri olabilir (TÜFE, TEFAS); hata metni
  yalnızca GitHub'a girişle görünür. Geçici bir sorunsa "Re-run failed jobs" yeter. Akşam turu, site o günün fiyatını zaten gösteriyorsa derlemez.
- Bir yayın 13–48 dk sürebilir ve sıraya girer. Bittiğini canlı `index.html`'deki `v/<sha1>` yolunun değişmesinden anla.
- `#/portfoyrapor` Analiz hesabıyla giriş ister. Denerken kullanıcının kayıtlarını değiştirme, tutarlarını yazma.
- Uygulama içi tarayıcı bölmesi canlı sitede `sw.js` kaydedemez; normal Chrome'da kaydolur. Sitenin hatası değildir.

## Üslup

- Kod yorumları ve arayüz metinleri Türkçe; tanımlayıcılar çoğunlukla İngilizce.
- Commit mesajları İngilizce, kullanıcıya görünen değişikliği anlatan tek cümle(ler).
- Kullanıcıyla Türkçe konuş.

## Bu notu güncel tut

Dosya yapısı, bir kural ya da komut değişince aynı işte bu dosyayı da düzelt. Not ile kod uyuşmazsa koda güven ve notu düzelt.
Buraya günlük rakam, puan ya da sepet yazma: çabuk eskir.

import { esc, num, pct, tone, dateTR, codeChip, gradeBadge, withSuffix } from "../util.js";
import { lineChart } from "../chart.js";
import { startIndex, windowed, windowStats, statRow, dailyDrawdown } from "./simulation.js";
import { portfolioSeries } from "./personal.js";

const COLORS = {
  modelNet: "var(--brand-3)", model: "var(--brand-3)", ppfNet: "var(--c6)", ppf: "var(--c6)",
  peer: "var(--c5)", equity: "var(--c8)", gold: "var(--c7, #ca8a04)", tufe: "var(--c2)", usd: "var(--c4)",
};
const LABELS = {
  ppfNet: "PPF (vergi sonrası, test boyunca tutulsa)", ppf: "PPF ortalaması (vergi öncesi)",
  peer: "Seçilen kategorilerin ortancası", equity: "Hisse fonu ortancası", gold: "Gram altın", tufe: "TÜFE", usd: "Dolar/TL",
};
// Grafikte ve tabloda sıra; vergi öncesi PPF, altın ve dolar başta gizli (açıklamadan açılır)
const SERIES_ORDER = ["modelNet", "model", "ppfNet", "ppf", "peer", "equity", "gold", "tufe", "usd"];
// Profiller karşılaştırılabilsin diye başta yalnızca üç profilin vergi sonrası çizgisi, vergi sonrası PPF ve TÜFE açık;
// diğerleri açıklamadan açılır.
const HIDDEN_AT_START = ["model", "ppf", "peer", "equity", "gold", "usd"];
const PROFILE_COLORS = { guvenli: "var(--p-safe)", dengeli: "var(--p-mid)", atak: "var(--p-risk)" };
const OTHER_PREFIX = "other:";
const DASHED = new Set(["model", "ppf"]);
const seriesName = (k, p) => k === "modelNet" ? `${p.label} model (vergi ve valör sonrası)` : k === "model" ? `${p.label} model (vergi öncesi)` : LABELS[k] || k;
const SLICE = Array.from({ length: 10 }, (_, i) => `var(--s${i + 1})`);  // sepet dilimleri; renkler temadan gelir
const PERIODS = [["3a", "3A", 3], ["6a", "6A", 6], ["1y", "1Y", 12], ["2y", "2Y", 24], ["3y", "3Y", 36], ["5y", "5Y", 60], ["all", "Tümü", null]];
const ORDER = ["guvenli", "dengeli", "atak"];
const TONE = { guvenli: "safe", dengeli: "mid", atak: "risk" };
const BLURB = {
  guvenli: "Para piyasası ve kısa vadeli borçlanma ağırlıklı; sepetin en az %60'ı köklü kurucuların (devlet / büyük özel banka) fonlarında. Amaç PPF'ye yakın getiriyi en düşük dalgalanma ve yönetici riskiyle almak.",
  dengeli: "Sabit dilimler: %60 para piyasası (Güvenli sepetinin fonları), %20 altın, %20 yabancı hisse. Yılda bir (Aralık sonu) yeniden dengelenir; arada fon yalnızca ciddi bir sorun çıkarsa değişir, ağırlıklar fiyatla serbestçe değişir. Az satış, az stopaj.",
  atak: "Hisse, altın, teknoloji gibi oynak fonlar; sıçramaya dayalı ve aşırı yükselmiş fonlar alınmaz. Seçilen fon ciddi bir sorun çıkmadıkça ya da notu C / D'ye düşmedikçe satılmaz, sepet yılda bir (Aralık sonu) tam yenilenir. Kısa vadede değer kaybı yaşanabilir.",
};
const BEAT = {
  ppf_all: "1Y, 2Y ve 3Y'nin hepsinde PPF'yi geçmiş",
  ppf_near: "1Y, 2Y ve 3Y'nin hepsinde PPF'ye yakın (en fazla 2 puan altında)",
  ppf_3y: "3Y'de PPF'yi, 1Y ve 2Y'de TÜFE'yi geçmiş",
  tufe_all: "1Y, 2Y ve 3Y'nin hepsinde TÜFE'yi geçmiş (reel getiri pozitif)",
  tufe_2of3: "1Y, 2Y ve 3Y'nin en az ikisinde TÜFE'yi geçmiş (reel getiri pozitif)",
};
const GLOSSARY = [
  ["PPF ortalaması", "Tüm para piyasası fonlarının eşit ağırlıklı günlük getiri endeksi. Faize yakın, en düşük riskli kıyas olarak kullanılır."],
  ["TÜFE", "Tüketici fiyat endeksi (enflasyon). TÜFE'yi geçen getiri reel olarak pozitiftir; veri TCMB EVDS'ten gelir. Grafikte her ayın enflasyonu o aya yayılır; henüz açıklanmamış ay son açıklanan aylık oranla tahmin edilir."],
  ["Stopaj / vergi sonrası (net) getiri", "Fon kazancından kesilen vergi. Oran payın alış tarihine göre belirlenir: 30.04.2024'e kadar alınan pay %0, sonra kademeli %7,5 – %15, 09.07.2025'ten beri %17,5; hisse yoğun fonlarda her zaman %0. Aynı fondan farklı tarihlerde alınan paylar ilk giren ilk çıkar (FIFO) sırasıyla satılır. Net getiri, kazancın stopaj düşüldükten sonraki yıllık karşılığıdır."],
  ["Yıllık bileşik getiri (1Y / 2Y / 3Y)", "Dönem boyunca elde edilen toplam getirinin yıllığa çevrilmiş hâli; 2Y ve 3Y'de her yıl aynı oranda kazanılmış gibi gösterir."],
  ["Oynaklık", "Günlük getirilerin standart sapmasının yıllığa çevrilmiş hâli (son 1 yıl). Ne kadar yüksekse fiyat o kadar dalgalıdır; profilleri bu ayırır."],
  ["Azami düşüş", "Son 2 yılda fonun bir zirveden sonraki en büyük değer kaybı. Kötü senaryoda ne kadar kaybettirebileceğini gösterir."],
  ["Sharpe oranı", "PPF'nin üzerindeki fazla getirinin oynaklığa oranı (2 yıl). Alınan her birim risk başına ne kadar fazla getiri kazanıldığını ölçer."],
  ["İstikrar (PPF'yi geçen 12A)", "Son 2 yılda aylık kaydırılan 12 aylık dönemlerin yüzde kaçında fonun PPF'yi geçtiği. Yüksekse getiri tek bir döneme bağlı değildir."],
  ["TEFAS Quant notu / skoru", "Fonun kendi kategorisi içinde performans, risk, maliyet, yatırımcı ve büyüklük ölçülerinden aldığı 0-100 puan ve buna göre verilen A+…D notu."],
  ["Getiri anomalisi", "1 yıllık getirinin kategori ortancasından, kategorideki olağan yayılmanın 3 katından fazla sapması. Benzer fonlardan çok farklı kazanç olağandışı risk ya da fiyatlama işaretidir; skordan ceza keser."],
  ["Kuyruk riski", "En kötü %5'lik günlerin ortalama kaybı (CVaR) kategorinin en kötü %10'u içindeyse konur. Sert düşüş günlerinde ortalamadan çok kaybettiren fonlar."],
  ["Sıcak para", "Son 1 ayda fona giren net para, ay başındaki büyüklüğün %30'undan fazlaysa konur. Hızlı gelen para hızlı da çıkabilir; fiyat ve fon yapısını bozabilir."],
  ["Kurucu riski", "Bir portföy şirketinin halka açık fonlarının en az %30'u (en az 3 fon) çökmüş, işleme kapanmış, alım-satımı donmuş ya da fiyatı durmuşsa o şirketin tüm fonları işaretlenir; skordan ceza keser ve not en fazla B olur. SPK'nın fonlarını kapattığı şirketlerde bu uyarı süresizdir ve not D (UZAK DUR) olur."],
  ["Kurucu erken uyarısı", "Köklü olmayan bir şirketin fonlarının belirgin bir bölümü 1 yılda kendi kategorisinin çok üstünde getiri yazdıysa konur ve 12 ay sürer. Notu değiştirmez; şirketin fonları o sürede modele alınmaz. Tek krizle sınandığı için kanıtı zayıftır."],
  ["Köklü kurucu", "Devlet bankaları ve büyük özel bankaların portföy şirketleri. Öncelik puanı alır ve sepetlerin belirli bir payını oluşturmak zorundadır."],
  ["Hariç tutulan kurucu", "Yönetici riski nedeniyle (ör. grup hisselerini şişiren, çarpanları aşırı fonlar) hiçbir sepete alınmayan portföy şirketi; elle belirlenir."],
  ["Sıçrama filtresi", "Getirinin büyük kısmı tek bir aydan, son 3 aydaki aşırı yükselişten ya da tek günlük büyük hareketten geliyorsa fon alınmaz."],
  ["Korelasyon", "İki fonun haftalık getirilerinin birlikte hareket etme derecesi. 0,85'in üstündeyse aynı fonu iki kez almak gibi olduğundan biri alınmaz."],
  ["Çapa (ÇAPA)", "Güvenli sepetinden gelen para piyasası fonları: Dengeli'nin %60'lık dilimi ve Atak'ta yeterli aday çıkmayan ayda eklenen park fonu."],
  ["Dolar bazında / enflasyondan arındırılmış", "Vergi ve valör sonrası getirinin dolar/TL'ye ve TÜFE'ye göre karşılığı. TL getirisi yüksek görünse de kur ve enflasyon karşısında ne kadar kazanıldığını gösterir."],
  ["Fonlar arasındaki yeri", "Aynı dönemde başta büyük (≥100 mn TL, ≥1.000 yatırımcı) halka açık fonları alıp tutmanın vergi sonrası getirisine göre modelin sırası; ör. %80 = fonların %80'inden iyi."],
  ["Vergi duyarlı geçiş", "Sepetten çıkan fon hâlâ uygunsa, yenisinin beklenen getiri avantajı satışta ödenecek stopajı karşılamadıkça fon değiştirilmez. Eski tarihli payların stopajı daha düşük olabildiği için (30.04.2024'e kadar alınan pay %0) gereksiz satış vergiyi öne çeker."],
  ["Fon seçimi katkısı", "Modelin getirisinin, aynı kategorilerdeki (aynı ağırlıklarla) büyük halka açık fonların ortanca getirisine oranı. Pozitifse model kategorisindeki tipik fondan iyi fon seçmiştir."],
  ["Varlık dağılımı etkisi", "Seçilen kategorilerin ortanca getirisinin PPF'ye oranı. Negatifse o dönemde bu varlık türleri (ör. hisse) PPF'nin gerisinde kalmıştır; fon seçiminden bağımsızdır."],
  ["Ayar aralığı / ileriye doğru test", "Geçmiş test, modelin ayarları bir adım oynatılarak tekrarlanır; çıkan aralık sonucun ne kadar şansa bağlı olduğunu gösterir. İleriye doğru testte ayar her ay yalnızca o güne kadarki veriye bakılarak seçilir (Bailey ve López de Prado, aşırı uyum)."],
  ["Valör", "Fon satışında paranın hesaba geçme süresi (işlem günü). Bu sürede para getiri kazanmaz; geçmiş testte kategoriye göre yaklaşık değer kullanılır."],
  ["Trend kapısı", "Dengeli ve Atak'ta fiyatı 200 günlük ortalamasının altında olan ya da son 6 ayda PPF'nin gerisinde kalan fon sepete alınmaz; düşüş trendindeki fonları dışarıda tutar."],
  ["Nitelikli yatırımcı fonu", "Yalnızca belirli varlık eşiğini aşan yatırımcıların alabildiği (serbest) fonlar; modele alınmaz."],
  ["Havuz", "O profilin tüm kapılarını (oynaklık, düşüş, kıyas, sıçrama, not ve bayraklar) geçen aday fon sayısı."],
  ["T+1 alış / o gün bilinen veri", "Geçmiş testte sepet kurulum günü yalnızca o güne kadar bilinen verilerle seçilir ve ertesi işlem günü fiyatından alınmış sayılır; gelecek bilgisi kullanılmaz."],
];
const state = { profile: "guvenli", period: "all", month: {} };  // kartlardaki toplam da bütün testin sonucudur
let cache = null;

async function load() {
  if (!cache) {
    const r = await fetch(`data/model.json?v=${Date.now().toString(36).slice(0, -3)}`);
    if (!r.ok) throw new Error(`model.json: ${r.status}`);
    cache = await r.json();
  }
  return cache;
}

const nameOf = (store, b) => store.byCode.get(b.c)?.n || b.n;

// Bağlam: aynı dönemde fonları alıp tutanlar arasındaki yeri, dolar ve enflasyon karşılığı (tüm test penceresi)
function contextBox(p) {
  const c = p.backtest.context;
  return `<div class="notice context-box"><b>Bu getiri yüksek mi, düşük mü?</b> Test boyunca (${dateTR(c.from)} – ${dateTR(c.to)}) vergi ve valör sonrası
    <b>${pct(c.net, 1)}</b>. Aynı dönemde başta büyük ${num(c.fundN, 0)} halka açık fonu alıp tutmak vergi sonrası ortanca ${pct(c.fundMedian, 0)} getirdi;
    ilk %10'a girmek için ${pct(c.fundP90, 0)} yetiyordu, en iyi fon ${pct(c.fundMax, 0)}. Model <b>her 100 fondan yaklaşık ${num(c.fundPct, 0)} tanesinden iyi</b>.
    ${c.usdBased != null ? `Dolar bazında ${pct(c.usdBased, 0)}, enflasyondan arındırılmış ${pct(c.real, 0)}.` : ""}
    <span class="dim">Bu dönemde faiz yüksekti: para piyasası fonları hisse fonlarının çok önünde kaldı; TL getirisini dolar ve enflasyonla birlikte okuyun.</span></div>`;
}

// Sağlamlık: aynı test, ayarlar bir adım aşağı / yukarı oynatılarak; ve ayarı her ay geçmişe bakarak seçen ileriye doğru test
function robustBox(p) {
  const r = p.robust, wf = r.walkForward;
  const rows = r.rows.map((x, i) => `<tr class="${i === 0 ? "is-self" : ""}"><td class="left">${esc(x.group)}</td><td class="left">${esc(x.label)}</td>
    ${x.effect === false ? `<td class="dim" colspan="2">bu profili etkilemiyor</td>` : `<td>${pct(x.net, 1)}</td><td class="dim">${pct(x.gross, 1)}</td>`}</tr>`).join("");
  const mo = r.months;
  return `<div class="notice robust-box">
    <b>Bu sonuç ne kadar sağlam?</b> Model elle seçilmiş sayılarla (korelasyon sınırı, en düşük puan, risk sınırları…) çalışır ve bu sayılar aynı
    geçmiş veriye bakılarak seçildi. Her ayar bir adım aşağı ve yukarı oynatılarak, yıllık yenileme ayı ise 12 ayın hepsiyle test tekrarlandı: vergi ve valör sonrası sonuç
    <b>${r.n} ayarla ${pct(r.min, 0)} – ${pct(r.max, 0)}</b> arasında (ortanca ${pct(r.median, 0)}; bugünkü ayar ${pct(r.base, 0)})${r.noEffect ? `;
    bu profili etkilemeyen ${r.noEffect} ayar sayılmadı` : ""}.
    ${mo ? `<br><b>Yenileme ayı tek başına</b> sonucu ${pct(mo.min.net, 0)} (${mo.min.m}) ile ${pct(mo.max.net, 0)} (${mo.max.m}) arasında değiştiriyor;
      bugünkü ay (${mo.now}) ${mo.n} ay içinde ${mo.rank}. sırada, ortanca ${pct(mo.median, 0)}.` : ""}
    ${wf ? `<br><b>İleriye doğru test</b> (${dateTR(wf.from)} – ${dateTR(wf.to)}, ${wf.months} ay): her ay yalnızca o güne kadarki son 12 ayda en iyi sonucu veren
      ayar seçildi ve bir sonraki ay onunla geçirildi: ${pct(wf.total, 1)}; aynı dönemde bugünkü ayar ${pct(wf.base, 1)}. İkisi yakınsa ayarlar geçmişe
      aşırı uydurulmamış demektir.` : ""}
    <details><summary>Ayar ayar sonuçlar</summary>
      <div class="table-wrap"><table class="compact"><thead><tr><th class="left">Ayar</th><th class="left">Değer</th><th>Vergi ve valör sonrası</th><th>Vergi öncesi</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
      <p class="dim">Risk sınırı "dar" / "geniş": Güvenli oynaklık %5 / %7, Dengeli %17,5 / %22,5, Atak %30 / %40 (azami düşüş de aynı oranda).
        Risk sınırları profilin tanımıdır, getiriye göre seçilmez; burada yalnızca sonucun ne kadar hassas olduğu gösterilir.</p>
    </details>
  </div>`;
}

/** Atak: uygun fon azken ya da sepetin bir bölümü para piyasasındayken gösterilen not (kural: model.py pick / _enforce_bank). */
function fewFundsNote(p, m) {
  if (p.policy?.type !== "hold") return "";
  const cash = p.basket.reduce((s, b) => s + (b.cash ? b.w : 0), 0);
  if (!cash && p.pool >= m.rules.minFunds) return "";
  const now = cash
    ? `<b>${cash >= 100 ? "Sepetin tamamı şu an para piyasası fonlarında" : `Sepetin para piyasası payı şu an %${num(cash, 0)}`}.</b>
      ${dateTR(p.formed)} kurulumunda bu payı dolduracak uygun fon çıkmadı. Her ay yeniden bakılır (sonraki ${dateTR(m.nextRebalance)}); uygun fon çıktıkça yerine o alınır.`
    : `<b>${dateTR(p.formed)} kurulumunda alım şartlarını geçen ${p.pool ? `yalnızca ${p.pool} fon vardı` : "fon yoktu"}.</b> Sepet eldeki fonlarla sürüyor.
      ${dateTR(p.policy.nextFull)} tam yenilemesinde de yeterli uygun fon çıkmazsa sepet kısmen ya da tamamen para piyasası fonlarına geçer.`;
  return `<div class="notice warn few-funds">${now}</div>`;
}

/** Kartın kıyas satırı: test başında alınıp hiç satılmayan PPF ortalaması ve modelin ona göre farkı (puan). */
function ppfLine(p) {
  const a = p.backtest.stats?.modelNet?.total, b = p.backtest.stats?.ppfNet?.total;
  if (a == null || b == null) return "";
  const diff = Math.round((a - b) * 10) / 10;
  return `<span class="pc-sub">aynı dönemde PPF ${pct(b, 1)} · model <b class="${tone(diff)}">${diff ? `${num(Math.abs(diff), 1)} puan ${diff > 0 ? "önde" : "geride"}` : "PPF ile aynı"}</b></span>`;
}

function overviewCards(m) {
  return ORDER.filter((k) => m.profiles[k]).map((k) => {
    const p = m.profiles[k];
    const st = p.backtest.available ? (p.backtest.stats.modelNet || p.backtest.stats.model) : null;
    const gross = p.backtest.available && p.backtest.stats.modelNet ? p.backtest.stats.model : null;
    return `<button class="profile-card tone-${TONE[k]}" data-p="${k}" aria-pressed="${k === state.profile}">
      <span class="pc-label">${esc(p.label)}</span>
      <span class="pc-main">${st ? pct(st.total, 1) : "—"}</span>
      <span class="pc-sub">geçmiş test${gross ? `, vergi ve valör sonrası (öncesi ${pct(gross.total, 0)})` : ""} · en büyük düşüş ${st ? pct(st.mdd, 1) : "—"}</span>
      ${ppfLine(p)}
      ${p.robust ? `<span class="pc-sub">ayarlara göre aralık ${pct(p.robust.min, 0)} – ${pct(p.robust.max, 0)}</span>` : ""}
      ${p.backtest.context?.usdBased != null ? `<span class="pc-sub">dolar bazında ${pct(p.backtest.context.usdBased, 0)} · enflasyondan arındırılmış ${pct(p.backtest.context.real, 0)}</span>` : ""}
      <span class="pc-sub">${p.basket.length} fon · dönem başından ${pct(p.sinceEntry, 2)}</span>
    </button>`;
  }).join("");
}

export async function render(app, _route, store) {
  app.innerHTML = `<div class="loading"><div class="spinner"></div><p>Model yükleniyor…</p></div>`;
  const m = await load();
  const R = m.rules;
  const closed = Object.keys(store.meta.founderWarnings?.closed || {});
  const early = Object.keys(store.meta.founderWarnings?.early || {}).filter((x) => !closed.includes(x));  // kapatılanlar ayrı satırda
  const ew = store.meta.config.founderWarning;
  if (!m.profiles[state.profile]) state.profile = ORDER.find((k) => m.profiles[k]);

  app.innerHTML = `
  <section class="method-intro card">
    <h2>Model Portföyler <span class="model-tag">üç profil</span></h2>
    <p>Üç risk profili: <b>Güvenli</b> para piyasası fonlarından 2 fon; <b>Dengeli</b> sabit dilimler (%60 para piyasası, %20 altın, %20 yabancı hisse);
      <b>Atak</b> oynak fonlardan en az 3 fon (yeterli uygun fon çıkmazsa kısmen ya da tamamen para piyasası fonları). Fonlar TEFAS Quant notu ve risk bayrakları temiz, getirisi tek bir sıçramaya dayanmayan fonlar arasından seçilir;
      köklü kurucuların (devlet bankaları ve büyük özel bankaların portföy şirketleri) fonlarına öncelik verilir.</p>
    <p><b>Güncelleme:</b> Güvenli her ayın son işlem gününde yeniden kurulur. Dengeli yılda bir (Aralık sonu) dengelenir; arada fon yalnızca ciddi bir sorun çıkarsa değişir.
      Atak her ay kontrol edilir; seçilen fon ciddi bir sorun çıkmadıkça ya da notu C / D'ye düşmedikçe tutulur, sepet yılda bir (Aralık sonu) tam yenilenir.
      Sonraki aylık kontrol <b>${dateTR(m.nextRebalance)}</b>${m.profiles.dengeli?.policy?.nextFull ? `, sonraki yıllık yenileme <b>${dateTR(m.profiles.dengeli.policy.nextFull)}</b>` : ""}.
      <span class="dim">Geçmiş test sonuçları vergi (stopaj) ve valör sonrasıdır; vergi öncesi değer yanında yazar.</span></p>
    ${R.change ? `<p><b>Kural değişikliği:</b> seçim kuralları ${esc(R.change.label)} değişti. ${dateTR(R.change.from)} sepetleri aynen korundu, yeni kurallar onlardan devam ediyor.
      <span class="dim">Daha eski aylar ve bu aylara ait getiriler bugünkü kurallarla yeniden hesaplandı; o gün yayımlanan sepetlerden farklı olabilir.</span></p>` : ""}
    <p class="dim">Son kurulum: ${dateTR(m.profiles[state.profile].formed)} · Veri: ${dateTR(m.asOf)}</p>
  </section>

  <div class="profile-cards" id="mdlProfiles">${overviewCards(m)}</div>
  <div id="mdlBody"></div>

  <section class="card">
    <div class="card-head"><h2>Tüm profiller için ortak kurallar</h2></div>
    <ol class="rule-list">
      <li><b>Aday havuzu:</b> halka açık (nitelikli/özel değil), en az 3 yıl geçmiş, ≥${num(R.minAum / 1e6, 0)}m TL büyüklük, ≥${num(R.minInvestors, 0)} yatırımcı,
        fiyatı güncel; kurulum günündeki TEFAS Quant notu ${R.okGrades.join(" / ")} (C ve D alınmaz) ve o gün getiri anomalisi, kuyruk riski,
        sıcak para ya da kurucu riski bayrağı yok; kurucusu erken uyarı listesinde değil.</li>
      <li><b>Eldeki fonu satma:</b> almanın şartı ile elde tutmanın şartı farklıdır. Getiri anomalisi, kurucu riski ya da kurucu uyarısı, fiyatın durması,
        büyüklüğün ${num(R.minAum / 1e6, 0)}m TL'nin ya da yatırımcının ${num(R.minInvestors, 0)}'in altına inmesi her profilde satış nedenidir.
        Kategori içi sıralamaya dayanan işaretler ise tek başına satış nedeni sayılmaz: para piyasası fonlarında ve Dengeli'nin altın ve yabancı hisse
        fonlarında C / D notu, kuyruk riski ve sıcak para; Güvenli ve Atak'ın diğer fonlarında kuyruk riski ve sıcak para (bu fonlarda C / D notu satış nedenidir).
        <span class="dim">Neden: birbirine çok benzeyen fonlarda kötü not küçük bir farktan doğar, her satışta ise stopaj ödenir. Bu kural, köklü sınırının
        her ay uygulanması ve Atak'ın enflasyon şartı birlikte, geçmiş testte (Kas 2023 – Eki 2026, %17,5 stopajla) yılda Güvenli'ye 1,1, Dengeli'ye 2,1,
        Atak'a 6,5 puan ekledi; Dengeli ve Atak yine de ortalama para piyasası fonunun gerisinde kaldı.</span></li>
      <li><b>Vergi:</b> fon seçiminde getiriler o gün alınan payın stopajıyla karşılaştırılır (bugün çoğu fonda ve PPF kıyasında %${num(R.ppfStopaj * 100, 1)}, hisse yoğun fonlarda %0).
        Geçmiş testte her pay <b>alış tarihindeki</b> oranla vergilenir${R.stopajSchedule ? ` (${esc(R.stopajSchedule)})` : ""}; aynı fonun farklı tarihli payları ilk giren ilk çıkar (FIFO) sırasıyla satılır.
        Yönetim ücreti fon fiyatına zaten yansır; ayrıca düşük ücret puanda küçük avantaj sağlar.</li>
      <li><b>Sıçrama filtresi:</b> 2 yıllık getirinin %${num(R.spikeShare * 100, 0)}'ından fazlası tek aydan geliyorsa, son 3 ay kendi geçmişine göre aşırıysa
        (z &gt; ${num(R.spikeZ, 1)}), son 1 yılda tek günde ±%${num(R.spikeDay * 100, 0)}'ten büyük hareket varsa ya da 1 yıllık getiri profil sınırını aşıyorsa fon alınmaz.</li>
      <li><b>Puan:</b> vergi sonrası getiri (1Y/2Y/3Y), istikrar (12 aylık dönemlerde PPF'yi geçme oranı), Sharpe (2 yıl), azami düşüş, TEFAS Quant skoru,
        yatırımcı sayısı ve yönetim ücreti; profil ağırlıkları aşağıda. Köklü kurucuya +${num(R.bankBonus, 0)} puan.</li>
      <li><b>Vergi duyarlı geçiş:</b> sepetten çıkan fon profile hâlâ uygunsa, yerine girecek fonun beklenen getiri avantajı
        (1 yıllık getiri farkının %${withSuffix(num((R.taxAware?.persist ?? 0.5) * 100, 0), "possessive")}, ${num(R.taxAware?.horizon ?? 1, 0)} yıl) satışta ödenecek stopajı,
        yeni payın daha yüksek stopaj oranını ve valör kaybını karşılamıyorsa fon değiştirilmez; eski fon yenisinin ağırlığıyla tutulur.
        <span class="dim">Neden: her satışta kazancın stopajı ödenir ve eski tarihli payların oranı daha düşük olabilir (30.04.2024'e kadar alınan pay %0).
        Bu kural önceki +10 süreklilik puanının yerini aldı; testte üç profilde de vergi sonrası getiri aynı ya da daha yüksek çıktı.</span></li>
      <li><b>Çeşitlendirme:</b> aynı portföy şirketinden tek fon; kategori başına sınır; seçilmiş bir fonla haftalık getiri korelasyonu &gt; ${num(R.maxCorr, 2)}
        olan fon alınmaz (Atak'ta ${num(m.profiles.atak?.rules?.maxCorr ?? R.maxCorr, 2)}; Güvenli hariç: düşük oynaklıklı fonlar faizle birlikte hareket eder).</li>
      <li><b>Yönetici riski:</b> Güvenli 2 fonla kurulur: %60 tek köklü fonda, kalan %40 tek diğer fonda. Atak'ın fonlarının en az %50'si köklü kurucularda,
        diğer kurucunun tek fonu en fazla %20. Dengeli'nin altın ve yabancı hisse dilimleri yalnızca köklü kurucuların fonlarından seçilir;
        para piyasası dilimi Güvenli sepetinin fonlarıdır. Sınırlar her ay uygulanır: aday azsa artan pay sepetteki köklü fonlara, onların sınırı da dolarsa
        Güvenli sepetinin köklü para piyasası fonuna gider; Dengeli'de satılan para piyasası fonunun yerine aynı türden (köklü yerine köklü) fon girer.
        <span class="dim">Para piyasası fonları birbirine çok benzer getirir; 5 fona yaymak getiriyi sulandırır, riski azaltmaz.</span> <span class="dim">Neden: Ekim 2026'da Pardus Portföy'ün para piyasası fonu dahil fonları
        tek seferde ~%99 değer kaybetti; kuruluş günü fon temiz görünüyordu.</span></li>
      ${R.excludedFounders?.length ? `<li><b>Hariç tutulan kurucular:</b> ${R.excludedFounders.map((x) => `<b>${esc(x.name)}</b> (${x.funds} fon): ${esc(x.why)}`).join("; ")}.
        Bu kurucuların hiçbir fonu, notu ne olursa olsun hiçbir profile alınmaz. Kural ${R.excludedFounders.map((x) => dateTR(x.since)).join(", ")} tarihinde yazıldı; daha önce kurulan geçmiş sepetlere uygulanmaz.</li>` : ""}
      ${closed.length ? `<li><b>SPK'nın fonlarını kapattığı şirketler:</b> ${closed.map(esc).join(", ")}. Bu şirketlerin fonları hiçbir profile alınmaz; liste süresizdir.</li>` : ""}
      ${ew ? `<li><b>Kurucu erken uyarısı:</b> köklü olmayan ve en az ${ew.min_funds} fonu olan bir şirketin fonlarının en az %${withSuffix(num(ew.min_share * 100, 0), "possessive")} 1 yılda kategorisinin çok üstünde
        getiri yazdıysa şirketin fonları ${ew.months} ay boyunca alınmaz, elde varsa satılır. ${early.length ? `Bugün kapatılanlar dışında uyarılı: ${early.map(esc).join(", ")}.` : "Bugün kapatılanlar dışında uyarılı şirket yok."}
        <span class="dim">Kural 2026 krizinden sonra yazıldı: o krizde kapanan yedi şirketin beşini önceden işaretliyor, ama boşuna uyarı da veriyor. Kanıtı zayıftır.</span></li>` : ""}
      <li><b>Kategoriye göre puan:</b> ölçülerin ağırlığı fonun kategorisine göre kaydırılır: para piyasasında Sharpe ve düşüş yerine getiri ve ücret,
        borçlanmada düşüş yerine getiri, katılımda Sharpe yerine getiri, hisse ve değişkende TEFAS Quant skoru yerine Sharpe ve düşüş, kıymetli madenlerde
        getirinin yarısı yerine ücret. <span class="dim">Neden: kategori içi testte (Haz 2022 – Eki 2026) bu ölçüler o kategoride sonraki getiriyi öngörmedi
        ya da ters çalıştı; skor hisse ve değişkende kazananı seçmiyor, yalnızca kötüleri eliyor (C ve D notlular zaten alınmaz).</span></li>
      <li><b>Ağırlık:</b> ters oynaklık (oynaklığı düşük fon daha çok alır; puan fon seçiminde kullanılır); her fon %${num(R.minW * 100, 0)}–%${num(R.maxW * 100, 0)} (Güvenli'de köklü fon %60, diğer fon %40), 5'in katlarına yuvarlanır.</li>
      <li><b>Köklü kurucular:</b> <span class="dim">${R.banks.map(esc).join(", ")}</span></li>
    </ol>
    <h3 class="glossary-title">Kavramlar</h3>
    <dl class="glossary">
      ${GLOSSARY.map(([t, d]) => `<div><dt>${esc(t)}</dt><dd>${d}</dd></div>`).join("")}
    </dl>
  </section>`;

  let pfData = null, redraw = null;
  portfolioSeries().then((pf) => { pfData = pf; if (pf) redraw?.(); }).catch(() => {});

  const drawProfile = () => {
    const key = state.profile;
    const p = m.profiles[key];
    const basket = p.basket;
    const bt = p.backtest;
    // Geçmiş testin uzunluğu (ay); yalnızca teste sığan dönemlerin düğmesi gösterilir, seçili dönem sığmıyorsa en uzun uygun döneme iner
    const testMonths = bt.available ? (Date.parse(bt.dates[bt.dates.length - 1]) - Date.parse(bt.dates[0])) / (30.44 * 86400000) : 0;
    const periods = PERIODS.filter(([, , mo], i) => i === 0 || mo == null || mo <= testMonths + 1);
    const missing = PERIODS.filter((x) => !periods.includes(x)).map(([, l]) => l);
    if (!periods.some(([k]) => k === state.period)) state.period = periods[periods.length - 1][0];
    const months = p.history.map((h) => h.date);
    if (!state.month[key] || !months.includes(state.month[key])) state.month[key] = months[months.length - 1];

    const bar = basket.map((b, i) => `<span style="width:${b.w}%;background:${SLICE[i % SLICE.length]}" title="${esc(b.c)} %${b.w}">${esc(b.c)} %${b.w}</span>`).join("");
    const warnN = basket.filter((b) => b.warn).length;
    const rows = basket.map((b, i) => `<tr>
        <td class="left"><span class="mdl-swatch" style="background:${SLICE[i % SLICE.length]}"></span>${codeChip(b.c)}
          ${b.bank ? `<span class="bank-tag" title="${esc(b.fd || "")}: köklü kurucu (devlet / büyük özel banka)">KÖKLÜ</span>` : ""}
          ${b.cash ? `<span class="leg-tag" title="Güvenli sepetten gelen çapa fonu">ÇAPA</span>` : ""}
          <span class="fund-name" title="${esc(nameOf(store, b))}">${esc(nameOf(store, b))}</span>${b.warn ? `<span class="warn-tag">⚠ ${esc(b.warn)}</span>` : ""}</td>
        <td class="left dim wrap">${esc(b.k || "—")}</td>
        <td><b class="weight">%${b.w}</b></td>
        <td>${num(b.score, 0)}</td>
        <td>${store.byCode.has(b.c) ? gradeBadge(store.byCode.get(b.c)) : (b.g ? esc(b.g) : "—")}</td>
        <td>${pct(b.net["1y"], 1)}</td><td>${pct(b.net["2y"], 1)}</td><td>${pct(b.net["3y"], 1)}</td>
        <td>%${num(b.st, 1)}</td>
        <td>${b.inv != null ? num(b.inv, 0) : "—"}</td>
        <td>%${num(b.win, 0)}</td>
        <td class="down">${pct(b.mdd, 1)}</td>
        <td>%${num(b.vol, 1)}</td>
      </tr>`).join("");
    const ru = p.rules;
    const W = ru.weights;

    app.querySelector("#mdlBody").innerHTML = `
    <section class="card">
      <div class="card-head"><h2>${esc(p.label)} sepet</h2>
        <span class="sub">${dateTR(p.formed)} kuruldu · ${dateTR(p.entry)} alış · ${p.policy?.type === "sleeves"
          ? `yılda bir dengeleme, sonraki ${dateTR(p.policy.nextFull)} (arada fon yalnızca ciddi bir sorun çıkarsa değişir)`
          : p.policy?.type === "hold" ? `her ay kontrol (${dateTR(m.nextRebalance)}), tam yenileme ${dateTR(p.policy.nextFull)}`
          : `sonraki yenileme ${dateTR(m.nextRebalance)}`}</span></div>
      <p class="dim">${esc(BLURB[key])}</p>
      <div class="kpi-row">
        <div><span>Dönem başından bugüne</span><b class="${(p.sinceEntry ?? 0) >= 0 ? "up" : "down"}">${pct(p.sinceEntry, 2)}</b></div>
        <div><span>3Y yıllık (vergi sonrası)</span><b>${pct(p.portfolio.net_3y, 1)}</b></div>
        <div><span>PPF 3Y yıllık (vergi sonrası)</span><b>${pct(p.bench["3y"]?.ppfNet, 1)}</b></div>
        <div><span>Ağırlıklı oynaklık</span><b>%${num(p.portfolio.vol, 1)}</b></div>
        <div><span>Havuz</span><b>${p.pool} fon</b></div>
      </div>
      ${fewFundsNote(p, m)}
      <div class="weight-bar">${bar}</div>
      <div class="table-wrap"><table class="model-table">
        <thead><tr><th class="left">Fon</th><th class="left">Kategori</th><th>Ağırlık</th><th title="Profil puanı (0-100)">Puan</th><th>Not</th>
          <th title="Vergi (stopaj) sonrası yıllık">1Y net</th><th title="Vergi sonrası yıllık bileşik">2Y net</th><th title="Vergi sonrası yıllık bileşik">3Y net</th>
          <th>Stopaj</th><th>Yatırımcı</th><th title="Son 2 yılda 12 aylık dönemlerin kaçında PPF'yi geçti">PPF'yi geçen 12A</th>
          <th>Maks. düşüş (2Y)</th><th>Oynaklık (1Y)</th></tr></thead>
        <tbody>${rows}</tbody>
        <tfoot>
          <tr class="is-self"><td class="left"><b>Sepet (ağırlıklı)</b></td><td></td><td><b>%100</b></td><td></td><td></td>
            <td><b>${pct(p.portfolio.net_1y, 1)}</b></td><td><b>${pct(p.portfolio.net_2y, 1)}</b></td><td><b>${pct(p.portfolio.net_3y, 1)}</b></td><td colspan="5"></td></tr>
          <tr><td class="left dim">PPF ortalaması (vergi sonrası)</td><td></td><td></td><td></td><td></td>
            <td>${pct(p.bench["1y"]?.ppfNet, 1)}</td><td>${pct(p.bench["2y"]?.ppfNet, 1)}</td><td>${pct(p.bench["3y"]?.ppfNet, 1)}</td><td colspan="5"></td></tr>
          <tr><td class="left dim">TÜFE</td><td></td><td></td><td></td><td></td>
            <td>${pct(p.bench["1y"]?.tufe, 1)}</td><td>${pct(p.bench["2y"]?.tufe, 1)}</td><td>${pct(p.bench["3y"]?.tufe, 1)}</td><td colspan="5"></td></tr>
        </tfoot>
      </table></div>
      ${warnN ? `<div class="notice warn"><b>${warnN} fonda dönem içinde uyarı var.</b> Sepet ay boyunca sabit kalır; uyarılar bir sonraki
        kurulumda (${dateTR(m.nextRebalance)}) değerlendirilir. Getiri anomalisi ve kurucu uyarısı satış nedenidir; kuyruk riski ve sıcak para
        yalnızca yeni alımı engeller, eldeki fonu sattırmaz.</div>` : `<p class="chart-note dim">Bugün sepetteki fonlarda uyarı yok.</p>`}
    </section>

    ${bt.available ? `<section class="card">
      <div class="card-head"><h2>${esc(p.label)} model geçmişte nasıl sonuç verdi?</h2>
        <div class="seg" id="mdlPeriod">${periods.map(([k, l]) => `<button data-p="${k}" aria-pressed="${k === state.period}">${l}</button>`).join("")}</div>
      </div>
      <div class="chart" id="mdlChart"></div>
      <p class="chart-note dim" id="mdlRange"></p>
      ${missing.length ? `<p class="chart-note dim">${esc(missing.join(" ve "))} sonucu henüz yok: fiyat arşivi Kasım 2021'de başlıyor, ilk 2 yılı fon seçimi için gerekiyor; test şimdilik ${num(testMonths / 12, 1)} yıllık ve her ay uzuyor.</p>` : ""}
      <div class="kpi-row attr-row" id="mdlAttr"></div>
      ${bt.context?.fundPct != null ? contextBox(p) : ""}
      ${p.robust ? robustBox(p) : ""}
      <div class="table-wrap"><table id="mdlStats"></table></div>
      <p class="chart-note dim">Maks. düşüş günlük değerlerden ölçülür; "Seçilen kategorilerin ortancası" ve "Hisse fonu ortancası" yalnızca aylık noktalardan (gerçek düşüşleri daha büyük olabilir). Diğer sütunlar aylık noktalardan.</p>
      <div class="notice">Her dönem başında sepet <b>yalnızca o gün bilinen verilerle</b> (o günkü not, bayraklar, fiyatlar) aynı kurallarla yeniden kuruldu,
        ertesi işlem günü (T+1) alındı ve bir ay tutuldu.
        <b>Vergi ve valör sonrası</b> çizgi gerçek bir yatırımcıyı izler: sepetten çıkan ya da payı azalan fonun satışında kazancın stopajı ödenir,
        satılan fonun parası valör süresince boşta bekler (yaklaşık: para piyasası ${R.valor?.["Para Piyasası"] ?? 0}, borçlanma ve katılım 1,
        diğerleri ${R.valor?.["diğer"] ?? 2}, yabancı / döviz fonları ${R.valor?.["yabancı / döviz"] ?? 3} işlem günü), fiyatı ${R.lockDays ?? 5} işlem günü değişmeyen
        (işleme kapalı) fon satılamaz; her noktadaki değer "bugün hepsini satsam eline geçen" tutardır. Kıyası, test başında alınıp hiç satılmayan PPF'nin vergi sonrası değeridir.
        ${bt.costs ? `Test boyunca ${num(bt.costs.exits, 0)} kez fon tümüyle satıldı${bt.costs.trims ? `, ${num(bt.costs.trims, 0)} kez payı azaltıldı` : ""} (portföyün %1'inden küçük ağırlık düzeltmeleri sayılmadı); ödenen stopaj başlangıç tutarının %${withSuffix(num(bt.costs.taxPaid, 1), "possessive")}${bt.costs.locked ? `, ${num(bt.costs.locked, 0)} kez fon işleme kapalı olduğu için satılamadı` : ""}.` : ""}
        ${p.taxKeeps?.length ? `Vergi duyarlı geçiş kuralı ${num(p.taxKeeps.length, 0)} kez fonu değiştirmek yerine tuttu (son: ${dateTR(p.taxKeeps[p.taxKeeps.length - 1].date)}, ${esc(p.taxKeeps[p.taxKeeps.length - 1].kept)} tutuldu, ${esc(p.taxKeeps[p.taxKeeps.length - 1].skipped)} alınmadı).` : ""}
        Vergi öncesi çizgi ve kategori kıyasları stopaj öncesidir. Her pay alış tarihindeki stopaj oranıyla vergilenir (30.04.2024'e kadar alınan pay %0);
        bu yüzden test başında alınıp tutulan PPF'nin vergi sonrası değeri, alış tarihi o dönemdeyse vergi öncesiyle aynıdır.
        Test ${withSuffix(dateTR(R.testStart || bt.dates[0]), "ablative")} başlayan sabit veriyle kurulur, başlangıcı kaymaz: ilk sepet 2 yıllık geçmişle kuruldu ve ${dateTR(bt.dates[0])} tarihinde alındı; ilk dönemlerde 3 yıllık pencere henüz yokken kurallar 1 ve 2 yıllık pencerelerle uygulandı (bugünkü sepet her zaman 3 yıllık kuralla kurulur). ${p.history.length} aylık bir test, sonuçlar dikkatle okunmalı.</div>
    </section>` : ""}

    ${months.length ? `<section class="card">
      <div class="card-head"><h2>Geçmiş dönem sepetleri</h2>
        <select id="mdlMonth">${months.slice().reverse().map((d) => `<option value="${d}" ${d === state.month[key] ? "selected" : ""}>${dateTR(d)}</option>`).join("")}</select>
      </div>
      <div id="mdlHoldings"></div>
    </section>` : ""}

    ${p.spiky.length ? `<section class="card">
      <div class="card-head"><h2>Sıçrama ya da aşırı yükseliş nedeniyle alınmayanlar</h2><span class="sub">Bu profilin oynaklık sınırındaki fonlar</span></div>
      <div class="table-wrap"><table class="compact">
        <thead><tr><th class="left">Fon</th><th class="left">Kategori</th><th>1Y</th><th class="left">Neden</th></tr></thead>
        <tbody>${p.spiky.map((s) => `<tr><td class="left">${store.byCode.has(s.c) ? codeChip(s.c) : esc(s.c)} <span class="fund-name">${esc(s.n)}</span></td>
          <td class="left dim">${esc(s.k || "—")}</td><td>${pct(s.r1, 1)}</td><td class="left">${esc(s.why)}</td></tr>`).join("")}</tbody>
      </table></div>
    </section>` : ""}

    <section class="card">
      <div class="card-head"><h2>${esc(p.label)} profil kuralları</h2></div>
      <ul class="rule-list">
        ${p.policy?.type === "sleeves" ? `
        <li><b>Dilimler:</b> ${p.policy.sleeves.map((s) => `${esc(s.label)} %${s.w}`).join(" · ")}.</li>
        <li><b>Dilim fonu:</b> altında köklü kurucuların ortak aday havuzundaki en düşük ücretli fonu (eşitse büyük olan), yabancı hissede en büyüğü;
          para piyasası dilimi o günkü Güvenli sepetinin fonları.</li>
        <li><b>Dengeleme:</b> yılda bir, Aralık sonu kurulum (Ocak başı alış). Arada ağırlıklar fiyatla serbestçe değişir; yalnızca ortak kurallardaki
          "Eldeki fonu satma" maddesine takılan fon aynı dilimin yeni fonuyla değiştirilir.
          <span class="dim">Neden: gerçekçi testte aylık fon değişimi stopaj ve valörle vergi öncesi kazancı aştı; sabit dilimler 12 farklı dengeleme ayının
          hepsinde daha iyi sonuç verdi.</span></li>` : `
        <li><b>Oynaklık (1Y):</b> %${num(ru.vol[0] * 100, 0)} – %${num(ru.vol[1] * 100, 0)} · <b>Azami düşüş (2Y):</b> en fazla ${pct(ru.mdd * 100, 0)}
          · <b>1Y getiri tavanı:</b> %${num(ru.max1y * 100, 0)}</li>
        <li><b>Kıyas şartı (vergi sonrası):</b> ${esc(BEAT[ru.beat] || ru.beat)}${ru.win ? `; 12 aylık dönemlerin en az %${withSuffix(num(ru.win * 100, 0), "possessiveLocative")} PPF'yi geçmiş` : ""}.</li>
        <li><b>Puan ağırlıkları:</b> getiri ${W.ret}, istikrar ${W.win}, Sharpe ${W.sharpe}, düşüş ${W.mdd}, TEFAS Quant skoru ${W.quant}, yatırımcı ${W.inv}, ücret ${W.fee}.</li>
        <li><b>Kategori sınırı:</b> aynı kategoriden en fazla ${ru.perCat} fon.</li>
        ${ru.trend ? `<li><b>Trend kapısı:</b> fiyatı 200 günlük ortalamasının altında olan ya da son 6 ayda PPF'nin gerisinde kalan fon alınmaz
          (zaman serisi momentumu; Moskowitz, Ooi ve Pedersen 2012). Vergi sonrası testte Dengeli ve Atak'ı dönemin iki yarısında da iyileştirdi.</li>` : ""}
        ${p.policy?.type === "hold" ? `<li><b>Tut kuralı:</b> sepet her ay yeniden seçilir ama sepetteki fon ortak kurallardaki "Eldeki fonu satma" maddesine takılmadıkça satılmaz;
          yalnızca satılan fonun yerine yeni sepetin fonu girer. Sepet yılda bir (Aralık sonu) tam yenilenir.
          <span class="dim">Neden: her satışta stopaj ödenir ve fonlar arası zarar mahsubu yoktur. Sonuç yenileme ayına bağlıdır; aralık "Bu sonuç ne kadar sağlam?" kutusunda.</span></li>
        <li><b>Yeterli uygun fon çıkmazsa:</b> boş kalan pay Güvenli sepetinin para piyasası fonlarına gider; hiç uygun fon yoksa yıllık yenilemede sepetin tamamı
          para piyasasına geçer. Bu pay kalıcı değildir: her ay yeniden bakılır, uygun fon çıktıkça yerine o alınır.
          <span class="dim">Neden: yenilemeyi ertelemek, o yıl atlamak ve 6 aylık PPF şartını kaldırmak da denendi (Ara 2023 – Ara 2026, 12 yenileme ayının ortancası,
          vergi ve valör sonrası): %155, %145 ve %151; bu kuralda %161. Uygun fon sayısı ilk kez 30.11.2026'da sıfıra indiği için sepetin tamamen para piyasasına
          geçtiği bir dönem henüz sınanamadı.</span></li>` : ""}`}
      </ul>
    </section>`;

    if (bt.available) {
      // Diğer iki profilin vergi ve valör sonrası çizgisi (aynı test tarihleri); karşılaştırma için
      const others = ORDER.filter((k) => k !== key && m.profiles[k]?.backtest?.available && m.profiles[k].backtest.series.modelNet);
      const otherSeries = Object.fromEntries(others.map((k) => {
        const ob = m.profiles[k].backtest, at = new Map(ob.dates.map((x, i) => [x, ob.series.modelNet[i]]));
        return [`${OTHER_PREFIX}${k}`, bt.dates.map((x) => at.get(x) ?? null)];
      }));
      const nameOf2 = (k) => (k === "portfolio" ? "Gerçek portföyüm" : k.startsWith(OTHER_PREFIX) ? `${m.profiles[k.slice(OTHER_PREFIX.length)].label} model (vergi ve valör sonrası)` : seriesName(k, p));
      const colorOf = (k) => (k === "portfolio" ? "var(--text)" : k.startsWith(OTHER_PREFIX) ? PROFILE_COLORS[k.slice(OTHER_PREFIX.length)] : k === "modelNet" ? PROFILE_COLORS[key] || COLORS[k] : COLORS[k]);
      // Gerçek portföy: kayıt kısa olduğu için ilk kayıttan önceki son noktada bu profilin seviyesinden başlar; pencere
      // kayıttan sonra başlıyorsa diğer çizgiler gibi 100'den. Aylık noktalarda portföyün o güne kadarki son kaydı kullanılır.
      const pfLine = (d, Wm) => {
        if (!pfData) return null;
        const pd = pfData.dates, pv = pfData.values;
        const at = (iso) => { let v = null; for (let i = 0; i < pd.length && pd[i] <= iso; i++) v = pv[i]; return v; };
        if (d[0] >= pd[0]) { const b = at(d[0]); return b ? d.map((x) => (at(x) / b) * 100) : null; }
        let a = -1;
        for (let j = 0; j < d.length; j++) if (d[j] <= pd[0]) a = j;
        const level = Wm?.[a];
        if (a < 0 || level == null || a === d.length - 1) return null;
        return d.map((x, j) => (j < a ? null : j === a ? level : level * (at(x) / pv[0])));
      };
      const base = SERIES_ORDER.filter((k) => bt.series[k]).concat(Object.keys(bt.series).filter((k) => !SERIES_ORDER.includes(k)));
      const keys = [base[0], ...Object.keys(otherSeries), ...base.slice(1)];
      const seriesOf = (k) => otherSeries[k] || bt.series[k];
      const periodMonths = () => PERIODS.find(([k]) => k === state.period)[2];
      const chartEl = app.querySelector("#mdlChart");
      chartEl._hidden = new Set(HIDDEN_AT_START.filter((k) => bt.series[k]).map((k) => nameOf2(k)));
      const total = (v) => (v.length > 1 && v[0] && v[v.length - 1] != null ? v[v.length - 1] / v[0] - 1 : null);
      const draw = () => {
        const i0 = startIndex(bt.dates, periodMonths());
        const d = bt.dates.slice(i0);
        const W = Object.fromEntries(keys.map((k) => [k, windowed(seriesOf(k), i0)]));
        const pfv = pfLine(d, W.modelNet);
        const lineKeys = pfv ? [keys[0], "portfolio", ...keys.slice(1)] : keys;
        if (pfv) W.portfolio = pfv;
        lineChart(chartEl, lineKeys.map((k) => ({ name: nameOf2(k), d, v: W[k], color: colorOf(k), dashed: DASHED.has(k) })),
          { base: 100, height: 300, format: (v) => num(v, 0) });
        app.querySelector("#mdlRange").textContent = `${dateTR(d[0])} – ${dateTR(d[d.length - 1])} · dönem başı = 100 · aylık noktalar · açıklamadaki adlara basarak çizgileri aç / kapat`
          + (pfv ? ` · gerçek portföy kaydı ${dateTR(pfData.dates[0])} tarihinde başladı; çizgi o gün ${p.label} modelinin seviyesinden başlar ve yalnızca bu tarayıcıda (Analiz hesabın) görünür. Günlük karşılaştırma: Portföyüm ve Modeller sayfası` : "");
        // Getiri ayrımı (stopaj öncesi): fon seçimi = model / aynı kategorilerin ortancası, varlık dağılımı = ortanca / PPF
        const tM = total(W.model || []), tP = W.peer ? total(W.peer) : null, tF = W.ppf ? total(W.ppf) : null, tN = W.modelNet ? total(W.modelNet) : null;
        const rel = (a, b) => (a == null || b == null ? null : ((1 + a) / (1 + b) - 1) * 100);
        const box = (label, v, note) => `<div><span>${label}</span><b class="${v == null ? "" : v >= 0 ? "up" : "down"}">${v == null ? "—" : pct(v, 1)}</b><small class="dim">${note}</small></div>`;
        const tU = W.usd ? total(W.usd) : null, tT = W.tufe ? total(W.tufe) : null;
        app.querySelector("#mdlAttr").innerHTML = [
          ...(tP == null ? [] : [
            box("Fon seçimi katkısı", rel(tM, tP), "model, aynı kategorilerdeki fonların ortancasına göre"),
            box("Varlık dağılımı etkisi", rel(tP, tF), "seçilen kategorilerin ortancası, PPF'ye göre")]),
          box("Vergi ve valör etkisi", rel(tN, tM), "stopaj ve valör sonrası, öncesine göre"),
          box("Dolar bazında", rel(tN, tU), "vergi ve valör sonrası getiri, dolar/TL'ye göre"),
          box("Enflasyondan arındırılmış", rel(tN, tT), "vergi ve valör sonrası getiri, TÜFE'ye göre"),
        ].join("");
        const ppfW = W.ppf || null;
        // En büyük düşüş günlük seviyeden; günlük serisi olmayan satırda (kategori ve hisse fonu ortancası, TÜFE) aylık noktalardan
        const dailyOf = (k) => k === "portfolio" ? [pfData.dates, pfData.values] : k === "modelNet" ? [bt.daily?.dates, bt.daily?.net] : k === "model" ? [bt.daily?.dates, bt.daily?.model]
          : k.startsWith(OTHER_PREFIX) ? [m.profiles[k.slice(OTHER_PREFIX.length)].backtest.daily?.dates, m.profiles[k.slice(OTHER_PREFIX.length)].backtest.daily?.net] : [m.benchDaily?.dates, m.benchDaily?.[k]];
        const rowStats = (k, beat) => {
          const st = windowStats(d, W[k], beat), [dd, dv] = dailyOf(k);
          const from = k === "portfolio" && dd[0] > d[0] ? dd[0] : d[0];
          if (!st) return null;
          const mdd = dailyDrawdown(dd, dv, from) ?? st.mdd;
          return { ...st, mdd: mdd > -0.05 ? 0 : mdd };  // "-0,0%" yazılmasın
        };
        app.querySelector("#mdlStats").innerHTML = `
          <thead><tr><th class="left">Sepet / varlık</th><th>Toplam</th><th>Yıllık</th><th>Maks. düşüş</th><th>Oynaklık</th>
            <th>En kötü / en iyi ay</th><th>Pozitif ay</th><th>PPF'yi geçen ay</th></tr></thead>
          <tbody>${lineKeys.map((k, i) => statRow(k === "portfolio" ? `Gerçek portföyüm (kayıt ${dateTR(pfData.dates[0])})` : nameOf2(k),
            rowStats(k, k === "ppf" || k === "ppfNet" || k === "modelNet" || k === "portfolio" || k.startsWith(OTHER_PREFIX) ? null : ppfW), i === 0 ? "is-self" : "")).join("")}</tbody>`;
      };
      redraw = draw;
      app.querySelector("#mdlPeriod").addEventListener("click", (e) => {
        const b = e.target.closest("button");
        if (!b) return;
        state.period = b.dataset.p;
        app.querySelectorAll("#mdlPeriod button").forEach((x) => x.setAttribute("aria-pressed", x === b));
        draw();
      });
      draw();
    }

    if (months.length) {
      const drawHoldings = () => {
        const h = p.history.find((x) => x.date === state.month[key]);
        app.querySelector("#mdlHoldings").innerHTML = `<p class="dim">${dateTR(h.date)} sonunda kurulan ${h.items.length} fonluk sepet (havuz: ${h.pool} fon).
          ${R.change && h.date < R.change.from.slice(0, 7) ? "Bugünkü kurallarla yeniden hesaplandı; o gün yayımlanan sepetten farklı olabilir." : ""}</p>
          <div class="chip-cloud">${h.items.map(([c, w]) => `<span class="hold-chip">${store.byCode.has(c) ? codeChip(c) : `<span class="code-chip muted-chip" title="Bugün derecelendirilmiyor">${esc(c)}</span>`}<b>%${w}</b></span>`).join("")}</div>`;
      };
      app.querySelector("#mdlMonth").addEventListener("change", (e) => { state.month[key] = e.target.value; drawHoldings(); });
      drawHoldings();
    }
  };

  app.querySelector("#mdlProfiles").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-p]");
    if (!b) return;
    state.profile = b.dataset.p;
    app.querySelectorAll("#mdlProfiles button").forEach((x) => x.setAttribute("aria-pressed", x === b));
    drawProfile();
  });
  drawProfile();
}

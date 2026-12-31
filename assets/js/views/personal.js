// Kişisel portföy: Analiz'deki gerçek portföy (Portföyüm ve Modeller sayfası ve A4 Portföy Raporu).
//
// Portföy herkese açık siteye hiç yazılmaz. Sayfa açıldığında tarayıcıda okunur:
//   1. Analiz hesabı: aynı kökende (valaiso.github.io) Analiz'in Supabase oturumu paylaşılır,
//      portfolio_state satırı kullanıcının kendi yetkisiyle (RLS) çekilir.
//   2. Bu tarayıcıdaki Analiz kaydı (localStorage "tefas-portfoy-v1").
//   3. Aylık e-postada CI, portföyü sayfaya window.__TQ_PORTFOLIO__ olarak verir.
// Pozisyonlar Analiz Panel'in kaydettiği aylık fotoğraflardan (monthlySnapshots), getiri günlük değer kaydından
// (valueHistory, para giriş/çıkışından arındırılmış) gelir; modellerle portföy kaydının başladığı günden kıyaslanır.
// Bankadaki tahviller ve eurobondlar (Analiz'de dekontla eklenen) Analiz Panel'deki gibi değere, para hareketlerine
// ve aylık fotoğraflara katılır (portfolio-bonds.js); dolar nakit Analiz'in kaydında TL karşılığıyla ayrı tutulur.
import { esc, num, dateTR, monthLabel, loadReportFont, addMonths } from "../util.js";
import { lineChart } from "../chart.js";
import * as R from "./modelreport.js";
import * as B from "./bulten.js";
import * as PR from "../portfolio-report.js";
import * as PB from "../portfolio-bonds.js";
import { supabaseClient } from "../supabase.js";

const ANALIZ = new URL("/Analiz/", "https://valaiso.github.io").href;
const LOCAL_KEY = "tefas-portfoy-v1";
const MODEL_COLORS = { guvenli: "#0b7a45", dengeli: "#1f5fbf", atak: "#db2777", bes: "#0891b2",
  bes_koruyucu: "#64748b", bes_dengeli: "#0891b2", bes_buyume: "#7c2d12" };
// Ekrandaki grafik (koyu / açık tema): lacivert ve mavi koyu zeminde kayboluyordu
const SCREEN_COLORS = { guvenli: "#10b981", dengeli: "#f59e0b", atak: "#ec4899", bes: "#06b6d4",
  bes_koruyucu: "#94a3b8", bes_dengeli: "#06b6d4", bes_buyume: "#ef4444" };
const tl = (v) => (v == null || !isFinite(v) ? "—" : `${num(v, 0)} ₺`);
const tlS = (v) => (v == null || !isFinite(v) ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${num(Math.abs(v), 0)} ₺`);

// ------------------------------------------------------------------ portföy durumu
let statePromise = null;
/**
 * Portföy durumu. state: hesap kopyası (tahviller katılmış, temerrütteki fonların değeri günlük kayıttan düşülmüş;
 * getiri, değer ve kıyaslar bununla hesaplanır), full: tahviller katılmış ama temerrüt düşülmemiş durum (fotoğraf
 * denetimi için), raw: Analiz'deki ham durum, frozen: temerrütteki fonlar ve son değerleri, bonds: tahvil sayısı.
 */
const istanbulToday = () => new Date(Date.now() + 3 * 3600000).toISOString().slice(0, 10);
function portfolioState() {
  return (statePromise ||= readState().then(async (ps) => {
    if (!ps?.state) return ps;
    // Tahvil değeri için Analiz'in takvimi ve kurları gerekir; okunamazsa tahvilsiz devam edilir (uyarıyla)
    let full = ps.state, book = null, bondError = false;
    if (Array.isArray(ps.state.bonds) && ps.state.bonds.length) {
      try { ({ state: full, book } = PB.withBonds(ps.state, await analiz(), istanbulToday())); } catch (err) {
        console.warn("Tahviller hesaplanamadı", err);
        bondError = true;
        statePromise = null;  // sayfa yeniden açılınca bir daha denenir
      }
    }
    const { state, frozen } = PR.excludeFrozen(full);
    return { ...ps, raw: ps.state, full, state, frozen, bonds: book?.active.length || 0, bondError };
  }));
}
function readState() {
  return ((async () => {
    if (window.__TQ_PORTFOLIO__) return { state: window.__TQ_PORTFOLIO__, source: "rapor" };
    let local = null;
    try { local = JSON.parse(localStorage.getItem(LOCAL_KEY)); } catch { /* özel pencere */ }
    try {
      const sb = await supabaseClient();
      const { data: { session } } = await sb.auth.getSession();
      if (session) {
        const { data, error } = await sb.from("portfolio_state").select("state_json, updated_at").eq("user_id", session.user.id).maybeSingle();
        if (!error && data?.state_json) return { state: data.state_json, source: "hesap", updatedAt: data.updated_at };
      }
    } catch (err) {
      console.warn("Analiz hesabı okunamadı", err);
      statePromise = null;  // sayfa yeniden açılınca bir daha denenir
    }
    return local ? { state: local, source: "tarayıcı" } : null;
  })());
}

/** Analiz Panel'in kaydettiği en son aylık pozisyon fotoğrafı. */
function latestSnapshot(state) {
  const snaps = Object.entries(state?.monthlySnapshots || {}).filter(([, s]) => Array.isArray(s?.rows) && s.rows.length);
  if (!snaps.length) return null;
  const [, s] = snaps.sort(([a], [b]) => a.localeCompare(b)).at(-1);
  return s;
}

// ------------------------------------------------------------------ Analiz fiyat verisi
let analizPromise = null;
function analiz() {
  return (analizPromise ||= Promise.all(["calendar.json", "benchmarks.json", "funds.json"].map((f) =>
    fetch(`${ANALIZ}data/${f}`).then((r) => { if (!r.ok) throw new Error(`Analiz ${f}: ${r.status}`); return r.json(); })))
    .then(([cal, bench, funds]) => {
      // TÜFE açıklandığı güne hizalı gelir; raporlarda ölçüldüğü aya taşınır (Kasım raporu = Kasım enflasyonu)
      let cpiKnownTo = null;
      if (Array.isArray(bench?.TUFE?.values) && bench.TUFE.values.length === cal.length) {
        const c = PR.cpiByMeasuredMonth(cal, bench.TUFE.values);
        bench = { ...bench, TUFE: { ...bench.TUFE, values: c.values } };
        cpiKnownTo = c.knownTo;
      }
      return { cal, bench, cpiKnownTo, meta: new Map(funds.map((f) => [f.code, f])) };
    }).catch((err) => { analizPromise = null; throw err; }));  // hata saklanmaz, sonraki açılış yeniden dener
}
/** Takvimde verilen güne kadarki son indeks. */
function idxOn(cal, iso) {
  let lo = 0, hi = cal.length - 1, ans = -1;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (cal[m] <= iso) { ans = m; lo = m + 1; } else hi = m - 1; }
  return ans;
}

/**
 * Pozisyonlar: fotoğraftaki satırlar + Analiz'den ad ve tür.
 * Nakit ayrı satırlar olarak eklenir: Türk lirası ve dolar (kayıttaki cashUSD, TL karşılığı).
 */
async function positions(snap) {
  const az = await analiz();
  const rows = snap.rows.filter((r) => r.value > 0).map((r) => {
    const m = az.meta.get(r.code) || {};
    return { code: r.code, name: m.name || r.name || r.label || r.code, group: r.group || "Diğer", label: r.label || m.cat || "",
      value: r.value, pl: r.totalPLTRY, plPct: r.totalPct, kind: m.kind, frozen: r.frozen };
  });
  const usd = Math.min(Math.max(0, Number(snap.cashUSD) || 0), Number(snap.cash) || 0);
  if (snap.cash - usd > 0.5) rows.push({ code: "NAKİT", name: "Nakit (Türk lirası)", group: "Nakit", label: "", value: snap.cash - usd, cash: true });
  if (usd > 0.5) rows.push({ code: "NAKİT-USD", name: "Nakit (dolar, TL karşılığı)", group: "Nakit", label: "", value: usd, cash: true });
  const total = rows.reduce((s, r) => s + r.value, 0);
  for (const r of rows) r.w = total ? (r.value / total) * 100 : 0;
  return { rows: rows.sort((a, b) => b.value - a.value), total, az };
}

// ------------------------------------------------------------------ gerçek portföy + günlük model serileri
/** Kayıtlı günlük değerlerden para giriş/çıkışından arındırılmış portföy endeksi (ilk kayıt = 100). */
function portfolioIndex(state) {
  const hist = state?.valueHistory || {};
  const flows = Array.isArray(state?.cashflows) ? state.cashflows : [];
  const dates = Object.keys(hist).filter((k) => hist[k] > 0).sort();
  const values = [];
  let level = 100;
  dates.forEach((d, i) => {
    if (i > 0) {
      const flow = flows.filter((f) => f.date > dates[i - 1] && f.date <= d).reduce((s, f) => s + (Number(f.amount) || 0), 0);
      const prev = hist[dates[i - 1]];
      if (prev > 0) level *= (hist[d] - flow) / prev;
    }
    values.push(level);
  });
  return { dates, values };
}

/**
 * Model Portföyler grafiği için gerçek portföy endeksi (para giriş/çıkışından arındırılmış, ilk kayıt = 100).
 * Yalnızca bu tarayıcıda Analiz hesabı ya da kaydı varsa döner; yoksa null.
 */
export async function portfolioSeries() {
  const ps = await portfolioState();
  if (!ps?.state) return null;
  const pf = portfolioIndex(ps.state);
  return pf.dates.length >= 2 ? pf : null;
}

/** Kaynak tarih/değerlerini hedef takvime ileri doldurur; kaynağın ilk gününden önce (ve until'den sonra) boş. */
function ffill(srcDates, srcVals, dates, until = null) {
  const out = new Array(dates.length).fill(null);
  let j = 0, last = null;
  for (let i = 0; i < dates.length; i++) {
    while (j < srcDates.length && srcDates[j] <= dates[i]) { if (srcVals[j] != null) last = srcVals[j]; j++; }
    if (until && dates[i] > until) continue;
    out[i] = last;
  }
  return out;
}

/**
 * Ortak son gün: portföyün son kaydı ile TEFAS Quant model verisinin son günü farklıysa (ör. akşam derlemesinden önce
 * portföy bugüne, modeller dünkü kapanışa kadar) getiriler ikisinin de olduğu son güne kadar ölçülür. Durum kopyalanır,
 * aylık pozisyon fotoğrafları (pozisyon sayfası) aynen kalır.
 */
async function commonCut(state) {
  const rep = await R.loadModelReport();
  const dLast = rep?.daily?.dates?.at(-1) || null;
  const hist = state?.valueHistory || {};
  const hLast = Object.keys(hist).filter((k) => hist[k] > 0).sort().at(-1) || null;
  const cut = dLast && hLast ? (dLast < hLast ? dLast : hLast) : null;
  if (!cut) return { state, cut: null, hLast, dLast };
  const upTo = (o) => Object.fromEntries(Object.entries(o || {}).filter(([d]) => d <= cut));
  const byDate = (a) => (Array.isArray(a) ? a.filter((x) => String(x?.date || "") <= cut) : a);
  return { state: { ...state, valueHistory: upTo(state.valueHistory), cashflows: byDate(state.cashflows), dividends: byDate(state.dividends) },
    cut, hLast, dLast, trimmed: cut < hLast, behind: cut < dLast };
}
/** Ortak son gün notu (yalnızca portföy kaydı model verisinden yeniyse ya da tersi). */
const cutNote = (c) => (c?.trimmed
  ? `Getiriler ortak son güne (${dateTR(c.cut)}) kadar ölçüldü: TEFAS Quant model ve kıyas verisi o güne kadar; portföyün ${dateTR(c.hLast)} kaydı bir sonraki akşam güncellemesinde eklenir.`
  : c?.behind ? `Getiriler portföyün son kaydına (${dateTR(c.cut)}) kadar ölçüldü; model verisi ${dateTR(c.dLast)} tarihine kadar var. Analiz Panel açıldıkça kayıt uzar.` : "");

/**
 * Günlük karşılaştırma seti: Model Raporu verisinin günlük serileri (fon ve BES modelleri, kıyaslar)
 * + gerçek portföy endeksi, ortak takvimde. Portföy ilk kayıttan önce boştur (veri yok).
 */
async function dailySet(state, cut = null) {
  const rep = await R.loadModelReport();
  const D = rep?.daily;
  if (!D) return null;
  const pf = portfolioIndex(state);
  const dates = [...new Set([...D.dates, ...pf.dates])].filter((d) => !cut || d <= cut).sort();
  const series = {};
  let cpiKnownTo = null;
  for (const [k, v] of Object.entries(D.series)) series[k] = ffill(D.dates, v, dates);
  // Kıyaslar (PPF, altın, dolar, S&P 500, TÜFE) raporun 1. sayfasıyla aynı kaynaktan: Analiz'in serileri. Böylece aynı
  // günler için aynı kıyas rapordaki her yerde aynı rakamı verir; modeller TEFAS Quant verisinden gelir.
  try {
    const az = await analiz();
    cpiKnownTo = az.cpiKnownTo;
    const SRC = { ppf: "PARAPIYASASI", gold: "GRAMALTIN", usd: "USDTRY", sp500: "SP500TL", tufe: "TUFE" };
    for (const [k, ak] of Object.entries(SRC)) {
      const v = az.bench?.[ak]?.values;
      if (series[k] && Array.isArray(v) && v.length === az.cal.length) series[k] = ffill(az.cal, v.map((x) => (x > 0 ? x : null)), dates);
    }
  } catch (err) {
    console.warn("Analiz kıyas serileri okunamadı; TEFAS Quant serileri kullanılıyor", err);
  }
  const portfolio = pf.dates.length ? ffill(pf.dates, pf.values, dates, pf.dates[pf.dates.length - 1]) : dates.map(() => null);
  const models = rep.models.map((m) => ({ key: m.key, label: m.label, kind: m.kind })).filter((m) => series[m.key]);
  const bench = R.BENCH.filter(([b]) => series[b]).map(([key, label, color]) => ({ key, label, color }));
  return { rep, dates, series, portfolio, models, bench, cpiKnownTo, pfirst: pf.dates[0] || null, plast: pf.dates[pf.dates.length - 1] || null, pdays: pf.dates.length };
}

/**
 * Bir serinin [from, to] arasındaki getirisi (%): from günü ya da öncesindeki son değer → to'ya kadarki son değer.
 * Seri from'dan sonra başlıyorsa ilk değerinden ölçülür (kısa geçmişli seri); [from, to] içinde değer yoksa boş.
 */
export function spanRet(ds, v, from, to) {
  let a = null, b = null;
  for (let i = 0; i < ds.dates.length && ds.dates[i] <= to; i++) {
    if (v[i] == null) continue;
    if (a == null || ds.dates[i] <= from) a = v[i];
    if (ds.dates[i] >= from) b = v[i];
  }
  return a && b ? (b / a - 1) * 100 : null;
}
export const isoMinus = (iso, { days = 0, months = 0 }) => {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() - days);
  return addMonths(d.toISOString(), -months);
};
const fundGrade = (store, code) => store.byCode.get(code)?.g;
/** TÜFE aylık açıklanır: dönem boyunca endeks hiç değişmediyse o ay henüz açıklanmamıştır (0 değil, boş). */
const tufeOrNull = (key, v) => (key === "tufe" && v != null && Math.abs(v) < 1e-9 ? null : v);
/** TÜFE hücresi: dönem açıklanmamış aya uzanıyorsa tahminidir, yıldızla işaretlenir. */
const tufeCell = (ds, v, to) => (v == null ? "—" : `${R.pctS(v, 2)}${PR.cpiEstimated(ds?.cpiKnownTo, to) ? "*" : ""}`);
/** Tahmini TÜFE notu (yalnızca tahmin varsa). */
const cpiNote = (knownTo) => (knownTo
  ? `TÜFE* tahmini: ${PR.monthLabel(PR.nextMonth(knownTo))} için son açıklanan ${PR.monthLabel(knownTo)} aylık oranı kullanıldı; gerçek rakam ayın 3'ünde gelir ve yerine geçer.` : "");

/** Temerrütteki fonlar: portföyde görünür, hesaplara girmez. */
const frozenNote = (fz) => `${fz.codes.join(", ")} temerrüttedir (son değer ${tl(fz.value)}): pozisyon listesinde görünür, ama portföy değeri, `
  + "getiri, ağırlık, dağılım ve risk hesaplarına katılmaz.";

// ------------------------------------------------------------------ boş durum
function emptyState(app, why) {
  app.innerHTML = `<section class="method-intro card">
    <h2>Kişisel portföy <span class="model-tag">ANALİZ</span></h2>
    <p>${why}</p>
    <p>Portföy, <a href="${ANALIZ}#panel" target="_blank" rel="noopener">Analiz</a> sitesindeki hesabından okunur. Bu tarayıcıda
      Analiz'e giriş yapıp <b>Panel</b>'i bir kez açman yeterli: Panel her açılışta ayın pozisyon fotoğrafını hesabına kaydeder,
      bu sayfa da onu kullanır. Portföy bilgisi TEFAS Quant'ın yayımlanan dosyalarına yazılmaz, yalnızca senin tarayıcında görünür.</p>
  </section>`;
}

async function loadAll(app) {
  app.innerHTML = `<div class="loading"><div class="spinner"></div><p>Portföy okunuyor…</p></div>`;
  const ps = await portfolioState();
  if (!ps) { emptyState(app, "Bu tarayıcıda Analiz hesabı ya da kaydı bulunamadı."); return null; }
  const snap = latestSnapshot(ps.state);
  if (!snap) { emptyState(app, "Hesapta henüz aylık pozisyon fotoğrafı yok."); return null; }
  const pos = await positions(snap);
  return { ps, snap, pos };
}

// ------------------------------------------------------------------ Portföyüm ve Modeller (gerçek portföy + modeller)
const WINDOWS = [["1h", "1 Hafta", { days: 7 }], ["1a", "1 Ay", { months: 1 }], ["3a", "3 Ay", { months: 3 }], ["6a", "6 Ay", { months: 6 }],
  ["1y", "1 Yıl", { months: 12 }], ["3y", "3 Yıl", { months: 36 }], ["bas", "Başından Beri", null]];
const st = { win: "bas" };

async function renderCompare(app) {
  const d = await loadAll(app);
  if (!d) return;
  const cc = await commonCut(d.ps.state);
  const ds = await dailySet(cc.state, cc.cut);
  if (!ds) { app.innerHTML = `<div class="card empty"><h3>Model verisi yüklenemedi</h3></div>`; return; }
  const end = ds.dates[ds.dates.length - 1];
  app.innerHTML = `
  <section class="method-intro card">
    <h2>Portföyüm ve Modeller <span class="model-tag">KARŞILAŞTIRMA</span></h2>
    <p>Gerçek portföyün (Analiz'in günlük değer kaydından, para giriş ve çıkışlarından arındırılmış) Güvenli, Dengeli, Atak fon modelleri,
      BES Koruyucu, Dengeli, Büyüme modelleri ve PPF, TÜFE, altın, dolar, S&P 500 ile aynı günlerde karşılaştırılır.
      Portföy kaydı <b>${dateTR(ds.pfirst)}</b> tarihinde başladı (${ds.pdays} kayıtlı gün); bu tarihten önce portföy için veri yoktur,
      grafikte yalnızca modeller ve kıyaslar görünür.</p>
    ${cutNote(cc) ? `<p class="dim">${cutNote(cc)}</p>` : ""}
    ${d.ps.frozen?.codes.length ? `<p class="dim">${esc(frozenNote(d.ps.frozen))}</p>` : ""}
    <div class="btn-row"><a class="btn btn-primary" href="#/portfoyrapor">▤ Portföy raporu (PDF)</a></div>
  </section>
  <section class="card">
    <div class="card-head"><h2>Birikimli getiri</h2>
      <div class="seg" id="pfWin">${WINDOWS.map(([k, l]) => `<button data-w="${k}" aria-pressed="${k === st.win}">${l}</button>`).join("")}</div></div>
    <div class="chart" id="pfChart"></div>
    <p class="chart-note dim" id="pfNote"></p>
    <div class="table-wrap"><table class="model-table" id="pfStats"></table></div>
  </section>
  <section class="card">
    <div class="card-head"><h2>Aylık getiriler (%)</h2><span class="sub">Portföy kaydının başladığı aydan bu yana</span></div>
    <div class="table-wrap"><table class="model-table" id="pfMonths"></table></div>
  </section>`;

  const draw = () => {
    const w = WINDOWS.find(([k]) => k === st.win);
    // Dönem, istenen gün ya da öncesindeki son günden başlar; grafik ve tablo aynı günü kullanır
    const i0 = Math.max(0, idxOn(ds.dates, w[2] ? isoMinus(end, w[2]) : (ds.pfirst || ds.dates[0])));
    const start = ds.dates[i0];
    // Model ve kıyaslar dönem başında 100'den başlar. Portföy kaydı dönemin içinde başlıyorsa portföy çizgisi
    // o gün PPF'nin seviyesinden başlatılır (kısa geçmişli fon için yaygın gösterim); hepsi tek noktada sıkışmaz.
    const late = ds.pfirst && ds.pfirst > start;
    const dates = ds.dates.slice(i0);
    const rebase = (v, from = start, level = 100) => {
      const w2 = v.slice(i0);
      const ia = dates.findIndex((x, i) => x >= from && w2[i] != null);
      const b = ia >= 0 ? w2[ia] : null;
      return w2.map((x) => (x == null || !b ? null : (x / b) * level));
    };
    const ppf = ds.series.ppf ? rebase(ds.series.ppf) : null;
    const ip = late ? dates.findIndex((x) => x >= ds.pfirst) : -1;
    const pLevel = late && ppf && ip >= 0 ? ppf.slice(0, ip + 1).filter((x) => x != null).pop() || 100 : 100;
    const series = [
      { name: "Portföyüm (gerçek)", d: dates, v: rebase(ds.portfolio, late ? ds.pfirst : start, pLevel), color: "var(--text)" },
      ...ds.models.map((m) => ({ name: m.label, d: dates, v: rebase(ds.series[m.key]), color: SCREEN_COLORS[m.key] || MODEL_COLORS[m.key] })),
      ...ds.bench.map((b) => ({ name: b.label, d: dates, v: rebase(ds.series[b.key]), color: b.color, dashed: true })),
    ];
    lineChart(app.querySelector("#pfChart"), series, { base: 100, height: 330, format: (v) => num(v, 1) });
    app.querySelector("#pfNote").textContent = `${dateTR(dates[0])} – ${dateTR(end)} · dönem başı = 100`
      + (late ? ` · portföy kaydı ${dateTR(ds.pfirst)} tarihinde başladığı için portföy çizgisi o gün PPF'nin seviyesinden başlar; karşılaştırma için tablodaki "Portföy kaydından bu yana" sütununa bak` : "")
      + " · model ve kıyaslar günlük, portföy Analiz'in kayıtlı günleri"
      + (PR.cpiEstimated(ds.cpiKnownTo, end) ? ` · ${cpiNote(ds.cpiKnownTo)}` : "")
      + (d.ps.frozen?.codes.length ? ` · ${frozenNote(d.ps.frozen)}` : "");
    const from = ds.pfirst && ds.pfirst > start ? ds.pfirst : start;
    const pRet = ds.pfirst ? spanRet(ds, ds.portfolio, from, end) : null;
    const rows = [
      { name: "Portföyüm (gerçek)", self: true, v: ds.portfolio },
      ...ds.models.map((m) => ({ name: m.label, v: ds.series[m.key] })),
      ...ds.bench.map((b) => ({ name: b.label, v: ds.series[b.key], bench: true, key: b.key })),
    ];
    app.querySelector("#pfStats").innerHTML = `<thead><tr><th class="left">Portföy / model / kıyas</th><th>Seçilen dönem</th>
        <th>Portföy kaydından bu yana (${dateTR(from)})</th><th>Portföyüme göre</th></tr></thead>
      <tbody>${rows.map((r) => {
        const t = tufeOrNull(r.key, spanRet(ds, r.v, start, end)), c = tufeOrNull(r.key, spanRet(ds, r.v, from, end));
        const diff = r.self || c == null || pRet == null ? null : pRet - c;
        return `<tr class="${r.self ? "is-self" : ""}"><td class="left">${r.self ? `<b>${esc(r.name)}</b>` : esc(r.name)}</td>
          <td class="${R.tone(t)}">${r.self && ds.pfirst > start ? "—" : R.pctS(t, 2)}</td>
          <td class="${R.tone(c)}"><b>${r.key === "tufe" ? tufeCell(ds, c, end) : R.pctS(c, 2)}</b></td>
          <td class="${R.tone(diff)}">${r.self ? "—" : diff == null ? "—" : `${diff >= 0 ? "önde " : "geride "}${num(Math.abs(diff), 2)} puan`}</td></tr>`;
      }).join("")}</tbody>`;
  };

  // Aylık tablo: portföy kaydının başladığı aydan bugüne (her ay, önceki ayın son günü → ayın son günü)
  const pm = monthRows(ds);
  const cols = [["Portföyüm", ds.portfolio, true], ...ds.models.map((m) => [m.label, ds.series[m.key]]), ...ds.bench.map((b) => [b.label, ds.series[b.key], false, b.key])];
  app.querySelector("#pfMonths").innerHTML = pm.length ? `<thead><tr><th class="left">Ay</th>${cols.map(([l]) => `<th>${esc(l)}</th>`).join("")}</tr></thead>
    <tbody>${pm.slice().reverse().map((m) => `<tr><td class="left">${R.monthLong(m.month + "-01")}${m.partial ? ` <span class="dim">(${dateTR(m.to)} tarihine kadar)</span>` : ""}</td>
      ${cols.map(([, v, self, key]) => { const x = tufeOrNull(key, spanRet(ds, v, m.from, m.to)); return `<td class="${R.tone(x)}">${self ? `<b>${R.pctS(x, 2)}</b>` : key === "tufe" ? tufeCell(ds, x, m.to) : R.pctS(x, 2)}</td>`; }).join("")}</tr>`).join("")}</tbody>`
    : `<tbody><tr><td class="empty">Henüz portföy kaydı yok.</td></tr></tbody>`;

  app.querySelector("#pfWin").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    st.win = b.dataset.w;
    app.querySelectorAll("#pfWin button").forEach((x) => x.setAttribute("aria-pressed", x === b));
    draw();
  });
  draw();
}

/** Portföy kaydının başladığı aydan bugüne ay dilimleri: ilk ay ilk kayıttan, sonrakiler önceki ayın son gününden başlar. */
function monthRows(ds) {
  if (!ds.pfirst) return [];
  const out = [];
  const end = ds.plast || ds.dates[ds.dates.length - 1];
  let m = ds.pfirst.slice(0, 7);
  while (m <= end.slice(0, 7)) {
    const inMonth = ds.dates.filter((d) => d.startsWith(m) && d <= end);
    const before = ds.dates.filter((d) => d < `${m}-01`).pop();
    const from = m === ds.pfirst.slice(0, 7) ? ds.pfirst : before;
    // Tek günlük ay (ör. ilk kayıt ayın son günüyse) getiri üretmez, atlanır
    if (inMonth.length && inMonth[inMonth.length - 1] > from) out.push({ month: m, from, to: inMonth[inMonth.length - 1], partial: m === PR.istanbulMonth() });
    const [y, mo] = m.split("-").map(Number);
    m = mo === 12 ? `${y + 1}-01` : `${y}-${String(mo + 1).padStart(2, "0")}`;
  }
  return out;
}

// ------------------------------------------------------------------ A4 Portföy Raporu
// Görünüm "Kurumsal Bülten" (ortak parçalar bulten.js, stil style.css → .rp-bulten); Model Raporu'nun stilini kullanmaz.
// Sayfa 1 (Özet): getiri, portföy bileşimi (Midas yatırımları, bankadaki TL tahvil ve eurobond, Türk lirası ve dolar
// nakit), değer köprüsü, portföy ile TEFAS Quant fon ve BES modelleri ve kıyaslar (aynı günler arasında).
// Sayfa 2 (Varlıklar): dağılım, katkılar ve varlık sınıfına göre pozisyonlar (tahvil ve nakit dahil), risk.
// Sayfa 3: portföy kaydının başladığı günden bu yana portföy, modeller ve kıyaslar; açıklamalar ve yasal uyarı.
// Sayfa 4 (yalnızca e-postadaki PDF): tahvil faizleri ve CDS, son 24 ay.
const DOC = "Kişisel Portföy Raporu";
const usd2 = (v) => (v == null || !isFinite(v) ? "—" : `$${num(v, 2)}`);
const dayFmt = (d) => `${d.slice(8, 10)}.${d.slice(5, 7)}`;
/** Günlük setteki bir serinin verilen günlerdeki değeri (ileri doldurulmuş). */
const valuesOn = (ds, v, days) => ffill(ds.dates, v, days);
/** Tam lira göstergesi: { value: "1.105.615", unit: "₺" } */
const tlKpi = (v, signed = false) => (v == null || !isFinite(v) ? { value: "—" } : { value: B.tl(v, signed).replace(/ ₺$/, ""), unit: "₺" });
/** İşaretli ve renkli hücre (yalnızca tablonun öncü sütununda, KARAR 4). */
const tonedTd = (v, text, d = 2) => B.td(B.toned(text, B.tone(v, d)), "r");
const dash = (v, text) => (v == null || !isFinite(v) ? B.td("—", "r na") : B.td(text, "r"));

// Sayfa 4 (Tahvil faizleri ve CDS, son 24 ay): yalnızca e-postayla giden PDF'te. Veriyi PDF basılırken GitHub'daki
// betik (scripts/market_yields.py) toplar ve window.__TQ_YIELDS__ olarak verir; tarayıcı bu kaynaklara doğrudan
// erişemediği için sitedeki rapor sayfası 3 sayfa kalır.
const MARKET = [
  { key: "TR2Y", label: "Türkiye 2 yıllık tahvil faizi", short: "TR 2 yıllık", sub: "TL" },
  { key: "EURO2Y", label: "Türkiye eurobond 2 yıllık faizi", short: "Eurobond 2 yıllık", sub: "dolar" },
  { key: "US2Y", label: "ABD 2 yıllık hazine faizi", short: "ABD 2 yıllık", sub: "dolar" },
  { key: "CDS5Y", label: "Türkiye 5 yıllık CDS", short: "CDS 5 yıllık", sub: "baz puan", bp: true },
];
const MARKET_MONTHS = 24;
const MARKET_LATE = 7; // gün: ay sonundan bundan eski değerin yanına tarihi yazılır (hafta sonu ve bayram boşluğu sayılmaz)
const hund = (v) => Math.round(v * 100 + Math.sign(v) * 1e-7); // yüzdenin 0,01'i (baz puan), ekrandaki yuvarlamayla aynı
const mktVal = (o, bp) => (!o ? "—" : bp ? num(o.v, 0) : `%${num(o.v, 2)}`);
// Ayın değeri: o ayın içinde, hedef günden (ay sonu; süren ayda raporun son günü) önceki son gözlem
function monthObs(series, key, target) {
  let hit = null;
  for (const p of series || []) if (p[0] >= `${key}-01` && p[0] <= target && (!hit || p[0] > hit[0])) hit = p;
  return hit ? { date: hit[0], v: Number(hit[1]) } : null;
}
/** Rapor ayıyla biten 24 ayın satırları (eskiden yeniye); PDF'e veri verilmediyse null. */
function marketMonths(rep) {
  const data = typeof window !== "undefined" ? window.__TQ_YIELDS__ : null;
  if (!data?.series || !rep.toDate) return null;
  let [y, mo] = rep.toDate.slice(0, 7).split("-").map(Number);
  const out = [];
  for (let i = 0; i < MARKET_MONTHS; i++) {
    const key = `${y}-${String(mo).padStart(2, "0")}`;
    const last = new Date(Date.UTC(y, mo, 0)).toISOString().slice(0, 10);
    const partial = i === 0 && !rep.complete && rep.toDate < last;
    const target = partial ? rep.toDate : last;
    out.unshift({ key, target, partial, obs: Object.fromEntries(MARKET.map((m) => [m.key, monthObs(data.series[m.key], key, target)])) });
    if (--mo === 0) { y -= 1; mo = 12; }
  }
  return out;
}
/** Tek göstergenin 24 aylık çizgisi (her gösterge kendi ölçeğinde); değer yazılmayan aylarda çizgi kesilir. */
function marketChart(rows, m) {
  const W = 337, H = 112, pad = { l: 26, r: 42, t: 7, b: 16 };  // W: sütun genişliği (px), yazılar bire bir basılır
  const vals = rows.map((r) => r.obs[m.key]?.v ?? null);
  const have = vals.filter((v) => v != null);
  if (!have.length) return B.empty("Bu dönemde değer yok.");
  const min = Math.min(...have), max = Math.max(...have);
  const raw = (max - min || Math.abs(max) * 0.05 || 1) / 3;
  const p10 = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((f) => f * p10).find((s) => s >= raw);
  const lo = Math.floor(min / step) * step, hi = Math.max(lo + step, Math.ceil(max / step) * step);
  const n = rows.length;
  const x = (i) => pad.l + (i / (n - 1)) * (W - pad.l - pad.r);
  const y = (v) => pad.t + (1 - (v - lo) / (hi - lo)) * (H - pad.t - pad.b);
  const ticks = [];
  for (let v = lo; v <= hi + step / 1e6; v += step) ticks.push(v);
  const td = step < 1 ? (step * 10) % 1 ? 2 : 1 : 0;
  const runs = [];
  vals.forEach((v, i) => { if (v == null) return; if (i && vals[i - 1] != null) runs[runs.length - 1].push(i); else runs.push([i]); });
  const gaps = have.length < n;
  const xt = rows.map((r, i) => [r.key, i]).filter(([k], i) => i === 0 || i === n - 1 || (k.endsWith("-01") && x(i) - x(0) > 34 && x(n - 1) - x(i) > 34));
  const li = vals.reduce((a, v, i) => (v == null ? a : i), -1);
  return `<svg class="kp-mchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(m.label)}, son ${n} ay">
    ${ticks.map((v) => `<line x1="${pad.l}" x2="${W - pad.r}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="grid"/>
      <text x="${pad.l - 6}" y="${(y(v) + 2.8).toFixed(1)}" text-anchor="end">${num(v, td)}</text>`).join("")}
    ${xt.map(([k, i]) => `<text x="${x(i).toFixed(1)}" y="${H - 3}" text-anchor="${i === 0 ? "start" : i === n - 1 ? "end" : "middle"}">${monthLabel(k + "-01")}</text>`).join("")}
    ${runs.filter((r) => r.length > 1).map((r) => `<polyline points="${r.map((i) => `${x(i).toFixed(1)},${y(vals[i]).toFixed(1)}`).join(" ")}"/>`).join("")}
    ${gaps ? vals.map((v, i) => (v == null ? "" : `<circle cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="1.8"/>`)).join("") : ""}
    <text x="${(x(li) + 5).toFixed(1)}" y="${(y(vals[li]) + 2.8).toFixed(1)}" class="end">${mktVal({ v: vals[li] }, m.bp)}</text>
  </svg>`;
}
function marketPage(rows, no, foot) {
  const n = rows.length, first = rows[0], last = rows[n - 1];
  const any = rows.some((r) => MARKET.some((m) => r.obs[m.key]));
  // Tarih sayının soluna yazılır: sayılar sağ kenarda hizalı kalır
  const late = (o, target) => (o && (Date.parse(target) - Date.parse(o.date)) / 864e5 > MARKET_LATE ? `<span class="na">(${dayFmt(o.date)})</span> ` : "");
  // Değişim tablodaki yuvarlanmış değerlerden: okuyucunun ilk ve son satırdan bulduğu farkla aynı olsun
  const change = (m) => {
    const a = first.obs[m.key], b = last.obs[m.key];
    if (!a || !b) return null;
    return m.bp ? Math.round(b.v) - Math.round(a.v) : hund(b.v) - hund(a.v);
  };
  const bpS = (v) => (v === 0 ? "değişmedi" : `${B.intS(v)} baz puan`);
  const span = `${R.monthLong(first.key + "-01")} – ${R.monthLong(last.key + "-01")}`;
  const cell = (r, m) => { const o = r.obs[m.key]; return o ? B.td({ html: `${late(o, r.target)}${mktVal(o, m.bp)}` }, "r") : B.td("—", "r na"); };
  const src = "Kaynak: İş Yatırım (gösterge tahvil faizi; günlük ve haftalık piyasa yorumları) ve ABD Hazinesi. Değerler bilgilendirme amaçlıdır; yatırım tavsiyesi değildir.";
  return B.page(`
    ${B.band("KİŞİSEL PORTFÖY RAPORU", "PİYASA")}
    ${B.pageTitle("Tahvil faizleri ve CDS", `${span} · ay sonu değerleri${last.partial ? ` (son ay ${dateTR(last.target)})` : ""}`)}
    ${B.kpis(MARKET.map((m) => { const o = last.obs[m.key], ch = change(m);
      return B.kpi({ label: m.short, value: mktVal(o, m.bp), sub: ch != null ? `${n} ayda ${bpS(ch)}` : o ? `${dateTR(o.date)} değeri` : "bu ay değer yok" }); }))}
    ${any ? `${B.section({ no: no(), title: `Son ${n} ay`, aside: "Her gösterge kendi ölçeğinde",
      body: `<div class="kp-mkt">${MARKET.map((m) => `<div><h3>${esc(m.label)} <span>· ${m.bp ? "baz puan" : `%, ${m.sub}`}</span></h3>${marketChart(rows, m)}</div>`).join("")}</div>` })}
    ${B.section({ no: no(), title: "Ay sonu değerleri", body: `${B.table({ phone: "fit", cls: "kp-yld", label: "Tahvil faizleri ve CDS, ay sonu değerleri",
      head: ["Ay", ...MARKET.map((m) => ({ t: m.short, cls: "r" }))],
      rows: rows.map((r) => B.tr([B.td(`${R.monthLong(r.key + "-01")}${r.partial ? "*" : ""}`), ...MARKET.map((m) => cell(r, m))])).join("") })}
      ${B.note(`Faizler yıllık yüzde, CDS baz puandır; değişim baz puandır (0,01 puan). Her ayın son işlem gününün değeri verilir${last.partial ? `; yıldızlı ay süren aydır, ${dateTR(last.target)} tarihine kadar` : ""}. `
        + "TR 2 yıllık: İş Yatırım gösterge tahvil faizi. ABD 2 yıllık: ABD Hazinesi. Eurobond 2 yıllık faiz ve 5 yıllık CDS İş Yatırım'ın herkese açık "
        + "günlük ve haftalık piyasa yorumlarından okunur: değer ayın son günlerinden önce yazılmışsa tarihi parantezde verilir, o ay hiç yazılmamışsa \"—\" görünür.")}` })}`
      : B.section({ no: no(), title: "Tahvil faizleri ve CDS", body: B.empty("Rapor basılırken tahvil faizi ve CDS kaynaklarına ulaşılamadı.") })}
    ${foot(4, src)}`);
}

// Portföy bileşimi: nerede duruyor (Midas, banka) ve hangi para biriminde (TL, dolar)
const MIX = [["invest", "Midas yatırımları"], ["bondTL", "TL tahvil"], ["bondFx", "Eurobond"], ["cashTL", "Nakit · Türk lirası"], ["cashUSD", "Nakit · Dolar"]]
  .map(([k, l], i) => [k, l, B.MIX_TONES[i]]);
const CLASS_ORDER = ["Fon", "Hisse", "ETF", "Kripto", "Tahvil", "Diğer"];
const CLASS_TITLE = { Fon: "Yatırım fonları", Hisse: "Hisse senetleri", ETF: "Borsa yatırım fonları (ETF)", Kripto: "Kripto varlıklar",
  Tahvil: "Tahvil ve eurobond · banka", Diğer: "Diğer varlıklar" };
const NO_SNAPSHOT = "Ay sonu pozisyon kaydı yok. Ay içinde Analiz Panel'i bir kez açmak kaydı oluşturur.";
const dimAfter = (text, extra) => ({ html: `${esc(text)}${extra ? ` <span class="na">· ${esc(extra)}</span>` : ""}` });

/** Portföy bileşimi: yığılmış çubuk + tablo (değer, pay, önceki ay sonu payı). */
function mixBlock(rep) {
  const now = rep.mix?.end, before = rep.mix?.start;
  if (!now || !(now.total > 0)) return B.empty(NO_SNAPSHOT);
  const share = (c, k) => (c?.total > 0 ? (c[k] / c.total) * 100 : null);
  const items = MIX.filter(([k]) => now[k] > 0.5 || (before?.[k] || 0) > 0.5);
  const sub = { invest: `${now.investCount} varlık`, bondTL: "banka", bondFx: "banka", cashUSD: now.usdAmount ? usd2(now.usdAmount) : "" };
  return `${B.stack(items.map(([k, label, color]) => ({ value: now[k] > 0.5 ? now[k] : 0, color, label })))}
    ${B.table({ phone: "fit", cls: "kp-mix", label: "Portföy bileşimi",
      head: ["Kalem", { t: "Değer", cls: "r kp-val" }, { t: "Pay", cls: "r kp-sh" }, { t: "Önceki ay", cls: "r kp-prev" }],
      rows: items.map(([k, label, color]) => B.tr([B.td({ html: B.sw(color) + dimAfter(label, sub[k]).html }), B.td(B.tl(now[k]), "r"),
        B.td(B.pct(share(now, k)), "r"), B.td(before ? B.pct(share(before, k)) : "—", "r na")])).join("")
        + B.tr([B.td(dimAfter("Toplam", now.date ? `${dateTR(now.date)} kaydı` : "")), B.td(B.tl(now.total), "r"), B.td("%100", "r"), B.td("")], "total") })}`;
}

/** Değer köprüsü: ay başı → hareketler (çubuklu) → ay sonu. */
function bridgeBlock(rows) {
  const sc = B.barScale(rows.filter((r) => !r.end).map((r) => r.value));
  return B.table({ phone: "fit", cls: "kp-bridge", label: "Değer köprüsü",
    head: [{ t: "Kalem", cls: "kp-item" }, "", { t: "Tutar", cls: "r kp-amt" }],
    rows: rows.map((r) => (r.end ? B.tr([B.td(r.label), B.td(""), B.td(B.tl(r.value), "r")], r.end)
      : B.tr([B.td(r.label), B.barCell(r.value, sc, { mini: true }), tonedTd(r.value, B.tl(r.value, true), 0)]))).join("") });
}

/** Varlık dağılımı: yığılmış çubuk + iki yarım tablo (grup, pay, önceki ay sonu payı). */
function allocationBlock(rep) {
  const total = rep.allocation.reduce((s, r) => s + r.value, 0);
  if (!rep.allocation.length) return B.empty(NO_SNAPSHOT);
  const tones = B.allocTones(rep.allocation.length);
  const rows = rep.allocation.map((r, i) => B.tr([B.td({ html: B.sw(tones[i]) + esc(r.label) }, "", r.label),
    B.td(total > 0 ? B.pct((r.value / total) * 100) : "—", "r"),
    ...(rep.hasStartSnapshot ? [B.td(r.startWeight != null ? B.pct(r.startWeight) : "yeni", "r na")] : [])]));
  const half = Math.ceil(rows.length / 2);
  const one = (part) => (part.length ? B.table({ phone: "fit", label: "Varlık dağılımı",
    head: ["Varlık grubu", { t: "Pay", cls: "r kp-sh" }, ...(rep.hasStartSnapshot ? [{ t: "Önceki ay", cls: "r kp-prev" }] : [])], rows: part.join("") }) : "");
  return `${B.stack(rep.allocation.map((r, i) => ({ value: r.value, color: tones[i], label: r.label })))}
    <div class="bl-split">${one(rows.slice(0, half))}${one(rows.slice(half))}</div>`;
}

/** Varlık sınıfına göre pozisyon tablosu: sınıf başlığı (toplam, pay), satırlar, nakit (TL ve dolar), toplam. */
function positionsTable(rep, store) {
  const showStart = rep.hasStartSnapshot;
  const live = rep.positions.filter((r) => !r.frozen);
  const frozenRows = rep.positions.filter((r) => r.frozen);
  const groups = CLASS_ORDER.map((g) => ({ g, rows: live.filter((r) => (CLASS_ORDER.includes(r.group) ? r.group : "Diğer") === g) }))
    .filter((x) => x.rows.length);
  const cash = rep.cashParts || { total: 0, tl: 0, usd: 0 };
  const cashRows = [
    cash.tl > 0.5 ? { name: "Türk lirası", value: cash.tl } : null,
    cash.usd > 0.5 ? { name: "Dolar", sub: rep.usdRate > 0 ? `${usd2(cash.usd / rep.usdRate)} · kur ${num(rep.usdRate, 2)}` : "TL karşılığı", value: cash.usd } : null,
  ].filter(Boolean);
  // Sayfaya sığsın: satır bütçesi aşılırsa her sınıfta en büyükler gösterilir, kalanı tek satırda toplanır
  const BUDGET = 30;
  const room = Math.max(groups.length * 3, BUDGET - groups.length - (cashRows.length ? cashRows.length + 1 : 0) - (rep.frozenCodes.length ? 1 : 0));
  const cap = (n) => (live.length > room ? Math.max(3, Math.floor((room * n) / live.length)) : n);
  const w = (v) => (rep.endTotal > 0 ? B.pct((v / rep.endTotal) * 100) : "—");
  const blank = (n) => Array.from({ length: n }, () => B.td(""));
  const row = (r) => {
    const name = r.group === "Fon" ? B.fundName(r.name || r.label) : r.name || r.label || "";
    const cur = (r.currency || "TRY") !== "TRY" ? ` <span class="cur">${esc(r.currency)}</span>` : "";
    const month = r.startWeight == null && r.monthPct == null ? B.td("yeni", "r na") : tonedTd(r.monthPct, B.pctS(r.monthPct, 1), 1);
    return B.tr([B.td(r.code, "code"), B.td({ html: esc(name) + cur }, "nm", r.name || r.label || ""),
      dash(r.units > 0 ? r.units : null, num(r.units, r.units < 10 ? 4 : 0)), B.td(B.tl(r.value), "r"), dash(r.weight, B.pct(r.weight)),
      showStart ? month : tonedTd(r.totalPLTRY, B.tl(r.totalPLTRY, true), 0), dash(r.totalPct, B.pctS(r.totalPct, 1)),
      r.group === "Fon" ? B.grade(fundGrade(store, r.code)) : B.td("")]);
  };
  const head = (title, n, value) => B.tr([`<td colspan="3">${esc(title)} <span class="n">${n}</span></td>`, B.td(B.tl(value), "r"), B.td(w(value), "r"), ...blank(3)], "grp");
  const body = groups.map(({ g, rows }) => {
    const n = cap(rows.length);
    const shown = rows.length > n ? rows.slice(0, n - 1) : rows, rest = rows.slice(shown.length);
    const restSum = rest.reduce((s, r) => s + r.value, 0);
    return head(CLASS_TITLE[g], rows.length, rows.reduce((s, r) => s + r.value, 0)) + shown.map(row).join("")
      + (rest.length ? B.tr([`<td colspan="3" class="nm">Diğer ${rest.length} varlık</td>`, B.td(B.tl(restSum), "r"), B.td(w(restSum), "r"), ...blank(3)]) : "");
  }).join("");
  const cashHtml = cashRows.length ? head("Nakit · Midas", cashRows.length, cash.total) + cashRows.map((c) => B.tr([B.td("NAKİT", "code"),
    B.td(dimAfter(c.name, c.sub), "nm"), B.td("—", "r na"), B.td(B.tl(c.value), "r"), B.td(w(c.value), "r"), ...blank(3)])).join("") : "";
  const frozenHtml = rep.frozenCodes.length ? B.tr([`<td colspan="3" class="nm">Temerrütte · hesaplara katılmaz: ${esc(rep.frozenCodes.join(", "))}</td>`,
    B.td(B.tl(rep.frozenValue || frozenRows.reduce((s, r) => s + r.value, 0)), "r na"), B.td("hariç", "r na"), ...blank(3)]) : "";
  return B.table({ cls: `kp-pos${live.some((r) => r.code.length > 6) ? " kp-isin" : ""}`, label: "Pozisyonlar",
    head: [{ t: "Kod", cls: "kp-code" }, "Varlık", { t: "Adet / nominal", cls: "r kp-units" }, { t: "Değer", cls: "r kp-val" }, { t: "Ağırlık", cls: "r kp-w" },
      { t: showStart ? "Ay içi" : "Toplam K/Z", cls: "r kp-mo" }, { t: "K/Z %", cls: "r kp-pl" }, { t: "Not", cls: "c w-g" }],
    rows: body + cashHtml + frozenHtml + B.tr([`<td colspan="3">Toplam${rep.frozenCodes.length ? " (temerrüt hariç)" : ""}</td>`, B.td(B.tl(rep.endTotal), "r"), B.td("%100", "r"), ...blank(3)], "total") });
}

function reportPages(rep, ds, store) {
  const m = rep.periods.month;
  const infl = rep.inflation || {};
  const shortNote = `Bu dönem için en az iki kayıtlı gün gerekiyor (ilk kayıt ${dateTR(rep.firstDate)}). Getiri ve kıyaslar sonraki işlem günlerinde dolacak.`;
  // Modeller portföyle aynı günlerde: ay (önceki ayın son kaydı → ayın son kaydı), yılbaşı ve başlangıç (ilk kayıt)
  const span = (k, p) => (p && ds ? spanRet(ds, ds.series[k], p.startDate, p.endDate) : null);
  const models = (ds?.models || []).map((x) => ({ key: x.key, label: x.kind === "fon" ? `${x.label} modeli` : x.label,
    month: span(x.key, rep.periods.month), ytd: span(x.key, rep.periods.ytd), inception: span(x.key, rep.periods.inception) }));
  const real = rep.comparisonRows[0]?.realMonth;
  const change = m ? m.endValue - m.startValue : null;
  const generated = new Intl.DateTimeFormat("tr-TR", { dateStyle: "long", timeZone: "Europe/Istanbul" }).format(new Date());
  const generatedShort = dateTR(istanbulToday());
  const mktRows = marketMonths(rep);
  const total = mktRows ? 4 : 3;
  const mixNow = rep.mix?.end;
  const hasBonds = (mixNow?.bondTL || 0) + (mixNow?.bondFx || 0) > 0.5 || Boolean(m && (m.bondIn > 0.5 || m.bondOut > 0.5));
  const hasUsd = rep.cashParts?.usd > 0.5;
  const periodText = m ? `${dateTR(m.startDate)} – ${dateTR(m.endDate)}` : rep.label;
  const assetsText = `${rep.risk.positionCount || 0} varlık${rep.cashParts?.total > 0.5 ? " ve nakit" : ""}${rep.frozenCodes.length ? ` (+${rep.frozenCodes.length} temerrütte)` : ""}`;
  const no = B.numbering();
  const band = (edition) => B.band("KİŞİSEL PORTFÖY RAPORU", edition);
  const foot = (n, src) => B.footer({ src, doc: DOC, line: `Kişiye özeldir · ${generatedShort}`, page: n, total });
  const footText = "Kaynak: Analiz (Midas adet ve fiyatları, günlük değer kaydı, banka tahvil dekontları), TEFAS, Yahoo Finance ve TCMB. Getiriler zaman ağırlıklıdır; para yatırma, çekme, tahvil alışı ve bankaya geçen kupon getiri sayılmaz. Yatırım tavsiyesi değildir.";

  // Özet cümleler (Analiz kuralları + modeller + tahvil ve nakit)
  const insights = [];
  const fmt = (v) => B.pctS(v, 2);
  const pts = (v) => `${num(Math.abs(v), 1)} puan`;
  const near = (v) => Math.abs(v) < 0.05; // tek ondalıkta 0,0 puan: "aynı düzeyde" yazılır
  const bm = (key) => rep.comparisonRows.find((r) => r.key === key)?.month;
  if (m?.twr != null) {
    insights.push(`Portföy bu ay para giriş ve çıkışları hariç ${fmt(m.twr)} getiri sağladı${real != null ? `; enflasyondan arındırılmış (reel) getiri ${fmt(real)}` : ""}.`);
    const bestModel = models.filter((x) => x.month != null).sort((a, b) => b.month - a.month)[0];
    if (bestModel) {
      const diff = m.twr - bestModel.month;
      insights.push(`TEFAS Quant modelleri içinde ayın en iyisi ${bestModel.label} (${fmt(bestModel.month)}); ${near(diff) ? "portföy aynı düzeyde" : `portföy ${pts(diff)} ${diff >= 0 ? "önde" : "geride"}`}.`);
    }
    const parts = [["BIST100", "BIST 100"], ["SP500TL", "S&P 500"], ["PARAPIYASASI", "PPF ortalaması"], ["MEVDUAT", "mevduat"]].filter(([k]) => bm(k) != null);
    if (parts.length) {
      const ppf = bm("PARAPIYASASI");
      insights.push(`Kıyaslar: ${parts.map(([k, l]) => `${l} ${fmt(bm(k))}`).join(", ")}${ppf != null ? `; portföy ${near(m.twr - ppf) ? "PPF ortalamasıyla aynı düzeyde" : `PPF ortalamasının ${pts(m.twr - ppf)} ${m.twr - ppf >= 0 ? "önünde" : "gerisinde"}`}` : ""}.`);
    }
  }
  if (mixNow?.total > 0 && mixNow.bondTL + mixNow.bondFx > 0.5) {
    const sh = (v) => `%${num((v / mixNow.total) * 100, 1)}`;
    const kinds = [mixNow.bondTL > 0.5 ? `TL tahvil ${sh(mixNow.bondTL)}` : "", mixNow.bondFx > 0.5 ? `eurobond ${sh(mixNow.bondFx)}` : ""].filter(Boolean).join(", ");
    insights.push(`Bankadaki tahviller portföyün ${sh(mixNow.bondTL + mixNow.bondFx)} kadarı (${kinds})${m?.coupons > 0.5 ? `; bu ay ${tl(m.coupons)} kupon bankaya geçti` : ""}${m?.bondIn > 0.5 ? `; bu ay ${tl(m.bondIn)} tutarında tahvil alındı` : ""}.`);
  }
  if (mixNow?.cashUSD > 0.5) {
    insights.push(`Nakit ${tl(mixNow.cashTL + mixNow.cashUSD)}; bunun ${mixNow.usdAmount ? `${usd2(mixNow.usdAmount)} (${tl(mixNow.cashUSD)})` : tl(mixNow.cashUSD)} kadarı dolar, her gün o günün kuruyla değerlenir.`);
  }
  if (rep.winners[0]) insights.push(`Ayın en çok kazandıranı ${rep.winners[0].code} (${tlS(rep.winners[0].contribution)})${rep.losers[0] ? `, en çok kaybettireni ${rep.losers[0].code} (${tlS(rep.losers[0].contribution)})` : ""}.`);
  if (rep.risk.largestWeight > 40) insights.push(`Tek varlığın (${rep.risk.largestCode}) portföydeki payı %${num(rep.risk.largestWeight, 0)}; yoğunlaşma yüksek.`);

  // ------------------------------------------------ sayfa 1: özet
  const cmpRows = rep.comparisonRows.filter((r) => r.key !== "TUFE" || r.month != null);
  const incT = rep.comparisonRows.find((r) => r.key === "TUFE")?.inception;
  const rl = (v, t) => (v != null && t != null ? ((1 + v / 100) / (1 + t / 100) - 1) * 100 : null);
  const cpiStar = Object.values(rep.inflationEstimated).some(Boolean);
  const pr = rep.comparisonRows[0] || {};
  const lead = { label: "Portföyüm", month: pr.month, realMonth: pr.realMonth, ytd: pr.ytd, inception: pr.inception, realInception: pr.realInception };
  const modelRows = models.map((x) => ({ label: x.label, month: x.month, realMonth: rl(x.month, infl.month), ytd: x.ytd, inception: x.inception, realInception: rl(x.inception, incT) }));
  const benchRows = cmpRows.slice(1).map((r) => ({ ...r, label: r.key === "TUFE" && cpiStar ? `${r.label}*` : r.label }));
  const sc = B.barScale([lead, ...modelRows, ...benchRows].map((r) => r.month));
  const retRow = (r, cls = "") => B.tr([B.td(r.label), r.month == null ? B.td("—", "r na") : tonedTd(r.month, B.pctS(r.month, 2)), B.barCell(r.month, sc, { mini: true }),
    ...[r.realMonth, r.ytd, r.inception, r.realInception].map((v) => dash(v, B.pctS(v, 2)))], cls);
  const returns = B.table({ cls: "kp-ret", label: "Getiri ve kıyaslar",
    head: ["Portföy / model / kıyas", { t: "Bu ay", cls: "r kp-m" }, { t: "", cls: "kp-bar" }, { t: "Bu ay reel", cls: "r kp-r" }, { t: "Yılbaşından", cls: "r kp-r" },
      { t: "Başlangıçtan", cls: "r kp-i" }, { t: "Başl. reel", cls: "r kp-r" }],
    rows: retRow(lead, "lead") + (modelRows.length ? B.grpRow("TEFAS Quant modelleri", 7) + modelRows.map((r) => retRow(r)).join("") : "")
      + (benchRows.length ? B.grpRow("Kıyaslar", 7) + benchRows.map((r) => retRow(r)).join("") : "") });
  const bridge = m ? [
    { label: "Ay başı değeri", value: m.startValue, end: "lead" },
    { label: "Yatırılan para", value: m.deposits },
    { label: "Çekilen para", value: -m.withdrawals },
    ...(m.bondIn > 0.5 ? [{ label: "Tahvil alışı (bankadan)", value: m.bondIn }] : []),
    ...(m.bondOut > 0.5 ? [{ label: m.bondOut - m.coupons > 0.5 ? "Kupon ve anapara (bankaya)" : "Kupon (bankaya geçen)", value: -m.bondOut }] : []),
    { label: "Temettü", value: m.dividends },
    ...(Math.abs(m.transfers || 0) > 0.5 ? [{ label: "Temerrütteki fondan aktarım", value: m.transfers }] : []),
    { label: "Piyasa etkisi", value: m.market },
    { label: "Ay sonu değeri", value: m.endValue, end: "total" },
  ] : [];
  const netIn = m ? m.deposits - m.withdrawals + m.bondIn - m.bondOut : null;
  const cd = rep.chart.dates;
  const rebase0 = (v) => { const b = v.find((x) => x != null); return v.map((x) => (x == null || !b ? null : (x / b) * 100)); };
  const chartLines = [
    ...rep.chart.series.filter((s) => ["PORTFOY", "PARAPIYASASI", "GRAMALTIN", "BIST100"].includes(s.key)).map((s) => ({
      name: s.key === "PORTFOY" ? "Portföyüm" : s.key === "PARAPIYASASI" ? "PPF" : s.key === "BIST100" ? "BIST 100" : s.label, values: s.values,
      kind: s.key === "PORTFOY" ? "lead" : s.key === "GRAMALTIN" ? "gold" : "bench" })),
    ...(ds ? ds.models.map((x) => ({ name: x.label, values: rebase0(valuesOn(ds, ds.series[x.key], cd)), kind: "model" })) : []),
  ];
  const warns = [rep.snapWarn, rep.bondError ? "Tahviller bu raporda hesaplanamadı (Analiz kur verisi okunamadı); değerler yalnızca Midas'tır." : ""].filter(Boolean);
  const hasChart = m && cd.length >= 3;

  const page1 = B.page(`
    ${band(rep.complete ? "AYLIK RAPOR" : "ARA RAPOR")}
    ${B.head(`${rep.label} Portföy Raporu`, `${assetsText} · ilk kayıt ${dateTR(rep.firstDate)}`,
      [["Dönem", periodText], ["Rapor tarihi", generated], ["Gizlilik", "Kişiye özel"]])}
    ${B.kpis([
      B.kpi({ label: "Ay sonu değeri", ...tlKpi(m?.endValue ?? rep.endTotal), sub: change != null ? `${B.tl(change, true)} değişim${rep.frozenCodes.length ? " · temerrüt hariç" : ""}` : "ay başı kaydı bekleniyor" }),
      B.kpi({ label: "Aylık getiri", value: B.pctS(m?.twr, 2), tone: B.tone(m?.twr, 2), sub: "para hareketlerinden arındırılmış" }),
      B.kpi({ label: "Reel getiri", value: B.pctS(real, 2), tone: B.tone(real, 2), sub: rep.inflationPending && real == null ? "TÜFE verisi yok"
        : `${rep.inflationEstimated.month ? "tahmini TÜFE" : "TÜFE"} (${B.pctS(infl.month, 2)}) düşülmüş` }),
      B.kpi({ label: "Net para girişi", ...tlKpi(netIn, true), sub: m && (m.bondIn > 0.5 || m.bondOut > 0.5)
        ? `Midas ${B.tl(m.deposits - m.withdrawals, true)} · tahvil ${B.tl(m.bondIn - m.bondOut, true)}` : `temettü ${B.tl(m?.dividends || 0)}` }),
    ])}
    ${warns.map(B.warn).join("")}
    ${B.section({ no: no(), title: "Özet", body: insights.length ? B.list(insights) : B.empty("Ay ilerledikçe öne çıkan gelişmeler burada özetlenir.") })}
    ${B.cols(B.section({ no: no(), title: "Portföy bileşimi", body: mixBlock(rep) }),
      B.section({ no: no(), title: "Değer köprüsü", aside: m ? periodText : "", body: m ? bridgeBlock(bridge) : B.empty(shortNote) }))}
    ${B.section({ no: no(), title: "Getiri ve kıyaslar", body: `${returns}
      ${B.note(`Yılbaşı ve başlangıç sütunları ${dateTR(rep.firstDate)} tarihli ilk kayıttan itibaren hesaplanır; modeller portföyle aynı günler arasında ölçülür. `
        + `TÜFE ölçüldüğü aya göredir (${rep.label} satırı ${rep.label} enflasyonu).${cpiStar ? ` ${cpiNote(rep.cpiKnownTo)}` : ""}`
        + `${rep.frozenCodes.length ? ` Portföy değeri ve getiri ${rep.frozenCodes.join(", ")} (temerrüt) hariçtir.` : ""}${rep.cutNote ? ` ${rep.cutNote}` : ""}`)}` })}
    ${B.section({ no: no(), title: "Dönem içi seyir", aside: hasChart ? `başlangıç (${dateTR(cd[0])}) = 100` : "", cls: hasChart ? "bl-grow" : "",
      body: hasChart ? B.lineChart({ dates: cd, series: chartLines, fill: true, xLabel: dayFmt, aria: "Portföy, modeller ve kıyaslar, dönem içi seyir" })
        : B.empty(m ? `Grafik için en az 3 kayıtlı gün gerekiyor (şu an ${cd.length}); kayıtlar ${dateTR(rep.firstDate)} tarihinde başladı.` : shortNote) })}
    ${foot(1, footText)}`);

  // ------------------------------------------------ sayfa 2: varlıklar
  const risk = rep.risk;
  const moversNote = rep.hasStartSnapshot ? "Bu ay yok." : "Varlık bazında katkı, önceki ay sonu pozisyon kaydı oluşunca görünür.";
  const movers = (rows, label) => (rows.length ? B.table({ phone: "fit", cls: "kp-movers", label,
    head: [{ t: "#", cls: "r w-rk" }, "Varlık", { t: "Katkı", cls: "r kp-val" }, { t: "Ay içi", cls: "r kp-prev" }],
    rows: rows.map((r, i) => B.tr([B.td(i + 1, "rk"), B.td({ html: `<b>${esc(r.code)}</b> <span class="na">${esc(r.group === "Fon" || r.group === "Tahvil" ? String(r.label || "").split(" · ")[0] : r.name || r.label || "")}</span>` }, "", r.name || r.label || ""),
      B.td(B.tl(r.contribution, true), "r"), dash(r.monthPct, B.pctS(r.monthPct, 1))])).join("") }) : B.empty(moversNote));
  const page2 = B.page(`
    ${band("VARLIKLAR")}
    ${B.pageTitle("Pozisyonlar, dağılım ve risk", `${rep.label} · ${periodText} · ${assetsText}`)}
    ${B.kpis([
      B.kpi({ label: "En büyük pozisyon", value: risk.largestCode || "—", sub: risk.largestWeight != null ? `portföydeki payı ${B.pct(risk.largestWeight)}` : "" }),
      B.kpi({ label: "İlk 3 varlık", value: B.pct(risk.top3Weight), sub: `${risk.positionCount} varlık içinde${rep.frozenCodes.length ? " · temerrüt hariç" : ""}` }),
      B.kpi({ label: "En büyük düşüş", value: B.pctS(risk.maxDrawdown, 2), tone: B.tone(risk.maxDrawdown, 2), sub: "ay içi, zirveden" }),
      B.kpi({ label: "Tahmini stopaj", ...tlKpi(rep.stopajTotal), sub: "satışta fon kârından" }),
    ])}
    ${rep.snapWarn ? B.warn(rep.snapWarn) : ""}
    ${B.section({ no: no(), title: "Varlık dağılımı", body: allocationBlock(rep) })}
    ${B.cols(B.section({ no: no(), title: "En çok kazandıranlar", body: movers(rep.winners, "En çok kazandıranlar") }),
      B.section({ no: no(), title: "En çok kaybettirenler", body: movers(rep.losers, "En çok kaybettirenler") }))}
    ${B.section({ no: no(), title: "Pozisyonlar", aside: rep.snapshotDate ? `${dateTR(rep.snapshotDate)} kaydı` : "ay sonu kaydı",
      body: `${rep.positions.length || rep.cashParts?.total > 0.5 ? positionsTable(rep, store) : B.empty("Ay sonu pozisyon kaydı yok.")}
      ${risk.largestWeight > 40 ? B.warn(`Portföyün %${num(risk.largestWeight, 0)} kadarı tek varlıkta (${risk.largestCode}); bu varlıktaki bir gelişme portföyün tamamını belirgin şekilde etkiler.`) : ""}` })}
    ${foot(2, footText)}`);

  // ------------------------------------------------ sayfa 3: portföy kaydının başlangıcından bugüne + açıklamalar
  const notes = [
    `Değerler Analiz hesabına kaydedilen günlük toplamlardan gelir: Midas'taki hisse, fon ve ETF'ler, Türk lirası ve dolar nakit${rep.bondCount ? " ile bankadaki tahviller" : ""} (ilk kayıt ${dateTR(rep.firstDate)}); hafta sonları atlanır.`,
    hasBonds ? "Tahvil ve eurobondlar banka dekontundaki bilgilerle değerlenir (Analiz Panel ile aynı): değer iki kupon arasında sabittir, kâr kupon günlerinde yazılır. Alış günü bankadan gelen para yatırılan, kupon ve anapara bankaya geçtiği gün çekilen para sayılır; getiri bundan etkilenmez. Eurobondun TL karşılığı o günün kuruyladır." : "",
    hasUsd ? "Dolar nakit her gün o günün dolar kuruyla TL'ye çevrilir; kur farkı piyasa etkisine girer." : "",
    rep.frozenCodes.length ? `${rep.frozenCodes.join(", ")} temerrüttedir (toplam ${tl(rep.frozenValue)}, fiyatı Midas'taki değerde sabit): listede görünür, ama portföy değeri, getiri, ağırlık, dağılım, katkı ve risk hesaplarına katılmaz.` : "",
    "Not sütunu TEFAS fonlarının TEFAS Quant derecesidir (A+ en iyi). Model satırları Güvenli, Dengeli, Atak fon modelleri ile BES Koruyucu, Dengeli ve Büyüme modelleridir.",
    "Kıyaslar: BIST 100 ve S&P 500 (TL) temettü dahil; gram altın ve dolar (Yahoo Finance, TCMB); PPF ortalaması TEFAS para piyasası fonlarından; mevduat 3 aylık, stopaj sonrası; TLREF brüt; TÜFE TÜİK verisinden.",
    "Stopaj tahminidir: fonun alıştan bu yana kârı üzerinden (Analiz Panel ile aynı), hisse yoğun fonlarda %0, diğer fonlarda %17,5 (30.04.2024'ten önce alınmış paylarda daha düşük oranlar geçerli olduğu için üst sınırdır); portföy değerini etkilemez. Tahvil kuponları bu tahmine girmez.",
  ].filter(Boolean);
  const legal = "Bu rapor Analiz hesabındaki kayıtlardan otomatik hazırlanır; yalnızca kişisel bilgilendirme amaçlıdır ve kişiye özeldir. Yatırım tavsiyesi değildir. Tahmini rakamlar (stopaj, TÜFE*) kesin değildir; geçmiş getiri gelecekteki sonuçların göstergesi değildir.";
  const notesBlock = () => B.section({ no: no(), title: "Açıklamalar", body: `${B.list(notes, true)}<p class="bl-note kp-legal">${esc(legal)}</p>` });
  const p3head = `${band("MODEL KARŞILAŞTIRMASI")}
    ${B.pageTitle("Portföy, modeller ve kıyaslar", ds?.pfirst ? `Kaydın başlangıcından bugüne · ${dateTR(ds.pfirst)} – ${dateTR(ds.plast)}` : "Portföy kaydı henüz yok")}`;
  const p3foot = foot(3, `Portföy getirisi Analiz'in günlük değer kaydından, para giriş ve çıkışlarından arındırılarak hesaplanır; modeller ve kıyaslar aynı günler arasında ölçülür. Kayıt ${ds?.pfirst ? dateTR(ds.pfirst) : "—"} tarihinde başladığı için bu sayfa her gün uzar. Yatırım tavsiyesi değildir.`);
  let page3 = "";
  if (!ds || !ds.pfirst || ds.pdays < 2) {
    page3 = B.page(`${p3head}
      ${B.section({ no: no(), title: "Portföy ve modeller", body: B.empty("Karşılaştırma için en az iki kayıtlı gün gerekiyor.") })}
      ${notesBlock()}
      ${p3foot}`);
  } else {
    const from = ds.pfirst, to = ds.plast;
    const pR = spanRet(ds, ds.portfolio, from, to);
    const rows = [
      { name: "Portföyüm (gerçek)", self: true, v: ds.portfolio },
      ...ds.models.map((x) => ({ name: x.label, v: ds.series[x.key], key: x.key })),
      ...ds.bench.map((b) => ({ name: b.label, v: ds.series[b.key], bench: true, key: b.key })),
    ];
    const withRet = rows.map((r) => ({ ...r, r: tufeOrNull(r.key, spanRet(ds, r.v, from, to)) }));
    const bestM = withRet.filter((r) => !r.self && !r.bench && r.r != null).sort((a, b) => b.r - a.r)[0];
    const ppf = withRet.find((r) => r.key === "ppf")?.r, tufe = withRet.find((r) => r.key === "tufe")?.r;
    const months = monthRows(ds).slice(-6);
    const i0 = ds.dates.findIndex((x) => x >= from), i1 = ds.dates.findIndex((x) => x > to);
    const days = ds.dates.slice(i0, i1 < 0 ? undefined : i1);
    const reb = (v) => rebase0(v.slice(i0, i1 < 0 ? undefined : i1));
    // Bir yıla yakın ya da daha uzun kayıtta gün.ay yılı gizler: ay ve yıl yazılır (Ara 24)
    const xLabel = (Date.parse(to) - Date.parse(from)) / 864e5 > 300 ? (d) => monthLabel(d) : dayFmt;
    const diffText = (d) => (d == null ? "—" : B.sgn(d, 1) === 0 ? "portföyle aynı düzeyde" : `portföy ${pts(d)} ${d > 0 ? "önde" : "geride"}`);
    const diffKpi = (d) => (d == null ? { value: "—" } : { value: B.ptsS(d).replace(/ puan$/, ""), unit: "puan", tone: B.tone(d, 1) });
    const minus = (a, b) => (a == null || b == null ? null : a - b);
    const cpiText = (r, v, end) => (r.key === "tufe" ? tufeCell(ds, v, end) : B.pctS(v, 2));
    const row = (r) => B.tr([B.td(r.name),
      ...months.map((x) => { const v = tufeOrNull(r.key, spanRet(ds, r.v, x.from, x.to)); return dash(v, cpiText(r, v, x.to)); }),
      r.r == null ? B.td("—", "r na") : tonedTd(r.r, cpiText(r, r.r, to)),
      r.self ? B.td("—", "r na") : dash(minus(pR, r.r), B.ptsS(minus(pR, r.r), 2))], r.self ? "lead" : "");
    const span3 = months.length + 3;
    const tableNote = [months.some((x) => x.partial) ? `Yıldızlı ay sütunu süren aydır, ${dateTR(to)} tarihine kadar.` : "",
      PR.cpiEstimated(ds.cpiKnownTo, to) ? cpiNote(ds.cpiKnownTo) : "",
      rep.frozenCodes.length ? `Portföy getirisi ${rep.frozenCodes.join(", ")} (temerrüt) hariçtir.` : "", rep.cutNote || ""].filter(Boolean).join(" ");
    page3 = B.page(`${p3head}
      ${B.kpis([
        B.kpi({ label: "Portföy, kayıttan bu yana", value: B.pctS(pR, 2), tone: B.tone(pR, 2), sub: `${num(ds.pdays, 0)} kayıtlı gün` }),
        B.kpi({ label: `En iyi model: ${bestM?.name || "—"}`, value: B.pctS(bestM?.r, 2), tone: B.tone(bestM?.r, 2), sub: diffText(minus(pR, bestM?.r)) }),
        B.kpi({ label: "PPF'ye göre", ...diffKpi(minus(pR, ppf)), sub: `PPF ${B.pctS(ppf, 2)}` }),
        B.kpi({ label: "TÜFE'ye göre (reel)", ...diffKpi(minus(pR, tufe)), sub: tufe == null ? "TÜFE verisi yok" : `${PR.cpiEstimated(ds.cpiKnownTo, to) ? "tahmini " : ""}TÜFE ${B.pctS(tufe, 2)}` }),
      ])}
      ${B.section({ no: no(), title: "Birikimli getiri", aside: days.length >= 3 ? `${dateTR(from)} = 100` : "", cls: days.length >= 3 ? "bl-flex" : "",
        body: days.length >= 3 ? B.lineChart({ dates: days, fill: true, minHeight: 170, xLabel, aria: "Portföy, modeller ve kıyaslar, birikimli getiri", series: [
          { name: "Portföyüm", values: reb(ds.portfolio), kind: "lead" },
          ...ds.models.map((x) => ({ name: x.label, values: reb(ds.series[x.key]), kind: "model" })),
          ...ds.bench.map((b) => ({ name: b.label.replace(" ortalaması", ""), values: reb(ds.series[b.key]), kind: b.key === "gold" ? "gold" : "bench" })),
        ] }) : B.empty(`Grafik için en az 3 kayıtlı gün gerekiyor (şu an ${ds.pdays}).`) })}
      ${B.section({ no: no(), title: "Aylık getiriler ve kayıttan bu yana", aside: "Portföyün farkı: portföy getirisi eksi satırın getirisi", body: `${B.table({ cls: "kp-since", label: "Aylık getiriler ve kayıttan bu yana",
        head: ["Portföy / model / kıyas", ...months.map((x) => ({ t: `${monthLabel(x.month + "-01").split(" ")[0]} ${x.month.slice(0, 4)}${x.partial ? "*" : ""}`, title: R.monthLong(x.month + "-01"), cls: "r kp-mon" })),
          { t: "Kayıttan bu yana", cls: "r kp-since-c" }, { t: "Portföyün farkı", cls: "r kp-diff" }],
        rows: row(withRet[0]) + B.grpRow("TEFAS Quant modelleri", span3) + withRet.filter((r) => !r.self && !r.bench).map(row).join("")
          + B.grpRow("Kıyaslar", span3) + withRet.filter((r) => r.bench).map(row).join("") })}
        ${tableNote ? B.note(tableNote) : ""}` })}
      ${notesBlock()}
      ${p3foot}`);
  }
  return page1 + page2 + page3 + (mktRows ? marketPage(mktRows, no, foot) : "");
}

async function renderReport(app, store, route) {
  const d = await loadAll(app);
  if (!d) return;
  const { ps, pos } = d;
  const cc = await commonCut(ps.state);
  const st8 = cc.state;
  const history = st8.valueHistory || {}, snapshots = st8.monthlySnapshots || {};
  const flows = Array.isArray(st8.cashflows) ? st8.cashflows : [], dividends = Array.isArray(st8.dividends) ? st8.dividends : [];
  const months = PR.reportMonths(history, snapshots);
  const want = route?.params?.get("ay");
  const month = months.includes(want) ? want : PR.defaultMonth(history, snapshots);
  const ds = await dailySet(st8, cc.cut);
  const rep = PR.buildMonthlyReport({ month, history, flows, dividends, snapshots, az: pos.az });
  rep.cutNote = cutNote(cc);
  rep.bondCount = ps.bonds || 0;
  rep.bondError = Boolean(ps.bondError);
  // Pozisyon fotoğrafı kendi tarihindeki kayıtlı değerden belirgin farklıysa (Midas'ın eski taramasıyla kaydedilmiş,
  // değer kaydı sonradan düzeltilmiş) pozisyon ağırlıkları ve stopaj güncel değildir: uyarılır. İkisi de tahviller
  // katılmış haliyle karşılaştırılır (Analiz'in yeni fotoğraflarının toplamı tahvilleri içerir, günlük kayıt içermez).
  const base = ps.full || ps.raw;
  const sm = (base.monthlySnapshots || {})[month];
  const hv = sm?.date ? (base.valueHistory || {})[sm.date] : null;
  if (sm?.total > 0 && hv > 0 && Math.abs(sm.total / hv - 1) > 0.02) {
    rep.snapWarn = `Pozisyon fotoğrafı ${dateTR(sm.date)} tarihli ve toplamı (${tl(sm.total)}) o günün kayıtlı değerinden (${tl(hv)}) %${num(Math.abs(sm.total / hv - 1) * 100, 1)} farklı:
      fotoğraf Midas'ın eski taramasıyla kaydedilmiş. Pozisyon ağırlıkları ve tahmini stopaj güncel değil; Analiz'de Midas'tan yeniden okuyup Panel'i açınca düzelir.`;
  }

  app.innerHTML = `
  <div class="rp-toolbar no-print">
    <div><h2>Kişisel portföy raporu</h2>
      <p class="dim">Analiz'in aylık portföy raporu + TEFAS Quant model portföyleri · PDF için yazdırma penceresinde "PDF olarak kaydet"</p></div>
    <div class="rp-actions"><a class="btn" href="#/portfoykarsilastir">← Portföyüm ve Modeller</a>
      <select id="prMonth" aria-label="Rapor ayı">${months.map((mo) => `<option value="${mo}" ${mo === month ? "selected" : ""}>${PR.monthLabel(mo)}</option>`).join("")}</select>
      <button class="btn btn-primary" id="prPrint" type="button">⤓ PDF olarak indir</button></div>
  </div>
  <div class="rp-doc rp-bulten">${reportPages(rep, ds, store)}</div>`;
  const fitted = B.autoFit(app.querySelector(".rp-doc"));
  app.querySelector("#prMonth")?.addEventListener("change", (e) => { location.hash = `#/portfoyrapor?ay=${e.target.value}`; });
  app.querySelector("#prPrint").addEventListener("click", async () => {
    await loadReportFont();
    const prev = document.title;
    document.title = `TEFAS-Quant-Portfoy-Raporu-${month}`;  // PDF dosya adı
    window.print();
    setTimeout(() => (document.title = prev), 500);
  });
  await fitted;  // __TQ_READY__ yazı tipi yüklenip sayfalar sığdırıldıktan sonra verilir (CI PDF basımı bekler)
}

export async function render(app, route, store) {
  window.__TQ_READY__ = false;
  try {
    if (route.view === "portfoyrapor") await renderReport(app, store, route);
    else await renderCompare(app, store);
  } finally {
    window.__TQ_READY__ = true;  // CI PDF basımı bu bayrağı bekler
  }
}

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
import { esc, num, dateTR, monthLabel } from "../util.js";
import { lineChart } from "../chart.js";
import * as R from "./modelreport.js";
import * as PR from "../portfolio-report.js";
import * as PB from "../portfolio-bonds.js";
import { supabaseClient } from "../supabase.js";

const ANALIZ = new URL("/Analiz/", "https://valaiso.github.io").href;
const LOCAL_KEY = "tefas-portfoy-v1";
const MODEL_COLORS = { guvenli: "#0b7a45", dengeli: "#1f5fbf", atak: "#db2777", bes: "#0891b2",
  bes_koruyucu: "#64748b", bes_dengeli: "#0891b2", bes_buyume: "#7c2d12" };
const PORT_COLOR = "#0b2a5b";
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
    }));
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

/** Bir serinin [from, to] arasındaki getirisi (%): from'dan sonraki ilk dolu gün → to'ya kadarki son dolu gün. */
function spanRet(ds, v, from, to) {
  let a = null, b = null;
  for (let i = 0; i < ds.dates.length; i++) {
    const d = ds.dates[i];
    if (d < from || d > to || v[i] == null) continue;
    if (a == null) a = v[i];
    b = v[i];
  }
  return a && b ? (b / a - 1) * 100 : null;
}
const isoMinus = (iso, { days = 0, months = 0 }) => {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() - days);
  d.setUTCMonth(d.getUTCMonth() - months);
  return d.toISOString().slice(0, 10);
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
    const start = w[2] ? isoMinus(end, w[2]) : (ds.pfirst || ds.dates[0]);
    // Model ve kıyaslar dönem başında 100'den başlar. Portföy kaydı dönemin içinde başlıyorsa portföy çizgisi
    // o gün PPF'nin seviyesinden başlatılır (kısa geçmişli fon için yaygın gösterim); hepsi tek noktada sıkışmaz.
    const late = ds.pfirst && ds.pfirst > start;
    const i0 = ds.dates.findIndex((x) => x >= start);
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
// Sayfa 1 (Özet): getiri, portföy bileşimi (Midas yatırımları, bankadaki TL tahvil ve eurobond, Türk lirası ve dolar
// nakit), değer köprüsü, portföy ile TEFAS Quant fon ve BES modelleri ve kıyaslar (aynı günler arasında).
// Sayfa 2 (Varlıklar): dağılım, katkılar ve varlık sınıfına göre pozisyonlar (tahvil ve nakit dahil), risk.
// Sayfa 3: portföy kaydının başladığı günden bu yana portföy, modeller ve kıyaslar; açıklamalar ve yasal uyarı.
// Sayfa 4 (yalnızca e-postadaki PDF): tahvil faizleri ve CDS, son 24 ay.
const pctP = (v, d = 2) => (v == null || !isFinite(v) ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}%${num(Math.abs(v), d)}`);
const pctW = (v, d = 1) => (v == null || !isFinite(v) ? "—" : `%${num(v, d)}`);
const usd2 = (v) => (v == null || !isFinite(v) ? "—" : `$${num(v, 2)}`);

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
  const W = 368, H = 104, pad = { l: 28, r: 44, t: 7, b: 15 };
  const vals = rows.map((r) => r.obs[m.key]?.v ?? null);
  const have = vals.filter((v) => v != null);
  if (!have.length) return `<div class="pa-mkt-none">Bu dönemde değer yok</div>`;
  const min = Math.min(...have), max = Math.max(...have);
  const raw = (max - min || Math.abs(max) * 0.05 || 1) / 3;
  const p10 = 10 ** Math.floor(Math.log10(raw));
  const st = [1, 2, 2.5, 5, 10].map((f) => f * p10).find((s) => s >= raw);
  const lo = Math.floor(min / st) * st, hi = Math.max(lo + st, Math.ceil(max / st) * st);
  const n = rows.length;
  const x = (i) => pad.l + (i / (n - 1)) * (W - pad.l - pad.r);
  const y = (v) => pad.t + (1 - (v - lo) / (hi - lo)) * (H - pad.t - pad.b);
  const ticks = [];
  for (let v = lo; v <= hi + st / 1e6; v += st) ticks.push(v);
  const td = st < 1 ? (st * 10) % 1 ? 2 : 1 : 0;
  const runs = [];
  vals.forEach((v, i) => { if (v == null) return; if (i && vals[i - 1] != null) runs[runs.length - 1].push(i); else runs.push([i]); });
  const gaps = have.length < n;
  const xt = rows.map((r, i) => [r.key, i]).filter(([k], i) => i === 0 || i === n - 1 || (k.endsWith("-01") && x(i) - x(0) > 34 && x(n - 1) - x(i) > 34));
  const li = vals.reduce((a, v, i) => (v == null ? a : i), -1);
  return `<svg class="mr-chart pa-mchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(m.label)}, son ${n} ay">
    ${ticks.map((v) => `<line x1="${pad.l}" x2="${W - pad.r}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="grid"/>
      <text x="${pad.l - 4}" y="${(y(v) + 2.6).toFixed(1)}" text-anchor="end">${num(v, td)}</text>`).join("")}
    ${xt.map(([k, i]) => `<text x="${x(i).toFixed(1)}" y="${H - 3}" text-anchor="${i === 0 ? "start" : i === n - 1 ? "end" : "middle"}">${monthLabel(k + "-01")}</text>`).join("")}
    ${runs.filter((r) => r.length > 1).map((r) => `<polyline points="${r.map((i) => `${x(i).toFixed(1)},${y(vals[i]).toFixed(1)}`).join(" ")}" fill="none" stroke="#0b2545" stroke-width="1.6" stroke-linejoin="round"/>`).join("")}
    ${gaps ? vals.map((v, i) => (v == null ? "" : `<circle cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="2.2" fill="#0b2545"/>`)).join("") : ""}
    <text x="${(x(li) + 5).toFixed(1)}" y="${(y(vals[li]) + 2.8).toFixed(1)}" class="end">${mktVal({ v: vals[li] }, m.bp)}</text>
  </svg>`;
}
function marketPage(rows, rep, cover, foot) {
  const n = rows.length, first = rows[0], last = rows[n - 1];
  const any = rows.some((r) => MARKET.some((m) => r.obs[m.key]));
  const late = (o, target) => (o && (Date.parse(target) - Date.parse(o.date)) / 864e5 > MARKET_LATE ? ` <span class="dim">(${dayFmt(o.date)})</span>` : "");
  // Değişim tablodaki yuvarlanmış değerlerden: okuyucunun ilk ve son satırdan bulduğu farkla aynı olsun
  const change = (m) => {
    const a = first.obs[m.key], b = last.obs[m.key];
    if (!a || !b) return null;
    return m.bp ? Math.round(b.v) - Math.round(a.v) : hund(b.v) - hund(a.v);
  };
  const bpS = (v) => (v == null ? "" : v === 0 ? "değişmedi" : `${v > 0 ? "+" : "−"}${num(Math.abs(v), 0)} baz puan`);
  const span = `${R.monthLong(first.key + "-01")} – ${R.monthLong(last.key + "-01")}`;
  return `<article class="rp-page">
    ${cover("PİYASA", "Tahvil Faizleri ve CDS", `Son ${n} ay · ${span} · ay sonu değerleri${last.partial ? ` (${R.monthLong(last.key + "-01")} için ${dateTR(last.target)})` : ""}`)}
    <div class="rp-kpis">
      ${MARKET.map((m) => { const o = last.obs[m.key], ch = change(m);
        return pa.kpi(m.short, mktVal(o, m.bp), ch != null ? `${n} ayda ${bpS(ch)}` : o ? `${dateTR(o.date)} değeri` : "bu ay değer yok"); }).join("")}
    </div>
    ${any ? `${pa.block(`Son ${n} ay`, "brand", `<div class="pa-mkt-grid">${MARKET.map((m) => `<div><h4>${m.label} <span class="dim">· ${m.bp ? "baz puan" : `%, ${m.sub}`}</span></h4>${marketChart(rows, m)}</div>`).join("")}</div>`)}
    ${pa.block("Ay sonu değerleri", "brand", `<table class="rp-table pa-mkt">
      <thead><tr><th>Ay</th>${MARKET.map((m) => `<th class="r">${m.short}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r) => `<tr><td>${R.monthLong(r.key + "-01")}${r.partial ? "*" : ""}</td>${MARKET.map((m) => `<td class="r num">${mktVal(r.obs[m.key], m.bp)}${late(r.obs[m.key], r.target)}</td>`).join("")}</tr>`).join("")}</tbody></table>
      <p class="pa-note">Faizler yıllık yüzde, CDS baz puandır; değişim baz puandır (0,01 puan). Her ayın son işlem gününün değeri verilir${last.partial ? `; yıldızlı ay süren aydır, ${dateTR(last.target)} tarihine kadar` : ""}.
        TR 2 yıllık: İş Yatırım gösterge tahvil faizi. ABD 2 yıllık: ABD Hazinesi. Eurobond 2 yıllık faiz ve 5 yıllık CDS İş Yatırım'ın herkese açık
        günlük ve haftalık piyasa yorumlarından okunur: değer ayın son günlerinden önce yazılmışsa tarihi parantezde verilir, o ay hiç yazılmamışsa "—" görünür.</p>`)}`
      : pa.block("Tahvil faizleri ve CDS", "brand", pa.empty("Rapor basılırken tahvil faizi ve CDS kaynaklarına ulaşılamadı."))}
    ${foot(4, "Kaynak: İş Yatırım (gösterge tahvil faizi; günlük ve haftalık piyasa yorumları) ve ABD Hazinesi. Değerler bilgilendirme amaçlıdır; yatırım tavsiyesi değildir.")}
  </article>`;
}

const pa = {
  block: (title, dot, body, cls = "") => `<section class="rp-block${cls ? ` ${cls}` : ""}"><h3><span class="rp-dot ${dot || "brand"}"></span>${title}</h3>${body}</section>`,
  empty: (t) => `<div class="pa-empty">${esc(t)}</div>`,
  kpi: (label, value, sub, tone = "") => `<div class="${tone}"><span>${label}</span><b>${value}</b>${sub ? `<em>${sub}</em>` : ""}</div>`,
  diverging(rows, fmt) {
    const max = Math.max(1e-9, ...rows.filter((r) => !r.total).map((r) => Math.abs(r.value || 0)));
    return `<div class="pa-cats">${rows.map((r) => `<div class="pa-cat${r.main ? " main" : ""}${r.total ? " total" : ""}${r.model ? " model" : ""}">
      <span class="pa-cat-name">${esc(r.label)}</span>
      ${r.total ? "<span></span>" : `<span class="rp-cat-track"><span class="rp-cat-mid"></span>${r.value != null && Math.abs(r.value) > 1e-9
        ? `<i class="${r.value >= 0 ? "up" : "down"}" style="width:${((Math.abs(r.value) / max) * 50).toFixed(1)}%"></i>` : ""}</span>`}
      <span class="pa-cat-val ${r.total ? "" : R.tone(r.value)}">${r.value != null && isFinite(r.value) ? fmt(r.value, r) : "—"}</span></div>`).join("")}</div>`;
  },
  /** Tablo hücresinde ortadan iki yöne küçük çubuk. */
  bar(v, max) {
    if (v == null || !isFinite(v) || !(max > 0)) return "";
    return `<span class="pa-mbar"><span class="pa-mbar-mid"></span><i class="${v >= 0 ? "up" : "down"}" style="width:${Math.min(50, (Math.abs(v) / max) * 50).toFixed(1)}%"></i></span>`;
  },
};
// Dağılım renkleri: lacivert-mavi ailesi, altın ve gri tonları (resmi; baskıda da ayırt edilir)
const ALLOC_COLORS = ["#0b2545", "#1d5c96", "#6fa3d2", "#b08d57", "#2f6f6a", "#8a96a8", "#dcc69f", "#3d4f66", "#7fb3ae", "#c9d6e8"];
// Portföy bileşimi: nerede duruyor (Midas, banka) ve hangi para biriminde (TL, dolar)
const MIX = [
  ["invest", "Midas yatırımları", "#0b2545"],
  ["bondTL", "TL tahvil", "#1d5c96"],
  ["bondFx", "Eurobond", "#6fa3d2"],
  ["cashTL", "Nakit · Türk lirası", "#b08d57"],
  ["cashUSD", "Nakit · Dolar", "#dcc69f"],
];
const CLASS_ORDER = ["Fon", "Hisse", "ETF", "Kripto", "Tahvil", "Diğer"];
const CLASS_TITLE = { Fon: "Yatırım fonları", Hisse: "Hisse senetleri", ETF: "Borsa yatırım fonları (ETF)", Kripto: "Kripto varlıklar",
  Tahvil: "Tahvil ve eurobond · banka", Diğer: "Diğer varlıklar" };

const dayFmt = (d) => `${d.slice(8, 10)}.${d.slice(5, 7)}`;
/** Günlük setteki bir serinin verilen günlerdeki değeri (ileri doldurulmuş). */
const valuesOn = (ds, v, days) => ffill(ds.dates, v, days);

/** Portföy bileşimi: yığılmış çubuk + tablo (değer, pay, önceki ay sonu payı). */
function mixBlock(rep) {
  const now = rep.mix?.end, before = rep.mix?.start;
  if (!now || !(now.total > 0)) return pa.empty("Ay sonu pozisyon kaydı yok. Ay içinde Analiz Panel'i bir kez açmak kaydı oluşturur.");
  const share = (c, k) => (c?.total > 0 ? (c[k] / c.total) * 100 : null);
  const items = MIX.filter(([k]) => now[k] > 0.5 || (before?.[k] || 0) > 0.5);
  const sub = { invest: `${now.investCount} varlık`, bondTL: "banka", bondFx: "banka", cashUSD: now.usdAmount ? usd2(now.usdAmount) : "" };
  return `<div class="pa-stack">${items.filter(([k]) => now[k] > 0.5).map(([k, l, c]) => `<span style="flex:${now[k].toFixed(2)};background:${c}" title="${esc(l)}"></span>`).join("")}</div>
    <table class="rp-table pa-mix"><thead><tr><th>Kalem</th><th class="r">Değer</th><th class="r">Pay</th><th class="r">Önceki ay</th></tr></thead>
    <tbody>${items.map(([k, label, c]) => `<tr><td><i class="pa-sw" style="background:${c}"></i>${esc(label)}${sub[k] ? ` <span class="dim">· ${esc(sub[k])}</span>` : ""}</td>
      <td class="r">${tl(now[k])}</td><td class="r"><b>${pctW(share(now, k))}</b></td><td class="r dim">${before ? pctW(share(before, k)) : "—"}</td></tr>`).join("")}</tbody>
    <tfoot><tr><td>Toplam${now.date ? ` <span class="dim">· ${dateTR(now.date)} kaydı</span>` : ""}</td><td class="r">${tl(now.total)}</td><td class="r">%100</td><td></td></tr></tfoot></table>`;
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
    cash.usd > 0.5 ? { name: "Dolar", sub: rep.usdRate > 0 ? `${usd2(cash.usd / rep.usdRate)} · kur ${num(rep.usdRate, 2)}` : "TL karşılığı", value: cash.usd, cur: "USD" } : null,
  ].filter(Boolean);
  // Sayfaya sığsın: satır bütçesi aşılırsa her sınıfta en büyükler gösterilir, kalanı tek satırda toplanır
  const BUDGET = 30;
  const room = Math.max(groups.length * 3, BUDGET - groups.length - (cashRows.length ? cashRows.length + 1 : 0) - (rep.frozenCodes.length ? 1 : 0));
  const cap = (n) => (live.length > room ? Math.max(3, Math.floor((room * n) / live.length)) : n);
  const valueMax = Math.max(1, ...live.map((r) => r.value || 0), cash.tl, cash.usd);
  const w = (v) => (rep.endTotal > 0 ? pctW((v / rep.endTotal) * 100) : "—");
  const barCell = (v) => `<td class="bar-col"><span class="rp-bar brand"><i style="width:${(((v || 0) / valueMax) * 100).toFixed(1)}%"></i></span></td>`;
  const row = (r) => {
    const g = r.group === "Fon" ? fundGrade(store, r.code) : null;
    const cur = (r.currency || "TRY") !== "TRY" ? `<span class="pa-cur">${esc(r.currency)}</span>` : "";
    const name = r.name || r.label || "";
    const month = r.startWeight == null && r.monthPct == null ? `<span class="dim">yeni</span>` : pctP(r.monthPct, 1);
    return `<tr><td><b class="mono">${esc(r.code)}</b> <span class="nm">${esc(name)}</span>${cur}</td>
      <td class="r">${r.units > 0 ? num(r.units, r.units < 10 ? 4 : 0) : "—"}</td><td class="r">${tl(r.value)}</td><td class="r">${r.weight != null ? pctW(r.weight) : "—"}</td>
      ${showStart ? `<td class="r ${R.tone(r.monthPct)}">${month}</td>`
        : `<td class="r ${R.tone(r.totalPLTRY)}">${r.totalPLTRY != null ? tlS(r.totalPLTRY) : "—"}</td>`}
      <td class="r ${R.tone(r.totalPct)}">${pctP(r.totalPct, 1)}</td>
      <td class="r">${g ? `<span class="rp-grade g-${g === "A+" ? "ap" : g.toLowerCase()}">${esc(g)}</span>` : ""}</td>
      ${barCell(r.value)}</tr>`;
  };
  const head = (title, n, value) => `<tr class="pa-grp"><td colspan="2">${esc(title)} <span>${n}</span></td><td class="r">${tl(value)}</td><td class="r">${w(value)}</td><td colspan="4"></td></tr>`;
  const body = groups.map(({ g, rows }) => {
    const n = cap(rows.length);
    const shown = rows.length > n ? rows.slice(0, n - 1) : rows, rest = rows.slice(shown.length);
    const restSum = rest.reduce((s, r) => s + r.value, 0);
    return head(CLASS_TITLE[g], rows.length, rows.reduce((s, r) => s + r.value, 0)) + shown.map(row).join("")
      + (rest.length ? `<tr class="pa-rest"><td colspan="2">Diğer ${rest.length} varlık</td><td class="r">${tl(restSum)}</td><td class="r">${w(restSum)}</td><td colspan="3"></td>${barCell(restSum)}</tr>` : "");
  }).join("");
  const cashHtml = cashRows.length ? head("Nakit · Midas", cashRows.length, cash.total) + cashRows.map((c) => `<tr>
      <td><b class="mono">NAKİT</b> <span class="nm">${c.name}</span>${c.cur ? `<span class="pa-cur">${c.cur}</span>` : ""}${c.sub ? ` <span class="dim">· ${esc(c.sub)}</span>` : ""}</td>
      <td class="r dim">—</td><td class="r">${tl(c.value)}</td><td class="r">${w(c.value)}</td><td colspan="3"></td>${barCell(c.value)}</tr>`).join("") : "";
  const frozenHtml = rep.frozenCodes.length ? `<tr class="pa-frozen"><td colspan="2">Temerrütte · hesaplara katılmaz: ${esc(rep.frozenCodes.join(", "))}</td>
      <td class="r">${tl(rep.frozenValue || frozenRows.reduce((s, r) => s + r.value, 0))}</td><td class="r">hariç</td><td colspan="4"></td></tr>` : "";
  return `<table class="rp-table pa-pos">
    <thead><tr><th>Varlık</th><th class="r">Adet / nominal</th><th class="r">Değer</th><th class="r">Ağırlık</th>
      <th class="r">${showStart ? "Ay içi" : "Toplam K/Z"}</th><th class="r">K/Z %</th><th class="r">Not</th><th class="bar-col"></th></tr></thead>
    <tbody>${body}${cashHtml}${frozenHtml}</tbody>
    <tfoot><tr><td colspan="2">Toplam${rep.frozenCodes.length ? " (temerrüt hariç)" : ""}</td><td class="r">${tl(rep.endTotal)}</td><td class="r">%100</td><td colspan="4"></td></tr></tfoot>
  </table>`;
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
  const foot = (n, text) => `<footer class="rp-footer"><span>${text}</span>
    <span><b>TEFAS Quant · Kişisel Portföy Raporu</b><br>Kişiye özeldir · ${generatedShort} · Sayfa ${n} / ${total}</span></footer>`;
  const footText = "Kaynak: Analiz (Midas adet ve fiyatları, günlük değer kaydı, banka tahvil dekontları), TEFAS, Yahoo Finance ve TCMB. Getiriler zaman ağırlıklıdır; para yatırma, çekme, tahvil alışı ve bankaya geçen kupon getiri sayılmaz. Yatırım tavsiyesi değildir.";
  const cover = (badge, title, sub, meta = null) => R.cover(badge, title, sub, "KİŞİSEL PORTFÖY RAPORU", meta);
  const badge = rep.complete ? "AYLIK RAPOR" : "ARA RAPOR";

  // Özet cümleler (Analiz kuralları + modeller + tahvil ve nakit)
  const insights = [];
  const fmt = (v) => pctP(v);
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
  const table = [
    { label: "Portföyüm", cls: "main", month: pr.month, realMonth: pr.realMonth, ytd: pr.ytd, inception: pr.inception, realInception: pr.realInception },
    ...models.map((x) => ({ label: x.label, cls: "model", month: x.month, realMonth: rl(x.month, infl.month), ytd: x.ytd, inception: x.inception, realInception: rl(x.inception, incT) })),
    ...cmpRows.slice(1).map((r, i) => ({ ...r, label: r.key === "TUFE" && cpiStar ? `${r.label}*` : r.label, cls: `bench${i === 0 ? " first" : ""}` })),
  ];
  const maxM = Math.max(1e-9, ...table.map((r) => Math.abs(r.month ?? 0)));
  const bridge = m ? [
    { label: "Ay başı değeri", value: m.startValue, total: true },
    { label: "Yatırılan para", value: m.deposits },
    { label: "Çekilen para", value: -m.withdrawals },
    ...(m.bondIn > 0.5 ? [{ label: "Tahvil alışı (bankadan)", value: m.bondIn }] : []),
    ...(m.bondOut > 0.5 ? [{ label: m.bondOut - m.coupons > 0.5 ? "Kupon ve anapara (bankaya)" : "Kupon (bankaya geçen)", value: -m.bondOut }] : []),
    { label: "Temettü", value: m.dividends },
    ...(Math.abs(m.transfers || 0) > 0.5 ? [{ label: "Temerrütteki fondan aktarım", value: m.transfers }] : []),
    { label: "Piyasa etkisi", value: m.market },
    { label: "Ay sonu değeri", value: m.endValue, total: true },
  ] : [];
  const netIn = m ? m.deposits - m.withdrawals + m.bondIn - m.bondOut : null;
  const cd = rep.chart.dates;
  const rebase0 = (v) => { const b = v.find((x) => x != null); return v.map((x) => (x == null || !b ? null : (x / b) * 100)); };
  const chartLines = [
    ...rep.chart.series.filter((s) => ["PORTFOY", "PARAPIYASASI", "GRAMALTIN", "BIST100"].includes(s.key)).map((s) => ({
      name: s.key === "PORTFOY" ? "Portföyüm" : s.key === "PARAPIYASASI" ? "PPF" : s.key === "BIST100" ? "BIST 100" : s.label, v: s.values,
      color: { PORTFOY: PORT_COLOR, PARAPIYASASI: "#5f6b7a", GRAMALTIN: "#b08d57", BIST100: "#9aa5b4" }[s.key],
      w: s.key === "PORTFOY" ? 2.6 : 1.1, dash: s.key !== "PORTFOY" })),
    ...(ds ? ds.models.map((x) => ({ name: x.label, v: rebase0(valuesOn(ds, ds.series[x.key], cd)), color: MODEL_COLORS[x.key], w: 1.3 })) : []),
  ];

  const page1 = `<article class="rp-page">
    ${cover(badge, `${rep.label} Portföy Raporu`, `${assetsText} · ilk kayıt ${dateTR(rep.firstDate)}`,
      [["Dönem", periodText], ["Rapor tarihi", generated], ["Gizlilik", "Kişiye özel"]])}
    ${rep.snapWarn ? `<p class="pa-warn">${esc(rep.snapWarn)}</p>` : ""}
    ${rep.bondError ? `<p class="pa-warn">Tahviller bu raporda hesaplanamadı (Analiz kur verisi okunamadı); değerler yalnızca Midas'tır.</p>` : ""}
    <div class="rp-kpis">
      ${pa.kpi("Ay sonu değeri", tl(m?.endValue ?? rep.endTotal), change != null ? `${tlS(change)} değişim${rep.frozenCodes.length ? " · temerrüt hariç" : ""}` : "ay başı kaydı bekleniyor")}
      ${pa.kpi("Aylık getiri", pctP(m?.twr), "para hareketlerinden arındırılmış", R.tone(m?.twr))}
      ${pa.kpi("Reel getiri", pctP(real), rep.inflationPending && real == null ? "TÜFE verisi yok"
        : rep.inflationEstimated.month ? `tahmini TÜFE (${pctP(infl.month)}) düşülmüş` : `TÜFE (${pctP(infl.month)}) düşülmüş`, R.tone(real))}
      ${pa.kpi("Net para girişi", m ? tlS(netIn) : "—", m && (m.bondIn > 0.5 || m.bondOut > 0.5)
        ? `Midas ${tlS(m.deposits - m.withdrawals)} · tahvil ${tlS(m.bondIn - m.bondOut)}` : `temettü ${tl(m?.dividends || 0)}`)}
    </div>
    ${pa.block("Özet", "brand", insights.length ? `<ul class="pa-list pa-summary">${insights.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>` : pa.empty("Ay ilerledikçe öne çıkan gelişmeler burada özetlenir."))}
    <div class="rp-two">
      ${pa.block("Portföy bileşimi", "brand", mixBlock(rep))}
      ${pa.block("Değer köprüsü", "brand", m ? pa.diverging(bridge, (v, r) => (r.total ? tl(v) : tlS(v))) : pa.empty(shortNote))}
    </div>
    ${pa.block("Getiri ve kıyaslar", "brand", `<table class="rp-table pa-table pa-compact">
      <thead><tr><th>Portföy / model / kıyas</th><th class="r">Bu ay</th><th class="bar-col"></th><th class="r">Bu ay reel</th><th class="r">Yılbaşından</th><th class="r">Başlangıçtan</th><th class="r">Başl. reel</th></tr></thead>
      <tbody>${table.map((r) => `<tr class="${r.cls}"><td>${esc(r.label)}</td><td class="r ${R.tone(r.month)}">${pctP(r.month)}</td><td class="bar-col">${pa.bar(r.month, maxM)}</td>
        ${[r.realMonth, r.ytd, r.inception, r.realInception].map((v) => `<td class="r ${R.tone(v)}">${pctP(v)}</td>`).join("")}</tr>`).join("")}</tbody></table>
      <p class="pa-note">Yılbaşı ve başlangıç sütunları ${dateTR(rep.firstDate)} tarihli ilk kayıttan itibaren hesaplanır; modeller portföyle aynı günler arasında ölçülür.
        TÜFE ölçüldüğü aya göredir (${esc(rep.label)} satırı ${esc(rep.label)} enflasyonu).${cpiStar ? ` ${esc(cpiNote(rep.cpiKnownTo))}` : ""}${rep.frozenCodes.length ? ` Portföy değeri ve getiri ${esc(rep.frozenCodes.join(", "))} (temerrüt) hariçtir.` : ""}${rep.cutNote ? ` ${esc(rep.cutNote)}` : ""}</p>`)}
    ${pa.block("Dönem içi seyir (başlangıç = 100)", "brand",
      m && cd.length >= 3 ? R.chart(cd, chartLines, 168, 738, dayFmt)
        : pa.empty(m ? `Grafik için en az 3 kayıtlı gün gerekiyor (şu an ${cd.length}); kayıtlar ${dateTR(rep.firstDate)} tarihinde başladı.` : shortNote))}
    ${foot(1, footText)}
  </article>`;

  // ------------------------------------------------ sayfa 2: varlıklar
  const showStart = rep.hasStartSnapshot;
  const moversNote = showStart ? "Bu ay yok" : "Varlık bazında katkı, önceki ay sonu pozisyon kaydı oluşunca görünür.";
  const allocTotal = rep.allocation.reduce((s, r) => s + r.value, 0);
  const movers = (rows, tone) => {
    if (!rows.length) return pa.empty(moversNote);
    const max = Math.max(1, ...rows.map((r) => Math.abs(r.contribution || 0)));
    return `<table class="rp-table pa-movers"><thead><tr><th>#</th><th>Varlık</th><th class="r">Katkı</th><th class="r">Ay içi</th><th class="bar-col"></th></tr></thead>
      <tbody>${rows.map((r, i) => `<tr><td class="rk">${i + 1}</td><td><b class="mono">${esc(r.code)}</b>${r.group === "Tahvil" ? ` <span class="dim">${esc(r.label || "")}</span>` : ""}</td>
        <td class="r ${tone}">${tlS(r.contribution)}</td><td class="r ${R.tone(r.monthPct)}">${pctP(r.monthPct, 1)}</td>
        <td class="bar-col"><span class="rp-bar ${tone}"><i style="width:${Math.min(100, (Math.abs(r.contribution) / max) * 100).toFixed(1)}%"></i></span></td></tr>`).join("")}</tbody></table>`;
  };
  const risk = rep.risk;
  const page2 = `<article class="rp-page">
    ${cover("VARLIKLAR", "Pozisyonlar, Dağılım ve Risk", `${rep.label} · ${periodText} · ${assetsText}`)}
    ${rep.snapWarn ? `<p class="pa-warn">${esc(rep.snapWarn)}</p>` : ""}
    <div class="rp-kpis">
      ${pa.kpi("En büyük pozisyon", esc(risk.largestCode || "—"), risk.largestWeight != null ? `portföydeki payı %${num(risk.largestWeight, 1)}` : "")}
      ${pa.kpi("İlk 3 varlık", `%${num(risk.top3Weight, 1)}`, `${risk.positionCount} varlık içinde${rep.frozenCodes.length ? " · temerrüt hariç" : ""}`)}
      ${pa.kpi("En büyük düşüş", pctP(risk.maxDrawdown), "ay içi, zirveden", R.tone(risk.maxDrawdown))}
      ${pa.kpi("Tahmini stopaj", tl(rep.stopajTotal), "satışta fon kârından")}
    </div>
    ${pa.block("Varlık dağılımı", "brand", rep.allocation.length ? `
      <div class="pa-stack">${rep.allocation.map((r, i) => `<span style="flex:${Math.max(0.001, r.value)};background:${ALLOC_COLORS[i % ALLOC_COLORS.length]}" title="${esc(r.label)}"></span>`).join("")}</div>
      <div class="pa-legend">${rep.allocation.map((r, i) => `<div><i style="background:${ALLOC_COLORS[i % ALLOC_COLORS.length]}"></i><span>${esc(r.label)}</span>
        <b>${allocTotal > 0 ? `%${num((r.value / allocTotal) * 100, 1)}` : "—"}</b>${showStart ? `<em>${r.startWeight != null ? `önceki %${num(r.startWeight, 1)}` : "yeni"}</em>` : ""}</div>`).join("")}</div>`
      : pa.empty("Ay sonu pozisyon kaydı yok. Ay içinde Analiz Panel'i bir kez açmak kaydı oluşturur."))}
    <div class="rp-two">
      ${pa.block("En çok kazandıranlar", "up", movers(rep.winners, "up"))}
      ${pa.block("En çok kaybettirenler", "down", movers(rep.losers, "down"))}
    </div>
    ${pa.block(`Pozisyonlar · ${rep.snapshotDate ? `${dateTR(rep.snapshotDate)} kaydı` : "ay sonu"}`, "brand", rep.positions.length || rep.cashParts?.total > 0.5 ? positionsTable(rep, store)
      : pa.empty("Ay sonu pozisyon kaydı yok."))}
    ${risk.largestWeight > 40 ? `<p class="pa-alert">Portföyün %${num(risk.largestWeight, 0)} kadarı tek varlıkta (${esc(risk.largestCode)}); bu varlıktaki bir gelişme portföyün tamamını belirgin şekilde etkiler.</p>` : ""}
    ${foot(2, footText)}
  </article>`;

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
  const notesBlock = pa.block("Açıklamalar", "brand", `<ul class="pa-list pa-notes">${notes.map((t) => `<li>${esc(t)}</li>`).join("")}</ul><p class="pa-legal">${esc(legal)}</p>`);
  let page3 = "";
  const p3cover = cover("MODEL KARŞILAŞTIRMASI", "Portföy, Modeller ve Kıyaslar",
    ds?.pfirst ? `Gerçek portföy, kaydın başladığı ${dateTR(ds.pfirst)} tarihinden ${dateTR(ds.plast)} tarihine kadar · fon ve BES modelleri, PPF, TÜFE, altın, dolar ve S&P 500 ile`
      : "Portföy kaydı henüz yok");
  const p3foot = foot(3, `Portföy getirisi Analiz'in günlük değer kaydından, para giriş ve çıkışlarından arındırılarak hesaplanır; modeller ve kıyaslar aynı günler arasında ölçülür. Kayıt ${ds?.pfirst ? dateTR(ds.pfirst) : "—"} tarihinde başladığı için bu sayfa her gün uzar. Yatırım tavsiyesi değildir.`);
  if (!ds || !ds.pfirst || ds.pdays < 2) {
    page3 = `<article class="rp-page">${p3cover}${pa.block("Portföy ve modeller", "brand", pa.empty("Karşılaştırma için en az iki kayıtlı gün gerekiyor."))}${notesBlock}${p3foot}</article>`;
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
    const reb = (v) => { const w = v.slice(i0, i1 < 0 ? undefined : i1), b = w.find((x) => x != null); return w.map((x) => (x == null || !b ? null : (x / b) * 100)); };
    page3 = `<article class="rp-page">
      ${p3cover}
      <div class="rp-kpis">
        <div class="${R.tone(pR)}"><span>Portföy · kayıttan bu yana</span><b>${R.pctS(pR, 2)}</b><em>${ds.pdays} kayıtlı gün</em></div>
        <div class="${R.tone(pR - (bestM?.r ?? 0))}"><span>En iyi model: ${esc(bestM?.name || "—")}</span><b>${R.pctS(bestM?.r, 2)}</b><em>Portföye göre ${R.ptsS(pR - (bestM?.r ?? 0))}</em></div>
        <div class="${R.tone(pR - ppf)}"><span>PPF'ye göre</span><b>${R.ptsS(pR - ppf)}</b><em>PPF ${R.pctS(ppf, 2)}</em></div>
        ${tufe == null ? `<div><span>TÜFE'ye göre (reel)</span><b>—</b><em>TÜFE verisi yok</em></div>`
          : `<div class="${R.tone(pR - tufe)}"><span>TÜFE'ye göre (reel)</span><b>${R.ptsS(pR - tufe)}</b><em>${PR.cpiEstimated(ds.cpiKnownTo, to) ? "tahmini " : ""}TÜFE ${R.pctS(tufe, 2)}</em></div>`}
      </div>
      ${pa.block(`Birikimli getiri · ${dateTR(from)} = 100`, "brand", days.length >= 3 ? R.chart(days, [
        { name: "Portföyüm", v: reb(ds.portfolio), color: PORT_COLOR, w: 2.6 },
        ...ds.models.map((x) => ({ name: x.label, v: reb(ds.series[x.key]), color: MODEL_COLORS[x.key], w: 1.3 })),
        ...ds.bench.map((b) => ({ name: b.label.replace(" ortalaması", ""), v: reb(ds.series[b.key]), color: b.color, dash: true })),
      ], 196, 738, dayFmt) : pa.empty(`Grafik için en az 3 kayıtlı gün gerekiyor (şu an ${ds.pdays}).`))}
      ${pa.block("Getiriler · kayıttan bu yana ve aylık", "brand", `<table class="rp-table mr-sum pa-since">
        <thead><tr><th>Portföy / model / kıyas</th>${months.map((x) => `<th class="r">${R.monthLong(x.month + "-01")}${x.partial ? "*" : ""}</th>`).join("")}
          <th class="r">Kayıttan bu yana</th><th class="r">Portföye göre</th></tr></thead>
        <tbody>${withRet.map((r) => {
          const diff = r.self || r.r == null || pR == null ? null : pR - r.r;
          return `<tr class="${r.self ? "main" : r.bench ? "mr-bench" : "mr-self"}"><td>${r.self ? `<b>${esc(r.name)}</b>` : esc(r.name)}</td>
            ${months.map((x) => { const v = tufeOrNull(r.key, spanRet(ds, r.v, x.from, x.to)); return `<td class="r num ${R.tone(v)}">${r.key === "tufe" ? tufeCell(ds, v, x.to) : R.pctS(v, 2)}</td>`; }).join("")}
            <td class="r num ${R.tone(r.r)}"><b>${r.key === "tufe" ? tufeCell(ds, r.r, to) : R.pctS(r.r, 2)}</b></td>
            <td class="r num ${R.tone(diff)}">${r.self ? "—" : diff == null ? "—" : `${diff >= 0 ? "önde " : "geride "}${num(Math.abs(diff), 2)} puan`}</td></tr>`;
        }).join("")}</tbody></table>
        ${months.some((x) => x.partial) || PR.cpiEstimated(ds.cpiKnownTo, to) || rep.frozenCodes.length ? `<p class="pa-note">${months.some((x) => x.partial) ? `Yıldızlı ay sütunu süren aydır, ${dateTR(to)} tarihine kadar. ` : ""}${PR.cpiEstimated(ds.cpiKnownTo, to) ? `${esc(cpiNote(ds.cpiKnownTo))} ` : ""}${rep.frozenCodes.length ? `Portföy getirisi ${esc(rep.frozenCodes.join(", "))} (temerrüt) hariçtir.` : ""}${rep.cutNote ? ` ${esc(rep.cutNote)}` : ""}</p>` : ""}`)}
      ${notesBlock}
      ${p3foot}
    </article>`;
  }
  return page1 + page2 + page3 + (mktRows ? marketPage(mktRows, rep, cover, foot) : "");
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
  <div class="rp-doc rp-formal">${reportPages(rep, ds, store)}</div>`;
  app.querySelector("#prMonth")?.addEventListener("change", (e) => { location.hash = `#/portfoyrapor?ay=${e.target.value}`; });
  app.querySelector("#prPrint").addEventListener("click", () => {
    const prev = document.title;
    document.title = `TEFAS-Quant-Portfoy-Raporu-${month}`;  // PDF dosya adı
    window.print();
    setTimeout(() => (document.title = prev), 500);
  });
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

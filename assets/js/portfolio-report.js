/* Aylık kişisel portföy raporu hesabı: Analiz'in rapor hesaplamasının (assets/js/report.js) TEFAS Quant kopyası.
   Kaynaklar Analiz hesabındaki durumdur: günlük toplamlar (valueHistory), para giriş/çıkışları (cashflows),
   temettüler (dividends) ve ay sonu pozisyon fotoğrafları (monthlySnapshots). Kıyaslar Analiz'in yayımladığı
   serilerden (BIST 100, S&P 500 TL, gram altın, dolar, PPF, TÜFE) gelir. Kurallar Analiz ile aynı tutulur. */

const MONTHS = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"];
export const monthLabel = (month) => `${MONTHS[Number(month.slice(5, 7)) - 1]} ${month.slice(0, 4)}`;
const FROZEN_FUND_CODES = new Set(["THF", "TP2"]);

export const BENCHMARK_ORDER = [
  ["BIST100", "BIST 100"],
  ["SP500TL", "S&P 500 (TL)"],
  ["GRAMALTIN", "Gram Altın"],
  ["USDTRY", "Dolar/TL"],
  ["PARAPIYASASI", "PPF Ortalaması"],
  ["TUFE", "Enflasyon (TÜFE)"],
];

const previousMonth = (month) => {
  const date = new Date(`${month}-01T12:00:00Z`);
  date.setUTCMonth(date.getUTCMonth() - 1);
  return date.toISOString().slice(0, 7);
};
// ------------------------------------------------------------------ temerrütteki fonlar
// Temerrütteki fonların (THF, TP2) fiyatı Midas'ta sabit durur. Portföyde gösterilirler ama hiçbir hesaba girmezler:
// günlük değerden, getiriden, ağırlıklardan ve riskten çıkarılırlar.
export const isFrozen = (row) => Boolean(row?.frozen) || FROZEN_FUND_CODES.has(row?.code);
const frozenValue = (snap) => (snap?.rows || []).filter(isFrozen).reduce((s, r) => s + (Number(r.value) || 0), 0);

/**
 * Durumun hesap kopyası: valueHistory'den temerrütteki fonların değeri düşülür. Bir günün temerrüt değeri o ayın
 * pozisyon fotoğrafından (yoksa en yakın önceki, o da yoksa en yakın sonraki aydan) alınır. Temerrüt değeri değişirse
 * (ör. fon kısmi ödeme yaparsa) fark, temerrütteki fondan portföye aktarım olarak para hareketlerine eklenir; getiri sayılmaz.
 */
export function excludeFrozen(state) {
  const snaps = Object.entries(state?.monthlySnapshots || {}).filter(([, s]) => Array.isArray(s?.rows) && s.rows.length)
    .sort(([a], [b]) => a.localeCompare(b));
  const hist = state?.valueHistory || {};
  if (!snaps.length) return { state, frozen: { codes: [], value: 0 } };
  const frozenOn = (iso) => {
    const month = iso.slice(0, 7);
    const before = snaps.filter(([m]) => m <= month).pop();
    return frozenValue((before || snaps[0])[1]);
  };
  const dates = Object.keys(hist).filter((d) => Number(hist[d]) > 0).sort();
  const live = {}, transfers = [];
  dates.forEach((d, i) => {
    const f = frozenOn(d);
    live[d] = Math.max(0, hist[d] - f);
    if (i > 0) {
      const prev = frozenOn(dates[i - 1]);
      if (Math.abs(prev - f) > 0.5) transfers.push({ date: d, amount: prev - f, frozenTransfer: true });
    }
  });
  const last = snaps[snaps.length - 1][1];
  const codes = [...new Set(snaps.flatMap(([, s]) => s.rows.filter(isFrozen).map((r) => r.code)))];
  return {
    state: { ...state, valueHistory: live, cashflows: [...(Array.isArray(state?.cashflows) ? state.cashflows : []), ...transfers] },
    frozen: { codes, value: frozenValue(last) },
  };
}

// ------------------------------------------------------------------ TÜFE: ölçüldüğü aya göre
/**
 * Kaynak TÜFE serileri her ayın endeksini açıklandığı güne koyar (Ekim endeksi 3 Kasım'da görünür). Ay raporunda
 * Kasım'ın enflasyonu Kasım endeksinin Ekim endeksine oranıdır; bu yüzden seri ölçülen aya taşınır: ay sonunda o ayın
 * endeksi, ay içinde önceki ay sonundan bileşik oranla ara değer. Henüz açıklanmamış aylar son açıklanan aylık oranla
 * uzatılır ve "tahmini" sayılır (knownTo: açıklanan son ay, YYYY-AA).
 * dates: artan ISO günler, values: aynı uzunlukta açıklama gününe hizalı endeks.
 */
export function cpiByMeasuredMonth(dates, values) {
  const byMonth = new Map();  // ölçülen ay -> endeks
  let prev = null;
  for (let i = 0; i < dates.length; i++) {
    const v = values[i];
    if (!(v > 0)) continue;
    if (prev != null && Math.abs(v - prev) > 1e-9) byMonth.set(shiftMonth(dates[i].slice(0, 7), -1), v);
    prev = v;
  }
  const months = [...byMonth.keys()].sort();
  if (months.length < 2) return { values, knownTo: null };
  const knownTo = months[months.length - 1];
  const rate = byMonth.get(knownTo) / byMonth.get(months[months.length - 2]);
  const indexAtMonthEnd = (m) => {
    if (byMonth.has(m)) return byMonth.get(m);
    if (m > knownTo) return byMonth.get(knownTo) * rate ** monthsBetween(knownTo, m);
    return null;
  };
  // Ayın son işlem günü ay sonu sayılır: böylece bir ay raporu (önceki ayın son günü → ayın son günü) tam o ayın TÜFE'sini verir
  const out = dates.map((d, i) => {
    const m = d.slice(0, 7), pm = shiftMonth(m, -1);
    const a = indexAtMonthEnd(pm), b = indexAtMonthEnd(m);
    if (!(a > 0) || !(b > 0)) return null;
    if (i < dates.length - 1 && dates[i + 1].slice(0, 7) !== m) return b;
    const dim = new Date(Date.UTC(Number(m.slice(0, 4)), Number(m.slice(5, 7)), 0)).getUTCDate();
    return a * (b / a) ** (Number(d.slice(8, 10)) / dim);
  });
  // Serinin başı (ilk açıklama ayından önce ölçülen değer yok): açıklama gününe hizalı değer ilk ölçülen değere bağlanır
  const first = out.findIndex((v) => v != null);
  if (first > 0 && values[first] > 0) for (let i = 0; i < first; i++) out[i] = values[i] > 0 ? values[i] * (out[first] / values[first]) : null;
  return { values: out, knownTo };
}
const shiftMonth = (month, n) => {
  const date = new Date(`${month}-01T12:00:00Z`);
  date.setUTCMonth(date.getUTCMonth() + n);
  return date.toISOString().slice(0, 7);
};
const monthsBetween = (a, b) => (Number(b.slice(0, 4)) - Number(a.slice(0, 4))) * 12 + Number(b.slice(5, 7)) - Number(a.slice(5, 7));
/** Bu güne kadarki TÜFE tahmini mi (dönemin son günü açıklanmış son aydan sonra)? */
export const cpiEstimated = (knownTo, toDate) => Boolean(knownTo && toDate && toDate.slice(0, 7) > knownTo);
export const nextMonth = (month) => shiftMonth(month, 1);

export const istanbulMonth = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Istanbul", year: "numeric", month: "2-digit" })
  .format(new Date()).slice(0, 7);

/** Raporu hazırlanabilecek aylar (yeniden eskiye). */
export function reportMonths(history, snapshots) {
  const months = new Set([...Object.keys(history || {}).map((d) => d.slice(0, 7)), ...Object.keys(snapshots || {})]);
  return [...months].sort().reverse();
}
/** Varsayılan rapor ayı: biten son ay (ayın başında e-postayla giden rapor), yoksa süren ay. */
export function defaultMonth(history, snapshots) {
  const now = istanbulMonth();
  const months = reportMonths(history, snapshots);
  return months.find((m) => m < now) || months[0] || now;
}

function idxOn(cal, iso) {
  let lo = 0, hi = cal.length - 1, ans = -1;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (cal[m] <= iso) { ans = m; lo = m + 1; } else hi = m - 1; }
  return ans;
}

export function realReturn(history, flows) {
  const dates = Object.keys(history || {}).filter((date) => Number(history[date]) > 0).sort();
  if (!dates.length) return null;
  const flowsBetween = (after, upTo) => (flows || []).filter((f) => f.date > after && f.date <= upTo)
    .reduce((sum, f) => sum + (Number(f.amount) || 0), 0);
  let growth = 1;
  for (let i = 1; i < dates.length; i += 1) {
    const flow = flowsBetween(dates[i - 1], dates[i]);
    const previous = history[dates[i - 1]];
    if (previous > 0) growth *= (history[dates[i]] - flow) / previous;
  }
  return { dates, twr: dates.length > 1 ? (growth - 1) * 100 : null };
}

function fundStopajRate(meta) {
  const name = String(meta?.name || "").toLocaleUpperCase("tr");
  const bist = Number(meta?.alloc?.["Hisse Senedi"]) || 0;
  if (name.includes("HİSSE SENEDİ YOĞUN") || bist >= 80) return 0;
  return 0.175;
}

const realOf = (nominal, inflation) => (Number.isFinite(nominal) && Number.isFinite(inflation)
  ? ((1 + nominal / 100) / (1 + inflation / 100) - 1) * 100 : null);

function periodReturn(history, flows, dividends, fromDate, toDate) {
  const dates = Object.keys(history).filter((d) => d >= fromDate && d <= toDate).sort();
  if (dates.length < 2) return null;
  const real = realReturn(Object.fromEntries(dates.map((d) => [d, history[d]])), flows);
  const startDate = dates[0], endDate = dates.at(-1);
  const inPeriod = (item) => item.date > startDate && item.date <= endDate;
  const money = flows.filter((f) => !f.frozenTransfer);
  const deposits = money.filter((f) => inPeriod(f) && f.amount > 0).reduce((s, f) => s + f.amount, 0);
  const withdrawals = money.filter((f) => inPeriod(f) && f.amount < 0).reduce((s, f) => s - f.amount, 0);
  // Temerrütteki fondan portföye aktarım (fonun yaptığı ödeme): para girişi gibi getiriden ayrılır, köprüde ayrı satır
  const transfers = flows.filter((f) => f.frozenTransfer && inPeriod(f)).reduce((s, f) => s + f.amount, 0);
  const dividendTotal = dividends.filter(inPeriod).reduce((s, d) => s + d.amount, 0);
  const startValue = history[startDate], endValue = history[endDate];
  return { startDate, endDate, startValue, endValue, twr: real?.twr ?? null, deposits, withdrawals, transfers, dividends: dividendTotal,
    market: endValue - startValue - deposits + withdrawals - transfers - dividendTotal, dates };
}

function portfolioIndex(history, flows, dates) {
  let level = 100, peak = 100, maxDrawdown = 0;
  const index = dates.map((date, i) => {
    if (i > 0) {
      const flow = flows.filter((f) => f.date > dates[i - 1] && f.date <= date).reduce((s, f) => s + f.amount, 0);
      const previous = history[dates[i - 1]];
      if (previous > 0) level *= (history[date] - flow) / previous;
    }
    peak = Math.max(peak, level);
    maxDrawdown = Math.min(maxDrawdown, (level / peak - 1) * 100);
    return level;
  });
  return { index, maxDrawdown };
}

/** input: { month, history, flows, dividends, snapshots, az: {cal, bench, meta} } */
export function buildMonthlyReport({ month, history = {}, flows = [], dividends = [], snapshots = {}, az }) {
  const benchAt = (key, date) => {
    const values = az.bench?.[key]?.values || [];
    for (let i = idxOn(az.cal, date); i >= 0; i -= 1) if (values[i] > 0) return values[i];
    return null;
  };
  const benchmarkReturn = (key, from, to) => { const s = benchAt(key, from), e = benchAt(key, to); return s > 0 && e > 0 ? (e / s - 1) * 100 : null; };
  const benchmarkIndex = (key, dates) => {
    const raw = dates.map((d) => benchAt(key, d));
    const base = raw.find((v) => v > 0);
    return raw.map((v) => (base && v > 0 ? (v / base) * 100 : null));
  };

  const monthDates = Object.keys(history).filter((d) => d.startsWith(month)).sort();
  const priorDates = Object.keys(history).filter((d) => d < `${month}-01`).sort();
  const fromDate = priorDates.at(-1) || monthDates[0];
  const toDate = monthDates.at(-1);
  const firstDate = Object.keys(history).sort()[0];
  const yearStart = Object.keys(history).filter((d) => d < `${month.slice(0, 4)}-01-01`).sort().at(-1) || firstDate;
  const complete = month < istanbulMonth();

  const periods = {
    month: fromDate && toDate ? periodReturn(history, flows, dividends, fromDate, toDate) : null,
    ytd: yearStart && toDate ? periodReturn(history, flows, dividends, yearStart, toDate) : null,
    inception: firstDate && toDate ? periodReturn(history, flows, dividends, firstDate, toDate) : null,
  };
  const comparison = BENCHMARK_ORDER.map(([key, label]) => {
    const row = { key, label };
    for (const [name, period] of Object.entries(periods)) row[name] = period ? benchmarkReturn(key, period.startDate, period.endDate) : null;
    return row;
  }).filter((row) => az.bench?.[row.key]);
  // TÜFE serisi ölçülen aya taşınmıştır (cpiByMeasuredMonth); açıklanmamış aya uzanan dönem tahminidir
  const tufeRow = comparison.find((row) => row.key === "TUFE");
  if (tufeRow) {
    tufeRow.estimated = {};
    for (const [name, period] of Object.entries(periods)) {
      tufeRow.estimated[name] = Boolean(period) && cpiEstimated(az.cpiKnownTo, period.endDate);
      if (tufeRow[name] != null && Math.abs(tufeRow[name]) < 1e-9) { tufeRow[name] = null; tufeRow.pending = true; }
    }
  }
  const inflation = tufeRow || {};
  const portfolioRow = { key: "PORTFOY", label: "Portföyüm", month: periods.month?.twr ?? null, ytd: periods.ytd?.twr ?? null, inception: periods.inception?.twr ?? null };
  const comparisonRows = [portfolioRow, ...comparison].map((row) => ({
    ...row,
    realMonth: row.key === "TUFE" ? null : realOf(row.month, inflation.month),
    realInception: row.key === "TUFE" ? null : realOf(row.inception, inflation.inception),
  }));

  const chartDates = periods.month?.dates || [];
  const portfolio = portfolioIndex(history, flows, chartDates);
  const chartSeries = [
    { key: "PORTFOY", label: "Portföyüm", values: portfolio.index },
    ...comparison.filter((r) => r.key !== "TUFE").map((r) => ({ key: r.key, label: r.label, values: benchmarkIndex(r.key, chartDates) })),
  ];

  // Temerrütteki fonlar listede görünür (değeriyle) ama ağırlık, dağılım, katkı ve risk hesaplarına girmez
  const end = snapshots[month] || null;
  const start = snapshots[previousMonth(month)] || null;
  const liveTotal = (snap) => (snap?.total || 0) - frozenValue(snap);
  const startByCode = new Map((start?.rows || []).map((row) => [row.code, row]));
  const endTotal = end ? liveTotal(end) : periods.month?.endValue || 0;
  const startTotal = start ? liveTotal(start) : 0;
  const positions = (end?.rows || []).map((row) => {
    const frozen = isFrozen(row);
    const before = startByCode.get(row.code);
    const monthPct = !frozen && before?.unitTRY > 0 && row.unitTRY > 0 ? (row.unitTRY / before.unitTRY - 1) * 100 : null;
    const heldUnits = before ? Math.min(before.units || 0, row.units || 0) : 0;
    const contribution = frozen ? null : before?.unitTRY > 0 && row.unitTRY > 0 ? heldUnits * (row.unitTRY - before.unitTRY) : null;
    return { ...row, frozen, name: az.meta.get(row.code)?.name || "", weight: !frozen && endTotal > 0 ? (row.value / endTotal) * 100 : null,
      startWeight: !frozen && startTotal > 0 && before ? (before.value / startTotal) * 100 : null, monthPct, contribution };
  }).sort((a, b) => (a.frozen - b.frozen) || (b.value - a.value));
  const live = positions.filter((row) => !row.frozen);
  const cash = end?.cash || 0;

  const groupKey = (row) => (row.group === "Fon" ? `Fon · ${String(row.label || "Diğer").split(" · ")[0]}` : row.group);
  const groups = new Map();
  for (const row of live) groups.set(groupKey(row), (groups.get(groupKey(row)) || 0) + row.value);
  if (cash > 0.5) groups.set("Nakit", cash);
  const startGroups = new Map();
  for (const row of (start?.rows || []).filter((r) => !isFrozen(r))) startGroups.set(groupKey(row), (startGroups.get(groupKey(row)) || 0) + row.value);
  if (start?.cash > 0.5) startGroups.set("Nakit", start.cash);
  const allocation = [...groups.entries()].sort((a, b) => b[1] - a[1]).map(([label, value]) => ({
    label, value, weight: endTotal > 0 ? (value / endTotal) * 100 : null,
    startWeight: startTotal > 0 && startGroups.has(label) ? (startGroups.get(label) / startTotal) * 100 : null,
  }));

  const ranked = live.filter((row) => Number.isFinite(row.contribution));
  const winners = [...ranked].sort((a, b) => b.contribution - a.contribution).filter((r) => r.contribution > 0).slice(0, 3);
  const losers = [...ranked].sort((a, b) => a.contribution - b.contribution).filter((r) => r.contribution < 0).slice(0, 3);

  const weights = live.map((row) => row.weight || 0).sort((a, b) => b - a);
  const largest = live[0] || null;
  const risk = {
    maxDrawdown: chartDates.length > 1 ? portfolio.maxDrawdown : null,
    largestCode: largest?.code || null, largestWeight: largest?.weight ?? null,
    top3Weight: weights.slice(0, 3).reduce((s, v) => s + v, 0), positionCount: live.length,
  };
  // Tahmini stopaj: Analiz Panel ile aynı yöntem; alıştan bu yana kâr (purchasePLTRY) üzerinden. Pozisyon tablosundaki
  // "Toplam K/Z" takip başlangıcından ölçülür, stopaj ise alış maliyetinden kesilir.
  const fundProfit = (row) => (Number.isFinite(row.purchasePLTRY) ? row.purchasePLTRY : row.totalPLTRY);
  const stopajTotal = positions.filter((row) => row.group === "Fon" && !FROZEN_FUND_CODES.has(row.code) && fundProfit(row) > 0)
    .reduce((s, row) => s + fundProfit(row) * fundStopajRate(az.meta.get(row.code)), 0);

  return {
    month, label: monthLabel(month), complete, fromDate, toDate, firstDate, inflationPending: Boolean(tufeRow?.pending),
    inflationEstimated: tufeRow?.estimated || {}, cpiKnownTo: az.cpiKnownTo || null,
    frozenValue: end ? frozenValue(end) : 0,
    periods, comparisonRows, inflation, chart: { dates: chartDates, series: chartSeries },
    positions, cash, endTotal, allocation, winners, losers, risk, stopajTotal,
    frozenCodes: positions.filter((row) => row.frozen).map((row) => row.code),
    hasSnapshot: Boolean(end), hasStartSnapshot: Boolean(start),
  };
}

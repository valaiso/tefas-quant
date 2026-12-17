/* Tahvil ve eurobond: Analiz'in tahvil hesabının (Analiz assets/js/bonds.js) TEFAS Quant kopyası.
   Kişisel portföy raporu ve "Portföyüm ve Modeller" Analiz Panel'iyle aynı toplamı kullansın diye.

   Analiz'in günlük değer kaydı (valueHistory) yalnızca Midas'tır; bankadan alınan tahviller her açılışta
   üstüne eklenir. Kurallar Analiz ile aynıdır:
   - Değer iki ödeme arasında sabittir: alıştan ilk kupona kadar ödenen tutar, ilk kupon gününden sonra
     alış maliyeti (ödenen − alıştaki işlemiş faiz); satış ya da vade günü 0. Kâr kupon günlerinde yazılır.
   - Alış günü ödenen para portföye giren para, kupon / anapara / satış tutarı bankaya geçtiği için
     portföyden çıkan para sayılır. Böylece kupon günü değerin düşmesi zarar görünmez.
   - Eurobondun TL karşılığı her gün o günün kuruyla (Analiz'in USDTRY / EURTRY serileri).
   Analiz'de bu hesap değişirse burası da aynı şekilde değiştirilmelidir. */

const DAY_MS = 86400000;
const ISO = /^\d{4}-\d{2}-\d{2}$/;
const toMs = (date) => Date.parse(`${date}T12:00:00Z`);
export const daysBetween = (a, b) => Math.round((toMs(b) - toMs(a)) / DAY_MS);
const addDays = (date, n) => new Date(toMs(date) + n * DAY_MS).toISOString().slice(0, 10);
function addMonths(date, n) {
  const [y, m, d] = date.split("-").map(Number);
  const target = new Date(Date.UTC(y, m - 1 + n, 1, 12));
  const last = new Date(Date.UTC(target.getUTCFullYear(), target.getUTCMonth() + 1, 0, 12)).getUTCDate();
  target.setUTCDate(Math.min(d, last));
  return target.toISOString().slice(0, 10);
}
const round = (value, digits = 2) => Math.round(value * 10 ** digits) / 10 ** digits;

/** Kupon tarihleri: TL tahvilde ihraçtan eşit dönemler (sonuncusu vade), dövizde vadeden geriye 6'şar ay. */
export function couponDates(bond) {
  if (!(bond?.couponRate > 0) || !ISO.test(bond.maturity || "")) return [];
  if (bond.currency === "TRY" && ISO.test(bond.issueDate || "")) {
    const total = daysBetween(bond.issueDate, bond.maturity);
    const count = bond.couponCount > 0 ? bond.couponCount : Math.max(1, Math.round(total / 182));
    return Array.from({ length: count }, (_, k) => (k === count - 1 ? bond.maturity : addDays(bond.issueDate, Math.round(total * (k + 1) / count))));
  }
  const out = [];
  const floor = bond.issueDate || addMonths(bond.buyDate || bond.maturity, -6);
  for (let k = 0; k < 400; k += 1) {
    const date = addMonths(bond.maturity, -6 * k);
    if (date <= floor) break;
    out.unshift(date);
  }
  return out;
}

// TL devlet tahvili kuponunda bireysel yatırımcı stopajı bu güne kadar %0 (Analiz ile aynı tarih).
export const BOND_TAX_DECISION_UNTIL = "2026-12-31";

/** TL tahvil kuponundan o gün kesilecek stopaj (%); taxPct Analiz Ayarlar → Vergi'deki oran. Eurobondda 0. */
export function couponTaxPct(bond, date, taxPct = 0) {
  if (!bond || (bond.currency || "TRY") !== "TRY" || !(String(date || "") > BOND_TAX_DECISION_UNTIL)) return 0;
  const pct = Number(taxPct);
  return Number.isFinite(pct) && pct > 0 ? Math.min(pct, 100) : 0;
}

/** Alıştan sonraki ödemeler: [{ date, amount, kind: 'kupon'|'anapara'|'satis' }] (tahvilin para biriminde). */
export function bondCashflows(bond, taxPct = 0) {
  if (!bond || !(bond.nominal > 0) || !ISO.test(bond.maturity || "")) return [];
  const coupon = bond.nominal * (bond.couponRate || 0) / 100;
  const received = Array.isArray(bond.coupons) ? bond.coupons : [];
  const flows = [];
  for (const date of couponDates(bond)) {
    if (date <= bond.buyDate) continue;
    const actual = received.find((c) => Math.abs(daysBetween(c.date, date)) <= 7);
    flows.push({ date: actual?.date || date, amount: actual?.amount ?? coupon * (1 - couponTaxPct(bond, date, taxPct) / 100), kind: "kupon" });
  }
  flows.push({ date: bond.maturity, amount: bond.nominal, kind: "anapara" });
  if (bond.sale?.date && bond.sale.amount > 0 && bond.sale.date < bond.maturity) {
    return [...flows.filter((f) => f.date < bond.sale.date), { date: bond.sale.date, amount: bond.sale.amount, kind: "satis" }]
      .sort((a, b) => a.date.localeCompare(b.date));
  }
  return flows.sort((a, b) => a.date.localeCompare(b.date));
}

/** Tahvilin bittiği gün: satış ya da vade. */
export const bondEndDate = (bond) => (bond?.sale?.date && bond.sale.date < bond.maturity ? bond.sale.date : bond?.maturity);

/** O gün işlemiş brüt kupon faizi (tahvilin para biriminde). */
export function accruedInterest(bond, date) {
  if (!(bond?.couponRate > 0) || !(bond.nominal > 0) || !ISO.test(date || "")) return 0;
  const dates = couponDates(bond);
  const next = dates.find((d) => d > date);
  if (!next) return 0;
  const previous = [...dates].reverse().find((d) => d <= date)
    || (bond.currency === "TRY" ? bond.issueDate : addMonths(next, -6));
  if (!ISO.test(previous || "")) return 0;
  const period = daysBetween(previous, next);
  const elapsed = daysBetween(previous, date);
  return period > 0 && elapsed >= 0 ? bond.nominal * bond.couponRate / 100 * elapsed / period : 0;
}

/** Alışta ödenen işlemiş faiz: dekontta kirli − temiz fiyat, yoksa kupon planından. */
export function purchaseAccrued(bond) {
  if (!(bond?.nominal > 0)) return 0;
  if (bond.dirtyPrice > 0 && bond.cleanPrice > 0) return Math.max(0, (bond.dirtyPrice - bond.cleanPrice) * bond.nominal / 100);
  return accruedInterest(bond, bond.buyDate);
}

/** Portföydeki değer (tahvilin para biriminde): ilk kupona kadar ödenen, sonra alış maliyeti, satış/vade günü 0. */
export function bondValueNative(bond, date, taxPct = 0) {
  if (!ISO.test(date || "") || !ISO.test(bond?.buyDate || "") || date < bond.buyDate) return null;
  if (date >= bondEndDate(bond)) return 0;
  if (!(bond.paid > 0)) return null;
  const firstCoupon = bondCashflows(bond, taxPct).find((flow) => flow.kind === "kupon" && flow.date > bond.buyDate);
  if (!firstCoupon || date < firstCoupon.date) return bond.paid;
  return Math.max(0, bond.paid - purchaseAccrued(bond));
}

/**
 * Kur okuyucu: Analiz'in takvimi ve kıyas serilerinden (USDTRY, EURTRY) o günün kuru; kur o gün yoksa
 * önceki 10 güne bakılır (Analiz bondFx ile aynı). TRY için 1.
 */
export function fxReader(cal, bench) {
  const series = { USD: bench?.USDTRY?.values, EUR: bench?.EURTRY?.values };
  const idxOn = (iso) => {
    let lo = 0, hi = (cal?.length || 0) - 1, ans = -1;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (cal[m] <= iso) { ans = m; lo = m + 1; } else hi = m - 1; }
    return ans;
  };
  return (currency, date) => {
    if ((currency || "TRY") === "TRY") return 1;
    const values = series[currency];
    if (!Array.isArray(values) || !cal?.length) return null;
    let idx = idxOn(date);
    for (let back = 0; idx >= 0 && back < 10; back += 1, idx -= 1) {
      const rate = Number(values[idx]);
      if (rate > 0) return rate;
    }
    return null;
  };
}

/**
 * Tahvil defteri: tahviller, kur okuyucu ve kupon stopajı (%) bir kez verilir.
 * Analiz'deki bondValueTRY, bondsValueOn, bondPositionRows, snapshotsWithBonds, bondFlows, withBondValues,
 * withBondFlows fonksiyonlarının aynısı.
 */
export function bondBook(list, fx, taxPct = 0) {
  const active = (Array.isArray(list) ? list : []).filter((bond) => bond?.buyDate && bond?.maturity);
  const valueTRY = (bond, date) => {
    const native = bondValueNative(bond, date, taxPct);
    if (!Number.isFinite(native)) return null;
    if (native === 0) return 0;
    const rate = fx(bond.currency || "TRY", date);
    return Number.isFinite(rate) ? native * rate : null;
  };
  const valueOn = (date) => active.reduce((sum, bond) => sum + (valueTRY(bond, date) || 0), 0);

  /** Eldeki tahviller pozisyon gibi (aynı ISIN birleşir); K/Z alıştan beri, TL. */
  function positionRows(date) {
    if (!ISO.test(date || "")) return [];
    const byIsin = new Map();
    for (const bond of active) {
      const value = valueTRY(bond, date);
      if (!(value > 0)) continue;
      const buyFx = fx(bond.currency || "TRY", bond.buyDate);
      const paid = Number.isFinite(buyFx) ? bond.paid * buyFx : null;
      const flows = bondCashflows(bond, taxPct).filter((f) => f.date <= date);
      const received = flows.reduce((sum, f) => sum + f.amount * (fx(bond.currency || "TRY", f.date) || 0), 0);
      const row = byIsin.get(bond.isin) || {
        code: bond.isin, name: bond.name || bond.isin, label: bond.kind === "eurobond" ? "Eurobond" : "TL tahvil",
        kind: "BOND", currency: bond.currency || "TRY", units: 0, marketValueTRY: 0, totalPLTRY: 0, cost: 0, costKnown: true,
      };
      row.units += Number(bond.nominal) || 0;
      row.marketValueTRY += value;
      if (Number.isFinite(paid)) { row.totalPLTRY += value + received - paid; row.cost += paid - received; } else row.costKnown = false;
      byIsin.set(bond.isin, row);
    }
    return [...byIsin.values()].map(({ cost, costKnown, ...row }) => ({
      ...row,
      marketValueTRY: round(row.marketValueTRY),
      totalPLTRY: costKnown ? round(row.totalPLTRY) : null,
      totalPct: costKnown && cost > 0 ? row.totalPLTRY / cost * 100 : null,
    })).sort((a, b) => b.marketValueTRY - a.marketValueTRY);
  }

  /** Aylık kayıttaki satır biçimi (Analiz bondSnapshotRow); ad ayrıca taşınır. */
  const snapshotRow = (row) => ({
    code: row.code, group: "Tahvil", label: row.label, name: row.name, currency: row.currency, units: row.units, price: null,
    value: row.marketValueTRY, unitTRY: row.units > 0 ? row.marketValueTRY / row.units : null,
    totalPLTRY: row.totalPLTRY, purchasePLTRY: null, totalPct: row.totalPct, frozen: false,
  });

  /** Tahvil eklenmeden önce yazılmış ay sonu kayıtları: o günün tahvilleri satır olarak eklenir, toplam artar. */
  function withSnapshots(snapshots) {
    const out = {};
    const names = new Map(active.map((bond) => [bond.isin, bond.name || ""]));
    for (const [month, snap] of Object.entries(snapshots || {})) {
      const hasBonds = Array.isArray(snap?.rows) && snap.rows.some((row) => row.group === "Tahvil");
      const rows = !snap?.date || !Array.isArray(snap.rows) || hasBonds ? [] : positionRows(snap.date);
      if (rows.length) {
        out[month] = { ...snap, total: round((Number(snap.total) || 0) + rows.reduce((s, r) => s + r.marketValueTRY, 0)),
          rows: [...snap.rows, ...rows.map(snapshotRow)], bondsAdded: true };
      } else if (hasBonds) {
        // Analiz'in yeni kayıtlarında tahvil satırı vardır ama ad yoktur: ad tahvil listesinden eklenir.
        out[month] = { ...snap, rows: snap.rows.map((row) => (row.group === "Tahvil" && !row.name ? { ...row, name: names.get(row.code) || "" } : row)) };
      } else out[month] = snap;
    }
    return out;
  }

  /** Tahvillerin para hareketleri (TL): alış günü +, kupon / vade / satış günü − (until gününe kadar). */
  function flows(until) {
    const out = [];
    for (const bond of active) {
      const cur = bond.currency || "TRY";
      const buyFx = fx(cur, bond.buyDate);
      if (Number.isFinite(buyFx)) {
        out.push({ id: `tahvil-${bond.id}`, date: bond.buyDate, amount: round(bond.paid * buyFx), source: "tahvil", bond: "alis", note: `${bond.isin} alış` });
      }
      for (const flow of bondCashflows(bond, taxPct)) {
        if (until && flow.date > until) continue;
        const rate = fx(cur, flow.date);
        if (!Number.isFinite(rate)) continue;
        out.push({ id: `tahvil-${bond.id}-${flow.kind}-${flow.date}`, date: flow.date, amount: -round(flow.amount * rate), source: "tahvil",
          bond: flow.kind, note: `${bond.isin} ${flow.kind === "kupon" ? "kuponu" : flow.kind === "satis" ? "satış tutarı" : "anaparası"} bankaya geçti` });
      }
    }
    return out.sort((a, b) => a.date.localeCompare(b.date));
  }

  /** Günlük değer kaydına (Midas) tahvillerin o günkü değeri eklenir. */
  function withValues(history) {
    if (!active.length) return history;
    const out = {};
    for (const [date, value] of Object.entries(history || {})) {
      out[date] = Number(value) > 0 ? round(Number(value) + valueOn(date)) : value;
    }
    return out;
  }

  const withFlows = (list2, until) => {
    const extra = flows(until);
    return extra.length ? [...(list2 || []), ...extra].sort((a, b) => a.date.localeCompare(b.date)) : list2;
  };

  return { active, valueTRY, valueOn, positionRows, snapshotRow, withSnapshots, flows, withValues, withFlows };
}

/**
 * Analiz durumuna tahvilleri katar (Analiz'in portfolioHistory / portfolioFlows / snapshotsWithBonds'u):
 * günlük değer + tahvil değeri, para hareketleri + tahvil alış/kupon/vade, ay sonu kayıtları + tahvil satırları.
 * az: { cal, bench } (Analiz'in takvimi ve kıyas serileri), today: İstanbul günü (YYYY-AA-GG).
 */
export function withBonds(state, az, today) {
  const list = Array.isArray(state?.bonds) ? state.bonds : [];
  if (!list.length || !az?.cal) return { state, book: null };
  const book = bondBook(list, fxReader(az.cal, az.bench), state?.settings?.bondCouponTaxPct);
  if (!book.active.length) return { state, book: null };
  return {
    book,
    state: {
      ...state,
      valueHistory: book.withValues(state.valueHistory || {}),
      cashflows: book.withFlows(Array.isArray(state.cashflows) ? state.cashflows : [], today),
      monthlySnapshots: book.withSnapshots(state.monthlySnapshots || {}),
    },
  };
}

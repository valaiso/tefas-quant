// KAP Portföy Dağılım Raporu hisse listeleri: fonlar arası çakışma (X-Ray) ve hisseden fona arama.
// data/holdings.json: {"s": [[ISIN, ad], ...], "f": {fon: {"d": rapor tarihi, "eq": hisse payı %, "h": [[hisse no, FPD %], ...]}}}
let cache = null;

export function loadHoldings() {
  if (!cache) {
    cache = fetch(`data/holdings.json?v=${Date.now().toString(36).slice(0, -3)}`)
      .then((r) => (r.ok ? r.json() : null)).catch(() => { cache = null; return null; })  // hata saklanmaz, sonraki açılış yeniden dener
      .then((H) => {
        if (!H) return null;
        H.byKey = new Map(H.s.map(([key], i) => [key, i]));
        H.maps = new Map(Object.entries(H.f).map(([c, f]) => [c, new Map(f.h)]));
        return H;
      });
  }
  return cache;
}

/** İki fonun çakışması: ortak hisselerde küçük ağırlıkların toplamı (portföy değerinin %'si) ve ortak hisse sayısı. */
export function overlap(H, a, b) {
  const A = H?.maps.get(a), B = H?.maps.get(b);
  if (!A || !B) return null;
  let w = 0, n = 0;
  for (const [k, x] of A) if (B.has(k)) { w += Math.min(x, B.get(k)); n += 1; }
  return { w, n };
}

/** En çok çakışan fonlar (hisse taşıyan tüm fonlar arasında). */
export function similar(H, code, limit = 6, allow = null) {
  if (!H?.maps.has(code)) return [];
  const out = [];
  for (const c of H.maps.keys()) {
    if (c === code || (allow && !allow(c))) continue;
    const o = overlap(H, code, c);
    if (o && o.n) out.push({ c, ...o });
  }
  return out.sort((x, y) => y.w - x.w).slice(0, limit);
}

/** Bir hisseyi taşıyan fonlar, ağırlığa göre. */
export function holdersOf(H, idx) {
  const out = [];
  for (const [c, m] of H.maps) if (m.has(idx)) out.push({ c, w: m.get(idx), d: H.f[c].d });
  return out.sort((a, b) => b.w - a.w);
}

export const stockName = (H, idx) => H.s[idx]?.[1] || H.s[idx]?.[0] || "?";
export const stockKey = (H, idx) => H.s[idx]?.[0];

// Hisse → Fon: bir hisseyi hangi fonlar, portföyünün ne kadarıyla taşıyor? (KAP Portföy Dağılım Raporları)
import { esc, num, dateTR, codeChip, gradeBadge, searchKey, debounce } from "../util.js";
import { bindRows } from "./common.js";
import { loadHoldings, holdersOf, stockName, stockKey } from "../holdings.js";

const state = { q: "" };

export async function render(app, route, store) {
  const H = await loadHoldings();
  if (route.params.has("s")) state.q = route.params.get("s");
  if (!H || !H.s.length) {
    app.innerHTML = `<div class="card empty"><h3>Hisse verisi henüz yok</h3>
      <p>Fonların KAP Portföy Dağılım Raporları her gün bir bütçeyle okunuyor; hisse listeleri biriktikçe bu sayfa dolar.</p></div>`;
    return;
  }
  // Hisse başına fon sayısı ve ortalama ağırlık
  const count = new Map();
  for (const m of H.maps.values()) for (const [k, w] of m) {
    const c = count.get(k) || { n: 0, w: 0 };
    c.n += 1; c.w += w; count.set(k, c);
  }
  const nFunds = H.maps.size;
  app.innerHTML = `
  <section class="card filters">
    <label class="field"><span>Hisse ara (kod, ad ya da ISIN)</span>
      <input id="sq" type="search" placeholder="ör. THYAO, ASELS, AAPL" value="${esc(state.q)}" autocomplete="off"></label>
    <p class="dim small-note">${num(nFunds, 0)} fonun son KAP Portföy Dağılım Raporundaki hisse satırlarından (son 120 gün).
      Ağırlık, hissenin fon portföy değerindeki payıdır (FPD %). Raporlar ayda bir yayımlanır; bugünkü portföy farklı olabilir.</p>
  </section>
  <div id="sres"></div>`;

  const res = app.querySelector("#sres");
  const draw = () => {
    const q = searchKey(state.q);
    if (!q) {
      const top = [...count.entries()].sort((a, b) => b[1].n - a[1].n).slice(0, 40);
      res.innerHTML = `<section class="card"><div class="card-head"><h2>En çok fonda bulunan hisseler</h2></div>
        <div class="table-wrap"><table class="compact">
        <thead><tr><th class="left">Hisse</th><th>Fon sayısı</th><th>Ortalama ağırlık</th></tr></thead>
        <tbody>${top.map(([k, c]) => `<tr class="row-link" data-href="#/hisse?s=${encodeURIComponent(stockKey(H, k))}">
          <td class="left"><b>${esc(stockName(H, k))}</b> <span class="dim mono">${esc(stockKey(H, k))}</span></td>
          <td>${num(c.n, 0)}</td><td>%${num(c.w / c.n, 2)}</td></tr>`).join("")}</tbody></table></div></section>`;
      bindRows(res);
      return;
    }
    const hits = H.s.map(([key, name], i) => ({ i, key, name: searchKey(name), k: searchKey(key) }))
      .filter((x) => x.k === q || x.name === q || x.name.startsWith(q) || x.k.startsWith(q) || x.name.includes(q))
      .sort((a, b) => (b.name === q || b.k === q) - (a.name === q || a.k === q) || (count.get(b.i)?.n || 0) - (count.get(a.i)?.n || 0))
      .slice(0, 5);
    if (!hits.length) { res.innerHTML = `<div class="card empty"><p>"${esc(state.q)}" ile eşleşen hisse yok.</p></div>`; return; }
    res.innerHTML = hits.map((h) => {
      const rows = holdersOf(H, h.i);
      return `<section class="card"><div class="card-head"><h2>${esc(stockName(H, h.i))} <span class="dim mono">${esc(h.key)}</span></h2>
        <span class="sub">${num(rows.length, 0)} fon taşıyor</span></div>
        <div class="table-wrap"><table class="compact">
        <thead><tr><th class="left">Fon</th><th class="left">Kategori</th><th>Not</th><th>Ağırlık</th><th>Rapor</th></tr></thead>
        <tbody>${rows.map((r) => {
          const f = store.byCode.get(r.c);
          return `<tr class="row-link" data-href="#/fon/${encodeURIComponent(r.c)}">
            <td class="fund-cell left">${codeChip(r.c)}<span class="name">${esc(f?.n || "")}</span></td>
            <td class="left dim cat-cell">${esc(f?.k || "")}</td><td>${f ? gradeBadge(f) : ""}</td>
            <td><span class="wbar"><i style="width:${Math.min(100, r.w * 5)}%"></i></span>%${num(r.w, 2)}</td><td class="dim">${dateTR(r.d)}</td></tr>`;
        }).join("")}</tbody></table></div></section>`;
    }).join("");
    bindRows(res);
  };
  app.querySelector("#sq").addEventListener("input", debounce((e) => { state.q = e.target.value; draw(); }, 180));
  draw();
}

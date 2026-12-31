import { esc, num, pctCell, money, gradeBadge, searchFunds, searchKey, COMPONENT_LABELS, RETURN_LABELS, totalPenalty } from "../util.js";
import { lineChart, rebase } from "../chart.js";
import { HISTORY_ERROR } from "../portfolio.js";
import { loadHoldings, overlap, stockName } from "../holdings.js";

const MAX = 5;

export async function render(app, route, store) {
  const codes = (route.params.get("f") || "").split(",").map(searchKey)
    .filter((c) => store.byCode.has(c)).slice(0, MAX);
  const funds = codes.map((c) => store.byCode.get(c));
  const setCodes = (list) => { location.hash = `#/karsilastir?f=${list.join(",")}`; };

  // Satır: fn(f) sayı döndürürse fmt ile yazılır ve en iyi değer vurgulanır; metin döndürürse olduğu gibi.
  const R = (label, fn, best, fmt = (v) => v) => {
    const vals = funds.map(fn);
    const nums = vals.filter((v) => typeof v === "number" && isFinite(v));
    const target = best === "max" ? Math.max(...nums) : best === "min" ? Math.min(...nums) : null;
    return `<tr><td>${label}</td>${vals.map((v) => {
      const isBest = best && typeof v === "number" && v === target && nums.length > 1;
      return `<td class="${isBest ? "best" : ""}">${typeof v === "number" || v == null ? fmt(v) : v}</td>`;
    }).join("")}</tr>`;
  };
  const section = (title, rows) => `<tr class="group"><td colspan="${funds.length + 1}">${title}</td></tr>${rows.join("")}`;

  app.innerHTML = `
  <section class="card">
    <div class="card-head"><h2>Fon seç</h2><span class="sub">En fazla ${MAX} fon</span></div>
    <div class="picker">
      ${funds.map((f) => `<span class="chip">${esc(f.c)}<button data-remove="${esc(f.c)}" aria-label="${esc(f.c)} çıkar">×</button></span>`).join("")}
      ${funds.length < MAX ? `<span class="autocomplete"><input id="addFund" type="search" placeholder="Fon ekle…" autocomplete="off"><div class="ac-list" id="addList" hidden></div></span>` : ""}
    </div>
  </section>
  ${funds.length < 2 ? `<div class="card empty"><h3>Karşılaştırmak için en az iki fon seçin</h3>
     <p>Sıralama sayfasında satırlardaki kutucukları işaretleyebilir ya da yukarıdan fon ekleyebilirsiniz.</p></div>` : `
  <section class="card">
    <div class="card-head"><h2>Fiyat performansı</h2><span class="sub">Haftalık kapanış, ortak başlangıç = 100</span></div>
    <div class="chart" id="cmpChart"><div class="loading"><div class="spinner"></div></div></div>
    <p class="chart-note dim" id="cmpMissing" hidden></p>
  </section>
  <section class="card">
    <div class="table-wrap"><table class="compare">
      <thead><tr><th></th>${funds.map((f) => `<th><a href="#/fon/${encodeURIComponent(f.c)}" class="mono">${esc(f.c)}</a><div class="th-name">${esc(f.n)}</div></th>`).join("")}</tr></thead>
      <tbody>
        ${section("Derecelendirme", [
          R("Not", (f) => gradeBadge(f) + ` <span class="dim">${esc(f.sig)}</span>`),
          R("Final skor", (f) => f.s, "max", (v) => num(v, 1)),
          R("Kategori", (f) => esc(f.k)),
          R("Kategori sırası", (f) => `${f.rk} / ${f.ct}`),
          R("Toplam ceza", totalPenalty, "min", (v) => (v ? "−" + num(v, 1) : "0")),
        ])}
        ${section("Bileşenler", Object.keys(COMPONENT_LABELS).map((k) => R(COMPONENT_LABELS[k], (f) => f.b[k], "max", (v) => num(v, 1))))}
        ${section("Getiri", Object.entries(RETURN_LABELS).map(([k, l]) => R(l, (f) => f.r[k], "max", (v) => pctCell(v))))}
        ${section("Risk", [
          R("Volatilite", (f) => f.m.vol, "min", (v) => `%${num(v, 1)}`),
          R("Maks. düşüş", (f) => f.m.mdd, "min", (v) => `−%${num(v, 1)}`),
          R("Sharpe", (f) => f.m.sharpe, "max", (v) => num(v)),
          R("Sortino", (f) => f.m.sortino, "max", (v) => num(v)),
          R("Alfa", (f) => f.m.alpha, "max", (v) => pctCell(v)),
        ])}
        ${section("Fon", [
          R("Büyüklük", (f) => f.aum, "max", money),
          R("Yatırımcı", (f) => f.inv, "max", (v) => num(v, 0)),
          R("1A yatırımcı değişimi", (f) => f.ig, "max", (v) => pctCell(v, 1)),
          R("Yönetim ücreti", (f) => f.fee, "min", (v) => `%${num(v)}`),
          R("Toplam gider oranı (yıllık)", (f) => f.tgo?.y ?? null, "min", (v) => (v == null ? "—" : `%${num(v)}`)),
        ])}
      </tbody></table></div>
  </section>
  <section class="card" id="cmpOverlap" hidden></section>`}`;

  app.querySelectorAll("[data-remove]").forEach((b) =>
    b.addEventListener("click", () => setCodes(codes.filter((c) => c !== b.dataset.remove))));

  const input = app.querySelector("#addFund"), list = app.querySelector("#addList");
  input?.addEventListener("input", () => {
    const q = input.value.trim();
    if (!q) { list.hidden = true; return; }
    const hits = searchFunds(store.funds, q, { limit: 10, exclude: codes });
    list.innerHTML = hits.map((f) => `<div class="ac-item" data-add="${esc(f.c)}"><b class="mono">${esc(f.c)}</b><span class="ac-name">${esc(f.n)}</span></div>`).join("")
      || `<div class="ac-item dim">Sonuç yok</div>`;
    list.hidden = false;
  });
  input?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") list.querySelector("[data-add]")?.click();
    if (e.key === "Escape") list.hidden = true;
  });
  if (input && funds.length < 2) input.focus();
  list?.addEventListener("click", (e) => {
    const it = e.target.closest("[data-add]");
    if (it) setCodes([...codes, it.dataset.add]);
  });

  if (funds.length >= 2) overlapCard(app.querySelector("#cmpOverlap"), funds);
  if (funds.length >= 2) {
    const hists = await Promise.all(funds.map((f) => store.history(f.c).catch(() => undefined)));
    const failed = funds.filter((f, i) => hists[i] === undefined).map((f) => f.c);
    if (failed.length === funds.length) {
      app.querySelector("#cmpChart").innerHTML = `<div class="empty">${HISTORY_ERROR}</div>`;
      return;
    }
    if (failed.length) {
      const note = app.querySelector("#cmpMissing");
      note.textContent = `Grafikte eksik: ${failed.join(", ")}. ${HISTORY_ERROR}`;
      note.hidden = false;
    }
    const from = new Date(Date.parse(store.meta.lastDataDate) - 365 * 86400000).toISOString().slice(0, 10);
    const start = hists.filter(Boolean).map((h) => h.d.find((d) => d >= from) || h.d[0]).sort().pop();
    lineChart(app.querySelector("#cmpChart"),
      funds.map((f, i) => (hists[i] ? { name: f.c, ...rebase(hists[i].d, hists[i].p, start) } : null)).filter(Boolean),
      { base: 100, format: (v) => num(v, 0) });
  }
}

// Hisse çakışması (KAP): seçilen fon çiftlerinin ortak hisse payı ve hepsinde ortak hisseler
async function overlapCard(el, funds) {
  const H = await loadHoldings();
  const have = funds.filter((f) => H?.maps.has(f.c));
  if (!el || !el.isConnected || have.length < 2) return;
  const common = [...H.maps.get(have[0].c).keys()].filter((k) => have.every((f) => H.maps.get(f.c).has(k)))
    .map((k) => ({ k, w: have.map((f) => H.maps.get(f.c).get(k)) }))
    .sort((a, b) => Math.min(...b.w) - Math.min(...a.w)).slice(0, 15);
  const cell = (a, b) => {
    if (a === b) return `<td class="dim">—</td>`;
    const o = overlap(H, a.c, b.c);
    const tone = o.w >= 50 ? "down" : o.w >= 25 ? "warn-text" : "";
    return `<td class="${tone}" title="${o.n} ortak hisse">%${num(o.w, 1)}</td>`;
  };
  el.hidden = false;
  el.innerHTML = `<div class="card-head"><h2>Hisse çakışması (KAP)</h2><span class="sub">Ortak hisselerde küçük ağırlıkların toplamı · %50 üstü kırmızı</span></div>
    <div class="table-wrap"><table class="compact overlap">
      <thead><tr><th></th>${have.map((f) => `<th scope="col" class="mono">${esc(f.c)}</th>`).join("")}</tr></thead>
      <tbody>${have.map((a) => `<tr><th scope="row" class="left mono">${esc(a.c)}</th>${have.map((b) => cell(a, b)).join("")}</tr>`).join("")}</tbody>
    </table></div>
    ${common.length ? `<h3 class="mini-h">Hepsinde ortak hisseler</h3><div class="table-wrap"><table class="compact">
      <thead><tr><th class="left">Hisse</th>${have.map((f) => `<th class="mono">${esc(f.c)}</th>`).join("")}</tr></thead>
      <tbody>${common.map((x) => `<tr><td class="left"><a href="#/hisse?s=${encodeURIComponent(H.s[x.k][0])}">${esc(stockName(H, x.k))}</a></td>
        ${x.w.map((w) => `<td>%${num(w, 2)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : `<p class="dim">Seçilen fonların hepsinde ortak hisse yok.</p>`}
    ${have.length < funds.length ? `<p class="dim small-note">${funds.filter((f) => !H.maps.has(f.c)).map((f) => esc(f.c)).join(", ")}: KAP hisse listesi yok (hisse taşımıyor ya da rapor henüz okunmadı).</p>` : ""}`;
}

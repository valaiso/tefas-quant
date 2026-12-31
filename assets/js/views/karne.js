// Süreklilik Karnesi: notlar kalıcı mı? (point-in-time aylık skorlardan) ve haftalık not değişiklikleri akışı
import { esc, num, dateTR, codeChip, SIGNALS } from "../util.js";
import { lineChart } from "../chart.js";
import { bindRows } from "./common.js";

const GRADE_CLS = Object.fromEntries(SIGNALS.map((s) => [s.grade, s.cls]));
const GRADES = ["A+", "A", "B", "C", "D"];
const badge = (g) => (g === "out"
  ? `<span class="grade grade-out" title="Artık skorlanmıyor (kapandı, fiyatı durdu ya da listeden çıktı)">—</span>`
  : `<span class="grade ${GRADE_CLS[g] || ""}">${esc(g)}</span>`);
const state = { week: 0, only: "all" };
let cache = null;

async function load() {
  if (!cache) {
    const v = Date.now().toString(36).slice(0, -3);
    const get = (p) => fetch(`${p}?v=${v}`).then((r) => (r.ok ? r.json() : null)).catch(() => null);
    const [bt, ch] = await Promise.all([get("data/backtest.json"), get("data/changes.json")]);
    const data = { p: bt?.persistence || null, ch: ch || { weeks: [] } };
    if (!bt || !ch) return data;  // yüklenemeyen dosya saklanmaz, sonraki açılış yeniden dener
    cache = data;
  }
  return cache;
}

function stayCard(label, top, bottom, k) {
  const t = top?.[k], b = bottom?.[k];
  if (!t?.n) return "";
  const cls = (x) => (x == null ? "" : x >= 35 ? "up" : x < 25 ? "down" : "");
  return `<div class="card persist-card">
    <div class="persist-h">${label} sonra</div>
    <div class="persist-main ${cls(t.stay)}">%${num(t.stay, 0)}</div>
    <div class="persist-sub">üst çeyrekteki fonların hâlâ üst çeyrekte olma oranı</div>
    <div class="persist-rows">
      <div><span>Rastgele beklenti</span><b>%25</b></div>
      <div><span>Alt çeyrek alt çeyrekte kaldı</span><b>%${num(b?.stay, 0)}</b></div>
      <div><span>Artık skorlanmıyor</span><b>%${num(t.gone, 1)}</b></div>
      <div><span>Gözlem</span><b>${num(t.n, 0)}</b></div>
    </div></div>`;
}

function transitionTable(tr) {
  if (!tr) return "";
  const cols = [...GRADES, "out"];
  const heat = (v) => `background: color-mix(in srgb, var(--accent) ${Math.min(60, Math.round(v * 0.9))}%, transparent)`;
  return `<div class="table-wrap"><table class="compact transition">
    <caption class="sr-only">Başlangıç notuna göre 12 ay sonraki notun dağılımı (yüzde)</caption>
    <thead><tr><th scope="col" class="left">Bugünkü not</th>${cols.map((g) => `<th scope="col">${g === "out" ? "Çıktı" : g}</th>`).join("")}<th scope="col">Gözlem</th></tr></thead>
    <tbody>${GRADES.map((g0) => {
      const r = tr[g0] || {};
      return `<tr><th scope="row" class="left">${badge(g0)}</th>${cols.map((g1) => {
        const v = r[g1] ?? 0;
        return `<td class="${g0 === g1 ? "diag" : ""}" style="${heat(v)}">%${num(v, 0)}</td>`;
      }).join("")}<td class="dim">${num(r.n, 0)}</td></tr>`;
    }).join("")}</tbody></table></div>`;
}

function weekFeed(ch) {
  const weeks = ch.weeks || [];
  if (!weeks.length) return `<p class="dim">Henüz not değişikliği kaydı yok (günlük skor fotoğrafları biriktikçe dolar).</p>`;
  const w = weeks[Math.min(state.week, weeks.length - 1)];
  const items = w.items.filter((x) => state.only === "all" || (state.only === "up" ? x.dir > 0 : x.dir < 0));
  return `<div class="feed-head">
      <label class="field"><span>Hafta</span><select id="kWeek">${weeks.map((x, i) =>
        `<option value="${i}" ${i === state.week ? "selected" : ""}>${dateTR(x.from)} → ${dateTR(x.to)} · ↑${x.up} ↓${x.down}</option>`).join("")}</select></label>
      <div class="seg" role="group" aria-label="Yön">${[["all", "Hepsi"], ["up", `Yükselen (${w.up})`], ["down", `Düşen (${w.down})`]].map(([k, l]) =>
        `<button type="button" data-only="${k}" aria-pressed="${state.only === k}">${l}</button>`).join("")}</div>
    </div>
    ${items.length ? `<div class="table-wrap"><table class="compact feed">
      <thead><tr><th class="left">Fon</th><th class="left">Kategori</th><th>Önce</th><th></th><th>Sonra</th><th>Skor</th></tr></thead>
      <tbody>${items.slice(0, 100).map((x) => `<tr class="row-link" data-href="#/fon/${encodeURIComponent(x.c)}">
        <td class="fund-cell left">${codeChip(x.c)}<span class="name">${esc(x.n)}</span></td>
        <td class="left dim cat-cell">${esc(x.k || "")}</td>
        <td>${badge(x.from)}</td><td class="${x.dir > 0 ? "up" : "down"}" aria-label="${x.dir > 0 ? "yükseldi" : "düştü"}">${x.dir > 0 ? "▲" : "▼"}</td><td>${badge(x.to)}</td>
        <td class="num">${num(x.s0, 1)} → <b>${num(x.s1, 1)}</b></td></tr>`).join("")}</tbody></table></div>
      ${items.length > 100 ? `<p class="dim">İlk 100 değişiklik gösteriliyor.</p>` : ""}` : `<p class="dim">Bu hafta bu yönde değişiklik yok.</p>`}`;
}

export async function render(app, _route, _store) {
  const { p, ch } = await load();
  app.innerHTML = `
  <section class="card method-intro" style="background: linear-gradient(120deg, var(--brand), var(--brand-2)); color: #fff">
    <h2>TEFAS Süreklilik Karnesi</h2>
    <p>İyi not alan fon iyi kalıyor mu? Her ay sonunda yalnızca o güne kadarki veriyle verilen skorlarla, kategorisinin üst çeyreğindeki
      fonların aylar sonra nerede olduğu ölçülür. Sıralama şans olsaydı üst çeyrekte kalma oranı %25 olurdu; bunun belirgin üstü notların
      kalıcı bir şeyi ölçtüğünü gösterir. Alttaki akış, her hafta notu değişen fonları listeler.</p>
  </section>

  ${p ? `<section>
    <div class="section-head"><h2>Üst çeyrekte kalma</h2><span class="sub">${num(p.months, 0)} aylık point-in-time skor geçmişi · kategoride en az 8 fon</span></div>
    <div class="grid grid-3">${["3", "6", "12"].map((k) => stayCard(`${k} ay`, p.quartile, p.bottom, k)).join("")}</div>
  </section>
  <section class="card">
    <div class="card-head"><h2>12 ay sonra üst çeyrekte kalma, başlangıç ayına göre</h2><span class="sub">Kesikli çizgi: rastgele beklenti %25</span></div>
    <div id="kChart" class="chart"></div>
  </section>
  <section class="card">
    <div class="card-head"><h2>12 ay sonra not dağılımı</h2><span class="sub">Satır: o ayın notu · sütun: 12 ay sonraki not (%)</span></div>
    ${transitionTable(p.transition)}
    <p class="dim small-note">"Çıktı": 12 ay sonra artık skorlanmayan fonlar (kapandı, fiyatı durdu ya da listeden çıktı). A+ notu sıkı şartlarla verildiği için
      A+'da kalma oranı düşük görünebilir; A+ ve A birlikte okunmalıdır.</p>
  </section>` : `<div class="card empty"><p>Süreklilik verisi henüz üretilmedi.</p></div>`}

  <section class="card">
    <div class="card-head"><h2>Haftalık not değişiklikleri</h2><span class="sub">Günlük skor fotoğraflarından · haftanın son skor günü</span></div>
    <div id="kFeed">${weekFeed(ch)}</div>
  </section>`;

  const el = app.querySelector("#kChart");
  const s = p?.quartile?.["12"]?.series || [];
  if (el && s.length) {
    lineChart(el, [
      { name: "Üst çeyrekte kalma (12 ay)", d: s.map((x) => x[0]), v: s.map((x) => x[1]) },
      { name: "Rastgele beklenti", d: s.map((x) => x[0]), v: s.map(() => 25), dashed: true, color: "var(--text-dim)" },
    ], { height: 240, format: (v) => `%${num(v, 0)}` });
  }
  const feed = app.querySelector("#kFeed");
  const bindFeed = () => {
    feed.querySelector("#kWeek")?.addEventListener("change", (e) => { state.week = +e.target.value; feed.innerHTML = weekFeed(ch); bindFeed(); });
    feed.querySelectorAll("[data-only]").forEach((b) => b.addEventListener("click", () => { state.only = b.dataset.only; feed.innerHTML = weekFeed(ch); bindFeed(); }));
    bindRows(feed);
  };
  bindFeed();
}

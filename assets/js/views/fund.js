import { esc, num, pct, pctCell, money, dateTR, gradeBadge, signalPill, codeChip, scoreBar, COMPONENT_LABELS, RETURN_LABELS, absText, totalPenalty, withSuffix } from "../util.js";
import { lineChart, rebase } from "../chart.js";
import { bindRows, gradeCheckNote } from "./common.js";
import { HISTORY_ERROR } from "../portfolio.js";
import { loadHoldings, similar, stockName, stockKey } from "../holdings.js";

const PERIODS = [
  { key: "6a", label: "6A", days: 182 },
  { key: "1y", label: "1Y", days: 365 },
  { key: "3y", label: "3Y", days: 1100 },
  { key: "5y", label: "5Y", days: 1830 },
];

function ring(score) {
  const r = 52, c = 2 * Math.PI * r, v = Math.max(0, Math.min(100, score || 0));
  return `<svg class="ring" viewBox="0 0 128 128" aria-label="Skor ${num(score, 1)}">
    <circle cx="64" cy="64" r="${r}" class="ring-bg"/>
    <circle cx="64" cy="64" r="${r}" class="ring-fg" stroke-dasharray="${(c * v) / 100} ${c}" transform="rotate(-90 64 64)"/>
    <text x="64" y="62" text-anchor="middle" class="ring-val">${num(score, 1)}</text>
    <text x="64" y="82" text-anchor="middle" class="ring-cap">/ 100</text></svg>`;
}

function waterfall(f, weights) {
  const rows = Object.entries(weights).map(([k, w]) =>
    `<tr><td>${COMPONENT_LABELS[k]} <span class="dim">× %${num(w * 100, 0)}</span></td><td class="score-cell">${scoreBar(f.b[k])}</td><td class="num">${num(f.b[k] * w, 1)}</td></tr>`);
  const pen = [
    ["Az yatırımcı cezası", -f.p.investor],
    ["Net nakit çıkışı cezası", -f.p.outflow],
    ["Getiri anomalisi cezası", -f.p.anomaly],
    ["Kurucu riski cezası", -(f.p.founder || 0)],
    ["Sert düşüş cezası (son 3 ay)", -(f.p.drawdown || 0)],
    ["Veri güveni ayarı", f.adj.confidence],
    ["Yatırımcı istikrarı ayarı", f.adj.stability],
  ].map(([label, v]) =>
    `<tr class="${v ? "" : "muted"}"><td>${label}</td><td></td><td class="num ${v > 0 ? "up" : v < 0 ? "down" : "dim"}">${v ? (v > 0 ? "+" : "−") + num(Math.abs(v), 1) : "0"}</td></tr>`);
  return `<table class="waterfall">
    <tbody>${rows.join("")}
      <tr class="subtotal"><td>Bileşen skoru</td><td></td><td class="num">${num(f.abs, 1)}</td></tr>
      ${pen.join("")}
      <tr class="total"><td>Final skor</td><td></td><td class="num">${num(f.s, 1)}</td></tr>
    </tbody></table>`;
}

export async function render(app, route, store, opts = {}) {
  const base = opts.base || "#/fon/";
  const bes = !!opts.bes;
  const chip = (c) => `<a class="code-chip" href="${base}${encodeURIComponent(c)}">${esc(c)}</a>`;
  const f = store.byCode.get(route.arg);
  if (!f) {
    const ex = store.meta.excluded.find((x) => x.code === route.arg);
    app.innerHTML = ex
      ? `<div class="card notice-card warn"><h3>${esc(ex.code)} derecelendirilmiyor</h3>
          <p>${esc(ex.name)}</p><p>Neden: <b>${esc(ex.reason)}</b> · Son fiyat: ${dateTR(ex.lastDate)}</p>
          <p class="dim">İşlemleri durdurulmuş, fiyatı ${store.meta.config.stalePriceDays} günden uzun süredir yayımlanmayan ya da pay adedi ve yatırımcı sayısı donmuş fonlar alınıp satılamadığı için sıralamaya alınmaz.</p></div>`
      : `<div class="card empty"><h3>Fon bulunamadı</h3><p>${esc(route.arg || "")} kodlu fon derecelendirilen fonlar arasında yok.</p></div>`;
    return;
  }

  const peers = store.funds.filter((x) => x.k === f.k).sort((a, b) => a.rk - b.rk);
  const around = peers.slice(0, 8);
  if (!around.includes(f)) around.push(f);
  const penaltySum = totalPenalty(f);
  const rk = f.rk2 || {};
  // Kurucu uyarıları: SPK'nın fonlarını kapattığı şirketler (süresiz) ve aşırı getiri yazan kurucular (12 ay)
  const founderName = (f.fd || "").replace(/\s+/g, " ").trim();
  const closed = bes ? null : store.meta.founderWarnings?.closed?.[founderName];
  const early = bes ? null : store.meta.founderWarnings?.early?.[founderName];
  const frk = store.meta.founderRisk?.[f.fd];
  const rfc = store.meta.config.riskFlags || {};
  const sbc = store.meta.config.strongBuy || {};
  const SB_LABELS = [
    ["top", `Kategorisinde en üst %${100 - (sbc.top_percentile ?? 95)}`],
    ["history", `En az ${Math.round((sbc.min_history_days ?? 252) / 21)} ay fiyat geçmişi`],
    ["investors", `En az ${num(sbc.min_investors ?? 1000, 0)} yatırımcı`],
    ["aum", `En az ${money(sbc.min_aum ?? 1e8)} büyüklük`],
    ["anomaly", "Getiri anomalisi cezası yok"],
    ["streak", `Önceki ${sbc.streak_months ?? 2} ay sonunda da A veya A+`],
    ["founder", "Kurucu riski yok"],
    ["tail", "Kuyruk riski kategorinin en kötü %10'unda değil"],
    ["hot", `Son 1 ayda büyüklüğün %${rfc.hot_money_flow_pct ?? 30}'undan fazla net giriş (sıcak para) yok`],
  ];
  const sbList = f.sb && Object.keys(f.sb).length
    ? `<section class="card"><div class="card-head"><h2>GÜÇLÜ AL kriterleri</h2>
        <span class="sub">${f.g === "A+" ? "Tüm şartlar sağlanıyor" : "A+ / GÜÇLÜ AL için hepsi gerekli"}</span></div>
        <ul class="checklist">${SB_LABELS.map(([k, l]) => `<li class="${f.sb[k] ? "ok" : "no"}"><span>${f.sb[k] ? "✓" : "✗"}</span>${l}</li>`).join("")}</ul></section>`
    : "";

  app.innerHTML = `
  <section class="fund-hero">
    <div class="fund-hero-main">
      <div class="fund-hero-tags"><span class="tag">${esc(f.k)}</span>${f.q ? `<span class="tag tag-warn">Nitelikli yatırımcı</span>` : ""}
        ${bes ? `<span class="tag">${esc(f.co)}</span>${f.bf ? `<span class="tag tag-warn" title="${esc(f.bf)}">Şirket içi (BEFAS'ta yok)</span>` : `<span class="tag">BEFAS'a açık</span>`}
          <a class="tag" href="https://www.tefas.gov.tr/FonAnaliz.aspx?FonKod=${encodeURIComponent(f.c)}" target="_blank" rel="noopener">TEFAS ↗</a>` : ""}
        ${signalPill(f.sig)}${f.fk ? `<span class="tag tag-danger">Kurucu riski</span>` : early ? `<span class="tag tag-warn">Kurucu erken uyarısı</span>` : ""}</div>
      <h2><span class="mono">${esc(f.c)}</span> ${esc(f.n)}</h2>
      <div class="fund-hero-figs">
        <div><span>Kategori sırası</span><b>${f.rk} / ${f.ct}</b></div>
        <div><span>Genel sıra</span><b>${f.or} / ${store.funds.length}</b></div>
        <div><span>Kategori yüzdeliği</span><b>%${num(f.pc, 0)}</b></div>
        <div><span>Veri güveni</span><b>%${num(f.cf, 0)}</b></div>
        <div><span>Fon büyüklüğü</span><b>${money(f.aum)}</b></div>
        <div><span>${bes ? "Katılımcı" : "Yatırımcı"}</span><b>${num(f.inv, 0)}</b></div>
      </div>
    </div>
    <div class="fund-hero-score">${ring(f.s)}<div class="fund-grade">${gradeBadge(f)}<span>${esc(f.sig)}</span></div></div>
  </section>
  ${!bes && absText(f, store.meta.ctx) ? `<div class="notice">⚖ <b>Mutlak bağlam:</b> ${closed ? "" : `${esc(f.g)} notu fonun kategorisindeki yerini gösterir, kazancını değil.`}
    ${esc(absText(f, store.meta.ctx))}</div>` : ""}
  ${bes ? "" : `<div id="gradeNote" hidden></div>`}

  ${f.fk ? `<div class="notice danger">⛔ <b>Kurucu riski (${esc(f.fd || "portföy şirketi")}):</b>
    ${closed ? `${esc(closed.why)}. Bu uyarı süresizdir. ` : ""}${frk || !closed ? `Bu şirketin halka açık
    ${frk?.total ?? "?"} fonundan ${frk?.problem ?? "birçoğu"} tanesi işleme kapalı, çökmüş ya da fiyatı durmuş.` : ""}
    Aynı kurucunun işlem gören fonları da benzer riski taşıyabilir; bu fon −${num(f.p.founder, 0)} puan ceza aldı, ${closed ? "notu kategorideki sırası ne olursa olsun D / UZAK DUR olur ve model portföylere alınmaz" : "notu en fazla İZLE olabilir"}.</div>` : ""}
  ${early && !f.fk ? `<div class="notice warn">⚠ <b>Kurucu erken uyarısı (${esc(f.fd)}):</b> ${dateTR(early.date)} itibarıyla bu şirketin fonlarının
    yaklaşık %${num(early.share * 100, 0)} kadarı son 1 yılda kendi kategorisinin çok üstünde getiri yazdı. Uyarı ${dateTR(early.until)} tarihine kadar sürer.
    Fonun notunu değiştirmez; bu şirketin fonları o tarihe kadar model portföylere alınmaz.
    <span class="dim">Aynı örüntü 2026'da kapatılan yedi şirketin beşinde kapanıştan önce görülmüştü, ama boşuna uyarı verdiği şirketler de oldu.</span></div>` : ""}

  ${f.cap?.qualified ? `<div class="notice warn">⚠ <b>Önerilmez · nitelikli yatırımcı / serbest fon:</b> standart fonlardaki çeşitlendirme
    sınırları (bir şirkete en fazla %10, %5'i aşanların toplamı en fazla %40) bu fonlarda uygulanmayabilir; portföy 1–2 hisseye
    yoğunlaşabilir. TEFAS hisse bazında dağılım vermediği için yoğunlaşma ölçülemez; bu yüzden notu en fazla İZLE (B) olur.</div>` : ""}
  ${f.cap?.concentration ? `<div class="notice danger">⛔ <b>Önerilmez · hisse yoğunlaşması (KAP ${esc(f.kap?.per || "")} raporu):</b>
    en büyük hisse ${esc(f.kap?.name || "—")} portföyün %${num(f.kap?.max, 1)} kadarı, en büyük 3 hissenin toplamı %${num(f.kap?.top3, 1)}.
    Tek bir şirketteki sorun fonu sert düşürebilir; notu en fazla İZLE (B) olur.</div>` : ""}
  ${f.kap && f.kap.n > 0 && !f.cap?.concentration ? `<div class="notice">▦ <b>Portföy (KAP ${esc(f.kap.per || "")} raporu, ${esc((f.kap.date || "").slice(0, 10))}):</b>
    ${num(f.kap.n, 0)} hisse, hisselerin portföydeki payı %${num(f.kap.eq, 1)} · en büyük hisse ${esc(f.kap.name || "—")} %${num(f.kap.max, 1)} ·
    ilk 3 hisse %${num(f.kap.top3, 1)}, ilk 5 hisse %${num(f.kap.top5, 1)}.</div>` : ""}
  ${f.sp ? `<div class="notice warn">⚠ <b>Hatalı görünen fiyat hesaba alınmadı:</b> TEFAS'ta ${dateTR(f.sp.date)} tarihinden itibaren görünen fiyat (${num(f.sp.price, 4)})
    bir günde ${num(f.sp.ratio, 1)} katına çıktı, pay adedi ise neredeyse aynı kaldı. Puan ve getiriler önceki fiyatla (${num(f.sp.last, 4)}) hesaplanır. TEFAS kaydı düzeltirse
    ya da fiyat 10 işlem günü aynı düzeyde kalırsa bu not kalkar.</div>` : ""}
  ${f.kp ? `<div class="notice">💰 <b>Kâr payı dağıtan fon:</b> son 5 yılda ${num(f.kp.n, 0)} dağıtım tespit edildi
    (sonuncusu ${dateTR(f.kp.last)}, yaklaşık %${num(f.kp.lastPct, 1)}${f.kp.y1 ? `; son 1 yılda toplam ~%${num(f.kp.y1, 1)}` : ""}).
    Getiriler, grafik ve skor dağıtılan kâr payı fona yeniden yatırılmış varsayımıyla (toplam getiri) hesaplanır.
    <span class="dim">TEFAS dağıtım verisi vermediği için dağıtım günleri fiyattan tahmin edilir: pay adedi değişmeden fiyat kategorisinden belirgin fazla düştüğü gün.</span></div>` : ""}
  ${f.cap?.young ? `<div class="notice warn">⚠ <b>Önerilmez · kısa geçmiş:</b> fonun ${num(f.hd, 0)} işlem günlük geçmişi var (1 yıldan az).
    Kısa geçmişteki yüksek getiri tek bir sıçramadan gelebilir; bu yüzden notu en fazla İZLE (B) olur.</div>` : ""}

  ${(f.p.drawdown || 0) > 0 ? `<div class="notice warn">↘ <b>Sert düşüş:</b> son 3 ayda tepeden %${num(rk.dd3m, 1)} düştü,
    kategorisinin ${num(rk.ddRel, 1)} puan üstünde (−${num(f.p.drawdown, 0)} puan ceza). Testlerde böyle fonlar sonraki yıl kategorisinin gerisinde kaldı.</div>` : ""}

  ${rk.conc ? `<div class="notice">ℹ <b>Yoğunlaşma notu (ceza yok):</b> son 1 ayda yatırımcı sayısı ${pct(f.ig, 1)} değişirken
    büyüklüğün ${withSuffix(pct(rk.flow1m, 1), "possessive")} kadar net para girdi; para daha az ama daha büyük yatırımcıda toplanıyor.
    Büyük bir yatırımcının çıkışı fonu zorlayabilir; ancak testlerde bu örüntü sonraki getiriyi düşürmedi, bu yüzden puan kesilmiyor.</div>` : ""}

  ${f.p.anomaly > 0 ? `<div class="notice warn">⚠ <b>Getiri anomalisi:</b> 1 yıllık getirisi (${pct(f.r["1y"], 1)}) kategorisinin çok üstünde,
    bu yüzden −${num(f.p.anomaly, 1)} puan ceza aldı. Pürüzsüz ve olağan dışı yüksek getiri, değerlemesi zor ya da likit olmayan
    varlıklara işaret edebilir; portföy dağılımını ve KAP bildirimlerini kontrol edin.</div>` : ""}

  <div class="grid grid-2">
    <section class="card">
      <div class="card-head"><h2>Skor nasıl oluştu?</h2><span class="sub">${penaltySum ? `Toplam ceza −${num(penaltySum, 1)}` : "Ceza yok"}</span></div>
      ${waterfall(f, store.meta.config.weights)}
    </section>
    <section class="card">
      <div class="card-head"><h2>Fiyat performansı</h2>
        <div class="seg" id="periodSeg">${PERIODS.map((p) => `<button data-k="${p.key}" aria-pressed="${p.key === "1y"}">${p.label}</button>`).join("")}</div>
      </div>
      <div class="chart" id="priceChart"><div class="loading"><div class="spinner"></div></div></div>
      <div class="period-compare" id="periodCompare"></div>
      <p class="chart-note dim">Haftalık kapanış, dönem başı = 100. Kesik gri çizgi: ${esc(f.k)} kategorisinin eşit ağırlıklı ortalaması.
        TÜFE: aylık enflasyon (TCMB EVDS), ölçüldüğü aya göre; henüz açıklanmamış ay son açıklanan aylık oranla. Dolar/TL: kur.</p>
    </section>
  </div>

  ${sbList}
  <section class="card" id="holdCard" hidden></section>

  <div class="grid grid-3">
    <section class="card">
      <div class="card-head"><h2>Getiriler</h2></div>
      <table class="kv">${Object.entries(RETURN_LABELS).map(([k, l]) => `<tr><td>${l}</td><td>${pctCell(f.r[k])}</td></tr>`).join("")}
        <tr><td>Yıllık bileşik (CAGR)</td><td>${pctCell(f.m.cagr)}</td></tr></table>
    </section>
    <section class="card">
      <div class="card-head"><h2>Risk</h2><span class="sub">Son 1 yıl</span></div>
      <table class="kv">
        <tr><td>Volatilite (yıllık)</td><td>%${num(f.m.vol, 1)}</td></tr>
        <tr><td>Maksimum düşüş</td><td class="${Math.abs(f.m.mdd || 0) >= 0.05 ? "down" : ""}">${Math.abs(f.m.mdd || 0) >= 0.05 ? `−%${num(f.m.mdd, 1)}` : "%0,0"}</td></tr>
        ${(f.m.vol ?? 99) < 2 ? `<tr><td>Sharpe / Sortino</td><td class="dim" title="Oynaklık %2'nin altında: fark ve dalgalanma çok küçük olduğu için oranlar uç değerler üretir, yorumlanmaz">düşük oynaklık, anlamlı değil</td></tr>`
          : `<tr><td>Sharpe</td><td>${num(f.m.sharpe)}</td></tr>
        <tr><td>Sortino</td><td>${num(f.m.sortino)}</td></tr>`}
        <tr><td>Calmar</td><td>${num(f.m.calmar)}</td></tr>
        <tr><td title="Günlük getirilerin otokorelasyonu; yüksekse fiyat olağan dışı pürüzsüz">Pürüzsüzlük (otokorelasyon)</td><td>${num(f.m.ac1)}</td></tr>
        <tr><td>Beta (kategoriye göre, ${store.meta.config.historyYears}Y)</td><td>${num(f.m.beta)}</td></tr>
        <tr><td>Alfa (yıllık)</td><td>${pctCell(f.m.alpha)}</td></tr>
        <tr><td>Bilgi oranı</td><td>${num(f.m.ir)}</td></tr>
      </table>
    </section>
    <section class="card">
      <div class="card-head"><h2>Yatırımcı & akış</h2></div>
      <table class="kv">
        <tr><td>Yatırımcı sayısı</td><td>${num(f.inv, 0)}</td></tr>
        <tr><td>Yatırımcı değişimi (1A)</td><td>${pctCell(f.ig, 1)}</td></tr>
        <tr><td>Net akış (1 hafta)</td><td class="${f.fl["1w"] >= 0 ? "up" : "down"}">${money(f.fl["1w"])}</td></tr>
        <tr><td>Net akış (1 ay)</td><td class="${f.fl["1m"] >= 0 ? "up" : "down"}">${money(f.fl["1m"])}</td></tr>
        <tr><td>Net akış (3 ay)</td><td class="${f.fl["3m"] >= 0 ? "up" : "down"}">${money(f.fl["3m"])}</td></tr>
        <tr><td>Büyüklük değişimi (1A)</td><td>${pctCell(f.ag, 1)}</td></tr>
        <tr><td>3A akış / büyüklük</td><td>${pctCell(f.fr3, 1)}</td></tr>
        ${bes ? `<tr><td>Fon işletim gideri</td><td>fiyata yansır</td></tr>
        <tr><td>Stopaj</td><td>birikimde yok (çıkışta %15 / %10 / %5)</td></tr>` : `<tr><td>Yönetim ücreti</td><td>%${num(f.fee)}</td></tr>
        <tr><td>Stopaj</td><td>${f.st == null ? "—" : "%" + num(f.st, 1)}</td></tr>
        ${f.tgo ? `<tr><td title="KAP Fon Toplam Gider Oranı bildirimi; yıl başından birikimli oran yıllığa çevrildi">Toplam gider oranı (${esc(f.tgo.p || "")}, yıllık)</td><td>%${num(f.tgo.y)}</td></tr>` : ""}`}
      </table>
    </section>
  </div>

  <section class="card">
    <div class="card-head"><h2>${esc(f.k)} kategorisinde ilk sıralar</h2>
      ${bes ? "" : `<a class="btn btn-sm" href="#/karsilastir?f=${[f.c, ...peers.filter((x) => x !== f).slice(0, 2).map((x) => x.c)].join(",")}">Liderlerle karşılaştır →</a>`}</div>
    <div class="table-wrap"><table>
      <thead><tr><th>Sıra</th><th class="left">Fon</th><th>Not</th><th>Skor</th><th>3 Ay</th><th>1 Yıl</th><th>Volatilite</th></tr></thead>
      <tbody>${around.map((x) => `<tr class="row-link ${x === f ? "is-self" : ""}" data-href="${base}${encodeURIComponent(x.c)}">
        <td>${x.rk}</td><td class="fund-cell left">${chip(x.c)}<span class="name">${esc(x.n)}</span></td>
        <td>${gradeBadge(x)}</td><td class="score-cell">${scoreBar(x.s)}</td>
        <td>${pctCell(x.r["3a"])}</td><td>${pctCell(x.r["1y"])}</td><td>%${num(x.m.vol, 1)}</td></tr>`).join("")}
      </tbody></table></div>
  </section>`;

  bindRows(app);
  if (!bes) gradeCheckNote(f.k).then((html) => {
    const el = app.querySelector("#gradeNote");
    if (el && html && store.byCode.get(route.arg) === f) { el.innerHTML = html; el.hidden = false; }
  });
  if (!bes) holdingsCard(app.querySelector("#holdCard"), f, store);

  const [hist, bench] = await Promise.all([store.history(f.c).catch(() => undefined), store.benchmarks()]);
  const cat = store.categories[f.k];
  const BENCH = [["tufe", "TÜFE", "var(--c2)"], ["usd", "Dolar/TL", "var(--c4)"]];
  const chartEl = app.querySelector("#priceChart");
  const draw = (key) => {
    if (!hist) { chartEl.innerHTML = `<div class="empty">${hist === undefined ? HISTORY_ERROR : "Fiyat geçmişi yok"}</div>`; return; }
    const days = PERIODS.find((p) => p.key === key).days;
    const from = new Date(Date.parse(store.meta.lastDataDate) - days * 86400000).toISOString().slice(0, 10);
    const fund = rebase(hist.d, hist.p, from);
    const series = [{ name: f.c, ...fund }];
    if (cat) series.push({ name: `${f.k} ort.`, ...rebase(cat.d, cat.v, fund.d[0]), dashed: true, color: "var(--text-dim)" });
    for (const [k, label, color] of BENCH) {
      const b = bench?.s?.[k];
      if (b) series.push({ name: label, ...rebase(bench.d, b.v, fund.d[0]), color });
    }
    lineChart(chartEl, series, { base: 100, format: (v) => num(v, 0) });

    // Dönem getirisi ve enflasyona / dolara göre (reel) getiri
    const end = (s) => (s && s.v.length ? s.v[s.v.length - 1] / 100 - 1 : null);
    const rf = end(series[0]);
    const byName = Object.fromEntries(series.map((s) => [s.name, end(s)]));
    const infl = byName["TÜFE"], usd = byName["Dolar/TL"];
    const real = rf != null && infl != null ? ((1 + rf) / (1 + infl) - 1) * 100 : null;
    const usdRet = rf != null && usd != null ? ((1 + rf) / (1 + usd) - 1) * 100 : null;
    app.querySelector("#periodCompare").innerHTML = `
      ${series.map((s) => `<div><span>${esc(s.name)}</span><b class="${(byName[s.name] ?? 0) >= 0 ? "up" : "down"}">${pct(byName[s.name] * 100, 1)}</b></div>`).join("")}
      <div class="pc-strong"><span>Enflasyona göre (reel)</span><b class="${(real ?? 0) >= 0 ? "up" : "down"}">${pct(real, 1)}</b></div>
      <div class="pc-strong"><span>Dolar bazında</span><b class="${(usdRet ?? 0) >= 0 ? "up" : "down"}">${pct(usdRet, 1)}</b></div>`;
  };
  draw("1y");
  app.querySelector("#periodSeg").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    app.querySelectorAll("#periodSeg button").forEach((x) => x.setAttribute("aria-pressed", x === b));
    draw(b.dataset.k);
  });
}

// KAP hisse dağılımı ve en çok çakışan fonlar (veri ayrı dosyada, sayfa açıldıktan sonra yüklenir)
async function holdingsCard(el, f, store) {
  const H = await loadHoldings();
  if (!el || !el.isConnected || !H || !H.maps.has(f.c)) return;
  const m = H.f[f.c];
  const sim = similar(H, f.c, 6, (c) => store.byCode.has(c) && !store.byCode.get(c).q);
  const bar = (w) => `<span class="wbar"><i style="width:${Math.min(100, w * 5)}%"></i></span>`;
  el.hidden = false;
  el.innerHTML = `<div class="card-head"><h2>Hisse dağılımı (KAP)</h2>
      <span class="sub">${dateTR(m.d)} raporu · hisse payı %${num(m.eq, 1)} · <a href="#/hisse">Hisse → Fon arama</a></span></div>
    <div class="grid grid-2 hold-grid">
      <div><h3 class="mini-h">En büyük 10 hisse</h3>
        <table class="compact"><tbody>${m.h.slice(0, 10).map(([k, w]) => `<tr>
          <td class="left"><a href="#/hisse?s=${encodeURIComponent(stockKey(H, k))}">${esc(stockName(H, k))}</a></td>
          <td>${bar(w)}%${num(w, 2)}</td></tr>`).join("")}</tbody></table></div>
      <div><h3 class="mini-h">En çok çakışan halka açık fonlar</h3>
        ${sim.length ? `<div class="table-wrap"><table class="compact"><tbody>${sim.map((x) => `<tr class="row-link" data-href="#/fon/${encodeURIComponent(x.c)}">
          <td class="fund-cell left">${codeChip(x.c)}<span class="name">${esc(store.byCode.get(x.c)?.n || "")}</span></td>
          <td title="Ortak hisselerde küçük ağırlıkların toplamı">%${num(x.w, 1)}</td><td class="dim">${x.n} ortak</td></tr>`).join("")}</tbody></table></div>
          <a class="btn btn-sm" href="#/karsilastir?f=${[f.c, ...sim.slice(0, 2).map((x) => x.c)].join(",")}">En çok çakışan 2 fonla karşılaştır →</a>`
          : `<p class="dim">Hisse taşıyan başka fonla çakışma yok.</p>`}
        <p class="dim small-note">Çakışma, iki fonun ortak hisselerindeki küçük ağırlıkların toplamıdır. %50'nin üstü, iki portföyün yarısından
          fazlasının aynı olduğunu gösterir; iki fonu birlikte tutmak çeşitlendirme sağlamaz.</p></div>
    </div>`;
  bindRows(el);
}

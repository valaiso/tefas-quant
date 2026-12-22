// BES Yenileme Raporu: üç BES modelinin son yenilemesi (2 sayfa A4, yazdırılabilir / PDF). İki ayda bir gönderilen resmî
// e-postanın ekidir: .github/workflows/bes-bildirim.yml bu sayfayı PDF'e basar, scripts/bes_notify.py ekler.
// Görünüm "Kurumsal Bülten" (ortak parçalar bulten.js, stil style.css → .rp-bulten).
import { num, dateTR, loadReportFont } from "../util.js";
import * as B from "./bulten.js";

const ORDER = ["koruyucu", "dengeli", "buyume"];
const PPF = "PPF", PPF_NAME = "Para piyasası fonu (kendi emeklilik şirketinin)";
const DOC = "BES Model Portföyleri Yenileme Raporu";
const SOURCE = "Kaynak: TEFAS emeklilik fonu fiyatları; TÜFE, altın ve dolar kıyas serileri. Geçmiş test sonuçlarıdır; geçmiş getiri "
  + "gelecekteki sonuçların göstergesi değildir. Yatırım tavsiyesi değildir.";
const PAST = 6;  // geçmiş yenilemeler tablosu: son 6 kurulum (1 yıl)
const DAY = 86400000;
const ok = (v) => v != null && Number.isFinite(v);

const get = async (p) => {
  const r = await fetch(`${p}?v=${Date.now().toString(36).slice(0, -3)}`);
  if (!r.ok) throw new Error(`${p}: ${r.status}`);
  return r.json();
};
const w0 = (w) => B.pct(w, Number.isInteger(w) ? 0 : 1);
const sorted = (items) => [...items].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1));
// Resmî ad "ŞİRKET A.Ş. … EMEKLİLİK YATIRIM FONU": şirket ayrı sütunda, adın sonundaki ortak kalıp atılır (tam ad title'da)
const shortName = (n) => B.fundName(n).replace(/^.*?A\.Ş\.?\s*/u, "").replace(/\s+EMEKLİLİK( YATIRIM)?$/u, "") || n;
const basketText = (items) => (items?.length ? sorted(items).map(([c, w]) => `${c} ${w0(w)}`).join(" · ") : "—");
const joinTr = (xs) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} ve ${xs[xs.length - 1]}`);

/** Bir profilin son sepeti ve bir önceki sepete göre farkı (bes_notify.py → notice ile aynı kural). */
function changesOf(p) {
  const hist = p.history || [];
  let i = hist.findLastIndex((h) => h.date === p.formed);
  if (i < 0) i = hist.length - 1;
  const cur = i >= 0 ? hist[i].items : p.basket.map((b) => [b.c, b.w]);
  const prev = i > 0 ? hist[i - 1] : null;
  const old = new Map(prev?.items || []), now = new Map(cur);
  const removed = sorted([...old].filter(([c]) => !now.has(c)));
  const added = sorted(cur).filter(([c]) => !old.has(c)).map(([c]) => c);
  return { p, cur: sorted(cur), old, removed, added, prevDate: prev?.date || null,
    same: !!prev && !removed.length && old.size === now.size && cur.every(([c, w]) => old.get(c) === w) };
}

function summaryLine(x) {
  const name = x.p.label;
  if (!x.prevDate) return `${name} modelinin sepeti ilk kez kuruldu: ${basketText(x.cur)}.`;
  if (x.same) return `${name} modelinin sepeti değişmedi: ${basketText(x.cur)}.`;
  return `${name} modelinin yeni sepeti: ${basketText(x.cur)}.${x.added.length ? ` Giren: ${joinTr(x.added)}.` : ""}`
    + `${x.removed.length ? ` Çıkan: ${joinTr(x.removed.map(([c]) => c))}.` : ""}`;
}

// ---------------------------------------------------------------- tablolar
function basketTable(xs, byCode) {
  const meta = (x, c) => {
    if (c === PPF) return [PPF_NAME, "—", "Para Piyasası"];
    const b = x.p.basket.find((y) => y.c === c), f = byCode.get(c);
    return [b?.n || f?.n || c, f?.co || (b?.co || "—").replace(/ A\.Ş\.?$/u, ""), b?.k || f?.k || "—"];
  };
  const delta = (d) => (d ? B.toned(B.ptsS(d, Number.isInteger(d) ? 0 : 1), d > 0 ? "up" : "down") : "aynı");
  const row = (x, c, w, old, change) => {
    const [n, co, k] = meta(x, c);
    return B.tr([B.td(c, "code"), B.td(c === PPF ? n : shortName(n), "nm wrap", n), B.td(co, "cat opt", co), B.td(k, "cat opt", k),
      B.td(old == null ? "—" : w0(old), "r"), B.td(w == null ? "—" : { html: `<b>${w0(w)}</b>` }, "r"), B.td(change, "r")]);
  };
  return B.table({
    phone: "fit", cls: "bs-basket", label: "Yeni sepetler ve bir önceki yenilemeye göre değişiklikler",
    head: [{ t: "Kod", cls: "w-code" }, { t: "Fon", cls: "bs-name" }, { t: "Şirket", cls: "opt bs-cat" }, { t: "Kategori", cls: "opt bs-cat" },
      { t: "Önceki", cls: "r bs-w" }, { t: "Yeni", cls: "r bs-w" }, { t: "Değişim", cls: "r bs-d" }],
    // Grup satırı iki hücreli: telefonda gizlenen iki sütun (.opt) grup satırında da gizlenir, yoksa boş yer kaplar
    rows: xs.map((x) => B.tr([`<td colspan="5">${x.p.label}${x.same ? " · sepet değişmedi" : x.prevDate ? "" : " · ilk kurulum"}</td>`,
      `<td class="opt" colspan="2"></td>`], "grp")
      + x.cur.map(([c, w]) => row(x, c, w, x.old.get(c), x.old.has(c) ? delta(w - x.old.get(c)) : { html: "<b>yeni</b>" })).join("")
      + x.removed.map(([c, w]) => row(x, c, null, w, "çıktı")).join("")).join(""),
  });
}

// Trend kuralı: son 12 ayda BES para piyasası fonları ortalamasının gerisinde kaldığı için payı PPF'ye geçen sınıflar
function trendTable(xs) {
  const tr = xs.map((x) => (x.p.basket.find((b) => b.ppf)?.trend) || null);
  const classes = [...new Set(tr.flatMap((t) => Object.keys(t?.lagging || {})))];
  if (!classes.length) return "";
  return B.table({
    phone: "fit", cls: "bs-trend", label: "Trend kuralı",
    head: [{ t: "Varlık sınıfı", cls: "bs-class" }, ...xs.map((x) => ({ t: x.p.label, cls: "r" }))],
    rows: classes.map((k) => B.tr([B.td(k), ...tr.map((t) => B.td(B.pctS(t?.lagging?.[k]), "r"))])).join("")
      + B.tr([B.td("BES para piyasası fonları ortalaması"), ...tr.map((t) => B.td(B.pctS(t?.ppf1y), "r"))], "total"),
  });
}

// Getiriler: 2 aylık kurulum noktalarından; bütün dönemler son sepetin alış gününde biter
function returnsTable(ref, xs) {
  const { dates, series } = ref.p.backtest;
  let e = dates.findLastIndex((d) => d <= ref.p.entry);
  if (e < 1) e = dates.length - 1;
  const back = (months) => {  // alış gününden `months` ay önceki kurulum noktası (en çok 20 gün sapma)
    const t = new Date(`${dates[e]}T00:00:00Z`);
    t.setUTCMonth(t.getUTCMonth() - months);
    const i = dates.findIndex((d) => Math.abs(Date.parse(d) - t) <= 20 * DAY);
    return i >= 0 && i < e ? i : null;
  };
  const last = dates.length - 1;
  const cols = [
    ["Önceki dönem", e - 1, e], ["Son 12 ay", back(12), e], ["Son 3 yıl", back(36), e], ["Test başından", 0, e],
    ...(last > e ? [["Yeni sepet", e, last]] : []),
  ].filter(([, a]) => a != null);
  const ret = (v, a, b) => (v && ok(v[a]) && ok(v[b]) && v[a] ? (v[b] / v[a] - 1) * 100 : null);
  const line = (name, v, cls = "") => B.tr([B.td(name), ...cols.map(([, a, b]) => B.td(B.pctS(ret(v, a, b)), "r"))], cls);
  const html = B.table({
    cls: "bs-ret", label: "Dönem getirileri",
    head: [{ t: "Model / kıyas", cls: "bs-class" }, ...cols.map(([t, a, b]) => ({ cls: "r",
      html: `${t}<span class="bs-range">${dateTR(dates[a])} – ${dateTR(dates[b])}</span>` }))],
    rows: xs.map((x) => line(x.p.label, x.p.backtest.series.model, "lead")).join("") + B.grpRow("Kıyaslar", cols.length + 1)
      + [["Para piyasası fonları (PPF) ortalaması", "ppf"], ["TÜFE", "tufe"], ["Gram altın", "gold"], ["Dolar/TL", "usd"],
        ["BEFAS'a açık uygun fonlar (eşit)", "universe"]].filter(([, k]) => series[k]).map(([t, k]) => line(t, series[k])).join(""),
  });
  return { html, dates, last };
}

function chart(ref, xs) {
  const { dates, series } = ref.p.backtest;
  const base = (v) => { const a = v?.find(ok); return a ? v.map((x) => (ok(x) ? (x / a) * 100 : null)) : null; };
  const lines = [
    ...xs.map((x) => ({ name: x.p.label, values: base(x.p.backtest.series.model), kind: x === ref ? "lead" : "model" })),
    { name: "PPF", values: base(series.ppf), kind: "bench" }, { name: "TÜFE", values: base(series.tufe), kind: "bench" },
    { name: "Gram altın", values: base(series.gold), kind: "gold" },
  ].filter((s) => s.values);
  return B.lineChart({ dates, series: lines, height: 320, ticks: 5, xLabel: (d) => `${d.slice(5, 7)}.${d.slice(0, 4)}`,
    aria: "Modellerin ve kıyasların birikimli değeri (test başı = 100)" });
}

function pastTable(xs) {
  const dates = [...new Set(xs.flatMap((x) => x.p.history.map((h) => h.date)))].sort().reverse().slice(0, PAST);
  return B.table({
    cls: "bs-past", phone: "fit", label: "Son yenilemelerin sepetleri",
    head: [{ t: "Yenileme", cls: "bs-date" }, ...xs.map((x) => x.p.label)],
    rows: dates.map((d) => B.tr([B.td(dateTR(d)),
      ...xs.map((x) => B.td(basketText(x.p.history.find((h) => h.date === d)?.items), "wrap"))])).join(""),
  });
}

// ---------------------------------------------------------------- sayfalar
function pages(m, byCode) {
  const xs = ORDER.map((k) => m.profiles?.[k]).filter((p) => p?.basket?.length).map(changesOf);
  const ref = xs.find((x) => x.p.key === "dengeli") || xs[0];
  const { formed, entry } = ref.p;
  const prevDate = xs.map((x) => x.prevDate).find(Boolean);
  const share = (items) => items.filter(([c]) => c === PPF).reduce((s, [, w]) => s + w, 0);
  const no = B.numbering();
  const foot = (n) => B.footer({ src: SOURCE, doc: DOC, line: `Yenileme ${dateTR(formed)}`, page: n, total: 2 });
  const trend = trendTable(xs);
  const tested = xs.filter((x) => x.p.backtest?.available && x.p.backtest.dates.length === ref.p.backtest?.dates?.length);
  const ret = ref.p.backtest?.available ? returnsTable(ref, tested) : null;

  const p1 = B.page(`
    ${B.band("BES MODEL PORTFÖYLERİ", "YENİLEME RAPORU")}
    ${B.head(DOC, `${B.dateLong(formed)} kapanış fiyatlarıyla ${prevDate ? "yeniden " : ""}kuruldu`, [
      ["Yenileme", dateTR(formed)], ["Önceki", prevDate ? dateTR(prevDate) : "—"], ["Sonraki", m.nextRebalance ? dateTR(m.nextRebalance) : "—"]])}
    ${B.kpis([
      ...xs.map((x) => {
        const n = x.cur.filter(([c]) => c !== PPF).length;
        return B.kpi({ label: `${x.p.label} · para piyasası payı`, value: w0(share(x.cur)),
          sub: `${n ? `${n} fon` : "fon yok"}${x.prevDate ? ` · önceki ${w0(share([...x.old]))}` : ""}` });
      }),
      B.kpi({ label: "Alış günü", value: dateTR(entry), sub: "yeni sepetin ilk fiyat günü" }),
    ])}
    ${B.section({ no: no(), title: "Özet", body: B.list(xs.map(summaryLine)) })}
    ${B.section({ no: no(), title: "Yeni sepetler ve değişiklikler", aside: prevDate ? `Önceki: ${dateTR(prevDate)} · Yeni: ${dateTR(formed)}` : "",
      body: basketTable(xs, byCode) + B.note("PPF: kendi emeklilik şirketinizin para piyasası fonu.") })}
    ${trend ? B.section({ no: no(), title: "Trend kuralı", aside: "Son 12 ayın getirisi, kurulum gününe göre",
      body: trend + B.note("Seçilen fonun varlık sınıfı son 12 ayda para piyasasının gerisinde kaldıysa payı para piyasası fonuna geçer; sınıf yeniden öne "
        + "geçince pay bir sonraki yenilemede fona döner. Tabloda yalnızca bu nedenle payı aktarılan sınıflar vardır.") }) : ""}
    ${foot(1)}`, "bs-page");

  const p2 = B.page(`
    ${B.band("BES MODEL PORTFÖYLERİ", "YENİLEME RAPORU")}
    ${B.pageTitle("Geçmiş performans ve kurallar", `${dateTR(formed)} yenilemesi`)}
    ${ret ? B.section({ no: no(), title: "Dönem getirileri", aside: "Geçmiş test · vergi öncesi", body: ret.html }) : ""}
    ${ret ? B.section({ no: no(), title: "Birikimli değer", aside: `${dateTR(ret.dates[0])} = 100 · 2 aylık noktalar`, body: chart(ref, tested) }) : ""}
    ${B.section({ no: no(), title: "Son yenilemelerin sepetleri", body: pastTable(xs) })}
    ${B.section({ no: no(), title: "Açıklamalar", body: B.list([
      `Modeller ${num(m.rules.periodMonths, 0)} ayda bir, çift ayların son işlem gününde o gün bilinen verilerle yeniden kurulur; aradaki dönemde sepet aynı kalır.`,
      "BES'te fon dağılımı yılda 12 kez değiştirilebilir; iki aylık yenileme bunun 6'sını kullanır.",
      "Sepetteki fonlar BEFAS üzerinden kendi sözleşmenizden alınabilir; para piyasası payı için kendi emeklilik şirketinizin fonu kullanılır.",
      "Getiriler fon işletim gideri sonrası, vergi öncesidir. Devlet katkısı ve çıkışta kesilecek stopaj hesaba katılmamıştır.",
      "Bu rapor bilgilendirme amaçlıdır, yatırım tavsiyesi niteliği taşımaz.",
    ], true) })}
    ${foot(2)}`, "bs-page");
  return { html: p1 + p2, formed };
}

export async function render(app, _route, _store) {
  const [m, bes] = await Promise.all([get("data/bes_model.json"), get("data/bes.json").catch(() => null)]);
  if (!app.isConnected) return;  // beklerken başka sayfaya geçildi
  if (!Object.values(m?.profiles || {}).some((p) => p?.basket?.length)) {
    app.innerHTML = `<div class="card empty"><h3>BES modeli için yeterli geçmiş yok</h3><p>Rapor ilk BES model kurulumundan sonra açılır.</p></div>`;
    return;
  }
  const { html, formed } = pages(m, new Map((bes?.funds || []).map((f) => [f.c, f])));
  app.innerHTML = `
  <div class="rp-toolbar no-print">
    <div><h2>BES model portföyleri yenileme raporu</h2>
      <p class="dim">Koruyucu, Dengeli ve Büyüme modellerinin yeni sepetleri ve bir öncekine göre değişiklikler · ${dateTR(formed)} yenilemesi</p></div>
    <div class="rp-actions"><a class="btn" href="#/bes?tab=model">BES modelleri</a>
      <button class="btn btn-primary" id="rpPrint" type="button">⤓ PDF olarak indir</button></div>
  </div>
  <div class="rp-doc rp-bulten">${html}</div>`;

  // PDF'in başlığı: bes_notify.py basılan dosyanın bu yenilemeye ait olduğunu buradan anlar (yalnızca ASCII, biçimi koru)
  document.title = `TEFAS Quant BES Yenileme Raporu ${formed}`;
  const fitted = B.autoFit(app.querySelector(".rp-doc"));
  app.querySelector("#rpPrint").addEventListener("click", async () => {
    await loadReportFont();
    const prev = document.title;
    document.title = `TEFAS-Quant-BES-Yenileme-Raporu-${formed}`;  // PDF dosya adı
    window.print();
    setTimeout(() => (document.title = prev), 500);
  });
  await fitted;
}

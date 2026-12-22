// Fon Akış Raporu: haftalık ve aylık akış / yatırımcı raporu (2 sayfa A4, yazdırılabilir / PDF).
// Görünüm "Kurumsal Bülten" (ortak parçalar bulten.js, stil style.css → .rp-bulten). Hesaplar eskisiyle aynıdır.
import { num, dateTR, loadReportFont } from "../util.js";
import { qualifiedToggle, includeQualified, bindQualified } from "./common.js";
import * as B from "./bulten.js";

// İki sayfa iki ayrı rapordur: her biri kendi başlık bloğunu ve 01'den başlayan bölüm numaralarını taşır.
const PERIODS = [
  { key: "1w", title: "Haftalık Fon Akış Raporu", edition: "HAFTALIK RAPOR", word: "haftalık" },
  { key: "1m", title: "Aylık Fon Akış Raporu", edition: "AYLIK RAPOR", word: "aylık" },
];
const SOURCE = "Kaynak: TEFAS (pay adedi değişimi × fiyat; yatırımcı sayısı). Net akış, dönemdeki günlük pay değişimlerinin "
  + "o günkü fiyatla toplamıdır. Yatırım tavsiyesi değildir.";
// Kategori tablosunda çubuk bölgesinin baskıdaki genişliği (px; style.css .fa-k* sütunlarıyla uyumlu): ÇIKIŞ / GİRİŞ yazısına yer var mı
const ZONE_ONE = 428, ZONE_TWO = 95;

// Akış / dönem başı büyüklük (dönem başı ≈ bugünkü büyüklük − net akış)
const flowShare = (f, key) => {
  const base = (f.aum || 0) - (f.fl[key] || 0);
  return base > 0 ? (f.fl[key] / base) * 100 : null;
};

// Sıra · kod · ad (sade; resmî ad title'da) · kategori (telefonda gizli)
const fundCells = (f, i) => [B.td(i + 1, "rk"), B.td(f.c, "code"), B.td(B.fundName(f.n), "nm wrap", f.n), B.td(f.k, "cat opt", f.k)];
const RK = { t: "#", cls: "r w-rk" }, CODE = { t: "Kod", cls: "w-code" }, NAME = { t: "Fon", cls: "fa-name" };
const CAT = { t: "Kategori", cls: "opt fa-cat" }, GRADE = { t: "Not", cls: "c w-g" };

// İlk 10 listeleri tek işaretlidir: sayılar mürekkep renginde, işaret yazılı (KARAR 4); birim başlıkta (KARAR 3)
function flowTable(rows, key, label) {
  if (!rows.length) return B.empty("Bu dönem için akış verisi yok.");
  return B.table({
    phone: "fit", cls: "fa-top fa-flow", label,
    head: [RK, CODE, NAME, CAT, { t: "Net akış · mn ₺", cls: "r fa-mn" }, { t: "Oran", cls: "r fa-ratio" }, GRADE],
    rows: rows.map((f, i) => B.tr([...fundCells(f, i), B.td(B.mn(f.fl[key]), "r"), B.td(B.pctS(flowShare(f, key)), "r"), B.grade(f.g, f.sig)])).join(""),
  });
}

function investorTable(rows, key) {
  if (!rows.length) return B.empty("Bu dönem için yatırımcı verisi yok.");
  return B.table({
    phone: "fit", cls: "fa-top fa-inv", label: "En çok yatırımcı kazanan 10 fon",
    head: [RK, CODE, NAME, CAT, { t: "Yeni yatırımcı", cls: "r fa-new" }, { t: "Değişim", cls: "r fa-chg" },
      { t: "Toplam yatırımcı", cls: "r fa-tot" }, GRADE],
    rows: rows.map((f, i) => B.tr([...fundCells(f, i), B.td(B.intS(f.ivd[key]), "r"), B.td(B.pctS(f.ivp[key]), "r"),
      B.td(B.count(f.inv), "r"), B.grade(f.g, f.sig)])).join(""),
  });
}

// Kategoriler büyükten küçüğe; 8'den çoksa iki sütun (sol 1…⌈n/2⌉, sağ kalanı), çubuklar ortak ölçekte (KARAR 9)
function categoryTable(cats) {
  if (!cats.length) return B.empty("Bu dönem için akış verisi yok.");
  const sc = B.barScale(cats.map(([, v]) => v));
  const two = cats.length > 8;
  const one = (rows, start) => B.table({
    phone: "fit", cls: `fa-cats${two ? " fa-cats2" : ""}`, label: "Kategorilere göre net akış",
    head: [RK, { t: "Kategori", cls: "fa-kname" }, { t: "Net akış · mn ₺", cls: "r fa-kval" }, { t: "", cls: "fa-kgap" },
      B.barHead(sc, two ? ZONE_TWO : ZONE_ONE)],
    rows: rows.map(([k, v], i) => B.tr([B.td(start + i + 1, "rk"), B.td(k, "", k), B.td(B.toned(B.mn(v), B.mnTone(v)), "r"),
      B.td(""), B.barCell(v, sc)])).join(""),
  });
  if (!two) return one(cats, 0);
  const half = Math.ceil(cats.length / 2);
  return `<div class="fa-cat2">${one(cats.slice(0, half), 0)}${one(cats.slice(half), half)}</div>`;
}

function page(p, funds, meta, pageNo) {
  const key = p.key;
  const per = meta.periods?.[key] || {};
  const withFlow = funds.filter((f) => f.fl[key] != null);
  const inflow = [...withFlow].sort((a, b) => b.fl[key] - a.fl[key]).slice(0, 10);
  const outflow = [...withFlow].sort((a, b) => a.fl[key] - b.fl[key]).slice(0, 10);
  const investors = funds.filter((f) => f.ivd[key] != null).sort((a, b) => b.ivd[key] - a.ivd[key]).slice(0, 10);
  const net = withFlow.reduce((s, f) => s + f.fl[key], 0);
  const nIn = withFlow.filter((f) => f.fl[key] > 0).length;
  const nOut = withFlow.filter((f) => f.fl[key] < 0).length;
  const invNet = funds.reduce((s, f) => s + (f.ivd[key] || 0), 0);
  const catBy = new Map();
  for (const f of withFlow) catBy.set(f.k, (catBy.get(f.k) || 0) + f.fl[key]);
  const cats = [...catBy.entries()].sort((a, b) => b[1] - a[1]);
  const topCat = cats[0];
  const no = B.numbering();

  return B.page(`
    ${B.band("FON AKIŞ RAPORU", p.edition)}
    ${B.head(p.title, B.rangeLong(per.from, per.to), [
      ["Dönem", `${dateTR(per.from)} – ${dateTR(per.to)}`],
      ["Kapsam", `${num(funds.length, 0)} fon · ${includeQualified() ? "nitelikli fonlar dahil" : "yalnızca halka açık fonlar"}`],
      ["Oluşturma", dateTR(meta.lastDataDate)],
    ])}
    ${B.kpis([
      B.kpi({ label: "Toplam net akış", ...B.moneyKpi(net), sub: `${p.word} toplam, ${num(funds.length, 0)} fon` }),
      B.kpi({ label: "Giriş / çıkış yapan fon", value: B.ratio(num(nIn, 0), num(nOut, 0)), sub: "net giriş / net çıkış yaşayan" }),
      B.kpi({ label: "Yatırımcı değişimi", value: B.intS(invNet), tone: B.tone(invNet, 0), sub: "tüm fonlarda net değişim" }),
      // Hiçbir kategoride net giriş yoksa en üstteki kategori "en az çıkış olan"dır (KARAR 11)
      B.kpi({ label: topCat?.[1] > 0 ? "En çok giriş alan kategori" : "En az çıkış olan kategori", ...B.moneyKpi(topCat?.[1]),
        sub: topCat?.[0] || "—", strong: true }),
    ])}
    ${B.section({ no: no(), title: "Kategorilere göre net akış", body: categoryTable(cats) })}
    ${B.section({ no: no(), title: "En çok para girişi alan 10 fon", aside: "Oran: net akış ÷ dönem başı fon büyüklüğü",
      body: flowTable(inflow, key, "En çok para girişi alan 10 fon") })}
    ${B.section({ no: no(), title: "En çok para çıkışı yaşayan 10 fon", body: flowTable(outflow, key, "En çok para çıkışı yaşayan 10 fon") })}
    ${B.section({ no: no(), title: "En çok yatırımcı kazanan 10 fon", aside: "Değişim: yatırımcı sayısındaki yüzde değişim",
      body: investorTable(investors, key) })}
    ${B.footer({ src: SOURCE, doc: p.title, line: `Oluşturma ${dateTR(meta.lastDataDate)}`, page: pageNo, total: PERIODS.length })}`, "fa-page");
}

export function render(app, _route, store) {
  const funds = store.funds.filter((f) => includeQualified() || !f.q);
  app.innerHTML = `
  <div class="rp-toolbar no-print">
    <div><h2>Haftalık ve aylık akış raporu</h2>
      <p class="dim">En çok para girişi, para çıkışı ve yatırımcı artışı yaşayan fonlar · ${dateTR(store.meta.lastDataDate)} itibarıyla</p></div>
    <div class="rp-actions">${qualifiedToggle()}
      <button class="btn btn-primary" id="rpPrint" type="button">⤓ PDF olarak indir</button></div>
  </div>
  <div class="rp-doc rp-bulten">${PERIODS.map((p, i) => page(p, funds, store.meta, i + 1)).join("")}</div>`;

  bindQualified(app, () => render(app, _route, store));
  app.querySelector("#rpPrint").addEventListener("click", async () => {
    await loadReportFont();
    const prev = document.title;
    document.title = `TEFAS-Quant-Akis-Raporu-${store.meta.lastDataDate}`;  // PDF dosya adı
    window.print();
    setTimeout(() => (document.title = prev), 500);
  });
}

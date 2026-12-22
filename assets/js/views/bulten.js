// Kurumsal Bülten: Fon Akış ve Kişisel Portföy raporlarının ortak A4 parçaları (görünüm değil, render yok).
// Belge iskeleti: <div class="rp-doc rp-bulten"> <article class="rp-page">…</article> … </div>
// Stil: assets/css/style.css → ".rp-bulten" bloğu. Model Raporu (.rp-formal, modelreport.js) bunu kullanmaz.
// Bütün yardımcılar HTML metni döndürür. Metin argümanları kaçışlanır; hazır HTML vermek için { html: "…" } verilir.
import { esc, num, dateTR, loadReportFont } from "../util.js";

export const MINUS = "\u2212";
export const MONTHS_LONG = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"];

/** Metin ya da { html } → güvenli HTML. */
export const h = (x) => (x && typeof x === "object" && "html" in x ? String(x.html) : esc(x));
const ok = (v) => v != null && Number.isFinite(v);

// ---------------------------------------------------------------- sayı biçimi (Türkçe: ondalık virgül, binlik nokta)

/** Yuvarlanmış değerin işareti (−1, 0, 1): "−%0,0", "+0" ya da kırmızı sıfır yazılmaz. */
export const sgn = (v, d = 0) => (!ok(v) || Math.round(Math.abs(v) * 10 ** d) === 0 ? 0 : Math.sign(v));
const sign = (v, d) => { const s = sgn(v, d); return s > 0 ? "+" : s < 0 ? MINUS : ""; };

/** Yön sınıfı ("up" / "down" / ""): yalnızca işareti değişebilen değerlerde kullanılır (KARAR 4). */
export const tone = (v, d = 1) => ["down", "", "up"][sgn(v, d) + 1];
/** İşaretsiz sayı: 1.020.773 · 24,3 */
export const count = (v, d = 0) => (ok(v) ? num(Math.abs(v), d) : "—");
/** İşaretli tam sayı: +2.175 · −10.148 · 0 */
export const intS = (v) => (ok(v) ? `${sign(v, 0)}${num(Math.abs(v), 0)}` : "—");
/** Yüzde: %29,9 (işaretsiz) */
export const pct = (v, d = 1) => (ok(v) ? `%${num(Math.abs(v), d)}` : "—");
/** İşaretli yüzde: +%24,3 · −%0,39 · %0,0 */
export const pctS = (v, d = 1) => (ok(v) ? `${sign(v, d)}%${num(Math.abs(v), d)}` : "—");
/** İşaretli puan: +15,0 puan · −5,2 puan */
export const ptsS = (v, d = 1) => (ok(v) ? `${sign(v, d)}${num(Math.abs(v), d)} puan` : "—");
/** Tam lira: 1.105.615 ₺ · işaretli: +313 ₺ / −4.605 ₺ */
export const tl = (v, signed = false) => (ok(v) ? `${signed ? sign(v, 0) : ""}${num(Math.abs(v), 0)} ₺` : "—");

/** Kısa para, gösterge (KPI) için: ["+26,9", "mr ₺"]. Eşikler util.js money() ile aynı (mr / mn / bin / ₺). */
export function moneyParts(v, signed = true) {
  if (!ok(v)) return ["—", ""];
  const [x, u, d] = scaled(v);
  return [`${signed ? sign(x, d) : ""}${num(Math.abs(x), d)}`, u];
}
const scaled = (v) => {
  const a = Math.abs(v);
  return a >= 1e9 ? [v / 1e9, "mr ₺", 1] : a >= 1e6 ? [v / 1e6, "mn ₺", 1] : a >= 1e3 ? [v / 1e3, "bin ₺", 0] : [v, "₺", 0];
};
/** Kısa para, düz metin: +26,9 mr ₺ */
export const money = (v, signed = true) => (ok(v) ? moneyParts(v, signed).join(" ") : "—");

/**
 * Tablo hücresi, milyon TL (KARAR 3): birim sütun başlığında ("NET AKIŞ · MN ₺"), hücrede yalnızca sayı.
 * +15.794 · −8.312 · +927 · |değer| < 10 mn ise tek ondalık (+4,7 · −0,4) · sıfıra yuvarlanan "0".
 */
export function mn(v) {
  if (!ok(v)) return "—";
  const m = Math.abs(v) / 1e6;
  const d = Math.round(m * 10) >= 100 ? 0 : 1;  // 9,96 → "10" (10,0 değil)
  if (Math.round(m * 10 ** d) === 0) return "0";
  return `${v > 0 ? "+" : MINUS}${num(m, d)}`;
}

// ---------------------------------------------------------------- tarih
export { dateTR };
/** 18 Aralık 2026 */
export const dateLong = (iso) => (iso ? `${+iso.slice(8, 10)} ${MONTHS_LONG[+iso.slice(5, 7) - 1]} ${iso.slice(0, 4)}` : "—");
/** Dönem, uzun: 11 – 18 Aralık 2026 · 19 Kasım – 18 Aralık 2026 · 30 Aralık 2025 – 5 Ocak 2026 */
export function rangeLong(a, b) {
  if (!a || !b) return "—";
  const [ya, ma] = [a.slice(0, 4), a.slice(5, 7)], [yb, mb] = [b.slice(0, 4), b.slice(5, 7)];
  if (ya === yb && ma === mb) return `${+a.slice(8, 10)} – ${dateLong(b)}`;
  if (ya === yb) return `${+a.slice(8, 10)} ${MONTHS_LONG[+ma - 1]} – ${dateLong(b)}`;
  return `${dateLong(a)} – ${dateLong(b)}`;
}

// ---------------------------------------------------------------- fon adı (KARAR 7)
/** TEFAS büyük harfi kalır; parantezli öbekler ((TL), (USD), (HİSSE SENEDİ YOĞUN FON) …) ve sondaki " FONU" atılır. */
export const fundName = (n) =>
  String(n ?? "").replace(/\s*\([^)]*\)/g, " ").replace(/\s+/g, " ").trim().replace(/\s+FONU$/u, "");

// ---------------------------------------------------------------- sayfa iskeleti

/** A4 sayfa: .rp-page sınıfı baskı kurallarını ve scripts/portfolio_pdf.py'nin sayfa sayımını taşır. */
export const page = (inner, cls = "") => `<article class="rp-page${cls ? ` ${cls}` : ""}">${inner}</article>`;

/** Antet şeridi: logo · TEFAS Quant | SERİ ADI … baskı etiketi (sağ). Etiketler büyük harfle verilir. */
export const band = (series, edition) => `<header class="bl-band">
    <div class="bl-brand"><img src="assets/img/logo.webp" alt=""><b>TEFAS Quant</b><i aria-hidden="true"></i><span class="bl-series">${h(series)}</span></div>
    <span class="bl-edition">${h(edition)}</span></header>`;

/** Başlık bloğu (yalnızca bir raporun ilk sayfası): başlık, altında dek; sağda künye ([etiket, değer] en çok 3). */
export const head = (title, dek, meta = []) => `<div class="bl-head">
    <div class="bl-title"><h1>${h(title)}</h1>${dek ? `<p class="bl-dek">${h(dek)}</p>` : ""}</div>
    ${meta.length ? `<dl class="bl-meta">${meta.map(([k, v]) => `<dt>${h(k)}</dt><dd>${h(v)}</dd>`).join("")}</dl>` : ""}</div>`;

/** Devam sayfası başlığı (KARAR 2): solda 20 px sayfa adı (cümle düzeni), sağda aynı tabanda dönem; künye yok. */
export const pageTitle = (title, dek = "") =>
  `<div class="bl-ptitle"><h1>${h(title)}</h1>${dek ? `<p>${h(dek)}</p>` : ""}</div>`;

/**
 * Gösterge: etiket → değer (20 px; birim küçük) → alt satır. tone: "up" / "down" (yalnızca işaretli değer).
 * strong: alt satır kalın mürekkep (ör. kategori adı). value metin ya da { html }.
 */
export const kpi = ({ label, value, unit = "", sub = "", tone: t = "", strong = false }) => `<div class="bl-kpi">
    <div class="l">${h(label)}</div><div class="v${t ? ` ${t}` : ""}">${h(value)}${unit ? `<span class="u"> ${h(unit)}</span>` : ""}</div>
    <div class="s${strong ? " strong" : ""}">${h(sub)}</div></div>`;
/** Para göstergesi: kpi({ label, …moneyKpi(v), sub }) → { value: "+26,9", unit: "mr ₺", tone } (renk yuvarlanmış değere göre) */
export const moneyKpi = (v) => {
  if (!ok(v)) return { value: "—", unit: "", tone: "" };
  const [value, unit] = moneyParts(v), [x, , d] = scaled(v);
  return { value, unit, tone: tone(x, d) };
};
/** Sayı / sayı: 198 / 494 (ayraç soluk) */
export const ratio = (a, b) => ({ html: `${esc(a)}<span class="sl"> / </span>${esc(b)}` });
export const kpis = (items) => `<section class="bl-kpis" aria-label="Temel göstergeler">${items.join("")}</section>`;

/** Bölüm numarası: belge boyunca artar. const no = numbering(); no() → "01", "02" … */
export const numbering = (start = 1) => { let n = start - 1; return () => String(++n).padStart(2, "0"); };

/** Bölüm: 01 · başlık (cümle düzeni) · sağda yan not. no boşsa numara yazılmaz. cls: "bl-grow" kalan yüksekliği alır. */
export const section = ({ no = "", title, aside = "", body, cls = "" }) => `<section class="bl-sec${cls ? ` ${cls}` : ""}">
    <div class="bl-sec-h">${no ? `<span class="n">${no}</span>` : ""}<h2>${h(title)}</h2>${aside ? `<span class="a">${h(aside)}</span>` : ""}</div>
    ${body}</section>`;
/** İki sütun (337 + 24 + 337 px); telefonda alt alta. */
export const cols = (left, right) => `<div class="bl-cols">${left}${right}</div>`;

// ---------------------------------------------------------------- tablolar (booktabs: üst, ara, alt çizgi)

/**
 * Başlık hücreleri: "Kod" ya da { t, cls, w, title, html }. cls: r (sağa), c (orta), opt (telefonda gizli), sütun
 * genişliği sınıfı; w: px genişlik (satır içi stil: telefonda değiştirilemez, sınıf tercih edilir).
 */
export const thead = (cells) => `<thead><tr>${cells.map((c) => {
  const o = typeof c === "string" ? { t: c } : c;
  return `<th${o.cls ? ` class="${o.cls}"` : ""}${o.w ? ` style="width:${o.w}px"` : ""}${o.title ? ` title="${esc(o.title)}"` : ""}>${o.html ?? esc(o.t ?? "")}</th>`;
}).join("")}</tr></thead>`;

/**
 * Tablo: head (thead hücreleri), rows (hazır <tr> HTML'i). phone: "scroll" (telefonda blok içinde yatay kayar,
 * en az 640 px) ya da "fit" (kaymaz; .opt sütunlar gizlenir, .wrap hücreler satır kırar).
 */
export const table = ({ head: hd, rows, cls = "", phone = "scroll", label = "" }) =>
  `<div class="bl-scroll"><table class="bl-t${phone === "fit" ? " bl-fit" : ""}${cls ? ` ${cls}` : ""}"${label ? ` aria-label="${esc(label)}"` : ""}>${thead(hd)}<tbody>${rows}</tbody></table></div>`;

/** Hücre: td(içerik, sınıf, title). İçerik metin ya da { html }. */
export const td = (x, cls = "", title = "") => `<td${cls ? ` class="${cls}"` : ""}${title ? ` title="${esc(title)}"` : ""}>${h(x)}</td>`;
/** Satır: tr([td…], "lead" | "total" | "") — lead: kalın lacivert öncü satır; total: üstte ara çizgi, kalın. */
export const tr = (cells, cls = "") => `<tr${cls ? ` class="${cls}"` : ""}>${cells.join("")}</tr>`;
/** Grup satırı (ör. TEFAS QUANT MODELLERİ): bütün sütunları kaplar; right verilirse sağda kalın ara toplam. */
export const grpRow = (label, span, right = "") => (right
  ? `<tr class="grp"><td colspan="${span - 1}">${h(label)}</td><td class="r">${h(right)}</td></tr>`
  : `<tr class="grp"><td colspan="${span}">${h(label)}</td></tr>`);
/** Not hücresi (A+ … D): düz harf, kalın lacivert, ortada (KARAR 8). */
export const grade = (g, title = "") => td(g || "—", g ? "g" : "g na", title);
/** Renkli işaretli sayı (yalnızca işareti değişebilen sütunlarda, KARAR 4): toned("+%2,8", tone(v, 2)) */
export const toned = (text, t) => ({ html: t ? `<span class="${t}">${esc(text)}</span>` : esc(text) });
/** mn() hücresinin rengi gösterilen değere göre ("0" renksiz). */
export const mnTone = (v) => { const s = mn(v); return s === "0" || s === "—" ? "" : v > 0 ? "up" : "down"; };

// ---------------------------------------------------------------- çubuklar (KARAR 9: tek renk, sıfır çizgisinden iki yöne)

/** Ortak ölçek: alan her zaman sıfırı içerir, en uzun çubuk bölgenin %97'si. { zero: sıfırın % konumu, span } */
export function barScale(values) {
  const vs = values.filter(ok);
  const lo = Math.min(0, ...vs), hi = Math.max(0, ...vs);
  const span = (hi - lo || 1) / 0.97;
  return { zero: (-lo / span) * 100, span };
}
/** Çubuk hücresi (değer ayrı sütunda yazılır). mini: 5 px çubuk (getiri tablosu, köprü). */
export function barCell(v, sc, { mini = false } = {}) {
  const z = `<i class="z" style="left:${sc.zero.toFixed(2)}%"></i>`;
  const cls = `bz${mini ? " mini" : ""}`;
  if (!ok(v) || v === 0) return `<td class="${cls}" aria-hidden="true">${z}</td>`;
  const w = Math.max((Math.abs(v) / sc.span) * 100, 0.35);
  const left = v > 0 ? sc.zero : sc.zero - w;
  return `<td class="${cls}" aria-hidden="true">${z}<i class="b" style="left:${left.toFixed(2)}%;width:${w.toFixed(2)}%"></i></td>`;
}
/**
 * Çubuk bölgesinin başlığı: sıfırın iki yanında küçük yazı (ÇIKIŞ / GİRİŞ). zone: bölgenin baskıdaki genişliği (px);
 * bir yanda en az 30 px yer yoksa o yazı çıkmaz (telefonda hiç çıkmaz).
 */
export function barHead(sc, zone, [left, right] = ["Çıkış", "Giriş"], cls = "") {
  const l = (sc.zero / 100) * zone >= 30 ? `<span class="lt" style="left:${sc.zero.toFixed(2)}%">${esc(left)}</span>` : "";
  const r = ((100 - sc.zero) / 100) * zone >= 30 ? `<span class="rt" style="left:${sc.zero.toFixed(2)}%">${esc(right)}</span>` : "";
  return { html: `${l}${r}`, cls: `bzh${cls ? ` ${cls}` : ""}` };
}

// ---------------------------------------------------------------- metin parçaları

/** Tablo altı not (8 px soluk). */
export const note = (t) => `<p class="bl-note">${h(t)}</p>`;
/** Boş durum: bölüm başlığının altında ince çizgiler arasında düz metin. */
export const empty = (t) => `<p class="bl-empty">${h(t)}</p>`;
/** Uyarı: solda kırmızı 2 px çizgi, "Uyarı:" kalın. Sayfa düzeyinde KPI şeridinin hemen altına konur. */
export const warn = (t) => `<p class="bl-warn"><b>Uyarı:</b> ${h(t)}</p>`;
/** Madde listesi (Özet, Açıklamalar). small: 8,5 px açıklama listesi. */
export const list = (items, small = false) => `<ul class="bl-list${small ? " small" : ""}">${items.map((t) => `<li>${h(t)}</li>`).join("")}</ul>`;
/** Yığılmış dağılım çubuğu: [{ value, color, label }] */
export const stack = (parts) => `<div class="bl-stack">${parts.filter((p) => p.value > 0)
  .map((p) => `<span style="flex:${p.value};background:${p.color}" title="${esc(p.label ?? "")}"></span>`).join("")}</div>`;
/** Lejant / tablo satırı başındaki kare işaret. */
export const sw = (color) => `<i class="sw" style="background:${color}"></i>`;
/** Portföy bileşiminin beş sabit tonu (Midas, TL tahvil, eurobond, nakit TL, nakit dolar). */
export const MIX_TONES = ["#0b2545", "#36557c", "#6f87a8", "#a9b6c7", "#d3dae3"];
/** n dilim için laciverten açık griye eşit adımlı tonlar: tekrar etmez, tablodaki sırayı izler. */
export const allocTones = (n) => Array.from({ length: n }, (_, i) => {
  const t = n > 1 ? i / (n - 1) : 0;
  return `rgb(${[[11, 214], [37, 221], [69, 231]].map(([a, b]) => Math.round(a + (b - a) * t)).join(",")})`;
});

/** Altbilgi: solda kaynak notu; sağda "TEFAS Quant · belge adı" ve "{satır} · Sayfa n / N". */
export const footer = ({ src, doc, line, page: n, total }) => `<footer class="bl-foot">
    <p class="src">${h(src)}</p>
    <p class="pg"><b>TEFAS Quant · ${h(doc)}</b><br>${h(line)} · Sayfa ${n} / ${total}</p></footer>`;

// ---------------------------------------------------------------- çizgi grafik (KARAR 10)

const LC_STYLE = {           // çizgi rengi, kalınlık, etiket rengi
  lead: ["#0b2545", 2.2, "#0b2545"],
  model: ["#5a7093", 1.05, "#4a5f80"],
  bench: ["#9ba6b4", 1.05, "#77828f"],
  gold: ["#b08d57", 1.05, "#8a6d3b"],
};
const LC_DASH = ["5 3", "1.6 2.4", "7 3", "3 2", "1 3", "6 2 1.5 2"];
const LC_PAD = { l: 26, r: 98, t: 6, b: 18 };   // eksen yazıları (sol), seri sonu etiketleri (sağ), tarih (alt)

/** Seri sonu etiketleri: her biri çizgisinin ucuna en yakın yerde; çakışanlar kümelenip ortalamaya dizilir (gap: px). */
export function placeLabels(ideal, gap, top, bottom) {
  const clusters = ideal.map((_, i) => [i]);
  const start = (cl) => cl.reduce((s, i) => s + ideal[i], 0) / cl.length - ((cl.length - 1) * gap) / 2;
  for (let merged = true; merged;) {
    merged = false;
    for (let k = 0; k < clusters.length - 1; k++) {
      const a = clusters[k], b = clusters[k + 1];
      if (start(a) + a.length * gap > start(b) + 1e-6) { clusters.splice(k, 2, [...a, ...b]); merged = true; break; }
    }
  }
  let pos = clusters.flatMap((cl) => cl.map((_, j) => start(cl) + j * gap));
  if (pos.length && pos[0] < top) pos = pos.map((q) => q + top - pos[0]);
  if (pos.length && pos[pos.length - 1] > bottom) { const s = pos[pos.length - 1] - bottom; pos = pos.map((q) => q - s); }
  return pos;
}

const niceStep = (range, target = 5) => {
  const raw = range / target, p = 10 ** Math.floor(Math.log10(raw || 1));
  return [1, 2, 2.5, 5, 10].map((f) => f * p).find((s) => range / s <= target) || 10 * p;
};

/**
 * Çizgi grafik: SVG çizgiler (kalınlık sabit, vector-effect) + HTML yazılar; yükseklik değişince yazılar bozulmaz.
 *   dates   x ekseni (ISO gün), series [{ name, values, kind: "lead"|"model"|"bench"|"gold", dash?, width? }]
 *   height  px (fill=false); fill=true: grafik bölümün kalan yüksekliğini alır (bölüme cls "bl-grow" verin),
 *           en az minHeight. Yerleştirmeden sonra fitCharts(kök) etiket aralığını gerçek yüksekliğe göre yeniden hesaplar.
 *   xLabel  tarih yazısı (iso → "30.10"), endFmt seri sonu değeri (v → "103"), base taban çizgisi (100), aria
 * Öncü seri (Portföyüm / model) en üstte, lacivert 2,2 px; modeller #5a7093; kıyaslar #9ba6b4 kesik; gram altın altın kesik.
 */
export function lineChart({ dates, series, height = 212, minHeight = 140, fill = false, xLabel = (d) => d, endFmt = (v) => num(v, 0),
  base = 100, ticks = 6, gap = 10, aria = "Çizgi grafik" }) {
  const vals = series.flatMap((s) => s.values).filter(ok);
  if (!vals.length || dates.length < 2) return empty("Grafik için yeterli veri yok.");
  const span0 = Math.max(...vals) - Math.min(...vals) || 1;
  const lo = Math.min(...vals) - span0 * 0.04, hi = Math.max(...vals) + span0 * 0.04;
  const n = dates.length;
  const X = (i) => (i / (n - 1)) * 1000;                   // viewBox: 0…1000 × 0…1000, oranla gerilir
  const Yp = (v) => (1 - (v - lo) / (hi - lo)) * 100;      // çizim alanı içinde yüzde
  const step = niceStep(hi - lo, 5);
  const dec = step < 1 ? (Number.isInteger(step * 10) ? 1 : 2) : 0;
  const grid = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi + 1e-9; t += step) grid.push(+t.toFixed(6));
  const order = { bench: 0, gold: 0, model: 1, lead: 2 };
  let dashI = 0;
  const lines = series.map((s) => ({ ...s, st: LC_STYLE[s.kind] || LC_STYLE.model,
    dash: s.dash ?? (s.kind === "bench" || s.kind === "gold" ? LC_DASH[dashI++ % LC_DASH.length] : null) }));
  const svgLines = lines.slice().sort((a, b) => order[a.kind] - order[b.kind]).map((s) => {
    const runs = [];
    s.values.forEach((v, i) => { if (!ok(v)) return; if (i && ok(s.values[i - 1]) && runs.length) runs[runs.length - 1].push(i); else runs.push([i]); });
    return runs.filter((r) => r.length > 1).map((r) => `<polyline points="${r.map((i) => `${X(i).toFixed(1)},${(Yp(s.values[i]) * 10).toFixed(1)}`).join(" ")}"
      fill="none" stroke="${s.st[0]}" stroke-width="${s.width ?? s.st[1]}"${s.dash ? ` stroke-dasharray="${s.dash}"` : ""} vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round"/>`).join("");
  }).join("");
  // seri sonu: son geçerli değer
  const ends = lines.map((s) => { let i = s.values.length - 1; while (i >= 0 && !ok(s.values[i])) i--; return i < 0 ? null : { s, v: s.values[i], i }; })
    .filter(Boolean).sort((a, b) => Yp(a.v) - Yp(b.v));
  const plotH = (fill ? minHeight : height) - LC_PAD.t - LC_PAD.b;
  const ys = placeLabels(ends.map((e) => (Yp(e.v) / 100) * plotH), gap, 4, plotH - 4).map((y) => (y / plotH) * 100);
  const xi = [...new Set(Array.from({ length: ticks }, (_, k) => Math.round((k * (n - 1)) / (ticks - 1))))];
  const data = esc(JSON.stringify({ ends: ends.map((e) => Yp(e.v)), gap }));
  return `<figure class="bl-lc${fill ? " bl-lc-fill" : ""}" style="${fill ? `min-height:${minHeight}px` : `height:${height}px`}" role="img" aria-label="${esc(aria)}" data-lc="${data}">
    <div class="bl-lc-plot"><svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true">
      ${grid.map((t) => `<line x1="0" x2="1000" y1="${(Yp(t) * 10).toFixed(1)}" y2="${(Yp(t) * 10).toFixed(1)}" class="${base != null && Math.abs(t - base) < 1e-9 ? "base" : "grid"}" vector-effect="non-scaling-stroke"/>`).join("")}
      ${svgLines}</svg></div>
    <div class="bl-lc-y" aria-hidden="true">${grid.map((t) => `<span style="top:${Yp(t).toFixed(2)}%">${num(t, dec)}</span>`).join("")}</div>
    <div class="bl-lc-x" aria-hidden="true">${xi.map((i) => `<span class="${i === 0 ? "first" : i === n - 1 ? "last" : ""}" style="left:${(i / (n - 1)) * 100}%">${esc(xLabel(dates[i]))}</span>`).join("")}</div>
    <div class="bl-lc-end">
      <svg viewBox="0 0 14 1000" preserveAspectRatio="none" aria-hidden="true">${ends.map((e, k) => {
        const a = Yp(e.v) * 10, b = ys[k] * 10;
        return `<polyline class="ld" points="0,${a.toFixed(1)} 5,${a.toFixed(1)} 9,${b.toFixed(1)} 14,${b.toFixed(1)}" fill="none" stroke="${e.s.st[2]}" vector-effect="non-scaling-stroke"/>`;
      }).join("")}</svg>
      ${ends.map((e, k) => `<span class="${e.s.kind === "lead" ? "lead" : ""}" style="top:${ys[k].toFixed(2)}%;color:${e.s.st[2]}">${esc(e.s.name)} ${esc(endFmt(e.v))}</span>`).join("")}
    </div></figure>`;
}

/**
 * Yerleştirmeden sonra (ve baskıdan önce) çağrılır: her grafiğin gerçek çizim yüksekliğini ölçer, seri sonu
 * etiketlerini o yüksekliğe göre yeniden dizer (yazılar her zaman en az gap px aralıklı). Telefonda da güvenlidir.
 */
export function fitCharts(root) {
  for (const fig of root.querySelectorAll(".bl-lc[data-lc]")) {
    const plot = fig.querySelector(".bl-lc-plot");
    const H = plot?.getBoundingClientRect().height;
    if (!H) continue;
    const { ends, gap } = JSON.parse(fig.dataset.lc);
    const ys = placeLabels(ends.map((p) => (p / 100) * H), gap, 4, H - 4).map((y) => (y / H) * 100);
    fig.querySelectorAll(".bl-lc-end span").forEach((s, k) => { s.style.top = `${ys[k].toFixed(2)}%`; });
    fig.querySelectorAll(".bl-lc-end polyline").forEach((l, k) => {
      const a = ends[k] * 10, b = ys[k] * 10;
      l.setAttribute("points", `0,${a.toFixed(1)} 5,${a.toFixed(1)} 9,${b.toFixed(1)} 14,${b.toFixed(1)}`);
    });
  }
}

// ---------------------------------------------------------------- sayfaya sığdırma

/** Altbilgi ile son içerik arasındaki boşluk (px); eksi değer taşma demektir (sayfa taşanı gizler). */
export function pageGap(pg) {
  const foot = pg.querySelector(":scope > .bl-foot");
  if (!foot) return Infinity;
  const blocks = [...pg.querySelectorAll(":scope > :not(.bl-foot), .bl-lc")];
  const bottom = Math.max(...blocks.map((el) => el.getBoundingClientRect().bottom));
  return Math.min(foot.getBoundingClientRect().top, pg.getBoundingClientRect().bottom) - bottom - Math.max(0, pg.scrollHeight - pg.clientHeight);
}
/**
 * İçeriği uzun sayfalar: grafik önce kalan yüksekliğe iner (bl-grow, en az 140 px); yetmezse bölüm araları kademeyle
 * daralır (.bl-tight, .bl-tighter). Yazı küçülmez, içerik atılmaz. Sonra grafik etiketleri gerçek yüksekliğe dizilir.
 */
export function fitPages(root) {
  for (const pg of root.querySelectorAll(".rp-page")) {
    pg.classList.remove("bl-tight", "bl-tighter");
    for (const cls of ["bl-tight", "bl-tighter"]) if (pageGap(pg) < 12) pg.classList.add(cls);
  }
  fitCharts(root);
}
let fitted = null;
/**
 * Şimdi, yazı tipi yüklenince ve baskı düzenine her geçişte sığdırır (telefonda ya da dar pencerede yazdırınca ölçüler
 * değişir). Döndürdüğü söz, yazı tipi yüklü hâlde sığdırma bitince tamamlanır.
 */
export function autoFit(root) {
  if (!fitted) window.matchMedia("print").addEventListener("change", () => { if (fitted.isConnected) fitPages(fitted); });
  fitted = root;
  fitPages(root);
  return loadReportFont().then(() => { if (root.isConnected) fitPages(root); });
}

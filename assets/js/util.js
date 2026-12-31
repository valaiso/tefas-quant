// Biçimlendirme ve küçük DOM yardımcıları

const nf = (d) => new Intl.NumberFormat("tr-TR", { minimumFractionDigits: d, maximumFractionDigits: d });
const NF0 = nf(0), NF1 = nf(1), NF2 = nf(2);

export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export const num = (v, d = 2) => (v == null || !isFinite(v) ? "—" : (d === 0 ? NF0 : d === 1 ? NF1 : NF2).format(v));

export const pct = (v, d = 2) => (v == null || !isFinite(v) ? "—" : `${v > 0 ? "+" : ""}${num(v, d)}%`);

export const tone = (v) => (v == null || !isFinite(v) || v === 0 ? "" : v > 0 ? "up" : "down");

export const pctCell = (v, d = 2) => `<span class="${tone(v)}">${pct(v, d)}</span>`;

export function money(v) {
  if (v == null || !isFinite(v)) return "—";
  const a = Math.abs(v);
  if (a >= 1e9) return `${num(v / 1e9, 1)} mr ₺`;
  if (a >= 1e6) return `${num(v / 1e6, 1)} mn ₺`;
  if (a >= 1e3) return `${num(v / 1e3, 0)} bin ₺`;
  return `${num(v, 0)} ₺`;
}

export function dateTR(iso) {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-");
  return `${d}.${m}.${y}`;
}

/** Güne n takvim ayı ekler (ISO gün; n eksi olabilir). Hedef ayda o gün yoksa ayın son günü: 31.12 eksi 1 ay = 30.11. */
export function addMonths(iso, n) {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  const last = new Date(Date.UTC(y, m + n, 0)).getUTCDate();
  return new Date(Date.UTC(y, m - 1 + n, Math.min(d, last))).toISOString().slice(0, 10);
}

const DIGIT_WORDS = {
  units: ["sıfır", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"],
  tens: ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"],
};

/** Rakamla yazılmış sayının okunuştaki son kelimesi: "7,2" → iki, "40" → kırk, "1.000" → bin, "31.12.2024" → dört. */
function lastSpokenWord(text) {
  const m = String(text ?? "").match(/(\d[\d.]*)(?:,(\d+))?\D*$/);
  if (!m) return null;
  const digits = (m[2] ?? m[1]).replace(/\D/g, "");
  if (!+digits) return DIGIT_WORDS.units[0];
  const zeros = digits.match(/0*$/)[0].length, last = +digits.at(-1 - zeros);
  if (zeros < 2) return DIGIT_WORDS[zeros ? "tens" : "units"][last];
  return zeros < 3 ? "yüz" : zeros < 6 ? "bin" : zeros < 9 ? "milyon" : "milyar";
}

/**
 * Ekranda yazan sayıya (ya da gg.aa.yyyy tarihe) okunuşuna uygun ek takar; sayı yoksa ("—") metin aynen döner.
 * possessive: %7,2'si, %40'ı · genitive: %6'nın · ablative: 2024'ten · locative: 2026'da · possessiveLocative: %30'unda
 */
export function withSuffix(text, kind) {
  const word = lastSpokenWord(text);
  if (!word) return text;
  const vowel = word.match(/[aıoueiöü]/g).pop(), back = "aıou".includes(vowel);
  const high = "aı".includes(vowel) ? "ı" : "ei".includes(vowel) ? "i" : back ? "u" : "ü";
  const open = word.endsWith(vowel), low = back ? "a" : "e", d = /[çkşt]$/.test(word) ? "t" : "d";
  const possessive = `${open ? "s" : ""}${high}`;
  return `${text}'${{ possessive, genitive: `${open ? "n" : ""}${high}n`, ablative: `${d}${low}n`, locative: `${d}${low}`,
    possessiveLocative: `${possessive}nd${low}` }[kind]}`;
}

const MONTHS = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"];
export const monthLabel = (iso) => `${MONTHS[+iso.slice(5, 7) - 1]} ${iso.slice(2, 4)}`;

export const SIGNALS = [
  { key: "GÜÇLÜ AL", grade: "A+", cls: "sig-aplus" },
  { key: "AL", grade: "A", cls: "sig-a" },
  { key: "İZLE", grade: "B", cls: "sig-b" },
  { key: "ZAYIF", grade: "C", cls: "sig-c" },
  { key: "UZAK DUR", grade: "D", cls: "sig-d" },
];

const SIG_CLASS = Object.fromEntries(SIGNALS.map((s) => [s.key, s.cls]));

export const gradeBadge = (f) =>
  `<span class="grade ${SIG_CLASS[f.sig] || ""}" title="${esc(f.sig)}">${esc(f.g)}</span>`;

// Mutlak bağlam: notlar kategori içi göreli, A+ bir fon da PPF'nin ya da enflasyonun gerisinde kalabilir.
// Fonun 1 yıllık getirisinin PPF ortancasına (meta.ctx.ppf1y) ve açıklanan son yıllık TÜFE'ye (meta.ctx.tufe1y) farkı, puan.
const MONTHS_LONG = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"];
export const monthLong = (ym) => (ym ? `${MONTHS_LONG[+ym.slice(5, 7) - 1]} ${ym.slice(0, 4)}` : "");

export function absDiff(f, ctx) {
  const r = f?.r?.["1y"];
  if (r == null || !isFinite(r) || !ctx) return null;
  const d = (b) => (b == null || !isFinite(b) ? null : r - b);
  return { r, ppf: d(ctx.ppf1y), tufe: d(ctx.tufe1y) };
}

const signed = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${num(Math.abs(v), 1)}`;
const side = (v) => (v >= 0 ? "üstünde" : "gerisinde");

export function absText(f, ctx) {
  const d = absDiff(f, ctx);
  if (!d) return "";
  const parts = [];
  if (d.ppf != null) parts.push(`PPF ortancasının (%${num(ctx.ppf1y, 1)}) ${num(Math.abs(d.ppf), 1)} puan ${side(d.ppf)}`);
  if (d.tufe != null) parts.push(`yıllık TÜFE'nin (${monthLong(ctx.tufeMonth)}: %${num(ctx.tufe1y, 1)}) ${num(Math.abs(d.tufe), 1)} puan ${side(d.tufe)}`);
  return `1 yıllık getiri ${pct(d.r, 1)}${parts.length ? ": " + parts.join(", ") : ""}.`;
}

export function absCtx(f, ctx) {
  const d = absDiff(f, ctx);
  if (!d || (d.ppf == null && d.tufe == null)) return `<span class="abs-ctx dim">—</span>`;
  const t = `${absText(f, ctx)} Not kategori içi sıralamadır; mutlak getiriyi göstermez.`;
  return `<span class="abs-ctx" title="${esc(t)}" aria-label="${esc(t)}">${
    d.ppf != null ? `<span class="${tone(d.ppf)}">PPF ${signed(d.ppf)}</span>` : ""}${
    d.tufe != null ? `<span class="${tone(d.tufe)}">TÜFE ${signed(d.tufe)}</span>` : ""}</span>`;
}

export const signalPill = (sig) => `<span class="signal ${SIG_CLASS[sig] || ""}">${esc(sig)}</span>`;

export const codeChip = (code) => `<a class="code-chip" href="#/fon/${encodeURIComponent(code)}">${esc(code)}</a>`;

export function scoreBar(v) {
  const w = Math.max(0, Math.min(100, v ?? 0));
  return `<span class="scorebar"><i style="width:${w}%"></i></span><span class="num">${num(v, 1)}</span>`;
}

export const COMPONENT_LABELS = {
  performance: "Performans",
  risk: "Risk",
  investor: "Yatırımcı & Akış",
  cost: "Maliyet",
  portfolio: "Portföy Kalitesi",
};

/** Fonun skorundan kesilen toplam ceza: az yatırımcı, net çıkış, getiri anomalisi, kurucu riski, sert düşüş. */
export const totalPenalty = (f) =>
  ["investor", "outflow", "anomaly", "founder", "drawdown"].reduce((sum, k) => sum + (f.p?.[k] || 0), 0);

export const RETURN_LABELS = { "1g": "1 Gün", "1a": "1 Ay", "2a": "2 Ay", "3a": "3 Ay", "6a": "6 Ay", "1y": "1 Yıl", "3y": "3 Yıl", "5y": "5 Yıl" };

export function debounce(fn, ms = 200) {
  let t;
  return (...a) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...a), ms);
  };
}

/** Arama ve kod eşleştirme anahtarı: Türkçe büyük harf, i / ı / İ / I tek harf sayılır ("ti2" ve "tı2" → "TI2"). */
export const searchKey = (s) => String(s ?? "").trim().toLocaleUpperCase("tr-TR").replace(/İ/g, "I");

/**
 * Fon arama: kod yazılanla başlıyorsa en üstte, sonra kodda geçenler, sonra
 * ünvanda kelime başı eşleşenler, en son ünvanın herhangi bir yerinde geçenler.
 * Aynı gruptakiler skora göre sıralanır.
 */
export function searchFunds(funds, query, { limit = 10, exclude = [] } = {}) {
  const q = searchKey(query);
  if (!q) return [];
  const skip = new Set(exclude);
  const rank = (f) => {
    if (f.c.startsWith(q)) return 0;
    if (f.c.includes(q)) return 1;
    const name = searchKey(f.n);
    if (name.split(/\s+/).some((w) => w.startsWith(q))) return 2;
    if (name.includes(q)) return 3;
    return -1;
  };
  return funds
    .filter((f) => !skip.has(f.c))
    .map((f) => [rank(f), f])
    .filter(([r]) => r >= 0)
    .sort((a, b) => a[0] - b[0] || (b[1].s ?? 0) - (a[1].s ?? 0))
    .slice(0, limit)
    .map(([, f]) => f);
}

/** Ekranın altında kısa bildirim (birkaç saniye). */
export function toast(text, ms = 3400) {
  const t = document.createElement("div");
  t.className = "push-toast";
  t.textContent = text;
  document.body.append(t);
  setTimeout(() => t.remove(), ms);
}

let reportFont = null;
/**
 * Raporların yazı tipini (Noto Sans, style.css @font-face) iki dosyasıyla yükler: ölçüm ve baskı bunu bekler, yoksa PDF yedek
 * yazı tipiyle çıkar. Dosya gelmezse en çok 5 sn beklenir; rapor yedek yazı tipiyle (Arial) yine çalışır.
 */
export const loadReportFont = () => (reportFont ??= Promise.race([
  Promise.all([400, 600, 700].map((w) => document.fonts.load(`${w} 10px "Noto Sans"`, "ağ₺"))).catch(() => {}),
  new Promise((done) => setTimeout(done, 5000)),
]));

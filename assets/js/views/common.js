// Görünümler arası paylaşılan küçük parçalar

import { esc, num } from "../util.js";

const QKEY = "tq-include-qualified";

export function includeQualified() {
  try {
    return localStorage.getItem(QKEY) === "1";  // varsayılan kapalı: nitelikli fonlar önerilmez
  } catch {
    return false;
  }
}

/** Nitelikli (serbest vb.) fonları dahil etme anahtarının HTML'i. */
export function qualifiedToggle() {
  return `<label class="switch"><input type="checkbox" data-qualified ${includeQualified() ? "checked" : ""}>
    <span class="switch-ui" aria-hidden="true"></span><span>Nitelikli yatırımcı fonlarını dahil et</span></label>`;
}

/** Anahtarı bağlar: tercihi saklar, sonra onChange'i çağırır. */
export function bindQualified(root, onChange) {
  root.querySelector("input[data-qualified]")?.addEventListener("change", (e) => {
    try {
      localStorage.setItem(QKEY, e.target.checked ? "1" : "0");
    } catch { /* özel pencere */ }
    onChange();
  });
}

let gradeCheck = null;

/** Notun kazananı göstermediği kategorilerde (quant/config.py WEAK_GRADE_CATEGORIES) okuyucuya düşülen not; diğerlerinde boş. */
export async function gradeCheckNote(cat) {
  if (!gradeCheck) {
    gradeCheck = fetch(`data/grade_check.json?v=${Date.now().toString(36).slice(0, -3)}`).then((r) => (r.ok ? r.json() : {})).catch(() => { gradeCheck = null; return {}; });
  }
  const x = (await gradeCheck)[cat];
  if (!x) return "";
  return `<div class="notice warn">⚖ <b>${esc(cat)} kategorisinde not kazananı göstermez.</b> Son ${num(x.months, 0)} ayda A+ ya da A alan fonların
    yalnızca %${num(x.top.hit, 0)} kadarı 12 ay sonra kategori ortancasını geçti; yazı tura %50'dir. C ve D alanlarda oran %${num(x.low.hit, 0)}:
    not burada daha çok zayıf fonları elemeye yarar, en iyi fonu seçmeye değil.</div>`;
}

/** Sıralanabilir başlıklar: th içindeki düğme fareyle ve klavyeyle çalışır; yön ekran okuyucuya aria-sort ile söylenir. */
export function bindSort(root, onSort) {
  root.querySelectorAll("th.sortable").forEach((th) => th.addEventListener("click", () => onSort(th.dataset.key)));
}

export function showSort(root, key, dir) {
  root.querySelectorAll("th.sortable").forEach((th) => {
    const on = th.dataset.key === key;
    th.setAttribute("aria-sort", on ? (dir < 0 ? "descending" : "ascending") : "none");
    th.querySelector(".sort-ind").textContent = on ? (dir < 0 ? " ↓" : " ↑") : "";
  });
}

/** Tablo satırına tıklayınca fon detayına git (içteki bağlantılar hariç). */
export function bindRows(root) {
  root.querySelectorAll("tr.row-link").forEach((tr) =>
    tr.addEventListener("click", (e) => {
      if (!e.target.closest("a, button, input")) location.hash = tr.dataset.href;
    }));
}

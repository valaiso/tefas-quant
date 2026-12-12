// Renk teması: Grafit (ana tema), Mavi, Yeşil ve Mor. Renkler css/themes.css ve css/style.css'te.
// Seçim Metodoloji sayfasının en altında yapılır ve yalnızca bu tarayıcıda saklanır. Açık / koyu ayarı
// yalnızca Mavi temada geçerlidir; diğer üçü her zaman siyah zeminlidir.

// index.html bu kaydı sayfa çizilmeden okur ("mavi|auto"); açılışta bir an başka tema görünmesin diye.
export const THEME_KEY = "tq-tema-v1";
const OLD_MODE_KEY = "tq-theme";  // tema seçimi yokken ◐ düğmesinin yazdığı açık / koyu kaydı

// bar: telefonda ve kurulu uygulamada üst çubuğun rengi
export const THEMES = [
  { key: "grafit", label: "Grafit", bar: "#0f0f0f" },
  { key: "mavi", label: "Mavi", bar: "#0b2a5b" },
  { key: "yesil", label: "Yeşil", bar: "#070c0a" },
  { key: "mor", label: "Mor", bar: "#0b0912" },
];
const MODES = [["auto", "Sistem ayarı"], ["light", "Açık"], ["dark", "Koyu"]];

const state = (() => {
  let key = "", mode = "";
  try {
    [key, mode] = (localStorage.getItem(THEME_KEY) || "").split("|");
    mode = mode || localStorage.getItem(OLD_MODE_KEY);
  } catch { /* özel pencere */ }
  return {
    key: THEMES.some((t) => t.key === key) ? key : THEMES[0].key,
    mode: MODES.some(([m]) => m === mode) ? mode : "auto",
  };
})();

const isDark = () => (state.mode === "auto" ? matchMedia("(prefers-color-scheme: dark)").matches : state.mode === "dark");

/** Seçili temayı sayfaya uygular; tekrar çağrılması zararsızdır. */
export function applyTheme() {
  const root = document.documentElement;
  if (state.key === "mavi") {
    delete root.dataset.palette;
    if (state.mode === "auto") delete root.dataset.theme;
    else root.dataset.theme = state.mode;
  } else {
    root.dataset.theme = "dark";
    root.dataset.palette = state.key;
  }
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", THEMES.find((t) => t.key === state.key).bar);
}

function choose(change) {
  Object.assign(state, change);
  applyTheme();
  try { localStorage.setItem(THEME_KEY, `${state.key}|${state.mode}`); } catch { /* özel pencere: seçim bu açılış için geçerli */ }
  refreshCard?.();
}

/** Üst çubuktaki ◐: Mavi temanın açık / koyu geçişi (siyah temalarda düğme gizlidir). */
export const toggleMode = () => choose({ mode: isDark() ? "light" : "dark" });

let refreshCard = null;

export const themeCardHtml = () => `
  <section class="card" id="themeCard">
    <div class="card-head"><h2>Tema</h2><span class="sub">Seçim bu tarayıcıda saklanır</span></div>
    <div class="theme-options" role="group" aria-label="Tema">${THEMES.map((t) => `
      <button class="theme-option" type="button" data-key="${t.key}">
        <span class="theme-preview" data-palette="${t.key}" aria-hidden="true"><i class="tp-hero"></i><span class="tp-row"><i></i><i></i><i></i></span><i class="tp-card"></i></span>
        <span class="theme-name">${t.label}</span></button>`).join("")}
    </div>
    <label class="field theme-mode"><span>Mavi temada görünüm</span>
      <select id="themeMode">${MODES.map(([m, l]) => `<option value="${m}">${l}</option>`).join("")}</select></label>
  </section>`;

export function bindThemeCard(app) {
  const card = app.querySelector("#themeCard"), select = card.querySelector("#themeMode");
  refreshCard = () => {
    card.querySelectorAll(".theme-option").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.key === state.key)));
    card.querySelector('[data-palette="mavi"]').dataset.mode = isDark() ? "dark" : "light";
    select.value = state.mode;
    card.querySelector(".theme-mode").hidden = state.key !== "mavi";
  };
  card.addEventListener("click", (e) => { const b = e.target.closest(".theme-option"); if (b) choose({ key: b.dataset.key }); });
  select.addEventListener("change", () => choose({ mode: select.value }));
  refreshCard();
}

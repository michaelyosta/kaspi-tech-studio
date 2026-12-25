import {
  esc,
  safeUrl,
  csvCell,
  stripEmoji,
  fmtInt,
  fmtKzt,
  fmtUsd,
  loadLS,
  saveLS,
  matchesPresetConstraints,
  openMethodologyModal,
  closeMethodologyModal,
} from "./utils.js";
import { uiSvg } from "./icons.js";

const LS_FAV = "unified_monitors_fav_v1";
const LS_CMP = "unified_monitors_cmp_v1";
const LS_SETUP = "unified_monitors_setup_v1";

// Extra Lucide SVGs not guaranteed in shared icons.js
const LOCAL_ICONS = {
  starFill:
    '<svg class="ico" width="14" height="14" viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><path d="m12 3 2.7 5.5 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.8 1-6.1-4.4-4.3 6.1-.9L12 3z"/></svg>',
  ruler:
    '<svg class="ico" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 7 7 21a2 2 0 0 1-2.83 0l-1.17-1.17a2 2 0 0 1 0-2.83L17 3a2 2 0 0 1 2.83 0L21 4.17A2 2 0 0 1 21 7z"/><path d="m14 6 2 2M11 9l2 2M8 12l2 2"/></svg>',
  arrowLeft:
    '<svg class="ico" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 12H5M12 19l-7-7 7-7"/></svg>',
  arrowRight:
    '<svg class="ico" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M12 5l7 7-7 7"/></svg>',
};

const PRESET_SHORT = {
  balanced: "Универсальный",
  esports: "Киберспорт",
  oled: "OLED",
  code: "Код и работа",
  creator: "4K / HDR",
  ultrawide: "21:9 / 32:9",
};

const PANEL_PALETTE_LIGHT = {
  "QD-OLED": "#6d28d9",
  OLED: "#7c3aed",
  "Mini-LED": "#b45309",
  "Fast/Nano IPS": "#1d4ed8",
  IPS: "#2563eb",
  VA: "#15803d",
  TN: "#525252",
  "Другое": "#737373",
};
const PANEL_PALETTE_DARK = {
  "QD-OLED": "#a78bfa",
  OLED: "#c4b5fd",
  "Mini-LED": "#e5a93c",
  "Fast/Nano IPS": "#60a5fa",
  IPS: "#93c5fd",
  VA: "#4cc38a",
  TN: "#a1a1a6",
  "Другое": "#85858b",
};
const CMP_COLORS_LIGHT = ["#1d4ed8", "#b45309", "#6d28d9", "#be185d"];
const CMP_COLORS_DARK = ["#60a5fa", "#e5a93c", "#a78bfa", "#f472b6"];

const RADAR_SHORT = [
  "Матрица",
  "Частота",
  "Чёткость",
  "Отклик",
  "Яркость/HDR",
  "Порты",
  "VRR/Формат",
  "Бренд",
];

const TIER1_BRANDS = new Set([
  "lg", "samsung", "dell", "alienware", "asus", "rog", "msi", "gigabyte", "aorus",
  "benq", "zowie", "acer", "predator", "aoc", "philips", "hp", "omen", "lenovo",
  "viewsonic", "eizo", "nec", "apple", "sony", "iiyama", "corsair", "cooler master",
  "asrock", "proart", "pixio",
]);
const CN_BRANDS = new Set([
  "ktc", "innocn", "xiaomi", "redmi", "huawei", "titan army", "koorui", "hkc", "sanc",
  "thunderobot", "machenike", "dahua", "hikvision", "ardor gaming", "hisense", "tcl",
  "skyworth", "unv", "dexp", "sibolan", "qmax", "xtreon", "revola", "onvyx", "vega",
  "neo", "sunqar", "smart tech",
]);

const MY_MONITORS = {
  "24_fhd_60":  { label: '24" Full HD · 60 Гц IPS',       diag: 23.8, w: 1920, h: 1080, hz: 60,  panel: "IPS",           s: [72, 20, 42, 54, 48, 55, 50, 75] },
  "24_fhd_144": { label: '24" Full HD · 144 Гц IPS',      diag: 23.8, w: 1920, h: 1080, hz: 144, panel: "IPS",           s: [72, 58, 42, 86, 55, 65, 76, 75] },
  "27_fhd_144": { label: '27" Full HD · 144 Гц IPS',      diag: 27.0, w: 1920, h: 1080, hz: 144, panel: "IPS",           s: [72, 58, 28, 86, 55, 65, 76, 75] },
  "27_qhd_144": { label: '27" QHD 1440p · 144 Гц IPS',    diag: 27.0, w: 2560, h: 1440, hz: 144, panel: "Fast/Nano IPS", s: [78, 58, 66, 86, 65, 72, 78, 82] },
  "27_4k_60":   { label: '27" 4K UHD · 60 Гц IPS',        diag: 27.0, w: 3840, h: 2160, hz: 60,  panel: "IPS",           s: [72, 20, 96, 54, 65, 80, 50, 82] },
  "32_4k_144":  { label: '32" 4K UHD · 144 Гц IPS',       diag: 31.5, w: 3840, h: 2160, hz: 144, panel: "Fast/Nano IPS", s: [78, 58, 88, 86, 75, 86, 82, 85] },
  "34_uw_144":  { label: '34" Ultrawide · 144 Гц VA',     diag: 34.0, w: 3440, h: 1440, hz: 144, panel: "VA",            s: [64, 58, 72, 72, 62, 72, 90, 80] },
  "15_fhd_60":  { label: 'Ноутбук 15.6" Full HD · 60 Гц', diag: 15.6, w: 1920, h: 1080, hz: 60,  panel: "IPS",           s: [72, 20, 68, 45, 50, 50, 50, 75] },
};

const GPU_PROFILES = {
  none: {
    title: "Не выбрано",
    advice: "Выберите видеокарту для рекомендации по разрешению и частоте",
    apply: null,
    fit: () => null,
  },
  igpu: {
    title: "Встройка / офис",
    advice: 'Встройка / офис: 24" Full HD (100–120 Гц) или 27" QHD (60–120 Гц) для чёткого текста и работы',
    apply: { res: "QHD 1440p", hzBand: "60-100" },
    fit: (d) => d.hz <= 144 && d.ppi >= 92,
  },
  "4060": {
    title: "RTX 4060 / 3060 Ti",
    advice: 'RTX 4060 / 3060 Ti / RX 7600: 24–25" Full HD 144–240 Гц или 27" QHD 144–180 Гц (с DLSS/FSR)',
    apply: { res: "FHD 1080p", hzBand: "120-180" },
    fit: (d) => d.w <= 2560 && d.hz >= 120 && d.hz <= 240,
  },
  "5060ti": {
    title: "RTX 5060 Ti / 4070",
    advice: 'RTX 5060 Ti / RTX 4070 / RX 7800 XT: 27" QHD 1440p (144–280 Гц, Mini-LED или QD-OLED) либо 34" Ultrawide 144–180 Гц',
    apply: { res: "QHD 1440p", hzBand: "ALL" },
    fit: (d) => (d.w === 2560 || d.w === 3440) && d.hz >= 144 && d.hz <= 300,
  },
  "5070ti": {
    title: "RTX 5070 Ti / 4070 TiS",
    advice: 'RTX 5070 Ti / 4070 Ti Super / RX 9070 XT: 27–32" 4K 144–240 Гц (Mini-LED / QD-OLED) или QHD 240–360 Гц',
    apply: { res: "4K UHD", hzBand: "ALL" },
    fit: (d) => (d.w >= 3440 && d.hz >= 144) || (d.w === 2560 && d.hz >= 240),
  },
  "5080": {
    title: "RTX 5080 / 4090 / 5090",
    advice: 'RTX 5080 / 4090 / 5090: 27–32" 4K 240 Гц QD-OLED / WOLED или 5K2K Ultrawide, желателен DP 2.1 / HDMI 2.1',
    apply: { res: "4K UHD", hzBand: "200-300" },
    fit: (d) => d.w >= 3840 && d.hz >= 160,
  },
  mac: {
    title: "MacBook / USB-C",
    advice: "MacBook / ноутбук: важны высокий PPI (4K/5K для резкого масштабирования macOS) и USB-C с питанием одним кабелем",
    apply: { res: "4K UHD", usbc: true },
    fit: (d) => d.usbc && d.ppi >= 110,
  },
};

function isDark() {
  return document.documentElement.dataset.theme === "dark";
}
function getCssVar(name, fallback) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}
function getPanelColor(panel) {
  const pal = isDark() ? PANEL_PALETTE_DARK : PANEL_PALETTE_LIGHT;
  return pal[panel] || pal["Другое"];
}
function getCmpColors() {
  return isDark() ? CMP_COLORS_DARK : CMP_COLORS_LIGHT;
}
function cleanText(s) {
  return stripEmoji(String(s ?? "")).replace(/\s{2,}/g, " ").trim();
}
function fmtShortKzt(v) {
  return v >= 1000000
    ? (v / 1000000).toFixed(2).replace(/\.?0+$/, "") + "M ₸"
    : Math.round(v / 1000) + "k ₸";
}
function isCnModel(d) {
  const bl = (d.b || "").toLowerCase();
  return CN_BRANDS.has(bl) || !TIER1_BRANDS.has(bl);
}
function buildSearchQ(d) {
  if (d.mpn) return `${d.b} ${d.mpn}`.trim();
  const toks = String(d.n || "").match(/[A-Za-z0-9\-]{4,}/g) || [];
  const code = toks.find(
    (t) =>
      /[A-Za-z]/.test(t) &&
      /\d/.test(t) &&
      !/^(?:\d+hz|\d+ms|\d+p|\d+k|1080p|1440p|2160p|hdr\d*)$/i.test(t)
  );
  return code ? `${d.b} ${code}`.trim() : String(d.n || d.b).slice(0, 48).trim();
}
function getKaspiUrl(d) {
  if (d.ku) return safeUrl(d.ku);
  return `https://kaspi.kz/shop/search/?text=${encodeURIComponent(buildSearchQ(d))}`;
}
function getDisplaySpecUrl(d) {
  if (d.du) return safeUrl(d.du);
  return `https://www.google.com/search?q=${encodeURIComponent(
    `site:displayspecifications.com ${buildSearchQ(d)}`
  )}`;
}
function buildSpecRows(d) {
  if (Array.isArray(d.sp) && d.sp.length) return d.sp;
  const rows = [
    ["Бренд / модель", `${d.b}${d.mpn ? " · " + d.mpn : ""}`],
    [
      "Экран / формат",
      `${d.diag}" · ${d.w}×${d.h} (${d.ppi} PPI)${d.uw ? " · Ultrawide" : ""}`,
    ],
    ["Матрица / частота", `${d.plbl} · ${d.hz} Гц`],
    [
      "Отклик / яркость",
      `${d.rt != null ? d.rt + " мс" : "—"} · ${d.br ? d.br + " нит" : "—"} · ${d.hdr || "SDR"}`,
    ],
    ["Порты", d.c4 || "—"],
    ["VRR / Sync", d.vrr ? "Поддерживается (VRR)" : "Не указано"],
  ];
  if (d.pk) {
    const revS =
      d.rev > 0
        ? `рейтинг ${Number(d.rat).toFixed(1)} (${d.rev} отз.)`
        : "без отзывов";
    const stLbl = d.st === "DNS-Shop.kz" ? "DNS-Shop.kz" : "Kaspi.kz";
    rows.push([stLbl, `${fmtKzt(d.pk)} · ${revS}`]);
  }
  if (d.pu) rows.push(["Ориентир США (PCPartPicker)", fmtUsd(d.pu)]);
  if (d.psu) rows.push(["Блок питания", cleanText(d.psu)]);
  if (d.ean) rows.push(["EAN / UPC", d.ean]);
  return rows;
}
function screenGeom(diag, w, h) {
  const ar = (w || 1920) / Math.max(1, h || 1080);
  const hIn = (diag || 24) / Math.hypot(ar, 1);
  const wIn = hIn * ar;
  const wCm = wIn * 2.54;
  const hCm = hIn * 2.54;
  const ppi = Math.hypot(w || 1920, h || 1080) / Math.max(10, diag || 24);
  const retinaCm = Math.round(8732 / Math.max(40, ppi));
  return { wCm, hCm, area: wCm * hCm, ppi: Math.round(ppi * 10) / 10, retinaCm };
}
function matchHzBand(hz, band) {
  if (!band || band === "ALL") return true;
  if (band === "60-100") return hz <= 110;
  if (band === "120-180") return hz > 110 && hz <= 190;
  if (band === "200-300") return hz > 190 && hz <= 320;
  if (band === "360+") return hz > 320;
  return true;
}
function heatmapResBucket(d) {
  if (d.uw) return "Ultrawide";
  if (d.res === "FHD 1080p") return "FHD 1080p";
  if (d.res === "QHD 1440p") return "QHD 1440p";
  if (d.res === "4K UHD") return "4K UHD";
  if (d.res === "5K / 6K+" || d.w >= 5120) return "5K / 6K+";
  return "FHD 1080p";
}

function buildViewMarkup() {
  return `<div class="view-gm">
  <header>
    <div class="header-inner">
      <div class="title-wrap">
        <div class="cat-icon" id="hdrIcon">${uiSvg("global_monitors", 18, "ico ico-lg")}</div>
        <div>
          <h1>Единая база мониторов: Open DB + Kaspi / Китай</h1>
          <span id="headerSub">Загрузка...</span>
        </div>
      </div>
      <div class="preset-bar" id="presetBar"></div>
    </div>
  </header>

  <main>
    <section class="source-bar">
      <div class="source-pills" id="sourceBar"></div>
      <span class="source-note">Единая шкала 0–100 · цена не входит в индекс · <a class="meth-link" href="/monitors" data-spa-nav="/monitors">Мониторы Studio</a></span>
    </section>

    <div class="constraint-banner" id="constraintBanner"></div>

    <section class="card weights-panel" id="weightsPanel">
      <div class="card-head" style="margin-bottom:4px;">
        <div>
          <div class="card-title">Настройка весов 8 критериев</div>
          <div class="card-sub">Мгновенно пересчитывает индекс и границы Парето для всех источников</div>
        </div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
          <button class="btn-sm" id="btnWeightsMethodology" type="button">${uiSvg("book", 14, "ico")}<span>Методика расчёта</span></button>
          <button class="btn-sm" id="btnResetWeights" type="button">${uiSvg("rotate", 14, "ico")}<span>Сбросить веса</span></button>
        </div>
      </div>
      <div class="weights-grid" id="weightsGrid"></div>
    </section>

    <div class="seg-bar" id="segBar"></div>
    <section class="picks-grid" id="picksGrid"></section>

    <section class="card">
      <div class="viz-tabs" id="vizTabs">
        <div class="viz-tab-group">
          <button class="viz-tab active" data-viz="scatter" type="button">${uiSvg("chart", 14, "ico")}Карта Парето</button>
          <button class="viz-tab" data-viz="heatmap" type="button">${uiSvg("grid", 14, "ico")}Матрица рынка</button>
          <button class="viz-tab" data-viz="ladder" type="button">${uiSvg("layers", 14, "ico")}Лестница апгрейда</button>
          <button class="viz-tab" data-viz="scale" type="button">${LOCAL_ICONS.ruler}Размер, Retina и мой ПК</button>
        </div>
        <div id="axisControls" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <label style="font-size:12px;color:var(--muted);font-weight:500;">Ось X:</label>
          <select id="selXAxis" class="ctrl-sel">
            <option value="hz">Частота (Гц)</option>
            <option value="pk">Цена на Kaspi (₸)</option>
            <option value="pu">Цена ориентир ($ USD)</option>
            <option value="diag">Диагональ (")</option>
            <option value="ppi">Чёткость (PPI)</option>
          </select>
          <label style="font-size:12px;color:var(--muted);font-weight:500;">Ось Y:</label>
          <select id="selYAxis" class="ctrl-sel">
            <option value="idx">Индекс монитора (0–100)</option>
            <option value="hz">Частота (Гц)</option>
            <option value="br">Яркость (нит)</option>
            <option value="ppi">Чёткость (PPI)</option>
          </select>
        </div>
      </div>

      <div class="filters-row" id="filtersRow">
        <div class="filters-primary">
          <div class="search-wrap" id="searchWrap">
            ${uiSvg("search", 14, "ico")}
            <input id="fSearch" class="ctrl-in" type="text" placeholder="Поиск по модели или бренду" />
          </div>
          <button class="pill-btn filter-toggle-btn" id="btnToggleFilters" type="button" aria-expanded="false" aria-controls="filtersSecondary">
            <span id="filterToggleIco">${uiSvg("sliders", 14, "ico")}</span><span>Фильтры</span><span class="mono f-cnt" id="filterActiveCnt" hidden>0</span>
          </button>
        </div>
        <div class="filters-secondary" id="filtersSecondary">
          <select id="selBrand" class="ctrl-sel"><option value="ALL">Бренд: все</option></select>
          <select id="selSize" class="ctrl-sel">
            <option value="ALL">Диагональ: все</option>
            <option value='≤22"'>≤22"</option><option value='24–25"'>24–25"</option>
            <option value='27–29"'>27–29"</option><option value='31–32"'>31–32"</option><option value='34"+'>34"+</option>
          </select>
          <select id="selPanel" class="ctrl-sel">
            <option value="ALL">Матрица: все</option>
            <option value="QD-OLED">QD-OLED</option><option value="OLED">OLED / WOLED</option>
            <option value="Mini-LED">Mini-LED</option><option value="Fast/Nano IPS">Fast / Nano IPS</option>
            <option value="IPS">IPS</option><option value="VA">VA</option><option value="TN">TN</option>
          </select>
          <select id="selRes" class="ctrl-sel"><option value="ALL">Разрешение: все</option></select>
          <select id="selPsu" class="ctrl-sel">
            <option value="ALL">БП: любой</option>
            <option value="Встроенный">Встроенный БП</option>
            <option value="Внешний">Внешний адаптер</option>
          </select>
          <input id="fMaxKzt" class="ctrl-in mono" type="number" step="20000" placeholder="До ₸ (Kaspi)" style="width:124px;" />
          <button class="pill-btn" id="btnUsbC" type="button">USB-C</button>
          <button class="pill-btn" id="btnHdmi21" type="button">HDMI 2.1</button>
          <button class="pill-btn" id="btnVrr" type="button">VRR</button>
          <button class="pill-btn" id="btnFavOnly" type="button"><span id="favBtnIco">${uiSvg("star", 14, "ico")}</span><span class="mono" id="favCnt">0</span></button>
          <button class="btn-sm" id="btnResetAll" type="button" style="height:32px;">${uiSvg("x", 14, "ico")}<span>Сброс</span></button>
        </div>
      </div>

      <div class="active-chips" id="activeChips"></div>

      <div class="viz-pane active" id="pane_scatter">
        <div class="chart-wrap">
          <canvas id="scatterCanvas"></canvas>
          <div class="tooltip" id="chartTooltip"></div>
        </div>
        <div class="legend-row" id="scatterLegend">
          <span><span class="leg-dot" data-pcol="QD-OLED"></span>QD-OLED / OLED</span>
          <span><span class="leg-dot" data-pcol="Mini-LED"></span>Mini-LED</span>
          <span><span class="leg-dot" data-pcol="Fast/Nano IPS"></span>IPS / Fast IPS</span>
          <span><span class="leg-dot" data-pcol="VA"></span>VA</span>
          <span><span class="leg-dot" data-pcol="TN"></span>TN / другое</span>
          <span id="paretoLegend" style="display:none;"><span class="leg-dot" data-pcol="PARETO"></span><span id="paretoLegendTxt">Линия Парето</span></span>
          <span id="myAnchorLegend" style="display:none;"><span class="leg-dot" data-pcol="ANCHOR"></span>Мой текущий монитор</span>
        </div>
      </div>

      <div class="viz-pane" id="pane_heatmap">
        <div class="hm-head">
          <div>
            <strong style="font-size:13px;font-weight:600;">Тепловая карта цен и индекса по классам</strong>
            <span style="font-size:12px;color:var(--muted);margin-left:8px;">Клик по ячейке фильтрует каталог, повторный клик снимает выбор</span>
          </div>
          <div style="display:flex;gap:6px;">
            <button class="pill-btn active" id="btnHmSizeRes" type="button">Диагональ × разрешение</button>
            <button class="pill-btn" id="btnHmPanelHz" type="button">Матрица × частота</button>
          </div>
        </div>
        <div id="heatmapBox" class="hm-scroll"></div>
      </div>

      <div class="viz-pane" id="pane_ladder">
        <div class="hm-head">
          <div>
            <strong style="font-size:13px;font-weight:600;" id="ladderTitle">Лестница апгрейда: за что вы доплачиваете на каждом шаге</strong>
            <span style="font-size:12px;color:var(--muted);margin-left:8px;">Фиолетовая рамка отмечает вход в Mini-LED / OLED</span>
          </div>
        </div>
        <div class="ladder-grid" id="ladderBox"></div>
      </div>

      <div class="viz-pane" id="pane_scale">
        <div class="scale-layout">
          <div class="setup-box">
            <div style="font-size:13px;font-weight:600;">Ваш текущий сетап</div>
            <div class="setup-field">
              <label>Мой текущий монитор</label>
              <select id="selMyMon" class="ctrl-sel">
                <option value="24_fhd_60">24" Full HD (1080p) · 60 Гц IPS</option>
                <option value="24_fhd_144">24" Full HD (1080p) · 144 Гц IPS</option>
                <option value="27_fhd_144">27" Full HD (1080p) · 144 Гц IPS</option>
                <option value="27_qhd_144">27" QHD (1440p) · 144 Гц IPS</option>
                <option value="27_4k_60">27" 4K UHD · 60 Гц IPS</option>
                <option value="32_4k_144">32" 4K UHD · 144 Гц IPS</option>
                <option value="34_uw_144">34" Ultrawide (3440×1440) · 144 Гц VA</option>
                <option value="15_fhd_60">Ноутбук 15.6" Full HD · 60 Гц</option>
              </select>
            </div>
            <div class="setup-field">
              <label><span>Расстояние до глаз</span><strong id="distValLbl">65 см</strong></label>
              <input id="rngDist" type="range" min="45" max="100" step="5" value="65" />
            </div>
            <label style="display:flex;align-items:center;gap:8px;font-size:12px;font-weight:500;color:var(--text-2);cursor:pointer;">
              <input type="checkbox" id="chkShowAnchor" checked style="accent-color:var(--accent);" /> Отметить мой монитор на карте Парето
            </label>
            <hr style="border:none;border-top:1px solid var(--border);" />
            <div class="setup-field">
              <label>Моя видеокарта / устройство</label>
              <select id="selGpu" class="ctrl-sel">
                <option value="none">Не выбрано (показать всё)</option>
                <option value="igpu">Встройка / офис / учёба</option>
                <option value="4060">RTX 4060 / 3060 Ti / RX 7600</option>
                <option value="5060ti">RTX 5060 Ti / RTX 4070 / RX 7800 XT</option>
                <option value="5070ti">RTX 5070 Ti / 4070 Ti Super / RX 9070 XT</option>
                <option value="5080">RTX 5080 / 4090 / 5090</option>
                <option value="mac">MacBook / ноутбук с USB-C</option>
              </select>
            </div>
            <div class="gpu-note" id="gpuAdvice">Выберите видеокарту для рекомендации по разрешению и частоте</div>
            <button class="btn-primary" id="btnApplyGpu" type="button" style="justify-content:center;display:none;">Применить фильтр под GPU</button>
          </div>
          <div class="scale-stage">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
              <strong style="font-size:13px;font-weight:600;">Физический масштаб экранов (в сантиметрах)</strong>
              <span style="font-size:12px;color:var(--muted);" id="scaleSubtitle">Сравниваются ваш монитор и выбранные для сравнения</span>
            </div>
            <div id="scaleSvgWrap" class="scale-svg-box"></div>
            <div class="scale-cards" id="scaleCards"></div>
          </div>
        </div>
      </div>
    </section>

    <section class="card">
      <div class="card-head">
        <div>
          <div class="card-title">Единый каталог мониторов (<span class="mono" id="tblCount">0</span>)</div>
          <div class="card-sub">Мировые эталоны и модели с Kaspi.kz / DNS-Shop.kz на одной шкале · клик по строке открывает инспектор</div>
        </div>
        <div class="catalog-actions" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <select id="selSort" class="ctrl-sel">
            <option value="idx_desc">Сначала лучший индекс</option>
            <option value="pk_asc">Сначала дешевле (₸ РК)</option>
            <option value="pu_asc">Сначала дешевле ($ USD)</option>
            <option value="hz_desc">Сначала выше Гц</option>
            <option value="ppi_desc">Сначала выше PPI</option>
            <option value="br_desc">Сначала выше яркость</option>
          </select>
          <button class="btn-sm" id="btnExportCsv" type="button" style="height:32px;">${uiSvg("download", 14, "ico")}<span>Экспорт CSV</span></button>
        </div>
      </div>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>Избр.</th><th>Сравн.</th><th>Модель / источник / бренд</th><th>Индекс</th>
              <th>Экран / PPI</th><th>Матрица / Гц</th><th>Отклик / яркость</th>
              <th>Порты / БП</th><th>Цена USD</th><th>РК (₸)</th>
            </tr>
          </thead>
          <tbody id="tblBody"></tbody>
        </table>
      </div>
      <div class="pager">
        <span id="pageInfo"></span>
        <div style="display:flex;gap:8px;">
          <button class="btn-sm" id="btnPrev" type="button">${LOCAL_ICONS.arrowLeft}<span>Назад</span></button>
          <button class="btn-sm" id="btnNext" type="button"><span>Вперёд</span>${LOCAL_ICONS.arrowRight}</button>
        </div>
      </div>
    </section>
  </main>

  <div class="drawer-backdrop" id="drawerBackdrop"></div>
  <aside class="drawer" id="inspectorDrawer" aria-label="Инспектор монитора">
    <div class="drawer-head">
      <div style="min-width:0;">
        <div id="insBadges" style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px;"></div>
        <h2 id="insTitle" style="font-size:15px;font-weight:600;line-height:1.3;"></h2>
        <div id="insSub" style="font-size:12px;color:var(--muted);margin-top:2px;"></div>
      </div>
      <button class="close-x" id="btnCloseDrawer" type="button" aria-label="Закрыть инспектор">${uiSvg("x", 14, "ico")}</button>
    </div>
    <div class="drawer-body" id="insBody"></div>
  </aside>

  <div class="compare-tray" id="compareTray">
    <strong style="font-size:12px;font-weight:600;color:var(--tray-muted);">Сравнение:</strong>
    <div id="compareChips" style="display:flex;gap:6px;flex-wrap:wrap;"></div>
    <button class="btn-primary" id="btnOpenCompare" type="button" style="height:28px;">Сравнить</button>
    <button class="btn-sm tray-clear" id="btnClearCompare" type="button">Очистить</button>
  </div>

  <div class="modal-wrap" id="compareModal" role="dialog" aria-modal="true" aria-label="Сравнение мониторов">
    <div class="modal">
      <div class="modal-head">
        <h3 style="font-size:15px;font-weight:600;">Сравнение выбранных мониторов</h3>
        <button class="close-x" id="btnCloseCompare" type="button" aria-label="Закрыть сравнение">${uiSvg("x", 14, "ico")}</button>
      </div>
      <div class="modal-body" id="compareBody"></div>
    </div>
  </div>
</div>`;
}

export function mountGlobalMonitors(root, { payload, methodology, navigate } = {}) {
  const META = payload?.meta || {};
  const PRESETS =
    Array.isArray(payload?.presets) && payload.presets.length
      ? payload.presets
      : [{ id: "balanced", label: "Универсальный", w: [24, 18, 18, 10, 12, 8, 6, 4] }];
  const SCORE_LABELS = Array.isArray(payload?.score_labels) ? payload.score_labels : [];
  const METH = methodology || payload?.methodology || {};
  const RAW_SRC = Array.isArray(payload?.records) ? payload.records : [];

  // Hydrate into local clones so cached payload.records stay untouched across remounts
  const RAW = RAW_SRC.map((srcRec) => {
    const d = {
      ...srcRec,
      mpn: srcRec.mpn || "",
      ean: srcRec.ean || "",
      psu: srcRec.psu || "",
      hdr: srcRec.hdr || "SDR",
      c4: srcRec.c4 || "—",
      rat: srcRec.rat || 0,
      rev: srcRec.rev || 0,
      pu: srcRec.pu || null,
      pk: srcRec.pk || null,
      rt: srcRec.rt != null ? srcRec.rt : null,
      br: srcRec.br || null,
      usbc: Boolean(srcRec.usbc),
      h21: Boolean(srcRec.h21),
      dp21: Boolean(srcRec.dp21),
      uw: Boolean(srcRec.uw),
      vrr: Boolean(srcRec.vrr),
      s: Array.isArray(srcRec.s) ? srcRec.s : [0, 0, 0, 0, 0, 0, 0, 0],
    };
    d.c1 = d.c1 || `${d.diag}" ${d.res} (${d.ppi} PPI)`;
    d.c2 = d.c2 || `${d.plbl} · ${d.hz} Гц`;
    d.c3 =
      d.c3 ||
      `${d.rt != null ? d.rt + " мс" : "—"} · ${
        d.br ? d.br + " нит" : d.hdr !== "SDR" ? d.hdr : "—"
      }`;
    d.ku = getKaspiUrl(d);
    d.du = getDisplaySpecUrl(d);
    return d;
  });

  const rawIdSet = new Set(RAW.map((d) => d.id));
  root.innerHTML = buildViewMarkup();
  const view = root.querySelector(".view-gm");
  const $ = (id) => view.querySelector("#" + id);

  let disposed = false;
  let rafId = 0;
  let csvTimerId = 0;
  let pendingBlobUrl = "";

  const savedSetupRaw = loadLS(LS_SETUP, {});
  const savedSetup =
    savedSetupRaw && typeof savedSetupRaw === "object" ? savedSetupRaw : {};
  const savedFavRaw = loadLS(LS_FAV, []);
  const savedCmpRaw = loadLS(LS_CMP, []);

  const state = {
    srcFilter: "ALL",
    vizTab: "scatter",
    hmMode: "sz_res",
    preset: PRESETS[0].id,
    weights: [...(PRESETS[0].w || [24, 18, 18, 10, 12, 8, 6, 4])],
    seg: "ALL",
    brand: "ALL",
    sz: "ALL",
    panel: "ALL",
    res: "ALL",
    onlyUw: false,
    hzBand: "ALL",
    psu: "ALL",
    minKzt: null,
    maxKzt: null,
    minUsd: null,
    maxUsd: null,
    usbc: false,
    h21: false,
    vrr: false,
    onlyFav: false,
    search: "",
    xAxis: "hz",
    yAxis: "idx",
    sortBy: "idx_desc",
    page: 1,
    pageSize: 40,
    favorites: new Set(
      (Array.isArray(savedFavRaw) ? savedFavRaw : []).filter((id) =>
        rawIdSet.has(id)
      )
    ),
    compare: (Array.isArray(savedCmpRaw) ? savedCmpRaw : [])
      .filter((id) => rawIdSet.has(id))
      .slice(0, 4),
    myMonKey: MY_MONITORS[savedSetup.myMonKey]
      ? savedSetup.myMonKey
      : "24_fhd_60",
    viewDist: Number(savedSetup.viewDist) || 65,
    showAnchor: savedSetup.showAnchor !== false,
    gpuKey: GPU_PROFILES[savedSetup.gpuKey] ? savedSetup.gpuKey : "none",
  };

  let computed = [];
  let filtered = [];
  let paretoUsd = [];
  let paretoKzt = [];
  let plotted = [];
  let hoverPt = null;

  function saveSetup() {
    saveLS(LS_SETUP, {
      myMonKey: state.myMonKey,
      viewDist: state.viewDist,
      showAnchor: state.showAnchor,
      gpuKey: state.gpuKey,
    });
  }
  function getMyMonComputed() {
    const m = MY_MONITORS[state.myMonKey] || MY_MONITORS["24_fhd_60"];
    const wSum = state.weights.reduce((a, b) => a + b, 0) || 1;
    let sc = 0;
    for (let i = 0; i < 8; i++) sc += (m.s[i] || 0) * (state.weights[i] || 0);
    const g = screenGeom(m.diag, m.w, m.h);
    return {
      ...m,
      idx: Math.round((sc / wSum) * 10) / 10,
      ppi: g.ppi,
      wCm: g.wCm,
      hCm: g.hCm,
      area: g.area,
      retinaCm: g.retinaCm,
    };
  }
  function updateLegendColors() {
    view.querySelectorAll("[data-pcol]").forEach((el) => {
      const k = el.dataset.pcol;
      if (k === "PARETO") el.style.background = getCssVar("--pareto", "#dc2626");
      else if (k === "ANCHOR") el.style.background = getCssVar("--green", "#16a34a");
      else el.style.background = getPanelColor(k);
    });
  }
  function getPreset() {
    return PRESETS.find((p) => p.id === state.preset) || null;
  }
  function matchSource(d, sf = state.srcFilter) {
    if (sf === "ALL") return true;
    if (sf === "global_all") return d.src === "global" || d.src === "both";
    if (sf === "kaspi_all") return d.src === "kaspi" || d.src === "both";
    return d.src === sf;
  }
  function matchPreset(d, pr) {
    if (!pr || !pr.constraints) return true;
    if (!matchesPresetConstraints(d, pr)) return false;
    const c = pr.constraints;
    if (c.min_hz != null && (d.hz || 0) < c.min_hz) return false;
    if (c.max_rt != null && (d.rt == null || d.rt > c.max_rt)) return false;
    if (Array.isArray(c.panel_in) && !c.panel_in.includes(d.panel)) return false;
    if (c.min_ppi != null && (d.ppi || 0) < c.min_ppi) return false;
    if (c.min_w != null && (d.w || 0) < c.min_w) return false;
    if (c.ultrawide != null && Boolean(d.uw) !== Boolean(c.ultrawide)) return false;
    return true;
  }
  function recompute() {
    const wSum = state.weights.reduce((a, b) => a + b, 0) || 1;
    computed = RAW.map((d) => {
      let sc = 0;
      for (let i = 0; i < 8; i++) sc += (d.s[i] || 0) * (state.weights[i] || 0);
      return {
        ...d,
        idx: Math.round((sc / wSum) * 10) / 10,
        par: false,
        par_k: false,
      };
    });
  }

  function renderSourceBar(pr) {
    const counts = { ALL: 0, global_all: 0, kaspi_all: 0, kaspi: 0, both: 0 };
    for (const d of computed) {
      if (!matchPreset(d, pr)) continue;
      counts.ALL++;
      if (d.src === "global" || d.src === "both") counts.global_all++;
      if (d.src === "kaspi" || d.src === "both") counts.kaspi_all++;
      if (d.src === "kaspi") counts.kaspi++;
      if (d.src === "both") counts.both++;
    }
    const pills = [
      ["ALL", "Все источники", ""],
      ["global_all", "Open DB", "sdot-accent"],
      ["kaspi_all", "В наличии в РК", "sdot-green"],
      ["kaspi", "Китай / локальные", "sdot-gold"],
      ["both", "Open DB + Kaspi", "sdot-purple"],
    ];
    const bar = $("sourceBar");
    bar.innerHTML = pills
      .map(
        ([id, lbl, dotCls]) =>
          `<button class="src-btn ${state.srcFilter === id ? "active" : ""}" data-src="${id}" type="button"><span class="sdot ${dotCls}"></span>${lbl}<span class="scnt">${fmtInt(counts[id])}</span></button>`
      )
      .join("");
    bar.querySelectorAll("[data-src]").forEach((btn) =>
      btn.addEventListener("click", () => {
        state.srcFilter = btn.dataset.src;
        state.page = 1;
        if (state.srcFilter === "kaspi_all" || state.srcFilter === "kaspi") {
          state.minUsd = null;
          state.maxUsd = null;
          if (state.xAxis === "pu") {
            state.xAxis = "pk";
            $("selXAxis").value = "pk";
          }
        } else if (state.srcFilter === "global_all") {
          state.minKzt = null;
          state.maxKzt = null;
          $("fMaxKzt").value = "";
          if (state.xAxis === "pk") {
            state.xAxis = "pu";
            $("selXAxis").value = "pu";
          }
        }
        applyAll();
      })
    );
  }

  function matchCommonFilters(d, pr, omit = {}) {
    if (!matchSource(d) || !matchPreset(d, pr)) return false;
    if (state.seg !== "ALL" && d.seg !== state.seg) return false;
    if (state.brand !== "ALL" && d.b !== state.brand) return false;
    if (!omit.sz && state.sz !== "ALL" && d.sz !== state.sz) return false;
    if (!omit.panel && state.panel !== "ALL" && d.panel !== state.panel)
      return false;
    if (!omit.res) {
      if (state.onlyUw && !d.uw) return false;
      if (state.res !== "ALL" && d.res !== state.res) return false;
    }
    if (!omit.hzBand && state.hzBand !== "ALL" && !matchHzBand(d.hz, state.hzBand))
      return false;
    if (state.psu !== "ALL" && d.psu !== state.psu) return false;
    if (!omit.price) {
      if (state.minKzt && (!d.pk || d.pk < state.minKzt)) return false;
      if (state.maxKzt && (!d.pk || d.pk > state.maxKzt)) return false;
      if (state.minUsd && (!d.pu || d.pu < state.minUsd)) return false;
      if (state.maxUsd && (!d.pu || d.pu > state.maxUsd)) return false;
    }
    if (state.usbc && !d.usbc) return false;
    if (state.h21 && !d.h21) return false;
    if (state.vrr && !d.vrr) return false;
    if (state.onlyFav && !state.favorites.has(d.id)) return false;
    const q = state.search.trim().toLowerCase();
    if (q) {
      const hay =
        `${d.n} ${d.b} ${d.mpn} ${d.ean} ${d.plbl} ${d.res} ${d.c4} ${d.seg} ${d.psu}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  }

  function renderActiveChips() {
    const chips = [];
    if (state.onlyUw) chips.push(["uw", "Формат: Ultrawide (21:9 / 32:9)"]);
    if (state.hzBand !== "ALL") chips.push(["hzBand", `Частота: ${state.hzBand} Гц`]);
    if (state.minKzt || state.maxKzt) {
      const lbl =
        state.minKzt && state.maxKzt
          ? `Бюджет: ${fmtShortKzt(state.minKzt)} – ${fmtShortKzt(state.maxKzt)}`
          : state.minKzt
          ? `От ${fmtShortKzt(state.minKzt)}`
          : `До ${fmtShortKzt(state.maxKzt)}`;
      chips.push(["kzt", lbl]);
    }
    if (state.minUsd || state.maxUsd) {
      const lbl =
        state.minUsd && state.maxUsd
          ? `Цена: $${state.minUsd} – $${state.maxUsd}`
          : state.minUsd
          ? `От $${state.minUsd}`
          : `До $${state.maxUsd}`;
      chips.push(["usd", lbl]);
    }
    if (state.gpuKey !== "none") {
      chips.push(["gpu", `Сетап: ${GPU_PROFILES[state.gpuKey].title}`]);
    }

    const el = $("activeChips");
    el.classList.toggle("visible", chips.length > 0);
    el.innerHTML =
      `<span style="font-size:12px;color:var(--muted);font-weight:500;">Активно:</span>` +
      chips
        .map(
          ([k, l]) =>
            `<span class="fchip">${esc(l)}<button data-rmchip="${esc(k)}" type="button" aria-label="Убрать фильтр">${uiSvg("x", 14, "ico")}</button></span>`
        )
        .join("");
    el.querySelectorAll("[data-rmchip]").forEach((b) =>
      b.addEventListener("click", () => {
        const k = b.dataset.rmchip;
        if (k === "uw") state.onlyUw = false;
        if (k === "hzBand") state.hzBand = "ALL";
        if (k === "kzt") {
          state.minKzt = null;
          state.maxKzt = null;
          $("fMaxKzt").value = "";
        }
        if (k === "usd") {
          state.minUsd = null;
          state.maxUsd = null;
        }
        if (k === "gpu") {
          state.gpuKey = "none";
          $("selGpu").value = "none";
          saveSetup();
        }
        state.page = 1;
        applyAll();
      })
    );
  }

  function countSecondaryFilters() {
    let n = 0;
    if (state.brand !== "ALL") n++;
    if (state.sz !== "ALL") n++;
    if (state.panel !== "ALL") n++;
    if (state.res !== "ALL") n++;
    if (state.psu !== "ALL") n++;
    if (state.maxKzt) n++;
    if (state.usbc) n++;
    if (state.h21) n++;
    if (state.vrr) n++;
    if (state.onlyFav) n++;
    return n;
  }

  function applyAll() {
    if (disposed) return;
    recompute();
    const pr = getPreset();
    renderSourceBar(pr);

    const banner = $("constraintBanner");
    if (pr && pr.constraints) {
      banner.style.display = "flex";
      banner.innerHTML = `<span style="display:inline-flex;align-items:center;gap:8px;">${uiSvg("lock", 14, "ico")}<span><strong>Фильтр пресета «${esc(cleanText(pr.label))}»:</strong> ${esc(pr.constraint_note || "")}</span></span>
        <button class="btn-sm" id="btnClearPreset" type="button">Снять фильтр</button>`;
      $("btnClearPreset").addEventListener("click", () => selectPreset("balanced"));
    } else {
      banner.style.display = "none";
    }

    const segCounts = {};
    let totalForView = 0;
    for (const d of computed) {
      if (!matchSource(d) || !matchPreset(d, pr)) continue;
      totalForView++;
      segCounts[d.seg] = (segCounts[d.seg] || 0) + 1;
    }
    if (state.seg !== "ALL" && !(segCounts[state.seg] > 0)) state.seg = "ALL";
    const segList = [
      "ALL",
      ...Object.keys(segCounts).sort((a, b) => segCounts[b] - segCounts[a]),
    ];
    const sBar = $("segBar");
    sBar.innerHTML = segList
      .map((sg) => {
        const lbl = sg === "ALL" ? "Все сегменты" : cleanText(sg);
        const cnt = sg === "ALL" ? totalForView : segCounts[sg];
        return `<button class="seg-tab ${state.seg === sg ? "active" : ""}" data-seg="${esc(sg)}" type="button">${esc(lbl)}<span class="cnt">${cnt}</span></button>`;
      })
      .join("");
    sBar.querySelectorAll("[data-seg]").forEach((btn) =>
      btn.addEventListener("click", () => {
        state.seg = btn.dataset.seg;
        state.page = 1;
        applyAll();
      })
    );

    filtered = computed.filter((d) => matchCommonFilters(d, pr));

    const pricedU = [...filtered]
      .filter((d) => d.pu)
      .sort((a, b) => a.pu - b.pu || b.idx - a.idx);
    paretoUsd = [];
    let mxU = -1;
    for (const d of pricedU) {
      if (d.idx > mxU) {
        d.par = true;
        paretoUsd.push(d);
        mxU = d.idx;
      }
    }

    const pricedK = [...filtered]
      .filter((d) => d.pk)
      .sort((a, b) => a.pk - b.pk || b.idx - a.idx);
    paretoKzt = [];
    let mxK = -1;
    for (const d of pricedK) {
      if (d.idx > mxK) {
        d.par_k = true;
        paretoKzt.push(d);
        mxK = d.idx;
      }
    }

    $("favCnt").textContent = state.favorites.size;
    $("tblCount").textContent = fmtInt(filtered.length);
    const fCnt = countSecondaryFilters();
    const fCntEl = $("filterActiveCnt");
    const fTglBtn = $("btnToggleFilters");
    if (fCntEl) {
      fCntEl.textContent = String(fCnt);
      fCntEl.hidden = fCnt === 0;
    }
    if (fTglBtn) {
      fTglBtn.classList.toggle(
        "accent-active",
        fCnt > 0 || $("filtersRow").classList.contains("filters-open")
      );
    }
    renderActiveChips();
    renderPicks();
    renderActiveViz(pr);
    renderTable();
    renderCompareTray();
  }

  function renderActiveViz(pr = getPreset()) {
    const ax = $("axisControls");
    if (state.vizTab === "scatter") ax.style.removeProperty("display");
    else ax.style.display = "none";
    if (state.vizTab === "scatter") renderChart();
    else if (state.vizTab === "heatmap") renderHeatmap(pr);
    else if (state.vizTab === "ladder") renderLadder(pr);
    else if (state.vizTab === "scale") renderScaleStudio();
  }

  function pickKnee(list, priceKey) {
    if (!list.length) return null;
    if (list.length === 1) return list[0];
    const lps = list.map((d) => Math.log10(d[priceKey]));
    const idxs = list.map((d) => d.idx);
    const minLP = Math.min(...lps);
    const maxLP = Math.max(...lps);
    const minI = Math.min(...idxs);
    const maxI = Math.max(...idxs);
    let best = list[0];
    let bestK = -999;
    list.forEach((d, i) => {
      const np = maxLP > minLP ? (lps[i] - minLP) / (maxLP - minLP) : 0;
      const ni = maxI > minI ? (idxs[i] - minI) / (maxI - minI) : 1;
      const k = ni - 0.72 * np;
      if (k > bestK) {
        bestK = k;
        best = d;
      }
    });
    return best;
  }

  function srcText(d) {
    if (d.src === "both")
      return d.st === "DNS-Shop.kz" ? "Open DB + DNS" : "Open DB + Kaspi";
    if (d.src === "kaspi") return d.st === "DNS-Shop.kz" ? "DNS-Shop" : "Kaspi";
    return "Open DB";
  }
  function srcBadge(d) {
    if (d.src === "both")
      return d.st === "DNS-Shop.kz"
        ? '<span class="tag tag-both"><span class="sdot sdot-green"></span>Open DB + DNS</span>'
        : '<span class="tag tag-both"><span class="sdot sdot-green"></span>Open DB + Kaspi</span>';
    if (d.src === "kaspi")
      return d.st === "DNS-Shop.kz"
        ? '<span class="tag tag-dns"><span class="sdot sdot-dns"></span>DNS-Shop</span>'
        : '<span class="tag tag-kasp"><span class="sdot sdot-gold"></span>Kaspi</span>';
    return '<span class="tag tag-glob"><span class="sdot sdot-accent"></span>Open DB</span>';
  }

  function renderPicks() {
    const bestOverall = [...filtered].sort(
      (a, b) => b.idx - a.idx || (a.pk || 9e8) - (b.pk || 9e8)
    )[0];
    const bestFast = [...filtered].sort(
      (a, b) => b.hz - a.hz || b.idx - a.idx
    )[0];
    const useKztSweet =
      paretoKzt.length > 0 &&
      (state.srcFilter !== "global_all" || state.xAxis === "pk");
    const sweet = useKztSweet
      ? pickKnee(paretoKzt, "pk")
      : pickKnee(paretoUsd, "pu");
    const sweetLbl = useKztSweet
      ? "Баланс цены (Парето ₸)"
      : "Баланс цены (Парето $)";

    function priceTxt(d) {
      if (d.pk) return fmtKzt(d.pk);
      if (d.pu) return fmtUsd(d.pu);
      return esc(d.c2);
    }
    function card(cls, dotCls, lbl, d, empty) {
      if (!d) {
        return `<div class="pick-card static"><div class="pick-tag ${cls}"><span class="sdot ${dotCls}"></span>${lbl}</div><div class="pick-specs">${empty}</div></div>`;
      }
      return `<div class="pick-card" data-open="${esc(d.id)}" tabindex="0" role="button">
        <div class="pick-tag ${cls}"><span class="sdot ${dotCls}"></span>${lbl}</div>
        <div class="pick-title" title="${esc(d.n)}">${esc(d.n)}</div>
        <div class="pick-meta">
          <span class="pick-price">${priceTxt(d)}</span>
          <span class="pick-score">${d.idx.toFixed(1)} / 100</span>
        </div>
        <div class="pick-specs">${esc(d.c1)} · ${esc(d.c2)} · ${esc(srcText(d))}</div>
      </div>`;
    }

    const gCnt = filtered.filter((d) => d.src === "global").length;
    const bCnt = filtered.filter((d) => d.src === "both").length;
    const kCnt = filtered.filter((d) => d.src === "kaspi").length;
    const g = $("picksGrid");
    g.innerHTML =
      card("blue", "sdot-accent", "Лидер индекса", bestOverall, "Нет моделей") +
      card("gold", "sdot-gold", sweetLbl, sweet, "Нет моделей с ценой") +
      card("purple", "sdot-purple", "Макс. частота (Гц)", bestFast, "Нет моделей") +
      `<div class="pick-card static">
        <div class="pick-tag muted"><span class="sdot"></span>Состав выборки</div>
        <div class="pick-meta">
          <div class="pick-price">${fmtInt(filtered.length)} <span style="font-family:var(--font-sans);font-size:12px;color:var(--muted);font-weight:400;">моделей</span></div>
          <div class="pick-score green">РК: ${bCnt + kCnt}</div>
        </div>
        <div class="pick-specs mono">Open DB: ${gCnt} · Совпали: ${bCnt} · Лок.: ${kCnt}</div>
        <div class="pick-specs mono">Парето ₸: ${paretoKzt.length} · Парето $: ${paretoUsd.length}</div>
      </div>`;
    g.querySelectorAll("[data-open]").forEach((el) => {
      el.addEventListener("click", () => openInspector(el.dataset.open));
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openInspector(el.dataset.open);
        }
      });
    });
  }

  function axisVal(d, ax) {
    if (ax === "idx") return d.idx;
    if (ax === "hz") return d.hz || 60;
    if (ax === "diag") return d.diag || 27;
    if (ax === "ppi") return d.ppi || 90;
    if (ax === "br") return d.br || 0;
    if (ax === "pu") return d.pu || 0;
    if (ax === "pk") return d.pk || 0;
    return d.idx;
  }

  function renderChart() {
    if (disposed) return;
    const cv = $("scatterCanvas");
    const r = cv.getBoundingClientRect();
    if (!r.width || !r.height) return;
    const dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(r.width * dpr);
    cv.height = Math.round(r.height * dpr);
    const ctx = cv.getContext("2d");
    if (!ctx) return;
    ctx.scale(dpr, dpr);
    const W = r.width;
    const H = r.height;
    const narrow = W < 520;
    const pad = narrow
      ? { l: 44, r: 12, t: 18, b: 32 }
      : { l: 58, r: 24, t: 20, b: 36 };
    const plotW = W - pad.l - pad.r;
    const plotH = H - pad.t - pad.b;
    ctx.clearRect(0, 0, W, H);

    const cGrid = getCssVar("--chart-grid", "rgba(23,23,23,0.08)");
    const cAxis = getCssVar("--chart-axis", "#737373");
    const cCard = getCssVar("--card", "#ffffff");
    const cLabelBg = getCssVar("--chart-label-bg", "rgba(255,255,255,0.94)");
    const cLabelFg = getCssVar("--chart-label-fg", "#171717");
    const cPareto = getCssVar("--pareto", "#dc2626");
    const cGreen = getCssVar("--green", "#16a34a");
    const cGreenInk = getCssVar("--green-ink", "#15803d");
    const fMono = getCssVar("--font-mono", "ui-monospace, monospace");
    const fSans = getCssVar("--font-sans", "sans-serif");

    const src = filtered.filter((d) => {
      if (state.xAxis === "pu" && !d.pu) return false;
      if (state.xAxis === "pk" && !d.pk) return false;
      if (state.yAxis === "br" && !d.br) return false;
      return true;
    });

    const activePareto = (
      state.xAxis === "pk" ? paretoKzt : state.xAxis === "pu" ? paretoUsd : []
    ).filter((d) => state.yAxis !== "br" || d.br);
    const pLeg = $("paretoLegend");
    if (activePareto.length > 1) {
      pLeg.style.display = "inline-flex";
      pLeg.style.alignItems = "center";
      $("paretoLegendTxt").textContent =
        state.xAxis === "pk"
          ? "Линия Парето (₸ Kaspi)"
          : "Линия Парето ($ USD)";
    } else {
      pLeg.style.display = "none";
    }

    if (!src.length) {
      ctx.fillStyle = cAxis;
      ctx.font = `500 13px ${fSans}`;
      ctx.textAlign = "center";
      ctx.fillText(
        "Нет моделей с заполненными значениями для выбранных осей — смените ось X или источник",
        W / 2,
        H / 2
      );
      plotted = [];
      return;
    }

    const xs = src.map((d) => axisVal(d, state.xAxis));
    const ys = src.map((d) => axisVal(d, state.yAxis));
    const useLogX = state.xAxis === "pu" || state.xAxis === "pk";
    let minX = Math.min(...xs);
    let maxX = Math.max(...xs);
    let minY = Math.min(...ys);
    let maxY = Math.max(...ys);
    if (useLogX) {
      minX = Math.max(state.xAxis === "pk" ? 15000 : 50, minX * 0.88);
      maxX = Math.max(minX * 1.15, maxX * 1.12);
    } else {
      const sx = Math.max(5, maxX - minX);
      minX = Math.max(0, minX - sx * 0.06);
      maxX = maxX + sx * 0.06;
    }
    const sy = Math.max(5, maxY - minY);
    minY = Math.max(0, minY - sy * 0.08);
    maxY = Math.min(state.yAxis === "idx" ? 102 : 1e9, maxY + sy * 0.08);

    const xS = (v) =>
      useLogX
        ? pad.l +
          ((Math.log10(v) - Math.log10(minX)) /
            Math.max(0.01, Math.log10(maxX) - Math.log10(minX))) *
            plotW
        : pad.l + ((v - minX) / Math.max(0.01, maxX - minX)) * plotW;
    const yS = (v) =>
      pad.t + plotH - ((v - minY) / Math.max(0.01, maxY - minY)) * plotH;

    ctx.strokeStyle = cGrid;
    ctx.lineWidth = 1;
    ctx.fillStyle = cAxis;
    ctx.font = `400 ${narrow ? 10.5 : 11.5}px ${fMono}`;
    ctx.textAlign = "right";
    const yTicks = narrow ? 4 : 5;
    for (let i = 0; i <= yTicks; i++) {
      const v = minY + (maxY - minY) * (i / yTicks);
      const py = yS(v);
      ctx.beginPath();
      ctx.moveTo(pad.l, py);
      ctx.lineTo(W - pad.r, py);
      ctx.stroke();
      ctx.fillText(Math.round(v), pad.l - 6, py + 4);
    }
    ctx.textAlign = "center";
    const xTicks = narrow ? 3 : 5;
    for (let i = 0; i <= xTicks; i++) {
      const v = useLogX
        ? minX * Math.pow(maxX / minX, i / xTicks)
        : minX + (maxX - minX) * (i / xTicks);
      const px = xS(v);
      ctx.beginPath();
      ctx.moveTo(px, pad.t);
      ctx.lineTo(px, H - pad.b);
      ctx.stroke();
      let xLbl = Math.round(v).toString();
      if (state.xAxis === "pu") xLbl = "$" + Math.round(v);
      else if (state.xAxis === "pk")
        xLbl =
          v >= 1000000
            ? (v / 1000000).toFixed(1) + "M ₸"
            : Math.round(v / 1000) + "k ₸";
      else if (state.xAxis === "diag") xLbl = v.toFixed(0) + '"';
      ctx.fillText(xLbl, px, H - pad.b + 17);
    }

    plotted = [];
    const dark = isDark();
    for (const d of src) {
      const px = xS(axisVal(d, state.xAxis));
      const py = yS(axisVal(d, state.yAxis));
      const col = getPanelColor(d.panel);
      const isParPt =
        (state.xAxis === "pk" && d.par_k) || (state.xAxis === "pu" && d.par);
      plotted.push({ x: px, y: py, d });
      ctx.beginPath();
      ctx.arc(px, py, isParPt ? 5.2 : 3.4, 0, Math.PI * 2);
      ctx.fillStyle = isParPt ? col : col + (dark ? "99" : "77");
      ctx.fill();
      if (isParPt) {
        ctx.strokeStyle = cCard;
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }
    }

    if (activePareto.length > 1) {
      ctx.save();
      if (state.yAxis !== "idx") ctx.setLineDash([5, 4]);
      ctx.beginPath();
      activePareto.forEach((d, i) => {
        const px = xS(axisVal(d, state.xAxis));
        const py = yS(axisVal(d, state.yAxis));
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.strokeStyle = cPareto;
      ctx.globalAlpha = state.yAxis === "idx" ? 0.92 : 0.6;
      ctx.lineWidth = state.yAxis === "idx" ? 2 : 1.5;
      ctx.stroke();
      ctx.restore();
    }

    const myLeg = $("myAnchorLegend");
    let drewMyAnchor = false;
    if (state.showAnchor && state.yAxis !== "br") {
      const my = getMyMonComputed();
      const myYVal =
        state.yAxis === "idx" ? my.idx : state.yAxis === "hz" ? my.hz : my.ppi;
      if (myYVal >= minY && myYVal <= maxY) {
        const py = yS(myYVal);
        if (state.xAxis === "pk" || state.xAxis === "pu") {
          drewMyAnchor = true;
          ctx.save();
          ctx.setLineDash([6, 4]);
          ctx.strokeStyle = cGreen;
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.moveTo(pad.l, py);
          ctx.lineTo(W - pad.r, py);
          ctx.stroke();
          ctx.setLineDash([]);
          const lbl = narrow
            ? `Мой: ${myYVal}`
            : `Ваш монитор (${my.label}: ${myYVal})`;
          ctx.font = `500 ${narrow ? 10.5 : 11.5}px ${fSans}`;
          const tw = ctx.measureText(lbl).width;
          const bx = Math.min(
            Math.max(pad.l + 4, pad.l + 8),
            Math.max(pad.l + 4, W - pad.r - tw - 10)
          );
          const by = Math.max(pad.t + 4, py - 22);
          ctx.fillStyle = cLabelBg;
          ctx.fillRect(bx - 4, by, tw + 10, 18);
          ctx.fillStyle = cGreenInk;
          ctx.textAlign = "left";
          ctx.fillText(lbl, bx + 1, by + 13);
          ctx.restore();
        } else {
          const myXVal =
            state.xAxis === "hz"
              ? my.hz
              : state.xAxis === "diag"
              ? my.diag
              : my.ppi;
          if (myXVal >= minX && myXVal <= maxX) {
            drewMyAnchor = true;
            const px = xS(myXVal);
            ctx.save();
            ctx.beginPath();
            ctx.arc(px, py, 6.5, 0, Math.PI * 2);
            ctx.fillStyle = cGreen;
            ctx.fill();
            ctx.strokeStyle = cCard;
            ctx.lineWidth = 2;
            ctx.stroke();
            const lbl = `Мой (${myYVal})`;
            ctx.font = `500 ${narrow ? 10.5 : 11.5}px ${fSans}`;
            const tw = ctx.measureText(lbl).width;
            const alignRight = px > W - 140;
            const lx = Math.min(
              Math.max(pad.l + 4, alignRight ? px - 12 - tw : px + 10),
              Math.max(pad.l + 4, W - pad.r - tw - 4)
            );
            ctx.fillStyle = cLabelBg;
            ctx.fillRect(lx - 3, py - 9, tw + 6, 18);
            ctx.fillStyle = cLabelFg;
            ctx.textAlign = "left";
            ctx.fillText(lbl, lx, py + 4);
            ctx.restore();
          }
        }
      }
    }
    myLeg.style.display = drewMyAnchor ? "inline-flex" : "none";
    if (drewMyAnchor) myLeg.style.alignItems = "center";
  }

  function renderHeatmap(pr = getPreset()) {
    const box = $("heatmapBox");
    const isSzRes = state.hmMode === "sz_res";
    $("btnHmSizeRes").classList.toggle("active", isSzRes);
    $("btnHmPanelHz").classList.toggle("active", !isSzRes);

    const base = computed.filter((d) =>
      matchCommonFilters(
        d,
        pr,
        isSzRes ? { sz: true, res: true } : { panel: true, hzBand: true }
      )
    );
    const rows = isSzRes
      ? ['≤22"', '24–25"', '27–29"', '31–32"', '34"+']
      : ["QD-OLED", "OLED", "Mini-LED", "Fast/Nano IPS", "IPS", "VA", "TN", "Другое"];
    const cols = isSzRes
      ? ["FHD 1080p", "QHD 1440p", "Ultrawide", "4K UHD", "5K / 6K+"]
      : ["60-100", "120-180", "200-300", "360+"];
    const colLabels = isSzRes
      ? ["Full HD (1080p)", "QHD 1440p", "Ultrawide", "4K UHD", "5K / 6K+"]
      : ["60–100 Гц", "120–180 Гц", "200–300 Гц", "360+ Гц"];
    const preferKzt = state.srcFilter !== "global_all";
    const dark = isDark();

    const grid = {};
    for (const d of base) {
      const rk = isSzRes ? d.sz : d.panel;
      const ck = isSzRes
        ? heatmapResBucket(d)
        : d.hz <= 110
        ? "60-100"
        : d.hz <= 190
        ? "120-180"
        : d.hz <= 320
        ? "200-300"
        : "360+";
      const k = rk + "||" + ck;
      if (!grid[k])
        grid[k] = {
          cnt: 0,
          minKzt: Infinity,
          minUsd: Infinity,
          maxIdx: 0,
          sumIdx: 0,
        };
      const g = grid[k];
      g.cnt++;
      g.sumIdx += d.idx;
      if (d.idx > g.maxIdx) g.maxIdx = d.idx;
      if (d.pk && d.pk < g.minKzt) g.minKzt = d.pk;
      if (d.pu && d.pu < g.minUsd) g.minUsd = d.pu;
    }

    let html = `<table class="hm-tbl"><thead><tr><th class="hm-row-lbl">${
      isSzRes ? "Диагональ / разр." : "Матрица / Гц"
    }</th>${colLabels.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>`;
    for (const r of rows) {
      html += `<tr><th class="hm-row-lbl">${esc(r)}</th>`;
      for (const c of cols) {
        const g = grid[r + "||" + c];
        const isAct = isSzRes
          ? state.sz === r &&
            (c === "Ultrawide"
              ? state.onlyUw
              : !state.onlyUw && state.res === c)
          : state.panel === r && state.hzBand === c;
        if (!g) {
          html += `<td class="hm-cell empty">—</td>`;
        } else {
          const avg = g.sumIdx / g.cnt;
          const norm = Math.max(0, Math.min(1, (avg - 42) / 48));
          let bg;
          if (norm > 0.72) {
            const a = (
              dark
                ? 0.16 + (norm - 0.72) * 0.6
                : 0.08 + (norm - 0.72) * 0.42
            ).toFixed(2);
            bg = dark ? `rgba(167,139,250,${a})` : `rgba(109,40,217,${a})`;
          } else {
            const a = (dark ? 0.06 + norm * 0.28 : 0.04 + norm * 0.2).toFixed(2);
            bg = dark ? `rgba(96,165,250,${a})` : `rgba(29,78,216,${a})`;
          }
          const priceStr =
            preferKzt && g.minKzt < Infinity
              ? `от ${fmtShortKzt(g.minKzt)}`
              : g.minUsd < Infinity
              ? `от $${g.minUsd}`
              : g.minKzt < Infinity
              ? `от ${fmtShortKzt(g.minKzt)}`
              : `макс ${g.maxIdx.toFixed(0)}`;
          html += `<td class="hm-cell ${isAct ? "active" : ""}" style="background:${bg};" data-hmr="${esc(r)}" data-hmc="${esc(c)}">
            <div class="hm-price">${esc(priceStr)}</div>
            <div class="hm-meta">${g.cnt} мод. · до ${g.maxIdx.toFixed(1)}</div>
          </td>`;
        }
      }
      html += "</tr>";
    }
    html += "</tbody></table>";
    box.innerHTML = html;

    box.querySelectorAll("[data-hmr]").forEach((td) =>
      td.addEventListener("click", () => {
        const r = td.dataset.hmr;
        const c = td.dataset.hmc;
        if (isSzRes) {
          const same =
            state.sz === r &&
            (c === "Ultrawide"
              ? state.onlyUw
              : !state.onlyUw && state.res === c);
          state.sz = same ? "ALL" : r;
          if (same) {
            state.res = "ALL";
            state.onlyUw = false;
          } else if (c === "Ultrawide") {
            state.res = "ALL";
            state.onlyUw = true;
          } else {
            state.res = c;
            state.onlyUw = false;
          }
          $("selSize").value = state.sz;
          $("selRes").value = state.res;
        } else {
          const same = state.panel === r && state.hzBand === c;
          state.panel = same ? "ALL" : r;
          state.hzBand = same ? "ALL" : c;
          $("selPanel").value = state.panel;
        }
        state.page = 1;
        applyAll();
      })
    );
  }

  function renderLadder(pr = getPreset()) {
    const base = computed.filter((d) =>
      matchCommonFilters(d, pr, { price: true })
    );
    const hasKzt = base.some((d) => d.pk) && state.srcFilter !== "global_all";
    const tiers = hasKzt
      ? [
          { min: 0, max: 54999, lbl: "До 55k ₸" },
          { min: 55000, max: 94999, lbl: "55–95k ₸" },
          { min: 95000, max: 159999, lbl: "95–160k ₸" },
          { min: 160000, max: 244999, lbl: "160–245k ₸" },
          { min: 245000, max: 399999, lbl: "245–400k ₸" },
          { min: 400000, max: 649999, lbl: "400–650k ₸" },
          { min: 650000, max: 99999999, lbl: "650k+ ₸" },
        ]
      : [
          { min: 0, max: 179, lbl: "До $180" },
          { min: 180, max: 299, lbl: "$180–300" },
          { min: 300, max: 499, lbl: "$300–500" },
          { min: 500, max: 799, lbl: "$500–800" },
          { min: 800, max: 1199, lbl: "$800–1200" },
          { min: 1200, max: 999999, lbl: "$1200+" },
        ];
    $("ladderTitle").textContent = hasKzt
      ? "Лестница апгрейда (Kaspi ₸): за что вы доплачиваете на каждом шаге"
      : "Лестница апгрейда (ориентир $ USD): технологические пороги мировой базы";

    let prevIdx = null;
    const prevPanels = new Set();
    const cards = [];
    for (const t of tiers) {
      const items = base
        .filter((d) => {
          const p = hasKzt ? d.pk : d.pu;
          return p && p >= t.min && p <= t.max;
        })
        .sort(
          (a, b) =>
            b.idx - a.idx ||
            (hasKzt ? a.pk : a.pu) - (hasKzt ? b.pk : b.pu)
        );
      if (!items.length) continue;
      const champ = items[0];
      const hasOled = items.some(
        (d) => d.panel === "QD-OLED" || d.panel === "OLED"
      );
      const hasMini = items.some((d) => d.panel === "Mini-LED");
      const has4k = items.some((d) => d.w >= 3840);
      const hasQhd = items.some((d) => d.w >= 2560);
      const maxHz = Math.max(...items.map((d) => d.hz));

      const newTechs = [];
      if (hasOled && !prevPanels.has("OLED")) {
        newTechs.push("Вход в OLED");
        prevPanels.add("OLED");
      }
      if (hasMini && !prevPanels.has("Mini-LED")) {
        newTechs.push("Вход в Mini-LED");
        prevPanels.add("Mini-LED");
      }
      if (has4k && !prevPanels.has("4K")) {
        newTechs.push("Вход в 4K");
        prevPanels.add("4K");
      }
      if (hasQhd && !prevPanels.has("QHD")) {
        newTechs.push("Вход в QHD");
        prevPanels.add("QHD");
      }
      const isLeap = newTechs.some(
        (x) => x.includes("OLED") || x.includes("Mini-LED")
      );
      const dIdx = prevIdx !== null ? champ.idx - prevIdx : null;
      prevIdx = Math.max(prevIdx || 0, champ.idx);

      const isActiveTier = hasKzt
        ? state.minKzt === (t.min || null) &&
          state.maxKzt === (t.max < 9e7 ? t.max : null)
        : state.minUsd === (t.min || null) &&
          state.maxUsd === (t.max < 9e5 ? t.max : null);

      const deltaHtml =
        dIdx === null
          ? `<span class="mono" style="color:var(--muted);font-size:12px;">база</span>`
          : dIdx > 0
          ? `<span class="rung-delta">+${dIdx.toFixed(1)} балла</span>`
          : `<span class="mono" style="color:var(--muted);font-size:12px;">${dIdx.toFixed(1)} б.</span>`;

      const pStr = hasKzt ? fmtKzt(champ.pk) : fmtUsd(champ.pu);
      cards.push(`<div class="rung-card ${isLeap ? "leap" : ""} ${isActiveTier ? "tier-active" : ""}">
        <div class="rung-range">
          <span>${esc(t.lbl)}</span>
          <span class="tag" style="background:var(--card);border-color:var(--border);color:var(--muted);font-family:var(--font-mono);">${items.length} мод.</span>
        </div>
        ${
          newTechs.length
            ? `<div style="display:flex;gap:4px;flex-wrap:wrap;">${newTechs
                .map(
                  (x) =>
                    `<span class="tag ${
                      x.includes("OLED") || x.includes("Mini-LED")
                        ? "tag-oled"
                        : "tag-ips"
                    }">${x}</span>`
                )
                .join("")}</div>`
            : ""
        }
        <div class="rung-bar-bg"><div class="rung-bar-fill" style="width:${Math.min(100, champ.idx)}%;"></div></div>
        <div style="display:flex;justify-content:space-between;align-items:baseline;font-size:12px;">
          <span class="mono" style="font-weight:500;">Индекс ${champ.idx.toFixed(1)}</span>
          ${deltaHtml}
        </div>
        <div class="rung-champ" data-open="${esc(champ.id)}" title="${esc(champ.n)}">${esc(champ.n)}</div>
        <div class="rung-techs">${esc(pStr)} · ${esc(champ.c1)} · до ${maxHz} Гц</div>
        <button class="btn-sm" style="margin-top:auto;justify-content:center;" type="button" data-tiermin="${t.min}" data-tiermax="${t.max}" data-iskzt="${hasKzt ? 1 : 0}">
          ${isActiveTier ? "Показан диапазон" : "Показать диапазон"}
        </button>
      </div>`);
    }
    const box = $("ladderBox");
    box.innerHTML =
      cards.join("") ||
      `<div style="color:var(--muted);font-size:12.5px;padding:12px;">Нет моделей с ценами для построения лестницы — выберите другой источник или снимите часть фильтров</div>`;
    box.querySelectorAll("[data-open]").forEach((el) =>
      el.addEventListener("click", () => openInspector(el.dataset.open))
    );
    box.querySelectorAll("[data-tiermin]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const mn = Number(btn.dataset.tiermin) || null;
        const rawMx = Number(btn.dataset.tiermax);
        const isK = btn.dataset.iskzt === "1";
        const mx = rawMx < (isK ? 9e7 : 9e5) ? rawMx : null;
        if (isK) {
          const same = state.minKzt === mn && state.maxKzt === mx;
          state.minUsd = null;
          state.maxUsd = null;
          state.minKzt = same ? null : mn;
          state.maxKzt = same ? null : mx;
          $("fMaxKzt").value = state.maxKzt || "";
        } else {
          const same = state.minUsd === mn && state.maxUsd === mx;
          state.minKzt = null;
          state.maxKzt = null;
          $("fMaxKzt").value = "";
          state.minUsd = same ? null : mn;
          state.maxUsd = same ? null : mx;
        }
        state.page = 1;
        applyAll();
      })
    );
  }

  function buildScaleSVG(items, myMon, widthPx = 680, heightPx = 240) {
    const cmpColors = getCmpColors();
    const cGreen = getCssVar("--green", "#16a34a");
    const cAxis = getCssVar("--chart-axis", "#737373");
    const cGrid = getCssVar("--chart-grid", "rgba(23,23,23,0.12)");
    const cText = getCssVar("--text", "#171717");
    const fMono = getCssVar("--font-mono", "ui-monospace, monospace");
    const fSans = getCssVar("--font-sans", "sans-serif");

    const all = [];
    if (myMon) {
      all.push({
        label: `Мой (${myMon.diag}")`,
        wCm: myMon.wCm,
        hCm: myMon.hCm,
        col: cGreen,
        mine: true,
      });
    }
    items.forEach((d, idx) => {
      const g = screenGeom(d.diag, d.w, d.h);
      const bShort = String(d.b || "").slice(0, widthPx < 560 ? 10 : 12);
      all.push({
        label: `${d.diag}" ${bShort}`,
        wCm: g.wCm,
        hCm: g.hCm,
        col: cmpColors[idx % cmpColors.length],
        mine: false,
      });
    });

    const cols = all.length > 1 ? 2 : 1;
    const rows = Math.ceil(all.length / cols);
    const rowH = 19;
    const stripH = rows * rowH + 14;
    const totalH = Math.max(heightPx, stripH + 150 + 36);
    const padL = 20;
    const padR = 20;
    const padB = 34;
    const plotTop = stripH + 6;
    const maxW = Math.max(60, ...all.map((x) => x.wCm));
    const maxH = Math.max(35, ...all.map((x) => x.hCm));
    const scale = Math.min(
      (widthPx - padL - padR) / maxW,
      (totalH - plotTop - padB) / maxH
    );
    const baseY = totalH - padB;

    const colW = (widthPx - padL - padR) / cols;
    let legend = "";
    all.forEach((s, i) => {
      const colIdx = i % cols;
      const rowIdx = Math.floor(i / cols);
      const lx = padL + colIdx * colW;
      const ly = 14 + rowIdx * rowH;
      const dimTxt = `${s.wCm.toFixed(0)}×${s.hCm.toFixed(0)} см`;
      const swatch = s.mine
        ? `<line x1="${lx.toFixed(1)}" y1="${(ly - 4).toFixed(1)}" x2="${(lx + 14).toFixed(1)}" y2="${(ly - 4).toFixed(1)}" stroke="${s.col}" stroke-width="2.2" stroke-dasharray="4,2.5" />`
        : `<rect x="${lx.toFixed(1)}" y="${(ly - 8).toFixed(1)}" width="12" height="8" rx="2" fill="${s.col}" fill-opacity="0.22" stroke="${s.col}" stroke-width="1.6" />`;
      legend += `${swatch}<text x="${(lx + 18).toFixed(1)}" y="${ly.toFixed(1)}" fill="${cText}" font-size="${widthPx < 560 ? 10.5 : 11.5}" font-weight="500" font-family="${esc(fSans)}">${esc(s.label)} <tspan fill="${cAxis}" font-family="${esc(fMono)}">${dimTxt}</tspan></text>`;
    });
    legend += `<line x1="${padL}" y1="${(stripH - 2).toFixed(1)}" x2="${widthPx - padR}" y2="${(stripH - 2).toFixed(1)}" stroke="${cGrid}" stroke-width="1" />`;

    const sorted = [...all].sort((a, b) => b.wCm * b.hCm - a.wCm * a.hCm);
    let rects = "";
    sorted.forEach((s) => {
      const rw = s.wCm * scale;
      const rh = s.hCm * scale;
      const x = padL;
      const y = baseY - rh;
      rects += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${rw.toFixed(1)}" height="${rh.toFixed(1)}" rx="4"
        fill="${s.col}" fill-opacity="${s.mine ? "0.10" : "0.08"}" stroke="${s.col}" stroke-width="${s.mine ? "2.2" : "1.9"}"
        ${s.mine ? 'stroke-dasharray="6,4"' : ""} />`;
    });

    let ruler = `<line x1="${padL}" y1="${baseY + 12}" x2="${(padL + maxW * scale).toFixed(1)}" y2="${baseY + 12}" stroke="${cGrid}" stroke-width="1.5" />`;
    const step = maxW > 95 ? 20 : 10;
    for (let cm = 0; cm <= Math.ceil(maxW / step) * step; cm += step) {
      if (cm > maxW + 4) break;
      const tx = padL + cm * scale;
      ruler += `<line x1="${tx.toFixed(1)}" y1="${baseY + 8}" x2="${tx.toFixed(1)}" y2="${baseY + 16}" stroke="${cAxis}" stroke-width="1" />`;
      ruler += `<text x="${tx.toFixed(1)}" y="${baseY + 28}" text-anchor="middle" fill="${cAxis}" font-size="11" font-family="${esc(fMono)}">${cm} см</text>`;
    }

    return `<svg viewBox="0 0 ${widthPx} ${totalH}" style="width:100%;height:auto;max-height:${totalH}px;display:block;">${legend}${rects}${ruler}</svg>`;
  }

  function renderScaleStudio() {
    const my = getMyMonComputed();
    const dist = state.viewDist;
    const gpu = GPU_PROFILES[state.gpuKey] || GPU_PROFILES.none;
    const cmpColors = getCmpColors();
    $("distValLbl").textContent = dist + " см";
    $("gpuAdvice").textContent = gpu.advice;
    $("btnApplyGpu").style.display = gpu.apply ? "inline-flex" : "none";

    let targets = state.compare
      .map((id) => computed.find((x) => x.id === id))
      .filter(Boolean);
    let modeTxt = "Сравниваются ваш монитор и выбранные для сравнения";
    if (!targets.length) {
      modeTxt =
        "Сравниваются ваш монитор и 3 типовых кандидата из текущей выборки";
      const seenSz = new Set();
      for (const d of [...filtered].sort((a, b) => b.idx - a.idx)) {
        const k = `${Math.round(d.diag)}_${d.uw ? "uw" : "16"}`;
        if (!seenSz.has(k)) {
          seenSz.add(k);
          targets.push(d);
        }
        if (targets.length >= 3) break;
      }
    }
    $("scaleSubtitle").textContent = modeTxt;
    $("scaleSvgWrap").innerHTML = buildScaleSVG(targets, my, 700, 220);

    const myRet =
      dist >= my.retinaCm
        ? "Retina"
        : `пиксели видны ближе ${my.retinaCm} см`;
    let cards = `<div class="sc-item mine">
      <div style="font-weight:600;color:var(--green-ink);">Мой текущий: ${esc(my.label)}</div>
      <div class="mono" style="color:var(--green-ink);margin-top:2px;font-size:12px;">${my.wCm.toFixed(1)} × ${my.hCm.toFixed(1)} см · ${my.ppi} PPI · ${my.idx.toFixed(1)}</div>
      <div style="font-size:12px;margin-top:2px;color:var(--text-2);">На ${dist} см: ${myRet}</div>
    </div>`;

    targets.forEach((d, idx) => {
      const g = screenGeom(d.diag, d.w, d.h);
      const col = cmpColors[idx % cmpColors.length];
      const dArea = Math.round((g.area / my.area - 1) * 100);
      const dPpi = Math.round((g.ppi / my.ppi - 1) * 100);
      const hzMul = (d.hz / my.hz).toFixed(1);
      const retTxt =
        dist >= g.retinaCm
          ? `<span style="color:var(--green-ink);font-weight:500;">Retina с ${g.retinaCm} см</span>`
          : dist >= g.retinaCm * 0.78
          ? `<span style="color:var(--gold);font-weight:500;">Комфортно (Retina с ${g.retinaCm} см)</span>`
          : `<span style="color:var(--pareto);font-weight:500;">Крупный пиксель (Retina от ${g.retinaCm} см)</span>`;
      const gpuFit = gpu.fit(d);
      const gpuTag =
        gpuFit === true
          ? ` · <span style="color:var(--green-ink);font-weight:500;">Подходит GPU</span>`
          : gpuFit === false
          ? ` · <span style="color:var(--gold);">Проверьте GPU</span>`
          : "";
      cards += `<div class="sc-item" style="border-left-color:${col};" data-open="${esc(d.id)}" tabindex="0" role="button">
        <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(d.n)}">${esc(d.n)}</div>
        <div class="mono" style="color:var(--muted);margin-top:2px;font-size:12px;">${g.wCm.toFixed(1)} × ${g.hCm.toFixed(1)} см · ${fmtInt(Number(d.ppi) || 0)} PPI · ${fmtInt(Number(d.hz) || 0)} Гц · ${d.idx.toFixed(1)}</div>
        <div class="mono" style="margin-top:2px;font-weight:500;color:var(--text);font-size:12px;">
          ${dArea >= 0 ? "+" : ""}${dArea}% площади · ${dPpi >= 0 ? "+" : ""}${dPpi}% PPI · ×${hzMul} Гц
        </div>
        <div style="font-size:12px;margin-top:2px;">${retTxt}${gpuTag}</div>
      </div>`;
    });
    const scBox = $("scaleCards");
    scBox.innerHTML = cards;
    scBox.querySelectorAll("[data-open]").forEach((el) => {
      el.addEventListener("click", () => openInspector(el.dataset.open));
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openInspector(el.dataset.open);
        }
      });
    });
  }

  function buildRadarSVG(seriesList, w = 440, h = 260) {
    const cGrid = getCssVar("--chart-grid", "rgba(23,23,23,0.10)");
    const cAxis = getCssVar("--chart-axis", "#737373");
    const cText = getCssVar("--text-2", "#525252");
    const cCard = getCssVar("--card", "#ffffff");
    const fSans = getCssVar("--font-sans", "sans-serif");

    const padX = 112;
    const padY = 38;
    const cx = w / 2;
    const cy = h / 2;
    const R = Math.max(48, Math.min((w - padX * 2) / 2, (h - padY * 2) / 2));
    const N = 8;
    const pt = (i, frac) => {
      const a = (i * 2 * Math.PI) / N - Math.PI / 2;
      return [cx + R * frac * Math.cos(a), cy + R * frac * Math.sin(a)];
    };

    let svg = `<svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;max-width:${w}px;display:block;margin:0 auto;">`;
    [0.25, 0.5, 0.75, 1.0].forEach((fr) => {
      const pts = Array.from({ length: N }, (_, i) =>
        pt(i, fr)
          .map((v) => v.toFixed(1))
          .join(",")
      ).join(" ");
      svg += `<polygon points="${pts}" fill="none" stroke="${
        fr === 1 ? cAxis : cGrid
      }" stroke-opacity="${fr === 1 ? "0.45" : "1"}" stroke-width="1" />`;
    });
    for (let i = 0; i < N; i++) {
      const a = (i * 2 * Math.PI) / N - Math.PI / 2;
      const cosA = Math.cos(a);
      const sinA = Math.sin(a);
      const [x2, y2] = pt(i, 1.0);
      svg += `<line x1="${cx}" y1="${cy}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="${cGrid}" stroke-width="1" />`;
      let lx;
      let ly;
      let anchor;
      if (Math.abs(cosA) < 0.15) {
        anchor = "middle";
        lx = cx;
        ly = sinA < 0 ? y2 - 12 : y2 + 20;
      } else if (cosA > 0) {
        anchor = "start";
        lx = x2 + 12;
        ly = y2 + (sinA > 0.3 ? 8 : sinA < -0.3 ? -2 : 4);
      } else {
        anchor = "end";
        lx = x2 - 12;
        ly = y2 + (sinA > 0.3 ? 8 : sinA < -0.3 ? -2 : 4);
      }
      svg += `<text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="${anchor}" fill="${cText}" font-size="${
        w < 430 ? 11 : 12
      }" font-weight="500" font-family="${esc(fSans)}">${esc(RADAR_SHORT[i])}</text>`;
    }
    seriesList.forEach((ser) => {
      const coords = ser.scores.map((v, i) =>
        pt(i, Math.max(0.05, Math.min(1, (v || 0) / 100)))
      );
      const pts = coords
        .map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`)
        .join(" ");
      svg += `<polygon points="${pts}" fill="${ser.color}" fill-opacity="${
        ser.dashed ? "0.06" : "0.16"
      }" stroke="${ser.color}" stroke-width="${
        ser.dashed ? "1.6" : "2"
      }" ${ser.dashed ? 'stroke-dasharray="4,3"' : ""} />`;
      if (!ser.dashed) {
        coords.forEach(([x, y]) => {
          svg += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="2.6" fill="${ser.color}" stroke="${cCard}" stroke-width="1" />`;
        });
      }
    });
    svg += "</svg>";
    return svg;
  }

  function getSorted() {
    const arr = [...filtered];
    if (state.sortBy === "pk_asc")
      arr.sort((a, b) => (a.pk || 99999999) - (b.pk || 99999999) || b.idx - a.idx);
    else if (state.sortBy === "pu_asc")
      arr.sort((a, b) => (a.pu || 999999) - (b.pu || 999999) || b.idx - a.idx);
    else if (state.sortBy === "hz_desc")
      arr.sort((a, b) => b.hz - a.hz || b.idx - a.idx);
    else if (state.sortBy === "ppi_desc")
      arr.sort((a, b) => b.ppi - a.ppi || b.idx - a.idx);
    else if (state.sortBy === "br_desc")
      arr.sort((a, b) => (b.br || 0) - (a.br || 0) || b.idx - a.idx);
    else
      arr.sort((a, b) => b.idx - a.idx || (a.pk || 99999999) - (b.pk || 99999999));
    return arr;
  }

  function panelBadge(d) {
    const cls =
      d.panel === "QD-OLED" || d.panel === "OLED"
        ? "tag-oled"
        : d.panel === "Mini-LED"
        ? "tag-mini"
        : d.panel.includes("IPS")
        ? "tag-ips"
        : d.panel === "VA"
        ? "tag-va"
        : "tag-tn";
    return `<span class="tag ${cls}">${esc(d.plbl)}</span>`;
  }

  function renderTable() {
    const sorted = getSorted();
    const pages = Math.max(1, Math.ceil(sorted.length / state.pageSize));
    if (state.page > pages) state.page = pages;
    const slice = sorted.slice(
      (state.page - 1) * state.pageSize,
      state.page * state.pageSize
    );
    const tbody = $("tblBody");

    tbody.innerHTML =
      slice
        .map((d) => {
          const isFav = state.favorites.has(d.id);
          const isCmp = state.compare.includes(d.id);
          const psuTag = d.psu
            ? d.psu === "Встроенный"
              ? " · встр. БП"
              : " · внеш. БП"
            : "";
          const isDns = d.st === "DNS-Shop.kz";
          const revCnt = Number(d.rev) || 0;
          const hzVal = Number(d.hz) || 0;
          const kaspiCell = d.pk
            ? `<a class="btn-sm ${isDns ? "dns-btn" : "kzt-btn"}" href="${esc(safeUrl(d.ku))}" target="_blank" rel="noopener" data-stop="1" title="${isDns ? "Открыть на DNS-Shop.kz" : "Открыть на Kaspi.kz"}"><span class="sdot ${isDns ? "sdot-dns" : "sdot-green"}"></span>${isDns ? "DNS · " : ""}${fmtKzt(d.pk)}</a>${
                revCnt > 0
                  ? `<div class="mono" style="font-size:12px;color:var(--muted);margin-top:2px;">${(Number(d.rat) || 0).toFixed(1)} (${fmtInt(revCnt)})</div>`
                  : ""
              }`
            : `<a class="btn-sm" href="${esc(safeUrl(d.ku))}" target="_blank" rel="noopener" data-stop="1" title="Найти на Kaspi.kz">${uiSvg("search", 14, "ico")}Найти</a>`;
          const mPriceTxt = d.pk
            ? fmtKzt(d.pk)
            : d.pu
            ? fmtUsd(d.pu)
            : "—";
          return `<tr data-row="${esc(d.id)}">
            <td class="col-fav"><button class="btn-sm icon-btn ${isFav ? "fav-on" : ""}" data-fav="${esc(d.id)}" type="button" aria-label="В избранное">${isFav ? LOCAL_ICONS.starFill : uiSvg("star", 14, "ico")}</button></td>
            <td class="col-cmp"><button class="btn-sm icon-btn ${isCmp ? "cmp-on" : ""}" data-cmp="${esc(d.id)}" type="button" aria-label="К сравнению">${uiSvg("scale", 14, "ico")}</button></td>
            <td class="col-model">
              <div class="m-title" style="font-weight:600;color:var(--text);">${esc(d.n)} ${
            d.par_k
              ? '<span class="tag tag-par">Парето ₸</span>'
              : d.par
              ? '<span class="tag tag-par">Парето $</span>'
              : ""
          }</div>
              <div class="m-sub" style="font-size:12px;color:var(--muted);display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:2px;">
                ${srcBadge(d)}<span>${esc(d.b)}${d.mpn ? " · " + esc(d.mpn) : ""}</span><span>·</span><span>${esc(cleanText(d.seg))}</span>
              </div>
            </td>
            <td class="idx-cell col-idx"><span class="idx-val">${d.idx.toFixed(1)}</span><span class="m-price mono">${esc(mPriceTxt)}</span></td>
            <td class="col-c1" data-label="Экран" style="font-variant-numeric:tabular-nums;">${esc(d.c1)}</td>
            <td class="col-c2" data-label="Матрица" style="white-space:nowrap;">${panelBadge(d)} <span class="mono" style="font-weight:500;">${fmtInt(hzVal)} Гц</span></td>
            <td class="col-c3" data-label="Отклик / яркость" style="font-variant-numeric:tabular-nums;">${esc(d.c3)}</td>
            <td class="col-c4" data-label="Порты / БП" style="font-size:12px;color:var(--muted);">${esc(d.c4)}${psuTag}</td>
            <td class="mono col-pu" data-label="USD" style="font-weight:500;white-space:nowrap;">${d.pu ? esc(fmtUsd(d.pu)) : "—"}</td>
            <td class="col-pk" style="white-space:nowrap;">${kaspiCell}</td>
          </tr>`;
        })
        .join("") ||
      `<tr><td class="col-empty" colspan="10" style="text-align:center;color:var(--muted);padding:24px;">По текущим фильтрам мониторов не найдено</td></tr>`;

    tbody.querySelectorAll("[data-stop]").forEach((a) =>
      a.addEventListener("click", (e) => e.stopPropagation())
    );
    tbody.querySelectorAll("[data-fav]").forEach((b) =>
      b.addEventListener("click", (e) => {
        e.stopPropagation();
        const id = b.dataset.fav;
        if (state.favorites.has(id)) state.favorites.delete(id);
        else state.favorites.add(id);
        saveLS(LS_FAV, [...state.favorites]);
        applyAll();
      })
    );
    tbody.querySelectorAll("[data-cmp]").forEach((b) =>
      b.addEventListener("click", (e) => {
        e.stopPropagation();
        const id = b.dataset.cmp;
        if (state.compare.includes(id))
          state.compare = state.compare.filter((x) => x !== id);
        else if (state.compare.length < 4) state.compare.push(id);
        saveLS(LS_CMP, state.compare);
        renderCompareTray();
        renderTable();
        if (state.vizTab === "scale") renderScaleStudio();
      })
    );
    tbody.querySelectorAll("[data-row]").forEach((tr) =>
      tr.addEventListener("click", () => openInspector(tr.dataset.row))
    );

    $("pageInfo").textContent = `Страница ${state.page} из ${pages} (показано ${slice.length} из ${sorted.length})`;
    $("btnPrev").disabled = state.page <= 1;
    $("btnNext").disabled = state.page >= pages;
  }

  function buildVerdict(d) {
    const pros = [];
    const cons = [];
    if (d.par_k) pros.push("На границе Парето (Kaspi ₸)");
    else if (d.par) pros.push("На мировой границе Парето ($)");
    if (d.panel === "QD-OLED" || d.panel === "OLED")
      pros.push(`${d.plbl} с бесконечным контрастом`);
    else if (d.panel === "Mini-LED")
      pros.push(`Mini-LED подсветка${d.br ? ` (${d.br} нит)` : ""}`);
    if (d.hz >= 240) pros.push(`Высокая плавность ${d.hz} Гц`);
    if (d.ppi >= 135) pros.push(`Чёткий 4K/5K текст (${d.ppi} PPI)`);
    if (d.psu === "Встроенный") pros.push("Встроенный блок питания");
    if (d.usbc) pros.push("Есть USB-C");
    if (d.dp21) pros.push("DisplayPort 2.1");

    if (d.psu === "Внешний") cons.push("внешний адаптер питания");
    if (!d.usbc) cons.push("нет USB-C");
    if (d.ppi < 90) cons.push(`крупный пиксель (${d.ppi} PPI)`);
    if (d.panel === "TN") cons.push("матрица TN (слабые углы обзора)");
    if (!d.pk) cons.push("нет прямой цены в РК");
    if (d.s[7] < 65) cons.push("бренд 2-го эшелона / локальный OEM");

    return `<div class="verdict-box">
      <div class="verdict-pro">${uiSvg("check", 14, "ico")}<span>${esc(
        pros.slice(0, 3).join(" · ") || "Сбалансированные характеристики в классе"
      )}</span></div>
      ${
        cons.length
          ? `<div class="verdict-con">${uiSvg("alert", 14, "ico")}<span>Компромиссы: ${esc(
              cons.slice(0, 3).join(" · ")
            )}</span></div>`
          : ""
      }
    </div>`;
  }

  function describeUpgradeDiff(base, up) {
    const diffs = [];
    const pRank = {
      TN: 1,
      VA: 2,
      IPS: 3,
      "Fast/Nano IPS": 4,
      "Mini-LED": 5,
      OLED: 6,
      "QD-OLED": 7,
    };
    if ((pRank[up.panel] || 0) > (pRank[base.panel] || 0))
      diffs.push(`+${up.plbl}`);
    if (up.w > base.w) diffs.push(`+${up.res}`);
    if (up.hz >= base.hz + 40) diffs.push(`+${up.hz - base.hz} Гц`);
    if (up.usbc && !base.usbc) diffs.push("+USB-C");
    if (up.psu === "Встроенный" && base.psu !== "Встроенный")
      diffs.push("+встр. БП");
    if ((up.br || 0) >= (base.br || 0) + 150) diffs.push(`+${up.br} нит`);
    return (
      diffs.slice(0, 3).join(" · ") ||
      `+${(up.idx - base.idx).toFixed(1)} балла индекса`
    );
  }

  function findSmartAlternatives(d) {
    const out = [];
    const pr = getPreset();
    const kztPerUsd = META.kzt_per_usd_median || 750;
    const isUsdEst = !d.pk && Boolean(d.pu);
    const refPrice = d.pk || (d.pu ? Math.round(d.pu * kztPerUsd) : null);
    const dIsCn = isCnModel(d);

    const crossPool = computed.filter(
      (c) =>
        c.id !== d.id &&
        matchPreset(c, pr) &&
        isCnModel(c) !== dIsCn &&
        Math.abs(c.diag - d.diag) <= 2.5 &&
        c.w === d.w &&
        c.hz >= d.hz * 0.72 &&
        (c.pk || !d.pk)
    );
    if (crossPool.length) {
      let pick;
      if (!dIsCn) {
        const priced = crossPool.filter(
          (c) => c.pk && (!refPrice || c.pk < refPrice * 0.96)
        );
        const pool = priced.length
          ? priced
          : crossPool.some((c) => c.pk)
          ? crossPool.filter((c) => c.pk)
          : crossPool;
        pick = [...pool].sort(
          (a, b) =>
            (b.idx - a.idx) * 2 + ((a.pk || 9e8) - (b.pk || 9e8)) / 50000
        )[0];
      } else {
        const priced = crossPool.filter((c) => c.pk);
        const pool = priced.length ? priced : crossPool;
        pick = [...pool].sort(
          (a, b) =>
            Math.abs(a.idx - d.idx) - Math.abs(b.idx - d.idx) ||
            (a.pk || 9e8) - (b.pk || 9e8)
        )[0];
      }
      if (pick) {
        const saveStr =
          d.pk && pick.pk
            ? pick.pk < d.pk
              ? `экономия ${fmtKzt(d.pk - pick.pk)} (−${Math.round(
                  (1 - pick.pk / d.pk) * 100
                )}%)`
              : `+${fmtKzt(pick.pk - d.pk)} к цене`
            : pick.pk
            ? fmtKzt(pick.pk)
            : pick.pu
            ? fmtUsd(pick.pu)
            : "Open DB";
        out.push({
          badge: dIsCn ? "Глобальный аналог" : "Китайский / локальный аналог",
          badgeColor: dIsCn ? "var(--accent-ink)" : "var(--gold)",
          dotColor: dIsCn ? "sdot-accent" : "sdot-gold",
          item: pick,
          note: `${saveStr} · индекс ${pick.idx.toFixed(1)} (${
            pick.idx >= d.idx ? "+" : ""
          }${(pick.idx - d.idx).toFixed(1)})`,
        });
      }
    }

    if (refPrice) {
      const cheaper = computed
        .filter(
          (c) =>
            c.id !== d.id &&
            matchPreset(c, pr) &&
            c.pk &&
            c.pk <= refPrice * 0.88 &&
            c.idx >= d.idx - 5.0 &&
            Math.abs(c.diag - d.diag) <= 3.5 &&
            !out.some((x) => x.item.id === c.id)
        )
        .sort((a, b) => b.idx - a.idx || a.pk - b.pk)[0];
      if (cheaper) {
        const pct = Math.round((1 - cheaper.pk / refPrice) * 100);
        out.push({
          badge: "Разумная экономия (Kaspi)",
          badgeColor: "var(--green-ink)",
          dotColor: "sdot-green",
          item: cheaper,
          note: `дешевле на ~${pct}%${
            isUsdEst ? " (оценка USD→₸)" : ""
          } (${fmtKzt(cheaper.pk)}) · индекс ${cheaper.idx.toFixed(1)} (${
            cheaper.idx >= d.idx ? "+" : ""
          }${(cheaper.idx - d.idx).toFixed(1)})`,
        });
      }

      const stepUp = computed
        .filter(
          (c) =>
            c.id !== d.id &&
            matchPreset(c, pr) &&
            c.pk &&
            c.pk > refPrice * 1.04 &&
            c.pk <= refPrice * 1.55 &&
            c.idx >= d.idx + 1.5 &&
            !out.some((x) => x.item.id === c.id)
        )
        .sort((a, b) => {
          const effA =
            (a.idx - d.idx) / Math.max(0.08, (a.pk - refPrice) / refPrice);
          const effB =
            (b.idx - d.idx) / Math.max(0.08, (b.pk - refPrice) / refPrice);
          return effB - effA;
        })[0];
      if (stepUp) {
        out.push({
          badge: "Шаг вверх",
          badgeColor: "var(--purple)",
          dotColor: "sdot-purple",
          item: stepUp,
          note: `${fmtKzt(stepUp.pk)} (${isUsdEst ? "~" : ""}+${fmtShortKzt(
            stepUp.pk - refPrice
          )}) · ${describeUpgradeDiff(d, stepUp)}`,
        });
      }
    }
    return out;
  }

  function triggerMethodology() {
    const activePr = PRESETS.find((p) => p.id === state.preset);
    openMethodologyModal({
      title: "Единая база мониторов",
      methodology: METH,
      scoreLabels: SCORE_LABELS,
      weights: state.weights,
      trustWeight: 0,
      presetLabel: activePr ? cleanText(activePr.label) : "Свои веса",
    });
  }

  function openInspector(id) {
    if (disposed) return;
    const d = computed.find((x) => x.id === id);
    if (!d) return;
    $("insBadges").innerHTML = `${srcBadge(d)} ${panelBadge(
      d
    )} <span class="pick-score" style="padding:1px 6px;">${d.idx.toFixed(1)} / 100</span>`;
    $("insTitle").textContent = d.n;
    $("insSub").textContent = `${d.b} · ${cleanText(d.seg)} · ${cleanText(d.cfn)}`;

    const my = getMyMonComputed();
    const g = screenGeom(d.diag, d.w, d.h);
    const dArea = Math.round((g.area / my.area - 1) * 100);
    const dPpi = Math.round((g.ppi / my.ppi - 1) * 100);
    const retOk =
      state.viewDist >= g.retinaCm ? "Retina" : `Retina от ${g.retinaCm} см`;
    const deltaHtml = `<div class="delta-strip">vs ваш ${esc(
      my.label
    )}: <span class="mono">${dArea >= 0 ? "+" : ""}${dArea}% площади · ${
      dPpi >= 0 ? "+" : ""
    }${dPpi}% PPI · ×${(d.hz / my.hz).toFixed(1)} Гц</span> · ${retOk} (${state.viewDist} см)</div>`;

    const miniRadar = buildRadarSVG(
      [
        { color: getCssVar("--green", "#16a34a"), scores: my.s, dashed: true },
        { color: getCssVar("--accent", "#1d4ed8"), scores: d.s, dashed: false },
      ],
      420,
      250
    );

    const critList = (METH && METH.criteria) || [];
    const bars = SCORE_LABELS.map((lbl, i) => {
      const c = critList[i];
      const tip = c ? `${c.specs} · ${c.anchors}` : "";
      const sVal = Math.max(0, Math.min(100, Number(d.s?.[i]) || 0));
      return `
      <div class="bar-row">
        <span class="${tip ? "has-tip" : ""}" title="${esc(tip)}">${esc(lbl)}</span>
        <div class="bar-bg"><div class="bar-fill" style="width:${sVal}%;"></div></div>
        <strong>${Math.round(sVal)}</strong>
      </div>`;
    }).join("");

    const alts = findSmartAlternatives(d);
    const altsHtml = alts.length
      ? `<div>
      <strong style="font-size:12.5px;font-weight:600;display:block;margin-bottom:8px;">Альтернативы рядом</strong>
      <div class="alt-grid">${alts
        .map(
          (a) => `
        <div class="alt-card" data-jump="${esc(a.item.id)}">
          <div class="alt-head">
            <span style="color:${a.badgeColor};display:inline-flex;align-items:center;gap:6px;"><span class="sdot ${a.dotColor}"></span>${a.badge}</span>
            <button class="btn-sm" style="height:24px;padding:0 8px;" type="button" data-paircmp="${esc(a.item.id)}">${uiSvg("scale", 14, "ico")}Сравнить</button>
          </div>
          <div class="alt-title">${esc(a.item.n)}</div>
          <div class="alt-sub"><span>${esc(a.item.c1)} · ${esc(a.item.c2)}</span><strong style="color:var(--text);font-weight:500;">${esc(a.note)}</strong></div>
        </div>`
        )
        .join("")}</div>
    </div>`
      : "";

    const spRows = buildSpecRows(d)
      .map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`)
      .join("");
    const isDnsItem = d.st === "DNS-Shop.kz";
    const kBtn = d.pk
      ? `<a class="btn-primary ${isDnsItem ? "store-dns" : "store-kzt"}" href="${esc(safeUrl(d.ku))}" target="_blank" rel="noopener">${isDnsItem ? "DNS-Shop.kz" : "Kaspi.kz"} (${fmtKzt(d.pk)})${uiSvg("ext", 14, "ico")}</a>`
      : `<a class="btn-primary" href="${esc(safeUrl(d.ku))}" target="_blank" rel="noopener">${uiSvg("search", 14, "ico")}Найти на Kaspi.kz</a>`;

    const body = $("insBody");
    body.innerHTML = `
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        ${kBtn}
        <a class="btn-sm" style="height:32px;" href="${esc(safeUrl(d.du))}" target="_blank" rel="noopener">DisplaySpecifications${uiSvg("ext", 14, "ico")}</a>
      </div>
      ${buildVerdict(d)}
      ${deltaHtml}
      <div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:8px;">
          <strong style="font-size:12.5px;font-weight:600;">Профиль 8 критериев <span style="font-weight:400;font-size:12px;color:var(--muted);">(пунктир — ваш монитор)</span></strong>
          <button class="meth-link" id="insMethBtn" type="button">Как считается</button>
        </div>
        <div style="background:var(--card-soft);border:1px solid var(--border);border-radius:12px;padding:8px;margin-bottom:10px;">${miniRadar}</div>
        <div style="display:flex;flex-direction:column;gap:6px;">${bars}</div>
      </div>
      ${altsHtml}
      <div><strong style="font-size:12.5px;font-weight:600;display:block;margin-bottom:4px;">Характеристики</strong><table class="spec-table">${spRows}</table></div>`;

    $("insMethBtn").addEventListener("click", triggerMethodology);
    body.querySelectorAll("[data-jump]").forEach((el) =>
      el.addEventListener("click", () => openInspector(el.dataset.jump))
    );
    body.querySelectorAll("[data-paircmp]").forEach((btn) =>
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const otherId = btn.dataset.paircmp;
        state.compare = [
          d.id,
          otherId,
          ...state.compare.filter((x) => x !== d.id && x !== otherId),
        ].slice(0, 4);
        saveLS(LS_CMP, state.compare);
        renderCompareTray();
        renderTable();
        closeInspector();
        openCompareModal();
      })
    );
    $("drawerBackdrop").classList.add("open");
    $("inspectorDrawer").classList.add("open");
  }

  function closeInspector() {
    $("drawerBackdrop")?.classList.remove("open");
    $("inspectorDrawer")?.classList.remove("open");
  }

  function syncModalBodyState() {
    if (disposed) return;
    const cmpOpen = $("compareModal")?.classList.contains("open");
    const methOpen = document
      .getElementById("methodologyModal")
      ?.classList.contains("open");
    document.body.classList.toggle("modal-open", Boolean(cmpOpen || methOpen));
  }
  function closeCompareModal() {
    $("compareModal")?.classList.remove("open");
    syncModalBodyState();
  }
  function closeAllOverlays() {
    closeInspector();
    closeCompareModal();
    closeMethodologyModal();
    document.body.classList.remove("modal-open");
  }

  function renderCompareTray() {
    const tray = $("compareTray");
    const items = state.compare
      .map((id) => computed.find((x) => x.id === id))
      .filter(Boolean);
    tray.classList.toggle("visible", items.length > 0);
    $("compareChips").innerHTML = items
      .map(
        (d) =>
          `<span class="cmp-chip"><span>${esc(d.n.slice(0, 28))}</span><button data-rm="${esc(d.id)}" type="button" aria-label="Убрать из сравнения">${uiSvg("x", 14, "ico")}</button></span>`
      )
      .join("");
    tray.querySelectorAll("[data-rm]").forEach((b) =>
      b.addEventListener("click", () => {
        state.compare = state.compare.filter((x) => x !== b.dataset.rm);
        saveLS(LS_CMP, state.compare);
        renderCompareTray();
        renderTable();
        if (state.vizTab === "scale") renderScaleStudio();
      })
    );
  }

  function openCompareModal() {
    const items = state.compare
      .map((id) => computed.find((x) => x.id === id))
      .filter(Boolean);
    if (!items.length) return;
    const cmpColors = getCmpColors();
    const my = getMyMonComputed();
    const radarSeries = items.map((d, idx) => ({
      color: cmpColors[idx % cmpColors.length],
      scores: d.s,
      dashed: false,
    }));
    const radarSvg = buildRadarSVG(radarSeries, 460, 270);
    const scaleSvg = buildScaleSVG(items, my, 460, 240);
    const legendHtml = items
      .map(
        (d, idx) =>
          `<span style="display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:500;"><span class="leg-dot" style="background:${
            cmpColors[idx % cmpColors.length]
          };margin:0;"></span>${esc(d.n.slice(0, 30))}</span>`
      )
      .join("");

    const visualsHtml = `<div class="cmp-visuals">
      <div class="cmp-vis-card">
        <div class="cmp-vis-title">Профиль сильных и слабых сторон (8 осей)</div>
        ${radarSvg}
        <div style="display:flex;gap:12px;flex-wrap:wrap;justify-content:center;margin-top:8px;">${legendHtml}</div>
      </div>
      <div class="cmp-vis-card">
        <div class="cmp-vis-title">Сравнение физического размера (см)</div>
        ${scaleSvg}
        <div style="font-size:12px;color:var(--muted);text-align:center;margin-top:6px;">Зелёный пунктир — ваш текущий монитор (${esc(my.label)})</div>
      </div>
    </div>`;

    const rows = [
      ["Источник", (d) => srcText(d), null, null],
      ["Индекс (0–100)", (d) => d.idx.toFixed(1), "max", (d) => d.idx],
      [
        "Цена РК (₸)",
        (d) => (d.pk ? fmtKzt(d.pk) : "—"),
        "min",
        (d) => d.pk || 99999999,
      ],
      [
        "Цена ориентир (USD)",
        (d) => (d.pu ? fmtUsd(d.pu) : "—"),
        "min",
        (d) => d.pu || 99999999,
      ],
      [
        "Диагональ / габариты",
        (d) => {
          const g = screenGeom(d.diag, d.w, d.h);
          return `${d.diag}" (${g.wCm.toFixed(0)}×${g.hCm.toFixed(0)} см)`;
        },
        null,
        null,
      ],
      [
        "Разрешение / PPI / Retina",
        (d) => {
          const g = screenGeom(d.diag, d.w, d.h);
          return `${d.w}×${d.h} (${d.ppi} PPI · от ${g.retinaCm} см)`;
        },
        "max",
        (d) => d.ppi,
      ],
      ["Матрица", (d) => d.plbl, null, null],
      ["Частота (Гц)", (d) => `${d.hz} Гц`, "max", (d) => d.hz],
      [
        "Отклик (мс)",
        (d) => (d.rt != null ? `${d.rt} мс` : "—"),
        "min",
        (d) => (d.rt != null ? d.rt : 99999999),
      ],
      [
        "Яркость / HDR",
        (d) => `${d.br ? d.br + " нит" : "—"} · ${d.hdr}`,
        "max",
        (d) => d.br || 0,
      ],
      ["Блок питания", (d) => cleanText(d.psu) || "—", null, null],
      ["Порты", (d) => d.c4, null, null],
      [
        "Магазин РК",
        (d) =>
          `<a class="btn-sm" href="${esc(safeUrl(d.ku))}" target="_blank" rel="noopener">${
            d.pk
              ? d.st === "DNS-Shop.kz"
                ? "DNS-Shop.kz"
                : "Kaspi.kz"
              : "Найти"
          }${uiSvg("ext", 14, "ico")}</a>`,
        null,
        null,
      ],
    ];
    let htmlStr =
      visualsHtml +
      `<div class="cmp-table-wrap"><table class="cmp-table"><thead><tr><th>Параметр</th>${items
        .map(
          (d, idx) =>
            `<th><span class="leg-dot" style="background:${
              cmpColors[idx % cmpColors.length]
            };"></span>${esc(d.n)}</th>`
        )
        .join("")}</tr></thead><tbody>`;
    for (const [lbl, fmt, mode, valFn] of rows) {
      let bestVal = null;
      let allEq = false;
      if (mode && valFn) {
        const vals = items.map(valFn);
        bestVal = mode === "max" ? Math.max(...vals) : Math.min(...vals);
        allEq = vals.every((v) => v === bestVal);
      }
      htmlStr += `<tr><td><strong style="font-weight:500;">${esc(
        lbl
      )}</strong></td>${items
        .map((d) => {
          const win =
            items.length > 1 &&
            !allEq &&
            bestVal !== null &&
            valFn(d) === bestVal &&
            bestVal > 0 &&
            bestVal < 99999999;
          const cell = lbl === "Магазин РК" ? fmt(d) : esc(fmt(d));
          return `<td class="${win ? "win" : ""}">${cell}</td>`;
        })
        .join("")}</tr>`;
    }
    htmlStr += "</tbody></table></div>";
    $("compareBody").innerHTML = htmlStr;
    $("compareModal").classList.add("open");
    syncModalBodyState();
  }

  function selectPreset(pid) {
    const pr = PRESETS.find((p) => p.id === pid) || PRESETS[0];
    state.preset = pr.id;
    state.weights = [...pr.w];
    state.seg = "ALL";
    state.page = 1;
    view
      .querySelectorAll("#presetBar [data-preset]")
      .forEach((b) => b.classList.toggle("active", b.dataset.preset === pr.id));
    renderWeights();
    applyAll();
  }

  function renderWeights() {
    const sum = state.weights.reduce((a, b) => a + b, 0) || 1;
    const critList = (METH && METH.criteria) || [];
    $("weightsGrid").innerHTML = SCORE_LABELS.map((lbl, i) => {
      const c = critList[i];
      const tip = c ? `${c.specs} — ${c.anchors}` : "";
      return `
      <div class="w-item">
        <label><span class="${tip ? "has-tip" : ""}" title="${esc(tip)}">${esc(lbl)}</span> <span id="wv_${i}">${Math.round(
        ((state.weights[i] || 0) / sum) * 100
      )}%</span></label>
        <input type="range" min="0" max="50" value="${state.weights[i] || 0}" data-wi="${i}" />
      </div>`;
    }).join("");
    $("weightsGrid")
      .querySelectorAll("[data-wi]")
      .forEach((inp) =>
        inp.addEventListener("input", () => {
          state.weights[Number(inp.dataset.wi)] = Number(inp.value);
          state.preset = "custom";
          view
            .querySelectorAll("#presetBar [data-preset]")
            .forEach((b) => b.classList.remove("active"));
          const s = state.weights.reduce((a, b) => a + b, 0) || 1;
          state.weights.forEach((v, idx) => {
            const lbl = $("wv_" + idx);
            if (lbl) lbl.textContent = Math.round((v / s) * 100) + "%";
          });
          applyAll();
        })
      );
  }

  // Wire global listeners (cleaned up in cleanupFn)
  const onResize = () => {
    if (disposed) return;
    if (state.vizTab !== "scatter") return;
    if (rafId) cancelAnimationFrame(rafId);
    rafId = requestAnimationFrame(() => {
      rafId = 0;
      if (!disposed && state.vizTab === "scatter") renderChart();
    });
  };
  const onThemeChange = () => {
    if (disposed) return;
    updateLegendColors();
    renderActiveViz();
  };
  const onKeyDown = (e) => {
    if (disposed) return;
    if (e.key === "Escape") {
      if (document.getElementById("cmdPaletteModal")?.classList.contains("open")) return;
      closeInspector();
      closeCompareModal();
      closeMethodologyModal();
    }
  };

  window.addEventListener("resize", onResize);
  window.addEventListener("kts:themechange", onThemeChange);
  document.addEventListener("keydown", onKeyDown);

  // Wire internal SPA nav links inside view
  view.querySelectorAll("[data-spa-nav]").forEach((a) => {
    a.addEventListener("click", (e) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0)
        return;
      e.preventDefault();
      e.stopPropagation();
      if (typeof navigate === "function") navigate(a.dataset.spaNav);
    });
  });

  // Boot header stats & presets
  updateLegendColors();
  const cleanTot = META.clean_total ?? RAW.length;
  const globTot = (META.global_only_count || 0) + (META.matched_both_count || 0);
  const kaspiTot = META.kaspi_total_count || 0;
  $("headerSub").textContent = `${fmtInt(cleanTot)} мониторов · Open DB: ${fmtInt(
    globTot
  )} · Kaspi/РК: ${fmtInt(kaspiTot)} (совпали: ${
    META.matched_both_count || 0
  }, локальных: ${fmtInt(META.kaspi_only_count || 0)})`;

  const pb = $("presetBar");
  pb.innerHTML =
    PRESETS.map((p) => {
      const full = cleanText(p.label);
      const shortLbl = PRESET_SHORT[p.id] || full;
      return `<button class="pill-btn ${
        p.id === state.preset ? "active" : ""
      }" data-preset="${esc(p.id)}" type="button" title="${esc(full)}">${esc(
        shortLbl
      )}</button>`;
    }).join("") +
    `<button class="pill-btn" id="btnWeights" type="button">${uiSvg("sliders", 14, "ico")}<span>Свои веса</span></button>` +
    `<button class="pill-btn" id="btnMethodology" type="button" title="Как считается единый индекс 0–100">${uiSvg("book", 14, "ico")}<span>Методика</span></button>`;
  pb.querySelectorAll("[data-preset]").forEach((b) =>
    b.addEventListener("click", () => selectPreset(b.dataset.preset))
  );
  $("btnWeights").addEventListener("click", (e) => {
    const p = $("weightsPanel");
    p.classList.toggle("open");
    e.currentTarget.classList.toggle("accent-active", p.classList.contains("open"));
  });
  $("btnMethodology").addEventListener("click", triggerMethodology);
  $("btnWeightsMethodology").addEventListener("click", triggerMethodology);
  $("btnResetWeights").addEventListener("click", () => selectPreset("balanced"));

  const brands = [...new Set(RAW.map((d) => d.b))].sort((a, b) =>
    a.localeCompare(b)
  );
  $("selBrand").innerHTML =
    `<option value="ALL">Бренд: все (${brands.length})</option>` +
    brands.map((b) => `<option value="${esc(b)}">${esc(b)}</option>`).join("");
  const ress = [...new Set(RAW.map((d) => d.res))].sort();
  $("selRes").innerHTML =
    `<option value="ALL">Разрешение: все</option>` +
    ress.map((r) => `<option value="${esc(r)}">${esc(r)}</option>`).join("");

  $("fSearch").addEventListener("input", (e) => {
    state.search = e.target.value;
    state.page = 1;
    applyAll();
  });
  $("btnToggleFilters").addEventListener("click", (e) => {
    const row = $("filtersRow");
    const isOpen = row.classList.toggle("filters-open");
    e.currentTarget.setAttribute("aria-expanded", String(isOpen));
    e.currentTarget.classList.toggle(
      "accent-active",
      isOpen || countSecondaryFilters() > 0
    );
  });
  $("selBrand").addEventListener("change", (e) => {
    state.brand = e.target.value;
    state.page = 1;
    applyAll();
  });
  $("selSize").addEventListener("change", (e) => {
    state.sz = e.target.value;
    state.page = 1;
    applyAll();
  });
  $("selPanel").addEventListener("change", (e) => {
    state.panel = e.target.value;
    state.page = 1;
    applyAll();
  });
  $("selRes").addEventListener("change", (e) => {
    state.res = e.target.value;
    state.onlyUw = false;
    state.page = 1;
    applyAll();
  });
  $("selPsu").addEventListener("change", (e) => {
    state.psu = e.target.value;
    state.page = 1;
    applyAll();
  });
  $("fMaxKzt").addEventListener("input", (e) => {
    const v = Number(e.target.value);
    state.maxKzt = v > 0 ? v : null;
    if (!state.maxKzt || (state.minKzt && state.minKzt > state.maxKzt))
      state.minKzt = null;
    state.minUsd = null;
    state.maxUsd = null;
    state.page = 1;
    applyAll();
  });
  $("selXAxis").addEventListener("change", (e) => {
    state.xAxis = e.target.value;
    renderPicks();
    renderChart();
  });
  $("selYAxis").addEventListener("change", (e) => {
    state.yAxis = e.target.value;
    renderChart();
  });
  $("selSort").addEventListener("change", (e) => {
    state.sortBy = e.target.value;
    state.page = 1;
    renderTable();
  });
  $("btnUsbC").addEventListener("click", (e) => {
    state.usbc = !state.usbc;
    e.currentTarget.classList.toggle("accent-active", state.usbc);
    state.page = 1;
    applyAll();
  });
  $("btnHdmi21").addEventListener("click", (e) => {
    state.h21 = !state.h21;
    e.currentTarget.classList.toggle("accent-active", state.h21);
    state.page = 1;
    applyAll();
  });
  $("btnVrr").addEventListener("click", (e) => {
    state.vrr = !state.vrr;
    e.currentTarget.classList.toggle("accent-active", state.vrr);
    state.page = 1;
    applyAll();
  });
  $("btnFavOnly").addEventListener("click", (e) => {
    state.onlyFav = !state.onlyFav;
    e.currentTarget.classList.toggle("gold-active", state.onlyFav);
    state.page = 1;
    applyAll();
  });
  $("btnResetAll").addEventListener("click", () => {
    state.srcFilter = "ALL";
    state.seg = "ALL";
    state.brand = "ALL";
    state.sz = "ALL";
    state.panel = "ALL";
    state.res = "ALL";
    state.onlyUw = false;
    state.hzBand = "ALL";
    state.psu = "ALL";
    state.gpuKey = "none";
    state.minKzt = null;
    state.maxKzt = null;
    state.minUsd = null;
    state.maxUsd = null;
    state.usbc = false;
    state.h21 = false;
    state.vrr = false;
    state.onlyFav = false;
    state.search = "";
    ["selBrand", "selSize", "selPanel", "selRes", "selPsu"].forEach((id) => {
      $(id).value = "ALL";
    });
    $("selGpu").value = "none";
    saveSetup();
    $("fSearch").value = "";
    $("fMaxKzt").value = "";
    ["btnUsbC", "btnHdmi21", "btnVrr", "btnFavOnly"].forEach((id) =>
      $(id).classList.remove("accent-active", "gold-active")
    );
    selectPreset("balanced");
  });

  view.querySelectorAll("#vizTabs [data-viz]").forEach((btn) =>
    btn.addEventListener("click", () => {
      state.vizTab = btn.dataset.viz;
      view
        .querySelectorAll("#vizTabs [data-viz]")
        .forEach((b) =>
          b.classList.toggle("active", b.dataset.viz === state.vizTab)
        );
      view
        .querySelectorAll(".viz-pane")
        .forEach((p) =>
          p.classList.toggle("active", p.id === "pane_" + state.vizTab)
        );
      renderActiveViz();
    })
  );
  $("btnHmSizeRes").addEventListener("click", () => {
    state.hmMode = "sz_res";
    renderHeatmap(getPreset());
  });
  $("btnHmPanelHz").addEventListener("click", () => {
    state.hmMode = "panel_hz";
    renderHeatmap(getPreset());
  });

  const selMy = $("selMyMon");
  const rngDist = $("rngDist");
  const chkAnc = $("chkShowAnchor");
  const selGpu = $("selGpu");
  selMy.value = state.myMonKey;
  rngDist.value = state.viewDist;
  chkAnc.checked = state.showAnchor;
  selGpu.value = state.gpuKey;

  selMy.addEventListener("change", () => {
    state.myMonKey = selMy.value;
    saveSetup();
    renderActiveViz();
  });
  rngDist.addEventListener("input", () => {
    state.viewDist = Number(rngDist.value);
    saveSetup();
    if (state.vizTab === "scale") renderScaleStudio();
  });
  chkAnc.addEventListener("change", () => {
    state.showAnchor = chkAnc.checked;
    saveSetup();
    if (state.vizTab === "scatter") renderChart();
  });
  selGpu.addEventListener("change", () => {
    state.gpuKey = selGpu.value;
    saveSetup();
    applyAll();
  });
  $("btnApplyGpu").addEventListener("click", () => {
    const prof = GPU_PROFILES[state.gpuKey];
    if (!prof || !prof.apply) return;
    state.onlyUw = false;
    state.res = prof.apply.res || "ALL";
    $("selRes").value = state.res;
    state.hzBand = prof.apply.hzBand || "ALL";
    state.usbc = Boolean(prof.apply.usbc);
    $("btnUsbC").classList.toggle("accent-active", state.usbc);
    state.page = 1;
    applyAll();
  });

  $("btnPrev").addEventListener("click", () => {
    if (state.page > 1) {
      state.page--;
      renderTable();
    }
  });
  $("btnNext").addEventListener("click", () => {
    state.page++;
    renderTable();
  });
  $("btnCloseDrawer").addEventListener("click", closeInspector);
  $("drawerBackdrop").addEventListener("click", closeInspector);
  $("btnOpenCompare").addEventListener("click", openCompareModal);
  $("btnCloseCompare").addEventListener("click", closeCompareModal);
  $("compareModal").addEventListener("click", (e) => {
    if (e.target.id === "compareModal") closeCompareModal();
  });
  $("btnClearCompare").addEventListener("click", () => {
    state.compare = [];
    saveLS(LS_CMP, []);
    renderCompareTray();
    renderTable();
    if (state.vizTab === "scale") renderScaleStudio();
  });

  const cv = $("scatterCanvas");
  const tt = $("chartTooltip");
  const findNearestPt = (clientX, clientY) => {
    const r = cv.getBoundingClientRect();
    const mx = clientX - r.left;
    const my = clientY - r.top;
    const hitR = r.width < 640 ? 22 : 12;
    let best = null;
    let bd = hitR;
    for (const pt of plotted) {
      const dist = Math.hypot(pt.x - mx, pt.y - my);
      if (dist < bd) {
        bd = dist;
        best = pt;
      }
    }
    return { best, r };
  };
  cv.addEventListener("pointermove", (e) => {
    if (disposed) return;
    if (e.pointerType === "touch") {
      hoverPt = null;
      tt.classList.remove("visible");
      return;
    }
    const { best, r } = findNearestPt(e.clientX, e.clientY);
    hoverPt = best;
    if (best) {
      cv.style.cursor = "pointer";
      const d = best.d;
      const pLine = [d.pk ? fmtKzt(d.pk) : "", d.pu ? "~" + fmtUsd(d.pu) : ""]
        .filter(Boolean)
        .join(" / ");
      tt.innerHTML = `<div style="font-weight:600;margin-bottom:4px;">${esc(d.n)}</div>
        <div class="mono" style="color:rgba(244,244,245,0.78);font-size:12px;">${esc(srcText(d))} · ${d.idx.toFixed(1)}${pLine ? " · " + esc(pLine) : ""}</div>
        <div style="color:rgba(244,244,245,0.72);font-size:12px;margin-top:2px;">${esc(d.c1)} · ${esc(d.c2)}</div>
        <div style="color:#93c5fd;font-size:12px;margin-top:4px;">Клик открывает инспектор</div>`;
      const ttW = tt.offsetWidth || 260;
      let tx = best.x + 12;
      let ty = best.y - 16;
      if (tx + ttW + 6 > r.width) tx = Math.max(4, best.x - ttW - 12);
      if (ty < 4) ty = 4;
      tt.style.left = tx + "px";
      tt.style.top = ty + "px";
      tt.classList.add("visible");
    } else {
      cv.style.cursor = "crosshair";
      tt.classList.remove("visible");
    }
  });
  cv.addEventListener("pointerleave", () => {
    hoverPt = null;
    tt.classList.remove("visible");
  });
  cv.addEventListener("click", (e) => {
    if (disposed) return;
    const { best } = findNearestPt(e.clientX, e.clientY);
    const target = best || hoverPt;
    if (target) {
      tt.classList.remove("visible");
      hoverPt = null;
      openInspector(target.d.id);
    }
  });

  $("btnExportCsv").addEventListener("click", () => {
    const hdr = [
      "Источник", "Модель", "Бренд", "MPN", "Индекс", "Цена_KZT", "Цена_USD",
      "Диагональ", "Разрешение", "PPI", "Гц", "Матрица", "Отклик_мс",
      "Яркость", "HDR", "БП", "Порты", "Ссылка_Kaspi",
    ];
    const rows = [hdr.map(csvCell).join(",")];
    for (const d of getSorted()) {
      rows.push(
        [
          d.src, d.n, d.b, d.mpn, d.idx, d.pk || "", d.pu || "",
          d.diag, `${d.w}x${d.h}`, d.ppi, d.hz, d.plbl,
          d.rt != null ? d.rt : "", d.br || "", d.hdr, d.psu, d.c4,
          safeUrl(d.ku),
        ]
          .map(csvCell)
          .join(",")
      );
    }
    if (csvTimerId) {
      clearTimeout(csvTimerId);
      csvTimerId = 0;
    }
    if (pendingBlobUrl) {
      URL.revokeObjectURL(pendingBlobUrl);
      pendingBlobUrl = "";
    }
    const blob = new Blob(["\uFEFF" + rows.join("\n")], {
      type: "text/csv;charset=utf-8;",
    });
    const blobUrl = URL.createObjectURL(blob);
    pendingBlobUrl = blobUrl;
    const a = document.createElement("a");
    a.href = blobUrl;
    a.download = `unified_monitors_${state.srcFilter}_${state.preset}.csv`;
    a.click();
    csvTimerId = window.setTimeout(() => {
      if (pendingBlobUrl === blobUrl) pendingBlobUrl = "";
      URL.revokeObjectURL(blobUrl);
      csvTimerId = 0;
    }, 1000);
  });

  const debugHandle = {
    getState: () => state,
    getComputed: () => computed,
    getFiltered: () => filtered,
    renderHeatmap,
    heatmapResBucket,
    applyFiltersAndRender: applyAll,
    openInspector,
    closeAllOverlays,
    safeUrl,
    csvCell,
  };
  window.__GM_DEBUG__ = debugHandle;

  renderWeights();
  applyAll();

  return function cleanupGlobalMonitors() {
    disposed = true;
    window.removeEventListener("resize", onResize);
    window.removeEventListener("kts:themechange", onThemeChange);
    document.removeEventListener("keydown", onKeyDown);
    if (rafId) {
      cancelAnimationFrame(rafId);
      rafId = 0;
    }
    if (csvTimerId) {
      clearTimeout(csvTimerId);
      csvTimerId = 0;
    }
    if (pendingBlobUrl) {
      URL.revokeObjectURL(pendingBlobUrl);
      pendingBlobUrl = "";
    }
    closeInspector();
    closeCompareModal();
    closeMethodologyModal();
    document.body.classList.remove("modal-open");
    if (window.__GM_DEBUG__ === debugHandle) {
      delete window.__GM_DEBUG__;
    }
  };
}

import {
  esc,
  safeUrl,
  csvCell,
  stripEmoji,
  fmtInt,
  fmtKzt,
  loadLS,
  saveLS,
  matchesPresetConstraints,
  openMethodologyModal,
  closeMethodologyModal,
} from "./utils.js";
import { uiSvg } from "./icons.js";

const STORE_STYLE_MAP = {
  "dns-shop.kz": { short: "DNS", cls: "tag-dns", bg: "#ea580c" },
  "kaspi.kz": { short: "Kaspi", cls: "tag-kaspi", bg: "#dc2626" },
};

function cleanText(s) {
  return stripEmoji(s == null ? "" : String(s))
    .replace(/\(\s+/g, "(")
    .replace(/\s+\)/g, ")")
    .replace(/\s{2,}/g, " ")
    .replace(/^\s*[·•]\s*/, "")
    .trim();
}

function fmtPrice(p) {
  if (p == null || p === "") return "—";
  const n = Number(p);
  if (!Number.isFinite(n)) return "—";
  return String(fmtKzt(n)).replace(/\s*₸\s*$/u, "");
}

function fmtNum(n) {
  if (n == null || n === "") return "0";
  const v = Number(n);
  return Number.isFinite(v) ? String(fmtInt(v)) : "0";
}

function starSvg(size = 14, filled = false) {
  const s = uiSvg("star", size, filled ? "ico-filled" : "");
  return filled ? s.replace(/\bfill="none"/, 'fill="currentColor"') : s;
}

function themeVars() {
  const cs = getComputedStyle(document.documentElement);
  const g = k => cs.getPropertyValue(k).trim();
  return {
    chartGrid: g("--chart-grid") || "rgba(23,23,23,0.08)",
    chartAxis: g("--chart-axis") || "#737373",
    chartLabelBg: g("--chart-label-bg") || "rgba(255,255,255,0.94)",
    chartLabelFg: g("--chart-label-fg") || "#171717",
    pareto: g("--pareto") || "#dc2626",
    gold: g("--gold") || "#b45309",
    accent: g("--accent") || "#1d4ed8",
    card: g("--card") || "#ffffff",
    text: g("--text") || "#171717",
    muted: g("--muted") || "#737373",
    fontMono: g("--font-mono") || "ui-monospace, monospace",
    fontSans: g("--font-sans") || "sans-serif",
  };
}

function safeHexColor(val, fallback = "#64748b") {
  const s = String(val || "").trim();
  return /^#[0-9a-f]{3,8}$/i.test(s) ? s : fallback;
}

function fmtTrust(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "0";
  return Number.isInteger(n) ? String(n) : String(Math.round(n * 10) / 10);
}

function confMeta(d) {
  const lv = d.cf || "high";
  const pct = d.cfp != null && Number.isFinite(Number(d.cfp)) ? Math.round(Number(d.cfp)) : 90;
  if (lv === "high") return { cls: "tag-conf-high", dot: "var(--green)", label: `Высокая (${pct}%)`, short: `${pct}%` };
  if (lv === "med") return { cls: "tag-conf-med", dot: "var(--gold)", label: `Средняя (${pct}%)`, short: `оценка ${pct}%` };
  return { cls: "tag-conf-low", dot: "var(--pareto)", label: `Оценка (${pct}%)`, short: `оценка ${pct}%` };
}

function storeMeta(st) {
  const key = String(st || "Kaspi.kz").toLowerCase();
  if (STORE_STYLE_MAP[key]) return STORE_STYLE_MAP[key];
  if (key.includes("dns")) return STORE_STYLE_MAP["dns-shop.kz"];
  if (key.includes("kaspi")) return STORE_STYLE_MAP["kaspi.kz"];
  return { short: cleanText(st || "Магазин"), cls: "tag-blue", bg: "#1d4ed8" };
}

function storeLabel(d) {
  return d.st || "Kaspi.kz";
}

function revStarsHTML(d) {
  const rev = Number(d.rev) || 0;
  const rat = Number(d.rat) || 0;
  if (!(rev > 0)) return `<span style="color:var(--muted);">нет</span>`;
  return `<span class="rev-inline"><span class="star-ico">${starSvg(12, true)}</span><strong>${rat.toFixed(1)}</strong> <span style="color:var(--muted);">(${fmtInt(rev)})</span></span>`;
}

function buildViewMarkup(slug, cfg, cleanTitle, hasGlobalLink) {
  const iconSvg = uiSvg(cfg.icon || slug, 18);
  const gmLink = hasGlobalLink
    ? ` · <a class="gm-inline-link" href="/global_monitors" data-nav="/global_monitors">Все мониторы Open DB + Kaspi/DNS →</a>`
    : "";

  return `<div class="view-cat">
  <header>
    <div class="header-inner">
      <div class="cat-title-wrap">
        <div class="cat-icon">${iconSvg}</div>
        <div class="cat-heading">
          <h1>${esc(cleanTitle)}</h1>
          <span id="headerSubtitle">Загрузка…</span>
        </div>
      </div>
      <div class="header-actions">
        <button type="button" class="pill-btn" id="btnWeights">${uiSvg("sliders", 14)} Веса</button>
        <button type="button" class="pill-btn" id="btnMethodology" title="Из каких характеристик и формул складывается индекс 0–100">${uiSvg("book", 14)} Методика</button>
        <button type="button" class="pill-btn" id="btnFavFilter">${uiSvg("star", 14)} Избранное <span class="badge-count" id="favCount">0</span></button>
        <button type="button" class="pill-btn" id="btnAudit">${uiSvg("shield", 14)} Аудит</button>
      </div>
    </div>
  </header>

  <main>
    <section class="weights-panel" id="weightsPanel">
      <div class="weights-head">
        <div class="weights-title-row">
          <strong>Тонкая настройка весов индекса</strong>
          <span class="hint">Веса нормируются до 100%, Парето пересчитывается сразу</span>
          <button type="button" class="meth-link" id="btnWeightsMethodology">Как считаются баллы 0–100 ↗</button>
        </div>
        <div class="weights-controls">
          <label class="trust-slider-lbl">
            Вес доверия/отзывов:
            <input type="range" id="wTrust" min="0" max="25" value="0" />
            <span class="trust-slider-val" id="wTrustVal">0%</span>
          </label>
          <button type="button" class="btn-sm" id="btnResetWeights">${uiSvg("rotate", 14)} Сбросить</button>
        </div>
      </div>
      <div class="weights-grid" id="weightsGrid"></div>
    </section>

    <div class="control-rail">
      <div class="preset-group" id="presetBar"></div>
      <div class="store-bar" id="storeBar" style="display:none;"></div>
    </div>
    <div class="segment-bar" id="segmentBar"></div>
    <div class="constraint-banner" id="presetConstraintBanner" style="display:none;"></div>
    <div class="picks-grid" id="picksGrid"></div>

    <section class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Карта выбора: качество и цена</div>
          <div class="card-subtitle">Клик по точке открывает разбор критериев, характеристики, альтернативы и сравнение${gmLink}</div>
        </div>
        <div class="card-tools">
          <div class="fg">
            <label for="fYAxis">Ось Y:</label>
            <select id="fYAxis"></select>
          </div>
          <button type="button" class="pill-btn accent-active" id="btnLogScale">Лог. цена</button>
          <button type="button" class="pill-btn accent-active" id="btnShowLabels">Подписи Парето</button>
          <button type="button" class="pill-btn" id="btnOnlyPareto">Только Парето</button>
        </div>
      </div>

      <div class="filter-box" id="filterBox">
        <div class="filter-row" id="budgetRow"></div>
        <div class="filter-row" id="extraFilterRow"></div>
      </div>

      <div class="chart-wrap">
        <canvas id="paretoCanvas"></canvas>
        <div class="tooltip" id="tooltip"></div>
      </div>

      <div class="legend" id="chartLegend"></div>
    </section>

    <section class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Рейтинг и каталог</div>
          <div class="card-subtitle" id="tableCount">Показано моделей: 0</div>
        </div>
        <div class="card-tools">
          <div class="fg">
            <label for="fSort">Сортировка:</label>
            <select id="fSort">
              <option value="pareto_first">Сначала Парето, затем цена</option>
              <option value="idx_desc">Макс. индекс</option>
              <option value="value_desc">Лучшая выгода (индекс / цена)</option>
              <option value="price_asc">Сначала дешевле</option>
              <option value="rev_desc">Больше отзывов</option>
              <option value="tr_desc">Макс. доверие</option>
            </select>
          </div>
          <button type="button" class="btn-sm" id="btnExportCsv">${uiSvg("download", 14)} Экспорт CSV</button>
        </div>
      </div>

      <div class="table-wrap">
        <table>
          <thead id="tableHead"></thead>
          <tbody id="tableBody"></tbody>
        </table>
      </div>
      <div class="pagination">
        <span id="pageInfo"></span>
        <div style="display:flex;gap:8px;">
          <button type="button" class="btn-sm" id="prevPage">← Назад</button>
          <button type="button" class="btn-sm" id="nextPage">Вперёд →</button>
        </div>
      </div>
    </section>
  </main>

  <div class="drawer-backdrop" id="drawerBackdrop"></div>
  <aside class="drawer" id="inspectorDrawer">
    <div class="drawer-head">
      <div style="min-width:0;">
        <div id="insBadges" style="display:flex;gap:4px;flex-wrap:wrap;margin-bottom:8px;"></div>
        <h2 id="insTitle"></h2>
        <div id="insSub" style="font-size:12px;color:var(--muted);margin-top:4px;"></div>
      </div>
      <button type="button" class="close-x" id="btnCloseDrawer" aria-label="Закрыть">${uiSvg("x", 14)}</button>
    </div>
    <div class="drawer-body" id="insBody"></div>
  </aside>

  <div class="compare-tray" id="compareTray">
    <span class="tray-label">${uiSvg("scale", 14)} Сравнение:</span>
    <div id="compareChips" style="display:flex;gap:8px;flex-wrap:wrap;"></div>
    <button type="button" class="btn-primary" id="btnOpenCompare">Сравнить</button>
    <button type="button" class="btn-sm tray-clear" id="btnClearCompare">Очистить</button>
  </div>

  <div class="modal-wrap" id="compareModal">
    <div class="modal">
      <div class="modal-head">
        <div>
          <strong class="modal-head-title">Сравнение выбранных моделей</strong>
          <span class="modal-head-sub">Зелёным выделен лучший показатель в строке</span>
        </div>
        <button type="button" class="close-x" id="btnCloseCompare" aria-label="Закрыть">${uiSvg("x", 14)}</button>
      </div>
      <div class="modal-body" id="compareBody"></div>
    </div>
  </div>

  <div class="modal-wrap" id="auditModal">
    <div class="modal">
      <div class="modal-head">
        <div>
          <strong class="modal-head-title">Аудит очистки данных</strong>
          <span class="modal-head-sub">Ошибки, скам-карточки, эвристики и дубликаты</span>
        </div>
        <button type="button" class="close-x" id="btnCloseAudit" aria-label="Закрыть">${uiSvg("x", 14)}</button>
      </div>
      <div class="modal-body" id="auditBody"></div>
    </div>
  </div>
</div>`;
}

export function mountCategory(root, { slug, payload, methodology, navigate }) {
  const CFG = (payload && payload.cfg) || { slug };
  const RAW_DATA = Array.isArray(payload && payload.records) ? payload.records : [];
  const AUDIT = (payload && payload.audit) || {
    counts: {},
    breakdown: { errors: 0, inferred: 0, duplicates: 0, separated: 0, by_bucket: {} },
    clean_main_models: RAW_DATA.length,
    total_models: RAW_DATA.length,
  };
  const METH = methodology || CFG.methodology || null;
  const activeSlug = CFG.slug || slug;
  const cleanTitle = cleanText(CFG.title || activeSlug);
  const presets = Array.isArray(CFG.presets) && CFG.presets.length
    ? CFG.presets
    : [{ id: "default", label: "Базовый", w: [12.5, 12.5, 12.5, 12.5, 12.5, 12.5, 12.5, 12.5] }];
  const scoreLabels = Array.isArray(CFG.score_labels) ? CFG.score_labels : [];
  const cols = Array.isArray(CFG.cols) ? CFG.cols : ["", "", "", ""];
  const colorMap = CFG.color_map || {};
  const flagText = CFG.flag_text || {};
  const auditLabels = CFG.audit_labels || {};
  const budgetChips = Array.isArray(CFG.budget_chips) ? CFG.budget_chips : [];
  const segments = Array.isArray(CFG.segments) ? CFG.segments : [];
  const yAxes = Array.isArray(CFG.y_axes) && CFG.y_axes.length
    ? CFG.y_axes
    : [{ id: "idx", label: "Индекс (0–100)" }];

  const LS_FAV = "kts_fav_" + activeSlug;
  const LS_CMP = "kts_cmp_" + activeSlug;

  const savedFav = loadLS(LS_FAV, []);
  const savedCmp = loadLS(LS_CMP, []);

  let disposed = false;
  let rafId = null;
  const globalUnsubs = [];
  const pendingBlobs = new Map();

  function onGlobal(target, type, fn, opts) {
    target.addEventListener(type, fn, opts);
    globalUnsubs.push(() => target.removeEventListener(type, fn, opts));
  }

  root.innerHTML = buildViewMarkup(activeSlug, CFG, cleanTitle, activeSlug === "monitors");
  const view = root.querySelector(".view-cat");
  const $ = id => view.querySelector("#" + id);

  const state = {
    preset: presets[0].id,
    weights: [...presets[0].w],
    trustWeight: 0,
    store: "ALL",
    segment: "ALL_MAIN",
    yAxis: yAxes[0].id,
    logScale: true,
    showLabels: true,
    onlyPareto: false,
    onlyFav: false,
    onlyTrusted: false,
    cleanOnly: true,
    minPrice: null,
    maxPrice: null,
    search: "",
    f1: "ALL",
    f2: "ALL",
    f3: "ALL",
    b1: false,
    b2: false,
    sortBy: "pareto_first",
    sortDir: "asc",
    page: 1,
    pageSize: 50,
    favorites: new Set(Array.isArray(savedFav) ? savedFav : []),
    compare: (Array.isArray(savedCmp) ? savedCmp : []).filter(id => RAW_DATA.some(d => d.id === id)).slice(0, 4),
    activeId: null,
  };

  let computed = [];
  let filtered = [];
  let paretoList = [];
  let sweetSpotItem = null;
  let plottedPoints = [];
  let hoveredPoint = null;
  let lastPointerType = "mouse";

  const AVAILABLE_STORES = [...new Set(RAW_DATA.map(d => d.st).filter(Boolean))];
  const HAS_MULTI_STORES = AVAILABLE_STORES.length > 1;

  function storeBadge(d) {
    if (!HAS_MULTI_STORES || !d.st) return "";
    const m = storeMeta(d.st);
    return `<span class="tag ${m.cls}"><span class="sdot" style="background:${m.bg};"></span>${esc(m.short)}</span>`;
  }

  function getNormalizedWeights() {
    const sum = state.weights.reduce((a, b) => a + b, 0) || 1;
    const hwFrac = (100 - state.trustWeight) / 100;
    return { hw: state.weights.map(w => (w / sum) * hwFrac), tr: state.trustWeight / 100 };
  }

  function recomputeScores() {
    const { hw, tr } = getNormalizedWeights();
    computed = RAW_DATA.map(d => {
      let idx = (d.tr || 0) * tr;
      const scores = Array.isArray(d.s) ? d.s : [];
      for (let i = 0; i < 8; i++) idx += (scores[i] || 0) * (hw[i] || 0);
      return { ...d, idx: Math.round(idx * 100) / 100, pareto: false, deltaP: 0 };
    });
  }

  function passesClean(d) {
    if (state.cleanOnly && (d.susp || d.dup)) return false;
    return true;
  }

  function getActivePreset() {
    return presets.find(x => x.id === state.preset) || null;
  }

  function syncModalBodyClass() {
    const anyLocal = Boolean(
      $("compareModal")?.classList.contains("open") ||
      $("auditModal")?.classList.contains("open")
    );
    const anyGlobal = Boolean(
      document.getElementById("methodologyModal")?.classList.contains("open") ||
      document.getElementById("cmdPaletteModal")?.classList.contains("open")
    );
    document.body.classList.toggle("modal-open", anyLocal || anyGlobal);
  }

  function closeLocalModals() {
    $("compareModal")?.classList.remove("open");
    $("auditModal")?.classList.remove("open");
    syncModalBodyClass();
  }

  function closeModals() {
    $("compareModal")?.classList.remove("open");
    $("auditModal")?.classList.remove("open");
    closeMethodologyModal();
    syncModalBodyClass();
  }

  function closeInspector() {
    state.activeId = null;
    $("drawerBackdrop")?.classList.remove("open");
    $("inspectorDrawer")?.classList.remove("open");
    renderTable();
  }

  function closeAllOverlays() {
    closeInspector();
    closeModals();
    document.body.classList.remove("modal-open");
  }

  function openCatMethodology() {
    const activePr = getActivePreset();
    openMethodologyModal({
      title: cleanTitle,
      methodology: METH,
      scoreLabels,
      weights: state.weights,
      trustWeight: state.trustWeight,
      presetLabel: activePr ? cleanText(activePr.label) : "Свои веса",
    });
  }

  function syncPresetButtons() {
    const pb = $("presetBar");
    if (!pb) return;
    pb.querySelectorAll("[data-preset]").forEach(b => {
      b.classList.toggle("active", b.dataset.preset === state.preset);
    });
  }

  function buildStaticUI() {
    const gmInline = view.querySelector(".gm-inline-link");
    if (gmInline && typeof navigate === "function") {
      gmInline.addEventListener("click", e => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
        e.preventDefault();
        navigate("/global_monitors");
      });
    }

    const pb = $("presetBar");
    pb.innerHTML = presets.map((p, idx) =>
      `<button type="button" class="preset-btn ${idx === 0 ? "active" : ""}" data-preset="${esc(p.id)}">${esc(cleanText(p.label))}</button>`
    ).join("");

    pb.querySelectorAll("[data-preset]").forEach(btn => {
      btn.addEventListener("click", () => {
        const pr = presets.find(x => x.id === btn.dataset.preset);
        if (!pr) return;
        state.preset = pr.id;
        state.weights = [...pr.w];
        syncPresetButtons();
        if (pr.constraints && state.segment !== "ALL_MAIN") {
          const hasAnyInSeg = computed.some(
            d =>
              passesClean(d) &&
              (state.store === "ALL" || (d.st || "Kaspi.kz") === state.store) &&
              d.seg === state.segment &&
              matchesPresetConstraints(d, pr)
          );
          if (!hasAnyInSeg) state.segment = "ALL_MAIN";
        }
        renderWeightsGrid();
        applyFiltersAndRender();
      });
    });

    const fy = $("fYAxis");
    fy.innerHTML = yAxes.map(y => `<option value="${esc(y.id)}">${esc(cleanText(y.label))}</option>`).join("");
    fy.addEventListener("change", e => {
      state.yAxis = e.target.value;
      renderChart();
    });

    const searchPlaceholder = cleanText(CFG.search_placeholder || "Поиск по модели, бренду или характеристикам");
    const br = $("budgetRow");
    br.innerHTML = `<div class="budget-chips-strip"><span style="font-size:12px;font-weight:500;color:var(--muted);flex-shrink:0;">Бюджет:</span>
      <button type="button" class="budget-chip text-chip active" data-max="">Любой</button>` +
      budgetChips.map(b => `<button type="button" class="budget-chip" data-max="${esc(b.val)}">${esc(cleanText(b.label))}</button>`).join("") +
      `</div>
      <div class="fg price-range-fg">
        <input type="number" id="fMinPrice" placeholder="От ₸" step="5000" style="width:92px;" />
        <span style="color:var(--muted);">—</span>
        <input type="number" id="fMaxPrice" placeholder="До ₸" step="5000" style="width:96px;" />
      </div>
      <div class="fg search-fg" style="flex:1;min-width:200px;">
        <input type="text" id="fSearch" placeholder="${esc(searchPlaceholder)}" style="width:100%;" />
        <button type="button" class="pill-btn mobile-filter-toggle" id="btnToggleFilters" aria-expanded="false" aria-controls="extraFilterRow">${uiSvg("sliders", 14)} <span id="filterToggleLbl">Фильтры</span></button>
      </div>`;

    br.querySelectorAll(".budget-chip").forEach(btn => {
      btn.addEventListener("click", () => {
        br.querySelectorAll(".budget-chip").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        const v = btn.dataset.max ? Number(btn.dataset.max) : null;
        state.maxPrice = v;
        $("fMaxPrice").value = v || "";
        applyFiltersAndRender();
      });
    });
    $("fMinPrice").addEventListener("input", e => {
      state.minPrice = e.target.value ? Number(e.target.value) : null;
      applyFiltersAndRender();
    });
    $("fMaxPrice").addEventListener("input", e => {
      state.maxPrice = e.target.value ? Number(e.target.value) : null;
      br.querySelectorAll(".budget-chip").forEach(b => b.classList.remove("active"));
      applyFiltersAndRender();
    });
    $("fSearch").addEventListener("input", e => {
      state.search = e.target.value;
      applyFiltersAndRender();
    });

    const btnToggleFilters = $("btnToggleFilters");
    if (btnToggleFilters) {
      btnToggleFilters.addEventListener("click", () => {
        const box = $("filterBox");
        if (!box) return;
        const open = box.classList.toggle("filters-open");
        btnToggleFilters.setAttribute("aria-expanded", String(open));
        updateFilterToggleBadge();
      });
    }

    const er = $("extraFilterRow");
    const f1Opts = [...new Set(RAW_DATA.map(d => d.f1).filter(Boolean))].sort();
    const f2Opts = [...new Set(RAW_DATA.map(d => d.f2).filter(Boolean))].sort();
    const f3Html = CFG.f3_label ? `
      <div class="fg"><label for="selF3">${esc(cleanText(CFG.f3_label))}:</label>
        <select id="selF3">${(CFG.f3_options || [["ALL", "Все"]]).map(([v, l]) => `<option value="${esc(v)}">${esc(cleanText(l))}</option>`).join("")}</select>
      </div>` : "";
    er.innerHTML = `
      <div class="fg"><label for="selF1">${esc(cleanText(CFG.f1_label))}:</label>
        <select id="selF1"><option value="ALL">Все</option>${f1Opts.map(v => `<option value="${esc(v)}">${esc(cleanText(v))}</option>`).join("")}</select>
      </div>
      <div class="fg"><label for="selF2">${esc(cleanText(CFG.f2_label))}:</label>
        <select id="selF2"><option value="ALL">Все</option>${f2Opts.map(v => `<option value="${esc(v)}">${esc(cleanText(v))}</option>`).join("")}</select>
      </div>
      ${f3Html}
      <div class="extra-toggles">
        <button type="button" class="pill-btn" id="btnB1">${esc(cleanText(CFG.b1_label))}</button>
        <button type="button" class="pill-btn" id="btnB2">${esc(cleanText(CFG.b2_label))}</button>
        <button type="button" class="pill-btn" id="btnOnlyTrusted">${uiSvg("shield", 14)} Отзывы ≥ 5</button>
        <button type="button" class="pill-btn green-active" id="btnCleanOnly">${uiSvg("check", 14)} Без скама и дублей</button>
        <button type="button" class="btn-sm" id="btnResetFilters" style="margin-left:auto;">${uiSvg("x", 14)} Сброс</button>
      </div>`;

    $("selF1").addEventListener("change", e => { state.f1 = e.target.value; applyFiltersAndRender(); });
    $("selF2").addEventListener("change", e => { state.f2 = e.target.value; applyFiltersAndRender(); });
    const selF3 = $("selF3");
    if (selF3) selF3.addEventListener("change", e => { state.f3 = e.target.value; applyFiltersAndRender(); });
    $("btnB1").addEventListener("click", e => {
      state.b1 = !state.b1;
      e.currentTarget.classList.toggle("accent-active", state.b1);
      applyFiltersAndRender();
    });
    $("btnB2").addEventListener("click", e => {
      state.b2 = !state.b2;
      e.currentTarget.classList.toggle("accent-active", state.b2);
      applyFiltersAndRender();
    });
    $("btnOnlyTrusted").addEventListener("click", e => {
      state.onlyTrusted = !state.onlyTrusted;
      e.currentTarget.classList.toggle("green-active", state.onlyTrusted);
      applyFiltersAndRender();
    });
    $("btnCleanOnly").addEventListener("click", e => {
      state.cleanOnly = !state.cleanOnly;
      e.currentTarget.classList.toggle("green-active", state.cleanOnly);
      applyFiltersAndRender();
    });
    $("btnResetFilters").addEventListener("click", resetFilters);

    const lg = $("chartLegend");
    lg.innerHTML = `<div class="legend-item"><span class="line-sample"></span> Граница Парето</div>
      <div class="legend-item"><span class="dot" style="background:var(--gold);box-shadow:0 0 0 3px var(--gold-soft);"></span> Sweet Spot</div>` +
      Object.entries(colorMap).map(([k, col]) => {
        const safeCol = safeHexColor(col);
        const shape = (k === CFG.diamond_group)
          ? `<span class="diamond" style="background:${safeCol}"></span>`
          : `<span class="dot" style="background:${safeCol}"></span>`;
        return `<div class="legend-item">${shape} ${esc(cleanText(k))}</div>`;
      }).join("");

    const th = $("tableHead");
    th.innerHTML = `<tr>
      <th style="width:72px;cursor:default;">Выбор</th>
      <th data-sort="rank">#</th>
      <th data-sort="n">Модель</th>
      <th data-sort="p">Цена</th>
      <th data-sort="idx">Индекс / Δ</th>
      <th data-sort="grp">${esc(cleanText(CFG.grp_label))}</th>
      <th data-sort="c1">${esc(cleanText(cols[0]))}</th>
      <th data-sort="c2">${esc(cleanText(cols[1]))}</th>
      <th data-sort="c3">${esc(cleanText(cols[2]))}</th>
      <th data-sort="c4">${esc(cleanText(cols[3]))}</th>
      <th data-sort="rev">Отзывы</th>
    </tr>`;
    th.querySelectorAll("th[data-sort]").forEach(el => {
      el.addEventListener("click", () => {
        const col = el.dataset.sort;
        if (col === "rank") state.sortBy = "pareto_first";
        else if (state.sortBy === col) state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
        else { state.sortBy = col; state.sortDir = (col === "p" || col === "n") ? "asc" : "desc"; }
        state.page = 1;
        renderTable();
      });
    });

    $("btnWeights").addEventListener("click", e => {
      const p = $("weightsPanel");
      p.classList.toggle("open");
      e.currentTarget.classList.toggle("accent-active", p.classList.contains("open"));
    });
    $("wTrust").addEventListener("input", e => {
      state.trustWeight = Number(e.target.value);
      $("wTrustVal").textContent = state.trustWeight + "%";
      applyFiltersAndRender();
    });
    $("btnResetWeights").addEventListener("click", () => {
      const pr = presets.find(x => x.id === state.preset) || presets[0];
      state.weights = [...pr.w];
      state.trustWeight = 0;
      $("wTrust").value = 0;
      $("wTrustVal").textContent = "0%";
      renderWeightsGrid();
      applyFiltersAndRender();
    });
    $("btnFavFilter").addEventListener("click", e => {
      state.onlyFav = !state.onlyFav;
      e.currentTarget.classList.toggle("gold-active", state.onlyFav);
      applyFiltersAndRender();
    });
    $("btnMethodology").addEventListener("click", openCatMethodology);
    $("btnWeightsMethodology").addEventListener("click", openCatMethodology);
    $("btnAudit").addEventListener("click", openAuditModal);
  }

  function resetFilters() {
    state.store = "ALL";
    state.segment = "ALL_MAIN";
    state.f1 = "ALL";
    state.f2 = "ALL";
    state.f3 = "ALL";
    state.b1 = false;
    state.b2 = false;
    state.onlyTrusted = false;
    state.onlyFav = false;
    state.onlyPareto = false;
    state.cleanOnly = true;
    state.minPrice = null;
    state.maxPrice = null;
    state.search = "";
    $("selF1").value = "ALL";
    $("selF2").value = "ALL";
    const sf3 = $("selF3");
    if (sf3) sf3.value = "ALL";
    $("fMinPrice").value = "";
    $("fMaxPrice").value = "";
    $("fSearch").value = "";
    view.querySelectorAll(".budget-chip").forEach(b => b.classList.toggle("active", !b.dataset.max));
    ["btnB1", "btnB2", "btnOnlyTrusted", "btnFavFilter", "btnOnlyPareto"].forEach(id => {
      const el = $(id);
      if (el) el.classList.remove("accent-active", "green-active", "gold-active", "red-active");
    });
    const btnClean = $("btnCleanOnly");
    if (btnClean) btnClean.classList.add("green-active");
    applyFiltersAndRender();
  }

  function renderWeightsGrid() {
    const sum = state.weights.reduce((a, b) => a + b, 0) || 1;
    const critList = (METH && METH.criteria) || [];
    const wg = $("weightsGrid");
    wg.innerHTML = scoreLabels.map((lbl, i) => {
      const c = critList[i];
      const tip = c ? `${c.specs} — ${c.anchors}` : "";
      return `
      <div class="w-item">
        <label><span class="${tip ? "has-tip" : ""}" title="${esc(tip)}">${esc(cleanText(lbl))}</span> <span class="wval" id="wv_${i}">${Math.round(state.weights[i] / sum * 100)}%</span></label>
        <input type="range" min="0" max="50" value="${state.weights[i]}" data-wi="${i}" />
      </div>`;
    }).join("");
    wg.querySelectorAll("input[data-wi]").forEach(inp => {
      inp.addEventListener("input", () => {
        state.weights[Number(inp.dataset.wi)] = Number(inp.value);
        state.preset = "custom";
        syncPresetButtons();
        const s = state.weights.reduce((a, b) => a + b, 0) || 1;
        state.weights.forEach((v, idx) => {
          const valEl = $("wv_" + idx);
          if (valEl) valEl.textContent = Math.round(v / s * 100) + "%";
        });
        applyFiltersAndRender();
      });
    });
  }

  function renderConstraintBanner() {
    const banner = $("presetConstraintBanner");
    const pr = getActivePreset();
    if (!pr || !pr.constraints) {
      banner.style.display = "none";
      banner.innerHTML = "";
      return;
    }
    const note = cleanText(pr.constraint_note || "Активны ограничения совместимости пресета");
    let favHiddenNote = "";
    if (state.onlyFav && state.favorites.size) {
      let hiddenFavs = 0;
      for (const d of computed) {
        if (state.favorites.has(d.id) && !matchesPresetConstraints(d, pr)) hiddenFavs++;
      }
      if (hiddenFavs > 0) {
        favHiddenNote = ` · из избранного скрыто несовместимых: ${hiddenFavs}`;
      }
    }
    banner.style.display = "flex";
    banner.innerHTML = `<span class="constraint-msg">${uiSvg("lock", 14)}<span><strong>Совместимость «${esc(cleanText(pr.label))}»:</strong> ${esc(note)}${esc(favHiddenNote)}</span></span>
      <button type="button" id="btnClearPresetLock">Снять ограничение</button>`;
    $("btnClearPresetLock").addEventListener("click", () => {
      const firstBtn = view.querySelector("#presetBar [data-preset]");
      if (firstBtn) firstBtn.click();
    });
  }

  function renderStoreBar() {
    const bar = $("storeBar");
    if (!HAS_MULTI_STORES) {
      bar.style.display = "none";
      return;
    }
    const activePr = getActivePreset();
    const counts = { ALL: 0 };
    for (const st of AVAILABLE_STORES) counts[st] = 0;
    for (const d of computed) {
      if (!passesClean(d) || !d.main || !matchesPresetConstraints(d, activePr)) continue;
      counts.ALL++;
      if (d.st && counts[d.st] != null) counts[d.st]++;
    }
    bar.style.display = "flex";
    const pills = [{ id: "ALL", lbl: "Все", cnt: counts.ALL, dot: "" }];
    for (const st of AVAILABLE_STORES) {
      const m = storeMeta(st);
      pills.push({ id: st, lbl: m.short, cnt: counts[st] || 0, dot: m.bg });
    }
    bar.innerHTML = `<span class="store-lbl">Магазин:</span>` +
      pills.map(p =>
        `<button type="button" class="store-pill ${state.store === p.id ? "active" : ""}" data-store="${esc(p.id)}">${p.dot ? `<span class="sdot" style="background:${p.dot};"></span>` : ""}${esc(p.lbl)} <span class="scnt">${p.cnt}</span></button>`
      ).join("");
    bar.querySelectorAll("[data-store]").forEach(btn => {
      btn.addEventListener("click", () => {
        state.store = btn.dataset.store;
        applyFiltersAndRender();
      });
    });
  }

  function renderSegmentBar() {
    const counts = {};
    let mainCnt = 0;
    const activePr = getActivePreset();
    for (const d of computed) {
      if (!passesClean(d)) continue;
      if (state.store !== "ALL" && (d.st || "Kaspi.kz") !== state.store) continue;
      if (!matchesPresetConstraints(d, activePr)) continue;
      if (d.main) mainCnt++;
      counts[d.seg] = (counts[d.seg] || 0) + 1;
    }
    if (state.segment !== "ALL_MAIN" && !(counts[state.segment] > 0)) {
      state.segment = "ALL_MAIN";
    }
    const bar = $("segmentBar");
    const segs = [
      { id: "ALL_MAIN", label: cleanText(CFG.all_main_label || "Все модели") },
      ...segments.map(s => ({ id: s.id, label: cleanText(s.label) })),
    ];
    bar.innerHTML = segs.map(s => {
      const cnt = s.id === "ALL_MAIN" ? mainCnt : (counts[s.id] || 0);
      if (s.id !== "ALL_MAIN" && cnt === 0) return "";
      return `<button type="button" class="seg-tab ${state.segment === s.id ? "active" : ""}" data-seg="${esc(s.id)}">${esc(s.label)} <span class="cnt">${cnt}</span></button>`;
    }).join("");
    bar.querySelectorAll(".seg-tab").forEach(btn => {
      btn.addEventListener("click", () => {
        state.segment = btn.dataset.seg;
        applyFiltersAndRender();
      });
    });
  }

  function updateFilterToggleBadge() {
    const lbl = $("filterToggleLbl");
    const btn = $("btnToggleFilters");
    if (!lbl || !btn) return;
    let cnt = 0;
    if (state.f1 !== "ALL") cnt++;
    if (state.f2 !== "ALL") cnt++;
    if (state.f3 !== "ALL") cnt++;
    if (state.b1) cnt++;
    if (state.b2) cnt++;
    if (state.onlyTrusted) cnt++;
    if (!state.cleanOnly) cnt++;
    if (state.minPrice != null && state.minPrice !== "") cnt++;
    const chipMaxMatch = budgetChips.some(b => Number(b.val) === Number(state.maxPrice));
    if (state.maxPrice != null && state.maxPrice !== "" && !chipMaxMatch) cnt++;
    lbl.textContent = cnt > 0 ? `Фильтры (${cnt})` : "Фильтры";
    const isOpen = $("filterBox")?.classList.contains("filters-open");
    btn.classList.toggle("accent-active", Boolean(isOpen || cnt > 0));
  }

  function applyFiltersAndRender() {
    if (disposed) return;
    recomputeScores();
    syncPresetButtons();
    renderConstraintBanner();
    renderStoreBar();
    renderSegmentBar();
    updateFilterToggleBadge();
    const activePr = getActivePreset();
    const q = state.search.trim().toLowerCase();

    filtered = computed.filter(d => {
      if (state.onlyFav && !state.favorites.has(d.id)) return false;
      if (!passesClean(d) && !state.onlyFav) return false;
      if (state.store !== "ALL" && (d.st || "Kaspi.kz") !== state.store) return false;
      if (!matchesPresetConstraints(d, activePr)) return false;
      if (state.segment === "ALL_MAIN") { if (!d.main) return false; }
      else if (d.seg !== state.segment) return false;

      if (state.f1 !== "ALL" && d.f1 !== state.f1) return false;
      if (state.f2 !== "ALL" && d.f2 !== state.f2) return false;
      if (state.f3 !== "ALL") {
        if (state.f3.startsWith("!")) { if (d.f3 === state.f3.slice(1)) return false; }
        else if (d.f3 !== state.f3) return false;
      }
      if (state.b1 && !d.b1) return false;
      if (state.b2 && !d.b2) return false;
      if (state.onlyTrusted && (d.rev < 5 || d.rat < 4.5)) return false;
      if (state.minPrice && d.p < state.minPrice) return false;
      if (state.maxPrice && d.p > state.maxPrice) return false;

      if (q) {
        const hay = (d.n + " " + d.b + " " + (d.st || "") + " " + d.grp + " " + d.c1 + " " + d.c2 + " " + d.c3 + " " + d.c4 + " " + d.seg + " " + (d.hl || "")).toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const sorted = [...filtered].sort((a, b) => a.p - b.p || b.idx - a.idx);
    let maxIdx = -1;
    paretoList = [];
    for (const item of sorted) {
      if (item.idx > maxIdx) {
        item.pareto = true;
        item.deltaP = 0;
        paretoList.push(item);
        maxIdx = item.idx;
      } else {
        item.pareto = false;
        item.deltaP = Math.round((maxIdx - item.idx) * 10) / 10;
      }
    }

    sweetSpotItem = null;
    if (paretoList.length >= 2) {
      const lps = paretoList.map(d => Math.log10(Math.max(10, d.p)));
      const idxs = paretoList.map(d => d.idx);
      const minLP = Math.min(...lps);
      const maxLP = Math.max(...lps);
      const minI = Math.min(...idxs);
      const maxI = Math.max(...idxs);
      let bestKnee = -999;
      for (let i = 0; i < paretoList.length; i++) {
        const d = paretoList[i];
        const normP = maxLP > minLP ? (lps[i] - minLP) / (maxLP - minLP) : 0;
        const normI = maxI > minI ? (idxs[i] - minI) / (maxI - minI) : 1;
        const revBonus = d.rev >= 15 ? 0.06 : (d.rev >= 4 ? 0.03 : 0);
        const knee = normI - 0.72 * normP + revBonus;
        if (knee > bestKnee) { bestKnee = knee; sweetSpotItem = d; }
      }
    } else if (paretoList.length === 1) {
      sweetSpotItem = paretoList[0];
    }

    state.page = 1;
    $("favCount").textContent = state.favorites.size;
    const subTxt =
      `${fmtNum(AUDIT.clean_main_models)} чистых из ${fmtNum(AUDIT.total_models)} моделей` +
      (AUDIT.data_updated_at ? ` · цены на ${AUDIT.data_updated_at}` : "") +
      (AUDIT.summary_note ? ` · ${cleanText(AUDIT.summary_note)}` : "");
    const subEl = $("headerSubtitle");
    subEl.textContent = subTxt;
    subEl.title = subTxt;

    renderPicks();
    renderChart();
    renderTable();
    renderCompareTray();
  }

  function renderPicks() {
    const bestMax = [...filtered].sort((a, b) => b.idx - a.idx || a.p - b.p)[0];
    const peopleChoice = [...filtered]
      .filter(d => d.rev >= 15 && d.rat >= 4.7)
      .sort((a, b) => (b.idx - Math.log10(Math.max(10, b.p)) * 8) - (a.idx - Math.log10(Math.max(10, a.p)) * 8))[0]
      || [...filtered].filter(d => d.rev >= 5).sort((a, b) => b.idx - a.idx)[0];
    const prices = filtered.map(d => d.p).sort((a, b) => a - b);
    const medP = prices.length ? prices[Math.floor(prices.length / 2)] : null;
    const minP = prices.length ? prices[0] : null;
    const maxP = prices.length ? prices[prices.length - 1] : null;

    function cardHTML(cls, lbl, dotCol, item, empty, isSweet) {
      const tagHTML = `<div class="pick-tag ${cls}"><span class="sdot" style="background:${dotCol};"></span>${esc(lbl)}</div>`;
      if (!item) return `<div class="pick-card static">${tagHTML}<div class="pick-specs">${esc(empty)}</div></div>`;
      const scoreCls = isSweet ? "sweet" : (item.pareto ? "pareto" : "");
      const specsParts = [HAS_MULTI_STORES && item.st ? storeMeta(item.st).short : "", cleanText(item.grp), cleanText(item.c1), cleanText(item.c2)].filter(Boolean).join(" · ");
      const rev = Number(item.rev) || 0;
      const rat = Number(item.rat) || 0;
      const revBit = rev > 0 ? `<span class="rev-inline" style="flex-shrink:0;"><span class="star-ico">${starSvg(12, true)}</span>${rat.toFixed(1)} (${fmtInt(rev)})</span>` : "0 отз.";
      return `<div class="pick-card" data-open="${esc(item.id)}">
        ${tagHTML}
        <div class="pick-title" title="${esc(item.n)}">${esc(item.n)}</div>
        <div class="pick-meta">
          <div class="pick-price">${fmtPrice(item.p)} ₸</div>
          <div class="pick-score ${scoreCls}">${item.idx.toFixed(1)} / 100<span class="cal-bar" style="width:${Math.min(100, item.idx)}%;"></span></div>
        </div>
        <div class="pick-specs"><span style="overflow:hidden;text-overflow:ellipsis;">${esc(specsParts)}</span> · ${revBit}</div>
      </div>`;
    }

    const grid = $("picksGrid");
    grid.innerHTML =
      cardHTML("gold", "Sweet Spot · колено Парето", "var(--gold)", sweetSpotItem, "Нет моделей", true) +
      cardHTML("blue", "Максимум индекса", "var(--accent)", bestMax, "Нет моделей", false) +
      cardHTML("green", "Народный выбор", "var(--green)", peopleChoice, "Нет моделей с ≥5 отз.", false) +
      `<div class="pick-card static">
        <div class="pick-tag muted">Сводка выборки</div>
        <div class="pick-specs mono">${minP != null ? `${fmtPrice(minP)} – ${fmtPrice(maxP)} ₸` : "Нет диапазона"}</div>
        <div class="pick-meta">
          <div class="pick-price">${fmtNum(filtered.length)} <span class="unit">моделей</span></div>
          <div class="pick-score pareto-pill">Парето: ${paretoList.length}</div>
        </div>
        <div class="pick-specs mono">Медиана: ${medP ? fmtPrice(medP) + " ₸" : "—"} · ${state.segment === "ALL_MAIN" ? "Все сегменты" : esc(cleanText(state.segment))}</div>
      </div>`;
    grid.querySelectorAll(".pick-card[data-open]").forEach(el => {
      el.addEventListener("click", () => openInspector(el.dataset.open));
    });
  }

  function getYVal(d) {
    if (state.yAxis === "idx") return d.idx;
    if (state.yAxis === "tr") return d.tr;
    if (state.yAxis === "m1") return d.m1 || 0;
    if (state.yAxis === "m2") return d.m2 || 0;
    return d.idx;
  }

  function renderChart() {
    if (disposed) return;
    const canvas = $("paretoCanvas");
    if (!canvas) return;
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.scale(dpr, dpr);
    const tv = themeVars();
    const W = rect.width;
    const H = rect.height;
    const isNarrow = W < 520;
    const pad = isNarrow ? { l: 42, r: 12, t: 14, b: 36 } : { l: 58, r: 24, t: 20, b: 42 };
    const plotW = W - pad.l - pad.r;
    const plotH = H - pad.t - pad.b;

    ctx.clearRect(0, 0, W, H);
    if (!filtered.length) {
      ctx.fillStyle = tv.muted;
      ctx.font = `500 13px ${tv.fontSans}`;
      ctx.textAlign = "center";
      ctx.fillText("По текущим фильтрам моделей нет — ослабьте условия или нажмите «Сброс»", W / 2, H / 2);
      plottedPoints = [];
      return;
    }

    const scaleSrc = (state.onlyPareto && paretoList.length) ? paretoList : filtered;
    const prices = scaleSrc.map(d => d.p);
    const minP = Math.max(1000, Math.min(...prices) * 0.88);
    const maxP = Math.max(minP * 1.15, Math.max(...prices) * 1.12);
    const yVals = scaleSrc.map(getYVal);
    let minY = Math.min(...yVals);
    let maxY = Math.max(...yVals);
    if (state.yAxis === "idx" || state.yAxis === "tr") {
      minY = Math.max(0, Math.floor((minY - 6) / 10) * 10);
      maxY = Math.min(102, Math.ceil((maxY + 8) / 10) * 10);
    } else {
      const sp = Math.max(5, maxY - minY);
      minY = Math.max(0, minY - sp * 0.08);
      maxY = maxY + sp * 0.12;
    }
    if (maxY <= minY) maxY = minY + 10;

    const xScale = p => state.logScale
      ? pad.l + ((Math.log10(Math.max(1, p)) - Math.log10(minP)) / (Math.log10(maxP) - Math.log10(minP))) * plotW
      : pad.l + ((p - minP) / (maxP - minP)) * plotW;
    const yScale = y => pad.t + plotH - ((y - minY) / (maxY - minY)) * plotH;

    // Grid Y
    ctx.strokeStyle = tv.chartGrid;
    ctx.lineWidth = 1;
    ctx.fillStyle = tv.chartAxis;
    ctx.font = `400 11px ${tv.fontMono}`;
    ctx.textAlign = "right";
    const yTickSteps = isNarrow ? 4 : 6;
    for (let i = 0; i <= yTickSteps; i++) {
      const yv = minY + (maxY - minY) * (i / yTickSteps);
      const py = Math.round(yScale(yv)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(pad.l, py);
      ctx.lineTo(W - pad.r, py);
      ctx.stroke();
      ctx.fillText(Math.round(yv).toString(), pad.l - (isNarrow ? 6 : 10), py + 4);
    }

    // Grid X
    const allTicks = [3000, 5000, 10000, 15000, 25000, 40000, 60000, 100000, 150000, 250000, 400000, 600000, 1000000, 1500000, 2500000];
    let ticks = state.logScale
      ? allTicks.filter(t => t >= minP * 0.95 && t <= maxP * 1.04)
      : Array.from({ length: isNarrow ? 4 : 6 }, (_, i) => Math.round(minP + (maxP - minP) * (i / (isNarrow ? 3 : 5))));
    if (ticks.length < 3) {
      ticks = Array.from({ length: isNarrow ? 4 : 5 }, (_, i) => Math.round(minP * Math.pow(maxP / minP, i / (isNarrow ? 3 : 4))));
    }
    ctx.textAlign = "center";
    let lastTickX = -999;
    for (const t of ticks) {
      const px = Math.round(xScale(t)) + 0.5;
      if (isNarrow && px - lastTickX < 48) continue;
      lastTickX = px;
      ctx.beginPath();
      ctx.moveTo(px, pad.t);
      ctx.lineTo(px, H - pad.b);
      ctx.stroke();
      const lbl = t >= 1000000 ? (t / 1000000).toFixed(1) + "M" : Math.round(t / 1000) + "k";
      ctx.fillText(lbl + (isNarrow ? "" : " ₸"), px, H - pad.b + 16);
    }

    // Axis Titles
    const yOpt = yAxes.find(y => y.id === state.yAxis) || yAxes[0];
    ctx.fillStyle = tv.muted;
    ctx.font = `500 ${isNarrow ? 11 : 12}px ${tv.fontSans}`;
    ctx.fillText("Цена (₸)", pad.l + plotW / 2, H - 8);
    ctx.save();
    ctx.translate(isNarrow ? 11 : 14, pad.t + plotH / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillText(cleanText(yOpt.label), 0, 0);
    ctx.restore();

    plottedPoints = [];
    const cmpSet = new Set(state.compare);

    if (!state.onlyPareto) {
      for (const d of filtered) {
        if (d.pareto) continue;
        const x = xScale(d.p);
        const y = yScale(getYVal(d));
        plottedPoints.push({ x, y, d, r: 5 });
        const col = safeHexColor(colorMap[d.grp], tv.muted);
        ctx.save();
        if (d.grp === CFG.diamond_group) {
          ctx.translate(x, y);
          ctx.rotate(Math.PI / 4);
          ctx.globalAlpha = 0.85;
          ctx.fillStyle = col;
          ctx.fillRect(-3.8, -3.8, 7.6, 7.6);
          ctx.globalAlpha = 1;
          ctx.strokeStyle = tv.card;
          ctx.lineWidth = 0.9;
          ctx.strokeRect(-3.8, -3.8, 7.6, 7.6);
        } else {
          ctx.beginPath();
          ctx.arc(x, y, 3.6, 0, Math.PI * 2);
          ctx.globalAlpha = 0.48;
          ctx.fillStyle = col;
          ctx.fill();
        }
        ctx.restore();
      }
    }

    // Pareto line & dots render regardless of state.yAxis (regression #4)
    if (paretoList.length > 1) {
      ctx.save();
      ctx.beginPath();
      paretoList.forEach((d, i) => {
        const x = xScale(d.p);
        const y = yScale(getYVal(d));
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      if (state.yAxis === "idx") {
        ctx.strokeStyle = tv.pareto;
        ctx.lineWidth = 2;
      } else {
        ctx.setLineDash([5, 4]);
        ctx.strokeStyle = tv.pareto;
        ctx.globalAlpha = 0.52;
        ctx.lineWidth = 1.5;
      }
      ctx.stroke();
      ctx.restore();
    }
    for (const d of paretoList) {
      const x = xScale(d.p);
      const y = yScale(getYVal(d));
      plottedPoints.push({ x, y, d, r: 8 });
      const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
      if (isSweet) {
        ctx.save();
        ctx.beginPath();
        ctx.arc(x, y, 10.5, 0, Math.PI * 2);
        ctx.globalAlpha = 0.18;
        ctx.fillStyle = tv.gold;
        ctx.fill();
        ctx.globalAlpha = 1;
        ctx.strokeStyle = tv.gold;
        ctx.lineWidth = 1.6;
        ctx.stroke();
        ctx.restore();
      }
      ctx.beginPath();
      ctx.arc(x, y, 5, 0, Math.PI * 2);
      ctx.fillStyle = isSweet ? tv.gold : tv.pareto;
      ctx.fill();
      ctx.strokeStyle = tv.card;
      ctx.lineWidth = 1.6;
      ctx.stroke();
    }

    const ringSrc = state.onlyPareto ? paretoList : filtered;
    for (const d of ringSrc) {
      if (cmpSet.has(d.id) || state.favorites.has(d.id)) {
        const x = xScale(d.p);
        const y = yScale(getYVal(d));
        ctx.beginPath();
        ctx.arc(x, y, 8.5, 0, Math.PI * 2);
        ctx.strokeStyle = cmpSet.has(d.id) ? tv.text : tv.gold;
        ctx.lineWidth = 2;
        ctx.stroke();
      }
    }

    if (state.showLabels && paretoList.length) {
      const placedBoxes = [];
      const labeledCoords = [];
      ctx.font = `500 11px ${tv.fontSans}`;
      const priority = [];
      if (sweetSpotItem) priority.push(sweetSpotItem);
      priority.push(paretoList[paretoList.length - 1]);
      if (paretoList.length > 2) priority.push(paretoList[0]);
      for (let i = paretoList.length - 2; i >= 1; i--) priority.push(paretoList[i]);
      const seen = new Set();

      for (const d of priority) {
        if (seen.has(d.id)) continue;
        seen.add(d.id);
        const x = xScale(d.p);
        const y = yScale(getYVal(d));
        const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
        const minCoordDist = isNarrow ? 68 : 42;
        if (!isSweet && labeledCoords.some(c => Math.hypot(c.x - x, c.y - y) < minCoordDist)) continue;
        let shortN = d.n.replace(/\s*(черный|белый|серый|серебристый|синий|розовый|золотой|зеленый|фиолетовый|оранжевый|красный)\b/gi, "").trim();
        const maxLen = isNarrow ? 14 : 23;
        if (shortN.length > maxLen) shortN = shortN.slice(0, maxLen - 1) + "…";
        const txt = `${shortN} · ${Math.round(d.p / 1000)}k`;
        const tw = ctx.measureText(txt).width + 12;
        const th = 20;
        const cands = [
          { bx: x - tw - 12, by: y - th - 10 },
          { bx: x + 12, by: y - th - 10 },
          { bx: x + 12, by: y + 10 },
          { bx: x - tw - 12, by: y + 10 },
          { bx: x - tw / 2, by: y - th - 14 },
          { bx: x - tw / 2, by: y + 14 },
        ];
        let chosen = null;
        const boxGap = isNarrow ? 12 : 10;
        for (const c of cands) {
          if (c.bx < pad.l + 6 || c.bx + tw > W - pad.r - 4 || c.by < pad.t + 4 || c.by + th > H - pad.b - 4) continue;
          if (!placedBoxes.some(b => !(c.bx + tw + boxGap < b.bx || c.bx > b.bx + b.tw + boxGap || c.by + th + 8 < b.by || c.by > b.by + b.th + 8))) {
            chosen = c;
            break;
          }
        }
        if (!chosen || placedBoxes.length >= (isNarrow ? 4 : 9)) continue;
        placedBoxes.push({ ...chosen, tw, th });
        labeledCoords.push({ x, y });

        ctx.save();
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(chosen.bx + (chosen.bx > x ? 0 : tw), chosen.by + th / 2);
        ctx.strokeStyle = isSweet ? tv.gold : tv.pareto;
        ctx.globalAlpha = 0.55;
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.restore();

        ctx.fillStyle = tv.chartLabelBg;
        ctx.strokeStyle = isSweet ? tv.gold : tv.pareto;
        ctx.lineWidth = 1;
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(chosen.bx, chosen.by, tw, th, 6);
        else ctx.rect(chosen.bx, chosen.by, tw, th);
        ctx.fill();
        ctx.save();
        ctx.globalAlpha = 0.45;
        ctx.stroke();
        ctx.restore();

        ctx.fillStyle = isSweet ? tv.gold : tv.chartLabelFg;
        ctx.textAlign = "left";
        ctx.fillText(txt, chosen.bx + 6, chosen.by + 13.5);
      }
    }
  }

  function findChartPoint(clientX, clientY, isTouch) {
    const canvasEl = $("paretoCanvas");
    const rect = canvasEl.getBoundingClientRect();
    const mx = clientX - rect.left;
    const my = clientY - rect.top;
    const hitRadius = (rect.width < 640 || isTouch) ? 22 : 12;
    const paretoPriorityRadius = (rect.width < 640 || isTouch) ? 24 : 13;
    let best = null;
    let bestDist = hitRadius;
    for (const pt of plottedPoints) {
      const dist = Math.hypot(pt.x - mx, pt.y - my);
      if (dist < bestDist || (pt.d.pareto && dist < paretoPriorityRadius && (!best || !best.d.pareto))) {
        bestDist = dist;
        best = pt;
      }
    }
    return { best, rect };
  }

  function bindChartEvents() {
    const canvasEl = $("paretoCanvas");
    const tooltipEl = $("tooltip");
    canvasEl.addEventListener("pointerdown", e => {
      lastPointerType = e.pointerType || "mouse";
    });
    canvasEl.addEventListener("pointermove", e => {
      if (e.pointerType === "touch") {
        hoveredPoint = null;
        tooltipEl.classList.remove("visible");
        return;
      }
      lastPointerType = e.pointerType || "mouse";
      const { best, rect } = findChartPoint(e.clientX, e.clientY, false);
      hoveredPoint = best;
      if (best) {
        canvasEl.style.cursor = "pointer";
        const d = best.d;
        const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
        let badges = "";
        if (HAS_MULTI_STORES && d.st) badges += `<span class="tt-badge"><span class="sdot" style="background:${storeMeta(d.st).bg};"></span>${esc(d.st)}</span>`;
        if (isSweet) badges += `<span class="tt-badge"><span class="sdot" style="background:var(--gold);"></span>Sweet Spot</span>`;
        if (d.pareto) badges += `<span class="tt-badge"><span class="sdot" style="background:var(--pareto);"></span>Парето</span>`;
        badges += `<span class="tt-badge"><span class="sdot" style="background:${safeHexColor(colorMap[d.grp])};"></span>${esc(cleanText(d.grp))}</span>`;
        if (d.hl) badges += `<span class="tt-badge">${esc(cleanText(d.hl))}</span>`;
        const psuRow = d.psu
          ? `<span>Блок питания:</span><strong>${d.psu === "встроенный" ? "Встроенный" : (d.psu === "внешний" ? "Внешний" : "Не указано")}${d.psus && d.psu !== "не указано" ? " (" + esc(cleanText(d.psus)) + ")" : ""}</strong>`
          : "";
        const cm = confMeta(d);
        tooltipEl.innerHTML = `
          <div class="tt-badges">${badges}</div>
          <div class="tt-title">${esc(d.n)}</div>
          <div class="tt-grid">
            <span>Цена:</span><strong class="mono">${fmtPrice(d.p)} ₸</strong>
            <span>Индекс:</span><strong class="mono">${d.idx.toFixed(1)} / 100 ${d.pareto ? "(лидер)" : `(−${d.deltaP} до Парето)`}</strong>
            <span>${esc(cleanText(cols[0]))}:</span><strong>${esc(cleanText(d.c1) || "—")}</strong>
            <span>${esc(cleanText(cols[1]))}:</span><strong>${esc(cleanText(d.c2) || "—")}</strong>
            <span>${esc(cleanText(cols[2]))}:</span><strong>${esc(cleanText(d.c3) || "—")}</strong>
            <span>${esc(cleanText(cols[3]))}:</span><strong>${esc(cleanText(d.c4) || "—")}</strong>
            ${psuRow}
            <span>Достоверность:</span><strong><span class="sdot" style="background:${cm.dot};margin-right:6px;"></span>${esc(cm.label)}</strong>
            <span>Отзывы:</span><strong class="mono">${(Number(d.rev) || 0) > 0 ? (Number(d.rat) || 0).toFixed(1) + " (" + fmtInt(Number(d.rev) || 0) + " отз.)" : "нет"} · доверие ${fmtTrust(d.tr)}</strong>
          </div>
          <div class="tt-hint">Клик для подробного разбора →</div>`;
        let tx = best.x + 14;
        let ty = best.y - 24;
        if (tx + 328 > rect.width) tx = best.x - 334;
        if (tx < 4) tx = 4;
        if (ty + 240 > rect.height) ty = rect.height - 244;
        if (ty < 4) ty = 4;
        tooltipEl.style.left = tx + "px";
        tooltipEl.style.top = ty + "px";
        tooltipEl.classList.add("visible");
      } else {
        canvasEl.style.cursor = "crosshair";
        tooltipEl.classList.remove("visible");
      }
    });
    canvasEl.addEventListener("pointerleave", () => {
      hoveredPoint = null;
      tooltipEl.classList.remove("visible");
    });
    canvasEl.addEventListener("click", e => {
      const isTouch = lastPointerType === "touch";
      if (isTouch) tooltipEl.classList.remove("visible");
      const { best } = findChartPoint(e.clientX, e.clientY, isTouch);
      if (best) openInspector(best.d.id);
      else if (hoveredPoint && !isTouch) openInspector(hoveredPoint.d.id);
    });
  }

  function getSortedList() {
    const list = state.onlyPareto ? [...paretoList] : [...filtered];
    const dir = state.sortDir === "asc" ? 1 : -1;
    list.sort((a, b) => {
      switch (state.sortBy) {
        case "pareto_first":
          if (a.pareto !== b.pareto) return a.pareto ? -1 : 1;
          return a.p - b.p || b.idx - a.idx;
        case "idx_desc": return b.idx - a.idx || a.p - b.p;
        case "value_desc": return (b.idx / Math.log10(Math.max(10, b.p))) - (a.idx / Math.log10(Math.max(10, a.p)));
        case "price_asc": return a.p - b.p || b.idx - a.idx;
        case "rev_desc": return b.rev - a.rev || b.idx - a.idx;
        case "tr_desc": return b.tr - a.tr || b.idx - a.idx;
        case "n": return a.n.localeCompare(b.n) * dir;
        case "p": return (a.p - b.p) * dir;
        case "idx": return (a.idx - b.idx) * dir;
        case "grp": return a.grp.localeCompare(b.grp) * dir;
        case "c1": return String(a.c1 || "").localeCompare(String(b.c1 || "")) * dir;
        case "c2": return String(a.c2 || "").localeCompare(String(b.c2 || "")) * dir;
        case "c3": return String(a.c3 || "").localeCompare(String(b.c3 || "")) * dir;
        case "c4": return String(a.c4 || "").localeCompare(String(b.c4 || "")) * dir;
        case "rev": return (a.rev - b.rev) * dir;
        default: return a.p - b.p;
      }
    });
    return list;
  }

  function renderTable() {
    if (disposed) return;
    const list = getSortedList();
    const total = list.length;
    const totalPages = Math.max(1, Math.ceil(total / state.pageSize));
    if (state.page > totalPages) state.page = totalPages;
    const start = (state.page - 1) * state.pageSize;
    const slice = list.slice(start, start + state.pageSize);
    const cmpSet = new Set(state.compare);

    $("tableCount").textContent = `Показано ${fmtNum(total)} моделей · на границе Парето: ${paretoList.length}`;
    $("pageInfo").textContent = total
      ? `Стр. ${state.page} из ${totalPages} (${start + 1}–${Math.min(start + state.pageSize, total)} из ${total})`
      : "Нет результатов";
    $("prevPage").disabled = state.page <= 1;
    $("nextPage").disabled = state.page >= totalPages;

    const tbody = $("tableBody");
    tbody.innerHTML = slice.map((d, idx) => {
      const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
      const col = safeHexColor(colorMap[d.grp]);
      let tags = "";
      if (HAS_MULTI_STORES && d.st) tags += storeBadge(d);
      if (isSweet) tags += `<span class="tag tag-sweet"><span class="sdot" style="background:var(--gold);"></span>Sweet Spot</span>`;
      if (d.pareto) tags += `<span class="tag tag-pareto"><span class="sdot" style="background:var(--pareto);"></span>Парето</span>`;
      if (d.hl) {
        const hlTxt = cleanText(d.hl);
        const hlCls = /SMR/i.test(hlTxt) ? "tag-warn" : "tag-blue";
        tags += `<span class="tag ${hlCls}">${esc(hlTxt)}</span>`;
      }
      if (d.psu === "встроенный") tags += `<span class="tag tag-psu-in" title="Источник: ${esc(cleanText(d.psus || ""))}">Встр. БП</span>`;
      else if (d.psu === "внешний") tags += `<span class="tag tag-psu-ex" title="Источник: ${esc(cleanText(d.psus || ""))}">Внешн. БП</span>`;
      if (d.cv && Number(d.cv) > 1) tags += `<span class="tag tag-dup">${fmtInt(Number(d.cv) || 0)} цв.</span>`;
      if (d.cf && d.cf !== "high") {
        const cm = confMeta(d);
        tags += `<span class="tag ${cm.cls}" title="${esc(cleanText(d.cfn || ""))}"><span class="sdot" style="background:${cm.dot};"></span>${esc(cm.short)}</span>`;
      }
      if (d.fl && d.fl.some(f => f.includes("scam") || f.includes("fake") || f.includes("fixed"))) {
        tags += `<span class="tag tag-warn">${uiSvg("alert", 12)} аудит</span>`;
      }
      if (d.dup && d.twp) tags += `<span class="tag tag-dup">дубль (есть ${fmtPrice(d.twp)} ₸)</span>`;

      const revCol = `${revStarsHTML(d)}<span class="rev-sep" aria-hidden="true">·</span><div style="font-size:12px;color:var(--muted);">дов. ${fmtTrust(d.tr)}</div>`;
      const smShort = storeMeta(d.st).short;
      const isFav = state.favorites.has(d.id);

      return `<tr data-id="${esc(d.id)}" class="${state.activeId === d.id ? "selected-row" : ""}">
        <td class="c-actions"><div style="display:flex;gap:4px;">
          <button type="button" class="icon-btn ${cmpSet.has(d.id) ? "cmp-on" : ""}" data-cmp="${esc(d.id)}" title="Сравнить (до 4)" aria-label="Сравнить">${uiSvg("scale", 14)}<span class="mobile-act-lbl">${cmpSet.has(d.id) ? "В сравн." : "Сравнить"}</span></button>
          <button type="button" class="icon-btn ${isFav ? "fav-on" : ""}" data-fav="${esc(d.id)}" title="В избранное" aria-label="В избранное">${starSvg(14, isFav)}<span class="mobile-act-lbl">${isFav ? "В избр." : "Избр."}</span></button>
          <a class="icon-btn mobile-only-link" href="${esc(safeUrl(d.u))}" target="_blank" rel="noopener" aria-label="Открыть на ${esc(storeLabel(d))}">${esc(smShort)} ${uiSvg("ext", 13)}</a>
        </div></td>
        <td class="num c-rank" style="color:var(--muted);">${start + idx + 1}</td>
        <td class="c-model" style="max-width:280px;"><span class="model-name">${esc(d.n)}</span><div class="model-sub">${tags}</div></td>
        <td class="num c-price" style="font-weight:500;">${fmtPrice(d.p)} ₸</td>
        <td class="c-idx">
          <div class="bar-cell">
            <span class="idx-val">${d.idx.toFixed(1)}<span class="den"> / 100</span></span>
          </div>
          <div class="bar-track" style="margin-top:4px;"><div class="bar-fill ${d.pareto ? "pareto" : ""}" style="width:${Math.min(100, d.idx)}%"></div></div>
          ${!d.pareto && d.deltaP > 0 ? `<span class="delta-bad" title="Отставание от границы Парето">−${d.deltaP} до Парето</span>` : ""}
        </td>
        <td class="c-grp"><span class="cat-pill"><span class="sdot" style="background:${col};"></span>${esc(cleanText(d.grp))}</span></td>
        <td class="c-spec c-s1" data-label="${esc(cleanText(cols[0]))}" style="max-width:140px;font-weight:500;">${esc(cleanText(d.c1) || "—")}</td>
        <td class="c-spec c-s2" data-label="${esc(cleanText(cols[1]))}" style="max-width:130px;">${esc(cleanText(d.c2) || "—")}</td>
        <td class="c-spec c-s3" data-label="${esc(cleanText(cols[2]))}" style="max-width:130px;color:var(--muted);">${esc(cleanText(d.c3) || "—")}</td>
        <td class="c-spec c-s4" data-label="${esc(cleanText(cols[3]))}" style="max-width:130px;color:var(--muted);">${esc(cleanText(d.c4) || "—")}</td>
        <td class="num c-rev">${revCol}</td>
      </tr>`;
    }).join("");

    tbody.querySelectorAll("td.c-actions").forEach(td => td.addEventListener("click", e => e.stopPropagation()));
    tbody.querySelectorAll("tr[data-id]").forEach(tr => tr.addEventListener("click", () => openInspector(tr.dataset.id)));
    tbody.querySelectorAll("button[data-cmp]").forEach(b => b.addEventListener("click", () => toggleCompare(b.dataset.cmp)));
    tbody.querySelectorAll("button[data-fav]").forEach(b => b.addEventListener("click", () => toggleFav(b.dataset.fav)));
  }

  function openInspector(id) {
    const d = computed.find(x => x.id === id);
    if (!d) return;
    state.activeId = id;
    const { hw, tr } = getNormalizedWeights();
    const isCmp = state.compare.includes(id);
    const isFav = state.favorites.has(id);
    const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
    const col = safeHexColor(colorMap[d.grp]);
    const trNum = Number(d.tr) || 0;
    const revNum = Number(d.rev) || 0;
    const ratNum = Number(d.rat) || 0;

    let badges = `${storeBadge(d)}<span class="cat-pill"><span class="sdot" style="background:${col};"></span>${esc(cleanText(d.grp))}</span>`;
    badges += `<span class="tag">${esc(cleanText(d.seg))}</span>`;
    if (isSweet) badges += `<span class="tag tag-sweet"><span class="sdot" style="background:var(--gold);"></span>Sweet Spot</span>`;
    if (d.pareto) badges += `<span class="tag tag-pareto"><span class="sdot" style="background:var(--pareto);"></span>Парето</span>`;
    if (d.hl) badges += `<span class="tag ${/SMR/i.test(cleanText(d.hl)) ? "tag-warn" : "tag-blue"}">${esc(cleanText(d.hl))}</span>`;
    const cm = confMeta(d);
    badges += `<span class="tag ${cm.cls}" title="${esc(cleanText(d.cfn || ""))}"><span class="sdot" style="background:${cm.dot};"></span>Достоверность: ${esc(cm.label)}</span>`;
    $("insBadges").innerHTML = badges;
    $("insTitle").textContent = d.n;
    $("insSub").textContent =
      `${fmtPrice(d.p)} ₸ · индекс ${d.idx.toFixed(1)} / 100 · доверие ${fmtTrust(trNum)}/100 (${revNum > 0 ? ratNum.toFixed(1) + ", " + fmtInt(revNum) + " отз." : "нет отзывов"})` +
      (d.cfn ? ` · ${cleanText(d.cfn)}` : "");

    let alerts = "";
    if (d.fl && d.fl.length) {
      const isWarn = d.fl.some(f => f.includes("scam") || f.includes("fake") || f.includes("fixed") || f.includes("mismatch"));
      alerts += `<div class="alert-box ${isWarn ? "" : "info"}"><strong>Заметки очистки данных</strong>` +
        d.fl.map(f => `<div>• ${esc(cleanText(flagText[f] || f))}</div>`).join("") + `</div>`;
    }
    if (d.dup && d.twp) {
      alerts += `<div class="alert-box"><div><strong>Есть карточка этой модели дешевле: ${fmtPrice(d.twp)} ₸</strong> (экономия ${fmtPrice(d.p - d.twp)} ₸)</div></div>`;
    }

    const critList = (METH && METH.criteria) || [];
    let bdHTML = scoreLabels.map((lbl, i) => {
      const val = Math.max(0, Math.min(100, Number(d.s && d.s[i]) || 0));
      const contrib = (val * (hw[i] || 0)).toFixed(1);
      const wp = Math.round((hw[i] || 0) * 100);
      const c = critList[i];
      const tip = c ? `${c.specs} · ${c.anchors}` : "";
      return `<div class="bd-row">
        <span class="${tip ? "has-tip" : ""}" style="color:var(--text-2);font-weight:500;" title="${esc(tip)}">${esc(cleanText(lbl))}</span>
        <div class="bd-track"><div class="bd-fill" style="width:${val}%"></div></div>
        <span class="num" style="text-align:right;font-weight:500;">${val.toFixed(0)}</span>
        <span class="num" style="color:var(--muted);text-align:right;">+${contrib} (${wp}%)</span>
      </div>`;
    }).join("");
    if (tr > 0) {
      const trPctBar = Math.max(0, Math.min(100, trNum));
      bdHTML += `<div class="bd-row">
        <span style="color:var(--green);font-weight:500;">Доверие / Отзывы</span>
        <div class="bd-track"><div class="bd-fill" style="width:${trPctBar}%;background:var(--green);"></div></div>
        <span class="num" style="text-align:right;font-weight:500;">${trNum.toFixed(0)}</span>
        <span class="num" style="color:var(--green);text-align:right;">+${(trNum * tr).toFixed(1)} (${Math.round(tr * 100)}%)</span>
      </div>`;
    }

    const specsHTML = (d.sp || []).map(([k, v]) => {
      const cv = cleanText(v);
      return `<div class="spec-item" ${cv.length > 48 ? 'style="grid-column:1 / -1;"' : ""}>
        <div class="sl">${esc(cleanText(k))}</div><div class="sv" ${cv.length > 70 ? 'style="font-weight:400;"' : ""}>${esc(cv)}</div>
      </div>`;
    }).join("");

    const activePr = getActivePreset();
    const alts = computed
      .filter(x =>
        x.id !== d.id &&
        x.main === d.main &&
        !x.susp &&
        !x.dup &&
        matchesPresetConstraints(x, activePr) &&
        (state.store === "ALL" || (x.st || "Kaspi.kz") === state.store) &&
        x.p >= d.p * 0.78 &&
        x.p <= d.p * 1.22
      )
      .sort((a, b) => (b.seg === d.seg ? 3 : 0) + b.idx - ((a.seg === d.seg ? 3 : 0) + a.idx))
      .slice(0, 4);
    const altsHTML = alts.length ? alts.map(a => `
      <div class="alt-item" data-open="${esc(a.id)}">
        <div style="min-width:0;">
          <div style="font-weight:600;font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;display:flex;align-items:center;gap:6px;">${storeBadge(a)}<span style="overflow:hidden;text-overflow:ellipsis;">${esc(a.n)}</span></div>
          <div style="font-size:12px;color:var(--muted);display:flex;align-items:center;gap:4px;flex-wrap:wrap;">${esc(cleanText(a.grp))} · ${esc(cleanText(a.c1))} · ${esc(cleanText(a.c2))} · ${(Number(a.rev) || 0) > 0 ? (Number(a.rat) || 0).toFixed(1) + " (" + fmtInt(Number(a.rev) || 0) + ")" : "0 отз."}</div>
        </div>
        <div style="text-align:right;flex-shrink:0;">
          <div class="num" style="font-weight:500;font-size:12.5px;">${fmtPrice(a.p)} ₸</div>
          <div class="num" style="font-size:12px;font-weight:500;color:${a.idx >= d.idx ? "var(--green)" : "var(--muted)"};">${a.idx.toFixed(1)} / 100</div>
        </div>
      </div>`).join("") : `<div style="font-size:12px;color:var(--muted);">Нет совместимых альтернатив в ±22% по цене</div>`;

    const sm = storeMeta(d.st);
    const openStyle = (HAS_MULTI_STORES && d.st && sm.short !== "Kaspi") ? ` style="background:${sm.bg};color:#fff;"` : "";
    $("insBody").innerHTML = `
      <div class="cta-row">
        <a class="btn-primary"${openStyle} href="${esc(safeUrl(d.u))}" target="_blank" rel="noopener">Открыть на ${esc(storeLabel(d))} ↗</a>
        <button type="button" class="pill-btn ${isCmp ? "accent-active" : ""}" id="insCmpBtn">${uiSvg("scale", 14)} ${isCmp ? "В сравнении" : "К сравнению"}</button>
        <button type="button" class="pill-btn ${isFav ? "gold-active" : ""}" id="insFavBtn">${starSvg(14, isFav)} ${isFav ? "В избранном" : "В избранное"}</button>
      </div>
      ${alerts}
      <div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;">
          <span class="section-label" style="margin-bottom:0;">Разбор индекса (${d.idx.toFixed(1)} / 100)</span>
          <button type="button" class="meth-link" id="insMethBtn">Как считается ↗</button>
        </div>
        <div class="breakdown-list">${bdHTML}</div>
      </div>
      <div><div class="section-label">Характеристики</div><div class="spec-grid">${specsHTML}</div></div>
      <div><div class="section-label">Альтернативы рядом по цене (±22%)</div><div style="display:flex;flex-direction:column;gap:8px;">${altsHTML}</div></div>`;

    $("insCmpBtn").addEventListener("click", () => { toggleCompare(id); openInspector(id); });
    $("insFavBtn").addEventListener("click", () => { toggleFav(id); openInspector(id); });
    $("insMethBtn").addEventListener("click", openCatMethodology);
    $("insBody").querySelectorAll(".alt-item[data-open]").forEach(el => {
      el.addEventListener("click", () => openInspector(el.dataset.open));
    });
    $("drawerBackdrop").classList.add("open");
    $("inspectorDrawer").classList.add("open");
    renderTable();
  }

  function toggleFav(id) {
    if (state.favorites.has(id)) state.favorites.delete(id);
    else state.favorites.add(id);
    saveLS(LS_FAV, [...state.favorites]);
    $("favCount").textContent = state.favorites.size;
    if (state.onlyFav) applyFiltersAndRender();
    else { renderChart(); renderTable(); }
  }

  function toggleCompare(id) {
    const idx = state.compare.indexOf(id);
    if (idx >= 0) state.compare.splice(idx, 1);
    else {
      if (state.compare.length >= 4) state.compare.shift();
      state.compare.push(id);
    }
    saveLS(LS_CMP, state.compare);
    renderCompareTray();
    renderChart();
    renderTable();
  }

  function renderCompareTray() {
    const tray = $("compareTray");
    if (!tray) return;
    if (!state.compare.length) {
      tray.classList.remove("visible");
      return;
    }
    tray.classList.add("visible");
    $("compareChips").innerHTML = state.compare.map(id => {
      const d = computed.find(x => x.id === id);
      return d ? `<div class="cmp-chip"><span title="${esc(d.n)}">${esc(d.n)}</span><button type="button" data-rm="${esc(id)}" aria-label="Убрать">${uiSvg("x", 12)}</button></div>` : "";
    }).join("");
    $("btnOpenCompare").textContent = `Сравнить (${state.compare.length})`;
    tray.querySelectorAll("button[data-rm]").forEach(b => {
      b.addEventListener("click", () => toggleCompare(b.dataset.rm));
    });
  }

  function openCompareModal() {
    const items = state.compare.map(id => computed.find(x => x.id === id)).filter(Boolean);
    if (!items.length) return;
    const rows = [
      ...(HAS_MULTI_STORES ? [{ lbl: "Магазин", get: () => 0, fmt: d => `${storeBadge(d)} <strong style="font-weight:500;">${esc(storeLabel(d))}</strong>`, best: null }] : []),
      { lbl: "Цена", get: d => d.p, fmt: d => `<span class="num" style="font-weight:600;">${fmtPrice(d.p)} ₸</span>`, best: "min" },
      { lbl: "Индекс (текущий пресет)", get: d => d.idx, fmt: d => `<span class="num" style="font-weight:600;">${d.idx.toFixed(1)}</span> / 100`, best: "max" },
      { lbl: "Доверие / Отзывы", get: d => Number(d.tr) || 0, fmt: d => `<span class="num">${fmtTrust(d.tr)}/100</span> (${(Number(d.rev) || 0) > 0 ? (Number(d.rat) || 0).toFixed(1) + ", " + fmtInt(Number(d.rev) || 0) + " отз." : "0 отз."})`, best: "max" },
      {
        lbl: "Достоверность спек",
        get: d => d.cfp || 90,
        fmt: d => {
          const cm = confMeta(d);
          return `<span class="sdot" style="background:${cm.dot};margin-right:6px;"></span>${esc(cm.label)}${d.cfn ? `<div style="font-size:12px;color:var(--muted);margin-top:2px;">${esc(cleanText(d.cfn))}</div>` : ""}`;
        },
        best: "max",
      },
      { lbl: "Сегмент / Группа", get: () => 0, fmt: d => `${esc(cleanText(d.seg))} · ${esc(cleanText(d.grp))}`, best: null },
      { lbl: cleanText(cols[0]), get: () => 0, fmt: d => esc(cleanText(d.c1) || "—"), best: null },
      { lbl: cleanText(cols[1]), get: () => 0, fmt: d => esc(cleanText(d.c2) || "—"), best: null },
      { lbl: cleanText(cols[2]), get: () => 0, fmt: d => esc(cleanText(d.c3) || "—"), best: null },
      { lbl: cleanText(cols[3]), get: () => 0, fmt: d => esc(cleanText(d.c4) || "—"), best: null },
      ...(items.some(d => d.psu) ? [{
        lbl: "Блок питания",
        get: d => d.psu === "встроенный" ? 2 : (d.psu === "не указано" ? 1 : 0),
        fmt: d => (d.psu === "встроенный" ? "<strong>Встроенный</strong>" : (d.psu === "внешний" ? "Внешний" : "Не указано")) +
          (d.psus && d.psu !== "не указано" ? `<div style="font-size:12px;color:var(--muted);">${esc(cleanText(d.psus))}</div>` : ""),
        best: "max",
      }] : []),
      ...scoreLabels.map((sl, i) => ({
        lbl: `Балл: ${cleanText(sl)}`,
        get: d => (d.s && d.s[i]) || 0,
        fmt: d => `<span class="num" style="font-weight:500;">${(Number(d.s && d.s[i]) || 0).toFixed(0)}</span> / 100`,
        best: "max",
      })),
    ];

    const head = items.map(d => {
      const sm = storeMeta(d.st);
      const btnStyle = (HAS_MULTI_STORES && d.st && sm.short !== "Kaspi") ? `background:${sm.bg};color:#fff;` : "";
      return `<th><div style="font-size:12.5px;font-weight:600;color:var(--text);margin-bottom:8px;">${esc(d.n)}</div><a class="btn-primary" href="${esc(safeUrl(d.u))}" target="_blank" rel="noopener" style="height:28px;${btnStyle}">${esc(sm.short)} ↗</a></th>`;
    }).join("");
    const body = rows.map(r => {
      let bv = null;
      if (r.best === "max") bv = Math.max(...items.map(r.get));
      if (r.best === "min") bv = Math.min(...items.map(r.get));
      const allEq = bv !== null && items.every(d => r.get(d) === bv);
      return `<tr><th style="width:196px;text-align:left;">${esc(r.lbl)}</th>` +
        items.map(d => `<td class="${r.best && items.length > 1 && !allEq && r.get(d) === bv ? "win" : ""}">${r.fmt(d)}</td>`).join("") + `</tr>`;
    }).join("");
    $("compareBody").innerHTML = `<div class="compare-table-wrap"><table class="cmp-table"><thead><tr><th>Параметр</th>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
    $("compareModal").classList.add("open");
    syncModalBodyClass();
  }

  function openAuditModal() {
    const c = AUDIT.counts || {};
    const bd = AUDIT.breakdown || { errors: 0, inferred: 0, duplicates: 0, separated: 0, by_bucket: {} };
    const cs = AUDIT.confidence_summary || {};
    const topKpis = `
      <div class="audit-grid">
        <div class="audit-stat err"><div class="av">${fmtNum(bd.errors || 0)}</div><div class="al">Ошибки, скам, опасные и опечатки</div></div>
        <div class="audit-stat inf"><div class="av">${fmtNum(bd.inferred || 0)}</div><div class="al">Восстановлено / нормализовано эвристиками</div></div>
        <div class="audit-stat dup"><div class="av">${fmtNum(bd.duplicates || 0)}</div><div class="al">Дубликатов карточек отсеяно</div></div>
        <div class="audit-stat"><div class="av">${fmtNum(bd.separated || 0)}</div><div class="al">Вынесено в отдельные сегменты</div></div>
      </div>` +
      ((cs.high || cs.med || cs.low) ? `<div style="font-size:12px;background:var(--card-soft);border:1px solid var(--border);border-radius:8px;padding:8px 12px;margin-bottom:12px;display:flex;gap:16px;flex-wrap:wrap;align-items:center;">
        <strong style="font-weight:600;">Достоверность характеристик (чистые модели):</strong>
        <span style="display:inline-flex;align-items:center;gap:6px;"><span class="sdot" style="background:var(--green);"></span>Высокая: <strong class="num">${cs.high || 0}</strong></span>
        <span style="display:inline-flex;align-items:center;gap:6px;"><span class="sdot" style="background:var(--gold);"></span>Средняя: <strong class="num">${cs.med || 0}</strong></span>
        <span style="display:inline-flex;align-items:center;gap:6px;"><span class="sdot" style="background:var(--pareto);"></span>Оценка: <strong class="num">${cs.low || 0}</strong></span>
        ${AUDIT.data_updated_at ? `<span style="margin-left:auto;color:var(--muted);">Актуальность цен: <strong class="num" style="color:var(--text);">${esc(AUDIT.data_updated_at)}</strong></span>` : ""}
      </div>` : "");

    const bucketDefs = [
      ["errors", "Ошибки, скам, опасные позиции и опечатки", "err"],
      ["inferred", "Восстановлено из SKU / баз и нормализовано", "inf"],
      ["duplicates", "Дубликаты карточек", "dup"],
      ["separated", "Вынесено в отдельные сегменты", ""],
    ];
    let detailGrid = "";
    const bb = bd.by_bucket || {};
    const hasBuckets = Object.values(bb).some(obj => obj && Object.keys(obj).length);
    if (hasBuckets) {
      for (const [bk, title, cls] of bucketDefs) {
        const entries = Object.entries(bb[bk] || {});
        if (!entries.length) continue;
        detailGrid += `<div class="audit-sec-title">${title}</div><div class="audit-grid">` +
          entries.map(([k, v]) => `<div class="audit-stat ${cls}"><div class="av">${v}</div><div class="al">${esc(cleanText(auditLabels[k] || flagText[k] || k))}</div></div>`).join("") +
          `</div>`;
      }
    } else {
      detailGrid = `<div class="audit-grid">` + Object.entries(c).map(([k, v]) =>
        `<div class="audit-stat"><div class="av">${v}</div><div class="al">${esc(cleanText(auditLabels[k] || flagText[k] || k))}</div></div>`
      ).join("") + `</div>`;
    }

    const exHtml = Object.entries(AUDIT.examples || {}).filter(([, arr]) => arr && arr.length).map(([k, arr]) => `
      <div style="margin-bottom:12px;">
        <div style="font-weight:600;font-size:12.5px;margin-bottom:8px;">${esc(cleanText(flagText[k] || auditLabels[k] || k))} <span class="num" style="color:var(--muted);">(${c[k] || arr.length})</span></div>
        <div style="display:flex;flex-direction:column;gap:4px;">
          ${arr.slice(0, 6).map(e => `<div class="audit-ex-row">
            <span><strong style="font-weight:500;">${esc(e.name)}</strong> — <span style="color:var(--muted);">${esc(cleanText(e.detail))}</span></span>
            <span class="num" style="font-weight:500;">${fmtPrice(e.price)} ₸</span>
          </div>`).join("")}
        </div>
      </div>`).join("");
    $("auditBody").innerHTML = `${topKpis}${detailGrid}${exHtml || '<div style="color:var(--muted);">Аномалий не зафиксировано.</div>'}`;
    $("auditModal").classList.add("open");
    syncModalBodyClass();
  }

  function exportCsv() {
    const list = getSortedList();
    const hasPsu = list.some(d => d.psu);
    const header = [
      ...(HAS_MULTI_STORES ? ["Магазин"] : []),
      "Модель", "Бренд", "Сегмент", "Группа", "Цена", "Индекс", "Парето", "Доверие", "Отзывы", "Рейтинг",
      ...cols,
      ...(hasPsu ? ["Блок_питания", "Источник_БП"] : []),
      "Ссылка",
    ];
    const lines = [header.map(csvCell).join(",")];
    for (const d of list) {
      const row = [
        ...(HAS_MULTI_STORES ? [storeLabel(d)] : []),
        d.n, d.b, d.seg, d.grp, d.p, d.idx, d.pareto, d.tr, d.rev, d.rat,
        d.c1 || "", d.c2 || "", d.c3 || "", d.c4 || "",
        ...(hasPsu ? [d.psu || "", d.psus || ""] : []),
        safeUrl(d.u),
      ];
      lines.push(row.map(csvCell).join(","));
    }
    const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const blobUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = blobUrl;
    a.download = `kaspi_${activeSlug}_${state.preset}.csv`;
    a.click();
    const timer = setTimeout(() => {
      pendingBlobs.delete(timer);
      URL.revokeObjectURL(blobUrl);
    }, 1000);
    pendingBlobs.set(timer, blobUrl);
  }

  // Wire view controls
  buildStaticUI();
  bindChartEvents();

  $("btnLogScale").addEventListener("click", e => {
    state.logScale = !state.logScale;
    e.currentTarget.classList.toggle("accent-active", state.logScale);
    renderChart();
  });
  $("btnShowLabels").addEventListener("click", e => {
    state.showLabels = !state.showLabels;
    e.currentTarget.classList.toggle("accent-active", state.showLabels);
    renderChart();
  });
  $("btnOnlyPareto").addEventListener("click", e => {
    state.onlyPareto = !state.onlyPareto;
    e.currentTarget.classList.toggle("red-active", state.onlyPareto);
    renderChart();
    renderTable();
  });
  $("fSort").addEventListener("change", e => {
    state.sortBy = e.target.value;
    state.page = 1;
    renderTable();
  });
  $("prevPage").addEventListener("click", () => {
    if (state.page > 1) {
      state.page--;
      renderTable();
    }
  });
  $("nextPage").addEventListener("click", () => {
    state.page++;
    renderTable();
  });
  $("btnCloseDrawer").addEventListener("click", closeInspector);
  $("drawerBackdrop").addEventListener("click", closeInspector);
  $("btnOpenCompare").addEventListener("click", openCompareModal);
  $("btnCloseCompare").addEventListener("click", closeLocalModals);
  $("compareModal").addEventListener("click", e => { if (e.target.id === "compareModal") closeLocalModals(); });
  $("btnCloseAudit").addEventListener("click", closeLocalModals);
  $("auditModal").addEventListener("click", e => { if (e.target.id === "auditModal") closeLocalModals(); });
  $("btnClearCompare").addEventListener("click", () => {
    state.compare = [];
    saveLS(LS_CMP, []);
    renderCompareTray();
    renderChart();
    renderTable();
  });
  $("btnExportCsv").addEventListener("click", exportCsv);

  // Global listeners (tracked & removed in cleanup)
  onGlobal(document, "keydown", e => {
    if (e.key !== "Escape") return;
    if (document.getElementById("cmdPaletteModal")?.classList.contains("open")) return;
    closeInspector();
    closeModals();
  });
  onGlobal(window, "resize", () => {
    if (disposed || rafId !== null) return;
    rafId = requestAnimationFrame(() => {
      rafId = null;
      if (!disposed) renderChart();
    });
  });
  onGlobal(window, "kts:themechange", () => {
    if (!disposed) renderChart();
  });

  // Expose live debug handle while mounted
  const debugApi = {
    slug: activeSlug,
    getState: () => state,
    getFiltered: () => filtered,
    getRawData: () => RAW_DATA,
    hasMultiStores: () => HAS_MULTI_STORES,
    openInspector,
    applyFiltersAndRender,
    recomputeScores,
    closeAllOverlays,
    safeUrl,
    csvCell,
  };
  window.__STUDIO_DEBUG__ = debugApi;

  // Boot view
  renderWeightsGrid();
  applyFiltersAndRender();
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(() => {
      if (!disposed) renderChart();
    });
  }

  return function cleanupCategory() {
    disposed = true;
    if (rafId !== null) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
    for (const [timer, blobUrl] of pendingBlobs) {
      clearTimeout(timer);
      URL.revokeObjectURL(blobUrl);
    }
    pendingBlobs.clear();
    for (const unsub of globalUnsubs) {
      try { unsub(); } catch {}
    }
    globalUnsubs.length = 0;
    if (document.getElementById("methodologyModal")?.classList.contains("open")) {
      closeMethodologyModal();
    }
    document.body.classList.remove("modal-open");
    if (window.__STUDIO_DEBUG__ === debugApi) {
      delete window.__STUDIO_DEBUG__;
    }
  };
}

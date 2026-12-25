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
  storeColor,
  getStoreMeta,
  discountPct,
  computeStoreParetos,
  computePeerVerdict,
  renderRadarSvg,
  computeMultiScenarioRanks,
} from "./utils.js";
import { uiSvg } from "./icons.js";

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

function fmtShortKzt(p) {
  const n = Number(p);
  if (!Number.isFinite(n)) return "—";
  if (Math.abs(n) >= 1_000_000) return `${(n / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  if (Math.abs(n) >= 1_000) return `${Math.round(n / 1_000)}k`;
  return String(Math.round(n));
}

const GENERIC_NOUN_RE = /^(?:Видеокарта|Монитор|Холодильник|Ноутбук|Телевизор|Стиральная машина|Пылесос|Робот-пылесос|Кофемашина|Кофеварка|Электрочайник|Мясорубка)\s+/i;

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
  const g = (k) => cs.getPropertyValue(k).trim();
  return {
    chartGrid: g("--chart-grid") || "rgba(23,23,23,0.08)",
    chartAxis: g("--chart-axis") || "#666666",
    chartLabelBg: g("--chart-label-bg") || "rgba(255,255,255,0.94)",
    chartLabelFg: g("--chart-label-fg") || "#171717",
    pareto: g("--pareto") || "#dc2626",
    kaspi: g("--kaspi") || "#dc2626",
    dns: g("--dns") || "#2563eb",
    technodom: g("--technodom") || "#d97706",
    shopkz: g("--shopkz") || "#059669",
    sulpak: g("--sulpak") || "#7c3aed",
    gold: g("--gold") || "#b45309",
    accent: g("--accent") || "#1d4ed8",
    card: g("--card") || "#ffffff",
    text: g("--text") || "#171717",
    muted: g("--muted") || "#666666",
    sweetZone: g("--sweet-zone") || "rgba(22,163,74,0.08)",
    sweetZoneBorder: g("--sweet-zone-border") || "rgba(22,163,74,0.22)",
    sweetZoneInk: g("--sweet-zone-ink") || "#15803d",
    targetRing: g("--target-ring") || "#1d4ed8",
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

function canvasStoreColor(storeName, idx, tv) {
  const key = String(storeName || "Kaspi.kz").trim().toLowerCase();
  if (key.includes("kaspi")) return tv.kaspi;
  if (key.includes("dns")) return tv.dns;
  if (key.includes("technodom")) return tv.technodom;
  if (key.includes("shop.kz")) return tv.shopkz;
  if (key.includes("sulpak")) return tv.sulpak;
  return storeColor(storeName, idx);
}

function cssStoreVar(storeName, idx = 0) {
  const key = String(storeName || "Kaspi.kz").trim().toLowerCase();
  if (key.includes("kaspi")) return "var(--kaspi)";
  if (key.includes("dns")) return "var(--dns)";
  if (key.includes("technodom")) return "var(--technodom)";
  if (key.includes("shop.kz")) return "var(--shopkz)";
  if (key.includes("sulpak")) return "var(--sulpak)";
  return storeColor(storeName, idx);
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

function discountInlineHtml(d, { showOld = true } = {}) {
  const pct = discountPct(d);
  if (!pct) return "";
  const oldBit = showOld ? `<s class="old-price">${fmtPrice(d.op)}\u00a0₸</s>` : "";
  return `<span class="discount-badge">−${pct}%</span>${oldBit}`;
}

function shortCriterionLabel(lbl) {
  const clean = cleanText(lbl).replace(/\s*\([^)]*\)/g, "").trim();
  return clean.length > 20 ? clean.slice(0, 19).trim() + "…" : clean;
}

function roundNicePrice(val, minP, maxP) {
  const span = maxP - minP;
  let step = 500;
  if (span >= 800_000) step = 10_000;
  else if (span >= 200_000) step = 5_000;
  else if (span >= 30_000) step = 1_000;
  const rounded = Math.round(val / step) * step;
  return Math.max(minP, Math.min(maxP, rounded));
}

function sliderToPrice(sliderVal, minP, maxP) {
  if (!Number.isFinite(minP) || !Number.isFinite(maxP) || minP <= 0 || maxP <= minP) return maxP;
  const t = Math.max(0, Math.min(1, Number(sliderVal) / 1000));
  if (t >= 1) return maxP;
  if (t <= 0) return minP;
  const raw = minP * Math.pow(maxP / minP, t);
  return roundNicePrice(raw, minP, maxP);
}

function priceToSlider(price, minP, maxP) {
  if (!Number.isFinite(minP) || !Number.isFinite(maxP) || minP <= 0 || maxP <= minP) return 1000;
  if (price == null || !Number.isFinite(Number(price))) return 1000;
  const p = Math.max(minP, Math.min(maxP, Number(price)));
  const t = Math.log(p / minP) / Math.log(maxP / minP);
  return Math.max(0, Math.min(1000, Math.round(t * 1000)));
}

function buildViewMarkup(slug, cfg, cleanTitle) {
  const iconSvg = uiSvg(cfg.icon || slug, 18);
  const searchPlaceholder = cleanText(cfg.search_placeholder || "Поиск по модели, бренду или характеристикам");

  return `<div class="view-cat" data-mobile-view="ladder" data-desktop-view="chart">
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

    <div class="mobile-filter-bar" id="mobileFilterBar">
      <div class="mobile-search-wrap">
        <span class="mobile-search-ico" aria-hidden="true">${uiSvg("search", 15)}</span>
        <input type="text" id="mSearch" class="mobile-search-input" placeholder="${esc(searchPlaceholder)}" autocomplete="off" />
      </div>
      <button type="button" class="pill-btn mobile-sheet-trigger" id="btnOpenFilterSheet" aria-haspopup="dialog" aria-expanded="false" aria-controls="filterSheet">
        ${uiSvg("filter", 15)}
        <span>Фильтры</span>
        <span class="filter-badge" id="mobileFilterBadge" hidden>0</span>
      </button>
    </div>

    <div class="view-switcher-row">
      <div class="mobile-view-tabs" id="mobileViewTabs" role="tablist" aria-label="Режим просмотра">
        <button type="button" class="vt-btn active" data-mobile-view="ladder" role="tab" aria-selected="true">${uiSvg("ladder", 14)} <span>Выбор</span></button>
        <button type="button" class="vt-btn" data-mobile-view="deals" role="tab" aria-selected="false">${uiSvg("radar", 14)} <span>Находки</span></button>
        <button type="button" class="vt-btn" data-mobile-view="chart" role="tab" aria-selected="false">${uiSvg("chart", 14)} <span>Парето</span></button>
        <button type="button" class="vt-btn" data-mobile-view="specs" role="tab" aria-selected="false">${uiSvg("layers", 14)} <span>Параметры</span></button>
        <button type="button" class="vt-btn" data-mobile-view="catalog" role="tab" aria-selected="false">${uiSvg("list", 14)} <span>Каталог</span></button>
      </div>
      <div class="desktop-view-tabs" id="desktopViewTabs" role="tablist" aria-label="Вид анализа">
        <button type="button" class="vt-btn active" data-desktop-view="chart" role="tab" aria-selected="true">${uiSvg("chart", 14)} <span>Карта Парето</span></button>
        <button type="button" class="vt-btn" data-desktop-view="specs" role="tab" aria-selected="false">${uiSvg("layers", 14)} <span>По параметрам</span></button>
        <button type="button" class="vt-btn" data-desktop-view="scenarios" role="tab" aria-selected="false">${uiSvg("sliders", 14)} <span>По сценариям</span></button>
        <button type="button" class="vt-btn" data-desktop-view="ladder" role="tab" aria-selected="false">${uiSvg("ladder", 14)} <span>Лестница</span></button>
      </div>
    </div>

    <div class="picks-grid" id="picksGrid"></div>

    <section class="card deal-radar-section" id="dealRadarSection" hidden>
      <div class="card-header">
        <div>
          <div class="card-title" id="dealRadarTitle">Находки: выгоднее рынка</div>
          <div class="card-subtitle" id="dealRadarSub">Одна модель — разная цена в магазинах</div>
        </div>
      </div>
      <div class="deal-radar-grid" id="dealRadarGrid"></div>
    </section>

    <section class="card decision-card" id="decisionSection">
      <div class="budget-slider-box">
        <div class="budget-slider-head">
          <label for="budgetSlider" class="budget-slider-lbl">Бюджет для подбора оптимума</label>
          <div class="budget-slider-readout">
            <span class="budget-val-pill mono" id="budgetSliderVal">Любой бюджет</span>
            <button type="button" class="btn-sm budget-reset-btn" id="btnResetBudget" hidden>${uiSvg("x", 13)} Снять лимит</button>
          </div>
        </div>
        <div class="budget-range-wrap">
          <input type="range" id="budgetSlider" min="0" max="1000" step="1" value="1000" aria-label="Ограничение бюджета (логарифмическая шкала)" />
          <div class="budget-ruler" aria-hidden="true"></div>
          <div class="budget-ticks mono" id="budgetTicks"></div>
        </div>
      </div>
      <div class="decision-pair" id="decisionPair"></div>
    </section>

    <section class="card ladder-card" id="paretoLadderCard">
      <div class="card-header">
        <div>
          <div class="card-title">Лестница Парето</div>
          <div class="card-subtitle" id="ladderSubtitle">Модели с максимальным индексом за каждый бюджет</div>
        </div>
        <div class="ladder-store-pills" id="ladderStorePills" style="display:none;"></div>
      </div>
      <div class="pareto-ladder" id="paretoLadder"></div>
    </section>

    <section class="card small-mult-card" id="smallMultiplesSection">
      <div class="card-header">
        <div>
          <div class="card-title">По параметрам: реальные характеристики</div>
          <div class="card-subtitle">Топ-8 моделей текущей выборки в физических единицах — белая шапка выделяет Sweet Spot / выбранную</div>
        </div>
      </div>
      <div class="sm-grid" id="smallMultiplesGrid"></div>
    </section>

    <section class="card bump-card" id="bumpChartSection">
      <div class="card-header">
        <div>
          <div class="card-title">Рейтинг по сценариям</div>
          <div class="card-subtitle">Как меняются места топ-8 моделей при переключении приоритетов — наведите для подсветки</div>
        </div>
      </div>
      <div class="bump-wrap" id="bumpChartWrap"></div>
    </section>

    <section class="card chart-card" id="chartSection">
      <div class="card-header">
        <div>
          <div class="card-title">Карта Парето: качество и цена</div>
          <div class="card-subtitle">Выше — лучше, левее — дешевле. Клик по точке открывает разбор и альтернативы</div>
        </div>
        <div class="card-tools">
          <div class="fg">
            <label for="fYAxis">Ось Y:</label>
            <select id="fYAxis"></select>
          </div>
          <button type="button" class="pill-btn accent-active" id="btnStoreLines" style="display:none;">Кривые магазинов</button>
          <button type="button" class="pill-btn accent-active" id="btnLogScale">Лог. цена</button>
          <button type="button" class="pill-btn accent-active" id="btnShowLabels">Подписи</button>
          <button type="button" class="pill-btn" id="btnOnlyPareto" title="Показывать на графике только точки границы Парето (каталог не фильтруется)">Только Парето</button>
          <button type="button" class="btn-sm chart-ico-btn" id="btnParetoHelp" title="Что такое линия Парето?" aria-label="Что такое линия Парето?" aria-expanded="false">${uiSvg("help", 14)}</button>
          <button type="button" class="btn-sm chart-ico-btn" id="btnChartPng" title="Скачать PNG графика" aria-label="Скачать PNG графика">${uiSvg("image", 14)}</button>
          <button type="button" class="btn-sm chart-ico-btn" id="btnChartShare" title="Скопировать ссылку с фильтрами" aria-label="Скопировать ссылку">${uiSvg("link", 14)}</button>
        </div>
      </div>

      <div class="pareto-help-box" id="paretoHelpBox" hidden>
        <strong>Что такое линия Парето?</strong> Это подборка моделей, для которых нет варианта одновременно <em>и лучше, и дешевле</em>. Зелёная зона слева сверху — самые выгодные покупки; каждая точка правее дороже, но реально превосходит все более дешёвые аналоги.
      </div>

      <div class="filter-box" id="filterBox">
        <div class="filter-row" id="budgetRow"></div>
        <div class="filter-row" id="extraFilterRow"></div>
      </div>

      <div class="chart-wrap">
        <canvas id="paretoCanvas"></canvas>
        <div class="tooltip" id="tooltip"></div>
      </div>

      <div class="chart-price-slice" id="chartPriceSlice">
        <span class="slice-lbl">Срез цены:</span>
        <input type="number" id="chartMinPrice" placeholder="От ₸" step="5000" aria-label="Минимальная цена на графике" />
        <span class="slice-sep">—</span>
        <input type="number" id="chartMaxPrice" placeholder="До ₸" step="5000" aria-label="Максимальная цена на графике" />
        <button type="button" class="btn-sm slice-clear" id="btnClearPriceSlice" hidden aria-label="Сбросить срез цены">${uiSvg("x", 13)}</button>
      </div>

      <div class="legend" id="chartLegend"></div>
    </section>

    <section class="card catalog-card" id="catalogSection">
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

  <div class="sheet-wrap" id="filterSheet" role="dialog" aria-modal="true" aria-label="Фильтры каталога">
    <div class="sheet-backdrop" id="filterSheetBackdrop"></div>
    <div class="sheet-panel">
      <div class="sheet-handle-wrap" aria-hidden="true"><span class="sheet-handle"></span></div>
      <div class="sheet-head">
        <strong>Фильтры</strong>
        <button type="button" class="close-x" id="btnCloseFilterSheet" aria-label="Закрыть фильтры">${uiSvg("x", 15)}</button>
      </div>
      <div class="sheet-body" id="filterSheetBody"></div>
      <div class="sheet-foot">
        <button type="button" class="btn-sm sheet-reset-btn" id="btnSheetReset">${uiSvg("rotate", 14)} Сбросить</button>
        <button type="button" class="btn-primary sheet-apply-btn" id="btnSheetApply">Показать 0 моделей</button>
      </div>
    </div>
  </div>

  <div class="drawer-backdrop" id="drawerBackdrop"></div>
  <aside class="drawer" id="inspectorDrawer">
    <div class="drawer-head">
      <div style="min-width:0;flex:1;">
        <div id="insBadges" style="display:flex;gap:4px;flex-wrap:wrap;margin-bottom:8px;"></div>
        <h2 id="insTitle"></h2>
        <div id="insSub" style="font-size:12px;color:var(--muted);margin-top:4px;"></div>
      </div>
      <div class="drawer-win-controls">
        <button type="button" class="close-x report-flag-btn" id="btnReportError" aria-label="Сообщить об ошибке" title="Сообщить об ошибке" aria-expanded="false" aria-controls="reportPopover">${uiSvg("flag", 14)}</button>
        <button type="button" class="close-x" id="btnCloseDrawer" aria-label="Закрыть">${uiSvg("x", 14)}</button>
      </div>
    </div>
    <div class="report-popover" id="reportPopover" hidden></div>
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

export function mountCategory(root, { slug, payload, methodology }) {
  const CFG = (payload && payload.cfg) || { slug };
  const RAW_DATA = Array.isArray(payload && payload.records) ? payload.records : [];
  const RAW_DEALS = Array.isArray(payload && payload.deals) ? payload.deals : [];
  const DEAL_BY_ITEM_ID = new Map();
  for (const dl of RAW_DEALS) {
    if (dl.cheap_id) DEAL_BY_ITEM_ID.set(dl.cheap_id, dl);
    if (dl.dear_id && !DEAL_BY_ITEM_ID.has(dl.dear_id)) DEAL_BY_ITEM_ID.set(dl.dear_id, dl);
  }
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

  root.innerHTML = buildViewMarkup(activeSlug, CFG, cleanTitle);
  const view = root.querySelector(".view-cat");
  const $ = (id) => view.querySelector("#" + id);

  const isInitialMobile = window.innerWidth <= 680;
  const state = {
    preset: presets[0].id,
    weights: [...presets[0].w],
    trustWeight: 0,
    store: "ALL",
    segment: "ALL_MAIN",
    yAxis: yAxes[0].id,
    logScale: true,
    showLabels: true,
    showStoreLines: true,
    onlyPareto: isInitialMobile,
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
    compare: (Array.isArray(savedCmp) ? savedCmp : []).filter((id) => RAW_DATA.some((d) => d.id === id)).slice(0, 4),
    activeId: null,
    mobileView: "ladder",
    desktopView: "chart",
    ladderStore: "ALL",
    decisionBudget: null,
  };

  let computed = [];
  let filtered = [];
  let paretoList = [];
  let storeParetos = { combined: [], byStore: {}, stores: [] };
  let sweetSpotItem = null;
  let plottedPoints = [];
  let hoveredPoint = null;
  let lastPointerType = "mouse";
  let budgetMinP = 0;
  let budgetMaxP = 0;

  const AVAILABLE_STORES = [...new Set(RAW_DATA.map((d) => d.st).filter(Boolean))];
  const HAS_MULTI_STORES = AVAILABLE_STORES.length > 1;

  function storeBadge(d) {
    if (!HAS_MULTI_STORES || !d.st) return "";
    const m = getStoreMeta(d.st);
    const dotCol = cssStoreVar(d.st);
    return `<span class="tag ${m.cls}"><span class="sdot" style="background:${dotCol};"></span>${esc(m.short)}</span>`;
  }

  function getNormalizedWeights() {
    const sum = state.weights.reduce((a, b) => a + b, 0) || 1;
    const hwFrac = (100 - state.trustWeight) / 100;
    return { hw: state.weights.map((w) => (w / sum) * hwFrac), tr: state.trustWeight / 100 };
  }

  function recomputeScores() {
    const { hw, tr } = getNormalizedWeights();
    computed = RAW_DATA.map((d) => {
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
    return presets.find((x) => x.id === state.preset) || null;
  }

  function syncModalBodyClass() {
    const anyLocal = Boolean(
      $("compareModal")?.classList.contains("open") ||
      $("auditModal")?.classList.contains("open") ||
      $("filterSheet")?.classList.contains("open")
    );
    const anyGlobal = Boolean(
      document.getElementById("methodologyModal")?.classList.contains("open") ||
      document.getElementById("cmdPaletteModal")?.classList.contains("open")
    );
    document.body.classList.toggle("modal-open", anyLocal || anyGlobal);
  }

  function openFilterSheet() {
    const sheet = $("filterSheet");
    const trigger = $("btnOpenFilterSheet");
    if (!sheet) return;
    syncFilterControlsUI();
    sheet.classList.add("open");
    if (trigger) trigger.setAttribute("aria-expanded", "true");
    syncModalBodyClass();
  }

  function closeFilterSheet() {
    const sheet = $("filterSheet");
    const trigger = $("btnOpenFilterSheet");
    if (!sheet) return;
    sheet.classList.remove("open");
    if (trigger) trigger.setAttribute("aria-expanded", "false");
    syncModalBodyClass();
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

  let reportAutoCloseTimer = null;
  let reportCurrentItem = null;
  let reportSelectedReason = "wrong_spec";

  function closeReportPopover() {
    if (reportAutoCloseTimer !== null) {
      clearTimeout(reportAutoCloseTimer);
      reportAutoCloseTimer = null;
    }
    const pop = $("reportPopover");
    const btn = $("btnReportError");
    if (pop) {
      pop.hidden = true;
      pop.classList.remove("open");
      pop.innerHTML = "";
    }
    if (btn) {
      btn.setAttribute("aria-expanded", "false");
      btn.classList.remove("active");
    }
  }

  function openReportPopover() {
    const pop = $("reportPopover");
    const btn = $("btnReportError");
    const d = reportCurrentItem;
    if (!pop || !d) return;
    if (reportAutoCloseTimer !== null) {
      clearTimeout(reportAutoCloseTimer);
      reportAutoCloseTimer = null;
    }
    const specEntries = (d.sp || []).map(([k, v]) => [cleanText(k), cleanText(v)]).filter(([k]) => k);
    const reasonDefs = [
      ["price_outdated", "Цена устарела"],
      ["wrong_spec", "Неверная характеристика"],
      ["duplicate", "Дубль / другая модель"],
      ["scam_spam", "Спам / фейк"],
      ["other", "Другое"],
    ];
    reportSelectedReason = "price_outdated";
    const chipsHtml = reasonDefs
      .map(([code, label]) => `<button type="button" class="report-chip${code === reportSelectedReason ? " active" : ""}" data-report-reason="${esc(code)}">${esc(label)}</button>`)
      .join("");
    const fieldOpts = specEntries
      .map(([k], idx) => `<option value="${idx}">${esc(k)}</option>`)
      .join("") + `<option value="__other__">Другое поле</option>`;

    pop.innerHTML = `
      <div class="report-chips" role="radiogroup" aria-label="Причина">${chipsHtml}</div>
      <div class="report-spec-row" id="reportSpecRow" hidden>
        <select id="reportFieldSelect" class="report-input" aria-label="Поле">${fieldOpts}</select>
        <input type="text" id="reportSuggested" class="report-input" maxlength="240" placeholder="Правильное значение (необязательно)" />
      </div>
      <input type="text" id="reportNote" class="report-input" maxlength="500" placeholder="Короткий комментарий (необязательно)" />
      <input type="text" id="reportWebsite" tabindex="-1" autocomplete="off" aria-hidden="true" style="display:none" />
      <div class="report-actions">
        <span class="report-status" id="reportStatus" role="status" aria-live="polite"></span>
        <div class="report-btns">
          <button type="button" class="btn-sm" id="btnReportCancel">Отмена</button>
          <button type="button" class="btn-primary btn-sm" id="btnReportSubmit">Отправить</button>
        </div>
      </div>`;

    const specRow = $("reportSpecRow");
    pop.querySelectorAll("[data-report-reason]").forEach((chip) => {
      chip.addEventListener("click", () => {
        reportSelectedReason = chip.dataset.reportReason || "other";
        pop.querySelectorAll("[data-report-reason]").forEach((el) => {
          el.classList.toggle("active", el === chip);
        });
        if (specRow) specRow.hidden = reportSelectedReason !== "wrong_spec";
      });
    });

    $("btnReportCancel")?.addEventListener("click", closeReportPopover);
    $("btnReportSubmit")?.addEventListener("click", async () => {
      const submitBtn = $("btnReportSubmit");
      const statusEl = $("reportStatus");
      if (!submitBtn || !reportCurrentItem) return;
      const item = reportCurrentItem;
      let fieldName = "";
      let currentValue = "";
      let suggestedValue = "";
      if (reportSelectedReason === "wrong_spec") {
        const selVal = $("reportFieldSelect")?.value || "";
        if (selVal === "__other__") {
          fieldName = "Другое поле";
        } else {
          const entry = specEntries[Number(selVal)];
          if (entry) {
            fieldName = entry[0];
            currentValue = entry[1];
          }
        }
        suggestedValue = ($("reportSuggested")?.value || "").trim();
      }
      const payload = {
        category: activeSlug,
        item_id: String(item.id || ""),
        item_title: String(item.n || ""),
        store: String(item.st || "Kaspi.kz"),
        price: Number.isFinite(Number(item.p)) && Number(item.p) > 0 ? Math.round(Number(item.p)) : null,
        reason: reportSelectedReason,
        field_name: fieldName,
        current_value: currentValue,
        suggested_value: suggestedValue,
        note: ($("reportNote")?.value || "").trim(),
        page_url: window.location.href,
        website: ($("reportWebsite")?.value || ""),
      };
      submitBtn.disabled = true;
      if (statusEl) {
        statusEl.className = "report-status";
        statusEl.textContent = "Отправка…";
      }
      try {
        const resp = await fetch("/api/report", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok || !data.ok) {
          const msg = resp.status === 429
            ? "Слишком часто — попробуйте позже"
            : "Не удалось отправить";
          if (statusEl) {
            statusEl.className = "report-status err";
            statusEl.textContent = msg;
          }
          submitBtn.disabled = false;
          return;
        }
        if (statusEl) {
          statusEl.className = "report-status ok";
          statusEl.textContent = "Записано — спасибо!";
        }
        reportAutoCloseTimer = setTimeout(() => {
          reportAutoCloseTimer = null;
          if (!disposed) closeReportPopover();
        }, 2000);
      } catch {
        if (statusEl) {
          statusEl.className = "report-status err";
          statusEl.textContent = "Нет связи с сервером";
        }
        submitBtn.disabled = false;
      }
    });

    pop.hidden = false;
    pop.classList.add("open");
    if (btn) {
      btn.setAttribute("aria-expanded", "true");
      btn.classList.add("active");
    }
  }

  function closeInspector() {
    closeReportPopover();
    reportCurrentItem = null;
    state.activeId = null;
    $("drawerBackdrop")?.classList.remove("open");
    $("inspectorDrawer")?.classList.remove("open");
    renderTable();
  }

  function closeAllOverlays() {
    closeFilterSheet();
    closeInspector();
    closeModals();
    document.body.classList.remove("modal-open");
  }

  function setMobileView(nextView) {
    const valid = ["ladder", "deals", "chart", "specs", "catalog"].includes(nextView) ? nextView : "ladder";
    state.mobileView = valid;
    view.dataset.mobileView = valid;
    view.querySelectorAll("#mobileViewTabs [data-mobile-view]").forEach((btn) => {
      const active = btn.dataset.mobileView === valid;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", String(active));
    });
    if (valid === "chart") {
      requestAnimationFrame(() => {
        if (!disposed) renderChart();
      });
    } else if (valid === "specs") {
      renderSmallMultiples();
      renderBumpChart();
    }
  }

  function setDesktopView(nextView) {
    const valid = ["chart", "specs", "scenarios", "ladder"].includes(nextView) ? nextView : "chart";
    state.desktopView = valid;
    view.dataset.desktopView = valid;
    view.querySelectorAll("#desktopViewTabs [data-desktop-view]").forEach((btn) => {
      const active = btn.dataset.desktopView === valid;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", String(active));
    });
    if (valid === "chart") {
      requestAnimationFrame(() => {
        if (!disposed) renderChart();
      });
    } else if (valid === "specs") {
      renderSmallMultiples();
    } else if (valid === "scenarios") {
      renderBumpChart();
    }
  }

  function setDecisionBudget(priceOrNull) {
    if (priceOrNull == null || priceOrNull === "") {
      state.decisionBudget = null;
    } else {
      const num = Number(priceOrNull);
      state.decisionBudget = Number.isFinite(num) && num > 0 ? Math.round(num) : null;
    }
    renderBudgetSliderUI();
    renderDecisionPair();
    renderParetoLadder();
    renderChart();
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
    pb.querySelectorAll("[data-preset]").forEach((b) => {
      b.classList.toggle("active", b.dataset.preset === state.preset);
    });
  }

  function topImprovements(curr, prev, maxChips = 3) {
    if (!curr || !prev) return [];
    const { hw } = getNormalizedWeights();
    const cs = Array.isArray(curr.s) ? curr.s : [];
    const ps = Array.isArray(prev.s) ? prev.s : [];
    const diffs = [];
    for (let i = 0; i < scoreLabels.length; i++) {
      const delta = (Number(cs[i]) || 0) - (Number(ps[i]) || 0);
      if (delta >= 2) {
        diffs.push({
          label: shortCriterionLabel(scoreLabels[i]),
          delta: Math.round(delta),
          weight: delta * ((hw[i] || 0) + 0.04),
        });
      }
    }
    diffs.sort((a, b) => b.weight - a.weight || b.delta - a.delta);
    return diffs.slice(0, maxChips);
  }

  function countActiveSecondaryFilters() {
    let cnt = 0;
    if (state.f1 !== "ALL") cnt++;
    if (state.f2 !== "ALL") cnt++;
    if (state.f3 !== "ALL") cnt++;
    if (state.b1) cnt++;
    if (state.b2) cnt++;
    if (state.onlyTrusted) cnt++;
    if (!state.cleanOnly) cnt++;
    if (state.onlyFav) cnt++;
    if (state.minPrice != null && state.minPrice !== "") cnt++;
    if (state.maxPrice != null && state.maxPrice !== "") cnt++;
    return cnt;
  }

  function syncFilterControlsUI() {
    const setVal = (el, val) => { if (el && el.value !== val) el.value = val; };
    setVal($("fSearch"), state.search);
    setVal($("mSearch"), state.search);
    const minStr = state.minPrice != null ? String(state.minPrice) : "";
    const maxStr = state.maxPrice != null ? String(state.maxPrice) : "";
    setVal($("fMinPrice"), minStr);
    setVal($("fMaxPrice"), maxStr);
    setVal($("sfMinPrice"), minStr);
    setVal($("sfMaxPrice"), maxStr);
    setVal($("chartMinPrice"), minStr);
    setVal($("chartMaxPrice"), maxStr);

    const clearSlice = $("btnClearPriceSlice");
    if (clearSlice) clearSlice.hidden = !(state.minPrice != null || state.maxPrice != null);

    setVal($("selF1"), state.f1);
    setVal($("selF2"), state.f2);
    setVal($("selF3"), state.f3);
    setVal($("sf1"), state.f1);
    setVal($("sf2"), state.f2);
    setVal($("sf3"), state.f3);

    view.querySelectorAll(".budget-chip").forEach((b) => {
      const bm = b.dataset.max ? Number(b.dataset.max) : null;
      b.classList.toggle("active", bm === state.maxPrice);
    });

    const togglePair = (ids, cls, on) => {
      for (const id of ids) {
        const el = $(id);
        if (el) el.classList.toggle(cls, Boolean(on));
      }
    };
    togglePair(["btnB1", "sbtnB1"], "accent-active", state.b1);
    togglePair(["btnB2", "sbtnB2"], "accent-active", state.b2);
    togglePair(["btnOnlyTrusted", "sbtnOnlyTrusted"], "green-active", state.onlyTrusted);
    togglePair(["btnCleanOnly", "sbtnCleanOnly"], "green-active", state.cleanOnly);
    togglePair(["btnFavFilter", "sbtnOnlyFav"], "gold-active", state.onlyFav);
    togglePair(["btnOnlyPareto"], "red-active", state.onlyPareto);
    togglePair(["btnStoreLines"], "accent-active", state.showStoreLines);

    const cnt = countActiveSecondaryFilters();
    const badge = $("mobileFilterBadge");
    const trigger = $("btnOpenFilterSheet");
    if (badge) {
      badge.textContent = String(cnt);
      badge.hidden = cnt === 0;
    }
    if (trigger) trigger.classList.toggle("accent-active", cnt > 0);
    const applyBtn = $("btnSheetApply");
    if (applyBtn) applyBtn.textContent = `Показать ${fmtNum(filtered.length)} моделей`;
  }

  function buildFilterSheetContent(f1Opts, f2Opts) {
    const body = $("filterSheetBody");
    if (!body) return;
    const f3Html = CFG.f3_label ? `
      <div class="sheet-field">
        <label for="sf3">${esc(cleanText(CFG.f3_label))}</label>
        <select id="sf3">${(CFG.f3_options || [["ALL", "Все"]]).map(([v, l]) => `<option value="${esc(v)}">${esc(cleanText(l))}</option>`).join("")}</select>
      </div>` : "";
    const chipHtml = budgetChips.length ? `
      <div class="sheet-group">
        <div class="sheet-group-lbl">Быстрый потолок цены</div>
        <div class="sheet-budget-chips">
          <button type="button" class="budget-chip text-chip active" data-max="">Любой</button>
          ${budgetChips.map((b) => `<button type="button" class="budget-chip" data-max="${esc(b.val)}">${esc(cleanText(b.label))}</button>`).join("")}
        </div>
      </div>` : "";

    body.innerHTML = `
      ${chipHtml}
      <div class="sheet-group">
        <div class="sheet-group-lbl">Диапазон цены (₸)</div>
        <div class="sheet-price-row">
          <input type="number" id="sfMinPrice" placeholder="От ₸" step="5000" />
          <span class="slice-sep">—</span>
          <input type="number" id="sfMaxPrice" placeholder="До ₸" step="5000" />
        </div>
      </div>
      <div class="sheet-group">
        <div class="sheet-group-lbl">Параметры</div>
        <div class="sheet-field">
          <label for="sf1">${esc(cleanText(CFG.f1_label))}</label>
          <select id="sf1"><option value="ALL">Все</option>${f1Opts.map((v) => `<option value="${esc(v)}">${esc(cleanText(v))}</option>`).join("")}</select>
        </div>
        <div class="sheet-field">
          <label for="sf2">${esc(cleanText(CFG.f2_label))}</label>
          <select id="sf2"><option value="ALL">Все</option>${f2Opts.map((v) => `<option value="${esc(v)}">${esc(cleanText(v))}</option>`).join("")}</select>
        </div>
        ${f3Html}
      </div>
      <div class="sheet-group">
        <div class="sheet-group-lbl">Опции</div>
        <div class="sheet-toggles">
          <button type="button" class="pill-btn" id="sbtnB1">${esc(cleanText(CFG.b1_label))}</button>
          <button type="button" class="pill-btn" id="sbtnB2">${esc(cleanText(CFG.b2_label))}</button>
          <button type="button" class="pill-btn" id="sbtnOnlyTrusted">${uiSvg("shield", 14)} Отзывы ≥ 5</button>
          <button type="button" class="pill-btn green-active" id="sbtnCleanOnly">${uiSvg("check", 14)} Без скама и дублей</button>
          <button type="button" class="pill-btn" id="sbtnOnlyFav">${uiSvg("star", 14)} Только избранное</button>
        </div>
      </div>`;

    body.querySelectorAll(".budget-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.maxPrice = btn.dataset.max ? Number(btn.dataset.max) : null;
        applyFiltersAndRender();
      });
    });
    $("sfMinPrice")?.addEventListener("input", (e) => {
      state.minPrice = e.target.value ? Number(e.target.value) : null;
      applyFiltersAndRender();
    });
    $("sfMaxPrice")?.addEventListener("input", (e) => {
      state.maxPrice = e.target.value ? Number(e.target.value) : null;
      applyFiltersAndRender();
    });
    $("sf1")?.addEventListener("change", (e) => { state.f1 = e.target.value; applyFiltersAndRender(); });
    $("sf2")?.addEventListener("change", (e) => { state.f2 = e.target.value; applyFiltersAndRender(); });
    $("sf3")?.addEventListener("change", (e) => { state.f3 = e.target.value; applyFiltersAndRender(); });
    $("sbtnB1")?.addEventListener("click", () => { state.b1 = !state.b1; applyFiltersAndRender(); });
    $("sbtnB2")?.addEventListener("click", () => { state.b2 = !state.b2; applyFiltersAndRender(); });
    $("sbtnOnlyTrusted")?.addEventListener("click", () => { state.onlyTrusted = !state.onlyTrusted; applyFiltersAndRender(); });
    $("sbtnCleanOnly")?.addEventListener("click", () => { state.cleanOnly = !state.cleanOnly; applyFiltersAndRender(); });
    $("sbtnOnlyFav")?.addEventListener("click", () => { state.onlyFav = !state.onlyFav; applyFiltersAndRender(); });
  }

  function buildStaticUI() {
    const pb = $("presetBar");
    pb.innerHTML = presets.map((p, idx) =>
      `<button type="button" class="preset-btn ${idx === 0 ? "active" : ""}" data-preset="${esc(p.id)}">${esc(cleanText(p.label))}</button>`
    ).join("");

    pb.querySelectorAll("[data-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pr = presets.find((x) => x.id === btn.dataset.preset);
        if (!pr) return;
        state.preset = pr.id;
        state.weights = [...pr.w];
        syncPresetButtons();
        if (pr.constraints && state.segment !== "ALL_MAIN") {
          const hasAnyInSeg = computed.some(
            (d) =>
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
    fy.innerHTML = yAxes.map((y) => `<option value="${esc(y.id)}">${esc(cleanText(y.label))}</option>`).join("");
    fy.addEventListener("change", (e) => {
      state.yAxis = e.target.value;
      renderChart();
    });

    const btnStoreLines = $("btnStoreLines");
    if (btnStoreLines) {
      btnStoreLines.style.display = HAS_MULTI_STORES ? "" : "none";
      btnStoreLines.addEventListener("click", () => {
        state.showStoreLines = !state.showStoreLines;
        btnStoreLines.classList.toggle("accent-active", state.showStoreLines);
        renderChart();
        renderChartLegend();
      });
    }

    const searchPlaceholder = cleanText(CFG.search_placeholder || "Поиск по модели, бренду или характеристикам");
    const br = $("budgetRow");
    br.innerHTML = `<div class="budget-chips-strip"><span style="font-size:12px;font-weight:500;color:var(--muted);flex-shrink:0;">Бюджет:</span>
      <button type="button" class="budget-chip text-chip active" data-max="">Любой</button>` +
      budgetChips.map((b) => `<button type="button" class="budget-chip" data-max="${esc(b.val)}">${esc(cleanText(b.label))}</button>`).join("") +
      `</div>
      <div class="fg price-range-fg">
        <input type="number" id="fMinPrice" placeholder="От ₸" step="5000" style="width:92px;" />
        <span style="color:var(--muted);">—</span>
        <input type="number" id="fMaxPrice" placeholder="До ₸" step="5000" style="width:96px;" />
      </div>
      <div class="fg search-fg" style="flex:1;min-width:200px;">
        <input type="text" id="fSearch" placeholder="${esc(searchPlaceholder)}" style="width:100%;" />
      </div>`;

    br.querySelectorAll(".budget-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        const v = btn.dataset.max ? Number(btn.dataset.max) : null;
        state.maxPrice = v;
        applyFiltersAndRender();
      });
    });
    $("fMinPrice").addEventListener("input", (e) => {
      state.minPrice = e.target.value ? Number(e.target.value) : null;
      applyFiltersAndRender();
    });
    $("fMaxPrice").addEventListener("input", (e) => {
      state.maxPrice = e.target.value ? Number(e.target.value) : null;
      applyFiltersAndRender();
    });
    $("fSearch").addEventListener("input", (e) => {
      state.search = e.target.value;
      applyFiltersAndRender();
    });
    $("mSearch").addEventListener("input", (e) => {
      state.search = e.target.value;
      applyFiltersAndRender();
    });

    $("chartMinPrice").addEventListener("input", (e) => {
      state.minPrice = e.target.value ? Number(e.target.value) : null;
      applyFiltersAndRender();
    });
    $("chartMaxPrice").addEventListener("input", (e) => {
      state.maxPrice = e.target.value ? Number(e.target.value) : null;
      applyFiltersAndRender();
    });
    $("btnClearPriceSlice").addEventListener("click", () => {
      state.minPrice = null;
      state.maxPrice = null;
      applyFiltersAndRender();
    });

    const er = $("extraFilterRow");
    const f1Opts = [...new Set(RAW_DATA.map((d) => d.f1).filter(Boolean))].sort();
    const f2Opts = [...new Set(RAW_DATA.map((d) => d.f2).filter(Boolean))].sort();
    const f3Html = CFG.f3_label ? `
      <div class="fg"><label for="selF3">${esc(cleanText(CFG.f3_label))}:</label>
        <select id="selF3">${(CFG.f3_options || [["ALL", "Все"]]).map(([v, l]) => `<option value="${esc(v)}">${esc(cleanText(l))}</option>`).join("")}</select>
      </div>` : "";
    er.innerHTML = `
      <div class="fg"><label for="selF1">${esc(cleanText(CFG.f1_label))}:</label>
        <select id="selF1"><option value="ALL">Все</option>${f1Opts.map((v) => `<option value="${esc(v)}">${esc(cleanText(v))}</option>`).join("")}</select>
      </div>
      <div class="fg"><label for="selF2">${esc(cleanText(CFG.f2_label))}:</label>
        <select id="selF2"><option value="ALL">Все</option>${f2Opts.map((v) => `<option value="${esc(v)}">${esc(cleanText(v))}</option>`).join("")}</select>
      </div>
      ${f3Html}
      <div class="extra-toggles">
        <button type="button" class="pill-btn" id="btnB1">${esc(cleanText(CFG.b1_label))}</button>
        <button type="button" class="pill-btn" id="btnB2">${esc(cleanText(CFG.b2_label))}</button>
        <button type="button" class="pill-btn" id="btnOnlyTrusted">${uiSvg("shield", 14)} Отзывы ≥ 5</button>
        <button type="button" class="pill-btn green-active" id="btnCleanOnly">${uiSvg("check", 14)} Без скама и дублей</button>
        <button type="button" class="btn-sm" id="btnResetFilters" style="margin-left:auto;">${uiSvg("x", 14)} Сброс</button>
      </div>`;

    $("selF1").addEventListener("change", (e) => { state.f1 = e.target.value; applyFiltersAndRender(); });
    $("selF2").addEventListener("change", (e) => { state.f2 = e.target.value; applyFiltersAndRender(); });
    $("selF3")?.addEventListener("change", (e) => { state.f3 = e.target.value; applyFiltersAndRender(); });
    $("btnB1").addEventListener("click", () => { state.b1 = !state.b1; applyFiltersAndRender(); });
    $("btnB2").addEventListener("click", () => { state.b2 = !state.b2; applyFiltersAndRender(); });
    $("btnOnlyTrusted").addEventListener("click", () => { state.onlyTrusted = !state.onlyTrusted; applyFiltersAndRender(); });
    $("btnCleanOnly").addEventListener("click", () => { state.cleanOnly = !state.cleanOnly; applyFiltersAndRender(); });
    $("btnResetFilters").addEventListener("click", resetFilters);

    buildFilterSheetContent(f1Opts, f2Opts);

    $("btnOpenFilterSheet").addEventListener("click", openFilterSheet);
    $("btnCloseFilterSheet").addEventListener("click", closeFilterSheet);
    $("filterSheetBackdrop").addEventListener("click", closeFilterSheet);
    $("btnSheetApply").addEventListener("click", closeFilterSheet);
    $("btnSheetReset").addEventListener("click", () => {
      resetFilters();
    });

    view.querySelectorAll("#mobileViewTabs [data-mobile-view]").forEach((btn) => {
      btn.addEventListener("click", () => setMobileView(btn.dataset.mobileView));
    });
    view.querySelectorAll("#desktopViewTabs [data-desktop-view]").forEach((btn) => {
      btn.addEventListener("click", () => setDesktopView(btn.dataset.desktopView));
    });

    $("budgetSlider").addEventListener("input", (e) => {
      const v = Number(e.target.value);
      if (v >= 1000) {
        setDecisionBudget(null);
      } else {
        setDecisionBudget(sliderToPrice(v, budgetMinP, budgetMaxP));
      }
    });
    $("btnResetBudget").addEventListener("click", () => setDecisionBudget(null));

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
    th.querySelectorAll("th[data-sort]").forEach((el) => {
      el.addEventListener("click", () => {
        const col = el.dataset.sort;
        if (col === "rank") state.sortBy = "pareto_first";
        else if (state.sortBy === col) state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
        else { state.sortBy = col; state.sortDir = (col === "p" || col === "n") ? "asc" : "desc"; }
        state.page = 1;
        renderTable();
      });
    });

    $("btnWeights").addEventListener("click", (e) => {
      const p = $("weightsPanel");
      p.classList.toggle("open");
      e.currentTarget.classList.toggle("accent-active", p.classList.contains("open"));
    });
    $("wTrust").addEventListener("input", (e) => {
      state.trustWeight = Number(e.target.value);
      $("wTrustVal").textContent = state.trustWeight + "%";
      applyFiltersAndRender();
    });
    $("btnResetWeights").addEventListener("click", () => {
      const pr = presets.find((x) => x.id === state.preset) || presets[0];
      state.weights = [...pr.w];
      state.trustWeight = 0;
      $("wTrust").value = 0;
      $("wTrustVal").textContent = "0%";
      renderWeightsGrid();
      applyFiltersAndRender();
    });
    $("btnFavFilter").addEventListener("click", () => {
      state.onlyFav = !state.onlyFav;
      applyFiltersAndRender();
    });
    $("btnMethodology").addEventListener("click", openCatMethodology);
    $("btnWeightsMethodology").addEventListener("click", openCatMethodology);
    $("btnAudit").addEventListener("click", openAuditModal);
  }

  function resetFilters() {
    state.store = "ALL";
    state.segment = "ALL_MAIN";
    state.ladderStore = "ALL";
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
    state.decisionBudget = null;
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
    wg.querySelectorAll("input[data-wi]").forEach((inp) => {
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
      const m = getStoreMeta(st);
      pills.push({ id: st, lbl: m.short, cnt: counts[st] || 0, dot: cssStoreVar(st) });
    }
    bar.innerHTML = `<span class="store-lbl">Магазин:</span>` +
      pills.map((p) =>
        `<button type="button" class="store-pill ${state.store === p.id ? "active" : ""}" data-store="${esc(p.id)}">${p.dot ? `<span class="sdot" style="background:${p.dot};"></span>` : ""}${esc(p.lbl)} <span class="scnt">${p.cnt}</span></button>`
      ).join("");
    bar.querySelectorAll("[data-store]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.store = btn.dataset.store;
        state.ladderStore = "ALL";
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
      ...segments.map((s) => ({ id: s.id, label: cleanText(s.label) })),
    ];
    bar.innerHTML = segs.map((s) => {
      const cnt = s.id === "ALL_MAIN" ? mainCnt : (counts[s.id] || 0);
      if (s.id !== "ALL_MAIN" && cnt === 0) return "";
      return `<button type="button" class="seg-tab ${state.segment === s.id ? "active" : ""}" data-seg="${esc(s.id)}">${esc(s.label)} <span class="cnt">${cnt}</span></button>`;
    }).join("");
    bar.querySelectorAll(".seg-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.segment = btn.dataset.seg;
        applyFiltersAndRender();
      });
    });
  }

  function renderBudgetSliderUI() {
    const slider = $("budgetSlider");
    const valEl = $("budgetSliderVal");
    const resetBtn = $("btnResetBudget");
    const ticksEl = $("budgetTicks");
    if (!slider || !valEl) return;

    const prices = filtered.map((d) => Number(d.p)).filter((p) => Number.isFinite(p) && p > 0);
    if (!prices.length) {
      budgetMinP = 0;
      budgetMaxP = 0;
      slider.disabled = true;
      slider.value = "1000";
      valEl.textContent = "Нет данных";
      if (resetBtn) resetBtn.hidden = true;
      if (ticksEl) ticksEl.innerHTML = "";
      return;
    }
    budgetMinP = Math.min(...prices);
    budgetMaxP = Math.max(...prices);
    const samePrice = budgetMaxP <= budgetMinP;
    slider.disabled = samePrice;
    if (state.decisionBudget == null) {
      slider.value = "1000";
      valEl.textContent = "Любой бюджет";
      if (resetBtn) resetBtn.hidden = true;
    } else {
      const clampedForThumb = Math.max(budgetMinP, Math.min(budgetMaxP, state.decisionBudget));
      slider.value = String(priceToSlider(clampedForThumb, budgetMinP, budgetMaxP));
      valEl.textContent = `до ${fmtPrice(state.decisionBudget)}\u00a0₸`;
      if (resetBtn) resetBtn.hidden = false;
    }
    if (ticksEl) {
      const midP = sliderToPrice(500, budgetMinP, budgetMaxP);
      ticksEl.innerHTML = samePrice
        ? `<span>${fmtShortKzt(budgetMinP)}\u00a0₸</span>`
        : `<span>${fmtShortKzt(budgetMinP)}\u00a0₸</span><span>${fmtShortKzt(midP)}\u00a0₸</span><span>${fmtShortKzt(budgetMaxP)}\u00a0₸</span>`;
    }
  }

  function computeDecisionPair() {
    const activeSet = state.ladderStore !== "ALL" && storeParetos.byStore[state.ladderStore]
      ? filtered.filter((d) => (d.st || "Kaspi.kz") === state.ladderStore)
      : filtered;
    const activeFrontier = state.ladderStore !== "ALL" && storeParetos.byStore[state.ladderStore]
      ? storeParetos.byStore[state.ladderStore]
      : paretoList;

    if (!activeSet.length || !activeFrontier.length) {
      return { optimum: null, stepUp: null, minInSet: null, isUnlimited: state.decisionBudget == null };
    }
    const minInSet = Math.min(...activeSet.map((d) => d.p));
    if (state.decisionBudget == null) {
      const base = (sweetSpotItem && activeFrontier.some((x) => x.id === sweetSpotItem.id))
        ? sweetSpotItem
        : activeFrontier[Math.floor(activeFrontier.length / 2)];
      const stepUp = activeFrontier.find((d) => d.p > base.p && d.idx > base.idx) || null;
      return { optimum: base, stepUp, minInSet, isUnlimited: true };
    }

    const budget = state.decisionBudget;
    const within = activeSet.filter((d) => d.p <= budget);
    const optimum = within.length
      ? [...within].sort((a, b) => b.idx - a.idx || a.p - b.p)[0]
      : null;

    let stepUp = null;
    if (optimum) {
      stepUp = activeFrontier.find((d) => d.p > budget && d.p > optimum.p && d.idx > optimum.idx) || null;
    } else {
      stepUp = activeFrontier[0] || null;
    }
    return { optimum, stepUp, minInSet, isUnlimited: false };
  }

  function renderDecisionPair() {
    const container = $("decisionPair");
    if (!container) return;
    const { optimum, stepUp, minInSet, isUnlimited } = computeDecisionPair();

    const optTag = isUnlimited
      ? `<span class="dp-kicker gold"><span class="sdot" style="background:var(--gold);"></span>Оптимум (Sweet Spot)</span>`
      : `<span class="dp-kicker accent"><span class="sdot" style="background:var(--accent);"></span>Оптимум в бюджет</span>`;

    let optHtml;
    if (!optimum) {
      optHtml = `
        <div class="dp-card empty">
          ${optTag}
          <div class="dp-empty-title">В этом бюджете моделей нет</div>
          <div class="dp-empty-sub">${minInSet != null ? `Минимум в выборке: ${fmtPrice(minInSet)}\u00a0₸. Поднимите ползунок бюджета или ослабьте фильтры.` : "Измените фильтры, чтобы увидеть варианты."}</div>
        </div>`;
    } else {
      const cm = confMeta(optimum);
      const vOpt = computePeerVerdict(optimum, filtered, scoreLabels);
      const medPhrase = vOpt.vsMedPct <= -6
        ? `<span class="verdict-deal">на ${Math.abs(vOpt.vsMedPct)}% дешевле аналогов</span>`
        : (vOpt.vsMedPct >= 6 ? `<span class="verdict-muted">на ${vOpt.vsMedPct}% дороже аналогов</span>` : "");
      const traitsHtml = [
        ...vOpt.pros.slice(0, 2).map((p) => `<span class="trait-chip pro">+ ${esc(p)}</span>`),
        ...vOpt.cons.slice(0, 1).map((c) => `<span class="trait-chip con">− ${esc(c)}</span>`),
      ].join("");
      const specs = [cleanText(optimum.grp), cleanText(optimum.c1), cleanText(optimum.c2)].filter(Boolean).join(" · ");
      optHtml = `
        <div class="dp-card is-opt" data-open="${esc(optimum.id)}">
          <div class="dp-top">
            ${optTag}
            <span class="verdict-pill">${esc(vOpt.badgeLabel)}</span>
          </div>
          <div class="dp-title" title="${esc(optimum.n)}">${esc(optimum.n)}</div>
          <div class="dp-price-row">
            <span class="dp-price">${fmtPrice(optimum.p)}\u00a0₸</span>
            ${discountInlineHtml(optimum)}
            <span class="dp-idx mono">${optimum.idx.toFixed(1)}<span class="den">/100</span></span>
          </div>
          <div class="dp-meta-row">
            ${storeBadge(optimum)}
            <span class="tag ${cm.cls}"><span class="sdot" style="background:${cm.dot};"></span>${esc(cm.short)}</span>
            ${medPhrase}
          </div>
          ${traitsHtml ? `<div class="dp-chips">${traitsHtml}</div>` : ""}
          <div class="dp-specs">${esc(specs)}</div>
        </div>`;
    }

    const upTag = `<span class="dp-kicker green">${uiSvg("arrowUp", 13)}Шаг вверх</span>`;
    let upHtml;
    if (!stepUp) {
      upHtml = `
        <div class="dp-card empty">
          ${upTag}
          <div class="dp-empty-title">${optimum ? "Максимум качества достигнут" : "Нет следующей ступени"}</div>
          <div class="dp-empty-sub">${optimum ? "В текущей выборке нет более качественной модели на границе Парето." : "Ослабьте фильтры для поиска вариантов."}</div>
        </div>`;
    } else {
      const deltaP = optimum ? stepUp.p - optimum.p : (state.decisionBudget != null ? stepUp.p - state.decisionBudget : 0);
      const deltaIdx = optimum ? stepUp.idx - optimum.idx : null;
      const chips = optimum ? topImprovements(stepUp, optimum, 3) : [];
      const chipsHtml = chips.length
        ? `<div class="dp-chips">${chips.map((c) => `<span class="imp-chip">${esc(c.label)} +${c.delta}</span>`).join("")}</div>`
        : "";
      upHtml = `
        <div class="dp-card is-up" data-open="${esc(stepUp.id)}">
          <div class="dp-top">
            ${upTag}
            <span class="dp-idx">${stepUp.idx.toFixed(1)}<span class="den">/100</span></span>
          </div>
          <div class="dp-title" title="${esc(stepUp.n)}">${esc(stepUp.n)}</div>
          <div class="dp-price-row">
            <span class="dp-price">${fmtPrice(stepUp.p)}\u00a0₸</span>
            ${discountInlineHtml(stepUp)}
          </div>
          <div class="dp-delta-row mono">
            ${deltaP > 0 ? `<span class="delta-pill price">+${fmtPrice(deltaP)}\u00a0₸</span>` : ""}
            ${deltaIdx != null && deltaIdx > 0 ? `<span class="delta-pill score">+${deltaIdx.toFixed(1)} б.</span>` : ""}
            ${storeBadge(stepUp)}
          </div>
          ${chipsHtml}
        </div>`;
    }

    container.innerHTML = optHtml + upHtml;
    container.querySelectorAll(".dp-card[data-open]").forEach((el) => {
      el.addEventListener("click", () => openInspector(el.dataset.open));
    });
  }

  function renderParetoLadder() {
    const pillsEl = $("ladderStorePills");
    const listEl = $("paretoLadder");
    const subEl = $("ladderSubtitle");
    if (!listEl) return;

    const avail = storeParetos.stores || [];
    if (state.ladderStore !== "ALL" && !avail.includes(state.ladderStore)) {
      state.ladderStore = "ALL";
    }

    if (pillsEl) {
      if (avail.length >= 2) {
        pillsEl.style.display = "flex";
        const pills = [{ id: "ALL", lbl: "Общая", cnt: paretoList.length, dot: "" }];
        avail.forEach((st) => {
          const m = getStoreMeta(st);
          pills.push({ id: st, lbl: m.name, cnt: (storeParetos.byStore[st] || []).length, dot: cssStoreVar(st) });
        });
        pillsEl.innerHTML = pills.map((p) =>
          `<button type="button" class="ladder-pill ${state.ladderStore === p.id ? "active" : ""}" data-lstore="${esc(p.id)}">${p.dot ? `<span class="sdot" style="background:${p.dot};"></span>` : ""}${esc(p.lbl)} <span class="cnt">${p.cnt}</span></button>`
        ).join("");
        pillsEl.querySelectorAll("[data-lstore]").forEach((btn) => {
          btn.addEventListener("click", () => {
            state.ladderStore = btn.dataset.lstore;
            renderDecisionPair();
            renderParetoLadder();
          });
        });
      } else {
        pillsEl.style.display = "none";
        pillsEl.innerHTML = "";
      }
    }

    const steps = (state.ladderStore !== "ALL" && storeParetos.byStore[state.ladderStore])
      ? storeParetos.byStore[state.ladderStore]
      : paretoList;

    if (subEl) {
      const storeTxt = state.ladderStore === "ALL"
        ? (avail.length === 1 ? `${getStoreMeta(avail[0]).name} · ` : "Все магазины · ")
        : `${getStoreMeta(state.ladderStore).name} · `;
      subEl.textContent = `${storeTxt}${steps.length} ступеней от дешёвой к флагману`;
    }

    if (!steps.length) {
      listEl.innerHTML = `<div class="ladder-empty">По текущим фильтрам ступеней Парето нет. Ослабьте фильтры или нажмите «Сбросить».</div>`;
      return;
    }

    const { optimum, stepUp } = computeDecisionPair();
    listEl.innerHTML = steps.map((d, i) => {
      const prev = i > 0 ? steps[i - 1] : null;
      const dPrice = prev ? d.p - prev.p : 0;
      const dIdx = prev ? d.idx - prev.idx : 0;
      const chips = prev ? topImprovements(d, prev, 3) : [];
      const cm = confMeta(d);
      const isOpt = optimum && optimum.id === d.id;
      const isUp = stepUp && stepUp.id === d.id;
      const isReachable = state.decisionBudget != null && d.p <= state.decisionBudget;
      const isAbove = state.decisionBudget != null && d.p > state.decisionBudget;
      const stateCls = [
        isOpt ? "is-opt" : "",
        isUp ? "is-up" : "",
        isReachable ? "reachable" : "",
        isAbove ? "above-budget" : "",
      ].filter(Boolean).join(" ");

      const statusTag = isOpt
        ? `<span class="tag tag-blue">Оптимум</span>`
        : (isUp ? `<span class="tag tag-green">Шаг вверх</span>` : (sweetSpotItem && sweetSpotItem.id === d.id ? `<span class="tag tag-sweet">Sweet Spot</span>` : ""));

      const deltaHtml = prev
        ? `<span class="delta-pill price">+${fmtPrice(dPrice)}\u00a0₸</span><span class="delta-pill score">+${dIdx.toFixed(1)} б.</span>`
        : `<span class="delta-pill muted">Старт границы</span>`;

      const chipsHtml = chips.length
        ? `<div class="ladder-chips">${chips.map((c) => `<span class="imp-chip">${esc(c.label)} +${c.delta}</span>`).join("")}</div>`
        : "";

      const specs = [cleanText(d.grp), cleanText(d.c1), cleanText(d.c2)].filter(Boolean).join(" · ");
      const stDot = HAS_MULTI_STORES ? `<span class="ladder-store-dot" style="background:${cssStoreVar(d.st)};" title="${esc(storeLabel(d))}"></span>` : "";

      return `
        <article class="ladder-step ${stateCls}" data-open="${esc(d.id)}" role="button" tabindex="0">
          <div class="ladder-rail" aria-hidden="true">
            <span class="ladder-num">${i + 1}</span>
            ${i < steps.length - 1 ? `<span class="ladder-line"></span>` : ""}
          </div>
          <div class="ladder-body">
            <div class="ladder-top">
              <div class="ladder-title-wrap">
                ${stDot}
                <span class="ladder-title">${esc(d.n)}</span>
              </div>
              <span class="ladder-idx mono">${d.idx.toFixed(1)}<span class="den">/100</span></span>
            </div>
            <div class="ladder-price-row">
              <span class="ladder-price mono">${fmtPrice(d.p)}\u00a0₸</span>
              ${discountInlineHtml(d)}
              ${deltaHtml}
            </div>
            <div class="ladder-meta-row">
              ${storeBadge(d)}
              ${statusTag}
              <span class="tag ${cm.cls}" title="${esc(cleanText(d.cfn || ""))}"><span class="sdot" style="background:${cm.dot};"></span>${esc(cm.short)}</span>
              <span class="ladder-specs">${esc(specs)}</span>
            </div>
            ${chipsHtml}
          </div>
        </article>`;
    }).join("");

    listEl.querySelectorAll(".ladder-step[data-open]").forEach((el) => {
      el.addEventListener("click", () => openInspector(el.dataset.open));
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openInspector(el.dataset.open);
        }
      });
    });
  }

  function renderChartLegend() {
    const lg = $("chartLegend");
    if (!lg) return;
    const avail = storeParetos.stores || [];
    const parts = [];
    if (avail.length >= 2 && state.showStoreLines) {
      avail.forEach((st, idx) => {
        const m = getStoreMeta(st, idx);
        const cnt = (storeParetos.byStore[st] || []).length;
        parts.push(`<div class="legend-item"><span class="line-sample" style="background:${cssStoreVar(st, idx)};"></span> ${esc(m.short)} · ${cnt}</div>`);
      });
      parts.push(`<div class="legend-item"><span class="line-sample dashed"></span> Общая граница · ${paretoList.length}</div>`);
    } else if (avail.length === 1) {
      const m = getStoreMeta(avail[0], 0);
      parts.push(`<div class="legend-item"><span class="line-sample" style="background:${cssStoreVar(avail[0], 0)};"></span> ${esc(m.short)} · ${paretoList.length}</div>`);
    } else {
      parts.push(`<div class="legend-item"><span class="line-sample"></span> Граница Парето</div>`);
    }
    parts.push(`<div class="legend-item"><span class="dot" style="background:var(--gold);box-shadow:0 0 0 3px var(--gold-soft);"></span> Sweet Spot</div>`);
    for (const [k, col] of Object.entries(colorMap)) {
      const safeCol = safeHexColor(col);
      const shape = k === CFG.diamond_group
        ? `<span class="diamond" style="background:${safeCol}"></span>`
        : `<span class="dot" style="background:${safeCol}"></span>`;
      parts.push(`<div class="legend-item">${shape} ${esc(cleanText(k))}</div>`);
    }
    lg.innerHTML = parts.join("");
  }

  function applyFiltersAndRender() {
    if (disposed) return;
    recomputeScores();
    syncPresetButtons();
    renderConstraintBanner();
    renderStoreBar();
    renderSegmentBar();
    const activePr = getActivePreset();
    const q = state.search.trim().toLowerCase();

    filtered = computed.filter((d) => {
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
      if (state.minPrice != null && Number.isFinite(state.minPrice) && d.p < state.minPrice) return false;
      if (state.maxPrice != null && Number.isFinite(state.maxPrice) && d.p > state.maxPrice) return false;

      if (q) {
        const hay = (d.n + " " + d.b + " " + (d.st || "") + " " + d.grp + " " + d.c1 + " " + d.c2 + " " + d.c3 + " " + d.c4 + " " + d.seg + " " + (d.hl || "")).toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    storeParetos = computeStoreParetos(filtered, (d) => d.p, (d) => d.idx);
    paretoList = storeParetos.combined;
    const paretoSet = new Set(paretoList.map((d) => d.id));

    const sorted = [...filtered].sort((a, b) => a.p - b.p || b.idx - a.idx);
    let maxIdx = -1;
    for (const item of sorted) {
      if (paretoSet.has(item.id)) {
        item.pareto = true;
        item.deltaP = 0;
        if (item.idx > maxIdx) maxIdx = item.idx;
      } else {
        item.pareto = false;
        item.deltaP = Math.max(0, Math.round((maxIdx - item.idx) * 10) / 10);
      }
    }

    sweetSpotItem = null;
    if (paretoList.length >= 2) {
      const lps = paretoList.map((d) => Math.log10(Math.max(10, d.p)));
      const idxs = paretoList.map((d) => d.idx);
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

    syncFilterControlsUI();
    renderBudgetSliderUI();
    renderPicks();
    renderDealRadar();
    renderDecisionPair();
    renderParetoLadder();
    renderSmallMultiples();
    renderBumpChart();
    renderChartLegend();
    renderChart();
    renderTable();
    renderCompareTray();
  }

  function renderDealRadar() {
    const sec = $("dealRadarSection");
    const grid = $("dealRadarGrid");
    const titleEl = $("dealRadarTitle");
    const subEl = $("dealRadarSub");
    if (!sec || !grid) return;

    const cleanIds = new Set(filtered.map((d) => d.id));
    const pairDeals = (state.store === "ALL" && RAW_DEALS.length)
      ? RAW_DEALS.filter((dl) => cleanIds.has(dl.cheap_id) || cleanIds.has(dl.dear_id)).slice(0, 6)
      : [];

    if (pairDeals.length) {
      sec.hidden = false;
      if (titleEl) titleEl.textContent = "Находки: перекосы цен между магазинами";
      if (subEl) subEl.textContent = `Одна модель — разная цена в магазинах (${pairDeals.length})`;
      grid.innerHTML = pairDeals.map((dl) => {
        const maxP = Math.max(Number(dl.dear_p) || 1, Number(dl.cheap_p) || 1);
        const cheapW = Math.max(14, Math.round((Number(dl.cheap_p) / maxP) * 100));
        const cm = getStoreMeta(dl.cheap_store);
        const dm = getStoreMeta(dl.dear_store);
        const openId = cleanIds.has(dl.cheap_id) ? dl.cheap_id : dl.dear_id;
        return `
          <article class="deal-radar-card" data-open="${esc(openId)}" role="button" tabindex="0">
            <div class="dr-top">
              <span class="dr-cat">${esc(cm.short)} дешевле</span>
              <span class="dr-pct mono">−${esc(fmtInt(dl.save_pct))}%</span>
            </div>
            <div class="dr-title" title="${esc(dl.title)}">${esc(dl.title)}</div>
            <div class="dr-bars">
              <div class="dr-bar-row">
                <span class="dr-st">${esc(cm.short)}</span>
                <div class="dr-track"><div class="dr-fill" style="width:${cheapW}%;background:${cssStoreVar(dl.cheap_store)};"></div></div>
                <span class="dr-p mono">${fmtPrice(dl.cheap_p)}\u00a0₸</span>
              </div>
              <div class="dr-bar-row">
                <span class="dr-st">${esc(dm.short)}</span>
                <div class="dr-track"><div class="dr-fill" style="width:100%;background:${cssStoreVar(dl.dear_store)};"></div></div>
                <span class="dr-p mono is-dear">${fmtPrice(dl.dear_p)}\u00a0₸</span>
              </div>
            </div>
            <div class="dr-foot mono">
              <span class="dr-save">−${fmtPrice(dl.save_kzt)}\u00a0₸</span>
              <span class="dr-idx">Индекс ${Number(dl.idx || 0).toFixed(1)}</span>
            </div>
          </article>`;
      }).join("");
      grid.querySelectorAll("[data-open]").forEach((el) => {
        el.addEventListener("click", () => openInspector(el.dataset.open));
        el.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            openInspector(el.dataset.open);
          }
        });
      });
      return;
    }

    // Fallback for single-store DNS categories: real store discounts (`op > p`) or below-median bargains
    const discounted = filtered
      .filter((d) => discountPct(d) >= 5)
      .sort((a, b) => discountPct(b) - discountPct(a) || b.idx - a.idx)
      .slice(0, 6);
    if (discounted.length) {
      sec.hidden = false;
      if (titleEl) titleEl.textContent = "Находки: заметные скидки";
      if (subEl) subEl.textContent = "Сравнение текущей цены с прошлой ценой карточки";
      grid.innerHTML = discounted.map((d) => {
        const pct = discountPct(d);
        const save = Math.max(0, Number(d.op) - Number(d.p));
        const cheapW = Math.max(18, Math.round((Number(d.p) / Number(d.op)) * 100));
        const sm = getStoreMeta(d.st);
        return `
          <article class="deal-radar-card" data-open="${esc(d.id)}" role="button" tabindex="0">
            <div class="dr-top">
              <span class="dr-cat">${esc(sm.short)} · скидка</span>
              <span class="dr-pct mono">−${pct}%</span>
            </div>
            <div class="dr-title" title="${esc(d.n)}">${esc(d.n)}</div>
            <div class="dr-bars">
              <div class="dr-bar-row">
                <span class="dr-st">Сейчас</span>
                <div class="dr-track"><div class="dr-fill" style="width:${cheapW}%;background:${cssStoreVar(d.st)};"></div></div>
                <span class="dr-p mono">${fmtPrice(d.p)}\u00a0₸</span>
              </div>
              <div class="dr-bar-row">
                <span class="dr-st">Было</span>
                <div class="dr-track"><div class="dr-fill is-muted" style="width:100%"></div></div>
                <span class="dr-p mono is-dear">${fmtPrice(d.op)}\u00a0₸</span>
              </div>
            </div>
            <div class="dr-foot mono">
              <span class="dr-save">−${fmtPrice(save)}\u00a0₸</span>
              <span class="dr-idx">Индекс ${d.idx.toFixed(1)}</span>
            </div>
          </article>`;
      }).join("");
      grid.querySelectorAll("[data-open]").forEach((el) => {
        el.addEventListener("click", () => openInspector(el.dataset.open));
      });
      return;
    }

    sec.hidden = true;
    grid.innerHTML = "";
  }

  function pickTopChartModels(maxN = 8) {
    const out = [];
    const seen = new Set();
    const pushUnique = (d) => {
      if (!d || seen.has(d.id)) return;
      seen.add(d.id);
      out.push(d);
    };
    const focal = (state.activeId && filtered.find((x) => x.id === state.activeId)) || sweetSpotItem;
    if (focal) pushUnique(focal);
    for (const d of [...paretoList].reverse()) {
      if (out.length >= maxN) break;
      pushUnique(d);
    }
    if (out.length < maxN) {
      for (const d of [...filtered].sort((a, b) => b.idx - a.idx || a.p - b.p)) {
        if (out.length >= maxN) break;
        pushUnique(d);
      }
    }
    return out;
  }

  function shortModelLabel(name, maxLen = 14) {
    let s = cleanText(name || "").replace(GENERIC_NOUN_RE, "");
    s = s.replace(/\s*(черный|белый|серый|серебристый|синий|розовый|золотой|зеленый|фиолетовый|оранжевый|красный)\b/gi, "").trim();
    return s.length > maxLen ? s.slice(0, maxLen - 1) + "…" : s;
  }

  function renderSmallMultiples() {
    const grid = $("smallMultiplesGrid");
    if (!grid) return;
    const models = pickTopChartModels(8);
    if (models.length < 2) {
      grid.innerHTML = `<div class="sm-empty">Недостаточно моделей в выборке для сравнения характеристик.</div>`;
      return;
    }
    const focalId = (state.activeId && models.some((m) => m.id === state.activeId))
      ? state.activeId
      : (sweetSpotItem ? sweetSpotItem.id : models[0].id);

    // Pick highest-variance criterion among s[0..7] for chart 3
    let bestCritIdx = 0;
    let bestVar = -1;
    for (let i = 0; i < Math.min(8, scoreLabels.length); i++) {
      const vals = models.map((m) => Number((m.s || [])[i]) || 0);
      const mean = vals.reduce((a, b) => a + b, 0) / vals.length;
      const v = vals.reduce((a, x) => a + (x - mean) ** 2, 0);
      if (v > bestVar) {
        bestVar = v;
        bestCritIdx = i;
      }
    }

    const m1Lbl = cleanText(yAxes[1]?.label || "Параметр 1");
    const m2Lbl = cleanText(yAxes[2]?.label || "Параметр 2");
    const m1Lower = /шум|дб|вес|задерж|время/i.test(m1Lbl);
    const m2Lower = /шум|дб|вес|задерж|время/i.test(m2Lbl);
    const hasM1 = models.some((m) => Number(m.m1) > 0);
    const hasM2 = models.some((m) => Number(m.m2) > 0);

    const panels = [
      hasM1
        ? { title: m1Lbl, hint: m1Lower ? "Ниже — лучше" : "Выше — лучше", get: (m) => Number(m.m1) || 0, fmt: (v) => String(Math.round(v)) }
        : { title: "Индекс качества", hint: "Выше — лучше", get: (m) => Number(m.idx) || 0, fmt: (v) => v.toFixed(0) },
      hasM2
        ? { title: m2Lbl, hint: m2Lower ? "Ниже — лучше" : "Выше — лучше", get: (m) => Number(m.m2) || 0, fmt: (v) => String(Math.round(v)) }
        : { title: "Доверие / Отзывы", hint: "Выше — лучше", get: (m) => Number(m.tr) || 0, fmt: (v) => String(Math.round(v)) },
      {
        title: cleanText(scoreLabels[bestCritIdx] || "Ключевой критерий"),
        hint: "Выше — лучше (0–100)",
        get: (m) => Number((m.s || [])[bestCritIdx]) || 0,
        fmt: (v) => String(Math.round(v)),
      },
      {
        title: "Цена (₸)",
        hint: "Ниже — лучше",
        get: (m) => Number(m.p) || 0,
        fmt: (v) => fmtShortKzt(v),
      },
    ];

    grid.innerHTML = panels.map((pn) => {
      const sorted = [...models].sort((a, b) =>
        pn.hint.startsWith("Ниже") ? pn.get(a) - pn.get(b) : pn.get(b) - pn.get(a)
      );
      const maxV = Math.max(1, ...sorted.map(pn.get));
      const barsHtml = sorted.map((m) => {
        const val = pn.get(m);
        const hPct = Math.max(8, Math.round((val / maxV) * 100));
        const isFocal = m.id === focalId;
        const sm = getStoreMeta(m.st);
        const lbl = shortModelLabel(m.n, 11);
        return `
          <button type="button" class="sm-col${isFocal ? " is-focal" : ""}" data-open="${esc(m.id)}" title="${esc(m.n)} · ${esc(pn.fmt(val))}">
            <span class="sm-val mono">${esc(pn.fmt(val))}</span>
            <span class="sm-bar-track">
              <span class="sm-bar${isFocal ? " is-focal" : ""}" style="height:${hPct}%;${!isFocal ? `background:${cssStoreVar(m.st)};opacity:0.44;` : ""}"></span>
            </span>
            <span class="sm-lbl">${esc(lbl)}</span>
          </button>`;
      }).join("");
      return `
        <div class="sm-panel">
          <div class="sm-head">
            <span class="sm-title">${esc(pn.title)}</span>
            <span class="sm-hint">${esc(pn.hint)}</span>
          </div>
          <div class="sm-bars">${barsHtml}</div>
        </div>`;
    }).join("");

    grid.querySelectorAll(".sm-col[data-open]").forEach((el) => {
      el.addEventListener("click", () => openInspector(el.dataset.open));
    });
  }

  function renderBumpChart() {
    const wrap = $("bumpChartWrap");
    if (!wrap) return;
    const models = pickTopChartModels(8);
    const { scenarios } = computeMultiScenarioRanks(models, presets, 8);
    if (models.length < 2 || scenarios.length < 2) {
      wrap.innerHTML = `<div class="sm-empty">Недостаточно сценариев или моделей для построения рейтинга.</div>`;
      return;
    }

    const BUMP_COLORS = ["#4cc38a", "#60a5fa", "#f87171", "#e5a93c", "#a78bfa", "#38bdf8", "#fb923c", "#94a3b8"];
    const nRows = models.length;
    const nCols = scenarios.length;
    const W = 960;
    const padL = 68;
    const padR = 192;
    const padT = 34;
    const padB = 18;
    const rowGap = 34;
    const H = padT + padB + Math.max(1, nRows - 1) * rowGap;
    const colW = (W - padL - padR) / Math.max(1, nCols - 1);

    const xAt = (ci) => padL + ci * colW;
    const yAt = (rank) => padT + (rank - 1) * rowGap;

    const colHeaders = scenarios.map((sc, ci) => {
      const lbl = sc.label.length > 16 ? sc.label.slice(0, 15) + "…" : sc.label;
      return `<text x="${xAt(ci).toFixed(1)}" y="16" text-anchor="middle" fill="var(--text-2)" font-size="11.5" font-weight="500">${esc(lbl)}</text>`;
    }).join("");

    const seriesSvg = models.map((m, mi) => {
      const col = BUMP_COLORS[mi % BUMP_COLORS.length];
      let pathD = "";
      let nodesSvg = "";
      scenarios.forEach((sc, ci) => {
        const rk = sc.rankById[m.id] || nRows;
        const x = xAt(ci);
        const y = yAt(rk);
        if (ci === 0) {
          pathD = `M ${x.toFixed(1)} ${y.toFixed(1)}`;
        } else {
          const prevRk = scenarios[ci - 1].rankById[m.id] || nRows;
          const px = xAt(ci - 1);
          const py = yAt(prevRk);
          const mx = (px + x) / 2;
          pathD += ` C ${mx.toFixed(1)} ${py.toFixed(1)}, ${mx.toFixed(1)} ${y.toFixed(1)}, ${x.toFixed(1)} ${y.toFixed(1)}`;
        }
        nodesSvg += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="10.5" fill="var(--card)" stroke="${col}" stroke-width="2"/>` +
          `<text x="${x.toFixed(1)}" y="${(y + 3.8).toFixed(1)}" text-anchor="middle" fill="var(--text)" font-size="10.5" font-weight="600" font-family="var(--font-mono)">${rk}</text>`;
      });
      const lastRank = scenarios[nCols - 1].rankById[m.id] || nRows;
      const ly = yAt(lastRank);
      const lbl = shortModelLabel(m.n, 21);
      return `
        <g class="bump-series" data-open="${esc(m.id)}" data-mid="${esc(m.id)}" tabindex="0" role="button" aria-label="${esc(m.n)}">
          <path d="${pathD}" fill="none" stroke="${col}" stroke-width="2.4" stroke-linecap="round"/>
          ${nodesSvg}
          <text x="${(xAt(nCols - 1) + 18).toFixed(1)}" y="${(ly + 4).toFixed(1)}" fill="var(--text)" font-size="11.5" font-weight="500">${esc(lbl)}</text>
        </g>`;
    }).join("");

    wrap.innerHTML = `<svg class="bump-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Рейтинг топ-моделей по сценариям">${colHeaders}${seriesSvg}</svg>`;
    const allGroups = wrap.querySelectorAll(".bump-series");
    allGroups.forEach((g) => {
      const mid = g.dataset.mid;
      const highlight = () => allGroups.forEach((x) => x.classList.toggle("dim", x.dataset.mid !== mid));
      const clear = () => allGroups.forEach((x) => x.classList.remove("dim"));
      g.addEventListener("mouseenter", highlight);
      g.addEventListener("mouseleave", clear);
      g.addEventListener("click", () => openInspector(g.dataset.open));
      g.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openInspector(g.dataset.open);
        }
      });
    });
  }

  function renderPicks() {
    const bestMax = [...filtered].sort((a, b) => b.idx - a.idx || a.p - b.p)[0];
    const peopleChoice = [...filtered]
      .filter((d) => d.rev >= 15 && d.rat >= 4.7)
      .sort((a, b) => (b.idx - Math.log10(Math.max(10, b.p)) * 8) - (a.idx - Math.log10(Math.max(10, a.p)) * 8))[0]
      || [...filtered].filter((d) => d.rev >= 5).sort((a, b) => b.idx - a.idx)[0];
    const prices = filtered.map((d) => d.p).sort((a, b) => a - b);
    const medP = prices.length ? prices[Math.floor(prices.length / 2)] : null;
    const minP = prices.length ? prices[0] : null;
    const maxP = prices.length ? prices[prices.length - 1] : null;

    function cardHTML(cls, lbl, dotCol, item, empty, isSweet) {
      const tagHTML = `<div class="pick-tag ${cls}"><span class="sdot" style="background:${dotCol};"></span>${esc(lbl)}</div>`;
      if (!item) return `<div class="pick-card static">${tagHTML}<div class="pick-specs">${esc(empty)}</div></div>`;
      const scoreCls = isSweet ? "sweet" : (item.pareto ? "pareto" : "");
      const specsParts = [HAS_MULTI_STORES && item.st ? getStoreMeta(item.st).short : "", cleanText(item.grp), cleanText(item.c1), cleanText(item.c2)].filter(Boolean).join(" · ");
      const rev = Number(item.rev) || 0;
      const rat = Number(item.rat) || 0;
      const revBit = rev > 0 ? `<span class="rev-inline" style="flex-shrink:0;"><span class="star-ico">${starSvg(12, true)}</span>${rat.toFixed(1)} (${fmtInt(rev)})</span>` : "0 отз.";
      const pct = discountPct(item);
      const discBit = pct ? `<span class="discount-badge">−${pct}%</span>` : "";
      return `<div class="pick-card" data-open="${esc(item.id)}">
        ${tagHTML}
        <div class="pick-title" title="${esc(item.n)}">${esc(item.n)}</div>
        <div class="pick-meta">
          <div class="pick-price">${fmtPrice(item.p)}\u00a0₸ ${discBit}</div>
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
        <div class="pick-specs mono">${minP != null ? `${fmtPrice(minP)} – ${fmtPrice(maxP)}\u00a0₸` : "Нет диапазона"}</div>
        <div class="pick-meta">
          <div class="pick-price">${fmtNum(filtered.length)} <span class="unit">моделей</span></div>
          <div class="pick-score pareto-pill">Парето: ${paretoList.length}</div>
        </div>
        <div class="pick-specs mono">Медиана: ${medP ? fmtPrice(medP) + "\u00a0₸" : "—"} · ${state.segment === "ALL_MAIN" ? "Все сегменты" : esc(cleanText(state.segment))}</div>
      </div>`;
    grid.querySelectorAll(".pick-card[data-open]").forEach((el) => {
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
    const frontierDotR = W <= 640 ? 6.5 : 5;
    const pad = isNarrow ? { l: 42, r: 12, t: 16, b: 36 } : { l: 58, r: 24, t: 20, b: 42 };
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

    const availStores = storeParetos.stores || [];
    const useStoreCurves = Boolean(state.showStoreLines && availStores.length >= 2);
    const storeFrontierIds = new Set();
    if (useStoreCurves) {
      for (const st of availStores) {
        for (const item of storeParetos.byStore[st] || []) storeFrontierIds.add(item.id);
      }
    }
    const combinedFrontierIds = new Set(paretoList.map((d) => d.id));
    const anyFrontierIds = useStoreCurves ? storeFrontierIds : combinedFrontierIds;
    const scaleSrc = (state.onlyPareto && paretoList.length)
      ? filtered.filter((d) => anyFrontierIds.has(d.id))
      : filtered;

    const prices = scaleSrc.map((d) => d.p);
    const minP = Math.max(1000, Math.min(...prices) * 0.88);
    const maxP = Math.max(minP * 1.15, Math.max(...prices) * 1.12);
    const yVals = scaleSrc.map(getYVal);
    let minY = Math.min(...yVals);
    let maxY = Math.max(...yVals);
    if (state.yAxis === "idx" || state.yAxis === "tr") {
      minY = Math.max(0, Math.floor((minY - 6) / 10) * 10);
      maxY = Math.min(100, Math.ceil((maxY + 8) / 10) * 10);
    } else {
      const sp = Math.max(5, maxY - minY);
      minY = Math.max(0, minY - sp * 0.08);
      maxY = maxY + sp * 0.12;
    }
    if (maxY <= minY) maxY = minY + 10;

    const xScale = (p) => state.logScale
      ? pad.l + ((Math.log10(Math.max(1, p)) - Math.log10(minP)) / (Math.log10(maxP) - Math.log10(minP))) * plotW
      : pad.l + ((p - minP) / (maxP - minP)) * plotW;
    const yScale = (y) => pad.t + plotH - ((y - minY) / (maxY - minY)) * plotH;

    // Shaded friendly emerald "Выгодная зона" (upper-left: higher quality + lower price)
    ctx.save();
    const zw = plotW * 0.36;
    const zh = plotH * 0.36;
    ctx.beginPath();
    ctx.moveTo(pad.l, pad.t);
    ctx.lineTo(pad.l + zw, pad.t);
    ctx.quadraticCurveTo(pad.l + zw * 0.85, pad.t + zh * 0.85, pad.l, pad.t + zh);
    ctx.closePath();
    ctx.fillStyle = tv.sweetZone;
    ctx.fill();
    ctx.strokeStyle = tv.sweetZoneBorder;
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.fillStyle = tv.sweetZoneInk;
    ctx.font = `600 ${isNarrow ? 10 : 11}px ${tv.fontSans}`;
    ctx.textAlign = "left";
    ctx.fillText("Выгодная зона", pad.l + 8, pad.t + (isNarrow ? 14 : 18));
    ctx.restore();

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
    const allTicks = [3000, 5000, 10000, 15000, 25000, 40000, 60000, 100000, 150000, 250000, 400000, 600000, 1000000, 1500000, 2500000, 4000000];
    let ticks = state.logScale
      ? allTicks.filter((t) => t >= minP * 0.95 && t <= maxP * 1.04)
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
      const lbl = t >= 1_000_000 ? (t / 1_000_000).toFixed(1) + "M" : Math.round(t / 1_000) + "k";
      ctx.fillText(lbl + (isNarrow ? "" : " ₸"), px, H - pad.b + 16);
    }

    // Axis Titles
    const yOpt = yAxes.find((y) => y.id === state.yAxis) || yAxes[0];
    ctx.fillStyle = tv.muted;
    ctx.font = `500 ${isNarrow ? 11 : 12}px ${tv.fontSans}`;
    ctx.fillText("Цена (₸)", pad.l + plotW / 2, H - 8);
    ctx.save();
    ctx.translate(isNarrow ? 11 : 14, pad.t + plotH / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillText(cleanText(yOpt.label), 0, 0);
    ctx.restore();

    // Optional vertical budget slider line
    if (state.decisionBudget != null && state.decisionBudget >= minP && state.decisionBudget <= maxP) {
      const bx = Math.round(xScale(state.decisionBudget)) + 0.5;
      ctx.save();
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = tv.accent;
      ctx.globalAlpha = 0.65;
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.moveTo(bx, pad.t);
      ctx.lineTo(bx, H - pad.b);
      ctx.stroke();
      ctx.restore();
    }

    plottedPoints = [];
    const cmpSet = new Set(state.compare);

    // Non-frontier scatter dots
    if (!state.onlyPareto) {
      for (const d of filtered) {
        if (anyFrontierIds.has(d.id)) continue;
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
          ctx.globalAlpha = 0.44;
          ctx.fillStyle = col;
          ctx.fill();
        }
        ctx.restore();
      }
    }

    // Per-store & combined Pareto curves — ALWAYS rendered regardless of state.yAxis (bug #4 invariant)
    const drawCurve = (items, strokeStyle, { dashed = false, lineWidth = 2, alpha = 1 } = {}) => {
      if (!items || items.length < 2) return;
      ctx.save();
      ctx.beginPath();
      items.forEach((d, i) => {
        const x = xScale(d.p);
        const y = yScale(getYVal(d));
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      if (dashed) ctx.setLineDash([5, 4]);
      ctx.strokeStyle = strokeStyle;
      ctx.globalAlpha = alpha;
      ctx.lineWidth = lineWidth;
      ctx.stroke();
      ctx.restore();
    };

    if (useStoreCurves) {
      availStores.forEach((st, idx) => {
        const col = canvasStoreColor(st, idx, tv);
        drawCurve(storeParetos.byStore[st] || [], col, {
          dashed: state.yAxis !== "idx",
          lineWidth: 2,
          alpha: state.yAxis === "idx" ? 0.95 : 0.58,
        });
      });
      // Combined dashed envelope is drawn ON TOP so it stays visible over overlapping solid store curves
      drawCurve(paretoList, tv.text, {
        dashed: true,
        lineWidth: 1.5,
        alpha: state.yAxis === "idx" ? 0.85 : 0.6,
      });

      const dotDrawn = new Set();
      availStores.forEach((st, idx) => {
        const col = canvasStoreColor(st, idx, tv);
        for (const d of storeParetos.byStore[st] || []) {
          if (dotDrawn.has(d.id)) continue;
          dotDrawn.add(d.id);
          const x = xScale(d.p);
          const y = yScale(getYVal(d));
          plottedPoints.push({ x, y, d, r: frontierDotR + 3 });
          const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
          const isFocalActive = state.activeId && d.id === state.activeId;
          if (isSweet || isFocalActive) {
            ctx.save();
            ctx.beginPath();
            ctx.arc(x, y, frontierDotR + 6.5, 0, Math.PI * 2);
            ctx.globalAlpha = 0.22;
            ctx.fillStyle = isFocalActive ? tv.targetRing : tv.gold;
            ctx.fill();
            ctx.globalAlpha = 1;
            ctx.strokeStyle = isFocalActive ? tv.targetRing : tv.gold;
            ctx.lineWidth = 1.8;
            ctx.stroke();
            ctx.restore();
          }
          ctx.beginPath();
          ctx.arc(x, y, frontierDotR, 0, Math.PI * 2);
          ctx.fillStyle = col;
          ctx.fill();
          ctx.strokeStyle = tv.card;
          ctx.lineWidth = combinedFrontierIds.has(d.id) ? 1.8 : 1.2;
          ctx.stroke();
        }
      });
    } else {
      const singleColor = availStores.length === 1 ? canvasStoreColor(availStores[0], 0, tv) : tv.pareto;
      drawCurve(paretoList, singleColor, {
        dashed: state.yAxis !== "idx",
        lineWidth: state.yAxis === "idx" ? 2 : 1.5,
        alpha: state.yAxis === "idx" ? 1 : 0.55,
      });
      for (const d of paretoList) {
        const x = xScale(d.p);
        const y = yScale(getYVal(d));
        plottedPoints.push({ x, y, d, r: frontierDotR + 3 });
        const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
        if (isSweet) {
          ctx.save();
          ctx.beginPath();
          ctx.arc(x, y, frontierDotR + 5.5, 0, Math.PI * 2);
          ctx.globalAlpha = 0.20;
          ctx.fillStyle = tv.gold;
          ctx.fill();
          ctx.globalAlpha = 1;
          ctx.strokeStyle = tv.gold;
          ctx.lineWidth = 1.6;
          ctx.stroke();
          ctx.restore();
        }
        ctx.beginPath();
        ctx.arc(x, y, frontierDotR, 0, Math.PI * 2);
        ctx.fillStyle = isSweet ? tv.gold : singleColor;
        ctx.fill();
        ctx.strokeStyle = tv.card;
        ctx.lineWidth = 1.6;
        ctx.stroke();
      }
    }

    const ringSrc = state.onlyPareto ? scaleSrc : filtered;
    for (const d of ringSrc) {
      if (cmpSet.has(d.id) || state.favorites.has(d.id)) {
        const x = xScale(d.p);
        const y = yScale(getYVal(d));
        ctx.beginPath();
        ctx.arc(x, y, frontierDotR + 3.5, 0, Math.PI * 2);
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
        const minCoordDist = isNarrow ? 72 : 42;
        if (!isSweet && labeledCoords.some((c) => Math.hypot(c.x - x, c.y - y) < minCoordDist)) continue;
        let shortN = d.n.replace(GENERIC_NOUN_RE, "").trim();
        shortN = shortN.replace(/\s*(черный|белый|серый|серебристый|синий|розовый|золотой|зеленый|фиолетовый|оранжевый|красный)\b/gi, "").trim();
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
          if (!placedBoxes.some((b) => !(c.bx + tw + boxGap < b.bx || c.bx > b.bx + b.tw + boxGap || c.by + th + 8 < b.by || c.by > b.by + b.th + 8))) {
            chosen = c;
            break;
          }
        }
        if (!chosen || placedBoxes.length >= (isNarrow ? 4 : 9)) continue;
        placedBoxes.push({ ...chosen, tw, th });
        labeledCoords.push({ x, y });

        const lblCol = isSweet ? tv.gold : (availStores.length ? canvasStoreColor(d.st, 0, tv) : tv.pareto);
        ctx.save();
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(chosen.bx + (chosen.bx > x ? 0 : tw), chosen.by + th / 2);
        ctx.strokeStyle = lblCol;
        ctx.globalAlpha = 0.55;
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.restore();

        ctx.fillStyle = tv.chartLabelBg;
        ctx.strokeStyle = lblCol;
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
    const isMobileHit = rect.width < 640 || isTouch;
    const hitRadius = isMobileHit ? 26 : 12;
    const paretoPriorityRadius = isMobileHit ? 28 : 13;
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
    canvasEl.addEventListener("pointerdown", (e) => {
      lastPointerType = e.pointerType || "mouse";
    });
    canvasEl.addEventListener("pointermove", (e) => {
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
        if (HAS_MULTI_STORES && d.st) badges += `<span class="tt-badge"><span class="sdot" style="background:${cssStoreVar(d.st)};"></span>${esc(d.st)}</span>`;
        if (isSweet) badges += `<span class="tt-badge"><span class="sdot" style="background:var(--gold);"></span>Sweet Spot</span>`;
        if (d.pareto) badges += `<span class="tt-badge"><span class="sdot" style="background:var(--pareto);"></span>Парето</span>`;
        badges += `<span class="tt-badge"><span class="sdot" style="background:${safeHexColor(colorMap[d.grp])};"></span>${esc(cleanText(d.grp))}</span>`;
        if (d.hl) badges += `<span class="tt-badge">${esc(cleanText(d.hl))}</span>`;
        const psuRow = d.psu
          ? `<span>Блок питания:</span><strong>${d.psu === "встроенный" ? "Встроенный" : (d.psu === "внешний" ? "Внешний" : "Не указано")}${d.psus && d.psu !== "не указано" ? " (" + esc(cleanText(d.psus)) + ")" : ""}</strong>`
          : "";
        const cm = confMeta(d);
        const pct = discountPct(d);
        const priceStr = pct ? `${fmtPrice(d.p)}\u00a0₸ (−${pct}%, было ${fmtPrice(d.op)}\u00a0₸)` : `${fmtPrice(d.p)}\u00a0₸`;
        tooltipEl.innerHTML = `
          <div class="tt-badges">${badges}</div>
          <div class="tt-title">${esc(d.n)}</div>
          <div class="tt-grid">
            <span>Цена:</span><strong class="mono">${priceStr}</strong>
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
    canvasEl.addEventListener("click", (e) => {
      const isTouch = lastPointerType === "touch";
      if (isTouch) tooltipEl.classList.remove("visible");
      const { best } = findChartPoint(e.clientX, e.clientY, isTouch);
      if (best) openInspector(best.d.id);
      else if (hoveredPoint && !isTouch) openInspector(hoveredPoint.d.id);
    });
  }

  function getSortedList() {
    const list = [...filtered];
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
      if (d.fl && d.fl.some((f) => f.includes("scam") || f.includes("fake") || f.includes("fixed"))) {
        tags += `<span class="tag tag-warn">${uiSvg("alert", 12)} аудит</span>`;
      }
      if (d.dup && d.twp) tags += `<span class="tag tag-dup">дубль (есть ${fmtPrice(d.twp)}\u00a0₸)</span>`;

      const pct = discountPct(d);
      const priceCell = pct
        ? `<div>${fmtPrice(d.p)}\u00a0₸</div><div class="price-disc-line"><span class="discount-badge">−${pct}%</span><s class="old-price">${fmtPrice(d.op)}\u00a0₸</s></div>`
        : `${fmtPrice(d.p)}\u00a0₸`;

      const revCol = `${revStarsHTML(d)}<span class="rev-sep" aria-hidden="true">·</span><div style="font-size:12px;color:var(--muted);">дов. ${fmtTrust(d.tr)}</div>`;
      const smShort = getStoreMeta(d.st).short;
      const isFav = state.favorites.has(d.id);

      return `<tr data-id="${esc(d.id)}" class="${state.activeId === d.id ? "selected-row" : ""}">
        <td class="c-actions"><div style="display:flex;gap:4px;">
          <button type="button" class="icon-btn ${cmpSet.has(d.id) ? "cmp-on" : ""}" data-cmp="${esc(d.id)}" title="Сравнить (до 4)" aria-label="Сравнить">${uiSvg("scale", 14)}<span class="mobile-act-lbl">${cmpSet.has(d.id) ? "В сравн." : "Сравнить"}</span></button>
          <button type="button" class="icon-btn ${isFav ? "fav-on" : ""}" data-fav="${esc(d.id)}" title="В избранное" aria-label="В избранное">${starSvg(14, isFav)}<span class="mobile-act-lbl">${isFav ? "В избр." : "Избр."}</span></button>
          <a class="icon-btn mobile-only-link" href="${esc(safeUrl(d.u))}" target="_blank" rel="noopener" aria-label="Открыть на ${esc(storeLabel(d))}">${esc(smShort)} ${uiSvg("ext", 13)}</a>
        </div></td>
        <td class="num c-rank" style="color:var(--muted);">${start + idx + 1}</td>
        <td class="c-model" style="max-width:280px;"><span class="model-name">${esc(d.n)}</span><div class="model-sub">${tags}</div></td>
        <td class="num c-price" style="font-weight:500;">${priceCell}</td>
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

    tbody.querySelectorAll("td.c-actions").forEach((td) => td.addEventListener("click", (e) => e.stopPropagation()));
    tbody.querySelectorAll("tr[data-id]").forEach((tr) => tr.addEventListener("click", () => openInspector(tr.dataset.id)));
    tbody.querySelectorAll("button[data-cmp]").forEach((b) => b.addEventListener("click", () => toggleCompare(b.dataset.cmp)));
    tbody.querySelectorAll("button[data-fav]").forEach((b) => b.addEventListener("click", () => toggleFav(b.dataset.fav)));
  }

  function openInspector(id) {
    const d = computed.find((x) => x.id === id);
    if (!d) return;
    closeReportPopover();
    reportCurrentItem = d;
    state.activeId = id;
    const { hw, tr } = getNormalizedWeights();
    const isCmp = state.compare.includes(id);
    const isFav = state.favorites.has(id);
    const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
    const col = safeHexColor(colorMap[d.grp]);
    const trNum = Number(d.tr) || 0;
    const revNum = Number(d.rev) || 0;
    const ratNum = Number(d.rat) || 0;
    const pct = discountPct(d);

    let badges = `${storeBadge(d)}<span class="cat-pill"><span class="sdot" style="background:${col};"></span>${esc(cleanText(d.grp))}</span>`;
    badges += `<span class="tag">${esc(cleanText(d.seg))}</span>`;
    if (isSweet) badges += `<span class="tag tag-sweet"><span class="sdot" style="background:var(--gold);"></span>Sweet Spot</span>`;
    if (d.pareto) badges += `<span class="tag tag-pareto"><span class="sdot" style="background:var(--pareto);"></span>Парето</span>`;
    if (pct) badges += `<span class="discount-badge">−${pct}%</span>`;
    if (d.hl) badges += `<span class="tag ${/SMR/i.test(cleanText(d.hl)) ? "tag-warn" : "tag-blue"}">${esc(cleanText(d.hl))}</span>`;
    const cm = confMeta(d);
    badges += `<span class="tag ${cm.cls}" title="${esc(cleanText(d.cfn || ""))}"><span class="sdot" style="background:${cm.dot};"></span>Достоверность: ${esc(cm.label)}</span>`;
    $("insBadges").innerHTML = badges;
    $("insTitle").textContent = d.n;
    const oldBit = pct ? ` (было ${fmtPrice(d.op)}\u00a0₸, −${pct}%)` : "";
    $("insSub").textContent =
      `${fmtPrice(d.p)}\u00a0₸${oldBit} · индекс ${d.idx.toFixed(1)} / 100 · доверие ${fmtTrust(trNum)}/100 (${revNum > 0 ? ratNum.toFixed(1) + ", " + fmtInt(revNum) + " отз." : "нет отзывов"})` +
      (d.cfn ? ` · ${cleanText(d.cfn)}` : "");

    let alerts = "";
    if (d.fl && d.fl.length) {
      const isWarn = d.fl.some((f) => f.includes("scam") || f.includes("fake") || f.includes("fixed") || f.includes("mismatch"));
      alerts += `<div class="alert-box ${isWarn ? "" : "info"}"><strong>Заметки очистки данных</strong>` +
        d.fl.map((f) => `<div>• ${esc(cleanText(flagText[f] || f))}</div>`).join("") + `</div>`;
    }
    if (d.dup && d.twp) {
      alerts += `<div class="alert-box"><div><strong>Есть карточка этой модели дешевле: ${fmtPrice(d.twp)}\u00a0₸</strong> (экономия ${fmtPrice(d.p - d.twp)}\u00a0₸)</div></div>`;
    }

    const critList = (METH && METH.criteria) || [];
    let bdHTML = scoreLabels.map((lbl, i) => {
      const val = Math.max(0, Math.min(100, Number(d.s && d.s[i]) || 0));
      const contrib = (val * (hw[i] || 0)).toFixed(1);
      const wp = Math.round((hw[i] || 0) * 100);
      const c = critList[i];
      const tip = c ? `${c.specs} · ${c.anchors}` : "";
      const fillCls = val >= 92 ? "bd-fill bd-fill-standout" : "bd-fill";
      return `<div class="bd-row">
        <span class="${tip ? "has-tip" : ""}" style="color:var(--text-2);font-weight:500;" title="${esc(tip)}">${esc(cleanText(lbl))}</span>
        <div class="bd-track"><div class="${fillCls}" style="width:${val}%"></div></div>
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
      .filter((x) =>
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
    const altsHTML = alts.length ? alts.map((a) => `
      <div class="alt-item" data-open="${esc(a.id)}">
        <div style="min-width:0;">
          <div style="font-weight:600;font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;display:flex;align-items:center;gap:6px;">${storeBadge(a)}<span style="overflow:hidden;text-overflow:ellipsis;">${esc(a.n)}</span></div>
          <div style="font-size:12px;color:var(--muted);display:flex;align-items:center;gap:4px;flex-wrap:wrap;">${esc(cleanText(a.grp))} · ${esc(cleanText(a.c1))} · ${esc(cleanText(a.c2))} · ${(Number(a.rev) || 0) > 0 ? (Number(a.rat) || 0).toFixed(1) + " (" + fmtInt(Number(a.rev) || 0) + ")" : "0 отз."}</div>
        </div>
        <div style="text-align:right;flex-shrink:0;">
          <div class="num" style="font-weight:500;font-size:12.5px;">${fmtPrice(a.p)}\u00a0₸</div>
          <div class="num" style="font-size:12px;font-weight:500;color:${a.idx >= d.idx ? "var(--green)" : "var(--muted)"};">${a.idx.toFixed(1)} / 100</div>
        </div>
      </div>`).join("") : `<div style="font-size:12px;color:var(--muted);">Нет совместимых альтернатив в ±22% по цене</div>`;

    const sm = getStoreMeta(d.st);
    const twinDeal = DEAL_BY_ITEM_ID.get(d.id);
    const verdict = computePeerVerdict(d, filtered.length >= 4 ? filtered : computed.filter((x) => x.main && !x.dup && !x.susp), scoreLabels);
    const medText = verdict.vsMedPct <= -6
      ? `на ${Math.abs(verdict.vsMedPct)}% дешевле аналогов`
      : (verdict.vsMedPct >= 6 ? `на ${verdict.vsMedPct}% дороже аналогов` : "в цене своего класса");
    const verdictTraits = [
      ...verdict.pros.map((p) => `<span class="trait-chip pro">+ ${esc(p)}</span>`),
      ...verdict.cons.map((c) => `<span class="trait-chip con">− ${esc(c)}</span>`),
    ].join("");
    const verdictBox = `
      <div class="ins-verdict">
        <div class="ins-verdict-top">
          <span class="verdict-pill is-${esc(verdict.tier || "mid")}">${esc(verdict.badgeLabel)} · #${verdict.rank} из ${fmtInt(verdict.total)}</span>
          <span class="ins-verdict-med">${esc(medText)}</span>
        </div>
        ${verdictTraits ? `<div class="dp-chips">${verdictTraits}</div>` : ""}
      </div>`;
    const twinPills = twinDeal ? (() => {
      const cm = getStoreMeta(twinDeal.cheap_store);
      const dm = getStoreMeta(twinDeal.dear_store);
      return `<div class="ins-store-compare">
        <span class="ins-sc-pill is-best"><span class="sdot" style="background:${cm.color};"></span>${esc(cm.short)} ${fmtPrice(twinDeal.cheap_p)}\u00a0₸</span>
        <span class="ins-sc-pill"><span class="sdot" style="background:${dm.color};"></span>${esc(dm.short)} ${fmtPrice(twinDeal.dear_p)}\u00a0₸</span>
        <span class="dr-pct mono">−${twinDeal.save_pct}%</span>
      </div>`;
    })() : "";
    const priceBanner = pct
      ? `<div class="ins-price-banner"><span class="ins-cur-price mono">${fmtPrice(d.p)}\u00a0₸</span><s class="old-price">${fmtPrice(d.op)}\u00a0₸</s><span class="discount-badge">−${pct}%</span></div>`
      : "";
    const openCls = `btn-primary store-${sm.cls.replace(/^tag-/, "")}`;
    $("insBody").innerHTML = `
      ${priceBanner}
      ${twinPills}
      ${verdictBox}
      <div class="cta-row">
        <a class="${openCls}" href="${esc(safeUrl(d.u))}" target="_blank" rel="noopener">Открыть на ${esc(storeLabel(d))} ↗</a>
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
    $("insBody").querySelectorAll(".alt-item[data-open]").forEach((el) => {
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
    $("compareChips").innerHTML = state.compare.map((id) => {
      const d = computed.find((x) => x.id === id);
      return d ? `<div class="cmp-chip"><span title="${esc(d.n)}">${esc(d.n)}</span><button type="button" data-rm="${esc(id)}" aria-label="Убрать">${uiSvg("x", 12)}</button></div>` : "";
    }).join("");
    $("btnOpenCompare").textContent = `Сравнить (${state.compare.length})`;
    tray.querySelectorAll("button[data-rm]").forEach((b) => {
      b.addEventListener("click", () => toggleCompare(b.dataset.rm));
    });
  }

  function openCompareModal() {
    const items = state.compare.map((id) => computed.find((x) => x.id === id)).filter(Boolean);
    if (!items.length) return;
    const rows = [
      ...(HAS_MULTI_STORES ? [{ lbl: "Магазин", get: () => 0, fmt: (d) => `${storeBadge(d)} <strong style="font-weight:500;">${esc(storeLabel(d))}</strong>`, best: null }] : []),
      {
        lbl: "Цена",
        get: (d) => d.p,
        fmt: (d) => `<span class="num" style="font-weight:600;">${fmtPrice(d.p)}\u00a0₸</span> ${discountInlineHtml(d)}`,
        best: "min",
      },
      { lbl: "Индекс (текущий пресет)", get: (d) => d.idx, fmt: (d) => `<span class="num" style="font-weight:600;">${d.idx.toFixed(1)}</span> / 100`, best: "max" },
      { lbl: "Доверие / Отзывы", get: (d) => Number(d.tr) || 0, fmt: (d) => `<span class="num">${fmtTrust(d.tr)}/100</span> (${(Number(d.rev) || 0) > 0 ? (Number(d.rat) || 0).toFixed(1) + ", " + fmtInt(Number(d.rev) || 0) + " отз." : "0 отз."})`, best: "max" },
      {
        lbl: "Достоверность спек",
        get: (d) => d.cfp || 90,
        fmt: (d) => {
          const cm = confMeta(d);
          return `<span class="sdot" style="background:${cm.dot};margin-right:6px;"></span>${esc(cm.label)}${d.cfn ? `<div style="font-size:12px;color:var(--muted);margin-top:2px;">${esc(cleanText(d.cfn))}</div>` : ""}`;
        },
        best: "max",
      },
      { lbl: "Сегмент / Группа", get: () => 0, fmt: (d) => `${esc(cleanText(d.seg))} · ${esc(cleanText(d.grp))}`, best: null },
      { lbl: cleanText(cols[0]), get: () => 0, fmt: (d) => esc(cleanText(d.c1) || "—"), best: null },
      { lbl: cleanText(cols[1]), get: () => 0, fmt: (d) => esc(cleanText(d.c2) || "—"), best: null },
      { lbl: cleanText(cols[2]), get: () => 0, fmt: (d) => esc(cleanText(d.c3) || "—"), best: null },
      { lbl: cleanText(cols[3]), get: () => 0, fmt: (d) => esc(cleanText(d.c4) || "—"), best: null },
      ...(items.some((d) => d.psu) ? [{
        lbl: "Блок питания",
        get: (d) => d.psu === "встроенный" ? 2 : (d.psu === "не указано" ? 1 : 0),
        fmt: (d) => (d.psu === "встроенный" ? "<strong>Встроенный</strong>" : (d.psu === "внешний" ? "Внешний" : "Не указано")) +
          (d.psus && d.psu !== "не указано" ? `<div style="font-size:12px;color:var(--muted);">${esc(cleanText(d.psus))}</div>` : ""),
        best: "max",
      }] : []),
      ...scoreLabels.map((sl, i) => ({
        lbl: `Балл: ${cleanText(sl)}`,
        get: (d) => (d.s && d.s[i]) || 0,
        fmt: (d) => `<span class="num" style="font-weight:500;">${(Number(d.s && d.s[i]) || 0).toFixed(0)}</span> / 100`,
        best: "max",
      })),
    ];

    const head = items.map((d) => {
      const sm = getStoreMeta(d.st);
      const cls = `btn-primary store-${sm.cls.replace(/^tag-/, "")}`;
      return `<th><div style="font-size:12.5px;font-weight:600;color:var(--text);margin-bottom:8px;">${esc(d.n)}</div><a class="${cls}" href="${esc(safeUrl(d.u))}" target="_blank" rel="noopener" style="height:28px;">${esc(sm.short)} ↗</a></th>`;
    }).join("");
    const body = rows.map((r) => {
      let bv = null;
      if (r.best === "max") bv = Math.max(...items.map(r.get));
      if (r.best === "min") bv = Math.min(...items.map(r.get));
      const allEq = bv !== null && items.every((d) => r.get(d) === bv);
      return `<tr><th style="width:196px;text-align:left;">${esc(r.lbl)}</th>` +
        items.map((d) => `<td class="${r.best && items.length > 1 && !allEq && r.get(d) === bv ? "win" : ""}">${r.fmt(d)}</td>`).join("") + `</tr>`;
    }).join("");
    const radarHtml = items.length >= 2 ? renderRadarSvg(items, scoreLabels) : "";
    $("compareBody").innerHTML = `${radarHtml}<div class="compare-table-wrap"><table class="cmp-table"><thead><tr><th>Параметр</th>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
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
        <span style="display:inline-flex;align-items:center;gap:6px;"><span class="sdot" style="background:var(--green);"></span>Высокая: <strong class="num">${esc(fmtNum(cs.high))}</strong></span>
        <span style="display:inline-flex;align-items:center;gap:6px;"><span class="sdot" style="background:var(--gold);"></span>Средняя: <strong class="num">${esc(fmtNum(cs.med))}</strong></span>
        <span style="display:inline-flex;align-items:center;gap:6px;"><span class="sdot" style="background:var(--pareto);"></span>Оценка: <strong class="num">${esc(fmtNum(cs.low))}</strong></span>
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
    const hasBuckets = Object.values(bb).some((obj) => obj && Object.keys(obj).length);
    if (hasBuckets) {
      for (const [bk, title, cls] of bucketDefs) {
        const entries = Object.entries(bb[bk] || {});
        if (!entries.length) continue;
        detailGrid += `<div class="audit-sec-title">${esc(title)}</div><div class="audit-grid">` +
          entries.map(([k, v]) => `<div class="audit-stat ${cls}"><div class="av">${esc(fmtNum(v))}</div><div class="al">${esc(cleanText(auditLabels[k] || flagText[k] || k))}</div></div>`).join("") +
          `</div>`;
      }
    } else {
      detailGrid = `<div class="audit-grid">` + Object.entries(c).map(([k, v]) =>
        `<div class="audit-stat"><div class="av">${esc(fmtNum(v))}</div><div class="al">${esc(cleanText(auditLabels[k] || flagText[k] || k))}</div></div>`
      ).join("") + `</div>`;
    }

    const exHtml = Object.entries(AUDIT.examples || {}).filter(([, arr]) => arr && arr.length).map(([k, arr]) => `
      <div style="margin-bottom:12px;">
        <div style="font-weight:600;font-size:12.5px;margin-bottom:8px;">${esc(cleanText(flagText[k] || auditLabels[k] || k))} <span class="num" style="color:var(--muted);">(${esc(fmtNum(c[k] || arr.length))})</span></div>
        <div style="display:flex;flex-direction:column;gap:4px;">
          ${arr.slice(0, 6).map((e) => `<div class="audit-ex-row">
            <span><strong style="font-weight:500;">${esc(e.name)}</strong> — <span style="color:var(--muted);">${esc(cleanText(e.detail))}</span></span>
            <span class="num" style="font-weight:500;">${esc(fmtPrice(e.price))}\u00a0₸</span>
          </div>`).join("")}
        </div>
      </div>`).join("");
    $("auditBody").innerHTML = `${topKpis}${detailGrid}${exHtml || '<div style="color:var(--muted);">Аномалий не зафиксировано.</div>'}`;
    $("auditModal").classList.add("open");
    syncModalBodyClass();
  }

  function exportCsv() {
    const list = getSortedList();
    const hasPsu = list.some((d) => d.psu);
    const hasOp = list.some((d) => discountPct(d) > 0);
    const header = [
      ...(HAS_MULTI_STORES ? ["Магазин"] : []),
      "Модель", "Бренд", "Сегмент", "Группа", "Цена",
      ...(hasOp ? ["Старая_цена", "Скидка_%"] : []),
      "Индекс", "Парето", "Доверие", "Отзывы", "Рейтинг",
      ...cols,
      ...(hasPsu ? ["Блок_питания", "Источник_БП"] : []),
      "Ссылка",
    ];
    const lines = [header.map(csvCell).join(",")];
    for (const d of list) {
      const pct = discountPct(d);
      const row = [
        ...(HAS_MULTI_STORES ? [storeLabel(d)] : []),
        d.n, d.b, d.seg, d.grp, d.p,
        ...(hasOp ? [pct ? d.op : "", pct ? pct : ""] : []),
        d.idx, d.pareto, d.tr, d.rev, d.rat,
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
    a.download = `kts_${activeSlug}_${state.preset}.csv`;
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

  $("btnLogScale").addEventListener("click", (e) => {
    state.logScale = !state.logScale;
    e.currentTarget.classList.toggle("accent-active", state.logScale);
    renderChart();
  });
  $("btnShowLabels").addEventListener("click", (e) => {
    state.showLabels = !state.showLabels;
    e.currentTarget.classList.toggle("accent-active", state.showLabels);
    renderChart();
  });
  $("btnOnlyPareto").addEventListener("click", (e) => {
    // onlyPareto is a chart-canvas-only view option: it never filters the catalog/table.
    state.onlyPareto = !state.onlyPareto;
    e.currentTarget.classList.toggle("red-active", state.onlyPareto);
    renderChart();
  });
  $("fSort").addEventListener("change", (e) => {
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
  $("btnReportError")?.addEventListener("click", () => {
    const pop = $("reportPopover");
    if (pop && !pop.hidden) closeReportPopover();
    else openReportPopover();
  });
  $("drawerBackdrop").addEventListener("click", closeInspector);
  $("btnOpenCompare").addEventListener("click", openCompareModal);
  $("btnCloseCompare").addEventListener("click", closeLocalModals);
  $("compareModal").addEventListener("click", (e) => { if (e.target.id === "compareModal") closeLocalModals(); });
  $("btnCloseAudit").addEventListener("click", closeLocalModals);
  $("auditModal").addEventListener("click", (e) => { if (e.target.id === "auditModal") closeLocalModals(); });
  $("btnClearCompare").addEventListener("click", () => {
    state.compare = [];
    saveLS(LS_CMP, []);
    renderCompareTray();
    renderChart();
    renderTable();
  });
  $("btnExportCsv").addEventListener("click", exportCsv);

  // Friendly Pareto explainer toggle, PNG export with Pareto footer, & shareable deep-link
  $("btnParetoHelp")?.addEventListener("click", () => {
    const box = $("paretoHelpBox");
    const btn = $("btnParetoHelp");
    if (!box) return;
    box.hidden = !box.hidden;
    if (btn) btn.setAttribute("aria-expanded", String(!box.hidden));
  });
  $("btnChartPng")?.addEventListener("click", () => {
    const src = $("paretoCanvas");
    if (!src || !src.width || !src.height) return;
    const footerH = 44;
    const out = document.createElement("canvas");
    out.width = src.width;
    out.height = src.height + footerH * (window.devicePixelRatio || 1);
    const ctx = out.getContext("2d");
    const tv = themeVars();
    const dpr = window.devicePixelRatio || 1;
    ctx.fillStyle = tv.card;
    ctx.fillRect(0, 0, out.width, out.height);
    ctx.drawImage(src, 0, 0);
    ctx.fillStyle = tv.muted;
    ctx.font = `500 ${12 * dpr}px ${tv.fontSans}`;
    ctx.textAlign = "left";
    ctx.fillText(`${cleanTitle} · Pareto`, 16 * dpr, src.height + 26 * dpr);
    ctx.textAlign = "right";
    ctx.fillText("pareto.showalove.ru", out.width - 16 * dpr, src.height + 26 * dpr);
    const a = document.createElement("a");
    a.href = out.toDataURL("image/png");
    a.download = `pareto-${activeSlug}.png`;
    a.click();
  });
  $("btnChartShare")?.addEventListener("click", async () => {
    const btn = $("btnChartShare");
    const sp = new URLSearchParams();
    if (state.preset && state.preset !== presets[0]?.id) sp.set("preset", state.preset);
    if (state.store && state.store !== "ALL") sp.set("store", state.store);
    if (state.decisionBudget != null) sp.set("budget", String(state.decisionBudget));
    if (state.activeId) sp.set("item", state.activeId);
    const qs = sp.toString();
    const shareUrl = `${location.origin}/${activeSlug}${qs ? "?" + qs : ""}`;
    try {
      await navigator.clipboard.writeText(shareUrl);
      if (btn) {
        btn.classList.add("accent-active");
        const oldTitle = btn.title;
        btn.title = "Ссылка скопирована!";
        setTimeout(() => { btn.classList.remove("accent-active"); btn.title = oldTitle; }, 1600);
      }
    } catch {
      window.prompt("Скопируйте ссылку:", shareUrl);
    }
  });

  // Strict single-layer Escape order: #cmdPaletteModal -> #filterSheet -> #methodologyModal -> #compareModal/#auditModal -> #inspectorDrawer
  // Each handler acts ONLY if it owns the topmost open layer, then stops propagation so exactly one layer closes per keypress.
  onGlobal(document, "keydown", (e) => {
    if (e.key !== "Escape") return;
    if (document.getElementById("cmdPaletteModal")?.classList.contains("open")) return;
    if ($("filterSheet")?.classList.contains("open")) {
      e.preventDefault();
      e.stopImmediatePropagation();
      closeFilterSheet();
      return;
    }
    if (document.getElementById("methodologyModal")?.classList.contains("open")) return;
    if ($("compareModal")?.classList.contains("open") || $("auditModal")?.classList.contains("open")) {
      e.preventDefault();
      e.stopImmediatePropagation();
      closeLocalModals();
      return;
    }
    if ($("inspectorDrawer")?.classList.contains("open")) {
      e.preventDefault();
      e.stopImmediatePropagation();
      const pop = $("reportPopover");
      if (pop && !pop.hidden) {
        closeReportPopover();
        return;
      }
      closeInspector();
    }
  });
  // Allows shared modules (methodology modal) to close the inspector through the real close path
  onGlobal(document, "kts:close-inspector", () => {
    if (!disposed) closeInspector();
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
    getStoreParetos: () => storeParetos,
    hasMultiStores: () => HAS_MULTI_STORES,
    openInspector,
    applyFiltersAndRender,
    recomputeScores,
    closeAllOverlays,
    setMobileView,
    setDesktopView,
    openFilterSheet,
    closeFilterSheet,
    setBudgetSlider: setDecisionBudget,
    safeUrl,
    csvCell,
  };
  window.__STUDIO_DEBUG__ = debugApi;

  // Apply optional deep-link params (?preset=&store=&budget=&item=)
  const urlParams = new URLSearchParams(window.location.search || "");
  const qPreset = urlParams.get("preset");
  if (qPreset && presets.some((p) => p.id === qPreset)) {
    state.preset = qPreset;
    const pr = presets.find((p) => p.id === qPreset);
    if (pr && Array.isArray(pr.w)) state.weights = [...pr.w];
  }
  const qStore = urlParams.get("store");
  if (qStore && AVAILABLE_STORES.includes(qStore)) state.store = qStore;
  const qBudget = Number(urlParams.get("budget"));
  if (Number.isFinite(qBudget) && qBudget > 0) state.decisionBudget = Math.round(qBudget);

  // Boot view
  renderWeightsGrid();
  applyFiltersAndRender();
  const qItem = urlParams.get("item");
  if (qItem && computed.some((x) => x.id === qItem)) {
    openInspector(qItem);
  }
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
    closeFilterSheet();
    if (document.getElementById("methodologyModal")?.classList.contains("open")) {
      closeMethodologyModal();
    }
    document.body.classList.remove("modal-open");
    if (window.__STUDIO_DEBUG__ === debugApi) {
      delete window.__STUDIO_DEBUG__;
    }
  };
}

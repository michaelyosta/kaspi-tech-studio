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

function pluralModels(n) {
  const m100 = Math.abs(n) % 100;
  const m10 = m100 % 10;
  if (m100 >= 11 && m100 <= 14) return "моделей";
  if (m10 === 1) return "модель";
  if (m10 >= 2 && m10 <= 4) return "модели";
  return "моделей";
}

function formatBumpHeader(rawLabel) {
  let s = cleanText(rawLabel || "").replace(/\s*\([^)]*\)\s*/g, " ").replace(/\s{2,}/g, " ").trim();
  if (!s) s = cleanText(rawLabel || "");
  if (s.length <= 16) return [s];
  const words = s.split(/\s+/);
  if (words.length >= 2) {
    let line1 = "";
    let line2 = "";
    for (const w of words) {
      if (!line1 || (!line2 && line1.length + 1 + w.length <= 15)) {
        line1 = line1 ? `${line1} ${w}` : w;
      } else {
        line2 = line2 ? `${line2} ${w}` : w;
      }
    }
    if (line1 && line2) {
      if (line1.length > 16) line1 = line1.slice(0, 15).trim() + "…";
      if (line2.length > 16) line2 = line2.slice(0, 15).trim() + "…";
      return [line1, line2];
    }
  }
  return [s.slice(0, 15).trim() + "…"];
}

function fmtShortKzt(p) {
  const n = Number(p);
  if (!Number.isFinite(n)) return "—";
  if (Math.abs(n) >= 1_000_000) return `${(n / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  if (Math.abs(n) >= 1_000) return `${Math.round(n / 1_000)}k`;
  return String(Math.round(n));
}

const GENERIC_NOUN_RE = /^(?:Видеокарта|Монитор|Холодильник|Ноутбук|Телевизор|Стиральная машина|Пылесос|Робот-пылесос|Кофемашина|Кофеварка|Электрочайник|Мясорубка)\s+/i;

const COMMON_FLAG_TEXT = {
  missing_brightness: "Не указана яркость (кд/м²)",
  missing_diag: "Не указана диагональ экрана",
  missing_hz: "Не указана частота обновления (Гц)",
  missing_res: "Не указано разрешение экрана",
  missing_response_time: "Не указано время отклика",
  missing_tdp: "Не указан TDP (Вт)",
  missing_noise: "Не указан уровень шума (дБ)",
  missing_weight: "Не указан вес",
  missing_freq: "Не указана частота",
  missing_speed: "Не указана скорость",
  missing_nand: "Не указан тип памяти NAND",
  missing_audio: "Не указан аудиокодек",
  missing_sata: "Не указано число портов SATA",
  missing_connectors: "Не указаны разъёмы",
  missing_protections: "Не указаны защиты БП",
  missing_cooling: "Не указана система охлаждения",
  missing_process: "Не указан техпроцесс",
  missing_year: "Не указан год выпуска",
  missing_fans: "Не указано число вентиляторов",
  raw_sku_nobrand: "Название без бренда (сырой SKU)",
  soc_estimated: "Производительность чипсета оценена приближённо",
  anc_rescued: "Наличие ANC восстановлено из названия/описания",
  kind_fixed_air: "Тип кулера исправлен на воздушный",
  socket_normalized: "Сокет нормализован по названию модели",
  datasheet_corrected: "Параметры уточнены по спецификации производителя",
  cl_rescued: "Тайминги CL восстановлены из названия/SKU",
  psu_inferred_spec: "Параметры БП определены по косвенным признакам",
  spam_listing_detected: "Признаки спам-листинга или искажённого названия",
  battery_outlier_ignored: "Некорректная автономность в карточке (мАч / ожидание / >200 ч) — отброшено",
};

function humanizeFlag(flag, flagTextMap) {
  const key = String(flag || "").trim();
  if (!key) return "";
  const direct = (flagTextMap && flagTextMap[key]) || COMMON_FLAG_TEXT[key];
  if (direct) return cleanText(direct);
  if (key.startsWith("missing_")) {
    return `Не указан параметр: ${key.slice(8).replace(/_/g, " ")}`;
  }
  return cleanText(key.replace(/_/g, " "));
}

function niceAxisStep(rawStep) {
  if (!Number.isFinite(rawStep) || rawStep <= 0) return 1;
  const mag = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const norm = rawStep / mag;
  if (norm <= 1) return 1 * mag;
  if (norm <= 2) return 2 * mag;
  if (norm <= 2.5) return 2.5 * mag;
  if (norm <= 5) return 5 * mag;
  return 10 * mag;
}

function fmtAxisTick(val, step) {
  if (step >= 1 && Math.abs(val - Math.round(val)) < 1e-6) return String(Math.round(val));
  return Number(val.toFixed(1)).toString();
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
        <button type="button" class="vt-btn active" data-mobile-view="ladder" role="tab" aria-selected="true">${uiSvg("ladder", 15)} <span>Выбор</span></button>
        <button type="button" class="vt-btn" data-mobile-view="deals" role="tab" aria-selected="false">${uiSvg("radar", 15)} <span>Находки</span></button>
        <button type="button" class="vt-btn" data-mobile-view="chart" role="tab" aria-selected="false">${uiSvg("chart", 15)} <span>Парето</span></button>
        <button type="button" class="vt-btn" data-mobile-view="specs" role="tab" aria-selected="false" aria-label="Параметры">${uiSvg("layers", 15)} <span>Парам.</span></button>
        <button type="button" class="vt-btn" data-mobile-view="catalog" role="tab" aria-selected="false">${uiSvg("list", 15)} <span>Каталог</span></button>
      </div>
      <div class="desktop-view-tabs" id="desktopViewTabs" role="tablist" aria-label="Вид анализа">
        <button type="button" class="vt-btn active" data-desktop-view="chart" role="tab" aria-selected="true">${uiSvg("chart", 14)} <span>Карта Парето</span></button>
        <button type="button" class="vt-btn" data-desktop-view="specs" role="tab" aria-selected="false">${uiSvg("layers", 14)} <span>По параметрам</span></button>
        <button type="button" class="vt-btn" data-desktop-view="scenarios" role="tab" aria-selected="false">${uiSvg("sliders", 14)} <span>По сценариям</span></button>
        <button type="button" class="vt-btn" data-desktop-view="ladder" role="tab" aria-selected="false">${uiSvg("ladder", 14)} <span>Лестница</span></button>
      </div>
    </div>

    <section class="card chart-card" id="chartSection">
      <div class="card-header">
        <div>
          <div class="card-title">Карта Парето: качество и цена</div>
          <div class="card-subtitle">Выше — лучше, левее — дешевле. Выделите область мышью или щипком для приближения</div>
        </div>
        <div class="card-tools" id="chartToolsBar">
          <div class="chart-tools-primary">
            <div class="fg">
              <label for="fYAxis">Ось Y:</label>
              <select id="fYAxis"></select>
            </div>
            <div class="chart-zoom-group" role="group" aria-label="Масштаб графика">
              <button type="button" class="btn-sm chart-ico-btn zoom-btn" id="btnZoomIn" title="Приблизить" aria-label="Приблизить">+</button>
              <button type="button" class="btn-sm chart-ico-btn zoom-btn" id="btnZoomOut" title="Отдалить" aria-label="Отдалить">−</button>
              <button type="button" class="pill-btn" id="btnFocusSweet" title="Приблизить к точке оптимального баланса"><span>Фокус<span class="btn-focus-long">: Выгодная зона</span></span></button>
              <button type="button" class="pill-btn accent-active" id="btnResetZoom" hidden><span>Сбросить<span class="btn-reset-long"> масштаб</span></span></button>
            </div>
            <button type="button" class="pill-btn" id="btnOnlyPareto" title="Показывать на графике только точки границы Парето (каталог не фильтруется)"><span><span class="only-pareto-prefix">Только </span>Парето</span></button>
            <button type="button" class="btn-sm chart-tools-toggle" id="btnChartToolsToggle" aria-expanded="false" aria-controls="chartToolsExtra">${uiSvg("sliders", 14)} <span>Опции</span></button>
          </div>
          <div class="chart-tools-extra" id="chartToolsExtra">
            <button type="button" class="pill-btn" id="btnStoreLines" aria-pressed="false" style="display:none;">Кривые магазинов</button>
            <button type="button" class="pill-btn accent-active" id="btnLogScale">Лог. цена</button>
            <button type="button" class="pill-btn accent-active" id="btnShowLabels">Подписи</button>
            <button type="button" class="btn-sm chart-ico-btn" id="btnParetoHelp" title="Что такое линия Парето?" aria-label="Что такое линия Парето?" aria-expanded="false">${uiSvg("help", 14)}</button>
            <button type="button" class="btn-sm chart-ico-btn" id="btnChartPng" title="Скачать PNG графика" aria-label="Скачать PNG графика">${uiSvg("image", 14)}</button>
            <button type="button" class="btn-sm chart-ico-btn" id="btnChartShare" title="Скопировать ссылку с фильтрами" aria-label="Скопировать ссылку">${uiSvg("link", 14)}</button>
          </div>
        </div>
      </div>

      <div class="pareto-help-box" id="paretoHelpBox" hidden>
        <strong>Что такое линия Парето?</strong> Это подборка моделей, для которых нет варианта одновременно <em>и лучше, и дешевле</em>. Зелёная «Выгодная зона» строится динамически вокруг точки оптимального баланса (Sweet Spot) и показывает, сколько моделей реально попадает в этот сектор. Выделите область мышью (или 2 пальцами на телефоне), чтобы приблизить кластер; после приближения перетаскивайте полотно (Shift+перетаскивание выделяет новую область, Ctrl/Cmd+колесо масштабирует к курсору).
      </div>

      <div class="filter-box" id="filterBox">
        <div class="filter-row" id="budgetRow"></div>
        <div class="filter-row" id="extraFilterRow"></div>
      </div>

      <div class="chart-wrap">
        <canvas id="paretoCanvas"></canvas>
        <div class="tooltip" id="tooltip"></div>
      </div>

      <div class="chart-mobile-selection" id="chartMobileSelection" hidden></div>

      <div class="chart-price-slice" id="chartPriceSlice">
        <span class="slice-lbl">Срез цены:</span>
        <input type="number" id="chartMinPrice" placeholder="От ₸" step="5000" aria-label="Минимальная цена на графике" />
        <span class="slice-sep">—</span>
        <input type="number" id="chartMaxPrice" placeholder="До ₸" step="5000" aria-label="Максимальная цена на графике" />
        <button type="button" class="btn-sm slice-clear" id="btnClearPriceSlice" hidden aria-label="Сбросить срез цены">${uiSvg("x", 13)}</button>
      </div>

      <div class="legend" id="chartLegend"></div>
    </section>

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
      <div class="bump-swipe-hint" id="bumpSwipeHint" hidden>Свайпните график влево-вправо →</div>
      <div class="bump-wrap" id="bumpChartWrap"></div>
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
    showStoreLines: false,
    highlightStore: null,
    zoomBox: null,
    hoverLadderId: null,
    mobileSelectedId: null,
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
  let hoverCursor = null;
  let hoverLegStore = null;
  let lastChartBounds = null;
  let chartRafId = null;
  let dragBoxRect = null;
  let lastPointerType = "mouse";
  let budgetMinP = 0;
  let budgetMaxP = 0;

  function scheduleChartRender() {
    if (disposed || chartRafId !== null) return;
    chartRafId = requestAnimationFrame(() => {
      chartRafId = null;
      if (!disposed) renderChart();
    });
  }

  function isTouchOrCompact() {
    return window.innerWidth <= 680 || lastPointerType === "touch" || Boolean(window.matchMedia && window.matchMedia("(pointer: coarse)").matches);
  }

  function setZoomBox(nextBox) {
    state.zoomBox = nextBox || null;
    syncZoomUI();
    scheduleChartRender();
  }

  function syncZoomUI() {
    const rb = $("btnResetZoom");
    if (rb) rb.hidden = !state.zoomBox;
    const cv = $("paretoCanvas");
    if (cv) {
      cv.classList.toggle("is-zoomed", Boolean(state.zoomBox));
      cv.dataset.zoomed = state.zoomBox ? "true" : "false";
    }
  }

  function txPrice(p) {
    const v = Math.max(10, Number(p) || 10);
    return state.logScale ? Math.log10(v) : v;
  }

  function itxPrice(u) {
    return state.logScale ? Math.pow(10, u) : u;
  }

  function clampZoomBox(box, raw) {
    if (!box || !raw) return null;
    const uMin = txPrice(raw.rawMinP);
    const uMax = txPrice(raw.rawMaxP);
    const uFull = Math.max(1e-6, uMax - uMin);
    const vMin = raw.rawMinY;
    const vMax = raw.rawMaxY;
    const vFull = Math.max(1e-6, vMax - vMin);
    const bMinU = txPrice(Math.min(box.minP, box.maxP));
    const bMaxU = txPrice(Math.max(box.minP, box.maxP));
    const bMinV = Math.min(box.minY, box.maxY);
    const bMaxV = Math.max(box.minY, box.maxY);
    const spanU = Math.min(uFull, Math.max(uFull * 0.04, bMaxU - bMinU));
    const spanV = Math.min(vFull, Math.max(vFull * 0.05, bMaxV - bMinV));
    if (spanU >= uFull * 0.992 && spanV >= vFull * 0.992) return null;
    const startU = Math.max(uMin, Math.min(uMax - spanU, bMinU));
    const startV = Math.max(vMin, Math.min(vMax - spanV, bMinV));
    return {
      minP: itxPrice(startU),
      maxP: itxPrice(startU + spanU),
      minY: startV,
      maxY: startV + spanV,
    };
  }

  function zoomAroundPoint(factor, normX = 0.5, normY = 0.5) {
    if (!lastChartBounds) return;
    const b = lastChartBounds;
    const curMinU = txPrice(b.minP);
    const curMaxU = txPrice(b.maxP);
    const curSpanU = Math.max(1e-6, curMaxU - curMinU);
    const curMinV = b.minY;
    const curMaxV = b.maxY;
    const curSpanV = Math.max(1e-6, curMaxV - curMinV);
    const nx = Math.max(0, Math.min(1, normX));
    const ny = Math.max(0, Math.min(1, normY));
    const anchorU = curMinU + nx * curSpanU;
    const anchorV = curMinV + ny * curSpanV;
    const nextSpanU = curSpanU * factor;
    const nextSpanV = curSpanV * factor;
    const nextMinU = anchorU - nx * nextSpanU;
    const nextMinV = anchorV - ny * nextSpanV;
    const next = clampZoomBox({
      minP: itxPrice(nextMinU),
      maxP: itxPrice(nextMinU + nextSpanU),
      minY: nextMinV,
      maxY: nextMinV + nextSpanV,
    }, b);
    setZoomBox(next);
  }

  function focusSweetZone() {
    if (!lastChartBounds || !filtered.length) return;
    const b = lastChartBounds;
    if (!paretoList.length) {
      zoomAroundPoint(0.6, 0.25, 0.72);
      return;
    }
    const anchor = sweetSpotItem || paretoList[Math.floor(paretoList.length / 2)];
    const sIdx = paretoList.findIndex((x) => x.id === anchor.id);
    const loIdx = Math.max(0, (sIdx >= 0 ? sIdx : 0) - 2);
    const hiIdx = Math.min(paretoList.length - 1, (sIdx >= 0 ? sIdx : paretoList.length - 1) + 3);
    let cluster = paretoList.slice(loIdx, hiIdx + 1).filter((d) =>
      d.p >= anchor.p * 0.2 && d.p <= anchor.p * 2.5
    );
    if (cluster.length < 2) cluster = [anchor];
    const pMin = Math.min(...cluster.map((d) => d.p));
    const pMax = Math.max(...cluster.map((d) => d.p));
    const yValsCluster = cluster.map(getYVal);
    const yMinC = Math.min(...yValsCluster);
    const yMaxC = Math.max(...yValsCluster);
    const padP = state.logScale ? 0.16 : Math.max(1000, (pMax - pMin) * 0.22);
    const minP = state.logScale ? Math.pow(10, Math.log10(Math.max(10, pMin)) - padP) : Math.max(50, pMin - padP);
    const maxP = state.logScale ? Math.pow(10, Math.log10(Math.max(10, pMax)) + padP) : pMax + padP;
    const ySpan = Math.max(10, yMaxC - yMinC);
    const minY = Math.max(b.rawMinY, yMinC - ySpan * 0.45);
    const maxY = Math.min(b.rawMaxY, yMaxC + ySpan * 0.35);
    const next = clampZoomBox({ minP, maxP, minY, maxY }, b);
    setZoomBox(next);
  }

  function renderMobileChartSelection() {
    const box = $("chartMobileSelection");
    if (!box) return;
    if (!state.mobileSelectedId) {
      box.hidden = true;
      box.innerHTML = "";
      return;
    }
    const d = filtered.find((x) => x.id === state.mobileSelectedId);
    if (!d) {
      state.mobileSelectedId = null;
      box.hidden = true;
      box.innerHTML = "";
      return;
    }
    const v = computePeerVerdict(d, filtered, scoreLabels);
    const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
    const pct = discountPct(d);
    box.hidden = false;
    box.innerHTML = `
      <div class="cms-head">
        <div class="cms-title-wrap">
          <div class="cms-badges">
            ${storeBadge(d)}
            ${isSweet ? `<span class="tag tag-sweet"><span class="sdot" style="background:var(--gold);"></span>Sweet Spot</span>` : ""}
            ${d.pareto ? `<span class="tag tag-pareto"><span class="sdot" style="background:var(--pareto);"></span>Парето</span>` : ""}
            <span class="verdict-pill is-${esc(v.tier || "mid")}">${esc(v.badgeLabel)}</span>
          </div>
          <div class="cms-title">${esc(d.n)}</div>
        </div>
        <button type="button" class="close-x cms-close" id="btnCloseCms" aria-label="Скрыть карточку">${uiSvg("x", 13)}</button>
      </div>
      <div class="cms-foot">
        <div class="cms-metrics">
          <span class="cms-price mono">${fmtPrice(d.p)}\u00a0₸${pct ? ` <span class="discount-badge">−${pct}%</span>` : ""}</span>
          <span class="cms-idx mono">${d.idx.toFixed(1)}<span class="den">/100</span></span>
        </div>
        <button type="button" class="btn-primary cms-open-btn" id="btnCmsOpenInspector">Разбор →</button>
      </div>`;
    $("btnCloseCms")?.addEventListener("click", () => {
      state.mobileSelectedId = null;
      renderMobileChartSelection();
      scheduleChartRender();
    });
    $("btnCmsOpenInspector")?.addEventListener("click", () => openInspector(d.id));
  }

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
    const bsl = $("btnStoreLines");
    if (bsl) bsl.setAttribute("aria-pressed", String(Boolean(state.showStoreLines)));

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
        state.zoomBox = null;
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
      state.zoomBox = null;
      syncZoomUI();
      renderChart();
    });

    const btnStoreLines = $("btnStoreLines");
    if (btnStoreLines) {
      btnStoreLines.style.display = HAS_MULTI_STORES ? "" : "none";
      btnStoreLines.classList.toggle("accent-active", state.showStoreLines);
      btnStoreLines.setAttribute("aria-pressed", String(Boolean(state.showStoreLines)));
      btnStoreLines.addEventListener("click", () => {
        state.showStoreLines = !state.showStoreLines;
        btnStoreLines.classList.toggle("accent-active", state.showStoreLines);
        btnStoreLines.setAttribute("aria-pressed", String(Boolean(state.showStoreLines)));
        renderChart();
        renderChartLegend();
      });
    }

    $("btnZoomIn")?.addEventListener("click", () => zoomAroundPoint(0.6, 0.5, 0.5));
    $("btnZoomOut")?.addEventListener("click", () => zoomAroundPoint(1.65, 0.5, 0.5));
    $("btnFocusSweet")?.addEventListener("click", focusSweetZone);
    $("btnResetZoom")?.addEventListener("click", () => setZoomBox(null));
    $("btnChartToolsToggle")?.addEventListener("click", (e) => {
      const bar = $("chartToolsExtra");
      if (!bar) return;
      const open = bar.classList.toggle("open");
      e.currentTarget.setAttribute("aria-expanded", String(open));
      e.currentTarget.classList.toggle("accent-active", open);
    });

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
    state.zoomBox = null;
    state.highlightStore = null;
    state.mobileSelectedId = null;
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
        state.highlightStore = null;
        state.zoomBox = null;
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
        state.zoomBox = null;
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
      el.addEventListener("mouseenter", () => {
        state.hoverLadderId = el.dataset.open;
        const cv = $("paretoCanvas");
        if (cv && cv.getBoundingClientRect().width > 0) scheduleChartRender();
      });
      el.addEventListener("mouseleave", () => {
        if (state.hoverLadderId === el.dataset.open) {
          state.hoverLadderId = null;
          const cv = $("paretoCanvas");
          if (cv && cv.getBoundingClientRect().width > 0) scheduleChartRender();
        }
      });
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
    const activeSt = state.highlightStore;
    const parts = [];
    if (avail.length >= 2) {
      avail.forEach((st, idx) => {
        const m = getStoreMeta(st, idx);
        const cnt = state.showStoreLines
          ? (storeParetos.byStore[st] || []).length
          : paretoList.filter((d) => (d.st || "Kaspi.kz") === st).length;
        const isAct = activeSt === st;
        const isDim = Boolean(activeSt && activeSt !== st);
        const swatch = state.showStoreLines
          ? `<span class="line-sample" style="background:${cssStoreVar(st, idx)};"></span>`
          : `<span class="dot" style="background:${cssStoreVar(st, idx)};"></span>`;
        parts.push(`<button type="button" class="legend-item legend-store-btn${isAct ? " is-active" : ""}${isDim ? " is-dim" : ""}" data-leg-store="${esc(st)}" aria-pressed="${isAct}" title="Выделить магазин ${esc(m.name)} (повторный клик снимает)">${swatch} ${esc(m.short)} · ${cnt}</button>`);
      });
      if (state.showStoreLines) {
        parts.push(`<div class="legend-item"><span class="line-sample dashed"></span> Общая граница · ${paretoList.length}</div>`);
      } else {
        parts.push(`<div class="legend-item"><span class="line-sample"></span> Граница Парето · ${paretoList.length}</div>`);
      }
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
    lg.querySelectorAll("[data-leg-store]").forEach((btn) => {
      const st = btn.dataset.legStore;
      btn.addEventListener("click", () => {
        state.highlightStore = state.highlightStore === st ? null : st;
        hoverLegStore = null;
        renderChartLegend();
        scheduleChartRender();
      });
      btn.addEventListener("mouseenter", () => {
        if (!state.highlightStore) {
          hoverLegStore = st;
          scheduleChartRender();
        }
      });
      btn.addEventListener("mouseleave", () => {
        if (!state.highlightStore && hoverLegStore === st) {
          hoverLegStore = null;
          scheduleChartRender();
        }
      });
    });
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
    syncZoomUI();
    renderBudgetSliderUI();
    renderPicks();
    renderDealRadar();
    renderDecisionPair();
    renderParetoLadder();
    renderSmallMultiples();
    renderBumpChart();
    renderChartLegend();
    renderMobileChartSelection();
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
    const padT = 46;
    const padB = 32;
    const rowGap = 34;
    const H = padT + padB + Math.max(1, nRows - 1) * rowGap;
    const colW = (W - padL - padR) / Math.max(1, nCols - 1);

    const xAt = (ci) => padL + ci * colW;
    const yAt = (rank) => padT + (rank - 1) * rowGap;

    const colHeaders = scenarios.map((sc, ci) => {
      const lines = formatBumpHeader(sc.label);
      const x = xAt(ci).toFixed(1);
      if (lines.length === 2) {
        return `<text x="${x}" y="14" text-anchor="middle" fill="var(--text-2)" font-size="11.5" font-weight="500"><title>${esc(sc.label)}</title><tspan x="${x}" dy="0">${esc(lines[0])}</tspan><tspan x="${x}" dy="13">${esc(lines[1])}</tspan></text>`;
      }
      return `<text x="${x}" y="22" text-anchor="middle" fill="var(--text-2)" font-size="11.5" font-weight="500"><title>${esc(sc.label)}</title>${esc(lines[0])}</text>`;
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
          `<text x="${x.toFixed(1)}" y="${(y + 4).toFixed(1)}" text-anchor="middle" fill="var(--text)" font-size="11" font-weight="600" font-family="var(--font-mono)">${rk}</text>`;
      });
      const lastRank = scenarios[nCols - 1].rankById[m.id] || nRows;
      const ly = yAt(lastRank);
      const lbl = shortModelLabel(m.n, 21);
      return `
        <g class="bump-series" data-open="${esc(m.id)}" data-mid="${esc(m.id)}" tabindex="0" role="button" aria-label="${esc(m.n)}">
          <path d="${pathD}" fill="none" stroke="transparent" stroke-width="14" stroke-linecap="round" class="bump-hit"/>
          <path d="${pathD}" fill="none" stroke="${col}" stroke-width="2.4" stroke-linecap="round"/>
          ${nodesSvg}
          <text x="${(xAt(nCols - 1) + 18).toFixed(1)}" y="${(ly + 4).toFixed(1)}" fill="var(--text)" font-size="11.5" font-weight="500">${esc(lbl)}</text>
        </g>`;
    }).join("");

    wrap.innerHTML = `<svg class="bump-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Рейтинг топ-моделей по сценариям">${colHeaders}${seriesSvg}</svg>`;
    const hintEl = $("bumpSwipeHint");
    if (hintEl) {
      const updateHint = () => {
        if (!disposed) hintEl.hidden = !(wrap.scrollWidth > wrap.clientWidth + 2);
      };
      requestAnimationFrame(updateHint);
    }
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
    const frontierDotR = W <= 640 ? 6.5 : 5.5;
    const pad = isNarrow ? { l: 42, r: 12, t: 16, b: 44 } : { l: 58, r: 24, t: 20, b: 42 };
    const plotW = W - pad.l - pad.r;
    const plotH = H - pad.t - pad.b;

    ctx.clearRect(0, 0, W, H);
    if (!filtered.length) {
      ctx.fillStyle = tv.muted;
      ctx.font = `500 13px ${tv.fontSans}`;
      ctx.textAlign = "center";
      ctx.fillText("По текущим фильтрам моделей нет — ослабьте условия или нажмите «Сброс»", W / 2, H / 2);
      canvas.dataset.sweetCount = "0";
      plottedPoints = [];
      lastChartBounds = null;
      return;
    }

    const availStores = storeParetos.stores || [];
    const useStoreCurves = Boolean(state.showStoreLines && availStores.length >= 2);
    const activeHlStore = state.highlightStore || hoverLegStore || null;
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

    const prices = scaleSrc.map((d) => Number(d.p)).filter((p) => Number.isFinite(p) && p > 0);
    const rawMinP = prices.length ? Math.max(100, Math.min(...prices) * 0.88) : 100;
    const rawMaxP = prices.length ? Math.max(rawMinP * 1.15, Math.max(...prices) * 1.12) : 1000;
    const yVals = scaleSrc.map(getYVal).filter((v) => Number.isFinite(v));
    let rawMinY = yVals.length ? Math.min(...yVals) : 0;
    let rawMaxY = yVals.length ? Math.max(...yVals) : 100;
    if (state.yAxis === "idx" || state.yAxis === "tr") {
      rawMinY = Math.max(0, Math.floor((rawMinY - 4) / 5) * 5);
      rawMaxY = Math.min(100, Math.ceil((rawMaxY + 4) / 5) * 5);
    } else {
      const sp = Math.max(5, rawMaxY - rawMinY);
      const niceSp = niceAxisStep(sp / (isNarrow ? 4 : 6));
      rawMinY = Math.max(0, Math.floor((rawMinY - sp * 0.06) / niceSp) * niceSp);
      rawMaxY = Math.ceil((rawMaxY + sp * 0.1) / niceSp) * niceSp;
    }
    if (rawMaxY <= rawMinY) rawMaxY = rawMinY + 10;

    const minP = state.zoomBox ? Math.max(50, Math.min(state.zoomBox.minP, state.zoomBox.maxP * 0.98)) : rawMinP;
    const maxP = state.zoomBox ? Math.max(minP * 1.02, state.zoomBox.maxP) : rawMaxP;
    const minY = state.zoomBox ? state.zoomBox.minY : rawMinY;
    const maxY = state.zoomBox ? Math.max(minY + 1, state.zoomBox.maxY) : rawMaxY;

    const logMinP = Math.log10(Math.max(1, minP));
    const logMaxP = Math.log10(Math.max(minP + 1, maxP));
    const xScale = (p) => state.logScale
      ? pad.l + ((Math.log10(Math.max(1, p)) - logMinP) / (logMaxP - logMinP)) * plotW
      : pad.l + ((p - minP) / (maxP - minP)) * plotW;
    const xUnscale = (px) => {
      const t = Math.max(0, Math.min(1, (px - pad.l) / plotW));
      return state.logScale
        ? Math.pow(10, logMinP + t * (logMaxP - logMinP))
        : minP + t * (maxP - minP);
    };
    const yScale = (y) => pad.t + plotH - ((y - minY) / (maxY - minY)) * plotH;
    const yUnscale = (py) => {
      const t = Math.max(0, Math.min(1, (pad.t + plotH - py) / plotH));
      return minY + t * (maxY - minY);
    };

    lastChartBounds = {
      pad, plotW, plotH, W, H, minP, maxP, minY, maxY,
      rawMinP, rawMaxP, rawMinY, rawMaxY, xScale, yScale, xUnscale, yUnscale,
    };

    // Data-driven "Выгодная зона" (strictly when yAxis === "idx")
    let sweetZoneCount = 0;
    let sweetLabelRect = null;
    if (state.yAxis === "idx") {
      let zoneAnchor = null;
      if (sweetSpotItem) {
        const sx = xScale(sweetSpotItem.p);
        const sy = yScale(getYVal(sweetSpotItem));
        if (sx >= pad.l && sx <= pad.l + plotW && sy >= pad.t && sy <= pad.t + plotH) {
          zoneAnchor = { x: sx, y: sy };
        }
      }
      if (!zoneAnchor && paretoList.length) {
        const visPareto = paretoList
          .map((d) => ({ x: xScale(d.p), y: yScale(getYVal(d)) }))
          .filter((pt) => pt.x >= pad.l && pt.x <= pad.l + plotW && pt.y >= pad.t && pt.y <= pad.t + plotH);
        if (visPareto.length) {
          zoneAnchor = visPareto[Math.floor(visPareto.length / 2)];
        }
      }
      if (zoneAnchor) {
        const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
        let zx = clamp(zoneAnchor.x + Math.max(28, plotW * 0.08), pad.l + plotW * 0.24, pad.l + plotW * 0.72);
        let zy = clamp(zoneAnchor.y + Math.max(24, plotH * 0.08), pad.t + plotH * 0.24, pad.t + plotH * 0.68);
        if (zoneAnchor.x + 14 > zx && zoneAnchor.x < pad.l + plotW - 6) {
          zx = Math.min(pad.l + plotW - 2, Math.max(zx, zoneAnchor.x + 18));
        }
        if (zoneAnchor.y + 14 > zy && zoneAnchor.y < pad.t + plotH - 6) {
          zy = Math.min(pad.t + plotH - 2, Math.max(zy, zoneAnchor.y + 18));
        }
        const zw = Math.max(10, zx - pad.l);
        const zh = Math.max(10, zy - pad.t);
        const cr = Math.min(20, zw * 0.16, zh * 0.16);
        for (const d of filtered) {
          const dx = xScale(d.p);
          const dy = yScale(getYVal(d));
          if (dx >= pad.l && dx <= zx && dy >= pad.t && dy <= zy) {
            sweetZoneCount++;
          }
        }
        ctx.save();
        ctx.beginPath();
        ctx.moveTo(pad.l, pad.t);
        ctx.lineTo(zx, pad.t);
        ctx.lineTo(zx, zy - cr);
        ctx.quadraticCurveTo(zx, zy, zx - cr, zy);
        ctx.lineTo(pad.l, zy);
        ctx.closePath();
        ctx.fillStyle = tv.sweetZone;
        ctx.fill();
        ctx.strokeStyle = tv.sweetZoneBorder;
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.fillStyle = tv.sweetZoneInk;
        ctx.font = `600 ${isNarrow ? 10.5 : 11}px ${tv.fontSans}`;
        ctx.textAlign = "left";
        const zLbl = `Выгодная зона · ${sweetZoneCount} ${pluralModels(sweetZoneCount)}`;
        const zTw = ctx.measureText(zLbl).width;
        sweetLabelRect = { bx: pad.l + 4, by: pad.t + 2, tw: zTw + 12, th: isNarrow ? 18 : 22 };
        ctx.fillText(zLbl, pad.l + 8, pad.t + (isNarrow ? 14 : 18));
        ctx.restore();
      }
    }
    canvas.dataset.sweetCount = String(sweetZoneCount);

    // Grid Y
    ctx.strokeStyle = tv.chartGrid;
    ctx.lineWidth = 1;
    ctx.fillStyle = tv.chartAxis;
    ctx.font = `400 11px ${tv.fontMono}`;
    ctx.textAlign = "right";
    const yTickSteps = isNarrow ? 4 : 6;
    if (state.yAxis === "idx" || state.yAxis === "tr") {
      for (let i = 0; i <= yTickSteps; i++) {
        const yv = minY + (maxY - minY) * (i / yTickSteps);
        const py = Math.round(yScale(yv)) + 0.5;
        ctx.beginPath();
        ctx.moveTo(pad.l, py);
        ctx.lineTo(W - pad.r, py);
        ctx.stroke();
        ctx.fillText(Math.round(yv).toString(), pad.l - (isNarrow ? 6 : 10), py + 4);
      }
    } else {
      const yStep = niceAxisStep((maxY - minY) / yTickSteps);
      const firstTick = Math.ceil((minY - 1e-9) / yStep) * yStep;
      const yTicks = [];
      for (let yv = firstTick; yv <= maxY + 1e-9; yv += yStep) {
        yTicks.push(yv);
      }
      if (yTicks.length < 2) {
        for (let i = 0; i <= yTickSteps; i++) yTicks.push(minY + (maxY - minY) * (i / yTickSteps));
      }
      for (const yv of yTicks) {
        const py = Math.round(yScale(yv)) + 0.5;
        if (py < pad.t - 1 || py > pad.t + plotH + 1) continue;
        ctx.beginPath();
        ctx.moveTo(pad.l, py);
        ctx.lineTo(W - pad.r, py);
        ctx.stroke();
        ctx.fillText(fmtAxisTick(yv, yStep), pad.l - (isNarrow ? 6 : 10), py + 4);
      }
    }

    // Grid X (supports sub-1000 ₸ categories like headphones/mice)
    const allTicks = [300, 500, 1000, 1500, 2000, 3000, 5000, 10000, 15000, 25000, 40000, 60000, 100000, 150000, 250000, 400000, 600000, 1000000, 1500000, 2500000, 4000000];
    const fmtTick = (t) => {
      if (t >= 1_000_000) return (t / 1_000_000).toFixed(1).replace(/\.0$/, "") + "M";
      if (t >= 1_000) return Math.round(t / 1_000) + "k";
      return String(Math.round(t));
    };
    let ticks = state.logScale
      ? allTicks.filter((t) => t >= minP * 0.96 && t <= maxP * 1.04)
      : Array.from({ length: isNarrow ? 4 : 6 }, (_, i) => Math.round(minP + (maxP - minP) * (i / (isNarrow ? 3 : 5))));
    if (ticks.length < 3) {
      ticks = Array.from({ length: isNarrow ? 4 : 5 }, (_, i) => Math.round(minP * Math.pow(maxP / minP, i / (isNarrow ? 3 : 4))));
    }
    ctx.textAlign = "center";
    let lastTickX = -999;
    for (const t of ticks) {
      const px = Math.round(xScale(t)) + 0.5;
      if (px < pad.l + 4 || px > W - pad.r - 4) continue;
      if (px - lastTickX < (isNarrow ? 48 : 54)) continue;
      lastTickX = px;
      ctx.beginPath();
      ctx.moveTo(px, pad.t);
      ctx.lineTo(px, H - pad.b);
      ctx.stroke();
      ctx.fillText(fmtTick(t) + (isNarrow ? "" : " ₸"), px, H - pad.b + 15);
    }

    // Plot area border axes (subtle left & bottom hairline so clipped points stay sharply framed)
    ctx.strokeStyle = tv.chartGrid;
    ctx.beginPath();
    ctx.moveTo(pad.l + 0.5, pad.t);
    ctx.lineTo(pad.l + 0.5, pad.t + plotH + 0.5);
    ctx.lineTo(pad.l + plotW, pad.t + plotH + 0.5);
    ctx.stroke();

    // Axis Titles
    const yOpt = yAxes.find((y) => y.id === state.yAxis) || yAxes[0];
    ctx.fillStyle = tv.muted;
    ctx.font = `500 ${isNarrow ? 11 : 12}px ${tv.fontSans}`;
    ctx.fillText("Цена (₸)", pad.l + plotW / 2, H - 7);
    ctx.save();
    ctx.translate(isNarrow ? 11 : 14, pad.t + plotH / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillText(cleanText(yOpt.label), 0, 0);
    ctx.restore();

    plottedPoints = [];
    const cmpSet = new Set(state.compare);

    // Clip ALL points, curves, budget line, and rings strictly inside plot area
    ctx.save();
    ctx.beginPath();
    ctx.rect(pad.l, pad.t, plotW, plotH);
    ctx.clip();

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

    // Adaptive background cloud + 4×4px spatial grid-culling
    if (!state.onlyPareto) {
      const nFilt = filtered.length;
      const bgR = nFilt > 1500 ? 2.0 : (nFilt > 500 ? 2.4 : 3.0);
      const bgAlpha = nFilt > 1500 ? 0.12 : (nFilt > 500 ? 0.18 : 0.28);
      const occupied = new Set();

      for (const d of filtered) {
        if (anyFrontierIds.has(d.id)) continue;
        const x = xScale(d.p);
        const y = yScale(getYVal(d));
        if (x < pad.l - 2 || x > pad.l + plotW + 2 || y < pad.t - 2 || y > pad.t + plotH + 2) continue;
        plottedPoints.push({ x, y, d, r: bgR + 2, isFrontier: false });

        const st = d.st || "Kaspi.kz";
        const isSpecial = cmpSet.has(d.id) || state.favorites.has(d.id) || d.id === state.activeId || d.id === state.hoverLadderId || d.id === state.mobileSelectedId;
        const isDimStore = Boolean(activeHlStore && st !== activeHlStore);
        const isMatchStore = Boolean(activeHlStore && st === activeHlStore);
        const cellKey = `${Math.round(x / 4)}:${Math.round(y / 4)}`;
        if (!isSpecial && !isMatchStore && occupied.has(cellKey)) continue;
        occupied.add(cellKey);

        const col = activeHlStore
          ? canvasStoreColor(st, 0, tv)
          : safeHexColor(colorMap[d.grp], tv.muted);
        const alpha = isSpecial
          ? 0.9
          : (isDimStore ? Math.min(0.08, bgAlpha * 0.5) : (isMatchStore ? Math.min(0.62, bgAlpha * 2.2) : bgAlpha));
        ctx.save();
        if (d.grp === CFG.diamond_group) {
          ctx.translate(x, y);
          ctx.rotate(Math.PI / 4);
          ctx.globalAlpha = Math.max(alpha, isSpecial ? 0.9 : 0.16);
          ctx.fillStyle = col;
          ctx.fillRect(-bgR, -bgR, bgR * 2, bgR * 2);
        } else {
          ctx.beginPath();
          ctx.arc(x, y, bgR, 0, Math.PI * 2);
          ctx.globalAlpha = alpha;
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

    const drawHighlightRing = (x, y, color, radius, alpha = 0.24) => {
      ctx.save();
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.globalAlpha = alpha;
      ctx.fillStyle = color;
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.8;
      ctx.stroke();
      ctx.restore();
    };

    if (useStoreCurves) {
      availStores.forEach((st, idx) => {
        const col = canvasStoreColor(st, idx, tv);
        const isDim = Boolean(activeHlStore && activeHlStore !== st);
        const isAct = Boolean(activeHlStore && activeHlStore === st);
        drawCurve(storeParetos.byStore[st] || [], col, {
          dashed: state.yAxis !== "idx",
          lineWidth: isAct ? 2.8 : 2,
          alpha: isDim ? 0.14 : (state.yAxis === "idx" ? 0.95 : 0.62),
        });
      });
      drawCurve(paretoList, tv.text, {
        dashed: true,
        lineWidth: 1.5,
        alpha: activeHlStore ? 0.22 : (state.yAxis === "idx" ? 0.85 : 0.6),
      });

      const dotDrawn = new Set();
      availStores.forEach((st, idx) => {
        const col = canvasStoreColor(st, idx, tv);
        const isDim = Boolean(activeHlStore && activeHlStore !== st);
        for (const d of storeParetos.byStore[st] || []) {
          if (dotDrawn.has(d.id)) continue;
          dotDrawn.add(d.id);
          const x = xScale(d.p);
          const y = yScale(getYVal(d));
          if (x < pad.l - 4 || x > pad.l + plotW + 4 || y < pad.t - 4 || y > pad.t + plotH + 4) continue;
          plottedPoints.push({ x, y, d, r: frontierDotR + 3, isFrontier: true });
          const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
          const isFocalActive = d.id === state.activeId || d.id === state.hoverLadderId || d.id === state.mobileSelectedId || (hoveredPoint && d.id === hoveredPoint.d.id);
          ctx.save();
          ctx.globalAlpha = isDim ? 0.14 : 1;
          if (isSweet) drawHighlightRing(x, y, tv.gold, frontierDotR + 6.5, 0.22);
          if (isFocalActive) drawHighlightRing(x, y, tv.targetRing, frontierDotR + 7.5, 0.2);
          ctx.beginPath();
          ctx.arc(x, y, frontierDotR, 0, Math.PI * 2);
          ctx.fillStyle = col;
          ctx.fill();
          ctx.strokeStyle = tv.card;
          ctx.lineWidth = combinedFrontierIds.has(d.id) ? 1.8 : 1.2;
          ctx.stroke();
          ctx.restore();
        }
      });
    } else {
      // Clean default: 1 combined curve + legible store-colored leader dots + golden Sweet Spot halo
      const curveColor = availStores.length === 1 ? canvasStoreColor(availStores[0], 0, tv) : tv.pareto;
      drawCurve(paretoList, curveColor, {
        dashed: state.yAxis !== "idx",
        lineWidth: state.yAxis === "idx" ? 2.2 : 1.6,
        alpha: activeHlStore ? 0.35 : (state.yAxis === "idx" ? 0.92 : 0.6),
      });
      for (const d of paretoList) {
        const x = xScale(d.p);
        const y = yScale(getYVal(d));
        if (x < pad.l - 4 || x > pad.l + plotW + 4 || y < pad.t - 4 || y > pad.t + plotH + 4) continue;
        plottedPoints.push({ x, y, d, r: frontierDotR + 3, isFrontier: true });
        const st = d.st || "Kaspi.kz";
        const isDim = Boolean(activeHlStore && activeHlStore !== st);
        const dotCol = availStores.length >= 2 ? canvasStoreColor(st, 0, tv) : curveColor;
        const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
        const isFocalActive = d.id === state.activeId || d.id === state.hoverLadderId || d.id === state.mobileSelectedId || (hoveredPoint && d.id === hoveredPoint.d.id);
        ctx.save();
        ctx.globalAlpha = isDim ? 0.14 : 1;
        if (isSweet) drawHighlightRing(x, y, tv.gold, frontierDotR + 6.5, 0.24);
        if (isFocalActive) drawHighlightRing(x, y, tv.targetRing, frontierDotR + 7.5, 0.22);
        ctx.beginPath();
        ctx.arc(x, y, frontierDotR, 0, Math.PI * 2);
        ctx.fillStyle = dotCol;
        ctx.fill();
        ctx.strokeStyle = tv.card;
        ctx.lineWidth = 1.8;
        ctx.stroke();
        ctx.restore();
      }
    }

    // Favorites / Compare / Active / Hover-Ladder rings
    const ringSrc = state.onlyPareto ? scaleSrc : filtered;
    for (const d of ringSrc) {
      const isCmp = cmpSet.has(d.id);
      const isFav = state.favorites.has(d.id);
      const isLadder = d.id === state.hoverLadderId || d.id === state.mobileSelectedId || (hoveredPoint && !anyFrontierIds.has(d.id) && d.id === hoveredPoint.d.id);
      if (isCmp || isFav || isLadder) {
        const x = xScale(d.p);
        const y = yScale(getYVal(d));
        if (x < pad.l - 4 || x > pad.l + plotW + 4 || y < pad.t - 4 || y > pad.t + plotH + 4) continue;
        if (isLadder) {
          drawHighlightRing(x, y, tv.targetRing, frontierDotR + 6.5, 0.22);
        } else {
          ctx.beginPath();
          ctx.arc(x, y, frontierDotR + 3.5, 0, Math.PI * 2);
          ctx.strokeStyle = isCmp ? tv.text : tv.gold;
          ctx.lineWidth = 2;
          ctx.stroke();
        }
      }
    }

    // Crosshair lines inside clip area (desktop hover only)
    const crossPt = hoveredPoint || hoverCursor;
    if (crossPt && !dragBoxRect && !isTouchOrCompact()) {
      const cx = crossPt.x;
      const cy = crossPt.y;
      if (cx >= pad.l && cx <= pad.l + plotW && cy >= pad.t && cy <= pad.t + plotH) {
        ctx.save();
        ctx.setLineDash([3, 3]);
        ctx.strokeStyle = tv.muted;
        ctx.globalAlpha = 0.55;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(cx, pad.t);
        ctx.lineTo(cx, pad.t + plotH);
        ctx.moveTo(pad.l, cy);
        ctx.lineTo(pad.l + plotW, cy);
        ctx.stroke();
        ctx.restore();
      }
    }

    // Drag-to-zoom selection box
    if (dragBoxRect) {
      ctx.save();
      ctx.fillStyle = tv.accent;
      ctx.globalAlpha = 0.14;
      ctx.fillRect(dragBoxRect.x, dragBoxRect.y, dragBoxRect.w, dragBoxRect.h);
      ctx.globalAlpha = 0.9;
      ctx.strokeStyle = tv.accent;
      ctx.lineWidth = 1.4;
      ctx.setLineDash([4, 3]);
      ctx.strokeRect(dragBoxRect.x, dragBoxRect.y, dragBoxRect.w, dragBoxRect.h);
      ctx.restore();
    }

    ctx.restore(); // end plot clip

    // Crosshair axis value pills (drawn outside clip so they sit cleanly on axes)
    if (crossPt && !dragBoxRect && !isTouchOrCompact()) {
      const cx = crossPt.x;
      const cy = crossPt.y;
      if (cx >= pad.l && cx <= pad.l + plotW && cy >= pad.t && cy <= pad.t + plotH) {
        const xVal = hoveredPoint ? hoveredPoint.d.p : xUnscale(cx);
        const yVal = hoveredPoint ? getYVal(hoveredPoint.d) : yUnscale(cy);
        const xLbl = `${fmtShortKzt(xVal)} ₸`;
        const yLbl = state.yAxis === "idx" ? yVal.toFixed(1) : String(Math.round(yVal));
        ctx.save();
        ctx.font = `500 10.5px ${tv.fontMono}`;
        const xTw = ctx.measureText(xLbl).width + 10;
        const bx = Math.max(pad.l, Math.min(pad.l + plotW - xTw, cx - xTw / 2));
        ctx.fillStyle = tv.text;
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(bx, pad.t + plotH + 3, xTw, 18, 4);
        else ctx.rect(bx, pad.t + plotH + 3, xTw, 18);
        ctx.fill();
        ctx.fillStyle = tv.card;
        ctx.textAlign = "center";
        ctx.fillText(xLbl, bx + xTw / 2, pad.t + plotH + 15);

        const yTw = ctx.measureText(yLbl).width + 8;
        const by = Math.max(pad.t, Math.min(pad.t + plotH - 18, cy - 9));
        ctx.fillStyle = tv.text;
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(pad.l - yTw - 4, by, yTw, 18, 4);
        else ctx.rect(pad.l - yTw - 4, by, yTw, 18);
        ctx.fill();
        ctx.fillStyle = tv.card;
        ctx.textAlign = "center";
        ctx.fillText(yLbl, pad.l - yTw / 2 - 4, by + 12.5);
        ctx.restore();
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
        if (x < pad.l + 4 || x > pad.l + plotW - 4 || y < pad.t + 4 || y > pad.t + plotH - 4) continue;
        const st = d.st || "Kaspi.kz";
        if (activeHlStore && st !== activeHlStore) continue;
        const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
        const minCoordDist = isNarrow ? 80 : 46;
        if (!isSweet && labeledCoords.some((c) => Math.hypot(c.x - x, c.y - y) < minCoordDist)) continue;
        let shortN = d.n.replace(GENERIC_NOUN_RE, "").trim();
        shortN = shortN.replace(/\s*(черный|белый|серый|серебристый|синий|розовый|золотой|зеленый|фиолетовый|оранжевый|красный)\b/gi, "").trim();
        const maxLen = isNarrow ? 13 : 23;
        if (shortN.length > maxLen) shortN = shortN.slice(0, maxLen - 1) + "…";
        const txt = `${shortN} · ${fmtTick(d.p)}`;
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
        const boxGap = isNarrow ? 14 : 10;
        const obstacles = sweetLabelRect ? [sweetLabelRect, ...placedBoxes] : placedBoxes;
        for (const c of cands) {
          if (c.bx < pad.l + 6 || c.bx + tw > W - pad.r - 4 || c.by < pad.t + 4 || c.by + th > H - pad.b - 4) continue;
          if (!obstacles.some((b) => !(c.bx + tw + boxGap < b.bx || c.bx > b.bx + b.tw + boxGap || c.by + th + 8 < b.by || c.by > b.by + b.th + 8))) {
            chosen = c;
            break;
          }
        }
        if (!chosen || placedBoxes.length >= (isNarrow ? 3 : 9)) continue;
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
    const frontierRadius = isMobileHit ? 28 : 15;
    const bgRadius = isMobileHit ? 22 : 10;

    // Step 1: prioritize ALL frontier points (store + combined)
    let best = null;
    let bestDist = frontierRadius;
    for (const pt of plottedPoints) {
      if (!pt.isFrontier) continue;
      const dist = Math.hypot(pt.x - mx, pt.y - my);
      if (dist <= bestDist) {
        bestDist = dist;
        best = pt;
      }
    }
    // Step 2: fallback to background points only if no frontier hit
    if (!best) {
      bestDist = bgRadius;
      for (const pt of plottedPoints) {
        if (pt.isFrontier) continue;
        const dist = Math.hypot(pt.x - mx, pt.y - my);
        if (dist <= bestDist) {
          bestDist = dist;
          best = pt;
        }
      }
    }
    let nearbyCount = 0;
    if (best) {
      for (const pt of plottedPoints) {
        if (pt.d.id === best.d.id) continue;
        if (Math.hypot(pt.x - best.x, pt.y - best.y) <= 10) nearbyCount++;
      }
    }
    return { best, nearbyCount, rect };
  }

  function bindChartEvents() {
    const canvasEl = $("paretoCanvas");
    const tooltipEl = $("tooltip");
    const activeTouchPointers = new Map();
    let dragMode = null; // "box" | "pan" | null
    let dragStart = null;
    let panStartBox = null;
    let didDrag = false;
    let suppressClick = false;
    let pinchStartDist = 0;
    let pinchStartMid = null;
    let pinchStartBox = null;
    let lastTapTs = 0;
    let lastTapPos = null;

    const currentViewBox = () => {
      if (!lastChartBounds) return null;
      return state.zoomBox
        ? { ...state.zoomBox }
        : { minP: lastChartBounds.rawMinP, maxP: lastChartBounds.rawMaxP, minY: lastChartBounds.rawMinY, maxY: lastChartBounds.rawMaxY };
    };

    const panFromBox = (startBox, dxPx, dyPx) => {
      if (!startBox || !lastChartBounds) return null;
      const b = lastChartBounds;
      const spanU = txPrice(startBox.maxP) - txPrice(startBox.minP);
      const spanV = startBox.maxY - startBox.minY;
      const dU = -(dxPx / Math.max(1, b.plotW)) * spanU;
      const dV = (dyPx / Math.max(1, b.plotH)) * spanV;
      const nextMinU = txPrice(startBox.minP) + dU;
      const nextMinV = startBox.minY + dV;
      return clampZoomBox({
        minP: itxPrice(nextMinU),
        maxP: itxPrice(nextMinU + spanU),
        minY: nextMinV,
        maxY: nextMinV + spanV,
      }, b);
    };

    const showTooltip = (best, nearbyCount, rect) => {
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
      const clusterHint = nearbyCount >= 1
        ? `<div class="tt-cluster">Рядом ещё ${nearbyCount} — выделите область на графике для приближения</div>`
        : "";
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
        ${clusterHint}
        <div class="tt-hint">Клик для подробного разбора →</div>`;
      let tx = best.x + 14;
      let ty = best.y - 24;
      if (tx + 328 > rect.width) tx = best.x - 334;
      if (tx < 4) tx = 4;
      if (ty + 250 > rect.height) ty = rect.height - 254;
      if (ty < 4) ty = 4;
      tooltipEl.style.left = tx + "px";
      tooltipEl.style.top = ty + "px";
      tooltipEl.classList.add("visible");
    };

    // Touch scroll vs pinch-to-zoom (1-finger pan when zoomed is gated by CSS touch-action: none)
    canvasEl.addEventListener("touchmove", (e) => {
      if (e.touches.length >= 2) {
        e.preventDefault();
      }
    }, { passive: false });

    // Opt-in Ctrl/Meta + wheel zoom (normal wheel scrolls the page normally)
    canvasEl.addEventListener("wheel", (e) => {
      if (!e.ctrlKey && !e.metaKey) return;
      if (!lastChartBounds) return;
      e.preventDefault();
      const rect = canvasEl.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      const b = lastChartBounds;
      const nx = (mx - b.pad.l) / Math.max(1, b.plotW);
      const ny = (b.pad.t + b.plotH - my) / Math.max(1, b.plotH);
      const factor = e.deltaY < 0 ? 0.82 : 1.22;
      zoomAroundPoint(factor, nx, ny);
    }, { passive: false });

    canvasEl.addEventListener("pointerdown", (e) => {
      lastPointerType = e.pointerType || "mouse";
      const rect = canvasEl.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;

      if (e.pointerType === "touch") {
        tooltipEl.classList.remove("visible");
        activeTouchPointers.set(e.pointerId, { x: mx, y: my });
        if (activeTouchPointers.size === 2) {
          const pts = [...activeTouchPointers.values()];
          pinchStartDist = Math.max(12, Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y));
          pinchStartMid = { x: (pts[0].x + pts[1].x) / 2, y: (pts[0].y + pts[1].y) / 2 };
          pinchStartBox = currentViewBox();
          dragMode = "pinch";
          didDrag = true;
          canvasEl.style.touchAction = "none";
        } else if (activeTouchPointers.size === 1) {
          dragStart = { x: mx, y: my };
          didDrag = false;
          if (state.zoomBox != null) {
            dragMode = "pan";
            panStartBox = { ...state.zoomBox };
          } else {
            dragMode = null;
          }
        }
        return;
      }

      if (e.button !== 0 || !lastChartBounds) return;
      const b = lastChartBounds;
      if (mx < b.pad.l || mx > b.pad.l + b.plotW || my < b.pad.t || my > b.pad.t + b.plotH) return;
      dragStart = { x: mx, y: my };
      didDrag = false;
      if (state.zoomBox != null && !e.shiftKey) {
        dragMode = "pan";
        panStartBox = { ...state.zoomBox };
        canvasEl.classList.add("is-panning");
      } else {
        dragMode = "box";
        dragBoxRect = null;
      }
      try { canvasEl.setPointerCapture(e.pointerId); } catch {}
    });

    canvasEl.addEventListener("pointermove", (e) => {
      const rect = canvasEl.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;

      if (e.pointerType === "touch") {
        tooltipEl.classList.remove("visible");
        if (activeTouchPointers.has(e.pointerId)) {
          activeTouchPointers.set(e.pointerId, { x: mx, y: my });
        }
        if (dragMode === "pinch" && activeTouchPointers.size >= 2 && pinchStartBox && lastChartBounds) {
          const pts = [...activeTouchPointers.values()];
          const curDist = Math.max(12, Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y));
          const curMid = { x: (pts[0].x + pts[1].x) / 2, y: (pts[0].y + pts[1].y) / 2 };
          const ratio = pinchStartDist / curDist;
          const b = lastChartBounds;
          const startMinU = txPrice(pinchStartBox.minP);
          const startSpanU = Math.max(1e-6, txPrice(pinchStartBox.maxP) - startMinU);
          const startMinV = pinchStartBox.minY;
          const startSpanV = Math.max(1e-6, pinchStartBox.maxY - startMinV);
          const nx = Math.max(0, Math.min(1, (pinchStartMid.x - b.pad.l) / Math.max(1, b.plotW)));
          const ny = Math.max(0, Math.min(1, (b.pad.t + b.plotH - pinchStartMid.y) / Math.max(1, b.plotH)));
          const anchorU = startMinU + nx * startSpanU;
          const anchorV = startMinV + ny * startSpanV;
          const nextSpanU = startSpanU * ratio;
          const nextSpanV = startSpanV * ratio;
          const shiftU = -((curMid.x - pinchStartMid.x) / Math.max(1, b.plotW)) * nextSpanU;
          const shiftV = ((curMid.y - pinchStartMid.y) / Math.max(1, b.plotH)) * nextSpanV;
          const nextMinU = anchorU - nx * nextSpanU + shiftU;
          const nextMinV = anchorV - ny * nextSpanV + shiftV;
          setZoomBox(clampZoomBox({
            minP: itxPrice(nextMinU),
            maxP: itxPrice(nextMinU + nextSpanU),
            minY: nextMinV,
            maxY: nextMinV + nextSpanV,
          }, b));
        } else if (dragMode === "pan" && dragStart && panStartBox && activeTouchPointers.size === 1) {
          const dx = mx - dragStart.x;
          const dy = my - dragStart.y;
          if (Math.hypot(dx, dy) > 6) didDrag = true;
          if (didDrag) setZoomBox(panFromBox(panStartBox, dx, dy));
        } else if (dragStart && Math.hypot(mx - dragStart.x, my - dragStart.y) > 6) {
          didDrag = true;
        }
        return;
      }

      lastPointerType = e.pointerType || "mouse";
      if (dragMode === "pan" && dragStart && panStartBox) {
        const dx = mx - dragStart.x;
        const dy = my - dragStart.y;
        if (Math.hypot(dx, dy) > 4) {
          didDrag = true;
          tooltipEl.classList.remove("visible");
          setZoomBox(panFromBox(panStartBox, dx, dy));
        }
        return;
      }
      if (dragMode === "box" && dragStart && lastChartBounds) {
        const b = lastChartBounds;
        const cx = Math.max(b.pad.l, Math.min(b.pad.l + b.plotW, mx));
        const cy = Math.max(b.pad.t, Math.min(b.pad.t + b.plotH, my));
        const dx = cx - dragStart.x;
        const dy = cy - dragStart.y;
        if (Math.abs(dx) > 6 || Math.abs(dy) > 6) {
          didDrag = true;
          tooltipEl.classList.remove("visible");
          dragBoxRect = {
            x: Math.min(dragStart.x, cx),
            y: Math.min(dragStart.y, cy),
            w: Math.abs(dx),
            h: Math.abs(dy),
          };
          scheduleChartRender();
        }
        return;
      }

      const { best, nearbyCount, rect: r } = findChartPoint(e.clientX, e.clientY, false);
      hoveredPoint = best;
      hoverCursor = { x: mx, y: my };
      if (best && !isTouchOrCompact()) {
        canvasEl.style.cursor = "pointer";
        showTooltip(best, nearbyCount, r);
      } else {
        canvasEl.style.cursor = state.zoomBox ? (e.shiftKey ? "crosshair" : "grab") : "crosshair";
        tooltipEl.classList.remove("visible");
      }
      scheduleChartRender();
    });

    const endPointer = (e) => {
      if (e.pointerType === "touch") {
        activeTouchPointers.delete(e.pointerId);
        if (activeTouchPointers.size < 2) {
          canvasEl.style.touchAction = "";
          if (dragMode === "pinch") {
            dragMode = null;
            pinchStartBox = null;
            suppressClick = true;
          }
        }
        if (activeTouchPointers.size === 0) {
          if (dragMode === "pan" && didDrag) suppressClick = true;
          else if (!didDrag) {
            const now = Date.now();
            const rect = canvasEl.getBoundingClientRect();
            const tx = e.clientX - rect.left;
            const ty = e.clientY - rect.top;
            if (state.zoomBox && lastTapTs && now - lastTapTs < 320 && lastTapPos && Math.hypot(tx - lastTapPos.x, ty - lastTapPos.y) < 28) {
              setZoomBox(null);
              lastTapTs = 0;
              suppressClick = true;
            } else {
              lastTapTs = now;
              lastTapPos = { x: tx, y: ty };
            }
          }
          dragMode = null;
          dragStart = null;
          panStartBox = null;
        }
        return;
      }

      if (dragMode === "box" && dragBoxRect && lastChartBounds) {
        if (dragBoxRect.w > 18 && dragBoxRect.h > 18) {
          const b = lastChartBounds;
          const minP = b.xUnscale(dragBoxRect.x);
          const maxP = b.xUnscale(dragBoxRect.x + dragBoxRect.w);
          const maxY = b.yUnscale(dragBoxRect.y);
          const minY = b.yUnscale(dragBoxRect.y + dragBoxRect.h);
          setZoomBox(clampZoomBox({ minP, maxP, minY, maxY }, b));
          suppressClick = true;
        }
      } else if (dragMode === "pan" && didDrag) {
        suppressClick = true;
      }
      dragMode = null;
      dragStart = null;
      panStartBox = null;
      dragBoxRect = null;
      canvasEl.classList.remove("is-panning");
      try { canvasEl.releasePointerCapture(e.pointerId); } catch {}
      scheduleChartRender();
    };

    canvasEl.addEventListener("pointerup", endPointer);
    canvasEl.addEventListener("pointercancel", endPointer);

    canvasEl.addEventListener("pointerleave", () => {
      hoveredPoint = null;
      hoverCursor = null;
      tooltipEl.classList.remove("visible");
      scheduleChartRender();
    });

    canvasEl.addEventListener("dblclick", () => {
      if (state.zoomBox != null) setZoomBox(null);
    });

    canvasEl.addEventListener("click", (e) => {
      if (suppressClick) {
        suppressClick = false;
        return;
      }
      const isTouch = isTouchOrCompact();
      if (isTouch) tooltipEl.classList.remove("visible");
      const { best } = findChartPoint(e.clientX, e.clientY, isTouch);
      if (isTouch) {
        if (best) {
          state.mobileSelectedId = best.d.id;
          renderMobileChartSelection();
          scheduleChartRender();
        }
        return;
      }
      if (best) openInspector(best.d.id);
      else if (hoveredPoint) openInspector(hoveredPoint.d.id);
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
        d.fl.map((f) => `<div>• ${esc(humanizeFlag(f, flagText))}</div>`).join("") + `</div>`;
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
          entries.map(([k, v]) => `<div class="audit-stat ${cls}"><div class="av">${esc(fmtNum(v))}</div><div class="al">${esc(cleanText(auditLabels[k]) || humanizeFlag(k, flagText))}</div></div>`).join("") +
          `</div>`;
      }
    } else {
      detailGrid = `<div class="audit-grid">` + Object.entries(c).map(([k, v]) =>
        `<div class="audit-stat"><div class="av">${esc(fmtNum(v))}</div><div class="al">${esc(cleanText(auditLabels[k]) || humanizeFlag(k, flagText))}</div></div>`
      ).join("") + `</div>`;
    }

    const exHtml = Object.entries(AUDIT.examples || {}).filter(([, arr]) => arr && arr.length).map(([k, arr]) => `
      <div style="margin-bottom:12px;">
        <div style="font-weight:600;font-size:12.5px;margin-bottom:8px;">${esc(humanizeFlag(k, { ...auditLabels, ...flagText }))} <span class="num" style="color:var(--muted);">(${esc(fmtNum(c[k] || arr.length))})</span></div>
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
      if (!disposed) {
        renderChart();
        const hintEl = $("bumpSwipeHint");
        const bWrap = $("bumpChartWrap");
        if (hintEl && bWrap) hintEl.hidden = !(bWrap.scrollWidth > bWrap.clientWidth + 2);
      }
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
    focusSweetZone,
    setZoomBox,
    getChartBounds: () => lastChartBounds,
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
    if (chartRafId !== null) {
      cancelAnimationFrame(chartRafId);
      chartRafId = null;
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

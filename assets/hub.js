import { uiSvg } from "./icons.js?v=d37d1aefa9";
import {
  esc,
  safeUrl,
  stripEmoji,
  fmtInt,
  fmtKzt,
  getStoreMeta,
  sortStoreNames,
  discountPct,
} from "./utils.js?v=d37d1aefa9";

const DEFAULT_GROUPS = [
  { id: "pc", label: "ПК", full_label: "ПК-комплектующие" },
  { id: "devices", label: "Устройства", full_label: "Ноутбуки и гаджеты" },
  { id: "peripherals", label: "Периферия", full_label: "Периферия" },
  { id: "home", label: "Дом и кухня", full_label: "Техника для дома и кухни" },
];

function renderPickBlock(cls, dotVar, title, it) {
  if (!it) return "";
  const sm = it.st ? getStoreMeta(it.st) : null;
  const stDot = sm
    ? `<span class="sdot" style="background:${sm.color};" title="${esc(sm.name)}"></span>${esc(sm.short)} · `
    : "";
  const revStr = it.rev > 0
    ? `<span class="star-ico">${uiSvg("star", 12)}</span>${Number(it.rat || 0).toFixed(1)} (${fmtInt(it.rev)})`
    : "без отз.";
  const name = stripEmoji(it.n || "");
  const grp = stripEmoji(it.grp || "");
  const c1 = stripEmoji(it.c1 || "");
  const idxVal = it.idx != null ? Number(it.idx).toFixed(1) : "—";
  const subParts = [`Индекс ${idxVal}`, grp, c1].filter(Boolean).join(" · ");
  const pct = discountPct(it);
  const discHtml = pct ? `<span class="discount-badge">−${pct}%</span>` : "";
  return `
    <div class="mini-pick">
      <div class="mp-lbl ${cls}"><span class="sdot" style="background:${dotVar};"></span>${esc(title)}</div>
      <div class="mp-row">
        <a class="mp-name" href="${esc(safeUrl(it.u))}" target="_blank" rel="noopener" title="${esc(name)}">${esc(name)}</a>
        <span class="mp-price-wrap">${discHtml}<span class="mp-price">${esc(fmtKzt(it.p))}</span></span>
      </div>
      <div class="mp-sub"><span class="mp-sub-txt">${stDot}${esc(subParts)}</span> · ${revStr}</div>
    </div>`;
}

function renderStorePills(storesObj) {
  if (!storesObj || typeof storesObj !== "object") return "";
  const names = sortStoreNames(Object.keys(storesObj).filter((k) => Number(storesObj[k]) > 0));
  return names.map((st, idx) => {
    const sm = getStoreMeta(st, idx);
    return `<span class="stat-pill ${sm.cls}"><span class="sdot" style="background:${sm.color};"></span>${esc(sm.short)}: ${esc(fmtInt(storesObj[st]))}</span>`;
  }).join("");
}

function renderCatCard(cat) {
  const cleanTitle = stripEmoji(cat.title || cat.label || cat.slug);
  const discCnt = Number(cat.discounted_count || 0);
  const errCnt = Number(cat.errors || 0);
  const dupCnt = Number(cat.duplicates || 0);
  const storePills = renderStorePills(cat.stores);
  const discPill = discCnt > 0 ? `<span class="stat-pill discount">Скидки: ${esc(fmtInt(discCnt))}</span>` : "";
  const errPill = errCnt > 0 ? `<span class="stat-pill amber">Риски: ${esc(fmtInt(errCnt))}</span>` : "";
  const dupPill = !storePills && dupCnt > 0 ? `<span class="stat-pill">Дубли: ${esc(fmtInt(dupCnt))}</span>` : "";
  const updStr = cat.data_updated_at ? `цены на ${esc(String(cat.data_updated_at))}` : "";
  const rawSlug = String(cat.slug || "");
  const safeSlug = /^[a-z0-9_]+$/.test(rawSlug) ? rawSlug : "";
  const catHref = safeSlug ? `/${safeSlug}` : "#";

  return `
    <article class="cat-card" data-group="${esc(cat.group || "")}" data-slug="${esc(safeSlug)}">
      <div class="cc-top">
        <div class="cc-head">
          <div class="cc-icon">${uiSvg(cat.icon || safeSlug, 18)}</div>
          <div class="cc-meta">
            <h2 title="${esc(cleanTitle)}">${esc(cleanTitle)}</h2>
            <span>${esc(fmtInt(cat.clean_count || 0))} из ${esc(fmtInt(cat.total_models || 0))} моделей</span>
          </div>
        </div>
      </div>
      <div class="cc-stats">
        ${storePills}
        <span class="stat-pill red"><span class="sdot" style="background:var(--pareto);"></span>Парето: ${esc(fmtInt(cat.pareto_count || 0))}</span>
        ${discPill}
        ${errPill}
        ${dupPill}
      </div>
      <div class="cc-picks">
        ${renderPickBlock("gold", "var(--gold)", "Sweet Spot", cat.sweet)}
        ${renderPickBlock("green", "var(--green)", "Народный выбор", cat.people)}
      </div>
      <div class="cc-foot">
        <span class="cc-date">${updStr}</span>
        <a class="open-btn" href="${esc(catHref)}"${safeSlug ? ` data-nav="${esc(catHref)}"` : ""}>Открыть →</a>
      </div>
    </article>`;
}

export function mountHub(root, { manifest, navigate } = {}) {
  const ac = new AbortController();
  const signal = ac.signal;

  const categories = Array.isArray(manifest?.categories) ? manifest.categories : [];
  const totals = manifest?.totals || {};
  const catCount = Number(manifest?.category_count ?? categories.length);
  const rawGroups = Array.isArray(manifest?.groups) && manifest.groups.length ? manifest.groups : DEFAULT_GROUPS;
  const groups = rawGroups.map((g) => ({
    id: g.id,
    label: stripEmoji(g.label || g.id),
    full_label: stripEmoji(g.full_label || g.label || g.id),
    count: categories.filter((c) => c.group === g.id).length,
  })).filter((g) => g.count > 0);

  const storeTotals = totals.stores && typeof totals.stores === "object"
    ? totals.stores
    : categories.reduce((acc, c) => {
      if (c.stores && typeof c.stores === "object") {
        for (const [k, v] of Object.entries(c.stores)) {
          acc[k] = (acc[k] || 0) + Number(v || 0);
        }
      }
      return acc;
    }, {});
  const activeStoreNames = sortStoreNames(Object.keys(storeTotals).filter((k) => Number(storeTotals[k] || 0) > 0));
  const storeCount = activeStoreNames.length;
  const discountedTotal = Number(totals.discounted ?? categories.reduce((s, c) => s + Number(c.discounted_count || 0), 0));
  const topDeals = Array.isArray(manifest?.top_deals) ? manifest.top_deals : [];
  const catLabelBySlug = new Map(categories.map((c) => [c.slug, stripEmoji(c.label || c.title || c.slug)]));
  const storeShortLine = activeStoreNames.map((s) => getStoreMeta(s).short).join(" · ");
  const pluralStores = (n) => {
    const m100 = Math.abs(n) % 100;
    const m10 = m100 % 10;
    if (m100 >= 11 && m100 <= 14) return "магазинов";
    if (m10 === 1) return "магазин";
    if (m10 >= 2 && m10 <= 4) return "магазина";
    return "магазинов";
  };
  const maxDealSavePct = topDeals.length
    ? Math.max(...topDeals.map((d) => Number(d.save_pct) || 0))
    : 0;
  const effStoreCount = storeCount || 2;

  const dealsSectionHtml = topDeals.length ? `
    <section class="hub-deals-section" id="hubDealsSection" aria-label="Находки дня: перекосы цен между магазинами">
      <div class="hub-section-head">
        <h2>${uiSvg("radar", 16)} Находки дня: одна модель, разная цена</h2>
        <span class="hub-section-cnt"><span class="hs-l-full">${esc(storeShortLine || "Сравнение магазинов")} · </span><span class="hs-l-short">${esc(fmtInt(effStoreCount))} ${pluralStores(effStoreCount)} · </span>до −${esc(fmtInt(maxDealSavePct))}%</span>
      </div>
      <div class="deal-radar-grid">
        ${topDeals.slice(0, 12).map((dl) => {
          const maxP = Math.max(Number(dl.dear_p) || 1, Number(dl.cheap_p) || 1);
          const cheapW = Math.max(14, Math.round((Number(dl.cheap_p) / maxP) * 100));
          const cm = getStoreMeta(dl.cheap_store);
          const dm = getStoreMeta(dl.dear_store);
          const catName = catLabelBySlug.get(dl.slug) || dl.slug;
          const rawDealSlug = String(dl.slug || "");
          const safeDealSlug = /^[a-z0-9_]+$/.test(rawDealSlug) ? rawDealSlug : "";
          const href = safeDealSlug ? `/${safeDealSlug}?item=${encodeURIComponent(dl.cheap_id || "")}` : "#";
          return `
            <a class="deal-radar-card" href="${esc(href)}"${safeDealSlug ? ` data-nav="${esc(href)}"` : ""}>
              <div class="dr-top">
                <span class="dr-cat">${esc(catName)}</span>
                <span class="dr-pct mono">−${esc(fmtInt(dl.save_pct))}%</span>
              </div>
              <div class="dr-title" title="${esc(dl.title)}">${esc(dl.title)}</div>
              <div class="dr-bars">
                <div class="dr-bar-row">
                  <span class="dr-st">${esc(cm.short)}</span>
                  <div class="dr-track"><div class="dr-fill" style="width:${cheapW}%;background:${cm.color};"></div></div>
                  <span class="dr-p mono">${esc(fmtKzt(dl.cheap_p))}</span>
                </div>
                <div class="dr-bar-row">
                  <span class="dr-st">${esc(dm.short)}</span>
                  <div class="dr-track"><div class="dr-fill" style="width:100%;background:${dm.color};"></div></div>
                  <span class="dr-p mono is-dear">${esc(fmtKzt(dl.dear_p))}</span>
                </div>
              </div>
              <div class="dr-foot mono">
                <span class="dr-save">Экономия ${esc(fmtKzt(dl.save_kzt))}</span>
                <span class="dr-idx">Индекс ${Number(dl.idx || 0).toFixed(1)}</span>
              </div>
            </a>`;
        }).join("")}
      </div>
    </section>` : "";

  let activeGroup = "ALL";
  let searchQuery = "";

  const storeClsSuffix = (s) => getStoreMeta(s).cls.replace(/^tag-/, "");
  const heroStoreBadge = activeStoreNames.map((s) => {
    const sm = getStoreMeta(s);
    return `<span style="display:inline-flex;align-items:center;gap:5px;white-space:nowrap;"><span class="sdot" style="background:${sm.color};"></span>${esc(sm.short)}</span>`;
  }).join('<span style="opacity:0.45;">+</span>');

  const heroStatsCore = [
    `<div class="hs hs-core"><div class="v">${esc(fmtInt(catCount))}</div><div class="l"><span class="hs-l-full">категорий в ${esc(fmtInt(groups.length))} группах</span><span class="hs-l-short">категорий</span></div></div>`,
    `<div class="hs hs-core"><div class="v">${esc(fmtInt(totals.clean || 0))}</div><div class="l"><span class="hs-l-full">чистых из ${esc(fmtInt(totals.analyzed || 0))}</span><span class="hs-l-short">чистых карточек</span></div></div>`,
    `<div class="hs hs-core"><div class="v">${esc(fmtInt(totals.pareto || 0))}</div><div class="l"><span class="hs-l-full">лидеров Парето</span><span class="hs-l-short">на Парето</span></div></div>`,
  ].join("");

  const heroStatsExtra = [
    ...activeStoreNames.map((s) => {
      const sm = getStoreMeta(s);
      const val = Number(storeTotals[s] || 0);
      return `<div class="hs hs-chip"><div class="v hs-${esc(storeClsSuffix(s))}">${esc(fmtInt(val))}</div><div class="l"><span class="sdot" style="background:${sm.color};vertical-align:1px;margin-right:4px;"></span><span class="hs-l-full">${esc(sm.name)}</span><span class="hs-l-short">${esc(sm.short)}</span></div></div>`;
    }),
    discountedTotal > 0
      ? `<div class="hs hs-chip"><div class="v">${esc(fmtInt(discountedTotal))}</div><div class="l"><span class="hs-l-full">моделей со скидкой</span><span class="hs-l-short">скидок</span></div></div>`
      : `<div class="hs hs-chip"><div class="v">${esc(fmtInt(totals.errors || 0))}</div><div class="l"><span class="hs-l-full">ошибок и скама отсеяно</span><span class="hs-l-short">отсеяно</span></div></div>`,
  ].join("");

  const heroStats = `<div class="hero-stats-core">${heroStatsCore}</div><div class="hero-stats-stores">${heroStatsExtra}</div>`;

  const groupPills = [
    `<button type="button" class="hub-group-pill active" data-group="ALL">Все <span class="hub-cnt">${esc(fmtInt(categories.length))}</span></button>`,
    ...groups.map((g) =>
      `<button type="button" class="hub-group-pill" data-group="${esc(g.id)}">${esc(g.full_label)} <span class="hub-cnt">${esc(fmtInt(g.count))}</span></button>`
    ),
  ].join("");

  root.innerHTML = `
    <div class="view-hub">
      <section class="hero">
        <div class="hero-inner">
          <div class="hero-badge">${heroStoreBadge}<span class="hero-badge-domain"><span style="opacity:0.45;margin-right:6px;">·</span>pareto.showalove.ru</span></div>
          <h1>Точка, где заканчивается переплата</h1>
          <div class="hero-explainer" aria-label="Как работает Pareto">
            <div class="he-step">
              <div class="he-num mono">01</div>
              <div class="he-body">
                <strong>Индекс 0–100 — только железо</strong>
                <span>Считаем строго по характеристикам. Цена, скидки и накрученные отзывы в оценку не входят.</span>
              </div>
            </div>
            <div class="he-step">
              <div class="he-num mono">02</div>
              <div class="he-body">
                <strong>Линия Парето отсекает переплату</strong>
                <span>Товар дороже, но слабее по классу проигрывает. На линии остаются только модели, где доплата даёт прирост.</span>
              </div>
            </div>
            <div class="he-step">
              <div class="he-num mono">03</div>
              <div class="he-body">
                <strong>${esc(fmtInt(effStoreCount))} ${pluralStores(effStoreCount)} РК на одной карте</strong>
                <span>${esc(storeShortLine || "Все магазины")} рядом — без уценок, витринных образцов и дублей.</span>
              </div>
            </div>
          </div>
          <div class="hero-stats" id="heroStats">${heroStats}</div>
        </div>
      </section>
      <main>
        ${dealsSectionHtml}
        <section class="hub-controls" aria-label="Фильтр категорий">
          <div class="hub-groups" id="hubGroups" role="tablist" aria-label="Группы категорий">${groupPills}</div>
          <div class="hub-search-wrap">
            <span class="hub-search-ico" aria-hidden="true">${uiSvg("search", 14)}</span>
            <input type="text" class="hub-search" id="hubSearch" placeholder="Найти категорию или модель (GPU, OLED, кофе…)" autocomplete="off" />
            <button type="button" class="search-clear-btn" id="btnClearHubSearch" hidden aria-label="Очистить поиск">${uiSvg("x", 13)}</button>
          </div>
        </section>
        <div id="hubCatContainer"></div>
      </main>
    </div>`;

  const containerEl = root.querySelector("#hubCatContainer");
  const groupsEl = root.querySelector("#hubGroups");
  const searchEl = root.querySelector("#hubSearch");
  const clearSearchBtn = root.querySelector("#btnClearHubSearch");
  const syncClearSearch = () => { if (clearSearchBtn) clearSearchBtn.hidden = !searchQuery; };
  if (clearSearchBtn) {
    clearSearchBtn.addEventListener("click", () => {
      searchQuery = "";
      if (searchEl) { searchEl.value = ""; searchEl.focus(); }
      syncClearSearch();
      renderGrid();
    }, { signal });
  }

  function renderGrid() {
    const q = searchQuery.trim().toLowerCase();
    const list = categories.filter((c) => {
      if (activeGroup !== "ALL" && c.group !== activeGroup) return false;
      if (!q) return true;
      const hay = [
        c.slug, c.title, c.label,
        c.sweet?.n, c.sweet?.grp, c.sweet?.c1,
        c.people?.n, c.people?.grp, c.people?.c1,
      ].map((v) => stripEmoji(v || "")).join(" ").toLowerCase();
      return hay.includes(q);
    });

    if (!list.length) {
      containerEl.innerHTML = `
        <div class="hub-empty">
          <div class="hub-empty-title">Категории не найдены</div>
          <div class="hub-empty-sub">Попробуйте другой запрос или сбросьте фильтр группы</div>
          <button type="button" class="open-btn" id="hubResetBtn">Показать все категории</button>
        </div>`;
      const rb = containerEl.querySelector("#hubResetBtn");
      if (rb) {
        rb.addEventListener("click", () => {
          activeGroup = "ALL";
          searchQuery = "";
          if (searchEl) searchEl.value = "";
          groupsEl.querySelectorAll(".hub-group-pill").forEach((b) => {
            b.classList.toggle("active", b.dataset.group === "ALL");
          });
          renderGrid();
        }, { signal });
      }
      return;
    }

    if (activeGroup === "ALL" && !q) {
      const sectionsHtml = groups.map((g) => {
        const items = list.filter((c) => c.group === g.id);
        if (!items.length) return "";
        return `
          <section class="hub-section" data-group-section="${esc(g.id)}">
            <div class="hub-section-head">
              <h2>${esc(g.full_label)}</h2>
              <span class="hub-section-cnt">${esc(fmtInt(items.length))}</span>
            </div>
            <div class="cat-grid">${items.map(renderCatCard).join("")}</div>
          </section>`;
      }).join("");
      containerEl.innerHTML = sectionsHtml;
    } else {
      containerEl.innerHTML = `<div class="cat-grid" id="hubCatGrid">${list.map(renderCatCard).join("")}</div>`;
    }
  }

  groupsEl.addEventListener("click", (e) => {
    const btn = e.target.closest(".hub-group-pill");
    if (!btn) return;
    activeGroup = btn.dataset.group || "ALL";
    groupsEl.querySelectorAll(".hub-group-pill").forEach((b) => {
      b.classList.toggle("active", b === btn);
    });
    renderGrid();
  }, { signal });

  searchEl.addEventListener("input", (e) => {
    searchQuery = e.target.value || "";
    syncClearSearch();
    renderGrid();
  }, { signal });

  root.addEventListener("click", (e) => {
    if (e.defaultPrevented || typeof navigate !== "function") return;
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = e.target.closest("a[data-nav]");
    if (!a || !root.contains(a)) return;
    const href = a.getAttribute("href");
    if (!href || !href.startsWith("/")) return;
    e.preventDefault();
    navigate(href);
  }, { signal });

  renderGrid();

  return function cleanupHub() {
    ac.abort();
  };
}

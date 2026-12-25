import { uiSvg } from "./icons.js";
import { esc, safeUrl, stripEmoji, fmtInt, fmtKzt } from "./utils.js";

const DEFAULT_GROUPS = [
  { id: "pc", label: "ПК", full_label: "ПК-комплектующие" },
  { id: "peripherals", label: "Периферия", full_label: "Периферия" },
  { id: "mobile", label: "Мобильные", full_label: "Мобильные устройства" },
  { id: "appliances", label: "Бытовая", full_label: "Бытовая техника" },
];

function renderPickBlock(cls, dotVar, title, it) {
  if (!it) return "";
  const stStr = it.st ? `${esc(stripEmoji(it.st))} · ` : "";
  const revStr = it.rev > 0
    ? `<span class="star-ico">${uiSvg("star", 12)}</span>${Number(it.rat || 0).toFixed(1)} (${fmtInt(it.rev)})`
    : "без отз.";
  const name = stripEmoji(it.n || "");
  const grp = stripEmoji(it.grp || "");
  const c1 = stripEmoji(it.c1 || "");
  const idxVal = it.idx != null ? Number(it.idx).toFixed(1) : "—";
  const subParts = [stStr ? `${stStr}Индекс ${idxVal}` : `Индекс ${idxVal}`, grp, c1].filter(Boolean).join(" · ");
  return `
    <div class="mini-pick">
      <div class="mp-lbl ${cls}"><span class="sdot" style="background:${dotVar};"></span>${esc(title)}</div>
      <div class="mp-row">
        <a class="mp-name" href="${esc(safeUrl(it.u))}" target="_blank" rel="noopener" title="${esc(name)}">${esc(name)}</a>
        <span class="mp-price">${esc(fmtKzt(it.p))}</span>
      </div>
      <div class="mp-sub"><span style="overflow:hidden;text-overflow:ellipsis;">${esc(subParts)}</span> · ${revStr}</div>
    </div>`;
}

function renderGlobalBanner(gm) {
  if (!gm) return "";
  const tot = fmtInt(gm.clean_total || 0);
  const glob = fmtInt(Number(gm.global_only_count || 0) + Number(gm.matched_both_count || 0));
  const kasp = fmtInt(gm.kaspi_total_count || 0);
  const both = fmtInt(gm.matched_both_count || 0);
  const cn = fmtInt(gm.kaspi_only_count || 0);
  return `
    <section class="global-banner">
      <div class="gb-left">
        <div class="gb-icon">${uiSvg("global_monitors", 18)}</div>
        <div>
          <h2>Единая база мониторов: Open DB + Kaspi / Китай (${esc(tot)} моделей на одной шкале)</h2>
          <p>Open DB: ${esc(glob)} заводских карточек · На Kaspi: ${esc(kasp)} (совпали: ${esc(both)}, локальные/китайские Sanc/ARDOR/Titan Army/TCL: ${esc(cn)}) · переключатель источника и Парето в ₸ и $</p>
        </div>
      </div>
      <a class="open-btn primary" href="/global_monitors" data-nav="/global_monitors">Открыть базу →</a>
    </section>`;
}

function renderCatCard(cat) {
  const cleanTitle = stripEmoji(cat.title || cat.label || cat.slug);
  const errCnt = Number(cat.errors || 0);
  const infCnt = Number(cat.inferred || 0);
  const dupCnt = Number(cat.duplicates || 0);
  const errPill = errCnt > 0 ? `<span class="stat-pill amber">Риски: ${esc(fmtInt(errCnt))}</span>` : "";
  const infPill = infCnt > 0 ? `<span class="stat-pill">Эвристики: ${esc(fmtInt(infCnt))}</span>` : "";
  const dupPill = dupCnt > 0 ? `<span class="stat-pill">Дубли: ${esc(fmtInt(dupCnt))}</span>` : "";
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
        <span class="stat-pill red"><span class="sdot" style="background:var(--pareto);"></span>Парето: ${esc(fmtInt(cat.pareto_count || 0))}</span>
        ${errPill}
        ${infPill}
        ${dupPill}
      </div>
      <div class="cc-picks">
        ${renderPickBlock("gold", "var(--gold)", "Sweet Spot (оптимум Парето)", cat.sweet)}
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
    full_label: stripEmoji(g.full_label || g.label || g.id),
    count: categories.filter((c) => c.group === g.id).length,
  })).filter((g) => g.count > 0);

  let activeGroup = "ALL";
  let searchQuery = "";

  const heroStats = `
    <div class="hs"><div class="v">${esc(fmtInt(catCount))}</div><div class="l">категорий техники</div></div>
    <div class="hs"><div class="v">${esc(fmtInt(totals.analyzed || 0))}</div><div class="l">моделей проанализировано</div></div>
    <div class="hs"><div class="v">${esc(fmtInt(totals.clean || 0))}</div><div class="l">чистых моделей в рейтингах</div></div>
    <div class="hs"><div class="v">${esc(fmtInt(totals.pareto || 0))}</div><div class="l">лидеров на границах Парето</div></div>
    <div class="hs"><div class="v">${esc(fmtInt(totals.errors || 0))}</div><div class="l">ошибок, скама и опасных отсеяно</div></div>
    <div class="hs"><div class="v">${esc(fmtInt(totals.inferred || 0))}</div><div class="l">спек восстановлено / эвристик</div></div>
    <div class="hs"><div class="v">${esc(fmtInt(totals.duplicates || 0))}</div><div class="l">дублей карточек отсеяно</div></div>
  `;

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
          <div class="hero-badge">Kaspi Tech Studio</div>
          <h1>Каталог и бенчмарк техники Kaspi и DNS</h1>
          <p>Комплектующие ПК, периферия, мобильные устройства и бытовая техника: очищенные характеристики, индекс качества 0–100, аудит аномалий, защита от скама, SMR и опасных БП, границы Парето и сравнение по ${esc(fmtInt(catCount))} категориям.</p>
          <div class="hero-stats" id="heroStats">${heroStats}</div>
        </div>
      </section>
      <main>
        ${renderGlobalBanner(manifest?.global_monitors)}
        <section class="hub-controls" aria-label="Фильтр категорий">
          <div class="hub-groups" id="hubGroups" role="tablist" aria-label="Группы категорий">${groupPills}</div>
          <div class="hub-search-wrap">
            <span class="hub-search-ico" aria-hidden="true">${uiSvg("search", 14)}</span>
            <input type="text" class="hub-search" id="hubSearch" placeholder="Найти категорию или модель (GPU, OLED, SSD…)" autocomplete="off" />
          </div>
        </section>
        <div class="cat-grid" id="hubCatGrid"></div>
      </main>
    </div>`;

  const gridEl = root.querySelector("#hubCatGrid");
  const groupsEl = root.querySelector("#hubGroups");
  const searchEl = root.querySelector("#hubSearch");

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
      gridEl.innerHTML = `
        <div class="hub-empty">
          <div class="hub-empty-title">Категории не найдены</div>
          <div class="hub-empty-sub">Попробуйте другой запрос или сбросьте фильтр группы</div>
          <button type="button" class="open-btn" id="hubResetBtn">Показать все категории</button>
        </div>`;
      const rb = gridEl.querySelector("#hubResetBtn");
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

    gridEl.innerHTML = list.map(renderCatCard).join("");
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

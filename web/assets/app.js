import { uiSvg } from "./icons.js";
import {
  esc,
  stripEmoji,
  fmtInt,
  initThemeFontControls,
  closeMethodologyModal,
} from "./utils.js";
import { mountHub } from "./hub.js";

const DEFAULT_GROUPS = [
  { id: "pc", label: "ПК", full_label: "ПК-комплектующие", slugs: ["monitors", "cpus", "gpus", "motherboards", "ram", "ssds", "hdds", "psu", "coolers", "cases"] },
  { id: "peripherals", label: "Периферия", full_label: "Периферия", slugs: ["mice", "keyboards", "headphones", "controllers"] },
  { id: "mobile", label: "Мобильные", full_label: "Мобильные устройства", slugs: ["smartphones", "tablets"] },
  { id: "appliances", label: "Бытовая", full_label: "Бытовая техника", slugs: ["meat_grinders"] },
];

const appRoot = document.getElementById("appRoot");
const studioNav = document.getElementById("studioNav");
const cmdModal = document.getElementById("cmdPaletteModal");
const cmdSearch = document.getElementById("cmdSearch");
const cmdList = document.getElementById("cmdList");
const cmdSearchIco = document.getElementById("cmdSearchIco");
const btnCloseCmd = document.getElementById("btnCloseCmd");

let manifest = null;
let methodologyMap = {};
let methodologyLoaded = false;
let methodologyPromise = null;
let groupsMeta = DEFAULT_GROUPS;
let categoryBySlug = new Map();

const dataCache = new Map();
let navSeq = 0;
let activeAbort = null;
let activeCleanup = null;
let currentRoute = { type: "hub", path: "/", slug: "index" };
let cleanupThemeFont = null;

let openDropdownId = null;
let cmdItems = [];
let cmdActiveIdx = 0;

function normalizePath(rawPath) {
  let path = String(rawPath || "/").split(/[?#]/, 1)[0];
  if (!path.startsWith("/")) path = "/" + path;
  if (path.length > 1 && path.endsWith("/")) path = path.replace(/\/+$/, "");
  if (path.toLowerCase() === "/index.html") return "/";
  const m = path.match(/^\/([a-z0-9_]+)\.html$/i);
  if (m) return `/${m[1].toLowerCase()}`;
  return path;
}

function resolveRoute(rawPath) {
  const path = normalizePath(rawPath);
  if (path === "/") return { type: "hub", path: "/", slug: "index" };
  if (path === "/global_monitors") return { type: "global_monitors", path: "/global_monitors", slug: "global_monitors" };
  const slug = path.slice(1);
  if (/^[a-z0-9_]+$/.test(slug) && categoryBySlug.has(slug)) {
    return { type: "category", path: `/${slug}`, slug };
  }
  return { type: "not_found", path, slug: null };
}

function buildNav() {
  const categories = manifest?.categories || [];
  groupsMeta = (Array.isArray(manifest?.groups) && manifest.groups.length ? manifest.groups : DEFAULT_GROUPS)
    .map((g) => ({
      id: g.id,
      label: stripEmoji(g.label || g.id),
      full_label: stripEmoji(g.full_label || g.label || g.id),
      items: categories.filter((c) => c.group === g.id),
    }))
    .filter((g) => g.items.length > 0);

  const dropdownsHtml = groupsMeta.map((g, idx) => {
    const alignRight = idx >= Math.max(0, groupsMeta.length - 2) ? " align-right" : "";
    const menuItems = g.items.map((c) => `
      <a class="nav-dd-item" href="/${esc(c.slug)}" data-slug="${esc(c.slug)}" role="menuitem">
        <span class="nav-dd-item-left">${uiSvg(c.icon || c.slug, 15)}<span>${esc(stripEmoji(c.label || c.title))}</span></span>
        <span class="nav-dd-cnt">${esc(fmtInt(c.clean_count || 0))}</span>
      </a>`).join("");
    return `
      <div class="nav-dd" data-group="${esc(g.id)}">
        <button type="button" class="studio-link nav-dd-btn" data-dd-trigger="${esc(g.id)}" aria-expanded="false" aria-haspopup="menu">
          <span>${esc(g.label)}</span>
          <span class="nav-dd-caret">${uiSvg("chevron", 13)}</span>
        </button>
        <div class="nav-dd-menu${alignRight}" role="menu" aria-label="${esc(g.full_label)}">${menuItems}</div>
      </div>`;
  }).join("");

  studioNav.innerHTML = `
    <div class="studio-nav-inner">
      <div class="nav-left">
        <a class="studio-brand" href="/">
          <span class="studio-brand-dot">K</span>
          <span class="brand-text">Studio</span>
        </a>
        <div class="nav-groups">
          <a class="studio-link nav-pin" href="/" data-nav-root="hub">
            <span class="nav-ico">${uiSvg("index", 13)}</span>
            <span>Хаб</span>
          </a>
          <a class="studio-link nav-pin" href="/global_monitors" data-nav-root="global_monitors">
            <span class="nav-ico">${uiSvg("global_monitors", 13)}</span>
            <span class="nav-full">Все мониторы</span>
            <span class="nav-short">Мониторы</span>
          </a>
          ${dropdownsHtml}
        </div>
      </div>
      <div class="nav-tools">
        <button type="button" class="nav-tool-btn cmd-trigger" id="btnCmdPalette" title="Быстрый переход (Ctrl+K)" aria-label="Поиск категорий">
          ${uiSvg("search", 13)}
          <span class="cmd-trigger-lbl">Категории</span>
          <kbd class="cmd-kbd-pill">⌘K</kbd>
        </button>
        <button type="button" class="nav-tool-btn mono" id="btnFont" title="Переключить пару шрифтов">IBM Plex</button>
        <button type="button" class="nav-tool-btn icon-only" id="btnTheme" title="Переключить тему" aria-label="Переключить тему"></button>
      </div>
    </div>`;

  if (cleanupThemeFont) cleanupThemeFont();
  cleanupThemeFont = initThemeFontControls(
    document.getElementById("btnTheme"),
    document.getElementById("btnFont")
  );

  const btnCmd = document.getElementById("btnCmdPalette");
  if (btnCmd) btnCmd.addEventListener("click", () => openPalette());

  studioNav.querySelectorAll("[data-dd-trigger]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const gid = btn.dataset.ddTrigger;
      toggleDropdown(openDropdownId === gid ? null : gid);
    });
  });

  updateNavActive(currentRoute);
}

function toggleDropdown(gid) {
  openDropdownId = gid || null;
  studioNav.querySelectorAll(".nav-dd").forEach((dd) => {
    const isOpen = dd.dataset.group === openDropdownId;
    dd.classList.toggle("open", isOpen);
    const btn = dd.querySelector(".nav-dd-btn");
    if (btn) btn.setAttribute("aria-expanded", String(isOpen));
  });
}

function updateNavActive(route) {
  studioNav.querySelectorAll("[data-nav-root]").forEach((el) => {
    const isAct = (route.type === "hub" && el.dataset.navRoot === "hub")
      || (route.type === "global_monitors" && el.dataset.navRoot === "global_monitors");
    el.classList.toggle("active", isAct);
  });

  const activeCat = route.type === "category" ? categoryBySlug.get(route.slug) : null;
  studioNav.querySelectorAll(".nav-dd").forEach((dd) => {
    const btn = dd.querySelector(".nav-dd-btn");
    if (btn) btn.classList.toggle("active", Boolean(activeCat && dd.dataset.group === activeCat.group));
  });
  studioNav.querySelectorAll(".nav-dd-item").forEach((item) => {
    item.classList.toggle("active", Boolean(activeCat && item.dataset.slug === activeCat.slug));
  });
}

function buildPaletteEntries(query) {
  const q = String(query || "").trim().toLowerCase();
  const entries = [];
  const gm = manifest?.global_monitors;
  const quick = [
    {
      path: "/",
      group: "Навигация",
      icon: "index",
      title: "Хаб категорий",
      sub: `${fmtInt(manifest?.category_count ?? categoryBySlug.size)} категорий · сводка и лучшие модели`,
      meta: "Главная",
      hay: "хаб главная index home каталог",
    },
    {
      path: "/global_monitors",
      group: "Навигация",
      icon: "global_monitors",
      title: "Все мониторы (Open DB + Kaspi)",
      sub: gm ? `${fmtInt(gm.clean_total || 0)} моделей на одной шкале 0–100` : "Единая база мониторов",
      meta: gm ? `${fmtInt(gm.kaspi_total_count || 0)} в РК` : "Open DB",
      hay: "все мониторы global_monitors open db opendb китай единая база",
    },
  ];

  const matchingQuick = quick.filter((it) => !q || `${it.title} ${it.sub} ${it.hay}`.toLowerCase().includes(q));
  entries.push(...matchingQuick);

  for (const g of groupsMeta) {
    for (const c of g.items) {
      const title = stripEmoji(c.title || c.label || c.slug);
      const hay = `${c.slug} ${title} ${stripEmoji(c.label || "")} ${g.full_label} ${g.label}`.toLowerCase();
      if (q && !hay.includes(q)) continue;
      entries.push({
        path: `/${c.slug}`,
        group: g.full_label,
        icon: c.icon || c.slug,
        title,
        sub: `${fmtInt(c.clean_count || 0)} чистых из ${fmtInt(c.total_models || 0)} · Парето: ${fmtInt(c.pareto_count || 0)}`,
        meta: c.data_updated_at ? String(c.data_updated_at) : "",
      });
    }
  }
  return entries;
}

function renderPalette(query = "") {
  if (!cmdList) return;
  cmdItems = buildPaletteEntries(query);
  cmdActiveIdx = 0;

  if (!cmdItems.length) {
    cmdList.innerHTML = `<div class="cmd-empty">Ничего не найдено по запросу «${esc(query)}»</div>`;
    return;
  }

  let html = "";
  let prevGroup = null;
  cmdItems.forEach((it, idx) => {
    if (it.group !== prevGroup) {
      html += `<div class="cmd-group-lbl">${esc(it.group)}</div>`;
      prevGroup = it.group;
    }
    const isCur = it.path === currentRoute.path;
    html += `
      <a class="cmd-item${idx === 0 ? " active" : ""}${isCur ? " current" : ""}" href="${esc(it.path)}" data-cmd-idx="${idx}" role="option" aria-selected="${idx === 0}">
        <span class="cmd-item-left">
          <span class="cmd-item-ico">${uiSvg(it.icon, 16)}</span>
          <span class="cmd-item-text">
            <span class="cmd-item-title">${esc(it.title)}</span>
            <span class="cmd-item-sub">${esc(it.sub)}</span>
          </span>
        </span>
        <span class="cmd-item-meta">${isCur ? "Текущая" : esc(it.meta)}</span>
      </a>`;
  });
  cmdList.innerHTML = html;
}

function setCmdActive(nextIdx) {
  if (!cmdItems.length || !cmdList) return;
  cmdActiveIdx = (nextIdx + cmdItems.length) % cmdItems.length;
  cmdList.querySelectorAll(".cmd-item").forEach((el, idx) => {
    const active = idx === cmdActiveIdx;
    el.classList.toggle("active", active);
    el.setAttribute("aria-selected", String(active));
    if (active) el.scrollIntoView({ block: "nearest" });
  });
}

function openPalette() {
  if (!cmdModal) return;
  toggleDropdown(null);
  closeMethodologyModal();
  cmdModal.classList.add("open");
  document.body.classList.add("modal-open");
  if (cmdSearch) {
    cmdSearch.value = "";
    renderPalette("");
    requestAnimationFrame(() => cmdSearch.focus());
  }
}

function closePalette() {
  if (!cmdModal || !cmdModal.classList.contains("open")) return;
  cmdModal.classList.remove("open");
  if (!document.querySelector(".modal-wrap.open")) {
    document.body.classList.remove("modal-open");
  }
}

function wirePaletteOnce() {
  if (cmdSearchIco) cmdSearchIco.innerHTML = uiSvg("search", 16);
  if (btnCloseCmd) {
    btnCloseCmd.innerHTML = uiSvg("x", 14);
    btnCloseCmd.addEventListener("click", closePalette);
  }
  if (cmdModal) {
    cmdModal.addEventListener("click", (e) => {
      if (e.target === cmdModal) closePalette();
    });
  }
  if (cmdSearch) {
    cmdSearch.addEventListener("input", () => renderPalette(cmdSearch.value));
    cmdSearch.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setCmdActive(cmdActiveIdx + 1);
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setCmdActive(cmdActiveIdx - 1);
      } else if (e.key === "Enter") {
        e.preventDefault();
        const item = cmdItems[cmdActiveIdx];
        if (item) {
          closePalette();
          navigate(item.path);
        }
      }
    });
  }
  if (cmdList) {
    cmdList.addEventListener("mousemove", (e) => {
      const a = e.target.closest(".cmd-item");
      if (!a) return;
      const idx = Number(a.dataset.cmdIdx);
      if (Number.isInteger(idx) && idx !== cmdActiveIdx) setCmdActive(idx);
    });
    cmdList.addEventListener("click", (e) => {
      const a = e.target.closest(".cmd-item");
      if (!a) return;
      e.preventDefault();
      const idx = Number(a.dataset.cmdIdx);
      const item = cmdItems[idx];
      closePalette();
      if (item) navigate(item.path);
    });
  }
}

function resetScrollTop() {
  try {
    window.scrollTo({ top: 0, left: 0, behavior: "instant" });
  } catch {
    window.scrollTo(0, 0);
  }
}

function teardownCurrentView() {
  toggleDropdown(null);
  closePalette();
  closeMethodologyModal();
  if (typeof activeCleanup === "function") {
    try {
      activeCleanup();
    } catch (err) {
      console.error("[app] View cleanup error:", err);
    } finally {
      activeCleanup = null;
    }
  }
  document.body.classList.remove("modal-open");
}

function renderLoading(label) {
  appRoot.innerHTML = `
    <div class="shell-state">
      <div class="shell-state-card">
        <div class="shell-state-title">Загрузка «${esc(stripEmoji(label || "раздела"))}»…</div>
        <div class="shell-state-sub">Получение очищенных данных и расчёт границы Парето</div>
      </div>
    </div>`;
}

function renderError(message, onRetry) {
  appRoot.innerHTML = `
    <div class="shell-state">
      <div class="shell-state-card error">
        <div class="shell-state-title">Не удалось загрузить данные</div>
        <div class="shell-state-sub">${esc(message || "Проверьте подключение к серверу и попробуйте снова")}</div>
        <div class="shell-state-actions">
          <button type="button" class="open-btn primary" id="shellRetryBtn">Повторить</button>
          <a class="open-btn" href="/">На главную</a>
        </div>
      </div>
    </div>`;
  const rb = document.getElementById("shellRetryBtn");
  if (rb && typeof onRetry === "function") rb.addEventListener("click", onRetry);
}

function renderNotFound(path) {
  document.title = "Категория не найдена — Kaspi Tech Studio";
  appRoot.innerHTML = `
    <div class="shell-state">
      <div class="shell-state-card">
        <div class="shell-state-title">Категория не найдена</div>
        <div class="shell-state-sub">Маршрут <span class="mono">${esc(path)}</span> не существует в текущем каталоге</div>
        <div class="shell-state-actions">
          <a class="open-btn primary" href="/">Вернуться в хаб</a>
          <button type="button" class="open-btn" id="shellOpenSearchBtn">Открыть поиск</button>
        </div>
      </div>
    </div>`;
  const sb = document.getElementById("shellOpenSearchBtn");
  if (sb) sb.addEventListener("click", () => openPalette());
}

async function ensureMethodology() {
  if (methodologyLoaded) return methodologyMap;
  if (methodologyPromise) return methodologyPromise;
  methodologyPromise = (async () => {
    try {
      const resp = await fetch("/data/methodology.json");
      if (!resp.ok) return methodologyMap;
      const data = await resp.json();
      if (data && typeof data === "object") {
        methodologyMap = data;
        methodologyLoaded = true;
      }
    } catch (err) {
      console.warn("[app] Failed to load methodology.json; will retry on next navigation:", err);
    } finally {
      methodologyPromise = null;
    }
    return methodologyMap;
  })();
  return methodologyPromise;
}

async function fetchJsonCached(url, signal) {
  if (dataCache.has(url)) return dataCache.get(url);
  const resp = await fetch(url, { signal });
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status} (${url})`);
  }
  const data = await resp.json();
  dataCache.set(url, data);
  return data;
}

async function renderRoute(rawPath) {
  const route = resolveRoute(rawPath);
  const seq = ++navSeq;

  if (activeAbort) {
    activeAbort.abort();
    activeAbort = null;
  }
  const controller = new AbortController();
  activeAbort = controller;

  currentRoute = route;
  updateNavActive(route);

  if (route.type === "hub") {
    teardownCurrentView();
    if (seq !== navSeq) return;
    const count = manifest?.category_count ?? categoryBySlug.size;
    document.title = `Kaspi Tech Studio — Каталог и бенчмарк техники (${count} категорий)`;
    appRoot.innerHTML = "";
    resetScrollTop();
    activeCleanup = mountHub(appRoot, { manifest, navigate });
    return;
  }

  if (route.type === "not_found") {
    teardownCurrentView();
    if (seq !== navSeq) return;
    resetScrollTop();
    renderNotFound(route.path);
    return;
  }

  if (route.type === "global_monitors") {
    const url = "/data/global_monitors.json";
    if (!dataCache.has(url)) {
      teardownCurrentView();
      renderLoading("Все мониторы");
    }
    try {
      const [payload, mod] = await Promise.all([
        fetchJsonCached(url, controller.signal),
        import("./monitors-db.js"),
        ensureMethodology(),
      ]);
      if (seq !== navSeq) return;
      teardownCurrentView();
      document.title = "Единая база мониторов — Kaspi Tech Studio";
      appRoot.innerHTML = "";
      resetScrollTop();
      const meth = methodologyMap.global_monitors || payload.methodology || {};
      activeCleanup = mod.mountGlobalMonitors(appRoot, { payload, methodology: meth, navigate });
    } catch (err) {
      if (err?.name === "AbortError" || seq !== navSeq) return;
      console.error("[app] Failed to load global_monitors:", err);
      teardownCurrentView();
      renderError(err?.message, () => renderRoute(route.path));
    }
    return;
  }

  if (route.type === "category") {
    const catMeta = categoryBySlug.get(route.slug);
    const title = stripEmoji(catMeta?.title || catMeta?.label || route.slug);
    const url = `/data/categories/${encodeURIComponent(route.slug)}.json`;
    if (!dataCache.has(url)) {
      teardownCurrentView();
      renderLoading(title);
    }
    try {
      const [payload, mod] = await Promise.all([
        fetchJsonCached(url, controller.signal),
        import("./category.js"),
        ensureMethodology(),
      ]);
      if (seq !== navSeq) return;
      teardownCurrentView();
      const pageTitle = stripEmoji(payload?.cfg?.title || title);
      document.title = `${pageTitle} — Kaspi Tech Studio`;
      appRoot.innerHTML = "";
      resetScrollTop();
      const meth = methodologyMap[route.slug] || payload?.cfg?.methodology || {};
      activeCleanup = mod.mountCategory(appRoot, { slug: route.slug, payload, methodology: meth, navigate });
    } catch (err) {
      if (err?.name === "AbortError" || seq !== navSeq) return;
      console.error(`[app] Failed to load category ${route.slug}:`, err);
      teardownCurrentView();
      renderError(err?.message, () => renderRoute(route.path));
    }
  }
}

export function navigate(rawPath, { replace = false } = {}) {
  const path = normalizePath(rawPath);
  const fullTarget = path + (String(rawPath || "").match(/[?#].*$/)?.[0] || "");
  if (replace) {
    history.replaceState(null, "", fullTarget);
  } else if (location.pathname + location.search + location.hash !== fullTarget) {
    history.pushState(null, "", fullTarget);
  }
  return renderRoute(path);
}

function wireGlobalListeners() {
  document.addEventListener("click", (e) => {
    if (openDropdownId && !e.target.closest(".nav-dd")) {
      toggleDropdown(null);
    }
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = e.target.closest("a[href]");
    if (!a) return;
    if (a.target === "_blank" || a.hasAttribute("download")) return;
    const rawHref = a.getAttribute("href");
    if (!rawHref || rawHref.startsWith("#") || rawHref.startsWith("mailto:") || rawHref.startsWith("tel:")) return;
    let url;
    try {
      url = new URL(a.href, location.origin);
    } catch {
      return;
    }
    if (url.origin !== location.origin) return;
    if (url.pathname.startsWith("/data/") || url.pathname.startsWith("/assets/")) return;
    e.preventDefault();
    if (url.pathname !== location.pathname || url.search !== location.search || url.hash !== location.hash) {
      navigate(url.pathname + url.search + url.hash);
    } else if (openDropdownId) {
      toggleDropdown(null);
    }
  });

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if (cmdModal?.classList.contains("open")) closePalette();
      else openPalette();
      return;
    }
    if (e.key === "Escape") {
      if (openDropdownId) toggleDropdown(null);
      if (cmdModal?.classList.contains("open")) {
        e.stopImmediatePropagation();
        e.preventDefault();
        closePalette();
      }
    }
  });

  window.addEventListener("popstate", () => {
    const norm = normalizePath(location.pathname);
    if (norm !== location.pathname) {
      history.replaceState(null, "", norm + location.search + location.hash);
    }
    renderRoute(norm);
  });
}

async function boot() {
  wirePaletteOnce();
  wireGlobalListeners();

  const initialNorm = normalizePath(location.pathname);
  if (initialNorm !== location.pathname) {
    history.replaceState(null, "", initialNorm + location.search + location.hash);
  }

  try {
    const [mResp] = await Promise.all([
      fetch("/data/manifest.json"),
      ensureMethodology(),
    ]);
    if (!mResp.ok) throw new Error(`HTTP ${mResp.status} (/data/manifest.json)`);
    manifest = await mResp.json();
    categoryBySlug = new Map((manifest.categories || []).map((c) => [c.slug, c]));
    buildNav();
    await renderRoute(initialNorm);
  } catch (err) {
    console.error("[app] Boot failed:", err);
    buildNav();
    renderError(err?.message || "Ошибка инициализации приложения", () => location.reload());
  }
}

window.__APP_DEBUG__ = {
  navigate,
  getRoute: () => currentRoute,
  openPalette,
  closePalette,
  getManifest: () => manifest,
};

boot();

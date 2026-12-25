import { uiSvg } from "./icons.js";

const EMOJI_RE = /[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{FE0E}\u{FE0F}\u{200D}\u{23E9}-\u{23FA}\u{25AA}-\u{25FE}\u{2195}\u{2B06}\u{2B07}]+/gu;

export const STORE_COLORS = {
  "Kaspi.kz": "#dc2626",
  "DNS-Shop.kz": "#2563eb",
};

export const STORE_FALLBACK_COLORS = ["#059669", "#7c3aed", "#d97706"];

const STORE_ORDER = ["Kaspi.kz", "DNS-Shop.kz"];

export function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

export function safeUrl(u) {
  const s = String(u || "").trim();
  return /^https?:\/\//i.test(s) ? s : "#";
}

export function csvCell(v) {
  let s = String(v == null ? "" : v);
  if (/^(?:[\t\r\n]|\s*[=+\-@|])/.test(s)) s = "'" + s;
  return `"${s.replace(/"/g, '""')}"`;
}

export function stripEmoji(s) {
  return String(s == null ? "" : s)
    .replace(EMOJI_RE, "")
    .replace(/\(\s+/g, "(")
    .replace(/\s+\)/g, ")")
    .replace(/\s{2,}/g, " ")
    .replace(/^\s*[·•]\s*/, "")
    .trim();
}

export function fmtInt(n) {
  if (n == null || n === "" || !Number.isFinite(Number(n))) return "—";
  return Math.round(Number(n)).toString().replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0");
}

export function fmtKzt(n) {
  if (n == null || n === "" || !Number.isFinite(Number(n))) return "—";
  return `${fmtInt(n)}\u00a0₸`;
}

export function fmtUsd(n) {
  if (n == null || n === "" || !Number.isFinite(Number(n))) return "—";
  const v = Number(n);
  return `$${Math.round(v).toString().replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0")}`;
}

export function storeColor(storeName, fallbackIdx = 0) {
  const raw = String(storeName || "Kaspi.kz").trim();
  const key = raw.toLowerCase();
  if (key === "kaspi.kz" || key.includes("kaspi")) return STORE_COLORS["Kaspi.kz"];
  if (key === "dns-shop.kz" || key.includes("dns")) return STORE_COLORS["DNS-Shop.kz"];
  let idx = Number.isInteger(fallbackIdx) ? fallbackIdx : 0;
  if (!fallbackIdx && raw) {
    let h = 0;
    for (let i = 0; i < key.length; i++) h = (h * 31 + key.charCodeAt(i)) >>> 0;
    idx = h;
  }
  return STORE_FALLBACK_COLORS[Math.abs(idx) % STORE_FALLBACK_COLORS.length];
}

export function getStoreMeta(storeName, fallbackIdx = 0) {
  const raw = String(storeName || "Kaspi.kz").trim() || "Kaspi.kz";
  const key = raw.toLowerCase();
  if (key === "kaspi.kz" || key.includes("kaspi")) {
    return { name: "Kaspi.kz", short: "Kaspi", color: STORE_COLORS["Kaspi.kz"], cls: "tag-kaspi" };
  }
  if (key === "dns-shop.kz" || key.includes("dns")) {
    return { name: "DNS-Shop.kz", short: "DNS", color: STORE_COLORS["DNS-Shop.kz"], cls: "tag-dns" };
  }
  return {
    name: stripEmoji(raw),
    short: stripEmoji(raw),
    color: storeColor(raw, fallbackIdx),
    cls: "tag-store-alt",
  };
}

export function sortStoreNames(names) {
  const list = [...new Set((names || []).filter(Boolean))];
  return list.sort((a, b) => {
    const ia = STORE_ORDER.indexOf(a);
    const ib = STORE_ORDER.indexOf(b);
    if (ia !== -1 && ib !== -1) return ia - ib;
    if (ia !== -1) return -1;
    if (ib !== -1) return 1;
    return String(a).localeCompare(String(b));
  });
}

export function discountPct(priceOrRow, maybeOldPrice) {
  let p;
  let op;
  if (priceOrRow && typeof priceOrRow === "object") {
    p = Number(priceOrRow.p);
    op = Number(priceOrRow.op);
  } else {
    p = Number(priceOrRow);
    op = Number(maybeOldPrice);
  }
  if (!Number.isFinite(p) || !Number.isFinite(op) || p <= 0 || op <= p) return 0;
  const pct = Math.round((1 - p / op) * 100);
  return pct >= 1 && pct < 100 ? pct : 0;
}

export function computeParetoFrontier(rows, xFn = (r) => r.p, yFn = (r) => r.idx) {
  if (!Array.isArray(rows) || !rows.length) return [];
  const valid = [];
  for (const r of rows) {
    const x = Number(xFn(r));
    const y = Number(yFn(r));
    if (Number.isFinite(x) && Number.isFinite(y)) {
      valid.push({ r, x, y });
    }
  }
  valid.sort((a, b) => (a.x - b.x) || (b.y - a.y));
  const out = [];
  let maxY = -Infinity;
  for (const it of valid) {
    if (it.y > maxY) {
      out.push(it.r);
      maxY = it.y;
    }
  }
  return out;
}

export function computeStoreParetos(rows, xFn = (r) => r.p, yFn = (r) => r.idx) {
  const combined = computeParetoFrontier(rows, xFn, yFn);
  const buckets = new Map();
  if (Array.isArray(rows)) {
    for (const r of rows) {
      const st = String(r?.st || "Kaspi.kz").trim() || "Kaspi.kz";
      if (!buckets.has(st)) buckets.set(st, []);
      buckets.get(st).push(r);
    }
  }
  const stores = sortStoreNames([...buckets.keys()]);
  const byStore = {};
  for (const st of stores) {
    byStore[st] = computeParetoFrontier(buckets.get(st), xFn, yFn);
  }
  return { combined, byStore, stores };
}

export function loadLS(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    if (raw == null) return fallback;
    const parsed = JSON.parse(raw);
    return parsed == null ? fallback : parsed;
  } catch {
    return fallback;
  }
}

export function saveLS(key, val) {
  try {
    localStorage.setItem(key, JSON.stringify(val));
  } catch {}
}

export function matchesPresetConstraints(d, preset) {
  if (!preset || !preset.constraints) return true;
  const cons = preset.constraints;
  if (cons.f1 !== undefined && d.f1 !== cons.f1) return false;
  if (cons.f1_in !== undefined && !cons.f1_in.includes(d.f1)) return false;
  if (cons.f2 !== undefined && d.f2 !== cons.f2) return false;
  if (cons.f3 !== undefined && d.f3 !== cons.f3) return false;
  if (cons.b1 !== undefined && Boolean(d.b1) !== Boolean(cons.b1)) return false;
  if (cons.b2 !== undefined && Boolean(d.b2) !== Boolean(cons.b2)) return false;
  if (cons.min_m1 !== undefined && Number(d.m1 || 0) < Number(cons.min_m1)) return false;
  if (cons.max_m1 !== undefined && Number(d.m1 || 0) > Number(cons.max_m1)) return false;
  if (cons.min_m2 !== undefined && Number(d.m2 || 0) < Number(cons.min_m2)) return false;
  if (cons.seg !== undefined && d.seg !== cons.seg) return false;
  if (cons.seg_in !== undefined && !cons.seg_in.includes(d.seg)) return false;
  return true;
}

export function initThemeFontControls(btnTheme, btnFont) {
  function sync() {
    const isDark = document.documentElement.dataset.theme === "dark";
    const font = document.documentElement.dataset.font === "inter" ? "inter" : "plex";
    const compact = window.innerWidth <= 540;
    if (btnTheme) {
      btnTheme.innerHTML = isDark ? uiSvg("sun", 14) : uiSvg("moon", 14);
      btnTheme.title = isDark ? "Светлая тема" : "Тёмная тема";
      btnTheme.setAttribute("aria-label", isDark ? "Включить светлую тему" : "Включить тёмную тему");
    }
    if (btnFont) {
      if (font === "inter") {
        btnFont.textContent = "Inter";
      } else {
        btnFont.textContent = compact ? "Plex" : "IBM Plex";
      }
      btnFont.title = font === "inter" ? "Шрифт: Inter (переключить на IBM Plex)" : "Шрифт: IBM Plex (переключить на Inter)";
    }
  }

  function dispatchChange() {
    window.dispatchEvent(new CustomEvent("kts:themechange", {
      detail: {
        theme: document.documentElement.dataset.theme,
        font: document.documentElement.dataset.font,
      },
    }));
  }

  function onThemeClick() {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("kts_theme", next); } catch {}
    sync();
    dispatchChange();
  }

  function onFontClick() {
    const next = document.documentElement.dataset.font === "inter" ? "plex" : "inter";
    document.documentElement.dataset.font = next;
    try { localStorage.setItem("kts_font", next); } catch {}
    sync();
    dispatchChange();
  }

  function onResize() {
    sync();
  }

  if (btnTheme) btnTheme.addEventListener("click", onThemeClick);
  if (btnFont) btnFont.addEventListener("click", onFontClick);
  window.addEventListener("resize", onResize, { passive: true });
  sync();

  return function cleanupThemeFontControls() {
    if (btnTheme) btnTheme.removeEventListener("click", onThemeClick);
    if (btnFont) btnFont.removeEventListener("click", onFontClick);
    window.removeEventListener("resize", onResize);
  };
}

let methWired = false;

function syncBodyModalLock() {
  if (!document.querySelector(".modal-wrap.open, .sheet-wrap.open")) {
    document.body.classList.remove("modal-open");
  }
}

export function closeMethodologyModal() {
  const modal = document.getElementById("methodologyModal");
  if (!modal) return;
  modal.classList.remove("open");
  syncBodyModalLock();
}

function wireMethodologyModalOnce() {
  if (methWired) return;
  const modal = document.getElementById("methodologyModal");
  if (!modal) return;
  methWired = true;

  const btnClose = document.getElementById("btnCloseMeth");
  if (btnClose) {
    btnClose.innerHTML = uiSvg("x", 14);
    btnClose.addEventListener("click", closeMethodologyModal);
  }
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeMethodologyModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && modal.classList.contains("open")) {
      if (document.getElementById("cmdPaletteModal")?.classList.contains("open")) return;
      if (document.getElementById("filterSheet")?.classList.contains("open")) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      closeMethodologyModal();
    }
  });
}

export function openMethodologyModal({
  title = "",
  methodology = {},
  scoreLabels = [],
  weights = [],
  trustWeight = 0,
  presetLabel = "",
} = {}) {
  const modal = document.getElementById("methodologyModal");
  const titleEl = document.getElementById("methTitle");
  const subEl = document.getElementById("methSub");
  const bodyEl = document.getElementById("methBody");
  if (!modal || !bodyEl) return;

  wireMethodologyModalOnce();

  const m = methodology || {};
  const crits = Array.isArray(m.criteria) ? m.criteria : [];
  const trPct = Math.max(0, Math.min(100, Math.round(Number(trustWeight || 0))));
  const rawW = Array.isArray(weights) && weights.length ? weights : crits.map(() => 1);
  const wSum = rawW.reduce((a, b) => a + Math.max(0, Number(b || 0)), 0) || 1;
  const hwFrac = (100 - trPct) / 100;

  const cleanTitle = stripEmoji(title);
  if (titleEl) {
    titleEl.textContent = cleanTitle
      ? `Как формируется индекс — ${cleanTitle}`
      : "Как формируется индекс (0–100)";
  }
  if (subEl) {
    subEl.textContent = m.subtitle || "Прозрачная формула на основе реальных характеристик";
  }

  const formulaStr = trPct > 0
    ? `Индекс = Σ (Балл_i × Вес_i) + Доверие × ${trPct}%`
    : "Индекс = Σ (Балл критерия_i × Вес_i)";

  const labels = Array.isArray(scoreLabels) && scoreLabels.length
    ? scoreLabels
    : crits.map((c, idx) => c.label || `Критерий ${idx + 1}`);

  let rowsHtml = labels.map((lbl, i) => {
    const c = crits[i] || {};
    const wp = Math.round((Math.max(0, Number(rawW[i] || 0)) / wSum) * hwFrac * 100);
    const wtCls = wp === 0 ? "zero" : (wp >= 18 ? "hi" : "");
    return `
      <div class="meth-row">
        <div class="meth-row-head">
          <div class="meth-row-title">
            <span>${i + 1}. ${esc(stripEmoji(lbl))}</span>
            ${c.specs ? `<span class="meth-specs">${esc(stripEmoji(c.specs))}</span>` : ""}
          </div>
          <span class="meth-wt ${wtCls}" data-meth-wt="${wp}">Вес сейчас: ${wp}%</span>
        </div>
        ${c.how ? `<div class="meth-how">${esc(stripEmoji(c.how))}</div>` : ""}
        ${c.anchors ? `<div class="meth-anchors"><strong>Опорные точки 0–100:</strong> ${esc(stripEmoji(c.anchors))}</div>` : ""}
      </div>`;
  }).join("");

  if (trPct > 0) {
    rowsHtml += `
      <div class="meth-row trust">
        <div class="meth-row-head">
          <div class="meth-row-title">
            <span>${labels.length + 1}. Доверие / Отзывы (ползунок в «Весах»)</span>
            <span class="meth-specs">Рейтинг + число отзывов + эшелон бренда − штрафы аудита</span>
          </div>
          <span class="meth-wt trust" data-meth-wt="${trPct}">Вес сейчас: ${trPct}%</span>
        </div>
        <div class="meth-how">Байесовское сглаживание рейтинга по числу отзывов + репутация бренда, минус штрафы за сработавшие флаги очистки данных.</div>
        <div class="meth-anchors"><strong>Опорные точки 0–100:</strong> Скам/опасно ≤ 20 · Без отзывов ≈ 55–68 · Много хороших отзывов + бренд = 88–100</div>
      </div>`;
  }

  const hasWeightsPanel = Boolean(document.getElementById("weightsPanel"));
  const hasAuditBtn = Boolean(document.getElementById("btnAudit"));
  const actionsHtml = (hasWeightsPanel || hasAuditBtn) ? `
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:4px;">
      ${hasWeightsPanel ? `<button type="button" class="btn-sm" id="btnMethToWeights">${uiSvg("sliders", 14)} Настроить веса</button>` : ""}
      ${hasAuditBtn ? `<button type="button" class="btn-sm" id="btnMethToAudit">${uiSvg("shield", 14)} Открыть аудит</button>` : ""}
    </div>` : "";

  const formulaHtml = `
    <div class="meth-formula">
      <div class="meth-formula-top">
        <span class="meth-code">${esc(formulaStr)}</span>
        ${presetLabel ? `<span class="tag tag-blue">Пресет: ${esc(stripEmoji(presetLabel))}</span>` : ""}
        <span class="tag tag-green">${uiSvg("check", 12)} Цена не входит в индекс</span>
      </div>
      <div class="meth-summary">${esc(stripEmoji(m.summary || "Взвешенная сумма 8 независимых критериев качества (0–100). Цена вынесена на ось X карты Парето."))}</div>
    </div>`;

  const footHtml = `
    <div class="meth-foot">
      ${m.sources ? `<div><strong>Источники данных:</strong> ${esc(stripEmoji(m.sources))}</div>` : ""}
      ${m.anti_fake ? `<div><strong>Защита от маркетинговых искажений:</strong> ${esc(stripEmoji(m.anti_fake))}</div>` : ""}
      ${actionsHtml}
    </div>`;

  bodyEl.innerHTML = `${formulaHtml}<div class="meth-list">${rowsHtml}</div>${footHtml}`;

  const toW = bodyEl.querySelector("#btnMethToWeights");
  if (toW) {
    toW.addEventListener("click", () => {
      closeMethodologyModal();
      const drawer = document.getElementById("inspectorDrawer") || document.getElementById("insDrawer");
      const bd = document.getElementById("drawerBackdrop");
      // Proper close path: category view listens and clears activeId / selected row / backdrop
      document.dispatchEvent(new CustomEvent("kts:close-inspector"));
      if (drawer) drawer.classList.remove("open");
      if (bd) bd.classList.remove("open");
      document.querySelectorAll("tr.selected-row").forEach((r) => r.classList.remove("selected-row"));
      const p = document.getElementById("weightsPanel");
      if (p) {
        p.classList.add("open");
        const bw = document.getElementById("btnWeights");
        if (bw) bw.classList.add("accent-active");
        p.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
  }

  const toA = bodyEl.querySelector("#btnMethToAudit");
  if (toA) {
    toA.addEventListener("click", () => {
      closeMethodologyModal();
      const ba = document.getElementById("btnAudit");
      if (ba) ba.click();
    });
  }

  modal.classList.add("open");
  document.body.classList.add("modal-open");
}

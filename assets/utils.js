import { uiSvg } from "./icons.js?v=5e7ce6ca46";

const EMOJI_RE = /[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{FE0E}\u{FE0F}\u{200D}\u{23E9}-\u{23FA}\u{25AA}-\u{25FE}\u{2195}\u{2B06}\u{2B07}]+/gu;

export const STORE_COLORS = {
  "Kaspi.kz": "#dc2626",
  "DNS-Shop.kz": "#2563eb",
  "Technodom.kz": "#d97706",
  "Shop.kz": "#059669",
  "Sulpak.kz": "#7c3aed",
};

export const STORE_FALLBACK_COLORS = ["#0891b2", "#db2777", "#65a30d", "#ea580c"];

const STORE_ORDER = ["Kaspi.kz", "DNS-Shop.kz", "Technodom.kz", "Shop.kz", "Sulpak.kz"];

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
  if (key.includes("technodom")) return STORE_COLORS["Technodom.kz"];
  if (key.includes("shop.kz")) return STORE_COLORS["Shop.kz"];
  if (key.includes("sulpak")) return STORE_COLORS["Sulpak.kz"];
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
  if (key.includes("technodom")) {
    return { name: "Technodom.kz", short: "Technodom", color: STORE_COLORS["Technodom.kz"], cls: "tag-technodom" };
  }
  if (key.includes("shop.kz")) {
    return { name: "Shop.kz", short: "Shop.kz", color: STORE_COLORS["Shop.kz"], cls: "tag-shopkz" };
  }
  if (key.includes("sulpak")) {
    return { name: "Sulpak.kz", short: "Sulpak", color: STORE_COLORS["Sulpak.kz"], cls: "tag-sulpak" };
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

function percentile(sortedVals, q) {
  const n = sortedVals.length;
  if (!n) return 0;
  const pos = (n - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.min(n - 1, lo + 1);
  return sortedVals[lo] + (sortedVals[hi] - sortedVals[lo]) * (pos - lo);
}

// Sweet Spot on the Pareto frontier. MUST mirror compute_sweet_spot() in build_studio.py exactly.
export function computeSweetSpot(pareto, cleanAll) {
  if (!Array.isArray(pareto) || !pareto.length) return null;
  if (pareto.length === 1) return pareto[0];
  let pool = pareto.filter((d) => d.cf === "high");
  if (!pool.length) pool = pareto.filter((d) => d.cf !== "low");
  if (!pool.length) pool = pareto.slice();
  const ref = Array.isArray(cleanAll) && cleanAll.length >= 4 ? cleanAll : pareto;
  const asc = (a, b) => a - b;
  const idxSorted = ref.map((d) => Number(d.idx)).sort(asc);
  const lpSorted = ref.map((d) => Math.log10(Math.max(10, d.p))).sort(asc);
  const pSorted = ref.map((d) => Number(d.p)).sort(asc);
  const iLo = percentile(idxSorted, 0.05);
  const iHi = percentile(idxSorted, 0.95);
  const pLo = percentile(lpSorted, 0.05);
  const pHi = percentile(lpSorted, 0.95);
  const iSpan = iHi - iLo > 1e-9 ? iHi - iLo : 1;
  const pSpan = pHi - pLo > 1e-9 ? pHi - pLo : 1;
  const p85 = percentile(pSorted, 0.85);
  let maxParetoP = -Infinity;
  for (const d of pareto) if (d.p > maxParetoP) maxParetoP = d.p;
  let best = null;
  let bestKey = null;
  for (const d of pool) {
    const lp = Math.log10(Math.max(10, d.p));
    const normI = Math.min(1.15, Math.max(0, (d.idx - iLo) / iSpan));
    const normP = Math.min(1.15, Math.max(0, (lp - pLo) / pSpan));
    let knee = normI - 0.85 * normP;
    if (pareto.length >= 4 && d.p === maxParetoP && d.p > p85) knee -= 0.12;
    // higher knee, then cf high, lower price, higher idx, then id (deterministic)
    const key = [Math.floor(knee * 1e9 + 0.5), d.cf === "high" ? 1 : 0, -d.p, d.idx];
    let better = false;
    if (!bestKey) better = true;
    else {
      for (let i = 0; i < 4; i++) {
        if (key[i] !== bestKey[i]) { better = key[i] > bestKey[i]; break; }
        if (i === 3 && String(d.id) < String(best.id)) better = true;
      }
    }
    if (better) { best = d; bestKey = key; }
  }
  return best;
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

export function initThemeFontControls(btnTheme) {
  document.documentElement.dataset.font = "plex";

  function sync() {
    const isDark = document.documentElement.dataset.theme === "dark";
    document.documentElement.dataset.font = "plex";
    if (btnTheme) {
      btnTheme.innerHTML = isDark ? uiSvg("sun", 14) : uiSvg("moon", 14);
      btnTheme.title = isDark ? "Светлая тема" : "Тёмная тема";
      btnTheme.setAttribute("aria-label", isDark ? "Включить светлую тему" : "Включить тёмную тему");
    }
  }

  function dispatchChange() {
    window.dispatchEvent(new CustomEvent("kts:themechange", {
      detail: {
        theme: document.documentElement.dataset.theme,
        font: "plex",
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

  if (btnTheme) btnTheme.addEventListener("click", onThemeClick);
  sync();

  return function cleanupThemeFontControls() {
    if (btnTheme) btnTheme.removeEventListener("click", onThemeClick);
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
  liveExample = null,
  anchorModels = [],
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
      ${hasWeightsPanel ? `<button type="button" class="btn-sm" id="btnMethToWeights">${uiSvg("sliders", 14)} Режим гика (веса)</button>` : ""}
      ${hasAuditBtn ? `<button type="button" class="btn-sm" id="btnMethToAudit">${uiSvg("shield", 14)} Аудит данных</button>` : ""}
    </div>` : "";

  const liveExHtml = (liveExample && liveExample.winner && liveExample.dominated) ? (() => {
    const w = liveExample.winner;
    const dm = liveExample.dominated;
    const diffP = Math.max(0, Math.round(Number(dm.p) - Number(w.p)));
    const diffI = Math.max(0, Number(w.idx) - Number(dm.idx));
    return `
      <div class="meth-proof">
        <div class="meth-proof-head">
          <strong>Принцип Парето на живом примере из этой категории</strong>
          <span>Модель справа дороже на ${esc(fmtKzt(diffP))}, но слабее на ${diffI.toFixed(1)} б. — её нет смысла рассматривать.</span>
        </div>
        <div class="meth-pair">
          <div class="meth-ex-card is-win">
            <span class="tag tag-green">${uiSvg("check", 12)} На линии Парето</span>
            <div class="meth-ex-title">${esc(stripEmoji(w.n || ""))}</div>
            <div class="meth-ex-metrics mono">
              <strong>${esc(fmtKzt(w.p))}</strong>
              <span>Индекс ${Number(w.idx || 0).toFixed(1)} / 100</span>
            </div>
            ${w.meta ? `<div class="meth-ex-meta">${esc(stripEmoji(w.meta))}</div>` : ""}
          </div>
          <div class="meth-ex-card is-lose">
            <span class="tag tag-warn">Переплата · отсечена</span>
            <div class="meth-ex-title">${esc(stripEmoji(dm.n || ""))}</div>
            <div class="meth-ex-metrics mono">
              <strong>${esc(fmtKzt(dm.p))}</strong>
              <span>Индекс ${Number(dm.idx || 0).toFixed(1)} / 100</span>
            </div>
            ${dm.meta ? `<div class="meth-ex-meta">${esc(stripEmoji(dm.meta))}</div>` : ""}
          </div>
        </div>
      </div>`;
  })() : "";

  const anchorsHtml = (Array.isArray(anchorModels) && anchorModels.length >= 2) ? `
    <div class="meth-anchors-live">
      <div class="meth-proof-head">
        <strong>Шкала 0–100 на реальных моделях</strong>
        <span>Сверьте порядок со своим опытом — так легче проверить, что оценка адекватна.</span>
      </div>
      <div class="meth-anchor-list">
        ${anchorModels.map((am) => `
          <div class="meth-anchor-item">
            <span class="meth-anchor-idx mono">${Number(am.idx || 0).toFixed(1)}</span>
            <div class="meth-anchor-info">
              <div class="meth-anchor-name">${esc(stripEmoji(am.n || ""))}</div>
              <div class="meth-anchor-sub">${esc(stripEmoji(am.role || ""))} · ${esc(fmtKzt(am.p))}${am.meta ? ` · ${esc(stripEmoji(am.meta))}` : ""}</div>
            </div>
          </div>`).join("")}
      </div>
    </div>` : "";

  const formulaHtml = `
    <div class="meth-formula">
      <div class="meth-formula-top">
        <span class="meth-code">${esc(formulaStr)}</span>
        ${presetLabel ? `<span class="tag tag-blue">Профиль: ${esc(stripEmoji(presetLabel))}</span>` : ""}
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

  bodyEl.innerHTML = `${liveExHtml}${anchorsHtml}${formulaHtml}<div class="meth-list">${rowsHtml}</div>${footHtml}`;

  const toW = bodyEl.querySelector("#btnMethToWeights");
  if (toW) {
    toW.addEventListener("click", () => {
      closeMethodologyModal();
      const drawer = document.getElementById("inspectorDrawer") || document.getElementById("insDrawer");
      const bd = document.getElementById("drawerBackdrop");
      document.dispatchEvent(new CustomEvent("kts:close-inspector"));
      if (drawer) drawer.classList.remove("open");
      if (bd) bd.classList.remove("open");
      document.querySelectorAll("tr.selected-row").forEach((r) => r.classList.remove("selected-row"));
      const gp = document.getElementById("geekPanel");
      const bg = document.getElementById("btnGeekMode");
      if (gp) {
        gp.hidden = false;
        gp.classList.add("open");
      }
      if (bg) {
        bg.setAttribute("aria-expanded", "true");
        bg.classList.add("accent-active");
      }
      const p = document.getElementById("weightsPanel");
      if (p) {
        p.classList.add("open");
        p.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
  }

  const toA = bodyEl.querySelector("#btnMethToAudit");
  if (toA) {
    toA.addEventListener("click", () => {
      closeMethodologyModal();
      const gp = document.getElementById("geekPanel");
      const bg = document.getElementById("btnGeekMode");
      if (gp) {
        gp.hidden = false;
        gp.classList.add("open");
      }
      if (bg) {
        bg.setAttribute("aria-expanded", "true");
        bg.classList.add("accent-active");
      }
      const ba = document.getElementById("btnAudit");
      if (ba) ba.click();
    });
  }

  modal.classList.add("open");
  document.body.classList.add("modal-open");
}

function medianOf(nums) {
  if (!nums.length) return 0;
  const s = [...nums].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

/**
 * Translate an opaque 0-100 index into plain-language buyer verdicts:
 * percentile rank ("Топ-6%"), price vs peer median ("на 18% дешевле аналогов"),
 * and concrete pros (+) / cons (-).
 */
export function computePeerVerdict(item, peers, scoreLabels = []) {
  if (!item || !Array.isArray(peers) || !peers.length) {
    return { rank: 1, total: 1, topPct: 1, badgeLabel: "Топ-1%", vsMedPct: 0, pros: [], cons: [] };
  }
  const total = peers.length;
  let betterCount = 0;
  for (const x of peers) {
    if ((Number(x.idx) || 0) > (Number(item.idx) || 0)) betterCount++;
  }
  const rank = betterCount + 1;
  const topPct = Math.max(1, Math.min(100, Math.round((rank / total) * 100)));
  const tier = topPct <= 25 ? "top" : (topPct <= 55 ? "mid" : "low");
  const badgeLabel = topPct <= 25 ? `Топ-${topPct}%` : (topPct <= 55 ? `Лучше ${100 - topPct}%` : `Нижний сегмент`);

  const sameSeg = peers.filter((x) => x.seg === item.seg && x.id !== item.id && x.p > 0);
  const pool = sameSeg.length >= 5 ? sameSeg : peers.filter((x) => x.id !== item.id && x.p > 0);
  const nearQual = pool.filter((x) => (Number(x.idx) || 0) >= (Number(item.idx) || 0) - 4 && (Number(x.idx) || 0) <= (Number(item.idx) || 0) + 6);
  const medBase = nearQual.length >= 4 ? nearQual : (pool.length >= 4 ? pool : []);
  let vsMedPct = 0;
  if (medBase.length >= 4 && item.p > 0) {
    const medP = medianOf(medBase.map((x) => Number(x.p)));
    if (medP > 0) {
      const diffPct = Math.round(((item.p - medP) / medP) * 100);
      if (Math.abs(diffPct) >= 6 && Math.abs(diffPct) <= 80) vsMedPct = diffPct;
    }
  }

  const s = Array.isArray(item.s) ? item.s : [];
  const labelPairs = scoreLabels.map((lbl, i) => ({
    label: stripEmoji(lbl || "").replace(/\s*\([^)]*\)/g, "").trim(),
    val: Number(s[i]) || 0,
    i,
  })).filter((x) => x.label);

  const pros = labelPairs
    .filter((x) => x.val >= 72)
    .sort((a, b) => b.val - a.val)
    .slice(0, 3)
    .map((x) => x.label);

  const cons = [];
  if (medBase.length >= 4) {
    const weakCands = labelPairs
      .filter((x) => x.val <= 50)
      .map((x) => {
        const medS = medianOf(medBase.map((p) => Number((p.s || [])[x.i]) || 0));
        return { ...x, gap: medS - x.val };
      })
      .filter((x) => x.gap >= 12)
      .sort((a, b) => b.gap - a.gap);
    for (const w of weakCands.slice(0, 2)) cons.push(w.label);
  } else {
    const weak = labelPairs.filter((x) => x.val <= 42).sort((a, b) => a.val - b.val);
    for (const w of weak.slice(0, 1)) cons.push(w.label);
  }

  return { rank, total, topPct, tier, badgeLabel, vsMedPct, pros, cons };
}

const RADAR_COLORS = ["#60a5fa", "#4cc38a", "#f87171", "#e5a93c"];

/**
 * Pure inline SVG 8-axis Radar / Spider chart for comparing 2-4 models.
 */
export function renderRadarSvg(items, scoreLabels = []) {
  if (!Array.isArray(items) || items.length < 2) return "";
  const axes = (scoreLabels || []).slice(0, 8).map((l) =>
    stripEmoji(l || "").replace(/\s*\([^)]*\)/g, "").trim()
  );
  const n = axes.length;
  if (n < 3) return "";
  const W = 540;
  const H = 310;
  const cx = W / 2;
  const cy = H / 2 + 4;
  const R = 104;

  const pt = (idx, frac) => {
    const ang = -Math.PI / 2 + (Math.PI * 2 * idx) / n;
    return [cx + Math.cos(ang) * R * frac, cy + Math.sin(ang) * R * frac];
  };

  let grid = "";
  for (const frac of [0.25, 0.5, 0.75, 1]) {
    const poly = axes.map((_, i) => pt(i, frac).map((v) => v.toFixed(1)).join(",")).join(" ");
    grid += `<polygon points="${poly}" fill="none" stroke="var(--chart-grid)" stroke-width="1"/>`;
  }
  let spokes = "";
  let labels = "";
  axes.forEach((lbl, i) => {
    const [ex, ey] = pt(i, 1);
    const [lx, ly] = pt(i, 1.24);
    const shortLbl = lbl.length > 16 ? lbl.slice(0, 15) + "…" : lbl;
    const anchor = lx < cx - 18 ? "end" : (lx > cx + 18 ? "start" : "middle");
    spokes += `<line x1="${cx}" y1="${cy}" x2="${ex.toFixed(1)}" y2="${ey.toFixed(1)}" stroke="var(--chart-grid)" stroke-width="1"/>`;
    labels += `<text x="${lx.toFixed(1)}" y="${(ly + 4).toFixed(1)}" text-anchor="${anchor}" fill="var(--text-2)" font-size="11" font-weight="500">${esc(shortLbl)}</text>`;
  });

  const polys = items.slice(0, 4).map((d, di) => {
    const col = RADAR_COLORS[di % RADAR_COLORS.length];
    const pts = axes.map((_, i) => {
      const v = Math.max(0.05, Math.min(1, (Number((d.s || [])[i]) || 0) / 100));
      return pt(i, v).map((z) => z.toFixed(1)).join(",");
    }).join(" ");
    const dots = axes.map((_, i) => {
      const v = Math.max(0.05, Math.min(1, (Number((d.s || [])[i]) || 0) / 100));
      const [dx, dy] = pt(i, v);
      return `<circle cx="${dx.toFixed(1)}" cy="${dy.toFixed(1)}" r="3" fill="${col}"/>`;
    }).join("");
    return `<polygon points="${pts}" fill="${col}" fill-opacity="0.14" stroke="${col}" stroke-width="2"/>${dots}`;
  }).join("");

  const legend = items.slice(0, 4).map((d, di) => {
    const col = RADAR_COLORS[di % RADAR_COLORS.length];
    const nm = stripEmoji(d.n || "").slice(0, 32);
    return `<span class="radar-leg-item"><span class="sdot" style="background:${col};"></span>${esc(nm)}</span>`;
  }).join("");

  return `
    <div class="radar-card">
      <svg class="radar-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Сравнение моделей по 8 критериям">
        ${grid}${spokes}${polys}${labels}
      </svg>
      <div class="radar-legend">${legend}</div>
    </div>`;
}

/**
 * Compute per-scenario rankings (1..N) for the top `maxModels` candidates
 * to feed the Bump Chart ("По сценариям").
 */
export function computeMultiScenarioRanks(candidates, presets = [], maxModels = 8) {
  if (!Array.isArray(candidates) || !candidates.length || !Array.isArray(presets) || presets.length < 2) {
    return { models: [], scenarios: [] };
  }
  const top = candidates.slice(0, Math.max(2, Math.min(maxModels, candidates.length)));
  const scenarios = presets.map((p) => {
    const rawW = Array.isArray(p.w) && p.w.length ? p.w : [12.5, 12.5, 12.5, 12.5, 12.5, 12.5, 12.5, 12.5];
    const wSum = rawW.reduce((a, b) => a + Math.max(0, Number(b) || 0), 0) || 1;
    const scored = top.map((m, idx) => {
      const s = Array.isArray(m.s) ? m.s : [];
      let total = 0;
      for (let i = 0; i < rawW.length; i++) total += (Number(s[i]) || 0) * (Math.max(0, Number(rawW[i]) || 0) / wSum);
      return { id: m.id, idx, score: total, p: m.p };
    });
    scored.sort((a, b) => b.score - a.score || a.p - b.p);
    const rankById = {};
    scored.forEach((entry, rIdx) => { rankById[entry.id] = rIdx + 1; });
    return { id: p.id, label: stripEmoji(p.label || p.id), rankById };
  });
  return { models: top, scenarios };
}

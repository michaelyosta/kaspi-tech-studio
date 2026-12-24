import html
import json
import math
import re
from collections import Counter
from pathlib import Path
import pandas as pd

from analyzers.common import classify_audit_counts, compute_spec_confidence, get_dataset_freshness
from analyzers.methodology import get_methodology

DATA_DIR = Path("data")
STUDIO_DIR = Path("studio")

_EMOJI_RE = re.compile(
    r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\u2B50\u2B55\u23E9-\u23FA\u25AA-\u25FE\u2195\u2B06\u2B07]+"
)


def strip_emoji(s: str) -> str:
    """Remove decorative emojis and variation selectors while preserving technical symbols."""
    t = _EMOJI_RE.sub("", str(s or ""))
    t = re.sub(r"\(\s+", "(", t)
    t = re.sub(r"\s+\)", ")", t)
    t = re.sub(r"\s{2,}", " ", t)
    return re.sub(r"^\s*[·•]\s*", "", t).strip()


def safe_json_for_script(obj) -> str:
    """Serialize JSON safely for inline <script> embedding (blocks </script>, <!--, and JS line separators)."""
    s = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return (
        s.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def safe_http_url(url: str | None) -> str:
    s = str(url or "").strip()
    return s if re.match(r"^https?://", s, re.I) else "#"


def render_template_single_pass(template: str, replacements: dict[str, str]) -> str:
    """Single-pass placeholder substitution so earlier payload text can never trigger later placeholders."""
    pat = re.compile("|".join(re.escape(k) for k in replacements))
    return pat.sub(lambda m: replacements[m.group(0)], template)


SVG_PATHS = {
    "index": '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20h14V9.5"/>',
    "global_monitors": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18"/><path d="M12 3a14 14 0 0 0 0 18"/>',
    "monitors": '<rect x="2" y="4" width="20" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>',
    "cpus": '<rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
    "gpus": '<rect x="2" y="6" width="20" height="11" rx="2"/><circle cx="8" cy="11.5" r="2.2"/><circle cx="15.5" cy="11.5" r="2.2"/><path d="M6 17v3M10 17v3"/>',
    "motherboards": '<rect x="3" y="3" width="18" height="18" rx="2"/><rect x="7" y="7" width="5" height="5" rx="1"/><path d="M16 7v4M16 14v3M7 16h5"/>',
    "ram": '<rect x="2" y="7" width="20" height="9" rx="1.5"/><path d="M6 10.5v2M10 10.5v2M14 10.5v2M18 10.5v2M6 16v2.5M12 16v2.5M18 16v2.5"/>',
    "ssds": '<rect x="3" y="7" width="18" height="10" rx="2"/><path d="M7 11h4M7 13.5h2M16 10.5v3"/>',
    "hdds": '<rect x="4" y="3" width="16" height="18" rx="2"/><circle cx="12" cy="10" r="4"/><circle cx="12" cy="10" r="1"/><path d="M8 17h8"/>',
    "psu": '<path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/>',
    "coolers": '<circle cx="12" cy="12" r="2"/><path d="M12 10V4a3 3 0 0 1 3 3c0 2-1.5 3-3 3ZM14 12h6a3 3 0 0 1-3 3c-2 0-3-1.5-3-3ZM12 14v6a3 3 0 0 1-3-3c0-2 1.5-3 3-3ZM10 12H4a3 3 0 0 1 3-3c2 0 3 1.5 3 3Z"/>',
    "cases": '<rect x="6" y="2" width="12" height="20" rx="2"/><path d="M10 6h4"/><circle cx="12" cy="15" r="2.5"/>',
    "mice": '<rect x="6" y="3" width="12" height="18" rx="6"/><path d="M12 7v4"/>',
    "keyboards": '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
    "headphones": '<path d="M4 14v-2a8 8 0 0 1 16 0v2"/><rect x="3" y="13" width="4" height="7" rx="1.5"/><rect x="17" y="13" width="4" height="7" rx="1.5"/>',
    "controllers": '<path d="M6 11h4M8 9v4M15 11h.01M18 11h.01"/><path d="M17.3 5H6.7a4 4 0 0 0-3.9 3.2L2 14a3.5 3.5 0 0 0 6.2 2.4L10 14h4l1.8 2.4A3.5 3.5 0 0 0 22 14l-.8-5.8A4 4 0 0 0 17.3 5Z"/>',
    "smartphones": '<rect x="6" y="2" width="12" height="20" rx="2"/><path d="M11 18h2"/>',
    "tablets": '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M11 18h2"/>',
    "meat_grinders": '<path d="M5 3h10l-1.5 5H6.5L5 3Z"/><rect x="5" y="8" width="12" height="10" rx="2"/><path d="M17 10.5h3v5h-3M8 21h6"/>',
    "sliders": '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
    "book": '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2V5Z"/><path d="M8 7h7M8 11h5M4 19a2 2 0 0 1 2-2h13"/>',
    "star": '<path d="m12 3 2.7 5.5 6.1.9-4.4 4.3 1 6-5.4-2.8-5.4 2.8 1-6-4.4-4.3 6.1-.9L12 3Z"/>',
    "shield": '<path d="M12 3 5 6v6c0 4.5 3 7.8 7 9 4-1.2 7-4.5 7-9V6l-7-3Z"/><path d="m9 12 2 2 4-4"/>',
    "scale": '<path d="M12 3v18M5 21h14M5 7h14M5 7l-3 7h6l-3-7ZM19 7l-3 7h6l-3-7Z"/>',
    "download": '<path d="M12 3v12m0 0-4-4m4 4 4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/>',
    "x": '<path d="m6 6 12 12M18 6 6 18"/>',
    "rotate": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2m-7.1-17.1 1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4m11.4-11.4 1.4-1.4"/>',
    "moon": '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z"/>',
    "lock": '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    "check": '<path d="m5 12 5 5 9-9"/>',
    "alert": '<path d="m12 3 9 16H3l9-16Z"/><path d="M12 9v4M12 16h.01"/>',
}


def ui_svg(name: str, size: int = 16, cls: str = "") -> str:
    body = SVG_PATHS.get(name, SVG_PATHS["monitors"])
    c = f' class="{cls}"' if cls else ""
    return (
        f'<svg{c} width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" '
        f'aria-hidden="true">{body}</svg>'
    )


def nav_svg(slug: str, size: int = 16) -> str:
    return ui_svg(slug, size)


STUDIO_NAV = [
    {"slug": "index",           "label": "Хаб",          "icon": "index",           "file": "index.html"},
    {"slug": "global_monitors", "label": "Все мониторы", "icon": "global_monitors", "file": "global_monitors.html"},
    {"slug": "monitors",        "label": "Мониторы",     "icon": "monitors",        "file": "monitors.html"},
    {"slug": "cpus",            "label": "CPU",          "icon": "cpus",            "file": "cpus.html"},
    {"slug": "gpus",            "label": "GPU",          "icon": "gpus",            "file": "gpus.html"},
    {"slug": "motherboards",    "label": "Платы",        "icon": "motherboards",    "file": "motherboards.html"},
    {"slug": "ram",             "label": "ОЗУ",          "icon": "ram",             "file": "ram.html"},
    {"slug": "ssds",            "label": "SSD",          "icon": "ssds",            "file": "ssds.html"},
    {"slug": "hdds",            "label": "HDD",          "icon": "hdds",            "file": "hdds.html"},
    {"slug": "psu",             "label": "БП",           "icon": "psu",             "file": "psu.html"},
    {"slug": "coolers",         "label": "Кулеры",       "icon": "coolers",         "file": "coolers.html"},
    {"slug": "cases",           "label": "Корпуса",      "icon": "cases",           "file": "cases.html"},
    {"slug": "mice",            "label": "Мышки",        "icon": "mice",            "file": "mice.html"},
    {"slug": "keyboards",       "label": "Клавы",        "icon": "keyboards",       "file": "keyboards.html"},
    {"slug": "headphones",      "label": "Наушники",     "icon": "headphones",      "file": "headphones.html"},
    {"slug": "controllers",     "label": "Геймпады",     "icon": "controllers",     "file": "controllers.html"},
    {"slug": "smartphones",     "label": "Смартфоны",    "icon": "smartphones",     "file": "smartphones.html"},
    {"slug": "tablets",         "label": "Планшеты",     "icon": "tablets",         "file": "tablets.html"},
    {"slug": "meat_grinders",   "label": "Мясорубки",    "icon": "meat_grinders",   "file": "meat_grinders.html"},
]

CATEGORY_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="ru" data-theme="light" data-font="plex">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<meta name="theme-color" content="#fafafa" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#141416" media="(prefers-color-scheme: dark)">
<title>__PAGE_TITLE__ — Kaspi Tech Studio</title>
<script>
(function(){
  try {
    var t = localStorage.getItem("kts_theme");
    if (t !== "light" && t !== "dark") {
      t = (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) ? "dark" : "light";
    }
    var f = localStorage.getItem("kts_font");
    if (f !== "plex" && f !== "inter") f = "plex";
    document.documentElement.dataset.theme = t;
    document.documentElement.dataset.font = f;
  } catch (e) {
    document.documentElement.dataset.theme = "light";
    document.documentElement.dataset.font = "plex";
  }
})();
</script>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap" />
<style>
  :root, [data-font="plex"] {
    --font-sans: "IBM Plex Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    --font-mono: "IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  [data-font="inter"] {
    --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  :root, [data-theme="light"] {
    --bg: #fafafa;
    --card: #ffffff;
    --card-soft: #f4f4f5;
    --raised: #f4f4f5;
    --border: rgba(23,23,23,0.08);
    --border-strong: rgba(23,23,23,0.16);
    --text: #171717;
    --text-2: #525252;
    --muted: #737373;
    --accent: #1d4ed8;
    --accent-ink: #1e40af;
    --accent-soft: rgba(29,78,216,0.08);
    --accent-border: rgba(29,78,216,0.24);
    --btn-on-accent: #ffffff;
    --pareto: #dc2626;
    --pareto-soft: rgba(220,38,38,0.08);
    --pareto-border: rgba(220,38,38,0.24);
    --gold: #b45309;
    --gold-soft: rgba(180,83,9,0.08);
    --gold-border: rgba(180,83,9,0.24);
    --green: #16a34a;
    --green-soft: rgba(22,163,74,0.08);
    --green-border: rgba(22,163,74,0.24);
    --dns: #c2410c;
    --dns-soft: rgba(234,88,12,0.08);
    --dns-border: rgba(234,88,12,0.24);
    --nav-bg: #ffffff;
    --nav-fg: #525252;
    --nav-border: rgba(23,23,23,0.08);
    --header-bg: rgba(250,250,250,0.92);
    --tooltip-bg: rgba(20,20,21,0.96);
    --tooltip-fg: #f4f4f5;
    --tooltip-muted: #a1a1a6;
    --tooltip-border: rgba(255,255,255,0.12);
    --tray-bg: #171717;
    --tray-fg: #f4f4f5;
    --tray-muted: #a1a1a6;
    --tray-chip: rgba(255,255,255,0.10);
    --tray-border: rgba(255,255,255,0.12);
    --overlay: rgba(20,20,21,0.38);
    --chart-grid: rgba(23,23,23,0.08);
    --chart-axis: #737373;
    --chart-label-bg: rgba(255,255,255,0.94);
    --chart-label-fg: #171717;
    --shadow-sm: 0 1px 2px rgba(0,0,0,0.05);
    --shadow-md: 0 8px 24px rgba(0,0,0,0.06);
    --shadow-lg: 0 16px 40px rgba(0,0,0,0.12);
    --ease: cubic-bezier(0.22, 1, 0.36, 1);
  }
  [data-theme="dark"] {
    --bg: #141415;
    --card: #1c1c1e;
    --card-soft: #242427;
    --raised: #242427;
    --border: rgba(244,244,245,0.08);
    --border-strong: rgba(244,244,245,0.16);
    --text: #f4f4f5;
    --text-2: #a1a1a6;
    --muted: #85858b;
    --accent: #60a5fa;
    --accent-ink: #93c5fd;
    --accent-soft: rgba(96,165,250,0.14);
    --accent-border: rgba(96,165,250,0.30);
    --btn-on-accent: #141415;
    --pareto: #f87171;
    --pareto-soft: rgba(248,113,113,0.14);
    --pareto-border: rgba(248,113,113,0.30);
    --gold: #e5a93c;
    --gold-soft: rgba(229,169,60,0.14);
    --gold-border: rgba(229,169,60,0.30);
    --green: #4cc38a;
    --green-soft: rgba(76,195,138,0.14);
    --green-border: rgba(76,195,138,0.30);
    --dns: #fb923c;
    --dns-soft: rgba(251,146,60,0.14);
    --dns-border: rgba(251,146,60,0.30);
    --nav-bg: #18181a;
    --nav-fg: #a1a1a6;
    --nav-border: rgba(244,244,245,0.08);
    --header-bg: rgba(20,20,21,0.92);
    --tooltip-bg: rgba(28,28,30,0.98);
    --tooltip-fg: #f4f4f5;
    --tooltip-muted: #a1a1a6;
    --tooltip-border: rgba(244,244,245,0.14);
    --tray-bg: #242427;
    --tray-fg: #f4f4f5;
    --tray-muted: #a1a1a6;
    --tray-chip: rgba(244,244,245,0.10);
    --tray-border: rgba(244,244,245,0.14);
    --overlay: rgba(0,0,0,0.62);
    --chart-grid: rgba(244,244,245,0.08);
    --chart-axis: #85858b;
    --chart-label-bg: rgba(28,28,30,0.94);
    --chart-label-fg: #f4f4f5;
    --shadow-sm: none;
    --shadow-md: 0 8px 24px rgba(0,0,0,0.35);
    --shadow-lg: 0 20px 48px rgba(0,0,0,0.55);
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { overflow-x: hidden; }
  body {
    font-family: var(--font-sans);
    background: var(--bg);
    color: var(--text);
    font-size: 13px;
    line-height: 1.45;
    -webkit-font-smoothing: antialiased;
    padding-bottom: 80px;
  }
  :focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }
  button, input, select { font-family: inherit; }
  svg { flex-shrink: 0; }

  /* Global Studio Top Navigation */
  .studio-nav {
    background: var(--nav-bg);
    color: var(--nav-fg);
    border-bottom: 1px solid var(--nav-border);
    padding: 0 16px;
    height: 40px;
    display: flex;
    align-items: center;
  }
  .studio-nav-inner {
    max-width: 1460px;
    width: 100%;
    margin: 0 auto;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    min-width: 0;
  }
  .studio-brand {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    white-space: nowrap;
    flex-shrink: 0;
    font-weight: 600;
    font-size: 12px;
    color: var(--text);
    text-decoration: none;
  }
  .studio-brand-dot {
    width: 20px;
    height: 20px;
    border-radius: 6px;
    background: var(--text);
    color: var(--bg);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 500;
  }
  .studio-links {
    display: flex;
    align-items: center;
    gap: 2px;
    min-width: 0;
    flex: 1;
    overflow-x: auto;
    scrollbar-width: none;
    justify-content: center;
  }
  .studio-links::-webkit-scrollbar { display: none; }
  .studio-link {
    color: var(--nav-fg);
    text-decoration: none;
    font-size: 12px;
    font-weight: 500;
    padding: 4px 6px;
    border-radius: 6px;
    white-space: nowrap;
    flex-shrink: 0;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    transition: background-color 150ms var(--ease), color 150ms var(--ease);
  }
  .studio-link:hover { background: var(--raised); color: var(--text); }
  .studio-link.active { background: var(--text); color: var(--bg); }
  .studio-link .nav-ico { display: none; width: 13px; height: 13px; }
  .studio-link.nav-pin .nav-ico { display: inline-flex; }
  @media (min-width: 1680px) {
    .studio-link .nav-ico { display: inline-flex; }
  }
  .nav-tools {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    flex-shrink: 0;
  }
  .nav-tool-btn {
    height: 28px;
    padding: 0 8px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--text-2);
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 4px;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .nav-tool-btn:hover { border-color: var(--border-strong); color: var(--text); background: var(--raised); }
  .nav-tool-btn.mono { font-family: var(--font-mono); }
  .nav-tool-btn.icon-only { width: 28px; padding: 0; }
  .font-lbl-short { display: none; }
  .budget-chips-strip { display: contents; }
  .extra-toggles { display: contents; }
  .pill-btn.mobile-filter-toggle { display: none; }
  .icon-btn.mobile-only-link { display: none; }
  .mobile-act-lbl { display: none; }
  .compare-table-wrap { overflow-x: auto; -webkit-overflow-scrolling: touch; }
  .modal.modal-meth { max-width: 920px; }

  /* Sticky Category Header */
  header {
    background: var(--header-bg);
    backdrop-filter: blur(10px);
    border-bottom: 1px solid var(--border);
    padding: 8px 20px;
    position: sticky;
    top: 0;
    z-index: 40;
  }
  .header-inner {
    max-width: 1460px;
    margin: 0 auto;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 16px;
    min-width: 0;
  }
  .cat-title-wrap {
    display: flex;
    align-items: center;
    gap: 12px;
    min-width: 0;
    flex: 1;
  }
  .cat-icon {
    width: 32px;
    height: 32px;
    border-radius: 8px;
    background: var(--raised);
    border: 1px solid var(--border);
    color: var(--text-2);
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .cat-heading { min-width: 0; }
  .cat-title-wrap h1 {
    font-size: 16px;
    font-weight: 600;
    letter-spacing: -0.02em;
    line-height: 1.25;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .cat-title-wrap span {
    font-size: 12px;
    color: var(--muted);
    display: block;
    line-height: 1.3;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    font-variant-numeric: tabular-nums;
  }
  .header-actions {
    display: flex;
    gap: 4px;
    align-items: center;
    flex-wrap: nowrap;
    flex-shrink: 0;
  }

  .pill-btn {
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--text-2);
    padding: 4px 12px;
    height: 32px;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .pill-btn:hover { border-color: var(--border-strong); color: var(--text); background: var(--raised); }
  .pill-btn.active { background: var(--text); color: var(--bg); border-color: var(--text); }
  .pill-btn.accent-active { background: var(--accent-soft); color: var(--accent-ink); border-color: var(--accent-border); }
  .pill-btn.gold-active { background: var(--gold-soft); color: var(--gold); border-color: var(--gold-border); }
  .pill-btn.red-active { background: var(--pareto-soft); color: var(--pareto); border-color: var(--pareto-border); }
  .pill-btn.green-active { background: var(--green-soft); color: var(--green); border-color: var(--green-border); }
  .badge-count {
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
    padding: 0 6px;
    border-radius: 6px;
    background: var(--raised);
    color: var(--text);
  }
  .pill-btn.active .badge-count { background: rgba(255,255,255,0.2); color: var(--bg); }
  .pill-btn.gold-active .badge-count { background: var(--gold-soft); color: var(--gold); }

  main {
    max-width: 1460px;
    margin: 8px auto 0;
    padding: 0 20px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  /* Custom Weights Panel */
  .weights-panel {
    display: none;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 16px 20px;
    box-shadow: var(--shadow-sm);
  }
  .weights-panel.open { display: block; }
  .weights-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
  }
  .weights-title-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .weights-title-row strong { font-size: 13px; font-weight: 600; color: var(--text); }
  .weights-title-row .hint { font-size: 12px; color: var(--muted); }
  .weights-controls { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
  .trust-slider-lbl {
    font-size: 12px;
    font-weight: 500;
    color: var(--text-2);
    display: inline-flex;
    align-items: center;
    gap: 8px;
  }
  .trust-slider-lbl input[type="range"] { width: 96px; accent-color: var(--green); }
  .trust-slider-val {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
    color: var(--green);
    min-width: 32px;
    text-align: right;
  }
  .weights-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(176px, 1fr));
    gap: 12px 16px;
    margin-top: 12px;
  }
  .w-item label {
    display: flex;
    justify-content: space-between;
    gap: 8px;
    font-size: 12px;
    font-weight: 500;
    color: var(--text-2);
    margin-bottom: 4px;
  }
  .w-item label span.wval {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
    color: var(--accent-ink);
  }
  .w-item input[type="range"] { width: 100%; accent-color: var(--accent); cursor: pointer; }

  /* Compact Control Rail: Presets + Stores */
  .control-rail {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 4px 8px;
    box-shadow: var(--shadow-sm);
  }
  .preset-group {
    display: flex;
    align-items: center;
    gap: 4px;
    flex-wrap: wrap;
    min-width: 0;
  }
  .preset-btn {
    border: 1px solid transparent;
    background: transparent;
    color: var(--text-2);
    padding: 4px 12px;
    height: 28px;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .preset-btn:hover { background: var(--raised); color: var(--text); }
  .preset-btn.active { background: var(--text); color: var(--bg); }

  .store-bar {
    display: flex;
    gap: 4px;
    flex-wrap: wrap;
    align-items: center;
    padding-left: 12px;
    border-left: 1px solid var(--border);
  }
  .store-lbl { font-size: 12px; font-weight: 500; color: var(--muted); margin-right: 4px; }
  .store-pill {
    border: 1px solid var(--border);
    background: var(--card-soft);
    color: var(--text-2);
    padding: 4px 8px;
    height: 28px;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .store-pill:hover { border-color: var(--border-strong); color: var(--text); background: var(--raised); }
  .store-pill.active { background: var(--text); color: var(--bg); border-color: var(--text); }
  .store-pill .scnt {
    font-family: var(--font-mono);
    font-size: 12px;
    font-variant-numeric: tabular-nums;
    opacity: 0.78;
  }

  /* Segment Tabs */
  .segment-bar { display: flex; gap: 4px; flex-wrap: wrap; align-items: center; }
  .seg-tab {
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--text-2);
    padding: 4px 12px;
    height: 30px;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .seg-tab:hover { border-color: var(--border-strong); color: var(--text); background: var(--raised); }
  .seg-tab.active { background: var(--accent-soft); color: var(--accent-ink); border-color: var(--accent-border); }
  .seg-tab .cnt {
    font-family: var(--font-mono);
    font-size: 12px;
    font-variant-numeric: tabular-nums;
    color: var(--muted);
  }
  .seg-tab.active .cnt { color: var(--accent-ink); opacity: 0.85; }

  /* Constraint Banner */
  .constraint-banner {
    background: var(--accent-soft);
    border: 1px solid var(--accent-border);
    color: var(--accent-ink);
    border-radius: 8px;
    padding: 8px 12px;
    font-size: 12px;
    font-weight: 500;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
  }
  .constraint-msg { display: inline-flex; align-items: center; gap: 8px; }
  .constraint-banner button {
    border: 1px solid var(--accent-border);
    background: var(--card);
    color: var(--accent-ink);
    border-radius: 8px;
    padding: 4px 12px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease);
  }
  .constraint-banner button:hover { background: var(--raised); }

  /* Smart Picks: strictly 4 cols on desktop */
  .picks-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 12px;
  }
  .pick-card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 8px 12px;
    box-shadow: var(--shadow-sm);
    cursor: pointer;
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
    transition: border-color 150ms var(--ease), background-color 150ms var(--ease), box-shadow 150ms var(--ease);
  }
  .pick-card:hover { border-color: var(--border-strong); box-shadow: var(--shadow-md); }
  .pick-card.static { cursor: default; }
  .pick-card.static:hover { border-color: var(--border); box-shadow: var(--shadow-sm); }
  .pick-tag {
    font-size: 12px;
    font-weight: 500;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    line-height: 1.3;
  }
  .pick-tag.gold { color: var(--gold); }
  .pick-tag.blue { color: var(--accent-ink); }
  .pick-tag.green { color: var(--green); }
  .pick-tag.muted { color: var(--muted); }
  .pick-title {
    font-size: 13px;
    font-weight: 600;
    color: var(--text);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .pick-meta {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
  }
  .pick-price {
    font-family: var(--font-mono);
    font-size: 16px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.02em;
    color: var(--text);
    white-space: nowrap;
  }
  .pick-price .unit { font-family: var(--font-sans); font-size: 12px; font-weight: 400; color: var(--muted); }
  .pick-score {
    position: relative;
    overflow: hidden;
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
    padding: 2px 8px 4px;
    border-radius: 6px;
    background: var(--card-soft);
    border: 1px solid var(--border);
    color: var(--text);
    white-space: nowrap;
    flex-shrink: 0;
  }
  .pick-score .cal-bar {
    position: absolute;
    left: 0;
    bottom: 0;
    height: 2px;
    background: var(--accent);
  }
  .pick-score.pareto .cal-bar { background: var(--pareto); }
  .pick-score.sweet .cal-bar { background: var(--gold); }
  .pick-score.pareto-pill {
    padding: 2px 8px;
    background: var(--pareto-soft);
    border-color: var(--pareto-border);
    color: var(--pareto);
  }
  .pick-specs {
    font-size: 12px;
    color: var(--muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .pick-specs.mono { font-family: var(--font-mono); font-variant-numeric: tabular-nums; }

  /* Main Section Card */
  .card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 12px 16px;
    box-shadow: var(--shadow-sm);
  }
  .card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 8px;
  }
  .card-title { font-size: 16px; font-weight: 600; letter-spacing: -0.02em; color: var(--text); }
  .card-subtitle { font-size: 12px; color: var(--muted); margin-top: 2px; }
  .card-tools { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }

  /* Filters */
  .filter-box {
    background: var(--card-soft);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin-bottom: 8px;
  }
  .filter-row { display: flex; flex-wrap: wrap; gap: 4px 8px; align-items: center; }
  .filter-row .pill-btn, .filter-row .btn-sm { padding: 0 8px; height: 28px; }
  .filter-row select, .filter-row input[type="text"], .filter-row input[type="number"] { height: 28px; }
  #extraFilterRow select { max-width: 152px; }
  .fg { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; }
  .fg label { color: var(--muted); font-weight: 500; font-size: 12px; white-space: nowrap; }
  select, input[type="text"], input[type="number"] {
    border: 1px solid var(--border);
    border-radius: 8px;
    height: 32px;
    padding: 0 8px;
    font-size: 12px;
    background: var(--card);
    color: var(--text);
    transition: border-color 150ms var(--ease);
  }
  select:hover, input[type="text"]:hover, input[type="number"]:hover { border-color: var(--border-strong); }
  input[type="number"] { font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .budget-chip {
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--text-2);
    height: 28px;
    padding: 0 8px;
    border-radius: 8px;
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
    cursor: pointer;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .budget-chip.text-chip { font-family: var(--font-sans); }
  .budget-chip:hover { border-color: var(--border-strong); color: var(--text); }
  .budget-chip.active { background: var(--text); color: var(--bg); border-color: var(--text); }

  /* Chart */
  .chart-wrap { position: relative; width: 100%; height: 420px; }
  canvas#paretoCanvas { width: 100%; height: 100%; display: block; cursor: crosshair; }
  .tooltip {
    position: absolute;
    pointer-events: none;
    background: var(--tooltip-bg);
    color: var(--tooltip-fg);
    border: 1px solid var(--tooltip-border);
    padding: 12px;
    border-radius: 8px;
    font-size: 12px;
    line-height: 1.45;
    width: 320px;
    box-shadow: var(--shadow-lg);
    opacity: 0;
    transition: opacity 150ms var(--ease);
    z-index: 25;
  }
  .tooltip.visible { opacity: 1; }
  .tt-title { font-weight: 600; font-size: 13px; margin-bottom: 8px; color: var(--tooltip-fg); }
  .tt-badges { display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 8px; }
  .tt-badge {
    font-size: 12px;
    font-weight: 500;
    padding: 2px 6px;
    border-radius: 6px;
    background: rgba(255,255,255,0.12);
    color: var(--tooltip-fg);
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  .tt-grid { display: grid; grid-template-columns: auto 1fr; gap: 4px 12px; color: var(--tooltip-muted); }
  .tt-grid strong { color: var(--tooltip-fg); font-weight: 500; }
  .tt-grid strong.mono { font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .tt-hint { margin-top: 8px; font-size: 12px; color: var(--accent-ink); }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 12px 16px;
    margin-top: 12px;
    font-size: 12px;
    color: var(--muted);
    align-items: center;
  }
  .legend-item { display: inline-flex; align-items: center; gap: 6px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex-shrink: 0; }
  .sdot { width: 6px; height: 6px; border-radius: 50%; display: inline-block; flex-shrink: 0; }
  .diamond { width: 8px; height: 8px; transform: rotate(45deg); display: inline-block; flex-shrink: 0; }
  .line-sample { width: 16px; height: 2px; background: var(--pareto); display: inline-block; }

  /* Table */
  .table-wrap { overflow-x: auto; border: 1px solid var(--border); border-radius: 8px; }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th {
    background: var(--card-soft);
    text-align: left;
    padding: 8px;
    font-weight: 500;
    color: var(--muted);
    font-size: 12px;
    border-bottom: 1px solid var(--border);
    cursor: pointer;
    user-select: none;
    white-space: nowrap;
    transition: color 150ms var(--ease);
  }
  th:hover { color: var(--text); }
  td { padding: 8px; border-bottom: 1px solid var(--border); vertical-align: middle; color: var(--text); }
  tbody tr { cursor: pointer; transition: background-color 150ms var(--ease); }
  tbody tr:last-child td { border-bottom: none; }
  tbody tr:hover td { background: var(--card-soft); }
  tbody tr.selected-row td { background: var(--accent-soft); }
  .icon-btn {
    border: 1px solid var(--border);
    background: var(--card);
    border-radius: 8px;
    width: 28px;
    height: 28px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    color: var(--muted);
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .icon-btn:hover { border-color: var(--border-strong); color: var(--text); background: var(--raised); }
  .icon-btn.cmp-on { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent-ink); }
  .icon-btn.fav-on { background: var(--gold-soft); border-color: var(--gold-border); color: var(--gold); }

  .model-name { font-weight: 600; color: var(--text); display: block; line-height: 1.3; }
  .model-sub { font-size: 12px; color: var(--muted); margin-top: 4px; display: flex; flex-wrap: wrap; gap: 4px; align-items: center; }
  .tag {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-size: 12px;
    font-weight: 500;
    padding: 0 6px;
    line-height: 20px;
    border-radius: 6px;
    white-space: nowrap;
    border: 1px solid var(--border);
    background: var(--card-soft);
    color: var(--text-2);
  }
  .tag-pareto { background: var(--pareto-soft); color: var(--pareto); border-color: var(--pareto-border); }
  .tag-sweet { background: var(--gold-soft); color: var(--gold); border-color: var(--gold-border); }
  .tag-blue { background: var(--accent-soft); color: var(--accent-ink); border-color: var(--accent-border); }
  .tag-warn { background: var(--gold-soft); color: var(--gold); border-color: var(--gold-border); }
  .tag-dup { background: var(--card-soft); color: var(--muted); border-color: var(--border); }
  .tag-psu-in { background: var(--green-soft); color: var(--green); border-color: var(--green-border); }
  .tag-psu-ex { background: var(--dns-soft); color: var(--dns); border-color: var(--dns-border); }
  .tag-conf-high { background: var(--green-soft); color: var(--green); border-color: var(--green-border); }
  .tag-conf-med { background: var(--gold-soft); color: var(--gold); border-color: var(--gold-border); }
  .tag-conf-low { background: var(--pareto-soft); color: var(--pareto); border-color: var(--pareto-border); }
  .tag-dns { background: var(--dns-soft); color: var(--dns); border-color: var(--dns-border); }
  .tag-kaspi { background: var(--pareto-soft); color: var(--pareto); border-color: var(--pareto-border); }
  .tag-green { background: var(--green-soft); color: var(--green); border-color: var(--green-border); }

  .cat-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    font-weight: 500;
    padding: 2px 8px;
    border-radius: 6px;
    background: var(--card-soft);
    border: 1px solid var(--border);
    color: var(--text-2);
    white-space: nowrap;
  }
  .bar-cell { display: flex; align-items: center; gap: 8px; min-width: 124px; }
  .idx-val {
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    color: var(--text);
  }
  .idx-val .den { color: var(--muted); }
  .bar-track { flex: 1; height: 4px; background: var(--raised); border-radius: 2px; overflow: hidden; min-width: 48px; }
  .bar-fill { height: 100%; border-radius: 2px; background: var(--accent); }
  .bar-fill.pareto { background: var(--pareto); }
  .num { font-family: var(--font-mono); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .rev-inline { display: inline-flex; align-items: center; gap: 4px; }
  .star-ico { color: var(--gold); }
  .delta-bad {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
    font-size: 12px;
    color: var(--muted);
    display: block;
    margin-top: 2px;
  }
  .pagination {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-top: 12px;
    font-size: 12px;
    color: var(--muted);
    gap: 12px;
    flex-wrap: wrap;
  }
  .pagination span { font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .btn-sm {
    border: 1px solid var(--border);
    background: var(--card);
    height: 32px;
    padding: 0 12px;
    border-radius: 8px;
    cursor: pointer;
    font-size: 12px;
    font-weight: 500;
    color: var(--text-2);
    display: inline-flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .btn-sm:hover:not(:disabled) { border-color: var(--border-strong); color: var(--text); background: var(--raised); }
  .btn-sm:disabled { opacity: 0.4; cursor: default; }

  /* Right Inspector Drawer */
  .drawer-backdrop {
    position: fixed;
    inset: 0;
    background: var(--overlay);
    z-index: 60;
    opacity: 0;
    pointer-events: none;
    transition: opacity 240ms var(--ease);
  }
  .drawer-backdrop.open { opacity: 1; pointer-events: auto; }
  .drawer {
    position: fixed;
    top: 0;
    right: 0;
    height: 100vh;
    width: min(520px, 96vw);
    background: var(--card);
    border-left: 1px solid var(--border);
    z-index: 65;
    box-shadow: var(--shadow-lg);
    transform: translateX(100%);
    visibility: hidden;
    pointer-events: none;
    transition: transform 240ms var(--ease), visibility 240ms var(--ease);
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  .drawer.open { transform: translateX(0); visibility: visible; pointer-events: auto; }
  .drawer-head {
    padding: 16px 20px;
    border-bottom: 1px solid var(--border);
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 12px;
  }
  .drawer-head h2 { font-size: 16px; font-weight: 600; line-height: 1.3; letter-spacing: -0.02em; color: var(--text); }
  .drawer-body {
    padding: 16px 20px 28px;
    overflow-y: auto;
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 16px;
  }
  .close-x {
    border: 1px solid var(--border);
    background: var(--card-soft);
    width: 32px;
    height: 32px;
    border-radius: 8px;
    cursor: pointer;
    color: var(--text-2);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .close-x:hover { color: var(--text); border-color: var(--border-strong); background: var(--raised); }
  .cta-row { display: flex; gap: 8px; flex-wrap: wrap; }
  .btn-primary {
    background: var(--accent);
    color: var(--btn-on-accent);
    border: 1px solid transparent;
    height: 32px;
    padding: 0 12px;
    border-radius: 8px;
    font-weight: 500;
    font-size: 12px;
    cursor: pointer;
    text-decoration: none;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), opacity 150ms var(--ease);
  }
  .btn-primary:hover { opacity: 0.9; }
  .alert-box {
    background: var(--gold-soft);
    border: 1px solid var(--gold-border);
    border-radius: 8px;
    padding: 12px;
    font-size: 12px;
    color: var(--gold);
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .alert-box.info { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent-ink); }
  .section-label { font-size: 12px; font-weight: 600; color: var(--text); margin-bottom: 8px; }
  .breakdown-list { display: flex; flex-direction: column; gap: 8px; }
  .bd-row {
    display: grid;
    grid-template-columns: 140px 1fr 36px 88px;
    gap: 8px;
    align-items: center;
    font-size: 12px;
  }
  .bd-track { height: 6px; background: var(--raised); border-radius: 3px; overflow: hidden; }
  .bd-fill { height: 100%; border-radius: 3px; background: var(--accent); }
  .spec-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .spec-item {
    background: var(--card-soft);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 12px;
  }
  .spec-item .sl { font-size: 12px; color: var(--muted); font-weight: 400; }
  .spec-item .sv { font-size: 12.5px; font-weight: 500; color: var(--text); margin-top: 2px; word-break: break-word; }
  .alt-item {
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 12px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    cursor: pointer;
    transition: border-color 150ms var(--ease), background-color 150ms var(--ease);
  }
  .alt-item:hover { border-color: var(--accent-border); background: var(--accent-soft); }

  /* Sticky Bottom Compare Tray */
  .compare-tray {
    position: fixed;
    bottom: 16px;
    left: 50%;
    transform: translateX(-50%) translateY(calc(100% + 40px));
    background: var(--tray-bg);
    color: var(--tray-fg);
    border: 1px solid var(--tray-border);
    border-radius: 12px;
    padding: 8px 12px;
    box-shadow: var(--shadow-lg);
    z-index: 45;
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    max-width: 96vw;
    opacity: 0;
    pointer-events: none;
    transition: transform 200ms var(--ease), opacity 150ms var(--ease);
  }
  .compare-tray.visible { transform: translateX(-50%) translateY(0); opacity: 1; pointer-events: auto; }
  body.modal-open .compare-tray { opacity: 0 !important; pointer-events: none !important; }
  .tray-label { font-size: 12px; font-weight: 500; color: var(--tray-muted); display: inline-flex; align-items: center; gap: 6px; }
  .cmp-chip {
    background: var(--tray-chip);
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 12px;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    max-width: 200px;
    color: var(--tray-fg);
  }
  .cmp-chip span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .cmp-chip button {
    background: none;
    border: none;
    color: var(--tray-muted);
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    padding: 0;
  }
  .cmp-chip button:hover { color: var(--tray-fg); }
  .tray-clear {
    background: transparent;
    color: var(--tray-muted);
    border-color: var(--tray-border);
  }
  .tray-clear:hover:not(:disabled) { color: var(--tray-fg); background: var(--tray-chip); border-color: var(--tray-border); }

  /* Modals */
  .modal-wrap {
    position: fixed;
    inset: 0;
    background: var(--overlay);
    z-index: 95;
    display: none;
    align-items: center;
    justify-content: center;
    padding: 20px;
  }
  .modal-wrap.open { display: flex; }
  .modal {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 16px;
    max-width: 1160px;
    width: 100%;
    max-height: 90vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    box-shadow: var(--shadow-lg);
  }
  .modal-head {
    padding: 16px 20px;
    border-bottom: 1px solid var(--border);
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
  }
  .modal-head-title { font-size: 16px; font-weight: 600; letter-spacing: -0.02em; color: var(--text); }
  .modal-head-sub { font-size: 12px; color: var(--muted); display: block; margin-top: 2px; }
  .modal-body { padding: 16px 20px; overflow: auto; }
  .cmp-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  .cmp-table th, .cmp-table td { border: 1px solid var(--border); padding: 8px 12px; vertical-align: top; }
  .cmp-table th { background: var(--card-soft); font-weight: 500; cursor: default; color: var(--text-2); }
  .cmp-table td.win { background: var(--green-soft); color: var(--green); font-weight: 600; }
  .audit-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 8px; margin-bottom: 16px; }
  .audit-stat {
    background: var(--card-soft);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px 16px;
  }
  .audit-stat .av {
    font-family: var(--font-mono);
    font-size: 20px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
    color: var(--text);
  }
  .audit-stat .al { font-size: 12px; color: var(--muted); margin-top: 4px; }
  .audit-sec-title { font-size: 12px; font-weight: 600; color: var(--text-2); margin: 16px 0 8px; }
  .audit-stat.err { border-color: var(--pareto-border); background: var(--pareto-soft); }
  .audit-stat.err .av { color: var(--pareto); }
  .audit-stat.inf { border-color: var(--accent-border); background: var(--accent-soft); }
  .audit-stat.inf .av { color: var(--accent-ink); }
  .audit-stat.dup { border-color: var(--border); background: var(--card-soft); }
  .audit-stat.dup .av { color: var(--text-2); }
  .audit-ex-row {
    font-size: 12px;
    background: var(--card-soft);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 12px;
    display: flex;
    justify-content: space-between;
    gap: 12px;
  }

  /* Methodology Modal */
  .meth-link {
    background: none;
    border: none;
    color: var(--accent-ink);
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    padding: 4px 8px;
    border-radius: 6px;
    transition: background-color 150ms var(--ease);
  }
  .meth-link:hover { background: var(--accent-soft); }
  .has-tip { text-decoration: underline dotted var(--border-strong); text-underline-offset: 3px; cursor: help; }
  .meth-formula {
    background: var(--accent-soft);
    border: 1px solid var(--accent-border);
    border-radius: 12px;
    padding: 12px 16px;
    margin-bottom: 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .meth-formula-top { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .meth-code {
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 500;
    background: var(--card);
    border: 1px solid var(--accent-border);
    color: var(--accent-ink);
    padding: 4px 8px;
    border-radius: 6px;
  }
  .meth-summary { font-size: 12.5px; color: var(--accent-ink); line-height: 1.45; }
  .meth-list { display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; }
  .meth-row {
    background: var(--card-soft);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px 16px;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .meth-row.trust { background: var(--green-soft); border-color: var(--green-border); }
  .meth-row-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
  .meth-row-title { font-size: 13px; font-weight: 600; color: var(--text); display: inline-flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .meth-specs {
    font-size: 12px;
    font-weight: 400;
    background: var(--card);
    border: 1px solid var(--border);
    color: var(--muted);
    padding: 0 8px;
    border-radius: 6px;
  }
  .meth-wt {
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
    padding: 2px 8px;
    border-radius: 6px;
    background: var(--accent-soft);
    border: 1px solid var(--accent-border);
    color: var(--accent-ink);
  }
  .meth-wt.hi { background: var(--accent); border-color: transparent; color: var(--btn-on-accent); }
  .meth-wt.zero { background: var(--card); border-color: var(--border); color: var(--muted); }
  .meth-wt.trust { background: var(--green); border-color: transparent; color: var(--btn-on-accent); }
  .meth-how { font-size: 12.5px; color: var(--text); line-height: 1.45; }
  .meth-anchors { font-size: 12px; color: var(--muted); line-height: 1.4; }
  .meth-anchors strong { color: var(--text-2); font-weight: 600; }
  .meth-foot {
    background: var(--card-soft);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px 16px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    font-size: 12px;
    color: var(--muted);
  }
  .meth-foot strong { color: var(--text); font-weight: 600; }

  @media (max-width: 1080px) {
    .picks-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .header-inner { flex-wrap: wrap; }
    .store-bar { padding-left: 0; border-left: none; }
  }
  @media (max-width: 768px) {
    .studio-nav { height: 44px; padding: 0 10px; }
    .studio-nav-inner { gap: 8px; }
    .studio-links {
      justify-content: flex-start;
      -webkit-overflow-scrolling: touch;
      scroll-snap-type: x proximity;
      padding: 0 14px 0 8px;
      -webkit-mask-image: linear-gradient(to right, transparent 0, #000 10px, #000 calc(100% - 16px), transparent 100%);
      mask-image: linear-gradient(to right, transparent 0, #000 10px, #000 calc(100% - 16px), transparent 100%);
    }
    .studio-link {
      min-height: 36px;
      padding: 0 8px;
      scroll-snap-align: start;
    }
    .nav-tool-btn { height: 36px; min-height: 36px; padding: 0 8px; }
    .nav-tool-btn.icon-only { width: 36px; }
  }
  @media (max-width: 700px) {
    .table-wrap { border: none; background: transparent; overflow-x: visible; border-radius: 0; }
    table, tbody, tr, td { display: block; width: 100%; }
    thead { display: none; }
    tbody { display: flex; flex-direction: column; gap: 8px; }
    tbody tr {
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      grid-template-areas:
        "model price"
        "model idx"
        "grp   rev"
        "spec1 spec2"
        "spec3 spec4"
        "act   act";
      gap: 6px 8px;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 12px;
      box-shadow: var(--shadow-sm);
    }
    tbody tr.selected-row { border-color: var(--accent-border); background: var(--accent-soft); }
    tbody tr:hover td { background: transparent; }
    tbody td {
      border: none;
      padding: 0;
      max-width: none !important;
      min-width: 0;
      white-space: normal;
    }
    td.c-rank { display: none; }
    td.c-model { grid-area: model; padding-right: 4px; }
    td.c-model .model-name { font-size: 13.5px; line-height: 1.3; word-break: break-word; }
    td.c-model .tag, td.c-grp .cat-pill {
      white-space: normal;
      line-height: 1.3;
      padding: 2px 6px;
      max-width: 100%;
      word-break: break-word;
    }
    td.c-price {
      grid-area: price;
      text-align: right;
      align-self: start;
      font-size: 14.5px;
      font-weight: 600 !important;
      white-space: nowrap;
    }
    td.c-idx {
      grid-area: idx;
      justify-self: end;
      align-self: start;
      text-align: right;
      width: auto;
    }
    td.c-idx .bar-cell { min-width: 0; justify-content: flex-end; }
    td.c-idx .idx-val {
      padding: 1px 6px;
      border-radius: 6px;
      background: var(--card-soft);
      border: 1px solid var(--border);
      font-size: 11.5px;
    }
    td.c-idx .bar-track { min-width: 64px; margin-top: 3px !important; margin-left: auto; }
    td.c-idx .delta-bad { font-size: 11px; margin-top: 2px; }
    td.c-grp { grid-area: grp; align-self: center; }
    td.c-rev {
      grid-area: rev;
      text-align: right;
      align-self: center;
      font-size: 12px;
      display: flex;
      align-items: center;
      justify-content: flex-end;
      gap: 6px;
      flex-wrap: wrap;
    }
    td.c-rev > div { display: inline; font-size: 11px !important; }
    td.c-s1 { grid-area: spec1; }
    td.c-s2 { grid-area: spec2; }
    td.c-s3 { grid-area: spec3; }
    td.c-s4 { grid-area: spec4; }
    td.c-spec {
      background: var(--card-soft);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 6px 8px;
      font-size: 12px;
      line-height: 1.3;
      color: var(--text) !important;
      word-break: break-word;
    }
    td.c-spec::before {
      content: attr(data-label);
      display: block;
      font-size: 10.5px;
      font-weight: 500;
      color: var(--muted);
      margin-bottom: 2px;
    }
    td.c-actions {
      grid-area: act;
      border-top: 1px solid var(--border);
      padding-top: 8px;
      margin-top: 2px;
    }
    td.c-actions > div { display: flex; gap: 6px; align-items: center; width: 100%; }
    td.c-actions .icon-btn {
      width: auto;
      min-width: 36px;
      height: 36px;
      padding: 0 10px;
      gap: 5px;
      font-size: 12px;
      font-weight: 500;
    }
    td.c-actions .mobile-only-link {
      display: inline-flex;
      margin-left: auto;
      text-decoration: none;
      color: var(--accent-ink);
      border-color: var(--accent-border);
      background: var(--accent-soft);
    }
    .mobile-act-lbl { display: inline; }
  }
  @media (max-width: 680px) {
    header { position: static; padding: 6px 12px; }
    .header-inner { gap: 6px; }
    .cat-title-wrap { gap: 8px; flex: 1 1 100%; }
    .cat-icon { width: 28px; height: 28px; }
    .cat-title-wrap h1 { font-size: 15px; }
    .cat-title-wrap span { font-size: 11px; }
    .header-actions {
      width: 100%;
      flex-wrap: wrap;
      gap: 4px;
    }
    .header-actions .pill-btn {
      min-height: 36px;
      height: 36px;
      padding: 0 8px;
      gap: 4px;
      font-size: 11.5px;
    }
    .header-actions .badge-count { padding: 0 4px; font-size: 11px; }
    .control-rail {
      flex-direction: column;
      align-items: stretch;
      padding: 4px 6px;
      gap: 4px;
      border-radius: 10px;
    }
    .preset-group, .store-bar, .segment-bar {
      flex-wrap: nowrap;
      overflow-x: auto;
      scrollbar-width: none;
      -webkit-overflow-scrolling: touch;
      scroll-snap-type: x proximity;
    }
    .preset-group::-webkit-scrollbar,
    .store-bar::-webkit-scrollbar,
    .segment-bar::-webkit-scrollbar { display: none; }
    .preset-btn, .store-pill, .seg-tab {
      flex-shrink: 0;
      min-height: 36px;
      height: 36px;
      scroll-snap-align: start;
    }
    .store-lbl { flex-shrink: 0; }
  }
  @media (max-width: 640px) {
    body { padding-bottom: 120px; }
    main { padding: 0 10px; margin-top: 6px; gap: 6px; }
    input[type="text"], input[type="number"], select {
      font-size: 16px;
      min-height: 36px;
      height: 36px;
    }
    .filter-row select,
    .filter-row input[type="text"],
    .filter-row input[type="number"],
    .filter-row .pill-btn,
    .filter-row .btn-sm {
      height: 36px;
      min-height: 36px;
    }
    .picks-grid {
      display: flex;
      overflow-x: auto;
      scroll-snap-type: x mandatory;
      gap: 8px;
      scrollbar-width: none;
      -webkit-overflow-scrolling: touch;
      padding-bottom: 2px;
    }
    .picks-grid::-webkit-scrollbar { display: none; }
    .pick-card {
      flex: 0 0 82%;
      scroll-snap-align: start;
      min-width: 0;
    }
    .card { padding: 10px; border-radius: 12px; }
    .card-header { gap: 6px; margin-bottom: 6px; }
    .card-title { font-size: 15px; }
    .card-subtitle { font-size: 11.5px; line-height: 1.3; }
    .card-tools {
      width: 100%;
      flex-wrap: wrap;
      overflow-x: visible;
      gap: 6px;
      padding-bottom: 1px;
    }
    .card-tools > * { flex-shrink: 0; }
    .card-tools .fg { width: 100%; min-width: 0; }
    .card-tools .fg select { flex: 1; min-width: 0; max-width: none; }
    .card-tools .pill-btn, .card-tools .btn-sm { height: 34px; min-height: 34px; padding: 0 9px; font-size: 11.5px; }
    .filter-box { padding: 8px; gap: 6px; margin-bottom: 6px; }
    #budgetRow { flex-direction: column; align-items: stretch; gap: 6px; }
    .budget-chips-strip {
      display: flex;
      align-items: center;
      gap: 4px;
      overflow-x: auto;
      flex-wrap: nowrap;
      scrollbar-width: none;
      -webkit-overflow-scrolling: touch;
      scroll-snap-type: x proximity;
      order: 1;
    }
    .budget-chips-strip::-webkit-scrollbar { display: none; }
    .budget-chip { flex-shrink: 0; scroll-snap-align: start; height: 36px; min-height: 36px; padding: 0 10px; }
    .search-fg { order: 2; width: 100%; min-width: 0 !important; flex: none !important; gap: 6px; }
    .search-fg input[type="text"] { flex: 1; min-width: 0; }
    .pill-btn.mobile-filter-toggle { display: inline-flex; flex-shrink: 0; height: 36px; min-height: 36px; padding: 0 10px; }
    .price-range-fg { display: none; order: 3; width: 100%; gap: 6px; }
    .price-range-fg input[type="number"] { flex: 1; width: auto !important; min-width: 0; }
    .filter-box.filters-open .price-range-fg { display: flex; }
    #extraFilterRow { display: none; }
    .filter-box.filters-open #extraFilterRow {
      display: flex;
      flex-direction: column;
      align-items: stretch;
      gap: 8px;
      padding-top: 6px;
      border-top: 1px solid var(--border);
    }
    #extraFilterRow .fg { width: 100%; justify-content: space-between; }
    #extraFilterRow select { flex: 1; max-width: none; min-width: 0; }
    .extra-toggles { display: flex; flex-wrap: wrap; gap: 6px; }
    #btnResetFilters { margin-left: 0 !important; }
    .chart-wrap { height: 280px; }
    .tooltip { width: 280px; max-width: calc(100vw - 32px); padding: 10px; }
    .legend { gap: 6px 10px; margin-top: 8px; font-size: 11.5px; }
    .pagination { flex-direction: column; align-items: stretch; gap: 8px; }
    .pagination > div { display: flex; gap: 8px; }
    .pagination .btn-sm { flex: 1; justify-content: center; height: 36px; min-height: 36px; }
    .drawer {
      width: 100vw;
      max-width: 100vw;
      height: 100vh;
      height: 100dvh;
      border-left: none;
    }
    .drawer-head {
      position: sticky;
      top: 0;
      z-index: 2;
      flex-shrink: 0;
      background: var(--card);
      padding: 12px 14px;
    }
    .drawer-body { padding: 14px 14px 28px; }
    .close-x { width: 40px; height: 40px; }
    .spec-grid { grid-template-columns: 1fr; }
    .bd-row {
      grid-template-columns: minmax(0, 1fr) auto auto;
      gap: 4px 8px;
      font-size: 12px;
    }
    .bd-row > :first-child { grid-column: 1 / -1; min-width: 0; overflow-wrap: anywhere; }
    .bd-row .bd-track { grid-column: 1; }
    .cta-row .btn-primary, .cta-row .pill-btn { min-height: 36px; height: 36px; }
    .modal-wrap { padding: 8px; }
    .modal {
      width: calc(100vw - 16px);
      max-width: calc(100vw - 16px);
      max-height: 92vh;
      max-height: 92dvh;
      border-radius: 12px;
    }
    .modal-head { padding: 12px 14px; }
    .modal-body { padding: 12px 14px; }
    .cmp-table { min-width: 520px; }
    .audit-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .audit-ex-row { flex-direction: column; gap: 4px; }
    .compare-tray {
      left: 8px;
      right: 8px;
      bottom: 8px;
      width: auto;
      max-width: none;
      transform: translateY(calc(100% + 24px));
      padding: 8px 10px;
      gap: 6px;
      justify-content: space-between;
    }
    .compare-tray.visible { transform: translateY(0); }
    #compareChips {
      width: 100%;
      flex-wrap: nowrap !important;
      overflow-x: auto;
      scrollbar-width: none;
      -webkit-overflow-scrolling: touch;
      gap: 6px !important;
    }
    #compareChips::-webkit-scrollbar { display: none; }
    .cmp-chip { max-width: 150px; flex-shrink: 0; }
    .compare-tray .btn-primary, .compare-tray .btn-sm { min-height: 36px; height: 36px; }
    .compare-tray .tray-label { font-size: 11.5px; }
  }
  @media (max-width: 540px) {
    .font-lbl-full { display: none; }
    .font-lbl-short { display: inline; }
  }
  @media (max-width: 520px) {
    .studio-brand > span:last-child { display: none; }
  }
  @media (max-width: 400px) {
    header { padding: 6px 10px; }
    .header-actions { gap: 3px; }
    .header-actions .pill-btn { padding: 0 6px; gap: 3px; font-size: 11px; }
  }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { transition-duration: 0.01ms !important; }
  }
</style>
</head>
<body>

<nav class="studio-nav">
  <div class="studio-nav-inner">
    <a class="studio-brand" href="index.html">
      <span class="studio-brand-dot">K</span>
      <span>Studio</span>
    </a>
    <div class="studio-links" id="studioNavLinks">__STUDIO_NAV_HTML__</div>
    <div class="nav-tools">
      <button type="button" class="nav-tool-btn mono" id="btnFont" title="Переключить пару шрифтов"><span class="font-lbl-full">IBM Plex</span><span class="font-lbl-short">Plex</span></button>
      <button type="button" class="nav-tool-btn icon-only" id="btnTheme" title="Переключить тему" aria-label="Переключить тему"></button>
    </div>
  </div>
</nav>

<header>
  <div class="header-inner">
    <div class="cat-title-wrap">
      <div class="cat-icon">__CAT_ICON_SVG__</div>
      <div class="cat-heading">
        <h1>__CAT_TITLE__</h1>
        <span id="headerSubtitle">Загрузка…</span>
      </div>
    </div>
    <div class="header-actions">
      <button type="button" class="pill-btn" id="btnWeights">__ICO_SLIDERS__ Веса</button>
      <button type="button" class="pill-btn" id="btnMethodology" title="Из каких характеристик и формул складывается индекс 0–100">__ICO_BOOK__ Методика</button>
      <button type="button" class="pill-btn" id="btnFavFilter">__ICO_STAR__ Избранное <span class="badge-count" id="favCount">0</span></button>
      <button type="button" class="pill-btn" id="btnAudit">__ICO_SHIELD__ Аудит</button>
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
        <button type="button" class="btn-sm" id="btnResetWeights">__ICO_ROTATE__ Сбросить</button>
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
        <div class="card-subtitle">Клик по точке открывает разбор критериев, характеристики, альтернативы и сравнение</div>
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
        <button type="button" class="btn-sm" id="btnExportCsv">__ICO_DOWNLOAD__ Экспорт CSV</button>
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
    <button type="button" class="close-x" id="btnCloseDrawer" aria-label="Закрыть">__ICO_X__</button>
  </div>
  <div class="drawer-body" id="insBody"></div>
</aside>

<div class="compare-tray" id="compareTray">
  <span class="tray-label">__ICO_SCALE__ Сравнение:</span>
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
      <button type="button" class="close-x" id="btnCloseCompare" aria-label="Закрыть">__ICO_X__</button>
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
      <button type="button" class="close-x" id="btnCloseAudit" aria-label="Закрыть">__ICO_X__</button>
    </div>
    <div class="modal-body" id="auditBody"></div>
  </div>
</div>

<div class="modal-wrap" id="methodologyModal">
  <div class="modal modal-meth">
    <div class="modal-head">
      <div>
        <strong class="modal-head-title" id="methTitle">Как формируется индекс (0–100)</strong>
        <span class="modal-head-sub">Прозрачная формула на основе реальных характеристик</span>
      </div>
      <button type="button" class="close-x" id="btnCloseMeth" aria-label="Закрыть">__ICO_X__</button>
    </div>
    <div class="modal-body" id="methBody"></div>
  </div>
</div>

<script>
const CFG = __CFG_JSON__;
const RAW_DATA = __DATA_JSON__;
const AUDIT = __AUDIT_JSON__;

const SVG_ICONS = {
  sliders: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
  book: '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2V5Z"/><path d="M8 7h7M8 11h5M4 19a2 2 0 0 1 2-2h13"/>',
  star: '<path d="m12 3 2.7 5.5 6.1.9-4.4 4.3 1 6-5.4-2.8-5.4 2.8 1-6-4.4-4.3 6.1-.9L12 3Z"/>',
  shield: '<path d="M12 3 5 6v6c0 4.5 3 7.8 7 9 4-1.2 7-4.5 7-9V6l-7-3Z"/><path d="m9 12 2 2 4-4"/>',
  scale: '<path d="M12 3v18M5 21h14M5 7h14M5 7l-3 7h6l-3-7ZM19 7l-3 7h6l-3-7Z"/>',
  x: '<path d="m6 6 12 12M18 6 6 18"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2m-7.1-17.1 1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4m11.4-11.4 1.4-1.4"/>',
  moon: '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z"/>',
  lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  check: '<path d="m5 12 5 5 9-9"/>',
  alert: '<path d="m12 3 9 16H3l9-16Z"/><path d="M12 9v4M12 16h.01"/>',
  ext: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
};
function svgIcon(name, size = 14, filled = false) {
  const path = SVG_ICONS[name] || "";
  const fill = filled ? "currentColor" : "none";
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="${fill}" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
}

const EMOJI_RE = /[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}\u{200D}\u{2B50}\u{2B55}\u{23E9}-\u{23FA}\u{25AA}-\u{25FE}\u{2195}\u{2B06}\u{2B07}]+/gu;
function cleanText(s) {
  return String(s == null ? "" : s)
    .replace(EMOJI_RE, "")
    .replace(/\(\s+/g, "(")
    .replace(/\s+\)/g, ")")
    .replace(/\s{2,}/g, " ")
    .replace(/^\s*[·•]\s*/, "")
    .trim();
}

function loadLS(key, fallback) {
  try { return JSON.parse(localStorage.getItem(key)) || fallback; } catch { return fallback; }
}
function saveLS(key, val) {
  try { localStorage.setItem(key, JSON.stringify(val)); } catch {}
}
function fmtPrice(p) {
  if (p == null || p === "") return "—";
  return Math.round(Number(p)).toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}
function safeUrl(u) {
  const s = String(u || "").trim();
  return /^https?:\/\//i.test(s) ? s : "#";
}
function csvCell(v) {
  let s = String(v == null ? "" : v);
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
  return `"${s.replace(/"/g, '""')}"`;
}

function updateThemeButtons() {
  const theme = document.documentElement.dataset.theme === "dark" ? "dark" : "light";
  const font = document.documentElement.dataset.font === "inter" ? "inter" : "plex";
  const btnT = document.getElementById("btnTheme");
  const btnF = document.getElementById("btnFont");
  if (btnT) {
    btnT.innerHTML = theme === "dark" ? svgIcon("sun", 14) : svgIcon("moon", 14);
    btnT.title = theme === "dark" ? "Светлая тема" : "Тёмная тема";
  }
  if (btnF) btnF.innerHTML = font === "inter" ? "Inter" : '<span class="font-lbl-full">IBM Plex</span><span class="font-lbl-short">Plex</span>';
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

const LS_FAV = "kts_fav_" + CFG.slug;
const LS_CMP = "kts_cmp_" + CFG.slug;

let state = {
  preset: CFG.presets[0].id,
  weights: [...CFG.presets[0].w],
  trustWeight: 0,
  store: "ALL",
  segment: "ALL_MAIN",
  yAxis: "idx",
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
  favorites: new Set(loadLS(LS_FAV, [])),
  compare: loadLS(LS_CMP, []).filter(id => RAW_DATA.some(d => d.id === id)).slice(0, 4),
  activeId: null,
};

let computed = [];
let filtered = [];
let paretoList = [];
let sweetSpotItem = null;
let plottedPoints = [];
let hoveredPoint = null;

const AVAILABLE_STORES = [...new Set(RAW_DATA.map(d => d.st).filter(Boolean))];
const HAS_MULTI_STORES = AVAILABLE_STORES.length > 1;
const STORE_STYLE_MAP = {
  "dns-shop.kz": { short: "DNS", cls: "tag-dns", bg: "#ea580c" },
  "kaspi.kz":    { short: "Kaspi", cls: "tag-kaspi", bg: "#dc2626" },
};
function storeMeta(st) {
  const key = String(st || "Kaspi.kz").toLowerCase();
  if (STORE_STYLE_MAP[key]) return STORE_STYLE_MAP[key];
  if (key.includes("dns")) return STORE_STYLE_MAP["dns-shop.kz"];
  if (key.includes("kaspi")) return STORE_STYLE_MAP["kaspi.kz"];
  return { short: cleanText(st || "Магазин"), cls: "tag-blue", bg: "#1d4ed8" };
}
function storeBadge(d) {
  if (!HAS_MULTI_STORES || !d.st) return "";
  const m = storeMeta(d.st);
  return `<span class="tag ${m.cls}"><span class="sdot" style="background:${m.bg};"></span>${esc(m.short)}</span>`;
}
function storeLabel(d) {
  return d.st || "Kaspi.kz";
}

function getNormalizedWeights() {
  const sum = state.weights.reduce((a, b) => a + b, 0) || 1;
  const hwFrac = (100 - state.trustWeight) / 100;
  return { hw: state.weights.map(w => (w / sum) * hwFrac), tr: state.trustWeight / 100 };
}

function recomputeScores() {
  const { hw, tr } = getNormalizedWeights();
  computed = RAW_DATA.map(d => {
    let idx = d.tr * tr;
    for (let i = 0; i < 8; i++) idx += (d.s[i] || 0) * hw[i];
    return { ...d, idx: Math.round(idx * 100) / 100, pareto: false, deltaP: 0 };
  });
}

function passesClean(d) {
  if (state.cleanOnly && (d.susp || d.dup)) return false;
  return true;
}

function getActivePreset() {
  return CFG.presets.find(x => x.id === state.preset) || null;
}

function matchesPresetConstraints(d, preset) {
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
  if (cons.seg_in !== undefined && !cons.seg_in.includes(d.seg)) return false;
  return true;
}

function confMeta(d) {
  const lv = d.cf || "high";
  const pct = d.cfp != null ? d.cfp : 90;
  if (lv === "high") return { cls: "tag-conf-high", dot: "var(--green)", label: `Высокая (${pct}%)`, short: `${pct}%` };
  if (lv === "med") return { cls: "tag-conf-med", dot: "var(--gold)", label: `Средняя (${pct}%)`, short: `оценка ${pct}%` };
  return { cls: "tag-conf-low", dot: "var(--pareto)", label: `Оценка (${pct}%)`, short: `оценка ${pct}%` };
}

function revStarsHTML(d) {
  if (!(d.rev > 0)) return `<span style="color:var(--muted);">нет</span>`;
  return `<span class="rev-inline"><span class="star-ico">${svgIcon("star", 12, true)}</span><strong>${d.rat.toFixed(1)}</strong> <span style="color:var(--muted);">(${d.rev})</span></span>`;
}

function buildStaticUI() {
  // Theme & Font Switchers
  updateThemeButtons();
  const btnTheme = document.getElementById("btnTheme");
  if (btnTheme) {
    btnTheme.addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem("kts_theme", next); } catch {}
      updateThemeButtons();
      renderChart();
    });
  }
  const btnFont = document.getElementById("btnFont");
  if (btnFont) {
    btnFont.addEventListener("click", () => {
      const next = document.documentElement.dataset.font === "inter" ? "plex" : "inter";
      document.documentElement.dataset.font = next;
      try { localStorage.setItem("kts_font", next); } catch {}
      updateThemeButtons();
      renderChart();
    });
  }

  // Preset bar (quiet ink-on-paper active state)
  const pb = document.getElementById("presetBar");
  pb.innerHTML = CFG.presets.map((p, idx) =>
    `<button type="button" class="preset-btn ${idx===0?"active":""}" data-preset="${esc(p.id)}">${esc(cleanText(p.label))}</button>`
  ).join("");

  pb.querySelectorAll("[data-preset]").forEach(btn => {
    btn.addEventListener("click", () => {
      pb.querySelectorAll("[data-preset]").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      const pr = CFG.presets.find(x => x.id === btn.dataset.preset);
      state.preset = pr.id;
      state.weights = [...pr.w];
      if (pr.constraints && state.segment !== "ALL_MAIN") {
        const hasAnyInSeg = computed.some(d => passesClean(d) && (state.store === "ALL" || d.st === state.store) && d.seg === state.segment && matchesPresetConstraints(d, pr));
        if (!hasAnyInSeg) state.segment = "ALL_MAIN";
      }
      renderWeightsGrid();
      applyFiltersAndRender();
    });
  });

  // Y-axis options
  const fy = document.getElementById("fYAxis");
  fy.innerHTML = CFG.y_axes.map(y => `<option value="${esc(y.id)}">${esc(cleanText(y.label))}</option>`).join("");
  fy.addEventListener("change", e => { state.yAxis = e.target.value; renderChart(); });

  // Budget row
  const br = document.getElementById("budgetRow");
  br.innerHTML = `<div class="budget-chips-strip"><span style="font-size:12px;font-weight:500;color:var(--muted);flex-shrink:0;">Бюджет:</span>
    <button type="button" class="budget-chip text-chip active" data-max="">Любой</button>` +
    CFG.budget_chips.map(b => `<button type="button" class="budget-chip" data-max="${esc(b.val)}">${esc(cleanText(b.label))}</button>`).join("") +
    `</div>
     <div class="fg price-range-fg">
       <input type="number" id="fMinPrice" placeholder="От ₸" step="5000" style="width:92px;" />
       <span style="color:var(--muted);">—</span>
       <input type="number" id="fMaxPrice" placeholder="До ₸" step="5000" style="width:96px;" />
     </div>
     <div class="fg search-fg" style="flex:1;min-width:200px;">
       <input type="text" id="fSearch" placeholder="Поиск по модели, бренду или характеристикам" style="width:100%;" />
       <button type="button" class="pill-btn mobile-filter-toggle" id="btnToggleFilters" aria-expanded="false" aria-controls="extraFilterRow">${svgIcon("sliders", 14)} <span id="filterToggleLbl">Фильтры</span></button>
     </div>`;

  br.querySelectorAll(".budget-chip").forEach(btn => {
    btn.addEventListener("click", () => {
      br.querySelectorAll(".budget-chip").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      const v = btn.dataset.max ? Number(btn.dataset.max) : null;
      state.maxPrice = v;
      document.getElementById("fMaxPrice").value = v || "";
      applyFiltersAndRender();
    });
  });
  document.getElementById("fMinPrice").addEventListener("input", e => { state.minPrice = e.target.value ? Number(e.target.value) : null; applyFiltersAndRender(); });
  document.getElementById("fMaxPrice").addEventListener("input", e => {
    state.maxPrice = e.target.value ? Number(e.target.value) : null;
    br.querySelectorAll(".budget-chip").forEach(b => b.classList.remove("active"));
    applyFiltersAndRender();
  });
  document.getElementById("fSearch").addEventListener("input", e => { state.search = e.target.value; applyFiltersAndRender(); });
  const btnToggleFilters = document.getElementById("btnToggleFilters");
  if (btnToggleFilters) {
    btnToggleFilters.addEventListener("click", () => {
      const box = document.getElementById("filterBox");
      if (!box) return;
      const open = box.classList.toggle("filters-open");
      btnToggleFilters.setAttribute("aria-expanded", String(open));
      updateFilterToggleBadge();
    });
  }

  // Extra filters row
  const er = document.getElementById("extraFilterRow");
  const f1Opts = [...new Set(RAW_DATA.map(d => d.f1).filter(Boolean))].sort();
  const f2Opts = [...new Set(RAW_DATA.map(d => d.f2).filter(Boolean))].sort();
  const f3Html = CFG.f3_label ? `
    <div class="fg"><label for="selF3">${esc(cleanText(CFG.f3_label))}:</label>
      <select id="selF3">${(CFG.f3_options || [["ALL","Все"]]).map(([v, l]) => `<option value="${esc(v)}">${esc(cleanText(l))}</option>`).join("")}</select>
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
      <button type="button" class="pill-btn" id="btnOnlyTrusted">${svgIcon("shield", 14)} Отзывы ≥ 5</button>
      <button type="button" class="pill-btn green-active" id="btnCleanOnly">${svgIcon("check", 14)} Без скама и дублей</button>
      <button type="button" class="btn-sm" id="btnResetFilters" style="margin-left:auto;">${svgIcon("x", 14)} Сброс</button>
    </div>`;

  document.getElementById("selF1").addEventListener("change", e => { state.f1 = e.target.value; applyFiltersAndRender(); });
  document.getElementById("selF2").addEventListener("change", e => { state.f2 = e.target.value; applyFiltersAndRender(); });
  const selF3 = document.getElementById("selF3");
  if (selF3) selF3.addEventListener("change", e => { state.f3 = e.target.value; applyFiltersAndRender(); });
  document.getElementById("btnB1").addEventListener("click", e => { state.b1 = !state.b1; e.currentTarget.classList.toggle("accent-active", state.b1); applyFiltersAndRender(); });
  document.getElementById("btnB2").addEventListener("click", e => { state.b2 = !state.b2; e.currentTarget.classList.toggle("accent-active", state.b2); applyFiltersAndRender(); });
  document.getElementById("btnOnlyTrusted").addEventListener("click", e => { state.onlyTrusted = !state.onlyTrusted; e.currentTarget.classList.toggle("green-active", state.onlyTrusted); applyFiltersAndRender(); });
  document.getElementById("btnCleanOnly").addEventListener("click", e => { state.cleanOnly = !state.cleanOnly; e.currentTarget.classList.toggle("green-active", state.cleanOnly); applyFiltersAndRender(); });
  document.getElementById("btnResetFilters").addEventListener("click", resetFilters);

  // Legend
  const lg = document.getElementById("chartLegend");
  lg.innerHTML = `<div class="legend-item"><span class="line-sample"></span> Граница Парето</div>
    <div class="legend-item"><span class="dot" style="background:var(--gold);box-shadow:0 0 0 3px var(--gold-soft);"></span> Sweet Spot</div>` +
    Object.entries(CFG.color_map).map(([k, col]) => {
      const shape = (k === CFG.diamond_group) ? `<span class="diamond" style="background:${col}"></span>` : `<span class="dot" style="background:${col}"></span>`;
      return `<div class="legend-item">${shape} ${esc(cleanText(k))}</div>`;
    }).join("");

  // Table Head
  const th = document.getElementById("tableHead");
  th.innerHTML = `<tr>
    <th style="width:72px;cursor:default;">Выбор</th>
    <th data-sort="rank">#</th>
    <th data-sort="n">Модель</th>
    <th data-sort="p">Цена</th>
    <th data-sort="idx">Индекс / Δ</th>
    <th data-sort="grp">${esc(cleanText(CFG.grp_label))}</th>
    <th data-sort="c1">${esc(cleanText(CFG.cols[0]))}</th>
    <th data-sort="c2">${esc(cleanText(CFG.cols[1]))}</th>
    <th data-sort="c3">${esc(cleanText(CFG.cols[2]))}</th>
    <th data-sort="c4">${esc(cleanText(CFG.cols[3]))}</th>
    <th data-sort="rev">Отзывы</th>
  </tr>`;
  th.querySelectorAll("th[data-sort]").forEach(el => {
    el.addEventListener("click", () => {
      const col = el.dataset.sort;
      if (col === "rank") state.sortBy = "pareto_first";
      else if (state.sortBy === col) state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
      else { state.sortBy = col; state.sortDir = (col === "p" || col === "n") ? "asc" : "desc"; }
      state.page = 1; renderTable();
    });
  });

  // Wire header & weights buttons
  document.getElementById("btnWeights").addEventListener("click", e => {
    const p = document.getElementById("weightsPanel"); p.classList.toggle("open");
    e.currentTarget.classList.toggle("accent-active", p.classList.contains("open"));
  });
  document.getElementById("wTrust").addEventListener("input", e => {
    state.trustWeight = Number(e.target.value);
    document.getElementById("wTrustVal").textContent = state.trustWeight + "%";
    applyFiltersAndRender();
  });
  document.getElementById("btnResetWeights").addEventListener("click", () => {
    const pr = CFG.presets.find(x => x.id === state.preset) || CFG.presets[0];
    state.weights = [...pr.w]; state.trustWeight = 0;
    document.getElementById("wTrust").value = 0; document.getElementById("wTrustVal").textContent = "0%";
    renderWeightsGrid(); applyFiltersAndRender();
  });
  document.getElementById("btnFavFilter").addEventListener("click", e => {
    state.onlyFav = !state.onlyFav; e.currentTarget.classList.toggle("gold-active", state.onlyFav); applyFiltersAndRender();
  });
  document.getElementById("btnMethodology").addEventListener("click", openMethodologyModal);
  document.getElementById("btnWeightsMethodology").addEventListener("click", openMethodologyModal);
  document.getElementById("btnAudit").addEventListener("click", openAuditModal);
}

function resetFilters() {
  state.store = "ALL"; state.segment = "ALL_MAIN"; state.f1 = "ALL"; state.f2 = "ALL"; state.f3 = "ALL";
  state.b1 = false; state.b2 = false; state.onlyTrusted = false; state.onlyFav = false; state.onlyPareto = false;
  state.cleanOnly = true;
  state.minPrice = null; state.maxPrice = null; state.search = "";
  document.getElementById("selF1").value = "ALL";
  document.getElementById("selF2").value = "ALL";
  const sf3 = document.getElementById("selF3"); if (sf3) sf3.value = "ALL";
  document.getElementById("fMinPrice").value = "";
  document.getElementById("fMaxPrice").value = "";
  document.getElementById("fSearch").value = "";
  document.querySelectorAll(".budget-chip").forEach(b => b.classList.toggle("active", !b.dataset.max));
  ["btnB1","btnB2","btnOnlyTrusted","btnFavFilter","btnOnlyPareto"].forEach(id => {
    const el = document.getElementById(id); if (el) el.classList.remove("accent-active","green-active","gold-active","red-active");
  });
  const btnClean = document.getElementById("btnCleanOnly");
  if (btnClean) btnClean.classList.add("green-active");
  applyFiltersAndRender();
}

function renderWeightsGrid() {
  const sum = state.weights.reduce((a, b) => a + b, 0) || 1;
  const critList = (CFG.methodology && CFG.methodology.criteria) || [];
  document.getElementById("weightsGrid").innerHTML = CFG.score_labels.map((lbl, i) => {
    const c = critList[i];
    const tip = c ? `${c.specs} — ${c.anchors}` : "";
    return `
    <div class="w-item">
      <label><span class="${tip ? "has-tip" : ""}" title="${esc(tip)}">${esc(cleanText(lbl))}</span> <span class="wval" id="wv_${i}">${Math.round(state.weights[i] / sum * 100)}%</span></label>
      <input type="range" min="0" max="50" value="${state.weights[i]}" data-wi="${i}" />
    </div>`;
  }).join("");
  document.getElementById("weightsGrid").querySelectorAll("input[data-wi]").forEach(inp => {
    inp.addEventListener("input", () => {
      state.weights[Number(inp.dataset.wi)] = Number(inp.value);
      state.preset = "custom";
      document.querySelectorAll("#presetBar [data-preset]").forEach(b => b.classList.remove("active"));
      const s = state.weights.reduce((a, b) => a + b, 0) || 1;
      state.weights.forEach((v, idx) => { document.getElementById(`wv_${idx}`).textContent = Math.round(v / s * 100) + "%"; });
      applyFiltersAndRender();
    });
  });
}

function renderConstraintBanner() {
  const banner = document.getElementById("presetConstraintBanner");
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
  banner.innerHTML = `<span class="constraint-msg">${svgIcon("lock", 14)}<span><strong>Совместимость «${esc(cleanText(pr.label))}»:</strong> ${esc(note)}${esc(favHiddenNote)}</span></span>
    <button type="button" id="btnClearPresetLock">Снять ограничение</button>`;
  document.getElementById("btnClearPresetLock").addEventListener("click", () => {
    const firstBtn = document.querySelector('#presetBar [data-preset]');
    if (firstBtn) firstBtn.click();
  });
}

function renderStoreBar() {
  const bar = document.getElementById("storeBar");
  if (!HAS_MULTI_STORES) { bar.style.display = "none"; return; }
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
    btn.addEventListener("click", () => { state.store = btn.dataset.store; applyFiltersAndRender(); });
  });
}

function renderSegmentBar() {
  const counts = {};
  let mainCnt = 0;
  const activePr = getActivePreset();
  for (const d of computed) {
    if (!passesClean(d)) continue;
    if (state.store !== "ALL" && d.st !== state.store) continue;
    if (!matchesPresetConstraints(d, activePr)) continue;
    if (d.main) mainCnt++;
    counts[d.seg] = (counts[d.seg] || 0) + 1;
  }
  if (state.segment !== "ALL_MAIN" && !(counts[state.segment] > 0)) {
    state.segment = "ALL_MAIN";
  }
  const bar = document.getElementById("segmentBar");
  const segs = [{ id: "ALL_MAIN", label: cleanText(CFG.all_main_label) }, ...CFG.segments.map(s => ({ id: s.id, label: cleanText(s.label) }))];
  bar.innerHTML = segs.map(s => {
    const cnt = s.id === "ALL_MAIN" ? mainCnt : (counts[s.id] || 0);
    if (s.id !== "ALL_MAIN" && cnt === 0) return "";
    return `<button type="button" class="seg-tab ${state.segment === s.id ? "active" : ""}" data-seg="${esc(s.id)}">${esc(s.label)} <span class="cnt">${cnt}</span></button>`;
  }).join("");
  bar.querySelectorAll(".seg-tab").forEach(btn => {
    btn.addEventListener("click", () => { state.segment = btn.dataset.seg; applyFiltersAndRender(); });
  });
}

function updateFilterToggleBadge() {
  const lbl = document.getElementById("filterToggleLbl");
  const btn = document.getElementById("btnToggleFilters");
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
  const chipMaxMatch = CFG.budget_chips.some(b => Number(b.val) === Number(state.maxPrice));
  if (state.maxPrice != null && state.maxPrice !== "" && !chipMaxMatch) cnt++;
  lbl.textContent = cnt > 0 ? `Фильтры (${cnt})` : "Фильтры";
  const isOpen = document.getElementById("filterBox")?.classList.contains("filters-open");
  btn.classList.toggle("accent-active", Boolean(isOpen || cnt > 0));
}

function applyFiltersAndRender() {
  recomputeScores();
  renderConstraintBanner();
  renderStoreBar();
  renderSegmentBar();
  updateFilterToggleBadge();
  const activePr = getActivePreset();
  const q = state.search.trim().toLowerCase();

  filtered = computed.filter(d => {
    if (state.onlyFav && !state.favorites.has(d.id)) return false;
    if (!passesClean(d) && !state.onlyFav) return false;
    if (state.store !== "ALL" && d.st !== state.store) return false;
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

  // Pareto frontier on filtered
  const sorted = [...filtered].sort((a, b) => a.p - b.p || b.idx - a.idx);
  let maxIdx = -1;
  paretoList = [];
  for (const item of sorted) {
    if (item.idx > maxIdx) {
      item.pareto = true; item.deltaP = 0; paretoList.push(item); maxIdx = item.idx;
    } else {
      item.pareto = false; item.deltaP = Math.round((maxIdx - item.idx) * 10) / 10;
    }
  }

  // Sweet Spot knee
  sweetSpotItem = null;
  if (paretoList.length >= 2) {
    const lps = paretoList.map(d => Math.log10(d.p));
    const idxs = paretoList.map(d => d.idx);
    const minLP = Math.min(...lps), maxLP = Math.max(...lps);
    const minI = Math.min(...idxs), maxI = Math.max(...idxs);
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
  document.getElementById("favCount").textContent = state.favorites.size;
  const subTxt =
    `${AUDIT.clean_main_models.toLocaleString("ru-RU")} чистых из ${AUDIT.total_models.toLocaleString("ru-RU")} моделей` +
    (AUDIT.data_updated_at ? ` · цены на ${AUDIT.data_updated_at}` : "") +
    (AUDIT.summary_note ? ` · ${cleanText(AUDIT.summary_note)}` : "");
  const subEl = document.getElementById("headerSubtitle");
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
    .sort((a, b) => (b.idx - Math.log10(b.p) * 8) - (a.idx - Math.log10(a.p) * 8))[0]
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
    const revBit = item.rev > 0 ? `<span class="rev-inline" style="flex-shrink:0;"><span class="star-ico">${svgIcon("star", 12, true)}</span>${item.rat.toFixed(1)} (${item.rev})</span>` : "0 отз.";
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

  const grid = document.getElementById("picksGrid");
  grid.innerHTML =
    cardHTML("gold", "Sweet Spot · колено Парето", "var(--gold)", sweetSpotItem, "Нет моделей", true) +
    cardHTML("blue", "Максимум индекса", "var(--accent)", bestMax, "Нет моделей", false) +
    cardHTML("green", "Народный выбор", "var(--green)", peopleChoice, "Нет моделей с ≥5 отз.", false) +
    `<div class="pick-card static">
      <div class="pick-tag muted">Сводка выборки</div>
      <div class="pick-specs mono">${minP != null ? `${fmtPrice(minP)} – ${fmtPrice(maxP)} ₸` : "Нет диапазона"}</div>
      <div class="pick-meta">
        <div class="pick-price">${filtered.length.toLocaleString("ru-RU")} <span class="unit">моделей</span></div>
        <div class="pick-score pareto-pill">Парето: ${paretoList.length}</div>
      </div>
      <div class="pick-specs mono">Медиана: ${medP ? fmtPrice(medP) + " ₸" : "—"} · ${state.segment === "ALL_MAIN" ? "Все сегменты" : esc(cleanText(state.segment))}</div>
    </div>`;
  grid.querySelectorAll(".pick-card[data-open]").forEach(el => el.addEventListener("click", () => openInspector(el.dataset.open)));
}

function getYVal(d) {
  if (state.yAxis === "idx") return d.idx;
  if (state.yAxis === "tr") return d.tr;
  if (state.yAxis === "m1") return d.m1 || 0;
  if (state.yAxis === "m2") return d.m2 || 0;
  return d.idx;
}

function renderChart() {
  const canvas = document.getElementById("paretoCanvas");
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  canvas.width = rect.width * dpr;
  canvas.height = rect.height * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  const tv = themeVars();
  const W = rect.width, H = rect.height;
  const isNarrow = W < 520;
  const pad = isNarrow ? { l: 42, r: 12, t: 14, b: 36 } : { l: 58, r: 24, t: 20, b: 42 };
  const plotW = W - pad.l - pad.r, plotH = H - pad.t - pad.b;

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
  let minY = Math.min(...yVals), maxY = Math.max(...yVals);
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
    ? pad.l + ((Math.log10(p) - Math.log10(minP)) / (Math.log10(maxP) - Math.log10(minP))) * plotW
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
    const yv = minY + (maxY - minY) * (i / yTickSteps), py = Math.round(yScale(yv)) + 0.5;
    ctx.beginPath(); ctx.moveTo(pad.l, py); ctx.lineTo(W - pad.r, py); ctx.stroke();
    ctx.fillText(Math.round(yv).toString(), pad.l - (isNarrow ? 6 : 10), py + 4);
  }

  // Grid X
  const allTicks = [3000,5000,10000,15000,25000,40000,60000,100000,150000,250000,400000,600000,1000000,1500000,2500000];
  let ticks = state.logScale ? allTicks.filter(t => t >= minP * 0.95 && t <= maxP * 1.04)
    : Array.from({length: isNarrow ? 4 : 6}, (_, i) => Math.round(minP + (maxP - minP) * (i / (isNarrow ? 3 : 5))));
  if (ticks.length < 3) ticks = Array.from({length: isNarrow ? 4 : 5}, (_, i) => Math.round(minP * Math.pow(maxP / minP, i / (isNarrow ? 3 : 4))));
  ctx.textAlign = "center";
  let lastTickX = -999;
  for (const t of ticks) {
    const px = Math.round(xScale(t)) + 0.5;
    if (isNarrow && px - lastTickX < 48) continue;
    lastTickX = px;
    ctx.beginPath(); ctx.moveTo(px, pad.t); ctx.lineTo(px, H - pad.b); ctx.stroke();
    const lbl = t >= 1000000 ? (t / 1000000).toFixed(1) + "M" : Math.round(t / 1000) + "k";
    ctx.fillText(lbl + (isNarrow ? "" : " ₸"), px, H - pad.b + 16);
  }

  // Axis Titles
  const yOpt = CFG.y_axes.find(y => y.id === state.yAxis) || CFG.y_axes[0];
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
      const x = xScale(d.p), y = yScale(getYVal(d));
      plottedPoints.push({ x, y, d, r: 5 });
      const col = CFG.color_map[d.grp] || tv.muted;
      ctx.save();
      if (d.grp === CFG.diamond_group) {
        ctx.translate(x, y); ctx.rotate(Math.PI / 4);
        ctx.globalAlpha = 0.85;
        ctx.fillStyle = col;
        ctx.fillRect(-3.8, -3.8, 7.6, 7.6);
        ctx.globalAlpha = 1;
        ctx.strokeStyle = tv.card; ctx.lineWidth = 0.9; ctx.strokeRect(-3.8, -3.8, 7.6, 7.6);
      } else {
        ctx.beginPath(); ctx.arc(x, y, 3.6, 0, Math.PI * 2);
        ctx.globalAlpha = 0.48;
        ctx.fillStyle = col;
        ctx.fill();
      }
      ctx.restore();
    }
  }

  if (paretoList.length > 1) {
    ctx.save();
    ctx.beginPath();
    paretoList.forEach((d, i) => {
      const x = xScale(d.p), y = yScale(getYVal(d));
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    if (state.yAxis === "idx") {
      ctx.strokeStyle = tv.pareto; ctx.lineWidth = 2;
    } else {
      ctx.setLineDash([5, 4]);
      ctx.strokeStyle = tv.pareto; ctx.globalAlpha = 0.52; ctx.lineWidth = 1.5;
    }
    ctx.stroke();
    ctx.restore();
  }
  for (const d of paretoList) {
    const x = xScale(d.p), y = yScale(getYVal(d));
    plottedPoints.push({ x, y, d, r: 8 });
    const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
    if (isSweet) {
      ctx.save();
      ctx.beginPath(); ctx.arc(x, y, 10.5, 0, Math.PI * 2);
      ctx.globalAlpha = 0.18; ctx.fillStyle = tv.gold; ctx.fill();
      ctx.globalAlpha = 1; ctx.strokeStyle = tv.gold; ctx.lineWidth = 1.6; ctx.stroke();
      ctx.restore();
    }
    ctx.beginPath(); ctx.arc(x, y, 5, 0, Math.PI * 2);
    ctx.fillStyle = isSweet ? tv.gold : tv.pareto; ctx.fill();
    ctx.strokeStyle = tv.card; ctx.lineWidth = 1.6; ctx.stroke();
  }

  const ringSrc = state.onlyPareto ? paretoList : filtered;
  for (const d of ringSrc) {
    if (cmpSet.has(d.id) || state.favorites.has(d.id)) {
      const x = xScale(d.p), y = yScale(getYVal(d));
      ctx.beginPath(); ctx.arc(x, y, 8.5, 0, Math.PI * 2);
      ctx.strokeStyle = cmpSet.has(d.id) ? tv.text : tv.gold;
      ctx.lineWidth = 2;
      ctx.stroke();
    }
  }

  if (state.showLabels && paretoList.length) {
    const placedBoxes = [], labeledCoords = [];
    ctx.font = `500 11px ${tv.fontSans}`;
    const priority = [];
    if (sweetSpotItem) priority.push(sweetSpotItem);
    priority.push(paretoList[paretoList.length - 1]);
    if (paretoList.length > 2) priority.push(paretoList[0]);
    for (let i = paretoList.length - 2; i >= 1; i--) priority.push(paretoList[i]);
    const seen = new Set();

    for (const d of priority) {
      if (seen.has(d.id)) continue; seen.add(d.id);
      const x = xScale(d.p), y = yScale(getYVal(d));
      const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
      const minCoordDist = isNarrow ? 68 : 42;
      if (!isSweet && labeledCoords.some(c => Math.hypot(c.x - x, c.y - y) < minCoordDist)) continue;
      let shortN = d.n.replace(/\s*(черный|белый|серый|серебристый|синий|розовый|золотой|зеленый|фиолетовый|оранжевый|красный)\b/gi, "").trim();
      const maxLen = isNarrow ? 14 : 23;
      if (shortN.length > maxLen) shortN = shortN.slice(0, maxLen - 1) + "…";
      const txt = `${shortN} · ${Math.round(d.p/1000)}k`;
      const tw = ctx.measureText(txt).width + 12, th = 20;
      const cands = [
        { bx: x - tw - 12, by: y - th - 10 }, { bx: x + 12, by: y - th - 10 },
        { bx: x + 12, by: y + 10 }, { bx: x - tw - 12, by: y + 10 },
        { bx: x - tw / 2, by: y - th - 14 }, { bx: x - tw / 2, by: y + 14 },
      ];
      let chosen = null;
      const boxGap = isNarrow ? 12 : 10;
      for (const c of cands) {
        if (c.bx < pad.l + 6 || c.bx + tw > W - pad.r - 4 || c.by < pad.t + 4 || c.by + th > H - pad.b - 4) continue;
        if (!placedBoxes.some(b => !(c.bx + tw + boxGap < b.bx || c.bx > b.bx + b.tw + boxGap || c.by + th + 8 < b.by || c.by > b.by + b.th + 8))) {
          chosen = c; break;
        }
      }
      if (!chosen || placedBoxes.length >= (isNarrow ? 4 : 9)) continue;
      placedBoxes.push({ ...chosen, tw, th }); labeledCoords.push({ x, y });

      ctx.save();
      ctx.beginPath(); ctx.moveTo(x, y);
      ctx.lineTo(chosen.bx + (chosen.bx > x ? 0 : tw), chosen.by + th / 2);
      ctx.strokeStyle = isSweet ? tv.gold : tv.pareto;
      ctx.globalAlpha = 0.55;
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.restore();

      ctx.fillStyle = tv.chartLabelBg;
      ctx.strokeStyle = isSweet ? tv.gold : tv.pareto;
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.roundRect(chosen.bx, chosen.by, tw, th, 6); ctx.fill();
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

// Hover & Click (pointer-aware for touch reliability without sticky hover tooltips)
const canvasEl = document.getElementById("paretoCanvas");
const tooltipEl = document.getElementById("tooltip");
let lastPointerType = "mouse";
function findChartPoint(clientX, clientY, isTouch) {
  const rect = canvasEl.getBoundingClientRect();
  const mx = clientX - rect.left, my = clientY - rect.top;
  const hitRadius = (rect.width < 640 || isTouch) ? 22 : 12;
  const paretoPriorityRadius = (rect.width < 640 || isTouch) ? 24 : 13;
  let best = null, bestDist = hitRadius;
  for (const pt of plottedPoints) {
    const dist = Math.hypot(pt.x - mx, pt.y - my);
    if (dist < bestDist || (pt.d.pareto && dist < paretoPriorityRadius && (!best || !best.d.pareto))) { bestDist = dist; best = pt; }
  }
  return { best, rect };
}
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
    badges += `<span class="tt-badge"><span class="sdot" style="background:${CFG.color_map[d.grp] || "#85858b"};"></span>${esc(cleanText(d.grp))}</span>`;
    if (d.hl) badges += `<span class="tt-badge">${esc(cleanText(d.hl))}</span>`;
    const psuRow = d.psu ? `<span>Блок питания:</span><strong>${d.psu === "встроенный" ? "Встроенный" : (d.psu === "внешний" ? "Внешний" : "Не указано")}${d.psus && d.psu !== "не указано" ? " (" + esc(cleanText(d.psus)) + ")" : ""}</strong>` : "";
    const cm = confMeta(d);
    tooltipEl.innerHTML = `
      <div class="tt-badges">${badges}</div>
      <div class="tt-title">${esc(d.n)}</div>
      <div class="tt-grid">
        <span>Цена:</span><strong class="mono">${fmtPrice(d.p)} ₸</strong>
        <span>Индекс:</span><strong class="mono">${d.idx.toFixed(1)} / 100 ${d.pareto ? "(лидер)" : `(−${d.deltaP} до Парето)`}</strong>
        <span>${esc(cleanText(CFG.cols[0]))}:</span><strong>${esc(cleanText(d.c1) || "—")}</strong>
        <span>${esc(cleanText(CFG.cols[1]))}:</span><strong>${esc(cleanText(d.c2) || "—")}</strong>
        <span>${esc(cleanText(CFG.cols[2]))}:</span><strong>${esc(cleanText(d.c3) || "—")}</strong>
        <span>${esc(cleanText(CFG.cols[3]))}:</span><strong>${esc(cleanText(d.c4) || "—")}</strong>
        ${psuRow}
        <span>Достоверность:</span><strong><span class="sdot" style="background:${cm.dot};margin-right:6px;"></span>${esc(cm.label)}</strong>
        <span>Отзывы:</span><strong class="mono">${d.rev > 0 ? d.rat.toFixed(1) + " (" + d.rev + " отз.)" : "нет"} · доверие ${d.tr}</strong>
      </div>
      <div class="tt-hint">Клик для подробного разбора →</div>`;
    let tx = best.x + 14, ty = best.y - 24;
    if (tx + 328 > rect.width) tx = best.x - 334;
    if (tx < 4) tx = 4;
    if (ty + 240 > rect.height) ty = rect.height - 244;
    if (ty < 4) ty = 4;
    tooltipEl.style.left = tx + "px"; tooltipEl.style.top = ty + "px"; tooltipEl.classList.add("visible");
  } else {
    canvasEl.style.cursor = "crosshair"; tooltipEl.classList.remove("visible");
  }
});
canvasEl.addEventListener("pointerleave", () => { hoveredPoint = null; tooltipEl.classList.remove("visible"); });
canvasEl.addEventListener("click", e => {
  const isTouch = lastPointerType === "touch";
  if (isTouch) tooltipEl.classList.remove("visible");
  const { best } = findChartPoint(e.clientX, e.clientY, isTouch);
  if (best) openInspector(best.d.id);
  else if (hoveredPoint && !isTouch) openInspector(hoveredPoint.d.id);
});

// Table
function getSortedList() {
  const list = state.onlyPareto ? [...paretoList] : [...filtered];
  const dir = state.sortDir === "asc" ? 1 : -1;
  list.sort((a, b) => {
    switch (state.sortBy) {
      case "pareto_first":
        if (a.pareto !== b.pareto) return a.pareto ? -1 : 1;
        return a.p - b.p || b.idx - a.idx;
      case "idx_desc": return b.idx - a.idx || a.p - b.p;
      case "value_desc": return (b.idx / Math.log10(b.p)) - (a.idx / Math.log10(a.p));
      case "price_asc": return a.p - b.p || b.idx - a.idx;
      case "rev_desc": return b.rev - a.rev || b.idx - a.idx;
      case "tr_desc": return b.tr - a.tr || b.idx - a.idx;
      case "n": return a.n.localeCompare(b.n) * dir;
      case "p": return (a.p - b.p) * dir;
      case "idx": return (a.idx - b.idx) * dir;
      case "grp": return a.grp.localeCompare(b.grp) * dir;
      case "c1": return String(a.c1).localeCompare(String(b.c1)) * dir;
      case "c2": return String(a.c2).localeCompare(String(b.c2)) * dir;
      case "c3": return String(a.c3).localeCompare(String(b.c3)) * dir;
      case "c4": return String(a.c4).localeCompare(String(b.c4)) * dir;
      case "rev": return (a.rev - b.rev) * dir;
      default: return a.p - b.p;
    }
  });
  return list;
}

function renderTable() {
  const list = getSortedList();
  const total = list.length;
  const totalPages = Math.max(1, Math.ceil(total / state.pageSize));
  if (state.page > totalPages) state.page = totalPages;
  const start = (state.page - 1) * state.pageSize;
  const slice = list.slice(start, start + state.pageSize);
  const cmpSet = new Set(state.compare);

  document.getElementById("tableCount").textContent =
    `Показано ${total.toLocaleString("ru-RU")} моделей · на границе Парето: ${paretoList.length}`;
  document.getElementById("pageInfo").textContent =
    total ? `Стр. ${state.page} из ${totalPages} (${start + 1}–${Math.min(start + state.pageSize, total)} из ${total})` : "Нет результатов";
  document.getElementById("prevPage").disabled = state.page <= 1;
  document.getElementById("nextPage").disabled = state.page >= totalPages;

  const tbody = document.getElementById("tableBody");
  tbody.innerHTML = slice.map((d, idx) => {
    const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
    const col = CFG.color_map[d.grp] || "#85858b";
    let tags = "";
    if (HAS_MULTI_STORES && d.st) tags += storeBadge(d);
    if (isSweet) tags += `<span class="tag tag-sweet"><span class="sdot" style="background:var(--gold);"></span>Sweet Spot</span>`;
    if (d.pareto) tags += `<span class="tag tag-pareto"><span class="sdot" style="background:var(--pareto);"></span>Парето</span>`;
    if (d.hl) {
      const hlTxt = cleanText(d.hl);
      const hlCls = /SMR/i.test(hlTxt) ? "tag-warn" : "tag-blue";
      tags += `<span class="tag ${hlCls}">${esc(hlTxt)}</span>`;
    }
    if (d.psu === "встроенный") tags += `<span class="tag tag-psu-in" title="Источник: ${esc(cleanText(d.psus || ''))}">Встр. БП</span>`;
    else if (d.psu === "внешний") tags += `<span class="tag tag-psu-ex" title="Источник: ${esc(cleanText(d.psus || ''))}">Внешн. БП</span>`;
    if (d.cv && d.cv > 1) tags += `<span class="tag tag-dup">${d.cv} цв.</span>`;
    if (d.cf && d.cf !== "high") {
      const cm = confMeta(d);
      tags += `<span class="tag ${cm.cls}" title="${esc(cleanText(d.cfn || ''))}"><span class="sdot" style="background:${cm.dot};"></span>${esc(cm.short)}</span>`;
    }
    if (d.fl && d.fl.some(f => f.includes("scam") || f.includes("fake") || f.includes("fixed"))) {
      tags += `<span class="tag tag-warn">${svgIcon("alert", 12)} аудит</span>`;
    }
    if (d.dup && d.twp) tags += `<span class="tag tag-dup">дубль (есть ${fmtPrice(d.twp)} ₸)</span>`;

    const revCol = `${revStarsHTML(d)}<div style="font-size:12px;color:var(--muted);">дов. ${d.tr}</div>`;
    const smShort = storeMeta(d.st).short;

    return `<tr data-id="${esc(d.id)}" class="${state.activeId === d.id ? "selected-row" : ""}">
      <td class="c-actions" onclick="event.stopPropagation()"><div style="display:flex;gap:4px;">
        <button type="button" class="icon-btn ${cmpSet.has(d.id) ? "cmp-on" : ""}" data-cmp="${esc(d.id)}" title="Сравнить (до 4)" aria-label="Сравнить">${svgIcon("scale", 14)}<span class="mobile-act-lbl">${cmpSet.has(d.id) ? "В сравн." : "Сравнить"}</span></button>
        <button type="button" class="icon-btn ${state.favorites.has(d.id) ? "fav-on" : ""}" data-fav="${esc(d.id)}" title="В избранное" aria-label="В избранное">${svgIcon("star", 14, state.favorites.has(d.id))}<span class="mobile-act-lbl">${state.favorites.has(d.id) ? "В избр." : "Избр."}</span></button>
        <a class="icon-btn mobile-only-link" href="${esc(safeUrl(d.u))}" target="_blank" rel="noopener" aria-label="Открыть на ${esc(storeLabel(d))}">${esc(smShort)} ${svgIcon("ext", 13)}</a>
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
      <td class="c-spec c-s1" data-label="${esc(cleanText(CFG.cols[0]))}" style="max-width:140px;font-weight:500;">${esc(cleanText(d.c1) || "—")}</td>
      <td class="c-spec c-s2" data-label="${esc(cleanText(CFG.cols[1]))}" style="max-width:130px;">${esc(cleanText(d.c2) || "—")}</td>
      <td class="c-spec c-s3" data-label="${esc(cleanText(CFG.cols[2]))}" style="max-width:130px;color:var(--muted);">${esc(cleanText(d.c3) || "—")}</td>
      <td class="c-spec c-s4" data-label="${esc(cleanText(CFG.cols[3]))}" style="max-width:130px;color:var(--muted);">${esc(cleanText(d.c4) || "—")}</td>
      <td class="num c-rev">${revCol}</td>
    </tr>`;
  }).join("");

  tbody.querySelectorAll("tr[data-id]").forEach(tr => tr.addEventListener("click", () => openInspector(tr.dataset.id)));
  tbody.querySelectorAll("button[data-cmp]").forEach(b => b.addEventListener("click", () => toggleCompare(b.dataset.cmp)));
  tbody.querySelectorAll("button[data-fav]").forEach(b => b.addEventListener("click", () => toggleFav(b.dataset.fav)));
}

// Inspector Drawer
function openInspector(id) {
  const d = computed.find(x => x.id === id);
  if (!d) return;
  state.activeId = id;
  const { hw, tr } = getNormalizedWeights();
  const isCmp = state.compare.includes(id), isFav = state.favorites.has(id);
  const isSweet = sweetSpotItem && d.id === sweetSpotItem.id;
  const col = CFG.color_map[d.grp] || "#85858b";

  let badges = `${storeBadge(d)}<span class="cat-pill"><span class="sdot" style="background:${col};"></span>${esc(cleanText(d.grp))}</span>`;
  badges += `<span class="tag">${esc(cleanText(d.seg))}</span>`;
  if (isSweet) badges += `<span class="tag tag-sweet"><span class="sdot" style="background:var(--gold);"></span>Sweet Spot</span>`;
  if (d.pareto) badges += `<span class="tag tag-pareto"><span class="sdot" style="background:var(--pareto);"></span>Парето</span>`;
  if (d.hl) badges += `<span class="tag ${/SMR/i.test(cleanText(d.hl)) ? "tag-warn" : "tag-blue"}">${esc(cleanText(d.hl))}</span>`;
  const cm = confMeta(d);
  badges += `<span class="tag ${cm.cls}" title="${esc(cleanText(d.cfn || ''))}"><span class="sdot" style="background:${cm.dot};"></span>Достоверность: ${esc(cm.label)}</span>`;
  document.getElementById("insBadges").innerHTML = badges;
  document.getElementById("insTitle").textContent = d.n;
  document.getElementById("insSub").textContent =
    `${fmtPrice(d.p)} ₸ · индекс ${d.idx.toFixed(1)} / 100 · доверие ${d.tr}/100 (${d.rev > 0 ? d.rat.toFixed(1) + ", " + d.rev + " отз." : "нет отзывов"})` +
    (d.cfn ? ` · ${cleanText(d.cfn)}` : "");

  let alerts = "";
  if (d.fl && d.fl.length) {
    const isWarn = d.fl.some(f => f.includes("scam") || f.includes("fake") || f.includes("fixed") || f.includes("mismatch"));
    alerts += `<div class="alert-box ${isWarn ? "" : "info"}"><strong>Заметки очистки данных</strong>` +
      d.fl.map(f => `<div>• ${esc(cleanText(CFG.flag_text[f] || f))}</div>`).join("") + `</div>`;
  }
  if (d.dup && d.twp) {
    alerts += `<div class="alert-box"><div><strong>Есть карточка этой модели дешевле: ${fmtPrice(d.twp)} ₸</strong> (экономия ${fmtPrice(d.p - d.twp)} ₸)</div></div>`;
  }

  const critList = (CFG.methodology && CFG.methodology.criteria) || [];
  let bdHTML = CFG.score_labels.map((lbl, i) => {
    const val = d.s[i] || 0;
    const contrib = (val * hw[i]).toFixed(1), wp = Math.round(hw[i] * 100);
    const c = critList[i];
    const tip = c ? `${c.specs} · ${c.anchors}` : "";
    return `<div class="bd-row">
      <span class="${tip ? "has-tip" : ""}" style="color:var(--text-2);font-weight:500;" title="${esc(tip)}">${esc(cleanText(lbl))}</span>
      <div class="bd-track"><div class="bd-fill" style="width:${Math.min(100, val)}%"></div></div>
      <span class="num" style="text-align:right;font-weight:500;">${val.toFixed(0)}</span>
      <span class="num" style="color:var(--muted);text-align:right;">+${contrib} (${wp}%)</span>
    </div>`;
  }).join("");
  if (tr > 0) {
    bdHTML += `<div class="bd-row">
      <span style="color:var(--green);font-weight:500;">Доверие / Отзывы</span>
      <div class="bd-track"><div class="bd-fill" style="width:${d.tr}%;background:var(--green);"></div></div>
      <span class="num" style="text-align:right;font-weight:500;">${d.tr.toFixed(0)}</span>
      <span class="num" style="color:var(--green);text-align:right;">+${(d.tr*tr).toFixed(1)} (${Math.round(tr*100)}%)</span>
    </div>`;
  }

  const specsHTML = (d.sp || []).map(([k, v]) => {
    const cv = cleanText(v);
    return `<div class="spec-item" ${cv.length > 48 ? 'style="grid-column:1 / -1;"' : ''}>
      <div class="sl">${esc(cleanText(k))}</div><div class="sv" ${cv.length > 70 ? 'style="font-weight:400;"' : ''}>${esc(cv)}</div>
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
      (state.store === "ALL" || x.st === state.store) &&
      x.p >= d.p * 0.78 &&
      x.p <= d.p * 1.22
    )
    .sort((a, b) => (b.seg === d.seg ? 3 : 0) + b.idx - ((a.seg === d.seg ? 3 : 0) + a.idx))
    .slice(0, 4);
  const altsHTML = alts.length ? alts.map(a => `
    <div class="alt-item" data-open="${esc(a.id)}">
      <div style="min-width:0;">
        <div style="font-weight:600;font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;display:flex;align-items:center;gap:6px;">${storeBadge(a)}<span style="overflow:hidden;text-overflow:ellipsis;">${esc(a.n)}</span></div>
        <div style="font-size:12px;color:var(--muted);display:flex;align-items:center;gap:4px;flex-wrap:wrap;">${esc(cleanText(a.grp))} · ${esc(cleanText(a.c1))} · ${esc(cleanText(a.c2))} · ${a.rev > 0 ? a.rat.toFixed(1) + " (" + a.rev + ")" : "0 отз."}</div>
      </div>
      <div style="text-align:right;flex-shrink:0;">
        <div class="num" style="font-weight:500;font-size:12.5px;">${fmtPrice(a.p)} ₸</div>
        <div class="num" style="font-size:12px;font-weight:500;color:${a.idx >= d.idx ? "var(--green)" : "var(--muted)"};">${a.idx.toFixed(1)} / 100</div>
      </div>
    </div>`).join("") : `<div style="font-size:12px;color:var(--muted);">Нет совместимых альтернатив в ±22% по цене</div>`;

  const sm = storeMeta(d.st);
  const openStyle = (HAS_MULTI_STORES && d.st && sm.short !== "Kaspi") ? ` style="background:${sm.bg};color:#fff;"` : "";
  document.getElementById("insBody").innerHTML = `
    <div class="cta-row">
      <a class="btn-primary"${openStyle} href="${esc(safeUrl(d.u))}" target="_blank" rel="noopener">Открыть на ${esc(storeLabel(d))} ↗</a>
      <button type="button" class="pill-btn ${isCmp ? "accent-active" : ""}" id="insCmpBtn">${svgIcon("scale", 14)} ${isCmp ? "В сравнении" : "К сравнению"}</button>
      <button type="button" class="pill-btn ${isFav ? "gold-active" : ""}" id="insFavBtn">${svgIcon("star", 14, isFav)} ${isFav ? "В избранном" : "В избранное"}</button>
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

  document.getElementById("insCmpBtn").addEventListener("click", () => { toggleCompare(id); openInspector(id); });
  document.getElementById("insFavBtn").addEventListener("click", () => { toggleFav(id); openInspector(id); });
  document.getElementById("insMethBtn").addEventListener("click", openMethodologyModal);
  document.getElementById("insBody").querySelectorAll(".alt-item[data-open]").forEach(el => el.addEventListener("click", () => openInspector(el.dataset.open)));
  document.getElementById("drawerBackdrop").classList.add("open");
  document.getElementById("inspectorDrawer").classList.add("open");
  renderTable();
}

function closeInspector() {
  state.activeId = null;
  document.getElementById("drawerBackdrop").classList.remove("open");
  document.getElementById("inspectorDrawer").classList.remove("open");
  renderTable();
}

function toggleFav(id) {
  if (state.favorites.has(id)) state.favorites.delete(id); else state.favorites.add(id);
  saveLS(LS_FAV, [...state.favorites]);
  document.getElementById("favCount").textContent = state.favorites.size;
  if (state.onlyFav) applyFiltersAndRender(); else { renderChart(); renderTable(); }
}

function toggleCompare(id) {
  const idx = state.compare.indexOf(id);
  if (idx >= 0) state.compare.splice(idx, 1);
  else { if (state.compare.length >= 4) state.compare.shift(); state.compare.push(id); }
  saveLS(LS_CMP, state.compare);
  renderCompareTray(); renderChart(); renderTable();
}

function renderCompareTray() {
  const tray = document.getElementById("compareTray");
  if (!state.compare.length) { tray.classList.remove("visible"); return; }
  tray.classList.add("visible");
  document.getElementById("compareChips").innerHTML = state.compare.map(id => {
    const d = computed.find(x => x.id === id);
    return d ? `<div class="cmp-chip"><span title="${esc(d.n)}">${esc(d.n)}</span><button type="button" data-rm="${esc(id)}" aria-label="Убрать">${svgIcon("x", 12)}</button></div>` : "";
  }).join("");
  document.getElementById("btnOpenCompare").textContent = `Сравнить (${state.compare.length})`;
  tray.querySelectorAll("button[data-rm]").forEach(b => b.addEventListener("click", () => toggleCompare(b.dataset.rm)));
}

function openCompareModal() {
  const items = state.compare.map(id => computed.find(x => x.id === id)).filter(Boolean);
  if (!items.length) return;
  const rows = [
    ...(HAS_MULTI_STORES ? [{ lbl: "Магазин", get: () => 0, fmt: d => `${storeBadge(d)} <strong style="font-weight:500;">${esc(storeLabel(d))}</strong>`, best: null }] : []),
    { lbl: "Цена", get: d => d.p, fmt: d => `<span class="num" style="font-weight:600;">${fmtPrice(d.p)} ₸</span>`, best: "min" },
    { lbl: "Индекс (текущий пресет)", get: d => d.idx, fmt: d => `<span class="num" style="font-weight:600;">${d.idx.toFixed(1)}</span> / 100`, best: "max" },
    { lbl: "Доверие / Отзывы", get: d => d.tr, fmt: d => `<span class="num">${d.tr}/100</span> (${d.rev > 0 ? d.rat.toFixed(1) + ", " + d.rev + " отз." : "0 отз."})`, best: "max" },
    { lbl: "Достоверность спек", get: d => d.cfp || 90, fmt: d => { const cm = confMeta(d); return `<span class="sdot" style="background:${cm.dot};margin-right:6px;"></span>${esc(cm.label)}${d.cfn ? `<div style="font-size:12px;color:var(--muted);margin-top:2px;">${esc(cleanText(d.cfn))}</div>` : ""}`; }, best: "max" },
    { lbl: "Сегмент / Группа", get: () => 0, fmt: d => `${esc(cleanText(d.seg))} · ${esc(cleanText(d.grp))}`, best: null },
    { lbl: cleanText(CFG.cols[0]), get: () => 0, fmt: d => esc(cleanText(d.c1) || "—"), best: null },
    { lbl: cleanText(CFG.cols[1]), get: () => 0, fmt: d => esc(cleanText(d.c2) || "—"), best: null },
    { lbl: cleanText(CFG.cols[2]), get: () => 0, fmt: d => esc(cleanText(d.c3) || "—"), best: null },
    { lbl: cleanText(CFG.cols[3]), get: () => 0, fmt: d => esc(cleanText(d.c4) || "—"), best: null },
    ...(items.some(d => d.psu) ? [{
      lbl: "Блок питания",
      get: d => d.psu === "встроенный" ? 2 : (d.psu === "не указано" ? 1 : 0),
      fmt: d => (d.psu === "встроенный" ? "<strong>Встроенный</strong>" : (d.psu === "внешний" ? "Внешний" : "Не указано")) + (d.psus && d.psu !== "не указано" ? `<div style="font-size:12px;color:var(--muted);">${esc(cleanText(d.psus))}</div>` : ""),
      best: "max"
    }] : []),
    ...CFG.score_labels.map((sl, i) => ({
      lbl: `Балл: ${cleanText(sl)}`, get: d => d.s[i] || 0, fmt: d => `<span class="num" style="font-weight:500;">${(d.s[i] || 0).toFixed(0)}</span> / 100`, best: "max"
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
  document.getElementById("compareBody").innerHTML = `<div class="compare-table-wrap"><table class="cmp-table"><thead><tr><th>Параметр</th>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
  document.getElementById("compareModal").classList.add("open");
  document.body.classList.add("modal-open");
}

function closeModals() {
  document.getElementById("compareModal").classList.remove("open");
  document.getElementById("auditModal").classList.remove("open");
  document.getElementById("methodologyModal").classList.remove("open");
  document.body.classList.remove("modal-open");
}

function openAuditModal() {
  const c = AUDIT.counts || {};
  const bd = AUDIT.breakdown || { errors: 0, inferred: 0, duplicates: 0, separated: 0, by_bucket: {} };
  const cs = AUDIT.confidence_summary || {};
  const topKpis = `
    <div class="audit-grid">
      <div class="audit-stat err"><div class="av">${(bd.errors || 0).toLocaleString("ru-RU")}</div><div class="al">Ошибки, скам, опасные и опечатки</div></div>
      <div class="audit-stat inf"><div class="av">${(bd.inferred || 0).toLocaleString("ru-RU")}</div><div class="al">Восстановлено / нормализовано эвристиками</div></div>
      <div class="audit-stat dup"><div class="av">${(bd.duplicates || 0).toLocaleString("ru-RU")}</div><div class="al">Дубликатов карточек отсеяно</div></div>
      <div class="audit-stat"><div class="av">${(bd.separated || 0).toLocaleString("ru-RU")}</div><div class="al">Вынесено в отдельные сегменты</div></div>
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
        entries.map(([k, v]) => `<div class="audit-stat ${cls}"><div class="av">${v}</div><div class="al">${esc(cleanText(CFG.audit_labels[k] || CFG.flag_text[k] || k))}</div></div>`).join("") +
        `</div>`;
    }
  } else {
    detailGrid = `<div class="audit-grid">` + Object.entries(c).map(([k, v]) =>
      `<div class="audit-stat"><div class="av">${v}</div><div class="al">${esc(cleanText(CFG.audit_labels[k] || CFG.flag_text[k] || k))}</div></div>`
    ).join("") + `</div>`;
  }

  const exHtml = Object.entries(AUDIT.examples || {}).filter(([, arr]) => arr && arr.length).map(([k, arr]) => `
    <div style="margin-bottom:12px;">
      <div style="font-weight:600;font-size:12.5px;margin-bottom:8px;">${esc(cleanText(CFG.flag_text[k] || CFG.audit_labels[k] || k))} <span class="num" style="color:var(--muted);">(${c[k] || arr.length})</span></div>
      <div style="display:flex;flex-direction:column;gap:4px;">
        ${arr.slice(0, 6).map(e => `<div class="audit-ex-row">
          <span><strong style="font-weight:500;">${esc(e.name)}</strong> — <span style="color:var(--muted);">${esc(cleanText(e.detail))}</span></span>
          <span class="num" style="font-weight:500;">${fmtPrice(e.price)} ₸</span>
        </div>`).join("")}
      </div>
    </div>`).join("");
  document.getElementById("auditBody").innerHTML = `${topKpis}${detailGrid}${exHtml || '<div style="color:var(--muted);">Аномалий не зафиксировано.</div>'}`;
  document.getElementById("auditModal").classList.add("open");
  document.body.classList.add("modal-open");
}

function openMethodologyModal() {
  const m = CFG.methodology || {};
  const crits = m.criteria || [];
  const { hw, tr } = getNormalizedWeights();
  const activePr = getActivePreset();
  const prName = activePr ? cleanText(activePr.label) : "Свои веса";
  const trPct = Math.round(tr * 100);
  const formulaStr = trPct > 0
    ? `Индекс = Σ (Балл_i × Вес_i) + Доверие × ${trPct}%`
    : "Индекс = Σ (Балл критерия_i × Вес_i)";

  document.getElementById("methTitle").textContent = `Как формируется индекс — ${cleanText(CFG.title)}`;

  const formulaHtml = `
    <div class="meth-formula">
      <div class="meth-formula-top">
        <span class="meth-code">${esc(formulaStr)}</span>
        <span class="tag tag-blue">Пресет: ${esc(prName)}</span>
        <span class="tag tag-green">${svgIcon("check", 12)} Цена не входит в индекс</span>
      </div>
      <div class="meth-summary">${esc(m.summary || "Взвешенная сумма 8 независимых критериев качества (0–100). Цена вынесена на ось X карты Парето.")}</div>
    </div>`;

  let rowsHtml = CFG.score_labels.map((lbl, i) => {
    const c = crits[i] || {};
    const wp = Math.round(hw[i] * 100);
    const wtCls = wp === 0 ? "zero" : (wp >= 18 ? "hi" : "");
    return `
      <div class="meth-row">
        <div class="meth-row-head">
          <div class="meth-row-title">
            <span>${i + 1}. ${esc(cleanText(lbl))}</span>
            ${c.specs ? `<span class="meth-specs">${esc(c.specs)}</span>` : ""}
          </div>
          <span class="meth-wt ${wtCls}" data-meth-wt="${wp}">Вес сейчас: ${wp}%</span>
        </div>
        ${c.how ? `<div class="meth-how">${esc(c.how)}</div>` : ""}
        ${c.anchors ? `<div class="meth-anchors"><strong>Опорные точки 0–100:</strong> ${esc(c.anchors)}</div>` : ""}
      </div>`;
  }).join("");

  if (trPct > 0) {
    rowsHtml += `
      <div class="meth-row trust">
        <div class="meth-row-head">
          <div class="meth-row-title">
            <span>9. Доверие / Отзывы (ползунок в «Весах»)</span>
            <span class="meth-specs">Рейтинг + число отзывов + эшелон бренда − штрафы аудита</span>
          </div>
          <span class="meth-wt trust" data-meth-wt="${trPct}">Вес сейчас: ${trPct}%</span>
        </div>
        <div class="meth-how">Байесовское сглаживание рейтинга по числу отзывов + репутация бренда, минус штрафы за сработавшие флаги очистки данных.</div>
        <div class="meth-anchors"><strong>Опорные точки 0–100:</strong> Скам/опасно ≤ 20 · Без отзывов ≈ 55–68 · Много хороших отзывов + бренд = 88–100</div>
      </div>`;
  }

  const footHtml = `
    <div class="meth-foot">
      ${m.sources ? `<div><strong>Источники данных:</strong> ${esc(m.sources)}</div>` : ""}
      ${m.anti_fake ? `<div><strong>Защита от маркетинговых искажений:</strong> ${esc(m.anti_fake)}</div>` : ""}
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:4px;">
        <button type="button" class="btn-sm" id="btnMethToWeights">${svgIcon("sliders", 14)} Настроить веса</button>
        <button type="button" class="btn-sm" id="btnMethToAudit">${svgIcon("shield", 14)} Открыть аудит</button>
      </div>
    </div>`;

  document.getElementById("methBody").innerHTML = `${formulaHtml}<div class="meth-list">${rowsHtml}</div>${footHtml}`;
  document.getElementById("btnMethToWeights").addEventListener("click", () => {
    closeModals();
    closeInspector();
    const p = document.getElementById("weightsPanel");
    p.classList.add("open");
    document.getElementById("btnWeights").classList.add("accent-active");
    p.scrollIntoView({ behavior: "smooth", block: "nearest" });
  });
  document.getElementById("btnMethToAudit").addEventListener("click", () => {
    closeModals();
    openAuditModal();
  });
  document.getElementById("methodologyModal").classList.add("open");
  document.body.classList.add("modal-open");
}

// Global UI Listeners
document.getElementById("btnLogScale").addEventListener("click", e => { state.logScale = !state.logScale; e.currentTarget.classList.toggle("accent-active", state.logScale); renderChart(); });
document.getElementById("btnShowLabels").addEventListener("click", e => { state.showLabels = !state.showLabels; e.currentTarget.classList.toggle("accent-active", state.showLabels); renderChart(); });
document.getElementById("btnOnlyPareto").addEventListener("click", e => { state.onlyPareto = !state.onlyPareto; e.currentTarget.classList.toggle("red-active", state.onlyPareto); renderChart(); renderTable(); });
document.getElementById("fSort").addEventListener("change", e => { state.sortBy = e.target.value; state.page = 1; renderTable(); });
document.getElementById("prevPage").addEventListener("click", () => { if (state.page > 1) { state.page--; renderTable(); } });
document.getElementById("nextPage").addEventListener("click", () => { state.page++; renderTable(); });
document.getElementById("btnCloseDrawer").addEventListener("click", closeInspector);
document.getElementById("drawerBackdrop").addEventListener("click", closeInspector);
document.getElementById("btnOpenCompare").addEventListener("click", openCompareModal);
document.getElementById("btnCloseCompare").addEventListener("click", closeModals);
document.getElementById("compareModal").addEventListener("click", e => { if (e.target.id === "compareModal") closeModals(); });
document.getElementById("btnCloseAudit").addEventListener("click", closeModals);
document.getElementById("auditModal").addEventListener("click", e => { if (e.target.id === "auditModal") closeModals(); });
document.getElementById("btnCloseMeth").addEventListener("click", closeModals);
document.getElementById("methodologyModal").addEventListener("click", e => { if (e.target.id === "methodologyModal") closeModals(); });
document.getElementById("btnClearCompare").addEventListener("click", () => { state.compare = []; saveLS(LS_CMP, []); renderCompareTray(); renderChart(); renderTable(); });
document.addEventListener("keydown", e => {
  if (e.key === "Escape") {
    closeInspector();
    closeModals();
  }
});
document.getElementById("btnExportCsv").addEventListener("click", () => {
  const list = getSortedList();
  const hasPsu = list.some(d => d.psu);
  const header = [...(HAS_MULTI_STORES ? ["Магазин"] : []), "Модель","Бренд","Сегмент","Группа","Цена","Индекс","Парето","Доверие","Отзывы","Рейтинг",...CFG.cols,...(hasPsu ? ["Блок_питания","Источник_БП"] : []),"Ссылка"];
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
  const a = document.createElement("a"); a.href = blobUrl;
  a.download = `kaspi_${CFG.slug}_${state.preset}.csv`; a.click();
  setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);
});
window.addEventListener("resize", () => renderChart());

// Boot
(function scrollActiveNav() {
  const nav = document.getElementById("studioNavLinks");
  const active = nav && nav.querySelector(".studio-link.active");
  if (nav && active && nav.scrollWidth > nav.clientWidth + 1) {
    nav.scrollLeft = Math.max(0, active.offsetLeft - nav.offsetLeft - (nav.clientWidth - active.offsetWidth) / 2);
  }
})();
buildStaticUI();
renderWeightsGrid();
applyFiltersAndRender();
</script>
</body>
</html>
"""

HUB_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="ru" data-theme="light" data-font="plex">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<meta name="theme-color" content="#fafafa" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#141416" media="(prefers-color-scheme: dark)">
<title>Kaspi Tech Studio — Каталог и бенчмарк техники (16 категорий)</title>
<script>
(function(){
  try {
    var t = localStorage.getItem("kts_theme");
    if (t !== "light" && t !== "dark") {
      t = (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) ? "dark" : "light";
    }
    var f = localStorage.getItem("kts_font");
    if (f !== "plex" && f !== "inter") f = "plex";
    document.documentElement.dataset.theme = t;
    document.documentElement.dataset.font = f;
  } catch (e) {
    document.documentElement.dataset.theme = "light";
    document.documentElement.dataset.font = "plex";
  }
})();
</script>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap" />
<style>
  :root, [data-font="plex"] {
    --font-sans: "IBM Plex Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    --font-mono: "IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  [data-font="inter"] {
    --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  :root, [data-theme="light"] {
    --bg: #fafafa;
    --card: #ffffff;
    --card-soft: #f4f4f5;
    --raised: #f4f4f5;
    --border: rgba(23,23,23,0.08);
    --border-strong: rgba(23,23,23,0.16);
    --text: #171717;
    --text-2: #525252;
    --muted: #737373;
    --accent: #1d4ed8;
    --accent-ink: #1e40af;
    --accent-soft: rgba(29,78,216,0.08);
    --accent-border: rgba(29,78,216,0.24);
    --btn-on-accent: #ffffff;
    --pareto: #dc2626;
    --pareto-soft: rgba(220,38,38,0.08);
    --pareto-border: rgba(220,38,38,0.24);
    --gold: #b45309;
    --gold-soft: rgba(180,83,9,0.08);
    --gold-border: rgba(180,83,9,0.24);
    --green: #16a34a;
    --green-soft: rgba(22,163,74,0.08);
    --nav-bg: #ffffff;
    --nav-fg: #525252;
    --nav-border: rgba(23,23,23,0.08);
    --shadow-sm: 0 1px 2px rgba(0,0,0,0.05);
    --shadow-md: 0 8px 24px rgba(0,0,0,0.06);
    --ease: cubic-bezier(0.22, 1, 0.36, 1);
  }
  [data-theme="dark"] {
    --bg: #141415;
    --card: #1c1c1e;
    --card-soft: #242427;
    --raised: #242427;
    --border: rgba(244,244,245,0.08);
    --border-strong: rgba(244,244,245,0.16);
    --text: #f4f4f5;
    --text-2: #a1a1a6;
    --muted: #85858b;
    --accent: #60a5fa;
    --accent-ink: #93c5fd;
    --accent-soft: rgba(96,165,250,0.14);
    --accent-border: rgba(96,165,250,0.30);
    --btn-on-accent: #141415;
    --pareto: #f87171;
    --pareto-soft: rgba(248,113,113,0.14);
    --pareto-border: rgba(248,113,113,0.30);
    --gold: #e5a93c;
    --gold-soft: rgba(229,169,60,0.14);
    --gold-border: rgba(229,169,60,0.30);
    --green: #4cc38a;
    --green-soft: rgba(76,195,138,0.14);
    --nav-bg: #18181a;
    --nav-fg: #a1a1a6;
    --nav-border: rgba(244,244,245,0.08);
    --shadow-sm: none;
    --shadow-md: 0 8px 24px rgba(0,0,0,0.35);
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { overflow-x: hidden; }
  body {
    font-family: var(--font-sans);
    background: var(--bg);
    color: var(--text);
    line-height: 1.48;
    -webkit-font-smoothing: antialiased;
    padding-bottom: 48px;
  }
  :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  svg { flex-shrink: 0; }

  /* Global Studio Top Navigation */
  .studio-nav {
    background: var(--nav-bg);
    color: var(--nav-fg);
    border-bottom: 1px solid var(--nav-border);
    padding: 0 16px;
    height: 40px;
    display: flex;
    align-items: center;
  }
  .studio-nav-inner {
    max-width: 1460px;
    width: 100%;
    margin: 0 auto;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    min-width: 0;
  }
  .studio-brand {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    white-space: nowrap;
    flex-shrink: 0;
    font-weight: 600;
    font-size: 12px;
    color: var(--text);
    text-decoration: none;
  }
  .studio-brand-dot {
    width: 20px;
    height: 20px;
    border-radius: 6px;
    background: var(--text);
    color: var(--bg);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 500;
  }
  .studio-links {
    display: flex;
    align-items: center;
    gap: 2px;
    min-width: 0;
    flex: 1;
    overflow-x: auto;
    scrollbar-width: none;
    justify-content: center;
  }
  .studio-links::-webkit-scrollbar { display: none; }
  .studio-link {
    color: var(--nav-fg);
    text-decoration: none;
    font-size: 12px;
    font-weight: 500;
    padding: 4px 6px;
    border-radius: 6px;
    white-space: nowrap;
    flex-shrink: 0;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    transition: background-color 150ms var(--ease), color 150ms var(--ease);
  }
  .studio-link:hover { background: var(--raised); color: var(--text); }
  .studio-link.active { background: var(--text); color: var(--bg); }
  .studio-link .nav-ico { display: none; width: 13px; height: 13px; }
  .studio-link.nav-pin .nav-ico { display: inline-flex; }
  @media (min-width: 1680px) {
    .studio-link .nav-ico { display: inline-flex; }
  }
  .nav-tools { display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0; }
  .nav-tool-btn {
    height: 28px;
    padding: 0 8px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--text-2);
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 4px;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .nav-tool-btn:hover { border-color: var(--border-strong); color: var(--text); background: var(--raised); }
  .nav-tool-btn.mono { font-family: var(--font-mono); }
  .nav-tool-btn.icon-only { width: 28px; padding: 0; }
  .font-lbl-short { display: none; }

  /* Flat Laboratory Hero */
  .hero {
    background: var(--card);
    border-bottom: 1px solid var(--border);
    padding: 28px 20px 24px;
  }
  .hero-inner { max-width: 1460px; margin: 0 auto; }
  .hero-badge {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 500;
    color: var(--text-2);
    background: var(--card-soft);
    border: 1px solid var(--border);
    padding: 2px 8px;
    border-radius: 6px;
    margin-bottom: 12px;
  }
  .hero h1 {
    font-size: 28px;
    font-weight: 600;
    letter-spacing: -0.025em;
    color: var(--text);
    line-height: 1.2;
    margin-bottom: 8px;
  }
  .hero p { font-size: 14px; color: var(--text-2); max-width: 760px; }
  .hero-stats {
    display: grid;
    grid-template-columns: repeat(7, minmax(0, 1fr));
    gap: 8px;
    margin-top: 20px;
  }
  .hs {
    background: var(--card-soft);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px;
    min-width: 0;
  }
  .hs .v {
    font-family: var(--font-mono);
    font-size: 20px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
    color: var(--text);
    line-height: 1.2;
  }
  .hs .l { font-size: 12px; color: var(--muted); margin-top: 4px; line-height: 1.3; }

  main { max-width: 1460px; margin: 20px auto 0; padding: 0 20px; }

  .global-banner {
    background: var(--card);
    border: 1px solid var(--border);
    border-left: 3px solid var(--accent);
    border-radius: 12px;
    padding: 16px 20px;
    margin-bottom: 16px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 16px;
    flex-wrap: wrap;
    box-shadow: var(--shadow-sm);
  }
  .gb-left { display: flex; align-items: center; gap: 12px; min-width: 0; flex: 1; }
  .gb-icon {
    width: 36px;
    height: 36px;
    border-radius: 8px;
    background: var(--raised);
    border: 1px solid var(--border);
    color: var(--text-2);
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .gb-left h2 { font-size: 16px; font-weight: 600; color: var(--text); letter-spacing: -0.02em; }
  .gb-left p { font-size: 12.5px; color: var(--muted); margin-top: 4px; }

  .cat-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 16px;
  }
  .cat-card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 16px;
    box-shadow: var(--shadow-sm);
    display: flex;
    flex-direction: column;
    gap: 12px;
    min-width: 0;
    transition: border-color 150ms var(--ease), box-shadow 150ms var(--ease);
  }
  .cat-card:hover { border-color: var(--border-strong); box-shadow: var(--shadow-md); }
  .cc-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
  .cc-head { display: flex; align-items: center; gap: 12px; min-width: 0; flex: 1; }
  .cc-icon {
    width: 36px;
    height: 36px;
    border-radius: 8px;
    background: var(--raised);
    border: 1px solid var(--border);
    color: var(--text-2);
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .cc-meta { min-width: 0; }
  .cc-head h2 {
    font-size: 15px;
    font-weight: 600;
    color: var(--text);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .cc-head span {
    font-family: var(--font-mono);
    font-size: 12px;
    font-variant-numeric: tabular-nums;
    color: var(--muted);
    display: block;
  }
  .open-btn {
    background: var(--card-soft);
    border: 1px solid var(--border);
    color: var(--text);
    text-decoration: none;
    font-size: 12px;
    font-weight: 500;
    height: 32px;
    padding: 0 12px;
    border-radius: 8px;
    display: inline-flex;
    align-items: center;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease), opacity 150ms var(--ease);
  }
  .open-btn:hover { background: var(--text); color: var(--bg); border-color: var(--text); }
  .open-btn.primary {
    background: var(--accent);
    border-color: transparent;
    color: var(--btn-on-accent);
  }
  .open-btn.primary:hover { opacity: 0.9; background: var(--accent); color: var(--btn-on-accent); }

  .cc-stats { display: flex; gap: 4px; flex-wrap: wrap; }
  .stat-pill {
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
    background: var(--card-soft);
    border: 1px solid var(--border);
    padding: 0 6px;
    line-height: 22px;
    border-radius: 6px;
    color: var(--text-2);
    display: inline-flex;
    align-items: center;
    gap: 4px;
    white-space: nowrap;
  }
  .stat-pill.red { background: var(--pareto-soft); border-color: var(--pareto-border); color: var(--pareto); }
  .stat-pill.amber { background: var(--gold-soft); border-color: var(--gold-border); color: var(--gold); }
  .sdot { width: 6px; height: 6px; border-radius: 50%; display: inline-block; flex-shrink: 0; }

  .mini-pick {
    background: var(--card-soft);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 12px;
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }
  .mp-lbl {
    font-size: 12px;
    font-weight: 500;
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .mp-lbl.gold { color: var(--gold); }
  .mp-lbl.green { color: var(--green); }
  .mp-row { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; min-width: 0; }
  .mp-name {
    font-size: 12.5px;
    font-weight: 600;
    color: var(--text);
    text-decoration: none;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
  }
  .mp-name:hover { color: var(--accent-ink); text-decoration: underline; }
  .mp-price {
    font-family: var(--font-mono);
    font-size: 12.5px;
    font-weight: 500;
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
    color: var(--text);
  }
  .mp-sub {
    font-size: 12px;
    color: var(--muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .star-ico { color: var(--gold); display: inline-flex; }
  .cc-picks {
    margin-top: auto;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .cc-foot {
    padding-top: 8px;
    border-top: 1px solid var(--border);
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
  }
  .cc-date {
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--muted);
    white-space: nowrap;
  }

  @media (max-width: 1280px) {
    .cat-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .hero-stats { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  }
  @media (max-width: 768px) {
    .studio-nav { height: 44px; padding: 0 10px; }
    .studio-nav-inner { gap: 8px; }
    .studio-links {
      justify-content: flex-start;
      -webkit-overflow-scrolling: touch;
      scroll-snap-type: x proximity;
      padding: 0 14px 0 8px;
      -webkit-mask-image: linear-gradient(to right, transparent 0, #000 10px, #000 calc(100% - 16px), transparent 100%);
      mask-image: linear-gradient(to right, transparent 0, #000 10px, #000 calc(100% - 16px), transparent 100%);
    }
    .studio-link {
      min-height: 36px;
      padding: 0 8px;
      scroll-snap-align: start;
    }
    .nav-tool-btn { height: 36px; min-height: 36px; padding: 0 8px; }
    .nav-tool-btn.icon-only { width: 36px; }
  }
  @media (max-width: 680px) {
    .cat-grid { grid-template-columns: 1fr; gap: 12px; }
    .hero-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; margin-top: 14px; }
    .hero-stats .hs:last-child:nth-child(odd) { grid-column: 1 / -1; }
    .hs { padding: 10px; }
    .hs .v { font-size: 18px; }
    .hero { padding: 16px 12px; }
    .hero h1 { font-size: 21px; }
    .hero p { font-size: 13px; }
    main { margin-top: 14px; padding: 0 12px; }
    .global-banner { flex-direction: column; align-items: stretch; padding: 14px; gap: 12px; }
    .gb-left { align-items: flex-start; }
    .gb-left > div { min-width: 0; }
    .global-banner .open-btn { justify-content: center; width: 100%; min-height: 36px; height: 36px; }
    .cat-card { padding: 14px; }
    .cc-foot { flex-wrap: wrap; gap: 8px; }
    .cc-foot .open-btn { min-height: 36px; height: 36px; }
  }
  @media (max-width: 540px) {
    .font-lbl-full { display: none; }
    .font-lbl-short { display: inline; }
  }
  @media (max-width: 520px) {
    .studio-brand > span:last-child { display: none; }
  }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { transition-duration: 0.01ms !important; }
  }
</style>
</head>
<body>
<nav class="studio-nav">
  <div class="studio-nav-inner">
    <a class="studio-brand" href="index.html">
      <span class="studio-brand-dot">K</span>
      <span>Studio</span>
    </a>
    <div class="studio-links" id="studioNavLinks">__STUDIO_NAV_HTML__</div>
    <div class="nav-tools">
      <button type="button" class="nav-tool-btn mono" id="btnFont" title="Переключить пару шрифтов"><span class="font-lbl-full">IBM Plex</span><span class="font-lbl-short">Plex</span></button>
      <button type="button" class="nav-tool-btn icon-only" id="btnTheme" title="Переключить тему" aria-label="Переключить тему"></button>
    </div>
  </div>
</nav>
<section class="hero">
  <div class="hero-inner">
    <div class="hero-badge">Kaspi Tech Studio</div>
    <h1>Каталог и бенчмарк техники Kaspi и DNS</h1>
    <p>Комплектующие ПК, периферия, мобильные устройства и бытовая техника: очищенные характеристики, индекс качества 0–100, аудит аномалий, защита от скама, SMR и опасных БП, границы Парето и сравнение по __CAT_COUNT__ категориям.</p>
    <div class="hero-stats" id="heroStats">__HERO_STATS__</div>
  </div>
</section>
<main>
  __GLOBAL_MONITORS_BANNER__
  <div class="cat-grid">__CAT_CARDS__</div>
</main>
<script>
(function(){
  const SUN = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2m-7.1-17.1 1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4m11.4-11.4 1.4-1.4"/></svg>';
  const MOON = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z"/></svg>';
  function sync() {
    const isDark = document.documentElement.dataset.theme === "dark";
    const bt = document.getElementById("btnTheme");
    const bf = document.getElementById("btnFont");
    if (bt) { bt.innerHTML = isDark ? SUN : MOON; bt.title = isDark ? "Светлая тема" : "Тёмная тема"; }
    if (bf) bf.innerHTML = document.documentElement.dataset.font === "inter" ? "Inter" : '<span class="font-lbl-full">IBM Plex</span><span class="font-lbl-short">Plex</span>';
  }
  sync();
  const bt = document.getElementById("btnTheme");
  if (bt) bt.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("kts_theme", next); } catch {}
    sync();
  });
  const bf = document.getElementById("btnFont");
  if (bf) bf.addEventListener("click", () => {
    const next = document.documentElement.dataset.font === "inter" ? "plex" : "inter";
    document.documentElement.dataset.font = next;
    try { localStorage.setItem("kts_font", next); } catch {}
    sync();
  });
})();
</script>
</body>
</html>
"""


def nav_html(active_slug: str) -> str:
    parts = []
    for item in STUDIO_NAV:
        cls = "studio-link"
        if item["slug"] == active_slug:
            cls += " active"
        if item["slug"] in ("index", "global_monitors"):
            cls += " nav-pin"
        ico = f'<span class="nav-ico">{ui_svg(item["icon"], 13)}</span>'
        parts.append(f'<a class="{cls}" href="{item["file"]}">{ico}<span>{html.escape(strip_emoji(item["label"]))}</span></a>')
    return "".join(parts)


def build_category_page(cfg: dict, records: list[dict], audit: dict) -> Path:
    STUDIO_DIR.mkdir(exist_ok=True)
    slug = cfg["slug"]
    out_path = STUDIO_DIR / f"{slug}.html"
    cfg_with_meth = {**cfg, "methodology": get_methodology(slug)}
    clean_title = strip_emoji(str(cfg["title"]))
    page_html = render_template_single_pass(
        CATEGORY_HTML_TEMPLATE,
        {
            "__PAGE_TITLE__": html.escape(clean_title),
            "__STUDIO_NAV_HTML__": nav_html(slug),
            "__CAT_ICON_SVG__": nav_svg(slug, 18),
            "__CAT_TITLE__": html.escape(clean_title),
            "__ICO_SLIDERS__": ui_svg("sliders", 14),
            "__ICO_BOOK__": ui_svg("book", 14),
            "__ICO_STAR__": ui_svg("star", 14),
            "__ICO_SHIELD__": ui_svg("shield", 14),
            "__ICO_ROTATE__": ui_svg("rotate", 14),
            "__ICO_DOWNLOAD__": ui_svg("download", 14),
            "__ICO_X__": ui_svg("x", 14),
            "__ICO_SCALE__": ui_svg("scale", 14),
            "__CFG_JSON__": safe_json_for_script(cfg_with_meth),
            "__DATA_JSON__": safe_json_for_script(records),
            "__AUDIT_JSON__": safe_json_for_script(audit),
        },
    )
    out_path.write_text(page_html, encoding="utf-8")
    print(f"  Built {out_path} ({len(page_html):,} bytes, {len(records)} records)")
    return out_path


def load_monitors_bundle() -> tuple[dict, list[dict], dict]:
    """Adapt existing cleaned monitors dataset to the unified Studio schema."""
    df = pd.read_csv("kaspi_monitors_analysis.csv")
    with open("kaspi_monitors_audit.json", "r", encoding="utf-8") as f:
        audit = json.load(f)
    raw_extra = {}
    with open("kaspi_monitors_raw.jsonl", "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rec = json.loads(line)
                raw_extra[str(rec["id"])] = {
                    "add": str(rec.get("additionally_raw") or "")[:240],
                    "sync": str(rec.get("sync_tech_raw") or ""),
                }
    dns_mon_raw = DATA_DIR / "dns_monitors_raw.jsonl"
    if dns_mon_raw.exists():
        with open(dns_mon_raw, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    raw_extra[str(rec["id"])] = {
                        "add": str(rec.get("additionally_raw") or "")[:240],
                        "sync": str(rec.get("sync_tech_raw") or ""),
                        "installment_price": rec.get("installment_price"),
                        "installment_note": rec.get("installment_note") or "",
                        "old_price": rec.get("old_price"),
                        "avail": rec.get("avail") or "",
                    }

    records = []
    for _, r in df.iterrows():
        pid = str(r["id"])
        ex = raw_extra.get(pid, {})
        fl = [] if pd.isna(r["data_flags"]) or not str(r["data_flags"]) else str(r["data_flags"]).split(",")
        hz = None if pd.isna(r["refresh_rate_hz"]) else int(round(float(r["refresh_rate_hz"])))
        br = None if pd.isna(r["brightness_cdm2"]) else int(round(float(r["brightness_cdm2"])))
        diag = None if pd.isna(r["diagonal_inch"]) else round(float(r["diagonal_inch"]), 1)
        ppi = None if pd.isna(r["ppi"]) else round(float(r["ppi"]), 1)
        res = "" if pd.isna(r["resolution"]) else str(r["resolution"])
        dm_lbl = "" if pd.isna(r["dual_mode_label"]) else str(r["dual_mode_label"])
        pts = "" if pd.isna(r["ports"]) else str(r["ports"])
        st = "" if pd.isna(r["stand_adjustment"]) else str(r["stand_adjustment"])
        ms = "" if pd.isna(r["matrix_sub"]) else str(r["matrix_sub"])

        hl_parts = []
        if bool(r["is_dual_mode"]):
            hl_parts.append("Dual-Mode")
        if bool(r["has_usbc"]):
            pdw = None if pd.isna(r["pd_watts"]) else int(r["pd_watts"])
            hl_parts.append(f"USB-C {pdw}W" if pdw else "USB-C")

        res_bucket = "5K / 6K" if res.startswith(("5120x2880", "6016x")) else (
            "4K UHD" if res == "3840x2160" else (
                "Ultrawide" if bool(r["is_ultrawide"]) else (
                    "QHD" if res == "2560x1440" else ("Full HD" if res == "1920x1080" else "Прочее")
                )
            )
        )
        c1 = f'{diag}" {res}' + (f" ({ppi} PPI)" if ppi else "")
        c2 = (f"{hz} Гц" if hz else "—") + (" · Dual" if bool(r["is_dual_mode"]) else "")
        c3 = (f"{br} нит ({r['brightness_mode']})" if br else "—")
        c4 = pts.replace("DisplayPort", "DP").replace("Audio 3.5mm", "3.5mm")
        psu = "не указано" if ("psu_type" not in r or pd.isna(r["psu_type"])) else str(r["psu_type"])
        psus = "Не указано" if ("psu_source" not in r or pd.isna(r["psu_source"])) else str(r["psu_source"])
        pwr = "" if ("power_consumption" not in r or pd.isna(r["power_consumption"])) else str(r["power_consumption"])
        wt_kg = None if ("weight_kg" not in r or pd.isna(r["weight_kg"])) else round(float(r["weight_kg"]), 1)
        psu_disp = "Встроенный" if psu == "встроенный" else ("Внешний" if psu == "внешний" else "Не указано")
        if psu != "не указано":
            psu_disp += f" (источник: {psus})"
        if pwr:
            psu_disp += f" · {pwr[:60]}"
        f3_val = "Встроенный" if psu == "встроенный" else ("Внешний" if psu == "внешний" else "Не указано")

        sp = [
            ["Экран и PPI", f'{diag or "—"}″ · {res or "—"} ({ppi or "—"} PPI)'],
            ["Матрица", f"{ms or r['matrix_type']}" + (" · Изогнутый" if bool(r["curved"]) else "")],
            ["Частота", (f"{hz} Гц" if hz else "—") + (f" ({dm_lbl})" if dm_lbl else "")],
            ["Яркость / Контраст", f"{br or '—'} нит ({r['brightness_mode']}) · " + (f"{int(r['contrast_ratio']):,}:1".replace(",", " ") if pd.notna(r["contrast_ratio"]) else "—")],
            ["Отклик / Sync", f"{r['response_time_ms'] if pd.notna(r['response_time_ms']) else '—'} мс" + (f" · {ex['sync']}" if ex.get("sync") else "")],
            ["Блок питания", psu_disp],
            ["Подставка / Вес", st + (" · VESA" if bool(r["has_vesa"]) else "") + (f" · {wt_kg} кг" if wt_kg else "")],
            ["Порты", pts or "—"],
        ]
        store = "Kaspi.kz" if ("store" not in r or pd.isna(r["store"])) else str(r["store"])
        if ex.get("add"):
            extra_lbl = "Дополнительно (DNS)" if store == "DNS-Shop.kz" else "Дополнительно (Kaspi)"
            sp.append([extra_lbl, ex["add"]])
        if ex.get("installment_price"):
            sp.append(["Цена в рассрочку (DNS)", f"{int(ex['installment_price']):,} ₸".replace(",", " ")])
        elif ex.get("installment_note"):
            sp.append(["Условия оплаты (DNS)", str(ex["installment_note"])])
        if ex.get("old_price"):
            sp.append(["Цена до скидки", f"{int(ex['old_price']):,} ₸".replace(",", " ")])
        if ex.get("avail"):
            sp.append(["Наличие (DNS)", str(ex["avail"])])

        rec_item = {
            "id": pid, "st": store, "n": html.unescape(str(r["name"])), "b": "" if pd.isna(r["brand"]) else html.unescape(str(r["brand"])),
            "u": str(r["url"]), "p": int(r["price"]), "main": str(r["device_class"]) == "desktop",
            "seg": str(r["segment"]), "grp": str(r["matrix_type"]),
            "tr": round(float(r["trust_score"]), 1), "susp": bool(r["is_suspicious"]),
            "dup": bool(r["is_duplicate"]), "twp": None if pd.isna(r["cheaper_twin_price"]) else int(r["cheaper_twin_price"]),
            "fl": fl, "rat": round(float(r["rating"]), 1) if pd.notna(r["rating"]) else 0.0,
            "rev": int(r["reviews_count"]) if pd.notna(r["reviews_count"]) else 0,
            "cv": 1, "hl": " · ".join(hl_parts),
            "f1": str(r["matrix_type"]), "f2": res_bucket, "f3": f3_val,
            "psu": psu, "psus": psus,
            "b1": bool(r["has_usbc"]), "b2": bool(r["height_adj"]),
            "m1": hz or 60, "m2": ppi or 90,
            "c1": c1, "c2": c2, "c3": c3, "c4": c4, "sp": sp,
            "s": [
                round(float(r["score_clarity"]), 1), round(float(r["score_panel"]), 1),
                round(float(r["score_refresh"]), 1), round(float(r["score_brightness"]), 1),
                round(float(r["score_size"]), 1), round(float(r["score_motion"]), 1),
                round(float(r["score_ports"]), 1), round(float(r["score_ergonomics"]), 1),
            ],
        }
        cf, cfp, cfn = compute_spec_confidence(rec_item)
        rec_item["cf"], rec_item["cfp"], rec_item["cfn"] = cf, cfp, cfn
        records.append(rec_item)

    store_counts = Counter(x["st"] for x in records)
    has_dns = store_counts.get("DNS-Shop.kz", 0) > 0
    cfg = {
        "slug": "monitors", "title": "Мониторы (Kaspi + DNS)" if has_dns else "Мониторы Kaspi", "icon": "monitors",
        "all_main_label": "Все десктопные",
        "search_placeholder": "Поиск по модели, бренду или характеристикам",
        "score_labels": ["Чёткость (Разр.+PPI)", "Матрица и контраст", "Нативные Гц", "Яркость и HDR", "Диагональ / формат", "Скорость отклика", "Порты и USB-C", "Эргономика ножки"],
        "presets": [
            {"id": "balanced", "label": "Универсальный", "w": [24, 22, 16, 10, 10, 6, 6, 6]},
            {"id": "gaming",   "label": "Киберспорт",    "w": [16, 16, 30,  8,  6, 18, 2, 4]},
            {"id": "hdr",      "label": "HDR / Кино",    "w": [20, 30,  8, 22, 12, 4, 2, 2]},
            {"id": "work",     "label": "Работа / Mac",  "w": [36, 10,  4,  6, 12, 0, 18, 14]},
            {"id": "design",   "label": "Дизайн",        "w": [32, 22,  2, 14,  6, 0, 14, 10]},
        ],
        "segments": [
            {"id": '24" FHD', "label": '24" FHD'}, {"id": '27" QHD', "label": '27" QHD'},
            {"id": "Mini-LED", "label": "Mini-LED"}, {"id": "4K / 5K", "label": "4K / 5K"},
            {"id": "Ultrawide", "label": "Ultrawide"}, {"id": "OLED", "label": "OLED"},
            {"id": "Портативные", "label": "Портативные"}, {"id": "Инфопанели / POS", "label": "POS / Панели"},
        ],
        "budget_chips": [
            {"val": 80000, "label": "до 80k"}, {"val": 150000, "label": "до 150k"},
            {"val": 250000, "label": "до 250k"}, {"val": 400000, "label": "до 400k"}, {"val": 600000, "label": "до 600k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс монитора (0–100)"}, {"id": "m1", "label": "Нативные Гц"},
            {"id": "m2", "label": "Плотность (PPI)"}, {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Матрица", "f2_label": "Разрешение",
        "f3_label": "БП",
        "f3_options": [
            ["ALL", "Любой БП"],
            ["Встроенный", "Только встроенный"],
            ["!Внешний", "Скрыть внешние"],
            ["Внешний", "Только внешний"],
            ["Не указано", "Не указано"],
        ],
        "b1_label": "USB-C", "b2_label": "Регул. высоты",
        "grp_label": "Матрица", "diamond_group": "Mini-LED",
        "cols": ["Экран", "Частота", "Яркость", "Порты"],
        "color_map": {"OLED": "#7c3aed", "Mini-LED": "#d97706", "IPS": "#2563eb", "VA": "#16a34a", "TN": "#85858b"},
        "flag_text": {
            "miniled_rescued": "Скрытый Mini-LED обнаружен по модели/описанию",
            "dual_mode_normalized": "Dual-Mode: частота приведена к нативному разрешению",
            "oled_hdr_peak_normalized": "HDR-пик OLED нормализован к SDR для честного сравнения",
            "dynamic_contrast_fixed": "Исправлен маркетинговый динамический контраст LCD",
            "fake_oled_fixed": "Снята ошибочная метка OLED с дешёвого LCD",
            "fake_brightness_fixed": "Исправлена завышенная яркость LCD",
            "diag_cm_fixed": "Диагональ переведена из сантиметров в дюймы",
            "res_typo_fixed": "Исправлена опечатка разрешения 1980×860",
            "res_aspect_mismatch": "Конфликт 21:9 и 16:9 разрешения",
            "dp_hz_corrected": "Уточнена частота по DisplayPort",
            "datasheet_corrected": "Уточнено по официальной спецификации",
        },
        "audit_labels": {
            "psu_internal_found": "Со встроенным БП определено", "psu_external_found": "С внешним БП определено",
            "miniled_rescued": "Скрытых Mini-LED спасено", "oled_hdr_peak_normalized": "OLED HDR-пиков нормализовано",
            "dual_mode_normalized": "Dual-Mode приведено к натив Гц", "dynamic_contrast_fixed": "Дин. контраст LCD исправлен",
            "fake_oled_fixed": "Фейковых OLED снято", "duplicates_flagged": "Дублей карточек помечено",
            "portable_separated": "Портативных вынесено", "commercial_separated": "POS/панелей отделено",
        },
    }
    mon_conf = Counter(x["cf"] for x in records if x["main"] and not x["susp"] and not x["dup"])
    store_note = f"Kaspi.kz ({store_counts.get('Kaspi.kz', 0)}) + DNS-Shop.kz ({store_counts.get('DNS-Shop.kz', 0)}) · " if has_dns else ""
    audit_norm = {
        "total_models": audit["total_models"],
        "clean_main_models": audit["clean_desktop_models"],
        "pareto_count": audit["pareto_count"],
        "summary_note": f"{store_note}{audit['counts'].get('miniled_rescued', 0)} Mini-LED · {audit['counts'].get('psu_internal_found', 0)} со встр. БП",
        "counts": audit["counts"],
        "breakdown": classify_audit_counts(audit["counts"]),
        "confidence_summary": dict(mon_conf),
        "data_updated_at": get_dataset_freshness("monitors"),
        "examples": audit["examples"],
    }
    return cfg, records, audit_norm


def compute_hub_picks(records: list[dict], weights: list[int]) -> dict:
    s_w = sum(weights) or 1
    nw = [w / s_w for w in weights]
    clean = []
    for d in records:
        if not d["main"] or d["susp"] or d["dup"]:
            continue
        idx = round(sum((d["s"][i] or 0) * nw[i] for i in range(8)), 2)
        clean.append({**d, "idx": idx})
    clean.sort(key=lambda x: (x["p"], -x["idx"]))
    pareto = []
    mx = -1.0
    for item in clean:
        if item["idx"] > mx:
            pareto.append(item)
            mx = item["idx"]

    sweet = None
    if len(pareto) >= 2:
        lps = [math.log10(x["p"]) for x in pareto]
        idxs = [x["idx"] for x in pareto]
        minLP, maxLP = min(lps), max(lps)
        minI, maxI = min(idxs), max(idxs)
        best_k = -999
        for i, d in enumerate(pareto):
            np_v = (lps[i] - minLP) / (maxLP - minLP) if maxLP > minLP else 0
            ni_v = (idxs[i] - minI) / (maxI - minI) if maxI > minI else 1
            rb = 0.06 if d["rev"] >= 15 else (0.03 if d["rev"] >= 4 else 0)
            k = ni_v - 0.72 * np_v + rb
            if k > best_k:
                best_k = k
                sweet = d
    elif pareto:
        sweet = pareto[0]

    reviewed = [d for d in clean if d["rev"] >= 15 and d["rat"] >= 4.7]
    if not reviewed:
        reviewed = [d for d in clean if d["rev"] >= 5]
    people = max(reviewed, key=lambda d: d["idx"] - math.log10(d["p"]) * 8) if reviewed else (pareto[-1] if pareto else None)
    return {"clean_count": len(clean), "pareto_count": len(pareto), "sweet": sweet, "people": people}


def build_all():
    bundles = []

    # 1. Monitors (always present)
    if Path("kaspi_monitors_analysis.csv").exists():
        bundles.append(load_monitors_bundle())

    # 2. All analyzed categories from data/{slug}_studio.json
    for slug in ["cpus", "gpus", "motherboards", "ram", "ssds", "hdds", "psu", "coolers", "cases", "mice", "keyboards", "headphones", "controllers", "smartphones", "tablets", "meat_grinders"]:
        p = DATA_DIR / f"{slug}_studio.json"
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                pack = json.load(f)
            bundles.append((pack["cfg"], pack["records"], pack["audit"]))

    total_analyzed = 0
    total_clean = 0
    total_pareto = 0
    total_errors = 0
    total_inferred = 0
    total_dups = 0
    cards_html = []
    star_mini = f'<span class="star-ico">{ui_svg("star", 12)}</span>'

    for cfg, records, audit in bundles:
        if "breakdown" not in audit:
            audit["breakdown"] = classify_audit_counts(audit.get("counts"))
        build_category_page(cfg, records, audit)
        hp = compute_hub_picks(records, cfg["presets"][0]["w"])
        total_analyzed += audit["total_models"]
        total_clean += hp["clean_count"]
        total_pareto += hp["pareto_count"]
        bd = audit["breakdown"]
        err_cnt = int(bd.get("errors") or 0)
        inf_cnt = int(bd.get("inferred") or 0)
        dup_cnt = int(bd.get("duplicates") or 0)
        total_errors += err_cnt
        total_inferred += inf_cnt
        total_dups += dup_cnt

        def fmt_int(v):
            return f"{int(v):,}".replace(",", " ")

        def fmt_p(v):
            return f"{fmt_int(v)} ₸"

        def pick_block(cls, dot_var, title, it):
            if not it:
                return ""
            st_str = f"{html.escape(str(it['st']))} · " if it.get("st") else ""
            rev_str = f'{star_mini}{it["rat"]:.1f} ({it["rev"]})' if it["rev"] else "без отз."
            sub_txt = f"{st_str}Индекс {it['idx']:.1f} · {html.escape(strip_emoji(it['grp']))} · {html.escape(strip_emoji(it['c1']))}"
            return f"""<div class="mini-pick">
              <div class="mp-lbl {cls}"><span class="sdot" style="background:{dot_var};"></span>{title}</div>
              <div class="mp-row">
                <a class="mp-name" href="{html.escape(safe_http_url(it['u']))}" target="_blank" rel="noopener" title="{html.escape(it['n'])}">{html.escape(it['n'])}</a>
                <span class="mp-price">{fmt_p(it['p'])}</span>
              </div>
              <div class="mp-sub"><span style="overflow:hidden;text-overflow:ellipsis;">{sub_txt}</span> · {rev_str}</div>
            </div>"""

        err_pill = f'<span class="stat-pill amber">Риски: {fmt_int(err_cnt)}</span>' if err_cnt else ""
        inf_pill = f'<span class="stat-pill">Эвристики: {fmt_int(inf_cnt)}</span>' if inf_cnt else ""
        dup_pill = f'<span class="stat-pill">Дубли: {fmt_int(dup_cnt)}</span>' if dup_cnt else ""
        upd_str = f"цены на {html.escape(str(audit['data_updated_at']))}" if audit.get("data_updated_at") else ""
        clean_title = strip_emoji(str(cfg["title"]))

        cards_html.append(f"""
        <article class="cat-card">
          <div class="cc-top">
            <div class="cc-head">
              <div class="cc-icon">{nav_svg(cfg['slug'], 18)}</div>
              <div class="cc-meta">
                <h2 title="{html.escape(clean_title)}">{html.escape(clean_title)}</h2>
                <span>{fmt_int(hp['clean_count'])} из {fmt_int(audit['total_models'])} моделей</span>
              </div>
            </div>
          </div>
          <div class="cc-stats">
            <span class="stat-pill red"><span class="sdot" style="background:var(--pareto);"></span>Парето: {fmt_int(hp['pareto_count'])}</span>
            {err_pill}
            {inf_pill}
            {dup_pill}
          </div>
          <div class="cc-picks">
            {pick_block("gold", "var(--gold)", "Sweet Spot (оптимум Парето)", hp["sweet"])}
            {pick_block("green", "var(--green)", "Народный выбор", hp["people"])}
          </div>
          <div class="cc-foot">
            <span class="cc-date">{upd_str}</span>
            <a class="open-btn" href="{cfg['slug']}.html">Открыть →</a>
          </div>
        </article>""")

    def fmt_int_h(v):
        return f"{int(v):,}".replace(",", " ")

    hero_stats = f"""
      <div class="hs"><div class="v">{len(bundles)}</div><div class="l">категорий техники</div></div>
      <div class="hs"><div class="v">{fmt_int_h(total_analyzed)}</div><div class="l">моделей проанализировано</div></div>
      <div class="hs"><div class="v">{fmt_int_h(total_clean)}</div><div class="l">чистых моделей в рейтингах</div></div>
      <div class="hs"><div class="v">{fmt_int_h(total_pareto)}</div><div class="l">лидеров на границах Парето</div></div>
      <div class="hs"><div class="v">{fmt_int_h(total_errors)}</div><div class="l">ошибок, скама и опасных отсеяно</div></div>
      <div class="hs"><div class="v">{fmt_int_h(total_inferred)}</div><div class="l">спек восстановлено / эвристик</div></div>
      <div class="hs"><div class="v">{fmt_int_h(total_dups)}</div><div class="l">дублей карточек отсеяно</div></div>
    """

    global_banner = ""
    gm_meta_path = Path("data/global_monitors_meta.json")
    if (STUDIO_DIR / "global_monitors.html").exists() and gm_meta_path.exists():
        try:
            gm = json.loads(gm_meta_path.read_text(encoding="utf-8"))
            gm_tot = fmt_int_h(gm.get("clean_total", 0))
            gm_glob = fmt_int_h(int(gm.get("global_only_count", 0)) + int(gm.get("matched_both_count", 0)))
            gm_kasp = fmt_int_h(gm.get("kaspi_total_count", 0))
            gm_both = fmt_int_h(gm.get("matched_both_count", 0))
            gm_cn = fmt_int_h(gm.get("kaspi_only_count", 0))
            global_banner = f"""
  <section class="global-banner">
    <div class="gb-left">
      <div class="gb-icon">{nav_svg("global_monitors", 18)}</div>
      <div>
        <h2>Единая база мониторов: Open DB + Kaspi / Китай ({gm_tot} моделей на одной шкале)</h2>
        <p>Open DB: {gm_glob} заводских карточек · На Kaspi: {gm_kasp} (совпали: {gm_both}, локальные/китайские Sanc/ARDOR/Titan Army/TCL: {gm_cn}) · переключатель источника и Парето в ₸ и $</p>
      </div>
    </div>
    <a class="open-btn primary" href="global_monitors.html">Открыть базу →</a>
  </section>"""
        except Exception:
            global_banner = ""

    STUDIO_DIR.mkdir(exist_ok=True)
    hub_html = render_template_single_pass(
        HUB_HTML_TEMPLATE,
        {
            "__STUDIO_NAV_HTML__": nav_html("index"),
            "__CAT_COUNT__": str(len(bundles)),
            "__HERO_STATS__": hero_stats,
            "__GLOBAL_MONITORS_BANNER__": global_banner,
            "__CAT_CARDS__": "".join(cards_html),
        },
    )
    hub_path = STUDIO_DIR / "index.html"
    hub_path.write_text(hub_html, encoding="utf-8")
    print(f"Built Hub: {hub_path} ({len(hub_html):,} bytes, {len(bundles)} categories)")


if __name__ == "__main__":
    build_all()

"""Build static SPA App Shell + lazy JSON datasets for Kaspi Tech Studio (26 KZ categories)."""

from __future__ import annotations

import base64
from collections import Counter
from datetime import datetime, timezone
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile

import pandas as pd

from analyzers.common import (
    EXTRA_STORE_PREFIXES,
    classify_audit_counts,
    compute_spec_confidence,
    get_dataset_freshness,
)
from analyzers.methodology import get_methodology

DATA_DIR = Path("data")
STUDIO_DIR = Path("studio")
WEB_DIR = Path("web")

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
    "laptops": '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M2 20h20"/>',
    "smartphones": '<rect x="6" y="2" width="12" height="20" rx="2"/><path d="M11 18h2"/>',
    "tablets": '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M11 18h2"/>',
    "tvs": '<rect x="2" y="4" width="20" height="13" rx="2"/><path d="M7 21h10M9 17l-1 4M15 17l1 4"/>',
    "tv_boxes": '<rect x="2" y="5" width="20" height="12" rx="2"/><path d="M7 21h10M12 17v4"/><path d="m10 8 4 2.5-4 2.5V8Z"/>',
    "mice": '<rect x="6" y="3" width="12" height="18" rx="6"/><path d="M12 7v4"/>',
    "keyboards": '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
    "headphones": '<path d="M4 14v-2a8 8 0 0 1 16 0v2"/><rect x="3" y="13" width="4" height="7" rx="1.5"/><rect x="17" y="13" width="4" height="7" rx="1.5"/>',
    "controllers": '<path d="M6 11h4M8 9v4M15 11h.01M18 11h.01"/><path d="M17.3 5H6.7a4 4 0 0 0-3.9 3.2L2 14a3.5 3.5 0 0 0 6.2 2.4L10 14h4l1.8 2.4A3.5 3.5 0 0 0 22 14l-.8-5.8A4 4 0 0 0 17.3 5Z"/>',
    "fridges": '<rect x="5" y="2" width="14" height="20" rx="2"/><path d="M5 10h14M9 6v2M9 13v4"/>',
    "washers": '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M4 7h16"/><circle cx="12" cy="14" r="4.5"/><path d="M8 4.5h.01M11 4.5h.01M16 4.5h2"/>',
    "vacuums": '<path d="M12 3v12"/><rect x="9" y="6" width="6" height="7" rx="1.5"/><path d="M7 19h10l-1-4H8l-1 4Z"/>',
    "robot_vacuums": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/><path d="M12 3v3M8 17h8"/>',
    "coffee": '<path d="M4 8h12v7a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4V8Z"/><path d="M16 9h2.5a2.5 2.5 0 0 1 0 5H16M8 4v2M12 4v2M4 21h12"/>',
    "kettles": '<path d="M6 8h10l1 12H5L6 8Z"/><path d="M16 10h2.5a2.5 2.5 0 0 1 0 6H17M4 8h13M9 5h4M5 20h12"/>',
    "meat_grinders": '<path d="M5 3h10l-1.5 5H6.5L5 3Z"/><rect x="5" y="8" width="12" height="10" rx="2"/><path d="M17 10.5h3v5h-3M8 21h6"/>',
    "ladder": '<path d="M4 18h4v-4h4v-4h4V6h4"/><path d="M4 21h16"/>',
    "sliders": '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
    "filter": '<path d="M4 5h16l-6 7v6l-4 2v-8L4 5Z"/>',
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
    "ext": '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    "flag": '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" x2="4" y1="22" y2="15"/>',
    "link": '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/>',
    "help": '<circle cx="12" cy="12" r="9"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
    "radar": '<circle cx="12" cy="12" r="9"/><path d="M12 12 18.5 5.5"/><circle cx="12" cy="12" r="5"/>',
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


CATEGORY_GROUPS: list[dict] = [
    {
        "id": "pc",
        "label": "ПК",
        "full_label": "ПК-комплектующие",
        "slugs": ["monitors", "cpus", "gpus", "motherboards", "ram", "ssds", "hdds", "psu", "coolers", "cases"],
    },
    {
        "id": "devices",
        "label": "Устройства",
        "full_label": "Ноутбуки и гаджеты",
        "slugs": ["laptops", "smartphones", "tablets", "tvs", "tv_boxes"],
    },
    {
        "id": "peripherals",
        "label": "Периферия",
        "full_label": "Периферия",
        "slugs": ["mice", "keyboards", "headphones", "controllers"],
    },
    {
        "id": "home",
        "label": "Дом и кухня",
        "full_label": "Техника для дома и кухни",
        "slugs": ["fridges", "washers", "vacuums", "robot_vacuums", "coffee", "kettles", "meat_grinders"],
    },
]

_SLUG_TO_GROUP = {slug: grp["id"] for grp in CATEGORY_GROUPS for slug in grp["slugs"]}
CATEGORY_SLUGS: tuple[str, ...] = tuple(slug for grp in CATEGORY_GROUPS for slug in grp["slugs"])

STUDIO_NAV: list[dict] = [
    {"slug": "index",         "label": "Хаб",          "icon": "index",         "file": "index.html",         "href": "/"},
    {"slug": "monitors",      "label": "Мониторы",     "icon": "monitors",      "file": "monitors.html",      "href": "/monitors",      "group": "pc"},
    {"slug": "cpus",          "label": "CPU",          "icon": "cpus",          "file": "cpus.html",          "href": "/cpus",          "group": "pc"},
    {"slug": "gpus",          "label": "GPU",          "icon": "gpus",          "file": "gpus.html",          "href": "/gpus",          "group": "pc"},
    {"slug": "motherboards",  "label": "Платы",        "icon": "motherboards",  "file": "motherboards.html",  "href": "/motherboards",  "group": "pc"},
    {"slug": "ram",           "label": "ОЗУ",          "icon": "ram",           "file": "ram.html",           "href": "/ram",           "group": "pc"},
    {"slug": "ssds",          "label": "SSD",          "icon": "ssds",          "file": "ssds.html",          "href": "/ssds",          "group": "pc"},
    {"slug": "hdds",          "label": "HDD",          "icon": "hdds",          "file": "hdds.html",          "href": "/hdds",          "group": "pc"},
    {"slug": "psu",           "label": "БП",           "icon": "psu",           "file": "psu.html",           "href": "/psu",           "group": "pc"},
    {"slug": "coolers",       "label": "Кулеры",       "icon": "coolers",       "file": "coolers.html",       "href": "/coolers",       "group": "pc"},
    {"slug": "cases",         "label": "Корпуса",      "icon": "cases",         "file": "cases.html",         "href": "/cases",         "group": "pc"},
    {"slug": "laptops",       "label": "Ноутбуки",     "icon": "laptops",       "file": "laptops.html",       "href": "/laptops",       "group": "devices"},
    {"slug": "smartphones",   "label": "Смартфоны",    "icon": "smartphones",   "file": "smartphones.html",   "href": "/smartphones",   "group": "devices"},
    {"slug": "tablets",       "label": "Планшеты",     "icon": "tablets",       "file": "tablets.html",       "href": "/tablets",       "group": "devices"},
    {"slug": "tvs",           "label": "ТВ",           "icon": "tvs",           "file": "tvs.html",           "href": "/tvs",           "group": "devices"},
    {"slug": "tv_boxes",      "label": "Приставки",    "icon": "tv_boxes",      "file": "tv_boxes.html",      "href": "/tv_boxes",      "group": "devices"},
    {"slug": "mice",          "label": "Мышки",        "icon": "mice",          "file": "mice.html",          "href": "/mice",          "group": "peripherals"},
    {"slug": "keyboards",     "label": "Клавы",        "icon": "keyboards",     "file": "keyboards.html",     "href": "/keyboards",     "group": "peripherals"},
    {"slug": "headphones",    "label": "Наушники",     "icon": "headphones",    "file": "headphones.html",    "href": "/headphones",    "group": "peripherals"},
    {"slug": "controllers",   "label": "Геймпады",     "icon": "controllers",   "file": "controllers.html",   "href": "/controllers",   "group": "peripherals"},
    {"slug": "fridges",       "label": "Холодильники", "icon": "fridges",       "file": "fridges.html",       "href": "/fridges",       "group": "home"},
    {"slug": "washers",       "label": "Стиральные",   "icon": "washers",       "file": "washers.html",       "href": "/washers",       "group": "home"},
    {"slug": "vacuums",       "label": "Пылесосы",     "icon": "vacuums",       "file": "vacuums.html",       "href": "/vacuums",       "group": "home"},
    {"slug": "robot_vacuums", "label": "Роботы-пыл.",  "icon": "robot_vacuums", "file": "robot_vacuums.html", "href": "/robot_vacuums", "group": "home"},
    {"slug": "coffee",        "label": "Кофемашины",   "icon": "coffee",        "file": "coffee.html",        "href": "/coffee",        "group": "home"},
    {"slug": "kettles",       "label": "Чайники",      "icon": "kettles",       "file": "kettles.html",       "href": "/kettles",       "group": "home"},
    {"slug": "meat_grinders", "label": "Мясорубки",    "icon": "meat_grinders", "file": "meat_grinders.html", "href": "/meat_grinders", "group": "home"},
]

_NAV_BY_SLUG = {item["slug"]: item for item in STUDIO_NAV}

_INLINE_SCRIPT_RE = re.compile(r"<script\b(?![^>]*\bsrc\b)[^>]*>([\s\S]*?)</script>", re.I)


def compute_inline_script_csp_hashes(index_html: str) -> list[str]:
    """Return CSP sha256 source expressions for every inline <script> block in index.html."""
    hashes: list[str] = []
    for match in _INLINE_SCRIPT_RE.finditer(index_html):
        digest = hashlib.sha256(match.group(1).encode("utf-8")).digest()
        hashes.append(f"'sha256-{base64.b64encode(digest).decode('ascii')}'")
    return hashes


def build_headers_content(index_html: str) -> str:
    """Build Cloudflare Pages _headers with strict security headers and no-skew caching."""
    script_src_parts = ["'self'", *compute_inline_script_csp_hashes(index_html)]
    csp = (
        "default-src 'self'; "
        f"script-src {' '.join(script_src_parts)}; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "frame-ancestors 'none'"
    )
    return (
        "/*\n"
        "  X-Content-Type-Options: nosniff\n"
        "  Referrer-Policy: strict-origin-when-cross-origin\n"
        "  X-Frame-Options: DENY\n"
        "  Permissions-Policy: camera=(), microphone=(), geolocation=()\n"
        "  Cache-Control: public, max-age=0, must-revalidate\n"
        f"  Content-Security-Policy: {csp}\n"
    )


ROBOTS_CONTENT = "User-agent: *\nAllow: /\n"


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _atomic_copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dst.parent, prefix=f".{dst.name}.", suffix=".tmp")
    os.close(fd)
    try:
        shutil.copy2(src, tmp_name)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, dst)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, payload: object) -> int:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    _atomic_write_text(path, text)
    return len(text.encode("utf-8"))


def _compute_assets_version(assets_dir: Path) -> str:
    """Compute a deterministic 10-char SHA-256 content hash over all non-hidden assets."""
    hasher = hashlib.sha256()
    for entry in sorted(assets_dir.rglob("*")):
        if not entry.is_file():
            continue
        rel = entry.relative_to(assets_dir)
        if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
            continue
        hasher.update(rel.as_posix().encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(entry.read_bytes())
        hasher.update(b"\0")
    return hasher.hexdigest()[:10]


def _version_index_html(index_html: str, version: str) -> str:
    """Append ?v=<version> to local /assets/* links and scripts in built index.html."""
    out = re.sub(r'(href=(["\'])/assets/[^"\'?]+\.(?:css|js|mjs))\2', rf'\1?v={version}\2', index_html)
    out = re.sub(r'(src=(["\'])/assets/[^"\'?]+\.(?:js|mjs))\2', rf'\1?v={version}\2', out)
    return out


def _version_js_imports(js_text: str, version: str) -> str:
    """Append shared ?v=<version> to relative ES module specifiers inside built JS assets."""
    out = re.sub(
        r'(from\s+(["\']))(\.\.?/[^"\'?]+\.(?:js|mjs))\2',
        rf'\1\3?v={version}\2',
        js_text,
    )
    out = re.sub(
        r'(\bimport\s+(["\']))(\.\.?/[^"\'?]+\.(?:js|mjs))\2',
        rf'\1\3?v={version}\2',
        out,
    )
    out = re.sub(
        r'(\bimport\(\s*(["\']))(\.\.?/[^"\'?]+\.(?:js|mjs))\2',
        rf'\1\3?v={version}\2',
        out,
    )
    return out


def _sync_assets_dir(src_dir: Path, dst_dir: Path, *, js_version: str | None = None) -> int:
    dst_dir.mkdir(parents=True, exist_ok=True)
    expected_rel: set[Path] = set()
    copied = 0
    for entry in sorted(src_dir.rglob("*")):
        if not entry.is_file():
            continue
        rel = entry.relative_to(src_dir)
        if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
            continue
        expected_rel.add(rel)
        if js_version and entry.suffix.lower() in {".js", ".mjs"}:
            versioned = _version_js_imports(entry.read_text(encoding="utf-8"), js_version)
            _atomic_write_text(dst_dir / rel, versioned)
        else:
            _atomic_copy_file(entry, dst_dir / rel)
        copied += 1

    for entry in sorted(dst_dir.rglob("*"), reverse=True):
        rel = entry.relative_to(dst_dir)
        if entry.is_file() and rel not in expected_rel:
            entry.unlink()
        elif entry.is_dir():
            try:
                entry.rmdir()
            except OSError:
                pass
    return copied


def _parse_positive_old_price(val: object, price: object) -> int | None:
    if val is None or val == "":
        return None
    try:
        if isinstance(val, float) and math.isnan(val):
            return None
        op_i = int(round(float(val)))
        p_i = int(round(float(price)))
    except (TypeError, ValueError):
        return None
    if p_i > 0 and op_i > p_i:
        return op_i
    return None


def _sanitize_record(rec: dict) -> dict:
    clean = {k: v for k, v in rec.items() if k != "_mkey"} if "_mkey" in rec else dict(rec)
    raw_op = clean.pop("op", None)
    op_val = _parse_positive_old_price(raw_op, clean.get("p"))
    if op_val is not None:
        clean["op"] = op_val
    if "cf" not in clean or "cfp" not in clean or "cfn" not in clean:
        cf, cfp, cfn = compute_spec_confidence(clean)
        clean["cf"], clean["cfp"], clean["cfn"] = cf, cfp, cfn
    return clean


def _compact_hub_pick(item: dict | None) -> dict | None:
    if not item:
        return None
    out = {
        "id": item.get("id"),
        "n": strip_emoji(str(item.get("n") or "")),
        "u": safe_http_url(item.get("u")),
        "p": int(item["p"]),
        "idx": round(float(item["idx"]), 2),
        "grp": strip_emoji(str(item.get("grp") or "")),
        "c1": strip_emoji(str(item.get("c1") or "")),
        "st": strip_emoji(str(item.get("st") or "")),
        "rat": round(float(item.get("rat") or 0.0), 1),
        "rev": int(item.get("rev") or 0),
    }
    op_val = _parse_positive_old_price(item.get("op"), item.get("p"))
    if op_val is not None:
        out["op"] = op_val
    return out


def _build_redirects_content(slugs: list[str] | tuple[str, ...]) -> str:
    lines = [
        "/global_monitors /monitors 301",
        "/global_monitors.html /monitors 301",
    ]
    for slug in slugs:
        lines.append(f"/{slug}.html /{slug} 301")
    return "\n".join(lines) + "\n"


def _vesa_label(raw) -> str:
    """Clean VESA mount spec: '100 x 100' / '100x100 мм' / 'есть, 75x75 мм' -> 'VESA 100×100' (bare 'VESA' if no dimensions)."""
    if raw is None or (isinstance(raw, float) and math.isnan(raw)):
        return "VESA"
    pairs = []
    for a, b in re.findall(r"(\d{2,3})\s*[xXхХ×*]\s*(\d{2,3})", html.unescape(str(raw))):
        t = f"{a}×{b}"
        if t not in pairs:
            pairs.append(t)
    return "VESA " + " / ".join(pairs) if pairs else "VESA"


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
                    "add": html.unescape(str(rec.get("additionally_raw") or ""))[:240],
                    "sync": str(rec.get("sync_tech_raw") or ""),
                    "old_price": rec.get("old_price"),
                }
    for prefix in EXTRA_STORE_PREFIXES:
        extra_mon_raw = DATA_DIR / f"{prefix}_monitors_raw.jsonl"
        if extra_mon_raw.exists():
            with open(extra_mon_raw, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        rec = json.loads(line)
                        sbn = rec.get("specs_by_name") or {}
                        raw_extra[str(rec["id"])] = {
                            "add": html.unescape(str(rec.get("additionally_raw") or sbn.get("Дополнительно") or sbn.get("Особенности") or ""))[:240],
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
            ["Подставка / Вес", st + (f" · {_vesa_label(r.get('vesa_size'))}" if bool(r["has_vesa"]) else "") + (f" · {wt_kg} кг" if wt_kg else "")],
            ["Порты", pts or "—"],
        ]
        store = "Kaspi.kz" if ("store" not in r or pd.isna(r["store"])) else str(r["store"])
        if ex.get("add"):
            extra_lbl = f"Дополнительно ({store})" if store != "Kaspi.kz" else "Дополнительно (Kaspi)"
            sp.append([extra_lbl, ex["add"]])
        if ex.get("installment_price"):
            sp.append(["Цена в рассрочку (DNS)", f"{int(ex['installment_price']):,} ₸".replace(",", " ")])
        elif ex.get("installment_note"):
            sp.append(["Условия оплаты (DNS)", str(ex["installment_note"])])
        raw_op = r["old_price"] if ("old_price" in r and pd.notna(r["old_price"])) else ex.get("old_price")
        op_val = _parse_positive_old_price(raw_op, r["price"])
        if op_val is not None:
            sp.append(["Цена до скидки", f"{op_val:,} ₸".replace(",", " ")])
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
        if op_val is not None:
            rec_item["op"] = op_val
        cf, cfp, cfn = compute_spec_confidence(rec_item)
        rec_item["cf"], rec_item["cfp"], rec_item["cfn"] = cf, cfp, cfn
        records.append(rec_item)

    store_counts = Counter(x["st"] for x in records)
    store_order = ["Kaspi.kz", "DNS-Shop.kz", "Technodom.kz", "Shop.kz", "Sulpak.kz"]
    active_stores = [st for st in store_order if store_counts.get(st, 0) > 0]
    active_stores.extend(sorted(st for st in store_counts if st not in store_order and store_counts[st] > 0))
    if len(active_stores) <= 1:
        mon_title = "Мониторы Kaspi"
    elif set(active_stores) == {"Kaspi.kz", "DNS-Shop.kz"}:
        mon_title = "Мониторы (Kaspi + DNS)"
    else:
        mon_title = "Мониторы"
    cfg = {
        "slug": "monitors", "title": mon_title, "icon": "monitors",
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
    store_note = (
        " + ".join(f"{st} ({store_counts[st]})" for st in active_stores) + " · "
        if len(active_stores) > 1 or (active_stores and active_stores[0] != "Kaspi.kz")
        else ""
    )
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


_DEAL_BAD_TOK_RE = re.compile(
    r"^(?:\d+(?:gb|tb|mb|w|hz|khz|mhz|mm|cm|kg|ml|l|v|a|p|ms|db|wh|mah|dpi|fps|bit|g|nm|m2|in|m)"
    r"|[124568]k"
    r"|lga\d{3,4}|am[345]|trx\d+|tr[45]|sp[356]|wrx\d+"
    r"|ddr[345]|pcie\d|gen\d|usb\d|hdmi\d|dp\d|wifi\d[a-z]?|bt\d|202[0-9]|x\d+|v\d+"
    r"|rtx\d{3,4}|rx\d{3,4}|gtx\d{3,4}|arc[ab]\d+|i[3579]\d{4,5}[a-z]*|ryzen\d|intel\d)$"
)
_DEAL_CHIPSET_RE = re.compile(r"^[abxhz]\d{3}[a-z]{0,2}$")
_DEAL_TOK_RE = re.compile(r"[a-z]{1,8}\d+[a-z0-9\-]{0,28}|\d+[a-z]{1,6}[a-z0-9\-]{0,24}")
_DEAL_MPN_RE = re.compile(r"\b[a-z0-9]+(?:-[a-z0-9]+){1,5}\b|\b(?=[a-z0-9]*[a-z])(?=[a-z0-9]*\d)[a-z0-9]{7,}\b")
_DEAL_MOD_TOKENS = (
    "pro", "max", "plus", "ultra", "mini", "lite", "air", "fe", "se",
    "v1", "v2", "v3", "v4", "wood", "horizon", "display", "mono", "stereo",
    "rgb", "argb", "sfx", "eatx", "matx", "microatx", "itx", "he",
    "mc", "nl", "lemon", "blush", "titanium",
)
_DEAL_MOD_RE = re.compile(r"\b(?:" + "|".join(_DEAL_MOD_TOKENS) + r")\b")
_DEAL_BUNDLE_RE = re.compile(
    r"комплект|набор|кепк|bt\s*speaker|колонк|коврик|мышь\s*\+|jbl\s*go\s*4|stacking|"
    r"\b(?:twin|duo|multipack|[2-9]\s*-?\s*(?:pack|pcs))\b|\b[2-9]\s*шт\b|"
    r"\+\s*(?:чехол|подарок|стилус|клавиатур|кепк|колонк|коврик|мыш|сумк|рюкзак|наушник|блокнот|бутылк|зонт|планшет)",
    re.I,
)
_DEAL_SWITCH_RE = re.compile(r"\b(?:brown|red|blue|yellow|green|pink|silver|silent|rosewood|iris|daisy|jasmine|ice|linear|tactile|clicky)\b")
_DEAL_CERT_RE = re.compile(r"\b(?:titanium|platinum|gold|silver|bronze)\b")
_DEAL_SHORT_VARIANTS = frozenset({"ii", "iii", "iv", "ds", "xt", "xtx", "ti", "he", "fe", "ce", "gt", "oc", "ls", "lt", "fx"})
_DEAL_GENERIC_WORDS = frozenset({
    # colors (en + ru + common suffixes)
    "black", "white", "silver", "grey", "gray", "blue", "red", "pink", "gold", "green", "yellow",
    "orange", "purple", "beige", "brown", "graphite", "ivory", "snow", "titanium", "bronze", "teal",
    "lavender", "mint", "charcoal", "crimson", "midnight", "starlight", "space", "cosmic", "dark",
    "light", "natural", "cherry", "violet", "cyan", "copper", "rose", "sage", "sand",
    "черный", "черная", "черное", "черные", "белый", "белая", "белое", "белые", "серый", "серая",
    "серое", "серебристый", "серебристая", "синий", "синяя", "голубой", "красный", "красная",
    "розовый", "розовая", "золотой", "золотистый", "зеленый", "зеленая", "желтый", "оранжевый",
    "фиолетовый", "бежевый", "коричневый", "графитовый", "бирюзовый", "бордовый", "титановый",
    "цвет", "темный", "темно", "светлый", "светло", "серебро", "графит", "мультиколор", "прозрачный",
    "bk", "wh", "wt", "bl", "rd", "gr", "gy", "sl", "bg",
    # generic hardware / category nouns (ru + en)
    "монитор", "плата", "материнская", "процессор", "видеокарта", "корпус", "блок", "питания",
    "оперативная", "память", "жесткий", "диск", "накопитель", "твердотельный", "кулер", "система",
    "охлаждения", "жидкостного", "водяного", "воздушного", "водоблок", "сжо", "телевизор", "смартфон",
    "планшет", "ноутбук", "холодильник", "стиральная", "машина", "пылесос", "вертикальный", "робот",
    "моющий", "кофемашина", "кофеварка", "автоматическая", "рожковая", "капельная", "капсульная",
    "чайник", "электрочайник", "электрический", "мясорубка", "электромясорубка", "клавиатура",
    "механическая", "магнитная", "мышь", "мышка", "игровая", "игровой", "игровые", "беспроводная",
    "беспроводной", "беспроводные", "проводная", "проводной", "проводные", "наушники", "гарнитура",
    "геймпад", "контроллер", "игровой", "джойстик", "аккумулятор", "модуль", "комплект", "набор",
    "версия", "модель", "оригинал", "новый", "новая", "для", "без", "или", "под", "при", "про",
    "cpu", "gpu", "psu", "aio", "hdd", "ssd", "nvme", "sata", "ram", "udimm", "dimm", "ddr",
    "pcie", "gen", "usb", "hdmi", "vga", "dvi", "rgb", "argb", "led", "pwm", "sync", "wireless",
    "wired", "bluetooth", "gaming", "edition", "series", "serie", "version", "original", "global",
    "eac", "oem", "box", "tray", "wof", "bulk", "pc", "mac", "and", "the", "with", "for", "type",
    "side", "bespoke", "complete", "turbo", "smart", "dual", "sim", "esim", "nfc", "lte", "ru",
    "eu", "kz", "cn", "ww", "gl", "core", "geforce", "radeon", "socket", "atx", "matx", "itx",
    "microatx", "eatx", "wifi", "wi", "fi", "bt", "fan", "cooler", "liquid", "water", "mouse",
    "приставка", "телевизионная", "медиаплеер", "тв", "tv", "media", "player", "hd", "stick", "google", "android",
    "keyboard", "headset", "headphones", "earbuds", "monitor", "laptop", "tablet", "phone",
    "smartphone", "motherboard", "memory", "graphics", "card", "power", "supply", "case", "tower",
    "mid", "full", "mech", "mechanical", "optical", "laser", "sensor", "switch", "switches",
    "ergonomic", "audio", "stereo", "mono", "noise", "cancelling", "active", "anc", "enc", "hires",
    "cm", "mm", "kg", "gb", "tb", "mb", "hz", "khz", "mhz", "ghz", "mah", "wh", "dpi", "fps",
    "см", "мм", "кг", "гб", "тб", "мб", "гц", "мгц", "ггц", "мач", "вт", "па", "дб", "дюйм", "об", "мин",
})
_CRITICAL_M1_SLUGS = frozenset({
    "monitors", "tvs", "tv_boxes", "fridges", "washers", "vacuums", "robot_vacuums",
    "coffee", "kettles", "meat_grinders", "psu", "ram", "ssds", "hdds",
    "smartphones", "tablets", "laptops", "cpus", "gpus", "coolers", "cases",
})
_CRITICAL_M2_SLUGS = frozenset({
    "monitors", "tvs", "tv_boxes", "washers", "kettles", "meat_grinders", "gpus", "ssds", "ram",
})


def _deal_model_key(rec: dict, slug: str = "") -> tuple[str, tuple[str, ...]] | None:
    brand_raw = str(rec.get("b") or "").lower()
    brand = re.sub(r"[^a-z0-9]", "", brand_raw)
    if not brand or brand in {"nobrand", "oem"}:
        return None
    brand_words = {brand, *(w for w in re.findall(r"[a-z0-9]+", brand_raw) if len(w) >= 2)}
    name = str(rec.get("n") or "").lower()
    toks = _DEAL_TOK_RE.findall(name)
    sig: list[str] = []
    for t in toks:
        tc = t.replace("-", "")
        if len(tc) < 4 or tc in brand_words or t in brand_words or _DEAL_BAD_TOK_RE.match(tc):
            continue
        if tc not in sig:
            sig.append(tc)
    if not sig:
        return None
    # Never key motherboards/cpus solely on a chipset code (e.g. x870e, b850m, b650m) without a distinctive token
    if slug in ("motherboards", "cpus") and len(sig) == 1 and _DEAL_CHIPSET_RE.match(sig[0]):
        words = [
            w for w in re.findall(r"[a-zа-яё]{3,}", name.replace("ё", "е"))
            if w not in brand_words and w not in _DEAL_GENERIC_WORDS and w not in {"meg", "mpg", "mag", "rog"}
        ]
        if words:
            sig.append(words[0])
        else:
            return None
    # Require either one strong >=5-char code or two distinct >=4-char codes
    if len(sig[0]) < 5 and len(sig) < 2:
        return None
    return (brand, tuple(sig[:2]))


def _extract_deal_mem(rec: dict, slug: str = "") -> tuple[set[tuple[int, int]], set[int]]:
    text = " ".join(str(rec.get(k) or "") for k in ("n", "c1", "c2", "c3", "c4")).lower()
    pairs: set[tuple[int, int]] = set()
    roms: set[int] = set()
    for ram_s, rom_s, unit in re.findall(r"\b(\d{1,2})\s*(?:гб|gb)?\s*/\s*(\d{1,4})\s*(tb|тб|gb|гб)?\b", text):
        ram_i, rom_i = int(ram_s), int(rom_s)
        if ram_i in (2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96) and (rom_i in (16, 32, 64, 128, 256, 512, 1000, 1024, 2000, 2048, 4000, 4096) or rom_i in (1, 2, 4)):
            if unit in ("tb", "тб") or rom_i in (1, 2, 4):
                rom_i *= 1024
            if rom_i in (1000, 2000, 4000):
                rom_i = {1000: 1024, 2000: 2048, 4000: 4096}[rom_i]
            pairs.add((ram_i, rom_i))
            roms.add(rom_i)
    for cnt_s, sz_s in re.findall(r"\b([1-8])\s*[xх×]\s*(4|8|12|16|24|32|48|64)\s*(?:gb|гб)?\b", text):
        cnt_i, sz_i = int(cnt_s), int(sz_s)
        pairs.add((cnt_i, sz_i))
        roms.add(cnt_i * sz_i)
    allowed_gb = (
        (4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 256, 512, 1000, 1024, 2000, 2048, 4000, 4096)
        if slug in ("ram", "ssds", "hdds")
        else (32, 64, 128, 256, 512, 1000, 1024, 2000, 2048, 4000, 4096)
    )
    for num_s, unit in re.findall(r"\b(\d{1,4})\s*(tb|тб|gb|гб)\b", text):
        val = int(num_s)
        if unit in ("tb", "тб") and 1 <= val <= 40:
            roms.add(val * 1024)
        elif unit in ("gb", "гб") and val in allowed_gb:
            roms.add({1000: 1024, 2000: 2048, 4000: 4096}.get(val, val))
    return pairs, roms


def _extract_pkg(title_low: str) -> str:
    if re.search(r"\b(?:oem|tray|bulk)\b", title_low):
        return "oem"
    if re.search(r"\b(?:box|wof)\b", title_low):
        return "box"
    return ""


def _extract_laptop_hw(rec: dict) -> tuple[str, str, str]:
    text = " ".join(str(rec.get(k) or "") for k in ("n", "c1", "c2")).lower()
    m_cpu = re.search(
        r"\b(i[3579]-?\d{4,5}[a-z]*|ultra\s*[579]\s*\d{3}[a-z]*|ryzen\s*(?:ai\s*)?[3579]\s*(?:hx\s*)?\d{3,4}[a-z]*|"
        r"m[1-5]\s*(?:pro|max)?|a18\s*pro|n(?:95|97|100|150|200|305))\b",
        text,
    )
    if not m_cpu:
        m_cpu_short = re.search(r"\b(1[234]\d{2}0[a-z]{1,2}|7[45678]\d{2}[a-z]{1,2})\b", text)
        cpu = re.sub(r"[\s\-]+", "", m_cpu_short.group(1)) if m_cpu_short else ""
    else:
        cpu = re.sub(r"[\s\-]+", "", m_cpu.group(1))
    m_gpu = re.search(r"\b((?:rtx|gtx)\s*\d{4}(?:\s*ti)?|rx\s*\d{4}[a-z]*|iris\s*xe|uhd)\b", text)
    gpu = re.sub(r"\s+", "", m_gpu.group(1)) if m_gpu else ""
    m_ddr = re.search(r"\b(lpddr[45]x?|ddr[45])\b", text)
    ddr = m_ddr.group(1) if m_ddr else ""
    return cpu, gpu, ddr


def _extract_distinctive_mpns(title_low: str, brand_words: set[str]) -> set[str]:
    out: set[str] = set()
    for m in _DEAL_MPN_RE.findall(title_low):
        mc = re.sub(r"[^a-z0-9]", "", m)
        if len(mc) < 7 or mc in brand_words or _DEAL_BAD_TOK_RE.match(mc):
            continue
        if re.search(r"\d", mc) and re.search(r"[a-z]", mc):
            out.add(mc)
    # Catch purely numeric hyphenated SKUs like Logitech 910-007739 vs 910-007747
    for m in re.findall(r"\b\d{3,6}-\d{4,8}\b", title_low):
        out.add(m.replace("-", ""))
    return out


def _extract_deal_words(title_low: str, brand_words: set[str]) -> set[str]:
    norm = title_low.replace("ё", "е").replace("wi-fi", "wifi")
    norm = re.sub(r"[^a-zа-я0-9]+", " ", norm)
    out: set[str] = set()
    for w in norm.split():
        if not w.isalpha():
            continue
        if w in brand_words or w in _DEAL_GENERIC_WORDS:
            continue
        if len(w) >= 3 or w in _DEAL_SHORT_VARIANTS:
            out.add(w)
    return out


def _extract_cpu_sku(title_low: str) -> tuple[str, str]:
    t = title_low.replace("-", " ")
    tier_m = re.search(r"\b(?:i\s*([3579])|ryzen\s*(?:ai\s*)?([3579])|ultra\s*([579]))\b", t)
    tier = ""
    if tier_m:
        if tier_m.group(1):
            tier = f"i{tier_m.group(1)}"
        elif tier_m.group(2):
            tier = f"r{tier_m.group(2)}"
        elif tier_m.group(3):
            tier = f"u{tier_m.group(3)}"
    sku = ""
    for m in re.finditer(r"\b(\d{4,5}[a-z]{0,3})\b", t):
        tok = m.group(1)
        if tok in {"1150", "1151", "1155", "1200", "1700", "1851", "2011", "2066", "3647", "4189", "4677"}:
            continue
        if re.match(r"^(?:1[0-4]\d{3}|[2-9]\d{3}|[12]\d{2})[a-z]{0,3}$", tok):
            if len(tok) >= 4 or "ultra" in t:
                sku = tok
                break
    return tier, sku


def _deals_compatible(ra: dict, rb: dict, slug: str) -> bool:
    ba = re.sub(r"[^a-z0-9]", "", str(ra.get("b") or "").lower())
    bb = re.sub(r"[^a-z0-9]", "", str(rb.get("b") or "").lower())
    if ba and bb and ba != bb:
        return False
    if abs(ra["_idx"] - rb["_idx"]) > 4.5:
        return False

    for mk, crit in (("m1", slug in _CRITICAL_M1_SLUGS), ("m2", slug in _CRITICAL_M2_SLUGS)):
        va, vb = float(ra.get(mk) or 0), float(rb.get(mk) or 0)
        if crit and ((va == 0) != (vb == 0)):
            return False
        if va > 0 and vb > 0 and abs(va - vb) / max(va, vb) > 0.10:
            return False

    na = str(ra.get("n") or "").lower()
    nb = str(rb.get("n") or "").lower()

    # Packaging (OEM vs BOX/WOF)
    pa, pb = _extract_pkg(na), _extract_pkg(nb)
    if (pa or pb) and pa != pb:
        return False

    # Bundles / accessories (symmetric)
    ba, bb = bool(_DEAL_BUNDLE_RE.search(na)), bool(_DEAL_BUNDLE_RE.search(nb))
    if ba or bb:
        return False

    # Symmetric modifier / variant tokens
    mods_a = set(_DEAL_MOD_RE.findall(na))
    mods_b = set(_DEAL_MOD_RE.findall(nb))
    if mods_a != mods_b:
        return False

    # Explicit Air 2 vs Air / R1 vs R2 / Ceres 300 vs 330 checks
    if re.search(r"\bair\s*2\b", na) != re.search(r"\bair\s*2\b", nb):
        return False
    r_a = set(re.findall(r"\b(r[1-4])\b", na))
    r_b = set(re.findall(r"\b(r[1-4])\b", nb))
    if r_a != r_b:
        return False
    if slug == "cases":
        fa, fb = str(ra.get("f1") or "").lower(), str(rb.get("f1") or "").lower()
        if fa and fb and fa != fb:
            return False
        num_a = set(re.findall(r"\b(?:ceres|mx|gt|pa|o11)\s*(\d{3})\b", na))
        num_b = set(re.findall(r"\b(?:ceres|mx|gt|pa|o11)\s*(\d{3})\b", nb))
        if num_a != num_b:
            return False

    if slug == "psu":
        ca, cb = set(_DEAL_CERT_RE.findall(na)), set(_DEAL_CERT_RE.findall(nb))
        if ca and cb and ca != cb:
            return False

    if slug == "keyboards":
        sa, sb = set(_DEAL_SWITCH_RE.findall(na)), set(_DEAL_SWITCH_RE.findall(nb))
        if sa and sb and sa != sb:
            return False
        # Catch Varmilo theme/series names like Lovebirds vs Sea Melody / Summit vs Panda
        for kw in ("lovebirds", "melody", "summit", "panda", "minilo", "koi", "sakura", "dreams"):
            if (kw in na) != (kw in nb):
                return False

    if slug == "headphones":
        if ("mono" in na) != ("mono" in nb) or ("stereo" in na) != ("stereo" in nb):
            return False
        ev_a = set(re.findall(r"\bevolve\s*\d?\s+(\d{2,3})\b", na))
        ev_b = set(re.findall(r"\bevolve\s*\d?\s+(\d{2,3})\b", nb))
        if ev_a != ev_b:
            return False

    # Storage / RAM capacity guard (smartphones, tablets, laptops, ssds, hdds, ram)
    if slug in ("smartphones", "tablets", "laptops", "ssds", "hdds", "ram"):
        pairs_a, roms_a = _extract_deal_mem(ra, slug)
        pairs_b, roms_b = _extract_deal_mem(rb, slug)
        if pairs_a and pairs_b and pairs_a != pairs_b:
            return False
        if roms_a and roms_b and roms_a != roms_b:
            return False

    # Laptop CPU / GPU / DDR guard
    if slug == "laptops":
        cpu_a, gpu_a, ddr_a = _extract_laptop_hw(ra)
        cpu_b, gpu_b, ddr_b = _extract_laptop_hw(rb)
        if cpu_a and cpu_b and cpu_a != cpu_b:
            return False
        if gpu_a != gpu_b and (gpu_a.startswith(("rtx", "gtx", "rx")) or gpu_b.startswith(("rtx", "gtx", "rx"))):
            return False
        if ddr_a and ddr_b and ddr_a != ddr_b:
            return False

    # Full MPN mismatch guard (catches PS-TPD vs PS-STP, B09030 vs B09010, DTLABRBK vs WH, WN-00 vs WN-01)
    brand_raw = str(ra.get("b") or "").lower()
    brand_words = {re.sub(r"[^a-z0-9]", "", brand_raw), *(w for w in re.findall(r"[a-z0-9]+", brand_raw) if len(w) >= 2)}
    mpns_a = _extract_distinctive_mpns(na, brand_words)
    mpns_b = _extract_distinctive_mpns(nb, brand_words)
    if mpns_a and mpns_b and mpns_a.isdisjoint(mpns_b):
        return False

    if slug == "cpus":
        ta, sa = _extract_cpu_sku(na)
        tb, sb = _extract_cpu_sku(nb)
        if ta and tb and ta != tb:
            return False
        if sa and sb and sa != sb:
            return False
        if (sa and not sb) or (sb and not sa):
            return False

    if slug == "motherboards":
        d4_a = bool(re.search(r"(?<![a-z0-9])(?:ddr4|d4)(?![a-z0-9])", na))
        d4_b = bool(re.search(r"(?<![a-z0-9])(?:ddr4|d4)(?![a-z0-9])", nb))
        if d4_a != d4_b:
            return False
        if bool(re.search(r"\bgen\s*5\b", na)) != bool(re.search(r"\bgen\s*5\b", nb)):
            return False
        if bool(re.search(r"\bwifi\s*6e\b", na.replace("wi-fi", "wifi"))) != bool(re.search(r"\bwifi\s*6e\b", nb.replace("wi-fi", "wifi"))):
            return False
        if bool(re.search(r"\bwifi\s*7\b", na.replace("wi-fi", "wifi"))) != bool(re.search(r"\bwifi\s*7\b", nb.replace("wi-fi", "wifi"))):
            return False

    # Connectivity / panel / cellular guards
    if slug in ("mice", "keyboards", "headphones", "cases", "monitors"):
        f2a, f2b = str(ra.get("f2") or "").strip().lower(), str(rb.get("f2") or "").strip().lower()
        if f2a and f2b and f2a != f2b:
            return False
    if slug in ("tablets", "smartphones"):
        if bool(ra.get("b2")) != bool(rb.get("b2")):
            # Allow mismatch only when neither title names cellular/wifi explicitly
            cell_re = re.compile(r"\b(?:5g|lte|4g|cellular|wi-?fi)\b", re.I)
            if cell_re.search(na) or cell_re.search(nb):
                return False

    # Systemic distinctive-word guard: reject if either card carries a unique model/series word
    # (ace vs godlike, eagle vs aorus, tune vs live, lcd vs inf/capellix, digital, tuf, view, left, ii, ds, xt, evo...)
    # unless both cards share an exact full MPN (>= 10 chars, avoiding short prefixes like zm850tmx2)
    # AND agree on critical panel/form tokens.
    has_shared_long_mpn = any(len(m) >= 10 for m in (mpns_a & mpns_b))
    if not has_shared_long_mpn:
        words_a = _extract_deal_words(na, brand_words)
        words_b = _extract_deal_words(nb, brand_words)
        if words_a != words_b:
            return False
    elif slug in ("monitors", "tvs"):
        crit_panel = re.compile(r"\b(?:oled|qd-oled|woled|mini-led|ips|va|tn|qled)\b")
        pa, pb = set(crit_panel.findall(na)), set(crit_panel.findall(nb))
        if pa and pb and pa != pb:
            return False

    return True


def compute_cross_store_deals(
    records: list[dict],
    weights: list[int],
    slug: str = "",
    max_deals: int = 16,
) -> list[dict]:
    """Find strict same-model price gaps across any two retail stores."""
    s_w = sum(weights) or 1
    nw = [w / s_w for w in weights]
    by_key: dict[tuple[str, tuple[str, ...]], dict[str, list[dict]]] = {}
    for d in records:
        if not d.get("main") or d.get("susp") or d.get("dup"):
            continue
        st = str(d.get("st") or "Kaspi.kz").strip() or "Kaspi.kz"
        p = float(d.get("p") or 0)
        if p <= 0:
            continue
        k = _deal_model_key(d, slug)
        if not k:
            continue
        idx = sum((d["s"][i] or 0) * nw[i] for i in range(min(8, len(d.get("s") or []))))
        entry = {**d, "_idx": round(idx, 2)}
        by_key.setdefault(k, {}).setdefault(st, []).append(entry)

    deals: list[dict] = []
    for smap in by_key.values():
        if len(smap) < 2:
            continue
        store_names = list(smap.keys())
        best_deal = None
        for i in range(len(store_names)):
            cands_a = sorted(smap[store_names[i]], key=lambda x: x["p"])[:8]
            for j in range(i + 1, len(store_names)):
                cands_b = sorted(smap[store_names[j]], key=lambda x: x["p"])[:8]
                for ra in cands_a:
                    for rb in cands_b:
                        if not _deals_compatible(ra, rb, slug):
                            continue
                        cheap, dear = (ra, rb) if ra["p"] <= rb["p"] else (rb, ra)
                        save_kzt = int(round(dear["p"] - cheap["p"]))
                        save_pct = int(round((1.0 - float(cheap["p"]) / float(dear["p"])) * 100.0))
                        if save_pct < 6 or save_pct > 55 or save_kzt < 3000:
                            continue
                        avg_idx = round((ra["_idx"] + rb["_idx"]) / 2.0, 1)
                        rank_score = min(save_pct, 45) * (0.5 + avg_idx / 100.0)
                        cand = {
                            "slug": slug,
                            "title": strip_emoji(str(cheap.get("n") or "")),
                            "cheap_id": str(cheap["id"]),
                            "cheap_store": str(cheap.get("st") or ""),
                            "cheap_p": int(round(cheap["p"])),
                            "dear_id": str(dear["id"]),
                            "dear_store": str(dear.get("st") or ""),
                            "dear_p": int(round(dear["p"])),
                            "save_kzt": save_kzt,
                            "save_pct": save_pct,
                            "idx": avg_idx,
                            "_rank": rank_score,
                        }
                        if best_deal is None or (cand["_rank"], cand["save_kzt"]) > (best_deal["_rank"], best_deal["save_kzt"]):
                            best_deal = cand
        if best_deal is not None:
            deals.append(best_deal)

    deals.sort(key=lambda x: (-x["_rank"], -x["save_kzt"]))
    trimmed = []
    for item in deals[:max_deals]:
        out = {k: v for k, v in item.items() if k != "_rank"}
        trimmed.append(out)
    return trimmed


def _percentile(sorted_vals: list[float], q: float) -> float:
    """Linear-interpolation percentile (identical to `percentile()` in web/assets/utils.js)."""
    n = len(sorted_vals)
    if n == 0:
        return 0.0
    pos = (n - 1) * q
    lo = math.floor(pos)
    hi = min(n - 1, lo + 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def compute_sweet_spot(pareto: list[dict], clean_all: list[dict]) -> dict | None:
    """Sweet Spot on the Pareto frontier. MUST mirror `computeSweetSpot()` in web/assets/utils.js exactly."""
    if not pareto:
        return None
    if len(pareto) == 1:
        return pareto[0]
    pool = [d for d in pareto if d.get("cf") == "high"]
    if not pool:
        pool = [d for d in pareto if d.get("cf") != "low"]
    if not pool:
        pool = list(pareto)
    ref = clean_all if len(clean_all) >= 4 else pareto
    idx_sorted = sorted(float(d["idx"]) for d in ref)
    lp_sorted = sorted(math.log10(max(10, d["p"])) for d in ref)
    p_sorted = sorted(float(d["p"]) for d in ref)
    i_lo, i_hi = _percentile(idx_sorted, 0.05), _percentile(idx_sorted, 0.95)
    p_lo, p_hi = _percentile(lp_sorted, 0.05), _percentile(lp_sorted, 0.95)
    i_span = i_hi - i_lo if i_hi - i_lo > 1e-9 else 1.0
    p_span = p_hi - p_lo if p_hi - p_lo > 1e-9 else 1.0
    p85 = _percentile(p_sorted, 0.85)
    max_pareto_p = max(d["p"] for d in pareto)
    best = None
    best_key = None
    for d in pool:
        lp = math.log10(max(10, d["p"]))
        norm_i = min(1.15, max(0.0, (d["idx"] - i_lo) / i_span))
        norm_p = min(1.15, max(0.0, (lp - p_lo) / p_span))
        knee = norm_i - 0.85 * norm_p
        if len(pareto) >= 4 and d["p"] == max_pareto_p and d["p"] > p85:
            knee -= 0.12
        # higher knee, then cf high, lower price, higher idx, then id (all deterministic)
        key = (math.floor(knee * 1e9 + 0.5), 1 if d.get("cf") == "high" else 0, -d["p"], d["idx"])
        if best_key is None or key > best_key or (key == best_key and str(d.get("id")) < str(best.get("id"))):
            best, best_key = d, key
    return best


def compute_hub_picks(records: list[dict], weights: list[int]) -> dict:
    s_w = sum(weights) or 1
    nw = [w / s_w for w in weights]
    clean = []
    stores_counter: Counter[str] = Counter()
    discounted_count = 0
    for d in records:
        if not d.get("main") or d.get("susp") or d.get("dup"):
            continue
        stores_counter[str(d.get("st") or "Kaspi.kz")] += 1
        if _parse_positive_old_price(d.get("op"), d.get("p")) is not None:
            discounted_count += 1
        idx = round(sum((d["s"][i] or 0) * nw[i] for i in range(8)), 2)
        clean.append({**d, "idx": idx})
    clean.sort(key=lambda x: (x["p"], -x["idx"]))
    pareto = []
    mx = -1.0
    for item in clean:
        if item["idx"] > mx:
            pareto.append(item)
            mx = item["idx"]

    sweet = compute_sweet_spot(pareto, clean)

    reviewed = [d for d in clean if d["rev"] >= 15 and d["rat"] >= 4.7]
    if not reviewed:
        reviewed = [d for d in clean if d["rev"] >= 5]
    people = max(reviewed, key=lambda d: d["idx"] - math.log10(max(10, d["p"])) * 8) if reviewed else (pareto[-1] if pareto else None)
    return {
        "clean_count": len(clean),
        "pareto_count": len(pareto),
        "stores": dict(stores_counter),
        "discounted_count": discounted_count,
        "sweet": sweet,
        "people": people,
    }


def build_all(web_dir: Path = WEB_DIR, studio_dir: Path = STUDIO_DIR) -> dict:
    """Copy the SPA app shell, export lazy JSON datasets for all 26 categories, and write Pages metadata."""
    web_path = Path(web_dir)
    studio_path = Path(studio_dir)

    index_src = web_path / "index.html"
    assets_src = web_path / "assets"
    if not index_src.is_file():
        raise FileNotFoundError(f"Missing SPA shell entry: {index_src}")
    if not assets_src.is_dir():
        raise FileNotFoundError(f"Missing SPA assets directory: {assets_src}")

    # Validate ALL source datasets before writing studio/index.html or assets (atomic-safe order)
    bundles: list[tuple[dict, list[dict], dict]] = []
    missing_sources: list[str] = []
    for slug in CATEGORY_SLUGS:
        if slug == "monitors":
            if not Path("kaspi_monitors_analysis.csv").exists():
                missing_sources.append("kaspi_monitors_analysis.csv")
                continue
            bundles.append(load_monitors_bundle())
            continue
        pack_path = DATA_DIR / f"{slug}_studio.json"
        if not pack_path.exists():
            missing_sources.append(str(pack_path))
            continue
        with open(pack_path, "r", encoding="utf-8") as f:
            pack = json.load(f)
        bundles.append((pack["cfg"], pack["records"], pack["audit"]))

    if missing_sources:
        raise FileNotFoundError(
            f"Missing required category dataset(s) ({len(missing_sources)}/{len(CATEGORY_SLUGS)}): "
            + ", ".join(missing_sources)
        )

    studio_path.mkdir(parents=True, exist_ok=True)
    asset_ver = _compute_assets_version(assets_src)
    built_index_html = _version_index_html(index_src.read_text(encoding="utf-8"), asset_ver)
    _atomic_write_text(studio_path / "index.html", built_index_html)
    asset_count = _sync_assets_dir(assets_src, studio_path / "assets", js_version=asset_ver)
    functions_src = web_path / "functions"
    functions_count = 0
    if functions_src.is_dir():
        functions_count = _sync_assets_dir(functions_src, studio_path / "functions")

    # Explicitly clean legacy monolithic HTML files and deprecated global_monitors artifacts.
    for legacy_path in [
        *(studio_path / f"{slug}.html" for slug in CATEGORY_SLUGS),
        studio_path / "global_monitors.html",
        studio_path / "404.html",
        studio_path / "data" / "global_monitors.json",
        studio_path / "assets" / "monitors-db.js",
    ]:
        if legacy_path.exists():
            legacy_path.unlink()

    categories_dir = studio_path / "data" / "categories"
    categories_dir.mkdir(parents=True, exist_ok=True)
    expected_cat_files = {f"{slug}.json" for slug in CATEGORY_SLUGS}
    for existing in list(categories_dir.glob("*.json")):
        if existing.name not in expected_cat_files:
            existing.unlink()

    total_analyzed = total_clean = total_pareto = 0
    total_errors = total_inferred = total_dups = total_discounted = 0
    total_stores: Counter[str] = Counter()
    categories_meta: list[dict] = []
    all_deals_pool: list[dict] = []
    built_slugs: list[str] = []

    for cfg, records, audit in bundles:
        slug = str(cfg["slug"])
        built_slugs.append(slug)
        clean_title = strip_emoji(str(cfg["title"]))
        clean_cfg = {**cfg, "title": clean_title}
        clean_records = [_sanitize_record(r) for r in records]
        clean_audit = dict(audit)
        if "breakdown" not in clean_audit:
            clean_audit["breakdown"] = classify_audit_counts(clean_audit.get("counts"))
        if not clean_audit.get("data_updated_at"):
            clean_audit["data_updated_at"] = get_dataset_freshness(slug)

        cross_deals = compute_cross_store_deals(clean_records, clean_cfg["presets"][0]["w"], slug=slug, max_deals=16)
        all_deals_pool.extend(cross_deals[:3])

        cat_out = categories_dir / f"{slug}.json"
        cat_bytes = _atomic_write_json(
            cat_out,
            {"cfg": clean_cfg, "records": clean_records, "audit": clean_audit, "deals": cross_deals},
        )
        print(f"  Exported {cat_out} ({cat_bytes:,} bytes, {len(clean_records)} records, {len(cross_deals)} deals)")

        hp = compute_hub_picks(clean_records, clean_cfg["presets"][0]["w"])
        bd = clean_audit["breakdown"]
        err_cnt = int(bd.get("errors") or 0)
        inf_cnt = int(bd.get("inferred") or 0)
        dup_cnt = int(bd.get("duplicates") or 0)

        total_analyzed += int(clean_audit["total_models"])
        total_clean += int(hp["clean_count"])
        total_pareto += int(hp["pareto_count"])
        total_errors += err_cnt
        total_inferred += inf_cnt
        total_dups += dup_cnt
        total_discounted += int(hp["discounted_count"])
        total_stores.update(hp["stores"])

        nav_item = _NAV_BY_SLUG.get(slug, {})
        categories_meta.append(
            {
                "slug": slug,
                "title": clean_title,
                "label": strip_emoji(str(nav_item.get("label") or clean_title)),
                "group": _SLUG_TO_GROUP.get(slug, "pc"),
                "icon": str(nav_item.get("icon") or clean_cfg.get("icon") or slug),
                "total_models": int(clean_audit["total_models"]),
                "clean_count": int(hp["clean_count"]),
                "pareto_count": int(hp["pareto_count"]),
                "stores": hp["stores"],
                "discounted_count": int(hp["discounted_count"]),
                "errors": err_cnt,
                "inferred": inf_cnt,
                "duplicates": dup_cnt,
                "data_updated_at": str(clean_audit.get("data_updated_at") or ""),
                "sweet": _compact_hub_pick(hp["sweet"]),
                "people": _compact_hub_pick(hp["people"]),
            }
        )

    # Export methodologies for strictly the 26 category slugs.
    methodology_map = {slug: get_methodology(slug) for slug in CATEGORY_SLUGS}
    meth_out = studio_path / "data" / "methodology.json"
    meth_bytes = _atomic_write_json(meth_out, methodology_map)

    data_hasher = hashlib.sha256()
    for slug in sorted(CATEGORY_SLUGS):
        data_hasher.update(slug.encode("utf-8"))
        data_hasher.update(b"\0")
        data_hasher.update((categories_dir / f"{slug}.json").read_bytes())
        data_hasher.update(b"\0")
    data_hasher.update(meth_out.read_bytes())
    data_ver = data_hasher.hexdigest()[:10]

    # Pick top 12 cross-store arbitrage deals across categories (max 2 per category for diversity)
    all_deals_pool.sort(key=lambda x: (-(min(x["save_pct"], 45) * (0.5 + x["idx"] / 100.0)), -x["save_kzt"]))
    top_deals: list[dict] = []
    cat_deal_counts: Counter[str] = Counter()
    for deal in all_deals_pool:
        if cat_deal_counts[deal["slug"]] >= 2:
            continue
        top_deals.append(deal)
        cat_deal_counts[deal["slug"]] += 1
        if len(top_deals) >= 12:
            break

    manifest = {
        "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "asset_version": asset_ver,
        "data_version": data_ver,
        "category_count": len(categories_meta),
        "groups": CATEGORY_GROUPS,
        "totals": {
            "analyzed": total_analyzed,
            "clean": total_clean,
            "pareto": total_pareto,
            "stores": dict(total_stores),
            "discounted": total_discounted,
            "errors": total_errors,
            "inferred": total_inferred,
            "duplicates": total_dups,
        },
        "top_deals": top_deals,
        "categories": categories_meta,
    }
    manifest_out = studio_path / "data" / "manifest.json"
    manifest_bytes = _atomic_write_json(manifest_out, manifest)

    _atomic_write_text(studio_path / "_redirects", _build_redirects_content(CATEGORY_SLUGS))
    _atomic_write_text(studio_path / "_headers", build_headers_content(built_index_html))
    _atomic_write_text(studio_path / "robots.txt", ROBOTS_CONTENT)

    print(
        f"Built SPA Studio in {studio_path}: index.html + {asset_count} asset(s) (v={asset_ver}), "
        f"{functions_count} function(s), "
        f"{len(built_slugs)} categories, manifest={manifest_bytes:,} bytes, "
        f"methodology={meth_bytes:,} bytes ({len(methodology_map)} slugs)"
    )
    return manifest


if __name__ == "__main__":
    build_all()

"""Build static SPA App Shell + lazy JSON datasets for Kaspi Tech Studio."""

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

from analyzers.common import classify_audit_counts, compute_spec_confidence, get_dataset_freshness
from analyzers.methodology import INDEX_METHODOLOGY, get_methodology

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
    "ext": '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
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
        "id": "peripherals",
        "label": "Периферия",
        "full_label": "Периферия",
        "slugs": ["mice", "keyboards", "headphones", "controllers"],
    },
    {
        "id": "mobile",
        "label": "Мобильные",
        "full_label": "Мобильные устройства",
        "slugs": ["smartphones", "tablets"],
    },
    {
        "id": "appliances",
        "label": "Бытовая",
        "full_label": "Бытовая техника",
        "slugs": ["meat_grinders"],
    },
]

_SLUG_TO_GROUP = {slug: grp["id"] for grp in CATEGORY_GROUPS for slug in grp["slugs"]}
CATEGORY_SLUGS: tuple[str, ...] = tuple(slug for grp in CATEGORY_GROUPS for slug in grp["slugs"])

STUDIO_NAV: list[dict] = [
    {"slug": "index",           "label": "Хаб",          "icon": "index",           "file": "index.html",           "href": "/"},
    {"slug": "global_monitors", "label": "Все мониторы", "icon": "global_monitors", "file": "global_monitors.html", "href": "/global_monitors"},
    {"slug": "monitors",        "label": "Мониторы",     "icon": "monitors",        "file": "monitors.html",        "href": "/monitors",        "group": "pc"},
    {"slug": "cpus",            "label": "CPU",          "icon": "cpus",            "file": "cpus.html",            "href": "/cpus",            "group": "pc"},
    {"slug": "gpus",            "label": "GPU",          "icon": "gpus",            "file": "gpus.html",            "href": "/gpus",            "group": "pc"},
    {"slug": "motherboards",    "label": "Платы",        "icon": "motherboards",    "file": "motherboards.html",    "href": "/motherboards",    "group": "pc"},
    {"slug": "ram",             "label": "ОЗУ",          "icon": "ram",             "file": "ram.html",             "href": "/ram",             "group": "pc"},
    {"slug": "ssds",            "label": "SSD",          "icon": "ssds",            "file": "ssds.html",            "href": "/ssds",            "group": "pc"},
    {"slug": "hdds",            "label": "HDD",          "icon": "hdds",            "file": "hdds.html",            "href": "/hdds",            "group": "pc"},
    {"slug": "psu",             "label": "БП",           "icon": "psu",             "file": "psu.html",             "href": "/psu",             "group": "pc"},
    {"slug": "coolers",         "label": "Кулеры",       "icon": "coolers",         "file": "coolers.html",         "href": "/coolers",         "group": "pc"},
    {"slug": "cases",           "label": "Корпуса",      "icon": "cases",           "file": "cases.html",           "href": "/cases",           "group": "pc"},
    {"slug": "mice",            "label": "Мышки",        "icon": "mice",            "file": "mice.html",            "href": "/mice",            "group": "peripherals"},
    {"slug": "keyboards",       "label": "Клавы",        "icon": "keyboards",       "file": "keyboards.html",       "href": "/keyboards",       "group": "peripherals"},
    {"slug": "headphones",      "label": "Наушники",     "icon": "headphones",      "file": "headphones.html",      "href": "/headphones",      "group": "peripherals"},
    {"slug": "controllers",     "label": "Геймпады",     "icon": "controllers",     "file": "controllers.html",     "href": "/controllers",     "group": "peripherals"},
    {"slug": "smartphones",     "label": "Смартфоны",    "icon": "smartphones",     "file": "smartphones.html",     "href": "/smartphones",     "group": "mobile"},
    {"slug": "tablets",         "label": "Планшеты",     "icon": "tablets",         "file": "tablets.html",         "href": "/tablets",         "group": "mobile"},
    {"slug": "meat_grinders",   "label": "Мясорубки",    "icon": "meat_grinders",   "file": "meat_grinders.html",   "href": "/meat_grinders",   "group": "appliances"},
]

_NAV_BY_SLUG = {item["slug"]: item for item in STUDIO_NAV}

_INLINE_SCRIPT_RE = re.compile(r"<script>([\s\S]*?)</script>", re.I)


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


def _sync_assets_dir(src_dir: Path, dst_dir: Path) -> int:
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


def _sanitize_record(rec: dict) -> dict:
    clean = {k: v for k, v in rec.items() if k != "_mkey"} if "_mkey" in rec else dict(rec)
    if "cf" not in clean or "cfp" not in clean or "cfn" not in clean:
        cf, cfp, cfn = compute_spec_confidence(clean)
        clean["cf"], clean["cfp"], clean["cfn"] = cf, cfp, cfn
    return clean


def _compact_hub_pick(item: dict | None) -> dict | None:
    if not item:
        return None
    return {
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


def _build_redirects_content(slugs: list[str] | tuple[str, ...]) -> str:
    lines = ["/global_monitors.html /global_monitors 301"]
    for slug in slugs:
        lines.append(f"/{slug}.html /{slug} 301")
    return "\n".join(lines) + "\n"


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


def build_all(web_dir: Path = WEB_DIR, studio_dir: Path = STUDIO_DIR) -> dict:
    """Copy the SPA app shell, export lazy JSON datasets, and write Cloudflare Pages metadata."""
    web_path = Path(web_dir)
    studio_path = Path(studio_dir)

    index_src = web_path / "index.html"
    assets_src = web_path / "assets"
    if not index_src.is_file():
        raise FileNotFoundError(f"Missing SPA shell entry: {index_src}")
    if not assets_src.is_dir():
        raise FileNotFoundError(f"Missing SPA assets directory: {assets_src}")

    studio_path.mkdir(parents=True, exist_ok=True)
    _atomic_copy_file(index_src, studio_path / "index.html")
    asset_count = _sync_assets_dir(assets_src, studio_path / "assets")

    # Remove legacy monolithic top-level HTML files (only index.html should remain).
    for legacy_name in [*(f"{slug}.html" for slug in CATEGORY_SLUGS), "global_monitors.html", "404.html"]:
        legacy_path = studio_path / legacy_name
        if legacy_path.exists():
            legacy_path.unlink()

    bundles: list[tuple[dict, list[dict], dict]] = []
    if Path("kaspi_monitors_analysis.csv").exists():
        bundles.append(load_monitors_bundle())
    for slug in CATEGORY_SLUGS:
        if slug == "monitors":
            continue
        pack_path = DATA_DIR / f"{slug}_studio.json"
        if pack_path.exists():
            with open(pack_path, "r", encoding="utf-8") as f:
                pack = json.load(f)
            bundles.append((pack["cfg"], pack["records"], pack["audit"]))

    categories_dir = studio_path / "data" / "categories"
    categories_dir.mkdir(parents=True, exist_ok=True)

    total_analyzed = total_clean = total_pareto = 0
    total_errors = total_inferred = total_dups = 0
    categories_meta: list[dict] = []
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

        cat_out = categories_dir / f"{slug}.json"
        cat_bytes = _atomic_write_json(cat_out, {"cfg": clean_cfg, "records": clean_records, "audit": clean_audit})
        print(f"  Exported {cat_out} ({cat_bytes:,} bytes, {len(clean_records)} records)")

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
                "errors": err_cnt,
                "inferred": inf_cnt,
                "duplicates": dup_cnt,
                "data_updated_at": str(clean_audit.get("data_updated_at") or ""),
                "sweet": _compact_hub_pick(hp["sweet"]),
                "people": _compact_hub_pick(hp["people"]),
            }
        )

    # Export methodologies for all 18 slugs (17 categories + global_monitors).
    methodology_slugs = list(INDEX_METHODOLOGY.keys())
    for required_slug in (*CATEGORY_SLUGS, "global_monitors"):
        if required_slug not in methodology_slugs:
            methodology_slugs.append(required_slug)
    methodology_map = {slug: get_methodology(slug) for slug in methodology_slugs}
    meth_out = studio_path / "data" / "methodology.json"
    meth_bytes = _atomic_write_json(meth_out, methodology_map)

    gm_meta = None
    gm_meta_path = DATA_DIR / "global_monitors_meta.json"
    if gm_meta_path.exists():
        try:
            gm_meta = json.loads(gm_meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            gm_meta = None

    manifest = {
        "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "category_count": len(categories_meta),
        "groups": CATEGORY_GROUPS,
        "totals": {
            "analyzed": total_analyzed,
            "clean": total_clean,
            "pareto": total_pareto,
            "errors": total_errors,
            "inferred": total_inferred,
            "duplicates": total_dups,
        },
        "categories": categories_meta,
        "global_monitors": gm_meta,
    }
    manifest_out = studio_path / "data" / "manifest.json"
    manifest_bytes = _atomic_write_json(manifest_out, manifest)

    index_html_text = index_src.read_text(encoding="utf-8")
    _atomic_write_text(studio_path / "_redirects", _build_redirects_content(CATEGORY_SLUGS))
    _atomic_write_text(studio_path / "_headers", build_headers_content(index_html_text))
    _atomic_write_text(studio_path / "robots.txt", ROBOTS_CONTENT)

    print(
        f"Built SPA Studio in {studio_path}: index.html + {asset_count} asset(s), "
        f"{len(built_slugs)} categories, manifest={manifest_bytes:,} bytes, "
        f"methodology={meth_bytes:,} bytes ({len(methodology_map)} slugs)"
    )
    return manifest


if __name__ == "__main__":
    build_all()

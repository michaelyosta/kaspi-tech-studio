#!/usr/bin/env python3
"""
Unified Global + Kaspi Monitors Pipeline (BuildCores Open DB + PCPartPicker USD + Kaspi/CN Monitors).

Places BOTH Western/Global Open DB monitors (`buildcores/buildcores-open-db`, 3,685+ models) AND
Kaspi/Chinese/local market monitors (`kaspi_monitors_analysis.csv`, Sanc/ARDOR/Titan Army/Dahua/HKC/etc.)
onto ONE identical 0..100 engineering scale with instant source switching:
  - 🌐+🇰🇿 All together (unified scale)
  - 🌐 Global Open DB
  - 🇰🇿 Available on Kaspi.kz (with real KZT prices, reviews & KZT Pareto frontier)
  - 🇨🇳 Chinese / local market only (not in Western Open DB)
  - ✨ Matched (factory Open DB specs + real Kaspi KZT price & PSU type)

Usage:
    .venv/bin/python global_monitors.py            # Fetch/update open DB + merge Kaspi + build dashboard
    .venv/bin/python global_monitors.py --offline  # Rebuild from local caches without network
"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import re
import tempfile
import subprocess
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from analyzers.methodology import get_methodology

DATA_DIR = Path("data")
STUDIO_DIR = Path("studio")
OPENDB_CACHE_DIR = DATA_DIR / "open_db_cache"
RAW_JSONL_PATH = DATA_DIR / "global_monitors_raw.jsonl"
PCPP_CACHE_PATH = DATA_DIR / "pcpp_monitors_usd.json"
KASPI_MONITORS_CSV = Path("kaspi_monitors_analysis.csv")
KASPI_MONITORS_RAW = Path("kaspi_monitors_raw.jsonl")

BUILDCORES_REPO = "https://github.com/buildcores/buildcores-open-db.git"
BUILDCORES_ZIP_URLS = (
    "https://github.com/buildcores/buildcores-open-db/archive/refs/heads/main.zip",
    "https://github.com/buildcores/buildcores-open-db/archive/refs/heads/master.zip",
)
PCPP_MONITOR_URLS = (
    "https://raw.githubusercontent.com/docyx/pc-part-dataset/main/data/json/monitor.json",
    "https://raw.githubusercontent.com/docyx/pc-part-dataset/master/data/json/monitor.json",
)

TIER1_MONITOR_BRANDS = {
    "lg", "samsung", "dell", "alienware", "asus", "rog", "msi", "gigabyte", "aorus",
    "benq", "zowie", "acer", "predator", "aoc", "philips", "hp", "omen", "lenovo",
    "viewsonic", "eizo", "nec", "apple", "sony", "iiyama", "corsair", "cooler master",
    "asrock", "proart", "pixio",
}
TIER2_CN_BRANDS = {
    "ktc", "innocn", "xiaomi", "redmi", "huawei", "titan army", "koorui", "hkc",
    "sanc", "thunderobot", "machenike", "dahua", "hikvision", "ardor gaming",
    "hisense", "tcl", "skyworth", "unv", "dexp", "sibolan",
}

PRESETS: list[dict[str, Any]] = [
    {"id": "balanced", "label": "⚖️ Универсальный", "w": [24, 18, 18, 10, 12, 8, 6, 4]},
    {
        "id": "esports", "label": "🎮 Киберспорт (≥240 Гц)", "w": [14, 34, 10, 22, 6, 6, 6, 2],
        "constraints": {"min_hz": 240, "max_rt": 1.5},
        "constraint_note": "Только мониторы с частотой ≥ 240 Гц и временем отклика ≤ 1.5 мс",
    },
    {
        "id": "oled", "label": "🌌 OLED / QD-OLED", "w": [34, 18, 16, 12, 10, 6, 2, 2],
        "constraints": {"panel_in": ["QD-OLED", "OLED"]},
        "constraint_note": "Только OLED и QD-OLED матрицы с бесконечным контрастом",
    },
    {
        "id": "code", "label": "💻 Код и работа (≥QHD, ≥105 PPI)", "w": [16, 8, 34, 4, 10, 18, 4, 6],
        "constraints": {"min_ppi": 105, "min_w": 2560, "panel_in": ["IPS", "Fast/Nano IPS", "Mini-LED", "OLED", "QD-OLED"]},
        "constraint_note": "Чёткий текст: ≥ 2560 px по ширине, плотность ≥ 105 PPI, без TN/VA-смазывания шрифтов",
    },
    {
        "id": "creator", "label": "🎨 4K / HDR / Цвет", "w": [24, 6, 28, 4, 20, 12, 2, 4],
        "constraints": {"min_w": 3840, "panel_in": ["IPS", "Fast/Nano IPS", "Mini-LED", "OLED", "QD-OLED"]},
        "constraint_note": "Только 4K/5K/6K (≥ 3840 px) на матрицах IPS / Mini-LED / OLED",
    },
    {
        "id": "ultrawide", "label": "🖥️ Ультраширокий (21:9 / 32:9)", "w": [22, 18, 22, 10, 12, 8, 6, 2],
        "constraints": {"ultrawide": True},
        "constraint_note": "Только ультраширокие экраны 21:9 и 32:9 (соотношение ≥ 2.1:1)",
    },
]

SCORE_LABELS = [
    "Матрица и контраст",
    "Частота (Гц)",
    "Разрешение и PPI",
    "Отклик (мс GtG)",
    "Яркость и HDR",
    "Порты (DP/HDMI/USB-C)",
    "VRR и формат экрана",
    "Бренд и полнота спек",
]

SKIP_MODEL_CODE_RE = re.compile(
    r"^(?:\d+hz|\d+ms|\d+k|\d+p|\d+bit|\d+w|1080p|1440p|2160p|5k2k|hdr\d*|gen\d+|v\d+|"
    r"ips|va|tn|oled|hdmi|dp|usb|vga|full|hd|uhd|qhd|wqhd|fhd|black|white|silver|gray|grey|curved|gaming|monitor)$",
    re.I,
)


def _norm_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


CANONICAL_BRAND_NAMES: dict[str, str] = {
    "asus": "ASUS",
    "dell": "Dell",
    "alienware": "Alienware",
    "gigabyte": "Gigabyte",
    "aorus": "AORUS",
    "iiyama": "iiyama",
    "koorui": "KOORUI",
    "titan army": "Titan Army",
    "vega": "VEGA",
    "viewsonic": "ViewSonic",
    "lg": "LG",
    "msi": "MSI",
    "aoc": "AOC",
    "hp": "HP",
    "tcl": "TCL",
    "hkc": "HKC",
    "ktc": "KTC",
    "innocn": "INNOCN",
    "dexp": "DEXP",
    "ardor gaming": "ARDOR GAMING",
    "thunderobot": "ThundeRobot",
    "sanc": "Sanc",
    "dahua": "Dahua",
    "hikvision": "Hikvision",
    "xiaomi": "Xiaomi",
    "redmi": "Redmi",
    "huawei": "Huawei",
    "samsung": "Samsung",
    "benq": "BenQ",
    "zowie": "ZOWIE",
    "acer": "Acer",
    "philips": "Philips",
    "lenovo": "Lenovo",
    "sony": "Sony",
    "apple": "Apple",
    "eizo": "EIZO",
    "nec": "NEC",
    "asrock": "ASRock",
    "corsair": "Corsair",
    "cooler master": "Cooler Master",
    "qmax": "Qmax",
    "xtreon": "XTREON",
    "unv": "UNV",
    "sibolan": "Sibolan",
    "machenike": "Machenike",
}


def _canonical_brand_display(brand: str) -> str:
    s = re.sub(r"\s+", " ", str(brand or "").strip())
    if not s:
        return "Без бренда"
    return CANONICAL_BRAND_NAMES.get(s.lower(), s)


def _norm_brand(brand: str) -> str:
    bl = str(brand or "").strip().lower()
    if "alienware" in bl:
        return "dell"
    if "zowie" in bl:
        return "benq"
    if "predator" in bl:
        return "acer"
    if any(k in bl for k in ("rog", "tuf", "proart")):
        return "asus"
    if "aorus" in bl:
        return "gigabyte"
    if "omen" in bl:
        return "hp"
    return re.sub(r"[^a-z0-9]", "", bl)


GENERIC_SKU_PREFIX_RE = re.compile(r"^(?:hx\d[a-z]{2}|210[a-z0-9]*|90lm[a-z0-9]*|um[a-z0-9]{2,}|6\d[a-z]{2}[a-z0-9]*|gmaster[a-z0-9]*)$", re.I)

KNOWN_DUAL_MODE_GLOBAL: list[tuple[re.Pattern, int, int]] = [
    (re.compile(r"xg27jcg|rog\s*strix\s*5k|90lm0d70", re.I), 180, 330),
    (re.compile(r"32gs95u[ev]", re.I), 240, 480),
    (re.compile(r"45gx950a", re.I), 165, 330),
    (re.compile(r"xg27ucgr", re.I), 160, 485),
    (re.compile(r"xg27ucg\b|xg32ucwg", re.I), 165, 330),
    (re.compile(r"272urdf|g\s*pro\s*27u|g\s*pro\s*32u", re.I), 160, 320),
    (re.compile(r"321upd|275upd", re.I), 144, 288),
    (re.compile(r"vg27uqel5a", re.I), 80, 310),
    (re.compile(r"ls27fg706|27g810a", re.I), 180, 360),
    (re.compile(r"27gx790b|276qrdy54", re.I), 540, 720),
]


def _is_valid_dedup_mpn(mpn: str) -> bool:
    mk = _norm_key(mpn)
    if len(mk) < 5:
        return False
    if not (re.search(r"[a-z]", mk) and re.search(r"\d", mk)):
        return False
    if SKIP_MODEL_CODE_RE.match(mk) or GENERIC_SKU_PREFIX_RE.match(mk):
        return False
    return True


def _extract_model_codes(text: str) -> list[str]:
    out: list[str] = []
    for tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-/]{3,}", str(text or "")):
        # Strip trailing regional/color packaging suffixes (/BK, /00, /01, -B, -W, -EU, -RU)
        trimmed = re.sub(r"(?:/(?:00|01|bk|eu|ru|kz|us)|-(?:b|w|bk|wh|eu|ru|kz|us|uk))$", "", tok, flags=re.I)
        parts = [tok, trimmed]
        if "/" in tok:
            left = tok.split("/", 1)[0]
            if len(re.sub(r"[^a-z0-9]", "", left.lower())) >= 6:
                parts.append(left)
        for cand_tok in parts:
            clean = re.sub(r"[^a-z0-9]", "", cand_tok.lower())
            if (
                len(clean) >= 5
                and re.search(r"[a-z]", clean)
                and re.search(r"\d", clean)
                and not SKIP_MODEL_CODE_RE.match(clean)
                and not GENERIC_SKU_PREFIX_RE.match(clean)
            ):
                out.append(clean)
    return list(dict.fromkeys(out))


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(val) else None
    s = str(val).strip()
    if not s or s.lower() == "nan":
        return None
    m = re.search(r"(\d+(?:[.,]\d+)?)", s)
    return float(m.group(1).replace(",", ".")) if m else None


def fetch_buildcores_monitors(cache_dir: Path = OPENDB_CACHE_DIR) -> list[dict[str, Any]]:
    """Fetch ONLY `/open-db/Monitor/` JSON files from `buildcores/buildcores-open-db`."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    repo_dir = cache_dir / "buildcores-open-db"
    monitor_dir = repo_dir / "open-db" / "Monitor"

    git_ok = False
    try:
        if (repo_dir / ".git").exists():
            print("[open-db] Updating cached buildcores-open-db (Monitor sparse checkout)...")
            res = subprocess.run(
                ["git", "-C", str(repo_dir), "pull", "--ff-only", "--depth", "1"],
                capture_output=True, text=True, timeout=120,
            )
            git_ok = res.returncode == 0 and monitor_dir.exists()
        else:
            print("[open-db] Sparse-cloning open-db/Monitor from github.com/buildcores/buildcores-open-db...")
            res = subprocess.run(
                ["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse", BUILDCORES_REPO, str(repo_dir)],
                capture_output=True, text=True, timeout=180,
            )
            if res.returncode == 0:
                res2 = subprocess.run(
                    ["git", "-C", str(repo_dir), "sparse-checkout", "set", "open-db/Monitor"],
                    capture_output=True, text=True, timeout=120,
                )
                git_ok = res2.returncode == 0 and monitor_dir.exists()
    except Exception as exc:
        print(f"[open-db] Git sparse-checkout unavailable ({exc}), falling back to HTTPS zip...")

    items: list[dict[str, Any]] = []
    if git_ok and monitor_dir.exists():
        for jf in sorted(monitor_dir.glob("*.json")):
            try:
                items.append(json.loads(jf.read_text(encoding="utf-8")))
            except Exception:
                continue
        print(f"[open-db] Loaded {len(items):,} monitor JSON records via git sparse-checkout.")
        return items

    for url in BUILDCORES_ZIP_URLS:
        try:
            print(f"[open-db] Downloading archive {url} ...")
            req = urllib.request.Request(url, headers={"User-Agent": "KaspiTechStudio-GlobalMonitors/1.0"})
            with urllib.request.urlopen(req, timeout=90) as resp:
                raw_zip = resp.read()
            with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
                for name in zf.namelist():
                    if "/open-db/Monitor/" in name and name.endswith(".json"):
                        try:
                            items.append(json.loads(zf.read(name).decode("utf-8")))
                        except Exception:
                            continue
            if items:
                print(f"[open-db] Loaded {len(items):,} monitor JSON records from zip archive.")
                return items
        except Exception as exc:
            print(f"[open-db] Zip attempt failed ({url}): {exc}")

    return items


def fetch_pcpp_usd_prices(cache_path: Path = PCPP_CACHE_PATH, offline: bool = False) -> dict[str, Any]:
    """Optionally load MIT-licensed `docyx/pc-part-dataset` monitor USD reference prices with physical spec metadata."""
    raw_list: list[dict[str, Any]] = []
    if not offline:
        for url in PCPP_MONITOR_URLS:
            try:
                print(f"[usd-ref] Fetching USD reference prices from {url} ...")
                req = urllib.request.Request(url, headers={"User-Agent": "KaspiTechStudio-GlobalMonitors/1.0"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    raw_list = json.loads(resp.read().decode("utf-8"))
                if raw_list:
                    cache_path.parent.mkdir(parents=True, exist_ok=True)
                    cache_path.write_text(json.dumps(raw_list, ensure_ascii=False), encoding="utf-8")
                    break
            except Exception as exc:
                print(f"[usd-ref] Could not fetch {url}: {exc}")
    if not raw_list and cache_path.exists():
        try:
            raw_list = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            raw_list = []

    lookup: dict[str, list[dict[str, Any]]] = {}
    for row in raw_list:
        p = _safe_float(row.get("price"))
        if not p or p < 40 or p > 15000:
            continue
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        nk = _norm_key(name)
        rw, rh = _parse_resolution(row.get("resolution"))
        cand = {
            "price": p,
            "brand": _norm_brand(name.split()[0]),
            "diag": _safe_float(row.get("screen_size")),
            "w": rw,
            "h": rh,
            "hz": _safe_float(row.get("refresh_rate")),
            "is_oled": "oled" in f"{row.get('panel_type') or ''} {name}".lower(),
            "name_k": nk,
        }
        if nk:
            lookup.setdefault(nk, []).append(cand)
        for tok in re.findall(r"[A-Za-z0-9\-]{5,}", name):
            if re.search(r"[A-Za-z]", tok) and re.search(r"\d", tok):
                tl = _norm_key(tok)
                if len(tl) >= 5 and not SKIP_MODEL_CODE_RE.match(tl) and not GENERIC_SKU_PREFIX_RE.match(tl):
                    lookup.setdefault(f"tok:{tl}", []).append(cand)
    print(f"[usd-ref] Indexed {len(lookup):,} USD reference price keys from {len(raw_list):,} PCPartPicker entries.")
    return lookup


def _match_usd_price(
    usd_lookup: dict[str, Any] | None,
    name: str,
    brand: str,
    mpns: list[str],
    diag: float,
    w: int,
    h: int,
    hz: int,
    panel_grp: str,
) -> float | None:
    """Match USD reference price with strict brand + physical spec validation (size, resolution, Hz, OLED)."""
    if not usd_lookup:
        return None
    nb = _norm_brand(brand)
    is_oled = panel_grp in ("OLED", "QD-OLED")

    def _pick(key: str) -> float | None:
        val = usd_lookup.get(key)
        if val is None:
            return None
        if isinstance(val, (int, float)):
            return float(val)
        if not isinstance(val, list):
            return None
        good: list[float] = []
        for c in val:
            cb = c.get("brand") or ""
            if cb and nb and cb != nb and nb not in (c.get("name_k") or ""):
                continue
            cd = c.get("diag")
            if cd and abs(cd - diag) > 1.5:
                continue
            cw, ch = c.get("w") or 0, c.get("h") or 0
            if cw and ch and (cw != w or ch != h):
                continue
            chz = c.get("hz")
            if chz and hz and abs(chz - hz) > 15:
                continue
            if bool(c.get("is_oled")) != is_oled:
                continue
            good.append(float(c["price"]))
        return min(good) if good else None

    hit = _pick(_norm_key(name))
    if hit is not None:
        return hit
    for mpn in mpns:
        mk = _norm_key(mpn)
        if len(mk) >= 5 and _is_valid_dedup_mpn(mpn):
            hit = _pick(f"tok:{mk}")
            if hit is not None:
                return hit
    for tok in re.findall(r"[A-Za-z0-9\-]{5,}", name):
        if re.search(r"[A-Za-z]", tok) and re.search(r"\d", tok):
            tk = _norm_key(tok)
            if len(tk) >= 5 and not SKIP_MODEL_CODE_RE.match(tk) and not GENERIC_SKU_PREFIX_RE.match(tk):
                hit = _pick(f"tok:{tk}")
                if hit is not None:
                    return hit
    return None


def _parse_resolution(res_obj: Any) -> tuple[int, int]:
    if isinstance(res_obj, dict):
        w = int(_safe_float(res_obj.get("horizontalRes") or res_obj.get("width")) or 0)
        h = int(_safe_float(res_obj.get("verticalRes") or res_obj.get("height")) or 0)
        return w, h
    if isinstance(res_obj, (list, tuple)) and len(res_obj) >= 2:
        return int(_safe_float(res_obj[0]) or 0), int(_safe_float(res_obj[1]) or 0)
    if isinstance(res_obj, str):
        m = re.search(r"(\d{3,4})\s*[x×х]\s*(\d{3,4})", res_obj, re.I)
        if m:
            return int(m.group(1)), int(m.group(2))
    return 0, 0


def _classify_panel(panel_raw: str, name: str, brand: str = "") -> tuple[str, str]:
    """Return (canonical_panel_group, display_panel_label). Explicit panel_raw with word boundaries wins first."""
    pr = (panel_raw or "").strip().lower()
    nm = (name or "").strip().lower()
    if brand:
        nm_clean = re.sub(rf"\b{re.escape(brand.strip().lower())}\b", " ", nm)
    else:
        nm_clean = nm
    # Strip false-positive brand/series substrings ("phil-ips", "va-lue line")
    nm_clean = re.sub(r"\b(?:philips|value)\b", " ", nm_clean)
    hay_both = f"{pr} {nm_clean}"

    # 1. Premium technologies (OLED / QD-OLED / Mini-LED)
    if re.search(r"\bqd[\-\s]?oled\b|qdoled", hay_both):
        return "QD-OLED", "QD-OLED"
    if re.search(r"\b(?:woled|oled)\b", hay_both):
        return "OLED", ("WOLED" if re.search(r"\bwoled\b", hay_both) else "OLED")
    if re.search(r"\bmini[\-\s]?led\b|miniled", hay_both):
        base = "IPS" if re.search(r"\bips\b", hay_both) else ("VA" if re.search(r"\bva\b", hay_both) else "")
        return "Mini-LED", f"Mini-LED{(' ' + base) if base else ''}"

    def _match_lcd(txt: str) -> tuple[str, str] | None:
        if re.search(r"\b(?:nano\s*ips|fast\s*ips|rapid\s*ips|ss\s*ips|ah[\-\s]?ips|ips\s*black)\b", txt):
            lbl = "IPS Black" if re.search(r"\bips\s*black\b", txt) else ("Nano IPS" if re.search(r"\bnano\s*ips\b", txt) else "Fast IPS")
            return "Fast/Nano IPS", lbl
        if re.search(r"\b(?:ips|pls|ads|ahva)\b", txt):
            if re.search(r"\bips\s*black\b", nm_clean):
                return "Fast/Nano IPS", "IPS Black"
            if re.search(r"\b(?:nano\s*ips|fast\s*ips|rapid\s*ips|ss\s*ips)\b", nm_clean):
                return "Fast/Nano IPS", ("Nano IPS" if re.search(r"\bnano\s*ips\b", nm_clean) else "Fast IPS")
            return "IPS", "IPS"
        if re.search(r"\b(?:fast\s*va|rapid\s*va|va|sva|mva|hva)\b", txt):
            return "VA", ("Fast VA" if re.search(r"\b(?:fast|rapid)\s*va\b", hay_both) else "VA")
        if re.search(r"\btn\b", txt):
            return "TN", "TN"
        return None

    # 2. Explicit panel_raw ALWAYS wins over name substrings (fixes Philips VA/TN -> IPS & ViewSonic VA1903H TN -> VA!)
    hit = _match_lcd(pr)
    if hit:
        return hit
    hit = _match_lcd(nm_clean)
    if hit:
        return hit
    return "Другое", (panel_raw.strip() or "Не указано")


def _classify_resolution_label(w: int, h: int) -> str:
    if w >= 5120 and h >= 2160:
        return "5K / 6K+" if h >= 2800 else "5K2K UW"
    if w >= 5120 and h >= 1440:
        return "DQHD 32:9"
    if w >= 3840 and h >= 2100:
        return "4K UHD"
    if w >= 3440 and h >= 1400:
        return "UWQHD 21:9"
    if w >= 2560 and h >= 1400:
        return "QHD 1440p"
    if w >= 2560 and h >= 1080:
        return "UWFHD 21:9"
    if w >= 1920 and h >= 1080:
        return "FHD 1080p"
    if w > 0 and h > 0:
        return f"{w}×{h}"
    return "Не указано"


def _parse_ports_from_text_and_inputs(conn_str: str, inputs: Any = None, force_usbc: bool = False) -> dict[str, Any]:
    conn_clean = re.sub(r"\s+", " ", str(conn_str or "")).strip()
    parts: list[str] = []
    if isinstance(inputs, list) and inputs:
        counts: Counter[str] = Counter()
        for inp in inputs:
            if not isinstance(inp, dict):
                continue
            cname_raw = str(inp.get("connector") or inp.get("type") or "").strip().lower()
            cname = {
                "displayport": "DP", "hdmi": "HDMI", "usb_c": "USB-C", "usb-c": "USB-C",
                "thunderbolt": "Thunderbolt", "dvi": "DVI", "vga": "VGA",
            }.get(cname_raw, cname_raw.upper())
            ver = re.sub(r"\s+", " ", str(inp.get("version_label") or inp.get("version") or "")).strip()
            ver = re.sub(r"^(?:displayport|dp|hdmi|usb[\-_ ]?c|thunderbolt)\s*", "", ver, flags=re.I).strip()
            lbl = f"{cname} {ver}".strip() if cname else ver
            if lbl:
                counts[lbl] += 1
        parts = [f"{cnt}× {lbl}" if cnt > 1 else lbl for lbl, cnt in counts.items()]
    summary = ", ".join(parts) if parts else conn_clean
    sl = f"{summary} {conn_clean}".lower()

    has_dp21 = bool(re.search(r"(?:displayport|dp)\s*2\.[01]", sl))
    has_dp14 = has_dp21 or bool(re.search(r"(?:displayport|dp)\s*1\.4", sl))
    has_dp = has_dp14 or ("displayport" in sl or bool(re.search(r"\bdp\b", sl)))
    has_hdmi21 = bool(re.search(r"hdmi\s*2\.1", sl))
    has_hdmi20 = has_hdmi21 or bool(re.search(r"hdmi\s*2\.0", sl))
    has_hdmi = has_hdmi20 or ("hdmi" in sl)
    has_usbc = force_usbc or any(k in sl for k in ("usb-c", "usb_c", "usb type-c", "type-c", "thunderbolt"))

    return {
        "summary": summary or "Не указано",
        "dp21": has_dp21,
        "dp14": has_dp14,
        "dp": has_dp,
        "hdmi21": has_hdmi21,
        "hdmi20": has_hdmi20,
        "hdmi": has_hdmi,
        "usbc": has_usbc,
    }


def _extract_identifiers(raw: dict[str, Any]) -> tuple[list[str], str]:
    """Return (mpns_list, first_ean), filtering out synthetic 16-char hex hashes."""
    meta = raw.get("metadata") or {}
    mpns: list[str] = []

    def _add_mpn(v: str) -> None:
        s = v.strip()
        if not s or re.fullmatch(r"[0-9a-f]{16}", s):
            return
        if s not in mpns:
            mpns.append(s)

    for pn in (meta.get("part_numbers") or []):
        _add_mpn(str(pn or ""))
    ean = ""
    ident = raw.get("identifiers")
    ident_list = ident.get("identifiers", []) if isinstance(ident, dict) else (ident if isinstance(ident, list) else [])
    for row in ident_list:
        if not isinstance(row, dict):
            continue
        t = str(row.get("type") or "").lower()
        v = str(row.get("value") or "").strip()
        if not v:
            continue
        if t == "mpn":
            _add_mpn(v)
        elif t in ("ean", "upc", "gtin") and not ean:
            ean = v
    return mpns, ean


def _build_search_query(brand: str, name: str, mpns: list[str]) -> str:
    """Build a clean human-searchable query for Kaspi.kz / DisplaySpecifications."""
    for tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]{3,}", name):
        if re.search(r"[A-Za-z]", tok) and re.search(r"\d", tok) and not SKIP_MODEL_CODE_RE.match(tok):
            return f"{brand} {tok}" if brand.lower() not in tok.lower() else tok
    for m in mpns:
        if not re.match(r"^(?:90lm|210-|500\d{5})", m, re.I):
            return f"{brand} {m}" if brand.lower() not in m.lower() else m
    cleaned = re.sub(r'\b\d+(?:\.\d+)?["″]\b|\b(?:monitor|curved|gaming|black|white|silver|черный|белый|—)\b', " ", name, flags=re.I)
    return re.sub(r"\s+", " ", cleaned).strip()[:60]


def _build_scored_record(
    *,
    rec_id: str,
    src: str,
    name: str,
    brand: str,
    diag: float,
    w: int,
    h: int,
    hz: int,
    panel_raw: str,
    rt_ms: float | None,
    bright: int | None,
    hdr_raw: str,
    sync_raw: str,
    is_curved: bool,
    aspect_str: str,
    ports: dict[str, Any],
    mpns: list[str],
    ean: str,
    price_usd: float | None = None,
    price_kzt: int | None = None,
    kaspi_url: str = "",
    rating: float = 0.0,
    reviews: int = 0,
    psu_type: str = "",
    store: str = "",
) -> dict[str, Any]:
    """Unified 8-criterion pure-quality monitor scorer (identical math for Open DB & Kaspi!)."""
    brand = _canonical_brand_display(brand)
    aspect = round(w / max(1, h), 2)
    if not aspect_str:
        aspect_str = "32:9" if aspect >= 3.0 else ("21:9" if aspect >= 2.1 else ("16:10" if 1.55 <= aspect <= 1.65 else "16:9"))
    is_ultrawide = aspect >= 2.1 or any(k in aspect_str for k in ("21:9", "32:9", "24:10"))

    ppi = round(math.hypot(w, h) / diag, 1)
    res_lbl = _classify_resolution_label(w, h)
    panel_grp, panel_lbl = _classify_panel(panel_raw, name, brand)
    primary_mpn = mpns[0] if mpns else ""

    sync_low = (sync_raw or "").lower()
    has_vrr = bool(sync_raw) and sync_low not in ("none", "no", "нет", "n/a")

    # 1. Panel & contrast
    panel_scores = {
        "QD-OLED": 100.0, "OLED": 98.0, "Mini-LED": 90.0, "Fast/Nano IPS": 78.0,
        "IPS": 72.0, "VA": 64.0, "TN": 40.0, "Другое": 50.0,
    }
    s1_panel = panel_scores.get(panel_grp, 55.0)
    if panel_lbl == "IPS Black":
        s1_panel = 84.0

    # 2. Refresh rate (log2 60 Hz -> 480 Hz)
    hz_eff = max(60, hz or 60)
    s2_hz = round(float(np.clip((math.log2(hz_eff) - math.log2(55.0)) / (math.log2(480.0) - math.log2(55.0)) * 100.0, 18.0, 100.0)), 1)

    # 3. Resolution & PPI sharpness
    px_m = (w * h) / 1_000_000.0
    res_sc = float(np.clip((math.log2(max(1.5, px_m)) - math.log2(1.5)) / (math.log2(14.7) - math.log2(1.5)) * 100.0, 15.0, 100.0))
    ppi_sc = float(np.clip((ppi - 75.0) / (165.0 - 75.0) * 100.0, 15.0, 100.0))
    s3_res = round(0.55 * res_sc + 0.45 * ppi_sc, 1)

    # 4. Response time (ms GtG)
    if rt_ms is not None:
        if rt_ms <= 0.1:
            s4_rt = 100.0
        elif rt_ms <= 0.5:
            s4_rt = 94.0
        elif rt_ms <= 1.0:
            s4_rt = 86.0
        elif rt_ms <= 2.5:
            s4_rt = 72.0
        elif rt_ms <= 5.0:
            s4_rt = 54.0
        else:
            s4_rt = 36.0
    else:
        s4_rt = 98.0 if panel_grp in ("OLED", "QD-OLED") else (72.0 if hz_eff >= 144 else 50.0)

    # 5. Brightness & HDR (fair OLED SDR/HDR parity + honest conservative LCD missing-brightness baseline!)
    hdr_low = (hdr_raw or "").lower()
    if "true black" in hdr_low or "hdr 1000" in hdr_low or "hdr1000" in hdr_low or "hdr 1400" in hdr_low:
        hdr_sc = 96.0
    elif "hdr 600" in hdr_low or "hdr600" in hdr_low:
        hdr_sc = 82.0
    elif "hdr 400" in hdr_low or "hdr400" in hdr_low or "hdr10" in hdr_low or hdr_raw:
        hdr_sc = 68.0
    else:
        hdr_sc = 40.0

    if panel_grp in ("OLED", "QD-OLED"):
        # OLED always has pixel-level HDR even when Kaspi omits the DisplayHDR True Black badge
        hdr_sc = max(hdr_sc, 84.0)
        if bright:
            if bright >= 600:
                # Reported HDR peak (typically 1000-1300 nits) — apples-to-apples with 250-300 nit SDR OLED!
                br_sc = min(98.0, 84.0 + max(0.0, (bright - 600.0) / 50.0))
            else:
                # Reported sustained SDR OLED (200-400 nits)
                br_sc = min(96.0, 82.0 + max(0.0, (bright - 250.0) / 14.0))
        else:
            br_sc = 84.0
        s5_hdr = round(0.55 * br_sc + 0.45 * hdr_sc, 1)
    elif bright:
        br_sc = float(np.clip((bright - 200.0) / (1000.0 - 200.0) * 100.0, 20.0, 100.0))
        s5_hdr = round(0.55 * br_sc + 0.45 * hdr_sc, 1)
    else:
        # Missing brightness on LCD uses conservative 250-nit SDR baseline (never outscores honest 300-550 nit LCDs!)
        s5_hdr = round(0.55 * 25.0 + 0.45 * hdr_sc, 1)

    # 6. Connectivity (DP 2.1 / HDMI 2.1 / USB-C)
    s6_ports = 48.0
    if ports["dp21"]:
        s6_ports += 28.0
    elif ports["dp14"]:
        s6_ports += 18.0
    elif ports["dp"]:
        s6_ports += 10.0
    if ports["hdmi21"]:
        s6_ports += 18.0
    elif ports["hdmi20"]:
        s6_ports += 10.0
    elif ports["hdmi"]:
        s6_ports += 5.0
    if ports["usbc"]:
        s6_ports += 14.0
    s6_ports = round(min(100.0, s6_ports), 1)

    # 7. Adaptive Sync & Form Factor
    s7_vrr = 50.0
    if "g-sync" in sync_low and "freesync" in sync_low:
        s7_vrr += 38.0
    elif "g-sync" in sync_low or "premium pro" in sync_low:
        s7_vrr += 34.0
    elif has_vrr:
        s7_vrr += 26.0
    if is_ultrawide:
        s7_vrr += 10.0
    s7_vrr = round(min(100.0, s7_vrr), 1)

    # 8. Brand & spec completeness (fair 3-tier global / known CN / OEM scale)
    filled_fields = sum(bool(x) for x in (panel_raw, hz > 0, rt_ms is not None, bright is not None, ports["summary"] != "Не указано", has_vrr, primary_mpn or price_kzt))
    comp_pct = int(round(filled_fields / 7.0 * 100))
    b_low = brand.lower()
    if b_low in TIER1_MONITOR_BRANDS:
        brand_sc = 92.0
    elif b_low in TIER2_CN_BRANDS:
        brand_sc = 76.0
    else:
        brand_sc = 58.0
    s8_brand = round(0.60 * brand_sc + 0.40 * comp_pct, 1)

    cf = "high" if filled_fields >= 5 else ("med" if filled_fields >= 3 else "low")
    local_lbl = "DNS-Shop.kz" if store == "DNS-Shop.kz" else "Kaspi.kz"
    src_lbl_cf = "Open DB" if src == "global" else (f"Open DB + {local_lbl}" if src == "both" else local_lbl)
    cfn = f"Заполнено {filled_fields}/7 полей ({src_lbl_cf})"

    if panel_grp in ("QD-OLED", "OLED"):
        seg = "OLED / QD-OLED"
    elif panel_grp == "Mini-LED":
        seg = "Mini-LED (HDR)"
    elif is_ultrawide:
        seg = "Ультраширокие 21:9 / 32:9"
    elif hz_eff >= 240:
        seg = "Киберспорт (≥240 Гц)"
    elif w >= 3840:
        seg = "4K / 5K Работа и игры"
    elif w >= 2560 and hz_eff >= 120:
        seg = "QHD 1440p Игровые"
    elif hz_eff >= 120:
        seg = "FHD Игровые"
    else:
        seg = "Офис и базовые"

    search_q = _build_search_query(brand, name, mpns)
    ku = kaspi_url or ("https://kaspi.kz/shop/search/?text=" + urllib.parse.quote(search_q))
    du = "https://www.google.com/search?q=" + urllib.parse.quote(f"site:displayspecifications.com {search_q}")
    size_bkt = '34"+' if diag >= 33.5 else ('31–32"' if diag >= 30.5 else ('27–29"' if diag >= 26.5 else ('24–25"' if diag >= 23.0 else '≤22"')))

    psu_clean = ""
    if psu_type:
        pl = str(psu_type).lower()
        if "встроен" in pl or "internal" in pl:
            psu_clean = "Встроенный"
        elif "внешн" in pl or "external" in pl:
            psu_clean = "Внешний"

    sp = [
        ["Диагональ / Формат", f'{diag:g}" · {aspect_str}' + (" · Изогнутый" if is_curved else " · Плоский")],
        ["Разрешение / PPI", f"{w}×{h} ({res_lbl}) · {ppi} PPI"],
        ["Матрица / Частота", f"{panel_lbl} · {hz_eff} Гц"],
        ["Отклик / Синхронизация", f"{(str(rt_ms) + ' мс') if rt_ms is not None else '—'} · {sync_raw or '—'}"],
        ["Яркость / HDR", f"{(str(bright) + ' нит') if bright else '—'} · {hdr_raw or 'SDR'}"],
        ["Порты", ports["summary"]],
        ["MPN / EAN", f"{primary_mpn or '—'} · {ean or '—'}"],
    ]
    if price_kzt:
        rev_s = f"★{rating:.1f} ({reviews} отз.)" if reviews > 0 else "без отзывов"
        sp.append([local_lbl, f"{price_kzt:,} ₸ · {rev_s}".replace(",", " ")])
    if psu_clean:
        sp.append(["Блок питания", "⚡ Встроенный БП" if psu_clean == "Встроенный" else "🔌 Внешний адаптер"])

    rec_out = {
        "id": rec_id,
        "src": src,
        "n": name,
        "b": brand,
        "mpn": primary_mpn,
        "ean": ean,
        "pu": int(round(price_usd)) if price_usd is not None else None,
        "pk": int(price_kzt) if price_kzt else None,
        "rat": round(float(rating or 0.0), 1),
        "rev": int(reviews or 0),
        "psu": psu_clean,
        "ku": ku,
        "du": du,
        "seg": seg,
        "grp": panel_grp,
        "diag": round(diag, 1),
        "sz": size_bkt,
        "w": w,
        "h": h,
        "res": res_lbl,
        "ppi": ppi,
        "hz": hz_eff,
        "panel": panel_grp,
        "plbl": panel_lbl,
        "rt": rt_ms,
        "br": bright,
        "hdr": hdr_raw or "SDR",
        "vrr": has_vrr,
        "usbc": ports["usbc"],
        "h21": ports["hdmi21"],
        "dp21": ports["dp21"],
        "uw": is_ultrawide,
        "curv": is_curved,
        "cf": cf,
        "cfp": comp_pct,
        "cfn": cfn,
        "c1": f'{diag:g}" {res_lbl} ({ppi} PPI)',
        "c2": f"{panel_lbl} · {hz_eff} Гц",
        "c3": f"{(str(rt_ms)+' мс') if rt_ms is not None else '—'} · {(str(bright)+' нит') if bright else hdr_raw or '—'}",
        "c4": ports["summary"][:42],
        "sp": sp,
        "s": [s1_panel, s2_hz, s3_res, s4_rt, s5_hdr, s6_ports, s7_vrr, s8_brand],
    }
    if store:
        rec_out["st"] = store
    return rec_out


def parse_buildcores_monitor(raw: dict[str, Any], usd_lookup: dict[str, float] | None = None) -> dict[str, Any] | None:
    """Normalize a single BuildCores Open DB monitor JSON object onto the unified 0..100 scale."""
    meta = raw.get("metadata") or {}
    name = str(meta.get("name") or raw.get("name") or "").strip()
    brand = str(meta.get("manufacturer") or raw.get("manufacturer") or "").strip()
    if not name:
        return None
    if not brand:
        brand = name.split()[0]

    diag = _safe_float(raw.get("screen_size"))
    w, h = _parse_resolution(raw.get("resolution"))
    hz = int(round(_safe_float(raw.get("refresh_rate")) or 0))
    if not diag or diag < 10 or diag > 85 or w < 800 or h < 600:
        return None

    # Normalize Dual-Mode high-resolution monitors where Open DB records the secondary FHD/QHD Hz (e.g. 6K @ 330Hz)
    for dm_pat, nat_hz, dm_hz in KNOWN_DUAL_MODE_GLOBAL:
        if dm_pat.search(name) and hz > nat_hz + 15:
            hz = nat_hz
            break
    else:
        if w >= 5120 and hz >= 240:
            hz = int(round(hz / 2.0))

    hdr_raw = str(raw.get("hdr") or "").strip()
    if not hdr_raw and isinstance(raw.get("display_inputs"), list):
        for inp in raw["display_inputs"]:
            if isinstance(inp, dict):
                for mc in (inp.get("mode_claims") or []):
                    if isinstance(mc, dict) and str(mc.get("hdr") or "").lower() in ("supported", "true", "hdr10"):
                        hdr_raw = "HDR10"
                        break

    rt_raw = _safe_float(raw.get("response_time"))
    rt_ms = round(rt_raw, 2) if (rt_raw is not None and 0.01 <= rt_raw <= 30.0) else None
    bright = int(round(_safe_float(raw.get("max_brightness")) or 0)) or None
    sync_raw = str(raw.get("adaptive_sync") or "").strip()
    is_curved = bool(raw.get("curved")) or bool(re.search(r"\bcurved\b|\b\d{3,4}r\b", name.lower()))
    ports = _parse_ports_from_text_and_inputs(str(raw.get("connectors") or ""), raw.get("display_inputs"))
    mpns, ean = _extract_identifiers(raw)

    panel_raw_str = str(raw.get("panel_type") or "").strip()
    panel_grp, _ = _classify_panel(panel_raw_str, name, brand)
    price_usd = _match_usd_price(usd_lookup, name, brand, mpns, diag, w, h, hz, panel_grp)

    return _build_scored_record(
        rec_id=str(raw.get("opendb_id") or _norm_key(name)),
        src="global",
        name=name,
        brand=brand,
        diag=diag,
        w=w,
        h=h,
        hz=hz,
        panel_raw=panel_raw_str,
        rt_ms=rt_ms,
        bright=bright,
        hdr_raw=hdr_raw,
        sync_raw=sync_raw,
        is_curved=is_curved,
        aspect_str=str(raw.get("aspect_ratio") or "").strip(),
        ports=ports,
        mpns=mpns,
        ean=ean,
        price_usd=price_usd,
    )


def parse_kaspi_monitor(row: dict[str, Any], raw_extra: dict[str, str] | None = None) -> dict[str, Any] | None:
    """Normalize a clean Kaspi.kz desktop monitor row onto the EXACT SAME 0..100 unified scale."""
    name = str(row.get("name") or "").strip()
    brand = str(row.get("brand") or "").strip() or "Без бренда"
    price_kzt = int(_safe_float(row.get("price")) or 0)
    if not name or price_kzt <= 0:
        return None

    diag = _safe_float(row.get("diagonal_inch"))
    w, h = _parse_resolution(str(row.get("resolution") or ""))
    hz = int(round(_safe_float(row.get("refresh_rate_hz")) or 0))
    if not diag or diag < 10 or diag > 85 or w < 800 or h < 600:
        return None

    mtype = "" if pd.isna(row.get("matrix_type")) else str(row.get("matrix_type"))
    msub = "" if pd.isna(row.get("matrix_sub")) else str(row.get("matrix_sub"))
    panel_raw = f"{msub} {mtype}".strip()
    rt_raw = _safe_float(row.get("response_time_ms"))
    rt_ms = round(rt_raw, 2) if (rt_raw is not None and 0.01 <= rt_raw <= 30.0) else None
    bright_f = _safe_float(row.get("brightness_cdm2"))
    bright = int(round(bright_f)) if (bright_f and 100 <= bright_f <= 2500) else None

    ex = raw_extra or {}
    add_txt = ex.get("add", "")
    sync_raw = ex.get("sync", "")
    hdr_raw = ""
    m_hdr = re.search(r"(DisplayHDR\s*(?:True\s*Black\s*)?\d{3,4}|HDR\s*10\+?|\bHDR\d{3,4}\b|\bHDR\b)", f"{name} {add_txt}", re.I)
    if m_hdr:
        hdr_raw = m_hdr.group(1)

    ports_str = "" if pd.isna(row.get("ports")) else str(row.get("ports"))
    ports_raw_extra = ex.get("ports_raw", "")
    has_usbc = bool(row.get("has_usbc")) if not pd.isna(row.get("has_usbc")) else False
    ports = _parse_ports_from_text_and_inputs(f"{ports_str} {ports_raw_extra} {add_txt}".strip(), None, force_usbc=has_usbc)
    if ports_str and ports["summary"] != "Не указано":
        ports["summary"] = ports_str

    is_curved = bool(row.get("curved")) if not pd.isna(row.get("curved")) else False
    psu_type = "" if pd.isna(row.get("psu_type")) else str(row.get("psu_type"))
    rat = float(_safe_float(row.get("rating")) or 0.0)
    rev = int(_safe_float(row.get("reviews_count")) or 0)
    url = str(row.get("url") or "")
    store = "Kaspi.kz" if ("store" not in row or pd.isna(row.get("store"))) else str(row.get("store"))
    rec_prefix = "dns" if store == "DNS-Shop.kz" and not str(row.get("id")).startswith("dns_") else ("local" if store == "DNS-Shop.kz" else "kaspi")
    codes = _extract_model_codes(name)

    return _build_scored_record(
        rec_id=f"{rec_prefix}_{row.get('id')}",
        src="kaspi",
        name=name,
        brand=brand,
        diag=diag,
        w=w,
        h=h,
        hz=hz,
        panel_raw=panel_raw,
        rt_ms=rt_ms,
        bright=bright,
        hdr_raw=hdr_raw,
        sync_raw=sync_raw,
        is_curved=is_curved,
        aspect_str="",
        ports=ports,
        mpns=codes[:1],
        ean="",
        price_kzt=price_kzt,
        kaspi_url=url,
        rating=rat,
        reviews=rev,
        psu_type=psu_type,
        store=store,
    )


def _panels_compatible_for_merge(p1: str, p2: str) -> bool:
    if p1 == p2 or p1 == "Другое" or p2 == "Другое":
        return True
    o1 = p1 in ("OLED", "QD-OLED")
    o2 = p2 in ("OLED", "QD-OLED")
    if o1 != o2:
        return False
    if o1 and o2:
        return True
    # Never merge TN with IPS/VA, nor plain VA with plain IPS!
    if "TN" in (p1, p2):
        return False
    if {p1, p2} <= {"IPS", "Fast/Nano IPS", "Mini-LED"}:
        return True
    if {p1, p2} <= {"VA", "Mini-LED"}:
        return True
    return False


def _names_conflict_for_merge(n1: str, n2: str) -> bool:
    a, b = n1.lower(), n2.lower()
    # Conflicting MSI series (MPG vs MAG)
    if (" mpg " in f" {a} " and " mag " in f" {b} ") or (" mag " in f" {a} " and " mpg " in f" {b} "):
        return True
    # Conflicting OLED generations (Gen3 vs Gen1/Gen2)
    g1 = re.search(r"\bgen\s*([1-4])\b", a)
    g2 = re.search(r"\bgen\s*([1-4])\b", b)
    if (g1 and not g2 and g1.group(1) != "1") or (g2 and not g1 and g2.group(1) != "1") or (g1 and g2 and g1.group(1) != g2.group(1)):
        return True
    # Conflicting E2 vs QD suffix
    if (re.search(r"\be2\b", a) and re.search(r"\bqd\b", b)) or (re.search(r"\bqd\b", a) and re.search(r"\be2\b", b)):
        return True
    return False


def merge_kaspi_monitors(
    global_recs: list[dict[str, Any]],
    kaspi_csv: Path = KASPI_MONITORS_CSV,
    kaspi_raw: Path = KASPI_MONITORS_RAW,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """
    Merge clean desktop Kaspi monitors onto the unified global list:
      - Matched models (same brand + model code + strict physical/panel/curve parity) keep clean Open DB
        factory specs, backfill missing Open DB fields (Mini-LED, IPS Black, HDMI 2.1, curved, rt/br/vrr)
        from Kaspi, and get real Kaspi KZT price, direct URL, reviews, and PSU type (`src="both"`).
      - Unmatched Kaspi/Chinese/local models (Sanc, ARDOR, DEXP, Titan Army, Dahua, HKC, etc.)
        are added using the exact same 0..100 unified scorer (`src="kaspi"`).
    """
    if not kaspi_csv.exists():
        return list(global_recs), {"kaspi_loaded": 0, "matched_both": 0, "kaspi_only": 0}

    raw_extra: dict[str, dict[str, str]] = {}
    if kaspi_raw.exists():
        with open(kaspi_raw, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    raw_extra[str(obj["id"])] = {
                        "add": str(obj.get("additionally_raw") or "")[:300],
                        "sync": str(obj.get("sync_tech_raw") or ""),
                        "ports_raw": f"{obj.get('inputs_raw') or ''} {obj.get('interfaces_raw') or ''}".strip(),
                    }
    dns_mon_raw = DATA_DIR / "dns_monitors_raw.jsonl"
    if dns_mon_raw.exists():
        with open(dns_mon_raw, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    raw_extra[str(obj["id"])] = {
                        "add": str(obj.get("additionally_raw") or "")[:300],
                        "sync": str(obj.get("sync_tech_raw") or ""),
                        "ports_raw": f"{obj.get('inputs_raw') or ''} {obj.get('interfaces_raw') or ''}".strip(),
                    }
    psu_cache_path = DATA_DIR / "monitors_psu_cache.jsonl"
    if psu_cache_path.exists():
        with open(psu_cache_path, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    cobj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not cobj.get("_ok"):
                    continue
                cid = str(cobj.get("id") or "")
                cs = cobj.get("specs") or {}
                extra_p = f"{cobj.get('interfaces_raw') or ''} {cs.get('monitors*inputs') or ''}".strip()
                if cid and extra_p:
                    rec_ex = raw_extra.setdefault(cid, {"add": "", "sync": "", "ports_raw": ""})
                    rec_ex["ports_raw"] = f"{rec_ex.get('ports_raw', '')} {extra_p}".strip()

    df = pd.read_csv(kaspi_csv)
    clean_df = df[(df["device_class"] == "desktop") & (~df["is_suspicious"]) & (~df["is_duplicate"])].copy()

    # Build (norm_brand, code) -> list[idx] over global_recs
    merged = [dict(r, sp=[list(x) for x in r["sp"]], s=list(r["s"])) for r in global_recs]
    g_index: dict[tuple[str, str], list[int]] = {}
    for i, r in enumerate(merged):
        nb = _norm_brand(r["b"])
        for c in _extract_model_codes(f"{r['n']} {r['mpn']}"):
            g_index.setdefault((nb, c), []).append(i)

    matched_indices: set[int] = set()
    kaspi_only_recs: list[dict[str, Any]] = []
    panel_rank = {"Другое": 0, "TN": 1, "VA": 2, "IPS": 3, "Fast/Nano IPS": 4, "Mini-LED": 5, "OLED": 6, "QD-OLED": 7}

    for _, row in clean_df.iterrows():
        rd = row.to_dict()
        k_rec = parse_kaspi_monitor(rd, raw_extra.get(str(rd.get("id"))))
        if k_rec is None:
            continue

        nb = _norm_brand(k_rec["b"])
        k_codes = _extract_model_codes(k_rec["n"])
        hit_idx: int | None = None
        for c in k_codes:
            cand_idxs = g_index.get((nb, c)) or []
            for gi in cand_idxs:
                gr = merged[gi]
                # Strict physical + panel + curve + series guard
                if not (abs(k_rec["diag"] - gr["diag"]) <= 1.2 and k_rec["w"] == gr["w"] and k_rec["h"] == gr["h"] and abs(k_rec["hz"] - gr["hz"]) <= 10):
                    continue
                if not _panels_compatible_for_merge(k_rec["panel"], gr["panel"]):
                    continue
                if _names_conflict_for_merge(k_rec["n"], gr["n"]):
                    continue
                # If curved flags differ, require the matched code to be a long exact model code (≥7 chars)
                if bool(k_rec["curv"]) != bool(gr["curv"]) and len(c) < 7:
                    continue
                hit_idx = gi
                break
            if hit_idx is not None:
                break

        if hit_idx is not None:
            gr = merged[hit_idx]
            matched_indices.add(hit_idx)
            # Keep lowest KZT price & richest review count when multiple Kaspi/DNS cards match one global SKU
            prev_pk = gr.get("pk")
            if prev_pk is None or k_rec["pk"] < prev_pk:
                gr["pk"] = k_rec["pk"]
                gr["ku"] = k_rec["ku"]
                if k_rec.get("st"):
                    gr["st"] = k_rec["st"]
            if k_rec["rev"] >= gr.get("rev", 0):
                gr["rev"] = k_rec["rev"]
                gr["rat"] = k_rec["rat"]
            if k_rec["psu"] and not gr.get("psu"):
                gr["psu"] = k_rec["psu"]

            # Backfill missing or weaker Open DB specs from Kaspi (never let Open DB stubs erase Mini-LED / IPS Black / HDMI 2.1 / curved!)
            if (panel_rank.get(k_rec["panel"], 0) > panel_rank.get(gr["panel"], 0)) or (k_rec["plbl"] == "IPS Black" and gr["plbl"] != "IPS Black"):
                gr["panel"] = k_rec["panel"]
                gr["plbl"] = k_rec["plbl"]
                gr["grp"] = k_rec["panel"]
                gr["s"][0] = max(gr["s"][0], k_rec["s"][0])
                if k_rec["panel"] in ("Mini-LED", "OLED", "QD-OLED"):
                    gr["seg"] = k_rec["seg"]
            if k_rec["curv"] and not gr["curv"]:
                gr["curv"] = True
            if k_rec["rt"] is not None and gr["rt"] is None:
                gr["rt"] = k_rec["rt"]
                gr["s"][3] = max(gr["s"][3], k_rec["s"][3])
            if k_rec["br"] is not None and gr["br"] is None:
                gr["br"] = k_rec["br"]
                gr["s"][4] = max(gr["s"][4], k_rec["s"][4])
            elif k_rec["s"][4] > gr["s"][4] and gr["hdr"] == "SDR" and k_rec["hdr"] != "SDR":
                gr["hdr"] = k_rec["hdr"]
                gr["s"][4] = k_rec["s"][4]
            if k_rec["vrr"] and not gr["vrr"]:
                gr["vrr"] = True
                gr["s"][6] = max(gr["s"][6], k_rec["s"][6])
            if k_rec["h21"] and not gr["h21"]:
                gr["h21"] = True
            if k_rec["dp21"] and not gr["dp21"]:
                gr["dp21"] = True
            if k_rec["usbc"] and not gr["usbc"]:
                gr["usbc"] = True
            if k_rec["s"][5] > gr["s"][5]:
                gr["s"][5] = k_rec["s"][5]
                if gr["c4"] == "Не указано" and k_rec["c4"] != "Не указано":
                    gr["c4"] = k_rec["c4"]

            gr["c2"] = f"{gr['plbl']} · {gr['hz']} Гц"
            gr["c3"] = f"{(str(gr['rt'])+' мс') if gr['rt'] is not None else '—'} · {(str(gr['br'])+' нит') if gr['br'] else gr['hdr'] or '—'}"
            gr["src"] = "both"
            matched_store_lbl = "DNS-Shop.kz" if gr.get("st") == "DNS-Shop.kz" else "Kaspi"
            gr["cfn"] = gr["cfn"].replace("(Open DB)", f"(Open DB + {matched_store_lbl})")
        else:
            kaspi_only_recs.append(k_rec)

    # Refresh Kaspi/PSU/updated rows inside `sp` for matched ("both") records
    for gi in matched_indices:
        gr = merged[gi]
        new_sp = []
        for k, v in gr["sp"]:
            if k in ("Kaspi.kz", "DNS-Shop.kz", "Блок питания"):
                continue
            if k == "Матрица / Частота":
                new_sp.append([k, f"{gr['plbl']} · {gr['hz']} Гц"])
            elif k == "Диагональ / Формат" and gr["curv"] and "Плоский" in v:
                new_sp.append([k, v.replace("Плоский", "Изогнутый")])
            else:
                new_sp.append([k, v])
        rev_s = f"★{gr['rat']:.1f} ({gr['rev']} отз.)" if gr["rev"] > 0 else "без отзывов"
        store_row_lbl = "DNS-Shop.kz" if gr.get("st") == "DNS-Shop.kz" else "Kaspi.kz"
        new_sp.append([store_row_lbl, f"{gr['pk']:,} ₸ · {rev_s}".replace(",", " ")])
        if gr.get("psu"):
            new_sp.append(["Блок питания", "⚡ Встроенный БП" if gr["psu"] == "Встроенный" else "🔌 Внешний адаптер"])
        gr["sp"] = new_sp

    merged.extend(kaspi_only_recs)
    return merged, {
        "kaspi_loaded": int(len(clean_df)),
        "matched_both": len(matched_indices),
        "kaspi_only": len(kaspi_only_recs),
    }


def filter_global_monitors_for_preset(records: list[dict[str, Any]], preset: dict[str, Any]) -> list[dict[str, Any]]:
    cons = preset.get("constraints")
    if not cons:
        return list(records)
    out = []
    for d in records:
        ok = True
        for k, v in cons.items():
            if k == "min_hz" and (d.get("hz") or 0) < v:
                ok = False
            elif k == "max_rt" and (d.get("rt") is None or d["rt"] > v):
                ok = False
            elif k == "panel_in" and d.get("panel") not in v:
                ok = False
            elif k == "min_ppi" and (d.get("ppi") or 0) < v:
                ok = False
            elif k == "min_w" and (d.get("w") or 0) < v:
                ok = False
            elif k == "ultrawide" and bool(d.get("uw")) is not bool(v):
                ok = False
            if not ok:
                break
        if ok:
            out.append(d)
    return out


def analyze_global_monitors(
    raw_items: list[dict[str, Any]],
    usd_lookup: dict[str, float] | None = None,
    kaspi_csv: Path | None = None,
    kaspi_raw: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Parse, deduplicate, optionally merge Kaspi/CN monitors, score, and compute USD & KZT Pareto frontiers."""
    parsed: list[dict[str, Any]] = []
    skipped = 0
    for item in raw_items:
        rec = parse_buildcores_monitor(item, usd_lookup=usd_lookup)
        if rec is None:
            skipped += 1
        else:
            parsed.append(rec)

    w0 = PRESETS[0]["w"]
    ws = sum(w0) or 1
    for r in parsed:
        r["idx"] = round(sum(r["s"][i] * w0[i] for i in range(8)) / ws, 1)

    parsed.sort(key=lambda x: (-x["cfp"], -x["idx"], x["pu"] or 999999))
    seen_by_key: dict[str, list[dict[str, Any]]] = {}
    seen_eans: dict[str, list[dict[str, Any]]] = {}
    unique: list[dict[str, Any]] = []
    dups = 0

    def _same_physical(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return (
            abs(a["diag"] - b["diag"]) <= 1.2
            and a["w"] == b["w"]
            and a["h"] == b["h"]
            and abs(a["hz"] - b["hz"]) <= 15
            and (a["panel"] in ("OLED", "QD-OLED")) == (b["panel"] in ("OLED", "QD-OLED"))
        )

    for r in parsed:
        ean_k = re.sub(r"\D", "", r.get("ean") or "").lstrip("0")
        if ean_k and len(ean_k) >= 11 and any(_same_physical(r, prev) for prev in seen_eans.get(ean_k, [])):
            dups += 1
            continue
        keys: list[str] = []
        nb = _norm_brand(r["b"])
        if r["mpn"] and _is_valid_dedup_mpn(r["mpn"]):
            mk = _norm_key(r["mpn"])
            keys.append(f"mpn:{nb}:{mk}")
            reg_base = re.sub(r"(?:npxen|nmxue|pxen|mxue|nxgo|uxen|uxru|uxuf|buxen|buxdu)$", "", mk)
            if len(reg_base) >= 7 and reg_base != mk:
                keys.append(f"mpn_reg:{nb}:{reg_base}")
        else:
            keys.append(f"name:{_norm_key(r['n'])}")

        if any(any(_same_physical(r, prev) for prev in seen_by_key.get(k, [])) for k in keys):
            dups += 1
            continue

        for k in keys:
            seen_by_key.setdefault(k, []).append(r)
        if ean_k and len(ean_k) >= 11:
            seen_eans.setdefault(ean_k, []).append(r)
        unique.append(r)

    k_stats = {"kaspi_loaded": 0, "matched_both": 0, "kaspi_only": 0}
    if kaspi_csv is not None and kaspi_csv.exists():
        unique, k_stats = merge_kaspi_monitors(unique, kaspi_csv=kaspi_csv, kaspi_raw=kaspi_raw or KASPI_MONITORS_RAW)
        for r in unique:
            r["idx"] = round(sum(r["s"][i] * w0[i] for i in range(8)) / ws, 1)

    unique.sort(key=lambda x: (-x["idx"], x.get("pk") or 99_999_999, x.get("pu") or 999999, x["n"]))

    # Dual Pareto frontiers (USD & KZT)
    for r in unique:
        r["par"] = False
        r["par_k"] = False

    priced_u = sorted([r for r in unique if r["pu"]], key=lambda x: (x["pu"], -x["idx"]))
    mx_u, par_u_cnt = -1.0, 0
    for r in priced_u:
        if r["idx"] > mx_u:
            r["par"] = True
            mx_u = r["idx"]
            par_u_cnt += 1

    priced_k = sorted([r for r in unique if r["pk"]], key=lambda x: (x["pk"], -x["idx"]))
    mx_k, par_k_cnt = -1.0, 0
    for r in priced_k:
        if r["idx"] > mx_k:
            r["par_k"] = True
            mx_k = r["idx"]
            par_k_cnt += 1

    src_counts = Counter(r["src"] for r in unique)
    ratios = [r["pk"] / r["pu"] for r in unique if r.get("pk") and r.get("pu") and r["pu"] > 0]
    kzt_per_usd_median = int(round(float(np.median(ratios)))) if len(ratios) >= 5 else 750
    meta = {
        "source": "buildcores/buildcores-open-db" + (" + PCPartPicker USD" if usd_lookup else "") + (" + Kaspi.kz" if k_stats["kaspi_loaded"] else ""),
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "raw_total": len(raw_items),
        "skipped_incomplete": skipped,
        "duplicates_removed": dups,
        "clean_total": len(unique),
        "global_only_count": src_counts.get("global", 0),
        "matched_both_count": src_counts.get("both", 0),
        "kaspi_only_count": src_counts.get("kaspi", 0),
        "kaspi_total_count": src_counts.get("both", 0) + src_counts.get("kaspi", 0),
        "priced_usd_count": len(priced_u),
        "pareto_usd_count": par_u_cnt,
        "pareto_kzt_count": par_k_cnt,
        "kzt_per_usd_median": kzt_per_usd_median,
        "segments": dict(Counter(r["seg"] for r in unique)),
        "panels": dict(Counter(r["panel"] for r in unique)),
    }
    return unique, meta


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


def save_tabular_exports(records: list[dict[str, Any]], meta: dict[str, Any]) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    rows = []
    for r in records:
        rows.append({
            "source": r["src"], "name": r["n"], "brand": r["b"], "mpn": r["mpn"], "ean": r["ean"],
            "price_kzt": r["pk"], "price_usd_ref": r["pu"], "index_balanced": r["idx"],
            "is_pareto_kzt": r["par_k"], "is_pareto_usd": r["par"],
            "rating": r["rat"], "reviews": r["rev"], "psu_type": r["psu"],
            "segment": r["seg"], "diagonal_inch": r["diag"], "resolution": f"{r['w']}x{r['h']}",
            "res_tier": r["res"], "ppi": r["ppi"], "refresh_hz": r["hz"],
            "panel": r["plbl"], "response_ms": r["rt"], "brightness_nits": r["br"],
            "hdr": r["hdr"], "vrr": r["vrr"], "usb_c": r["usbc"], "hdmi_2_1": r["h21"],
            "dp_2_1": r["dp21"], "ultrawide": r["uw"], "curved": r["curv"],
            "ports": r["c4"], "spec_completeness_pct": r["cfp"], "kaspi_url": r["ku"],
        })
    df = pd.DataFrame(rows)
    df.to_csv(DATA_DIR / "global_monitors_analysis.csv", index=False, encoding="utf-8-sig")
    with pd.ExcelWriter(DATA_DIR / "global_monitors_analysis.xlsx", engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="Все мониторы (Единая шкала)", index=False)
        if df["is_pareto_kzt"].any():
            df[df["is_pareto_kzt"]].to_excel(writer, sheet_name="Парето Kaspi (₸)", index=False)
        if df["is_pareto_usd"].any():
            df[df["is_pareto_usd"]].to_excel(writer, sheet_name="Парето Open DB (USD)", index=False)
    _atomic_write_text(DATA_DIR / "global_monitors_meta.json", json.dumps(meta, ensure_ascii=False, indent=2))


def _safe_json_for_script(obj: Any) -> str:
    s = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return (
        s.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _compact_record_for_html(r: dict[str, Any]) -> dict[str, Any]:
    """Strip redundant/derivable fields for compact HTML embedding (hydrated once in JS on boot)."""
    out: dict[str, Any] = {
        "id": r["id"], "src": r["src"], "n": r["n"], "b": r["b"],
        "seg": r["seg"], "diag": r["diag"], "sz": r["sz"],
        "w": r["w"], "h": r["h"], "res": r["res"], "ppi": r["ppi"],
        "hz": r["hz"], "panel": r["panel"], "plbl": r["plbl"],
        "cfn": r["cfn"], "s": r["s"],
    }
    if r.get("mpn"): out["mpn"] = r["mpn"]
    if r.get("ean"): out["ean"] = r["ean"]
    if r.get("pu"): out["pu"] = r["pu"]
    if r.get("pk"): out["pk"] = r["pk"]
    if r.get("rat"): out["rat"] = r["rat"]
    if r.get("rev"): out["rev"] = r["rev"]
    if r.get("psu"): out["psu"] = r["psu"]
    if r.get("rt") is not None: out["rt"] = r["rt"]
    if r.get("br"): out["br"] = r["br"]
    if r.get("hdr") and r["hdr"] != "SDR": out["hdr"] = r["hdr"]
    if r.get("c4") and r["c4"] != "—": out["c4"] = r["c4"]
    if (r.get("st") == "DNS-Shop.kz"): out["st"] = r["st"]
    if r.get("ku") and ("/shop/p/" in str(r["ku"]) or "/product/" in str(r["ku"])): out["ku"] = r["ku"]
    for bk in ("vrr", "usbc", "h21", "dp21", "uw"):
        if r.get(bk): out[bk] = 1
    return out


MAX_GLOBAL_MONITORS_JSON_BYTES = 3_500_000


def export_global_monitors_json(
    records: list[dict[str, Any]],
    meta: dict[str, Any],
    out_path: Path = STUDIO_DIR / "data" / "global_monitors.json",
) -> Path:
    """Atomically write compact JSON payload for the SPA global monitors view."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "meta": meta,
        "presets": PRESETS,
        "score_labels": SCORE_LABELS,
        "methodology": get_methodology("global_monitors"),
        "records": [_compact_record_for_html(r) for r in records],
    }
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    size_bytes = len(text.encode("utf-8"))
    if size_bytes >= MAX_GLOBAL_MONITORS_JSON_BYTES:
        raise ValueError(
            f"Exported {out_path} exceeds {MAX_GLOBAL_MONITORS_JSON_BYTES:,} byte budget ({size_bytes:,} bytes)"
        )
    _atomic_write_text(out_path, text)
    print(f"[global_monitors] Exported JSON: {out_path} ({size_bytes:,} bytes, {len(records):,} models)")
    return out_path


def build_global_monitors_dashboard(
    records: list[dict[str, Any]],
    meta: dict[str, Any],
    out_path: Path = STUDIO_DIR / "data" / "global_monitors.json",
) -> Path:
    """Backward-compatible wrapper delegating to export_global_monitors_json()."""
    return export_global_monitors_json(records, meta, out_path=out_path)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build Unified Global Open-DB + Kaspi/CN Monitors benchmark & dashboard.")
    parser.add_argument("--offline", action="store_true", help="Use locally cached data/global_monitors_raw.jsonl without network.")
    parser.add_argument("--no-usd", action="store_true", help="Skip optional PCPartPicker USD reference prices.")
    parser.add_argument("--no-kaspi", action="store_true", help="Skip merging local Kaspi/CN monitor dataset.")
    args = parser.parse_args(argv)

    DATA_DIR.mkdir(exist_ok=True)
    raw_items: list[dict[str, Any]] = []
    if args.offline and RAW_JSONL_PATH.exists():
        with open(RAW_JSONL_PATH, "r", encoding="utf-8") as f:
            raw_items = [json.loads(line) for line in f if line.strip()]
        print(f"[open-db] Loaded {len(raw_items):,} cached monitor records from {RAW_JSONL_PATH}.")
    else:
        raw_items = fetch_buildcores_monitors()
        if raw_items:
            with open(RAW_JSONL_PATH, "w", encoding="utf-8") as f:
                for row in raw_items:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
        elif RAW_JSONL_PATH.exists():
            with open(RAW_JSONL_PATH, "r", encoding="utf-8") as f:
                raw_items = [json.loads(line) for line in f if line.strip()]
            print(f"[open-db] Network fetch returned 0; using cached {len(raw_items):,} records.")

    if not raw_items:
        raise SystemExit("No monitor records fetched or cached. Check network access to github.com.")

    usd_lookup = {} if args.no_usd else fetch_pcpp_usd_prices(offline=args.offline)
    records, meta = analyze_global_monitors(
        raw_items,
        usd_lookup=usd_lookup,
        kaspi_csv=None if args.no_kaspi else KASPI_MONITORS_CSV,
        kaspi_raw=None if args.no_kaspi else KASPI_MONITORS_RAW,
    )
    save_tabular_exports(records, meta)
    export_global_monitors_json(records, meta)
    print(
        f"[global_monitors] DONE: total={meta['clean_total']:,} "
        f"(global_only={meta['global_only_count']:,}, matched_both={meta['matched_both_count']:,}, kaspi_cn_only={meta['kaspi_only_count']:,}) | "
        f"pareto_kzt={meta['pareto_kzt_count']}, pareto_usd={meta['pareto_usd_count']}"
    )


if __name__ == "__main__":
    main()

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
import re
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
    (DATA_DIR / "global_monitors_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


DASHBOARD_TEMPLATE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
<meta name="theme-color" content="#fafafa" media="(prefers-color-scheme: light)" />
<meta name="theme-color" content="#141416" media="(prefers-color-scheme: dark)" />
<title>Единая база мониторов (Open DB + Kaspi / Китай) — Kaspi Tech Studio</title>
<script>
(function () {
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
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;600&family=Inter:wght@400;600&family=JetBrains+Mono:wght@400;500&display=swap" />
<style>
  :root, [data-font="plex"] {
    --font-sans: "IBM Plex Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --font-mono: "IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  [data-font="inter"] {
    --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  :root, [data-theme="light"] {
    color-scheme: light;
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
    --pareto: #dc2626;
    --pareto-soft: rgba(220,38,38,0.08);
    --gold: #b45309;
    --gold-soft: rgba(180,83,9,0.08);
    --gold-border: rgba(180,83,9,0.24);
    --green: #16a34a;
    --green-ink: #15803d;
    --green-soft: rgba(22,163,74,0.08);
    --green-border: rgba(22,163,74,0.24);
    --purple: #6d28d9;
    --purple-soft: rgba(109,40,217,0.08);
    --purple-border: rgba(109,40,217,0.24);
    --dns: #c2410c;
    --dns-soft: rgba(194,65,12,0.08);
    --dns-border: rgba(194,65,12,0.24);
    --nav-bg: #ffffff;
    --nav-fg: #525252;
    --nav-border: rgba(23,23,23,0.08);
    --header-bg: rgba(250,250,250,0.92);
    --tooltip-bg: rgba(20,20,21,0.96);
    --tooltip-fg: #f4f4f5;
    --chart-grid: rgba(23,23,23,0.08);
    --chart-axis: #737373;
    --chart-label-bg: rgba(255,255,255,0.94);
    --chart-label-fg: #171717;
    --bar-track: rgba(23,23,23,0.08);
    --backdrop: rgba(20,20,21,0.40);
    --modal-backdrop: rgba(20,20,21,0.52);
    --tray-bg: #171717;
    --tray-fg: #f4f4f5;
    --tray-muted: #a1a1a6;
    --tray-border: rgba(255,255,255,0.14);
    --shadow-sm: 0 1px 2px rgba(0,0,0,0.05);
    --shadow-md: 0 8px 24px rgba(0,0,0,0.06);
    --shadow-lg: 0 16px 40px rgba(0,0,0,0.12);
    --ease: cubic-bezier(0.22, 1, 0.36, 1);
  }
  [data-theme="dark"] {
    color-scheme: dark;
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
    --pareto: #f87171;
    --pareto-soft: rgba(248,113,113,0.14);
    --gold: #e5a93c;
    --gold-ink: #e5a93c;
    --gold-soft: rgba(229,169,60,0.14);
    --gold-border: rgba(229,169,60,0.30);
    --green: #4cc38a;
    --green-ink: #4cc38a;
    --green-soft: rgba(76,195,138,0.14);
    --green-border: rgba(76,195,138,0.30);
    --purple: #a78bfa;
    --purple-soft: rgba(167,139,250,0.14);
    --purple-border: rgba(167,139,250,0.30);
    --dns: #fb923c;
    --dns-soft: rgba(251,146,60,0.14);
    --dns-border: rgba(251,146,60,0.30);
    --nav-bg: #18181a;
    --nav-fg: #a1a1a6;
    --nav-border: rgba(244,244,245,0.08);
    --header-bg: rgba(20,20,21,0.92);
    --tooltip-bg: rgba(28,28,30,0.98);
    --tooltip-fg: #f4f4f5;
    --chart-grid: rgba(244,244,245,0.08);
    --chart-axis: #85858b;
    --chart-label-bg: rgba(28,28,30,0.94);
    --chart-label-fg: #f4f4f5;
    --bar-track: rgba(244,244,245,0.10);
    --backdrop: rgba(0,0,0,0.62);
    --modal-backdrop: rgba(0,0,0,0.72);
    --tray-bg: #242427;
    --tray-fg: #f4f4f5;
    --tray-muted: #a1a1a6;
    --tray-border: rgba(244,244,245,0.16);
    --shadow-sm: none;
    --shadow-md: 0 8px 24px rgba(0,0,0,0.35);
    --shadow-lg: 0 20px 48px rgba(0,0,0,0.55);
    --ease: cubic-bezier(0.22, 1, 0.36, 1);
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { overflow-x: hidden; }
  body {
    font-family: var(--font-sans);
    background: var(--bg);
    color: var(--text);
    font-size: 13px;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
    padding-bottom: 84px;
  }
  body.modal-open { overflow: hidden; }
  body.modal-open .compare-tray { opacity: 0 !important; pointer-events: none !important; }

  button, input, select, a { font-family: inherit; }
  button:focus-visible, a:focus-visible, input:focus-visible, select:focus-visible, [tabindex]:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }

  .ico { width: 14px; height: 14px; flex-shrink: 0; display: inline-block; vertical-align: -2px; }
  .ico-md { width: 16px; height: 16px; }
  .ico-lg { width: 18px; height: 18px; }
  .mono { font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .sdot { width: 6px; height: 6px; border-radius: 50%; display: inline-block; flex-shrink: 0; background: var(--muted); }
  .sdot-accent { background: var(--accent); }
  .sdot-green { background: var(--green); }
  .sdot-gold { background: var(--gold); }
  .sdot-purple { background: var(--purple); }
  .sdot-dns { background: var(--dns); }

  /* Slim Top Utility Strip (matches Studio .studio-nav) */
  .studio-nav {
    background: var(--nav-bg);
    color: var(--nav-fg);
    border-bottom: 1px solid var(--nav-border);
    padding: 0 20px;
  }
  .studio-nav-inner {
    max-width: 1440px;
    margin: 0 auto;
    height: 40px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }
  .studio-nav-left, .studio-nav-right {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }
  .studio-brand {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    text-decoration: none;
    color: var(--text);
    font-weight: 600;
    font-size: 12.5px;
    white-space: nowrap;
    padding-right: 8px;
    border-right: 1px solid var(--border);
  }
  .studio-brand-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--accent);
    display: inline-block;
  }
  .studio-link {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    text-decoration: none;
    color: var(--nav-fg);
    font-size: 12px;
    font-weight: 500;
    padding: 4px 8px;
    border-radius: 8px;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), color 150ms var(--ease);
  }
  .studio-link:hover { background: var(--card-soft); color: var(--text); }
  .studio-link.active { background: var(--card-soft); color: var(--text); font-weight: 600; }
  .util-btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 8px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--text-2);
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .util-btn:hover { border-color: var(--border-strong); color: var(--text); background: var(--card-soft); }
  .util-btn.icon-only { width: 28px; padding: 0; justify-content: center; }

  /* Sticky Header */
  header {
    background: var(--header-bg);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border);
    padding: 12px 20px;
    position: sticky;
    top: 0;
    z-index: 40;
  }
  .header-inner {
    max-width: 1440px;
    margin: 0 auto;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
  }
  .title-wrap { display: flex; align-items: center; gap: 12px; min-width: 0; }
  .cat-icon {
    width: 36px;
    height: 36px;
    border-radius: 8px;
    background: var(--card-soft);
    border: 1px solid var(--border);
    color: var(--text);
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .title-wrap h1 { font-size: 16px; font-weight: 600; color: var(--text); line-height: 1.25; }
  .title-wrap span { font-size: 12px; color: var(--muted); display: block; margin-top: 2px; font-variant-numeric: tabular-nums; }
  .preset-bar { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }

  /* Controls & Buttons */
  .pill-btn {
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--text-2);
    height: 32px;
    padding: 0 12px;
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
  .pill-btn:hover { border-color: var(--border-strong); color: var(--text); background: var(--card-soft); }
  .pill-btn.active { background: var(--text); color: var(--bg); border-color: var(--text); font-weight: 600; }
  .pill-btn.accent-active { background: var(--accent-soft); color: var(--accent-ink); border-color: var(--accent-border); font-weight: 600; }
  .pill-btn.gold-active { background: var(--gold-soft); color: var(--gold); border-color: var(--gold-border); font-weight: 600; }
  .pill-btn.green-active { background: var(--green-soft); color: var(--green-ink); border-color: var(--green-border); font-weight: 600; }

  .btn-sm {
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--text);
    border-radius: 8px;
    height: 28px;
    padding: 0 10px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    text-decoration: none;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .btn-sm:hover { border-color: var(--border-strong); background: var(--card-soft); }
  .btn-sm:disabled { opacity: 0.45; cursor: not-allowed; }
  .btn-sm.kzt-btn {
    background: var(--green-soft);
    border-color: var(--green-border);
    color: var(--green-ink);
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
    font-weight: 500;
  }
  .btn-sm.kzt-btn:hover { border-color: var(--green); }
  .btn-sm.dns-btn {
    background: var(--dns-soft);
    border-color: var(--dns-border);
    color: var(--dns);
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
    font-weight: 500;
  }
  .btn-sm.dns-btn:hover { border-color: var(--dns); }
  .btn-sm.fav-on { color: var(--gold); border-color: var(--gold-border); background: var(--gold-soft); }
  .btn-sm.cmp-on { color: var(--accent-ink); border-color: var(--accent-border); background: var(--accent-soft); }
  .btn-sm.icon-btn { width: 28px; padding: 0; justify-content: center; }

  .btn-primary {
    background: var(--accent);
    color: #ffffff;
    border: 1px solid transparent;
    border-radius: 8px;
    height: 32px;
    padding: 0 12px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    text-decoration: none;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
    transition: opacity 150ms var(--ease), background-color 150ms var(--ease);
  }
  .btn-primary:hover { opacity: 0.90; }
  .btn-primary.store-kzt { background: var(--green-ink); color: #ffffff; }
  .btn-primary.store-dns { background: var(--dns); color: #ffffff; }
  [data-theme="dark"] .btn-primary { color: #0b0b0c; }
  [data-theme="dark"] .btn-primary.store-kzt { background: var(--green); color: #0b0b0c; }
  [data-theme="dark"] .btn-primary.store-dns { background: var(--dns); color: #0b0b0c; }

  /* Layout */
  main {
    max-width: 1440px;
    margin: 16px auto 0;
    padding: 0 20px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 16px 20px;
    box-shadow: var(--shadow-sm);
  }
  .card-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 12px;
  }
  .card-title { font-size: 14px; font-weight: 600; color: var(--text); }
  .card-sub { font-size: 12px; color: var(--muted); }

  /* Source Switcher */
  .source-bar {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 8px 12px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    box-shadow: var(--shadow-sm);
  }
  .source-pills { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .src-btn {
    border: 1px solid var(--border);
    background: var(--card-soft);
    color: var(--text-2);
    height: 32px;
    padding: 0 12px;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 8px;
    white-space: nowrap;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .src-btn:hover { border-color: var(--border-strong); color: var(--text); }
  .src-btn.active { background: var(--text); color: var(--bg); border-color: var(--text); font-weight: 600; }
  .src-btn.active .sdot { background: var(--bg); opacity: 0.7; }
  .src-btn .scnt {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
    font-size: 12px;
    padding: 1px 6px;
    border-radius: 6px;
    background: var(--bar-track);
    color: var(--text-2);
  }
  .src-btn.active .scnt { background: rgba(128,128,128,0.28); color: var(--bg); }
  .source-note { font-size: 12px; color: var(--muted); white-space: nowrap; }

  .constraint-banner {
    display: none;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
    background: var(--accent-soft);
    border: 1px solid var(--accent-border);
    color: var(--accent-ink);
    border-radius: 12px;
    padding: 8px 16px;
    font-size: 12px;
    font-weight: 500;
  }

  /* Segments */
  .seg-bar { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .seg-tab {
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--text-2);
    height: 28px;
    padding: 0 10px;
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
  .seg-tab:hover { border-color: var(--border-strong); color: var(--text); }
  .seg-tab.active { background: var(--text); color: var(--bg); border-color: var(--text); font-weight: 600; }
  .seg-tab .cnt { font-family: var(--font-mono); font-variant-numeric: tabular-nums; font-size: 12px; opacity: 0.72; }

  /* Picks Grid */
  .picks-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
  @media (max-width: 1020px) { .picks-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  .pick-card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px 16px;
    cursor: pointer;
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
    box-shadow: var(--shadow-sm);
    transition: border-color 150ms var(--ease), background-color 150ms var(--ease);
  }
  .pick-card:hover { border-color: var(--border-strong); background: var(--card-soft); }
  .pick-card.static { cursor: default; }
  .pick-card.static:hover { border-color: var(--border); background: var(--card); }
  .pick-tag { font-size: 12px; font-weight: 500; display: inline-flex; align-items: center; gap: 6px; }
  .pick-tag.gold { color: var(--gold); }
  .pick-tag.blue { color: var(--accent-ink); }
  .pick-tag.purple { color: var(--purple); }
  .pick-tag.muted { color: var(--muted); }
  .pick-title { font-size: 13px; font-weight: 600; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .pick-meta { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; margin-top: 2px; }
  .pick-price { font-family: var(--font-mono); font-size: 16px; font-weight: 500; font-variant-numeric: tabular-nums; color: var(--text); }
  .pick-score {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
    font-size: 12px;
    font-weight: 500;
    padding: 2px 8px;
    border-radius: 6px;
    background: var(--accent-soft);
    color: var(--accent-ink);
    border: 1px solid var(--accent-border);
    white-space: nowrap;
  }
  .pick-score.green { background: var(--green-soft); color: var(--green-ink); border-color: var(--green-border); }
  .pick-specs { font-size: 12px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  /* Weights Panel */
  .weights-panel { display: none; }
  .weights-panel.open { display: block; }
  .weights-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-top: 8px; }
  @media (max-width: 900px) { .weights-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  .w-item label { display: flex; justify-content: space-between; font-size: 12px; font-weight: 500; color: var(--text-2); margin-bottom: 4px; gap: 8px; }
  .w-item label span:last-child { font-family: var(--font-mono); font-variant-numeric: tabular-nums; color: var(--text); }
  .w-item input[type=range] { width: 100%; accent-color: var(--accent); cursor: pointer; }

  /* Filters Row */
  .filters-row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 12px; }
  .filters-primary, .filters-secondary { display: contents; }
  .filter-toggle-btn { display: none; flex-shrink: 0; }
  .f-cnt {
    font-size: 11px;
    padding: 0 5px;
    border-radius: 6px;
    background: var(--accent-soft);
    color: var(--accent-ink);
    border: 1px solid var(--accent-border);
    line-height: 18px;
  }
  .f-cnt[hidden] { display: none; }
  .search-wrap { position: relative; flex: 1; min-width: 220px; display: flex; align-items: center; }
  .search-wrap .ico { position: absolute; left: 10px; color: var(--muted); pointer-events: none; }
  .search-wrap input.ctrl-in { width: 100%; padding-left: 32px; }
  select.ctrl-sel, input.ctrl-in {
    border: 1px solid var(--border-strong);
    background: var(--card);
    border-radius: 8px;
    height: 32px;
    padding: 0 10px;
    font-size: 12px;
    font-weight: 500;
    color: var(--text);
    transition: border-color 150ms var(--ease);
  }
  select.ctrl-sel:hover, input.ctrl-in:hover { border-color: var(--text-2); }
  input.ctrl-in { font-weight: 400; }
  input.ctrl-in::placeholder { color: var(--muted); }

  /* Chart & Legend */
  .chart-wrap { position: relative; width: 100%; height: 360px; }
  #scatterCanvas { width: 100%; height: 100%; display: block; cursor: crosshair; }
  .tooltip {
    position: absolute;
    pointer-events: none;
    background: var(--tooltip-bg);
    color: var(--tooltip-fg);
    border: 1px solid rgba(255,255,255,0.10);
    padding: 10px 12px;
    border-radius: 8px;
    font-size: 12px;
    width: 312px;
    box-shadow: var(--shadow-lg);
    opacity: 0;
    transition: opacity 120ms var(--ease);
    z-index: 30;
  }
  .tooltip.visible { opacity: 1; }
  .legend-row { display: flex; gap: 16px; flex-wrap: wrap; font-size: 12px; color: var(--muted); margin-top: 8px; align-items: center; }
  .leg-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; margin-right: 6px; vertical-align: middle; }

  /* Visual Analytics Tabs */
  .viz-tabs {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
    border-bottom: 1px solid var(--border);
    padding-bottom: 12px;
    margin-bottom: 12px;
    align-items: center;
    justify-content: space-between;
  }
  .viz-tab-group { display: flex; gap: 6px; flex-wrap: wrap; }
  .viz-tab {
    border: 1px solid var(--border);
    background: var(--card-soft);
    color: var(--text-2);
    height: 32px;
    padding: 0 12px;
    border-radius: 8px;
    font-size: 12.5px;
    font-weight: 500;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .viz-tab:hover { border-color: var(--border-strong); color: var(--text); }
  .viz-tab.active { background: var(--text); color: var(--bg); border-color: var(--text); font-weight: 600; }
  .viz-pane { display: none; }
  .viz-pane.active { display: block; }

  .active-chips { display: none; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; align-items: center; }
  .active-chips.visible { display: flex; }
  .fchip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    font-weight: 500;
    background: var(--accent-soft);
    color: var(--accent-ink);
    border: 1px solid var(--accent-border);
    padding: 2px 8px;
    border-radius: 6px;
  }
  .fchip button { background: none; border: none; color: inherit; cursor: pointer; display: inline-flex; align-items: center; padding: 0; opacity: 0.75; }
  .fchip button:hover { opacity: 1; }

  /* Heatmap */
  .hm-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
  .hm-scroll { overflow-x: auto; -webkit-overflow-scrolling: touch; max-width: 100%; }
  .hm-tbl { width: 100%; border-collapse: separate; border-spacing: 6px; table-layout: fixed; }
  .hm-tbl th { background: transparent; border: none; font-size: 12px; font-weight: 500; color: var(--muted); text-align: center; padding: 4px; }
  .hm-tbl th.hm-row-lbl { text-align: right; padding-right: 12px; width: 132px; font-size: 12px; color: var(--text); font-weight: 600; position: sticky; left: 0; z-index: 2; background: var(--card); }
  .hm-cell {
    border-radius: 8px;
    padding: 8px 6px;
    text-align: center;
    cursor: pointer;
    border: 1px solid var(--border);
    vertical-align: middle;
    transition: border-color 150ms var(--ease), background-color 150ms var(--ease);
  }
  .hm-cell:hover { border-color: var(--accent); }
  .hm-cell.active { border: 2px solid var(--text); }
  .hm-cell.empty { background: var(--card-soft); color: var(--muted); cursor: default; border: 1px dashed var(--border); opacity: 0.6; }
  .hm-cell.empty:hover { border-color: var(--border); }
  .hm-price { font-family: var(--font-mono); font-size: 12.5px; font-weight: 500; color: var(--text); font-variant-numeric: tabular-nums; }
  .hm-meta { font-family: var(--font-mono); font-size: 12px; color: var(--text-2); margin-top: 2px; font-variant-numeric: tabular-nums; }

  /* Upgrade Ladder */
  .ladder-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(192px, 1fr)); gap: 12px; }
  .rung-card {
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px;
    background: var(--card-soft);
    display: flex;
    flex-direction: column;
    gap: 8px;
    min-width: 0;
    transition: border-color 150ms var(--ease), background-color 150ms var(--ease);
  }
  .rung-card.leap { border-color: var(--purple-border); background: var(--purple-soft); }
  .rung-card.tier-active { border: 2px solid var(--text); }
  .rung-card:hover { border-color: var(--border-strong); }
  .rung-range { font-family: var(--font-mono); font-size: 12px; font-weight: 500; color: var(--text); display: flex; justify-content: space-between; align-items: center; gap: 6px; }
  .rung-bar-bg { height: 6px; border-radius: 6px; background: var(--bar-track); overflow: hidden; }
  .rung-bar-fill { height: 100%; border-radius: 6px; background: var(--accent); }
  .rung-card.leap .rung-bar-fill { background: var(--purple); }
  .rung-champ { font-size: 12px; font-weight: 600; color: var(--accent-ink); cursor: pointer; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .rung-champ:hover { text-decoration: underline; }
  .rung-delta { font-family: var(--font-mono); font-size: 12px; font-weight: 500; color: var(--green-ink); }
  .rung-techs { font-size: 12px; color: var(--muted); line-height: 1.4; font-variant-numeric: tabular-nums; }

  /* Screen Size, Retina & Setup Simulator */
  .scale-layout { display: grid; grid-template-columns: 312px minmax(0, 1fr); gap: 16px; align-items: start; }
  @media (max-width: 960px) { .scale-layout { grid-template-columns: minmax(0, 1fr); } }
  .setup-box {
    background: var(--card-soft);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    min-width: 0;
  }
  .setup-field { min-width: 0; }
  .setup-field label { display: flex; justify-content: space-between; font-size: 12px; font-weight: 500; color: var(--text-2); margin-bottom: 4px; }
  .setup-field label strong { font-family: var(--font-mono); color: var(--text); font-weight: 500; }
  .setup-field select, .setup-field input[type=range] { width: 100%; max-width: 100%; min-width: 0; accent-color: var(--accent); }
  .gpu-note {
    font-size: 12px;
    background: var(--accent-soft);
    border: 1px solid var(--accent-border);
    color: var(--accent-ink);
    border-radius: 8px;
    padding: 8px 12px;
    line-height: 1.45;
  }
  .scale-stage {
    background: var(--card-soft);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    min-width: 0;
  }
  .scale-svg-box {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px;
    overflow-x: auto;
  }
  .scale-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 8px; }
  .sc-item {
    background: var(--card);
    border: 1px solid var(--border);
    border-left: 3px solid var(--accent);
    border-radius: 8px;
    padding: 8px 12px;
    font-size: 12px;
    cursor: pointer;
    transition: border-color 150ms var(--ease), background-color 150ms var(--ease);
  }
  .sc-item.mine { border-left-color: var(--green); background: var(--green-soft); cursor: default; }
  .sc-item:hover:not(.mine) { border-color: var(--border-strong); background: var(--card-soft); }

  /* Inspector Verdict, Radar & Alternatives */
  .verdict-box {
    background: var(--card-soft);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px 12px;
    font-size: 12px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .verdict-pro { color: var(--green-ink); font-weight: 500; display: flex; align-items: flex-start; gap: 6px; }
  .verdict-con { color: var(--gold); font-weight: 500; display: flex; align-items: flex-start; gap: 6px; }
  .delta-strip {
    background: var(--green-soft);
    border: 1px solid var(--green-border);
    color: var(--green-ink);
    border-radius: 8px;
    padding: 8px 12px;
    font-size: 12px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
  }
  .alt-grid { display: flex; flex-direction: column; gap: 8px; }
  .alt-card {
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px 12px;
    background: var(--card-soft);
    cursor: pointer;
    display: flex;
    flex-direction: column;
    gap: 4px;
    transition: border-color 150ms var(--ease), background-color 150ms var(--ease);
  }
  .alt-card:hover { border-color: var(--border-strong); background: var(--card); }
  .alt-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: 12px; font-weight: 500; }
  .alt-title { font-size: 12.5px; font-weight: 600; color: var(--text); }
  .alt-sub { font-size: 12px; color: var(--muted); display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; font-variant-numeric: tabular-nums; }

  .cmp-visuals { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 16px; }
  @media (max-width: 820px) { .cmp-visuals { grid-template-columns: 1fr; } }
  .cmp-vis-card { background: var(--card-soft); border: 1px solid var(--border); border-radius: 12px; padding: 12px; min-width: 0; }
  .cmp-vis-title { font-size: 12.5px; font-weight: 600; color: var(--text); margin-bottom: 8px; }

  /* Data Table */
  .tbl-wrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th, td { padding: 8px 8px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: middle; }
  th {
    font-size: 12px;
    font-weight: 500;
    color: var(--muted);
    background: var(--card-soft);
    white-space: nowrap;
  }
  tbody tr { cursor: pointer; transition: background-color 120ms var(--ease); }
  tbody tr:hover td { background: var(--card-soft); }
  .tag {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 12px;
    font-weight: 500;
    padding: 1px 6px;
    border-radius: 6px;
    white-space: nowrap;
    border: 1px solid transparent;
  }
  .tag-oled { background: var(--purple-soft); color: var(--purple); border-color: var(--purple-border); }
  .tag-mini { background: var(--gold-soft); color: var(--gold); border-color: var(--gold-border); }
  .tag-ips { background: var(--accent-soft); color: var(--accent-ink); border-color: var(--accent-border); }
  .tag-va { background: var(--green-soft); color: var(--green-ink); border-color: var(--green-border); }
  .tag-tn { background: var(--card-soft); color: var(--text-2); border-color: var(--border); }
  .tag-par { background: var(--pareto-soft); color: var(--pareto); font-family: var(--font-mono); font-size: 12px; }
  .tag-both { background: var(--green-soft); color: var(--green-ink); border-color: var(--green-border); }
  .tag-glob { background: var(--accent-soft); color: var(--accent-ink); border-color: var(--accent-border); }
  .tag-kasp { background: var(--gold-soft); color: var(--gold); border-color: var(--gold-border); }
  .tag-dns { background: var(--dns-soft); color: var(--dns); border-color: var(--dns-border); }

  .idx-cell {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
    font-size: 13px;
    font-weight: 500;
    color: var(--accent-ink);
    white-space: nowrap;
  }
  .m-price { display: none; }
  .cmp-table-wrap { overflow-x: auto; -webkit-overflow-scrolling: touch; max-width: 100%; }
  .pager { display: flex; justify-content: space-between; align-items: center; margin-top: 12px; font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }

  /* Drawer & Modals */
  .drawer-backdrop { position: fixed; inset: 0; background: var(--backdrop); z-index: 80; display: none; }
  .drawer-backdrop.open { display: block; }
  .drawer {
    position: fixed;
    top: 0;
    right: -500px;
    width: 480px;
    max-width: 94vw;
    height: 100vh;
    background: var(--card);
    border-left: 1px solid var(--border);
    z-index: 85;
    box-shadow: var(--shadow-lg);
    transition: right 240ms var(--ease);
    display: flex;
    flex-direction: column;
  }
  .drawer.open { right: 0; }
  .drawer-head { padding: 16px 20px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; }
  .drawer-body { padding: 16px 20px; overflow-y: auto; flex: 1; display: flex; flex-direction: column; gap: 12px; }
  .close-x {
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--text-2);
    border-radius: 8px;
    width: 32px;
    height: 32px;
    cursor: pointer;
    flex-shrink: 0;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    transition: background-color 150ms var(--ease), border-color 150ms var(--ease), color 150ms var(--ease);
  }
  .close-x:hover { border-color: var(--border-strong); background: var(--card-soft); color: var(--text); }

  .bar-row { display: grid; grid-template-columns: 152px 1fr 36px; gap: 8px; align-items: center; font-size: 12px; }
  .bar-row strong { font-family: var(--font-mono); font-weight: 500; font-variant-numeric: tabular-nums; text-align: right; color: var(--text); }
  .bar-bg { height: 6px; border-radius: 6px; background: var(--bar-track); overflow: hidden; }
  .bar-fill { height: 100%; border-radius: 6px; background: var(--accent); }
  .spec-table { width: 100%; border-collapse: collapse; font-size: 12px; }
  .spec-table td { padding: 6px 4px; border-bottom: 1px solid var(--border); }
  .spec-table td:first-child { color: var(--muted); width: 42%; font-weight: 500; }

  .compare-tray {
    position: fixed;
    bottom: 16px;
    left: 50%;
    transform: translateX(-50%) translateY(calc(100% + 40px));
    background: var(--tray-bg);
    color: var(--tray-fg);
    border: 1px solid var(--tray-border);
    border-radius: 12px;
    padding: 8px 16px;
    box-shadow: var(--shadow-lg);
    z-index: 45;
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    max-width: 96vw;
    opacity: 0;
    pointer-events: none;
    transition: transform 200ms var(--ease), opacity 180ms var(--ease);
  }
  .compare-tray.visible { transform: translateX(-50%) translateY(0); opacity: 1; pointer-events: auto; }
  .cmp-chip {
    background: rgba(255,255,255,0.10);
    border: 1px solid rgba(255,255,255,0.10);
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 12px;
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .cmp-chip button { background: none; border: none; color: var(--tray-muted); cursor: pointer; display: inline-flex; padding: 0; }
  .cmp-chip button:hover { color: var(--tray-fg); }
  .tray-clear {
    background: transparent;
    color: var(--tray-muted);
    border-color: var(--tray-border);
  }
  .tray-clear:hover { background: rgba(255,255,255,0.08); color: var(--tray-fg); border-color: rgba(255,255,255,0.28); }

  .modal-wrap {
    position: fixed;
    inset: 0;
    background: var(--modal-backdrop);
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
    max-width: 1120px;
    width: 100%;
    max-height: 90vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    box-shadow: var(--shadow-lg);
  }
  .modal-head { padding: 16px 20px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; gap: 12px; }
  .modal-body { padding: 16px 20px; overflow: auto; }
  .cmp-table { width: 100%; border-collapse: collapse; font-size: 12px; }
  .cmp-table th, .cmp-table td { border: 1px solid var(--border); padding: 8px 10px; }
  .cmp-table th { background: var(--card-soft); color: var(--text); font-weight: 600; white-space: normal; }
  .cmp-table td.win { background: var(--green-soft); color: var(--green-ink); font-weight: 600; }

  /* Methodology UI */
  .meth-link {
    background: none;
    border: none;
    color: var(--accent-ink);
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    padding: 2px 6px;
    border-radius: 6px;
    transition: background-color 120ms var(--ease);
  }
  .meth-link:hover { background: var(--accent-soft); }
  .has-tip { text-decoration: underline dotted var(--muted); text-underline-offset: 3px; cursor: help; }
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
  .meth-list { display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; }
  .meth-row {
    background: var(--card-soft);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .meth-row-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
  .meth-row-title { font-size: 12.5px; font-weight: 600; color: var(--text); display: inline-flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .meth-specs {
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 400;
    background: var(--card);
    border: 1px solid var(--border);
    color: var(--text-2);
    padding: 1px 6px;
    border-radius: 6px;
  }
  .meth-wt {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
    font-size: 12px;
    font-weight: 500;
    padding: 2px 8px;
    border-radius: 6px;
    background: var(--accent-soft);
    color: var(--accent-ink);
    border: 1px solid var(--accent-border);
  }
  .meth-wt.hi { background: var(--text); color: var(--bg); border-color: var(--text); }
  .meth-wt.zero { background: var(--bar-track); color: var(--muted); border-color: transparent; }
  .meth-how { font-size: 12px; color: var(--text); line-height: 1.45; }
  .meth-anchors { font-size: 12px; color: var(--muted); line-height: 1.45; }
  .meth-anchors strong { color: var(--text); font-weight: 600; }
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

  .brand-short, .font-short { display: none; }

  @media (max-width: 768px) {
    .studio-nav { padding: 0 12px; }
    .studio-nav-inner { height: 40px; gap: 8px; }
    .studio-nav-left {
      flex: 1 1 auto;
      overflow-x: auto;
      overflow-y: hidden;
      -webkit-overflow-scrolling: touch;
      scrollbar-width: none;
      gap: 4px;
    }
    .studio-nav-left::-webkit-scrollbar { display: none; }
    .studio-nav-right { flex-shrink: 0; gap: 6px; }
    .studio-brand { padding-right: 8px; font-size: 12px; }
    .studio-link { padding: 4px 8px; font-size: 12px; min-height: 30px; }
    .util-btn { height: 32px; padding: 0 8px; font-size: 11.5px; }
    .util-btn.icon-only { width: 32px; }
    header { padding: 8px 12px; }
    .header-inner { gap: 8px; }
    .title-wrap { gap: 8px; width: 100%; }
    .title-wrap > div:not(.cat-icon) { min-width: 0; flex: 1; }
    .cat-icon { width: 30px; height: 30px; flex: 0 0 30px; }
    .cat-icon .ico-lg { width: 16px; height: 16px; }
    .title-wrap h1 { font-size: 14px; line-height: 1.2; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .title-wrap span { font-size: 11px; margin-top: 1px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .preset-bar {
      width: 100%;
      flex-wrap: nowrap;
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      scrollbar-width: none;
      padding-bottom: 1px;
    }
    .preset-bar::-webkit-scrollbar { display: none; }
    .preset-bar .pill-btn { flex-shrink: 0; padding: 0 10px; }
    main { margin-top: 10px; padding: 0 12px; gap: 10px; }
    .card { padding: 12px; border-radius: 12px; }
    .source-bar { padding: 6px 8px; gap: 6px; }
    .source-pills {
      width: 100%;
      flex-wrap: nowrap;
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      scrollbar-width: none;
    }
    .source-pills::-webkit-scrollbar { display: none; }
    .src-btn { flex-shrink: 0; padding: 0 10px; gap: 6px; }
    .source-note { display: none; }
    .seg-bar {
      flex-wrap: nowrap;
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      scrollbar-width: none;
      padding-bottom: 1px;
    }
    .seg-bar::-webkit-scrollbar { display: none; }
    .seg-tab { flex-shrink: 0; }
  }

  @media (max-width: 700px) {
    .hm-tbl { min-width: 600px; border-spacing: 4px; }
    .hm-tbl th.hm-row-lbl {
      width: 96px;
      padding-right: 8px;
      font-size: 11px;
      box-shadow: 4px 0 8px -4px rgba(0,0,0,0.12);
    }
    [data-theme="dark"] .hm-tbl th.hm-row-lbl { box-shadow: 4px 0 8px -4px rgba(0,0,0,0.45); }
    .hm-cell { padding: 6px 4px; }
    .hm-price { font-size: 11.5px; }
    .hm-meta { font-size: 11px; }

    .tbl-wrap { overflow-x: visible; }
    .tbl-wrap table, .tbl-wrap tbody { display: block; width: 100%; }
    .tbl-wrap thead { display: none; }
    .tbl-wrap tbody { display: flex; flex-direction: column; gap: 8px; }
    .tbl-wrap tbody tr {
      display: grid;
      grid-template-columns: auto auto minmax(0, 1fr) auto;
      grid-template-areas:
        "model model model idx"
        "c1    c1    c2    c2"
        "c3    c3    c4    c4"
        "fav   cmp   pu    pk";
      gap: 8px 10px;
      align-items: start;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 12px;
    }
    .tbl-wrap tbody tr:hover td { background: transparent; }
    .tbl-wrap tbody tr:has(> td.col-empty) { display: block; }
    .tbl-wrap tbody td {
      display: block;
      padding: 0;
      border-bottom: none;
      min-width: 0;
      white-space: normal !important;
      overflow-wrap: anywhere;
      font-size: 12px;
    }
    .tbl-wrap tbody td.col-empty { text-align: center; padding: 16px 8px; }
    .tbl-wrap tbody td.col-model { grid-area: model; }
    .tbl-wrap tbody td.col-model .m-title { font-size: 13px; line-height: 1.3; }
    .tbl-wrap tbody td.col-model .m-sub { font-size: 11.5px; gap: 4px; margin-top: 4px; }
    .tbl-wrap tbody td.col-idx {
      grid-area: idx;
      display: flex;
      flex-direction: column;
      align-items: flex-end;
      gap: 3px;
      text-align: right;
    }
    .tbl-wrap tbody td.col-idx .idx-val {
      display: inline-block;
      padding: 2px 7px;
      border-radius: 6px;
      background: var(--accent-soft);
      border: 1px solid var(--accent-border);
      color: var(--accent-ink);
      font-size: 12.5px;
      line-height: 1.25;
    }
    .tbl-wrap tbody td.col-idx .m-price {
      display: block;
      font-size: 11.5px;
      font-weight: 500;
      color: var(--text);
      white-space: nowrap;
    }
    .tbl-wrap tbody td.col-c1 { grid-area: c1; padding-top: 8px; border-top: 1px solid var(--border); align-self: stretch; }
    .tbl-wrap tbody td.col-c2 { grid-area: c2; padding-top: 8px; border-top: 1px solid var(--border); align-self: stretch; }
    .tbl-wrap tbody td.col-c3 { grid-area: c3; }
    .tbl-wrap tbody td.col-c4 { grid-area: c4; }
    .tbl-wrap tbody td[data-label]::before {
      content: attr(data-label);
      display: block;
      font-size: 10.5px;
      font-weight: 500;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.02em;
      margin-bottom: 2px;
    }
    .tbl-wrap tbody td.col-fav,
    .tbl-wrap tbody td.col-cmp,
    .tbl-wrap tbody td.col-pu,
    .tbl-wrap tbody td.col-pk {
      padding-top: 8px;
      border-top: 1px solid var(--border);
      align-self: stretch;
      display: flex;
      align-items: center;
    }
    .tbl-wrap tbody td.col-fav { grid-area: fav; }
    .tbl-wrap tbody td.col-cmp { grid-area: cmp; }
    .tbl-wrap tbody td.col-pu { grid-area: pu; justify-content: flex-end; color: var(--muted); font-size: 11.5px; }
    .tbl-wrap tbody td.col-pu::before { display: none; }
    .tbl-wrap tbody td.col-pk { grid-area: pk; flex-direction: column; align-items: flex-end; justify-content: center; gap: 2px; }
    .tbl-wrap tbody td.col-pk .btn-sm { min-height: 36px; height: 36px; padding: 0 10px; }
    .pager { flex-wrap: wrap; gap: 8px; justify-content: center; }
    .pager > div { width: 100%; display: flex; justify-content: space-between; }
    .pager .btn-sm { flex: 1; justify-content: center; }
  }

  @media (max-width: 640px) {
    body { padding-bottom: calc(96px + env(safe-area-inset-bottom)); }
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
    .picks-grid .pick-card {
      flex: 0 0 82%;
      scroll-snap-align: start;
      min-width: 0;
      padding: 10px 12px;
    }
    .pill-btn, .btn-sm, .src-btn, .seg-tab, .viz-tab, .btn-primary { min-height: 36px; }
    .btn-sm.icon-btn { width: 36px; height: 36px; }
    input.ctrl-in, select.ctrl-sel, .setup-field select {
      font-size: 16px;
      min-height: 36px;
      height: 36px;
    }
    .viz-tabs { gap: 8px; padding-bottom: 10px; margin-bottom: 10px; }
    .viz-tab-group {
      width: 100%;
      flex-wrap: nowrap;
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      scrollbar-width: none;
      padding-bottom: 1px;
    }
    .viz-tab-group::-webkit-scrollbar { display: none; }
    .viz-tab { flex-shrink: 0; font-size: 12px; padding: 0 10px; }
    #axisControls {
      display: grid !important;
      grid-template-columns: auto minmax(0, 1fr);
      gap: 6px 8px;
      width: 100%;
    }
    #axisControls select.ctrl-sel { width: 100%; min-width: 0; }
    .filters-row { flex-direction: column; align-items: stretch; gap: 8px; margin-bottom: 10px; }
    .filters-primary { display: flex; align-items: center; gap: 8px; width: 100%; }
    .search-wrap { min-width: 0; flex: 1 1 auto; }
    .filter-toggle-btn { display: inline-flex; height: 36px; padding: 0 10px; }
    .filters-secondary { display: none; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; width: 100%; }
    .filters-row.filters-open .filters-secondary { display: grid; }
    .filters-secondary select.ctrl-sel, .filters-secondary input.ctrl-in { width: 100% !important; min-width: 0; }
    .filters-secondary .pill-btn, .filters-secondary .btn-sm { justify-content: center; height: 36px; }
    #btnResetAll { grid-column: span 2; }
    .catalog-actions { width: 100%; }
    .catalog-actions select.ctrl-sel { flex: 1 1 100%; width: 100%; min-width: 0; }
    .catalog-actions .btn-sm { flex-shrink: 0; height: 36px; }
    .chart-wrap { height: 280px; }
    .tooltip { width: min(260px, calc(100% - 12px)); }
    .legend-row { gap: 8px 12px; font-size: 11.5px; }
    .hm-head > div:first-child span { display: block; margin-left: 0 !important; margin-top: 2px; }
    .hm-head > div:last-child {
      width: 100%;
      flex-wrap: nowrap;
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      scrollbar-width: none;
    }
    .hm-head > div:last-child::-webkit-scrollbar { display: none; }
    .hm-head > div:last-child .pill-btn { flex-shrink: 0; }
    .ladder-grid { grid-template-columns: 1fr; gap: 8px; }
    .setup-box, .scale-stage { padding: 12px; gap: 10px; }
    .scale-svg-box { padding: 8px; max-width: 100%; min-width: 0; }
    .scale-cards { grid-template-columns: 1fr; }
    .gpu-note { padding: 6px 10px; font-size: 11.5px; line-height: 1.4; }
    .drawer {
      right: -100vw;
      width: 100vw;
      max-width: 100vw;
      height: 100vh;
      height: 100dvh;
      border-left: none;
    }
    .drawer-head { position: sticky; top: 0; background: var(--card); z-index: 2; padding: 12px 14px; }
    .drawer-body { padding: 12px 14px calc(16px + env(safe-area-inset-bottom)); }
    .close-x { width: 40px; height: 40px; }
    .alt-card .btn-sm { height: auto !important; min-height: 32px; }
    .modal-wrap { padding: 8px; }
    .modal {
      width: calc(100vw - 16px);
      max-width: calc(100vw - 16px);
      max-height: 92vh;
      max-height: 92dvh;
      border-radius: 12px;
    }
    .modal-head { padding: 12px 14px; }
    .modal-head span { display: block; margin-left: 0 !important; margin-top: 2px; }
    .modal-body { padding: 12px 14px; }
    .cmp-visuals { grid-template-columns: 1fr; gap: 10px; }
    .compare-tray {
      left: 8px;
      right: 8px;
      bottom: calc(8px + env(safe-area-inset-bottom));
      width: auto;
      max-width: none;
      padding: 8px 10px;
      gap: 6px;
      transform: translateY(120%);
      justify-content: space-between;
    }
    .compare-tray.visible { transform: translateY(0); }
    .compare-tray #compareChips {
      width: 100%;
      flex-wrap: nowrap;
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      scrollbar-width: none;
    }
    .compare-tray #compareChips::-webkit-scrollbar { display: none; }
    .compare-tray .cmp-chip { flex-shrink: 0; max-width: 190px; }
    .compare-tray .cmp-chip > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .compare-tray #btnOpenCompare, .compare-tray #btnClearCompare { flex: 1; justify-content: center; height: 36px; }
  }

  @media (max-width: 540px) {
    .brand-full, .font-full { display: none; }
    .brand-short, .font-short { display: inline; }
    .bar-row { grid-template-columns: 118px 1fr 30px; }
  }

  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { transition-duration: 0.01ms !important; }
  }
</style>
</head>
<body>
<nav class="studio-nav" aria-label="Навигация Studio">
  <div class="studio-nav-inner">
    <div class="studio-nav-left">
      <a class="studio-brand" href="index.html"><span class="studio-brand-dot"></span><span class="brand-full">Kaspi Tech Studio</span><span class="brand-short">KTS</span></a>
      <a class="studio-link" href="index.html">Хаб</a>
      <a class="studio-link active" href="global_monitors.html">Единая база</a>
      <a class="studio-link" href="monitors.html">Мониторы Studio</a>
    </div>
    <div class="studio-nav-right">
      <button class="util-btn mono" id="btnFont" type="button" title="Переключить шрифтовую пару (IBM Plex / Inter)">IBM Plex</button>
      <button class="util-btn icon-only" id="btnTheme" type="button" aria-label="Переключить тему" title="Переключить тему (светлая / тёмная)"></button>
    </div>
  </div>
</nav>

<header>
  <div class="header-inner">
    <div class="title-wrap">
      <div class="cat-icon" id="hdrIcon"></div>
      <div>
        <h1>Единая база мониторов: Open DB + Kaspi / Китай</h1>
        <span id="headerSub">Загрузка...</span>
      </div>
    </div>
    <div class="preset-bar" id="presetBar"></div>
  </div>
</header>

<main>
  <section class="source-bar">
    <div class="source-pills" id="sourceBar"></div>
    <span class="source-note">Единая шкала 0–100 · цена не входит в индекс</span>
  </section>

  <div class="constraint-banner" id="constraintBanner"></div>

  <section class="card weights-panel" id="weightsPanel">
    <div class="card-head" style="margin-bottom:4px;">
      <div>
        <div class="card-title">Настройка весов 8 критериев</div>
        <div class="card-sub">Мгновенно пересчитывает индекс и границы Парето для всех источников</div>
      </div>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
        <button class="btn-sm" id="btnWeightsMethodology" type="button">Методика расчёта</button>
        <button class="btn-sm" id="btnResetWeights" type="button">Сбросить веса</button>
      </div>
    </div>
    <div class="weights-grid" id="weightsGrid"></div>
  </section>

  <div class="seg-bar" id="segBar"></div>
  <section class="picks-grid" id="picksGrid"></section>

  <section class="card">
    <div class="viz-tabs" id="vizTabs">
      <div class="viz-tab-group">
        <button class="viz-tab active" data-viz="scatter" type="button">Карта Парето</button>
        <button class="viz-tab" data-viz="heatmap" type="button">Матрица рынка</button>
        <button class="viz-tab" data-viz="ladder" type="button">Лестница апгрейда</button>
        <button class="viz-tab" data-viz="scale" type="button">Размер, Retina и мой ПК</button>
      </div>
      <div id="axisControls" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        <label style="font-size:12px;color:var(--muted);font-weight:500;">Ось X:</label>
        <select id="selXAxis" class="ctrl-sel">
          <option value="hz">Частота (Гц)</option>
          <option value="pk">Цена на Kaspi (₸)</option>
          <option value="pu">Цена ориентир ($ USD)</option>
          <option value="diag">Диагональ (")</option>
          <option value="ppi">Чёткость (PPI)</option>
        </select>
        <label style="font-size:12px;color:var(--muted);font-weight:500;">Ось Y:</label>
        <select id="selYAxis" class="ctrl-sel">
          <option value="idx">Индекс монитора (0–100)</option>
          <option value="hz">Частота (Гц)</option>
          <option value="br">Яркость (нит)</option>
          <option value="ppi">Чёткость (PPI)</option>
        </select>
      </div>
    </div>

    <div class="filters-row" id="filtersRow">
      <div class="filters-primary">
        <div class="search-wrap" id="searchWrap">
          <input id="fSearch" class="ctrl-in" type="text" placeholder="Поиск по модели или бренду" />
        </div>
        <button class="pill-btn filter-toggle-btn" id="btnToggleFilters" type="button" aria-expanded="false" aria-controls="filtersSecondary">
          <span id="filterToggleIco"></span><span>Фильтры</span><span class="mono f-cnt" id="filterActiveCnt" hidden>0</span>
        </button>
      </div>
      <div class="filters-secondary" id="filtersSecondary">
        <select id="selBrand" class="ctrl-sel"><option value="ALL">Бренд: все</option></select>
        <select id="selSize" class="ctrl-sel">
          <option value="ALL">Диагональ: все</option>
          <option value='≤22"'>≤22"</option><option value='24–25"'>24–25"</option>
          <option value='27–29"'>27–29"</option><option value='31–32"'>31–32"</option><option value='34"+'>34"+</option>
        </select>
        <select id="selPanel" class="ctrl-sel">
          <option value="ALL">Матрица: все</option>
          <option value="QD-OLED">QD-OLED</option><option value="OLED">OLED / WOLED</option>
          <option value="Mini-LED">Mini-LED</option><option value="Fast/Nano IPS">Fast / Nano IPS</option>
          <option value="IPS">IPS</option><option value="VA">VA</option><option value="TN">TN</option>
        </select>
        <select id="selRes" class="ctrl-sel"><option value="ALL">Разрешение: все</option></select>
        <select id="selPsu" class="ctrl-sel">
          <option value="ALL">БП: любой</option>
          <option value="Встроенный">Встроенный БП</option>
          <option value="Внешний">Внешний адаптер</option>
        </select>
        <input id="fMaxKzt" class="ctrl-in mono" type="number" step="20000" placeholder="До ₸ (Kaspi)" style="width:124px;" />
        <button class="pill-btn" id="btnUsbC" type="button">USB-C</button>
        <button class="pill-btn" id="btnHdmi21" type="button">HDMI 2.1</button>
        <button class="pill-btn" id="btnVrr" type="button">VRR</button>
        <button class="pill-btn" id="btnFavOnly" type="button"><span id="favBtnIco"></span><span class="mono" id="favCnt">0</span></button>
        <button class="btn-sm" id="btnResetAll" type="button" style="height:32px;">Сброс</button>
      </div>
    </div>

    <div class="active-chips" id="activeChips"></div>

    <!-- Pane 1: Scatter / Pareto -->
    <div class="viz-pane active" id="pane_scatter">
      <div class="chart-wrap">
        <canvas id="scatterCanvas"></canvas>
        <div class="tooltip" id="chartTooltip"></div>
      </div>
      <div class="legend-row" id="scatterLegend">
        <span><span class="leg-dot" data-pcol="QD-OLED"></span>QD-OLED / OLED</span>
        <span><span class="leg-dot" data-pcol="Mini-LED"></span>Mini-LED</span>
        <span><span class="leg-dot" data-pcol="Fast/Nano IPS"></span>IPS / Fast IPS</span>
        <span><span class="leg-dot" data-pcol="VA"></span>VA</span>
        <span><span class="leg-dot" data-pcol="TN"></span>TN / другое</span>
        <span id="paretoLegend" style="display:none;"><span class="leg-dot" data-pcol="PARETO"></span><span id="paretoLegendTxt">Линия Парето</span></span>
        <span id="myAnchorLegend" style="display:none;"><span class="leg-dot" data-pcol="ANCHOR"></span>Мой текущий монитор</span>
      </div>
    </div>

    <!-- Pane 2: Market Heatmap -->
    <div class="viz-pane" id="pane_heatmap">
      <div class="hm-head">
        <div>
          <strong style="font-size:13px;font-weight:600;">Тепловая карта цен и индекса по классам</strong>
          <span style="font-size:12px;color:var(--muted);margin-left:8px;">Клик по ячейке фильтрует каталог, повторный клик снимает выбор</span>
        </div>
        <div style="display:flex;gap:6px;">
          <button class="pill-btn active" id="btnHmSizeRes" type="button">Диагональ × разрешение</button>
          <button class="pill-btn" id="btnHmPanelHz" type="button">Матрица × частота</button>
        </div>
      </div>
      <div id="heatmapBox" class="hm-scroll"></div>
    </div>

    <!-- Pane 3: Price Upgrade Ladder -->
    <div class="viz-pane" id="pane_ladder">
      <div class="hm-head">
        <div>
          <strong style="font-size:13px;font-weight:600;" id="ladderTitle">Лестница апгрейда: за что вы доплачиваете на каждом шаге</strong>
          <span style="font-size:12px;color:var(--muted);margin-left:8px;">Фиолетовая рамка отмечает вход в Mini-LED / OLED</span>
        </div>
      </div>
      <div class="ladder-grid" id="ladderBox"></div>
    </div>

    <!-- Pane 4: True-to-Scale Screen Size, Retina & GPU Setup -->
    <div class="viz-pane" id="pane_scale">
      <div class="scale-layout">
        <div class="setup-box">
          <div style="font-size:13px;font-weight:600;">Ваш текущий сетап</div>
          <div class="setup-field">
            <label>Мой текущий монитор</label>
            <select id="selMyMon" class="ctrl-sel">
              <option value="24_fhd_60">24" Full HD (1080p) · 60 Гц IPS</option>
              <option value="24_fhd_144">24" Full HD (1080p) · 144 Гц IPS</option>
              <option value="27_fhd_144">27" Full HD (1080p) · 144 Гц IPS</option>
              <option value="27_qhd_144">27" QHD (1440p) · 144 Гц IPS</option>
              <option value="27_4k_60">27" 4K UHD · 60 Гц IPS</option>
              <option value="32_4k_144">32" 4K UHD · 144 Гц IPS</option>
              <option value="34_uw_144">34" Ultrawide (3440×1440) · 144 Гц VA</option>
              <option value="15_fhd_60">Ноутбук 15.6" Full HD · 60 Гц</option>
            </select>
          </div>
          <div class="setup-field">
            <label><span>Расстояние до глаз</span><strong id="distValLbl">65 см</strong></label>
            <input id="rngDist" type="range" min="45" max="100" step="5" value="65" />
          </div>
          <label style="display:flex;align-items:center;gap:8px;font-size:12px;font-weight:500;color:var(--text-2);cursor:pointer;">
            <input type="checkbox" id="chkShowAnchor" checked style="accent-color:var(--accent);" /> Отметить мой монитор на карте Парето
          </label>
          <hr style="border:none;border-top:1px solid var(--border);" />
          <div class="setup-field">
            <label>Моя видеокарта / устройство</label>
            <select id="selGpu" class="ctrl-sel">
              <option value="none">Не выбрано (показать всё)</option>
              <option value="igpu">Встройка / офис / учёба</option>
              <option value="4060">RTX 4060 / 3060 Ti / RX 7600</option>
              <option value="5060ti">RTX 5060 Ti / RTX 4070 / RX 7800 XT</option>
              <option value="5070ti">RTX 5070 Ti / 4070 Ti Super / RX 9070 XT</option>
              <option value="5080">RTX 5080 / 4090 / 5090</option>
              <option value="mac">MacBook / ноутбук с USB-C</option>
            </select>
          </div>
          <div class="gpu-note" id="gpuAdvice">Выберите видеокарту для рекомендации по разрешению и частоте</div>
          <button class="btn-primary" id="btnApplyGpu" type="button" style="justify-content:center;display:none;">Применить фильтр под GPU</button>
        </div>
        <div class="scale-stage">
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
            <strong style="font-size:13px;font-weight:600;">Физический масштаб экранов (в сантиметрах)</strong>
            <span style="font-size:12px;color:var(--muted);" id="scaleSubtitle">Сравниваются ваш монитор и выбранные для сравнения</span>
          </div>
          <div id="scaleSvgWrap" class="scale-svg-box"></div>
          <div class="scale-cards" id="scaleCards"></div>
        </div>
      </div>
    </div>
  </section>

  <section class="card">
    <div class="card-head">
      <div>
        <div class="card-title">Единый каталог мониторов (<span class="mono" id="tblCount">0</span>)</div>
        <div class="card-sub">Мировые эталоны и модели с Kaspi.kz / DNS-Shop.kz на одной шкале · клик по строке открывает инспектор</div>
      </div>
      <div class="catalog-actions" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        <select id="selSort" class="ctrl-sel">
          <option value="idx_desc">Сначала лучший индекс</option>
          <option value="pk_asc">Сначала дешевле (₸ РК)</option>
          <option value="pu_asc">Сначала дешевле ($ USD)</option>
          <option value="hz_desc">Сначала выше Гц</option>
          <option value="ppi_desc">Сначала выше PPI</option>
          <option value="br_desc">Сначала выше яркость</option>
        </select>
        <button class="btn-sm" id="btnExportCsv" type="button" style="height:32px;">Экспорт CSV</button>
      </div>
    </div>
    <div class="tbl-wrap">
      <table>
        <thead>
          <tr>
            <th>Избр.</th><th>Сравн.</th><th>Модель / источник / бренд</th><th>Индекс</th>
            <th>Экран / PPI</th><th>Матрица / Гц</th><th>Отклик / яркость</th>
            <th>Порты / БП</th><th>Цена USD</th><th>РК (₸)</th>
          </tr>
        </thead>
        <tbody id="tblBody"></tbody>
      </table>
    </div>
    <div class="pager">
      <span id="pageInfo"></span>
      <div style="display:flex;gap:8px;">
        <button class="btn-sm" id="btnPrev" type="button">Назад</button>
        <button class="btn-sm" id="btnNext" type="button">Вперёд</button>
      </div>
    </div>
  </section>
</main>

<div class="drawer-backdrop" id="drawerBackdrop"></div>
<aside class="drawer" id="inspectorDrawer" aria-label="Инспектор монитора">
  <div class="drawer-head">
    <div style="min-width:0;">
      <div id="insBadges" style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px;"></div>
      <h2 id="insTitle" style="font-size:15px;font-weight:600;line-height:1.3;"></h2>
      <div id="insSub" style="font-size:12px;color:var(--muted);margin-top:2px;"></div>
    </div>
    <button class="close-x" id="btnCloseDrawer" type="button" aria-label="Закрыть инспектор"></button>
  </div>
  <div class="drawer-body" id="insBody"></div>
</aside>

<div class="compare-tray" id="compareTray">
  <strong style="font-size:12px;font-weight:600;color:var(--tray-muted);">Сравнение:</strong>
  <div id="compareChips" style="display:flex;gap:6px;flex-wrap:wrap;"></div>
  <button class="btn-primary" id="btnOpenCompare" type="button" style="height:28px;">Сравнить</button>
  <button class="btn-sm tray-clear" id="btnClearCompare" type="button">Очистить</button>
</div>

<div class="modal-wrap" id="compareModal" role="dialog" aria-modal="true" aria-label="Сравнение мониторов">
  <div class="modal">
    <div class="modal-head">
      <h3 style="font-size:15px;font-weight:600;">Сравнение выбранных мониторов</h3>
      <button class="close-x" id="btnCloseCompare" type="button" aria-label="Закрыть сравнение"></button>
    </div>
    <div class="modal-body" id="compareBody"></div>
  </div>
</div>

<div class="modal-wrap" id="methodologyModal" role="dialog" aria-modal="true" aria-label="Методика расчёта индекса">
  <div class="modal" style="max-width:920px;">
    <div class="modal-head">
      <div>
        <strong style="font-size:15px;font-weight:600;">Как формируется единый индекс мониторов (0–100)</strong>
        <span style="font-size:12px;color:var(--muted);margin-left:8px;">Общая шкала для Open DB и Kaspi / Китай</span>
      </div>
      <button class="close-x" id="btnCloseMeth" type="button" aria-label="Закрыть методику"></button>
    </div>
    <div class="modal-body" id="methBody"></div>
  </div>
</div>

<script>
const RAW = __DATA_JSON__;
const META = __META_JSON__;
const PRESETS = __PRESETS_JSON__;
const SCORE_LABELS = __SCORE_LABELS_JSON__;
const METHODOLOGY = __METHODOLOGY_JSON__;

const LS_FAV = "unified_monitors_fav_v1";
const LS_CMP = "unified_monitors_cmp_v1";
const LS_SETUP = "unified_monitors_setup_v1";
const LS_THEME = "kts_theme";
const LS_FONT = "kts_font";

const ICONS = {
  globe: '<svg class="ico ico-lg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18"/><path d="M12 3a14 14 0 0 0 0 18"/></svg>',
  sun: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>',
  moon: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>',
  sliders: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/></svg>',
  book: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>',
  chart: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="m7 14 4-4 4 4 5-6"/></svg>',
  grid: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></svg>',
  layers: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3 9 4.5-9 4.5-9-4.5L12 3z"/><path d="m3 12 9 4.5 9-4.5"/><path d="m3 16.5 9 4.5 9-4.5"/></svg>',
  ruler: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M21 7 7 21a2 2 0 0 1-2.83 0l-1.17-1.17a2 2 0 0 1 0-2.83L17 3a2 2 0 0 1 2.83 0L21 4.17A2 2 0 0 1 21 7z"/><path d="m14 6 2 2M11 9l2 2M8 12l2 2"/></svg>',
  search: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
  star: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3 2.7 5.5 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.8 1-6.1-4.4-4.3 6.1-.9L12 3z"/></svg>',
  starFill: '<svg class="ico" viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"><path d="m12 3 2.7 5.5 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.8 1-6.1-4.4-4.3 6.1-.9L12 3z"/></svg>',
  scale: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v18M5 8h14"/><path d="m5 8-3 6h6L5 8zM19 8l-3 6h6l-3-6z"/></svg>',
  x: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>',
  check: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12 4.5 4.5L19 7"/></svg>',
  alert: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3 10 18H2L12 3z"/><path d="M12 10v4M12 18h.01"/></svg>',
  download: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/></svg>',
  arrowLeft: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M19 12H5M12 19l-7-7 7-7"/></svg>',
  arrowRight: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M12 5l7 7-7 7"/></svg>',
  ext: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><path d="M15 3h6v6M10 14 21 3"/></svg>',
  lock: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>',
  reset: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg>',
};

const PRESET_SHORT = {
  balanced: "Универсальный",
  esports: "Киберспорт",
  oled: "OLED",
  code: "Код и работа",
  creator: "4K / HDR",
  ultrawide: "21:9 / 32:9",
};

const PANEL_PALETTE_LIGHT = {
  "QD-OLED": "#6d28d9", "OLED": "#7c3aed", "Mini-LED": "#b45309",
  "Fast/Nano IPS": "#1d4ed8", "IPS": "#2563eb", "VA": "#15803d", "TN": "#525252", "Другое": "#737373"
};
const PANEL_PALETTE_DARK = {
  "QD-OLED": "#a78bfa", "OLED": "#c4b5fd", "Mini-LED": "#e5a93c",
  "Fast/Nano IPS": "#60a5fa", "IPS": "#93c5fd", "VA": "#4cc38a", "TN": "#a1a1a6", "Другое": "#85858b"
};
const CMP_COLORS_LIGHT = ["#1d4ed8", "#b45309", "#6d28d9", "#be185d"];
const CMP_COLORS_DARK = ["#60a5fa", "#e5a93c", "#a78bfa", "#f472b6"];

function isDark() { return document.documentElement.dataset.theme === "dark"; }
function getCssVar(name, fallback) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}
function getPanelColor(panel) {
  const pal = isDark() ? PANEL_PALETTE_DARK : PANEL_PALETTE_LIGHT;
  return pal[panel] || pal["Другое"];
}
function getCmpColors() { return isDark() ? CMP_COLORS_DARK : CMP_COLORS_LIGHT; }
function cleanText(s) {
  return String(s ?? "")
    .replace(/[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{FE0E}\u{FE0F}\u{200D}]+/gu, "")
    .replace(/\s{2,}/g, " ")
    .trim();
}
function updateLegendColors() {
  document.querySelectorAll("[data-pcol]").forEach(el => {
    const k = el.dataset.pcol;
    if (k === "PARETO") el.style.background = getCssVar("--pareto", "#dc2626");
    else if (k === "ANCHOR") el.style.background = getCssVar("--green", "#16a34a");
    else el.style.background = getPanelColor(k);
  });
}
function syncThemeFontButtons() {
  const bf = document.getElementById("btnFont");
  const bt = document.getElementById("btnTheme");
  const f = document.documentElement.dataset.font === "inter" ? "inter" : "plex";
  if (bf) bf.innerHTML = f === "inter"
    ? '<span class="font-full">Inter</span><span class="font-short">Inter</span>'
    : '<span class="font-full">IBM Plex</span><span class="font-short">Plex</span>';
  if (bt) bt.innerHTML = isDark() ? ICONS.sun : ICONS.moon;
}

const RADAR_SHORT = ["Матрица", "Частота", "Чёткость", "Отклик", "Яркость/HDR", "Порты", "VRR/Формат", "Бренд"];
const TIER1_BRANDS = new Set([
  "lg","samsung","dell","alienware","asus","rog","msi","gigabyte","aorus",
  "benq","zowie","acer","predator","aoc","philips","hp","omen","lenovo",
  "viewsonic","eizo","nec","apple","sony","iiyama","corsair","cooler master",
  "asrock","proart","pixio"
]);
const CN_BRANDS = new Set([
  "ktc","innocn","xiaomi","redmi","huawei","titan army","koorui","hkc","sanc",
  "thunderobot","machenike","dahua","hikvision","ardor gaming","hisense","tcl",
  "skyworth","unv","dexp","sibolan","qmax","xtreon","revola","onvyx","vega","neo","sunqar","smart tech"
]);
const MY_MONITORS = {
  "24_fhd_60":  { label: '24" Full HD · 60 Гц IPS',         diag: 23.8, w: 1920, h: 1080, hz: 60,  panel: "IPS",           s: [72, 20, 42, 54, 48, 55, 50, 75] },
  "24_fhd_144": { label: '24" Full HD · 144 Гц IPS',        diag: 23.8, w: 1920, h: 1080, hz: 144, panel: "IPS",           s: [72, 58, 42, 86, 55, 65, 76, 75] },
  "27_fhd_144": { label: '27" Full HD · 144 Гц IPS',        diag: 27.0, w: 1920, h: 1080, hz: 144, panel: "IPS",           s: [72, 58, 28, 86, 55, 65, 76, 75] },
  "27_qhd_144": { label: '27" QHD 1440p · 144 Гц IPS',      diag: 27.0, w: 2560, h: 1440, hz: 144, panel: "Fast/Nano IPS", s: [78, 58, 66, 86, 65, 72, 78, 82] },
  "27_4k_60":   { label: '27" 4K UHD · 60 Гц IPS',          diag: 27.0, w: 3840, h: 2160, hz: 60,  panel: "IPS",           s: [72, 20, 96, 54, 65, 80, 50, 82] },
  "32_4k_144":  { label: '32" 4K UHD · 144 Гц IPS',         diag: 31.5, w: 3840, h: 2160, hz: 144, panel: "Fast/Nano IPS", s: [78, 58, 88, 86, 75, 86, 82, 85] },
  "34_uw_144":  { label: '34" Ultrawide · 144 Гц VA',       diag: 34.0, w: 3440, h: 1440, hz: 144, panel: "VA",            s: [64, 58, 72, 72, 62, 72, 90, 80] },
  "15_fhd_60":  { label: 'Ноутбук 15.6" Full HD · 60 Гц',   diag: 15.6, w: 1920, h: 1080, hz: 60,  panel: "IPS",           s: [72, 20, 68, 45, 50, 50, 50, 75] },
};
const GPU_PROFILES = {
  "none":   { title: "Не выбрано", advice: "Выберите видеокарту для рекомендации по разрешению и частоте", apply: null, fit: () => null },
  "igpu":   { title: "Встройка / офис", advice: "Встройка / офис: 24\" Full HD (100–120 Гц) или 27\" QHD (60–120 Гц) для чёткого текста и работы", apply: { res: "QHD 1440p", hzBand: "60-100" }, fit: d => d.hz <= 144 && d.ppi >= 92 },
  "4060":   { title: "RTX 4060 / 3060 Ti", advice: "RTX 4060 / 3060 Ti / RX 7600: 24–25\" Full HD 144–240 Гц или 27\" QHD 144–180 Гц (с DLSS/FSR)", apply: { res: "FHD 1080p", hzBand: "120-180" }, fit: d => d.w <= 2560 && d.hz >= 120 && d.hz <= 240 },
  "5060ti": { title: "RTX 5060 Ti / 4070", advice: "RTX 5060 Ti / RTX 4070 / RX 7800 XT: 27\" QHD 1440p (144–280 Гц, Mini-LED или QD-OLED) либо 34\" Ultrawide 144–180 Гц", apply: { res: "QHD 1440p", hzBand: "ALL" }, fit: d => (d.w === 2560 || d.w === 3440) && d.hz >= 144 && d.hz <= 300 },
  "5070ti": { title: "RTX 5070 Ti / 4070 TiS", advice: "RTX 5070 Ti / 4070 Ti Super / RX 9070 XT: 27–32\" 4K 144–240 Гц (Mini-LED / QD-OLED) или QHD 240–360 Гц", apply: { res: "4K UHD", hzBand: "ALL" }, fit: d => (d.w >= 3440 && d.hz >= 144) || (d.w === 2560 && d.hz >= 240) },
  "5080":   { title: "RTX 5080 / 4090 / 5090", advice: "RTX 5080 / 4090 / 5090: 27–32\" 4K 240 Гц QD-OLED / WOLED или 5K2K Ultrawide, желателен DP 2.1 / HDMI 2.1", apply: { res: "4K UHD", hzBand: "200-300" }, fit: d => d.w >= 3840 && d.hz >= 160 },
  "mac":    { title: "MacBook / USB-C", advice: "MacBook / ноутбук: важны высокий PPI (4K/5K для резкого масштабирования macOS) и USB-C с питанием одним кабелем", apply: { res: "4K UHD", usbc: true }, fit: d => d.usbc && d.ppi >= 110 },
};

function loadLS(k, def) { try { return JSON.parse(localStorage.getItem(k) || "null") ?? def; } catch { return def; } }
function saveLS(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} }
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }
function safeUrl(u) { const s = String(u || "").trim(); return /^https?:\/\//i.test(s) ? s : "#"; }
function csvCell(v) { let s = String(v == null ? "" : v); if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; return `"${s.replace(/"/g, '""')}"`; }
function fmtKzt(v) { return Math.round(v || 0).toLocaleString("ru-RU") + " ₸"; }
function fmtShortKzt(v) { return v >= 1000000 ? (v / 1000000).toFixed(2).replace(/\.?0+$/, "") + "M ₸" : Math.round(v / 1000) + "k ₸"; }
function isCnModel(d) { const bl = (d.b || "").toLowerCase(); return CN_BRANDS.has(bl) || !TIER1_BRANDS.has(bl); }
function buildSearchQ(d) {
  if (d.mpn) return `${d.b} ${d.mpn}`.trim();
  const toks = String(d.n || "").match(/[A-Za-z0-9\-]{4,}/g) || [];
  const code = toks.find(t => /[A-Za-z]/.test(t) && /\d/.test(t) && !/^(?:\d+hz|\d+ms|\d+p|\d+k|1080p|1440p|2160p|hdr\d*)$/i.test(t));
  return code ? `${d.b} ${code}`.trim() : String(d.n || d.b).slice(0, 48).trim();
}
function getKaspiUrl(d) {
  if (d.ku) return safeUrl(d.ku);
  return `https://kaspi.kz/shop/search/?text=${encodeURIComponent(buildSearchQ(d))}`;
}
function getDisplaySpecUrl(d) {
  if (d.du) return safeUrl(d.du);
  return `https://www.google.com/search?q=${encodeURIComponent(`site:displayspecifications.com ${buildSearchQ(d)}`)}`;
}
function buildSpecRows(d) {
  if (Array.isArray(d.sp) && d.sp.length) return d.sp;
  const rows = [
    ["Бренд / модель", `${d.b}${d.mpn ? " · " + d.mpn : ""}`],
    ["Экран / формат", `${d.diag}" · ${d.w}×${d.h} (${d.ppi} PPI)${d.uw ? " · Ultrawide" : ""}`],
    ["Матрица / частота", `${d.plbl} · ${d.hz} Гц`],
    ["Отклик / яркость", `${d.rt != null ? d.rt + " мс" : "—"} · ${d.br ? d.br + " нит" : "—"} · ${d.hdr || "SDR"}`],
    ["Порты", d.c4 || "—"],
    ["VRR / Sync", d.vrr ? "Поддерживается (VRR)" : "Не указано"],
  ];
  if (d.pk) {
    const revS = d.rev > 0 ? `рейтинг ${Number(d.rat).toFixed(1)} (${d.rev} отз.)` : "без отзывов";
    const stLbl = d.st === "DNS-Shop.kz" ? "DNS-Shop.kz" : "Kaspi.kz";
    rows.push([stLbl, `${fmtKzt(d.pk)} · ${revS}`]);
  }
  if (d.pu) rows.push(["Ориентир США (PCPartPicker)", `$${d.pu}`]);
  if (d.psu) rows.push(["Блок питания", cleanText(d.psu)]);
  if (d.ean) rows.push(["EAN / UPC", d.ean]);
  return rows;
}

RAW.forEach(d => {
  d.mpn = d.mpn || ""; d.ean = d.ean || ""; d.psu = d.psu || ""; d.hdr = d.hdr || "SDR";
  d.c4 = d.c4 || "—"; d.rat = d.rat || 0; d.rev = d.rev || 0;
  d.pu = d.pu || null; d.pk = d.pk || null; d.rt = d.rt != null ? d.rt : null; d.br = d.br || null;
  d.usbc = Boolean(d.usbc); d.h21 = Boolean(d.h21); d.dp21 = Boolean(d.dp21); d.uw = Boolean(d.uw); d.vrr = Boolean(d.vrr);
  d.c1 = d.c1 || `${d.diag}" ${d.res} (${d.ppi} PPI)`;
  d.c2 = d.c2 || `${d.plbl} · ${d.hz} Гц`;
  d.c3 = d.c3 || `${d.rt != null ? d.rt + " мс" : "—"} · ${d.br ? d.br + " нит" : (d.hdr !== "SDR" ? d.hdr : "—")}`;
  d.ku = getKaspiUrl(d);
  d.du = getDisplaySpecUrl(d);
});

function screenGeom(diag, w, h) {
  const ar = (w || 1920) / Math.max(1, h || 1080);
  const hIn = (diag || 24) / Math.hypot(ar, 1);
  const wIn = hIn * ar;
  const wCm = wIn * 2.54, hCm = hIn * 2.54;
  const ppi = Math.hypot(w || 1920, h || 1080) / Math.max(10, diag || 24);
  const retinaCm = Math.round(8732 / Math.max(40, ppi));
  return { wCm, hCm, area: wCm * hCm, ppi: Math.round(ppi * 10) / 10, retinaCm };
}
function matchHzBand(hz, band) {
  if (!band || band === "ALL") return true;
  if (band === "60-100") return hz <= 110;
  if (band === "120-180") return hz > 110 && hz <= 190;
  if (band === "200-300") return hz > 190 && hz <= 320;
  if (band === "360+") return hz > 320;
  return true;
}

const savedSetup = loadLS(LS_SETUP, {});
const state = {
  srcFilter: "ALL",
  vizTab: "scatter",
  hmMode: "sz_res",
  preset: "balanced",
  weights: [...PRESETS[0].w],
  seg: "ALL",
  brand: "ALL",
  sz: "ALL",
  panel: "ALL",
  res: "ALL",
  onlyUw: false,
  hzBand: "ALL",
  psu: "ALL",
  minKzt: null,
  maxKzt: null,
  minUsd: null,
  maxUsd: null,
  usbc: false,
  h21: false,
  vrr: false,
  onlyFav: false,
  search: "",
  xAxis: "hz",
  yAxis: "idx",
  sortBy: "idx_desc",
  page: 1,
  pageSize: 40,
  favorites: new Set(loadLS(LS_FAV, []).filter(id => RAW.some(d => d.id === id))),
  compare: loadLS(LS_CMP, []).filter(id => RAW.some(d => d.id === id)).slice(0, 4),
  myMonKey: MY_MONITORS[savedSetup.myMonKey] ? savedSetup.myMonKey : "24_fhd_60",
  viewDist: Number(savedSetup.viewDist) || 65,
  showAnchor: savedSetup.showAnchor !== false,
  gpuKey: GPU_PROFILES[savedSetup.gpuKey] ? savedSetup.gpuKey : "none",
};

function saveSetup() {
  saveLS(LS_SETUP, { myMonKey: state.myMonKey, viewDist: state.viewDist, showAnchor: state.showAnchor, gpuKey: state.gpuKey });
}
function getMyMonComputed() {
  const m = MY_MONITORS[state.myMonKey] || MY_MONITORS["24_fhd_60"];
  const wSum = state.weights.reduce((a,b) => a + b, 0) || 1;
  let sc = 0;
  for (let i = 0; i < 8; i++) sc += (m.s[i] || 0) * state.weights[i];
  const g = screenGeom(m.diag, m.w, m.h);
  return { ...m, idx: Math.round((sc / wSum) * 10) / 10, ppi: g.ppi, wCm: g.wCm, hCm: g.hCm, area: g.area, retinaCm: g.retinaCm };
}

let computed = [];
let filtered = [];
let paretoUsd = [];
let paretoKzt = [];
let plotted = [];
let hoverPt = null;

function getPreset() { return PRESETS.find(p => p.id === state.preset) || null; }
function matchSource(d, sf = state.srcFilter) {
  if (sf === "ALL") return true;
  if (sf === "global_all") return d.src === "global" || d.src === "both";
  if (sf === "kaspi_all") return d.src === "kaspi" || d.src === "both";
  return d.src === sf;
}
function matchPreset(d, pr) {
  if (!pr || !pr.constraints) return true;
  const c = pr.constraints;
  if (c.min_hz != null && (d.hz || 0) < c.min_hz) return false;
  if (c.max_rt != null && (d.rt == null || d.rt > c.max_rt)) return false;
  if (c.panel_in && !c.panel_in.includes(d.panel)) return false;
  if (c.min_ppi != null && (d.ppi || 0) < c.min_ppi) return false;
  if (c.min_w != null && (d.w || 0) < c.min_w) return false;
  if (c.ultrawide != null && Boolean(d.uw) !== Boolean(c.ultrawide)) return false;
  return true;
}
function recompute() {
  const wSum = state.weights.reduce((a,b) => a + b, 0) || 1;
  computed = RAW.map(d => {
    let sc = 0;
    for (let i = 0; i < 8; i++) sc += (d.s[i] || 0) * state.weights[i];
    return { ...d, idx: Math.round((sc / wSum) * 10) / 10, par: false, par_k: false };
  });
}

function renderSourceBar(pr) {
  const counts = { ALL: 0, global_all: 0, kaspi_all: 0, kaspi: 0, both: 0 };
  for (const d of computed) {
    if (!matchPreset(d, pr)) continue;
    counts.ALL++;
    if (d.src === "global" || d.src === "both") counts.global_all++;
    if (d.src === "kaspi" || d.src === "both") counts.kaspi_all++;
    if (d.src === "kaspi") counts.kaspi++;
    if (d.src === "both") counts.both++;
  }
  const pills = [
    ["ALL", "Все источники", ""],
    ["global_all", "Open DB", "sdot-accent"],
    ["kaspi_all", "В наличии в РК", "sdot-green"],
    ["kaspi", "Китай / локальные", "sdot-gold"],
    ["both", "Open DB + Kaspi", "sdot-purple"],
  ];
  const bar = document.getElementById("sourceBar");
  bar.innerHTML = pills.map(([id, lbl, dotCls]) =>
    `<button class="src-btn ${state.srcFilter === id ? "active" : ""}" data-src="${id}" type="button"><span class="sdot ${dotCls}"></span>${lbl}<span class="scnt">${counts[id].toLocaleString("ru-RU")}</span></button>`
  ).join("");
  bar.querySelectorAll("[data-src]").forEach(btn => btn.addEventListener("click", () => {
    state.srcFilter = btn.dataset.src;
    state.page = 1;
    if (state.srcFilter === "kaspi_all" || state.srcFilter === "kaspi") {
      state.minUsd = null; state.maxUsd = null;
      if (state.xAxis === "pu") { state.xAxis = "pk"; document.getElementById("selXAxis").value = "pk"; }
    } else if (state.srcFilter === "global_all") {
      state.minKzt = null; state.maxKzt = null; document.getElementById("fMaxKzt").value = "";
      if (state.xAxis === "pk") { state.xAxis = "pu"; document.getElementById("selXAxis").value = "pu"; }
    }
    applyAll();
  }));
}

function matchCommonFilters(d, pr, omit = {}) {
  if (!matchSource(d) || !matchPreset(d, pr)) return false;
  if (state.seg !== "ALL" && d.seg !== state.seg) return false;
  if (state.brand !== "ALL" && d.b !== state.brand) return false;
  if (!omit.sz && state.sz !== "ALL" && d.sz !== state.sz) return false;
  if (!omit.panel && state.panel !== "ALL" && d.panel !== state.panel) return false;
  if (!omit.res) {
    if (state.onlyUw && !d.uw) return false;
    if (state.res !== "ALL" && d.res !== state.res) return false;
  }
  if (!omit.hzBand && state.hzBand !== "ALL" && !matchHzBand(d.hz, state.hzBand)) return false;
  if (state.psu !== "ALL" && d.psu !== state.psu) return false;
  if (!omit.price) {
    if (state.minKzt && (!d.pk || d.pk < state.minKzt)) return false;
    if (state.maxKzt && (!d.pk || d.pk > state.maxKzt)) return false;
    if (state.minUsd && (!d.pu || d.pu < state.minUsd)) return false;
    if (state.maxUsd && (!d.pu || d.pu > state.maxUsd)) return false;
  }
  if (state.usbc && !d.usbc) return false;
  if (state.h21 && !d.h21) return false;
  if (state.vrr && !d.vrr) return false;
  if (state.onlyFav && !state.favorites.has(d.id)) return false;
  const q = state.search.trim().toLowerCase();
  if (q) {
    const hay = `${d.n} ${d.b} ${d.mpn} ${d.ean} ${d.plbl} ${d.res} ${d.c4} ${d.seg} ${d.psu}`.toLowerCase();
    if (!hay.includes(q)) return false;
  }
  return true;
}

function renderActiveChips() {
  const chips = [];
  if (state.onlyUw) chips.push(["uw", "Формат: Ultrawide (21:9 / 32:9)"]);
  if (state.hzBand !== "ALL") chips.push(["hzBand", `Частота: ${state.hzBand} Гц`]);
  if (state.minKzt || state.maxKzt) {
    const lbl = state.minKzt && state.maxKzt ? `Бюджет: ${fmtShortKzt(state.minKzt)} – ${fmtShortKzt(state.maxKzt)}`
      : (state.minKzt ? `От ${fmtShortKzt(state.minKzt)}` : `До ${fmtShortKzt(state.maxKzt)}`);
    chips.push(["kzt", lbl]);
  }
  if (state.minUsd || state.maxUsd) {
    const lbl = state.minUsd && state.maxUsd ? `Цена: $${state.minUsd} – $${state.maxUsd}` : (state.minUsd ? `От $${state.minUsd}` : `До $${state.maxUsd}`);
    chips.push(["usd", lbl]);
  }
  if (state.gpuKey !== "none") chips.push(["gpu", `Сетап: ${GPU_PROFILES[state.gpuKey].title}`]);

  const el = document.getElementById("activeChips");
  el.classList.toggle("visible", chips.length > 0);
  el.innerHTML = `<span style="font-size:12px;color:var(--muted);font-weight:500;">Активно:</span>` + chips.map(([k, l]) =>
    `<span class="fchip">${esc(l)}<button data-rmchip="${esc(k)}" type="button" aria-label="Убрать фильтр">${ICONS.x}</button></span>`
  ).join("");
  el.querySelectorAll("[data-rmchip]").forEach(b => b.addEventListener("click", () => {
    const k = b.dataset.rmchip;
    if (k === "uw") state.onlyUw = false;
    if (k === "hzBand") state.hzBand = "ALL";
    if (k === "kzt") { state.minKzt = null; state.maxKzt = null; document.getElementById("fMaxKzt").value = ""; }
    if (k === "usd") { state.minUsd = null; state.maxUsd = null; }
    if (k === "gpu") { state.gpuKey = "none"; document.getElementById("selGpu").value = "none"; saveSetup(); }
    state.page = 1;
    applyAll();
  }));
}

function countSecondaryFilters() {
  let n = 0;
  if (state.brand !== "ALL") n++;
  if (state.sz !== "ALL") n++;
  if (state.panel !== "ALL") n++;
  if (state.res !== "ALL") n++;
  if (state.psu !== "ALL") n++;
  if (state.maxKzt) n++;
  if (state.usbc) n++;
  if (state.h21) n++;
  if (state.vrr) n++;
  if (state.onlyFav) n++;
  return n;
}

function applyAll() {
  recompute();
  const pr = getPreset();
  renderSourceBar(pr);

  const banner = document.getElementById("constraintBanner");
  if (pr && pr.constraints) {
    banner.style.display = "flex";
    banner.innerHTML = `<span style="display:inline-flex;align-items:center;gap:8px;">${ICONS.lock}<span><strong>Фильтр пресета «${esc(cleanText(pr.label))}»:</strong> ${esc(pr.constraint_note || "")}</span></span>
      <button class="btn-sm" id="btnClearPreset" type="button">Снять фильтр</button>`;
    document.getElementById("btnClearPreset").addEventListener("click", () => selectPreset("balanced"));
  } else {
    banner.style.display = "none";
  }

  const segCounts = {};
  let totalForView = 0;
  for (const d of computed) {
    if (!matchSource(d) || !matchPreset(d, pr)) continue;
    totalForView++;
    segCounts[d.seg] = (segCounts[d.seg] || 0) + 1;
  }
  if (state.seg !== "ALL" && !(segCounts[state.seg] > 0)) state.seg = "ALL";
  const segList = ["ALL", ...Object.keys(segCounts).sort((a,b) => segCounts[b] - segCounts[a])];
  const sBar = document.getElementById("segBar");
  sBar.innerHTML = segList.map(sg => {
    const lbl = sg === "ALL" ? "Все сегменты" : cleanText(sg);
    const cnt = sg === "ALL" ? totalForView : segCounts[sg];
    return `<button class="seg-tab ${state.seg === sg ? "active" : ""}" data-seg="${esc(sg)}" type="button">${esc(lbl)}<span class="cnt">${cnt}</span></button>`;
  }).join("");
  sBar.querySelectorAll("[data-seg]").forEach(btn => btn.addEventListener("click", () => { state.seg = btn.dataset.seg; state.page = 1; applyAll(); }));

  filtered = computed.filter(d => matchCommonFilters(d, pr));

  const pricedU = [...filtered].filter(d => d.pu).sort((a,b) => a.pu - b.pu || b.idx - a.idx);
  paretoUsd = []; let mxU = -1;
  for (const d of pricedU) if (d.idx > mxU) { d.par = true; paretoUsd.push(d); mxU = d.idx; }

  const pricedK = [...filtered].filter(d => d.pk).sort((a,b) => a.pk - b.pk || b.idx - a.idx);
  paretoKzt = []; let mxK = -1;
  for (const d of pricedK) if (d.idx > mxK) { d.par_k = true; paretoKzt.push(d); mxK = d.idx; }

  document.getElementById("favCnt").textContent = state.favorites.size;
  document.getElementById("tblCount").textContent = filtered.length.toLocaleString("ru-RU");
  const fCnt = countSecondaryFilters();
  const fCntEl = document.getElementById("filterActiveCnt");
  const fTglBtn = document.getElementById("btnToggleFilters");
  if (fCntEl) { fCntEl.textContent = String(fCnt); fCntEl.hidden = fCnt === 0; }
  if (fTglBtn) fTglBtn.classList.toggle("accent-active", fCnt > 0 || document.getElementById("filtersRow").classList.contains("filters-open"));
  renderActiveChips();
  renderPicks();
  renderActiveViz(pr);
  renderTable();
  renderCompareTray();
}

function renderActiveViz(pr = getPreset()) {
  const ax = document.getElementById("axisControls");
  if (state.vizTab === "scatter") ax.style.removeProperty("display");
  else ax.style.display = "none";
  if (state.vizTab === "scatter") renderChart();
  else if (state.vizTab === "heatmap") renderHeatmap(pr);
  else if (state.vizTab === "ladder") renderLadder(pr);
  else if (state.vizTab === "scale") renderScaleStudio();
}

function pickKnee(list, priceKey) {
  if (!list.length) return null;
  if (list.length === 1) return list[0];
  const lps = list.map(d => Math.log10(d[priceKey])), idxs = list.map(d => d.idx);
  const minLP = Math.min(...lps), maxLP = Math.max(...lps), minI = Math.min(...idxs), maxI = Math.max(...idxs);
  let best = list[0], bestK = -999;
  list.forEach((d, i) => {
    const np = maxLP > minLP ? (lps[i] - minLP) / (maxLP - minLP) : 0;
    const ni = maxI > minI ? (idxs[i] - minI) / (maxI - minI) : 1;
    const k = ni - 0.72 * np;
    if (k > bestK) { bestK = k; best = d; }
  });
  return best;
}

function srcText(d) {
  if (d.src === "both") return d.st === "DNS-Shop.kz" ? "Open DB + DNS" : "Open DB + Kaspi";
  if (d.src === "kaspi") return d.st === "DNS-Shop.kz" ? "DNS-Shop" : "Kaspi";
  return "Open DB";
}
function srcBadge(d) {
  if (d.src === "both") return d.st === "DNS-Shop.kz"
    ? '<span class="tag tag-both"><span class="sdot sdot-green"></span>Open DB + DNS</span>'
    : '<span class="tag tag-both"><span class="sdot sdot-green"></span>Open DB + Kaspi</span>';
  if (d.src === "kaspi") return d.st === "DNS-Shop.kz"
    ? '<span class="tag tag-dns"><span class="sdot sdot-dns"></span>DNS-Shop</span>'
    : '<span class="tag tag-kasp"><span class="sdot sdot-gold"></span>Kaspi</span>';
  return '<span class="tag tag-glob"><span class="sdot sdot-accent"></span>Open DB</span>';
}

function renderPicks() {
  const bestOverall = [...filtered].sort((a,b) => b.idx - a.idx || (a.pk || 9e8) - (b.pk || 9e8))[0];
  const bestFast = [...filtered].sort((a,b) => b.hz - a.hz || b.idx - a.idx)[0];
  const useKztSweet = paretoKzt.length > 0 && (state.srcFilter !== "global_all" || state.xAxis === "pk");
  const sweet = useKztSweet ? pickKnee(paretoKzt, "pk") : pickKnee(paretoUsd, "pu");
  const sweetLbl = useKztSweet ? "Баланс цены (Парето ₸)" : "Баланс цены (Парето $)";

  function priceTxt(d) {
    if (d.pk) return fmtKzt(d.pk);
    if (d.pu) return "$" + d.pu.toLocaleString("en-US");
    return esc(d.c2);
  }
  function card(cls, dotCls, lbl, d, empty) {
    if (!d) return `<div class="pick-card static"><div class="pick-tag ${cls}"><span class="sdot ${dotCls}"></span>${lbl}</div><div class="pick-specs">${empty}</div></div>`;
    return `<div class="pick-card" data-open="${esc(d.id)}" tabindex="0" role="button">
      <div class="pick-tag ${cls}"><span class="sdot ${dotCls}"></span>${lbl}</div>
      <div class="pick-title" title="${esc(d.n)}">${esc(d.n)}</div>
      <div class="pick-meta">
        <span class="pick-price">${priceTxt(d)}</span>
        <span class="pick-score">${d.idx.toFixed(1)} / 100</span>
      </div>
      <div class="pick-specs">${esc(d.c1)} · ${esc(d.c2)} · ${esc(srcText(d))}</div>
    </div>`;
  }

  const gCnt = filtered.filter(d => d.src === "global").length;
  const bCnt = filtered.filter(d => d.src === "both").length;
  const kCnt = filtered.filter(d => d.src === "kaspi").length;
  const g = document.getElementById("picksGrid");
  g.innerHTML =
    card("blue", "sdot-accent", "Лидер индекса", bestOverall, "Нет моделей") +
    card("gold", "sdot-gold", sweetLbl, sweet, "Нет моделей с ценой") +
    card("purple", "sdot-purple", "Макс. частота (Гц)", bestFast, "Нет моделей") +
    `<div class="pick-card static">
      <div class="pick-tag muted"><span class="sdot"></span>Состав выборки</div>
      <div class="pick-meta">
        <div class="pick-price">${filtered.length.toLocaleString("ru-RU")} <span style="font-family:var(--font-sans);font-size:12px;color:var(--muted);font-weight:400;">моделей</span></div>
        <div class="pick-score green">РК: ${bCnt + kCnt}</div>
      </div>
      <div class="pick-specs mono">Open DB: ${gCnt} · Совпали: ${bCnt} · Лок.: ${kCnt}</div>
      <div class="pick-specs mono">Парето ₸: ${paretoKzt.length} · Парето $: ${paretoUsd.length}</div>
    </div>`;
  g.querySelectorAll("[data-open]").forEach(el => {
    el.addEventListener("click", () => openInspector(el.dataset.open));
    el.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openInspector(el.dataset.open); } });
  });
}

function axisVal(d, ax) {
  if (ax === "idx") return d.idx;
  if (ax === "hz") return d.hz || 60;
  if (ax === "diag") return d.diag || 27;
  if (ax === "ppi") return d.ppi || 90;
  if (ax === "br") return d.br || 0;
  if (ax === "pu") return d.pu || 0;
  if (ax === "pk") return d.pk || 0;
  return d.idx;
}

function renderChart() {
  const cv = document.getElementById("scatterCanvas");
  const r = cv.getBoundingClientRect();
  if (!r.width || !r.height) return;
  const dpr = window.devicePixelRatio || 1;
  cv.width = Math.round(r.width * dpr);
  cv.height = Math.round(r.height * dpr);
  const ctx = cv.getContext("2d");
  ctx.scale(dpr, dpr);
  const W = r.width, H = r.height;
  const narrow = W < 520;
  const pad = narrow ? { l: 44, r: 12, t: 18, b: 32 } : { l: 58, r: 24, t: 20, b: 36 };
  const plotW = W - pad.l - pad.r, plotH = H - pad.t - pad.b;
  ctx.clearRect(0, 0, W, H);

  const cGrid = getCssVar("--chart-grid", "rgba(23,23,23,0.08)");
  const cAxis = getCssVar("--chart-axis", "#737373");
  const cCard = getCssVar("--card", "#ffffff");
  const cLabelBg = getCssVar("--chart-label-bg", "rgba(255,255,255,0.94)");
  const cLabelFg = getCssVar("--chart-label-fg", "#171717");
  const cPareto = getCssVar("--pareto", "#dc2626");
  const cGreen = getCssVar("--green", "#16a34a");
  const cGreenInk = getCssVar("--green-ink", "#15803d");
  const fMono = getCssVar("--font-mono", "ui-monospace, monospace");
  const fSans = getCssVar("--font-sans", "sans-serif");

  const src = filtered.filter(d => {
    if (state.xAxis === "pu" && !d.pu) return false;
    if (state.xAxis === "pk" && !d.pk) return false;
    if (state.yAxis === "br" && !d.br) return false;
    return true;
  });

  const activePareto = (state.xAxis === "pk" ? paretoKzt : (state.xAxis === "pu" ? paretoUsd : [])).filter(d => state.yAxis !== "br" || d.br);
  const pLeg = document.getElementById("paretoLegend");
  if (activePareto.length > 1) {
    pLeg.style.display = "inline-flex";
    pLeg.style.alignItems = "center";
    document.getElementById("paretoLegendTxt").textContent = state.xAxis === "pk" ? "Линия Парето (₸ Kaspi)" : "Линия Парето ($ USD)";
  } else {
    pLeg.style.display = "none";
  }

  if (!src.length) {
    ctx.fillStyle = cAxis;
    ctx.font = `500 13px ${fSans}`;
    ctx.textAlign = "center";
    ctx.fillText("Нет моделей с заполненными значениями для выбранных осей — смените ось X или источник", W / 2, H / 2);
    plotted = [];
    return;
  }

  const xs = src.map(d => axisVal(d, state.xAxis));
  const ys = src.map(d => axisVal(d, state.yAxis));
  const useLogX = state.xAxis === "pu" || state.xAxis === "pk";
  let minX = Math.min(...xs), maxX = Math.max(...xs);
  let minY = Math.min(...ys), maxY = Math.max(...ys);
  if (useLogX) { minX = Math.max(state.xAxis === "pk" ? 15000 : 50, minX * 0.88); maxX = Math.max(minX * 1.15, maxX * 1.12); }
  else { const sx = Math.max(5, maxX - minX); minX = Math.max(0, minX - sx * 0.06); maxX = maxX + sx * 0.06; }
  const sy = Math.max(5, maxY - minY);
  minY = Math.max(0, minY - sy * 0.08);
  maxY = Math.min(state.yAxis === "idx" ? 102 : 1e9, maxY + sy * 0.08);

  const xS = v => useLogX
    ? pad.l + ((Math.log10(v) - Math.log10(minX)) / Math.max(0.01, Math.log10(maxX) - Math.log10(minX))) * plotW
    : pad.l + ((v - minX) / Math.max(0.01, maxX - minX)) * plotW;
  const yS = v => pad.t + plotH - ((v - minY) / Math.max(0.01, maxY - minY)) * plotH;

  ctx.strokeStyle = cGrid;
  ctx.lineWidth = 1;
  ctx.fillStyle = cAxis;
  ctx.font = `400 ${narrow ? 10.5 : 11.5}px ${fMono}`;
  ctx.textAlign = "right";
  const yTicks = narrow ? 4 : 5;
  for (let i = 0; i <= yTicks; i++) {
    const v = minY + (maxY - minY) * (i / yTicks), py = yS(v);
    ctx.beginPath(); ctx.moveTo(pad.l, py); ctx.lineTo(W - pad.r, py); ctx.stroke();
    ctx.fillText(Math.round(v), pad.l - 6, py + 4);
  }
  ctx.textAlign = "center";
  const xTicks = narrow ? 3 : 5;
  for (let i = 0; i <= xTicks; i++) {
    const v = useLogX ? minX * Math.pow(maxX / minX, i / xTicks) : minX + (maxX - minX) * (i / xTicks);
    const px = xS(v);
    ctx.beginPath(); ctx.moveTo(px, pad.t); ctx.lineTo(px, H - pad.b); ctx.stroke();
    let xLbl = Math.round(v).toString();
    if (state.xAxis === "pu") xLbl = "$" + Math.round(v);
    else if (state.xAxis === "pk") xLbl = v >= 1000000 ? (v/1000000).toFixed(1) + "M ₸" : Math.round(v/1000) + "k ₸";
    else if (state.xAxis === "diag") xLbl = v.toFixed(0) + '"';
    ctx.fillText(xLbl, px, H - pad.b + 17);
  }

  plotted = [];
  const dark = isDark();
  for (const d of src) {
    const px = xS(axisVal(d, state.xAxis)), py = yS(axisVal(d, state.yAxis));
    const col = getPanelColor(d.panel);
    const isParPt = (state.xAxis === "pk" && d.par_k) || (state.xAxis === "pu" && d.par);
    plotted.push({ x: px, y: py, d });
    ctx.beginPath();
    ctx.arc(px, py, isParPt ? 5.2 : 3.4, 0, Math.PI * 2);
    ctx.fillStyle = isParPt ? col : (col + (dark ? "99" : "77"));
    ctx.fill();
    if (isParPt) { ctx.strokeStyle = cCard; ctx.lineWidth = 1.5; ctx.stroke(); }
  }

  if (activePareto.length > 1) {
    ctx.save();
    if (state.yAxis !== "idx") ctx.setLineDash([5, 4]);
    ctx.beginPath();
    activePareto.forEach((d, i) => {
      const px = xS(axisVal(d, state.xAxis)), py = yS(axisVal(d, state.yAxis));
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    });
    ctx.strokeStyle = cPareto;
    ctx.globalAlpha = state.yAxis === "idx" ? 0.92 : 0.6;
    ctx.lineWidth = state.yAxis === "idx" ? 2 : 1.5;
    ctx.stroke();
    ctx.restore();
  }

  const myLeg = document.getElementById("myAnchorLegend");
  let drewMyAnchor = false;
  if (state.showAnchor && state.yAxis !== "br") {
    const my = getMyMonComputed();
    const myYVal = state.yAxis === "idx" ? my.idx : (state.yAxis === "hz" ? my.hz : my.ppi);
    if (myYVal >= minY && myYVal <= maxY) {
      const py = yS(myYVal);
      if (state.xAxis === "pk" || state.xAxis === "pu") {
        drewMyAnchor = true;
        ctx.save();
        ctx.setLineDash([6, 4]);
        ctx.strokeStyle = cGreen;
        ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.moveTo(pad.l, py); ctx.lineTo(W - pad.r, py); ctx.stroke();
        ctx.setLineDash([]);
        const lbl = narrow ? `Мой: ${myYVal}` : `Ваш монитор (${my.label}: ${myYVal})`;
        ctx.font = `500 ${narrow ? 10.5 : 11.5}px ${fSans}`;
        const tw = ctx.measureText(lbl).width;
        const bx = Math.min(Math.max(pad.l + 4, pad.l + 8), Math.max(pad.l + 4, W - pad.r - tw - 10)), by = Math.max(pad.t + 4, py - 22);
        ctx.fillStyle = cLabelBg;
        ctx.fillRect(bx - 4, by, tw + 10, 18);
        ctx.fillStyle = cGreenInk;
        ctx.textAlign = "left";
        ctx.fillText(lbl, bx + 1, by + 13);
        ctx.restore();
      } else {
        const myXVal = state.xAxis === "hz" ? my.hz : (state.xAxis === "diag" ? my.diag : my.ppi);
        if (myXVal >= minX && myXVal <= maxX) {
          drewMyAnchor = true;
          const px = xS(myXVal);
          ctx.save();
          ctx.beginPath(); ctx.arc(px, py, 6.5, 0, Math.PI * 2);
          ctx.fillStyle = cGreen; ctx.fill();
          ctx.strokeStyle = cCard; ctx.lineWidth = 2; ctx.stroke();
          const lbl = `Мой (${myYVal})`;
          ctx.font = `500 ${narrow ? 10.5 : 11.5}px ${fSans}`;
          const tw = ctx.measureText(lbl).width;
          const alignRight = px > W - 140;
          const lx = Math.min(Math.max(pad.l + 4, alignRight ? px - 12 - tw : px + 10), Math.max(pad.l + 4, W - pad.r - tw - 4));
          ctx.fillStyle = cLabelBg;
          ctx.fillRect(lx - 3, py - 9, tw + 6, 18);
          ctx.fillStyle = cLabelFg;
          ctx.textAlign = "left";
          ctx.fillText(lbl, lx, py + 4);
          ctx.restore();
        }
      }
    }
  }
  myLeg.style.display = drewMyAnchor ? "inline-flex" : "none";
  if (drewMyAnchor) myLeg.style.alignItems = "center";
}

function heatmapResBucket(d) {
  if (d.uw) return "Ultrawide";
  if (d.res === "FHD 1080p") return "FHD 1080p";
  if (d.res === "QHD 1440p") return "QHD 1440p";
  if (d.res === "4K UHD") return "4K UHD";
  if (d.res === "5K / 6K+" || d.w >= 5120) return "5K / 6K+";
  return "FHD 1080p";
}

function renderHeatmap(pr) {
  const box = document.getElementById("heatmapBox");
  const isSzRes = state.hmMode === "sz_res";
  document.getElementById("btnHmSizeRes").classList.toggle("active", isSzRes);
  document.getElementById("btnHmPanelHz").classList.toggle("active", !isSzRes);

  const base = computed.filter(d => matchCommonFilters(d, pr, isSzRes ? { sz: true, res: true } : { panel: true, hzBand: true }));
  const rows = isSzRes ? ['≤22"', '24–25"', '27–29"', '31–32"', '34"+'] : ["QD-OLED", "OLED", "Mini-LED", "Fast/Nano IPS", "IPS", "VA", "TN", "Другое"];
  const cols = isSzRes ? ["FHD 1080p", "QHD 1440p", "Ultrawide", "4K UHD", "5K / 6K+"] : ["60-100", "120-180", "200-300", "360+"];
  const colLabels = isSzRes ? ["Full HD (1080p)", "QHD 1440p", "Ultrawide", "4K UHD", "5K / 6K+"] : ["60–100 Гц", "120–180 Гц", "200–300 Гц", "360+ Гц"];
  const preferKzt = state.srcFilter !== "global_all";
  const dark = isDark();

  const grid = {};
  for (const d of base) {
    const rk = isSzRes ? d.sz : d.panel;
    let ck = null;
    if (isSzRes) ck = heatmapResBucket(d);
    else ck = d.hz <= 110 ? "60-100" : (d.hz <= 190 ? "120-180" : (d.hz <= 320 ? "200-300" : "360+"));
    const k = rk + "||" + ck;
    if (!grid[k]) grid[k] = { cnt: 0, minKzt: Infinity, minUsd: Infinity, maxIdx: 0, sumIdx: 0 };
    const g = grid[k];
    g.cnt++;
    g.sumIdx += d.idx;
    if (d.idx > g.maxIdx) g.maxIdx = d.idx;
    if (d.pk && d.pk < g.minKzt) g.minKzt = d.pk;
    if (d.pu && d.pu < g.minUsd) g.minUsd = d.pu;
  }

  let html = `<table class="hm-tbl"><thead><tr><th class="hm-row-lbl">${isSzRes ? "Диагональ / разр." : "Матрица / Гц"}</th>${colLabels.map(c => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>`;
  for (const r of rows) {
    html += `<tr><th class="hm-row-lbl">${esc(r)}</th>`;
    for (const c of cols) {
      const g = grid[r + "||" + c];
      const isAct = isSzRes
        ? (state.sz === r && (c === "Ultrawide" ? state.onlyUw : (!state.onlyUw && state.res === c)))
        : (state.panel === r && state.hzBand === c);
      if (!g) {
        html += `<td class="hm-cell empty">—</td>`;
      } else {
        const avg = g.sumIdx / g.cnt;
        const norm = Math.max(0, Math.min(1, (avg - 42) / 48));
        let bg;
        if (norm > 0.72) {
          const a = (dark ? 0.16 + (norm - 0.72) * 0.60 : 0.08 + (norm - 0.72) * 0.42).toFixed(2);
          bg = dark ? `rgba(167,139,250,${a})` : `rgba(109,40,217,${a})`;
        } else {
          const a = (dark ? 0.06 + norm * 0.28 : 0.04 + norm * 0.20).toFixed(2);
          bg = dark ? `rgba(96,165,250,${a})` : `rgba(29,78,216,${a})`;
        }
        const priceStr = (preferKzt && g.minKzt < Infinity)
          ? `от ${fmtShortKzt(g.minKzt)}`
          : (g.minUsd < Infinity ? `от $${g.minUsd}` : (g.minKzt < Infinity ? `от ${fmtShortKzt(g.minKzt)}` : `макс ${g.maxIdx.toFixed(0)}`));
        html += `<td class="hm-cell ${isAct ? "active" : ""}" style="background:${bg};" data-hmr="${esc(r)}" data-hmc="${esc(c)}">
          <div class="hm-price">${esc(priceStr)}</div>
          <div class="hm-meta">${g.cnt} мод. · до ${g.maxIdx.toFixed(1)}</div>
        </td>`;
      }
    }
    html += "</tr>";
  }
  html += "</tbody></table>";
  box.innerHTML = html;

  box.querySelectorAll("[data-hmr]").forEach(td => td.addEventListener("click", () => {
    const r = td.dataset.hmr, c = td.dataset.hmc;
    if (isSzRes) {
      const same = state.sz === r && (c === "Ultrawide" ? state.onlyUw : (!state.onlyUw && state.res === c));
      state.sz = same ? "ALL" : r;
      if (same) { state.res = "ALL"; state.onlyUw = false; }
      else if (c === "Ultrawide") { state.res = "ALL"; state.onlyUw = true; }
      else { state.res = c; state.onlyUw = false; }
      document.getElementById("selSize").value = state.sz;
      document.getElementById("selRes").value = state.res;
    } else {
      const same = state.panel === r && state.hzBand === c;
      state.panel = same ? "ALL" : r;
      state.hzBand = same ? "ALL" : c;
      document.getElementById("selPanel").value = state.panel;
    }
    state.page = 1;
    applyAll();
  }));
}

function renderLadder(pr) {
  const base = computed.filter(d => matchCommonFilters(d, pr, { price: true }));
  const hasKzt = base.some(d => d.pk) && state.srcFilter !== "global_all";
  const tiers = hasKzt ? [
    { min: 0, max: 54999, lbl: "До 55k ₸" },
    { min: 55000, max: 94999, lbl: "55–95k ₸" },
    { min: 95000, max: 159999, lbl: "95–160k ₸" },
    { min: 160000, max: 244999, lbl: "160–245k ₸" },
    { min: 245000, max: 399999, lbl: "245–400k ₸" },
    { min: 400000, max: 649999, lbl: "400–650k ₸" },
    { min: 650000, max: 99999999, lbl: "650k+ ₸" },
  ] : [
    { min: 0, max: 179, lbl: "До $180" },
    { min: 180, max: 299, lbl: "$180–300" },
    { min: 300, max: 499, lbl: "$300–500" },
    { min: 500, max: 799, lbl: "$500–800" },
    { min: 800, max: 1199, lbl: "$800–1200" },
    { min: 1200, max: 999999, lbl: "$1200+" },
  ];
  document.getElementById("ladderTitle").textContent = hasKzt
    ? "Лестница апгрейда (Kaspi ₸): за что вы доплачиваете на каждом шаге"
    : "Лестница апгрейда (ориентир $ USD): технологические пороги мировой базы";

  let prevIdx = null, prevPanels = new Set();
  const cards = [];
  for (const t of tiers) {
    const items = base.filter(d => {
      const p = hasKzt ? d.pk : d.pu;
      return p && p >= t.min && p <= t.max;
    }).sort((a,b) => b.idx - a.idx || ((hasKzt ? a.pk : a.pu) - (hasKzt ? b.pk : b.pu)));
    if (!items.length) continue;
    const champ = items[0];
    const hasOled = items.some(d => d.panel === "QD-OLED" || d.panel === "OLED");
    const hasMini = items.some(d => d.panel === "Mini-LED");
    const has4k = items.some(d => d.w >= 3840);
    const hasQhd = items.some(d => d.w >= 2560);
    const maxHz = Math.max(...items.map(d => d.hz));

    const newTechs = [];
    if (hasOled && !prevPanels.has("OLED")) { newTechs.push("Вход в OLED"); prevPanels.add("OLED"); }
    if (hasMini && !prevPanels.has("Mini-LED")) { newTechs.push("Вход в Mini-LED"); prevPanels.add("Mini-LED"); }
    if (has4k && !prevPanels.has("4K")) { newTechs.push("Вход в 4K"); prevPanels.add("4K"); }
    if (hasQhd && !prevPanels.has("QHD")) { newTechs.push("Вход в QHD"); prevPanels.add("QHD"); }
    const isLeap = newTechs.some(x => x.includes("OLED") || x.includes("Mini-LED"));
    const dIdx = prevIdx !== null ? (champ.idx - prevIdx) : null;
    prevIdx = Math.max(prevIdx || 0, champ.idx);

    const isActiveTier = hasKzt
      ? (state.minKzt === (t.min || null) && state.maxKzt === (t.max < 9e7 ? t.max : null))
      : (state.minUsd === (t.min || null) && state.maxUsd === (t.max < 9e5 ? t.max : null));

    const deltaHtml = dIdx === null
      ? `<span class="mono" style="color:var(--muted);font-size:12px;">база</span>`
      : (dIdx > 0
        ? `<span class="rung-delta">+${dIdx.toFixed(1)} балла</span>`
        : `<span class="mono" style="color:var(--muted);font-size:12px;">${dIdx.toFixed(1)} б.</span>`);

    const pStr = hasKzt ? fmtKzt(champ.pk) : "$" + champ.pu;
    cards.push(`<div class="rung-card ${isLeap ? "leap" : ""} ${isActiveTier ? "tier-active" : ""}">
      <div class="rung-range">
        <span>${esc(t.lbl)}</span>
        <span class="tag" style="background:var(--card);border-color:var(--border);color:var(--muted);font-family:var(--font-mono);">${items.length} мод.</span>
      </div>
      ${newTechs.length ? `<div style="display:flex;gap:4px;flex-wrap:wrap;">${newTechs.map(x => `<span class="tag ${x.includes("OLED") || x.includes("Mini-LED") ? "tag-oled" : "tag-ips"}">${x}</span>`).join("")}</div>` : ""}
      <div class="rung-bar-bg"><div class="rung-bar-fill" style="width:${Math.min(100, champ.idx)}%;"></div></div>
      <div style="display:flex;justify-content:space-between;align-items:baseline;font-size:12px;">
        <span class="mono" style="font-weight:500;">Индекс ${champ.idx.toFixed(1)}</span>
        ${deltaHtml}
      </div>
      <div class="rung-champ" data-open="${esc(champ.id)}" title="${esc(champ.n)}">${esc(champ.n)}</div>
      <div class="rung-techs">${pStr} · ${esc(champ.c1)} · до ${maxHz} Гц</div>
      <button class="btn-sm" style="margin-top:auto;justify-content:center;" type="button" data-tiermin="${t.min}" data-tiermax="${t.max}" data-iskzt="${hasKzt ? 1 : 0}">
        ${isActiveTier ? "Показан диапазон" : "Показать диапазон"}
      </button>
    </div>`);
  }
  const box = document.getElementById("ladderBox");
  box.innerHTML = cards.join("") || `<div style="color:var(--muted);font-size:12.5px;padding:12px;">Нет моделей с ценами для построения лестницы — выберите другой источник или снимите часть фильтров</div>`;
  box.querySelectorAll("[data-open]").forEach(el => el.addEventListener("click", () => openInspector(el.dataset.open)));
  box.querySelectorAll("[data-tiermin]").forEach(btn => btn.addEventListener("click", () => {
    const mn = Number(btn.dataset.tiermin) || null;
    const rawMx = Number(btn.dataset.tiermax);
    const isK = btn.dataset.iskzt === "1";
    const mx = rawMx < (isK ? 9e7 : 9e5) ? rawMx : null;
    if (isK) {
      const same = state.minKzt === mn && state.maxKzt === mx;
      state.minUsd = null; state.maxUsd = null;
      state.minKzt = same ? null : mn;
      state.maxKzt = same ? null : mx;
      document.getElementById("fMaxKzt").value = state.maxKzt || "";
    } else {
      const same = state.minUsd === mn && state.maxUsd === mx;
      state.minKzt = null; state.maxKzt = null;
      document.getElementById("fMaxKzt").value = "";
      state.minUsd = same ? null : mn;
      state.maxUsd = same ? null : mx;
    }
    state.page = 1;
    applyAll();
  }));
}

function buildScaleSVG(items, myMon, widthPx = 680, heightPx = 240) {
  const cmpColors = getCmpColors();
  const cGreen = getCssVar("--green", "#16a34a");
  const cAxis = getCssVar("--chart-axis", "#737373");
  const cGrid = getCssVar("--chart-grid", "rgba(23,23,23,0.12)");
  const cText = getCssVar("--text", "#171717");
  const fMono = getCssVar("--font-mono", "ui-monospace, monospace");
  const fSans = getCssVar("--font-sans", "sans-serif");

  const all = [];
  if (myMon) all.push({ label: `Мой (${myMon.diag}")`, wCm: myMon.wCm, hCm: myMon.hCm, col: cGreen, mine: true });
  items.forEach((d, idx) => {
    const g = screenGeom(d.diag, d.w, d.h);
    const bShort = String(d.b || "").slice(0, widthPx < 560 ? 10 : 12);
    all.push({ label: `${d.diag}" ${bShort}`, wCm: g.wCm, hCm: g.hCm, col: cmpColors[idx % cmpColors.length], mine: false });
  });

  // 2-column stacked callout strip above the silhouettes guarantees zero overlap even for identical diagonals
  const cols = all.length > 1 ? 2 : 1;
  const rows = Math.ceil(all.length / cols);
  const rowH = 19;
  const stripH = rows * rowH + 14;
  const totalH = Math.max(heightPx, stripH + 150 + 36);
  const padL = 20, padR = 20, padB = 34;
  const plotTop = stripH + 6;
  const maxW = Math.max(60, ...all.map(x => x.wCm));
  const maxH = Math.max(35, ...all.map(x => x.hCm));
  const scale = Math.min((widthPx - padL - padR) / maxW, (totalH - plotTop - padB) / maxH);
  const baseY = totalH - padB;

  const colW = (widthPx - padL - padR) / cols;
  let legend = "";
  all.forEach((s, i) => {
    const colIdx = i % cols;
    const rowIdx = Math.floor(i / cols);
    const lx = padL + colIdx * colW;
    const ly = 14 + rowIdx * rowH;
    const dimTxt = `${s.wCm.toFixed(0)}×${s.hCm.toFixed(0)} см`;
    const swatch = s.mine
      ? `<line x1="${lx.toFixed(1)}" y1="${(ly - 4).toFixed(1)}" x2="${(lx + 14).toFixed(1)}" y2="${(ly - 4).toFixed(1)}" stroke="${s.col}" stroke-width="2.2" stroke-dasharray="4,2.5" />`
      : `<rect x="${lx.toFixed(1)}" y="${(ly - 8).toFixed(1)}" width="12" height="8" rx="2" fill="${s.col}" fill-opacity="0.22" stroke="${s.col}" stroke-width="1.6" />`;
    legend += `${swatch}<text x="${(lx + 18).toFixed(1)}" y="${ly.toFixed(1)}" fill="${cText}" font-size="${widthPx < 560 ? 10.5 : 11.5}" font-weight="500" font-family="${esc(fSans)}">${esc(s.label)} <tspan fill="${cAxis}" font-family="${esc(fMono)}">${dimTxt}</tspan></text>`;
  });

  // Separator line below legend strip
  legend += `<line x1="${padL}" y1="${(stripH - 2).toFixed(1)}" x2="${(widthPx - padR)}" y2="${(stripH - 2).toFixed(1)}" stroke="${cGrid}" stroke-width="1" />`;

  // Draw largest area first so smaller silhouettes remain clearly visible on top
  const sorted = [...all].sort((a,b) => (b.wCm * b.hCm) - (a.wCm * a.hCm));
  let rects = "";
  sorted.forEach(s => {
    const rw = s.wCm * scale, rh = s.hCm * scale;
    const x = padL, y = baseY - rh;
    rects += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${rw.toFixed(1)}" height="${rh.toFixed(1)}" rx="4"
      fill="${s.col}" fill-opacity="${s.mine ? "0.10" : "0.08"}" stroke="${s.col}" stroke-width="${s.mine ? "2.2" : "1.9"}"
      ${s.mine ? 'stroke-dasharray="6,4"' : ""} />`;
  });

  let ruler = `<line x1="${padL}" y1="${baseY + 12}" x2="${(padL + maxW * scale).toFixed(1)}" y2="${baseY + 12}" stroke="${cGrid}" stroke-width="1.5" />`;
  const step = maxW > 95 ? 20 : 10;
  for (let cm = 0; cm <= Math.ceil(maxW / step) * step; cm += step) {
    if (cm > maxW + 4) break;
    const tx = padL + cm * scale;
    ruler += `<line x1="${tx.toFixed(1)}" y1="${baseY + 8}" x2="${tx.toFixed(1)}" y2="${baseY + 16}" stroke="${cAxis}" stroke-width="1" />`;
    ruler += `<text x="${tx.toFixed(1)}" y="${baseY + 28}" text-anchor="middle" fill="${cAxis}" font-size="11" font-family="${esc(fMono)}">${cm} см</text>`;
  }

  return `<svg viewBox="0 0 ${widthPx} ${totalH}" style="width:100%;height:auto;max-height:${totalH}px;display:block;">${legend}${rects}${ruler}</svg>`;
}

function renderScaleStudio() {
  const my = getMyMonComputed();
  const dist = state.viewDist;
  const gpu = GPU_PROFILES[state.gpuKey] || GPU_PROFILES["none"];
  const cmpColors = getCmpColors();
  document.getElementById("distValLbl").textContent = dist + " см";
  document.getElementById("gpuAdvice").textContent = gpu.advice;
  document.getElementById("btnApplyGpu").style.display = gpu.apply ? "inline-flex" : "none";

  let targets = state.compare.map(id => computed.find(x => x.id === id)).filter(Boolean);
  let modeTxt = "Сравниваются ваш монитор и выбранные для сравнения";
  if (!targets.length) {
    modeTxt = "Сравниваются ваш монитор и 3 типовых кандидата из текущей выборки";
    const seenSz = new Set();
    for (const d of [...filtered].sort((a,b) => b.idx - a.idx)) {
      const k = `${Math.round(d.diag)}_${d.uw ? "uw" : "16"}`;
      if (!seenSz.has(k)) { seenSz.add(k); targets.push(d); }
      if (targets.length >= 3) break;
    }
  }
  document.getElementById("scaleSubtitle").textContent = modeTxt;
  document.getElementById("scaleSvgWrap").innerHTML = buildScaleSVG(targets, my, 700, 220);

  const myRet = dist >= my.retinaCm ? "Retina" : `пиксели видны ближе ${my.retinaCm} см`;
  let cards = `<div class="sc-item mine">
    <div style="font-weight:600;color:var(--green-ink);">Мой текущий: ${esc(my.label)}</div>
    <div class="mono" style="color:var(--green-ink);margin-top:2px;font-size:12px;">${my.wCm.toFixed(1)} × ${my.hCm.toFixed(1)} см · ${my.ppi} PPI · ${my.idx.toFixed(1)}</div>
    <div style="font-size:12px;margin-top:2px;color:var(--text-2);">На ${dist} см: ${myRet}</div>
  </div>`;

  targets.forEach((d, idx) => {
    const g = screenGeom(d.diag, d.w, d.h);
    const col = cmpColors[idx % cmpColors.length];
    const dArea = Math.round(((g.area / my.area) - 1) * 100);
    const dPpi = Math.round(((g.ppi / my.ppi) - 1) * 100);
    const hzMul = (d.hz / my.hz).toFixed(1);
    const retTxt = dist >= g.retinaCm
      ? `<span style="color:var(--green-ink);font-weight:500;">Retina с ${g.retinaCm} см</span>`
      : (dist >= g.retinaCm * 0.78
        ? `<span style="color:var(--gold);font-weight:500;">Комфортно (Retina с ${g.retinaCm} см)</span>`
        : `<span style="color:var(--pareto);font-weight:500;">Крупный пиксель (Retina от ${g.retinaCm} см)</span>`);
    const gpuFit = gpu.fit(d);
    const gpuTag = gpuFit === true ? ` · <span style="color:var(--green-ink);font-weight:500;">Подходит GPU</span>` : (gpuFit === false ? ` · <span style="color:var(--gold);">Проверьте GPU</span>` : "");
    cards += `<div class="sc-item" style="border-left-color:${col};" data-open="${esc(d.id)}" tabindex="0" role="button">
      <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(d.n)}">${esc(d.n)}</div>
      <div class="mono" style="color:var(--muted);margin-top:2px;font-size:12px;">${g.wCm.toFixed(1)} × ${g.hCm.toFixed(1)} см · ${d.ppi} PPI · ${d.hz} Гц · ${d.idx.toFixed(1)}</div>
      <div class="mono" style="margin-top:2px;font-weight:500;color:var(--text);font-size:12px;">
        ${dArea >= 0 ? "+" : ""}${dArea}% площади · ${dPpi >= 0 ? "+" : ""}${dPpi}% PPI · ×${hzMul} Гц
      </div>
      <div style="font-size:12px;margin-top:2px;">${retTxt}${gpuTag}</div>
    </div>`;
  });
  const scBox = document.getElementById("scaleCards");
  scBox.innerHTML = cards;
  scBox.querySelectorAll("[data-open]").forEach(el => {
    el.addEventListener("click", () => openInspector(el.dataset.open));
    el.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openInspector(el.dataset.open); } });
  });
}

function buildRadarSVG(seriesList, w = 440, h = 260) {
  const cGrid = getCssVar("--chart-grid", "rgba(23,23,23,0.10)");
  const cAxis = getCssVar("--chart-axis", "#737373");
  const cText = getCssVar("--text-2", "#525252");
  const cCard = getCssVar("--card", "#ffffff");
  const fSans = getCssVar("--font-sans", "sans-serif");

  // Generous horizontal padding guarantees all 8 Russian labels fit inside viewBox without clipping
  const padX = 112, padY = 38;
  const cx = w / 2, cy = h / 2;
  const R = Math.max(48, Math.min((w - padX * 2) / 2, (h - padY * 2) / 2));
  const N = 8;
  const pt = (i, frac) => {
    const a = (i * 2 * Math.PI / N) - Math.PI / 2;
    return [cx + R * frac * Math.cos(a), cy + R * frac * Math.sin(a)];
  };

  let svg = `<svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;max-width:${w}px;display:block;margin:0 auto;">`;
  [0.25, 0.5, 0.75, 1.0].forEach(fr => {
    const pts = Array.from({ length: N }, (_, i) => pt(i, fr).map(v => v.toFixed(1)).join(",")).join(" ");
    svg += `<polygon points="${pts}" fill="none" stroke="${fr === 1 ? cAxis : cGrid}" stroke-opacity="${fr === 1 ? "0.45" : "1"}" stroke-width="1" />`;
  });
  for (let i = 0; i < N; i++) {
    const a = (i * 2 * Math.PI / N) - Math.PI / 2;
    const cosA = Math.cos(a), sinA = Math.sin(a);
    const [x2, y2] = pt(i, 1.0);
    svg += `<line x1="${cx}" y1="${cy}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="${cGrid}" stroke-width="1" />`;
    let lx, ly, anchor;
    if (Math.abs(cosA) < 0.15) {
      anchor = "middle";
      lx = cx;
      ly = sinA < 0 ? y2 - 12 : y2 + 20;
    } else if (cosA > 0) {
      anchor = "start";
      lx = x2 + 12;
      ly = y2 + (sinA > 0.3 ? 8 : (sinA < -0.3 ? -2 : 4));
    } else {
      anchor = "end";
      lx = x2 - 12;
      ly = y2 + (sinA > 0.3 ? 8 : (sinA < -0.3 ? -2 : 4));
    }
    svg += `<text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="${anchor}" fill="${cText}" font-size="${w < 430 ? 11 : 12}" font-weight="500" font-family="${esc(fSans)}">${esc(RADAR_SHORT[i])}</text>`;
  }
  seriesList.forEach(ser => {
    const coords = ser.scores.map((v, i) => pt(i, Math.max(0.05, Math.min(1, (v || 0) / 100))));
    const pts = coords.map(([x,y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
    svg += `<polygon points="${pts}" fill="${ser.color}" fill-opacity="${ser.dashed ? "0.06" : "0.16"}" stroke="${ser.color}" stroke-width="${ser.dashed ? "1.6" : "2"}" ${ser.dashed ? 'stroke-dasharray="4,3"' : ""} />`;
    if (!ser.dashed) {
      coords.forEach(([x,y]) => {
        svg += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="2.6" fill="${ser.color}" stroke="${cCard}" stroke-width="1" />`;
      });
    }
  });
  svg += "</svg>";
  return svg;
}

function getSorted() {
  const arr = [...filtered];
  if (state.sortBy === "pk_asc") arr.sort((a,b) => (a.pk || 99999999) - (b.pk || 99999999) || b.idx - a.idx);
  else if (state.sortBy === "pu_asc") arr.sort((a,b) => (a.pu || 999999) - (b.pu || 999999) || b.idx - a.idx);
  else if (state.sortBy === "hz_desc") arr.sort((a,b) => b.hz - a.hz || b.idx - a.idx);
  else if (state.sortBy === "ppi_desc") arr.sort((a,b) => b.ppi - a.ppi || b.idx - a.idx);
  else if (state.sortBy === "br_desc") arr.sort((a,b) => (b.br || 0) - (a.br || 0) || b.idx - a.idx);
  else arr.sort((a,b) => b.idx - a.idx || (a.pk || 99999999) - (b.pk || 99999999));
  return arr;
}

function panelBadge(d) {
  const cls = (d.panel === "QD-OLED" || d.panel === "OLED") ? "tag-oled" : (d.panel === "Mini-LED" ? "tag-mini" : (d.panel.includes("IPS") ? "tag-ips" : (d.panel === "VA" ? "tag-va" : "tag-tn")));
  return `<span class="tag ${cls}">${esc(d.plbl)}</span>`;
}

function renderTable() {
  const sorted = getSorted();
  const pages = Math.max(1, Math.ceil(sorted.length / state.pageSize));
  if (state.page > pages) state.page = pages;
  const slice = sorted.slice((state.page - 1) * state.pageSize, state.page * state.pageSize);
  const tbody = document.getElementById("tblBody");

  tbody.innerHTML = slice.map(d => {
    const isFav = state.favorites.has(d.id);
    const isCmp = state.compare.includes(d.id);
    const psuTag = d.psu ? (d.psu === "Встроенный" ? " · встр. БП" : " · внеш. БП") : "";
    const isDns = d.st === "DNS-Shop.kz";
    const kaspiCell = d.pk
      ? `<a class="btn-sm ${isDns ? "dns-btn" : "kzt-btn"}" href="${esc(safeUrl(d.ku))}" target="_blank" rel="noopener" data-stop="1" title="${isDns ? "Открыть на DNS-Shop.kz" : "Открыть на Kaspi.kz"}"><span class="sdot ${isDns ? "sdot-dns" : "sdot-green"}"></span>${isDns ? "DNS · " : ""}${fmtKzt(d.pk)}</a>${d.rev ? `<div class="mono" style="font-size:12px;color:var(--muted);margin-top:2px;">${Number(d.rat).toFixed(1)} (${d.rev})</div>` : ""}`
      : `<a class="btn-sm" href="${esc(safeUrl(d.ku))}" target="_blank" rel="noopener" data-stop="1" title="Найти на Kaspi.kz">${ICONS.search}Найти</a>`;
    const mPriceTxt = d.pk ? fmtKzt(d.pk) : (d.pu ? "$" + d.pu.toLocaleString("en-US") : "—");
    return `<tr data-row="${esc(d.id)}">
      <td class="col-fav"><button class="btn-sm icon-btn ${isFav ? "fav-on" : ""}" data-fav="${esc(d.id)}" type="button" aria-label="В избранное">${isFav ? ICONS.starFill : ICONS.star}</button></td>
      <td class="col-cmp"><button class="btn-sm icon-btn ${isCmp ? "cmp-on" : ""}" data-cmp="${esc(d.id)}" type="button" aria-label="К сравнению">${ICONS.scale}</button></td>
      <td class="col-model">
        <div class="m-title" style="font-weight:600;color:var(--text);">${esc(d.n)} ${d.par_k ? '<span class="tag tag-par">Парето ₸</span>' : (d.par ? '<span class="tag tag-par">Парето $</span>' : "")}</div>
        <div class="m-sub" style="font-size:12px;color:var(--muted);display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:2px;">
          ${srcBadge(d)}<span>${esc(d.b)}${d.mpn ? " · " + esc(d.mpn) : ""}</span><span>·</span><span>${esc(cleanText(d.seg))}</span>
        </div>
      </td>
      <td class="idx-cell col-idx"><span class="idx-val">${d.idx.toFixed(1)}</span><span class="m-price mono">${mPriceTxt}</span></td>
      <td class="col-c1" data-label="Экран" style="font-variant-numeric:tabular-nums;">${esc(d.c1)}</td>
      <td class="col-c2" data-label="Матрица" style="white-space:nowrap;">${panelBadge(d)} <span class="mono" style="font-weight:500;">${d.hz} Гц</span></td>
      <td class="col-c3" data-label="Отклик / яркость" style="font-variant-numeric:tabular-nums;">${esc(d.c3)}</td>
      <td class="col-c4" data-label="Порты / БП" style="font-size:12px;color:var(--muted);">${esc(d.c4)}${psuTag}</td>
      <td class="mono col-pu" data-label="USD" style="font-weight:500;white-space:nowrap;">${d.pu ? "$" + d.pu.toLocaleString("en-US") : "—"}</td>
      <td class="col-pk" style="white-space:nowrap;">${kaspiCell}</td>
    </tr>`;
  }).join("") || `<tr><td class="col-empty" colspan="10" style="text-align:center;color:var(--muted);padding:24px;">По текущим фильтрам мониторов не найдено</td></tr>`;

  tbody.querySelectorAll("[data-stop]").forEach(a => a.addEventListener("click", e => e.stopPropagation()));
  tbody.querySelectorAll("[data-fav]").forEach(b => b.addEventListener("click", e => {
    e.stopPropagation();
    const id = b.dataset.fav;
    if (state.favorites.has(id)) state.favorites.delete(id); else state.favorites.add(id);
    saveLS(LS_FAV, [...state.favorites]);
    applyAll();
  }));
  tbody.querySelectorAll("[data-cmp]").forEach(b => b.addEventListener("click", e => {
    e.stopPropagation();
    const id = b.dataset.cmp;
    if (state.compare.includes(id)) state.compare = state.compare.filter(x => x !== id);
    else if (state.compare.length < 4) state.compare.push(id);
    saveLS(LS_CMP, state.compare);
    renderCompareTray(); renderTable();
    if (state.vizTab === "scale") renderScaleStudio();
  }));
  tbody.querySelectorAll("[data-row]").forEach(tr => tr.addEventListener("click", () => openInspector(tr.dataset.row)));

  document.getElementById("pageInfo").textContent = `Страница ${state.page} из ${pages} (показано ${slice.length} из ${sorted.length})`;
  document.getElementById("btnPrev").disabled = state.page <= 1;
  document.getElementById("btnNext").disabled = state.page >= pages;
}

function buildVerdict(d) {
  const pros = [], cons = [];
  if (d.par_k) pros.push("На границе Парето (Kaspi ₸)");
  else if (d.par) pros.push("На мировой границе Парето ($)");
  if (d.panel === "QD-OLED" || d.panel === "OLED") pros.push(`${d.plbl} с бесконечным контрастом`);
  else if (d.panel === "Mini-LED") pros.push(`Mini-LED подсветка${d.br ? ` (${d.br} нит)` : ""}`);
  if (d.hz >= 240) pros.push(`Высокая плавность ${d.hz} Гц`);
  if (d.ppi >= 135) pros.push(`Чёткий 4K/5K текст (${d.ppi} PPI)`);
  if (d.psu === "Встроенный") pros.push("Встроенный блок питания");
  if (d.usbc) pros.push("Есть USB-C");
  if (d.dp21) pros.push("DisplayPort 2.1");

  if (d.psu === "Внешний") cons.push("внешний адаптер питания");
  if (!d.usbc) cons.push("нет USB-C");
  if (d.ppi < 90) cons.push(`крупный пиксель (${d.ppi} PPI)`);
  if (d.panel === "TN") cons.push("матрица TN (слабые углы обзора)");
  if (!d.pk) cons.push("нет прямой цены в РК");
  if (d.s[7] < 65) cons.push("бренд 2-го эшелона / локальный OEM");

  return `<div class="verdict-box">
    <div class="verdict-pro">${ICONS.check}<span>${esc(pros.slice(0, 3).join(" · ") || "Сбалансированные характеристики в классе")}</span></div>
    ${cons.length ? `<div class="verdict-con">${ICONS.alert}<span>Компромиссы: ${esc(cons.slice(0, 3).join(" · "))}</span></div>` : ""}
  </div>`;
}

function describeUpgradeDiff(base, up) {
  const diffs = [];
  const pRank = { "TN": 1, "VA": 2, "IPS": 3, "Fast/Nano IPS": 4, "Mini-LED": 5, "OLED": 6, "QD-OLED": 7 };
  if ((pRank[up.panel] || 0) > (pRank[base.panel] || 0)) diffs.push(`+${up.plbl}`);
  if (up.w > base.w) diffs.push(`+${up.res}`);
  if (up.hz >= base.hz + 40) diffs.push(`+${up.hz - base.hz} Гц`);
  if (up.usbc && !base.usbc) diffs.push("+USB-C");
  if (up.psu === "Встроенный" && base.psu !== "Встроенный") diffs.push("+встр. БП");
  if ((up.br || 0) >= (base.br || 0) + 150) diffs.push(`+${up.br} нит`);
  return diffs.slice(0, 3).join(" · ") || `+${(up.idx - base.idx).toFixed(1)} балла индекса`;
}

function findSmartAlternatives(d) {
  const out = [];
  const pr = getPreset();
  const kztPerUsd = META.kzt_per_usd_median || 750;
  const isUsdEst = !d.pk && Boolean(d.pu);
  const refPrice = d.pk || (d.pu ? Math.round(d.pu * kztPerUsd) : null);
  const dIsCn = isCnModel(d);

  const crossPool = computed.filter(c =>
    c.id !== d.id &&
    matchPreset(c, pr) &&
    isCnModel(c) !== dIsCn &&
    Math.abs(c.diag - d.diag) <= 2.5 &&
    c.w === d.w &&
    c.hz >= d.hz * 0.72 &&
    (c.pk || !d.pk)
  );
  if (crossPool.length) {
    let pick;
    if (!dIsCn) {
      const priced = crossPool.filter(c => c.pk && (!refPrice || c.pk < refPrice * 0.96));
      const pool = priced.length ? priced : (crossPool.some(c => c.pk) ? crossPool.filter(c => c.pk) : crossPool);
      pick = [...pool].sort((a,b) => (b.idx - a.idx) * 2 + ((a.pk || 9e8) - (b.pk || 9e8)) / 50000)[0];
    } else {
      const priced = crossPool.filter(c => c.pk);
      const pool = priced.length ? priced : crossPool;
      pick = [...pool].sort((a,b) => Math.abs(a.idx - d.idx) - Math.abs(b.idx - d.idx) || (a.pk || 9e8) - (b.pk || 9e8))[0];
    }
    if (pick) {
      const saveStr = (d.pk && pick.pk)
        ? (pick.pk < d.pk ? `экономия ${fmtKzt(d.pk - pick.pk)} (−${Math.round((1 - pick.pk / d.pk) * 100)}%)` : `+${fmtKzt(pick.pk - d.pk)} к цене`)
        : (pick.pk ? fmtKzt(pick.pk) : (pick.pu ? "$" + pick.pu : "Open DB"));
      out.push({
        badge: dIsCn ? "Глобальный аналог" : "Китайский / локальный аналог",
        badgeColor: dIsCn ? "var(--accent-ink)" : "var(--gold)",
        dotColor: dIsCn ? "sdot-accent" : "sdot-gold",
        item: pick,
        note: `${saveStr} · индекс ${pick.idx.toFixed(1)} (${pick.idx >= d.idx ? "+" : ""}${(pick.idx - d.idx).toFixed(1)})`,
      });
    }
  }

  if (refPrice) {
    const cheaper = computed.filter(c =>
      c.id !== d.id && matchPreset(c, pr) && c.pk && c.pk <= refPrice * 0.88 &&
      c.idx >= d.idx - 5.0 && Math.abs(c.diag - d.diag) <= 3.5 &&
      !out.some(x => x.item.id === c.id)
    ).sort((a,b) => b.idx - a.idx || a.pk - b.pk)[0];
    if (cheaper) {
      const pct = Math.round((1 - cheaper.pk / refPrice) * 100);
      out.push({
        badge: "Разумная экономия (Kaspi)",
        badgeColor: "var(--green-ink)",
        dotColor: "sdot-green",
        item: cheaper,
        note: `дешевле на ~${pct}%${isUsdEst ? " (оценка USD→₸)" : ""} (${fmtKzt(cheaper.pk)}) · индекс ${cheaper.idx.toFixed(1)} (${cheaper.idx >= d.idx ? "+" : ""}${(cheaper.idx - d.idx).toFixed(1)})`,
      });
    }

    const stepUp = computed.filter(c =>
      c.id !== d.id && matchPreset(c, pr) && c.pk && c.pk > refPrice * 1.04 && c.pk <= refPrice * 1.55 &&
      c.idx >= d.idx + 1.5 &&
      !out.some(x => x.item.id === c.id)
    ).sort((a,b) => {
      const effA = (a.idx - d.idx) / Math.max(0.08, (a.pk - refPrice) / refPrice);
      const effB = (b.idx - d.idx) / Math.max(0.08, (b.pk - refPrice) / refPrice);
      return effB - effA;
    })[0];
    if (stepUp) {
      out.push({
        badge: "Шаг вверх",
        badgeColor: "var(--purple)",
        dotColor: "sdot-purple",
        item: stepUp,
        note: `${fmtKzt(stepUp.pk)} (${isUsdEst ? "~" : ""}+${fmtShortKzt(stepUp.pk - refPrice)}) · ${describeUpgradeDiff(d, stepUp)}`,
      });
    }
  }
  return out;
}

function openInspector(id) {
  const d = computed.find(x => x.id === id);
  if (!d) return;
  document.getElementById("insBadges").innerHTML = `${srcBadge(d)} ${panelBadge(d)} <span class="pick-score" style="padding:1px 6px;">${d.idx.toFixed(1)} / 100</span>`;
  document.getElementById("insTitle").textContent = d.n;
  document.getElementById("insSub").textContent = `${d.b} · ${cleanText(d.seg)} · ${cleanText(d.cfn)}`;

  const my = getMyMonComputed();
  const g = screenGeom(d.diag, d.w, d.h);
  const dArea = Math.round(((g.area / my.area) - 1) * 100);
  const dPpi = Math.round(((g.ppi / my.ppi) - 1) * 100);
  const retOk = state.viewDist >= g.retinaCm ? "Retina" : `Retina от ${g.retinaCm} см`;
  const deltaHtml = `<div class="delta-strip">vs ваш ${esc(my.label)}: <span class="mono">${dArea >= 0 ? "+" : ""}${dArea}% площади · ${dPpi >= 0 ? "+" : ""}${dPpi}% PPI · ×${(d.hz / my.hz).toFixed(1)} Гц</span> · ${retOk} (${state.viewDist} см)</div>`;

  const miniRadar = buildRadarSVG([
    { color: getCssVar("--green", "#16a34a"), scores: my.s, dashed: true },
    { color: getCssVar("--accent", "#1d4ed8"), scores: d.s, dashed: false },
  ], 420, 250);

  const critList = (METHODOLOGY && METHODOLOGY.criteria) || [];
  const bars = SCORE_LABELS.map((lbl, i) => {
    const c = critList[i];
    const tip = c ? `${c.specs} · ${c.anchors}` : "";
    return `
    <div class="bar-row">
      <span class="${tip ? "has-tip" : ""}" title="${esc(tip)}">${esc(lbl)}</span>
      <div class="bar-bg"><div class="bar-fill" style="width:${d.s[i]}%;"></div></div>
      <strong>${Math.round(d.s[i])}</strong>
    </div>`;
  }).join("");

  const alts = findSmartAlternatives(d);
  const altsHtml = alts.length ? `<div>
    <strong style="font-size:12.5px;font-weight:600;display:block;margin-bottom:8px;">Альтернативы рядом</strong>
    <div class="alt-grid">${alts.map(a => `
      <div class="alt-card" data-jump="${esc(a.item.id)}">
        <div class="alt-head">
          <span style="color:${a.badgeColor};display:inline-flex;align-items:center;gap:6px;"><span class="sdot ${a.dotColor}"></span>${a.badge}</span>
          <button class="btn-sm" style="height:24px;padding:0 8px;" type="button" data-paircmp="${esc(a.item.id)}">${ICONS.scale}Сравнить</button>
        </div>
        <div class="alt-title">${esc(a.item.n)}</div>
        <div class="alt-sub"><span>${esc(a.item.c1)} · ${esc(a.item.c2)}</span><strong style="color:var(--text);font-weight:500;">${esc(a.note)}</strong></div>
      </div>`).join("")}</div>
  </div>` : "";

  const spRows = buildSpecRows(d).map(([k,v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("");
  const isDnsItem = d.st === "DNS-Shop.kz";
  const kBtn = d.pk
    ? `<a class="btn-primary ${isDnsItem ? "store-dns" : "store-kzt"}" href="${esc(safeUrl(d.ku))}" target="_blank" rel="noopener">${isDnsItem ? "DNS-Shop.kz" : "Kaspi.kz"} (${fmtKzt(d.pk)})${ICONS.ext}</a>`
    : `<a class="btn-primary" href="${esc(safeUrl(d.ku))}" target="_blank" rel="noopener">${ICONS.search}Найти на Kaspi.kz</a>`;
  document.getElementById("insBody").innerHTML = `
    <div style="display:flex;gap:8px;flex-wrap:wrap;">
      ${kBtn}
      <a class="btn-sm" style="height:32px;" href="${esc(safeUrl(d.du))}" target="_blank" rel="noopener">DisplaySpecifications${ICONS.ext}</a>
    </div>
    ${buildVerdict(d)}
    ${deltaHtml}
    <div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:8px;">
        <strong style="font-size:12.5px;font-weight:600;">Профиль 8 критериев <span style="font-weight:400;font-size:12px;color:var(--muted);">(пунктир — ваш монитор)</span></strong>
        <button class="meth-link" id="insMethBtn" type="button">Как считается</button>
      </div>
      <div style="background:var(--card-soft);border:1px solid var(--border);border-radius:12px;padding:8px;margin-bottom:10px;">${miniRadar}</div>
      <div style="display:flex;flex-direction:column;gap:6px;">${bars}</div>
    </div>
    ${altsHtml}
    <div><strong style="font-size:12.5px;font-weight:600;display:block;margin-bottom:4px;">Характеристики</strong><table class="spec-table">${spRows}</table></div>`;

  const body = document.getElementById("insBody");
  document.getElementById("insMethBtn").addEventListener("click", openMethodologyModal);
  body.querySelectorAll("[data-jump]").forEach(el => el.addEventListener("click", () => openInspector(el.dataset.jump)));
  body.querySelectorAll("[data-paircmp]").forEach(btn => btn.addEventListener("click", e => {
    e.stopPropagation();
    const otherId = btn.dataset.paircmp;
    const merged = [d.id, otherId, ...state.compare.filter(x => x !== d.id && x !== otherId)].slice(0, 4);
    state.compare = merged;
    saveLS(LS_CMP, state.compare);
    renderCompareTray(); renderTable();
    closeInspector();
    openCompareModal();
  }));
  document.getElementById("drawerBackdrop").classList.add("open");
  document.getElementById("inspectorDrawer").classList.add("open");
}

function closeInspector() {
  document.getElementById("drawerBackdrop").classList.remove("open");
  document.getElementById("inspectorDrawer").classList.remove("open");
}

function syncModalBodyState() {
  const anyOpen = document.getElementById("compareModal").classList.contains("open")
    || document.getElementById("methodologyModal").classList.contains("open");
  document.body.classList.toggle("modal-open", anyOpen);
}
function closeCompareModal() {
  document.getElementById("compareModal").classList.remove("open");
  syncModalBodyState();
}
function closeMethodologyModal() {
  document.getElementById("methodologyModal").classList.remove("open");
  syncModalBodyState();
}

function renderCompareTray() {
  const tray = document.getElementById("compareTray");
  const items = state.compare.map(id => computed.find(x => x.id === id)).filter(Boolean);
  tray.classList.toggle("visible", items.length > 0);
  document.getElementById("compareChips").innerHTML = items.map(d =>
    `<span class="cmp-chip"><span>${esc(d.n.slice(0, 28))}</span><button data-rm="${esc(d.id)}" type="button" aria-label="Убрать из сравнения">${ICONS.x}</button></span>`
  ).join("");
  tray.querySelectorAll("[data-rm]").forEach(b => b.addEventListener("click", () => {
    state.compare = state.compare.filter(x => x !== b.dataset.rm);
    saveLS(LS_CMP, state.compare); renderCompareTray(); renderTable();
    if (state.vizTab === "scale") renderScaleStudio();
  }));
}

function openCompareModal() {
  const items = state.compare.map(id => computed.find(x => x.id === id)).filter(Boolean);
  if (!items.length) return;
  const cmpColors = getCmpColors();
  const my = getMyMonComputed();
  const radarSeries = items.map((d, idx) => ({ color: cmpColors[idx % cmpColors.length], scores: d.s, dashed: false }));
  const radarSvg = buildRadarSVG(radarSeries, 460, 270);
  const scaleSvg = buildScaleSVG(items, my, 460, 240);
  const legendHtml = items.map((d, idx) =>
    `<span style="display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:500;"><span class="leg-dot" style="background:${cmpColors[idx % cmpColors.length]};margin:0;"></span>${esc(d.n.slice(0, 30))}</span>`
  ).join("");

  const visualsHtml = `<div class="cmp-visuals">
    <div class="cmp-vis-card">
      <div class="cmp-vis-title">Профиль сильных и слабых сторон (8 осей)</div>
      ${radarSvg}
      <div style="display:flex;gap:12px;flex-wrap:wrap;justify-content:center;margin-top:8px;">${legendHtml}</div>
    </div>
    <div class="cmp-vis-card">
      <div class="cmp-vis-title">Сравнение физического размера (см)</div>
      ${scaleSvg}
      <div style="font-size:12px;color:var(--muted);text-align:center;margin-top:6px;">Зелёный пунктир — ваш текущий монитор (${esc(my.label)})</div>
    </div>
  </div>`;

  const rows = [
    ["Источник", d => srcText(d), null, null],
    ["Индекс (0–100)", d => d.idx.toFixed(1), "max", d => d.idx],
    ["Цена РК (₸)", d => d.pk ? fmtKzt(d.pk) : "—", "min", d => d.pk || 99999999],
    ["Цена ориентир (USD)", d => d.pu ? "$" + d.pu : "—", "min", d => d.pu || 99999999],
    ["Диагональ / габариты", d => { const g = screenGeom(d.diag, d.w, d.h); return `${d.diag}" (${g.wCm.toFixed(0)}×${g.hCm.toFixed(0)} см)`; }, null, null],
    ["Разрешение / PPI / Retina", d => { const g = screenGeom(d.diag, d.w, d.h); return `${d.w}×${d.h} (${d.ppi} PPI · от ${g.retinaCm} см)`; }, "max", d => d.ppi],
    ["Матрица", d => d.plbl, null, null],
    ["Частота (Гц)", d => `${d.hz} Гц`, "max", d => d.hz],
    ["Отклик (мс)", d => d.rt != null ? `${d.rt} мс` : "—", "min", d => d.rt != null ? d.rt : 99999999],
    ["Яркость / HDR", d => `${d.br ? d.br + " нит" : "—"} · ${d.hdr}`, "max", d => d.br || 0],
    ["Блок питания", d => cleanText(d.psu) || "—", null, null],
    ["Порты", d => d.c4, null, null],
    ["Магазин РК", d => `<a class="btn-sm" href="${esc(safeUrl(d.ku))}" target="_blank" rel="noopener">${d.pk ? (d.st === "DNS-Shop.kz" ? "DNS-Shop.kz" : "Kaspi.kz") : "Найти"}${ICONS.ext}</a>`, null, null],
  ];
  let htmlStr = visualsHtml + `<div class="cmp-table-wrap"><table class="cmp-table"><thead><tr><th>Параметр</th>${items.map((d, idx) => `<th><span class="leg-dot" style="background:${cmpColors[idx % cmpColors.length]};"></span>${esc(d.n)}</th>`).join("")}</tr></thead><tbody>`;
  for (const [lbl, fmt, mode, valFn] of rows) {
    let bestVal = null, allEq = false;
    if (mode && valFn) {
      const vals = items.map(valFn);
      bestVal = mode === "max" ? Math.max(...vals) : Math.min(...vals);
      allEq = vals.every(v => v === bestVal);
    }
    htmlStr += `<tr><td><strong style="font-weight:500;">${esc(lbl)}</strong></td>${items.map(d => {
      const win = items.length > 1 && !allEq && bestVal !== null && valFn(d) === bestVal && bestVal > 0 && bestVal < 99999999;
      const cell = lbl === "Магазин РК" ? fmt(d) : esc(fmt(d));
      return `<td class="${win ? "win" : ""}">${cell}</td>`;
    }).join("")}</tr>`;
  }
  htmlStr += "</tbody></table></div>";
  document.getElementById("compareBody").innerHTML = htmlStr;
  document.getElementById("compareModal").classList.add("open");
  syncModalBodyState();
}

function openMethodologyModal() {
  const m = METHODOLOGY || {};
  const crits = m.criteria || [];
  const sum = state.weights.reduce((a, b) => a + b, 0) || 1;
  const activePr = PRESETS.find(p => p.id === state.preset);
  const prName = activePr ? cleanText(activePr.label) : "Свои веса";

  const formulaHtml = `
    <div class="meth-formula">
      <div class="meth-formula-top">
        <span class="meth-code">Индекс = Σ (Балл критерия_i × Вес_i)</span>
        <span class="tag tag-glob">Пресет: ${esc(prName)}</span>
        <span class="tag tag-both">Цена не входит в индекс</span>
      </div>
      <div style="font-size:12px;color:var(--accent-ink);line-height:1.45;">${esc(m.summary || "Единая инженерная шкала 0–100 для Open DB и Kaspi/Китай")}</div>
    </div>`;

  const rowsHtml = SCORE_LABELS.map((lbl, i) => {
    const c = crits[i] || {};
    const wp = Math.round((state.weights[i] / sum) * 100);
    const wtCls = wp === 0 ? "zero" : (wp >= 18 ? "hi" : "");
    return `
      <div class="meth-row">
        <div class="meth-row-head">
          <div class="meth-row-title">
            <span>${i + 1}. ${esc(lbl)}</span>
            ${c.specs ? `<span class="meth-specs">${esc(c.specs)}</span>` : ""}
          </div>
          <span class="meth-wt ${wtCls}" data-meth-wt="${wp}">Вес сейчас: ${wp}%</span>
        </div>
        ${c.how ? `<div class="meth-how">${esc(c.how)}</div>` : ""}
        ${c.anchors ? `<div class="meth-anchors"><strong>Опорные точки 0–100:</strong> ${esc(c.anchors)}</div>` : ""}
      </div>`;
  }).join("");

  const footHtml = `
    <div class="meth-foot">
      ${m.sources ? `<div><strong>Источники данных:</strong> ${esc(m.sources)}</div>` : ""}
      ${m.anti_fake ? `<div><strong>Честность сравнения:</strong> ${esc(m.anti_fake)}</div>` : ""}
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:4px;">
        <button class="btn-sm" id="btnMethToWeights" type="button">${ICONS.sliders}Настроить веса под себя</button>
      </div>
    </div>`;

  document.getElementById("methBody").innerHTML = `${formulaHtml}<div class="meth-list">${rowsHtml}</div>${footHtml}`;
  document.getElementById("btnMethToWeights").addEventListener("click", () => {
    closeMethodologyModal();
    closeInspector();
    const p = document.getElementById("weightsPanel");
    p.classList.add("open");
    document.getElementById("btnWeights").classList.add("accent-active");
    p.scrollIntoView({ behavior: "smooth", block: "nearest" });
  });
  document.getElementById("methodologyModal").classList.add("open");
  syncModalBodyState();
}

function selectPreset(pid) {
  const pr = PRESETS.find(p => p.id === pid) || PRESETS[0];
  state.preset = pr.id;
  state.weights = [...pr.w];
  state.seg = "ALL";
  state.page = 1;
  document.querySelectorAll("#presetBar [data-preset]").forEach(b => b.classList.toggle("active", b.dataset.preset === pr.id));
  renderWeights();
  applyAll();
}

function renderWeights() {
  const sum = state.weights.reduce((a,b) => a + b, 0) || 1;
  const critList = (METHODOLOGY && METHODOLOGY.criteria) || [];
  document.getElementById("weightsGrid").innerHTML = SCORE_LABELS.map((lbl, i) => {
    const c = critList[i];
    const tip = c ? `${c.specs} — ${c.anchors}` : "";
    return `
    <div class="w-item">
      <label><span class="${tip ? "has-tip" : ""}" title="${esc(tip)}">${esc(lbl)}</span> <span id="wv_${i}">${Math.round(state.weights[i]/sum*100)}%</span></label>
      <input type="range" min="0" max="50" value="${state.weights[i]}" data-wi="${i}" />
    </div>`;
  }).join("");
  document.getElementById("weightsGrid").querySelectorAll("[data-wi]").forEach(inp => inp.addEventListener("input", () => {
    state.weights[Number(inp.dataset.wi)] = Number(inp.value);
    state.preset = "custom";
    document.querySelectorAll("#presetBar [data-preset]").forEach(b => b.classList.remove("active"));
    const s = state.weights.reduce((a,b) => a + b, 0) || 1;
    state.weights.forEach((v, idx) => { document.getElementById(`wv_${idx}`).textContent = Math.round(v/s*100) + "%"; });
    applyAll();
  }));
}

function bootStaticIcons() {
  document.getElementById("hdrIcon").innerHTML = ICONS.globe;
  document.getElementById("searchWrap").insertAdjacentHTML("afterbegin", ICONS.search);
  document.getElementById("filterToggleIco").innerHTML = ICONS.sliders;
  document.getElementById("favBtnIco").innerHTML = ICONS.star;
  document.getElementById("btnResetAll").innerHTML = ICONS.x + "<span>Сброс</span>";
  document.getElementById("btnResetWeights").innerHTML = ICONS.reset + "<span>Сбросить веса</span>";
  document.getElementById("btnWeightsMethodology").innerHTML = ICONS.book + "<span>Методика расчёта</span>";
  document.getElementById("btnExportCsv").innerHTML = ICONS.download + "<span>Экспорт CSV</span>";
  document.getElementById("btnPrev").innerHTML = ICONS.arrowLeft + "<span>Назад</span>";
  document.getElementById("btnNext").innerHTML = "<span>Вперёд</span>" + ICONS.arrowRight;
  document.getElementById("btnCloseDrawer").innerHTML = ICONS.x;
  document.getElementById("btnCloseCompare").innerHTML = ICONS.x;
  document.getElementById("btnCloseMeth").innerHTML = ICONS.x;

  const vizIcons = { scatter: ICONS.chart, heatmap: ICONS.grid, ladder: ICONS.layers, scale: ICONS.ruler };
  document.querySelectorAll("#vizTabs [data-viz]").forEach(btn => {
    const ic = vizIcons[btn.dataset.viz];
    if (ic) btn.insertAdjacentHTML("afterbegin", ic);
  });
}

function boot() {
  bootStaticIcons();
  syncThemeFontButtons();
  updateLegendColors();

  document.getElementById("btnFont").addEventListener("click", () => {
    const next = document.documentElement.dataset.font === "inter" ? "plex" : "inter";
    document.documentElement.dataset.font = next;
    try { localStorage.setItem(LS_FONT, next); } catch {}
    syncThemeFontButtons();
    renderActiveViz();
  });
  document.getElementById("btnTheme").addEventListener("click", () => {
    const next = isDark() ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem(LS_THEME, next); } catch {}
    syncThemeFontButtons();
    updateLegendColors();
    renderActiveViz();
  });

  document.getElementById("headerSub").textContent =
    `${META.clean_total.toLocaleString("ru-RU")} мониторов · Open DB: ${(META.global_only_count + META.matched_both_count).toLocaleString("ru-RU")} · Kaspi/РК: ${META.kaspi_total_count.toLocaleString("ru-RU")} (совпали: ${META.matched_both_count}, локальных: ${META.kaspi_only_count.toLocaleString("ru-RU")})`;

  const pb = document.getElementById("presetBar");
  pb.innerHTML = PRESETS.map(p => {
    const full = cleanText(p.label);
    const shortLbl = PRESET_SHORT[p.id] || full;
    return `<button class="pill-btn ${p.id === state.preset ? "active" : ""}" data-preset="${esc(p.id)}" type="button" title="${esc(full)}">${esc(shortLbl)}</button>`;
  }).join("")
    + `<button class="pill-btn" id="btnWeights" type="button">${ICONS.sliders}<span>Свои веса</span></button>`
    + `<button class="pill-btn" id="btnMethodology" type="button" title="Как считается единый индекс 0–100">${ICONS.book}<span>Методика</span></button>`;
  pb.querySelectorAll("[data-preset]").forEach(b => b.addEventListener("click", () => selectPreset(b.dataset.preset)));
  document.getElementById("btnWeights").addEventListener("click", e => {
    const p = document.getElementById("weightsPanel"); p.classList.toggle("open");
    e.currentTarget.classList.toggle("accent-active", p.classList.contains("open"));
  });
  document.getElementById("btnMethodology").addEventListener("click", openMethodologyModal);
  document.getElementById("btnWeightsMethodology").addEventListener("click", openMethodologyModal);
  document.getElementById("btnResetWeights").addEventListener("click", () => selectPreset("balanced"));

  const brands = [...new Set(RAW.map(d => d.b))].sort((a,b) => a.localeCompare(b));
  document.getElementById("selBrand").innerHTML = `<option value="ALL">Бренд: все (${brands.length})</option>` + brands.map(b => `<option value="${esc(b)}">${esc(b)}</option>`).join("");
  const ress = [...new Set(RAW.map(d => d.res))].sort();
  document.getElementById("selRes").innerHTML = `<option value="ALL">Разрешение: все</option>` + ress.map(r => `<option value="${esc(r)}">${esc(r)}</option>`).join("");

  document.getElementById("fSearch").addEventListener("input", e => { state.search = e.target.value; state.page = 1; applyAll(); });
  document.getElementById("btnToggleFilters").addEventListener("click", e => {
    const row = document.getElementById("filtersRow");
    const isOpen = row.classList.toggle("filters-open");
    e.currentTarget.setAttribute("aria-expanded", String(isOpen));
    e.currentTarget.classList.toggle("accent-active", isOpen || countSecondaryFilters() > 0);
  });
  document.getElementById("selBrand").addEventListener("change", e => { state.brand = e.target.value; state.page = 1; applyAll(); });
  document.getElementById("selSize").addEventListener("change", e => { state.sz = e.target.value; state.page = 1; applyAll(); });
  document.getElementById("selPanel").addEventListener("change", e => { state.panel = e.target.value; state.page = 1; applyAll(); });
  document.getElementById("selRes").addEventListener("change", e => { state.res = e.target.value; state.onlyUw = false; state.page = 1; applyAll(); });
  document.getElementById("selPsu").addEventListener("change", e => { state.psu = e.target.value; state.page = 1; applyAll(); });
  document.getElementById("fMaxKzt").addEventListener("input", e => {
    const v = Number(e.target.value);
    state.maxKzt = v > 0 ? v : null;
    if (!state.maxKzt || (state.minKzt && state.minKzt > state.maxKzt)) state.minKzt = null;
    state.minUsd = null; state.maxUsd = null;
    state.page = 1; applyAll();
  });
  document.getElementById("selXAxis").addEventListener("change", e => { state.xAxis = e.target.value; renderPicks(); renderChart(); });
  document.getElementById("selYAxis").addEventListener("change", e => { state.yAxis = e.target.value; renderChart(); });
  document.getElementById("selSort").addEventListener("change", e => { state.sortBy = e.target.value; state.page = 1; renderTable(); });
  document.getElementById("btnUsbC").addEventListener("click", e => { state.usbc = !state.usbc; e.currentTarget.classList.toggle("accent-active", state.usbc); state.page = 1; applyAll(); });
  document.getElementById("btnHdmi21").addEventListener("click", e => { state.h21 = !state.h21; e.currentTarget.classList.toggle("accent-active", state.h21); state.page = 1; applyAll(); });
  document.getElementById("btnVrr").addEventListener("click", e => { state.vrr = !state.vrr; e.currentTarget.classList.toggle("accent-active", state.vrr); state.page = 1; applyAll(); });
  document.getElementById("btnFavOnly").addEventListener("click", e => { state.onlyFav = !state.onlyFav; e.currentTarget.classList.toggle("gold-active", state.onlyFav); state.page = 1; applyAll(); });
  document.getElementById("btnResetAll").addEventListener("click", () => {
    state.srcFilter = "ALL"; state.seg = "ALL"; state.brand = "ALL"; state.sz = "ALL"; state.panel = "ALL";
    state.res = "ALL"; state.onlyUw = false; state.hzBand = "ALL"; state.psu = "ALL"; state.gpuKey = "none";
    state.minKzt = null; state.maxKzt = null; state.minUsd = null; state.maxUsd = null;
    state.usbc = false; state.h21 = false; state.vrr = false; state.onlyFav = false; state.search = "";
    ["selBrand","selSize","selPanel","selRes","selPsu"].forEach(id => { document.getElementById(id).value = "ALL"; });
    document.getElementById("selGpu").value = "none";
    saveSetup();
    document.getElementById("fSearch").value = "";
    document.getElementById("fMaxKzt").value = "";
    ["btnUsbC","btnHdmi21","btnVrr","btnFavOnly"].forEach(id => document.getElementById(id).classList.remove("accent-active","gold-active"));
    selectPreset("balanced");
  });

  document.querySelectorAll("#vizTabs [data-viz]").forEach(btn => btn.addEventListener("click", () => {
    state.vizTab = btn.dataset.viz;
    document.querySelectorAll("#vizTabs [data-viz]").forEach(b => b.classList.toggle("active", b.dataset.viz === state.vizTab));
    document.querySelectorAll(".viz-pane").forEach(p => p.classList.toggle("active", p.id === "pane_" + state.vizTab));
    renderActiveViz();
  }));
  document.getElementById("btnHmSizeRes").addEventListener("click", () => { state.hmMode = "sz_res"; renderHeatmap(getPreset()); });
  document.getElementById("btnHmPanelHz").addEventListener("click", () => { state.hmMode = "panel_hz"; renderHeatmap(getPreset()); });

  const selMy = document.getElementById("selMyMon");
  const rngDist = document.getElementById("rngDist");
  const chkAnc = document.getElementById("chkShowAnchor");
  const selGpu = document.getElementById("selGpu");
  selMy.value = state.myMonKey;
  rngDist.value = state.viewDist;
  chkAnc.checked = state.showAnchor;
  selGpu.value = state.gpuKey;

  selMy.addEventListener("change", () => { state.myMonKey = selMy.value; saveSetup(); renderActiveViz(); });
  rngDist.addEventListener("input", () => { state.viewDist = Number(rngDist.value); saveSetup(); if (state.vizTab === "scale") renderScaleStudio(); });
  chkAnc.addEventListener("change", () => { state.showAnchor = chkAnc.checked; saveSetup(); if (state.vizTab === "scatter") renderChart(); });
  selGpu.addEventListener("change", () => { state.gpuKey = selGpu.value; saveSetup(); applyAll(); });
  document.getElementById("btnApplyGpu").addEventListener("click", () => {
    const prof = GPU_PROFILES[state.gpuKey];
    if (!prof || !prof.apply) return;
    state.onlyUw = false;
    state.res = prof.apply.res || "ALL";
    document.getElementById("selRes").value = state.res;
    state.hzBand = prof.apply.hzBand || "ALL";
    state.usbc = Boolean(prof.apply.usbc);
    document.getElementById("btnUsbC").classList.toggle("accent-active", state.usbc);
    state.page = 1;
    applyAll();
  });

  document.getElementById("btnPrev").addEventListener("click", () => { if (state.page > 1) { state.page--; renderTable(); } });
  document.getElementById("btnNext").addEventListener("click", () => { state.page++; renderTable(); });
  document.getElementById("btnCloseDrawer").addEventListener("click", closeInspector);
  document.getElementById("drawerBackdrop").addEventListener("click", closeInspector);
  document.getElementById("btnOpenCompare").addEventListener("click", openCompareModal);
  document.getElementById("btnCloseCompare").addEventListener("click", closeCompareModal);
  document.getElementById("compareModal").addEventListener("click", e => { if (e.target.id === "compareModal") closeCompareModal(); });
  document.getElementById("btnCloseMeth").addEventListener("click", closeMethodologyModal);
  document.getElementById("methodologyModal").addEventListener("click", e => { if (e.target.id === "methodologyModal") closeMethodologyModal(); });
  document.getElementById("btnClearCompare").addEventListener("click", () => { state.compare = []; saveLS(LS_CMP, []); renderCompareTray(); renderTable(); if (state.vizTab === "scale") renderScaleStudio(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape") { closeInspector(); closeCompareModal(); closeMethodologyModal(); } });

  const cv = document.getElementById("scatterCanvas"), tt = document.getElementById("chartTooltip");
  const findNearestPt = (clientX, clientY) => {
    const r = cv.getBoundingClientRect(), mx = clientX - r.left, my = clientY - r.top;
    const hitR = r.width < 640 ? 22 : 12;
    let best = null, bd = hitR;
    for (const pt of plotted) { const dist = Math.hypot(pt.x - mx, pt.y - my); if (dist < bd) { bd = dist; best = pt; } }
    return { best, r };
  };
  cv.addEventListener("pointermove", e => {
    if (e.pointerType === "touch") { hoverPt = null; tt.classList.remove("visible"); return; }
    const { best, r } = findNearestPt(e.clientX, e.clientY);
    hoverPt = best;
    if (best) {
      cv.style.cursor = "pointer";
      const d = best.d;
      const pLine = [d.pk ? fmtKzt(d.pk) : "", d.pu ? "~$" + d.pu : ""].filter(Boolean).join(" / ");
      tt.innerHTML = `<div style="font-weight:600;margin-bottom:4px;">${esc(d.n)}</div>
        <div class="mono" style="color:rgba(244,244,245,0.78);font-size:12px;">${esc(srcText(d))} · ${d.idx.toFixed(1)}${pLine ? " · " + pLine : ""}</div>
        <div style="color:rgba(244,244,245,0.72);font-size:12px;margin-top:2px;">${esc(d.c1)} · ${esc(d.c2)}</div>
        <div style="color:#93c5fd;font-size:12px;margin-top:4px;">Клик открывает инспектор</div>`;
      const ttW = tt.offsetWidth || 260;
      let tx = best.x + 12, ty = best.y - 16;
      if (tx + ttW + 6 > r.width) tx = Math.max(4, best.x - ttW - 12);
      if (ty < 4) ty = 4;
      tt.style.left = tx + "px"; tt.style.top = ty + "px"; tt.classList.add("visible");
    } else {
      cv.style.cursor = "crosshair"; tt.classList.remove("visible");
    }
  });
  cv.addEventListener("pointerleave", () => { hoverPt = null; tt.classList.remove("visible"); });
  cv.addEventListener("click", e => {
    const { best } = findNearestPt(e.clientX, e.clientY);
    const target = best || hoverPt;
    if (target) { tt.classList.remove("visible"); hoverPt = null; openInspector(target.d.id); }
  });
  window.addEventListener("resize", () => { if (state.vizTab === "scatter") renderChart(); });

  document.getElementById("btnExportCsv").addEventListener("click", () => {
    const hdr = ["Источник","Модель","Бренд","MPN","Индекс","Цена_KZT","Цена_USD","Диагональ","Разрешение","PPI","Гц","Матрица","Отклик_мс","Яркость","HDR","БП","Порты","Ссылка_Kaspi"];
    const rows = [hdr.map(csvCell).join(",")];
    for (const d of getSorted()) {
      rows.push([
        d.src, d.n, d.b, d.mpn, d.idx, d.pk || "", d.pu || "", d.diag, `${d.w}x${d.h}`, d.ppi, d.hz,
        d.plbl, d.rt != null ? d.rt : "", d.br || "", d.hdr, d.psu, d.c4, safeUrl(d.ku)
      ].map(csvCell).join(","));
    }
    const blob = new Blob(["\uFEFF" + rows.join("\n")], { type: "text/csv;charset=utf-8;" });
    const blobUrl = URL.createObjectURL(blob);
    const a = document.createElement("a"); a.href = blobUrl; a.download = `unified_monitors_${state.srcFilter}_${state.preset}.csv`; a.click();
    setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);
  });

  renderWeights();
  applyAll();
}

boot();
</script>
</body>
</html>
"""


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


def build_global_monitors_dashboard(records: list[dict[str, Any]], meta: dict[str, Any], out_path: Path = STUDIO_DIR / "global_monitors.html") -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wire = [_compact_record_for_html(r) for r in records]
    replacements = {
        "__DATA_JSON__": _safe_json_for_script(wire),
        "__META_JSON__": _safe_json_for_script(meta),
        "__PRESETS_JSON__": _safe_json_for_script(PRESETS),
        "__SCORE_LABELS_JSON__": _safe_json_for_script(SCORE_LABELS),
        "__METHODOLOGY_JSON__": _safe_json_for_script(get_methodology("global_monitors")),
    }
    pat = re.compile("|".join(re.escape(k) for k in replacements))
    html_str = pat.sub(lambda m: replacements[m.group(0)], DASHBOARD_TEMPLATE)
    out_path.write_text(html_str, encoding="utf-8")
    print(f"[global_monitors] Built dashboard: {out_path} ({len(html_str):,} bytes, {len(records):,} models)")
    return out_path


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
    build_global_monitors_dashboard(records, meta)
    print(
        f"[global_monitors] DONE: total={meta['clean_total']:,} "
        f"(global_only={meta['global_only_count']:,}, matched_both={meta['matched_both_count']:,}, kaspi_cn_only={meta['kaspi_only_count']:,}) | "
        f"pareto_kzt={meta['pareto_kzt_count']}, pareto_usd={meta['pareto_usd_count']}"
    )


if __name__ == "__main__":
    main()

import json
import math
import os
import re
from collections import Counter

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import numpy as np
import pandas as pd

INPUT_JSONL = "kaspi_monitors_raw.jsonl"
DNS_INPUT_JSONL = "data/dns_monitors_raw.jsonl"
PSU_CACHE_JSONL = "data/monitors_psu_cache.jsonl"
OUT_CSV = "kaspi_monitors_analysis.csv"
OUT_XLSX = "kaspi_monitors_analysis.xlsx"
OUT_PARETO_CSV = "kaspi_monitors_pareto.csv"
OUT_CHART = "kaspi_monitors_pareto.png"
OUT_AUDIT = "kaspi_monitors_audit.json"

# Official datasheet-verified PSU architecture (brand_lower, regex on title, psu_type)
# Used ONLY when Kaspi left `monitors*power supply unit` empty and gave no DC-in/text clue.
VERIFIED_PSU_RULES: list[tuple[str | None, re.Pattern, str]] = [
    # Apple
    ("apple", re.compile(r"studio\s*display|pro\s*display\s*xdr", re.I), "встроенный"),
    # GIGABYTE (verified: MO27U2/M27Q3/M27Q/M28U/M32U/FO27Q/FO32U2 = internal; GS24F14A = external)
    ("gigabyte", re.compile(r"\bgs24f14a\b", re.I), "внешний"),
    ("gigabyte", re.compile(r"\b(mo27u2|m27q3|m27q|m28u|m32u|m32q|fo27q[23]|fo32u2|g24f|g27f|g27q)\b", re.I), "встроенный"),
    # Lenovo (PSREF: Legion desktop & ThinkVision desktop monitors = internal)
    ("lenovo", re.compile(r"legion|thinkvision|\bn27p\b|67c3gac4kz|67d1gac1eu|68c5gac4eu|68f9gac4eu|69d0gacbeu", re.I), "встроенный"),
    # DELL (UltraSharp U, P-series, E-series, Alienware QD-OLED = internal)
    ("dell", re.compile(r"\b(u\d{4}[a-z]*|p\d{4}[a-z]*|e\d{4}[a-z]*|aw2725d[f]?|aw3225qf|aw3423dw[f]?|aw3425dw)\b", re.I), "встроенный"),
    # ASUS (verified 2025/2026 ROG/TUF/ProArt = internal; XG259QNS = external)
    ("asus", re.compile(r"\bxg259qns\b", re.I), "внешний"),
    ("asus", re.compile(r"\b(xg27ucdmg|xg27acmes|xg27ucgr|xg27ucg|xg27jcg|vg27uqel5a|vg34wqml5a|vg259qmrl5a|proart|pa\d{3}[a-z]*)\b", re.I), "встроенный"),
    # MSI (verified: QD-OLED MPG/MAG 271/321/491 + MAG 255XF = internal)
    ("msi", re.compile(r"\b(mag\s*255xf|mag255xf|271qpx|271qrx|321urx|321upx|321up\b|321curx|491cqp)\b", re.I), "встроенный"),
    # AOC (verified: G4 series, AG276FK, Q27G3XMN, Q27G40XMN = internal)
    ("aoc", re.compile(r"\b(25g4sxu|25g4k|24g4|27g4|ag276fk|q27g3xmn|q27g40xmn)\b", re.I), "встроенный"),
    # Acer (verified: Nitro VG270K)
    ("acer", re.compile(r"\bvg270k", re.I), "встроенный"),
    # Iiyama (desktop ProLite / G-Master = internal; 17 internal / 0 external on Kaspi)
    ("iiyama", re.compile(r"prolite|g-master|gb\d{4}|g\d{4}|xub\d{4}|xu\d{4}|xb\d{4}", re.I), "встроенный"),
    # Xiaomi / Redmi (verified: slim A/G/G Pro/G34WQ/X27G series use external 12V/24V DC adapter)
    ("xiaomi", re.compile(r"\b(a22i|a24i|a27i|a27ui?|g24i?|g25i|g27i|g27qi?|g27u|g\s*pro\s*27[iqu]?|g\s*pro\s*32u|g34wqi?|x27g|p27qda|p27qdc|p27uda|p27ueb|p24qea|p25feb|a24fda|c34wqda|p32uea)\b", re.I), "внешний"),
    # TITAN ARMY (verified: P275MR / P276MS / P275MS / P245MS use external 19V/24V DC brick)
    ("titan army", re.compile(r"\b(p275mr|p276ms|p275ms|p245ms)\b", re.I), "внешний"),
    # Samsung (verified: Odyssey G3/G4/G7 40"/OLED G5/G6/G8/G9 = external adapter)
    ("samsung", re.compile(r"\b(ls25bg400|ls27bg400|ls24dg300|ls24dg302|ls40fg756|lc24rg50|ls27dg60|ls27dg61|ls32dg80|ls34bg85|ls49cg93|ls49cg95|odyssey\s*oled)\b", re.I), "внешний"),
    # LG (verified: 26WQ500 and UltraGear external brick)
    ("lg", re.compile(r"\b(26wq500|24gn\d|27gn\d|27gp\d|27gr\d|27gs\d|27gx\d|32gs\d|34gn\d|45gx\d)\b", re.I), "внешний"),
]


def _norm_mkey(k: str) -> str:
    return re.sub(r"\s+", " ", str(k or "").lower().replace("ё", "е")).strip()


def _mspec(r: dict, *keys: str) -> str:
    """Read first non-empty value from top-level monitor dict or store specs_by_name / specs (exact, then ё/case/space-normalized)."""
    by_name = r.get("specs_by_name") or {}
    by_code = r.get("specs") or {}
    for k in keys:
        v = r.get(k)
        if v not in (None, ""):
            return str(v).strip()
        if k in by_name and by_name[k] not in (None, ""):
            return str(by_name[k]).strip()
        if k in by_code and by_code[k] not in (None, ""):
            return str(by_code[k]).strip()
    norm_top = {_norm_mkey(nk): nv for nk, nv in r.items() if nv not in (None, "") and not isinstance(nv, (dict, list))}
    norm_name = {_norm_mkey(nk): nv for nk, nv in by_name.items() if nv not in (None, "")}
    norm_code = {_norm_mkey(nk): nv for nk, nv in by_code.items() if nv not in (None, "")}
    for k in keys:
        kl = _norm_mkey(k)
        for src in (norm_top, norm_name, norm_code):
            if kl in src:
                return str(src[kl]).strip()
    return ""


def _parse_diag_inch(val: str | None) -> float | None:
    if not val:
        return None
    s = str(val)
    m_in = re.search(r"(\d+(?:[.,]\d+)?)\s*[″\"']", s)
    if m_in:
        return float(m_in.group(1).replace(",", "."))
    return parse_float(s)


def _parse_weight_kg(val: str | None) -> float | None:
    if not val:
        return None
    s = str(val)
    m_stand = re.search(r"(\d+(?:[.,]\d+)?)\s*кг\s*-\s*с\s*подставк", s, re.I)
    if m_stand:
        return float(m_stand.group(1).replace(",", "."))
    return parse_float(s)


def _is_yes(val: str | None) -> bool:
    if not val:
        return False
    vl = str(val).strip().lower()
    return vl in ("true", "есть", "да", "1")


def detect_psu_info(r: dict, cache_rec: dict | None, device_class: str) -> tuple[str, str, str, float | None]:
    """
    Determine monitor power supply type honestly with explicit source attribution.
    Returns: (psu_type, psu_source, power_consumption_str, weight_kg)
    """
    c = cache_rec or {}
    store = str(r.get("store") or "Kaspi.kz")
    store_src = store if store != "Kaspi.kz" else "Kaspi"
    psu_raw = str(c.get("psu_raw") or _mspec(r, "Расположение блока питания", "psu_raw") or "").strip()
    pwr_raw = str(
        c.get("power_consumption_raw")
        or _mspec(r, "Потребляемая мощность при работе", "Потребляемая мощность (максимальная), Вт", "Потребление энергии, Вт", "Потребляемая мощность")
        or ""
    ).strip()
    wt_raw = str(
        c.get("weight_raw")
        or _mspec(r, "Вес монитора с подставкой", "Вес с подставкой, кг", "Вес с подставкой", "Вес изделия", "Вес монитора без подставки", "Вес, кг", "Вес")
        or ""
    ).strip()
    iface = str(
        c.get("interfaces_raw")
        or _mspec(r, "Тип, версия и количество видеоразъемов", "interfaces_raw", "Интерфейс подключения", "Интерфейс", "Входы")
        or ""
    ).strip()
    add = str(c.get("additionally_raw") or r.get("additionally_raw") or _mspec(r, "Дополнительно", "Особенности") or "").strip()
    desc = str(c.get("description") or "").strip()
    specs = c.get("specs") or {}
    wt_kg = _parse_weight_kg(wt_raw)
    if wt_kg is not None and (wt_kg < 0.3 or wt_kg > 50):
        wt_kg = None

    # 1. Direct Kaspi/DNS factory specification field
    pr_low = psu_raw.lower()
    if "встроен" in pr_low:
        return "встроенный", store_src, pwr_raw, wt_kg
    if "внешн" in pr_low:
        return "внешний", store_src, pwr_raw, wt_kg

    # 2. Direct clues in other Kaspi fields (interfaces, power, additionally, description)
    specs_blob = " | ".join(f"{k}: {v}" for k, v in specs.items())
    desc_clean = re.sub(r"<[^>]+>", " ", desc)
    txt = f"{iface} | {pwr_raw} | {add} | {desc_clean} | {specs_blob}".lower()
    if re.search(r"встроенн\w*\s+(?:блок\w*\s+питан|бп\b)|internal\s+power\s+supply", txt):
        return "встроенный", "Kaspi (описание)", pwr_raw, wt_kg
    if re.search(r"внешн\w*\s+(?:блок\w*\s+питан|бп\b|адаптер)|external\s+power\s+(?:supply|adapter)", txt):
        return "внешний", "Kaspi (описание)", pwr_raw, wt_kg
    # Strip USB-C / PD power delivery clauses so "USB-C PD 20V/5A" is never misread as external DC-in brick!
    txt_no_pd = re.sub(r"(?:usb[\-\s]?c|type[\-\s]?c|power\s*delivery|\bpd\b|зарядк\w*)[^|.;\n]{0,45}", " ", txt)
    if re.search(r"\bdc[\s\-]?in\b|разъем\w*\s+питан\w*\s*\(dc|разъём\w*\s+питан\w*\s*\(dc|\bdc\s*(?:12|19|20|24)\s*[вv]|(?:12|19|20|24)\s*[вv]\s*[/,]\s*\d", txt_no_pd):
        return "внешний", "Kaspi (DC-in)", pwr_raw, wt_kg
    if re.search(r"адаптер\w*\s+питан|блок\w*\s+питан\w*\s+в\s+комплект|сетев\w*\s+адаптер", txt):
        return "внешний", "Kaspi (описание)", pwr_raw, wt_kg

    # 3. Portable monitors are powered externally (USB-C / external brick)
    if device_class == "portable":
        return "внешний", "Портативный (USB-C)", pwr_raw, wt_kg

    # 4. Verified manufacturer datasheet rules (exact model/series match)
    brand_low = str(r.get("brand") or "").strip().lower()
    title = str(r.get("title") or "")
    for rule_brand, pat, psu_val in VERIFIED_PSU_RULES:
        if rule_brand and brand_low != rule_brand:
            continue
        if pat.search(title):
            return psu_val, "Спецификация", pwr_raw, wt_kg

    return "не указано", "Не указано", pwr_raw, wt_kg

# Known verified Mini-LED models in the catalog where Kaspi only filled "IPS" or "VA"
MINILED_MODEL_PATTERNS = [
    r"mini[\s\-]?led",
    r"локальн\w*\s+затемн",
    r"local\s+dimming",
    r"g\s*pro\s*27",
    r"g\s*pro\s*32",
    r"p275m",
    r"p276ms",
    r"p245m",
    r"p326m",
    r"27a6mr",
    r"m34e7s",
    r"x30mv",
    r"276qrm",
    r"276ura",
    r"xv275k",
    r"ag274qzm",
    r"pa27ucx",
    r"predator\s*z57",
    r"\b25p1a\b",
    r"\b27p2a\b",
    r"ffalcon\s*[qf]6",
    r"mfep4ru/a",
    r"q27g3xmn",
    r"q27g40xmn",
    r"274updf",
    r"274urdfw",
]
MINILED_REGEX = re.compile("|".join(MINILED_MODEL_PATTERNS), re.IGNORECASE)

# Entry-level Mini-LED (fewer zones / 450-600 nits) vs High-zone HDR1000+ Mini-LED
ENTRY_MINILED_REGEX = re.compile(r"\b25p1a\b|\b27p2a\b|ffalcon\s*[qf]6|xt2760s|276qrm|276ura", re.IGNORECASE)

# Known 4th-gen Tandem WOLED / high-brightness MLA WOLED
TANDEM_OLED_REGEX = re.compile(r"27gx700a|27gx790b|276qrdy54", re.IGNORECASE)

# Known IPS Black / 2000:1 IPS work monitors
IPS_BLACK_REGEX = re.compile(r"ips[\s\-]?black|u2724d|u2725qe|u3225qe|u3425we|u3824dw|rv200\s*pro", re.IGNORECASE)

# Known Dual-Mode models where Kaspi often puts secondary (lower-res) Hz into refresh_rate_raw
# tuple: (pattern, native_hz_at_full_res, dual_mode_hz, dual_mode_label)
KNOWN_DUAL_MODE = [
    (re.compile(r"xt2760s", re.I), 240, 400, "QHD 240 Гц / HD 400 Гц"),
    (re.compile(r"vg27uqel5a", re.I), 80, 310, "4K 80 Гц / FHD 310 Гц"),
    (re.compile(r"ls27fg706", re.I), 180, 360, "4K 180 Гц / FHD 360 Гц"),
    (re.compile(r"xg27ucgr", re.I), 160, 485, "4K 160 Гц / FHD 485 Гц"),
    (re.compile(r"27g810a", re.I), 180, 360, "4K 180 Гц / FHD 360 Гц"),
    (re.compile(r"90lm0ck0", re.I), 160, 324, "4K 160 Гц / FHD 324 Гц"),
    (re.compile(r"xg27jcg|rog\s*strix\s*5k|90lm0d70", re.I), 180, 330, "5K 180 Гц / QHD 330 Гц"),
    (re.compile(r"32gs95uv", re.I), 240, 480, "4K 240 Гц / FHD 480 Гц"),
    (re.compile(r"xg32ucwg", re.I), 165, 330, "4K 165 Гц / FHD 330 Гц"),
    (re.compile(r"27gx790b", re.I), 540, 720, "QHD 540 Гц / HD 720 Гц"),
    (re.compile(r"276qrdy54", re.I), 540, 720, "QHD 540 Гц / HD 720 Гц"),
    (re.compile(r"272urdf", re.I), 160, 320, "4K 160 Гц / FHD 320 Гц"),
    (re.compile(r"321upd|275upd", re.I), 144, 288, "4K 144 Гц / FHD 288 Гц"),
    (re.compile(r"276ura18", re.I), 180, 360, "4K 180 Гц / FHD 360 Гц"),
    (re.compile(r"g\s*pro\s*27u|g\s*pro\s*32u|g27u\b", re.I), 160, 320, "4K 160 Гц / FHD 320 Гц"),
    (re.compile(r"45gx950a", re.I), 165, 330, "5K2K 165 Гц / WFHD 330 Гц"),
    (re.compile(r"vg34wq5a|90lm0ci1", re.I), 200, 400, "UWQHD 200 Гц / HD 400 Гц"),
    (re.compile(r"274u[rp]dfw?\s*e16m", re.I), 160, 320, "4K 160 Гц / FHD 320 Гц"),
    (re.compile(r"pg32ucdp", re.I), 240, 480, "4K 240 Гц / FHD 480 Гц"),
    (re.compile(r"\bxg27ucg\b(?!r)", re.I), 160, 320, "4K 160 Гц / FHD 320 Гц"),
]

# Known Kaspi spec corrections verified against manufacturer datasheets
KNOWN_SPEC_FIXES = {
    # Samsung Odyssey OLED G5 (G50SF): Kaspi listed HDMI 144Hz, DP is 180Hz (even stated in additionally_raw)
    "149547957": {"native_hz": 180.0, "flag": "dp_hz_corrected"},
    # Lenovo N27p (67C3GAC4KZ): Kaspi mistakenly listed 100Hz & omitted USB-C 65W PD
    "140265641": {"native_hz": 60.0, "add_usbc": True, "pd_watts": 65, "flag": "datasheet_corrected"},
}

ESTABLISHED_BRANDS = {
    "lg", "samsung", "dell", "asus", "msi", "gigabyte", "acer", "aoc", "philips",
    "benq", "lenovo", "hp", "xiaomi", "viewsonic", "iiyama", "apple", "huawei",
    "sony", "tcl", "hkc", "titan army", "koorui", "ktc", "eizo", "nec", "asrock",
}


def parse_float(val: str | None) -> float | None:
    if not val:
        return None
    m = re.search(r"(\d+(?:[.,]\d+)?)", str(val))
    if not m:
        return None
    return float(m.group(1).replace(",", "."))


def parse_resolution(val: str | None) -> tuple[int | None, int | None]:
    if not val:
        return None, None
    m = re.search(r"(\d{3,4})\s*[xхXХ×]\s*(\d{3,4})", str(val))
    if not m:
        return None, None
    w, h = int(m.group(1)), int(m.group(2))
    if w < 640 or h < 480:
        return None, None
    return w, h


def parse_contrast(val: str | None) -> float | None:
    if not val:
        return None
    s = str(val).replace(" ", "").replace("\xa0", "")
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*:\s*1", s)
    if m:
        c = float(m.group(1).replace(",", "."))
    else:
        c = parse_float(s)
    if c is None or c < 100:
        return None
    return min(c, 1_500_000.0)


def classify_device(
    r: dict,
    diag: float | None,
    w: int | None,
    h: int | None,
    cache_rec: dict | None = None,
) -> str:
    title_low = str(r.get("title") or "").lower()
    add_low = str(r.get("additionally_raw") or "").lower()
    brand_low = str(r.get("brand") or "").lower()
    is_port_raw = str(r.get("portable_raw") or "").lower() == "true"

    # POS / CCTV / Digital Signage
    if "posiflex" in title_low or "posiflex" in brand_low:
        return "commercial"
    if any(b in brand_low or b in title_low for b in ("hikvision", "unv", "uniview", "dahua")):
        if (diag and diag >= 43) or (w and w <= 1920 and diag and diag >= 40) or "ds-d50" in title_low or "mw-lc" in title_low or "mw32" in title_low or "dhi-ldv" in title_low or "dhi-lm55" in title_low:
            return "commercial"
    if diag and diag >= 50 and not re.search(r"predator\s*z57|odyssey|ark|oled|49\"", title_low):
        # 50"+ signage/conference panels (except 57" Predator Z57 etc.)
        if any(k in title_low for k in ("lh6560", "p5525qc", "210-bjkj", "210-bqzx", "f400", "u3-1v0s", "hai400")):
            return "commercial"

    # Portable monitors (exclude 27" ASUS ZenScreen Smart MS27UC which is desktop)
    is_zenscreen_portable = "zenscreen" in title_low and (diag is None or diag < 22)
    if is_port_raw or is_zenscreen_portable or any(k in title_low for k in ("портатив", "portable", "arzopa", "uperfect", "sibolan")):
        return "portable"
    if diag is not None and diag <= 18.0:
        if "портатив" in add_low or "переносн" in add_low or "внешний монитор" in add_low or diag <= 16.5:
            return "portable"
        c = cache_rec or {}
        wt_raw = str(
            c.get("weight_raw")
            or _mspec(r, "Вес монитора с подставкой", "Вес с подставкой, кг", "Вес с подставкой", "Вес изделия", "Вес монитора без подставки", "Вес, кг", "Вес")
            or ""
        ).strip()
        wt_kg = _parse_weight_kg(wt_raw)
        if wt_kg is not None and 0.3 <= wt_kg <= 1.6:
            return "portable"
        pwr_low = str(
            c.get("power_consumption_raw")
            or _mspec(r, "Потребляемая мощность при работе", "Потребляемая мощность (максимальная), Вт", "Потребление энергии, Вт", "Потребляемая мощность")
            or ""
        ).lower()
        if re.search(r"\busb[\-\s]?c\b|\btype[\-\s]?c\b|\b3\s*[aа]\b|\b5\s*[vв]\b", f"{pwr_low} {add_low}"):
            return "portable"
    return "desktop"


def extract_ports_info(
    inputs: str | None,
    interfaces: str | None,
    additionally: str | None,
    title: str | None,
    force_usbc: bool = False,
    forced_pd: int | None = None,
    force_usbhub: bool = False,
    kvm_extra: str | None = None,
):
    combined = " ".join(filter(None, [inputs, interfaces])).lower()
    full_txt = " ".join(filter(None, [title, inputs, interfaces, additionally])).lower()
    tags = []
    score = 0.0

    has_hdmi = "hdmi" in combined or "hdmi" in full_txt
    has_dp = "displayport" in combined or bool(re.search(r"\bdp\b", combined)) or "display port" in full_txt
    has_usbc = force_usbc or any(k in full_txt for k in ("type-c", "type c", "usb-c", "usb c", "thunderbolt"))
    has_usbhub = force_usbhub or bool(re.search(r"usb\s*[23]|usb[\s\-]?хаб|usb[\s\-]?hub|downstream", full_txt)) or ("usb" in combined and not has_usbc)
    has_audio = any(k in combined for k in ("аудио", "jack", "3.5", "наушник", "audio"))
    # DNS keeps KVM inside specs_by_name["Дополнительно"] (additionally_raw is empty there) -> scan both
    has_kvm = bool(re.search(r"\bkvm\b", full_txt) or re.search(r"\bkvm\b", str(kvm_extra or "").lower()))

    pd_watts = forced_pd
    if pd_watts is None:
        m_pd = re.search(r"(?:pd|power\s*delivery|зарядк\w*).{0,18}?(\d{2,3})\s*(?:w|вт|ватт)", full_txt)
        if not m_pd:
            m_pd = re.search(r"type[\s\-]?c.{0,18}?(\d{2,3})\s*(?:w|вт|ватт)", full_txt)
        if m_pd:
            w_val = int(m_pd.group(1))
            if 15 <= w_val <= 240:
                pd_watts = w_val

    if has_hdmi:
        score += 25.0
        if re.search(r"hdmi\s*2\.1", full_txt):
            tags.append("HDMI 2.1")
        elif re.search(r"hdmi\s*2\.0", full_txt):
            tags.append("HDMI 2.0")
        else:
            tags.append("HDMI")
    if has_dp:
        score += 25.0
        if re.search(r"(?:display\s*port|dp)\s*2\.[01]", full_txt):
            tags.append("DisplayPort 2.1")
        elif re.search(r"(?:display\s*port|dp)\s*1\.4", full_txt):
            tags.append("DisplayPort 1.4")
        else:
            tags.append("DisplayPort")
    if has_usbc:
        score += 30.0
        tags.append(f"USB-C ({pd_watts}W)" if pd_watts else "USB-C")
    if has_usbhub:
        score += 10.0
        tags.append("USB-hub")
    if (pd_watts and pd_watts >= 60) or has_kvm:
        score += 10.0
    if has_kvm:
        tags.append("KVM")
    if has_audio:
        score += 5.0
        tags.append("Audio 3.5mm")
    if "vga" in combined or "d-sub" in combined:
        tags.append("VGA")
    if "dvi" in combined:
        tags.append("DVI")

    if not combined and not force_usbc:
        score = 20.0
    summary = ", ".join(tags) if tags else (inputs or interfaces or "")
    return {
        "ports": summary,
        "has_usbc": has_usbc,
        "has_usbhub": has_usbhub,
        "has_kvm": has_kvm,
        "pd_watts": pd_watts,
        "score_ports": min(score, 100.0),
    }


def score_stand(
    height_adj: str | None,
    pivot_90: str | None,
    wall_mount: str | None,
    swivel: str | None = None,
) -> tuple[str, float, bool, bool, bool, bool]:
    h = _is_yes(height_adj)
    p = _is_yes(pivot_90)
    sw = _is_yes(swivel)
    wm = str(wall_mount or "").strip()
    has_vesa = bool(wm and wm.lower() not in ("false", "нет", "none", "nan", "—", "-"))
    parts = []
    score = 15.0
    if h:
        score += 45.0
        parts.append("По высоте")
    if p:
        score += 25.0
        parts.append("Поворот 90°")
    if sw:
        score += 8.0
        parts.append("Поворотная")
    if not parts:
        parts.append("Только наклон")
    if has_vesa:
        score += 15.0
    return ", ".join(parts), min(score, 100.0), h, p, has_vesa, sw


def normalize_model_key(
    brand: str | None,
    title: str | None,
    diag: float | None,
    res: str | None,
    matrix_type: str,
    native_hz: float | None,
    height_adj: bool,
    has_usbc: bool,
) -> str | None:
    """Build a strict duplicate key so only truly identical Kaspi SKU cards are collapsed."""
    if not title or not brand or str(brand).lower() == "без бренда":
        return None
    s = str(title).lower()
    s = re.sub(r"^\s*\d+(?:[.,]\d+)?\s*[\"'дюйм]*", "", s)
    s = re.sub(
        r"\b(черный|белый|серый|серебристый|синий|красный|розовый|золотой|монитор|игровой|"
        r"gaming|monitor|display|black|white|silver|grey|gray|curved|led|oled|qd-oled|ips|va|"
        r"fast|rapid|mini|uhd|qhd|fhd|hd|2k|4k|5k|дюймовый|\+\s*подарок|2024|2025|2026|2027)\b",
        " ",
        s,
    )
    tokens = re.findall(r"[a-z0-9\-]{5,}", s)
    sku_tokens = [
        t for t in tokens
        if re.search(r"[a-z]", t)
        and re.search(r"\d", t)
        and not re.fullmatch(r"\d+(?:hz|ms|гц|мс|w|вт|bit|ppi)", t)
    ]
    if not sku_tokens:
        return None
    main_skus = [t for t in sku_tokens if not re.match(r"^(90lm|210-|um\.|6[0-9][a-z]{2}|ela\d)", t)]
    primary = main_skus[0] if main_skus else sku_tokens[0]
    primary = re.sub(r"(/01|/00|-b|-w|-ek|-eu|-ru)$", "", primary)
    if len(primary) < 5:
        return None
    b = re.sub(r"[^a-z0-9]", "", str(brand).lower())
    d_bucket = round(diag) if diag else 0
    hz_bucket = int(round(native_hz / 10.0) * 10) if native_hz else 0
    return f"{b}|{primary}|{d_bucket}|{res or ''}|{matrix_type}|{hz_bucket}|h{int(height_adj)}|c{int(has_usbc)}"


def assign_segment(row: dict) -> str:
    if row["device_class"] == "portable":
        return "Портативные"
    if row["device_class"] == "commercial":
        return "Инфопанели / POS"
    m = row["matrix_type"]
    res = row["resolution"] or ""
    diag = row["diagonal_inch"] or 0
    w = row["res_w"] or 0
    h = row["res_h"] or 0
    is_uw = (w > 0 and h > 0 and (w / h) >= 2.1)

    if m == "OLED":
        return "OLED"
    if m == "Mini-LED":
        return "Mini-LED"
    if is_uw:
        return "Ultrawide"
    if w >= 3840:
        return "4K / 5K"
    if res == "2560x1440":
        return '27" QHD' if 25 <= diag <= 29 else "QHD (прочие)"
    if res == "1920x1080" and 22 <= diag <= 25.5:
        return '24" FHD'
    return "Офис / Прочие"


def compute_pareto_frontier(df: pd.DataFrame, score_col: str = "monitor_index", eligible_mask: pd.Series | None = None) -> pd.Series:
    if eligible_mask is None:
        sub = df
    else:
        sub = df[eligible_mask]
    sorted_df = sub.sort_values(["price", score_col], ascending=[True, False])
    pareto_ids = set()
    max_index_so_far = -1.0
    for idx_label, row in sorted_df.iterrows():
        if row[score_col] > max_index_so_far:
            pareto_ids.add(idx_label)
            max_index_so_far = row[score_col]
    return df.index.isin(pareto_ids)


def main():
    records = []
    seen = set()
    with open(INPUT_JSONL, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            pid = str(rec["id"])
            if pid in seen:
                continue
            seen.add(pid)
            records.append(rec)

    kaspi_cnt = len(records)
    from analyzers.common import load_extra_store_raws

    extra_counts: dict[str, int] = {}
    for rec in load_extra_store_raws("monitors"):
        if rec.get("in_stock") is False or int(rec.get("price") or 0) <= 0:
            continue
        pid = str(rec.get("id"))
        if pid in seen:
            continue
        seen.add(pid)
        st_name = str(rec.get("store") or "DNS-Shop.kz")
        extra_counts[st_name] = extra_counts.get(st_name, 0) + 1
        records.append(rec)
    for st_name, cnt in extra_counts.items():
        print(f"Loaded {cnt} {st_name} monitor records via load_extra_store_raws")

    print(f"Loaded {len(records)} unique monitor records (Kaspi={kaspi_cnt}, extra={extra_counts})")
    psu_cache = {}
    try:
        with open(PSU_CACHE_JSONL, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    cr = json.loads(line)
                    cid = str(cr["id"])
                    if cid not in psu_cache or (cr.get("_ok") and not psu_cache[cid].get("_ok")):
                        psu_cache[cid] = cr
        print(f"Loaded {len(psu_cache)} PSU cache records from {PSU_CACHE_JSONL}")
    except FileNotFoundError:
        print(f"Warning: {PSU_CACHE_JSONL} not found; PSU info will rely on base fields/rules only.")
    audit_counts = Counter()
    audit_examples = {}

    def record_audit(flag: str, title: str, price: int, detail: str):
        audit_counts[flag] += 1
        audit_examples.setdefault(flag, [])
        if len(audit_examples[flag]) < 12:
            audit_examples[flag].append({"name": title, "price": int(price), "detail": detail})

    rows = []
    for r in records:
        price = r.get("price")
        if not price or price <= 0:
            continue
        pid = str(r["id"])
        cache_rec = psu_cache.get(pid)
        # Backfill failed initial scrape records (_ok=False) from verified PSU enrichment cache!
        if not r.get("_ok") and cache_rec and cache_rec.get("_ok") and cache_rec.get("specs"):
            cs = cache_rec["specs"]
            r = dict(r)
            r["_ok"] = True
            for rk, ck in (
                ("diagonal_raw", "monitors*display diagonal"),
                ("resolution_raw", "monitors*display resolution"),
                ("aspect_ratio_raw", "monitors*aspect ratio"),
                ("matrix_type_raw", "monitors*lcd type"),
                ("refresh_rate_raw", "monitors*max frequency"),
                ("brightness_raw", "monitors*brightness"),
                ("contrast_raw", "monitors*contrast ratio"),
                ("response_time_raw", "monitors*response time"),
                ("inputs_raw", "monitors*inputs #filter#"),
                ("interfaces_raw", "monitors*interfaces"),
                ("additionally_raw", "monitors*additionally"),
                ("curved_raw", "monitors*curved screen"),
                ("height_adj_raw", "monitors*height adjustment"),
                ("pivot_90_raw", "monitors*90 degrees rotation"),
                ("wall_mount_raw", "monitors*wall mount"),
                ("sync_tech_raw", "monitors*dynamic screen refresh technology"),
                ("portable_raw", "monitors*portable"),
            ):
                if not r.get(rk) and cs.get(ck):
                    r[rk] = cs[ck]
            audit_counts["backfilled_from_psu_cache"] += 1

        title = str(r.get("title") or "")
        brand = str(r.get("brand") or "")
        add_raw = str(r.get("additionally_raw") or "")
        flags = []

        # 1. Diagonal + cm-as-inch fix (handles Sulpak "27″ - 68,6 см", Shop.kz "Диагональ экрана, дюйм", Technodom "Диагональ, дюйм")
        diag = _parse_diag_inch(_mspec(r, "diagonal_raw", "Диагональ экрана (дюйм)", "Диагональ экрана, дюйм", "Диагональ, дюйм", "Диагональ (см)", "Диагональ"))
        if diag is not None and (diag < 7 or diag > 85):
            diag = None
        if diag is not None and 50 <= diag <= 70 and re.search(r"2293|22\b|24\b", title.lower()):
            old_d = diag
            diag = round(diag / 2.54, 1)
            flags.append("diag_cm_fixed")
            record_audit("diag_cm_fixed", title, price, f'{old_d}" → {diag}" (в карточке указаны сантиметры)')

        # 2. Resolution + typo / aspect-ratio sanity check
        w, h = parse_resolution(_mspec(r, "resolution_raw", "Максимальное разрешение", "Разрешение экрана", "Разрешение"))
        ar_raw = _mspec(r, "aspect_ratio_raw", "Соотношение сторон", "Формат")
        if (w, h) == (1980, 860) and "16:9" in ar_raw:
            w, h = 1920, 1080
            flags.append("res_typo_fixed")
            record_audit("res_typo_fixed", title, price, "1980×860 → 1920×1080 (опечатка Kaspi)")

        res_aspect_mismatch = False
        if w and h:
            ratio = w / h
            if "21:9" in ar_raw and ratio < 2.0:
                res_aspect_mismatch = True
                flags.append("res_aspect_mismatch")
                record_audit("res_aspect_mismatch", title, price, f"Конфликт: 21:9 при разрешении {w}×{h}")

        pixels = (w * h) if (w and h) else None
        ppi = (math.sqrt(w * w + h * h) / diag) if (w and h and diag and diag > 0) else None

        # 3. Device class (desktop / portable / commercial)
        device_class = classify_device(r, diag, w, h, cache_rec=cache_rec)
        if device_class == "portable":
            audit_counts["portable_separated"] += 1
        elif device_class == "commercial":
            audit_counts["commercial_separated"] += 1

        # 4. Raw refresh rate (prefer native max-res refresh rate from DNS/Shop.kz when available; allow up to 800Hz for 720Hz Dual-Mode!)
        hz_raw = parse_float(_mspec(
            r,
            "Частота при максимальном разрешении",
            "Частота при максимальном разрешении, Гц",
            "refresh_rate_raw",
            "Частота обновления экрана",
            "Максимальная частота обновления экрана",
            "Частота обновления кадров, Гц",
            "Частота обновления",
        ))
        if hz_raw is not None and (hz_raw < 30 or hz_raw > 800):
            hz_raw = None

        # 5. Matrix type + Fake OLED catch + Mini-LED rescue
        mat_raw = _mspec(r, "Тип матрицы (подробно)", "matrix_type_raw", "Тип матрицы")
        mat_upper = mat_raw.upper()
        full_text = f"{title} | {mat_raw} | {add_raw}"
        # Explicit factory Mini-LED claim (DNS/Technodom/Sulpak: backlight type / matrix / additionally) is NOT a heuristic rescue
        factory_miniled = bool(re.search(
            r"mini[\s\-]?led",
            " | ".join([
                _mspec(r, "Тип подсветки экрана", "Подсветка матрицы", "Тип подсветки"),
                mat_raw,
                _mspec(r, "Тип матрицы"),
                _mspec(r, "Дополнительно", "Особенности"),
            ]),
            re.IGNORECASE,
        ))

        matrix_type = "Не указано"
        matrix_sub = ""

        if "OLED" in mat_upper:
            # Flag suspected fake desktop OLED purely from technical contradictions (zero price thresholds)
            inputs_blob = " ".join(filter(None, [
                _mspec(r, "inputs_raw", "Видеоразъемы", "Интерфейс подключения", "Интерфейс", "Входы"),
                r.get("interfaces_raw"),
                (cache_rec or {}).get("interfaces_raw"),
            ]))
            has_vga_port = bool(re.search(r"\bvga\b|d[\s\-]?sub", inputs_blob, re.IGNORECASE))
            has_lcd_mat_conflict = bool(re.search(r"\b(tn|va|mva|pls|ips)\b", mat_upper))
            low_hz_small = bool(hz_raw is not None and hz_raw <= 60 and diag is not None and diag < 24.0)
            if device_class != "portable" and (has_vga_port or low_hz_small or has_lcd_mat_conflict):
                reason_parts = []
                if has_vga_port:
                    reason_parts.append("VGA/D-Sub")
                if low_hz_small:
                    reason_parts.append(f"{diag}\"/{int(hz_raw)} Гц")
                if has_lcd_mat_conflict:
                    reason_parts.append(f"конфликт матрицы «{mat_raw}»")
                flags.append("fake_oled_fixed")
                record_audit("fake_oled_fixed", title, price, f"Подозрительный OLED ({', '.join(reason_parts)}) — отсеяно в доверии")
            matrix_type = "OLED"
            if TANDEM_OLED_REGEX.search(full_text):
                matrix_sub = "Tandem WOLED"
            elif "QD-OLED" in full_text.upper() or "QD OLED" in full_text.upper():
                matrix_sub = "QD-OLED"
            elif "WOLED" in full_text.upper():
                matrix_sub = "WOLED"
            else:
                matrix_sub = "OLED"
        elif "MINI" in mat_upper and "LED" in mat_upper:
            matrix_type = "Mini-LED"
            matrix_sub = "Mini-LED VA" if "VA" in mat_upper else "Mini-LED IPS"
        else:
            if "IPS" in mat_upper or "PLS" in mat_upper or "AHVA" in mat_upper:
                matrix_type = "IPS"
                if IPS_BLACK_REGEX.search(full_text):
                    matrix_sub = "IPS Black"
                elif "FAST" in full_text.upper() or "RAPID" in full_text.upper() or "NANO" in full_text.upper():
                    matrix_sub = "Fast IPS"
                else:
                    matrix_sub = "IPS"
            elif "VA" in mat_upper or "MVA" in mat_upper:
                matrix_type = "VA"
                matrix_sub = "Rapid VA" if "RAPID" in full_text.upper() else "VA"
            elif "TN" in mat_upper:
                matrix_type = "TN"
                matrix_sub = "TN"
            elif mat_raw.strip():
                matrix_type = mat_raw.strip()
                matrix_sub = matrix_type

            # Rescue hidden Mini-LED models that Kaspi labeled as plain IPS / VA
            if device_class == "desktop" and (factory_miniled or MINILED_REGEX.search(full_text)):
                # Guard against false positive XTREON XT2769VD (no mini-led) or AOC U27U3CV
                if factory_miniled or "xt2769vd" not in title.lower():
                    base_mat = matrix_type if matrix_type in ("IPS", "VA") else "IPS"
                    matrix_type = "Mini-LED"
                    matrix_sub = f"Mini-LED {base_mat}"
                    if not factory_miniled:
                        flags.append("miniled_rescued")
                        record_audit("miniled_rescued", title, price, f"Был «{mat_raw or 'пусто'}» → Mini-LED ({base_mat})")

        # 6. Dual-Mode detection & native Hz extraction
        native_hz = hz_raw
        dual_mode_hz = None
        dual_mode_label = ""
        is_dual_mode = False

        for pat, nat_h, dm_h, dm_lbl in KNOWN_DUAL_MODE:
            if pat.search(title):
                is_dual_mode = True
                native_hz = float(nat_h)
                dual_mode_hz = float(dm_h)
                dual_mode_label = dm_lbl
                if hz_raw is None or abs(hz_raw - nat_h) > 15:
                    flags.append("dual_mode_normalized")
                    record_audit("dual_mode_normalized", title, price, f"Kaspi {hz_raw or '—'} Гц → нативные {nat_h} Гц ({dm_lbl})")
                break

        if not is_dual_mode and w and w >= 3840 and hz_raw and hz_raw > 240:
            is_dual_mode = True
            dual_mode_hz = hz_raw
            native_hz = round(hz_raw / 2.0)
            dual_mode_label = f"Натив ~{int(native_hz)} Гц / Dual {int(dual_mode_hz)} Гц"
            flags.append("dual_mode_normalized")
            record_audit("dual_mode_normalized", title, price, f"4K/5K при {int(hz_raw)} Гц → нативные ~{int(native_hz)} Гц")

        # Apply verified datasheet overrides
        spec_fix = KNOWN_SPEC_FIXES.get(pid)
        if spec_fix:
            if "native_hz" in spec_fix:
                old_hz = native_hz
                native_hz = spec_fix["native_hz"]
                flags.append(spec_fix["flag"])
                record_audit(spec_fix["flag"], title, price, f"Частота {old_hz} → {native_hz} Гц (по спецификации)")

        # 7. Brightness sanitization + OLED SDR/HDR separation
        bright_raw = parse_float(_mspec(r, "brightness_raw", "Яркость", "Яркость матрицы, кд/м²", "Яркость, кд/м2", "Яркость (Кд)"))
        if bright_raw is not None and (bright_raw < 80 or bright_raw > 2500):
            bright_raw = None
        bright_clean = bright_raw
        brightness_mode = "SDR"

        has_hdr1000_claim = bool(re.search(r"display\s*hdr\s*1000|hdr\s*1000|\bxdr\b|mini[\s\-]?led|up3221q", full_text, re.IGNORECASE))
        cr_raw_for_bright = parse_contrast(_mspec(r, "contrast_raw", "Контрастность", "Статическая контрастность"))
        if (
            matrix_type not in ("OLED", "Mini-LED")
            and bright_clean is not None
            and bright_clean >= 1000
            and not has_hdr1000_claim
            and (
                (native_hz is not None and native_hz <= 75)
                or (cr_raw_for_bright is not None and cr_raw_for_bright >= 100_000)
            )
        ):
            flags.append("fake_brightness_fixed")
            record_audit("fake_brightness_fixed", title, price, f"Подозрительная яркость {int(bright_clean)} нит на LCD без HDR1000/Mini-LED — отсеяно в доверии")
        elif matrix_type == "OLED" and bright_clean is not None and bright_clean >= 600:
            brightness_mode = "HDR-пик"
            flags.append("oled_hdr_peak_normalized")
            record_audit("oled_hdr_peak_normalized", title, price, f"В карточке HDR-пик {int(bright_clean)} нит (нормализовано к SDR OLED)")
        elif matrix_type == "Mini-LED" and bright_clean is not None and bright_clean >= 600:
            brightness_mode = "HDR-пик"

        # 8. Contrast sanitization
        contrast_raw = parse_contrast(_mspec(r, "contrast_raw", "Контрастность", "Статическая контрастность"))
        contrast_clean = contrast_raw
        if matrix_type == "OLED":
            if contrast_clean is None or contrast_clean < 50_000:
                contrast_clean = 1_500_000.0
        elif matrix_type != "Mini-LED" and contrast_clean is not None and contrast_clean > 10_000:
            old_cr = contrast_clean
            contrast_clean = 3000.0 if matrix_type == "VA" else 1000.0
            flags.append("dynamic_contrast_fixed")
            record_audit("dynamic_contrast_fixed", title, price, f"Динамич. контраст {int(old_cr):,}:1 → статика {int(contrast_clean)}:1".replace(",", " "))

        # 9. Response time
        resp = parse_float(_mspec(
            r,
            "response_time_raw",
            "Время отклика пикселя (GtG)",
            "Время отклика пикселя",
            "Время отклика пикселя (MPRT)",
            "Мин. время отклика пикселя, мс",
            "Время отклика, мс",
            "Время отклика матрицы MPRT, мс",
            "Время отклика",
        ))
        if resp is not None and (resp <= 0 or resp > 50):
            resp = None

        # 10. Ports & Stand (include DNS/Technodom/Shop.kz/Sulpak factory specs!)
        dns_video_ifaces = " ".join(filter(None, [
            _mspec(r, "Тип, версия и количество видеоразъемов", "Видеоразъемы", "Интерфейс подключения", "Интерфейс", "Входы"),
            _mspec(r, "Выходы"),
            _mspec(r, "USB разъемы"),
            _mspec(r, "Прочие разъемы"),
            _mspec(r, "Аудио разъемы"),
        ]))
        cache_ifaces = " ".join(filter(None, [
            dns_video_ifaces,
            r.get("interfaces_raw"),
            (cache_rec or {}).get("interfaces_raw"),
            ((cache_rec or {}).get("specs") or {}).get("monitors*inputs"),
        ]))
        dns_pd_flag = _is_yes(_mspec(r, "Поддержка USB Power Delivery"))
        dns_pd_w_num = parse_float(_mspec(r, "Мощность зарядки USB Power Delivery"))
        dns_pd_w = int(round(dns_pd_w_num)) if (dns_pd_w_num and 15 <= dns_pd_w_num <= 240) else None
        dns_usbhub_flag = _is_yes(_mspec(r, "USB-концентратор"))
        forced_pd_val = (spec_fix.get("pd_watts") if (spec_fix and spec_fix.get("pd_watts")) else dns_pd_w)
        ports_info = extract_ports_info(
            _mspec(r, "inputs_raw", "Видеоразъемы", "Интерфейс подключения", "Интерфейс", "Входы"),
            cache_ifaces,
            r.get("additionally_raw") or (cache_rec or {}).get("additionally_raw") or _mspec(r, "Дополнительно", "Особенности"),
            title,
            force_usbc=bool((spec_fix and spec_fix.get("add_usbc")) or dns_pd_flag or dns_pd_w),
            forced_pd=forced_pd_val,
            force_usbhub=dns_usbhub_flag,
            kvm_extra=_mspec(r, "Дополнительно", "Особенности"),
        )
        vesa_raw = _mspec(r, "Размер VESA", "Формат крепления VESA", "Стандарт крепления VESA", "Крепление на стену", "wall_mount_raw")
        vesa_size = vesa_raw if (vesa_raw and vesa_raw.lower() not in ("false", "нет", "none", "nan", "—", "-")) else ""
        pos_adj = _mspec(r, "Регулировка положения экрана").lower()
        height_cm_val = parse_float(_mspec(r, "Регулировка по высоте, см"))
        height_adj_val = _mspec(r, "Регулировка по высоте", "height_adj_raw") or ("да" if ("высот" in pos_adj or (height_cm_val is not None and height_cm_val > 0)) else "")
        pivot_adj_val = _mspec(r, "Поворот на 90° (портретный режим)", "pivot_90_raw") or ("да" if ("портрет" in pos_adj or "pivot" in pos_adj or "90" in pos_adj) else "")
        swivel_adj_val = _mspec(r, "Поворотная подставка") or ("да" if re.search(r"поворот(?!\s*(?:на\s*)?90)", pos_adj) else "")
        stand_str, stand_score, has_height, has_pivot, has_vesa, has_swivel = score_stand(
            height_adj_val,
            pivot_adj_val,
            vesa_raw,
            swivel_adj_val,
        )
        psu_type, psu_source, power_consumption, weight_kg = detect_psu_info(r, cache_rec, device_class)
        if psu_type == "встроенный":
            audit_counts["psu_internal_found"] += 1
        elif psu_type == "внешний":
            audit_counts["psu_external_found"] += 1
        if psu_source.startswith("Kaspi") or psu_source in ("DNS-Shop.kz", "Technodom.kz", "Shop.kz", "Sulpak.kz"):
            audit_counts["psu_explicit_kaspi"] += 1
        elif psu_type in ("встроенный", "внешний"):
            audit_counts["psu_inferred_spec"] += 1

        # 11. Compute orthogonal sub-scores (0..100)
        missing_count = sum(x is None for x in (diag, pixels, native_hz, bright_clean, resp))
        if diag is None:
            flags.append("missing_diag")
        if pixels is None:
            flags.append("missing_res")
        if native_hz is None:
            flags.append("missing_hz")
        if bright_clean is None:
            flags.append("missing_brightness")
        if resp is None:
            flags.append("missing_response_time")
        if not r.get("_ok"):
            flags.append("scrape_incomplete")
            record_audit("scrape_incomplete", title, price, "Карточка характеристик не прогрузилась при парсинге")

        # 11a. Clarity (Resolution + PPI) — conservative fill = 1920x1080 / 92 PPI
        pix_v = float(np.clip(pixels if pixels else 1920 * 1080, 1366 * 768, 5120 * 2880))
        pix_sc = (math.log2(pix_v) - math.log2(1366 * 768)) / (math.log2(5120 * 2880) - math.log2(1366 * 768)) * 100.0
        ppi_v = float(np.clip(ppi if ppi else 92.0, 75.0, 218.0))
        ppi_sc = (ppi_v - 75.0) / (218.0 - 75.0) * 100.0
        score_clarity = round(0.68 * pix_sc + 0.32 * ppi_sc, 2)

        # 11b. Refresh (Native Hz + modest Dual-Mode bonus) — conservative fill = 60Hz
        hz_v = float(np.clip(native_hz if native_hz else 60.0, 60.0, 540.0))
        # Log curve calibrated so 60=0, 144=47, 240=74, 360=95, 540=100
        if hz_v <= 360.0:
            hz_sc = (math.log2(hz_v) - math.log2(60.0)) / (math.log2(360.0) - math.log2(60.0)) * 95.0
        else:
            hz_sc = 95.0 + (math.log2(hz_v) - math.log2(360.0)) / (math.log2(540.0) - math.log2(360.0)) * 5.0
        if is_dual_mode:
            hz_sc = min(100.0, hz_sc + 5.0)
        sync_tech_val = _mspec(r, "sync_tech_raw", "Технология динамического обновления экрана", "AMD FreeSync / Nvidia G-Sync")
        sync_low = sync_tech_val.lower()
        has_vrr = bool(
            sync_low
            and not re.search(r"^\s*(нет|отсутств|—|-)\b", sync_low)
            and re.search(r"freesync|g[\s\-]?sync|adaptive[\s\-]?sync|\bvrr\b", sync_low)
        )
        if has_vrr:
            hz_sc = min(100.0, hz_sc + 2.5)
        score_refresh = round(hz_sc, 2)

        # 11c. Panel & Effective Contrast (unified — eliminates OLED triple counting!)
        if matrix_type == "OLED":
            if matrix_sub == "Tandem WOLED":
                score_panel = 100.0
            elif matrix_sub == "QD-OLED":
                score_panel = 98.0
            else:
                score_panel = 96.0
        elif matrix_type == "Mini-LED":
            is_entry_ml = bool(ENTRY_MINILED_REGEX.search(full_text)) or (bright_clean is not None and bright_clean < 800)
            if is_entry_ml:
                score_panel = 84.0 if "IPS" in matrix_sub else 82.0
            else:
                # True HDR1000-2000 high-zone Mini-LED
                bonus = 3.0 if (bright_clean and bright_clean >= 1500) else (1.5 if (bright_clean and bright_clean >= 1200) else 0.0)
                base_ml = 91.0 if "IPS" in matrix_sub else 89.0
                score_panel = min(95.0, base_ml + bonus)
        elif matrix_type == "IPS":
            if matrix_sub == "IPS Black" or (contrast_clean and contrast_clean >= 1800):
                score_panel = 78.0
            elif contrast_clean and contrast_clean >= 1300:
                score_panel = 74.0
            elif matrix_sub == "Fast IPS":
                score_panel = 72.0
            else:
                score_panel = 70.0
        elif matrix_type == "VA":
            if contrast_clean and contrast_clean >= 4000:
                score_panel = 68.0
            elif contrast_clean and contrast_clean >= 3000:
                score_panel = 66.0
            else:
                score_panel = 62.0
        elif matrix_type == "TN":
            score_panel = 32.0
        else:
            score_panel = 42.0

        # 11d. Brightness & HDR (fair OLED SDR/HDR normalization + honest LCD/Mini-LED curve)
        if matrix_type == "OLED":
            if matrix_sub == "Tandem WOLED":
                score_brightness = 88.0
            elif bright_clean is None:
                score_brightness = 74.0
            elif bright_clean >= 1250:
                score_brightness = 84.0
            elif bright_clean >= 600:
                # Reported HDR peak (typically 1000 nits) — apples-to-apples with 250-nit SDR OLED!
                score_brightness = 76.0
            elif bright_clean >= 300:
                # High sustained SDR OLED (300-450 nits)
                score_brightness = round(78.0 + min(8.0, (bright_clean - 300.0) / 18.0), 2)
            else:
                # Standard SDR OLED (200-275 nits)
                score_brightness = round(73.0 + max(0.0, (bright_clean - 200.0) / 75.0 * 4.0), 2)
        else:
            if bright_clean is None:
                score_brightness = 0.0
            else:
                br_v = float(np.clip(bright_clean, 180.0, 1600.0))
                score_brightness = round(
                    (math.log10(br_v) - math.log10(180.0)) / (math.log10(1600.0) - math.log10(180.0)) * 100.0,
                    2,
                )

        # 11e. Motion / Response Speed (realistic panel motion tier — no 57-point cliff!)
        if matrix_type == "OLED":
            score_motion = 100.0
        elif resp is None:
            if matrix_type in ("IPS", "Mini-LED") and "VA" not in matrix_sub:
                score_motion = 30.0
            elif matrix_type == "VA" or "VA" in matrix_sub:
                score_motion = 32.0
            elif matrix_type == "TN":
                score_motion = 50.0
            else:
                score_motion = 32.0
        elif matrix_type in ("IPS", "Mini-LED") and "VA" not in matrix_sub:
            if resp <= 0.5:
                score_motion = 80.0
            elif resp <= 1.2:
                score_motion = 76.0 if ("Fast" in matrix_sub or matrix_type == "Mini-LED") else 73.0
            elif resp <= 3.0:
                score_motion = 62.0
            elif resp <= 5.5:
                score_motion = 48.0
            else:
                score_motion = 34.0
        elif matrix_type == "VA" or "VA" in matrix_sub:
            # VA has slower dark transitions even when spec says 1ms MPRT
            if resp <= 1.2:
                score_motion = 64.0 if ("Rapid" in matrix_sub or matrix_type == "Mini-LED") else 60.0
            elif resp <= 4.0:
                score_motion = 48.0
            else:
                score_motion = 36.0
        elif matrix_type == "TN":
            score_motion = 80.0 if resp <= 1.2 else 55.0
        else:
            score_motion = 52.0 if resp <= 1.5 else 38.0

        # 11f. Size & Workspace Format
        d_v = diag if diag is not None else 24.0
        is_uw = bool(w and h and (w / h) >= 2.1)
        if d_v <= 16:
            score_size = max(15.0, (d_v - 10.0) / 6.0 * 30.0)
        elif d_v <= 24:
            score_size = 30.0 + (d_v - 16.0) / 8.0 * 32.0
        elif d_v <= 27:
            score_size = 62.0 + (d_v - 24.0) / 3.0 * 20.0
        elif d_v <= 32:
            score_size = 82.0 + (d_v - 27.0) / 5.0 * 12.0
        elif d_v <= 40:
            score_size = 94.0 + (d_v - 32.0) / 8.0 * 4.0
        else:
            score_size = max(84.0, 98.0 - (d_v - 40.0) * 0.6)
        if is_uw and device_class == "desktop":
            score_size = min(100.0, score_size + 4.0)
        score_size = round(score_size, 2)

        # 11g. Trust / Confidence Score (separate from Hardware Index)
        rev_cnt = r.get("reviews_count")
        if rev_cnt is None:
            rev_cnt = r.get("reviews")
        rev_n = int(rev_cnt) if (rev_cnt is not None and not (isinstance(rev_cnt, float) and math.isnan(rev_cnt))) else 0
        rat_v = float(r.get("rating") or 0.0)
        # Bayesian smoothed rating (prior 4.3 with weight 5)
        bayes_rat = (rat_v * rev_n + 4.3 * 5) / (rev_n + 5) if rat_v > 0 else 4.2
        rev_sc = min(1.0, math.log10(rev_n + 1) / math.log10(200)) * 50.0  # up to 50 pts for 200+ reviews
        rat_sc = max(0.0, (bayes_rat - 3.0) / 2.0) * 30.0  # up to 30 pts
        brand_sc = 20.0 if brand.lower() in ESTABLISHED_BRANDS else (10.0 if brand and brand.lower() != "без бренда" else 0.0)
        penalty = 0.0
        if "fake_oled_fixed" in flags or "fake_brightness_fixed" in flags or "res_aspect_mismatch" in flags:
            penalty += 30.0
        if "dynamic_contrast_fixed" in flags:
            penalty += 12.0
        if "scrape_incomplete" in flags:
            penalty += 15.0
        trust_score = round(float(np.clip(rev_sc + rat_sc + brand_sc - penalty, 0.0, 100.0)), 1)

        is_raw_sku_nobrand = (brand.lower() == "без бренда" and bool(re.search(r"\b\d{5,}_\d{5,}\b", title) or re.fullmatch(r"[\d_\-\s]+", title.strip())))
        if is_raw_sku_nobrand:
            flags.append("raw_sku_nobrand")
            record_audit("raw_sku_nobrand", title, price, "Карточка «Без бренда» с сырым числовым кодом вместо названия")

        is_suspicious = bool(
            ("fake_oled_fixed" in flags)
            or ("fake_brightness_fixed" in flags)
            or ("res_aspect_mismatch" in flags)
            or ("scrape_incomplete" in flags)
            or is_raw_sku_nobrand
            or (brand.lower() == "без бренда" and rev_n == 0)
            or (rat_v > 0 and rat_v < 4.0)
        )

        # Default balanced composite index
        monitor_index = round(
            0.24 * score_clarity
            + 0.22 * score_panel
            + 0.16 * score_refresh
            + 0.10 * score_brightness
            + 0.10 * score_size
            + 0.06 * score_motion
            + 0.06 * ports_info["score_ports"]
            + 0.06 * stand_score,
            2,
        )

        old_p = r.get("old_price")
        op_val = int(round(float(old_p))) if (isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(round(float(old_p))) > int(price)) else np.nan
        row_dict = {
            "id": pid,
            "store": str(r.get("store") or "Kaspi.kz"),
            "name": title,
            "brand": brand,
            "url": r.get("url"),
            "price": int(price),
            "old_price": op_val,
            "device_class": device_class,
            "monitor_index": monitor_index,
            "trust_score": trust_score,
            "is_suspicious": is_suspicious,
            "diagonal_inch": diag,
            "resolution": f"{w}x{h}" if (w and h) else None,
            "res_w": w,
            "res_h": h,
            "pixels": pixels,
            "ppi": round(ppi, 1) if ppi else None,
            "is_ultrawide": is_uw,
            "curved": _is_yes(_mspec(r, "curved_raw", "Изогнутый экран")),
            "matrix_type": matrix_type,
            "matrix_sub": matrix_sub,
            "matrix_raw": mat_raw,
            "refresh_rate_hz": native_hz,
            "refresh_rate_raw_num": hz_raw,
            "is_dual_mode": is_dual_mode,
            "dual_mode_hz": dual_mode_hz,
            "dual_mode_label": dual_mode_label,
            "brightness_cdm2": bright_clean,
            "brightness_raw_num": bright_raw,
            "brightness_mode": brightness_mode,
            "contrast_ratio": contrast_clean,
            "contrast_raw_num": contrast_raw,
            "response_time_ms": resp,
            "ports": ports_info["ports"],
            "has_usbc": ports_info["has_usbc"],
            "has_usb_hub": ports_info["has_usbhub"],
            "has_kvm": ports_info["has_kvm"],
            "pd_watts": ports_info["pd_watts"],
            "stand_adjustment": stand_str,
            "height_adj": has_height,
            "pivot_90": has_pivot,
            "swivel": has_swivel,
            "has_vesa": has_vesa,
            "vesa_size": vesa_size,
            "psu_type": psu_type,
            "psu_source": psu_source,
            "power_consumption": power_consumption,
            "weight_kg": weight_kg,
            "sync_tech": sync_tech_val,
            "additionally": add_raw,
            "rating": rat_v,
            "reviews_count": rev_n,
            "data_flags": ",".join(flags),
            "missing_specs": missing_count,
            "model_key": normalize_model_key(
                brand, title, diag, f"{w}x{h}" if (w and h) else None,
                matrix_type, native_hz, has_height, ports_info["has_usbc"]
            ),
            "score_clarity": score_clarity,
            "score_panel": score_panel,
            "score_refresh": score_refresh,
            "score_brightness": score_brightness,
            "score_size": score_size,
            "score_motion": score_motion,
            "score_ports": round(ports_info["score_ports"], 2),
            "score_ergonomics": round(stand_score, 2),
        }
        row_dict["segment"] = assign_segment(row_dict)
        rows.append(row_dict)

    df = pd.DataFrame(rows)
    df = df.sort_values(["price", "monitor_index"], ascending=[True, False]).reset_index(drop=True)

    # Mark pricier duplicate Kaspi cards of the same exact SKU trim (never let suspicious cards shadow clean ones!)
    df["is_duplicate"] = False
    df["cheaper_twin_price"] = np.nan
    best_by_key: dict[tuple[str, str], tuple[int, float]] = {}
    for idx, row in df.iterrows():
        if row["is_suspicious"]:
            continue
        mk = row["model_key"]
        if not mk or pd.isna(mk):
            continue
        scope_k = (str(row["store"]), str(row["device_class"]), str(mk))
        if scope_k not in best_by_key:
            best_by_key[scope_k] = (row["price"], row["monitor_index"])
        else:
            best_p, best_idx = best_by_key[scope_k]
            # Only flag duplicate if cheaper twin has roughly equal or better index
            if best_idx >= row["monitor_index"] - 0.8:
                df.at[idx, "is_duplicate"] = True
                df.at[idx, "cheaper_twin_price"] = best_p
                audit_counts["duplicates_flagged"] += 1
            elif row["monitor_index"] > best_idx + 0.8:
                best_by_key[scope_k] = (row["price"], row["monitor_index"])

    # Compute CLEAN Desktop Pareto Frontier (desktop, not suspicious, not duplicate)
    clean_desktop_mask = (df["device_class"] == "desktop") & (~df["is_suspicious"]) & (~df["is_duplicate"])
    df["is_pareto"] = compute_pareto_frontier(df, "monitor_index", clean_desktop_mask)

    # Also compute per-segment Pareto frontiers
    df["is_segment_pareto"] = False
    for seg in df["segment"].unique():
        seg_mask = (df["segment"] == seg) & (~df["is_suspicious"]) & (~df["is_duplicate"])
        df.loc[seg_mask, "is_segment_pareto"] = compute_pareto_frontier(df[seg_mask], "monitor_index")

    # Save CSV, Pareto CSV, Excel, Audit JSON
    export_cols = [
        "id", "store", "name", "brand", "url", "price", "old_price", "device_class", "segment",
        "monitor_index", "trust_score", "is_pareto", "is_segment_pareto",
        "is_suspicious", "is_duplicate", "cheaper_twin_price", "data_flags",
        "diagonal_inch", "resolution", "ppi", "is_ultrawide", "curved",
        "matrix_type", "matrix_sub", "refresh_rate_hz", "is_dual_mode", "dual_mode_hz", "dual_mode_label",
        "brightness_cdm2", "brightness_mode", "contrast_ratio", "response_time_ms",
        "ports", "has_usbc", "has_usb_hub", "has_kvm", "pd_watts", "stand_adjustment", "height_adj", "pivot_90", "swivel", "has_vesa", "vesa_size",
        "psu_type", "psu_source", "power_consumption", "weight_kg",
        "rating", "reviews_count",
        "score_clarity", "score_panel", "score_refresh", "score_brightness",
        "score_size", "score_motion", "score_ports", "score_ergonomics",
    ]
    out_df = df[export_cols].copy()
    out_df.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")

    pareto_df = out_df[out_df["is_pareto"]].copy().reset_index(drop=True)
    pareto_df.to_csv(OUT_PARETO_CSV, index=False, encoding="utf-8-sig")

    seg_pareto_df = out_df[out_df["is_segment_pareto"] & (out_df["device_class"] == "desktop")].sort_values(["segment", "price"]).reset_index(drop=True)
    anomalies_df = out_df[out_df["data_flags"] != ""].copy().reset_index(drop=True)

    with pd.ExcelWriter(OUT_XLSX, engine="openpyxl") as writer:
        out_df[out_df["device_class"] == "desktop"].to_excel(writer, sheet_name="Десктопные мониторы", index=False)
        pareto_df.to_excel(writer, sheet_name="Граница Парето (чистая)", index=False)
        seg_pareto_df.to_excel(writer, sheet_name="Парето по сегментам", index=False)
        anomalies_df.to_excel(writer, sheet_name="Очистка и аномалии", index=False)
        out_df[out_df["device_class"] != "desktop"].to_excel(writer, sheet_name="Портативные и POS", index=False)

    audit_payload = {
        "total_models": int(len(df)),
        "desktop_models": int((df["device_class"] == "desktop").sum()),
        "clean_desktop_models": int(clean_desktop_mask.sum()),
        "pareto_count": int(len(pareto_df)),
        "store_counts": df["store"].value_counts().to_dict(),
        "counts": dict(audit_counts),
        "examples": audit_examples,
        "segment_counts": df["segment"].value_counts().to_dict(),
        "matrix_counts_desktop": df[df["device_class"] == "desktop"]["matrix_type"].value_counts().to_dict(),
    }
    with open(OUT_AUDIT, "w", encoding="utf-8") as f:
        json.dump(audit_payload, f, ensure_ascii=False, indent=2)

    print(f"\nSaved {OUT_CSV}, {OUT_XLSX}, {OUT_PARETO_CSV}, {OUT_AUDIT}")
    print(f"Desktop: {audit_payload['desktop_models']} | Clean desktop: {audit_payload['clean_desktop_models']} | Pareto: {len(pareto_df)}")
    print("Audit fixes:", dict(audit_counts))
    print("\n=== CLEAN DESKTOP PARETO FRONTIER (BALANCED) ===")
    for i, row in pareto_df.iterrows():
        dm = f" [{row['dual_mode_label']}]" if row["is_dual_mode"] else ""
        print(
            f"{i+1:2d}. {row['price']:>9,} ₸ | idx={row['monitor_index']:5.1f} | trust={row['trust_score']:4.1f} | rev={int(row['reviews_count']):3d} ({row['rating']:.1f}) | "
            f"{row['diagonal_inch']}\" {row['resolution']} {row['matrix_sub']:12s} {row['refresh_rate_hz']:.0f}Hz{dm} | {row['name']}"
        )

    # Build clean static Pareto PNG (only clean desktop models)
    plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial", "sans-serif"]
    fig, ax = plt.subplots(figsize=(15, 9), dpi=160)

    desk_clean = out_df[clean_desktop_mask]
    non_p = desk_clean[~desk_clean["is_pareto"]]
    par = pareto_df.sort_values("price").reset_index(drop=True)

    matrix_colors = {
        "OLED": "#8b5cf6",
        "Mini-LED": "#f59e0b",
        "IPS": "#3b82f6",
        "VA": "#10b981",
        "TN": "#94a3b8",
    }
    for mtype, color in matrix_colors.items():
        sub = non_p[non_p["matrix_type"] == mtype]
        if len(sub):
            marker = "D" if mtype == "Mini-LED" else "o"
            sz = 36 if mtype == "Mini-LED" else 20
            alpha = 0.78 if mtype == "Mini-LED" else 0.35
            ax.scatter(
                sub["price"] / 1000.0, sub["monitor_index"],
                s=sz, alpha=alpha, color=color, marker=marker, edgecolors="white" if mtype == "Mini-LED" else "none",
                linewidth=0.5, label=f"{mtype} ({len(sub) + (par['matrix_type'] == mtype).sum()})",
            )

    ax.plot(par["price"] / 1000.0, par["monitor_index"], color="#ef4444", linewidth=2.4, zorder=4, label=f"Чистая граница Парето ({len(par)} моделей)")
    ax.scatter(par["price"] / 1000.0, par["monitor_index"], s=72, color="#ef4444", edgecolors="white", linewidth=1.3, zorder=5)

    ax.set_xscale("log")
    ax.xaxis.set_major_formatter(ticker.FuncFormatter(lambda x, pos: f"{int(x):,}k".replace(",", " ")))
    ax.set_xticks([30, 50, 80, 120, 180, 250, 350, 500, 750, 1200, 2000])
    ax.set_xlim(24, max(2200, par["price"].max() / 1000.0 * 1.45))
    ax.set_ylim(20, 102)

    # Select well-spaced, high-impact Pareto points for crisp non-overlapping labels
    selected_lbls = []
    for idx_i in range(len(par)):
        row = par.iloc[idx_i]
        lx = math.log10(row["price"])
        ly = row["monitor_index"]
        # Skip low-value intermediate jumps if the very next point at almost same price jumps much higher
        if idx_i + 1 < len(par):
            nxt = par.iloc[idx_i + 1]
            if abs(math.log10(nxt["price"]) - lx) < 0.03 and (nxt["monitor_index"] - ly) >= 2.0:
                continue
        if not selected_lbls or idx_i == len(par) - 1:
            selected_lbls.append(idx_i)
        else:
            prev = par.iloc[selected_lbls[-1]]
            if abs(lx - math.log10(prev["price"])) >= 0.115 or abs(ly - prev["monitor_index"]) >= 5.5:
                selected_lbls.append(idx_i)

    # Deduplicate if last two are too close
    if len(selected_lbls) >= 2:
        p1, p2 = par.iloc[selected_lbls[-2]], par.iloc[selected_lbls[-1]]
        if abs(math.log10(p2["price"]) - math.log10(p1["price"])) < 0.14 and abs(p2["monitor_index"] - p1["monitor_index"]) < 3.0:
            selected_lbls.pop(-2)

    for k, idx_i in enumerate(selected_lbls):
        row = par.iloc[idx_i]
        x_val = row["price"] / 1000.0
        y_val = row["monitor_index"]
        short_name = re.sub(r"\s*(черный|белый|серый|серебристый)\b", "", str(row["name"]), flags=re.I).strip()
        if len(short_name) > 27:
            short_name = short_name[:26] + "…"
        tag = f"{row['matrix_type']} · {int(row['refresh_rate_hz'])}Hz" if pd.notna(row["refresh_rate_hz"]) else row["matrix_type"]
        label = f"{short_name}\n{int(row['price']):,} ₸ | {y_val:.1f} ({tag})".replace(",", " ")
        # Keep far-left labels inside the plot (to the right), alternate cleanly elsewhere
        if x_val < 42:
            dx, dy = (14, -22 if k == 0 else -16)
        elif idx_i == len(par) - 1:
            dx, dy = (14, 10)
        elif k % 2 == 1:
            dx, dy = (-145, 18)
        else:
            dx, dy = (14, -28)
        ax.annotate(
            label, xy=(x_val, y_val), xytext=(dx, dy), textcoords="offset points",
            fontsize=7.4, color="#0f172a",
            bbox=dict(boxstyle="round,pad=0.28", fc="white", ec="#ef4444", alpha=0.95, lw=0.8),
            arrowprops=dict(arrowstyle="-", color="#ef4444", lw=0.85, alpha=0.85),
            zorder=6,
        )

    ax.set_title(
        f"Очищенный анализ мониторов Kaspi ({len(desk_clean)} десктопных моделей без дублей и фейков)",
        fontsize=13.5, fontweight="bold", pad=14,
    )
    ax.set_xlabel("Цена, тыс. ₸ (логарифмическая шкала)", fontsize=11, fontweight="bold")
    ax.set_ylabel("Сбалансированный индекс монитора (0–100)", fontsize=11, fontweight="bold")
    ax.grid(True, which="both", linestyle="--", alpha=0.25)
    ax.legend(loc="lower right", frameon=True, framealpha=0.95, fontsize=9.5)

    plt.tight_layout()
    plt.savefig(OUT_CHART, dpi=160)
    print(f"Saved clean chart to {OUT_CHART}")


if __name__ == "__main__":
    main()

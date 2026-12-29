from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

import numpy as np

from .common import (
    DATA_DIR,
    apply_dedup_and_pareto,
    compute_trust,
    gspec,
    load_raw,
    make_mkey,
    parse_int_from,
    parse_num,
    save_category_outputs,
    load_extra_store_raws,
    format_store_summary,
    format_multi_store_title,
)
from .brands import GPU_BRANDS

# ==============================================================================

# (regex on chip+title, canonical_chip, vendor, default_vram, raster_sc, rt_ai_sc, feat_sc, eff_sc, gen_sc)
# raster_sc: relative real-world FPS 0..100 (RTX 5090 = 100, 5080 = 79, 5070 Ti = 69, 9070 XT = 68, 5070 = 58, 5060 Ti = 48, 5060 = 42, 3060 = 35)
GPU_BENCH_DB: list[tuple[str, str, str, int, int, int, int, int, int]] = [
    # --- NVIDIA RTX 50 (Blackwell, GDDR7, DLSS 4 + MFG) ---
    (r"(?:rtx\s*)?5090\s*d\b|gv-n5090d", "RTX 5090D v2", "NVIDIA", 24,  90,  92, 100, 66, 100),
    (r"rtx\s*5090|gv-n5090|g5090|ne75090", "RTX 5090", "NVIDIA", 32, 100, 100, 100, 62, 100),
    (r"rtx\s*5080|gv-n5080|g5080|ne75080", "RTX 5080", "NVIDIA", 16,  79,  84, 100, 78, 100),
    (r"rtx\s*5070\s*ti|gv-n507t|g507t|ne7507t|vcg5070t", "RTX 5070 Ti", "NVIDIA", 16, 70, 76, 100, 84, 100),
    (r"rtx\s*5070|gv-n5070|g5070|ne75070|vcg5070|gigabyte\s*5070\b", "RTX 5070", "NVIDIA", 12, 58, 65, 100, 86, 100),
    (r"rtx\s*5060\s*ti|gv-n506t|\bn506t|g506t|ne7506t|vcg5060t", "RTX 5060 Ti", "NVIDIA", 16, 49, 56, 100, 92, 100),
    (r"rtx\s*5060|gv-n5060|g5060|ne75060|vcg5060", "RTX 5060", "NVIDIA", 8, 43, 49, 100, 94, 98),
    (r"rtx\s*5050|gv-n5050|g5050|ne75050", "RTX 5050", "NVIDIA", 8, 34, 40, 96, 94, 92),
    # --- NVIDIA RTX 40 (Ada Lovelace, DLSS 3.5 + FG) ---
    (r"rtx\s*4090",         "RTX 4090",         "NVIDIA", 24,  86,  90,  92, 74,  88),
    (r"rtx\s*4080\s*super", "RTX 4080 Super",   "NVIDIA", 16,  73,  78,  92, 84,  86),
    (r"rtx\s*4080",         "RTX 4080",         "NVIDIA", 16,  71,  76,  92, 84,  86),
    (r"rtx\s*4070\s*ti\s*super", "RTX 4070 Ti Super", "NVIDIA", 16, 65, 70, 92, 86, 86),
    (r"rtx\s*4070\s*ti",    "RTX 4070 Ti",      "NVIDIA", 12,  61,  66,  92, 86,  86),
    (r"rtx\s*4070\s*super", "RTX 4070 Super",   "NVIDIA", 12,  58,  63,  92, 92,  86),
    (r"rtx\s*4070",         "RTX 4070",         "NVIDIA", 12,  51,  56,  92, 94,  84),
    (r"rtx\s*4060\s*ti",    "RTX 4060 Ti",      "NVIDIA",  8,  44,  48,  92, 94,  80),
    (r"rtx\s*4060",         "RTX 4060",         "NVIDIA",  8,  38,  42,  92, 98,  80),
    # --- AMD RX 9000 (RDNA 4, FSR 4 AI) ---
    (r"(?:rx|radeon)\s*9070\s*xt|r9070xt|rx-97t|11348-",  "RX 9070 XT",  "AMD", 16, 69, 65, 88, 82, 88),
    (r"(?:rx|radeon)\s*9070\s*gre|r9070gre",              "RX 9070 GRE", "AMD", 12, 54, 52, 88, 88, 86),
    (r"(?:rx|radeon)\s*9070|r9070|rx-97\b|11349-",        "RX 9070",     "AMD", 16, 60, 58, 88, 90, 88),
    (r"(?:rx|radeon)\s*9060\s*xt|r9060xt|11350-",         "RX 9060 XT",  "AMD", 16, 48, 47, 88, 92, 86),
    (r"(?:rx|radeon)\s*9060|r9060|11351-",                "RX 9060",     "AMD",  8, 41, 40, 86, 92, 84),
    # --- AMD RX 7000 (RDNA 3) ---
    (r"rx\s*7900\s*xtx",    "RX 7900 XTX",      "AMD",    24,  71,  58,  72, 68,  78),
    (r"rx\s*7900\s*xt",     "RX 7900 XT",       "AMD",    20,  64,  52,  72, 74,  78),
    (r"rx\s*7900\s*gre",    "RX 7900 GRE",      "AMD",    16,  58,  48,  72, 78,  76),
    (r"rx\s*7800\s*xt",     "RX 7800 XT",       "AMD",    16,  54,  45,  72, 78,  76),
    (r"rx\s*7700\s*xt",     "RX 7700 XT",       "AMD",    12,  48,  40,  72, 76,  74),
    (r"rx\s*7600\s*xt",     "RX 7600 XT",       "AMD",    16,  38,  32,  72, 82,  74),
    (r"rx\s*7650\s*gre",    "RX 7650 GRE",      "AMD",     8,  37,  31,  72, 83,  74),
    (r"rx\s*7600",          "RX 7600",          "AMD",     8,  36,  30,  72, 84,  74),
    # --- Intel Arc (Battlemage B-series & Alchemist A-series) ---
    (r"arc\s*b580",         "Arc B580",         "Intel",  12,  41,  40,  76, 82,  78),
    (r"arc\s*b570",         "Arc B570",         "Intel",  10,  36,  35,  76, 84,  76),
    (r"arc\s*a770",         "Arc A770",         "Intel",  16,  37,  36,  68, 70,  72),
    (r"arc\s*a750",         "Arc A750",         "Intel",   8,  34,  33,  68, 70,  70),
    (r"arc\s*a580",         "Arc A580",         "Intel",   8,  30,  28,  66, 72,  68),
    (r"arc\s*a380",         "Arc A380",         "Intel",   6,  18,  20,  64, 86,  66),
    (r"arc\s*a310",         "Arc A310",         "Intel",   4,  12,  16,  62, 92,  64),
    # --- NVIDIA RTX 30 (Ampere) ---
    (r"rtx\s*3090\s*ti",    "RTX 3090 Ti",      "NVIDIA", 24,  65,  66,  74, 48,  76),
    (r"rtx\s*3090",         "RTX 3090",         "NVIDIA", 24,  61,  63,  74, 52,  76),
    (r"rtx\s*3080\s*ti",    "RTX 3080 Ti",      "NVIDIA", 12,  59,  60,  74, 54,  76),
    (r"rtx\s*3080",         "RTX 3080",         "NVIDIA", 10,  55,  56,  74, 58,  76),
    (r"rtx\s*3070\s*ti",    "RTX 3070 Ti",      "NVIDIA",  8,  49,  50,  74, 62,  74),
    (r"rtx\s*3070",         "RTX 3070",         "NVIDIA",  8,  46,  47,  74, 72,  72),
    (r"rtx\s*3060\s*ti|gv-n306t", "RTX 3060 Ti", "NVIDIA",  8,  42,  43,  74, 74,  72),
    (r"rtx\s*3060|gv-n3060", "RTX 3060",        "NVIDIA", 12,  35,  37,  74, 78,  70),
    (r"rtx\s*3050|rtx3050|geforce\s*3050|ne63050", "RTX 3050", "NVIDIA", 8, 25, 28, 72, 84, 68),
    # --- AMD RX 6000 (RDNA 2) ---
    (r"rx\s*6950\s*xt",     "RX 6950 XT",       "AMD",    16,  57,  40,  60, 56,  68),
    (r"rx\s*6900\s*xt",     "RX 6900 XT",       "AMD",    16,  54,  38,  60, 62,  68),
    (r"rx\s*6800\s*xt",     "RX 6800 XT",       "AMD",    16,  51,  36,  60, 66,  68),
    (r"rx\s*6800",          "RX 6800",          "AMD",    16,  45,  33,  60, 74,  68),
    (r"rx\s*6750\s*xt",     "RX 6750 XT",       "AMD",    12,  43,  31,  60, 72,  66),
    (r"rx\s*6700\s*xt",     "RX 6700 XT",       "AMD",    12,  41,  30,  60, 74,  66),
    (r"rx\s*6650\s*xt",     "RX 6650 XT",       "AMD",     8,  36,  26,  60, 80,  64),
    (r"rx\s*6600\s*xt",     "RX 6600 XT",       "AMD",     8,  34,  25,  60, 82,  64),
    (r"rx\s*6600",          "RX 6600",          "AMD",     8,  31,  23,  60, 86,  64),
    (r"rx\s*6500\s*xt|rx\s*6500", "RX 6500 XT/6500", "AMD", 4, 20, 14, 52, 84, 54),
    (r"rx\s*6400",          "RX 6400",          "AMD",     4,  17,  12,  50, 92,  54),
    # --- Older Gaming (RTX 20 / GTX 16 / GTX 10 / RX 500) ---
    (r"rtx\s*2080\s*ti",    "RTX 2080 Ti",      "NVIDIA", 11,  45,  42,  64, 62,  60),
    (r"rtx\s*2080",         "RTX 2080",         "NVIDIA",  8,  39,  36,  64, 66,  60),
    (r"rtx\s*2070",         "RTX 2070",         "NVIDIA",  8,  35,  33,  64, 70,  60),
    (r"rtx\s*2060\s*super", "RTX 2060 Super",   "NVIDIA",  8,  33,  31,  64, 72,  60),
    (r"rtx\s*2060",         "RTX 2060",         "NVIDIA",  6,  29,  28,  64, 74,  58),
    (r"1660\s*super|1660s|1660\s*ti|af1660", "GTX 1660 Super/Ti", "NVIDIA", 6, 28, 16, 44, 80, 52),
    (r"1660",               "GTX 1660",         "NVIDIA",  6,  25,  14,  44, 80,  50),
    (r"1650\s*super|1650s|af1650s", "GTX 1650 Super", "NVIDIA", 4, 23, 12, 42, 84, 50),
    (r"1650",               "GTX 1650",         "NVIDIA",  4,  19,  10,  40, 88,  48),
    (r"1630",               "GTX 1630",         "NVIDIA",  4,  13,   8,  38, 86,  44),
    (r"1050\s*ti|1050ti",   "GTX 1050 Ti",      "NVIDIA",  4,  16,   8,  32, 84,  38),
    (r"gtx\s*1050",         "GTX 1050",         "NVIDIA",  2,  13,   6,  30, 86,  36),
    (r"rx\s*580|rx580",     "RX 580",           "AMD",     8,  24,  10,  36, 54,  42),
    (r"rx\s*570|rx570",     "RX 570",           "AMD",     8,  21,   9,  34, 58,  40),
    (r"rx\s*560|rx560",     "RX 560",           "AMD",     4,  13,   6,  32, 74,  36),
    (r"rx\s*550|rx550",     "RX 550",           "AMD",     4,  10,   5,  30, 80,  34),
    # --- Display Adapters / Entry GT ---
    (r"gt\s*1030|gt1030|af1030|gv-n1030|stx1030", "GT 1030", "NVIDIA", 2, 8, 4, 24, 92, 32),
    (r"gtx\s*650|gtx650|gts\s*450|gts450", "GTX 650 / GTS 450", "NVIDIA", 1, 6, 1, 14, 72, 16),
    (r"gt\s*730|gt730|af730|gt\s*740|af740|r7\s*350", "GT 730/740", "NVIDIA", 2, 5, 2, 16, 86, 18),
    (r"gt\s*640|gt640", "GT 640", "NVIDIA", 1, 4, 1, 12, 80, 14),
    (r"gt\s*710|af710|gt\s*630|gt630|gt\s*610|af610|gt\s*440|gt\s*240|gt240|gt\s*220|gt220|gt\s*210|gt210|geforce\s*210|\b210\s*af|r5\s*2[23]0|hd\s*5450", "Затычка (GT/R5/HD)", "NVIDIA", 2, 3, 1, 10, 80, 10),
    # --- Workstation / Quadro / RTX PRO ---
    (r"rtx\s*6000\s*ada|rtx\s*pro\s*6000", "RTX 6000 Ada/PRO", "NVIDIA", 48, 84, 96, 94, 72, 92),
    (r"rtx\s*5000\s*ada|rtx\s*pro\s*5000", "RTX 5000 Ada",     "NVIDIA", 32, 70, 84, 92, 78, 90),
    (r"radeon\s*ai\s*pro\s*r9700",         "Radeon AI PRO R9700", "AMD", 32, 66, 68, 88, 84, 90),
    (r"rtx\s*4500\s*ada|rtx\s*a5000",      "RTX 4500 / A5000", "NVIDIA", 24, 58, 72, 86, 80, 82),
    (r"rtx\s*4000\s*ada|rtx\s*a4000|rtx\s*4000\s*sff", "RTX 4000 Ada / A4000", "NVIDIA", 20, 50, 65, 86, 88, 82),
    (r"arc\s*pro\s*b60",                   "Arc Pro B60",      "Intel",  24, 42, 48, 80, 86, 84),
    (r"rtx\s*2000\s*ada|rtx\s*a2000",      "RTX 2000 Ada / A2000", "NVIDIA", 16, 36, 52, 84, 96, 80),
    (r"quadro|t1000|t600|t400|p1000|p620|rtx\s*a\d{3,4}|rtx\s*pro\s*\d", "Workstation GPU", "NVIDIA", 8, 22, 36, 70, 90, 62),
]

GPU_TIER1_AIB = {"asus", "msi", "gigabyte", "sapphire", "palit", "zotac", "powercolor", "xfx", "pny", "inno3d", "gainward", "colorful", "kfa2", "galax", "asrock", "nvidia", "amd", "intel", "acer"}
GPU_FLAGSHIP_COOL_RE = re.compile(r"rog\s*(strix|astral|matrix)|suprim|vanguard|gaming\s*(x\s*)?trio|aorus\s*(master|xtreme|elite)|tuf\s*gaming|nitro\+|red\s*devil|taichi|gamerock|jetstream|amp\s*extreme|vulcan|liquid|waterforce|ichill|noctua|proart|\bhof\b|toxic|solid\s*core", re.I)
GPU_BUDGET_COOL_RE = re.compile(r"\b(ventus\s*2x|windforce\s*2x|shadow|dual\b|stormx|single|lp\b|low\s*profile|mini\b|solo\b|aero\s*itx|twin\s*edge)\b", re.I)


def analyze_gpus():
    kaspi_raw = load_raw("gpus")
    dns_raw = load_extra_store_raws("gpus")
    raw = kaspi_raw + dns_raw
    dns_loaded = len(dns_raw)
    audit_c = Counter()
    audit_ex: dict[str, list] = {}
    records = []

    def rec_aud(flag, title, price, detail):
        audit_c[flag] += 1
        audit_ex.setdefault(flag, [])
        if len(audit_ex[flag]) < 10:
            audit_ex[flag].append({"name": title, "price": int(price), "detail": detail})

    for r in raw:
        price = int(r.get("price") or 0)
        if price <= 0:
            continue
        title = str(r.get("title") or "")
        brand = str(r.get("brand") or "").strip() or "Без бренда"
        store = str(r.get("store") or "Kaspi.kz")
        t_low = title.lower()
        b_low = brand.lower()
        flags = []

        chip_raw = gspec(r, "videocards*graphical processor", "Графический процессор", "Модель чипсета", "GPU", "Серия графического процессора")
        series_raw = gspec(r, "videocards*series", "Серия")
        gpu_mfg_raw = gspec(r, "videocards*gpu manufacturer", "Производитель графического процессора", "Производитель GPU")
        vram_raw = gspec(r, "videocards*gpu memory capacity", "Объем видеопамяти", "Видеопамять")
        mtype_raw = gspec(r, "videocards*gpu memory type", "Тип памяти", "Тип видеопамяти")
        bus_raw = gspec(r, "videocards*gpu memory bus", "Разрядность шины памяти", "Разрядность шины видеопамяти", "Разрядность шины")
        fans_raw = gspec(r, "videocards*number of fans", "Количество вентиляторов", "Тип и количество установленных вентиляторов")
        cool_raw = gspec(r, "videocards*cooling", "Тип охлаждения", "Охлаждение видеокарты", "Охлаждение")
        slots_raw = gspec(r, "videocards*occupied slots", "Количество занимаемых слотов расширения", "Количество занимаемых слотов")
        psu_raw = gspec(r, "videocards*recommended power supply", "Рекомендуемый блок питания", "Рекомендуемый блок питания компьютера, Вт", "Минимальная мощность блока питания, не менее, Вт", "Рекомендуемая мощность")
        if psu_raw and re.fullmatch(r"\d+(?:[.,]\d+)?", psu_raw.strip()):
            psu_raw = f"{psu_raw.strip()} Вт"
        iface_raw = gspec(r, "videocards*interface", "Интерфейс подключения", "Интерфейс")
        outputs_raw = gspec(r, "videocards*outputs", "Видеоразъемы", "Порты", "Разъемы")
        size_raw = gspec(r, "videocards*size", "Длина видеокарты, мм", "Длина видеокарты", "Длина, мм", "Размер")
        if size_raw and re.fullmatch(r"\d+(?:[.,]\d+)?", size_raw.strip()):
            size_raw = f"{size_raw.strip()} мм"
        freq_raw = gspec(
            r,
            "videocards*gpu frequency",
            "Штатная частота работы видеочипа",
            "Турбочастота",
            "Частота графического процессора",
            "Базовая частота GPU, МГц",
            "Базовая частота GPU",
            "Макс. частота GPU в режиме GPU Boost, МГц",
            "Частота GPU в режиме Boost",
            "Частота видеопроцессора (GPU)",
            "Частота видеопроцессора Gaming Mode",
            "Частота видеопроцессора OC Mode",
        )
        full = re.sub(r"[®™]", "", f"{title} | {chip_raw} | {series_raw} | {gpu_mfg_raw} | {mtype_raw} | {cool_raw}").lower()

        # Catch non-GPU items (Novastar / Huidu LED screen receiving cards!)
        is_non_gpu = any(k in full for k in ("novastar", "huidu", "hd-r7", "hd-70", "hd-71", "dh750", "dh751", "led-контроллер", "receiving card"))
        if is_non_gpu:
            audit_c["non_gpu_separated"] += 1
            rec_aud("non_gpu_separated", title, price, "LED-контроллер для экранов (не компьютерная видеокарта)")

        is_egpu = (not is_non_gpu) and (bool(r.get("is_egpu")) or "внешний бокс" in full or "egpu-бокс" in full or "ai box" in full or "gaming box" in full or "thunderbolt" in iface_raw.lower())
        if is_egpu:
            audit_c["egpu_separated"] += 1

        is_workstation = (not is_non_gpu) and (not is_egpu) and bool(re.search(r"quadro|\bt1000\b|\bt600\b|\bt400\b|rtx\s*a\d{3,4}|rtx\s*\d{4}\s*(ada|sff)|rtx\s*pro\s*\d|radeon\s*(?:ai\s*)?pro|arc\s*pro\s*b\d+|workstation|tesla\b|l40s|h100|a100", full))
        if is_workstation:
            audit_c["workstation_separated"] += 1

        # Match GPU benchmark DB
        matched = None
        for pat, canon, vend, def_vram, rast, rt_ai, feat, eff, gen in GPU_BENCH_DB:
            if re.search(pat, full):
                matched = (canon, vend, def_vram, rast, rt_ai, feat, eff, gen)
                break

        if matched:
            chip_lbl, vendor, def_vram, rast_sc, rt_sc, feat_sc, eff_sc, gen_sc = matched
            if not chip_raw or chip_raw.upper() in ("GA104", "GA107", "GEFORCE RTX 50 SERIES", "AMD"):
                flags.append("chip_rescued")
                audit_c["chip_rescued"] += 1
        else:
            chip_lbl = chip_raw[:24] if chip_raw else "Неизвестный GPU"
            mfg_l = gpu_mfg_raw.lower()
            if "radeon" in full or "amd" in mfg_l or "amd" in full or b_low in ("sapphire", "xfx", "powercolor"):
                vendor = "AMD"
            elif "arc" in full or "intel" in mfg_l:
                vendor = "Intel"
            elif "nvidia" in mfg_l or "nvidia" in full or "geforce" in full or "rtx" in full or "gtx" in full:
                vendor = "NVIDIA"
            else:
                vendor = "Прочий"
            def_vram = 4
            rast_sc, rt_sc, feat_sc, eff_sc, gen_sc = 4, 2, 12, 60, 14
            flags.append("unknown_gpu_chip")

        # Parse VRAM accurately (critical for 5060 Ti 8GB vs 16GB, 9060 XT 8GB vs 16GB, 3060 8GB vs 12GB, 3050 6GB vs 8GB!)
        vram = parse_num(vram_raw)
        if not vram or vram > 96:
            m_vr = re.search(r"\b(48|32|24|20|16|12|11|10|8|6|4|2|1)\s*(?:gb|гб|g\b)", title, re.I)
            vram = float(m_vr.group(1)) if m_vr else float(def_vram)
        vram_i = int(round(vram))

        # Adjust raster/RT slightly for 8GB vs 16GB / 6GB vs 8GB variants of same chip!
        if chip_lbl in ("RTX 5060 Ti", "RTX 4060 Ti", "RX 9060 XT") and vram_i <= 8:
            rast_sc = max(10, rast_sc - 2)
            rt_sc = max(10, rt_sc - 3)
            flags.append("vram_8gb_note")
        elif chip_lbl == "RTX 3060" and vram_i <= 8:
            rast_sc = max(10, rast_sc - 4)  # 3060 8GB has cut 128-bit bus!
            flags.append("vram_cut_bus_note")
        elif chip_lbl == "RTX 3050" and vram_i <= 6:
            rast_sc = max(10, rast_sc - 5)  # 3050 6GB has cut cores & 96-bit bus!
            flags.append("vram_cut_bus_note")

        # VRAM & Bus score
        bus = parse_num(bus_raw)
        vram_map = {48: 100, 32: 100, 24: 96, 20: 90, 16: 84, 12: 68, 11: 62, 10: 58, 8: 44, 6: 28, 4: 16, 2: 8, 1: 4}
        score_vram = float(vram_map.get(vram_i, min(100, max(6, vram_i * 4))))
        if bus and bus >= 256 and vram_i >= 16:
            score_vram = min(100.0, score_vram + 4.0)
        elif bus and bus <= 128 and vram_i <= 8:
            score_vram = max(4.0, score_vram - 3.0)

        # Cooling & Execution score (3 fans / liquid / flagship AIB vs 2 fans vs 1 fan; separate Custom Loop WB!)
        fans = int(parse_num(fans_raw)) if parse_num(fans_raw) is not None else None
        if fans is None and cool_raw:
            m_cf = re.search(r"(\d+)\s*(?:вентил|кулер|осев)", cool_raw.lower())
            if m_cf:
                fans = int(m_cf.group(1))
        occupied_slots = parse_num(slots_raw)
        is_liquid = any(k in full for k in ("жидкостн", "водян", "liquid", "waterforce", "suprim liquid", "aio")) or bool(re.search(r"\blc\b", t_low))
        is_waterblock = (not is_non_gpu) and (not is_egpu) and (
            bool(re.search(r"\bwb\b|waterblock|водоблок|hydro\s*copper|\bekwb\b|-ek\b|frostbite", full))
            or (fans == 0 and is_liquid and (occupied_slots is None or occupied_slots <= 1.5))
            or (fans == 0 and occupied_slots is not None and occupied_slots <= 1.2 and rast_sc >= 35)
        )
        if is_waterblock:
            audit_c["wb_separated"] += 1
            rec_aud("wb_separated", title, price, "Карта с голым водоблоком под кастомный контур СЖО (нет помпы/радиатора) вынесена")
        if fans is None and not is_waterblock:
            if is_liquid or any(k in t_low for k in ("infinity 3", "gamingpro", "trio", "strix", "tuf", "aorus", "windforce oc", "eagle oc", "nitro", "hellhound", "merc", "triple", "3x", "prime", "phantom", "gaming oc")):
                fans = 3
            elif any(k in t_low for k in ("dual", "2x", "twin", "ventus", "pulse", "fighter", "swift")):
                fans = 2
            elif any(k in t_low for k in ("single", "lp", "solo", "aero itx", "mini")):
                fans = 1
        cool_lbl = (
            "Водоблок (Custom Loop)" if is_waterblock
            else ("СЖО (жидкостное)" if is_liquid
                  else (f"{fans} вент." if (fans and fans > 0)
                        else ("Пассивное" if (fans == 0 or "пассив" in cool_raw.lower()) else "Активное")))
        )
        cool_bucket = (
            "Водоблок (WB)" if is_waterblock
            else ("3 вент. / СЖО" if (is_liquid or (fans and fans >= 3))
                  else ("2 вентилятора" if fans == 2
                        else ("1 вент. / пассив" if (fans in (0, 1) or "пассив" in cool_raw.lower())
                              else "Не указано")))
        )

        if is_waterblock:
            score_cool = 70.0
        elif is_liquid:
            score_cool = 100.0
        elif fans and fans >= 3:
            score_cool = 96.0 if GPU_FLAGSHIP_COOL_RE.search(title) else 84.0
        elif fans == 2:
            score_cool = 74.0 if GPU_FLAGSHIP_COOL_RE.search(title) else (62.0 if GPU_BUDGET_COOL_RE.search(title) else 68.0)
        elif fans == 1:
            score_cool = 44.0
        else:
            score_cool = 32.0 if (fans == 0 or "пассив" in cool_raw.lower()) else 40.0

        # Memory gen / bandwidth score (check explicit GDDR7/GDDR6/GDDR5/DDR4 BEFORE gen_sc fallback!)
        mt_up = mtype_raw.upper()
        # GT 710 / GT 730 (Kepler/Fermi) can never carry GDDR6/GDDR7 — storefront spec is a copy-paste error.
        # A "...D3..." SKU (e.g. AF730-2048D3L6) is DDR3 by definition. Override type and clamp impossible bus widths.
        is_legacy_ddr3_chip = bool(re.search(r"\bgt\s*-?\s*(?:710|730)\b", full)) or bool(re.search(r"\baf7[13]0-\d{4}d3", full))
        if is_legacy_ddr3_chip and re.search(r"GDDR[67]", mt_up):
            mtype_raw = "DDR3"
            mt_up = "DDR3"
            if re.search(r"710", full) and bus and bus > 64:
                bus = 64.0
            flags.append("vram_type_corrected")
            rec_aud("vram_type_corrected", title, price, "В карточке указан GDDR6, но GT 710/730 с индексом D3 — это DDR3 (тип памяти исправлен)")
        if "GDDR7" in mt_up or (not mt_up and gen_sc >= 96):
            score_gen = 100.0
            mtype_clean = "GDDR7"
        elif "GDDR6X" in mt_up:
            score_gen = 84.0
            mtype_clean = "GDDR6X"
        elif "HBM" in mt_up:
            score_gen = 90.0
            mtype_clean = "HBM"
        elif "GDDR6" in mt_up:
            score_gen = 74.0
            mtype_clean = "GDDR6"
        elif "GDDR5X" in mt_up:
            score_gen = 46.0
            mtype_clean = "GDDR5X"
        elif "GDDR5" in mt_up:
            score_gen = 38.0
            mtype_clean = "GDDR5"
        elif "SDDR4" in mt_up or "DDR4" in mt_up:
            score_gen = 20.0
            mtype_clean = "DDR4"
        elif "GDDR3" in mt_up or "DDR3" in mt_up:
            score_gen = 14.0
            mtype_clean = "GDDR3/DDR3"
        elif mt_up:
            score_gen = 16.0
            mtype_clean = mtype_raw
        else:
            score_gen = float(gen_sc)
            mtype_clean = "GDDR7" if gen_sc >= 96 else ("GDDR6" if gen_sc >= 60 else ("GDDR5" if gen_sc >= 30 else "GDDR3/DDR3"))

        # Brand & Reliability score
        is_refurb_risk = b_low in ("afox", "ocpc", "fxn", "udore", "wanyinli", "sinotex", "без бренда")
        if is_refurb_risk:
            score_brand = 35.0
            if rast_sc >= 20:
                flags.append("budget_aib_note")
        elif b_low in ("asus", "msi", "sapphire", "gigabyte", "powercolor", "nvidia"):
            score_brand = 94.0
        elif b_low in GPU_TIER1_AIB:
            score_brand = 84.0
        else:
            score_brand = 58.0

        # Segment & Group
        if is_non_gpu:
            seg, grp = "LED-контроллеры (не GPU)", "Не GPU"
        elif is_waterblock:
            seg, grp = "Водоблоки (Custom Loop)", "Водоблок (WB)"
        elif is_egpu:
            seg, grp = "Внешние eGPU-боксы", "eGPU-бокс"
        elif is_workstation:
            seg, grp = "Проф / Workstation (Quadro / RTX PRO)", "Workstation"
        elif rast_sc >= 72:
            seg, grp = "4K / Флагманы (5080 / 5090 / 4090)", "4K Флагман"
        elif rast_sc >= 54:
            seg, grp = "1440p / Предтоп (5070 / 5070 Ti / 9070)", "1440p Топ"
        elif rast_sc >= 38:
            seg, grp = "1080p–1440p / Средний (5060 / 5060 Ti / 9060 XT)", "Средний класс"
        elif rast_sc >= 16:
            seg, grp = "Бюджетные (3050–4060 / 5050 / RX 6600)", "Бюджет"
        else:
            seg, grp = "Затычки / Офисные (GT / ≤4 ГБ)", "Офис / Затычка"

        if not freq_raw:
            flags.append("missing_freq")
        if fans is None and not is_waterblock and not is_liquid:
            flags.append("missing_fans")

        is_main = (not is_non_gpu) and (not is_waterblock) and (not is_workstation) and (not is_egpu)
        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, GPU_TIER1_AIB)
        is_susp = is_non_gpu or (not r.get("_ok")) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if mtype_clean == "GDDR7":
            hl_parts.append("GDDR7")
        if vram_i >= 16:
            hl_parts.append(f"{vram_i} ГБ")
        if r.get("old_price"):
            hl_parts.append("Скидка")
        if is_liquid:
            hl_parts.append("СЖО")
        elif GPU_FLAGSHIP_COOL_RE.search(title):
            hl_parts.append("ТОП-охлад")

        vram_bucket = f"{vram_i} ГБ" if vram_i in (96, 48, 32, 24, 20, 16, 12, 10, 8, 6) else ("≤4 ГБ" if vram_i <= 4 else f"{vram_i} ГБ")
        sp = [
            ["Магазин", f"{store}" + (f" ({r['city']})" if r.get("city") else "")],
            ["Чип (GPU)", f"{chip_lbl} ({vendor})"],
            ["Видеопамять", f"{vram_i} ГБ {mtype_clean}" + (f" · {int(bus)}-bit" if bus else "")],
            ["Охлаждение", cool_lbl + (f" · {cool_raw}" if cool_raw and cool_lbl not in cool_raw else "")],
            ["Интерфейс / Частота", f"{iface_raw or '—'} · {freq_raw or '—'}"],
        ]
        if psu_raw:
            sp.append(["Рек. блок питания", psu_raw])
        if outputs_raw:
            sp.append(["Видеоразъёмы", outputs_raw])
        if size_raw:
            sp.append(["Габариты", size_raw])
        if r.get("installment_price"):
            sp.append(["Цена в рассрочку (DNS)", f"{int(r['installment_price']):,} ₸".replace(",", " ")])
        elif r.get("installment_note"):
            sp.append(["Условия оплаты (DNS)", str(r["installment_note"])])
        if r.get("old_price"):
            sp.append(["Цена до скидки", f"{int(r['old_price']):,} ₸".replace(",", " ")])
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        c4_val = psu_raw or (f"{iface_raw} · {int(bus)}-bit" if (iface_raw and bus) else (iface_raw or "—"))

        # Dedup key includes store so Kaspi.kz and DNS-Shop.kz cards remain comparable side-by-side!
        base_mk = make_mkey(brand, title, f"{chip_lbl}|{vram_i}|{fans or 0}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": chip_lbl, "f2": vram_bucket, "f3": cool_bucket,
            "b1": vram_i >= 12, "b2": vendor == "NVIDIA",
            "m1": int(rast_sc), "m2": vram_i,
            "c1": chip_lbl, "c2": f"{vram_i} ГБ {mtype_clean}",
            "c3": cool_lbl, "c4": c4_val,
            "sp": sp,
            "s": [round(float(rast_sc), 1), round(float(rt_sc), 1), round(score_vram, 1), round(float(feat_sc), 1),
                  round(score_cool, 1), round(score_gen, 1), round(float(eff_sc), 1), round(score_brand, 1)],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "gpus", "title": format_multi_store_title("Видеокарты ", raw), "icon": "gpus",
        "all_main_label": "Все видеокарты",
        "search_placeholder": "Поиск: RTX 5070 Ti, 5060 Ti 16, 5080, RX 9070 XT, 9060 XT, Palit, ASUS TUF, DNS...",
        "score_labels": [
            "Чистый FPS (Растеризация)", "Ray Tracing + ИИ (CUDA)", "Видеопамять (VRAM/шина)",
            "DLSS 4 / FSR 4 / AV1", "Охлаждение (вентиляторы)", "Поколение (GDDR7/PCIe 5)",
            "Энергоэффективность", "Бренд и исполнение"
        ],
        "presets": [
            {"id": "balanced", "label": "Универсальный",   "w": [40, 18, 14,  7,  9, 2, 5, 5]},
            {"id": "gaming",   "label": "Чистый FPS (1440p/4K)", "w": [44, 14, 18, 10, 8, 2, 2, 2]},
            {"id": "ai",       "label": "ИИ / Рендер / CUDA", "w": [14, 38, 28,  6, 6, 4, 2, 2],
             "constraints": {"b2": True, "min_m2": 12}, "constraint_note": "Только NVIDIA (CUDA) с видеопамятью от 12 ГБ"},
            {"id": "quiet",    "label": "Тихая / Холодная",  "w": [24, 14, 14,  8, 22, 2, 10, 6]},
            {"id": "value",    "label": "1080p Оптимум",     "w": [34, 14, 14, 14,  8, 4, 8, 4]},
        ],
        "segments": [
            {"id": "4K / Флагманы (5080 / 5090 / 4090)",             "label": "4K Флагманы"},
            {"id": "1440p / Предтоп (5070 / 5070 Ti / 9070)",        "label": "1440p Предтоп"},
            {"id": "1080p–1440p / Средний (5060 / 5060 Ti / 9060 XT)", "label": "Средний (5060/9060)"},
            {"id": "Бюджетные (3050–4060 / 5050 / RX 6600)",         "label": "Бюджет"},
            {"id": "Затычки / Офисные (GT / ≤4 ГБ)",                 "label": "Офис / Затычки"},
            {"id": "Проф / Workstation (Quadro / RTX PRO)",          "label": "Workstation"},
            {"id": "Водоблоки (Custom Loop)",                        "label": "Водоблоки (WB)"},
            {"id": "Внешние eGPU-боксы",                             "label": "Внешние eGPU"},
            {"id": "LED-контроллеры (не GPU)",                       "label": "LED (не GPU)"},
        ],
        "budget_chips": [
            {"val": 200000, "label": "до 200k"}, {"val": 350000, "label": "до 350k"},
            {"val": 500000, "label": "до 500k"}, {"val": 750000, "label": "до 750k"}, {"val": 1200000, "label": "до 1.2M"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс видеокарты (0–100)"},
            {"id": "m1",  "label": "Чистый FPS рейтинг (0–100)"},
            {"id": "m2",  "label": "Объём VRAM (ГБ)"},
            {"id": "tr",  "label": "Индекс доверия"},
        ],
        "f1_label": "Чип (GPU)", "f2_label": "VRAM",
        "f3_label": "Охлад",
        "f3_options": [
            ["ALL", "Любое"],
            ["3 вент. / СЖО", "3 вент. / СЖО"],
            ["2 вентилятора", "2 вентилятора"],
            ["1 вент. / пассив", "1 вент. / компакт"],
            ["Водоблок (WB)", "Водоблок (Custom Loop)"],
            ["Не указано", "Не указано"],
        ],
        "b1_label": "VRAM ≥ 12 ГБ", "b2_label": "NVIDIA (DLSS/CUDA)",
        "grp_label": "Класс", "diamond_group": "4K Флагман",
        "cols": ["Чип (GPU)", "Память", "Охлаждение", "Рек. БП / Шина"],
        "color_map": {
            "4K Флагман": "#f59e0b", "1440p Топ": "#ef4444", "Средний класс": "#2563eb",
            "Бюджет": "#10b981", "Офис / Затычка": "#94a3b8", "Workstation": "#7c3aed",
            "Водоблок (WB)": "#06b6d4", "eGPU-бокс": "#0ea5e9", "Не GPU": "#cbd5e1",
        },
        "flag_text": {
            "chip_rescued": "Чип GPU распознан из названия (поле чипа было пустым/кодовым)",
            "unknown_gpu_chip": "Неизвестный или редкий чип GPU — производительность оценена консервативно",
            "non_gpu_separated": "LED-контроллер Novastar/Huidu (не видеокарта — отсеян из рейтинга)",
            "vram_8gb_note": "Версия 8 ГБ — для 1440p/ультра-текстур предпочтительнее вариант на 16 ГБ",
            "vram_cut_bus_note": "Урезанная шина памяти относительно старшей версии (12 ГБ / 8 ГБ)",
            "vram_type_corrected": "Тип памяти исправлен: GT 710/730 (D3) не поддерживают GDDR6 — это DDR3",
            "budget_aib_note": "Бюджетный AIB-вендор — часто встречаются восстановленные чипы, проверяйте гарантию",
            "missing_freq": "В карточке не указана частота видеочипа (GPU)",
            "missing_fans": "В карточке не указано количество вентиляторов",
        },
        "audit_labels": {
            "chip_rescued": "Чипов распознано из названия",
            "vram_type_corrected": "Типов памяти исправлено (GT 710/730: DDR3 вместо GDDR6)",
            "non_gpu_separated": "LED-контроллеров (не GPU) отсеяно",
            "wb_separated": "Карт с голым водоблоком (Custom Loop WB) вынесено",
            "workstation_separated": "Workstation (Quadro/PRO/AI) в отдельном сегменте",
            "egpu_separated": "Внешних eGPU-боксов в отдельном сегменте",
            "duplicates_flagged": "Дублей карточек помечено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}База FPS RTX 50/40 + RX 9000 · {audit_c.get('chip_rescued', 0)} чипов распознано · LED-платы отсеяны",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("gpus", cfg, records, audit)


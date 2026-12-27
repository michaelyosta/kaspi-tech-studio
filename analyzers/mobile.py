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
from .brands import PHONE_BRANDS, RUGGED_BRANDS, TABLET_BRANDS

SOC_TABLE = [
    # Qualcomm Snapdragon (require snapdragon/qualcomm/sm prefix for numeric codes!)
    (r"(?:snapdragon|qualcomm)\s*8\s*elite|sm8750|sm8850", 100, "Snapdragon 8 Elite"),
    (r"(?:snapdragon|qualcomm)\s*8\s*gen\s*5", 100, "Snapdragon 8 Gen 5"),
    (r"(?:snapdragon|qualcomm)\s*8\s*gen\s*3|sm8650", 92, "Snapdragon 8 Gen 3"),
    (r"(?:snapdragon|qualcomm)\s*8s\s*gen\s*4|sm8735", 89, "Snapdragon 8s Gen 4"),
    (r"(?:snapdragon|qualcomm)\s*8\s*gen\s*2|sm8550", 85, "Snapdragon 8 Gen 2"),
    (r"(?:snapdragon|qualcomm)\s*8s\s*gen\s*3|sm8635", 83, "Snapdragon 8s Gen 3"),
    (r"(?:snapdragon|qualcomm)\s*7\+\s*gen\s*3|sm7675", 81, "Snapdragon 7+ Gen 3"),
    (r"(?:snapdragon|qualcomm)\s*8\+\s*gen\s*1|sm8475", 77, "Snapdragon 8+ Gen 1"),
    (r"(?:snapdragon|qualcomm)\s*7\+\s*gen\s*2", 76, "Snapdragon 7+ Gen 2"),
    (r"(?:snapdragon|qualcomm)\s*8\s*gen\s*1|sm8450", 74, "Snapdragon 8 Gen 1"),
    (r"(?:snapdragon|qualcomm)\s*7\s*gen\s*4", 73, "Snapdragon 7 Gen 4"),
    (r"(?:snapdragon|qualcomm)\s*7s\s*gen\s*4", 71, "Snapdragon 7s Gen 4"),
    (r"(?:snapdragon|qualcomm)\s*870|sm8250-ac", 70, "Snapdragon 870"),
    (r"(?:snapdragon|qualcomm)\s*7\s*gen\s*3|sm7550", 69, "Snapdragon 7 Gen 3"),
    (r"(?:snapdragon|qualcomm)\s*7s\s*gen\s*3|sm7635", 68, "Snapdragon 7s Gen 3"),
    (r"(?:snapdragon|qualcomm)\s*888", 68, "Snapdragon 888"),
    (r"(?:snapdragon|qualcomm)\s*(?:865|860|855)", 65, "Snapdragon 865/860"),
    (r"(?:snapdragon|qualcomm)\s*(?:7s\s*gen\s*2|7\s*gen\s*1)", 59, "Snapdragon 7s Gen 2"),
    (r"(?:snapdragon|qualcomm)\s*(?:778g|782g|768g|765g?)", 58, "Snapdragon 778G/765G"),
    (r"(?:snapdragon|qualcomm)\s*(?:6\s*gen\s*[34]|6s\s*(?:4g\s*)?gen\s*4)", 57, "Snapdragon 6 Gen 3/4"),
    (r"(?:snapdragon|qualcomm)\s*(?:6\s*gen\s*1|6s\s*(?:4g\s*)?gen\s*3)", 53, "Snapdragon 6 Gen 1"),
    (r"(?:snapdragon|qualcomm)\s*(?:750g?|732g?|730g?|720g?|712|710|695)", 49, "Snapdragon 695 / 720G"),
    (r"(?:snapdragon|qualcomm)\s*(?:4\s*gen\s*2|4s\s*gen\s*2|6s\s*(?:4g\s*)?gen\s*2)", 46, "Snapdragon 4 Gen 2 / 6s"),
    (r"(?:snapdragon|qualcomm)\s*(?:4\s*gen\s*1|6s\s*(?:4g\s*)?gen\s*1)", 43, "Snapdragon 6s / 4 Gen 1"),
    (r"(?:snapdragon|qualcomm)\s*685", 40, "Snapdragon 685"),
    (r"(?:snapdragon|qualcomm)\s*(?:680|665|662)", 38, "Snapdragon 680"),
    # MediaTek Dimensity
    (r"dimensity\s*9500s", 96, "Dimensity 9500s"),
    (r"dimensity\s*9500", 100, "Dimensity 9500"),
    (r"dimensity\s*9400\+?", 98, "Dimensity 9400"),
    (r"dimensity\s*9300\+?", 93, "Dimensity 9300"),
    (r"dimensity\s*8500", 88, "Dimensity 8500"),
    (r"dimensity\s*9200\+?", 85, "Dimensity 9200"),
    (r"dimensity\s*(?:8450|8400)", 84, "Dimensity 8400"),
    (r"dimensity\s*(?:8350|8300)", 80, "Dimensity 8300/8350"),
    (r"dimensity\s*9000\+?", 79, "Dimensity 9000"),
    (r"dimensity\s*(?:8200|8250)", 72, "Dimensity 8200"),
    (r"dimensity\s*(?:8100|8050|8020)", 68, "Dimensity 8100/8050"),
    (r"dimensity\s*7360(?:\s*-?\s*turbo)?", 65, "Dimensity 7360"),
    (r"dimensity\s*(?:7400|7350|7300|7200)", 62, "Dimensity 7200/7300"),
    (r"dimensity\s*7100", 59, "Dimensity 7100"),
    (r"dimensity\s*(?:7050|7025|7020|1080)", 55, "Dimensity 7050"),
    (r"dimensity\s*(?:6400|6300|6100|6080|6020|700)", 47, "Dimensity 6300"),
    # Samsung Exynos
    (r"exynos\s*2600", 98, "Exynos 2600"),
    (r"exynos\s*2500", 93, "Exynos 2500"),
    (r"exynos\s*2400", 87, "Exynos 2400"),
    (r"exynos\s*1680", 75, "Exynos 1680"),
    (r"exynos\s*1580", 71, "Exynos 1580"),
    (r"exynos\s*1480", 66, "Exynos 1480"),
    (r"exynos\s*(?:2200|2100)", 68, "Exynos 2200"),
    (r"exynos\s*1380", 57, "Exynos 1380"),
    (r"exynos\s*1280", 50, "Exynos 1280"),
    (r"exynos\s*(?:1330|850)", 44, "Exynos 1330"),
    # Google Tensor
    (r"tensor\s*g6", 94, "Google Tensor G6"),
    (r"tensor\s*g5", 89, "Google Tensor G5"),
    (r"tensor\s*g4", 80, "Google Tensor G4"),
    (r"tensor\s*g3", 73, "Google Tensor G3"),
    (r"tensor\s*g2", 65, "Google Tensor G2"),
    # Huawei Kirin
    (r"kirin[\s\-]*(?:9020|9030)", 83, "Kirin 9020"),
    (r"kirin[\s\-]*(?:t93\s*pro|t93c|t93)", 82, "Kirin T93"),
    (r"kirin[\s\-]*(?:9010|t92[abcd]?|t90)", 79, "Kirin 9010 / T90 / T92"),
    (r"kirin[\s\-]*9000", 76, "Kirin 9000"),
    (r"kirin[\s\-]*8020", 72, "Kirin 8020"),
    (r"kirin[\s\-]*(?:8000|t80|t82)", 64, "Kirin 8000 / T80"),
    (r"k[ıi]r[ıi]n[\s\-]*710\s*a?", 30, "Kirin 710A"),
    # MediaTek Helio & Budget
    (r"(?:helio|mtk)\s*(?:g200|g100|g99)", 46, "Helio G99/G100"),
    (r"helio\s*(?:g96|g95|g92)", 40, "Helio G96"),
    (r"helio\s*(?:g91|g88|g85|g81|g80)", 34, "Helio G85/G88"),
    (r"mtk?\s*8788", 30, "MediaTek MT8788"),
    (r"helio\s*g70", 28, "Helio G70"),
    (r"helio\s*(?:g37|g36|g35|g25|p35|p22t?|a25|a22|a20)", 18, "Helio G36/A25 (слабый)"),
    # Unisoc & Ancient Scam Chips
    (r"(?:unisoc|unicos|unicoc|tiger)(?:\s*tiger)?\s*(?:t9100|t8300|t820|t770)", 52, "Unisoc T820/T9100"),
    (r"(?:unisoc|unicos|unicoc|tiger)(?:\s*tiger)?\s*(?:t8100|t760|t750|t620)", 45, "Unisoc T760/T8100"),
    (r"(?:unisoc|unicos|unicoc|tiger)(?:\s*tiger)?\s*(?:t7300|t7280|t7255|t7253|t7250|t7225|t7200|t618|t616|t615|t612|t610|t606|t603)", 34, "Unisoc T606/T616"),
    (r"(?:unisoc|unicos|unicoc|tiger)(?:\s*tiger)?\s*t310", 24, "Unisoc T310"),
    (r"sc9863|sc9832e?|sc7731|mt6580|mt6735|mt6737|mt6739|mt6750|mt6753|mt8167|mt8765|mt8766|mt8768|allwinner|rk3326|rk3562", 14, "Бюджетный/устаревший чип"),
]
SCAM_SOC_RE = re.compile(r"mt6580|mt6735|mt6737|mt6739|mt6750|mt6753|sc7731|sc9863|allwinner\s*a133|rk3326", re.I)

APPLE_SOC_TABLE = [
    (r"\bm5\b", 100, "Apple M5"), (r"\bm4\b", 100, "Apple M4"), (r"\bm3\b", 97, "Apple M3"),
    (r"\bm2\b", 92, "Apple M2"), (r"\bm1\b", 86, "Apple M1"),
    (r"a20\s*pro", 100, "Apple A20 Pro"), (r"\ba20\b", 98, "Apple A20"),
    (r"a19\s*pro", 100, "Apple A19 Pro"), (r"\ba19\b", 96, "Apple A19"),
    (r"a18\s*pro", 97, "Apple A18 Pro"), (r"\ba18\b", 92, "Apple A18"),
    (r"a17\s*pro", 90, "Apple A17 Pro"), (r"\ba16\b", 82, "Apple A16"),
    (r"\ba15\b", 74, "Apple A15"), (r"\ba14\b", 64, "Apple A14"), (r"\ba13\b", 54, "Apple A13"),
]

def score_soc(cpu_str: str, title: str, brand: str = "") -> tuple[float, str, bool]:
    b_low = brand.strip().lower()
    cpu_low = re.sub(r"[®™\xa0]+", " ", (cpu_str or "")).lower()
    t_low = re.sub(r"[®™\xa0]+", " ", (title or "")).lower()
    txt = f"{cpu_low} | {t_low}"
    is_scam_chip = bool(SCAM_SOC_RE.search(cpu_low))

    # Apple chips ONLY for Apple devices!
    if b_low == "apple":
        for pat, sc, lbl in APPLE_SOC_TABLE:
            if re.search(pat, txt, re.I):
                return float(sc), lbl, False
        if "iphone 18 pro" in t_low: return 100.0, "Apple A20 Pro", False
        if "iphone 18" in t_low: return 98.0, "Apple A20", False
        if "iphone 17 pro" in t_low: return 100.0, "Apple A19 Pro", False
        if "iphone air" in t_low: return 97.0, "Apple A19 Pro", False
        if "iphone 17" in t_low: return 96.0, "Apple A19", False
        if "iphone 16 pro" in t_low: return 97.0, "Apple A18 Pro", False
        if "iphone 16" in t_low: return 92.0, "Apple A18", False
        if "iphone 15 pro" in t_low: return 90.0, "Apple A17 Pro", False
        if "iphone 15" in t_low or "iphone 14 pro" in t_low: return 82.0, "Apple A16", False
        if "iphone 14" in t_low or "iphone 13" in t_low: return 74.0, "Apple A15", False
        if "ipad pro" in t_low and ("2024" in t_low or "2025" in t_low or "2026" in t_low): return 100.0, "Apple M4/M5", False
        if "ipad air" in t_low and "2025" in t_low: return 97.0, "Apple M3", False
        if "ipad air" in t_low and "2024" in t_low: return 92.0, "Apple M2", False
        if "ipad" in t_low and "2025" in t_low: return 82.0, "Apple A16", False

    # Match non-Apple SoCs primarily in cpu_str first (avoids false positives on scam model names!)
    for pat, sc, lbl in SOC_TABLE:
        if re.search(pat, cpu_low, re.I):
            return float(sc), lbl, is_scam_chip
    for pat, sc, lbl in SOC_TABLE:
        if re.search(pat, t_low, re.I):
            return float(sc), lbl, is_scam_chip

    return 28.0, (cpu_str[:22] if cpu_str else "Не указан"), is_scam_chip


def analyze_smartphones():
    kaspi_raw = load_raw("smartphones")
    dns_raw = load_extra_store_raws("smartphones")
    raw = kaspi_raw + dns_raw
    dns_loaded = len(dns_raw)
    audit_c = Counter()
    audit_ex: dict[str, list] = {}
    def rec_aud(k, n, p, d):
        audit_c[k] += 1
        if len(audit_ex.setdefault(k, [])) < 10:
            audit_ex[k].append({"name": n, "price": int(p), "detail": d})

    records = []
    for r in raw:
        price = int(r.get("price") or 0)
        if price <= 0:
            continue
        store = str(r.get("store") or "Kaspi.kz")
        title = str(r.get("title") or "")
        brand = str(r.get("brand") or "")
        t_low = title.lower()
        b_low = brand.lower()
        flags = []

        _cpu_model = gspec(r, "smartphones*processor", "Модель процессора")
        _cpu_fam = gspec(r, "Процессор")
        cpu = (
            f"{_cpu_fam} {_cpu_model}".strip()
            if (_cpu_model and _cpu_fam and _cpu_fam.lower() not in _cpu_model.lower())
            else (_cpu_model or _cpu_fam)
        )
        ram_raw = gspec(r, "smartphones*smartphone ram size", "Объем оперативной памяти", "оперативной памяти")
        rom_raw = gspec(r, "smartphones*memory size", "Объем встроенной памяти", "встроенной памяти")
        disp_tech = gspec(r, "smartphones*technology", "smartphones*display type #combined", "Технология изготовления экрана", "Технология экрана", "Тип матрицы", "Дисплей")
        diag_raw = gspec(r, "smartphones*display diagonal", "Диагональ экрана (дюйм)", "Диагональ")
        res_raw = gspec(r, "smartphones*screen resolution #combined", "Разрешение экрана", "Разрешение дисплея")
        hz_raw = gspec(r, "smartphones*screen refresh rate", "Частота обновления экрана", "Частота обновления")
        cam_raw = gspec(r, "smartphones*photocam #combined", "Фотокамера")
        mp_raw = gspec(r, "smartphones*camera megapixels", "Количество мегапикселей основной камеры", "мегапикселей основной")
        vid_raw = gspec(r, "smartphones*videocam #combined", "Разрешение видео и частота кадров", "Разрешение видеосъемки", "Видеосъемка")
        bat_raw = gspec(r, "smartphones*battery capacity", "Емкость аккумулятора")
        fast_chg = gspec(r, "smartphones*fast charging support", "Быстрая зарядка", "быстрой зарядки").lower() in ("true", "да", "есть")
        wl_chg = gspec(r, "smartphones*wireless charging support", "Поддержка беспроводной зарядки", "беспроводной зарядки").lower() in ("true", "да", "есть")
        net_raw = gspec(r, "Поддержка стандартов сотовой связи", "Стандарт связи", "Мобильный интернет", "Связь")
        net_5g_bands = gspec(r, "Поддерживаемые частоты 5G")
        ifaces_raw = gspec(r, "Беспроводные интерфейсы", "Интерфейсы")
        has_5g = (
            (gspec(r, "smartphones*5g", "Поддержка 5G").lower() in ("true", "да", "есть"))
            or bool(re.search(r"\b5g\b", f"{net_raw} {title}".lower()))
            or bool(net_5g_bands)
        )
        has_nfc = (
            (gspec(r, "smartphones*nfc technology", "NFC").lower() in ("true", "да", "есть"))
            or bool(re.search(r"\bnfc\b", ifaces_raw.lower()))
        )
        ois_raw = gspec(r, "Оптическая стабилизация").lower()
        esim_cnt_raw = gspec(r, "Количество eSIM")
        ip_raw = gspec(r, "Степень защиты IP")
        sim = gspec(r, "smartphones*sim card type", "Формат SIM-карт", "Размер SIM-карт", "Тип SIM-карты", "Тип SIM")
        design = gspec(r, "smartphones*design", "Тип корпуса", "Конструкция")
        mat = " ".join(filter(None, [
            gspec(r, "smartphones*material", "Материал"),
            gspec(r, "Материал задней панели"),
            gspec(r, "Материал граней"),
        ]))
        wt_raw = gspec(r, "smartphones*weight", "Вес смартфона", "Вес")
        os_raw = gspec(r, "smartphones*operating system #combined", "Операционная система")
        add = " ".join(filter(None, [
            gspec(r, "smartphones*additions", "Особенности"),
            ("Оптическая стабилизация" if ois_raw in ("есть", "да", "true") else ""),
            ip_raw,
        ]))
        full = f"{title} | {cpu} | {disp_tech} | {cam_raw} | {design} | {mat} | {add}".lower()

        soc_sc, soc_lbl, is_scam_chip = score_soc(cpu, title, brand)
        if soc_sc == 28.0 and soc_lbl != "Helio G70":
            flags.append("soc_estimated")
        ram = parse_num(ram_raw)
        rom = parse_num(rom_raw)
        if rom and rom <= 2 and ("тб" in rom_raw.lower() or "tb" in rom_raw.lower()):
            rom = rom * 1024
        bat = parse_num(bat_raw)
        diag = parse_num(diag_raw)
        wt = parse_num(wt_raw)

        # Scam / Fake phone detection (split hardware vs price anomalies so price NEVER mutates s[])
        is_hw_scam = False
        is_price_anomaly = False
        if is_scam_chip and ((ram and ram >= 8) or (rom and rom >= 256) or has_5g):
            is_hw_scam = True
            flags.append("scam_specs_detected")
            rec_aud("scam_specs_detected", title, price, f"Фейк-характеристики ({ram}ГБ/{rom}ГБ) на древнем чипе {cpu}")
        if price < 85000 and ((ram and ram >= 16) or (rom and rom >= 512)) and b_low not in PHONE_BRANDS:
            is_price_anomaly = True
            flags.append("scam_memory_detected")
            rec_aud("scam_memory_detected", title, price, f"Нереальные {ram}ГБ/{rom}ГБ за {price:,} ₸ у неизвестного бренда")
        if ("iphone" in t_low and b_low != "apple") or ("galaxy s2" in t_low and b_low != "samsung"):
            is_hw_scam = True
            flags.append("replica_suspected")
            rec_aud("replica_suspected", title, price, "Подозрение на подделку флагмана")

        is_fold = any(k in t_low for k in ("fold", "flip", "razr", "mate xt", "find n", "mix fold", "magic v"))
        is_rugged = (b_low in RUGGED_BRANDS) or (bat is not None and bat >= 9000) or (wt is not None and wt >= 290)
        is_ios = "ios" in os_raw.lower() or b_low == "apple"

        _is_known_budget_soc = bool(re.search(r"helio|unisoc|unicos|sc9863|sc7731|mt65|mt67|mt81|mt87|tiger\s*t|бюджетный/устаревший", soc_lbl.lower()))
        if (not is_fold) and (not is_rugged) and _is_known_budget_soc and price >= 350000 and (
            re.search(r"\+\s*(?:зонт|наушник|кабель|колонк|повербанк|рюкзак|сумк)|рго\b", t_low)
            or price >= 450000
        ):
            is_price_anomaly = True
            flags.append("scam_bundle_detected")
            rec_aud("scam_bundle_detected", title, price, f"Аномально завышенная цена ({price:,} ₸) / бандл с подарками для бюджетного SoC ({soc_lbl})")
        is_scam = is_hw_scam or is_price_anomaly

        # Screen score (LTPO OLED 120Hz > AMOLED 120Hz > OLED 60Hz > IPS 120Hz > IPS 60-90Hz)
        is_oled = any(k in full for k in ("oled", "amoled", "super retina", "dynamic amoled", "p-oled", "ltpo"))
        is_ltpo = "ltpo" in full or any(k in t_low for k in ("iphone 15 pro", "iphone 16 pro", "iphone 17", "iphone 18", "iphone air", "s24", "s25", "s26", "xiaomi 14", "xiaomi 15", "xiaomi 16", "xiaomi 17", "oneplus 12", "oneplus 13", "pixel 9 pro", "pixel 10", "magic 6 pro", "magic 7 pro", "find x8", "x200"))
        hz = parse_num(hz_raw)
        if hz is None:
            if is_ltpo or re.search(r"120\s*(?:гц|hz)|144\s*(?:гц|hz)", full):
                hz = 120.0
            elif is_ios and not any(k in t_low for k in ("pro", "17", "18", "air")):
                hz = 60.0
            elif is_oled and soc_sc >= 55:
                hz = 120.0
            else:
                hz = 90.0 if soc_sc >= 40 else 60.0
        # Resolution height/width check (conservative 720p fallback for budget phones when res is missing!)
        m_res = re.search(r"(\d{3,4})\s*[xх×]\s*(\d{3,4})", res_raw)
        min_side = min(int(m_res.group(1)), int(m_res.group(2))) if m_res else (1080 if soc_sc >= 50 else 720)
        if is_oled and hz >= 120:
            score_disp = 96.0 if (is_ltpo or min_side >= 1200) else 86.0
        elif is_oled:
            score_disp = 74.0  # e.g. iPhone 16 OLED 60Hz
        elif hz >= 120 and min_side >= 1000:
            score_disp = 62.0
        elif min_side >= 1000:
            score_disp = 50.0
        else:
            score_disp = 32.0  # 720p HD IPS

        # Memory score (with iOS RAM parity + hardware-only scam clamp)
        eff_ram = (ram * 1.5 if is_ios else ram) if ram else 6.0
        if is_hw_scam:
            eff_ram = 3.0
        ram_sc = min(100.0, max(20.0, (eff_ram / 16.0) * 100.0))
        rom_v = 64.0 if is_hw_scam else (rom if rom else 128.0)
        rom_sc = min(100.0, max(20.0, (math.log2(max(32.0, rom_v)) - 5.0) / 5.0 * 100.0))  # 32GB=0 .. 1TB=100
        score_mem = round(0.55 * ram_sc + 0.45 * rom_sc, 1)

        # Camera score (OIS + multi-lens + 4K/8K video + real brand tier; gate s[3]=100 on explicit OIS+tele+4K!)
        explicit_ois = (
            "ois" in full or "оптическая стабилиз" in full or ois_raw in ("есть", "да", "true")
        )
        has_ois = (
            explicit_ois or soc_sc >= 82
            or any(k in t_low for k in ("pixel", "iphone", "galaxy s", "xiaomi 14", "xiaomi 15", "xiaomi 16", "xiaomi 17"))
            or (soc_sc >= 65 and any(k in t_low for k in ("ultra", " pro")))
        )
        has_tele = any(k in full for k in ("телефото", "перископ", "periscope", "3x", "5x", "тройная камера", "четверная"))
        has_4k60 = bool(re.search(r"(3840|2160|4k).*(60|120|240)", vid_raw.lower()))
        has_4k = bool(re.search(r"3840|2160|4k|7680|4320|8k", vid_raw.lower()))
        cam_spec_empty = not (cam_raw or mp_raw or vid_raw)
        score_cam = 36.0
        if has_ois: score_cam += 20.0
        if has_tele and soc_sc >= 65: score_cam += 16.0
        if has_4k60: score_cam += 14.0
        elif has_4k: score_cam += 8.0
        if b_low in ("apple", "samsung", "google", "vivo", "oppo", "xiaomi", "huawei", "honor", "sony") and soc_sc >= 75:
            score_cam += 14.0
        if not (explicit_ois and has_tele and (has_4k or has_4k60)):
            score_cam = min(88.0, score_cam)
        if cam_spec_empty:
            score_cam = min(68.0, score_cam)
        if is_hw_scam: score_cam = 15.0
        score_cam = min(100.0, score_cam)

        # Battery & Charging (capped sensibly so 22000mAh rugged bricks don't break normal scale;
        # missing battery drops below the <3500 mAh floor of 20.0)
        if bat:
            bat_eff = min(7000.0, bat)
            if is_ios:
                bat_eff = min(6500.0, bat * 1.25)  # iOS battery efficiency parity
            bat_sc = float(np.clip((bat_eff - 3000.0) / 3800.0 * 75.0, 20.0, 78.0))
        else:
            bat_sc = 15.0
        if fast_chg: bat_sc += 12.0
        if wl_chg: bat_sc += 10.0
        score_bat = round(min(100.0, bat_sc), 1)

        # Build & IP protection
        has_ip68 = any(k in full for k in ("водозащит", "ip68", "ip69", "ip67"))
        has_metal = any(k in mat.lower() for k in ("титан", "металл", "алюмин", "керамик"))
        score_build = 42.0 + (28.0 if has_ip68 else 0.0) + (20.0 if has_metal else (10.0 if "стекло" in mat.lower() else 0.0)) + (10.0 if b_low in ("apple", "samsung", "google", "sony", "oneplus", "xiaomi", "honor", "huawei") else 0.0)
        score_build = min(100.0, score_build)

        # Connectivity (5G + NFC + eSIM + USB-C)
        esim_n = int(parse_num(esim_cnt_raw) or 0)
        has_esim = esim_n > 0 or bool(re.search(r"\besim\b", (sim + " " + title).lower()))
        score_conn = 30.0 + (26.0 if has_5g and not is_hw_scam else 0.0) + (22.0 if has_nfc else 0.0) + (16.0 if has_esim else 0.0) + (6.0 if "type-c" in full else 0.0)
        score_conn = min(100.0, score_conn)

        # Ergonomics / compactness (165-210g sweet spot)
        if wt:
            if wt <= 185: score_ergo = 96.0
            elif wt <= 210: score_ergo = 84.0
            elif wt <= 235: score_ergo = 68.0
            else: score_ergo = max(25.0, 68.0 - (wt - 235.0) * 0.35)
        else:
            score_ergo = 65.0

        # Segment & Group
        if is_rugged:
            seg, grp = "Защищённые (Rugged)", "Защищённый"
        elif is_fold:
            seg, grp = "Складные (Fold / Flip)", "Складной"
        elif soc_sc >= 85:
            seg, grp = "Флагманы", "Флагман"
        elif soc_sc >= 70:
            seg, grp = "Субфлагманы", "Субфлагман"
        elif soc_sc >= 50:
            seg, grp = "Средний класс", "Средний"
        else:
            seg, grp = "Бюджетники", "Бюджетный"

        is_main = not is_rugged
        if is_rugged:
            audit_c["rugged_separated"] += 1

        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, PHONE_BRANDS)
        is_susp = is_scam or (not r.get("_ok")) or (b_low == "без бренда" and rev == 0) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if has_esim: hl_parts.append("eSIM")
        if has_ip68: hl_parts.append("IP68")
        if wl_chg: hl_parts.append("Беспр. заряд")

        mem_str = f"{int(ram) if ram else '?'} / {int(rom) if rom else '?'} ГБ"
        disp_str = f'{diag:.1f}" ' if diag else ""
        disp_str += ("OLED" if is_oled else "IPS") + f" {int(hz)} Гц"

        sp = [
            ["Процессор (SoC)", f"{soc_lbl} (балл {int(soc_sc)}/100)" + (f" · [{cpu}]" if cpu and cpu.lower() not in soc_lbl.lower() else "")],
            ["Экран", f"{disp_str} · {res_raw or '—'}"],
            ["Память", mem_str],
            ["Камеры", f"{cam_raw or mp_raw or '—'}" + (f" · Видео: {vid_raw}" if vid_raw else "")],
            ["Батарея и зарядка", f"{int(bat) if bat else '—'} мАч" + (" · Быстрая" if fast_chg else "") + (" · Беспроводная" if wl_chg else "")],
            ["Связь и защита", ", ".join(x for x, b in [("5G", has_5g), ("NFC", has_nfc), ("eSIM", has_esim), ("Водозащита", has_ip68)] if b) or "4G"],
            ["Корпус и вес", f"{mat or '—'} · {int(wt) if wt else '—'} г · {os_raw or '—'}"],
        ]
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        base_mk = make_mkey(brand, title, f"{ram}|{rom}|{'e' if has_esim else 's'}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": grp, "f2": "iOS" if is_ios else "Android / Harmony",
            "b1": has_esim, "b2": has_ip68,
            "m1": int(soc_sc), "m2": int(bat) if bat else 0,
            "c1": soc_lbl, "c2": disp_str, "c3": mem_str, "c4": f"{int(bat) if bat else '—'} мАч" + (" · eSIM" if has_esim else ""),
            "sp": sp,
            "s": [round(soc_sc, 1), round(score_disp, 1), round(score_mem, 1), round(score_cam, 1),
                  round(score_bat, 1), round(score_build, 1), round(score_conn, 1), round(score_ergo, 1)],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "smartphones", "title": format_multi_store_title("Смартфоны ", raw), "icon": "smartphones",
        "all_main_label": "Все смартфоны",
        "search_placeholder": "Поиск: iPhone, Galaxy S, POCO, Pixel, OnePlus, Snapdragon 8, Dimensity, eSIM, DNS...",
        "score_labels": ["Процессор (SoC)", "Экран (OLED + Гц)", "Память (ОЗУ/ПЗУ)", "Камера (OIS/видео)", "Батарея и зарядка", "Корпус и IP68", "5G / NFC / eSIM", "Компактность / вес"],
        "presets": [
            {"id": "balanced", "label": "Универсальный", "w": [24, 18, 14, 16, 12, 8, 6, 2]},
            {"id": "camera",   "label": "Камерофон",     "w": [18, 16, 12, 34,  8, 6, 4, 2]},
            {"id": "gaming",   "label": "Игровой",       "w": [34, 22, 18,  4, 16, 2, 4, 0]},
            {"id": "battery",  "label": "Автономность",  "w": [16, 14, 12,  8, 32, 10, 6, 2]},
            {"id": "compact",  "label": "Компакт / Бизнес","w":[20, 16, 12, 14,  8, 10, 8, 12]},
        ],
        "segments": [
            {"id": "Флагманы",            "label": "Флагманы"},
            {"id": "Субфлагманы",         "label": "Субфлагманы"},
            {"id": "Средний класс",       "label": "Средний класс"},
            {"id": "Бюджетники",          "label": "Бюджетники"},
            {"id": "Складные (Fold / Flip)","label": "Fold / Flip"},
            {"id": "Защищённые (Rugged)", "label": "Защищённые"},
        ],
        "budget_chips": [
            {"val": 100000, "label": "до 100k"}, {"val": 180000, "label": "до 180k"},
            {"val": 300000, "label": "до 300k"}, {"val": 450000, "label": "до 450k"}, {"val": 700000, "label": "до 700k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс смартфона (0–100)"}, {"id": "m1", "label": "Мощность SoC (0–100)"},
            {"id": "m2", "label": "Батарея (мАч)"}, {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Класс", "f2_label": "ОС",
        "b1_label": "eSIM", "b2_label": "Водозащита IP68",
        "grp_label": "Класс", "diamond_group": "Субфлагман",
        "cols": ["Процессор", "Экран", "Память", "Батарея"],
        "color_map": {
            "Флагман": "#7c3aed", "Субфлагман": "#f59e0b", "Средний": "#2563eb",
            "Бюджетный": "#10b981", "Складной": "#ec4899", "Защищённый": "#64748b",
        },
        "flag_text": {
            "scam_specs_detected": "Скам-карточка: фейковые ГБ/5G на древнем процессоре",
            "scam_memory_detected": "Скам-карточка: нереальные 16/512 ГБ в ультрабюджете",
            "replica_suspected": "Подозрение на подделку флагмана",
        },
        "audit_labels": {
            "scam_specs_detected": "Скам-смартфонов отсеяно", "scam_memory_detected": "Фейковой памяти отсеяно",
            "replica_suspected": "Подделок флагманов снято", "duplicates_flagged": "Дублей карточек помечено",
            "rugged_separated": "Бронефонов вынесено в сегмент",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}Реальная база бенчмарков SoC · защита от фейковых ГБ и подделок",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("smartphones", cfg, records, audit)


def analyze_tablets():
    kaspi_raw = load_raw("tablets")
    dns_raw = load_extra_store_raws("tablets")
    raw = kaspi_raw + dns_raw
    dns_loaded = len(dns_raw)
    audit_c = Counter()
    audit_ex: dict[str, list] = {}
    def rec_aud(k, n, p, d):
        audit_c[k] += 1
        if len(audit_ex.setdefault(k, [])) < 10:
            audit_ex[k].append({"name": n, "price": int(p), "detail": d})

    records = []
    for r in raw:
        price = int(r.get("price") or 0)
        if price <= 0:
            continue
        store = str(r.get("store") or "Kaspi.kz")
        title = str(r.get("title") or "")
        brand = str(r.get("brand") or "")
        t_low = title.lower()
        b_low = brand.lower()
        flags = []

        _tcpu_model = gspec(r, "tablets*processor/chipset", "tablets*processor #combined", "tablets*processor model", "Модель процессора")
        _tcpu_fam = gspec(r, "Процессор")
        cpu = (
            f"{_tcpu_fam} {_tcpu_model}".strip()
            if (_tcpu_model and _tcpu_fam and _tcpu_fam.lower() not in _tcpu_model.lower())
            else (_tcpu_model or _tcpu_fam)
        )
        ram_raw = gspec(r, "tablets*internal ram", "Объем оперативной памяти", "оперативной памяти")
        rom_raw = gspec(r, "tablets*storage capacity", "Объем встроенной памяти", "встроенной памяти")
        diag_raw = gspec(r, "tablets*display diagonal", "Диагональ экрана (дюйм)", "Диагональ")
        res_raw = gspec(r, "tablets*display resolution", "Разрешение экрана")
        scr_tech = gspec(r, "tablets*screen technology", "Технология изготовления экрана", "Дисплей")
        ppi_raw = gspec(r, "tablets*pixels per inch", "Плотность пикселей", "PPI")
        hz_tab_raw = gspec(r, "Частота обновления экрана")
        bat_raw = gspec(r, "tablets*battery capacity, ma*h", "Емкость аккумулятора")
        net_raw = gspec(r, "tablets*communication standards", "Поддержка стандартов сотовой связи", "Связь", "Тип сети")
        stylus_raw = gspec(r, "tablets*stylus", "Стилус в комплекте", "Наличие стилуса").lower() in ("true", "да", "есть")
        kb_inc_raw = gspec(r, "Клавиатура в комплекте").lower()
        kids_raw = gspec(r, "Детский дизайн").lower()
        sound_raw = gspec(r, "tablets*sound", "Звук")
        mat = gspec(r, "tablets*material", "Материал корпуса")
        wt_raw = gspec(r, "tablets*weight", "Вес")
        depth_raw = gspec(r, "tablets*depth", "Толщина")
        os_raw = gspec(r, "tablets*operating system", "Версия ОС", "Операционная система")
        comp_set = " | ".join(filter(None, [
            gspec(r, "tablets*complete set1", "tablets*features", "tablets*additionally", "Дополнительная комплектация", "Комплектация"),
            ("клавиатура" if kb_inc_raw in ("да", "есть", "true") else ""),
        ]))
        full = f"{title} | {cpu} | {scr_tech} | {hz_tab_raw} | {comp_set} | {net_raw}".lower()

        soc_sc, soc_lbl, is_scam_chip = score_soc(cpu, title, brand)
        if soc_sc == 28.0 and soc_lbl != "Helio G70":
            flags.append("soc_estimated")
        ram = parse_num(ram_raw)
        rom = parse_num(rom_raw)
        if rom and rom <= 2 and ("тб" in rom_raw.lower() or "tb" in rom_raw.lower()):
            rom = rom * 1024
        diag = parse_num(diag_raw)
        bat = parse_num(bat_raw)
        wt = parse_num(wt_raw)
        depth = parse_num(depth_raw)

        # AGGRESSIVE SCAM TABLET DETECTOR (split hardware vs price anomalies so price NEVER mutates s[])
        is_hw_scam = False
        is_price_anomaly = False
        is_known_tab = b_low in TABLET_BRANDS
        is_scam_bundle = bool(re.search(r"клавиатур.*мыш.*наушник|мыш.*клавиатур.*стилус|клавиатура.*стилус.*мышь", full)) and price < 120000 and not is_known_tab
        scam_brand_hay = f"{b_low} {t_low}"
        is_scam_brand_hit = (not is_known_tab) and bool(re.search(
            r"\b(?:umiio|smart\s*x|g-vill|g-viil|modio|atouch|c\s*idea|cidea|sail|oteeto|w&o|s-color|nodizz|"
            r"haidiko|ozct|meiroff|speq|hero\s*x|wintouch)\b",
            scam_brand_hay,
        ))
        if (b_low == "oem" or b_low == "без бренда") and ((ram and ram >= 16) or (rom and rom >= 1000)):
            is_scam_brand_hit = True
        if is_scam_chip and ((ram and ram >= 6) or (rom and rom >= 128) or "5g" in net_raw.lower() or "3000x" in res_raw.lower()):
            is_hw_scam = True
            flags.append("scam_tablet_detected")
            rec_aud("scam_tablet_detected", title, price, f"Скам-планшет: {ram}ГБ/{rom}ГБ/5G на древнем чипе {cpu}")
        elif b_low != "apple" and bool(re.search(r"\bapple\b|\bm[1-5]\b|\ba1[0-9]\s*(?:fusion|bionic|pro)\b", cpu.lower())):
            is_hw_scam = True
            flags.append("scam_tablet_detected")
            rec_aud("scam_tablet_detected", title, price, f"Фейк-процессор «{cpu}» на не-Apple планшете")
        elif is_scam_brand_hit:
            is_hw_scam = True
            flags.append("scam_tablet_detected")
            rec_aud("scam_tablet_detected", title, price, f"Известный скам-бренд планшетов ({brand or title[:25]}) за {price:,} ₸")
        elif not is_known_tab and price < 140000 and (soc_sc >= 68 or (ram and ram >= 12) or (rom and rom >= 512) or "3000x" in res_raw.lower() or "5g" in net_raw.lower()):
            is_price_anomaly = True
            flags.append("scam_tablet_detected")
            rec_aud("scam_tablet_detected", title, price, f"Скам-карточка ноунейма: нереальный чип/память/5G ({soc_lbl}, {ram}/{rom}ГБ) за {price:,} ₸")
        elif price < 110000 and ((ram and ram >= 12) or (rom and rom >= 512)) and not is_known_tab:
            is_price_anomaly = True
            flags.append("scam_memory_detected")
            rec_aud("scam_memory_detected", title, price, f"Фейк-память {ram}ГБ/{rom}ГБ за {price:,} ₸")
        elif is_scam_bundle:
            is_price_anomaly = True
            flags.append("scam_bundle_detected")
            rec_aud("scam_bundle_detected", title, price, "Классический ноунейм скам-комплект (клавиатура+мышь+наушники+стилус)")
        elif (not is_known_tab) and price < 85000 and (
            (price < 60000 and ((ram and ram >= 6) or (rom and rom >= 128)))
            or any(k in cpu.lower() for k in ("deca-core", "mt8775", "10-ядер", "cortex a35", "cortex-a7", "cortex a7", "mtk, 1.6"))
        ):
            is_price_anomaly = True
            flags.append("scam_tablet_detected")
            rec_aud("scam_tablet_detected", title, price, f"Подозрительный ультрабюджетный ноунейм ({ram or '?'}ГБ/{rom or '?'}ГБ, {cpu or '—'}) за {price:,} ₸")
        is_scam = is_hw_scam or is_price_anomaly

        is_kids = (kids_raw in ("да", "есть", "true")) or any(k in t_low for k in ("детск", "kids", "для детей"))
        is_kiosk_or_tv = (
            (diag is not None and diag >= 18.0)
            or any(k in t_low for k in (
                "touchscreen smart tv", "touchscreen", "smart tv", "на ножке",
                "инфокиоск", "киоск", "kiosk", "интерактивн", "smart display",
                "smart displey", "smart screen", "all-in-one machine",
            ))
        )
        if is_kiosk_or_tv:
            audit_c["kiosk_or_tv_separated"] += 1
        is_main = (not is_kids) and (not is_kiosk_or_tv)
        is_ipados = "ipados" in os_raw.lower() or b_low == "apple"

        # Screen (OLED / Mini-LED / PaperMatte / 120-144Hz / 2.5K-3K)
        # Keep score_disp strictly hardware-driven; route suspected fake-OLED flags strictly to susp/trust.
        inferred_oled_model = (
            (b_low == "apple" and "ipad pro" in t_low and bool(re.search(r"\b(?:2024|2025|2026|m4|m5)\b", t_low)))
            or (bool(re.search(r"tab\s*s(?:9|10|11|12)\b", t_low)) and not bool(re.search(r"\b(?:fe|lite)\b", t_low)))
        )
        is_oled = any(k in full for k in ("oled", "amoled", "tandem")) or inferred_oled_model
        fake_oled_suspected = is_oled and not is_known_tab and not inferred_oled_model and price < 120000
        if fake_oled_suspected:
            flags.append("scam_tablet_detected")
            rec_aud("scam_tablet_detected", title, price, f"Фейк-OLED на бюджетном ноунейм-планшете за {price:,} ₸")
        is_pm = "papermatte" in full or "матовый" in full
        m_res = re.search(r"(\d{3,4})\s*[xх×]\s*(\d{3,4})", res_raw)
        pix = (int(m_res.group(1)) * int(m_res.group(2))) if m_res else None
        is_hi_hz = bool(re.search(r"120\s*(?:гц|hz)|144\s*(?:гц|hz)|ipad\s*pro|pro\s*m[1-5]|(?:xiaomi|redmi|poco|oneplus|honor)\s*pad\s*[6-9]|poco\s*pad|tab\s*s[89]|tab\s*s1[0-9]|matepad\s*(?:11\.5|pro|air)|magicpad|legion\s*y700|oneplus\s*pad|xiaoxin\s*pad\s*pro", full))

        if is_hw_scam and not fake_oled_suspected:
            score_disp = 22.0
        elif is_oled:
            score_disp = 98.0 if is_hi_hz else 88.0
        else:
            res_sc = 82.0 if (pix and pix >= 4_500_000) else (72.0 if (pix and pix >= 3_200_000) else (56.0 if (pix and pix >= 2_000_000) else 34.0))
            score_disp = min(92.0, res_sc + (10.0 if is_hi_hz else 0.0) + (6.0 if is_pm else 0.0))

        # Memory
        eff_ram = 2.0 if is_hw_scam else ((ram * 1.5 if is_ipados else ram) if ram else 4.0)
        rom_v = 32.0 if is_hw_scam else (rom if rom else 128.0)
        ram_sc = min(100.0, max(20.0, (eff_ram / 12.0) * 100.0))
        rom_sc = min(100.0, max(20.0, (math.log2(max(32.0, rom_v)) - 5.0) / 5.0 * 100.0))
        score_mem = round(0.55 * ram_sc + 0.45 * rom_sc, 1)

        # Stylus & Productivity (require active pen rather than cheap capacitive bundle accessories for s[3]=100)
        has_active_pen = (not is_hw_scam) and (
            any(k in full for k in (
                "apple pencil", "s pen", "s-pen", "m-pencil", "precision pen",
                "smart pen", "focus pen", "magic-pencil", "magic pencil", "oppo pencil",
            ))
            or (is_known_tab and any(k in t_low for k in (
                "ipad pro", "ipad air", "ipad mini", "tab s7", "tab s8",
                "tab s9", "tab s10", "tab s11", "tab s12", "matepad",
                "magicpad", "xiaomi pad", "poco pad", "oneplus pad",
                "xiaoxin pad pro", "tab p11", "tab p12",
            )))
        )
        has_passive_stylus = (not is_hw_scam) and (not has_active_pen) and (stylus_raw or "стилус" in t_low)
        has_stylus = has_active_pen
        has_kb_opt = any(k in full for k in ("клавиатур", "keyboard", "pogo", "dex", "pc mode")) and not is_hw_scam
        if has_active_pen:
            score_work = 35.0 + 35.0 + (20.0 if has_kb_opt else 0.0) + (10.0 if (diag and diag >= 11.0) else 0.0)
        elif has_passive_stylus:
            score_work = 35.0 + 12.0 + (15.0 if has_kb_opt else 0.0) + (8.0 if (diag and diag >= 11.0) else 0.0)
        else:
            score_work = 35.0 + (18.0 if has_kb_opt else 0.0) + (8.0 if (diag and diag >= 11.0) else 0.0)
        score_work = min(100.0, score_work)

        # Battery (missing battery drops strictly below the 4000 mAh floor of s[4]=20.0)
        if bat and not is_hw_scam:
            score_bat = round(float(np.clip((bat - 4000.0) / 7000.0 * 100.0, 20.0, 100.0)), 1)
        else:
            score_bat = 15.0

        # Speakers & multimedia
        has_quad = any(k in full for k in ("4 динамик", "6 динамик", "8 динамик", "dolby atmos", "harman", "quad")) or (b_low in ("apple", "samsung", "xiaomi", "huawei", "honor", "oneplus", "lenovo") and soc_sc >= 65)
        score_snd = 92.0 if has_quad else (66.0 if "стерео" in sound_raw.lower() else 42.0)

        # Connectivity (5G / LTE / Wi-Fi 6)
        has_5g = "5g" in net_raw.lower() and not is_hw_scam
        has_lte = ("lte" in net_raw.lower() or "4g" in net_raw.lower() or "cellular" in t_low) and not is_hw_scam
        score_conn = 95.0 if has_5g else (80.0 if has_lte else 60.0)

        # Body & Portability
        has_metal = "металл" in mat.lower() or "алюмин" in mat.lower() or b_low in ("apple", "samsung", "xiaomi", "huawei", "honor", "oneplus")
        score_body = 44.0 + (26.0 if has_metal else 0.0) + (18.0 if (depth and depth <= 6.8) else (8.0 if depth and depth <= 8.0 else 0.0)) + (12.0 if (wt and wt <= 550) else 0.0)
        score_body = min(100.0, score_body)

        # Segment & Group
        if is_kids:
            seg, grp = "Детские", "Детский"
        elif is_kiosk_or_tv:
            seg, grp = "Не-планшеты (TV / киоск)", "Не планшет"
        elif is_scam:
            seg, grp = "Бюджетные", "Скам / Подозр."
        elif soc_sc >= 82 or is_oled:
            seg, grp = "Флагманы (Pro / OLED / M-чипы)", "Флагман"
        elif diag and diag <= 9.2:
            seg, grp = "Компактные (≤9\")", "Компактный"
        elif soc_sc >= 54:
            seg, grp = "Учёба и универсалы (11–13\")", "Средний / Учёба"
        else:
            seg, grp = "Бюджетные", "Бюджетный"

        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, TABLET_BRANDS)
        is_susp = is_scam or fake_oled_suspected or (not r.get("_ok")) or (b_low == "без бренда" and rev == 0) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if is_oled: hl_parts.append("OLED")
        if is_pm: hl_parts.append("PaperMatte")
        if is_hi_hz: hl_parts.append("120+ Гц")
        if has_5g: hl_parts.append("5G")
        elif has_lte: hl_parts.append("LTE")

        mem_str = f"{int(ram) if ram else '?'} / {int(rom) if rom else '?'} ГБ"
        disp_str = (f'{diag:.1f}" ' if diag else "") + ("OLED" if is_oled else ("PaperMatte" if is_pm else "IPS")) + (" 120Гц+" if is_hi_hz else "")

        sp = [
            ["Процессор (SoC)", f"{soc_lbl} (балл {int(soc_sc)}/100)" + (f" · [{cpu}]" if cpu and cpu.lower() not in soc_lbl.lower() else "")],
            ["Экран", f"{disp_str} · {res_raw or '—'}"],
            ["Память", mem_str],
            ["Батарея / Звук", f"{int(bat) if bat else '—'} мАч · {sound_raw or '—'}"],
            ["Сеть / Стилус", f"{net_raw or 'Wi-Fi'} · " + ("Стилус поддерживается" if has_stylus else "Без стилуса")],
            ["Корпус / ОС", f"{mat or '—'} · {wt or '—'} г · {os_raw or '—'}"],
        ]
        if comp_set:
            sp.append(["Комплектация / Фишки", comp_set[:180]])
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        base_mk = make_mkey(brand, title, f"{ram}|{rom}|{'5' if has_5g else ('4' if has_lte else 'w')}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": grp, "f2": "iPadOS" if is_ipados else ("HarmonyOS" if "harmony" in os_raw.lower() else "Android / Win"),
            "b1": has_stylus, "b2": bool(has_5g or has_lte),
            "m1": int(soc_sc), "m2": int(bat) if bat else 0,
            "c1": soc_lbl, "c2": disp_str, "c3": mem_str, "c4": f"{int(bat) if bat else '—'} мАч · " + ("5G" if has_5g else ("LTE" if has_lte else "Wi-Fi")),
            "sp": sp,
            "s": [round(soc_sc, 1), round(score_disp, 1), round(score_mem, 1), round(score_work, 1),
                  round(score_bat, 1), round(score_snd, 1), round(score_conn, 1), round(score_body, 1)],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "tablets", "title": format_multi_store_title("Планшеты ", raw), "icon": "tablets",
        "all_main_label": "Все планшеты",
        "search_placeholder": "Поиск: iPad, MatePad PaperMatte, Xiaomi Pad, Galaxy Tab, Legion Y700, M4, DNS...",
        "score_labels": ["Процессор (SoC)", "Экран (OLED/PaperMatte)", "Память (ОЗУ/ПЗУ)", "Стилус и работа", "Батарея (мАч)", "Звук (4+ динамика)", "Связь (5G / LTE)", "Корпус / тонкость"],
        "presets": [
            {"id": "balanced", "label": "Универсальный",   "w": [24, 22, 14, 10, 12, 8, 4, 6]},
            {"id": "study",    "label": "Учёба / Стилус",  "w": [18, 24, 12, 24, 12, 4, 2, 4],
             "constraints": {"b1": True}, "constraint_note": "Только планшеты с поддержкой стилуса"},
            {"id": "media",    "label": "Кино / Чтение",   "w": [12, 32, 10,  2, 18, 18, 2, 6]},
            {"id": "gaming",   "label": "Игры",            "w": [36, 24, 16,  0, 14, 6, 2, 2]},
            {"id": "laptop",   "label": "Замена ноутбуку", "w": [24, 20, 18, 18,  8, 4, 6, 2]},
        ],
        "segments": [
            {"id": "Флагманы (Pro / OLED / M-чипы)", "label": "Флагманы / Pro"},
            {"id": "Учёба и универсалы (11–13\")",   "label": "Учёба 11–13\""},
            {"id": "Компактные (≤9\")",              "label": "Компактные ≤9\""},
            {"id": "Бюджетные",                      "label": "Бюджетные"},
            {"id": "Детские",                        "label": "Детские"},
        ],
        "budget_chips": [
            {"val": 80000, "label": "до 80k"}, {"val": 150000, "label": "до 150k"},
            {"val": 250000, "label": "до 250k"}, {"val": 450000, "label": "до 450k"}, {"val": 700000, "label": "до 700k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс планшета (0–100)"}, {"id": "m1", "label": "Мощность SoC (0–100)"},
            {"id": "m2", "label": "Батарея (мАч)"}, {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Класс", "f2_label": "ОС",
        "b1_label": "Стилус", "b2_label": "С SIM (LTE/5G)",
        "grp_label": "Класс", "diamond_group": "Флагман",
        "cols": ["Процессор", "Экран", "Память", "Батарея / Сеть"],
        "color_map": {
            "Флагман": "#f59e0b", "Средний / Учёба": "#2563eb", "Компактный": "#7c3aed",
            "Бюджетный": "#10b981", "Детский": "#ec4899", "Не планшет": "#64748b", "Скам / Подозр.": "#94a3b8",
        },
        "flag_text": {
            "scam_tablet_detected": "СКАМ-ПЛАНШЕТ: фейковые 16–32 ГБ / 5G / 3K на древнем MT6580/SC9863!",
            "scam_memory_detected": "СКАМ-ПАМЯТЬ: нереальные 12–32 ГБ / 512 ГБ на ноунейме <95k ₸",
            "scam_bundle_detected": "Скам-комплект (клавиатура+мышь+наушники+стилус на ноунейме)",
        },
        "audit_labels": {
            "scam_tablet_detected": "Скам-планшетов (MT6580 и др.) отсеяно",
            "scam_memory_detected": "Фейковых 16–32 ГБ отсеяно",
            "scam_bundle_detected": "Скам-наборов отсеяно",
            "kiosk_or_tv_separated": "TV / киосков (≥18\") вынесено",
            "duplicates_flagged": "Дублей карточек помечено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    scam_tot = audit_c.get("scam_tablet_detected", 0) + audit_c.get("scam_memory_detected", 0) + audit_c.get("scam_bundle_detected", 0)
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}{scam_tot} скам-планшетов отсеяно · реальная база чипов (M4/Snapdragon/Kirin)",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("tablets", cfg, records, audit)


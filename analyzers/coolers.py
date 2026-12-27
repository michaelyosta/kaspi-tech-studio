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
from .brands import COOLER_BRANDS

# ==============================================================================
# 13. CPU COOLERS ANALYZER — UNIFIED AIR TOWERS + AIO LIQUID COOLING
# ==============================================================================

COOLER_TIER1_BRANDS = {"thermalright", "noctua", "arctic", "deepcool", "be quiet", "be quiet!", "id-cooling", "lian li", "nzxt", "corsair", "asus", "msi", "phanteks", "ekwb", "scythe", "valkyrie", "pccooler", "ocypus", "fractal design", "montech", "tryx", "cooler master", "thermaltake", "zalman", "cougar", "jonsbo", "gigabyte"}

COOLER_ELITE_RE = re.compile(
    r"liquid\s*freezer\s*(?:iii|ii|3|2)|peerless\s*assassin|phantom\s*spirit|frost\s*(?:spirit|commander)|"
    r"nh-d15|nh-u12a|assassin\s*(?:iv|4)|ak620|lt720|ls720|lq360|mystique|fx360|fx240|frozn\s*a[67]20|"
    r"dark\s*rock\s*(?:pro|elite)|silent\s*loop|light\s*loop|galahad|hydroshift|ryujin|kraken\s*(?:elite|360)|"
    r"valkyrie|tryx\s*panorama|frozen\s*(?:prism|notte|warframe|magic|edge|infinity)|hyper\s*vision",
    re.I,
)

CASE_FAN_ACC_RE = re.compile(
    r"для\s+(?:компьютерного\s+)?корпуса|для\s+кейса|контроллер|\bhub\b|\bхаб\b|"
    r"термопаст|термопрокладк|креплен|рамк[аи]\s+для|кронштейн|\b[3-9]\s*in\s*1\b|corona\s+frgb",
    re.I,
)
CUSTOM_LOOP_KIT_RE = re.compile(
    r"hard\s*tube|soft\s*tube|water\s*cooling\s*kit|pacifice?\s*c\d{3}|комплект\s+для\s+сборки\s+сво",
    re.I,
)
REAL_AIO_KEEP_RE = re.compile(r"\baio\b|\bсжо\b|waterforce|galahad|uni\s*fan", re.I)
AIR_IN_AIO_TITLE_RE = re.compile(
    r"frozn\s*a[467]20|\bis-[456]\d|peerless\s*assassin|phantom\s*spirit|nh-d15|ak620|ag620|dark\s*rock|\br94\b|\brt500\b",
    re.I,
)
AIO_TITLE_CONFIRM_RE = re.compile(
    r"жидкост|водян|помпа|радиатор|\baio\b|\bсжо\b|\bсво\b|liquid|kraken|ryujin|capellix|hydro|"
    r"frozen|mystique|lt\d{2}|ls\d{2}|le\d{2}|(?<!\d)(?:240|280|360|420)(?!\d)|"
    r"waterforce|coreliquid|galahad|nucleus|h1[0157]0i|masterliquid|mag\s*core|"
    r"tuf\s*lc|rog\s*strix\s*lc|celsius|lumen|silent\s*loop|pure\s*loop|light\s*loop|"
    r"water\s*3\.0|floe|helor|aqua|frostflow|zoomflow|dashflow|icue|panorama|hyper\s*vision|"
    r"hslcd|ghslcd|icechill|gi-cl|nl-lc|cl-w\d|cw-906|rl-kr|acfre00|clc\s*\d|90rc0|levantex|"
    r"s70\s*rgb|h5\s*sf|th\d{3}|fx\d{2}|l[23]6|a[23]6|z[23]6|ae[23]6|tb120",
    re.I,
)
AIO_SPEC_CONFIRM_RE = re.compile(
    r"водоблок|помп|жидкост|водян|обслуживаем\w*\s+сжо|длина\s+трубок|материал\s+трубок|"
    r"\bсжо\b|\bсво\b|радиатор\w*\s+с[жв]о|длина\s+радиатора|ширина\s+радиатора|толщина\s+радиатора|"
    r"размер\w*\s+радиатора|типоразмер\w*\s+радиатора|монтажный\s+размер\s+радиатора",
    re.I,
)
PASSIVE_COOLER_RE = re.compile(r"fanless|nh-p1|пассивн|без\s+вентилятор", re.I)
# Compact 90/92 mm dual-towers (PA90 SE etc.) are NOT full-size 120/140 mm top towers.
COMPACT_DUAL_RE = re.compile(
    r"(?<![a-z\d])pa\s*90(?!\d)|peerless\s*assassin\s*90|(?<!\d)90\s*se\b|(?<!\d)92\s*(?:мм|mm)|(?<!\d)92\s*[xх×]\s*92",
    re.I,
)


def _max_fan_mm(val: str) -> int:
    """Largest fan diameter (mm) mentioned in a fan-size string, 0 if unknown."""
    nums = [int(n) for n in re.findall(r"(?<!\d)(\d{2,3})\s*(?:[xх×]|мм|mm)", str(val or "").lower())]
    nums += [int(n) for n in re.findall(r"(?:[xх×]\s*)(\d{2,3})(?!\d)", str(val or "").lower())]
    nums = [n for n in nums if 60 <= n <= 200]
    return max(nums) if nums else 0


def _exact_spec(rec: dict, *keys: str) -> str:
    """Lookup spec strictly by exact key (no substring fallback) to avoid diameter/min-noise collisions."""
    by_code = rec.get("specs") or {}
    by_name = rec.get("specs_by_name") or {}
    for k in keys:
        if k in by_code and by_code[k]:
            return str(by_code[k]).strip()
        if k in by_name and by_name[k]:
            return str(by_name[k]).strip()
    low_map = {str(nk or "").lower().replace("ё", "е").strip(): nv for nk, nv in by_name.items()}
    for k in keys:
        kl = str(k or "").lower().replace("ё", "е").strip()
        if kl in low_map and low_map[kl]:
            return str(low_map[kl]).strip()
    return ""


def _parse_fan_count(val: str) -> int:
    """Parse confirmed fan count (1..6), rejecting dimensions like 120x120 мм / 92 мм / 4-pin."""
    if not val:
        return 0
    vl = val.lower()
    if re.search(r"мм|mm|[xх×]|pin|об/мин|rpm|дб|db", vl):
        return 0
    n = parse_num(val)
    if n is None:
        return 0
    ni = int(round(n))
    return ni if 1 <= ni <= 6 and abs(n - ni) < 0.01 else 0


def analyze_coolers():
    air_raw = load_raw("air_coolers")
    aio_raw = load_raw("aio_coolers")
    dns_raw = load_extra_store_raws("coolers")
    for r in air_raw:
        r["_kind"] = "air"
    for r in aio_raw:
        r["_kind"] = "aio"
    for r in dns_raw:
        r["_kind"] = "aio" if str(r.get("subcat") or "") == "СЖО" else "air"
    kaspi_cnt = len(air_raw) + len(aio_raw)
    dns_loaded = len(dns_raw)
    raw = air_raw + aio_raw + dns_raw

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
        store = str(r.get("store") or "Kaspi.kz")
        raw_kind = r["_kind"]
        kind = raw_kind
        title = str(r.get("title") or "")
        brand = str(r.get("brand") or "").strip() or "Без бренда"
        t_low = title.lower()
        b_low = brand.lower()
        flags = []
        pfx = "cpu liquid cooler*" if raw_kind == "aio" else "cpu air cooler*"

        naz_raw = gspec(r, "Назначение")
        sock_raw = gspec(r, f"{pfx}socket", "Сокет", "Поддерживаемые сокеты")
        tdp_raw = gspec(
            r,
            f"{pfx}thermal design power",
            "Максимальный TDP процессора, Вт",
            "Максимальный TDP",
            "Рассеиваемая мощность, TDP",
            "Рассеиваемая мощность(TDP)",
            "Рассеиваемая мощность",
            "Максимальное тепловыделение (TDP)",
            "Рассеиваемая мощность Intel, Вт",
            "Рассеиваемая мощность AMD, Вт",
            "Тепловыделение, Вт",
        )
        noise_raw = _exact_spec(
            r,
            f"{pfx}maximum noise level",
            "Максимальный уровень шума, дБ",
            "Максимальный уровень шума",
            "Уровень шума, дБ",
            "Уровень шума",
        )
        fans_raw = _exact_spec(
            r,
            f"{pfx}number of fans in package",
            "Количество вентиляторов в комплекте, шт",
            "Количество вентиляторов в комплекте",
            "Количество вентиляторов",
            "Вентиляторов",
        )
        fsize_raw = gspec(
            r,
            f"{pfx}fan sizes",
            f"{pfx}included fan sizes",
            "Размеры комплектных вентиляторов",
            "Размеры вентиляторов",
            "Размеры вентилятора, мм",
            "Размеры вентилятора",
            "Диаметр вентилятора, мм",
            "Диаметр вентилятора",
            "Размер вентилятора",
        )
        rad_len_raw = gspec(
            r,
            f"{pfx}radiator length",
            "Длина радиатора",
            "Размер радиатора СЖО, мм",
            "Формат радиатора СЖО",
            "Типоразмер радиатора СВО, мм",
            "Типоразмер радиатора",
            "Длина СЖО",
            "Максимальная длина СЖО",
        )
        h_raw = gspec(r, f"{pfx}cooler height", f"{pfx}height", "Высота кулера, мм", "Высота кулера", "Высота, мм", "Высота")
        bear_raw = gspec(r, f"{pfx}fan bearing type", "Тип подшипника вентилятора", "Тип подшипника")
        conn_raw = gspec(r, f"{pfx}fan connector", "Разъем для подключения вентиляторов", "Разъем подключения вентиляторов", "Разъем подключения", "Тип коннектора", "Коннектор")
        if conn_raw and any(k in conn_raw.lower() for k in ("подсвет", "argb", "rgb")):
            conn_raw = ""
        mat_raw = gspec(r, f"{pfx}radiator material", "Материал радиатора", "Материал основания", "Материал водоблока", "Материал")
        wt_raw = gspec(r, f"{pfx}weight", "Вес изделия", "Вес, гр", "Вес")
        if wt_raw and re.fullmatch(r"\d+(?:[.,]\d+)?", wt_raw.strip()):
            wt_raw = f"{wt_raw.strip()} г"
        lcd_raw = gspec(r, "LCD дисплей").lower()
        full = f"{title} | {sock_raw} | {fsize_raw} | {rad_len_raw} | {bear_raw} | {mat_raw}".lower()

        specs_all_txt = " ".join(f"{k}:{v}" for k, v in (r.get("specs_by_name") or {}).items())
        has_aio_evidence = (
            bool(rad_len_raw)
            or bool(AIO_TITLE_CONFIRM_RE.search(t_low))
            or bool(AIO_SPEC_CONFIRM_RE.search(specs_all_txt))
        )
        # Reclassify AIOs mistakenly placed in air_coolers AND air coolers mistakenly placed in aio_coolers!
        if kind == "air" and re.search(r"waterforce|hslcd|ghslcd|coreliquid|liquid\s*freezer|hydroshift|\baio\b|\bсжо\b|водяного\s*охлажден|жидкостн", t_low):
            kind = "aio"
            flags.append("kind_fixed_aio")
            rec_aud("kind_fixed_aio", title, price, "СЖО найдена в категории воздушных кулеров — переведена в СЖО")
        elif kind == "aio" and (
            AIR_IN_AIO_TITLE_RE.search(t_low)
            or (
                not has_aio_evidence
                and (
                    store != "Kaspi.kz"
                    or bool(re.search(r"воздушн|теплов\w*\s+трубк|башн", f"{t_low} {specs_all_txt}", re.I))
                )
            )
        ):
            kind = "air"
            flags.append("kind_fixed_air")
            rec_aud("kind_fixed_air", title, price, "Воздушный кулер найден в категории СЖО — переведён в воздушные")

        s_raw_low = sock_raw.lower()
        is_hedt_only = (
            any(k in t_low for k in ("tr4", "trx4", "tr5", "wrx8", "sp3"))
            or (any(k in s_raw_low for k in ("tr4", "trx4", "tr5", "wrx8", "sp3")) and not any(k in s_raw_low for k in ("am5", "am4", "1700", "1851")))
        )
        is_server = is_hedt_only or b_low == "supermicro" or any(k in t_low for k in ("1u ", "2u ", "lga3647", "lga4189", "lga4677", "sp3", "spx", "snk-p"))
        is_custom_loop = (
            b_low in ("bykski", "barrow", "alphacool", "watercool")
            or any(k in t_low for k in ("heatkiller", "watercool"))
            or bool(CUSTOM_LOOP_KIT_RE.search(t_low))
            or ("водоблок" in t_low and not re.search(r"(?<!\d)(?:240|280|360|420)(?!\d)|\baio\b|\bсжо\b|waterforce", t_low))
            or (b_low == "ekwb" and "aio" not in t_low and "nucleus" not in t_low)
        )
        is_case_fan_acc = (not is_server and not is_custom_loop) and (
            ("корпус" in naz_raw.lower())
            or (bool(CASE_FAN_ACC_RE.search(t_low)) and not bool(REAL_AIO_KEEP_RE.search(t_low)))
        )
        if is_server:
            rec_aud("server_coolers_separated", title, price, "Серверный кулер (1U/2U/Xeon/EPYC) вынесен")
        elif is_custom_loop:
            rec_aud("custom_loop_separated", title, price, "Компонент кастомной СЖО (водоблок/помпа/радиатор/набор) вынесен")
        elif is_case_fan_acc:
            flags.append("case_fan_or_accessory")
            rec_aud("case_fans_separated", title, price, "Корпусной вентилятор / хаб подсветки / аксессуар (не CPU-кулер) вынесен")

        # Determine exact cooling class & realistic cooling capacity!
        tdp = parse_num(tdp_raw)
        if tdp and (tdp < 35 or tdp > 600):
            tdp = None
        fans_n = _parse_fan_count(fans_raw)
        rad_len = parse_num(rad_len_raw)
        if rad_len and (rad_len < 100 or rad_len > 600):
            rad_len = None
        h_mm = parse_num(h_raw)
        if h_mm and (h_mm < 20 or h_mm > 220):
            h_mm = None
        wt_g = parse_num(wt_raw)
        if wt_g and wt_g < 10:
            wt_g = wt_g * 1000.0
        is_elite = bool(COOLER_ELITE_RE.search(title))
        is_arctic_lf3 = "liquid freezer" in t_low and ("iii" in t_low or " 3" in t_low)

        if kind == "aio":
            # Detect radiator size strictly: explicit title size first (never let fans_n/rad_len override 240/280!),
            # then radiator length (>=340 mm => 360/420), then confirmed fan count (1 <= fans_n <= 6).
            if re.search(r"(?<!\d)420(?!\d)|nl-lc-42|h170i", t_low):
                rad_sz, kind_cls, base_cool = 420, "СЖО 360/420", 98.0
            elif re.search(r"(?<!\d)360(?!\d)|lt720|ls720|le720|hslcd36|iota[\s\-]*l36|delta[\s\-]*l36|sigma[\s\-]*l36|\b(?:a|z|ae)36\b|royal\s*shield\s*36|ga2[tpl]\w*36|lcd36|lc1-36|h150i", t_low):
                rad_sz, kind_cls, base_cool = 360, "СЖО 360/420", 90.0
            elif re.search(r"(?<!\d)280(?!\d)|hslcd28|h115i", t_low):
                rad_sz, kind_cls, base_cool = 280, "СЖО 240/280", 82.0
            elif re.search(r"(?<!\d)240(?!\d)|lt520|ls520|le520|hslcd24|iota[\s\-]*l24|delta[\s\-]*l24|sigma[\s\-]*l24|\b(?:a|z|ae)24\b|h100i|cr240|ld240|lp240|cl240|i240|e240|x240", t_low):
                rad_sz, kind_cls, base_cool = 240, "СЖО 240/280", 74.0
            elif re.search(r"(?<![a-z])(?:120|140)(?!\d)", t_low) and not re.search(r"uni\s*fan|triple\s*pack", t_low):
                rad_sz, kind_cls, base_cool = 120, "СЖО 240/280", 46.0
            elif rad_len and rad_len >= 430:
                rad_sz, kind_cls, base_cool = 420, "СЖО 360/420", 98.0
            elif rad_len and rad_len >= 340:
                rad_sz, kind_cls, base_cool = 360, "СЖО 360/420", 90.0
            elif rad_len and 300 <= rad_len < 340:
                rad_sz, kind_cls, base_cool = 280, "СЖО 240/280", 82.0
            elif rad_len and 250 <= rad_len < 300:
                rad_sz, kind_cls, base_cool = 240, "СЖО 240/280", 74.0
            elif fans_n == 3:
                rad_sz, kind_cls, base_cool = 360, "СЖО 360/420", 90.0
            elif fans_n == 2:
                rad_sz, kind_cls, base_cool = 240, "СЖО 240/280", 74.0
            else:
                rad_sz, kind_cls, base_cool = 120, "СЖО 240/280", 46.0
            # Realistic physical TDP floors & caps for AIO radiators (fix Kaspi 250W/550W typos!)
            if rad_sz >= 420:
                est_tdp = int(max(360, min(420, tdp or 380)))
            elif rad_sz >= 360:
                est_tdp = int(max(350 if is_arctic_lf3 else 320, min(380, tdp or 350)))
            elif rad_sz >= 280:
                est_tdp = int(max(280, min(340, tdp or 300)))
            elif rad_sz >= 240:
                est_tdp = int(max(240, min(300, tdp or 260)))
            else:
                est_tdp = int(max(140, min(200, tdp or 160)))
            size_lbl = f"СЖО {rad_sz} мм"
        else:
            # Genuine dual-tower models ONLY (don't confuse 1-tower push-pull like Arctic Freezer 36 / Delta A40!)
            dual_kw = (
                "peerless assassin", "phantom spirit", "frost spirit", "frost commander", "royal pretor", "royal knight",
                "nh-d15", "nh-d14", "nh-d12", "assassin iv", "assassin 4", "ak620", "ag620", "a620", "a720",
                "dark rock pro", "dark rock elite", "rz620", "rz820", "iota a62", "fuma", "se-207", "se-206",
                "pa120", "ps120", "fc140", "fs140", "rc1900", "rc1800", "ma824", "ma624", "z06d",
                "dual tower", "двухсекц", "2 секц", "nh-u12a"
            )
            is_dual_tower = any(k in t_low for k in dual_kw) or (wt_g is not None and wt_g >= 950 and fans_n >= 2)
            fan_mm = _max_fan_mm(fsize_raw)
            # Compact 90/92 mm dual-towers (PA90 SE...) must never enter the full 120/140 mm «Топ-башня» class.
            is_compact_dual = is_dual_tower and (bool(COMPACT_DUAL_RE.search(f"{title} {fsize_raw}")) or (0 < fan_mm <= 96))
            if is_compact_dual:
                is_dual_tower = False
                is_elite = False
                flags.append("compact_dual_tower")
            is_tiny_fan = any(k in (fsize_raw + " " + title).lower() for k in ("80x80", "80 мм", "92x92", "92 мм", "se-802", "se-903", "gamma archer", "dk-01", "dp-icap", "ice edge mini", "ck-11509"))
            is_low_prof = (not is_dual_tower) and (
                any(k in t_low for k in (
                    "axp90", "axp120", "is-60", "is-55", "is-50", "is-47", "is-40",
                    "nh-l9", "nh-l12", "low profile", "slim", "top-flow", "gamma archer",
                    "dk-", "e126", "ck-", "rock lp", "dp-icap", "se-802"
                ))
                or bool(re.search(r"\blp\b", t_low))
                or (h_mm is not None and h_mm <= 85 and "nh-p1" not in t_low)
                or (tdp and tdp <= 115 and fans_n <= 1)
            )
            if is_dual_tower:
                kind_cls, base_cool = "Башня 2-секц.", 86.0
                est_tdp = int(max(240, min(300, tdp or 260)))
                size_lbl = "Башня 2 секции"
            elif is_low_prof:
                kind_cls, base_cool = "Низкопроф. / Мини", 28.0
                est_tdp = int(max(65, min(130, tdp or 95)))
                size_lbl = "Компакт / Low-Profile"
            elif is_compact_dual:
                kind_cls, base_cool = "Башня 1-секц.", 66.0
                est_tdp = int(max(170, min(220, tdp or 190)))
                size_lbl = "Компакт-башня 90/92 мм (2 секции)"
            elif is_tiny_fan:
                kind_cls, base_cool = "Башня 1-секц.", 40.0
                est_tdp = int(max(95, min(145, tdp or 120)))
                size_lbl = "Башня 92 мм"
            else:
                kind_cls, base_cool = "Башня 1-секц.", 56.0 + (8.0 if fans_n >= 2 else 0.0)
                est_tdp = int(max(130, min(230, tdp or 180)))
                size_lbl = "Башня 1 секция"
            if tdp and tdp >= 260 and not is_dual_tower and b_low not in COOLER_TIER1_BRANDS:
                flags.append("tdp_inflated_note")
                rec_aud("tdp_inflated_note", title, price, f"Завышенный маркетинг-TDP ({int(tdp)} Вт) для 1-секц. башни")

        # 8 orthogonal sub-scores (0..100)
        # 1. Real Thermal Performance (cooling power)
        elite_bonus = (3.0 if kind == "aio" else 4.0) if is_elite else 0.0
        score_perf = min(100.0, base_cool + elite_bonus + (2.0 if is_arctic_lf3 else 0.0) + (1.0 if (est_tdp >= 260 and (kind == "aio" or kind_cls == "Башня 2-секц.")) else 0.0))
        if b_low not in COOLER_TIER1_BRANDS:
            score_perf = max(25.0, score_perf - 8.0)

        # 2. Acoustics / Noise (dBA) — drop impossible <=10 dB on active coolers & clamp idle-RPM typos (<22 dB)
        is_passive_cooler = bool(PASSIVE_COOLER_RE.search(f"{t_low} {specs_all_txt}"))
        noise = parse_num(noise_raw)
        if noise is not None and (noise > 60 or noise <= 0 or noise < 10 or (noise <= 10.0 and not is_passive_cooler)):
            noise = None
        if noise:
            eff_n = max(22.0, noise)
            # Widened scale: 22 dB -> 96, 28 dB -> 78, 35 dB -> 57, 40 dB -> 42, 46 dB -> 24
            score_noise = 96.0 - max(0.0, eff_n - 22.0) * 3.0
            # High-capacity 360/420mm PWM AIOs & elite 2-towers run at low PWM RPM in real use
            if (kind == "aio" and rad_sz >= 360) or (is_elite and kind_cls == "Башня 2-секц."):
                if eff_n >= 34.0:
                    score_noise += 8.0
            score_noise = round(float(np.clip(score_noise, 18.0, 98.0)), 1)
        else:
            # Missing noise spec: NEVER reward empty cards (no brand/elite bonus) — strictly below noisy honest coolers.
            score_noise = 36.0

        # 3. Socket compatibility (AM5 / LGA1700 / LGA1851 / AM4) — never override explicit non-desktop sockets!
        s_low = (sock_raw + " " + title).lower()
        has_explicit_sock = bool(sock_raw.strip())
        # Never fabricate socket support from the «elite» title regex: only explicit evidence counts.
        has_am5 = "am5" in s_low
        has_1700 = "1700" in s_low or "1851" in s_low
        has_am4 = ("am4" in s_low or has_am5) and not is_hedt_only
        has_any_sock_token = has_am5 or has_1700 or has_am4 or bool(re.search(r"am[345]|lga\s*1[12]\d\d|\b1[12]\d\d\b", s_low))
        score_sock = 45.0 + (22.0 if has_am5 else 0.0) + (22.0 if has_1700 else 0.0) + (11.0 if has_am4 else 0.0)
        if not has_any_sock_token:
            score_sock = 30.0
            flags.append("missing_socket")
        sock_bucket = "AM5 + LGA1700/1851" if (has_am5 and has_1700) else ("AM5 / AM4" if has_am5 else ("LGA1700 / 1851" if has_1700 else "AM4 / Прочие"))

        # 4. Reliability / Bearing & Maintenance (Air tower never leaks; FDB / Hydro bearing; top AIO 5-6yr warranty)
        is_fdb = any(k in bear_raw.lower() for k in ("гидродинам", "fdb", "fluid", "s-fdb", "sso2", "магнит", "шарикоподшип"))
        if kind == "air":
            score_rel = 96.0 if is_fdb else 84.0
        else:
            score_rel = 88.0 if (is_elite or b_low in ("arctic", "be quiet", "be quiet!", "lian li", "nzxt", "corsair", "asus", "deepcool")) else (72.0 if b_low in COOLER_TIER1_BRANDS else 50.0)

        # 5. PWM Control & Fans
        has_pwm = "4-pin" in conn_raw.lower() or "4 pin" in conn_raw.lower() or "pwm" in full or kind == "aio"
        score_pwm = (80.0 if has_pwm else 40.0) + (14.0 if fans_n >= 3 else (10.0 if fans_n == 2 else 0.0)) + (6.0 if is_fdb else 0.0)
        score_pwm = min(100.0, score_pwm)

        # 6. Radiator / Build quality (copper base, nickel, thick 38mm Arctic rad, LCD)
        has_lcd = (lcd_raw in ("да", "есть", "true")) or any(k in t_low for k in ("lcd", "display", "экран", "vision", "mystique", "panorama", "digital", "ryujin", "kraken elite", "hydroshift"))
        score_build = 72.0 + (14.0 if "медь" in mat_raw.lower() or is_elite else 0.0) + (10.0 if has_lcd else 0.0) + (6.0 if "arctic" in b_low and kind == "aio" else 0.0)
        score_build = min(100.0, score_build)

        # 7. Case / RAM Clearance ease
        if kind == "aio":
            score_fit = 86.0 if rad_sz <= 240 else (76.0 if rad_sz <= 360 else 60.0)
        else:
            score_fit = 95.0 if kind_cls == "Низкопроф. / Мини" else (84.0 if kind_cls == "Башня 1-секц." else 72.0)

        # 8. Brand & Ecosystem
        score_brand = 96.0 if b_low in ("noctua", "arctic", "thermalright", "be quiet", "be quiet!", "lian li") else (86.0 if b_low in COOLER_TIER1_BRANDS else 46.0)

        # Segment & Group
        if is_server or is_custom_loop or is_case_fan_acc:
            seg, grp = "Серверные / Кастом СЖО", "Серверный / Кастом"
        elif kind == "aio" and rad_sz >= 360:
            seg, grp = "СЖО 360 / 420 мм (Топ)", "СЖО 360/420"
        elif kind == "aio":
            seg, grp = "СЖО 240 / 280 мм", "СЖО 240/280"
        elif kind_cls == "Башня 2-секц.":
            seg, grp = "Топ-башни (2 секции · Воздух)", "Топ-башня"
        elif kind_cls == "Башня 1-секц.":
            seg, grp = "Башни (1 секция · Оптимум)", "Башня 1-секц."
        else:
            seg, grp = "Компакт / Low-Profile", "Компакт"

        if tdp is None:
            flags.append("missing_tdp")
        if noise is None:
            flags.append("missing_noise")
        if not wt_raw:
            flags.append("missing_weight")

        is_main = not (is_server or is_custom_loop or is_case_fan_acc)
        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, COOLER_TIER1_BRANDS)
        is_susp = is_server or is_custom_loop or is_case_fan_acc or (not r.get("_ok")) or (b_low == "без бренда" and rev == 0) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if is_elite:
            hl_parts.append("Топ-серия")
        if has_lcd:
            hl_parts.append("Экран LCD")
        if is_fdb:
            hl_parts.append("FDB")

        tdp_bucket = "300+ Вт" if est_tdp >= 300 else ("240–290 Вт" if est_tdp >= 240 else ("180–235 Вт" if est_tdp >= 180 else "≤175 Вт"))
        tdp_disp = f"{est_tdp} Вт" if tdp is not None else f"~{est_tdp} Вт"
        sp = [
            ["Тип и формат", f"{size_lbl}" + (f" · {fans_n} вент." if fans_n else "")],
            ["Рассеивание (TDP)", tdp_disp + (f" (карточка: {tdp_raw})" if (tdp_raw and tdp is not None and abs(est_tdp - tdp) >= 15) else "")],
            ["Уровень шума", f"до {noise:.1f} дБ" if noise else "—"],
            ["Подшипник / PWM", f"{bear_raw or '—'} · {conn_raw or ('4-pin PWM' if has_pwm else '—')}"],
            ["Сокеты", sock_raw[:120] if sock_raw else sock_bucket],
            ["Материал / Вес", f"{mat_raw or '—'} · {wt_raw or '—'}"],
        ]
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        base_mk = make_mkey(brand, title, f"{kind_cls}|{est_tdp // 30}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": kind_cls, "f2": tdp_bucket, "f3": sock_bucket,
            "b1": kind == "aio", "b2": noise is not None and noise <= 30.0,
            "m1": est_tdp, "m2": int(round(score_perf)),
            "c1": size_lbl, "c2": tdp_disp,
            "c3": f"≤{noise:.0f} дБ" if noise else "—", "c4": sock_bucket,
            "sp": sp,
            "s": [round(score_perf, 1), score_noise, score_sock, score_rel, score_pwm, score_build, score_fit, score_brand],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "coolers", "title": format_multi_store_title("Охлаждение CPU ", raw), "icon": "coolers",
        "all_main_label": "Всё охлаждение CPU",
        "search_placeholder": "Поиск: Arctic Liquid Freezer III, Thermalright PA120, DeepCool AK620/LT720, ID-COOLING FX360, Noctua, DNS...",
        "score_labels": [
            "Эффективность охлаждения", "Тишина (дБ)", "Совместимость (AM5/1700)",
            "Надёжность (подшипник)", "PWM и вентиляторы", "Конструкция / LCD",
            "Совместимость с корпусом", "Бренд и гарантия"
        ],
        "presets": [
            {"id": "balanced", "label": "Универсальный",       "w": [30, 18, 12, 14, 8, 6, 4, 8]},
            {"id": "max_cool", "label": "Под горячие i7/i9/R9",  "w": [44, 12, 10, 10, 8, 8, 2, 6],
             "constraints": {"min_m1": 240}, "constraint_note": "Только кулеры и СЖО с рассеиванием от 240 Вт"},
            {"id": "quiet",    "label": "Максимальная тишина",   "w": [20, 36,  8, 14, 6, 4, 4, 8]},
            {"id": "reliable", "label": "Вечный воздух (Башни)", "w": [26, 18, 12, 24, 6, 4, 4, 6],
             "constraints": {"b1": False}, "constraint_note": "Только воздушные кулеры (СЖО скрыты)"},
            {"id": "compact",  "label": "Компакт / ITX",         "w": [22, 18, 14, 12, 6, 4, 20, 4],
             "constraints": {"f1_in": ["Низкопроф. / Мини", "Башня 1-секц.", "СЖО 240/280"]},
             "constraint_note": "Только компактные кулеры, 1-секц. башни и СЖО 240/280 мм"},
        ],
        "segments": [
            {"id": "СЖО 360 / 420 мм (Топ)",       "label": "СЖО 360/420"},
            {"id": "СЖО 240 / 280 мм",             "label": "СЖО 240/280"},
            {"id": "Топ-башни (2 секции · Воздух)","label": "Топ-башни (2 секц.)"},
            {"id": "Башни (1 секция · Оптимум)",   "label": "Башни (1 секц.)"},
            {"id": "Компакт / Low-Profile",        "label": "Компакт / Low-Profile"},
            {"id": "Серверные / Кастом СЖО",       "label": "Сервер / Кастом"},
        ],
        "budget_chips": [
            {"val": 12000, "label": "до 12k"}, {"val": 25000, "label": "до 25k"},
            {"val": 45000, "label": "до 45k"}, {"val": 80000, "label": "до 80k"}, {"val": 150000, "label": "до 150k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс кулера (0–100)"},
            {"id": "m1",  "label": "Рассеивание TDP (Вт)"},
            {"id": "m2",  "label": "Эффективность (0–100)"},
            {"id": "tr",  "label": "Индекс доверия"},
        ],
        "f1_label": "Тип", "f2_label": "TDP",
        "f3_label": "Сокет",
        "f3_options": [
            ["ALL", "Любой"],
            ["AM5 + LGA1700/1851", "AM5 + LGA1700/1851"],
            ["AM5 / AM4", "AM5 / AM4"],
            ["LGA1700 / 1851", "LGA1700 / 1851"],
            ["AM4 / Прочие", "AM4 / Прочие"],
        ],
        "b1_label": "Только СЖО", "b2_label": "Тихие (≤30 дБ)",
        "grp_label": "Тип", "diamond_group": "СЖО 360/420",
        "cols": ["Формат", "TDP", "Шум", "Сокеты"],
        "color_map": {
            "СЖО 360/420": "#f59e0b", "СЖО 240/280": "#2563eb", "Топ-башня": "#ef4444",
            "Башня 1-секц.": "#10b981", "Компакт": "#7c3aed", "Серверный / Кастом": "#94a3b8",
        },
        "flag_text": {
            "tdp_inflated_note": "Маркетингово завышенный TDP для 1-секционной башни — скорректировано",
            "kind_fixed_aio": "СЖО ошибочно попала в раздел воздушных кулеров — переведена в СЖО",
            "kind_fixed_air": "Воздушный кулер ошибочно попал в раздел СЖО — переведён в воздушные",
            "case_fan_or_accessory": "Корпусной вентилятор / контроллер подсветки / аксессуар (не кулер CPU) — вынесен",
            "missing_tdp": "Не указана рассеиваемая мощность (TDP) — оценка по классу",
            "missing_noise": "Не указан уровень шума (дБ) в карточке — оценка по шумному классу (38 дБ)",
            "missing_socket": "Не указаны поддерживаемые сокеты — совместимость не подтверждена",
            "compact_dual_tower": "Компактная 2-секционная башня с вентилятором 90/92 мм — не топ-башня 120/140 мм",
            "missing_weight": "Не указан вес кулера в карточке",
        },
        "audit_labels": {
            "tdp_inflated_note": "Завышенных TDP скорректировано",
            "kind_fixed_aio": "СЖО исправлено из категории воздушных кулеров",
            "kind_fixed_air": "Воздушных кулеров исправлено из раздела СЖО",
            "server_coolers_separated": "Серверных кулеров (1U/2U) вынесено",
            "custom_loop_separated": "Деталей кастомной СЖО (BYKSKI/EKWB/Watercool/наборы) вынесено",
            "case_fans_separated": "Корпусных вентиляторов/хабов/аксессуаров вынесено",
            "duplicates_flagged": "Дублей карточек помечено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    aio_cnt = sum(1 for r in records if r["main"] and r["b1"] and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}Единый рейтинг Башни + СЖО · {aio_cnt} СЖО и {clean_main - aio_cnt} башен · отсеяны 1U/2U",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("coolers", cfg, records, audit)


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
from .brands import CASE_BRANDS

# ==============================================================================
# 14. PC CASES ANALYZER — AIRFLOW (MESH/AQUARIUM), GPU/COOLER CLEARANCE, SPAM FILTER
# ==============================================================================

CASE_TIER1_BRANDS = {"lian li", "fractal design", "montech", "nzxt", "phanteks", "corsair", "be quiet", "be quiet!", "deepcool", "asus", "msi", "hyte", "cooler master", "thermaltake", "cougar", "jonsbo", "antec", "silverstone", "chieftec", "havn", "zalman", "pccooler", "darkflash", "xpg", "adata", "1stplayer", "ocypus", "gigabyte"}


def analyze_cases():
    kaspi_raw = load_raw("cases")
    dns_raw = load_extra_store_raws("cases")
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
        store = str(r.get("store") or "Kaspi.kz")
        title = str(r.get("title") or "")
        brand = str(r.get("brand") or "").strip() or "Без бренда"
        t_low = title.lower()
        b_low = brand.lower()
        flags = []

        ff_raw = gspec(r, "computer cases*form-factor", "Форм-фактор совместимых плат", "Форм-фактор плат", "Форм-фактор")
        sz_raw = gspec(r, "computer cases*standard size", "Типоразмер корпуса", "Типоразмер", "Форм-фактор корпуса", "Тип")
        psu_loc = gspec(r, "computer cases*power supply location", "Размещение блока питания", "Расположение блока питания").lower()
        gpu_len_raw = gspec(
            r,
            "computer cases*maximum videocard length",
            "Максимальная длина устанавливаемой видеокарты",
            "Максимальная длина видеокарты, мм",
            "Максимальная длина видеокарты",
            "Макс. длина видеокарты, мм",
        )
        cool_h_raw = gspec(
            r,
            "computer cases*maximum cpu cooler height",
            "Максимальная высота процессорного кулера, мм",
            "Максимальная высота процессорного кулера",
            "Макс. высота процессорного кулера, мм",
        )
        fans_raw = gspec(
            r,
            "computer cases*built-in fans",
            "Вентиляторы в комплекте",
            "Встроенные вентиляторы",
            "Установленное охлаждение",
            "Охлаждение корпуса в комплекте",
            "Количество встроенных вентиляторов",
            "Вентиляторы",
        )
        ext_fans = " | ".join(filter(None, [
            gspec(r, "computer cases*ext. fans space", "Места для доп. вентиляторов", "Поддержка установки вентиляторов"),
            gspec(r, "Верхний монтажный размер радиатора СЖО"),
            gspec(r, "Фронтальный монтажный размер радиатора СЖО"),
            gspec(r, "Боковой монтажный размер радиатора СЖО"),
            gspec(r, "Поддержка верхних вентиляторов"),
            gspec(r, "Поддержка тыловых вентиляторов"),
            gspec(r, "Поддерживаемые размеры СЖО, мм"),
            gspec(r, "Максимальная длина радиатора СЖО, мм"),
            gspec(r, "Места для монтажа радиатора СЖО"),
        ]))
        front_raw = " | ".join(filter(None, [
            gspec(r, "computer cases*connectors on front panel", "Разъемы на лицевой панели", "Дополнительные разъемы", "USB", "Интерфейсы"),
            gspec(r, "Аудио разъемы"),
            ("USB Type-C: " + gspec(r, "Порты USB Type-C")) if gspec(r, "Порты USB Type-C") and gspec(r, "Порты USB Type-C").lower() not in ("нет", "false", "0") else "",
        ]))
        filt_raw = gspec(r, "computer cases*particle filter", "Пылевой фильтр", "Противопылевой фильтр").lower()
        aio_raw = gspec(
            r,
            "computer cases*liquid cooling system installation",
            "Возможность установки системы жидкостного охлаждения",
            "Возможность установки СЖО",
            "Поддержка жидкостного охлаждения",
            "Место для установки СЖО",
            "Максимальная длина радиатора СЖО, мм",
        ).lower()
        win_raw = gspec(r, "computer cases*side wall window", "Материал боковой стенки", "Окно на боковой стенке").lower()
        wt_raw = gspec(r, "computer cases*weight", "Вес изделия", "Вес, кг", "Вес")
        mat_raw = gspec(r, "computer cases*case material", "Материал корпуса", "Материал")
        full = f"{title} | {ff_raw} | {sz_raw} | {fans_raw} | {ext_fans} | {front_raw} | {filt_raw}".lower()

        # Filter server racks (1U/2U/3U/4U) — NEVER treat model USB-suffix like "-3U" (2E Basis RD860-3U) as rackmount!
        is_rack_title = bool(re.search(r"rackmount|19\"|серверн|(?<![a-z0-9\-])[1234]u\s", t_low))
        is_server = sz_raw.strip().upper() in ("1U", "2U", "3U", "4U") or is_rack_title
        if is_server:
            rec_aud("server_cases_separated", title, price, f"Формат {sz_raw or 'серверный'} вынесен из десктопных корпусов")

        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        is_nobrand_spam = (b_low == "без бренда" and rev == 0)
        if is_nobrand_spam:
            flags.append("nobrand_spam_case")
            rec_aud("nobrand_spam_case", title, price, "Автоимпорт «Без бренда» с 0 отзывами отсеян из Парето")

        # Dimensions / Clearances (reject case-width typos like 250-260mm entered as cooler height!)
        gpu_mm = parse_num(gpu_len_raw)
        if gpu_mm and (gpu_mm < 150 or gpu_mm > 650):
            gpu_mm = None
        cool_mm = parse_num(cool_h_raw)
        if cool_mm and (cool_mm < 40 or cool_mm > 215):
            if cool_mm > 215 and not is_nobrand_spam:
                flags.append("case_spec_typo")
                rec_aud("case_spec_typo", title, price, f"Нереалистичная высота кулера ({int(cool_mm)} мм) — опечатка карточки Kaspi")
            cool_mm = None
        wt_kg = parse_num(wt_raw)
        if wt_kg and (wt_kg < 1.0 or wt_kg > 35.0):
            wt_kg = None

        # Parse included fans count (avoid double-counting parenthetical breakdowns & fan-support pastes!)
        inc_fans = 0
        fl_low = fans_raw.lower()
        if fans_raw and "не идут" not in fl_low and fl_low != "нет":
            if "поддержка" in fl_low or "или" in fl_low:
                # Seller pasted mount support list instead of included fans!
                if "lancool iii" in t_low or "air 903 max" in t_low or "king 95 pro" in t_low:
                    inc_fans = 4
                elif "lancool 216" in t_low or "air 903 base" in t_low:
                    inc_fans = 3
                else:
                    inc_fans = 0
            else:
                no_paren = re.sub(r"\([^)]*\)", " ", fl_low)
                m_out = re.findall(r"(\d+)\s*(?:x|х|×|\*|шт|вентил)", no_paren)
                if m_out:
                    inc_fans = sum(int(x) for x in m_out if int(x) <= 8)
                else:
                    m_in = re.findall(r"(\d+)\s*(?:x|х|×|\*|шт|вентил)", fl_low)
                    if m_in:
                        inc_fans = sum(int(x) for x in m_in if int(x) <= 8)
                    elif re.fullmatch(r"\d+", fl_low.strip()):
                        inc_fans = int(fl_low.strip())
                    elif fl_low.strip() in ("да", "есть", "true") or "120" in fl_low or "140" in fl_low or "argb" in fl_low or "rgb" in fl_low:
                        inc_fans = 1
        if inc_fans == 0:
            m_xf = re.search(r"(?:^|[\s\-_/])([2-6])f(?=$|[\s\-_/,+])", t_low)
            if m_xf:
                inc_fans = int(m_xf.group(1))
        inc_fans = min(7, inc_fans)

        # Filter bundled-PSU office boxes (e.g. DEXP DCM-350W, PCCooler C3 H501 + БП 400W, AeroCool CS-1101 w/500w)
        has_no_psu_marker = bool(re.search(r"без\s*бп|no\s*psu|without\s*psu", t_low))
        is_bundled_psu = (not is_server) and (not has_no_psu_marker) and bool(
            re.search(
                r"(?:^|[\s,(])(?:с|c)\s*бп\b|\+\s*бп\b|\bбп\s*\d{3,4}\s*(?:w|вт)\b|"
                r"\bw/\s*\d{3,4}\s*w\b|\b\d{3,4}\s*w\s*(?:psu|бп)\b|"
                r"\b(?:dcm|dcp)-?\d{3}w\b|\bc3\s*h501\s*400w\b",
                t_low,
            )
        )
        if is_bundled_psu:
            flags.append("bundled_psu_office")
            rec_aud("bundled_psu_separated", title, price, "Офисный корпус со встроенным БП вынесен из основных корпусов")

        # Airflow / Case style: Mesh vs Aquarium (Panoramic) vs Standard
        # Use word-boundary \bcube\b excluding DeepCool Macube (classic solid front panel!).
        is_aquarium = any(k in full for k in (
            "o11", "king 95", "king 65", "h9 ", "h6 ", "y60", "y70", "y40", "view ", "cg530", "cg580", "cg380",
            "ch160", "ch260", "pano", "nv7", "nv9", "tk-", "d300", "d301", "evolv x2", "sky two", "xr ",
            "fish", "аквариум", "панорам", "c5 ", "c8 ", "gt502", "fv270", "fv150", "vector v100", "c3 t500", "c52 ", "wd7", "rx-r"
        )) or (bool(re.search(r"\bcube\b", full)) and "macube" not in full)
        # Glass/TG variants (MONTECH X3 GLASS, AP201 TG) are NOT Mesh unless explicitly labeled mesh/сетка/airflow.
        has_glass_title = bool(re.search(r"\bglass\b|\btg\b|tempered\s*glass", t_low))
        has_explicit_mesh = bool(re.search(r"\bmesh\b|сетк|airflow|torrent", t_low))
        is_mesh = (not is_aquarium) and (not (has_glass_title and not has_explicit_mesh)) and any(k in full for k in (
            "mesh", "airflow", "air ", "lancool", "torrent", "north", "pop air", "4000d", "5000d", "3000d",
            "h5 flow", "h7 flow", "h6 flow", "duoface", "uniface", "airface", "ck560", "ch560", "ch370", "cg560", "cc560", "cc360",
            "matrexx 40", "morpheus", "p500a", "p400a", "g360a", "g500a", "focus 2", "frame 4000", "flux",
            "shadow base", "pure base 500dx", "meshify", "xt pro", "nv5", "eclipse", "td500", "gt501", "ap201",
            "montech x5", "montech x3", "zalman z10", "mag forge", "gank360", "c3 b310"
        ))
        is_intentional_top_psu = bool(re.search(r"fractal.*torrent|lancool\s*207", t_low))
        has_bottom_psu = any(k in psu_loc for k in ("внизу", "нижн", "сзади", "задн", "за материн"))
        has_bottom_psu_eff = has_bottom_psu or is_intentional_top_psu
        has_usbc = any(k in front_raw.lower() for k in ("type-c", "usb-c", "usb c", "3.2 gen 2")) or "type-c" in t_low
        has_filter = bool(filt_raw and filt_raw not in ("нет", "false"))
        supports_360 = (
            "360" in ext_fans.lower()
            or (parse_num(aio_raw) or 0) >= 360
            or ("360" in full and sz_raw not in ("Mini-Tower", "Mini Tower", "Micro-Tower", "Micro Tower", "Mini-ITX", "SFF"))
            or (aio_raw in ("true", "есть", "да") and sz_raw in ("Midi-Tower", "Mid-Tower", "Mid Tower", "Full-Tower", "Full Tower", "Ultra Tower", "Super-Tower") and (gpu_mm or 0) >= 360)
        )

        # Motherboard format support (handle DNS "Micro-ATX, Mini-ITX, Standard-ATX"!)
        ff_up = ff_raw.upper()
        if "E-ATX" in ff_up or "EATX" in ff_up or sz_raw in ("Full-Tower", "Full Tower", "Ultra Tower", "Super-Tower"):
            mb_fmt = "E-ATX / ATX"
        elif "STANDARD-ATX" in ff_up or "STANDARD ATX" in ff_up:
            mb_fmt = "ATX"
        elif "ATX" in ff_up and "MICRO" not in ff_up and "MATX" not in ff_up and "MINI" not in ff_up:
            mb_fmt = "ATX"
        elif re.search(r"(?:^|,\s*)ATX\b", ff_up):
            mb_fmt = "ATX"
        elif "MINI-ITX" in ff_up and "MATX" not in ff_up and "MICRO" not in ff_up and not re.search(r"micro\s*[\-\s]?tower|mini\s*[\-\s]?tower", sz_raw, re.I) and not re.search(r"\bc3\s*b310\b|\bc3b310\b", t_low):
            mb_fmt = "Mini-ITX"
        elif "MATX" in ff_up or "MICRO" in ff_up or sz_raw in ("Mini-Tower", "Mini Tower", "Micro-Tower", "Micro Tower") or re.search(r"micro\s*[\-\s]?tower|\bc3\s*b310\b|\bc3b310\b", f"{sz_raw} {t_low}", re.I):
            mb_fmt = "microATX"
        else:
            mb_fmt = "ATX" if sz_raw in ("Midi-Tower", "Mid-Tower", "Mid Tower") else "microATX"

        # 8 orthogonal sub-scores (0..100)
        # 1. Airflow & Cooling Potential (single source for supports_360; NO bottom-PSU double penalty)
        score_air = 54.0 + (28.0 if is_mesh else (18.0 if is_aquarium else 0.0)) + (14.0 if supports_360 else 0.0) + (4.0 if is_intentional_top_psu else 0.0)
        score_air = float(np.clip(score_air, 18.0, 100.0))
        # 2. GPU Clearance (missing default strictly below weak honest 250mm spec)
        g_v = gpu_mm if gpu_mm else 240.0
        score_gpu = round(float(np.clip((g_v - 250.0) / 170.0 * 100.0, 12.0, 100.0)), 1)
        # 3. CPU Cooler Clearance (single source — no supports_360 double-count; missing default below 135mm)
        c_v = cool_mm if cool_mm else 130.0
        score_cool = round(float(np.clip((c_v - 135.0) / 45.0 * 100.0, 12.0, 100.0)), 1)
        # 4. Included Fans (0 -> 4+ fans)
        score_fans = 32.0 if inc_fans == 0 else min(100.0, 52.0 + inc_fans * 13.0)
        # 5. Front Panel I/O (USB-C!)
        score_io = 96.0 if has_usbc else (66.0 if "usb 3" in front_raw.lower() else 42.0)
        # 6. Build Quality, Bottom/Airflow PSU & Dust Filters (weight + PSU layout + filters; missing weight below weak honest specs)
        wt_sc = min(100.0, 35.0 + (wt_kg * 7.5)) if wt_kg else 28.0
        score_build = round(float(np.clip(0.55 * wt_sc + (25.0 if has_bottom_psu_eff else 0.0) + (20.0 if has_filter else 5.0), 15.0, 100.0)), 1)
        # 7. Format & Expandability
        score_fmt = 94.0 if mb_fmt == "E-ATX / ATX" else (84.0 if mb_fmt == "ATX" else (72.0 if mb_fmt == "microATX" else 68.0))
        # 8. Brand & Quality Reputation
        score_brand = 96.0 if b_low in ("lian li", "fractal design", "montech", "nzxt", "phanteks", "corsair", "be quiet", "be quiet!", "hyte") else (84.0 if b_low in CASE_TIER1_BRANDS else 46.0)

        # Segment & Group
        if is_server:
            seg, grp = "Серверные (1U–4U)", "Серверный"
        elif is_bundled_psu:
            seg, grp = "Серверные (1U–4U)", "С БП (Офис)"
        elif mb_fmt == "Mini-ITX" or sz_raw in ("Mini-ITX", "SFF"):
            seg, grp = "Компактные / Mini-ITX", "Mini-ITX / SFF"
        elif is_aquarium:
            seg, grp = "Аквариумы (Панорамное стекло)", "Аквариум"
        elif is_mesh:
            seg, grp = "Mesh (Макс. продуваемость)", "Mesh Продуваемый"
        elif mb_fmt == "microATX":
            seg, grp = "microATX (Компактные башни)", "microATX"
        else:
            seg, grp = "ATX (Классические)", "ATX Классик"

        if gpu_mm is None:
            flags.append("missing_gpu_len")
        if cool_mm is None:
            flags.append("missing_cooler_h")
        if wt_kg is None:
            flags.append("missing_weight")

        is_main = not (is_server or is_bundled_psu)
        rat = float(r.get("rating") or 0.0)
        tr = compute_trust(brand, rat, rev, flags, CASE_TIER1_BRANDS)
        is_susp = is_server or is_bundled_psu or is_nobrand_spam or (not r.get("_ok")) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if is_mesh:
            hl_parts.append("Mesh")
        elif is_aquarium:
            hl_parts.append("Аквариум")
        if has_usbc:
            hl_parts.append("USB-C")
        if inc_fans >= 3:
            hl_parts.append(f"{inc_fans} вент.")
        if supports_360:
            hl_parts.append("СЖО 360")

        style_bucket = "Mesh (сетка)" if is_mesh else ("Аквариум (стекло)" if is_aquarium else "Классический")
        sp = [
            ["Формат и класс", f"{mb_fmt} · {sz_raw or '—'} · {style_bucket}"],
            ["Запас под GPU / Кулер", f"GPU до {int(gpu_mm) if gpu_mm else '—'} мм · Кулер до {int(cool_mm) if cool_mm else '—'} мм"],
            ["Вентиляторы в компл.", fans_raw[:100] if fans_raw else "Не указано / нет"],
            ["Передняя панель", front_raw or "—"],
            ["БП / Пылевые фильтры", f"БП {psu_loc or '—'} · Фильтры: {filt_raw or 'нет'}"],
            ["Вес / Материал", (f"{wt_kg:.1f} кг" if wt_kg else "—") + f" · {mat_raw or '—'}"],
        ]
        if ext_fans:
            sp.append(["Места под вентиляторы", ext_fans[:200]])
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        base_mk = make_mkey(brand, title, f"{mb_fmt}|{int(gpu_mm or 0)//20}|{inc_fans}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": mb_fmt, "f2": style_bucket, "f3": "Нижний БП" if has_bottom_psu_eff else "Верхний БП",
            "b1": has_usbc, "b2": inc_fans >= 3,
            "m1": int(gpu_mm or 320), "m2": int(cool_mm or 160),
            "c1": f"{mb_fmt} · {'Mesh' if is_mesh else ('Аквариум' if is_aquarium else 'Классик')}",
            "c2": f"GPU {int(gpu_mm) if gpu_mm else '—'} / Кул. {int(cool_mm) if cool_mm else '—'}",
            "c3": f"{inc_fans} вент." if inc_fans else "Без вент.",
            "c4": ("USB-C · " if has_usbc else "") + ("Нижн. БП" if has_bottom_psu else "Верхн. БП"),
            "sp": sp,
            "s": [score_air, score_gpu, score_cool, score_fans, score_io, score_build, score_fmt, score_brand],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "cases", "title": format_multi_store_title("Корпуса для ПК ", raw), "icon": "cases",
        "all_main_label": "Все ПК-корпуса",
        "search_placeholder": "Поиск: Lian Li Lancool / O11, Montech Air 903 / King 95, Fractal, DeepCool, NZXT, Mesh, DNS...",
        "score_labels": [
            "Продуваемость (Mesh/СЖО)", "Длина видеокарты (мм)", "Высота кулера / СЖО 360",
            "Комплектные вентиляторы", "Порты (USB-C спереди)", "Металл / Нижний БП / Фильтры",
            "Форм-фактор (ATX/E-ATX)", "Бренд и качество"
        ],
        "presets": [
            {"id": "balanced", "label": "Универсальный",       "w": [24, 16, 12, 14, 10, 10, 6, 8]},
            {"id": "airflow",  "label": "Макс. продуваемость",  "w": [38, 16, 14, 14,  4,  8, 2, 4],
             "constraints": {"f2": "Mesh (сетка)"}, "constraint_note": "Только продуваемые Mesh-корпуса"},
            {"id": "big_gpu",  "label": "Под огромные RTX 5080/90", "w": [20, 34, 18, 8, 6, 6, 4, 4],
             "constraints": {"min_m1": 360}, "constraint_note": "Только корпуса с запасом под видеокарту от 360 мм"},
            {"id": "ready",    "label": "Готов из коробки (Вент.)", "w": [22, 12, 10, 32, 8, 8, 4, 4],
             "constraints": {"b2": True}, "constraint_note": "Минимум 3 вентилятора в комплекте"},
            {"id": "premium",  "label": "Топ сборка / USB-C",    "w": [18, 14, 12, 10, 18, 14, 4, 10],
             "constraints": {"b1": True}, "constraint_note": "Только корпуса с USB-C на передней панели"},
        ],
        "segments": [
            {"id": "Mesh (Макс. продуваемость)",      "label": "Mesh (сетка)"},
            {"id": "Аквариумы (Панорамное стекло)",   "label": "Аквариумы"},
            {"id": "ATX (Классические)",              "label": "ATX Классик"},
            {"id": "microATX (Компактные башни)",     "label": "microATX"},
            {"id": "Компактные / Mini-ITX",           "label": "Mini-ITX / SFF"},
            {"id": "Серверные (1U–4U)",               "label": "Серверные"},
        ],
        "budget_chips": [
            {"val": 20000, "label": "до 20k"}, {"val": 40000, "label": "до 40k"},
            {"val": 70000, "label": "до 70k"}, {"val": 120000, "label": "до 120k"}, {"val": 200000, "label": "до 200k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс корпуса (0–100)"},
            {"id": "m1",  "label": "Макс. длина GPU (мм)"},
            {"id": "m2",  "label": "Макс. высота кулера (мм)"},
            {"id": "tr",  "label": "Индекс доверия"},
        ],
        "f1_label": "Формат", "f2_label": "Тип панели",
        "f3_label": "БП",
        "f3_options": [
            ["ALL", "Любой"],
            ["Нижний БП", "Нижнее расположение БП"],
            ["Верхний БП", "Верхнее расположение БП"],
        ],
        "b1_label": "USB-C спереди", "b2_label": "≥3 вент. в комплекте",
        "grp_label": "Класс", "diamond_group": "Mesh Продуваемый",
        "cols": ["Формат / Тип", "Запас GPU / Кулер", "Вентиляторы", "USB-C / БП"],
        "color_map": {
            "Mesh Продуваемый": "#f59e0b", "Аквариум": "#7c3aed", "ATX Классик": "#2563eb",
            "microATX": "#10b981", "Mini-ITX / SFF": "#ec4899", "Серверный": "#94a3b8",
        },
        "flag_text": {
            "nobrand_spam_case": "Безбрендовая спам-карточка с 0 отзывами (автоимпорт) — отсеяна",
            "bundled_psu_office": "Офисный корпус со встроенным БП — вынесен из основного каталога",
            "case_spec_typo": "Нереалистичная высота кулера (>215 мм) в карточке — скорректировано",
            "missing_gpu_len": "Не указана максимальная длина видеокарты в карточке",
            "missing_cooler_h": "Не указана максимальная высота кулера CPU в карточке",
            "missing_weight": "Не указан вес корпуса в карточке",
        },
        "audit_labels": {
            "nobrand_spam_case": "Спам-карточек «Без бренда» отсеяно",
            "bundled_psu_separated": "Офисных корпусов с БП вынесено",
            "case_spec_typo": "Опечаток высоты кулера (>215 мм) исправлено",
            "server_cases_separated": "Серверных стоек (1U–4U) вынесено",
            "duplicates_flagged": "Дублей карточек помечено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    mesh_cnt = sum(1 for r in records if r["main"] and r["grp"] == "Mesh Продуваемый" and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}{mesh_cnt} Mesh-корпусов · {audit_c.get('nobrand_spam_case', 0)} спам-карточек «Без бренда» отсеяно",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("cases", cfg, records, audit)


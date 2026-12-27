from __future__ import annotations

from collections import Counter
import re
from typing import Any

import numpy as np

from .common import (
    apply_dedup_and_pareto,
    compute_trust,
    gspec,
    is_yes,
    load_raw,
    make_mkey,
    parse_num,
    save_category_outputs,
    load_extra_store_raws,
    summarize_availability,
)

VAC_TIER1 = {"dyson", "dreame", "roborock", "samsung", "lg", "bosch", "philips", "miele", "tineco", "shark", "thomas", "karcher"}
VAC_TIER2 = {"xiaomi", "jimmy", "trouver", "deerma", "tefal", "rowenta", "electrolux", "polaris", "redmond", "red solution", "kitfort", "arnica", "weissgauff", "garlyn", "gorenje", "beko", "hyundai", "dexp", "bbk", "bissell", "atvel", "wollmer", "gutrend", "ecovacs", "reoka", "narwal", "midea", "ardesto"}
TRUSTED_VAC_BRANDS = VAC_TIER1 | VAC_TIER2


def _is_available(r: dict[str, Any]) -> bool:
    if int(r.get("price") or 0) <= 0 or r.get("in_stock") is False:
        return False
    av = str(r.get("avail") or "").lower()
    return "аналог" not in av and "уведом" not in av and "нет в наличии" not in av


def _attach_op(rec: dict[str, Any], raw: dict[str, Any], price: int) -> None:
    op = raw.get("old_price")
    try:
        op_i = int(op) if op else 0
    except (TypeError, ValueError):
        op_i = 0
    if op_i > price:
        rec["op"] = op_i


def _score_suction(pa: float | None, suction_w: float | None, power_w: float | None, is_cordless: bool) -> float:
    scores = []
    if pa and pa > 0:
        # 5k..35k Pa -> 18..100 (avoids saturation at 30k Pa)
        scores.append(float(np.clip((pa - 5000.0) / (35000.0 - 5000.0) * 82.0 + 18.0, 18.0, 100.0)))
    if suction_w and suction_w > 0:
        # 40..315 AW/W -> 18..100
        scores.append(float(np.clip((suction_w - 40.0) / (315.0 - 40.0) * 82.0 + 18.0, 18.0, 100.0)))
    if scores:
        return round(max(scores), 1)
    if power_w and power_w > 0:
        if is_cordless:
            return round(float(np.clip((power_w - 100.0) / (650.0 - 100.0) * 37.0 + 18.0, 18.0, 55.0)), 1)
        # Corded consumes higher nominal watts (~400-1800W) — cap fallback strictly at 55.0
        return round(float(np.clip((power_w - 400.0) / (1800.0 - 400.0) * 35.0 + 20.0, 18.0, 55.0)), 1)
    return 15.0


def _score_runtime_cordless(is_cordless: bool, max_min: float | None, removable_bat: bool, bat_cnt: int | None, cord_m: float | None) -> float:
    if not is_cordless:
        # Corded models have unlimited runtime but cord tethering penalty
        sc = 50.0
        if cord_m and cord_m >= 6:
            sc += 10.0
        elif cord_m and cord_m >= 5:
            sc += 6.0
        return sc
    if max_min and max_min > 0:
        sc = float(np.clip((max_min - 15.0) / (85.0 - 15.0) * 76.0 + 20.0, 20.0, 96.0))
    else:
        sc = 16.0  # unknown runtime: strictly below honest 15 min (20.0)
    if removable_bat:
        sc += 8.0
    if (bat_cnt or 0) >= 2:
        sc += 8.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_filtration(fine_filter: str, filt_type: str, bin_l: float | None) -> float:
    ff = (fine_filter or "").lower()
    if "hepa 14" in ff:
        sc = 72.0
    elif "hepa 13" in ff:
        sc = 66.0
    elif "hepa 12" in ff:
        sc = 58.0
    elif "hepa" in ff:
        sc = 52.0
    elif is_yes(ff):
        sc = 46.0
    elif ff == "нет":
        sc = 20.0
    else:
        sc = 36.0
    ft = (filt_type or "").lower()
    if "аква" in ft:
        sc += 14.0
    elif "циклон" in ft:
        sc += 10.0
    if bin_l and bin_l > 0:
        if bin_l >= 0.8:
            sc += 14.0
        elif bin_l >= 0.6:
            sc += 10.0
        elif bin_l >= 0.4:
            sc += 6.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_ergo_weight(wt_kg: float | None, handheld: bool, display: bool, tube: str, tube_mat: str) -> tuple[float, str]:
    if wt_kg and wt_kg > 0:
        if wt_kg <= 2.0:
            sc = 80.0
            w_grp = "Лёгкий (≤2.5 кг)"
        elif wt_kg <= 2.5:
            sc = 72.0
            w_grp = "Лёгкий (≤2.5 кг)"
        elif wt_kg <= 3.5:
            sc = 56.0
            w_grp = "Средний (2.6–3.9 кг)"
        elif wt_kg < 4.0:
            sc = 44.0
            w_grp = "Средний (2.6–3.9 кг)"
        else:
            sc = 30.0
            w_grp = "Тяжёлый (≥4.0 кг)"
    else:
        sc = 24.0  # unknown weight: strictly below honest heavy >=4.0 kg (30.0)
        w_grp = "Не указано"
    if handheld:
        sc += 10.0
    if display:
        sc += 6.0
    if "телескоп" in (tube or "").lower():
        sc += 4.0
    if any(k in (tube_mat or "").lower() for k in ("алюминий", "металл")):
        sc += 4.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1), w_grp


def _score_nozzles_wet(turbo: bool, led: bool, clean_type: str, nozzles: str, view_kind: str) -> tuple[float, bool, str]:
    ct = (clean_type or "").lower()
    vk = (view_kind or "").lower()
    is_wet = "влажн" in ct or "моющий" in vk or "пар" in ct
    if "пар" in ct or "пар" in vk:
        c_grp = "Паровая / комбо"
    elif is_wet:
        c_grp = "Влажная + сухая"
    else:
        c_grp = "Сухая"

    sc = 28.0
    if turbo:
        sc += 24.0
    if led:
        sc += 12.0
    if is_wet:
        sc += 18.0
    if "пар" in ct or "пар" in vk:
        sc += 8.0
    n_cnt = len([x for x in (nozzles or "").split(",") if x.strip()])
    if n_cnt >= 5:
        sc += 12.0
    elif n_cnt >= 3:
        sc += 8.0
    elif n_cnt >= 2:
        sc += 4.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1), is_wet, c_grp


def _score_noise(noise_db: float | None) -> float:
    if not noise_db or noise_db <= 0:
        return 14.0  # unknown noise: strictly below honest 86 dB (16.0)
    # 62 dB -> 100, 86 dB -> 16
    return round(float(np.clip(100.0 - (noise_db - 62.0) * 3.5, 15.0, 100.0)), 1)


def _score_dock_station(charger_type: str, station_purpose: str, storage: str) -> float:
    sp = (station_purpose or "").lower()
    ct = (charger_type or "").lower()
    st = (storage or "").lower()
    sc = 32.0
    if sp:
        sc += 36.0
        if "опустош" in sp:
            sc += 14.0
        if "мойк" in sp:
            sc += 12.0
        if "сушк" in sp:
            sc += 10.0
    elif "док-станц" in ct:
        sc += 30.0
    if "настен" in st or "напольн" in st:
        sc += 12.0
    elif "вертикальн" in st:
        sc += 8.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_brand(brand: str, warranty_raw: str) -> float:
    bl = brand.strip().lower()
    if bl in ("dyson", "dreame", "roborock", "miele", "samsung", "lg", "bosch", "tineco"):
        sc = 94.0
    elif bl in VAC_TIER1:
        sc = 88.0
    elif bl in VAC_TIER2:
        sc = 72.0
    elif not bl or bl == "без бренда":
        sc = 40.0
    else:
        sc = 52.0
    wm = parse_num(warranty_raw)
    if wm and wm >= 24:
        sc += 4.0
    return round(float(np.clip(sc, 25.0, 100.0)), 1)


def _dns_mkey(brand: str, r: dict[str, Any], title: str, extra: str) -> str | None:
    b = re.sub(r"[^a-zа-яё0-9]", "", brand.lower())
    if not b or brand.lower() == "без бренда":
        return None
    model = gspec(r, "Модель") or title
    m = re.sub(r"\b(?:черный|чёрный|белый|серый|серебристый|синий|красный|фиолетовый|оранжевый|золотистый|зеленый|зелёный|графитовый|black|white|silver|grey|gray|blue|red|purple|orange|gold|green|graphite)\b", " ", model.lower())
    m = re.sub(r"[^a-zа-яё0-9]+", "-", m).strip("-")
    return f"{b}|{m}|{extra}|{r.get('store') or 'DNS-Shop.kz'}" if m else None


def analyze_vacuums() -> None:
    raw = load_extra_store_raws("vacuums")
    audit_c: Counter[str] = Counter()
    audit_ex: dict[str, list[dict[str, Any]]] = {}
    records: list[dict[str, Any]] = []

    def rec_aud(flag: str, title: str, price: int, detail: str) -> None:
        audit_c[flag] += 1
        audit_ex.setdefault(flag, [])
        if len(audit_ex[flag]) < 10:
            audit_ex[flag].append({"name": title, "price": int(price), "detail": detail})

    for r in raw:
        price = int(r.get("price") or 0)
        if not _is_available(r):
            audit_c["out_of_stock_separated"] += 1
            continue
        title = str(r.get("title") or "").strip()
        brand = str(r.get("brand") or "Без бренда").strip()
        rat = float(r.get("rating") or 0)
        rev = int(r.get("reviews") or r.get("reviews_count") or 0)
        store = str(r.get("store") or "DNS-Shop.kz")
        avail = str(r.get("avail") or "").strip()
        flags: list[str] = []

        raw_type = gspec(r, "Тип", "Тип пылесоса").lower()
        t_low = title.lower()
        is_mop_only = (
            "электрошвабра" in raw_type
            or "электрошвабр" in t_low
            or "моющий валик" in t_low
            or "электровенник" in t_low
            or "электровенник" in raw_type
            or bool(re.search(r"\b(?:fc\s*7|ewm\s*2|wash\s*g1|g1\s*wash|wr01)\b", t_low))
        )
        is_window_cleaner = (
            "стеклоочист" in raw_type
            or "мойщик окон" in raw_type
            or "стеклоочист" in t_low
            or "мойщик окон" in t_low
            or bool(re.search(r"\bwv\s*\d\b", t_low))
        )
        is_mite_vac = (
            "dust mite" in t_low
            or "cm800" in t_low
            or "от клещ" in t_low
            or "пылевого клеща" in t_low
            or "против клещей" in t_low
            or "для матрас" in t_low
        )
        is_bare_tool = bool(re.search(r"без\s+аккумулятор|без\s+акб|тушка\b|bare\s*tool|body\s*only", t_low))
        # Handheld mini vacs (note: Shop.kz calls ALL stick vacs "Ручной пылесос ...", so check real mini/compact/handheld markers)
        is_handheld_mini = (
            "мини-пылесос" in t_low
            or "мини пылесос" in t_low
            or "автомобильный пылесос" in t_low
            or "пылесос для авто" in t_low
            or "cvh 2" in t_low
            or "cvh2" in t_low
            or "x-touch" in t_low
            or ("ручной" in raw_type and "вертикальн" not in raw_type)
            or ("аккумуляторный ручной пылесос" in t_low and "вертикальн" not in t_low)
        )
        is_non_main = is_mop_only or is_window_cleaner or is_mite_vac or is_bare_tool or is_handheld_mini
        if is_mop_only:
            flags.append("electric_mop_separated")
            rec_aud("electric_mop_separated", title, price, "Электрошвабра / безвакуумный моющий валик отделён от вертикальных пылесосов")
        elif is_window_cleaner:
            flags.append("window_cleaner_separated")
            rec_aud("window_cleaner_separated", title, price, "Стеклоочиститель отделён от вертикальных пылесосов")
        elif is_mite_vac:
            flags.append("mite_vac_separated")
            rec_aud("mite_vac_separated", title, price, "УФ-пылесос для мебели/матрасов от клещей отделён от вертикальных пылесосов")
        elif is_bare_tool:
            flags.append("bare_tool_separated")
            rec_aud("bare_tool_separated", title, price, "Комплектация без аккумулятора / АКБ отделена")
        elif is_handheld_mini:
            flags.append("handheld_mini_separated")
            rec_aud("handheld_mini_separated", title, price, "Компактный ручной / мини-пылесос отделён от вертикальных")

        power_src = gspec(r, "Источник питания", "Тип подключения", "Тип питания", "Тип аккумулятора").lower()
        is_cordless = (
            is_yes(gspec(r, "Беспроводной"))
            or ("аккумулятор" in power_src or "беспровод" in power_src or "li-ion" in power_src)
        ) and ("сеть" not in power_src and "от сети" not in power_src)
        pa_raw = gspec(r, "Сила всасывания", "Мощность всасывания, Па")
        pa = parse_num(pa_raw)
        if pa is None:
            mw_raw = gspec(r, "Мощность всасывания")
            if "па" in mw_raw.lower() or "pa" in mw_raw.lower():
                pa = parse_num(mw_raw)
        suction_w = parse_num(gspec(r, "Мощность всасывания, аВт", "Мощность всасывания, Вт"))
        if suction_w is None:
            mw_raw = gspec(r, "Мощность всасывания")
            if mw_raw and "па" not in mw_raw.lower() and "pa" not in mw_raw.lower():
                suction_w = parse_num(mw_raw)
        power_w = parse_num(gspec(r, "Потребляемая мощность", "Максимальная потребляемая мощность, Вт", "Потребляемая мощность, Вт"))
        max_min = parse_num(gspec(r, "Максимальное время работы от аккумулятора", "Время работы от аккумулятора", "Время автономной работы", "Время работы, мин", "Время работы"))
        removable_bat = is_yes(gspec(r, "Съемный аккумулятор"))
        bat_cnt = int(round(parse_num(gspec(r, "Количество аккумуляторов")) or 0)) or None
        cord_m = parse_num(gspec(r, "Длина сетевого шнура"))

        fine_filter = gspec(r, "Фильтр тонкой очистки", "Выходной фильтр", "Фильтрация")
        filt_type = gspec(r, "Тип фильтрации")
        bin_l = parse_num(gspec(r, "Емкость пылесборника", "Объем пылесборника, л", "Объем пылесборника"))
        wt_kg = parse_num(gspec(r, "Вес пылесоса", "Вес изделия", "Вес, кг", "Вес"))
        handheld = is_yes(gspec(r, "Отсоединяемый ручной пылесос"))
        display = is_yes(gspec(r, "Дисплей"))
        tube = gspec(r, "Труба всасывания", "Тип трубки")
        tube_mat = gspec(r, "Материал трубы всасывания", "Материал трубки", "Тип трубки")

        turbo = is_yes(gspec(r, "Турбощетка в комплекте", "Турбощетка"))
        led = is_yes(gspec(r, "Подсветка зоны уборки", "LED-подсветка зоны уборки"))
        clean_type = gspec(r, "Тип уборки")
        nozzles = gspec(r, "Насадки в комплекте", "Комплектация и насадки", "Насадки и аксессуары", "Насадки")
        view_kind = gspec(r, "Вид")
        noise_db = parse_num(gspec(r, "Уровень шума, дБ", "Уровень шума"))

        charger_type = gspec(r, "Тип зарядного устройства")
        station_purpose = gspec(r, "Назначение станции самоочистки")
        storage = gspec(r, "Хранение устройства")
        warranty = gspec(r, "Гарантия продавца", "Гарантия продавца / производителя")

        sc_suc = _score_suction(pa, suction_w, power_w, is_cordless)
        sc_bat = _score_runtime_cordless(is_cordless, max_min, removable_bat, bat_cnt, cord_m)
        sc_filt = _score_filtration(fine_filter, filt_type, bin_l)
        sc_ergo, wt_grp = _score_ergo_weight(wt_kg, handheld, display, tube, tube_mat)
        sc_noz, is_wet, clean_grp = _score_nozzles_wet(turbo, led, clean_type, nozzles, view_kind)
        sc_noise = _score_noise(noise_db)
        sc_dock = _score_dock_station(charger_type, station_purpose, storage)
        sc_brand = _score_brand(brand, warranty)

        if not pa and not suction_w:
            flags.append("missing_suction_spec")
            rec_aud("missing_suction_spec", title, price, "Ни Па, ни Вт всасывания не указаны — оценка по потребляемой мощности")
        if is_cordless and not max_min:
            flags.append("missing_runtime")
            rec_aud("missing_runtime", title, price, "Время работы от аккумулятора не указано")
        if not wt_kg:
            flags.append("missing_weight")
            rec_aud("missing_weight", title, price, "Вес не указан")
        if not noise_db or noise_db <= 0:
            flags.append("missing_noise")
            rec_aud("missing_noise", title, price, "Уровень шума (дБ) не указан")

        if is_mop_only:
            seg = "Электрошвабры"
            grp = "Электрошвабра"
        elif is_window_cleaner:
            seg = "Стеклоочистители"
            grp = "Стеклоочиститель"
        elif is_mite_vac:
            seg = "От клещей"
            grp = "От клещей"
        elif is_bare_tool:
            seg = "Без АКБ"
            grp = "Без АКБ"
        elif is_handheld_mini:
            seg = "Ручные мини"
            grp = "Ручной мини"
        elif station_purpose:
            seg = "Моющие со станцией"
            grp = "Со станцией"
        elif is_cordless and is_wet:
            seg = "Беспроводные моющие"
            grp = "Аккум. моющий"
        elif is_cordless:
            seg = "Беспроводные сухие"
            grp = "Аккумуляторный"
        else:
            seg = "Проводные"
            grp = "Проводной"

        tr = compute_trust(brand, rat, rev, flags, TRUSTED_VAC_BRANDS)
        suc_str = f"{int(pa)} Па" if pa else (f"{int(suction_w)} Вт всас." if suction_w else (f"{int(power_w)} Вт потр." if power_w else "—"))
        run_str = f"{int(max_min)} мин" if (is_cordless and max_min) else ("провод" if not is_cordless else "—")
        wt_str = f"{wt_kg:g} кг" if wt_kg else "—"

        sp = [
            ["Тип питания", "Аккумуляторный" if is_cordless else f"От сети ({cord_m:g} м)" if cord_m else "От сети"],
            ["Всасывание", suc_str if suc_str != "—" else "не указано"],
            ["Время работы", run_str if run_str != "—" else "не указано"],
            ["Тип уборки", clean_type or "не указано"],
            ["Фильтр / пылесборник", f"{fine_filter or '—'} · {bin_l:g} л" if bin_l else (fine_filter or "не указано")],
            ["Вес", wt_str if wt_str != "—" else "не указано"],
            ["Турбощетка / LED", f"{'есть' if turbo else 'нет'} · LED: {'есть' if led else 'нет'}"],
            ["Шум", f"{noise_db:g} дБ" if noise_db else "не указано"],
            ["Станция / хранение", station_purpose or charger_type or storage or "не указано"],
        ]
        if avail:
            sp.append(["Наличие (DNS)", avail])

        rec: dict[str, Any] = {
            "id": str(r["id"]),
            "n": title,
            "b": brand,
            "u": str(r.get("url") or ""),
            "p": price,
            "st": store,
            "avail": avail,
            "subcat": "Электрошвабра" if is_mop_only else ("Стеклоочиститель" if is_window_cleaner else ("От клещей" if is_mite_vac else ("Без АКБ" if is_bare_tool else ("Ручной мини" if is_handheld_mini else ("Аккумуляторный" if is_cordless else "Проводной"))))),
            "main": not is_non_main,
            "seg": seg,
            "grp": grp,
            "tr": tr,
            "susp": False,
            "dup": False,
            "twp": None,
            "fl": flags,
            "rat": round(rat, 1),
            "rev": rev,
            "cv": 1,
            "hl": f"{'аккум.' if is_cordless else 'сеть'} · {suc_str} · {clean_grp}",
            "f1": clean_grp,
            "f2": brand,
            "f3": wt_grp,
            "b1": is_cordless,
            "b2": is_wet,
            "m1": int(pa or 0),
            "m2": int(max_min or 0) if is_cordless else 0,
            "c1": suc_str,
            "c2": f"{run_str} · {wt_str}",
            "c3": clean_grp,
            "c4": f"{'турбо ' if turbo else ''}{'LED' if led else ''}".strip() or "база",
            "sp": sp,
            "s": [sc_suc, sc_bat, sc_filt, sc_ergo, sc_noz, sc_noise, sc_dock, sc_brand],
            "_mkey": _dns_mkey(brand, r, title, f"{int(pa or suction_w or power_w or 0)}|{clean_grp}|{int(is_cordless)}"),
        }
        _attach_op(rec, r, price)
        records.append(rec)

    cfg = {
        "slug": "vacuums",
        "title": "Вертикальные пылесосы" if len({str(r.get("store") or "DNS-Shop.kz") for r in raw}) > 1 else "Вертикальные пылесосы DNS",
        "icon": "vacuums",
        "all_main_label": "Все пылесосы",
        "search_placeholder": "Поиск: Dyson, Dreame, Tineco, Samsung, моющий, HEPA 13, 25000 Па, 60 мин, лёгкий...",
        "score_labels": [
            "Сила всасывания (Па / Вт)",
            "Автономность / удобство питания",
            "Фильтрация (HEPA) и пылесборник",
            "Вес и эргономика",
            "Насадки, турбощетка и влажная",
            "Тишина (дБ)",
            "Док-станция / самоочистка",
            "Надёжность бренда",
        ],
        "presets": [
            {"id": "all", "label": "Все / Универсальный", "w": [22, 16, 12, 12, 14, 6, 10, 8]},
            {"id": "cordless", "label": "Беспроводные", "w": [20, 22, 12, 14, 12, 6, 8, 6],
             "constraints": {"b1": True}, "constraint_note": "Только аккумуляторные модели"},
            {"id": "wet_dry", "label": "Влажная уборка / моющие", "w": [16, 14, 10, 10, 24, 6, 14, 6],
             "constraints": {"b2": True}, "constraint_note": "Только модели с влажной / паровой уборкой"},
            {"id": "powerful", "label": "Максимальная тяга", "w": [38, 14, 12, 8, 12, 4, 6, 6]},
            {"id": "light", "label": "Лёгкие (≤2.5 кг)", "w": [20, 16, 10, 28, 10, 6, 4, 6],
             "constraints": {"f3": "Лёгкий (≤2.5 кг)"}, "constraint_note": "Только весом до 2.5 кг"},
        ],
        "segments": [
            {"id": "Моющие со станцией", "label": "Со станцией"},
            {"id": "Беспроводные моющие", "label": "Аккум. моющий"},
            {"id": "Беспроводные сухие", "label": "Аккумуляторный"},
            {"id": "Проводные", "label": "Проводной"},
        ],
        "budget_chips": [
            {"val": 35000, "label": "до 35k"},
            {"val": 70000, "label": "до 70k"},
            {"val": 120000, "label": "до 120k"},
            {"val": 200000, "label": "до 200k"},
            {"val": 350000, "label": "до 350k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс пылесоса (0–100)"},
            {"id": "m1", "label": "Сила всасывания (Па)"},
            {"id": "m2", "label": "Автономность (мин)"},
            {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Уборка",
        "f2_label": "Бренд",
        "f3_label": "Вес",
        "f3_options": [
            ["ALL", "Любой"],
            ["Лёгкий (≤2.5 кг)", "Лёгкий (≤2.5 кг)"],
            ["Средний (2.6–3.9 кг)", "Средний (2.6–3.9 кг)"],
            ["Тяжёлый (≥4.0 кг)", "Тяжёлый (≥4.0 кг)"],
            ["Не указано", "Не указано"],
        ],
        "b1_label": "Аккумуляторный",
        "b2_label": "Влажная уборка",
        "grp_label": "Тип",
        "diamond_group": "Со станцией",
        "cols": ["Тяга", "Время / Вес", "Уборка", "Насадки"],
        "color_map": {
            "Со станцией": "#7c3aed",
            "Аккум. моющий": "#2563eb",
            "Аккумуляторный": "#10b981",
            "Проводной": "#64748b",
            "Электрошвабра": "#94a3b8",
        },
        "flag_text": {
            "electric_mop_separated": "Электрошвабра / безвакуумный моющий валик отделён от вертикальных пылесосов",
            "window_cleaner_separated": "Стеклоочиститель отделён от вертикальных пылесосов",
            "mite_vac_separated": "Пылесос для мебели/матрасов от клещей отделён от вертикальных",
            "bare_tool_separated": "Комплектация без аккумулятора / АКБ отделена",
            "handheld_mini_separated": "Компактный ручной / мини-пылесос отделён от вертикальных",
            "missing_suction_spec": "Сила всасывания (Па / Вт) не указана — использована потребляемая мощность (ограничено ≤55)",
            "missing_runtime": "Время автономной работы не указано",
            "missing_weight": "Вес устройства не указан",
            "missing_noise": "Уровень шума (дБ) не указан",
        },
        "audit_labels": {
            "out_of_stock_separated": "Нет в наличии / аналоги / без цены (исключено)",
            "electric_mop_separated": "Электрошвабр / моющих валиков отделено",
            "window_cleaner_separated": "Стеклоочистителей отделено",
            "mite_vac_separated": "Пылесосов от клещей отделено",
            "bare_tool_separated": "Комплектаций без АКБ отделено",
            "handheld_mini_separated": "Ручных мини-пылесосов отделено",
            "missing_suction_spec": "Без указанных Па/Вт всасывания",
            "missing_runtime": "Без времени работы от АКБ",
            "missing_weight": "Без указанного веса",
            "missing_noise": "Без указанного уровня шума (дБ)",
            "duplicates_flagged": "Дублей цветов помечено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    audit = {
        "total_models": len(records) + int(audit_c.get("out_of_stock_separated", 0)),
        "clean_main_models": clean_main,
        "summary_note": summarize_availability(records, raw),
        "counts": dict(audit_c),
        "examples": audit_ex,
    }
    save_category_outputs("vacuums", cfg, records, audit)

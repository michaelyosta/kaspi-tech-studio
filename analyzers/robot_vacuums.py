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

ROBO_TIER1 = {"roborock", "dreame", "ecovacs", "narwal", "xiaomi", "irobot", "eufy"}
ROBO_TIER2 = {"trouver", "viomi", "lydsto", "roidmi", "midea", "polaris", "redmond", "red solution", "garlyn", "atvel", "gutrend", "tefal", "rowenta", "samsung", "lg", "bosch", "kitfort", "gorenje", "mamibot", "honiture", "okp", "bissell", "dexp", "wollmer", "reoka"}
TRUSTED_ROBO_BRANDS = ROBO_TIER1 | ROBO_TIER2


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


def _score_nav(nav: str, has_map: bool, save_map: str, zoning: bool) -> tuple[float, str]:
    nl = (nav or "").lower()
    if "lidar" in nl or "lds" in nl:
        sc = 82.0
        nav_grp = "LiDAR"
    elif "vslam" in nl or "оптическ" in nl or "камер" in nl:
        sc = 62.0
        nav_grp = "Камера / vSLAM"
    elif "гироскоп" in nl:
        sc = 36.0
        nav_grp = "Гироскоп"
    else:
        sc = 24.0
        nav_grp = "Не указано"
    if has_map:
        sc += 6.0
    if save_map and save_map.lower() not in ("нет", "none"):
        sc += 6.0
    if zoning:
        sc += 6.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1), nav_grp


def _score_suction(pa: float | None, auto_carpet: bool) -> float:
    if not pa or pa <= 0:
        return 20.0  # unknown suction: strictly below honest <2700 Pa
    # Log-like tiered mapping 1500 -> 20000 Pa
    pts = [
        (1000, 18.0),
        (2500, 34.0),
        (4000, 52.0),
        (6000, 68.0),
        (8000, 78.0),
        (12000, 88.0),
        (18000, 96.0),
        (22000, 100.0),
    ]
    if pa <= pts[0][0]:
        sc = pts[0][1]
    elif pa >= pts[-1][0]:
        sc = pts[-1][1]
    else:
        sc = 50.0
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            if x0 <= pa <= x1:
                sc = y0 + (pa - x0) / (x1 - x0) * (y1 - y0)
                break
    if auto_carpet:
        sc += 5.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_station(station_raw: str, purpose: str, features: str, clean_water_ml: float | None) -> tuple[float, bool]:
    sr = (station_raw or "").lower()
    pl = (purpose or "").lower()
    fl = (features or "").lower()
    has_station = is_yes(sr) or bool(pl)
    if not has_station:
        return (40.0 if "доп" in sr else 20.0), False
    sc = 58.0
    if "опустош" in pl:
        sc += 12.0
    if "стирк" in pl or "мойк" in pl:
        sc += 14.0
    if "сушк" in pl:
        sc += 8.0
    if "наполнен" in pl:
        sc += 6.0
    if "водопровод" in fl or "моющего средства" in fl:
        sc += 6.0
    if clean_water_ml and clean_water_ml >= 3000:
        sc += 4.0
    return round(float(np.clip(sc, 20.0, 100.0)), 1), True


def _score_mopping(clean_type: str, mop_acc: str, mod_type: str, water_feed: str) -> tuple[float, bool, str]:
    ct = (clean_type or "").lower()
    ma = (mop_acc or "").lower()
    mt = (mod_type or "").lower()
    has_wet = "влажн" in ct or (ma not in ("", "нет", "none"))
    if not has_wet:
        return 18.0, False, "Только сухая"
    sc = 40.0
    if "подъем" in mt and ("вибр" in mt or "вращ" in mt or "выдвиж" in mt):
        sc += 42.0
        m_grp = "Станция / подъём"
    elif "вращ" in mt or "вибро" in mt:
        sc += 32.0
        m_grp = "Вибро / мопы"
    elif "подъем" in mt:
        sc += 26.0
        m_grp = "Станция / подъём"
    elif "валик" in ma:
        sc += 30.0
        m_grp = "Вибро / мопы"
    elif "моп" in ma:
        sc += 16.0
        m_grp = "Вибро / мопы"
    else:
        sc += 8.0
        m_grp = "Салфетка / базовая"
    if "приложен" in (water_feed or "").lower() or "автоматическ" in (water_feed or "").lower():
        sc += 10.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1), True, m_grp


def _score_battery(mah: float | None, run_min: float | None, area_m2: float | None, resume: bool) -> float:
    parts = []
    if mah and mah > 0:
        parts.append(float(np.clip((mah - 2000.0) / (6400.0 - 2000.0) * 80.0 + 20.0, 18.0, 100.0)))
    if run_min and run_min > 0:
        parts.append(float(np.clip((run_min - 60.0) / (220.0 - 60.0) * 80.0 + 20.0, 18.0, 100.0)))
    if area_m2 and area_m2 > 0:
        parts.append(float(np.clip((area_m2 - 60.0) / (300.0 - 60.0) * 80.0 + 20.0, 18.0, 100.0)))
    sc = sum(parts) / len(parts) if parts else 44.0
    if resume:
        sc += 8.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_sensors_clearance(sensors: str, thresh_cm: float | None, height_cm: float | None, main_brush: str) -> float:
    sl = (sensors or "").lower()
    sc = 32.0
    if "камер" in sl or "ai" in sl or "3d" in sl or "лазерн" in sl or "распознаван" in sl:
        sc += 24.0
    if "препятств" in sl:
        sc += 10.0
    if "перепад" in sl:
        sc += 6.0
    if "ковр" in sl:
        sc += 6.0
    if thresh_cm and thresh_cm >= 2.0:
        sc += 8.0
    elif thresh_cm and thresh_cm >= 1.5:
        sc += 4.0
    if height_cm and 0 < height_cm <= 8.5:
        sc += 6.0
    mb = (main_brush or "").lower()
    if "силикон" in mb:
        sc += 8.0
    elif "комбин" in mb:
        sc += 5.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_tanks_hepa(dust_l: float | None, water_l: float | None, filt: str, noise_db: float | None) -> float:
    sc = 30.0
    if dust_l and dust_l >= 0.45:
        sc += 16.0
    elif dust_l and dust_l >= 0.3:
        sc += 10.0
    if water_l and water_l >= 0.25:
        sc += 14.0
    elif water_l and water_l >= 0.15:
        sc += 8.0
    fl = (filt or "").lower().replace("нера", "hepa")
    if "hepa 13" in fl or "hepa 14" in fl:
        sc += 24.0
    elif "hepa" in fl:
        sc += 18.0
    elif is_yes(fl):
        sc += 10.0
    if noise_db and noise_db <= 62:
        sc += 14.0
    elif noise_db and noise_db <= 68:
        sc += 8.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_brand_eco(brand: str, app: str, eco: str, warranty_raw: str) -> float:
    bl = brand.strip().lower()
    if bl in ("roborock", "dreame", "ecovacs", "narwal"):
        sc = 86.0
    elif bl in ROBO_TIER1:
        sc = 80.0
    elif bl in ROBO_TIER2:
        sc = 64.0
    elif not bl or bl == "без бренда":
        sc = 36.0
    else:
        sc = 48.0
    if app and app.lower() not in ("нет", "none"):
        sc += 6.0
    if eco and eco.lower() not in ("нет", "none"):
        sc += 4.0
    wm = parse_num(warranty_raw)
    if wm and wm >= 24:
        sc += 4.0
    return round(float(np.clip(sc, 25.0, 100.0)), 1)


def _dns_mkey(brand: str, r: dict[str, Any], title: str, extra: str) -> str | None:
    b = re.sub(r"[^a-zа-яё0-9]", "", brand.lower())
    if not b or brand.lower() == "без бренда":
        return None
    model = gspec(r, "Модель") or title
    m = re.sub(r"\b(?:черный|чёрный|белый|серый|серебристый|розовый|золотистый|графитовый|black|white|silver|grey|gray|pink|gold|graphite)\b", " ", model.lower())
    m = re.sub(r"[^a-zа-яё0-9]+", "-", m).strip("-")
    return f"{b}|{m}|{extra}|{r.get('store') or 'DNS-Shop.kz'}" if m else None


def analyze_robot_vacuums() -> None:
    raw = load_extra_store_raws("robot_vacuums")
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

        raw_type = gspec(r, "Тип").lower()
        is_poloter = "полотер" in raw_type
        if is_poloter:
            flags.append("poloter_separated")
            rec_aud("poloter_separated", title, price, "Робот-полотер отделён от роботов-пылесосов")

        extra_text = " | ".join(filter(None, [
            gspec(r, "Дополнительно"),
            gspec(r, "Функции и особенности"),
            gspec(r, "Ключевые особенности"),
        ]))
        nav = gspec(r, "Тип навигации", "Навигация", "Система навигации")
        if not nav and extra_text:
            el = extra_text.lower()
            if "lidar" in el or "lds" in el or "лазерн" in el:
                nav = "LiDAR"
            elif "vslam" in el or "оптическ" in el:
                nav = "vSLAM"
            elif "гироскоп" in el:
                nav = "Гироскоп"
        has_map = is_yes(gspec(r, "Построение карты помещения", "Построение карты")) or ("картирован" in extra_text.lower())
        save_map = gspec(r, "Сохранение карты помещения", "Сохранение карт")
        zoning = is_yes(gspec(r, "Зонирование помещения на комнаты", "Зонирование")) or ("зонал" in gspec(r, "Режимы уборки").lower())

        pa_raw = gspec(r, "Максимальная мощность всасывания", "Мощность всасывания, Па", "Мощность всасывания")
        pa_val = parse_num(pa_raw)
        pa = pa_val if (pa_val and (pa_val >= 300 or "па" in pa_raw.lower() or "pa" in pa_raw.lower())) else None
        if pa is None and extra_text:
            m_pa = re.search(r"(\d[\d\s]{2,5})\s*(?:па|pa)\b", extra_text.lower())
            if m_pa:
                pa_cand = float(m_pa.group(1).replace(" ", ""))
                if 500 <= pa_cand <= 40000:
                    pa = pa_cand
        auto_carpet = is_yes(gspec(r, "Автоматическое увеличение мощности на ковре"))

        station_raw = gspec(r, "Станция самоочистки", "Док-станция самоочистки", "База самоочистки", "Функция самоочистки", "Станция очистки", "Док-станция")
        station_purpose = gspec(r, "Назначение станции", "Функции станции", "Функции док-станции")
        if not station_purpose and extra_text:
            el = extra_text.lower()
            p_hits: list[str] = []
            if any(kw in el for kw in ("самоочист", "автовыгрузк", "опустош")):
                p_hits.append("опустошение")
            if any(kw in el for kw in ("стирк", "мойк", "промывк")):
                p_hits.append("стирка")
            if "сушк" in el:
                p_hits.append("сушка")
            if "наполнен" in el:
                p_hits.append("наполнение")
            if p_hits:
                station_purpose = ", ".join(p_hits)
        if not station_raw and station_purpose:
            station_raw = "есть"
        station_feats = gspec(r, "Особенности станции")
        if not station_feats and extra_text:
            if "моющего средства" in extra_text.lower() or "водопровод" in extra_text.lower():
                station_feats = extra_text
        clean_water_ml = parse_num(gspec(r, "Объем резервуара с чистой водой"))

        clean_type = gspec(r, "Тип уборки")
        mop_acc = gspec(r, "Вид аксессуара для влажной уборки")
        mod_type = gspec(r, "Тип чистящего модуля")
        water_feed = gspec(r, "Подача воды на салфетку")

        mah = parse_num(gspec(r, "Емкость аккумулятора"))
        run_min = parse_num(gspec(r, "Продолжительность автономной работы", "Время автономной работы", "Время работы, мин", "Время работы"))
        if run_min is None and extra_text:
            m_min = re.search(r"\b(\d{2,3})\s*мин", extra_text.lower())
            if m_min:
                run_min = float(m_min.group(1))
        area_m2 = parse_num(gspec(r, "Площадь уборки на полном заряде элементов питания", "Площадь уборки на полном заряде, м2", "Площадь уборки"))
        resume = is_yes(gspec(r, "Продолжение уборки после дозарядки"))

        sensors = gspec(r, "Типы датчиков и сенсоров", "Датчики", "Сенсоры", "Датчики и сенсоры")
        if not sensors and extra_text:
            sensors = extra_text
        thresh_cm = parse_num(gspec(r, "Высота преодоления порога"))
        _h_raw = gspec(r, "Высота основного устройства", "Высота, см")
        if not _h_raw:
            _sbn_rv = r.get("specs_by_name") or {}
            _h_exact = _sbn_rv.get("Высота")
            if _h_exact:
                _h_raw = str(_h_exact)
        height_cm = parse_num(_h_raw)
        if height_cm and ("мм" in _h_raw.lower() or "mm" in _h_raw.lower() or height_cm > 25):
            height_cm = round(height_cm / 10.0, 1)
        main_brush = gspec(r, "Основная щетка")

        dust_raw = gspec(r, "Объем пылесборника, л", "Объем пылесборника")
        dust_l = parse_num(dust_raw)
        if dust_l and ("мл" in dust_raw.lower() or "ml" in dust_raw.lower() or dust_l > 5):
            dust_l = round(dust_l / 1000.0, 3)
        water_raw = gspec(r, "Объем резервуара для воды / моющего средства", "Объем резервуара для воды, л", "Резервуар для воды, л", "Объем резервуара для воды")
        water_l = parse_num(water_raw)
        if water_l and ("мл" in water_raw.lower() or "ml" in water_raw.lower() or water_l > 5):
            water_l = round(water_l / 1000.0, 3)
        filt = gspec(r, "Фильтр", "Фильтрация")
        noise_db = parse_num(gspec(r, "Уровень шума, дБ", "Уровень шума"))

        app = gspec(r, "Приложение для управления")
        if not app and is_yes(gspec(r, "Управление со смартфона")):
            app = "есть"
        eco = gspec(r, "Экосистема умного дома")
        warranty = gspec(r, "Гарантия продавца", "Гарантия продавца / производителя")

        sc_nav, nav_grp = _score_nav(nav, has_map, save_map, zoning)
        sc_suc = _score_suction(pa, auto_carpet)
        sc_st, has_station = _score_station(station_raw, station_purpose, station_feats, clean_water_ml)
        sc_mop, has_wet, mop_grp = _score_mopping(clean_type, mop_acc, mod_type, water_feed)
        sc_bat = _score_battery(mah, run_min, area_m2, resume)
        sc_sens = _score_sensors_clearance(sensors, thresh_cm, height_cm, main_brush)
        sc_tank = _score_tanks_hepa(dust_l, water_l, filt, noise_db)
        sc_brand = _score_brand_eco(brand, app, eco, warranty)

        if not pa:
            flags.append("missing_suction_pa")
            rec_aud("missing_suction_pa", title, price, "Сила всасывания (Па) не указана")
        if nav_grp == "Не указано":
            flags.append("missing_nav")
            rec_aud("missing_nav", title, price, "Тип навигации не указан")
        if not run_min:
            flags.append("missing_runtime")
            rec_aud("missing_runtime", title, price, "Время автономной работы (мин) не указано")

        if is_poloter:
            seg = "Роботы-полотеры"
            grp = "Полотер"
        elif has_station and ("стирк" in station_purpose.lower() or "мойк" in station_purpose.lower()):
            seg = "База со стиркой мопов"
            grp = "Станция all-in-one"
        elif has_station:
            seg = "База самоочистки пыли"
            grp = "Станция пыли"
        elif nav_grp == "LiDAR":
            seg = "LiDAR без станции"
            grp = "LiDAR"
        else:
            seg = "Базовые (гироскоп / камера)"
            grp = "Базовый"

        tr = compute_trust(brand, rat, rev, flags, TRUSTED_ROBO_BRANDS)
        pa_str = f"{int(pa)} Па" if pa else "—"
        bat_str = f"{int(mah)} мА*ч" if mah else "—"

        sp = [
            ["Навигация", nav or "не указано"],
            ["Всасывание", pa_str if pa_str != "—" else "не указано"],
            ["Станция самоочистки", station_purpose or ("есть" if has_station else station_raw or "нет")],
            ["Влажная уборка", f"{mop_acc or '—'} · {mod_type or '—'}" if has_wet else "нет"],
            ["Аккумулятор / время", f"{bat_str} · {int(run_min)} мин" if (mah and run_min) else (bat_str if mah else "не указано")],
            ["Контейнеры", f"пыль {dust_l:g} л / вода {water_l:g} л" if (dust_l and water_l) else (f"пыль {dust_l:g} л" if dust_l else "не указано")],
            ["Фильтр / щетка", f"{filt or '—'} · {main_brush or '—'}"],
            ["Высота / порог", f"{height_cm:g} см / {thresh_cm:g} см" if (height_cm and thresh_cm) else (f"высота {height_cm:g} см" if height_cm else "не указано")],
            ["Приложение", app or "не указано"],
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
            "subcat": "Робот-полотер" if is_poloter else "Робот-пылесос",
            "main": not is_poloter,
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
            "hl": f"{nav_grp} · {pa_str} · {'станция' if has_station else 'без станции'}",
            "f1": nav_grp,
            "f2": brand,
            "f3": mop_grp,
            "b1": has_station,
            "b2": has_wet,
            "m1": int(pa or 0),
            "m2": int(mah or 0),
            "c1": f"{nav_grp} · {pa_str}",
            "c2": "Станция" if has_station else "Док зарядки",
            "c3": mop_grp,
            "c4": bat_str,
            "sp": sp,
            "s": [sc_nav, sc_suc, sc_st, sc_mop, sc_bat, sc_sens, sc_tank, sc_brand],
            "_mkey": _dns_mkey(brand, r, title, f"{int(has_station)}|{int(pa or 0)}"),
        }
        _attach_op(rec, r, price)
        records.append(rec)

    cfg = {
        "slug": "robot_vacuums",
        "title": "Роботы-пылесосы" if len({str(r.get("store") or "DNS-Shop.kz") for r in raw}) > 1 else "Роботы-пылесосы DNS",
        "icon": "robot_vacuums",
        "all_main_label": "Все роботы-пылесосы",
        "search_placeholder": "Поиск: Roborock, Dreame, Xiaomi, Ecovacs, LiDAR, станция, 10000 Па, стирка мопов...",
        "score_labels": [
            "Навигация и карты (LiDAR)",
            "Сила всасывания (Па)",
            "Станция самоочистки / стирки",
            "Влажная уборка (подъём / мопы)",
            "Батарея (мА*ч / мин / площадь)",
            "Датчики, пороги и щётка",
            "Баки, HEPA и тишина",
            "Бренд и экосистема",
        ],
        "presets": [
            {"id": "all", "label": "Все / Универсальный", "w": [20, 16, 18, 14, 10, 8, 6, 8]},
            {"id": "lidar", "label": "С LiDAR", "w": [26, 16, 16, 12, 10, 6, 6, 8],
             "constraints": {"f1": "LiDAR"}, "constraint_note": "Только модели с LiDAR-навигацией"},
            {"id": "self_empty", "label": "Со станцией самоочистки", "w": [16, 14, 30, 14, 8, 6, 6, 6],
             "constraints": {"b1": True}, "constraint_note": "Только с базой самоочистки / стирки"},
            {"id": "wet", "label": "Влажная уборка", "w": [16, 12, 18, 26, 8, 6, 6, 8],
             "constraints": {"b2": True}, "constraint_note": "Только модели с влажной уборкой"},
            {"id": "pets", "label": "Животные / ковры (≥4000 Па)", "w": [16, 30, 16, 8, 10, 10, 6, 4],
             "constraints": {"min_m1": 4000}, "constraint_note": "Только сила всасывания от 4000 Па"},
        ],
        "segments": [
            {"id": "База со стиркой мопов", "label": "Станция all-in-one"},
            {"id": "База самоочистки пыли", "label": "Станция пыли"},
            {"id": "LiDAR без станции", "label": "LiDAR"},
            {"id": "Базовые (гироскоп / камера)", "label": "Базовый"},
        ],
        "budget_chips": [
            {"val": 80000, "label": "до 80k"},
            {"val": 150000, "label": "до 150k"},
            {"val": 250000, "label": "до 250k"},
            {"val": 400000, "label": "до 400k"},
            {"val": 650000, "label": "до 650k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс робота (0–100)"},
            {"id": "m1", "label": "Всасывание (Па)"},
            {"id": "m2", "label": "Аккумулятор (мА*ч)"},
            {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Навигация",
        "f2_label": "Бренд",
        "f3_label": "Влажная",
        "f3_options": [
            ["ALL", "Любая"],
            ["Станция / подъём", "Станция / подъём"],
            ["Вибро / мопы", "Вибро / мопы"],
            ["Салфетка / базовая", "Салфетка / базовая"],
            ["Только сухая", "Только сухая"],
        ],
        "b1_label": "Станция",
        "b2_label": "Влажная уборка",
        "grp_label": "Класс",
        "diamond_group": "Станция all-in-one",
        "cols": ["Навигация / Тяга", "Станция", "Влажная уборка", "Батарея"],
        "color_map": {
            "Станция all-in-one": "#7c3aed",
            "Станция пыли": "#2563eb",
            "LiDAR": "#10b981",
            "Базовый": "#64748b",
            "Полотер": "#94a3b8",
        },
        "flag_text": {
            "poloter_separated": "Робот-полотер отделён от роботов-пылесосов",
            "missing_suction_pa": "Сила всасывания (Па) не указана",
            "missing_nav": "Тип навигации не указан",
            "missing_runtime": "Продолжительность автономной работы не указана",
        },
        "audit_labels": {
            "out_of_stock_separated": "Нет в наличии / аналоги / без цены (исключено)",
            "poloter_separated": "Роботов-полотеров отделено",
            "missing_suction_pa": "Без указанных Па всасывания",
            "missing_nav": "Без типа навигации",
            "missing_runtime": "Без времени автономной работы",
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
    save_category_outputs("robot_vacuums", cfg, records, audit)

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

COFFEE_TIER1 = {"delonghi", "de'longhi", "de’longhi", "jura", "siemens", "bosch", "nivona", "melitta", "philips", "saeco", "krups", "gaggia", "lelit", "sage", "breville", "moccamaster"}
COFFEE_TIER2 = {"polaris", "redmond", "red solution", "kitfort", "garlyn", "gorenje", "beko", "hisense", "smeg", "braun", "wmf", "nespresso", "dolce gusto", "vitek", "centek", "maunfeld", "caso", "dexp", "hiberg", "xiaomi", "trouver", "moulinex", "bork", "carraro", "ardesto"}
TRUSTED_COFFEE_BRANDS = COFFEE_TIER1 | COFFEE_TIER2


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


def _normalize_subcat(raw_subcat: str, raw_type: str, title: str = "") -> str:
    txt = f"{raw_subcat} {raw_type} {title}".lower()
    if any(k in txt for k in ("гейзерн", "турк", "френч", "джезв", "кемекс", "пуровер")):
        return "Гейзерная / Ручные"
    if "капсул" in txt:
        return "Капсульная"
    if "капель" in txt:
        return "Капельная"
    if "рожк" in txt or "полуавтомат" in txt or "эспрессо" in txt or re.search(r"semi[\s-]*auto", txt):
        return "Рожковая"
    if "автомат" in txt:
        return "Автоматическая"
    return "Прочие"


def _score_pressure(bar: float | None, subcat: str) -> float:
    if subcat == "Капельная":
        # Drip brewers use gravity extraction, not pump bars — neutral baseline
        return 52.0
    if not bar or bar <= 0:
        return 42.0
    # Real 9-bar espresso (EN 9 bar) >= 15 bar >= 19-20 bar (marketing "peak" pressure, not extraction pressure)
    if bar >= 17:
        return 80.0
    if bar >= 11:
        return 88.0
    if bar >= 8.5:
        return 94.0  # Real 9-bar espresso sweet spot
    if bar >= 5:
        return 52.0
    return 30.0  # Low-pressure steam espresso (3.5-4 bar)


def _score_heater_power(power_w: float | None, heater: str, dual_boiler: bool, subcat: str) -> float:
    hl = (heater or "").lower()
    if "термоблок" in hl or "проточн" in hl:
        sc = 56.0
    elif "бойлер" in hl:
        sc = 54.0
    elif "тэн" in hl:
        sc = 40.0
    else:
        sc = 34.0  # unknown heater: strictly below an honest ТЭН (40.0)
    if dual_boiler:
        sc += 18.0
    if power_w and power_w > 0:
        if subcat == "Капельная":
            # Optimal drip wattage is 850-1500W
            if power_w >= 1100:
                sc += 28.0
            elif power_w >= 850:
                sc += 20.0
            elif power_w >= 650:
                sc += 10.0
        else:
            sc += float(np.clip((power_w - 800.0) / (1800.0 - 800.0) * 30.0, 0.0, 30.0))
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_grinder(has_grinder: bool, mat: str, steps: float | None, subcat: str) -> float:
    if subcat == "Капсульная":
        return 35.0
    if not has_grinder:
        return 42.0 if subcat == "Капельная" else 34.0
    sc = 62.0
    ml = (mat or "").lower()
    if "керамик" in ml:
        sc += 18.0
    elif "сталь" in ml or "металл" in ml:
        sc += 14.0
    if steps and steps >= 12:
        sc += 16.0
    elif steps and steps >= 7:
        sc += 12.0
    elif steps and steps >= 3:
        sc += 6.0
    return round(float(np.clip(sc, 20.0, 100.0)), 1)


def _score_milk(capp: str, auto_milk: bool, milk_jug: bool, milk_clean: bool, subcat: str) -> tuple[float, str]:
    if subcat == "Капельная":
        return 38.0, "Нет"
    cl = (capp or "").lower()
    if "автомат" in cl or auto_milk:
        sc = 82.0
        if milk_jug:
            sc += 8.0
        if milk_clean:
            sc += 10.0
        return round(min(100.0, sc), 1), "Автоматический"
    if "ручн" in cl or is_yes(cl):
        return 62.0, "Ручной (паровой)"
    return 24.0, "Нет"


def _score_capacity(water_l: float | None, beans_g: float | None, carafe_ml: float | None, subcat: str) -> float:
    if water_l and water_l > 0:
        w_sc = float(np.clip((water_l - 0.5) / (2.2 - 0.5) * 76.0 + 24.0, 20.0, 100.0))
    else:
        w_sc = 40.0
    if subcat == "Автоматическая" and beans_g and beans_g > 0:
        b_sc = float(np.clip((beans_g - 100.0) / (350.0 - 100.0) * 70.0 + 30.0, 25.0, 100.0))
        return round(0.62 * w_sc + 0.38 * b_sc, 1)
    if subcat == "Капельная" and carafe_ml and carafe_ml > 0:
        c_sc = float(np.clip((carafe_ml - 400.0) / (1500.0 - 400.0) * 75.0 + 25.0, 25.0, 100.0))
        return round(0.55 * w_sc + 0.45 * c_sc, 1)
    return round(w_sc, 1)


def _score_program(temp_adj: bool, strength: bool, vol_adj: bool, timer: bool, pre_inf: bool, warm_plate: bool, display: bool, profiles: bool, app: bool) -> tuple[float, bool]:
    sc = 22.0
    if temp_adj:
        sc += 16.0
    if strength:
        sc += 14.0
    if vol_adj:
        sc += 10.0
    if pre_inf:
        sc += 10.0
    if timer or warm_plate:
        sc += 10.0
    if display:
        sc += 10.0
    if profiles:
        sc += 8.0
    if app:
        sc += 6.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1), bool(temp_adj or strength)


def _score_maintenance(descaling: bool, self_clean: bool, removable: str, anti_drip: bool, auto_off: bool, hardness: bool) -> float:
    sc = 26.0
    if descaling or self_clean:
        sc += 26.0
    rm = (removable or "").lower()
    if "заварочный блок" in rm:
        sc += 20.0
    elif "резервуар" in rm or "лоток" in rm:
        sc += 8.0
    if anti_drip:
        sc += 10.0
    if auto_off:
        sc += 10.0
    if hardness:
        sc += 8.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_brand(brand: str, warranty_raw: str) -> float:
    bl = brand.strip().lower().replace("’", "'")
    if bl in ("jura", "delonghi", "de'longhi", "nivona", "siemens", "melitta", "lelit", "moccamaster", "saeco"):
        sc = 95.0
    elif bl in COFFEE_TIER1:
        sc = 88.0
    elif bl in COFFEE_TIER2:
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
    m = re.sub(r"\.(?:bk|wh|w|b|s|sl|gr|gy|bl|rd|m|r|g|ss)\b", "", model.lower())
    m = re.sub(r"\b(?:черный|чёрный|белый|серый|серебристый|бежевый|красный|синий|коричневый|графитовый|black|white|silver|grey|gray|beige|red|blue|brown|graphite|bk|wh|ss)\b", " ", m)
    m = re.sub(r"[^a-zа-яё0-9]+", "-", m).strip("-")
    return f"{b}|{m}|{extra}|{r.get('store') or 'DNS-Shop.kz'}" if m else None


def analyze_coffee() -> None:
    raw = load_extra_store_raws("coffee")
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

        raw_type = gspec(r, "Тип кофеварки", "Тип")
        raw_sub = str(r.get("subcat") or "")
        t_low = title.lower()
        txt_type = f"{t_low} {raw_sub.lower()} {raw_type.lower()}"
        is_acc = (
            any(k in txt_type for k in ("средств", "очистк", "декальц", "фильтр для", "таблетк", "чистящ", "аксессуар"))
            or raw_type.strip().lower() == "капучинатор"
            or (t_low.startswith("капучинатор") and "кофеварк" not in t_low and "кофемашин" not in t_low)
        )
        subcat = _normalize_subcat(raw_sub, raw_type, title)
        is_main = (not is_acc) and subcat in ("Автоматическая", "Рожковая", "Капсульная", "Капельная")
        if is_acc:
            flags.append("coffee_accessory_separated")
            rec_aud("coffee_accessory_separated", title, price, "Средство очистки / фильтр / отдельный капучинатор отделены")
        elif not is_main:
            flags.append("manual_coffee_separated")
            rec_aud("manual_coffee_separated", title, price, f"Тип «{subcat}» вынесен из основного рейтинга кофемашин")

        bar = parse_num(gspec(r, "Давление помпы", "Давление насоса, бар", "Давление насоса", "Давление, Бар", "Давление"))
        power_w = parse_num(gspec(r, "Мощность", "Потребляемая мощность", "Мощность, Вт"))
        heater = gspec(r, "Тип нагревателя")
        dual_boiler = is_yes(gspec(r, "Раздельные бойлеры"))

        has_grinder = is_yes(gspec(r, "Встроенная кофемолка"))
        grind_mat = gspec(r, "Материал кофемолки", "Материал жерновов")
        grind_steps = parse_num(gspec(r, "Количество степеней помола"))
        grind_adj = is_yes(gspec(r, "Регулировка степени помола"))
        grinder_raw = gspec(r, "Встроенная кофемолка").strip().lower()

        capp = gspec(r, "Капучинатор", "Тип капучинатора")
        auto_milk = is_yes(gspec(r, "Автоподача молока")) or "автомат" in capp.lower()
        milk_jug = is_yes(gspec(r, "Емкость для молока", "Ёмкость для молока"))
        milk_clean = is_yes(gspec(r, "Автоматическая очистка капучинатора"))

        water_raw = gspec(r, "Объем резервуара для воды", "Объём резервуара для воды, л", "Объем резервуара для воды, л", "Объем резервуара для воды, мл", "Объём резервуара для воды, мл")
        water_l = parse_num(water_raw)
        if water_l and ("мл" in water_raw.lower() or "ml" in water_raw.lower() or (20.0 < water_l <= 5000.0)):
            water_l = round(water_l / 1000.0, 3)
        beans_g = parse_num(gspec(r, "Емкость контейнера для зерен", "Объем резервуара для зерен", "Объём отсека для зерен, гр"))
        carafe_ml = parse_num(gspec(r, "Объем резервуара для кофе"))
        coffee_kind = gspec(r, "Используемый кофе", "Тип используемого кофе", "Тип кофе").lower()
        explicit_no_grinder = grinder_raw in ("нет", "no", "false", "0")
        if not has_grinder and subcat != "Капсульная":
            bean_to_cup = (
                bool(grind_mat)
                or bool(grind_steps and grind_steps > 0)
                or grind_adj
                or bool(beans_g and beans_g > 0)
                or (
                    subcat == "Автоматическая"
                    and not explicit_no_grinder
                    and ("зерн" in coffee_kind or "зерн" in txt_type or "автоматическая кофемашина" in txt_type or "кофемашина автоматическая" in txt_type or "автоматическая" in raw_sub.lower())
                )
            )
            if bean_to_cup:
                has_grinder = True

        temp_adj = is_yes(gspec(r, "Регулировка температуры кофе"))
        strength = any(is_yes(gspec(r, k)) for k in ("Регулирование крепости кофе", "Настройка крепости", "Контроль крепости кофе", "Регулировка крепости кофе"))
        vol_adj = any(is_yes(gspec(r, k)) for k in ("Регулировка объема напитка", "Регулировка объема воды", "Регулировка порции напитка"))
        timer = is_yes(gspec(r, "Таймер")) or is_yes(gspec(r, "Отложенный старт"))
        pre_inf = is_yes(gspec(r, "Предварительное смачивание"))
        warm_plate = is_yes(gspec(r, "Плита автоподогрева"))
        display = is_yes(gspec(r, "Дисплей"))
        profiles = is_yes(gspec(r, "Профили"))
        app = is_yes(gspec(r, "Управление со смартфона"))

        descaling = is_yes(gspec(r, "Автоматическая декальцинация")) or is_yes(gspec(r, "Система очистки от накипи"))
        self_clean = is_yes(gspec(r, "Программа самоочистки", "Автоматическая очистка"))
        removable = gspec(r, "Съемные элементы")
        anti_drip = is_yes(gspec(r, "Противокапельная система"))
        auto_off = is_yes(gspec(r, "Автоматическое отключение"))
        hardness = is_yes(gspec(r, "Регулировка жесткости воды"))
        warranty = gspec(r, "Гарантия продавца", "Гарантия продавца / производителя")

        sc_press = _score_pressure(bar, subcat)
        sc_heat = _score_heater_power(power_w, heater, dual_boiler, subcat)
        sc_grind = _score_grinder(has_grinder, grind_mat, grind_steps, subcat)
        sc_milk, capp_grp = _score_milk(capp, auto_milk, milk_jug, milk_clean, subcat)
        sc_cap = _score_capacity(water_l, beans_g, carafe_ml, subcat)
        sc_prog, has_ctrl = _score_program(temp_adj, strength, vol_adj, timer, pre_inf, warm_plate, display, profiles, app)
        sc_maint = _score_maintenance(descaling, self_clean, removable, anti_drip, auto_off, hardness)
        sc_brand = _score_brand(brand, warranty)

        if subcat != "Капельная" and bar is None:
            flags.append("missing_pressure")
            rec_aud("missing_pressure", title, price, "Давление помпы (Бар) не указано")
        if subcat in ("Автоматическая", "Рожковая") and not heater:
            flags.append("missing_heater_type")
            rec_aud("missing_heater_type", title, price, "Тип нагревателя (термоблок / бойлер) не указан")
        if bar is not None and bar <= 4.5 and subcat == "Рожковая":
            flags.append("steam_espresso_low_bar")
            rec_aud("steam_espresso_low_bar", title, price, f"Паровая эспрессо-кофеварка ({bar:g} Бар вместо 9–15 Бар)")

        tr = compute_trust(brand, rat, rev, flags, TRUSTED_COFFEE_BRANDS)
        bar_str = f"{bar:g} Бар" if bar else ("гравит." if subcat == "Капельная" else "—")
        pow_str = f"{int(power_w)} Вт" if power_w else "—"
        wat_str = f"{water_l:g} л" if water_l else "—"

        sp = [
            ["Тип", subcat],
            ["Давление", bar_str if bar_str != "—" else "не указано"],
            ["Мощность / нагрев", f"{pow_str} · {heater or '—'}"],
            ["Кофемолка", f"{grind_mat or 'есть'} ({int(grind_steps)} ст.)" if (has_grinder and grind_steps) else ("есть" if has_grinder else "нет")],
            ["Капучинатор", capp_grp],
            ["Бак воды", wat_str if wat_str != "—" else "не указано"],
            ["Капсулы / зёрна", gspec(r, "Используемые капсулы") or (f"зёрна {int(beans_g)} г" if beans_g else gspec(r, "Используемый кофе", "Тип используемого кофе", "Тип кофе") or "не указано")],
            ["Очистка / уход", f"декальцинация: {'да' if descaling else 'нет'} · съёмные: {removable or '—'}"],
        ]
        if avail:
            sp.append(["Наличие (DNS)", avail])

        seg_val = "Аксессуары / Химия" if is_acc else subcat
        rec: dict[str, Any] = {
            "id": str(r["id"]),
            "n": title,
            "b": brand,
            "u": str(r.get("url") or ""),
            "p": price,
            "st": store,
            "avail": avail,
            "subcat": seg_val,
            "main": is_main,
            "seg": seg_val,
            "grp": seg_val,
            "tr": tr,
            "susp": False,
            "dup": False,
            "twp": None,
            "fl": flags,
            "rat": round(rat, 1),
            "rev": rev,
            "cv": 1,
            "hl": f"{subcat} · {bar_str} · {pow_str}",
            "f1": subcat,
            "f2": brand,
            "f3": capp_grp,
            "b1": has_grinder,
            "b2": has_ctrl,
            "m1": int(power_w or 0),
            "m2": round(float(water_l), 2) if water_l else 0,
            "c1": f"{bar_str} · {pow_str}",
            "c2": f"Кофемолка: {'да' if has_grinder else 'нет'}",
            "c3": capp_grp,
            "c4": wat_str,
            "sp": sp,
            "s": [sc_press, sc_heat, sc_grind, sc_milk, sc_cap, sc_prog, sc_maint, sc_brand],
            "_mkey": _dns_mkey(brand, r, title, subcat),
        }
        _attach_op(rec, r, price)
        records.append(rec)

    cfg = {
        "slug": "coffee",
        "title": "Кофемашины и кофеварки" if len({str(r.get("store") or "DNS-Shop.kz") for r in raw}) > 1 else "Кофемашины и кофеварки DNS",
        "icon": "coffee",
        "all_main_label": "Все кофемашины",
        "search_placeholder": "Поиск: DeLonghi, Jura, Philips, Nivona, автоматическая, рожковая, капельная, капсульная, 15 бар...",
        "score_labels": [
            "Давление помпы (Бар)",
            "Нагреватель и мощность (Вт)",
            "Встроенная кофемолка и помол",
            "Молочная система (капучинатор)",
            "Объём бака, зёрен / кофейника",
            "Программы, температура и крепость",
            "Очистка, декальцинация и уход",
            "Надёжность бренда",
        ],
        "presets": [
            {"id": "all", "label": "Все / Универсальный", "w": [14, 14, 16, 14, 10, 12, 12, 8]},
            {"id": "auto", "label": "Автоматическая", "w": [12, 12, 20, 18, 10, 10, 12, 6],
             "constraints": {"f1": "Автоматическая"}, "constraint_note": "Только автоматические зерновые кофемашины"},
            {"id": "espresso", "label": "Рожковая", "w": [22, 18, 10, 14, 10, 10, 8, 8],
             "constraints": {"f1": "Рожковая"}, "constraint_note": "Только рожковые кофеварки"},
            {"id": "drip", "label": "Капельная", "w": [4, 22, 10, 4, 20, 18, 14, 8],
             "constraints": {"f1": "Капельная"}, "constraint_note": "Только капельные кофеварки"},
            {"id": "capsule", "label": "Капсульная", "w": [22, 18, 4, 12, 14, 10, 12, 8],
             "constraints": {"f1": "Капсульная"}, "constraint_note": "Только капсульные кофемашины"},
        ],
        "segments": [
            {"id": "Автоматическая", "label": "Автоматическая"},
            {"id": "Рожковая", "label": "Рожковая"},
            {"id": "Капельная", "label": "Капельная"},
            {"id": "Капсульная", "label": "Капсульная"},
        ],
        "budget_chips": [
            {"val": 25000, "label": "до 25k"},
            {"val": 60000, "label": "до 60k"},
            {"val": 150000, "label": "до 150k"},
            {"val": 300000, "label": "до 300k"},
            {"val": 600000, "label": "до 600k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс кофемашины (0–100)"},
            {"id": "m1", "label": "Мощность (Вт)"},
            {"id": "m2", "label": "Бак воды (л)"},
            {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Тип",
        "f2_label": "Бренд",
        "f3_label": "Капучинатор",
        "f3_options": [
            ["ALL", "Любой"],
            ["Автоматический", "Автоматический"],
            ["Ручной (паровой)", "Ручной (паровой)"],
            ["Нет", "Нет"],
        ],
        "b1_label": "Кофемолка",
        "b2_label": "Настройка вкуса",
        "grp_label": "Тип",
        "diamond_group": "Автоматическая",
        "cols": ["Давление / Мощность", "Кофемолка", "Капучинатор", "Бак воды"],
        "color_map": {
            "Автоматическая": "#7c3aed",
            "Рожковая": "#d97706",
            "Капельная": "#2563eb",
            "Капсульная": "#10b981",
        },
        "flag_text": {
            "missing_pressure": "Давление помпы (Бар) не указано в карточке",
            "missing_heater_type": "Тип нагревателя (термоблок/бойлер) не указан",
            "steam_espresso_low_bar": "Паровая рожковая кофеварка низкого давления (3.5–4.5 Бар вместо 9–15 Бар)",
            "coffee_accessory_separated": "Средство очистки / фильтр / отдельный капучинатор вынесены отдельно",
            "manual_coffee_separated": "Гейзерная / турка / френч-пресс или неопределённый тип вынесены отдельно",
        },
        "audit_labels": {
            "out_of_stock_separated": "Нет в наличии / аналоги / без цены (исключено)",
            "coffee_accessory_separated": "Аксессуаров / химии / капучинаторов отделено",
            "manual_coffee_separated": "Гейзерных / ручных / прочих отделено",
            "missing_pressure": "Без указанного давления помпы",
            "missing_heater_type": "Без типа нагревателя",
            "steam_espresso_low_bar": "Паровые рожковые (≤4.5 Бар)",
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
    save_category_outputs("coffee", cfg, records, audit)

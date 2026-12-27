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

KETTLE_TIER1 = {"bosch", "braun", "philips", "tefal", "delonghi", "de'longhi", "kitchenaid", "smeg", "wmf", "zwilling", "russell hobbs"}
KETTLE_TIER2 = {"xiaomi", "redmond", "red solution", "polaris", "kitfort", "gorenje", "garlyn", "midea", "ardesto", "bork", "caso", "sencor", "hyundai", "maunfeld", "vitek", "scarlett", "maxwell", "bbk", "dexp", "centek", "starwind", "normann", "lumme", "moulinex"}
TRUSTED_KETTLE_BRANDS = KETTLE_TIER1 | KETTLE_TIER2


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


def _score_material(body_raw: str, flask_raw: str, seamless: bool) -> tuple[float, str]:
    bl = (body_raw or "").replace("\\", " ").lower()
    fl = (flask_raw or "").replace("\\", " ").lower()
    # Evaluate flask (water-contact material) first!
    if "керамик" in fl:
        sc = 92.0
        m_grp = "Керамика"
    elif "нержавеющ" in fl:
        sc = 92.0 if seamless else 84.0
        if "нержавеющ" in bl and "пластик" not in bl:
            sc += 6.0
        m_grp = "Нерж. сталь"
    elif "боросиликат" in fl or "стекл" in fl:
        sc = 88.0 if "боросиликат" in fl else 80.0
        m_grp = "Стекло"
    elif "пластик" in fl:
        if "металл" in bl or "нержавеющ" in bl:
            sc = 46.0
            m_grp = "Сталь / пластик"
        else:
            sc = 30.0
            m_grp = "Пластик"
    else:
        if "нержавеющ" in bl and "пластик" not in bl:
            sc = 82.0
            m_grp = "Нерж. сталь"
        elif "стекл" in bl:
            sc = 78.0
            m_grp = "Стекло"
        elif "металл" in bl:
            sc = 54.0
            m_grp = "Сталь / пластик"
        else:
            sc = 40.0
            m_grp = "Пластик"
    return round(float(np.clip(sc, 20.0, 100.0)), 1), m_grp


def _score_power_volume(power_w: float | None, vol_l: float | None) -> float:
    if not power_w or power_w <= 0:
        return 18.0  # unknown power: strictly below honest weak kettles (<30.0)
    p_sc = float(np.clip((power_w - 800.0) / (2400.0 - 800.0) * 65.0 + 20.0, 20.0, 85.0))
    if vol_l and vol_l > 0:
        w_per_l = power_w / vol_l
        # Ideal fast boil >= 1300 W/L
        eff_sc = float(np.clip((w_per_l - 700.0) / (1500.0 - 700.0) * 15.0, 0.0, 15.0))
    else:
        eff_sc = 7.0
    return round(float(np.clip(p_sc + eff_sc, 18.0, 100.0)), 1)


def _score_temp_control(thermo: bool, smooth: bool, modes: float | None, keep_warm: bool, keep_min: float | None, display: bool, elec_base: bool) -> tuple[float, bool]:
    has_tc = bool(thermo or smooth or ((modes or 0) >= 2))
    sc = 22.0
    if has_tc:
        sc += 28.0
    if smooth:
        sc += 14.0
    elif modes and modes >= 5:
        sc += 10.0
    elif modes and modes >= 3:
        sc += 6.0
    if keep_warm:
        sc += 16.0
        if keep_min and keep_min >= 60:
            sc += 6.0
    if display:
        sc += 8.0
    if elec_base:
        sc += 6.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1), has_tc


def _score_safety(ctrl: str, auto_off: bool, prot: str, hidden_heater: bool) -> tuple[float, str]:
    cl = (ctrl or "").upper().strip()
    if "STRIX" in cl or "OTTER" in cl:
        sc = 62.0
        c_grp = "STRIX / Otter"
    elif cl and cl not in ("НЕТ", "NONE"):
        sc = 40.0
        c_grp = "Прочие"
    else:
        sc = 24.0
        c_grp = "Не указан / нет"
    if auto_off:
        sc += 12.0
    pl = (prot or "").lower()
    if "отсутствии воды" in pl:
        sc += 12.0
    if "перегрев" in pl:
        sc += 6.0
    if hidden_heater:
        sc += 8.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1), c_grp


def _score_insulation(walls: int | None, seamless: bool, flask_raw: str) -> tuple[float, bool]:
    w = walls or 1
    is_dw = w >= 2
    if w >= 3:
        sc = 100.0
    elif w == 2:
        sc = 88.0 + (6.0 if seamless else 0.0)
    else:
        sc = 34.0 + (12.0 if "керамик" in (flask_raw or "").lower() else 0.0)
    return round(float(np.clip(sc, 20.0, 100.0)), 1), is_dw


def _score_ergo(lid: str, has_filter: bool, filt_mat: str, swivel: bool, cord_box: bool, scale: bool) -> float:
    sc = 26.0
    ll = (lid or "").lower()
    if "полностью съем" in ll or "без открытия" in ll:
        sc += 18.0
    elif "откидная" in ll:
        sc += 10.0
    if has_filter:
        sc += 12.0
        if "нержавеющ" in (filt_mat or "").lower():
            sc += 8.0
    if swivel:
        sc += 14.0
    if cord_box:
        sc += 10.0
    if scale:
        sc += 12.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_features(smart: bool, delay: bool, light: bool, beep: str, long_boil: bool, infuser: bool) -> float:
    sc = 30.0
    if smart:
        sc += 28.0
    if delay:
        sc += 14.0
    if light:
        sc += 8.0
    if beep and beep.lower() not in ("нет", "none"):
        sc += 8.0
    if long_boil:
        sc += 6.0
    if infuser:
        sc += 6.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_brand(brand: str, warranty_raw: str) -> float:
    bl = brand.strip().lower().replace("’", "'")
    if bl in ("bosch", "braun", "kitchenaid", "smeg", "wmf", "zwilling", "delonghi", "de'longhi"):
        sc = 94.0
    elif bl in KETTLE_TIER1:
        sc = 88.0
    elif bl in KETTLE_TIER2:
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
    m = re.sub(r"\b(?:черный|чёрный|белый|серый|серебристый|бежевый|красный|синий|голубой|розовый|зеленый|зелёный|коричневый|графитовый|золотистый|black|white|silver|grey|gray|beige|red|blue|pink|green|brown|graphite|gold|ivory)\b", " ", model.lower())
    m = re.sub(r"[^a-zа-яё0-9]+", "-", m).strip("-")
    return f"{b}|{m}|{extra}|{r.get('store') or 'DNS-Shop.kz'}" if m else None


def analyze_kettles() -> None:
    raw = load_extra_store_raws("kettles")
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
        is_set = "чайный набор" in raw_type or "набор чайный" in raw_type or "чайный набор" in title.lower()
        if is_set:
            flags.append("tea_set_separated")
            rec_aud("tea_set_separated", title, price, "Чайный набор вынесен из основного рейтинга электрочайников")

        body_raw = gspec(r, "Материал корпуса", "Материал")
        flask_raw = gspec(r, "Материал колбы")
        seamless = is_yes(gspec(r, "Цельнометаллическая колба"))
        power_w = parse_num(gspec(r, "Мощность", "Мощность, Вт"))
        vol_key_hit = ""
        vol_raw = ""
        _sbn_low = {str(k or "").lower().replace("ё", "е").strip(): (k, str(v or "").strip()) for k, v in (r.get("specs_by_name") or {}).items()}
        for _vk in ("объем", "объем, л", "объем, мл", "объём, л", "объём, мл"):
            _vkn = _vk.replace("ё", "е")
            if _vkn in _sbn_low and _sbn_low[_vkn][1]:
                vol_key_hit, vol_raw = _sbn_low[_vkn]
                break
        if not vol_raw:
            vol_raw = gspec(r, "Объем", "Объём, л", "Объем, л", "Объём, мл", "Объем, мл")
        vol_l = parse_num(vol_raw)
        if vol_l and (
            (20.0 < vol_l <= 5000.0)
            or (("мл" in vol_key_hit.lower() or "ml" in vol_key_hit.lower() or "мл" in vol_raw.lower() or "ml" in vol_raw.lower()) and vol_l > 5.0)
        ):
            vol_l = round(vol_l / 1000.0, 3)

        thermo_raw = gspec(r, "Терморегулятор", "Установка температуры воды", "Установка температуры")
        thermo = is_yes(thermo_raw) or bool(re.search(r"\d+\s*[-–]\s*\d+", thermo_raw))
        smooth = is_yes(gspec(r, "Плавная регулировка температуры"))
        modes = parse_num(gspec(r, "Количество температурных режимов"))
        keep_warm = is_yes(gspec(r, "Поддержание температуры"))
        keep_min = parse_num(gspec(r, "Максимальное время поддержки температуры", "Время поддержки температуры"))
        display = is_yes(gspec(r, "Дисплей"))
        elec_base = is_yes(gspec(r, "Подставка с электронным управлением"))

        extra_k = " | ".join(filter(None, [title, gspec(r, "Дополнительно"), gspec(r, "Особенности"), gspec(r, "Функции и особенности")]))
        ctrl = gspec(r, "Тип контроллера", "Контактная группа")
        if not ctrl and extra_k:
            m_strix = re.search(r"\b(strix|otter)\b", extra_k, re.I)
            if m_strix:
                ctrl = m_strix.group(1).upper()
        auto_off = is_yes(gspec(r, "Автоматическое отключение")) or ("отключение при закипании" in extra_k.lower())
        prot = " ".join(filter(None, [
            gspec(r, "Защита", "Безопасность"),
            ("отсутствии воды" if is_yes(gspec(r, "Защита от включения без воды")) else ""),
            ("перегрев" if is_yes(gspec(r, "Защита от перегрева")) else ""),
            extra_k if ("перегрев" in extra_k.lower() or "без воды" in extra_k.lower()) else "",
        ]))
        hidden_heater = ("скрыт" in gspec(r, "Тип нагревательного элемента").lower()) or ("закрыт" in gspec(r, "Тип нагревательного элемента").lower())
        walls_val = parse_num(gspec(r, "Количество стенок"))
        walls = int(round(walls_val)) if walls_val else None
        if walls is None and re.search(r"двойн\w*\s+стенк|double[\s-]*wall", extra_k.lower()):
            walls = 2

        lid = gspec(r, "Особенности крышки") or ("полностью съемная" if is_yes(gspec(r, "Съемная крышка")) else "")
        has_filter = is_yes(gspec(r, "Фильтр в носике", "Фильтр от накипи", "Фильтр"))
        filt_mat = gspec(r, "Материал фильтра")
        swivel = is_yes(gspec(r, "Вращение на подставке", "Вращение на подставке 360°")) or ("360" in extra_k)
        cord_box = is_yes(gspec(r, "Отсек для хранения шнура", "Отсек для сетевого шнура", "Отсек для шнура")) or ("хранения шнура" in extra_k.lower() or "хранения электрошнура" in extra_k.lower())
        scale = is_yes(gspec(r, "Мерная шкала уровня воды", "Индикатор уровня воды", "Индикация уровня воды"))

        smart = is_yes(gspec(r, "Управление со смартфона"))
        delay = is_yes(gspec(r, "Отложенный старт"))
        light = is_yes(gspec(r, "Внутренняя подсветка", "Подсветка"))
        beep = gspec(r, "Звуковой сигнал")
        long_boil = is_yes(gspec(r, "Длительное кипячение"))
        infuser = is_yes(gspec(r, "Внутренний заварник"))
        warranty = gspec(r, "Гарантия продавца", "Гарантия продавца / производителя")

        sc_mat, mat_grp = _score_material(body_raw, flask_raw, seamless)
        sc_pow = _score_power_volume(power_w, vol_l)
        sc_tc, has_tc = _score_temp_control(thermo, smooth, modes, keep_warm, keep_min, display, elec_base)
        sc_safe, ctrl_grp = _score_safety(ctrl, auto_off, prot, hidden_heater)
        sc_ins, is_dw = _score_insulation(walls, seamless, flask_raw)
        sc_ergo = _score_ergo(lid, has_filter, filt_mat, swivel, cord_box, scale)
        sc_feat = _score_features(smart, delay, light, beep, long_boil, infuser)
        sc_brand = _score_brand(brand, warranty)

        if not power_w or power_w <= 0:
            flags.append("missing_power")
            rec_aud("missing_power", title, price, "Мощность (Вт) не указана")
        if not ctrl:
            flags.append("missing_controller")
            rec_aud("missing_controller", title, price, "Модель термоконтроллера не указана")
        if mat_grp == "Пластик":
            flags.append("plastic_flask_note")
            rec_aud("plastic_flask_note", title, price, "Пластиковая колба (контакт горячей воды с пластиком)")
        if walls is None:
            flags.append("missing_walls")
            rec_aud("missing_walls", title, price, "Количество стенок не указано")

        if is_set:
            seg = "Чайные наборы"
            grp = "Чайный набор"
        elif is_dw and has_tc:
            seg = "Двойные стенки + терморегулятор"
            grp = "Премиум (термо + 2 ст.)"
        elif has_tc:
            seg = "С терморегулятором"
            grp = "Терморегулятор"
        elif is_dw:
            seg = "Двойные стенки (термос)"
            grp = "Двойные стенки"
        elif mat_grp in ("Нерж. сталь", "Стекло", "Керамика"):
            seg = "Сталь / стекло (база)"
            grp = "Сталь / стекло"
        else:
            seg = "Пластиковые / базовые"
            grp = "Пластик / база"

        tr = compute_trust(brand, rat, rev, flags, TRUSTED_KETTLE_BRANDS)
        vol_str = f"{vol_l:g} л" if vol_l else "—"
        pow_str = f"{int(power_w)} Вт" if power_w else "—"

        sp = [
            ["Материал колбы / корпуса", f"{flask_raw or '—'} / {body_raw.replace(chr(92), ', ') if body_raw else '—'}"],
            ["Мощность / объём", f"{pow_str} · {vol_str}"],
            ["Терморегулятор", f"{int(modes)} реж." if (has_tc and modes and modes >= 2) else ("есть" if has_tc else "нет")],
            ["Поддержание тепла", f"{int(keep_min)} мин" if (keep_warm and keep_min) else ("есть" if keep_warm else "нет")],
            ["Стенки / цельная колба", f"{walls or '—'} шт · {'цельная' if seamless else 'обычная'}"],
            ["Контроллер", ctrl or "не указано"],
            ["Фильтр / крышка", f"{filt_mat or ('есть' if has_filter else 'нет')} · {lid[:40] if lid else '—'}"],
            ["Умные функции", "Wi-Fi / приложение" if smart else ("подсветка / сигнал" if (light or beep not in ("", "нет")) else "база")],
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
            "subcat": "Чайный набор" if is_set else ("Для кофе" if "кофе" in raw_type else "Электрочайник"),
            "main": not is_set,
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
            "hl": f"{mat_grp} · {vol_str} · {pow_str}",
            "f1": mat_grp,
            "f2": brand,
            "f3": ctrl_grp,
            "b1": has_tc,
            "b2": is_dw,
            "m1": round(float(vol_l), 2) if vol_l else 0,
            "m2": int(power_w or 0),
            "c1": f"{mat_grp} · {'2 ст.' if is_dw else '1 ст.'}",
            "c2": f"{pow_str} · {vol_str}",
            "c3": "Терморегулятор" if has_tc else "Обычный 100°C",
            "c4": ctrl_grp,
            "sp": sp,
            "s": [sc_mat, sc_pow, sc_tc, sc_safe, sc_ins, sc_ergo, sc_feat, sc_brand],
            "_mkey": _dns_mkey(brand, r, title, f"{vol_l or 0}|{int(power_w or 0)}"),
        }
        _attach_op(rec, r, price)
        records.append(rec)

    cfg = {
        "slug": "kettles",
        "title": "Электрочайники" if len({str(r.get("store") or "DNS-Shop.kz") for r in raw}) > 1 else "Электрочайники DNS",
        "icon": "kettles",
        "all_main_label": "Все чайники",
        "search_placeholder": "Поиск: Bosch, Braun, Xiaomi, STRIX, стекло, нерж. сталь, двойные стенки, терморегулятор...",
        "score_labels": [
            "Материал колбы (сталь / стекло)",
            "Мощность (Вт) и скорость на литр",
            "Терморегулятор и подогрев",
            "Безопасность (STRIX / защита)",
            "Двойные стенки и теплоизоляция",
            "Эргономика (крышка / фильтр / база)",
            "Смарт-функции и подсветка",
            "Надёжность бренда",
        ],
        "presets": [
            {"id": "all", "label": "Все / Универсальный", "w": [22, 14, 16, 16, 12, 8, 4, 8]},
            {"id": "steel_glass", "label": "Сталь / стекло / керамика", "w": [28, 12, 14, 16, 12, 8, 4, 6],
             "constraints": {"f1_in": ["Нерж. сталь", "Стекло", "Керамика"]}, "constraint_note": "Только без пластиковой колбы"},
            {"id": "temp_control", "label": "Регулировка температуры", "w": [16, 10, 32, 14, 10, 6, 6, 6],
             "constraints": {"b1": True}, "constraint_note": "Только модели с выбором температуры"},
            {"id": "double_wall", "label": "Двойные стенки", "w": [20, 12, 14, 14, 24, 6, 4, 6],
             "constraints": {"b2": True}, "constraint_note": "Только корпус с двойными/тройными стенками"},
            {"id": "large", "label": "Большой объём (≥1.7 л)", "w": [22, 18, 14, 16, 10, 10, 4, 6],
             "constraints": {"min_m1": 1.7}, "constraint_note": "Только объём от 1.7 л"},
        ],
        "segments": [
            {"id": "Двойные стенки + терморегулятор", "label": "Премиум (термо + 2 ст.)"},
            {"id": "С терморегулятором", "label": "Терморегулятор"},
            {"id": "Двойные стенки (термос)", "label": "Двойные стенки"},
            {"id": "Сталь / стекло (база)", "label": "Сталь / стекло"},
            {"id": "Пластиковые / базовые", "label": "Пластик / база"},
        ],
        "budget_chips": [
            {"val": 10000, "label": "до 10k"},
            {"val": 18000, "label": "до 18k"},
            {"val": 30000, "label": "до 30k"},
            {"val": 50000, "label": "до 50k"},
            {"val": 90000, "label": "до 90k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс чайника (0–100)"},
            {"id": "m1", "label": "Объём (л)"},
            {"id": "m2", "label": "Мощность (Вт)"},
            {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Колба",
        "f2_label": "Бренд",
        "f3_label": "Контроллер",
        "f3_options": [
            ["ALL", "Любой"],
            ["STRIX / Otter", "STRIX / Otter"],
            ["Прочие", "Прочие"],
            ["Не указан / нет", "Не указан / нет"],
        ],
        "b1_label": "Терморегулятор",
        "b2_label": "Двойные стенки",
        "grp_label": "Класс",
        "diamond_group": "Премиум (термо + 2 ст.)",
        "cols": ["Колба / Стенки", "Мощность / Объём", "Температура", "Контроллер"],
        "color_map": {
            "Премиум (термо + 2 ст.)": "#7c3aed",
            "Терморегулятор": "#2563eb",
            "Двойные стенки": "#10b981",
            "Сталь / стекло": "#d97706",
            "Пластик / база": "#64748b",
            "Чайный набор": "#94a3b8",
        },
        "flag_text": {
            "tea_set_separated": "Чайный набор вынесен из основного рейтинга электрочайников",
            "missing_controller": "Тип контактной группы / термоконтроллера не указан",
            "missing_power": "Мощность чайника (Вт) не указана",
            "plastic_flask_note": "Внутренняя колба из пластика",
            "missing_walls": "Количество стенок корпуса не указано",
        },
        "audit_labels": {
            "out_of_stock_separated": "Нет в наличии / аналоги / без цены (исключено)",
            "tea_set_separated": "Чайных наборов отделено",
            "missing_controller": "Без указанного контроллера",
            "missing_power": "Без указанной мощности (Вт)",
            "plastic_flask_note": "Пластиковая колба",
            "missing_walls": "Без числа стенок",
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
    save_category_outputs("kettles", cfg, records, audit)

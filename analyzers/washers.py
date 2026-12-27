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

WASHER_TIER1 = {"lg", "bosch", "samsung", "miele", "siemens", "aeg", "electrolux", "asko"}
WASHER_TIER2 = {"haier", "gorenje", "beko", "hisense", "indesit", "whirlpool", "candy", "atlant", "атлант", "hotpoint", "hotpoint-ariston", "weissgauff", "midea", "dexp", "hiberg", "schaub lorenz", "maunfeld", "toshiba", "hyundai", "leran"}
TRUSTED_WASHER_BRANDS = WASHER_TIER1 | WASHER_TIER2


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


def _score_motor_energy(is_inverter: bool, direct_drive: bool, eclass: str) -> float:
    ec = (eclass or "").upper().strip()
    m_minus = re.search(r"A\+{0,3}\s*[-–]\s*(\d+)\s*%", ec)
    if ec.startswith("A+++") or m_minus:
        sc = 58.0
    elif ec.startswith("A++"):
        sc = 54.0
    elif ec.startswith("A+"):
        sc = 52.0
    elif ec == "A" or ec.startswith("A "):
        # EU-2021 class A is stricter than legacy A+++ — do not penalize it
        sc = 56.0
    elif ec == "B":
        sc = 46.0
    elif ec == "C":
        sc = 38.0
    elif ec == "D":
        sc = 32.0
    elif ec in ("E", "F", "G"):
        sc = 26.0
    else:
        sc = 22.0
    if is_inverter:
        sc += 28.0
    if direct_drive:
        sc += 14.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_load_depth(load_kg: float | None, depth_cm: float | None, drum_l: float | None) -> tuple[float, str]:
    if not load_kg or load_kg <= 0:
        l_sc = 35.0
    else:
        l_sc = float(np.clip((load_kg - 4.0) / (11.0 - 4.0) * 78.0 + 18.0, 18.0, 96.0))
    if depth_cm and depth_cm > 0:
        if depth_cm <= 47:
            d_grp = "Узкая (≤47 см)"
            l_sc += 6.0 if (load_kg or 0) >= 6 else 2.0
        elif depth_cm <= 56:
            d_grp = "Стандарт (48–56 см)"
        else:
            d_grp = "Глубокая (>56 см)"
    else:
        d_grp = "Не указано"
    if drum_l and drum_l >= 55:
        l_sc += 4.0
    return round(float(np.clip(l_sc, 15.0, 100.0)), 1), d_grp


def _score_spin(rpm: int | None, spin_cls: str) -> float:
    if not rpm or rpm <= 0:
        sc = 36.0
    elif rpm >= 1600:
        sc = 92.0
    elif rpm >= 1400:
        sc = 84.0
    elif rpm >= 1200:
        sc = 68.0
    elif rpm >= 1000:
        sc = 50.0
    else:
        sc = 30.0
    sc_u = (spin_cls or "").upper().strip()
    if sc_u == "A":
        sc += 8.0
    elif sc_u == "B":
        sc += 4.0
    elif sc_u in ("D", "E"):
        sc -= 6.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_noise(wash_db: float | None, spin_db: float | None) -> float:
    parts = []
    if wash_db and wash_db > 0:
        parts.append(float(np.clip(100.0 - (wash_db - 48.0) * 4.5, 15.0, 100.0)))
    if spin_db and spin_db > 0:
        parts.append(float(np.clip(100.0 - (spin_db - 68.0) * 4.8, 15.0, 100.0)))
    if not parts:
        return 20.0  # unknown noise: strictly below honest noisy washers
    return round(sum(parts) / len(parts), 1)


def _score_steam_programs(feats: str, progs: str, prog_cnt: int | None, auto_weigh: bool) -> tuple[float, bool]:
    fl = (feats or "").lower()
    pl = (progs or "").lower()
    has_steam = "пар" in fl or "пар" in pl
    sc = 28.0
    if has_steam:
        sc += 28.0
    if "автодозиров" in fl:
        sc += 16.0
    if "дозагруз" in fl:
        sc += 10.0
    if "самодиагности" in fl:
        sc += 6.0
    if auto_weigh:
        sc += 6.0
    if "гипоаллерген" in pl or "аллерги" in pl:
        sc += 6.0
    if prog_cnt and prog_cnt >= 14:
        sc += 4.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1), has_steam


def _score_protection(leak: str, foam: bool, balance: bool, child: bool, volt: bool, overheat: bool, scale_prot: bool) -> float:
    ll = (leak or "").lower()
    if "полная" in ll:
        sc = 56.0
    elif "частич" in ll:
        sc = 36.0
    else:
        sc = 18.0
    if foam:
        sc += 10.0
    if balance:
        sc += 10.0
    if child:
        sc += 6.0
    if volt:
        sc += 8.0
    if overheat:
        sc += 5.0
    if scale_prot:
        sc += 5.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_drying_smart(is_combo: bool, heat_pump: bool, smart: bool, delay: bool, drum_light: bool, split_tank: bool) -> float:
    sc = 36.0
    if is_combo:
        sc += 28.0
        if heat_pump:
            sc += 12.0
    if smart:
        sc += 14.0
    if delay:
        sc += 4.0
    if drum_light:
        sc += 4.0
    if split_tank:
        sc += 8.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_brand(brand: str, split_tank: bool, warranty_raw: str) -> float:
    bl = brand.strip().lower()
    if bl in ("miele", "asko", "bosch", "siemens", "lg", "aeg"):
        sc = 92.0
    elif bl in WASHER_TIER1:
        sc = 86.0
    elif bl in ("haier", "samsung", "gorenje", "electrolux", "hisense", "beko", "atlant", "атлант"):
        sc = 76.0
    elif bl in WASHER_TIER2:
        sc = 66.0
    elif not bl or bl == "без бренда":
        sc = 40.0
    else:
        sc = 52.0
    wm = parse_num(warranty_raw)
    if wm and wm >= 36:
        sc += 4.0
    elif wm and wm >= 24:
        sc += 2.0
    return round(float(np.clip(sc, 25.0, 100.0)), 1)


def _dns_mkey(brand: str, r: dict[str, Any], title: str, extra: str) -> str | None:
    b = re.sub(r"[^a-zа-яё0-9]", "", brand.lower())
    if not b or brand.lower() == "без бренда":
        return None
    model = gspec(r, "Модель") or title
    m = re.sub(r"\b(?:черный|чёрный|белый|серый|серебристый|синий|золотистый|графитовый|black|white|silver|grey|gray|blue|gold|graphite)\b", " ", model.lower())
    m = re.sub(r"[^a-zа-яё0-9]+", "-", m).strip("-")
    return f"{b}|{m}|{extra}|{r.get('store') or 'DNS-Shop.kz'}" if m else None


def analyze_washers() -> None:
    raw = load_extra_store_raws("washers")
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

        raw_type = gspec(r, "Тип стиральной машины", "Тип")
        motor_raw = gspec(r, "Тип мотора").lower()
        t_low = title.lower()
        rt_low = raw_type.lower()
        load_type = gspec(r, "Тип загрузки")

        is_bundle = t_low.startswith("комплект ") or ("комплект" in t_low and ("+" in t_low or "сушил" in t_low or "stacking" in t_low))
        is_dryer_only = (
            ("сушильн" in t_low or "сушильн" in rt_low)
            and "стиральн" not in t_low
            and "стирально" not in t_low
            and "стирально" not in rt_low
            and "стирка" not in rt_low
        )
        is_semi_auto = (
            any(k in rt_low for k in ("полуавтомат", "активатор"))
            or any(k in t_low for k in ("полуавтомат", "активатор", "мини стиральная", "мини-стиральная", "портативн", "складн", "центрифуг"))
            or bool(re.search(r"\bмини\b", t_low))
        )
        is_main = not (is_bundle or is_dryer_only or is_semi_auto)

        if is_semi_auto or is_dryer_only or is_bundle:
            is_combo = False
        else:
            is_combo = (
                ("сушильн" in rt_low and "стира" in rt_low)
                or "с сушкой" in rt_low
                or "с сушкой" in t_low
                or "стирально-сушильн" in t_low
                or is_yes(gspec(r, "Сушка", "Функция сушки"))
            )
        if is_bundle:
            subcat = "Комплект"
            flags.append("washer_bundle_separated")
            rec_aud("washer_bundle_separated", title, price, "Комплект вынесен из основного рейтинга стиральных машин")
        elif is_dryer_only:
            subcat = "Сушильная машина"
            flags.append("dryer_only_separated")
            rec_aud("dryer_only_separated", title, price, "Отдельная сушильная машина вынесена из рейтинга стиральных")
        elif is_semi_auto:
            subcat = "Полуавтомат"
            flags.append("semi_auto_separated")
            rec_aud("semi_auto_separated", title, price, "Полуавтомат / активаторная / мини вынесена из рейтинга автоматов")
        else:
            subcat = "С сушкой" if is_combo else ("Вертикальная" if "вертикал" in load_type.lower() else "Фронтальная")

        is_inverter = is_yes(gspec(r, "Инверторный двигатель")) or ("инверт" in motor_raw)
        direct_drive = is_yes(gspec(r, "Прямой привод")) or ("прям" in motor_raw)
        eclass = gspec(r, "Класс энергоэффективности", "Класс энергопотребления")
        load_kg = parse_num(gspec(r, "Загрузка белья для стирки и отжима", "Максимальная загрузка белья (стирка)", "Максимальная загрузка белья, кг", "Максимальная загрузка белья", "Максимальная загрузка, кг", "Максимальная загрузка"))
        dry_kg = parse_num(gspec(r, "Загрузка для сушки", "Максимальная загрузка белья при сушке, кг", "Максимальная загрузка белья при сушке", "Максимальная загрузка белья (сушка)"))
        depth_cm = parse_num(gspec(r, "Глубина, см", "Глубина"))
        drum_l = parse_num(gspec(r, "Объем барабана"))
        rpm_val = parse_num(gspec(r, "Максимальная скорость отжима, об./мин", "Максимальная скорость вращения при отжиме, об/мин", "Максимальная скорость отжима", "Максимальная скорость вращения при отжиме", "Макс. скорость отжима"))
        rpm = int(round(rpm_val)) if rpm_val else None
        spin_cls = gspec(r, "Класс отжима", "Класс эффективности отжима")

        wash_db = parse_num(gspec(r, "Уровень шума при стирке, ДБ", "Уровень шума при стирке", "Уровень шума во время стирки, дБ", "Уровень шума во время стирки"))
        spin_db = parse_num(gspec(r, "Уровень шума при отжиме, ДБ", "Уровень шума при отжиме", "Уровень шума во время отжима, дБ", "Уровень шума во время отжима"))
        # Guard mislabeled spin noise in wash_db field (e.g. Toshiba TW-T21BU80UWUZ)
        if wash_db is not None and wash_db > 66:
            if spin_db is None:
                spin_db = wash_db
            wash_db = None
        feats = gspec(r, "Функциональные особенности")
        if is_yes(gspec(r, "Обработка паром", "Функция пара")):
            feats = (feats + " обработка паром").strip()
        progs = gspec(r, "Программы")
        prog_cnt = int(round(parse_num(gspec(r, "Количество программ стирки")) or 0)) or None
        auto_weigh = is_yes(gspec(r, "Автовзвешивание"))

        leak = gspec(r, "Защита от протечек", "Защита от протечек воды", "Тип защиты от протечек", "AquaStop")
        if not leak:
            _safety_txt = f"{gspec(r, 'Безопасность')} {gspec(r, 'Функции и особенности')} {gspec(r, 'Особенности')} {feats}".lower()
            if re.search(r"защит\w*\s+от\s+протеч|aquastop|aquaprotect|aqua\s*stop|полная\s+защита", _safety_txt):
                leak = "полная" if "полн" in _safety_txt else "есть"
        foam = is_yes(gspec(r, "Контроль пенообразования"))
        balance = is_yes(gspec(r, "Автобаланс"))
        child = is_yes(gspec(r, "Блокировка от детей"))
        volt = is_yes(gspec(r, "Защита от скачков напряжения"))
        overheat = is_yes(gspec(r, "Защита от перегрева"))
        scale_prot = is_yes(gspec(r, "Защита от накипи"))

        heat_pump = is_yes(gspec(r, "Тепловой насос"))
        smart = gspec(r, "Управление со смартфона").lower() in ("есть", "да", "wi-fi", "bluetooth")
        delay = is_yes(gspec(r, "Отсрочка запуска"))
        drum_light = is_yes(gspec(r, "Подсветка барабана"))
        split_tank = is_yes(gspec(r, "Разборный бак"))
        warranty = gspec(r, "Гарантия продавца", "Гарантия продавца / производителя")

        sc_motor = _score_motor_energy(is_inverter, direct_drive, eclass)
        sc_load, depth_grp = _score_load_depth(load_kg, depth_cm, drum_l)
        sc_spin = _score_spin(rpm, spin_cls)
        sc_noise = _score_noise(wash_db, spin_db)
        sc_steam, has_steam = _score_steam_programs(feats, progs, prog_cnt, auto_weigh)
        sc_prot = _score_protection(leak, foam, balance, child, volt, overheat, scale_prot)
        sc_smart = _score_drying_smart(is_combo, heat_pump, smart, delay, drum_light, split_tank)
        sc_brand = _score_brand(brand, split_tank, warranty)

        if wash_db is None and spin_db is None:
            flags.append("missing_noise")
            rec_aud("missing_noise", title, price, "Уровень шума стирки и отжима не указан")
        if not leak:
            flags.append("missing_leak_prot")
            rec_aud("missing_leak_prot", title, price, "Статус защиты от протечек не указан")
        if not spin_cls:
            flags.append("missing_spin_class")
            rec_aud("missing_spin_class", title, price, "Класс отжима не указан")

        if is_bundle:
            seg = "Комплекты"
            grp = "Комплект"
        elif is_dryer_only:
            seg = "Сушильные машины"
            grp = "Сушилка"
        elif is_semi_auto:
            seg = "Полуавтоматы / Мини"
            grp = "Полуавтомат"
        elif is_combo:
            seg = "Стирально-сушильные"
            grp = "С сушкой"
        elif is_inverter and direct_drive:
            seg = "Инвертор + прямой привод"
            grp = "Прямой привод"
        elif is_inverter:
            seg = "Инверторные"
            grp = "Инвертор"
        elif depth_grp == "Узкая (≤47 см)":
            seg = "Узкие базовые"
            grp = "Узкая база"
        else:
            seg = "Коллекторные / Базовые"
            grp = "Базовая"

        tr = compute_trust(brand, rat, rev, flags, TRUSTED_WASHER_BRANDS)
        load_str = f"{load_kg:g} кг" if load_kg else "—"
        depth_str = f"{depth_cm:g} см" if depth_cm else "—"
        noise_str = f"{int(wash_db)}/{int(spin_db)} дБ" if (wash_db and spin_db) else (f"{int(spin_db)} дБ" if spin_db else (f"{int(wash_db)} дБ (стирка)" if wash_db else "—"))

        sp = [
            ["Тип / загрузка", f"{subcat} · {load_str}" + (f" (сушка {dry_kg:g} кг)" if (is_combo and dry_kg) else "")],
            ["Двигатель / класс", f"{'Инвертор' if is_inverter else 'Обычный'}" + (" + прямой привод" if direct_drive else "") + f" · {eclass or '—'}"],
            ["Отжим", f"{rpm} об/мин · класс {spin_cls or '—'}" if rpm else "не указано"],
            ["Глубина", depth_str],
            ["Шум (стирка / отжим)", noise_str if noise_str != "—" else "не указано"],
            ["Пар / особенности", feats or ("обработка паром" if has_steam else "база")],
            ["Защита от протечек", leak or "не указано"],
            ["Разборный бак", "есть" if split_tank else "нет / не указано"],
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
            "subcat": subcat,
            "main": is_main,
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
            "hl": f"{load_str} · {rpm or '—'} об/мин · {depth_str}",
            "f1": subcat,
            "f2": brand,
            "f3": depth_grp,
            "b1": is_inverter,
            "b2": has_steam,
            "m1": round(float(load_kg), 1) if load_kg else 0,
            "m2": int(rpm or 0),
            "c1": f"{load_str} · {depth_str}",
            "c2": f"{'Инвертор' if is_inverter else 'Обычный'}" + (" DD" if direct_drive else ""),
            "c3": f"{rpm or '—'} об/мин · {spin_cls or '—'}",
            "c4": f"{noise_str} · {'пар' if has_steam else 'база'}",
            "sp": sp,
            "s": [sc_motor, sc_load, sc_spin, sc_noise, sc_steam, sc_prot, sc_smart, sc_brand],
            "_mkey": _dns_mkey(brand, r, title, f"{load_kg or 0}|{rpm or 0}|{depth_cm or 0}"),
        }
        _attach_op(rec, r, price)
        records.append(rec)

    cfg = {
        "slug": "washers",
        "title": "Стиральные машины" if len({str(r.get("store") or "DNS-Shop.kz") for r in raw}) > 1 else "Стиральные машины DNS",
        "icon": "washers",
        "all_main_label": "Все стиральные",
        "search_placeholder": "Поиск: LG, Bosch, Haier, прямой привод, инвертор, пар, 8 кг, узкая, с сушкой...",
        "score_labels": [
            "Мотор (инвертор / DD) и класс",
            "Загрузка (кг) и глубина",
            "Отжим (об/мин и класс)",
            "Тишина (стирка / отжим дБ)",
            "Пар, гигиена и программы",
            "Защита (AquaStop / пена / дисбаланс)",
            "Сушка, Smart и ремонтопригодность",
            "Надёжность бренда",
        ],
        "presets": [
            {"id": "all", "label": "Все / Универсальный", "w": [20, 16, 12, 12, 12, 12, 8, 8]},
            {"id": "inverter", "label": "Инверторные", "w": [28, 14, 12, 14, 10, 10, 4, 8],
             "constraints": {"b1": True}, "constraint_note": "Только с инверторным двигателем"},
            {"id": "narrow", "label": "Узкие (≤47 см)", "w": [20, 18, 12, 12, 12, 12, 6, 8],
             "constraints": {"f3": "Узкая (≤47 см)"}, "constraint_note": "Только глубина корпуса до 47 см"},
            {"id": "large", "label": "Большие (≥8 кг)", "w": [20, 26, 12, 10, 10, 10, 6, 6],
             "constraints": {"min_m1": 8}, "constraint_note": "Только загрузка от 8 кг"},
            {"id": "steam", "label": "С паром / гигиена", "w": [18, 14, 10, 10, 26, 10, 6, 6],
             "constraints": {"b2": True}, "constraint_note": "Только модели с обработкой паром"},
        ],
        "segments": [
            {"id": "Стирально-сушильные", "label": "С сушкой"},
            {"id": "Инвертор + прямой привод", "label": "Прямой привод"},
            {"id": "Инверторные", "label": "Инвертор"},
            {"id": "Узкие базовые", "label": "Узкая база"},
            {"id": "Коллекторные / Базовые", "label": "Базовая"},
        ],
        "budget_chips": [
            {"val": 150000, "label": "до 150k"},
            {"val": 220000, "label": "до 220k"},
            {"val": 320000, "label": "до 320k"},
            {"val": 480000, "label": "до 480k"},
            {"val": 750000, "label": "до 750k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс стиральной (0–100)"},
            {"id": "m1", "label": "Загрузка (кг)"},
            {"id": "m2", "label": "Отжим (об/мин)"},
            {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Тип",
        "f2_label": "Бренд",
        "f3_label": "Глубина",
        "f3_options": [
            ["ALL", "Любая"],
            ["Узкая (≤47 см)", "Узкая (≤47 см)"],
            ["Стандарт (48–56 см)", "Стандарт (48–56 см)"],
            ["Глубокая (>56 см)", "Глубокая (>56 см)"],
            ["Не указано", "Не указано"],
        ],
        "b1_label": "Инвертор",
        "b2_label": "Пар",
        "grp_label": "Класс",
        "diamond_group": "Прямой привод",
        "cols": ["Загрузка / Глубина", "Двигатель", "Отжим", "Шум / Пар"],
        "color_map": {
            "С сушкой": "#7c3aed",
            "Прямой привод": "#2563eb",
            "Инвертор": "#10b981",
            "Узкая база": "#d97706",
            "Базовая": "#64748b",
        },
        "flag_text": {
            "missing_noise": "Уровень шума стирки и отжима не указан",
            "missing_leak_prot": "Наличие защиты от протечек не указано",
            "missing_spin_class": "Класс отжима не указан",
            "washer_bundle_separated": "Комплект (стиралка + сушилка / аксессуар) отделён от одиночных машин",
            "dryer_only_separated": "Отдельная сушильная машина отделена от стиральных машин",
            "semi_auto_separated": "Полуавтомат / активаторная / мини-машина отделена от автоматов",
        },
        "audit_labels": {
            "out_of_stock_separated": "Нет в наличии / аналоги / без цены (исключено)",
            "washer_bundle_separated": "Комплектов отделено",
            "dryer_only_separated": "Отдельных сушилок отделено",
            "semi_auto_separated": "Полуавтоматов / мини отделено",
            "missing_noise": "Без указанного шума",
            "missing_leak_prot": "Без данных по защите от протечек",
            "missing_spin_class": "Без класса отжима",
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
    save_category_outputs("washers", cfg, records, audit)

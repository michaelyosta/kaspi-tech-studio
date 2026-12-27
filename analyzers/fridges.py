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

FRIDGE_TIER1 = {"lg", "bosch", "samsung", "liebherr", "siemens", "miele", "hitachi", "toshiba", "panasonic", "sharp"}
FRIDGE_TIER2 = {"haier", "gorenje", "hisense", "beko", "indesit", "atlant", "атлант", "birusa", "бирюса", "pozis", "electrolux", "whirlpool", "candy", "midea", "weissgauff", "dexp", "hiberg", "hotpoint", "hotpoint-ariston", "comfee", "nordfrost", "scandilux", "hyundai", "maunfeld", "kuppersberg", "kraft"}
TRUSTED_FRIDGE_BRANDS = FRIDGE_TIER1 | FRIDGE_TIER2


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


def _score_compressor_energy(is_inverter: bool, dual_comp: bool, eclass: str, kwh_yr: float | None) -> float:
    ec = (eclass or "").upper().strip()
    if ec.startswith("A+++"):
        sc = 72.0
    elif ec.startswith("A++"):
        sc = 64.0
    elif ec.startswith("A+"):
        sc = 54.0
    elif ec == "A":
        sc = 42.0
    elif ec == "B":
        sc = 32.0
    elif ec in ("C", "D", "E", "F", "G"):
        sc = 24.0
    else:
        sc = 40.0
    if is_inverter:
        sc += 24.0
    if dual_comp:
        sc += 8.0
    if kwh_yr and kwh_yr > 0:
        if kwh_yr <= 240:
            sc += 5.0
        elif kwh_yr >= 480:
            sc -= 4.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_defrost(fridge_def: str, freezer_def: str) -> tuple[float, str]:
    fd = (fridge_def or "").lower()
    zd = (freezer_def or "").lower()
    f_nf = "no frost" in fd
    z_nf = "no frost" in zd
    if f_nf and z_nf:
        return 100.0, "Total No Frost"
    if f_nf or z_nf:
        return 74.0, "No Frost (частичный)"
    if "капельн" in fd and ("ручн" in zd or "без морозил" in zd):
        return 42.0, "Капельная / ручная"
    if "капельн" in fd:
        return 48.0, "Капельная / ручная"
    return 32.0, "Капельная / ручная"


def _score_volume_layout(vol_l: float | None, subcat: str, doors: int | None, freezer_pos: str) -> float:
    if not vol_l or vol_l <= 0:
        sc = 34.0
    else:
        sc = float(np.clip((vol_l - 80.0) / (580.0 - 80.0) * 76.0 + 14.0, 14.0, 90.0))
    if subcat in ("Side by Side", "Многодверный"):
        sc += 8.0
    elif subcat == "Компактный":
        sc -= 6.0
    elif (freezer_pos or "").lower() == "снизу":
        sc += 6.0
    if (doors or 0) >= 3:
        sc += 3.0
    return round(float(np.clip(sc, 10.0, 100.0)), 1)


def _score_noise(noise_db: float | None) -> float:
    if not noise_db or noise_db <= 0:
        return 30.0  # unknown noise: strictly below typical quiet/mid specs
    # 33 dB -> 100, 45 dB -> 20
    return round(float(np.clip(100.0 - (noise_db - 33.0) * 6.7, 15.0, 100.0)), 1)


def _score_freshness(zero_zone: bool, zone_type: str, zone_adj: str, phyto: bool, antibac: str, supercool: bool, superfreeze: bool) -> float:
    sc = 28.0
    if zero_zone:
        sc += 26.0
        zt = (zone_type or "").lower()
        if "влажн" in zt and "сух" in zt:
            sc += 12.0
        elif "влажн" in zt or "сух" in zt:
            sc += 6.0
        if "регулиру" in (zone_adj or "").lower():
            sc += 6.0
    if phyto:
        sc += 8.0
    if antibac and antibac.lower() not in ("нет", "none"):
        sc += 8.0
    if supercool:
        sc += 6.0
    if superfreeze:
        sc += 6.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_build_ergo(shelf_mat: str, fold_shelf: bool, rev_door: bool, zero_gap: bool, display: bool, smart: bool, door_alarm: str, vacation: bool, ice_gen: str, dispenser: bool) -> float:
    sc = 28.0
    sm = (shelf_mat or "").lower()
    if "стекл" in sm:
        sc += 14.0
    if fold_shelf:
        sc += 8.0
    if rev_door:
        sc += 8.0
    if zero_gap:
        sc += 10.0
    if display:
        sc += 8.0
    if smart:
        sc += 8.0
    if door_alarm and door_alarm.lower() not in ("нет", "none"):
        sc += 6.0
    if vacation:
        sc += 4.0
    if ice_gen and ice_gen.lower() not in ("нет", "none"):
        sc += 6.0
    if dispenser:
        sc += 4.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_autonomy_freeze(autonomy_h: float | None, freeze_kg: float | None, clim: str, refrig: str) -> float:
    if autonomy_h and autonomy_h > 0:
        a_sc = float(np.clip((autonomy_h - 6.0) / (24.0 - 6.0) * 80.0 + 20.0, 20.0, 100.0))
    else:
        a_sc = 28.0
    if freeze_kg and freeze_kg > 0:
        f_sc = float(np.clip((freeze_kg - 2.0) / (14.0 - 2.0) * 80.0 + 20.0, 20.0, 100.0))
    else:
        f_sc = 28.0
    sc = 0.50 * a_sc + 0.50 * f_sc
    cl = (clim or "").upper()
    if "T" in cl and "SN" in cl:
        sc += 6.0
    if "R600A" in (refrig or "").upper():
        sc += 3.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_brand(brand: str, warranty_raw: str) -> float:
    bl = brand.strip().lower()
    if bl in ("liebherr", "miele", "bosch", "siemens", "hitachi"):
        sc = 96.0
    elif bl in FRIDGE_TIER1:
        sc = 90.0
    elif bl in ("haier", "gorenje", "hisense", "atlant", "атлант", "beko"):
        sc = 78.0
    elif bl in FRIDGE_TIER2:
        sc = 68.0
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


def _map_subcat(raw_type: str, title: str = "") -> tuple[str, bool]:
    tl = f"{raw_type or ''} {title or ''}".lower()
    if "космети" in tl:
        return "Косметический", False
    if "автомоб" in tl:
        return "Автомобильный", False
    if "витрин" in tl:
        return "Витрина", False
    if "мини-бар" in tl or "минибар" in tl:
        return "Мини-бар", False
    if "винный шкаф" in tl or "винн" in tl and "холодиль" in tl:
        return "Винный шкаф", False
    if "многодвер" in tl or "french" in tl:
        return "Многодверный", True
    if "side by side" in tl or "side-by-side" in tl:
        return "Side by Side", True
    if "компакт" in tl:
        return "Компактный", True
    if "без морозил" in tl:
        return "Без морозилки", True
    return "С морозильником", True


def _exact_spec(r: dict[str, Any], *keys: str) -> str:
    by_code = r.get("specs") or {}
    by_name = r.get("specs_by_name") or {}
    for k in keys:
        if k in by_code and by_code[k]:
            return str(by_code[k]).strip()
        if k in by_name and by_name[k]:
            return str(by_name[k]).strip()
    low_map = {str(nk or "").strip().lower().replace("ё", "е"): str(nv).strip() for nk, nv in by_name.items() if nv}
    for k in keys:
        kl = k.strip().lower().replace("ё", "е")
        if kl in low_map:
            return low_map[kl]
    return ""


def _dns_mkey(brand: str, r: dict[str, Any], title: str, extra: str) -> str | None:
    b = re.sub(r"[^a-zа-яё0-9]", "", brand.lower())
    if not b or brand.lower() == "без бренда":
        return None
    model = gspec(r, "Модель") or title
    m = re.sub(r"\b(?:черный|чёрный|белый|серый|серебристый|бежевый|красный|синий|коричневый|графитовый|black|white|silver|grey|gray|beige|red|blue|brown|graphite)\b", " ", model.lower())
    m = re.sub(r"[^a-zа-яё0-9]+", "-", m).strip("-")
    return f"{b}|{m}|{extra}|{r.get('store') or 'DNS-Shop.kz'}" if m else None


def analyze_fridges() -> None:
    raw = load_extra_store_raws("fridges")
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

        # Exact-key lookup BEFORE substring gspec so "Тип управления" never shadows "Тип холодильника"
        raw_type = _exact_spec(r, "Тип холодильника", "Тип") or gspec(r, "Тип холодильника")
        subcat, is_main = _map_subcat(raw_type, title)
        if not is_main:
            flags.append("non_home_fridge_separated")
            rec_aud("non_home_fridge_separated", title, price, f"Тип «{raw_type or subcat}» отделён от бытовых холодильников")

        is_inverter = is_yes(gspec(r, "Инверторный компрессор")) or ("инверт" in gspec(r, "Тип компрессора").lower())
        dual_comp = is_yes(gspec(r, "Второй компрессор")) or (int(round(parse_num(gspec(r, "Количество компрессоров")) or 0)) >= 2)
        eclass = gspec(r, "Класс энергоэффективности", "Класс энергопотребления")
        kwh_yr = parse_num(gspec(r, "Энергопотребление", "Годовой расход электроэнергии, кВт/год", "Годовой расход электроэнергии", "Энергопотребление в год", "Энергопотребление, кВтч/год"))

        fridge_def = gspec(r, "Размораживание холодильной камеры", "Система размораживания холодильной камеры")
        freezer_def = gspec(r, "Размораживание морозильной камеры / НТО", "Размораживание морозильной камеры", "Система размораживания морозильной камеры")
        shop_nf = gspec(r, "Технология No Frost", "Система разморозки No Frost")
        if not fridge_def and is_yes(shop_nf):
            fridge_def = "No Frost"
        elif not fridge_def and shop_nf.strip().lower() == "нет":
            fridge_def = "Капельная"
        if not freezer_def and is_yes(shop_nf):
            freezer_def = "No Frost"
        elif not freezer_def and shop_nf.strip().lower() == "нет":
            freezer_def = "Ручная"
        vol_l = parse_num(gspec(r, "Полезный общий объем, л", "Полезный объем холодильника, л", "Полезный объем", "Общий полезный объем", "Общий объем"))
        vol_f = parse_num(gspec(r, "Полезный объем холодильной камеры, л", "Полезный объем холодильной камеры", "Объем холодильной камеры, л", "Объем холодильной камеры"))
        vol_z = parse_num(gspec(r, "Полезный объем морозильной камеры / НТО", "Полезный объем морозильной камеры, л", "Полезный объем морозильной камеры", "Объем морозильной камеры, л", "Объем морозильной камеры"))
        doors = int(round(parse_num(gspec(r, "Количество дверей")) or 0)) or None
        freezer_pos = gspec(r, "Расположение морозильной камеры / НТО", "Расположение морозильной камеры")
        noise_db = parse_num(gspec(r, "Уровень шума, дБ", "Уровень шума"))

        zero_zone = is_yes(gspec(r, "Зона свежести (нулевая камера)", "Зона свежести", "Нулевая камера"))
        zone_type = gspec(r, "Тип зоны свежести (нулевой камеры)", "Тип зоны свежести")
        zone_adj = gspec(r, "Ручная регулировка в зоне свежести")
        phyto = is_yes(gspec(r, "Фитоподсветка"))
        antibac = gspec(r, "Антибактериальная защита", "Антибактериальное покрытие")
        supercool = is_yes(gspec(r, "Суперохлаждение", "Быстрое охлаждение"))
        superfreeze = is_yes(gspec(r, "Суперзаморозка", "Суперзамораживание", "Быстрая заморозка"))

        shelf_mat = gspec(r, "Материал полок")
        fold_shelf = is_yes(gspec(r, "Складная полка"))
        rev_door = is_yes(gspec(r, "Перенавешиваемые двери"))
        zero_gap = is_yes(gspec(r, "Нулевой зазор дверцы"))
        display = is_yes(gspec(r, "Дисплей"))
        smart = is_yes(gspec(r, "Управление со смартфона"))
        door_alarm = gspec(r, "Индикация открытой двери")
        vacation = is_yes(gspec(r, 'Режим "Отпуск"'))
        ice_gen = gspec(r, "Генератор льда")
        dispenser = is_yes(gspec(r, "Диспенсер для подачи воды"))

        autonomy_h = parse_num(gspec(r, "Автономное сохранение холода", "Автономное сохранение холода в морозильной камере, ч", "Автономное сохранение холода, ч"))
        freeze_kg = parse_num(gspec(r, "Мощность замораживания", "Мощность заморозки", "Охлаждающая способность, кг в cутки", "Мощность заморозки, кг/сут"))
        clim = gspec(r, "Климатические классы", "Климатический класс холодильника", "Климатический класс")
        refrig = gspec(r, "Хладагент", "Тип хладагента")
        warranty = gspec(r, "Гарантия продавца", "Гарантия продавца / производителя")

        sc_comp = _score_compressor_energy(is_inverter, dual_comp, eclass, kwh_yr)
        sc_def, defrost_grp = _score_defrost(fridge_def, freezer_def)
        sc_vol = _score_volume_layout(vol_l, subcat, doors, freezer_pos)
        sc_noise = _score_noise(noise_db)
        sc_fresh = _score_freshness(zero_zone, zone_type, zone_adj, phyto, antibac, supercool, superfreeze)
        sc_build = _score_build_ergo(shelf_mat, fold_shelf, rev_door, zero_gap, display, smart, door_alarm, vacation, ice_gen, dispenser)
        sc_auto = _score_autonomy_freeze(autonomy_h, freeze_kg, clim, refrig)
        sc_brand = _score_brand(brand, warranty)

        if autonomy_h is None:
            flags.append("missing_autonomy")
            rec_aud("missing_autonomy", title, price, "Автономное сохранение холода (ч) не указано")
        if freeze_kg is None:
            flags.append("missing_freeze_cap")
            rec_aud("missing_freeze_cap", title, price, "Мощность замораживания (кг/сутки) не указана")
        if noise_db is None:
            flags.append("missing_noise")
            rec_aud("missing_noise", title, price, "Уровень шума (дБ) не указан")

        is_quiet = bool(noise_db is not None and noise_db <= 39)
        vol_int = int(round(vol_l)) if vol_l else 0

        if not is_main:
            seg = "Специальные (витрины)"
            grp = "Спец. / витрина"
        elif subcat in ("Side by Side", "Многодверный"):
            seg = "Side by Side / Многодверные"
            grp = "Многодверный / SbS"
        elif defrost_grp == "Total No Frost" and is_inverter:
            seg = "Total No Frost + Инвертор"
            grp = "NF + Инвертор"
        elif "No Frost" in defrost_grp:
            seg = "No Frost"
            grp = "No Frost"
        elif subcat == "Компактный":
            seg = "Компактные"
            grp = "Компактный"
        else:
            seg = "Капельные / Базовые"
            grp = "Капельный"

        tr = compute_trust(brand, rat, rev, flags, TRUSTED_FRIDGE_BRANDS)
        vol_str = f"{vol_int} л" if vol_int else "—"
        noise_str = f"{noise_db:g} дБ" if noise_db else "—"

        sp = [
            ["Тип", raw_type or subcat],
            ["Полезный объём", f"{vol_str} (хол. {int(vol_f)} л / мор. {int(vol_z)} л)" if (vol_int and vol_f and vol_z) else vol_str],
            ["Разморозка", f"Хол.: {fridge_def or '—'} / Мор.: {freezer_def or '—'}"],
            ["Компрессор / класс", f"{'Инвертор' if is_inverter else 'Обычный'} · {eclass or '—'}" + (f" · {int(kwh_yr)} кВтч/год" if kwh_yr else "")],
            ["Уровень шума", noise_str],
            ["Зона свежести", f"{zone_type or 'есть'}" if zero_zone else "нет"],
            ["Автономия / заморозка", f"{autonomy_h:g} ч" if autonomy_h else "не указано"],
            ["Мощность заморозки", f"{freeze_kg:g} кг/сутки" if freeze_kg else "не указано"],
            ["Двери / габариты", f"{doors or '—'} дв. · {gspec(r, 'Ширина') or '—'}×{gspec(r, 'Высота') or '—'}×{gspec(r, 'Глубина, см', 'Глубина') or '—'}"],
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
            "hl": f"{vol_str} · {defrost_grp} · {'инвертор' if is_inverter else 'обычный'}",
            "f1": defrost_grp,
            "f2": brand,
            "f3": subcat,
            "b1": is_inverter,
            "b2": is_quiet,
            "m1": vol_int,
            "m2": round(float(noise_db), 1) if noise_db else 0,
            "c1": f"{vol_str} · {subcat}",
            "c2": defrost_grp,
            "c3": f"{'Инвертор' if is_inverter else 'Обычный'} · {eclass or '—'}",
            "c4": f"{noise_str} · {'нулевая' if zero_zone else 'база'}",
            "sp": sp,
            "s": [sc_comp, sc_def, sc_vol, sc_noise, sc_fresh, sc_build, sc_auto, sc_brand],
            "_mkey": _dns_mkey(brand, r, title, f"{vol_int}|{subcat}"),
        }
        _attach_op(rec, r, price)
        records.append(rec)

    cfg = {
        "slug": "fridges",
        "title": "Холодильники" if len({str(r.get("store") or "DNS-Shop.kz") for r in raw}) > 1 else "Холодильники DNS",
        "icon": "fridges",
        "all_main_label": "Все холодильники",
        "search_placeholder": "Поиск: LG, Bosch, Haier, Total No Frost, инвертор, Side by Side, 380 л, 36 дБ...",
        "score_labels": [
            "Компрессор и энергокласс",
            "Разморозка (Total No Frost)",
            "Полезный объём и компоновка",
            "Тишина (дБ)",
            "Зоны свежести и гигиена",
            "Полки, сборка и эргономика",
            "Автономия холода и заморозка",
            "Надёжность бренда",
        ],
        "presets": [
            {"id": "all", "label": "Все / Универсальный", "w": [18, 18, 16, 12, 12, 8, 8, 8]},
            {"id": "nofrost", "label": "No Frost", "w": [18, 22, 16, 12, 12, 6, 6, 8],
             "constraints": {"f1_in": ["Total No Frost", "No Frost (частичный)"]}, "constraint_note": "Только модели с No Frost"},
            {"id": "inverter", "label": "Инверторные", "w": [26, 16, 14, 14, 10, 6, 6, 8],
             "constraints": {"b1": True}, "constraint_note": "Только с инверторным компрессором"},
            {"id": "quiet", "label": "Тихие (≤39 дБ)", "w": [20, 14, 12, 26, 10, 6, 6, 6],
             "constraints": {"b2": True}, "constraint_note": "Только с шумом до 39 дБ"},
            {"id": "large", "label": "Большие (≥350 л)", "w": [18, 16, 26, 10, 12, 6, 6, 6],
             "constraints": {"min_m1": 350}, "constraint_note": "Только полезный объём от 350 л"},
        ],
        "segments": [
            {"id": "Side by Side / Многодверные", "label": "Многодверный / SbS"},
            {"id": "Total No Frost + Инвертор", "label": "NF + Инвертор"},
            {"id": "No Frost", "label": "No Frost"},
            {"id": "Капельные / Базовые", "label": "Капельный"},
            {"id": "Компактные", "label": "Компактный"},
        ],
        "budget_chips": [
            {"val": 180000, "label": "до 180k"},
            {"val": 280000, "label": "до 280k"},
            {"val": 420000, "label": "до 420k"},
            {"val": 650000, "label": "до 650k"},
            {"val": 1000000, "label": "до 1M"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс холодильника (0–100)"},
            {"id": "m1", "label": "Полезный объём (л)"},
            {"id": "m2", "label": "Шум (дБ)"},
            {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Разморозка",
        "f2_label": "Бренд",
        "f3_label": "Компоновка",
        "f3_options": [
            ["ALL", "Любая"],
            ["С морозильником", "С морозильником"],
            ["Многодверный", "Многодверный"],
            ["Side by Side", "Side by Side"],
            ["Компактный", "Компактный"],
            ["Без морозилки", "Без морозилки"],
        ],
        "b1_label": "Инвертор",
        "b2_label": "≤39 дБ",
        "grp_label": "Класс",
        "diamond_group": "NF + Инвертор",
        "cols": ["Объём / Тип", "Разморозка", "Компрессор", "Шум / Свежесть"],
        "color_map": {
            "Многодверный / SbS": "#7c3aed",
            "NF + Инвертор": "#2563eb",
            "No Frost": "#10b981",
            "Капельный": "#64748b",
            "Компактный": "#d97706",
            "Спец. / витрина": "#94a3b8",
        },
        "flag_text": {
            "non_home_fridge_separated": "Холодильная витрина или косметический холодильник отделены от бытовых моделей",
            "missing_autonomy": "Время автономного сохранения холода не указано",
            "missing_freeze_cap": "Мощность замораживания (кг/сутки) не указана",
            "missing_noise": "Уровень шума (дБ) не указан",
        },
        "audit_labels": {
            "out_of_stock_separated": "Нет в наличии / аналоги / без цены (исключено)",
            "non_home_fridge_separated": "Витрины / косметические отделено",
            "missing_autonomy": "Без указанной автономии холода",
            "missing_freeze_cap": "Без мощности заморозки",
            "missing_noise": "Без уровня шума",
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
    save_category_outputs("fridges", cfg, records, audit)

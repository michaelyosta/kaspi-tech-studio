from __future__ import annotations

from collections import Counter
import json
import re
from typing import Any

import numpy as np

from .common import (
    DATA_DIR,
    apply_dedup_and_pareto,
    compute_trust,
    gspec,
    load_raw,
    make_mkey,
    parse_num,
    save_category_outputs,
)

# Brand reliability & mechanical gearbox tier (0..100, price-free).
TIER1_TOP = {"bosch", "kenwood", "panasonic", "caso"}
TIER1_PRO = {
    "moulinex", "zelmer", "gorenje", "steba", "viatto", "garlyn",
    "black+decker", "gemlux", "zigmund & shtain",
}
TIER2_SOLID = {
    "аксион", "ротор", "белвар", "redmond", "red solution", "polaris",
    "kitfort", "reoka", "fakir", "candy", "brayer", "vatten", "hiberg",
    "ardesto", "sencor", "cecotec", "trouver", "oursson", "maunfeld",
    "profi cook", "hyundai",
}
TRUSTED_MG_BRANDS = TIER1_TOP | TIER1_PRO | TIER2_SOLID


def _score_productivity(prod: float | None) -> float:
    if prod is None or prod <= 0:
        return 32.0
    pts = [
        (0.4, 8.0),
        (1.0, 24.0),
        (1.5, 38.0),
        (2.0, 52.0),
        (2.5, 65.0),
        (3.0, 77.0),
        (3.5, 86.0),
        (4.0, 93.0),
        (4.5, 100.0),
    ]
    if prod <= pts[0][0]:
        return pts[0][1]
    if prod >= pts[-1][0]:
        return pts[-1][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= prod <= x1:
            return round(y0 + (prod - x0) / (x1 - x0) * (y1 - y0), 1)
    return 52.0


def _score_power(power_w: int | None) -> float:
    if power_w is None or power_w <= 0:
        return 40.0
    return round(float(np.clip((power_w - 500) / (3500 - 500) * 90.0 + 10.0, 10.0, 100.0)), 1)


def _score_body(body_mat: str) -> tuple[float, str, bool]:
    bm = body_mat.lower().strip()
    if not bm:
        return 42.0, "Не указано", False
    has_plastic = "пластик" in bm
    if "нержавеющ" in bm:
        if has_plastic:
            return 76.0, "Нерж. сталь / пластик", True
        return 100.0, "Нерж. сталь", True
    if "литой алюминий" in bm:
        return (76.0 if has_plastic else 95.0), "Металл / Алюминий", True
    if "алюминий" in bm:
        if has_plastic:
            return 68.0, "Металл / Алюминий", True
        return 90.0, "Металл / Алюминий", True
    if "металл" in bm:
        if has_plastic:
            return 68.0, "Металл / Алюминий", True
        return 88.0, "Металл / Алюминий", True
    if "пластик" in bm:
        return 38.0, "Пластик", False
    return 42.0, "Не указано", False


def _score_tray(tray_mat: str) -> tuple[float, str]:
    tm = tray_mat.lower().strip()
    if not tm:
        return 44.0, "Не указано"
    if "нержавеющ" in tm:
        return 100.0, "Металл / Сталь"
    if "алюминий" in tm:
        return 92.0, "Металл / Сталь"
    if "металл" in tm:
        return 90.0, "Металл / Сталь"
    if "пластик" in tm:
        return 40.0, "Пластик"
    return 44.0, "Не указано"


def _score_attachments(att_raw: str) -> tuple[float, list[str]]:
    al = (att_raw or "").lower()
    if not al:
        return 26.0, []
    score = 26.0
    tags: list[str] = []
    if "колбас" in al:
        score += 20.0
        tags.append("колбасы")
    if "кеббе" in al:
        score += 18.0
        tags.append("кеббе")
    if "шнеков" in al:
        score += 26.0
        tags.append("соковыжималка")
    if "печень" in al:
        score += 10.0
        tags.append("печенье")
    if "цитрус" in al:
        score += 10.0
        tags.append("цитрус")
    return float(min(100.0, score)), tags


def _score_brand(brand: str) -> float:
    bl = brand.strip().lower()
    if bl in TIER1_TOP:
        return 96.0
    if bl in TIER1_PRO:
        return 90.0
    if bl in TIER2_SOLID:
        return 76.0
    if not bl or bl == "без бренда":
        return 42.0
    return 54.0


def _score_efficiency(prod: float | None, power_w: int | None) -> tuple[float, float | None]:
    if not prod or not power_w or power_w <= 0:
        return 45.0, None
    eff = prod / (power_w / 1000.0)
    sc = float(np.clip((eff - 0.4) / (2.0 - 0.4) * 90.0 + 10.0, 10.0, 100.0))
    return round(sc, 1), round(eff, 2)


def _count_unpriced_archived() -> int:
    raw_path = DATA_DIR / "dns_meat_grinders_raw.jsonl"
    if not raw_path.exists():
        return 0
    cnt = 0
    with open(raw_path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                if obj.get("in_stock") is False or int(obj.get("price") or 0) <= 0:
                    cnt += 1
            except json.JSONDecodeError:
                continue
    return cnt


def analyze_meat_grinders() -> None:
    raw = load_raw("dns_meat_grinders")
    unpriced_cnt = _count_unpriced_archived()
    audit_c: Counter[str] = Counter()
    audit_ex: dict[str, list[dict[str, Any]]] = {}
    records: list[dict[str, Any]] = []

    if unpriced_cnt:
        audit_c["out_of_stock_separated"] = unpriced_cnt

    def rec_aud(flag: str, title: str, price: int, detail: str) -> None:
        audit_c[flag] += 1
        audit_ex.setdefault(flag, [])
        if len(audit_ex[flag]) < 10:
            audit_ex[flag].append({"name": title, "price": int(price), "detail": detail})

    def _is_available(r: dict[str, Any]) -> bool:
        if int(r.get("price") or 0) <= 0 or r.get("in_stock") is False:
            return False
        av = str(r.get("avail") or "").lower()
        return (
            "аналог" not in av
            and "уведом" not in av
            and "/product/analog/" not in str(r.get("url") or "").lower()
        )

    unavail_extra = 0
    for r in raw:
        price = int(r.get("price") or 0)
        if not _is_available(r):
            unavail_extra += 1
            continue
        title = str(r.get("title") or "").strip()
        brand = str(r.get("brand") or "Без бренда").strip()
        rat = float(r.get("rating") or 0)
        rev = int(r.get("reviews_count") or 0)
        store = str(r.get("store") or "DNS-Shop.kz")
        avail = str(r.get("avail") or "").strip()
        flags: list[str] = []

        pow_val = parse_num(gspec(r, "mg*max_power", "Макс. мощность"))
        power_w = int(round(pow_val)) if pow_val else None
        prod_val = parse_num(gspec(r, "mg*productivity", "Производительность"))
        prod = round(float(prod_val), 2) if prod_val else None
        body_raw = gspec(r, "mg*body_material", "Материал корпуса")
        tray_raw = gspec(r, "mg*tray_material", "Материал лотка")
        rev_raw = gspec(r, "mg*reverse", "Система реверса").lower()
        has_reverse = rev_raw in ("true", "есть", "да")
        att_raw = gspec(r, "mg*attachments", "Насадки")
        dim_raw = gspec(r, "mg*dimensions", "Габариты")
        mat_typo_fixed = gspec(r, "mg*mat_typo_fixed").lower() == "true"

        sc_prod = _score_productivity(prod)
        sc_pow = _score_power(power_w)
        sc_body, body_bucket, is_metal_body = _score_body(body_raw)
        sc_tray, tray_bucket = _score_tray(tray_raw)
        sc_rev = 100.0 if has_reverse else 22.0
        sc_att, att_tags = _score_attachments(att_raw)
        sc_brand = _score_brand(brand)
        sc_eff, eff_ratio = _score_efficiency(prod, power_w)

        if mat_typo_fixed:
            flags.append("mat_typo_fixed")
            rec_aud("mat_typo_fixed", title, price, "Опечатка DNS «нержавеюшая сталь» нормализована")
        if prod is None:
            flags.append("missing_productivity")
            rec_aud("missing_productivity", title, price, "Производительность (кг/мин) не указана на карточке")
        if power_w is None:
            flags.append("missing_power")
            rec_aud("missing_power", title, price, "Макс. мощность (Вт) не указана на карточке")
        if eff_ratio is not None and eff_ratio < 0.85:
            flags.append("peak_power_inflated")
            rec_aud("peak_power_inflated", title, price, f"{prod:g} кг/мин при заявленных {power_w} Вт ({eff_ratio:.2f} кг/кВт)")
        elif eff_ratio is not None and eff_ratio > 2.05:
            flags.append("nominal_power_note")
            rec_aud("nominal_power_note", title, price, f"Высокий КПД ({eff_ratio:.2f} кг/кВт) — вероятно указана номинальная, а не пиковая мощность")

        if not has_reverse:
            seg = "Без реверса / Базовые"
            grp = "Без реверса"
        elif prod is not None and prod >= 3.0:
            seg = "Высокая (≥3.0 кг/мин)"
            grp = "≥3.0 кг/мин"
        elif prod is not None and prod >= 2.2:
            seg = "Средне-высокая (2.2–2.9)"
            grp = "2.2–2.9 кг/мин"
        elif prod is not None and prod >= 1.6:
            seg = "Средняя (1.6–2.1)"
            grp = "1.6–2.1 кг/мин"
        elif prod is not None:
            seg = "Компактные (<1.6 кг/мин)"
            grp = "<1.6 кг/мин"
        else:
            seg = "Средняя (1.6–2.1)"
            grp = "Нет кг/мин"

        tr = compute_trust(brand, rat, rev, flags, TRUSTED_MG_BRANDS)

        hl_parts: list[str] = []
        if prod is not None:
            hl_parts.append(f"{prod:g} кг/мин")
        if power_w is not None:
            hl_parts.append(f"{power_w} Вт")
        if is_metal_body:
            hl_parts.append("металл корпус")
        if "соковыжималка" in att_tags:
            hl_parts.append("соковыжималка")
        if not has_reverse:
            hl_parts.append("без реверса")

        sp = [
            ["Производительность", f"{prod:g} кг/мин" if prod is not None else "не указано"],
            ["Макс. мощность (блок.)", f"{power_w} Вт" if power_w is not None else "не указано"],
            ["Материал корпуса", body_raw.capitalize() if body_raw else "не указано"],
            ["Материал лотка", tray_raw.capitalize() if tray_raw else "не указано"],
            ["Система реверса", "Есть" if has_reverse else "не указано"],
            ["Насадки", att_raw if att_raw else "не указано"],
        ]
        if eff_ratio is not None:
            sp.append(["Удельная эффективность", f"{eff_ratio:.2f} кг/мин на 1 кВт"])
        if dim_raw:
            sp.append(["Габариты", dim_raw])
        if r.get("installment_price"):
            sp.append(["Цена в рассрочку (DNS)", f"{int(r['installment_price']):,} ₸".replace(",", " ")])
        if avail:
            sp.append(["Наличие (DNS)", avail])

        prod_str = f"{prod:g} кг/мин" if prod is not None else "—"
        pow_str = f"{power_w} Вт" if power_w is not None else "—"
        att_short = ", ".join(att_tags) if att_tags else "база"
        body_short = "Нерж. сталь" if "нержавеющ" in body_raw else ("Алюминий" if "алюминий" in body_raw else ("Металл/пл." if ("металл" in body_raw and "пластик" in body_raw) else ("Металл" if "металл" in body_raw else ("Пластик" if "пластик" in body_raw else "—"))))
        tray_short = "сталь" if "нержавеющ" in tray_raw else ("алюм." if "алюминий" in tray_raw else ("металл" if "металл" in tray_raw else ("пластик" if "пластик" in tray_raw else "—")))

        mkey = make_mkey(brand, title, store)

        records.append({
            "id": str(r["id"]),
            "n": title,
            "b": brand,
            "u": str(r.get("url") or ""),
            "p": price,
            "st": store,
            "main": True,
            "seg": seg,
            "grp": grp,
            "tr": tr,
            "susp": False,
            "dup": False,
            "twp": None,
            "fl": flags,
            "rat": round(rat, 1),
            "rev": rev,
            "cv": int(r.get("color_variants") or 1),
            "hl": " · ".join(hl_parts),
            "f1": body_bucket,
            "f2": brand,
            "f3": tray_bucket,
            "b1": has_reverse,
            "b2": is_metal_body,
            "m1": round(float(prod), 2) if prod is not None else 0,
            "m2": int(power_w or 0),
            "c1": f"{prod_str} · {pow_str}",
            "c2": f"{body_short} · лоток {tray_short}",
            "c3": "Реверс есть" if has_reverse else "Без реверса",
            "c4": att_short,
            "sp": sp,
            "s": [
                round(sc_prod, 1),
                round(sc_pow, 1),
                round(sc_body, 1),
                round(sc_tray, 1),
                round(sc_rev, 1),
                round(sc_att, 1),
                round(sc_brand, 1),
                round(sc_eff, 1),
            ],
            "_mkey": mkey,
        })

    cfg = {
        "slug": "meat_grinders",
        "title": "Мясорубки DNS",
        "icon": "meat_grinders",
        "all_main_label": "Все мясорубки",
        "search_placeholder": "Поиск: Bosch, Moulinex, Аксион, Ротор, REDMOND, 3 кг/мин, нерж. сталь, соковыжималка...",
        "score_labels": [
            "Производительность (кг/мин)",
            "Мощность блокировки (Вт)",
            "Корпус (металл / сталь)",
            "Лоток (металл / сталь)",
            "Реверс (обратный ход)",
            "Насадки и соковыжималка",
            "Надёжность бренда",
            "Эффективность (кг/мин на кВт)",
        ],
        "presets": [
            {"id": "balanced",  "label": "Универсальный",           "w": [28, 10, 16, 10, 12, 10, 8, 6]},
            {"id": "heavy",     "label": "Заготовки / Много мяса",  "w": [38, 14, 14, 8, 12, 2, 8, 4],
             "constraints": {"min_m1": 2.5, "b1": True}, "constraint_note": "Только от 2.5 кг/мин и с реверсом"},
            {"id": "metal",     "label": "Металл и ресурс",         "w": [20, 8, 28, 16, 12, 2, 10, 4],
             "constraints": {"b2": True}, "constraint_note": "Только металлический / стальной корпус"},
            {"id": "universal", "label": "Насадки / Соковыжималка", "w": [20, 8, 12, 8, 10, 32, 6, 4]},
            {"id": "home",      "label": "Для дома (с реверсом)",   "w": [24, 8, 12, 10, 16, 12, 12, 6],
             "constraints": {"b1": True}, "constraint_note": "Только модели с системой реверса"},
        ],
        "segments": [
            {"id": "Высокая (≥3.0 кг/мин)",   "label": "≥3.0 кг/мин"},
            {"id": "Средне-высокая (2.2–2.9)","label": "2.2–2.9 кг/мин"},
            {"id": "Средняя (1.6–2.1)",       "label": "1.6–2.1 кг/мин"},
            {"id": "Компактные (<1.6 кг/мин)","label": "<1.6 кг/мин"},
            {"id": "Без реверса / Базовые",   "label": "Без реверса"},
        ],
        "budget_chips": [
            {"val": 25000, "label": "до 25k"},
            {"val": 40000, "label": "до 40k"},
            {"val": 60000, "label": "до 60k"},
            {"val": 90000, "label": "до 90k"},
            {"val": 130000, "label": "до 130k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс мясорубки (0–100)"},
            {"id": "m1",  "label": "Производительность (кг/мин)"},
            {"id": "m2",  "label": "Макс. мощность (Вт)"},
            {"id": "tr",  "label": "Индекс доверия"},
        ],
        "f1_label": "Корпус",
        "f2_label": "Бренд",
        "f3_label": "Лоток",
        "f3_options": [
            ["ALL", "Любой"],
            ["Металл / Сталь", "Металл / Сталь"],
            ["Пластик", "Пластик"],
            ["Не указано", "Не указано"],
        ],
        "b1_label": "Реверс",
        "b2_label": "Металл корпус",
        "grp_label": "Производительность",
        "diamond_group": "≥3.0 кг/мин",
        "cols": ["Мощь / кг в мин", "Корпус / Лоток", "Реверс", "Насадки"],
        "color_map": {
            "≥3.0 кг/мин": "#d97706",
            "2.2–2.9 кг/мин": "#2563eb",
            "1.6–2.1 кг/мин": "#10b981",
            "<1.6 кг/мин": "#64748b",
            "Нет кг/мин": "#94a3b8",
            "Без реверса": "#dc2626",
        },
        "flag_text": {
            "mat_typo_fixed": "Опечатка DNS «нержавеюшая сталь» нормализована",
            "missing_productivity": "Производительность (кг/мин) не указана — применена консервативная база",
            "missing_power": "Макс. мощность (Вт) не указана на карточке",
            "peak_power_inflated": "Низкая отдача кг/мин на 1 кВт — вероятно завышена пиковая мощность блокировки",
            "nominal_power_note": "Высокий КПД кг/мин на 1 кВт — вероятно указана номинальная мощность вместо пиковой",
        },
        "audit_labels": {
            "out_of_stock_separated": "Нет в наличии / аналоги / без цены (исключено)",
            "mat_typo_fixed": "Опечаток материала DNS исправлено",
            "missing_productivity": "Карточек без кг/мин",
            "missing_power": "Карточек без указанной мощности",
            "peak_power_inflated": "Подозрительно высокий маркетинг Вт/кг",
            "nominal_power_note": "Вероятно номинальная (а не пиковая) мощность",
            "duplicates_flagged": "Дублей цветовых вариантов помечено",
        },
    }

    if unavail_extra:
        audit_c["out_of_stock_separated"] += unavail_extra
    total_excluded = int(audit_c.get("out_of_stock_separated", 0))
    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    in_store_now = sum(1 for r in records if "в наличии" in str(dict(r["sp"]).get("Наличие (DNS)", "")).lower())
    to_order = len(records) - in_store_now
    audit = {
        "total_models": len(records) + total_excluded,
        "clean_main_models": clean_main,
        "summary_note": (
            f"DNS-Shop.kz (Темиртау) · {in_store_now} в магазинах, "
            f"{to_order} под заказ, {total_excluded} нет в наличии исключено"
        ),
        "counts": dict(audit_c),
        "examples": audit_ex,
    }
    save_category_outputs("meat_grinders", cfg, records, audit)

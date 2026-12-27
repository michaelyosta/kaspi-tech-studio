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
    parse_weight_g,
    save_category_outputs,
    load_extra_store_raws,
    format_store_summary,
    format_multi_store_title,
)
from .brands import AUDIO_BRANDS, AUDIOPHILE_BRANDS, CTRL_BRANDS, KB_BRANDS, MICE_BRANDS

MOUSE_SENSOR_DB = [
    (r"paw\s*3950|\b3950\b|focus\s*pro\s*35k|hero\s*2\b|xs[\-\s]?1|aimpoint\s*pro", 99, "PAW3950 / Flagship"),
    (r"focus\s*pro\s*30k|focus\s*pro|aimpoint\s*36k|marksman\s*26k|bamf\s*2\.0|owl[\-\s]?eye\s*26k", 96, "Focus Pro / Top"),
    (r"paw\s*3395\s*se|\b3395\s*se\b", 77, "PAW3395SE (уровень 3311)"),
    (r"paw\s*3395|\b3395\b|paw\s*3399|\b3399\b", 93, "PAW3395"),
    (r"hero\s*25k|\bhero\b|focus\+|truemove\s*pro|darkfield", 89, "HERO / Darkfield"),
    (r"paw\s*3370|\b3370\b|pmw\s*3389|\b3389\b|aimpoint|truemove\s*air", 84, "PAW3370 / 3389"),
    (r"paw\s*3311|\b3311\b|pmw\s*3360|\b3360\b|paw\s*3335|\b3335\b", 77, "PAW3311 / 3360"),
    (r"\bmercury\b", 74, "Mercury 8K"),
    (r"paw\s*3325|\b3325\b|pmw\s*3327|\b3327\b|pmw\s*3330|\b3330\b|truemove\s*core", 68, "PAW3325 / 3327"),
    (r"paw\s*3328|a3050|pmw\s*3310|a725|a825", 56, "Бюджетный игровой"),
]

KNOWN_MICE_RESCUE = [
    (r"logitech.*(superlight\s*2|g\s*pro\s*x\s*2|g502\s*x|g309)", 98, "HERO 2", 60),
    (r"razer.*(viper\s*v3\s*pro|deathadder\s*v3\s*pro|deathadder\s*v4|basilisk\s*v3\s*pro)", 98, "Focus Pro 30K/35K", 58),
    (r"scyrox\s*v[68]|beast\s*x|maya\s*x|atk\s*(f1|x1)\s*(pro|ultra|extreme)|mchose\s*l7\s*(ultra|pro)|mchose\s*a7\s*ultra|attack\s*shark\s*rs\s*3\b", 99, "PAW3950", 45),
    (r"asus.*(?:harpe\s*(?:ii|2)\s*ace|keris\s*(?:ii|2))|harpe\s*(?:ii|2)\s*ace|keris\s*(?:ii|2)", 98, "ROG AimPoint Pro", 54),
    (r"lamzu\s*(atlantis|thorn|maya)|pulsar\s*x2|vxe\s*r1\s*pro|vgn\s*dragonfly|zaopin\s*z[12]|darmoshark\s*m3|ajazz\s*aj159(?!\s*(?:nl\b|p\b))|aj179|mchose\s*a5|mchose\s*a7\s*pro|attack\s*shark\s*x3\b", 92, "PAW3395", 52),
    (r"attack\s*shark\s*x11|vxe\s*r1\s*se|ajazz\s*aj159\s*(?:nl|p)\b", 78, "PAW3311", 59),
    (r"logitech.*(mx\s*master\s*[34]|mx\s*anywhere\s*3)", 86, "Darkfield 8K", 141),
    (r"logitech.*(superlight\b|g\s*pro\s*wireless|g305|g304)", 89, "HERO 25K/12K", 63),
    (r"logitech.*(g102|g203)", 74, "Mercury 8K", 85),
    (r"zowie\s*(ec|fk|za|s|u)[123].*dw|zowie.*cw", 94, "PAW3950 / 3370", 65),
]

def analyze_mice():
    kaspi_raw = load_raw("mice")
    dns_raw = load_extra_store_raws("mice")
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
        flags = []

        conn = gspec(r, "mice*connection", "Подключение", "Тип подключения")
        iface = gspec(r, "mice*interface", "Тип беспроводного подключения", "Интерфейс беспроводного подключения", "Интерфейс проводного подключения", "Интерфейс")
        stype = gspec(r, "mice*type", "Тип сенсора")
        smodel = gspec(r, "mice*sensor model", "Модель сенсора")
        dpi_raw = gspec(r, "mice*sensitivity", "Максимальное разрешение датчика", "Разрешение датчика", "Разрешение оптического сенсора")
        wt_raw = gspec(r, "mice*weight", "Вес", "Вес изделия")
        keys_raw = gspec(r, "mice*number of keys", "Общее количество кнопок", "Количество клавиш")
        power = gspec(r, "mice*power", "Источник питания")
        vert = gspec(r, "mice*vertical mouse", "Вертикальная мышь").lower() in ("true", "да", "есть")
        gaming = gspec(r, "mice*gaming", "Игровая").lower() in ("true", "да", "есть")
        gset = gspec(r, "mice*game set", "Игровой набор").lower() in ("true", "да", "есть")
        design = gspec(r, "mice*design", "Хват", "Дизайн")
        poll_spec = gspec(r, "Частота опроса")
        add = gspec(r, "mice*additionally", "Дополнительно", "Особенности")
        full = f"{title} | {smodel} | {stype} | {iface} | {poll_spec} | {add}".lower()

        is_bundle = (
            gset
            or any(k in t_low for k in ("набор", "комплект", "мышь + клавиатура", "мышь и коврик", "мышь+коврик", "мышь + коврик"))
            or bool(re.search(r"\+\s*коврик|с\s+ковриком", t_low))
        )
        is_other = any(k in t_low for k in ("трекбол", "trackball", "тачпад", "trackpad", "презентер", "3dconnexion", "spacemouse", "держатель провода", "держатель кабеля", "bungee"))
        is_spam_listing = bool(re.search(r"\b(?:uotra|umtra)\b|paw\s*8385|\bmchose\s+a\d\s+[yw]\d\b", t_low))
        if is_spam_listing:
            flags.append("spam_listing_detected")
            rec_aud("spam_listing_detected", title, price, "Признаки спам-карточки / выдуманной модели или сенсора (PAW 8385 / UOTRA / UMTRA)")
        is_main = not (is_bundle or is_other)
        if is_bundle:
            audit_c["bundles_separated"] += 1
        elif is_other:
            audit_c["other_separated"] += 1

        dpi = parse_num(dpi_raw)
        if dpi and (dpi < 200 or dpi > 50000):
            dpi = None
        wt = parse_weight_g(wt_raw, bare_kg_max=5.0, g_as_kg_below=5.0)
        if wt and (wt < 20 or wt > 400):
            wt = None
        keys = parse_num(keys_raw)

        # Sensor tier detection + rescue
        sensor_sc = None
        sensor_lbl = ""
        for pat, sc, lbl in MOUSE_SENSOR_DB:
            if re.search(pat, full, re.I):
                sensor_sc, sensor_lbl = sc, lbl
                break
        if sensor_sc is None:
            bt_low = f"{brand} {title}".lower()
            for pat, sc, lbl, est_w in KNOWN_MICE_RESCUE:
                if re.search(pat, bt_low, re.I):
                    sensor_sc, sensor_lbl = sc, lbl
                    if wt is None:
                        wt = float(est_w)
                    flags.append("sensor_rescued")
                    rec_aud("sensor_rescued", title, price, f"Сенсор распознан по модели → {lbl}")
                    break

        if sensor_sc is None:
            if dpi:
                if dpi >= 16000 and brand.lower() in MICE_BRANDS:
                    sensor_sc = 82.0
                    sensor_lbl = f"Оптика {int(dpi)} DPI"
                elif dpi >= 16000:
                    sensor_sc = 54.0
                    sensor_lbl = f"Неподтв. {int(dpi)} DPI"
                    flags.append("dpi_unverified")
                    rec_aud("dpi_unverified", title, price, f"Заявлено {int(dpi)} DPI без модели сенсора у не-профильного бренда")
                elif dpi >= 6000:
                    sensor_sc = 66.0
                    sensor_lbl = f"{int(dpi)} DPI"
                elif dpi >= 2400:
                    sensor_sc = 52.0
                    sensor_lbl = f"{int(dpi)} DPI"
                else:
                    sensor_sc = 40.0
                    sensor_lbl = f"{int(dpi)} DPI"
            else:
                sensor_sc = 34.0
                sensor_lbl = stype[:18] if stype else "Оптическая"

        # Polling rate detection (8K / 4K / 2K / 1K)
        polling = 1000 if (gaming or sensor_sc >= 72) else 125
        if re.search(r"8000\s*(?:hz|гц)|\b8k\b", full):
            polling = 8000
        elif re.search(r"4000\s*(?:hz|гц)|\b4k\b", full):
            polling = 4000
        elif re.search(r"2000\s*(?:hz|гц)|\b2k\b", full):
            polling = 2000
        elif re.search(r"1000\s*(?:hz|гц)|\b1k\b", poll_spec.lower()):
            polling = 1000
        score_polling = {8000: 100.0, 4000: 92.0, 2000: 82.0, 1000: 70.0, 125: 28.0}.get(polling, 65.0)

        # Weight score (gaming agility)
        if wt is not None:
            if wt <= 50:
                score_weight = 100.0
            elif wt <= 65:
                score_weight = round(100.0 - (wt - 50.0) * 0.8, 1)
            elif wt <= 85:
                score_weight = round(88.0 - (wt - 65.0) * 0.9, 1)
            elif wt <= 115:
                score_weight = round(70.0 - (wt - 85.0) * 0.7, 1)
            else:
                score_weight = max(32.0, round(49.0 - (wt - 115.0) * 0.3, 1))
        else:
            score_weight = 46.0

        # Connection (Tri-mode / 2.4G / BT / Wired) — never match bare "usb" (USB-C charging cables!) as 2.4GHz dongle!
        is_wl = "беспровод" in conn.lower() or "комбинир" in conn.lower() or any(k in full for k in ("wireless", "2.4", "bluetooth", "радиоканал", "lightspeed", "hyperspeed"))
        has_bt = "bluetooth" in full
        has_24g = is_wl and any(k in full for k in ("радиоканал", "2.4", "lightspeed", "hyperspeed", "донгл", "dongle", "ресивер", "receiver", "bolt", "unifying"))
        has_wired = "провод" in conn.lower() or "комбинир" in conn.lower() or "usb-c" in full or "type-c" in full
        if is_wl and has_bt and has_24g:
            conn_lbl, score_conn = "Tri-Mode (2.4G+BT+USB)", 100.0
        elif is_wl and has_24g:
            conn_lbl, score_conn = "2.4 ГГц беспроводная", 88.0
        elif is_wl and has_bt:
            conn_lbl, score_conn = "Bluetooth", 68.0
        elif is_wl:
            conn_lbl, score_conn = "Беспроводная", 78.0
        else:
            conn_lbl, score_conn = "Проводная USB", 55.0

        # Switches & clicks — scan ONLY title + add (NEVER stype="оптическая светодиодная" sensor!)
        sw_hay = f"{title} | {add}".lower()
        has_opt_sw = bool(re.search(
            r"оптическ\w*\s+(?:микро)?переключат|оптическ\w*\s+свитч|optical\s*(?:micro)?switch|"
            r"lightforce|omron\s*optical|raesha|lk\s*optical|gen-?3\s*optical|razer\s*optical",
            sw_hay,
        ))
        if has_opt_sw:
            score_sw = 95.0
        elif any(k in sw_hay for k in ("kailh", "huano", "omron", "ttc")):
            score_sw = 82.0
        elif sensor_sc >= 88:
            score_sw = 80.0
        elif any(k in sw_hay for k in ("бесшумн", "silent")):
            score_sw = 58.0
        else:
            score_sw = 52.0

        # Battery / Power
        if not is_wl:
            score_bat = 60.0
        elif any(k in (power + " " + add).lower() for k in ("аккумулятор", "li-ion", "type-c", "usb-c", "зарядн")):
            score_bat = 92.0 if any(k in full for k in ("док", "dock", "станция", "qi")) else 84.0
        elif any(k in power.lower() for k in ("aa", "aaa", "батарейк")):
            score_bat = 62.0
        else:
            score_bat = 56.0

        # Ergonomics & productivity features
        score_ergo = 50.0
        if keys and keys >= 6:
            score_ergo += min(24.0, (keys - 4) * 5.0)
        if vert or "эргоном" in full or "mx master" in t_low:
            score_ergo += 22.0
        if any(k in full for k in ("magspeed", "горизонт", "бесшум", "silent", "боков")):
            score_ergo += 14.0
        if "правой и левой" in design.lower():
            score_ergo += 6.0
        score_ergo = min(100.0, score_ergo)

        # Build / extras
        score_build = 72.0 if brand.lower() in MICE_BRANDS else 48.0
        if any(k in full for k in ("ptfe", "магн", "magnesium", "углерод", "carbon", "паракорд", "док", "dock")):
            score_build = min(100.0, score_build + 18.0)

        # Group & Segment (check office/ergo MX Master & MX Anywhere BEFORE gaming sensor threshold!)
        is_office_ergo = vert or "mx master" in t_low or "mx anywhere" in t_low or ("logitech" in brand.lower() and "lift" in t_low)
        if is_office_ergo:
            grp = "Офис / Эрго"
        elif sensor_sc >= 90:
            grp = "Топ-сенсор (3950/3395)"
        elif is_wl and (gaming or sensor_sc >= 72):
            grp = "Игровая беспроводная"
        elif gaming or sensor_sc >= 72:
            grp = "Игровая проводная"
        elif not gaming:
            grp = "Офис / Эрго"
        else:
            grp = "Прочие"

        if not is_main:
            seg = "Наборы / Прочие"
        elif is_office_ergo or (not gaming and sensor_sc < 76):
            seg = "Офис / Эрго / Вертикальные"
        elif wt is not None and wt <= 65 and (gaming or sensor_sc >= 76):
            seg = "Ультралёгкие (≤65 г)"
        elif is_wl:
            seg = "Игровые беспроводные"
        else:
            seg = "Игровые проводные"

        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, MICE_BRANDS)
        is_susp = is_spam_listing or (not r.get("_ok")) or (brand.lower() == "без бренда" and rev == 0) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if polling >= 4000:
            hl_parts.append(f"{polling//1000}K Гц")
        if wt and wt <= 58:
            hl_parts.append(f"{int(round(wt))} г")
        if vert:
            hl_parts.append("Вертикальная")

        sp = [
            ["Сенсор", f"{sensor_lbl}" + (f" ({smodel})" if smodel and smodel.lower() not in sensor_lbl.lower() else "")],
            ["DPI / Опрос", f"{int(dpi) if dpi else '—'} DPI · {polling} Гц"],
            ["Вес", f"{wt:.0f} г" if wt else "—"],
            ["Подключение", f"{conn_lbl}" + (f" ({iface})" if iface else "")],
            ["Кнопки / Форма", f"{int(keys) if keys else '—'} кн. · {design or '—'}"],
            ["Питание", power or ("USB" if not is_wl else "—")],
        ]
        if add:
            sp.append(["Дополнительно", add[:200]])
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        base_mk = make_mkey(brand, title, f"{'w' if is_wl else 'c'}|{polling}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": grp, "f2": "Беспроводная" if is_wl else "Проводная",
            "b1": is_wl, "b2": bool(wt and wt <= 65),
            "m1": int(wt) if wt else 95, "m2": polling,
            "c1": sensor_lbl, "c2": f"{wt:.0f} г" if wt else "—", "c3": conn_lbl,
            "c4": f"{polling} Гц · {int(keys) if keys else '?'} кн.",
            "sp": sp,
            "s": [round(sensor_sc, 1), round(score_weight, 1), round(score_conn, 1), round(score_polling, 1),
                  round(score_sw, 1), round(score_bat, 1), round(score_ergo, 1), round(score_build, 1)],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "mice", "title": format_multi_store_title("Мышки ", raw), "icon": "mice",
        "all_main_label": "Все мышки",
        "search_placeholder": "Поиск: PAW3950, 3395, Superlight, Lamzu, VXE, MX Master, 8K, DNS...",
        "score_labels": ["Сенсор и точность", "Лёгкость (вес)", "Беспровод / Tri-Mode", "Частота опроса (Гц)", "Свитчи и клик", "Автономность", "Эргономика / кнопки", "Сборка и бренд"],
        "presets": [
            {"id": "balanced", "label": "Универсальная", "w": [24, 16, 18, 10, 10, 8, 8, 6]},
            {"id": "esports",  "label": "Киберспорт",    "w": [30, 26, 14, 14, 10, 2, 0, 4]},
            {"id": "work",     "label": "Работа / Mac",  "w": [10,  4, 24,  0, 10, 18, 26, 8]},
            {"id": "wireless", "label": "Игры без проводов", "w": [26, 18, 22, 10, 8, 10, 2, 4],
             "constraints": {"b1": True}, "constraint_note": "Только беспроводные мыши"},
            {"id": "ergo",     "label": "Эргономика",    "w": [14,  8, 18,  4, 10, 12, 26, 8]},
        ],
        "segments": [
            {"id": "Ультралёгкие (≤65 г)", "label": "Ультралёгкие ≤65 г"},
            {"id": "Игровые беспроводные", "label": "Игровые беспровод."},
            {"id": "Игровые проводные",    "label": "Игровые провод."},
            {"id": "Офис / Эрго / Вертикальные", "label": "Офис / Эрго"},
            {"id": "Наборы / Прочие",      "label": "Наборы / Прочие"},
        ],
        "budget_chips": [
            {"val": 10000, "label": "до 10k"}, {"val": 20000, "label": "до 20k"},
            {"val": 35000, "label": "до 35k"}, {"val": 60000, "label": "до 60k"}, {"val": 100000, "label": "до 100k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс мыши (0–100)"}, {"id": "m2", "label": "Частота опроса (Гц)"},
            {"id": "m1", "label": "Вес (г)"}, {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Класс", "f2_label": "Связь",
        "b1_label": "Беспроводная", "b2_label": "Лёгкая ≤65 г",
        "grp_label": "Класс", "diamond_group": "Топ-сенсор (3950/3395)",
        "cols": ["Сенсор", "Вес", "Подключение", "Опрос / Кнопки"],
        "color_map": {
            "Топ-сенсор (3950/3395)": "#f59e0b", "Игровая беспроводная": "#7c3aed",
            "Игровая проводная": "#2563eb", "Офис / Эрго": "#10b981", "Прочие": "#94a3b8",
        },
        "flag_text": {
            "sensor_rescued": "Топовый сенсор распознан по известной модели",
            "dpi_unverified": "Высокий DPI на бюджетной мыши без указания реального сенсора",
        },
        "audit_labels": {
            "sensor_rescued": "Сенсоров распознано по модели", "dpi_unverified": "Сомнительных DPI ограничено",
            "duplicates_flagged": "Дублей карточек помечено", "bundles_separated": "Игровых наборов отделено",
            "other_separated": "Трекболов/презентеров отделено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}{audit_c.get('sensor_rescued', 0)} топ-сенсоров распознано · учтены вес и 4K/8K",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("mice", cfg, records, audit)


def analyze_keyboards():
    kaspi_raw = load_raw("keyboards")
    dns_raw = load_extra_store_raws("keyboards")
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
        flags = []

        ktype = gspec(r, "keyboards*type", "Тип клавиатуры", "Тип")
        sw_raw = gspec(r, "keyboards*mechanical switches", "keyboards*type of mechanical keys", "Модель переключателей", "Тип переключателей", "переключател")
        conn = gspec(r, "keyboards*connection", "Тип подключения", "Подключение")
        iface = gspec(r, "keyboards*interface", "Интерфейс подключения")
        keys_raw = gspec(r, "keyboards*number of keys", "Общее количество клавиш", "Количество клавиш")
        wt_raw = gspec(r, "keyboards*weight", "Вес клавиатуры", "Вес", "Вес изделия")
        layout = gspec(r, "keyboards*keyboard layout", "Язык раскладки", "Раскладка")
        low_prof = gspec(r, "keyboards*low-profile keyboard", "Низкопрофильные клавиши", "Низкопрофильная").lower() in ("true", "да", "есть")
        numpad = gspec(r, "keyboards*numpad", "Цифровой блок").lower() in ("true", "да", "есть")
        illum = gspec(r, "keyboards*key illumination", "Подсветка клавиш", "Подсветка").lower() not in ("", "false", "нет")
        gset = gspec(r, "keyboards*game set", "Игровой набор").lower() in ("true", "да", "есть")
        hs_raw = gspec(r, "Hot Swap").lower()
        damp_raw = gspec(r, "Шумоизоляция корпуса").lower()
        kcap_mat = gspec(r, "Материал кейкапов")
        case_mat = gspec(r, "Материал корпуса")
        kb_poll = gspec(r, "Максимальная частота опроса")
        power = gspec(r, "keyboards*power", "Тип питания", "Источник питания")
        wtime = gspec(r, "keyboards*working time", "Время работы")
        add = gspec(r, "keyboards*additionally", "Дополнительно", "Особенности")
        full = f"{title} | {ktype} | {sw_raw} | {iface} | {power} | {kcap_mat} | {case_mat} | {kb_poll} | {add}".lower()

        t_add_low = f"{t_low} | {add.lower()}"
        is_bundle = (
            gset
            or any(k in t_low for k in ("набор", "комплект", "клавиатура + мышь", "с мышью", "combo", "комбо"))
            or bool(re.search(r"\+\s*(?:мыш|коврик)|в\s+комплекте.{0,25}мыш|мыш\w*.{0,20}в\s+комплекте", t_add_low))
        )
        is_acc = (
            any(k in t_low for k in ("кейкап", "keycap", "свитч", "переключател", "нумпад", "numpad", "цифровой блок", "чехол-клавиатура", "чехол с клавиатур", "unifying receiver", "nano receiver"))
            or ktype.strip().lower() in ("цифровой блок", "подставка")
            or bool(re.search(r"^(?:usb[\s\-]?)?(?:ресивер|при[её]мник|донгл|receiver|dongle)\b|\b(?:при[её]мник|ресивер|донгл)\s+(?:для|logitech|unifying|bolt)", t_low))
            or (
                bool(re.search(r"(?:подставка|упор)\s+(?:под|для)\s+(?:запяст|рук)", t_low))
                and not bool(re.search(r"клавиатур\w*.*(?:подставк|упор)", t_low))
            )
        )
        is_main = not (is_bundle or is_acc)
        if is_bundle:
            audit_c["bundles_separated"] += 1
        elif is_acc:
            audit_c["accessories_separated"] += 1

        keys = parse_num(keys_raw)
        wt = parse_weight_g(wt_raw, bare_kg_max=5.0, g_as_kg_below=5.0)
        if wt and (wt < 50 or wt > 4000):
            wt = None

        # Switch class detection (Hall Effect Magnetic > Custom Mech > Standard Mech > Scissor > Membrane)
        is_semi_mech = bool(re.search(r"полумехан|мембранно[\-\s]*механич|механико[\-\s]*мембран|plunger|mem-?chanical", full))
        t_sw_hay = f"{title} | {sw_raw} | {add}".lower()
        explicit_he_override = (not is_semi_mech) and bool(re.search(
            r"магнит\w*\s+(?:переключат|свитч|клавиш|датчик|эффект|клавиатур)|"
            r"magnetic\s*(?:switch|hall|gaming|keyboard)|hall\s*effect|\bhe\b|rapid\s*trigger|"
            r"wooting|drunkdeer|mad60|mad68|win60|win68|hero\s*68|hero\s*75|r86\s*he|"
            r"ace\s*60|ace\s*68|jet\s*75|apex\s*pro|huntsman\s*v3|atk68|rs7|made68|made84",
            t_sw_hay,
        ))
        explicit_mech_override = (not is_semi_mech) and (
            explicit_he_override
            or bool(re.search(
                r"\b(?:red|blue|black|brown|yellow|silver|purple|green)\s+switch|"
                r"\bducky\b|tesla\s*tkl|"
                r"leobog|reaper|graywood|ktt|gateron|akko|hmx|ttc|kailh|holy\s*panda|"
                r"aula\s*f\d|ajazz\s*ak|rainy\s*75|hi75|monsgeek|nuphy|keychron|lofree|"
                r"epomaker|cidoo|yunzii|weikav|furycube|dark\s*project|varmilo|leopold",
                t_sw_hay,
            ))
        )
        is_membrane_type = ("мембран" in ktype.lower()) and not explicit_mech_override
        is_he = (not is_semi_mech) and (not is_membrane_type) and (
            explicit_he_override
            or bool(re.search(
                r"магнит\w*\s+(?:переключат|свитч|клавиш|датчик|эффект|клавиатур)|"
                r"magnetic\s*(?:switch|hall|gaming|keyboard)|hall\s*effect|\bhe\b|rapid\s*trigger|"
                r"wooting|drunkdeer|mad60|mad68|win60|win68|hero\s*68|hero\s*75|r86\s*he|"
                r"ace\s*60|ace\s*68|jet\s*75|apex\s*pro|huntsman\s*v3|atk68|rs7|made68|made84",
                full,
            ))
        )
        sw_kb_hay = f"{title} | {ktype} | {sw_raw} | {add}".lower()
        is_opt = (
            (not is_membrane_type)
            and (not is_semi_mech)
            and (
                "оптомехан" in sw_kb_hay
                or "опто-механ" in sw_kb_hay
                or "optical-mechanical" in sw_kb_hay
                or bool(re.search(r"оптическ\w*\s+(?:переключат|свитч|клавиш)|optical\s*(?:switch|linear|clicky|tactile|red|purple)|light\s*strike|huntsman(?!.*v3)", sw_kb_hay))
            )
        )
        is_custom_mech = (not is_semi_mech) and (not is_membrane_type) and bool(re.search(r"leobog|reaper|graywood|ktt|gateron|akko|hmx|ttc|kailh|holy\s*panda|aula\s*f\d|ajazz\s*ak|rainy\s*75|hi75|monsgeek|nuphy|keychron|lofree|epomaker|cidoo|yunzii|weikav|furycube|dark\s*project|varmilo|leopold|gasket", full))
        is_mech = (not is_semi_mech) and (
            ("механич" in ktype.lower() and not is_membrane_type)
            or explicit_mech_override
            or is_custom_mech or is_he or is_opt
            or (bool(sw_raw) and not is_membrane_type and "мембран" not in sw_raw.lower() and "ножнич" not in sw_raw.lower())
        )
        is_scissor = (
            "ножнич" in ktype.lower()
            or "ножнич" in t_low
            or "scissor" in full
            or "mx keys" in t_low
            or "magic keyboard" in t_low
        )

        if is_he:
            grp, score_sw = "Магнитная (HE)", 98.0
            if "механич" in ktype.lower() or "мембран" in ktype.lower():
                flags.append("magnetic_he_rescued")
                rec_aud("magnetic_he_rescued", title, price, "Обнаружены магнитные свитчи (Hall Effect / Rapid Trigger)")
        elif is_opt:
            grp, score_sw = "Опто-механика", 88.0
        elif is_custom_mech:
            grp, score_sw = "Кастом-механика", 88.0
        elif is_mech:
            grp, score_sw = "Механика", 74.0
        elif is_scissor:
            grp, score_sw = "Ножничная / Low-Profile", 64.0
        else:
            grp, score_sw = "Мембранная", 28.0

        # Customizability (Hot-Swap / Gasket / PBT / Noise damp)
        has_hotswap = (hs_raw in ("есть", "да", "true")) or bool(re.search(r"hot[\s\-]?swap|хот[\s\-]?свап|горяч\w*\s+замен", full)) or is_custom_mech or is_he
        has_gasket = (damp_raw in ("есть", "да", "true")) or bool(re.search(r"gasket|гаскет|шумоизоляц|poron|aula\s*f\d|rainy|hi75|ak820\s*pro|keychron\s*[qv]|wooting\s*80\s*he", full))
        has_pbt = "pbt" in full or is_custom_mech or bool(re.search(r"wooting\s*80\s*he", full))
        score_custom = 25.0
        if has_hotswap:
            score_custom += 32.0
        if has_gasket:
            score_custom += 25.0
        if has_pbt:
            score_custom += 18.0
        score_custom = min(100.0, score_custom)

        # Connection (Tri-mode / 2.4G / BT / Wired)
        is_wl = "беспровод" in conn.lower() or "комбинир" in conn.lower() or any(k in full for k in ("bluetooth", "радиоканал", "2.4", "tri-mode", "wireless"))
        has_bt = "bluetooth" in full
        has_24g = any(k in full for k in ("радиоканал", "2.4", "lightspeed", "slipstream", "dongle"))
        if is_wl and has_bt and has_24g:
            conn_lbl, score_conn = "Tri-Mode (2.4G+BT+USB)", 100.0
        elif is_wl and has_24g:
            conn_lbl, score_conn = "2.4 ГГц + USB", 86.0
        elif is_wl and has_bt:
            conn_lbl, score_conn = "Bluetooth", 78.0
        elif is_wl:
            conn_lbl, score_conn = "Беспроводная", 74.0
        else:
            conn_lbl, score_conn = "Проводная USB", 54.0

        # Form factor & RU layout (75% is 72..85 keys; TKL 80% starts at 86 keys; guard -RU SKU suffixes!)
        has_ru = "рус" in layout.lower() or "кирилл" in full or bool(re.search(r"(?<![a-z0-9\-_])ru(?![a-z0-9\-_])|ru[/\-]en|en[/\-]ru", t_low))
        if keys:
            ff = "100% Full" if keys >= 96 else ("TKL 80%" if keys >= 86 else ("75%" if keys >= 72 else ("65%" if keys >= 65 else "60%")))
        elif numpad:
            ff = "100% Full"
        elif re.search(r"\b75\b|f75|ak820|hi75|k2\b|air75", t_low):
            ff = "75%"
        elif re.search(r"\b60\b|61|mad60|win60", t_low):
            ff = "60%"
        elif re.search(r"\b65\b|68|mad68|win68|atk68", t_low):
            ff = "65%"
        elif re.search(r"\btkl\b|87|f87", t_low):
            ff = "TKL 80%"
        else:
            ff = "Стандарт"
        score_ff = 74.0 + (18.0 if has_ru else 0.0) + (8.0 if ff in ("75%", "TKL 80%", "100% Full") else 0.0)

        # Battery
        mah = parse_int_from(full, r"(\d{4,5})\s*(?:mah|мач)")
        hrs = parse_num(wtime)
        if not is_wl:
            score_bat = 58.0
        elif mah and mah >= 4000:
            score_bat = 96.0
        elif (mah and mah >= 2000) or (hrs and hrs >= 60) or "li-ion" in power.lower() or "аккумулятор" in power.lower():
            score_bat = 84.0
        else:
            score_bat = 56.0

        # Gaming speed (HE Rapid Trigger / 8K polling — decoupled from bare switch type)
        is_8k = bool(re.search(r"8000\s*(?:hz|гц)|\b8k\b|wooting\s*80\s*he", full))
        has_rt = bool(re.search(r"rapid\s*trigger|рапид\s*триггер|snap\s*tap|socd|0[.,]1\s*мм|0[.,]0[1245]\s*мм|wooting|apex\s*pro|huntsman\s*v3", full))
        if is_he and is_8k and has_rt:
            score_game = 100.0
        elif is_he and is_8k:
            score_game = 96.0
        elif is_he and has_rt:
            score_game = 92.0
        elif is_he:
            score_game = 84.0
        elif is_opt and is_8k:
            score_game = 88.0
        elif is_opt:
            score_game = 80.0
        elif is_8k:
            score_game = 78.0
        elif is_mech:
            score_game = 68.0
        else:
            score_game = 32.0

        # Build / materials (CNC alu, weight, knob/screen)
        has_alu = any(k in full for k in ("алюмин", "cnc", "металл", "aluminum", "rainy 75", "hi75", "keychron q", "monsgeek m"))
        has_knob = any(k in full for k in ("энкодер", "колес", "крутилк", "экран", "дисплей", "tft", "oled", "knob"))
        score_build = 48.0
        if has_alu:
            score_build += 28.0
        elif wt and wt >= 800:
            score_build += 18.0
        if has_knob:
            score_build += 14.0
        if illum:
            score_build += 8.0
        score_build = min(100.0, score_build)

        # Typing comfort / quietness
        score_office = 55.0
        if low_prof or is_scissor:
            score_office += 25.0
        if any(k in full for k in ("тихи", "silent", "бесшум", "gasket", "шумоизоляц", "подставк")):
            score_office += 18.0
        if has_ru:
            score_office += 10.0
        score_office = min(100.0, score_office)

        # Segment
        if not is_main:
            seg = "Наборы / Аксессуары"
        elif is_he:
            seg = "Магнитные (HE / Rapid Trigger)"
        elif low_prof or is_scissor:
            seg = "Низкопрофильные / Офис"
        elif is_mech and ff == "100% Full":
            seg = "Механика 100% (Full)"
        elif is_mech:
            seg = "Механика (60–80% / Кастом)"
        else:
            seg = "Мембранные / Офис"

        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, KB_BRANDS)
        is_susp = (not r.get("_ok")) or (brand.lower() == "без бренда" and rev == 0) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if is_he:
            hl_parts.append("Hall Effect")
        if is_8k:
            hl_parts.append("8K Гц")
        if has_alu:
            hl_parts.append("Алюминий")
        elif has_hotswap and is_mech:
            hl_parts.append("Hot-Swap")

        sp = [
            ["Тип и свитчи", f"{grp}" + (f" · {sw_raw}" if sw_raw else "")],
            ["Форм-фактор", f"{ff}" + (f" ({int(keys)} кл.)" if keys else "") + (" · RU" if has_ru else "")],
            ["Подключение", f"{conn_lbl}" + (f" ({iface})" if iface else "")],
            ["Кастом / Материалы", ", ".join(x for x, b in [("Hot-Swap", has_hotswap), ("Gasket/шумка", has_gasket), ("PBT", has_pbt), ("Алюминий", has_alu), ("Энкодер/экран", has_knob)] if b) or "Базовая"],
            ["Вес / Профиль", (f"{int(wt)} г" if wt else "—") + (" · Низкопрофильная" if low_prof else "")],
            ["Питание", (f"{mah} мАч" if mah else (wtime or power or "USB"))],
        ]
        if add:
            sp.append(["Дополнительно", add[:200]])
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        base_mk = make_mkey(brand, title, f"{grp}|{'w' if is_wl else 'c'}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": grp, "f2": ff, "b1": is_wl, "b2": has_ru,
            "m1": int(wt) if wt else 650, "m2": int(keys) if keys else 84,
            "c1": (sw_raw[:22] if sw_raw else grp), "c2": f"{ff}" + (" · RU" if has_ru else ""),
            "c3": conn_lbl, "c4": ("Hot-Swap" if has_hotswap else "Паяные") + (" · Gasket" if has_gasket else ""),
            "sp": sp,
            "s": [round(score_sw, 1), round(score_custom, 1), round(score_conn, 1), round(score_ff, 1),
                  round(score_bat, 1), round(score_game, 1), round(score_build, 1), round(score_office, 1)],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "keyboards", "title": format_multi_store_title("Клавиатуры ", raw), "icon": "keyboards",
        "all_main_label": "Все клавиатуры",
        "search_placeholder": "Поиск: AULA F75, магнитная, Hall Effect, Keychron, NuPhy, Rainy 75, MX Keys, DNS...",
        "score_labels": ["Свитчи и тип", "Кастом (Hot-Swap/Gasket)", "Tri-Mode / Беспровод", "Форм-фактор + RU", "Автономность", "Игры / Rapid Trigger", "Корпус и фишки", "Тишина / комфорт"],
        "presets": [
            {"id": "balanced", "label": "Универсальная", "w": [22, 18, 16, 12, 8, 10, 8, 6]},
            {"id": "esports",  "label": "Киберспорт HE", "w": [28, 10, 10,  6, 4, 34, 6, 2],
             "constraints": {"f1": "Магнитная (HE)"}, "constraint_note": "Только клавиатуры с магнитными свитчами (Hall Effect / Rapid Trigger)"},
            {"id": "custom",   "label": "Кастом / Тайпинг", "w": [22, 30, 14, 8, 6, 2, 14, 4]},
            {"id": "office",   "label": "Офис / Mac / Код", "w": [10, 6, 24, 18, 14, 0, 6, 22]},
            {"id": "gaming",   "label": "Игры + Работа", "w": [22, 16, 18, 12, 8, 14, 6, 4]},
        ],
        "segments": [
            {"id": "Магнитные (HE / Rapid Trigger)", "label": "Магнитные HE"},
            {"id": "Механика (60–80% / Кастом)",     "label": "Механика 60–80%"},
            {"id": "Механика 100% (Full)",           "label": "Механика 100%"},
            {"id": "Низкопрофильные / Офис",         "label": "Low-Profile / Офис"},
            {"id": "Мембранные / Офис",              "label": "Мембранные"},
            {"id": "Наборы / Аксессуары",            "label": "Наборы / Аксесс."},
        ],
        "budget_chips": [
            {"val": 15000, "label": "до 15k"}, {"val": 30000, "label": "до 30k"},
            {"val": 50000, "label": "до 50k"}, {"val": 90000, "label": "до 90k"}, {"val": 150000, "label": "до 150k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс клавиатуры (0–100)"}, {"id": "m1", "label": "Вес корпуса (г)"},
            {"id": "m2", "label": "Кол-во клавиш"}, {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Тип свитчей", "f2_label": "Форм-фактор",
        "b1_label": "Беспроводная", "b2_label": "Рус. раскладка",
        "grp_label": "Тип", "diamond_group": "Магнитная (HE)",
        "cols": ["Свитчи", "Формат", "Подключение", "Кастом"],
        "color_map": {
            "Магнитная (HE)": "#f59e0b", "Кастом-механика": "#7c3aed", "Опто-механика": "#ec4899",
            "Механика": "#2563eb", "Ножничная / Low-Profile": "#10b981", "Мембранная": "#94a3b8",
        },
        "flag_text": {
            "magnetic_he_rescued": "Обнаружены магнитные свитчи (Hall Effect / Rapid Trigger)",
        },
        "audit_labels": {
            "magnetic_he_rescued": "Магнитных HE распознано", "duplicates_flagged": "Дублей карточек помечено",
            "bundles_separated": "Наборов отделено", "accessories_separated": "Кейкапов/аксессуаров отделено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}{audit_c.get('magnetic_he_rescued', 0)} магнитных HE найдено · учтены Hot-Swap, Gasket, Tri-Mode",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("keyboards", cfg, records, audit)


_HP_NON_HOUR_UNITS_RE = re.compile(r"мач|mah|\b(?:г|гр|кг|мм|см|м|%|дб|ом|гц|вт|w|дн(?:ей|я)?)\b", re.I)
_HP_HOUR_VALUE_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*[-\s]?(?:ч(?:ас(?:а|ов|оа|овое)?)?\.?|h)(?![а-яa-z])",
    re.I,
)
_HP_MIN_VALUE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:мин(?:ут(?:а|ы)?)?\.?)(?![а-яa-z])", re.I)
_HP_BARE_NUM_RE = re.compile(
    r"^\s*(?:(?:до|от)\s*)?(\d+(?:[.,]\d+)?)(?:\s*(?:[-–—+]|до)\s*\d+(?:[.,]\d+)?)?\+?\s*$",
    re.I,
)
_HP_STANDBY_CLAUSE_RE = re.compile(r"ожидани|standby|\bвремя\s+зарядк|\bскорость\s+зарядк|\bполная\s+зарядк|\bч\.?\s+зарядк", re.I)
_HP_INLINE_STANDBY_RE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:ч(?:ас(?:а|ов)?)?\.?|мин(?:ут)?\.?|дн(?:ей|я)?)\s+в\s+режиме\s+ожидания", re.I)


def _parse_headphone_hours(op_raw: str) -> float | None:
    """Extract active battery hours from op_raw, ignoring standby, charging duration, mAh/grams, and model digits."""
    if not op_raw:
        return None
    txt = _HP_INLINE_STANDBY_RE.sub(" ", str(op_raw).strip())
    low = txt.lower().replace("ё", "е")
    if not low or re.fullmatch(r"(?:не\s+огранич\w*|нет|—|-|none|no|0)", low):
        return None
    parts = re.split(r"(?:(?<!\d),|,(?!\d)|[;\n]+|\.(?=\s|$)|\s+(?:и|and)\s+)", txt)
    hour_candidates: list[float] = []
    min_candidates: list[float] = []
    for part in parts:
        pl = part.lower().replace("ё", "е").strip()
        if not pl or _HP_STANDBY_CLAUSE_RE.search(pl):
            continue
        if _HP_NON_HOUR_UNITS_RE.search(pl) and not _HP_HOUR_VALUE_RE.search(pl) and not _HP_MIN_VALUE_RE.search(pl):
            continue
        for m in _HP_HOUR_VALUE_RE.finditer(pl):
            val = float(m.group(1).replace(",", "."))
            if val > 0:
                hour_candidates.append(val)
        if not hour_candidates:
            for m in _HP_MIN_VALUE_RE.finditer(pl):
                val = float(m.group(1).replace(",", ".")) / 60.0
                if val > 0:
                    min_candidates.append(val)
    if hour_candidates:
        hrs = hour_candidates[0]
    elif min_candidates:
        hrs = min_candidates[0]
    else:
        bm = _HP_BARE_NUM_RE.match(low)
        if not bm:
            return None
        hrs = float(bm.group(1).replace(",", "."))
    if hrs <= 0 or hrs > 200:
        return None
    return round(hrs, 1)


def analyze_headphones():
    kaspi_raw = load_raw("headphones")
    dns_raw = load_extra_store_raws("headphones")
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

        form = gspec(r, "headphones*form", "Тип конструкции", "Тип наушников", "Вид")
        htype = gspec(r, "headphones*type", "Тип излучателей", "Тип")
        purp = gspec(r, "headphones*purpose", "Назначение")
        if not purp and gspec(r, "Игровые наушники").lower() in ("да", "есть", "true"):
            purp = "игровые"
        conn = " ".join(filter(None, [
            gspec(r, "headphones*connection", "Способ передачи сигнала", "Тип соединения", "Тип подключения", "Подключение"),
            gspec(r, "Тип беспроводного подключения", "Интерфейс беспроводного подключения"),
        ]))
        acoust = gspec(r, "headphones*acoustic design type", "Тип акустического оформления", "Тип акустического")
        anc_raw = gspec(r, "headphones*active noise cancellation system", "Система активного шумоподавления", "Активное шумоподавление")
        imp_raw = gspec(r, "headphones*impedance", "Сопротивление (импеданс) (Ом)", "Сопротивление", "Импеданс")
        wt_raw = gspec(r, "headphones*weight", "Вес", "Вес изделия")
        op_raw = gspec(r, "headphones*operation time", "Время работы (с зарядным кейсом)", "Время работы на одном заряде", "Время автономной работы", "Время работы")
        hires = gspec(r, "headphones*hires audio", "Hi-Res Audio").lower() in ("true", "да", "есть")
        mic = gspec(r, "headphones*microphone", "Микрофон").lower() in ("true", "да", "есть")
        jack = gspec(r, "headphones*headphone jack", "Разъем для подключения к устройству", "Разъем наушников")
        chg = gspec(r, "headphones*charging connector", "Разъем для зарядки")
        codecs_raw = gspec(r, "Поддержка кодеков")
        bt_ver = gspec(r, "Версия Bluetooth")
        ipx_raw = gspec(r, "Влагозащищенный корпус")
        fold_raw = gspec(r, "Складные")
        feats = " | ".join(filter(None, [
            gspec(r, "headphones*construction features", "Особенности конструкции"),
            ("Складные" if fold_raw.lower() in ("да", "есть", "true") else ""),
            ("Влагозащита" if ipx_raw.lower() in ("да", "есть", "true") else ""),
            (f"Bluetooth {bt_ver}" if bt_ver else ""),
            codecs_raw,
        ]))
        add = gspec(r, "headphones*additional information", "Дополнительно")
        full = f"{title} | {form} | {htype} | {purp} | {conn} | {acoust} | {feats} | {add}".lower()

        # Replica / counterfeit detector (split hardware vs price anomalies so price NEVER mutates s[])
        is_hw_replica = False
        is_price_replica = False
        if re.search(r"airpods|air\s*pods|\bpods\s*pro\b", t_low) and "earpods" not in t_low:
            if b_low != "apple":
                is_hw_replica = True
            elif price < 40000:
                is_price_replica = True
        elif re.search(r"marshall\s*(major|monitor|minor|motif)", t_low):
            if b_low != "marshall":
                is_hw_replica = True
            elif price < 25000:
                is_price_replica = True
        elif re.search(r"wh-1000xm|wf-1000xm", t_low):
            if b_low != "sony":
                is_hw_replica = True
            elif price < 45000:
                is_price_replica = True
        elif re.search(r"реплик|копия|люкс\s*копия|1:1|люкс\s*качество", t_low):
            is_hw_replica = True
        is_replica = is_hw_replica or is_price_replica
        if is_replica:
            flags.append("replica_suspected")
            rec_aud("replica_suspected", title, price, "Признаки реплики/копии бренда по цене или продавцу")

        # Separate accessories / earpads / stands / speaker or tablet bundles / replacement frames / BT adapters
        is_acc = (
            any(k in t_low for k in ("амбушюр", "чехол для", "кейс для", "кабель для", "насадки для", "сменная оправа", "аудиоочк", "replacement kit"))
            or bool(re.search(
                r"(?:подставка|держатель)\s+для\s+наушник|^подставка\b|"
                r"\+\s*(?:портативн\w*\s+колонк|jbl\s*go\s*4|колонк\w*|honor\s+pad|redmi\s+pad|xiaomi\s+pad|mi\s+pad|galaxy\s+tab|ipad|huawei\s+matepad|lenovo\s+tab|планшет)|"
                r"\bkz-az\d+\b|\bадаптер\s+(?:черный|белый|bluetooth|bt)\b",
                t_low,
            ))
        )
        is_main = not is_acc
        if is_acc:
            audit_c["accessories_separated"] += 1

        is_wl = "беспровод" in conn.lower() or "радиоканал" in conn.lower() or "bluetooth" in full or "tws" in full or "2.4" in full or "airpods max" in t_low
        is_wired_studio_non_anc = bool(re.search(
            r"dt\s*(?:770|880|990|700|900|1990)|hd\s*25\b|hd\s*(?:560|600|650|660|800)|"
            r"ath-m(?:20|30|40|50)x|cloud\s*stinger\s*2\s*wired",
            t_low,
        ))
        anc_raw_low = anc_raw.strip().lower()
        known_anc_model = bool(re.search(
            r"airpods\s*(?:pro|max|4\s*active)|wh-1000xm|wf-1000xm|"
            r"quietcomfort|qc\s*ultra|momentum\s*[34]|freebuds\s*pro|"
            r"cmf\s*buds\s*2\s*pro|redmi\s*buds\s*[3456]\s*pro|"
            r"(?:samsung|galaxy)[\w\s\-]{0,20}(?:buds\s*[23]\s*pro|buds3\s*pro)|"
            r"space\s*(?:q45|one)|liberty\s*4|wh950nb",
            t_low,
        ))
        if (not is_wl) and (is_wired_studio_non_anc or "arctis nova pro" in t_low):
            has_anc = False
        elif anc_raw_low in ("true", "да", "есть"):
            has_anc = True
        elif anc_raw_low in ("false", "нет", "0", "no", "отсутствует"):
            if is_wl and known_anc_model and "arctis nova pro" not in t_low:
                has_anc = True
                flags.append("anc_rescued")
                audit_c["anc_rescued"] = audit_c.get("anc_rescued", 0) + 1
            else:
                has_anc = False
        else:
            anc_hay = re.sub(
                r"пассивн\w*\s+шумоподав\w*|шумоподав\w*\s+микрофон\w*|микрофон\w*\s+с\s+шумоподав\w*|интеллектуальн\w*\s+шумоподав\w*|\benc\b",
                " ",
                t_low if not is_wl else full,
            )
            has_anc = (is_wl and known_anc_model) or bool(re.search(
                r"\banc\b|активн\w*\s+шумоподав|active\s*noise",
                anc_hay,
            ))
        has_24g = bool(re.search(r"2\.4\s*(?:ghz|ггц)|радиоканал|lightspeed|slipstream|hyperspeed|донгл|dongle", full))
        is_gaming = "игров" in purp.lower() or bool(re.search(
            r"hyperx|cloud\s*(?:ii|iii|alpha|stinger|flight|core|mix|orbit|revolver)|"
            r"arctis|blackshark|barracuda|g\s*pro\s*x|g435|g733|virtuoso|hs80|rog\s*delta|pelta|maxwell|gaming",
            t_low,
        ))
        is_open = "открыт" in acoust.lower() or bool(re.search(r"hd\s*6\d0|hd\s*560|dt\s*990|dt\s*1990|sundara|edition\s*xs|ananda|k702|k712|shp9500|x2hr", t_low))
        is_explicit_in_ear = (
            any(k in form.lower() for k in ("внутриканальн", "вкладыш"))
            or any(k in t_low for k in ("earbud", "in-ear", "tws", "freebuds", "wf-1000", "galaxy buds", "airpods pro", "airpods 4", "airpods 3", "airpods 2"))
        )
        is_over_ear = (not is_explicit_in_ear) and (
            any(k in form.lower() for k in ("полноразмерн", "охватывающ", "накладн", "мониторн"))
            or "airpods max" in t_low or "wh-1000" in t_low or "momentum 4" in t_low
            or ("quietcomfort" in t_low and "earbud" not in t_low)
        )
        is_in_ear = is_explicit_in_ear or ((not is_over_ear) and ("tws" in full or "buds" in t_low or ("airpods" in t_low and "airpods max" not in t_low) or "freebuds" in t_low))

        # Clean Segment classification
        if not is_main:
            seg = "Аксессуары"
        elif is_gaming:
            seg = "Игровые гарнитуры"
        elif is_in_ear and is_wl:
            seg = "TWS (беспроводные)"
        elif is_in_ear and not is_wl:
            seg = "IEM / Проводные"
        elif is_over_ear and not is_wl:
            seg = "Студийные / Проводные"
        else:
            seg = "Полноразмерные BT / ANC"

        grp = seg

        # 1. Audio class & acoustic tier (prevent budget Baseus/Remax from beating Sony XM5 / Sennheiser / AirPods Pro!)
        FLAGSHIP_AUDIO_RE = re.compile(
            r"wh-1000xm[456]|wf-1000xm[456]|mdr-mv1|airpods\s*(?:pro\s*\(?\s*[23]|max)|quietcomfort|qc\s*ultra|"
            r"momentum\s*[34]|hd\s*(560|600|650|660|800)|ie\s*[2369]00|dt\s*(770|880|990|700|900|1990)|"
            r"ath-m50x|ath-r70x|sundara|edition\s*xs|ananda|arya|audeze\s*maxwell|bathys|px[78]|"
            r"beoplay|eah-az(80|100)|(?:samsung|galaxy)[\w\s\-]{0,20}(?:buds\s*3\s*pro|buds3\s*pro)|freebuds\s*pro\s*[34]|arctis\s*nova\s*pro|"
            r"g\s*pro\s*x\s*2|moondrop\s*(blessing|dusk|kato|variation)|truthear\s*(nova|hexa)|simgot\s*supermix",
            re.I,
        )
        MID_AUDIO_RE = re.compile(
            r"soundcore\s*(liberty|space|q[34]5)|edifier\s*(wh950|stax|neobuds)|marshall|jbl\s*(tour|live|tune)|"
            r"nothing\s*ear|oneplus\s*buds\s*pro|xiaomi\s*buds\s*[45]|airpods\s*[34]|beats\s*(studio|fit)|"
            r"hyperx\s*cloud|blackshark\s*v2\s*pro|moondrop|fiio|shure|akg|koss|grado|technics|jabra\s*elite",
            re.I,
        )
        is_flagship_audio = bool(FLAGSHIP_AUDIO_RE.search(t_low)) and not is_hw_replica
        is_mid_audio = bool(MID_AUDIO_RE.search(t_low)) and not is_hw_replica
        is_budget_brand = b_low in ("baseus", "ugreen", "qcy", "remax", "hoco", "borofone", "haylou", "lenovo", "redmi", "realme", "cmf", "anker") and not is_mid_audio

        has_ldac = bool(re.search(r"ldac|lhdc|aptx\s*lossless|aptx\s*adaptive|aptx\s*hd", full))
        is_planar = bool(re.search(r"планар|planar|магнитопланар|изодинам|hifiman|audeze|s12\s*pro", full))
        is_hybrid = bool(re.search(r"арматур|balanced\s*armature|гибрид|2dd|1dd\+|\b\d+ba\b", full))

        if is_hw_replica:
            score_audio = 15.0
        elif is_flagship_audio or is_planar:
            score_audio = 96.0 if (is_planar or has_ldac or is_open or "xm5" in t_low or "xm6" in t_low or "max" in t_low or "ultra" in t_low or "momentum 4" in t_low) else 92.0
        elif is_mid_audio or (b_low in AUDIOPHILE_BRANDS and not is_budget_brand):
            score_audio = min(86.0, 76.0 + (8.0 if (has_ldac or hires) else 0.0) + (6.0 if (is_hybrid or is_open) else 0.0))
        elif b_low in AUDIO_BRANDS and not is_budget_brand:
            score_audio = min(76.0, 66.0 + (7.0 if (has_ldac or hires) else 0.0))
        elif is_budget_brand:
            score_audio = min(68.0, 58.0 + (6.0 if (has_ldac or hires) else 0.0))
        else:
            score_audio = min(56.0, 44.0 + (6.0 if (has_ldac or hires) else 0.0))

        # 2. ANC & isolation (real acoustic tiering!)
        if has_anc and not is_hw_replica:
            if is_flagship_audio:
                score_anc = 98.0
            elif is_mid_audio or any(k in t_low for k in ("space q45", "space one", "liberty 4", "wh950nb", "freebuds", "buds pro", "airpods 4 active")):
                score_anc = 85.0
            elif is_budget_brand or b_low in AUDIO_BRANDS:
                score_anc = 70.0
            else:
                score_anc = 56.0
        elif is_open:
            score_anc = 25.0
        elif "закрыт" in acoust.lower() or is_in_ear:
            score_anc = 46.0
        else:
            score_anc = 36.0

        # 3. Battery (wired headphones have no battery; reject mAh / grams / standby / >200h outliers)
        hrs = _parse_headphone_hours(op_raw) if is_wl else None
        if is_wl and op_raw and hrs is None and re.search(r"\d", op_raw):
            flags.append("battery_outlier_ignored")
        if not is_wl:
            score_bat = 74.0
        elif hrs:
            if is_in_ear:
                if hrs <= 10.0:
                    score_bat = min(92.0, max(35.0, (hrs / 8.0) * 78.0))
                else:
                    score_bat = min(98.0, max(25.0, (hrs / 38.0) * 95.0))
            else:
                score_bat = min(98.0, max(25.0, (hrs / 70.0) * 95.0))
        else:
            score_bat = 52.0
        if "type-c" in chg.lower() or "usb-c" in full:
            score_bat = min(100.0, score_bat + 4.0)
        if "micro-usb" in chg.lower():
            score_bat = max(20.0, score_bat - 12.0)

        # 4. Connection & latency
        has_mp = bool(re.search(r"multipoint|мультипоинт|двумя\s*устройств", full)) or is_flagship_audio
        has_bt53 = bool(re.search(r"bluetooth\s*5\.[34]|bt\s*5\.[34]", full)) or is_flagship_audio
        if has_24g and is_wl:
            conn_lbl, score_conn = "2.4 ГГц + BT", 96.0
        elif is_wl:
            conn_lbl = "Bluetooth" + (" 5.3+" if has_bt53 else "")
            score_conn = 70.0 + (10.0 if has_bt53 else 0.0) + (10.0 if has_mp else 0.0) + (6.0 if "3.5" in jack else 0.0)
        else:
            conn_lbl = "Провод " + ("USB" if "usb" in jack.lower() else "3.5/6.3mm")
            score_conn = 78.0 if ("отсоединяем" in full or "mmcx" in full or "2-pin" in full or is_flagship_audio) else 64.0
        score_conn = min(100.0, score_conn)

        # 5. Mic & calls (infer mic on known TWS/BT models when Shop.kz/Technodom omit the field)
        mic_raw_low = gspec(r, "headphones*microphone", "Микрофон").strip().lower()
        if not mic and mic_raw_low not in ("false", "нет", "0", "no", "отсутствует"):
            if (is_in_ear and is_wl) or (is_wl and is_flagship_audio) or is_gaming or bool(re.search(
                r"airpods|galaxy\s*buds|freebuds|wf-1000|wh-1000|quietcomfort|qc\s*ultra|"
                r"momentum\s*[34]|soundcore|liberty|space\s*(?:q45|one)|enco\s*buds|redmi\s*buds|cmf\s*buds|nothing\s*ear",
                t_low,
            )):
                mic = True
                flags.append("mic_inferred")
        score_mic = 25.0 if not mic else (90.0 if (is_flagship_audio and is_wl) else (86.0 if (is_gaming or "выдвижн" in full or "съемн" in full) else (76.0 if (is_mid_audio or has_anc) else 58.0)))

        # 6. Comfort & build
        wt = parse_weight_g(wt_raw, bare_kg_max=5.0, g_as_kg_below=1.0)
        has_ipx = bool(re.search(r"ip[x56]\d|влагозащит|водозащит", full)) or (is_in_ear and is_flagship_audio)
        score_comf = 78.0 if is_flagship_audio else (68.0 if is_mid_audio else 56.0)
        if is_in_ear and has_ipx:
            score_comf += 14.0
        if is_over_ear and wt and wt <= 285:
            score_comf += 10.0
        if any(k in full for k in ("складн", "велюр", "кожа", "памятью", "металл", "алюмин")):
            score_comf += 10.0
        score_comf = min(100.0, score_comf)

        # 7. Acoustics & driver
        imp = parse_num(imp_raw)
        if is_planar:
            score_drv = 100.0
        elif is_flagship_audio:
            score_drv = 95.0 if is_open else 90.0
        elif is_open and b_low in AUDIOPHILE_BRANDS:
            score_drv = 94.0
        elif is_hybrid:
            score_drv = 84.0
        elif is_mid_audio:
            score_drv = 78.0
        elif imp and imp >= 80:
            score_drv = 84.0
        elif is_budget_brand:
            score_drv = 62.0
        else:
            score_drv = 50.0

        # 8. Features & ecosystem
        score_feat = 76.0 if is_flagship_audio else (62.0 if is_mid_audio else 45.0)
        if has_mp:
            score_feat += 10.0
        if any(k in full for k in ("пространств", "spatial", "dolby", "приложен", "эквалайзер", "беспроводная зарядка")):
            score_feat += 14.0
        score_feat = min(100.0, score_feat)

        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, AUDIO_BRANDS)
        is_susp = is_replica or (not r.get("_ok")) or (brand.lower() == "без бренда" and rev == 0) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if has_anc:
            hl_parts.append("ANC")
        if has_ldac:
            hl_parts.append("LDAC/aptX")
        elif hires:
            hl_parts.append("Hi-Res")
        if is_planar:
            hl_parts.append("Планар")
        if has_24g:
            hl_parts.append("2.4 ГГц")

        hrs_disp = (f"{hrs:g} ч (наушн.)" if (hrs and is_in_ear and hrs <= 10.0) else (f"{int(hrs)} ч" if hrs else ("Проводные" if not is_wl else "—")))
        sp = [
            ["Формат и акустика", f"{form or seg}" + (f" · {acoust}" if acoust else "")],
            ["Подключение", f"{conn_lbl}" + (f" · {jack}" if jack else "")],
            ["Шумоподавление", "Активное (ANC)" if has_anc else "Пассивное / нет"],
            ["Автономность / Зарядка", hrs_disp + (f" · {chg}" if chg else "")],
            ["Импеданс / Вес", (f"{int(imp)} Ом" if imp else "—") + (f" · {int(wt)} г" if wt else "")],
            ["Hi-Res / Микрофон", ("Hi-Res" if hires else "Стандарт") + (" · Микрофон" if mic else "")],
        ]
        if add:
            sp.append(["Дополнительно", add[:120]])
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        base_mk = make_mkey(brand, title, f"{seg}|{'a' if has_anc else 'n'}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": seg, "f2": "Беспроводные" if is_wl else "Проводные",
            "b1": has_anc, "b2": bool(has_ldac or hires or is_planar),
            "m1": int(hrs) if hrs else 0, "m2": int(imp) if imp else 32,
            "c1": "ANC" if has_anc else (acoust[:16] if acoust else "Без ANC"),
            "c2": f"{int(hrs)} ч" if hrs else ("Провод" if not is_wl else "—"),
            "c3": conn_lbl, "c4": "LDAC/Hi-Res" if (has_ldac or hires) else (form[:16] if form else "—"),
            "sp": sp,
            "s": [round(score_audio, 1), round(score_anc, 1), round(score_bat, 1), round(score_conn, 1),
                  round(score_mic, 1), round(score_comf, 1), round(score_drv, 1), round(score_feat, 1)],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "headphones", "title": format_multi_store_title("Наушники ", raw), "icon": "headphones",
        "all_main_label": "Все наушники",
        "search_placeholder": "Поиск: AirPods, Sony XM5, Sennheiser, Beyerdynamic, Soundcore, Moondrop, ANC, LDAC, DNS...",
        "score_labels": ["Аудиокласс / кодеки", "Шумоподавление (ANC)", "Автономность", "Связь / 2.4 ГГц", "Микрофон / звонки", "Комфорт / IPX", "Драйвер / сцена", "Фишки / экосистема"],
        "presets": [
            {"id": "balanced",  "label": "Универсальные", "w": [24, 16, 14, 12, 8, 10, 10, 6]},
            {"id": "commute",   "label": "Город / ANC",   "w": [18, 30, 18, 12, 8,  8,  0, 6],
             "constraints": {"b1": True}, "constraint_note": "Только модели с активным шумоподавлением (ANC)"},
            {"id": "audiophile","label": "Аудиофил",      "w": [34,  0,  4, 10, 0, 12, 36, 4]},
            {"id": "gaming",    "label": "Игры / Discord","w": [16,  6, 12, 24, 24, 12, 4, 2],
             "constraints": {"f1": "Игровые гарнитуры"}, "constraint_note": "Только игровые гарнитуры с микрофоном и низкой задержкой"},
            {"id": "sport",     "label": "TWS / Спорт",   "w": [16, 16, 22, 14, 10, 18, 0, 4],
             "constraints": {"f1": "TWS (беспроводные)"}, "constraint_note": "Только беспроводные TWS-наушники"},
        ],
        "segments": [
            {"id": "TWS (беспроводные)",      "label": "TWS"},
            {"id": "Полноразмерные BT / ANC", "label": "Полноразмер. BT"},
            {"id": "Игровые гарнитуры",       "label": "Игровые"},
            {"id": "Студийные / Проводные",   "label": "Студийные"},
            {"id": "IEM / Проводные",         "label": "IEM / Провод."},
            {"id": "Аксессуары",              "label": "Аксессуары"},
        ],
        "budget_chips": [
            {"val": 15000, "label": "до 15k"}, {"val": 35000, "label": "до 35k"},
            {"val": 70000, "label": "до 70k"}, {"val": 130000, "label": "до 130k"}, {"val": 250000, "label": "до 250k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс наушников (0–100)"}, {"id": "m1", "label": "Автономность (ч)"},
            {"id": "m2", "label": "Импеданс (Ом)"}, {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Формат", "f2_label": "Подключение",
        "b1_label": "С ANC", "b2_label": "Hi-Res / LDAC / Планар",
        "grp_label": "Формат", "diamond_group": "Студийные / Проводные",
        "cols": ["ANC / Акустика", "Батарея", "Связь", "Кодек / Класс"],
        "color_map": {
            "TWS (беспроводные)": "#2563eb", "Полноразмерные BT / ANC": "#7c3aed",
            "Игровые гарнитуры": "#10b981", "Студийные / Проводные": "#f59e0b",
            "IEM / Проводные": "#ec4899", "Аксессуары": "#94a3b8",
        },
        "flag_text": {
            "replica_suspected": "Подозрение на реплику/копию (несоответствие бренда или цены)",
            "battery_outlier_ignored": "Некорректная автономность в карточке (мАч / ожидание / >200 ч) — отброшено",
            "mic_inferred": "Наличие микрофона определено по классу/модели TWS/BT",
        },
        "audit_labels": {
            "replica_suspected": "Подозрений на реплики отсеяно", "duplicates_flagged": "Дублей карточек помечено",
            "accessories_separated": "Амбушюр/аксессуаров отделено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}{audit_c.get('replica_suspected', 0)} реплик отсеяно · разделены TWS, ANC, IEM, студия и игры",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("headphones", cfg, records, audit)


TMR_MODELS = re.compile(r"\btmr\b|cyclone\s*2|tarantula|blitz\s*2|ultimate\s*2(?!\.\d)\b|vader\s*5|apex\s*5|g7\s*pro|kk3\s*max", re.I)
HALL_MODELS = re.compile(r"hall\s*effect|холл|super\s*nova|vader\s*[34]|apex\s*[34]|direwolf|g7\s*(se|he)|nova\s*lite|kaleid|g8\s*galileo|ultimate\s*2c|ultimate\s*c|easysmx\s*(x05|x10|x15|x20|d05|m15)|machenike\s*g[35]|gulikit|kingkong|kk[23]|manba\s*one|thunderobot\s*g|rainbow\s*2|mobapad|mamba", re.I)
_BUDGET_CTRL_BRANDS = frozenset({
    "ipega", "defender", "sven", "gembird", "trust", "canyon", "havit",
    "genius", "ritmix", "dexp", "aceline", "oklick", "exegate", "crown",
    "cbr", "borofone", "hoco",
})
_CYR_HOMOGLYPHS = str.maketrans({
    "а": "a", "с": "c", "е": "e", "о": "o", "р": "p", "т": "t", "х": "x",
    "А": "A", "С": "C", "Е": "E", "О": "O", "Р": "P", "Т": "T", "Х": "X",
})

def analyze_controllers():
    kaspi_raw = load_raw("controllers")
    dns_raw = load_extra_store_raws("controllers")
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
        subcat = str(r.get("subcat") or "")
        title = str(r.get("title") or "")
        brand = str(r.get("brand") or "")
        t_low = title.lower()
        b_low = brand.lower()
        flags = []

        ctype = gspec(r, "controllers*controller type", "Тип контроллера", "Тип")
        dev_type = gspec(r, "Тип устройства")
        stick_type = gspec(r, "Тип стиков")
        conn = " ".join(filter(None, [
            gspec(r, "controllers*connection", "Тип подключения", "Подключение"),
            gspec(r, "Интерфейс беспроводного подключения"),
        ]))
        vib = gspec(r, "controllers*vibration", "Виброотдача").lower() in ("true", "да", "есть")
        compat = gspec(r, "controllers*compatibility", "Поддерживаемые платформы", "Совместимость")
        btns_raw = gspec(r, "controllers*buttons number", "Количество кнопок")
        power = gspec(r, "controllers*power", "controllers*powering the device", "Питание", "Емкость аккумулятора")
        sensors_raw = gspec(r, "Встроенные датчики")
        feats = " | ".join(filter(None, [
            gspec(r, "controllers*features", "Особенности"),
            ("Доп. лепестки" if gspec(r, "Дополнительные лепестки").lower() in ("да", "есть", "true") else ""),
            ("Адаптивные триггеры" if gspec(r, "Адаптивные триггеры").lower() in ("да", "есть", "true") else ""),
            ("Док-станция" if gspec(r, "Док-станция в комплекте").lower() in ("да", "есть", "true") else ""),
            sensors_raw if sensors_raw.lower() not in ("", "нет", "false") else "",
        ]))
        wheel_d = gspec(r, "controllers*steering wheel diameter", "Диаметр руля")
        full = f"{title} | {ctype} | {conn} | {compat} | {feats}".lower()
        t_lat = t_low.translate(_CYR_HOMOGLYPHS)
        full_lat = full.translate(_CYR_HOMOGLYPHS)

        # Replica knockoff DualShock 3/4 / DualSense / Xbox guard (split hardware vs price so price NEVER mutates s[])
        is_hw_replica = False
        is_price_replica = False
        sony_ok = b_low in ("sony", "playstation", "siee", "sony interactive")
        if re.search(r"dualshock\s*(?:[34]|v2|wireless)|ps3|ps4", t_lat):
            if (not sony_ok) and (b_low not in CTRL_BRANDS or b_low == "без бренда"):
                is_hw_replica = True
            elif (price < 12000) or ((not sony_ok) and price < 16000):
                is_price_replica = True
        elif re.search(r"dualsense", t_low):
            if not sony_ok:
                is_hw_replica = True
            elif price < 25000:
                is_price_replica = True
        elif re.search(r"xbox\s*(series|one|wireless)", t_low) and b_low not in ("microsoft", "xbox", "gamesir", "razer", "powera", "8bitdo", "turtle beach", "nacon", "scuf", "hori") and price < 20000:
            is_price_replica = True
        is_replica = is_hw_replica or is_price_replica
        if is_replica:
            flags.append("replica_suspected")
            rec_aud("replica_suspected", title, price, "Подозрение на неоригинальную копию DualShock/DualSense/Xbox")

        is_wheel = (
            (subcat == "Руль")
            or "руль" in ctype.lower()
            or "руль" in t_low
            or bool(wheel_d)
            or any(k in t_low for k in ("g29", "g920", "g923", "moza", "thrustmaster t", "pxn v", "педал", "кпп", "shifter", "wheelbase", "рулев", "simagic", "handbrake", "hydraulic"))
        )
        is_flight = "джойстик" in ctype.lower() and any(k in full for k in ("авиа", "hotas", "штурвал", "flight", "vkb", "t.16000", "warthog"))
        is_mobile = any(k in t_low for k in ("backbone", "kishi", "g8", "x2s", "x2 pro", "x3", "телескоп", "для смартфона", "для телефона", "триггер", "кулер"))
        is_acc = (
            any(k in t_low for k in ("накладк", "насадки", "чехол", "стикер", "триггеры для pubg", "напальчник", "крепление", "подставка для руля", "кокпит", "haptic control box", "mounting brackets"))
            or dev_type.strip().lower() in ("зарядное устройство", "подставка", "крепление")
            or t_low.startswith("приставк")
            or bool(re.search(r"зарядн\w*\s+устройств|зарядн\w*\s+станц|подставк\w*\s+для\s+клавиатур|игров\w*\s+приставк|клавиатур\w*\s+(?:с|\+|и)\s+мыш|inversion\s*kit|набор\s+для\s+смены\s+типа\s+креплен", t_low))
        )
        is_main = not (is_acc or is_wheel or is_flight)
        if is_wheel or is_flight:
            audit_c["wheels_separated"] += 1
        elif is_acc:
            audit_c["accessories_separated"] += 1

        # Sticks & Triggers (TMR > Hall Effect > DualSense Adaptive > Official OEM > Generic)
        stick_low = stick_type.lower()
        factory_tmr = "tmr" in stick_low
        factory_hall = factory_tmr or ("холл" in stick_low) or ("hall" in stick_low)
        is_tmr = factory_tmr or bool(TMR_MODELS.search(full_lat))
        is_hall = factory_hall or bool(HALL_MODELS.search(full)) or bool(HALL_MODELS.search(full_lat)) or is_tmr
        is_dualsense = "dualsense" in t_lat and not is_hw_replica
        is_official_xbox = (b_low in ("microsoft", "xbox") or "xbox" in t_lat) and not is_hw_replica and b_low in CTRL_BRANDS
        is_switch_pro = "nintendo" in b_low and "pro" in t_lat

        if is_tmr:
            stick_lbl, score_stick = "TMR стики (топ анти-дрифт)", 100.0
            if not factory_tmr:
                flags.append("hall_tmr_rescued")
                rec_aud("hall_tmr_rescued", title, price, "Обнаружены TMR-стики нового поколения (нулевой дрифт)")
        elif is_hall:
            stick_lbl, score_stick = "Hall-Effect (анти-дрифт)", 92.0
            if not factory_hall:
                flags.append("hall_tmr_rescued")
                rec_aud("hall_tmr_rescued", title, price, "Обнаружены стики/триггеры на датчиках Холла")
        elif is_dualsense:
            stick_lbl, score_stick = "Адаптивные триггеры", 82.0
        elif is_official_xbox or is_switch_pro or (b_low in CTRL_BRANDS and b_low not in _BUDGET_CTRL_BRANDS and not is_hw_replica):
            stick_lbl, score_stick = "Фирменные ALPS", 70.0
        elif is_wheel:
            is_dd = any(k in full_lat for k in ("direct drive", "moza", "r3", "r5", "r9", "r12", "fanatec", "simagic", "t818"))
            stick_lbl = "Direct Drive" if is_dd else "Force Feedback"
            score_stick = 98.0 if is_dd else 76.0
        elif b_low in _BUDGET_CTRL_BRANDS and not is_hw_replica:
            stick_lbl, score_stick = "Бюджетные стики", 48.0
        else:
            stick_lbl, score_stick = "Обычные стики", 38.0 if not is_hw_replica else 18.0

        # Connection & 1000Hz polling (respect explicit wired conn & word-bounded \bbt\b!)
        conn_l = conn.lower()
        is_wired_only = ("проводн" in conn_l and "беспровод" not in conn_l and "комбинир" not in conn_l)
        is_wl = (not is_wired_only) and ("беспровод" in conn_l or "комбинир" in conn_l or bool(re.search(r"wireless|bluetooth|2\.4|\bbt\b", full)))
        has_24g = any(k in full for k in ("2.4", "донгл", "радиоканал", "адаптер", "vader", "apex", "cyclone", "ultimate", "kk3", "x10", "x20", "blitz", "g7 pro", "tarantula", "super nova"))
        is_1000hz = bool(re.search(r"1000\s*(?:hz|гц)|2000\s*(?:hz|гц)|vader\s*[45]|apex\s*[45]|g7\s*pro|tarantula|super\s*nova|cyclone\s*2|blitz\s*2|ultimate\s*2(?!\.\d)\b", full))
        if is_wl and has_24g and is_1000hz:
            conn_lbl, score_conn = "2.4 ГГц (1000 Гц) + BT", 100.0
        elif is_wl and has_24g:
            conn_lbl, score_conn = "2.4 ГГц + BT", 90.0
        elif is_wl:
            conn_lbl, score_conn = "Bluetooth / Беспроводной", 78.0
        else:
            conn_lbl, score_conn = "Проводной USB" + (" (1000 Гц)" if is_1000hz else ""), (72.0 if is_1000hz else 55.0)

        # Pro features (paddles, microswitches, trigger locks, screen, dock)
        has_pro = any(k in full for k in ("лепестк", "задн", "механическ", "микросвитч", "экран", "дисплей", "триггер", "edge", "elite", "vader", "apex", "cyclone", "kk3", "tarantula", "blitz", "manba", "kaleid", "x20", "g7 pro", "super nova"))
        has_dock = any(k in full for k in ("док", "станц", "dock", "charging"))
        score_pro = 90.0 if (has_pro and (is_hall or "edge" in t_low or "elite" in t_low)) else (78.0 if has_pro else (66.0 if is_dualsense else 40.0))
        if has_dock:
            score_pro = min(100.0, score_pro + 8.0)

        # Platform compatibility
        c_low = (compat + " " + title).lower()
        plats = sum(1 for k in ("пк", "pc", "windows", "ps5", "ps4", "xbox", "switch", "android", "ios") if k in c_low)
        score_compat = min(100.0, 48.0 + plats * 14.0)

        # Gyro & Haptics
        has_gyro = any(k in full for k in ("гироскоп", "детектор движения", "gyro", "dualsense", "switch", "vader", "apex", "cyclone", "kk3", "8bitdo"))
        score_haptic = 40.0 + (32.0 if vib else 0.0) + (24.0 if has_gyro else 0.0) + (10.0 if is_dualsense or "apex" in t_low else 0.0)
        score_haptic = min(100.0, score_haptic)

        # Battery
        if not is_wl:
            score_bat = 62.0
        elif "аккумулятор" in power.lower() or has_dock or is_hall or is_dualsense:
            score_bat = 92.0 if has_dock else 84.0
        else:
            score_bat = 58.0

        # Build / brand
        if is_hw_replica:
            score_build = 20.0
        elif b_low in _BUDGET_CTRL_BRANDS:
            score_build = 56.0
        elif b_low in CTRL_BRANDS:
            score_build = 84.0
        else:
            score_build = 46.0

        # Controls / buttons
        btns = parse_num(btns_raw)
        score_ctrl = 82.0 if (btns and btns >= 16) else (68.0 if (btns and btns >= 12) else 60.0)
        if has_pro:
            score_ctrl = min(100.0, score_ctrl + 14.0)

        # Segment & Group
        if is_acc:
            seg, grp = "Аксессуары", "Аксессуары"
        elif is_wheel or is_flight:
            seg, grp = "Рули / Симрейсинг", "Руль / HOTAS"
        elif is_mobile:
            seg, grp = "Мобильные геймпады", "Мобильный"
        elif is_hall:
            seg, grp = "Hall-Effect / TMR (анти-дрифт)", "TMR / Hall-Effect"
        elif is_dualsense or is_official_xbox or is_switch_pro:
            seg, grp = "Консольные (PS5 / Xbox / Switch)", "Консольный"
        else:
            seg, grp = "Классические ПК / Бюджет", "Классический"

        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, CTRL_BRANDS)
        is_susp = is_replica or (not r.get("_ok")) or (b_low == "без бренда" and rev == 0) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if is_tmr:
            hl_parts.append("TMR")
        elif is_hall:
            hl_parts.append("Hall-Effect")
        if is_1000hz:
            hl_parts.append("1000 Гц")
        if has_dock:
            hl_parts.append("Док-станция")

        sp = [
            ["Стики / Технология", stick_lbl],
            ["Подключение", conn_lbl],
            ["Совместимость", compat or "—"],
            ["Вибро / Гироскоп", ("Виброотдача" if vib else "Без вибро") + (" · Гироскоп" if has_gyro else "")],
            ["Про-функции", ", ".join(x for x, b in [("Задние кнопки/микросвитчи", has_pro), ("Док-станция", has_dock), ("Touchpad/адаптив", is_dualsense)] if b) or "Стандарт"],
            ["Питание / Кнопки", f"{power or '—'} · {int(btns) if btns else '—'} кн."],
        ]
        if feats:
            sp.append(["Особенности", feats[:200]])
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        base_mk = make_mkey(brand, title, f"{grp}|{'w' if is_wl else 'c'}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": grp, "f2": "Беспроводной" if is_wl else "Проводной",
            "b1": is_hall, "b2": has_gyro,
            "m1": 1000 if is_1000hz else (250 if is_wl else 500), "m2": int(btns) if btns else 14,
            "c1": stick_lbl, "c2": conn_lbl, "c3": compat[:24] if compat else "—",
            "c4": ("Гиро + Вибро" if (has_gyro and vib) else ("Вибро" if vib else "База")),
            "sp": sp,
            "s": [round(score_stick, 1), round(score_conn, 1), round(score_pro, 1), round(score_compat, 1),
                  round(score_haptic, 1), round(score_bat, 1), round(score_build, 1), round(score_ctrl, 1)],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "controllers", "title": format_multi_store_title("Геймпады и рули ", raw), "icon": "controllers",
        "all_main_label": "Все геймпады",
        "search_placeholder": "Поиск: Flydigi Vader, GameSir Cyclone, 8BitDo, DualSense, Hall, TMR, Moza, DNS...",
        "score_labels": ["Стики (TMR / Hall)", "Связь / 1000 Гц", "Про-функции / лепестки", "Совместимость", "Гироскоп и вибро", "Автономность / док", "Сборка и бренд", "Управление / кнопки"],
        "presets": [
            {"id": "balanced", "label": "Универсальный",   "w": [24, 18, 14, 12, 10, 8, 8, 6]},
            {"id": "pc_pro",   "label": "ПК Про (Hall/TMR)","w": [32, 22, 22,  6,  6, 4, 4, 4],
             "constraints": {"b1": True}, "constraint_note": "Только геймпады со стиками Hall-Effect / TMR"},
            {"id": "console",  "label": "Консоль / Диван", "w": [16, 16, 10, 18, 18, 10, 8, 4],
             "constraints": {"seg_in": ["Консольные (PS5 / Xbox / Switch)", "Hall-Effect / TMR (анти-дрифт)"]},
             "constraint_note": "Только консольные (PS5 / Xbox / Switch) и современные беспроводные Hall/TMR геймпады"},
            {"id": "mobile",   "label": "Для смартфона",   "w": [22, 20, 10, 22,  4, 10, 8, 4],
             "constraints": {"seg_in": ["Мобильные геймпады"]},
             "constraint_note": "Только мобильные и телескопические геймпады для смартфонов"},
            {"id": "budget",   "label": "Беспроводной антидрифт","w": [34, 16, 10, 12, 8, 8, 8, 4],
             "constraints": {"b1": True, "f2": "Беспроводной"}, "constraint_note": "Только беспроводные геймпады со стиками Hall-Effect / TMR (без дрифта и без провода)"},
        ],
        "segments": [
            {"id": "Hall-Effect / TMR (анти-дрифт)",    "label": "Hall / TMR анти-дрифт"},
            {"id": "Консольные (PS5 / Xbox / Switch)",  "label": "PS5 / Xbox / Switch"},
            {"id": "Классические ПК / Бюджет",          "label": "Классические ПК"},
            {"id": "Мобильные геймпады",                "label": "Мобильные"},
            {"id": "Рули / Симрейсинг",                 "label": "Рули / Симрейсинг"},
            {"id": "Аксессуары",                        "label": "Аксессуары"},
        ],
        "budget_chips": [
            {"val": 12000, "label": "до 12k"}, {"val": 25000, "label": "до 25k"},
            {"val": 45000, "label": "до 45k"}, {"val": 80000, "label": "до 80k"}, {"val": 200000, "label": "до 200k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс геймпада (0–100)"}, {"id": "m1", "label": "Частота опроса (Гц)"},
            {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Класс", "f2_label": "Подключение",
        "b1_label": "Hall / TMR", "b2_label": "Гироскоп",
        "grp_label": "Класс", "diamond_group": "TMR / Hall-Effect",
        "cols": ["Стики", "Связь", "Платформы", "Гиро / Вибро"],
        "color_map": {
            "TMR / Hall-Effect": "#f59e0b", "Консольный": "#7c3aed",
            "Классический": "#2563eb", "Мобильный": "#10b981", "Руль / HOTAS": "#ec4899",
        },
        "flag_text": {
            "hall_tmr_rescued": "Распознаны датчики Холла / TMR (защита от дрифта стиков)",
            "replica_suspected": "Подозрение на неоригинальную копию DualShock / DualSense / Xbox",
        },
        "audit_labels": {
            "hall_tmr_rescued": "Hall / TMR геймпадов найдено", "replica_suspected": "Копий/реплик отсеяно",
            "duplicates_flagged": "Дублей карточек помечено", "wheels_separated": "Рулей/HOTAS вынесено в сегмент",
            "accessories_separated": "Аксессуаров отделено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}{audit_c.get('hall_tmr_rescued', 0)} Hall/TMR моделей найдено · {audit_c.get('replica_suspected', 0)} реплик отсеяно",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("controllers", cfg, records, audit)


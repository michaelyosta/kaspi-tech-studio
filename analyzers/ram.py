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
from .brands import RAM_BRANDS

# ==============================================================================

RAM_TIER1_BRANDS = {
    "g.skill", "kingston", "corsair", "crucial", "team group", "teamgroup", "adata", "xpg",
    "patriot", "viper", "samsung", "hynix", "sk hynix", "micron", "lexar", "predator", "acer", "klevv",
}
RAM_TIER2_BRANDS = {"apacer", "transcend", "geil", "goodram", "pny", "netac", "hiksemi", "hikvision", "silicon power", "amd", "hp", "dell", "hpe", "lenovo", "kingbank", "biwin"}


def _parse_ram_cl(timings_raw: str, title: str, ddr: str) -> tuple[int | None, bool]:
    """Extract CAS Latency (preferring XMP/EXPO over JEDEC), rescuing from SKU part numbers."""
    t_str = (timings_raw or "").strip()
    # 1. Explicit XMP/EXPO profile inside timings string
    m_xmp = re.search(r"(?:xmp|expo)[^0-9]{0,20}?(?:cl[\-\s]*)?(\d{1,2})", t_str, re.I)
    if m_xmp:
        v = int(m_xmp.group(1))
        if 4 <= v <= 60:
            return v, False

    # 2. Direct timings string ("CL30", "30-40-40", "CL16-18-18-38", "16")
    m_cl = re.search(r"(?:cl[\-\s]*|^)(\d{1,2})(?:\s*[\-\s(]|$)", t_str, re.I)
    if m_cl:
        v = int(m_cl.group(1))
        if (ddr == "DDR5" and 24 <= v <= 60) or (ddr == "DDR4" and 12 <= v <= 26) or (ddr in ("DDR3", "DDR3L", "DDR2") and 4 <= v <= 15):
            return v, False

    # 3. Rescue from SKU part number / title!
    # Examples: KF560C30BBE-8 -> 30, F5-6000J3038F16GX2 -> 30, F4-3200C16D -> 16, KVR56U46BS6 -> 46, KVR32S22S8 -> 22, LD5U08G56C46ST -> 46
    for pat in (
        r"\bcl[\-\s]?(\d{1,2})\b",
        r"(?:56|60|64|68|72|76|80|82|84|48|52|32|36|40|26|24)c(\d{2})",
        r"f[45][\-\s]*\d{4}[a-z](\d{2})\d{2}",
        r"(?:4800|5200|5600|6000|6400|6800|7200|7600|8000)[a-z]{0,2}c(\d{2})",
        r"kvr\d{2}[a-z](\d{2})",
        r"d[45][us](\d{2})",
    ):
        m = re.search(pat, title, re.I)
        if m:
            v = int(m.group(1))
            if (ddr == "DDR5" and 24 <= v <= 60) or (ddr == "DDR4" and 12 <= v <= 26) or (ddr in ("DDR3", "DDR3L", "DDR2") and 4 <= v <= 15):
                return v, True
    return None, False


def analyze_ram():
    kaspi_raw = load_raw("ram")
    dns_raw = load_extra_store_raws("ram")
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
        subcat = str(r.get("subcat") or "")
        title = str(r.get("title") or "")
        brand = str(r.get("brand") or "").strip() or "Без бренда"
        t_low = title.lower()
        b_low = brand.lower()
        flags = []

        ddr_raw = gspec(r, "ram*memory type", "Тип памяти").strip().upper()
        ff_raw = gspec(r, "ram*form factor", "Форм-фактор").strip().upper() or subcat.upper()
        tot_gb_raw = gspec(r, "ram*total amount of memory", "Суммарный объем памяти всего комплекта", "Суммарный объем памяти", "Общий объем памяти")
        one_gb_raw = gspec(r, "ram*volume of a single module", "Объем одного модуля памяти", "Объем одного модуля")
        kit_raw = gspec(r, "ram*number of modules in one kit", "Количество модулей в комплекте")
        freq_raw = gspec(r, "ram*memory clock frequency", "Тактовая частота", "Частота памяти")
        tim_raw = gspec(r, "ram*timings", "CAS Latency (CL)", "Тайминги")
        volt_raw = gspec(r, "ram*supply voltage", "Напряжение питания")
        rad_raw = gspec(r, "ram*radiator", "Наличие радиатора", "Радиатор").lower()
        ecc_raw = gspec(r, "ram*ecc support", "ECC-память", "Поддержка ECC").lower()
        reg_raw = gspec(r, "ram*bufferized #registered#", "Регистровая память", "Буферизованная", "Регистровая").lower()
        lp_raw = gspec(r, "ram*low profile", "Низкопрофильная (Low Profile)", "Низкопрофильная").lower()
        ranks_raw = gspec(r, "ram*number of ranks", "Ранговость", "Количество ранков")
        full = f"{title} | {ddr_raw} | {ff_raw} | {tim_raw}".lower()

        # DDR generation clean (check explicit ddr_raw BEFORE SKU regexes!)
        if "DDR5" in ddr_raw:
            ddr = "DDR5"
        elif "DDR4" in ddr_raw:
            ddr = "DDR4"
        elif "DDR3L" in ddr_raw:
            ddr = "DDR3L"
        elif "DDR3" in ddr_raw:
            ddr = "DDR3"
        elif "DDR2" in ddr_raw:
            ddr = "DDR2"
        elif "ddr5" in t_low or re.search(r"\bf5-|\bkf5|\bcm[a-z]\d+gx5|\bld5|\bad5|\bted5", t_low):
            ddr = "DDR5"
        elif "ddr4" in t_low or re.search(r"\bf4-|\bkf4|\bkvr(?:21|24|26|29|32)[sn]\d{2}", t_low):
            ddr = "DDR4"
        elif "ddr3l" in t_low:
            ddr = "DDR3L"
        elif "ddr3" in t_low or re.search(r"\bkvr(?:10|13|16|18)[sn]\d{2}", t_low):
            ddr = "DDR3"
        elif "ddr2" in t_low:
            ddr = "DDR2"
        else:
            ddr = ddr_raw or "DDR4"

        # Kit count (1 / 2 / 4)
        kit_n = int(parse_num(kit_raw) or 0)
        if kit_n <= 0 or kit_n > 8:
            if re.search(r"k4/|gx4\b|4\s*[xх×]\s*\d", t_low):
                kit_n = 4
            elif re.search(r"k2/|gx2\b|c\d{2}d-|2\s*[xх×]\s*\d|kit\s*of\s*2", t_low):
                kit_n = 2
            else:
                kit_n = 1

        # Total GB (and fix typos like "9 Гб" on "-8G"!)
        tot_gb = parse_num(tot_gb_raw)
        one_gb = parse_num(one_gb_raw)
        if tot_gb in (9.0, 17.0, 33.0, 65.0) or not tot_gb:
            if one_gb and one_gb in (1, 2, 4, 8, 12, 16, 24, 32, 48, 64, 96, 128):
                fixed = one_gb * kit_n
                if tot_gb and tot_gb != fixed:
                    flags.append("cap_typo_fixed")
                    rec_aud("cap_typo_fixed", title, price, f"Объём {int(tot_gb)} ГБ → {int(fixed)} ГБ ({kit_n}×{int(one_gb)} ГБ)")
                tot_gb = fixed
            else:
                m_gb = re.search(r"\b(192|128|96|64|48|32|24|16|8|4|2|1)\s*(?:гб|gb|g\b)", t_low)
                if not m_gb:
                    vol_fb = gspec(r, "Объем памяти", "Объем")
                    if vol_fb:
                        v_one = parse_num(vol_fb)
                        if v_one and v_one in (1, 2, 4, 8, 12, 16, 24, 32, 48, 64):
                            tot_gb = v_one * kit_n
                if not tot_gb and not m_gb:
                    m_gb = re.search(r"/(64|32|16|8|4|2)(?:wp|b|k\d?)?\]?\b", t_low)
                if m_gb:
                    if tot_gb and tot_gb != float(m_gb.group(1)):
                        flags.append("cap_typo_fixed")
                        rec_aud("cap_typo_fixed", title, price, f"Объём {int(tot_gb)} ГБ → {m_gb.group(1)} ГБ")
                    tot_gb = float(m_gb.group(1))
        tot_gb_i = int(round(tot_gb or 16))
        per_stick = max(1, tot_gb_i // max(1, kit_n))

        # Frequency MHz
        freq = parse_num(freq_raw)
        if not freq or freq < 400 or freq > 10000:
            m_fr = re.search(r"\b(8400|8200|8000|7800|7600|7400|7200|7000|6800|6600|6400|6200|6000|5600|5200|4800|4400|4000|3600|3200|3000|2933|2666|2400|2133|1866|1600|1333)\b", t_low)
            freq = float(m_fr.group(1)) if m_fr else (5600.0 if ddr == "DDR5" else (3200.0 if ddr == "DDR4" else 1600.0))
        freq_i = int(round(freq))

        # CAS Latency & First-Word Latency (ns)
        cl, cl_rescued = _parse_ram_cl(tim_raw, title, ddr)
        if cl_rescued:
            flags.append("cl_rescued")
            audit_c["cl_rescued"] += 1
        cl_default = False
        if cl is None:
            cl_default = True
            flags.append("cl_estimated")
            cl = 40 if ddr == "DDR5" else (19 if ddr == "DDR4" else 11)
        latency_ns = round((2000.0 * cl) / max(400.0, float(freq_i)), 2)

        # Form factor: Desktop DIMM vs Laptop SO-DIMM vs Server ECC/RDIMM
        is_sodimm = ("SO-DIMM" in subcat.upper()) or ("SO" in ff_raw) or ("sodimm" in t_low) or ("so-dimm" in t_low) or ("для ноутбук" in t_low) or ("camm" in ff_raw.lower())
        is_server = (
            ff_raw in ("RDIMM", "LRDIMM", "FB-DIMM")
            or reg_raw == "true"
            or any(k in t_low for k in ("rdimm", "lrdimm", "ecc reg", "registered", "server", "серверн", "hpe ", "dell snp", "lenovo 4x7", "renegade pro"))
            or bool(re.search(r"\bkf[45]\d{2}r\d{2}|\bksm\d{2}[rdes]|\bm3(?:21|93)[ra]|\bhmcg\d+[a-z]*r|\bmtc\d+[a-z]*r|\bmt(?:18|36)asf", t_low))
            or (ecc_raw == "true" and ddr != "DDR5")  # Note: DDR5 has on-die ECC, true server DDR5 is RDIMM/ECC UDIMM
            or (ecc_raw == "true" and ddr == "DDR5" and any(k in t_low for k in ("ecc", "rdimm", "r-", "e-", "server", "workstation")))
        )
        if is_sodimm:
            audit_c["sodimm_separated"] += 1
        elif is_server:
            audit_c["server_ecc_separated"] += 1

        # Chip / Profile & Radiator
        _HEATSINK_VERIFIED_RE = re.compile(
            r"fury\s*beast|kf5|trident\s*z5|vengeance|lancer|ripjaws|dominator|predator",
            re.I,
        )
        _HEATSINK_ANY_RE = (
            "fury", "beast", "renegade", "trident", "ripjaws", "flare", "vengeance", "dominator",
            "lancer", "xpg", "viper", "vulcan", "delta", "ares", "pro overclocking", "ballistix",
            "rgb", "vortex", "sharp blade", "kf4", "kf5", "hx4", "hx3", "-rs5", "-fx5", "-tz5",
            "-gtz", "-gvk", "cmk", "cmh", "cmt", "ax5u", "pvvr", "pvs4", "pvv5", "ff3d", "flbd", "flrd"
        )
        is_verified_heatsink = bool(_HEATSINK_VERIFIED_RE.search(t_low))
        if rad_raw in ("true", "есть", "да"):
            has_rad = True
        elif rad_raw in ("false", "нет"):
            if is_verified_heatsink and not is_sodimm:
                has_rad = True
                flags.append("spec_corrected")
                rec_aud("spec_corrected", title, price, "В карточке указано «без радиатора», но у этой линейки радиатор есть штатно")
            else:
                has_rad = False
        else:
            has_rad = any(k in t_low for k in _HEATSINK_ANY_RE)
        has_rgb = "rgb" in t_low or "delta" in t_low or ("trident z5" in t_low and ("-tz5r" in t_low or "-tz5nr" in t_low or "tz5r" in t_low or "tz5nr" in t_low))
        has_expo = any(k in t_low for k in ("expo", "flare x5", "trident z5 neo", "z5n", "bbek2", "bbe-", "bwe-", "bwek2"))
        is_hynix_bin = (ddr == "DDR5" and freq_i >= 6000 and latency_ns <= 10.2 and not cl_default)

        is_ddr5_x16 = (ddr == "DDR5" and per_stick <= 8 and not is_sodimm and not is_server)
        if is_ddr5_x16:
            flags.append("ddr5_8gb_x16_note")
        if ddr == "DDR5" and latency_ns >= 14.0:
            flags.append("jedec_slow_note")

        # 8 orthogonal sub-scores (0..100) — PURE hardware quality!
        # 1. Capacity (log scale 4GB -> 128GB)
        score_cap = round(float(np.clip((math.log2(max(4.0, float(tot_gb_i))) - 2.0) / 5.0 * 100.0, 8.0, 100.0)), 1)

        # 2. Generation & Bandwidth (MT/s)
        if ddr == "DDR5":
            score_bw = round(float(np.clip(70.0 + (freq_i - 4800.0) / 3200.0 * 30.0 - (6.0 if is_ddr5_x16 else 0.0), 62.0, 100.0)), 1)
        elif ddr == "DDR4":
            score_bw = round(float(np.clip(36.0 + (freq_i - 2133.0) / 1867.0 * 24.0, 34.0, 62.0)), 1)
        elif ddr in ("DDR3", "DDR3L"):
            score_bw = round(float(np.clip(14.0 + (freq_i - 1066.0) / 1067.0 * 12.0, 12.0, 26.0)), 1)
        else:
            score_bw = 8.0

        # 3. True First-Word Latency (ns) — lower is better!
        if cl_default:
            score_lat = 24.0 if ddr == "DDR5" else 26.0
        else:
            # 8.5ns -> 100, 10.0ns -> 93, 12.0ns -> 72, 14.0ns -> 50, 16.5ns -> 24
            score_lat = round(float(np.clip(100.0 - max(0.0, latency_ns - 8.8) * 9.8, 18.0, 100.0)), 1)

        # 4. Kit Dual-Channel bonus (2 sticks ideal for desktop!)
        if kit_n == 2:
            score_kit = 76.0 if is_ddr5_x16 else 100.0
        elif kit_n >= 4:
            score_kit = 72.0 if is_ddr5_x16 else 84.0
        else:
            score_kit = 30.0 if (ddr == "DDR5" and per_stick <= 8) else 46.0

        # 5. IC Bin / Profile (Hynix A/M-die, EXPO/XMP) — no has_rad double-count (rad lives in s[5])
        if is_hynix_bin:
            score_ic = 100.0 if has_expo else 94.0
        elif ddr == "DDR5" and not cl_default and latency_ns <= 12.2:
            score_ic = 82.0 if has_expo else 76.0
        elif ddr == "DDR4" and not cl_default and latency_ns <= 10.2:
            score_ic = 80.0
        elif has_expo:
            score_ic = 70.0
        elif not cl_default and ((ddr == "DDR5" and latency_ns <= 13.5) or (ddr == "DDR4" and latency_ns <= 11.5)):
            score_ic = 62.0
        else:
            score_ic = 44.0

        # 6. Cooling / Heatsink
        if has_rad:
            score_cool = 94.0 if any(k in t_low for k in ("dominator", "trident", "renegade", "lancer", "ares", "viper venom", "t-create", "delta")) else 84.0
        else:
            score_cool = 42.0

        # 7. Rank / Stability / On-die ECC
        ranks = int(parse_num(ranks_raw) or (2 if per_stick >= 32 else 1))
        score_stab = 74.0 + (12.0 if ddr == "DDR5" else 0.0) + (10.0 if ranks >= 2 else 0.0) + (8.0 if ecc_raw == "true" else 0.0)
        if is_ddr5_x16:
            score_stab -= 12.0
        score_stab = min(100.0, max(20.0, score_stab))

        # 8. Brand & Warranty
        score_brand = 94.0 if b_low in RAM_TIER1_BRANDS else (74.0 if b_low in RAM_TIER2_BRANDS else 42.0)

        # Segment & Group
        if is_server:
            seg, grp = "Серверная (ECC / RDIMM)", "Серверная ECC"
        elif is_sodimm:
            seg, grp = "SO-DIMM (Ноутбуки / Мини-ПК)", "SO-DIMM Ноутбук"
        elif ddr == "DDR5":
            seg = "DDR5 (Десктоп · AM5 / LGA1700 / 1851)"
            grp = "DDR5 Топ (≤10.5 нс)" if is_hynix_bin else "DDR5 Десктоп"
        elif ddr == "DDR4":
            seg, grp = "DDR4 (Десктоп · AM4 / LGA1700)", "DDR4 Десктоп"
        else:
            seg, grp = "DDR3 / DDR2 (Архив)", "DDR3 / Архив"

        is_main = (not is_sodimm) and (not is_server)
        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, RAM_TIER1_BRANDS)
        is_susp = (not r.get("_ok")) or (b_low == "без бренда" and rev == 0) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if is_hynix_bin:
            hl_parts.append("Hynix A/M-die класс")
        if has_expo:
            hl_parts.append("AMD EXPO")
        if kit_n == 2:
            hl_parts.append(f"2×{per_stick} ГБ")
        elif kit_n >= 4:
            hl_parts.append(f"{kit_n}×{per_stick} ГБ")
        if has_rgb:
            hl_parts.append("RGB")

        cap_bucket = "128 ГБ+" if tot_gb_i >= 128 else (f"{tot_gb_i} ГБ" if tot_gb_i in (96, 64, 48, 32, 24, 16, 8) else "≤4 ГБ")
        kit_bucket = "2 модуля (Dual)" if kit_n == 2 else ("4 модуля" if kit_n >= 4 else "1 модуль")
        cl_disp = f"CL{cl}" + ("?" if cl_default else "")
        lat_disp = f"{latency_ns:.2f} нс" + (" (оценка)" if cl_default else "")

        sp = [
            ["Тип и объём", f"{ddr} · {tot_gb_i} ГБ ({kit_n}×{per_stick} ГБ)"],
            ["Частота и тайминги", f"{freq_i} МТ/с · {cl_disp}" + (f" ({tim_raw})" if tim_raw and len(tim_raw) < 40 else "")],
            ["Истинная задержка", lat_disp + (" · Отборные чипы!" if is_hynix_bin else "")],
            ["Форм-фактор / Ранги", f"{ff_raw or 'DIMM'} · {ranks}R" + (" · ECC/REG" if is_server else "")],
            ["Охлаждение / Напряжение", ("С радиатором" if has_rad else "Без радиатора") + (f" · {volt_raw}" if volt_raw else "") + (" · Низкопроф." if lp_raw in ("true", "да", "есть") else "")],
            ["Профили", ("AMD EXPO / XMP" if has_expo else ("XMP / Радиатор" if has_rad else "JEDEC стандарт"))],
        ]
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        base_mk = make_mkey(brand, title, f"{ddr}|{tot_gb_i}|{kit_n}|{freq_i}|{cl}|{'so' if is_sodimm else ('sv' if is_server else 'd')}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": ddr, "f2": cap_bucket, "f3": kit_bucket,
            "b1": (latency_ns <= 10.5 and not cl_default), "b2": has_rad,
            "m1": freq_i, "m2": tot_gb_i,
            "c1": f"{ddr} · {tot_gb_i} ГБ",
            "c2": f"{freq_i} МГц · {cl_disp}",
            "c3": f"{latency_ns:.1f} нс",
            "c4": f"{kit_n}×{per_stick} ГБ · " + ("Радиатор" if has_rad else "Без рад."),
            "sp": sp,
            "s": [score_cap, score_bw, score_lat, score_kit, score_ic, score_cool, score_stab, score_brand],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "ram", "title": format_multi_store_title("Оперативная память ", raw), "icon": "ram",
        "all_main_label": "Вся десктопная ОЗУ",
        "search_placeholder": "Поиск: DDR5 6000 CL30, Kingston Fury, G.SKILL Trident, 32 ГБ, 64 ГБ, EXPO, SO-DIMM, DNS...",
        "score_labels": [
            "Объём (ГБ)", "Поколение и МГц", "Истинная задержка (нс)",
            "Комплект (Dual 2×)", "Чипы / EXPO / XMP", "Радиатор / Охлад",
            "Ранги / Стабильность", "Бренд и гарантия"
        ],
        "presets": [
            {"id": "balanced", "label": "Универсальный",       "w": [22, 20, 18, 14, 10, 6, 4, 6]},
            {"id": "gaming",   "label": "Игры / AM5 (CL30 2×)", "w": [16, 22, 24, 16, 12, 6, 2, 2],
             "constraints": {"f1": "DDR5"}, "constraint_note": "Платформа AM5 поддерживает только DDR5 — DDR4/DDR3 скрыты"},
            {"id": "work",     "label": "Монтаж / ИИ (64–128ГБ)","w": [40, 16, 10, 14,  6, 4, 6, 4],
             "constraints": {"min_m2": 32}, "constraint_note": "Только комплекты от 32 ГБ и выше"},
            {"id": "oc",       "label": "Оверклокинг / МГц",    "w": [14, 28, 24, 12, 14, 6, 2, 0]},
            {"id": "value",    "label": "Рациональный апгрейд", "w": [24, 18, 16, 18,  8, 6, 2, 8]},
        ],
        "segments": [
            {"id": "DDR5 (Десктоп · AM5 / LGA1700 / 1851)", "label": "DDR5 Десктоп"},
            {"id": "DDR4 (Десктоп · AM4 / LGA1700)",        "label": "DDR4 Десктоп"},
            {"id": "DDR3 / DDR2 (Архив)",                   "label": "DDR3 / DDR2"},
            {"id": "SO-DIMM (Ноутбуки / Мини-ПК)",          "label": "SO-DIMM (Ноутбуки)"},
            {"id": "Серверная (ECC / RDIMM)",               "label": "Серверная ECC"},
        ],
        "budget_chips": [
            {"val": 40000, "label": "до 40k"}, {"val": 80000, "label": "до 80k"},
            {"val": 150000, "label": "до 150k"}, {"val": 250000, "label": "до 250k"}, {"val": 450000, "label": "до 450k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс ОЗУ (0–100)"},
            {"id": "m1",  "label": "Частота (МГц)"},
            {"id": "m2",  "label": "Объём (ГБ)"},
            {"id": "tr",  "label": "Индекс доверия"},
        ],
        "f1_label": "Тип", "f2_label": "Объём",
        "f3_label": "Комплект",
        "f3_options": [
            ["ALL", "Любой"],
            ["2 модуля (Dual)", "2 модуля (Dual)"],
            ["1 модуль", "1 модуль"],
            ["4 модуля", "4 модуля"],
        ],
        "b1_label": "Задержка ≤10.5 нс", "b2_label": "С радиатором",
        "grp_label": "Класс", "diamond_group": "DDR5 Топ (≤10.5 нс)",
        "cols": ["Тип / Объём", "Частота / CL", "Задержка", "Комплект / Охлад"],
        "color_map": {
            "DDR5 Топ (≤10.5 нс)": "#f59e0b", "DDR5 Десктоп": "#ef4444", "DDR4 Десктоп": "#10b981",
            "DDR3 / Архив": "#94a3b8", "SO-DIMM Ноутбук": "#2563eb", "Серверная ECC": "#7c3aed",
        },
        "flag_text": {
            "spec_corrected": "Наличие радиатора исправлено по проверенной линейке производителя",
            "cap_typo_fixed": "Исправлена опечатка объёма в карточке (например, 9 ГБ → 8 ГБ)",
            "cl_rescued": "Тайминг CL восстановлен эвристически из артикула (SKU) или названия",
            "cl_estimated": "Тайминг CL не указан в карточке — использована консервативная оценка",
            "ddr5_8gb_x16_note": "Планка DDR5 8 ГБ (чипы x16 с урезанной шиной) — лучше брать от 16 ГБ на планку (2×16 ГБ)",
            "jedec_slow_note": "Базовый JEDEC-профиль с высокой задержкой (≥14 нс) — для игр лучше CL30–CL32",
        },
        "audit_labels": {
            "cl_rescued": "Таймингов CL спасено из парт-номеров",
            "cap_typo_fixed": "Опечаток объёма исправлено",
            "sodimm_separated": "Ноутбучных SO-DIMM вынесено в сегмент",
            "server_ecc_separated": "Серверных ECC/RDIMM вынесено в сегмент",
            "duplicates_flagged": "Дублей карточек помечено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    top_d5 = sum(1 for r in records if r["main"] and r["grp"] == "DDR5 Топ (≤10.5 нс)" and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}Расчёт реальной задержки (нс) · {top_d5} китов DDR5 ≤10.5 нс · SO-DIMM и ECC разделены",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("ram", cfg, records, audit)


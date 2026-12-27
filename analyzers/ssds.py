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
from .brands import SSD_BRANDS

# ==============================================================================

# (regex, label, nand_class, has_dram, ctrl_tier_sc, tbw_per_tb)
# nand_class: "TLC + DRAM" | "TLC (HMB)" | "QLC"
SSD_MODEL_DB: list[tuple[str, str, str, bool, int, int]] = [
    # PCIe 5.0 Flagships (TLC + DRAM / SM2508 / E28)
    (r"samsung.*9100\s*pro|mz-vap|mzvap", "Samsung 9100 PRO (Gen5)",  "TLC + DRAM", True, 100, 600),
    (r"pm9e1|mzvlc",                   "Samsung PM9E1 (Gen5 OEM)", "TLC + DRAM", True,  98, 600),
    (r"sfyr2s|renegade\s*g5",          "Kingston Fury Renegade G5","TLC + DRAM", True, 100, 1000),
    (r"mars\s*980\s*(?:pro|storm)|smar-980[ps]", "ADATA XPG MARS 980 PRO/STORM (Gen5)", "TLC + DRAM", True, 96, 740),
    (r"mars\s*980\s*blade|smar-980b",  "ADATA XPG MARS 980 BLADE (Gen5)", "TLC (HMB)", False, 90, 740),
    (r"mars\s*980\b|smar-980",         "ADATA XPG MARS 980 (Gen5)", "TLC (HMB)", False, 88, 740),
    (r"t705|t700",                     "Crucial T700/T705 (Gen5)", "TLC + DRAM", True,  98, 600),
    (r"mp700\s*pro|mp700\b|f\d+gbmp700", "Corsair MP700 (Gen5)",   "TLC + DRAM", True,  94, 700),
    (r"spatium\s*m5[78]0",             "MSI Spatium M570/M580",    "TLC + DRAM", True,  95, 700),
    (r"ag514k|ag512k|aorus.*gen5",     "GIGABYTE AORUS Gen5",      "TLC + DRAM", True,  94, 700),
    (r"sn8100",                        "WD Black SN8100 (Gen5)",   "TLC + DRAM", True, 100, 600),
    # PCIe 4.0 Flagships (TLC + DRAM)
    (r"samsung.*990\s*pro|mz-v9p",     "Samsung 990 PRO",          "TLC + DRAM", True,  98, 600),
    (r"samsung.*980\s*pro|mz-v8p",     "Samsung 980 PRO",          "TLC + DRAM", True,  92, 600),
    (r"sn850x|wds\d+t2x0e",            "WD Black SN850X",          "TLC + DRAM", True,  98, 600),
    (r"kc3000|skc3000",                "Kingston KC3000",          "TLC + DRAM", True,  95, 800),
    (r"fury\s*renegade|sfyrs|sfyrd",   "Kingston Fury Renegade",   "TLC + DRAM", True,  96, 1000),
    (r"t500|ct\d+t500",                "Crucial T500",             "TLC + DRAM", True,  96, 600),
    (r"p41\s*platinum|p44\s*pro",      "SK hynix P41 / P44 Pro",   "TLC + DRAM", True,  97, 750),
    (r"s70\s*blade|legend\s*960|legend\s*970|agammixs70", "ADATA S70 / Legend 960", "TLC + DRAM", True, 88, 740),
    (r"spatium\s*m480\s*pro|m480\b",   "MSI Spatium M480 Pro",     "TLC + DRAM", True,  92, 700),
    (r"mp600\s*pro",                   "Corsair MP600 Pro",        "TLC + DRAM", True,  92, 700),
    (r"exceria\s*pro",                 "Kioxia Exceria Pro",       "TLC + DRAM", True,  90, 400),
    (r"a440\s*pro|a440\b|g70\s*pro|z440", "Team Cardea A440/G70",  "TLC + DRAM", True,  90, 700),
    (r"gm7000|predator\s*gm7000",      "Acer Predator GM7000",     "TLC + DRAM", True,  90, 750),
    (r"vp4300\b",                      "Patriot Viper VP4300",     "TLC + DRAM", True,  88, 800),
    # Top HMB TLC (DRAM-less but high endurance/speed)
    (r"samsung.*990\s*evo\s*plus|mz-v9s", "Samsung 990 EVO Plus",  "TLC (HMB)",  False, 90, 600),
    (r"samsung.*990\s*evo|mz-v9e",        "Samsung 990 EVO",       "TLC (HMB)",  False, 84, 600),
    (r"nm790",                         "Lexar NM790 (Top HMB)",    "TLC (HMB)",  False, 90, 1000),
    (r"mp600\s*elite",                 "Corsair MP600 Elite (HMB)","TLC (HMB)",  False, 86, 600),
    (r"sn770|sn7100|wds\d+t3x0e",      "WD Black SN770 / SN7100",  "TLC (HMB)",  False, 86, 600),
    (r"sn580|sn5000|wds\d+t3b0e",      "WD Blue SN580 / SN5000",   "TLC (HMB)",  False, 80, 600),
    (r"mp44\b|mp44l",                  "Team Group MP44/MP44L",    "TLC (HMB)",  False, 82, 600),
    (r"exceria\s*plus\s*g3",           "Kioxia Exceria Plus G3",   "TLC (HMB)",  False, 80, 600),
    (r"spatium\s*m450|m460|m470|m560", "MSI Spatium M450/M560",    "TLC (HMB)",  False, 78, 600),
    (r"legend\s*8[56]0|legend\s*900|gammix\s*s60", "ADATA Legend 850/900", "TLC (HMB)", False, 74, 500),
    # Classic PCIe 3.0 TLC + DRAM
    (r"samsung.*970\s*evo\s*plus|mz-v7s", "Samsung 970 EVO Plus",  "TLC + DRAM", True,  88, 600),
    (r"samsung.*\b980\b(?!.*pro)|mz-v8v", "Samsung 980 (Gen3 HMB)","TLC (HMB)",  False, 78, 600),
    (r"sx8200\s*pro",                  "ADATA XPG SX8200 Pro",     "TLC + DRAM", True,  80, 640),
    # Classic SATA TLC + DRAM
    (r"samsung.*870\s*evo|mz-77e",     "Samsung 870 EVO (SATA)",   "TLC + DRAM", True,  88, 600),
    (r"samsung.*860\s*evo|mz-76e",     "Samsung 860 EVO (SATA)",   "TLC + DRAM", True,  84, 600),
    (r"mx500|ct\d+mx500",              "Crucial MX500 (SATA)",     "TLC + DRAM", True,  86, 360),
    (r"kc600|skc600",                  "Kingston KC600 (SATA)",    "TLC + DRAM", True,  84, 600),
    # Known QLC / Budget Lottery drives (warn users!)
    (r"snv3s|\bnv3\b|snv2s|\bnv2\b",   "Kingston NV2/NV3 (QLC/TLC)","QLC",       False, 56, 320),
    (r"crucial.*\bp3(?:\s*plus)?\b|ct\d+p3", "Crucial P3/P3 Plus (QLC)", "QLC",  False, 54, 220),
    (r"samsung.*870\s*qvo|mz-77q",     "Samsung 870 QVO (QLC)",    "QLC",        False, 64, 360),
    (r"bx500|ct\d+bx500",              "Crucial BX500 (Budget)",   "QLC",        False, 48, 240),
    (r"sa400|\ba400\b",                "Kingston A400 (DRAM-less)","TLC (HMB)",  False, 46, 300),
    (r"as350",                         "Apacer AS350 (DRAM-less)", "TLC (HMB)",  False, 48, 300),
]

SSD_TIER1_BRANDS = {"samsung", "western digital", "wd", "crucial", "kingston", "sk hynix", "solidigm", "kioxia", "corsair", "adata", "xpg", "lexar", "msi", "team group", "teamgroup", "patriot", "transcend", "sandisk", "seagate", "gigabyte", "asus", "micron", "intel", "acer", "predator", "apacer", "silicon power"}


def analyze_ssds():
    kaspi_raw = load_raw("ssds")
    dns_raw = load_extra_store_raws("ssds")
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

        ff_raw = gspec(r, "hard drives*form factor", "Форм-фактор") or subcat
        cap_raw = gspec(r, "hard drives*capacity", "Объем накопителя", "Емкость накопителя, ГБ", "Емкость диска, ГБ", "Объем", "Емкость")
        iface_raw = gspec(r, "hard drives*interfaces", "Интерфейс", "Интерфейсы", "Физический интерфейс", "Версия PCIe")
        flash_raw = gspec(r, "hard drives*flash memory type", "Тип чипов памяти", "Тип чипов", "Структура памяти", "Тип флэш-памяти", "Тип памяти")
        read_raw = gspec(
            r,
            "hard drives*speed reading",
            "hard drives*average access speed #reading#",
            "Максимальная скорость последовательного чтения",
            "Скорость последовательного чтения",
            "Скорость чтения, МБ/с, до",
            "Скорость чтения до, Мб/сек",
            "Скорость чтения",
            "Скорость передачи данных",
        )
        write_raw = gspec(
            r,
            "hard drives*recording speed",
            "hard drives*average access speed #recording#",
            "Максимальная скорость последовательной записи",
            "Скорость последовательной записи",
            "Скорость записи, МБ/с, до",
            "Скорость записи до, Мб/сек",
            "Скорость записи",
        )
        add_raw = gspec(r, "hard drives*additional information", "Особенности, дополнительно", "Дополнительная информация", "Дополнительно", "Особенности")
        mtbf_raw = gspec(r, "hard drives*mtbf", "Время наработки на отказ")
        tbw_spec_raw = gspec(r, "Максимальный ресурс записи (TBW)", "Суммарный объем данных TBW, ТБ", "TBW")
        dram_spec_raw = gspec(r, "DRAM буфер").lower()
        rad_spec_raw = gspec(r, "Радиатор в комплекте", "Радиатор охлаждения", "Наличие радиатора").lower()
        full = f"{title} | {ff_raw} | {iface_raw} | {flash_raw} | {add_raw}".lower()

        # Parse capacity in GB
        cap_gb = parse_num(cap_raw)
        if cap_gb and ("тб" in cap_raw.lower() or "tb" in cap_raw.lower()) and cap_gb <= 32:
            cap_gb *= 1000.0
        if not cap_gb:
            m_tb = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:тб|tb)\b", t_low)
            m_gb = re.search(r"\b(\d{3,4})\s*(?:гб|gb)\b", t_low)
            if m_tb:
                cap_gb = float(m_tb.group(1).replace(",", ".")) * 1000.0
            elif m_gb:
                cap_gb = float(m_gb.group(1))
        cap_gb = cap_gb or 256.0
        for std_gb, bin_gb in ((1000, 1024), (2000, 2048), (4000, 4096), (8000, 8192)):
            if abs(cap_gb - bin_gb) <= 8:
                cap_gb = float(std_gb)
                break
        if cap_gb >= 960:
            cap_disp = f"{round(cap_gb/1000, 1):.1f} ТБ".replace(".0 ", " ")
        else:
            cap_disp = f"{int(round(cap_gb))} ГБ"
        cap_bucket = "4 ТБ+" if cap_gb >= 3800 else ("2 ТБ" if cap_gb >= 1800 else ("1 ТБ" if cap_gb >= 900 else ("500 ГБ" if cap_gb >= 450 else ("250 ГБ" if cap_gb >= 200 else "≤128 ГБ"))))

        # Parse speeds
        r_spd = parse_num(read_raw)
        w_spd = parse_num(write_raw)
        if r_spd and r_spd > 16000:
            r_spd = None
        if w_spd and w_spd > 16000:
            w_spd = None

        # Interface & Form factor classification
        is_enterprise = any(k in full for k in (
            "u.2", "u.3", "sas", "enterprise", "datacenter", "pm893", "pm9a3", "pm173",
            "dc600m", "dc500", "sedc", "d3-s45", "d7-p5", "p5520", "p5620", "p4510", "p4610",
            "hpe ", "dell emc", "server"
        )) or ff_raw in ("U.2", "3.5")
        is_legacy_ff = ff_raw in ("1.8", "mSATA") or any(k in iface_raw.lower() for k in ("ide", "zif", "msata"))
        is_external = any(k in full for k in ("внешн", "portable", "usb 3", "usb-c", "type-c", "t7 shield", "t7 touch", "t9 ", "extreme portable", "xs1000", "xs2000")) and ("m.2" not in ff_raw.lower()) and not (ff_raw == "2.5" and "sata" in iface_raw.lower() and "usb" not in iface_raw.lower())

        # Determine true NVMe Gen (fix Kaspi fake PCIe 5.0 when read < 9000 MB/s like 990 EVO or ADATA S60!)
        is_m2 = (subcat.upper() == "M.2") or "m.2" in ff_raw.lower() or "nvme" in full or "2280" in t_low or "2230" in t_low
        if is_external:
            iface_clean = "USB / Внешний"
        elif is_enterprise:
            iface_clean = "Enterprise (U.2/SAS)"
        elif is_m2 and ("5.0" in full or "gen5" in full or (r_spd and r_spd >= 9500)):
            if r_spd and r_spd < 8500 and "990 evo" not in t_low:
                iface_clean = "PCIe 4.0"
                flags.append("gen5_speed_fixed")
                rec_aud("gen5_speed_fixed", title, price, f"Заявлен PCIe 5.0 при скорости {int(r_spd)} МБ/с → PCIe 4.0")
            elif "990 evo" in t_low:
                iface_clean = "PCIe 4.0"  # 990 EVO is PCIe 5.0 x2 = PCIe 4.0 x4 bandwidth
            else:
                iface_clean = "PCIe 5.0"
        elif is_m2 and ("4.0" in full or "gen4" in full or (r_spd and r_spd >= 3800)):
            iface_clean = "PCIe 4.0"
        elif is_m2 and ("sata" in iface_raw.lower() and "nvme" not in full and "pci" not in full and (not r_spd or r_spd <= 600)):
            iface_clean = "M.2 SATA"
        elif is_m2:
            iface_clean = "PCIe 3.0"
        else:
            iface_clean = "SATA III"

        # Match SSD model DB for real NAND type, DRAM buffer, controller & TBW
        db_hit = None
        for pat, lbl, ncls, has_d, c_sc, tbw_tb in SSD_MODEL_DB:
            if re.search(pat, t_low):
                db_hit = (lbl, ncls, has_d, c_sc, tbw_tb)
                break

        fl_low = flash_raw.lower()
        if db_hit:
            model_lbl, nand_cls, has_dram, ctrl_sc, tbw_per_tb = db_hit
            if not flash_raw:
                audit_c["nand_dram_rescued"] += 1
                flags.append("nand_dram_rescued")
            if nand_cls == "QLC":
                flags.append("qlc_warning")
        else:
            model_lbl = ""
            if "qlc" in fl_low:
                nand_cls, has_dram, ctrl_sc, tbw_per_tb = "QLC", False, 48, 250
                flags.append("qlc_warning")
            elif "mlc" in fl_low or "slc" in fl_low:
                # Kaspi sellers often label SLC-cache TLC drives as "SLC"/"MLC" — never infer DRAM without verified DB!
                nand_cls, has_dram, ctrl_sc, tbw_per_tb = "TLC (HMB)", False, (70 if b_low in SSD_TIER1_BRANDS else 50), 500
            elif "tlc" in fl_low or "v-nand" in fl_low:
                # High-speed Tier-1 PCIe 4/5 >= 7000 MB/s often has DRAM or top HMB
                if dram_spec_raw in ("есть", "да", "true"):
                    nand_cls, has_dram, ctrl_sc, tbw_per_tb = "TLC + DRAM", True, 90, 650
                elif iface_clean == "PCIe 5.0" and (r_spd or 0) >= 10000:
                    nand_cls, has_dram, ctrl_sc, tbw_per_tb = "TLC + DRAM", True, 90, 650
                else:
                    nand_cls, has_dram, ctrl_sc, tbw_per_tb = "TLC (HMB)", False, (72 if b_low in SSD_TIER1_BRANDS else 52), 500
            else:
                if dram_spec_raw in ("есть", "да", "true") and "qlc" not in fl_low:
                    nand_cls, has_dram, ctrl_sc, tbw_per_tb = "TLC + DRAM", True, 86, 600
                elif b_low in SSD_TIER1_BRANDS and iface_clean in ("PCIe 5.0", "PCIe 4.0") and (r_spd or 0) >= 6500:
                    nand_cls, has_dram, ctrl_sc, tbw_per_tb = "TLC (HMB)", False, 76, 550
                else:
                    nand_cls, has_dram, ctrl_sc, tbw_per_tb = "Не указано", False, (52 if b_low in SSD_TIER1_BRANDS else 32), 200

        # Parse explicit TBW if mentioned in dedicated spec or additional info
        m_tbw_spec = parse_num(tbw_spec_raw)
        m_tbw = re.search(r"(?:tbw|ресурс)[^\d]{0,12}(\d{2,5})", add_raw.lower())
        tbw_val = int(round(m_tbw_spec)) if (m_tbw_spec and m_tbw_spec >= 20) else (int(m_tbw.group(1)) if m_tbw else int(round(tbw_per_tb * (cap_gb / 1000.0))))
        if cap_gb < 64:
            eff_tbw_per_tb = None
        else:
            eff_tbw_per_tb = tbw_val / (cap_gb / 1000.0)

        # Estimate default speeds if missing — strictly below honest entry points for each interface!
        r_v = r_spd or (9500.0 if iface_clean == "PCIe 5.0" else (3600.0 if iface_clean == "PCIe 4.0" else (1800.0 if iface_clean == "PCIe 3.0" else (450.0 if is_external else 420.0))))
        w_v = w_spd or (r_v * 0.8)
        has_heatsink = (rad_spec_raw in ("есть", "да", "true")) or any(k in full for k in ("heatsink", "радиатор", "with heat", "охлажден", "ps5", "lpx")) or bool(re.search(r"mz-v\w+cw\b", t_low))

        # 8 orthogonal sub-scores (0..100) — PURE quality, NO price!
        # 1. Capacity (log scale 120GB -> 4TB+)
        score_cap = round(float(np.clip((math.log2(max(120.0, cap_gb)) - math.log2(120.0)) / (math.log2(4000.0) - math.log2(120.0)) * 100.0, 10.0, 100.0)), 1)
        # 2. Speed (log scale 400 MB/s -> 14500 MB/s)
        avg_spd = 0.6 * r_v + 0.4 * w_v
        score_spd = round(float(np.clip((math.log2(max(350.0, avg_spd)) - math.log2(350.0)) / (math.log2(14200.0) - math.log2(350.0)) * 100.0, 12.0, 100.0)), 1)
        # 3. NAND & DRAM architecture (unknown strictly below honest QLC!)
        score_nand = 100.0 if nand_cls == "TLC + DRAM" else (80.0 if nand_cls == "TLC (HMB)" else (34.0 if nand_cls == "QLC" else 30.0))
        # 4. Endurance (TBW/TB)
        score_tbw = 22.0 if eff_tbw_per_tb is None else round(float(np.clip(25.0 + (eff_tbw_per_tb / 800.0) * 75.0, 22.0, 100.0)), 1)
        # 5. Interface generation
        iface_map = {"PCIe 5.0": 100.0, "PCIe 4.0": 86.0, "PCIe 3.0": 64.0, "USB / Внешний": 68.0, "Enterprise (U.2/SAS)": 88.0, "M.2 SATA": 42.0, "SATA III": 38.0}
        score_iface = iface_map.get(iface_clean, 45.0)
        # 6. Controller & sustained IOPS quality
        score_ctrl = float(ctrl_sc)
        # 7. Cooling / Heatsink & Form Factor
        score_cool = (96.0 if has_heatsink else 78.0) if is_m2 else (72.0 if is_external else 60.0)
        # 8. Brand & warranty trust
        score_brand = 95.0 if b_low in ("samsung", "western digital", "wd", "crucial", "sk hynix", "solidigm", "kioxia") else (84.0 if b_low in SSD_TIER1_BRANDS else (28.0 if b_low in ("без бренда", "ceamere") else 56.0))

        # Segment & Group
        if is_enterprise or is_legacy_ff:
            seg, grp = "Серверные / Архив (U.2 / SAS / mSATA)", "Сервер / Архив"
        elif is_external:
            seg, grp = "Внешние / Портативные USB", "Внешний USB"
        elif iface_clean == "PCIe 5.0":
            seg, grp = "M.2 PCIe 5.0 (Флагманы)", "NVMe PCIe 5.0"
        elif iface_clean == "PCIe 4.0":
            seg, grp = "M.2 PCIe 4.0 (Игры / ОС)", "NVMe PCIe 4.0"
        elif iface_clean == "PCIe 3.0":
            seg, grp = "M.2 PCIe 3.0", "NVMe PCIe 3.0"
        else:
            seg, grp = "2.5\" SATA (Апгрейд)", "SATA"

        is_main = not (is_enterprise or is_legacy_ff)
        if is_enterprise or is_legacy_ff:
            audit_c["enterprise_legacy_separated"] += 1

        # Scam SSD detector (e.g., unknown brand 2TB+ under 40k, or 4TB under 80k) & raw numeric SKU spam
        is_scam = (b_low not in SSD_TIER1_BRANDS) and ((cap_gb >= 1900 and price < 45000) or (cap_gb >= 3800 and price < 90000))
        if is_scam:
            flags.append("scam_ssd_detected")
            rec_aud("scam_ssd_detected", title, price, f"Подозрительно дешёвый ноунейм SSD {cap_disp} за {price:,} ₸")
        is_raw_sku = (b_low == "без бренда") and bool(re.match(r"^ssd\s+\d{6,}", t_low) or re.search(r"\brev\s*[<№]?\s*\d", t_low))
        if is_raw_sku:
            flags.append("raw_sku_nobrand")
            rec_aud("raw_sku_nobrand", title, price, "Карточка «Без бренда» с сырым артикулом вместо модели — отсеяна из чистого Парето")
        if r_spd is None or w_spd is None:
            flags.append("missing_speed")
        if nand_cls == "Не указано":
            flags.append("missing_nand")

        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, SSD_TIER1_BRANDS)
        is_susp = is_scam or is_raw_sku or (not r.get("_ok")) or (b_low == "без бренда" and rev == 0) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if has_dram:
            hl_parts.append("DRAM")
        if nand_cls == "TLC + DRAM":
            hl_parts.append("TLC")
        elif nand_cls == "QLC":
            hl_parts.append("QLC")
        if has_heatsink:
            hl_parts.append("Радиатор")

        tbw_suffix = f"({int(eff_tbw_per_tb)} TBW/ТБ)" if eff_tbw_per_tb is not None else "(—)"
        tbw_disp = f"{tbw_val} TBW {tbw_suffix}" if (m_tbw_spec or m_tbw or db_hit) else f"~{tbw_val} TBW {tbw_suffix}"
        sp = [
            ["Объём / Форм-фактор", f"{cap_disp} · {ff_raw or '—'}"],
            ["Интерфейс", iface_clean + (f" ({iface_raw})" if iface_raw and iface_clean.lower() not in iface_raw.lower() else "")],
            ["Скорость (Чт / Зап)", f"{int(r_spd) if r_spd else '~'+str(int(r_v))} / {int(w_spd) if w_spd else '~'+str(int(w_v))} МБ/с"],
            ["Память / DRAM", f"{nand_cls}" + (f" · {model_lbl}" if model_lbl else "")],
            ["Ресурс (TBW)", tbw_disp],
            ["Охлаждение / MTBF", ("С радиатором" if has_heatsink else "Без радиатора") + (f" · {mtbf_raw}" if mtbf_raw else "")],
        ]
        if add_raw:
            sp.append(["Дополнительно", add_raw[:220]])
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        base_mk = make_mkey(brand, title, f"{cap_bucket}|{iface_clean}|{'hs' if has_heatsink else 'no'}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": cap_bucket, "f2": iface_clean, "f3": nand_cls,
            "b1": has_dram, "b2": has_heatsink,
            "m1": int(r_v), "m2": int(cap_gb),
            "c1": cap_disp, "c2": f"{int(r_v)} / {int(w_v)} МБ/с",
            "c3": nand_cls, "c4": f"{iface_clean} · {tbw_val} TBW",
            "sp": sp,
            "s": [score_cap, score_spd, score_nand, score_tbw, score_iface, score_ctrl, score_cool, score_brand],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "ssds", "title": format_multi_store_title("SSD-накопители ", raw), "icon": "ssds",
        "all_main_label": "Все потребительские SSD",
        "search_placeholder": "Поиск: Samsung 990 Pro, KC3000, SN850X, NM790, Crucial T500, 2 ТБ, Gen5, DNS...",
        "score_labels": [
            "Объём (ГБ / ТБ)", "Скорость (МБ/с)", "Память и DRAM-буфер",
            "Ресурс (TBW/ТБ)", "Интерфейс (PCIe 5/4/SATA)", "Контроллер (IOPS/SLC)",
            "Радиатор / Форм-фактор", "Бренд и надёжность"
        ],
        "presets": [
            {"id": "balanced", "label": "Универсальный",      "w": [20, 18, 20, 12, 10, 10, 4, 6]},
            {"id": "pro",      "label": "Надёжность (TLC+DRAM)", "w": [14, 14, 30, 18,  6, 10, 2, 6],
             "constraints": {"b1": True}, "constraint_note": "Только накопители с DRAM-буфером"},
            {"id": "gaming",   "label": "Игры / PS5 / Скорость","w": [22, 26, 14,  8, 14,  8, 6, 2]},
            {"id": "capacity", "label": "Макс. объём (2–4 ТБ)", "w": [40, 14, 14, 12,  8,  6, 2, 4],
             "constraints": {"min_m2": 1900}, "constraint_note": "Только накопители объёмом от 2 ТБ и выше"},
            {"id": "upgrade",  "label": "Апгрейд / ОС",         "w": [16, 12, 24, 16,  6, 12, 4, 10]},
        ],
        "segments": [
            {"id": "M.2 PCIe 5.0 (Флагманы)",              "label": "PCIe 5.0"},
            {"id": "M.2 PCIe 4.0 (Игры / ОС)",             "label": "PCIe 4.0"},
            {"id": "M.2 PCIe 3.0",                         "label": "PCIe 3.0"},
            {"id": "2.5\" SATA (Апгрейд)",                 "label": "2.5\" SATA"},
            {"id": "Внешние / Портативные USB",            "label": "Внешние USB"},
            {"id": "Серверные / Архив (U.2 / SAS / mSATA)","label": "Сервер / Архив"},
        ],
        "budget_chips": [
            {"val": 40000, "label": "до 40k"}, {"val": 80000, "label": "до 80k"},
            {"val": 130000, "label": "до 130k"}, {"val": 220000, "label": "до 220k"}, {"val": 400000, "label": "до 400k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс SSD (0–100)"},
            {"id": "m1",  "label": "Скорость чтения (МБ/с)"},
            {"id": "m2",  "label": "Объём (ГБ)"},
            {"id": "tr",  "label": "Индекс доверия"},
        ],
        "f1_label": "Объём", "f2_label": "Интерфейс",
        "f3_label": "Память",
        "f3_options": [
            ["ALL", "Любая"],
            ["TLC + DRAM", "TLC + DRAM"],
            ["TLC (HMB)", "TLC (HMB / без DRAM)"],
            ["QLC", "QLC"],
            ["Не указано", "Не указано"],
        ],
        "b1_label": "С DRAM-буфером", "b2_label": "С радиатором",
        "grp_label": "Тип", "diamond_group": "NVMe PCIe 5.0",
        "cols": ["Объём", "Скорость", "Память / DRAM", "Интерфейс / TBW"],
        "color_map": {
            "NVMe PCIe 5.0": "#f59e0b", "NVMe PCIe 4.0": "#2563eb", "NVMe PCIe 3.0": "#10b981",
            "SATA": "#94a3b8", "Внешний USB": "#7c3aed", "Сервер / Архив": "#ec4899",
        },
        "flag_text": {
            "qlc_warning": "QLC-память или лотерея контроллеров — низкий ресурс и просадки скорости при заполнении",
            "gen5_speed_fixed": "Заявлен PCIe 5.0 при скорости PCIe 4.0 (<8500 МБ/с) — приведён к реальному классу",
            "scam_ssd_detected": "Подозрительно дешёвый ноунейм SSD большого объёма (риск фейк-ёмкости)",
            "raw_sku_nobrand": "Карточка «Без бренда» с сырым артикулом вместо названия модели — вынесена",
            "missing_speed": "В карточке не указана скорость чтения или записи",
            "missing_nand": "В карточке не указан тип чипов памяти (TLC/QLC)",
        },
        "audit_labels": {
            "nand_dram_rescued": "TLC/DRAM/QLC распознано из базы моделей",
            "gen5_speed_fixed": "Ложных PCIe 5.0 исправлено",
            "scam_ssd_detected": "Подозрительных ноунеймов отсеяно",
            "raw_sku_nobrand": "Сырых SKU «Без бренда» отсеяно",
            "enterprise_legacy_separated": "Серверных/архивных (U.2/SAS/mSATA) вынесено",
            "duplicates_flagged": "Дублей карточек помечено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    dram_cnt = sum(1 for r in records if r["main"] and r["b1"] and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}База TLC/DRAM/QLC · {dram_cnt} моделей с DRAM-буфером · отсеяны U.2/SAS",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("ssds", cfg, records, audit)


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
    is_yes,
    load_raw,
    make_mkey,
    parse_int_from,
    parse_num,
    save_category_outputs,
    load_extra_store_raws,
    format_store_summary,
    format_multi_store_title,
)
from .brands import PSU_BRANDS

# 12. PSU (POWER SUPPLIES) ANALYZER — CULTISTS/SPL TIER LIST + ATX 3.1 + BOMB FILTER
# ==============================================================================

# Verified PSU Tier List patterns: (regex, tier_label, tier_score)
# Tier A (92-100): Top LLC+DC-DC, Japanese caps, full protections, high transient handling
# Tier B (76-85): Solid midrange gaming PSUs
# Tier C (58-68): Acceptable budget PSUs (Bronze DC-DC)
# Tier E/F (12-28): Avoid / Dangerous group-regulated or no-APFC units!
_CYR_TO_LAT = str.maketrans("АВЕКМНОРСТХавекмнорстх", "ABEKMHOPCTXabekmhopctx")

PSU_TIER_DB: list[tuple[str, str, int]] = [
    # --- TIER A+ / A ---
    (r"seasonic.*(?:prime|vertex|focus\s*gx|focus\s*px|focus\s*sgx)", "Tier A", 98),
    (r"corsair.*(?:axi|hxi|rm\d{3,4}x|sf\d{3,4}\b|sf\d{3,4}l)", "Tier A", 97),
    (r"be\s*quiet.*(?:dark\s*power|straight\s*power\s*1[12]|pure\s*power\s*1[23]\s*m|power\s*zone\s*2)", "Tier A", 96),
    (r"super\s*flower.*leadex", "Tier A", 98),
    (r"fsp.*(?:hydro\s*ti|hydro\s*ptm|hydro\s*g\s*pro|vita\s*gm|dagger\s*pro|mega[\-\s]*\d{3,4}ti|mega\s*ti)", "Tier A", 95),
    (r"msi.*(?:meg\s*ai|mpg\s*ai|mpg\s*a\d{3,4}g|mpg\s*a\d{3,4}gs|pro\s*a\d{3,4}pl)", "Tier A", 94),
    (r"asus.*(?:rog\s*thor|rog\s*strix.*aura|rog\s*strix.*platinum|rog\s*loki)", "Tier A", 96),
    (r"(?:deepcool|gamerstorm).*(?:px\d{3,4}|pq\d{3,4}|pn\d{3,4}m|pn\d{3,4}d)", "Tier A", 92),
    (r"(?:adata|xpg).*(?:core\s*reactor|cybercore|fusion)", "Tier A", 95),
    (r"montech.*(?:titan\s*gold|titan\s*pla|century\s*ii|century\s*g5)", "Tier A", 94),
    (r"nzxt.*c(?:750|850|1000|1200|1500).*(?:gold|platinum|atx)", "Tier A", 95),
    (r"lian\s*li.*(?:edge|sp750|sp850)", "Tier A", 92),
    (r"phanteks.*(?:revolt|amp\s*gh|amp\s*v2)", "Tier A", 94),
    (r"thermaltake.*(?:toughpower\s*gf3|toughpower\s*pf3|toughpower\s*tf|toughpower\s*gf\s*a3)", "Tier A", 92),
    (r"1stplayer.*(?:ngdp|ngx)", "Tier A", 92),
    (r"cougar.*(?:polar|gex\s*x2|gex\s*pro)", "Tier A", 91),
    (r"enermax.*(?:revolution\s*d\.?f\.?\s*[x2]|platimax|maxtytan)", "Tier A", 92),
    (r"pccoo?ler.*(?:yn\d{3,4}|ys\d{3,4})", "Tier A", 90),
    (r"asrock.*(?:taichi|phantom\s*gaming|steel\s*legend)", "Tier A", 91),
    (r"fractal.*ion", "Tier A", 93),
    # --- TIER B ---
    (r"msi.*(?:mag\s*)?a\d{3,4}gl", "Tier B", 83),
    (r"corsair.*(?:rm\d{3,4}e|tx\d{3}m|cx\d{3}m)", "Tier B", 82),
    (r"asus.*(?:tuf\s*gaming.*(?:gold|\d{3,4}g)|prime.*(?:gold|ap-?\d{3,4}g)|ap-?\d{3,4}g)", "Tier B", 82),
    (r"gigabyte.*(?:ud\d{3,4}gm|aorus.*p\d{3,4}|ae\d{3,4}pm)", "Tier B", 80),
    (r"chieftec.*(?:polaris|vega|powerup|core|atmos)", "Tier B", 80),
    (r"be\s*quiet.*pure\s*power\s*1[12](?!\s*m)", "Tier B", 82),
    (r"(?:deepcool|gamerstorm).*(?:pm\d{3}d|dq\d{3}|pl\d{3}d)", "Tier B", 79),
    (r"zalman.*(?:teramax|acrux|gigamax\s*iii)", "Tier B", 80),
    (r"1stplayer.*(?:steampunk|armour|ack\s*gold)", "Tier B", 78),
    (r"cougar.*(?:gex\b|bxm|atlas|\bgr\s*\d{3,4})", "Tier B", 78),
    (r"cooler\s*master.*(?:mwe\s*gold|v\d{3,4}\s*sfx|gx\s*iii)", "Tier B", 82),
    (r"montech.*gamma\s*(?:ii|2|3)", "Tier B", 80),
    (r"ocypus.*iota", "Tier B", 78),
    (r"seasonic.*(?:g12|b12|core\s*g[cm])", "Tier B", 82),
    (r"thermaltake.*(?:toughpower\s*gt|toughpower\s*gx|\bgt\s*\d{3,4}|smart\s*bm3)", "Tier B", 77),
    # --- TIER C (Budget acceptable) ---
    (r"msi.*mag\s*a\d{3}bn", "Tier C", 66),
    (r"(?:deepcool|gamerstorm).*pk\d{3}d", "Tier C", 66),
    (r"be\s*quiet.*system\s*power\s*(?:9|10|11)", "Tier C", 64),
    (r"cooler\s*master.*mwe\s*(?:bronze|white)", "Tier C", 65),
    (r"chieftec.*(?:proton|task|bdf|element|value)", "Tier C", 62),
    (r"fsp.*(?:hydro\s*k|hyper|hv\s*pro|hexa)", "Tier C", 64),
    (r"cougar.*(?:vte|stc|xtc)", "Tier C", 60),
    (r"zalman.*(?:megamax|gigamax|decamax)", "Tier C", 62),
    (r"adata.*pylon", "Tier C", 66),
    (r"pccoo?ler.*(?:kf\d{3}|hw\d{3})", "Tier C", 56),
    (r"1stplayer.*(?:dk\s*premium|fk\s*series|black\.?sir)", "Tier C", 58),
    # --- TIER E / F (AVOID / DANGEROUS FOR GAMING!) ---
    (r"aerocool.*(?:vx\b|vx\s*plus|kcas|cylon|lux|eco|white)", "Tier F (Опасный)", 14),
    (r"(?:deepcool|gamerstorm).*pf\d{3}", "Tier D/E (Слабый)", 32),
    (r"thermaltake.*(?:smart\s*rgb|smart\s*\d{3}w\b|litepower|tr2\s*s)", "Tier E (Слабый)", 28),
    (r"gigabyte.*p(?:750|850)gm\b(?!.*ud)", "Tier F (Опасный)", 16),
    (r"\b(?:x-game|xtreon|exegate|crown|ginzzu|winard|accord|dexp|foxline|linkworld|powerman|julongfengbao|zuomax)\b", "Tier F (Опасный)", 16),
    (r"game\s*max.*(?:vp|gp|gm|ge|ec|rgb|2124-|2139-)(?!.*gx)", "Tier E (Слабый)", 26),
]

PSU_TIER1_BRANDS = {
    "seasonic", "corsair", "be quiet", "be quiet!", "super flower", "fsp", "fsp group",
    "msi", "asus", "deepcool", "gamerstorm", "adata", "xpg", "montech", "nzxt",
    "lian li", "phanteks", "fractal design", "enermax", "silverstone", "asrock",
    "cooler master", "thermaltake", "chieftec", "cougar", "zalman", "1stplayer",
    "gigabyte", "pccooler", "pccoler", "ocypus", "evga",
}


def analyze_psu():
    kaspi_raw = load_raw("psu")
    dns_raw = load_extra_store_raws("psu")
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
        title = str(r.get("title") or "")
        brand = str(r.get("brand") or "").strip() or "Без бренда"
        t_low = title.lower()
        b_low = brand.lower()
        flags = []

        w_raw = gspec(r, "power supplies*power", "Мощность (номинал)", "Мощность, Вт", "Мощность")
        cert_raw = gspec(r, "power supplies*80 plus certificate", "Сертификат 80 PLUS", "Соответствие стандарту", "Сертификат")
        ff_raw = gspec(r, "power supplies*form-factor", "Форм-фактор БП", "Форм-фактор")
        mod_raw = gspec(r, "power supplies*removable cables", "Отстегивающиеся кабели", "Возможность отсоединения кабелей", "Система кабелей")
        feat_raw = gspec(r, "Особенности")
        hpwr_raw = gspec(r, "power supplies*12vhpwr", "Наличие 12VHPWR", "Разъем питания 12VHPWR", "12V-2x6", "Количество PCI-E коннекторов (16-pin)").lower()
        if hpwr_raw in ("отсутствуют", "отсутствует"):
            hpwr_raw = ""
        prot_raw = gspec(r, "power supplies*protection", "Технологии защиты", "Системы защиты", "Безопасность", "Защита")
        # Sulpak exposes protections as separate boolean keys ("Защита от ...: Да"), which substring-match "Защита" -> "Да"
        if not prot_raw or prot_raw.strip().lower() in ("да", "есть", "true", "нет", "false", "1", "0"):
            s_prots = []
            for lbl, k in (
                ("SCP", "Защита от короткого замыкания (SCP)"),
                ("OPP/OLP", "Защита от перегрузки (OPP/OLP)"),
                ("OVP/UVP", "Защита от перенапряжения (OVP/UVP)"),
            ):
                if is_yes(gspec(r, k)):
                    s_prots.append(lbl)
            prot_raw = ", ".join(s_prots)
        cables_len_raw = gspec(r, "Длина кабелей")
        pcie_raw = gspec(
            r,
            "power supplies*number of pci-e connectors",
            "Количество разъемов 6+2 pin PCI-E",
            "Разъемы для питания видеокарты (PCI-E)",
            "Количество разъемов PCI-E",
            "Коннектор питания видеокарты 6+2 pin, шт",
            "Количество PCI-E коннекторов (8-pin)",
            "Количество PCI-E коннекторов (6-pin)",
        )
        m_pcie = re.search(r"(\d+)\s*[xх×]", pcie_raw.lower())
        if m_pcie:
            pcie_cnt = int(m_pcie.group(1))
        elif re.fullmatch(r"\s*\d+\s*", pcie_raw):
            pcie_cnt = int(pcie_raw.strip())
        elif "6+2" in pcie_raw or "8 pin" in pcie_raw:
            pcie_cnt = 1
        else:
            pcie_cnt = parse_num(pcie_raw)
        if not pcie_cnt and cables_len_raw:
            m_cl_pcie = re.findall(r"(?:(\d+)\s*[xх×]\s*)?(?:\d+\s*(?:\+\s*\d+\s*)*см\s*)?(?:pci[\-\s]*e|12v[\-\s]*2x6)", cables_len_raw.lower())
            if m_cl_pcie:
                pcie_cnt = sum(int(x) if x else 1 for x in m_cl_pcie)
        if not hpwr_raw and cables_len_raw and re.search(r"12v[\-\s]*2x6|12vhpwr|pci[\-\s]*e\s*5\.0", cables_len_raw.lower()):
            hpwr_raw = "12v-2x6"
        cpu_raw = gspec(
            r,
            "power supplies*number of cpu connectors",
            "Количество разъемов 4+4 pin CPU",
            "Разъемы для питания процессора (CPU)",
            "Количество разъемов CPU",
            "Количество разъемов питания процессора, шт",
        )
        m_cpu = re.search(r"(\d+)\s*[xх×]", cpu_raw.lower())
        if m_cpu:
            cpu_cnt = int(m_cpu.group(1))
        elif re.fullmatch(r"\s*\d+\s*", cpu_raw):
            cpu_cnt = int(cpu_raw.strip())
        elif "4+4" in cpu_raw or "8 pin" in cpu_raw or "4 pin" in cpu_raw:
            cpu_cnt = len(re.findall(r"4\+4|8\s*pin|4\s*pin", cpu_raw.lower()))
        else:
            cpu_cnt = parse_num(cpu_raw)
        if not cpu_cnt and cables_len_raw:
            m_cl_cpu = re.findall(r"(?:(\d+)\s*[xх×]\s*)?(?:\d+\s*(?:\+\s*\d+\s*)*см\s*)?питание\s+cpu", cables_len_raw.lower())
            if m_cl_cpu:
                cpu_cnt = sum(int(x) if x else 1 for x in m_cl_cpu)
        cool_raw = gspec(r, "power supplies*cooling", "Размеры вентиляторов", "Размер вентилятора", "Диаметр вентилятора, мм", "Диаметр вентилятора", "Система охлаждения")
        if cool_raw and re.fullmatch(r"\d+(?:[.,]\d+)?", cool_raw.strip()):
            cool_raw = f"{cool_raw.strip()} мм"
        hybrid_raw = gspec(r, "Переключатель режима работы вентилятора (Hybrid mode)").lower()
        if hybrid_raw in ("есть", "да", "true"):
            cool_raw = (cool_raw + " · Zero RPM").strip(" ·")
        wt_raw = gspec(r, "power supplies*weight", "Вес изделия", "Вес, кг", "Вес")
        atx_ver_raw = gspec(r, "Соответствие стандартам", "Версия ATX 12V", "Версия ATX")
        full = f"{title} | {brand} | {cert_raw} | {ff_raw} | {prot_raw} | {atx_ver_raw} | {pcie_raw} | {cables_len_raw}".lower()

        # Non-desktop / industrial (DIN-rail, TFX, FlexATX, server redundant, mining bricks)
        is_sfx = "sfx" in ff_raw.lower() or "sfx" in t_low
        is_mining = any(k in t_low or k in b_low for k in ("julongfengbao", "zuomax", "mining", "майнинг"))
        is_ind = is_mining or ff_raw in ("DIN-рейка", "TFX", "FlexATX") or any(k in t_low for k in ("din-", "din ", "серверн", "redundant", "tfx", "flexatx", "1u ", "2u ", "hpe ", "dell ", "supermicro"))
        if is_ind:
            rec_aud("industrial_separated", title, price, f"Вынесен из десктопных БП ({'майнинг-блок' if is_mining else (ff_raw or 'серверный/DIN')})")

        # Power Watts
        watts = parse_num(w_raw)
        if not watts or watts < 150 or watts > 2500:
            m_w = re.search(r"\b(2000|1650|1600|1500|1350|1300|1250|1200|1050|1000|950|900|850|800|750|700|650|600|550|500|450|400|350|300)\s*(?:w|вт|ватт)?\b", t_low)
            watts = float(m_w.group(1)) if m_w else 500.0
        w_i = int(round(watts))
        if w_i >= 1500 and price < 90000 and b_low not in PSU_TIER1_BRANDS and not is_ind:
            is_ind = True
            rec_aud("industrial_separated", title, price, f"Майнинг/нереалистичный БП {w_i} Вт за {price:,} ₸")

        # 80 PLUS efficiency (guard against fake Titanium/Platinum typos on budget cards & DNS Platinum/Titanium mix-ups!)
        c_low = (cert_raw + " " + title).lower()
        if "titanium" in cert_raw.lower() and "platinum" in t_low and "titanium" not in t_low:
            cert, score_eff = "80+ Platinum", 94.0
            flags.append("datasheet_corrected")
            rec_aud("datasheet_corrected", title, price, "В карточке указан 80+ Titanium, но модель имеет сертификат 80+ Platinum")
        elif "titanium" in c_low:
            cert, score_eff = "80+ Titanium", 100.0
            if price < 75000 and b_low not in ("seasonic", "be quiet", "be quiet!", "super flower", "corsair", "asus", "fsp", "fsp group"):
                flags.append("psu_fake_cert")
                rec_aud("psu_fake_cert", title, price, f"Подозрительный 80+ Titanium за {price:,} ₸ (помечено в доверии, без искажения индекса)")
        elif "platinum" in c_low:
            cert, score_eff = "80+ Platinum", 94.0
            if price < 48000 and b_low not in PSU_TIER1_BRANDS:
                flags.append("psu_fake_cert")
                rec_aud("psu_fake_cert", title, price, f"Подозрительный 80+ Platinum за {price:,} ₸ (помечено в доверии, без искажения индекса)")
        elif "gold" in c_low:
            cert, score_eff = "80+ Gold", 86.0
        elif "silver" in c_low:
            cert, score_eff = "80+ Silver", 72.0
        elif "bronze" in c_low:
            cert, score_eff = "80+ Bronze", 64.0
        elif "standard" in c_low or "standart" in c_low or "white" in c_low or "80 plus" in c_low or "80+" in c_low:
            cert, score_eff = "80+ Standard", 44.0
        else:
            cert, score_eff = "Нет 80+", 18.0

        mod_low = mod_raw.lower()
        feat_low = feat_raw.lower()
        is_non_mod_explicit = ("немодульн" in mod_low or "не модульн" in mod_low or mod_low in ("нет", "false", "0"))
        is_mod = (not is_non_mod_explicit) and (
            ("модульн" in mod_low)
            or mod_low in ("true", "полностью", "частично", "да", "есть")
            or ("модульное подключение" in feat_low and "немодульное" not in feat_low)
            or any(k in t_low for k in ("modular", "модульн", "full mod"))
        )

        # PSU Tier List lookup (normalize Cyrillic lookalike letters like PN750М -> PN750M!)
        tier_haystack = f"{brand} {title}".translate(_CYR_TO_LAT)
        cert_missing_like = cert_raw.strip().lower() in ("", "нет", "простой", "без сертификата", "отсутствует", "none", "no")
        if cert == "Нет 80+" and cert_missing_like:
            if re.search(r"corsair.*hx\d{3,4}i\b|(?:deepcool|gamerstorm).*\bpx\d{3,4}p\b", tier_haystack, re.I):
                cert, score_eff = "80+ Platinum", 94.0
                flags.append("datasheet_corrected")
                rec_aud("datasheet_corrected", title, price, "Сертификат 80+ Platinum восстановлен по официальному даташиту серии")
            elif re.search(
                r"(?:deepcool|gamerstorm).*(?:\bpn\d{3,4}[dm]\b|\bpq\d{3,4}[gm]\b|\bpx\d{3,4}g\b)|"
                r"corsair.*rm\d{3,4}[xe]\b|"
                r"seasonic.*(?:focus\s*gx|vertex\s*gx)|"
                r"super\s*flower.*leadex|"
                r"msi.*(?:mpg\s*a\d{3,4}g|mag\s*a\d{3,4}gl)|"
                r"be\s*quiet.*(?:pure\s*power\s*1[23]\s*m|straight\s*power\s*1[12])|"
                r"1stplayer.*ngdp|"
                r"(?:adata|xpg).*core\s*reactor|"
                r"montech.*(?:titan\s*gold|century\s*(?:ii|g5))|"
                r"thermaltake.*toughpower\s*gt\b|"
                r"chieftec.*(?:core\s*\d{3,4}|powerup\s*\d{3,4})",
                tier_haystack,
                re.I,
            ):
                cert, score_eff = "80+ Gold", 86.0
                flags.append("datasheet_corrected")
                rec_aud("datasheet_corrected", title, price, "Сертификат 80+ Gold восстановлен по официальному даташиту Tier A/B серии")
            elif re.search(
                r"(?:deepcool|gamerstorm).*(?:\bpl\d{3,4}d\b|\bpk\d{3,4}d\b)|"
                r"thermaltake.*smart\s*bm3\b",
                tier_haystack,
                re.I,
            ):
                cert, score_eff = "80+ Bronze", 64.0
                flags.append("datasheet_corrected")
                rec_aud("datasheet_corrected", title, price, "Сертификат 80+ Bronze восстановлен по официальному даташиту серии")
        if not is_mod and not is_non_mod_explicit and not mod_raw and re.search(r"lian\s*li.*\bsp(?:750|850|1000)p?\b", tier_haystack, re.I):
            is_mod = True
            flags.append("datasheet_corrected")
            rec_aud("datasheet_corrected", title, price, "Серия Lian Li SP750/SP850/SP850P V2 — полностью модульная (отсутствует в карточке)")
        if re.search(r"pk\d{3}d", tier_haystack, re.I) and cert in ("80+ Titanium", "80+ Platinum", "80+ Gold"):
            cert, score_eff = "80+ Bronze", 64.0
            flags.append("psu_fake_cert")
            rec_aud("psu_fake_cert", title, price, "Серия PK-D имеет сертификат 80+ Bronze (ошибка карточки Kaspi)")

        tier_lbl, tier_sc = None, None
        for pat, tl, ts in PSU_TIER_DB:
            if re.search(pat, tier_haystack, re.I):
                tier_lbl, tier_sc = tl, float(ts)
                break

        # ATX 3.0 / 3.1 + 12VHPWR / 12V-2x6 (reject Kaspi checkbox typos on ancient Standard/Tier E-F units!)
        explicit_atx3 = any(k in full for k in ("atx 3.1", "atx3.1", "atx 3.0", "atx3.0", "pcie5", "pcie 5", "12vhpwr", "12v-2x6", "pg5", "gen 5", "gen5"))
        is_known_bad = tier_lbl is not None and any(x in tier_lbl for x in ("Tier F", "Tier E", "Tier D"))
        has_atx3 = explicit_atx3 or (hpwr_raw not in ("", "нет", "false", "0") and not is_known_bad and cert in ("80+ Bronze", "80+ Gold", "80+ Platinum", "80+ Titanium") and b_low in PSU_TIER1_BRANDS and w_i >= 650)
        is_atx31 = any(k in full for k in ("3.1", "12v-2x6", "pcie 5.1", "pcie5.1", "dark power 14", "pure power 13", "century ii", "ngdp"))

        wt_kg = parse_num(wt_raw)
        if wt_kg and wt_kg > 15:
            wt_kg = wt_kg / 1000.0

        # Heuristic tier if not explicitly in PSU_TIER_DB
        if tier_lbl is None:
            if b_low == "без бренда" or (cert == "Нет 80+" and w_i >= 550) or (wt_kg and wt_kg < 1.25 and w_i >= 550):
                tier_lbl, tier_sc = "Tier F (Опасный)", 18.0
            elif b_low in PSU_TIER1_BRANDS and cert in ("80+ Titanium", "80+ Platinum", "80+ Gold") and is_mod and has_atx3:
                tier_lbl, tier_sc = "Tier A (оценка)", 88.0
            elif b_low in PSU_TIER1_BRANDS and cert in ("80+ Titanium", "80+ Platinum", "80+ Gold"):
                tier_lbl, tier_sc = "Tier B (оценка)", 78.0
            elif b_low in PSU_TIER1_BRANDS and cert == "80+ Bronze":
                tier_lbl, tier_sc = "Tier C (оценка)", 62.0
            else:
                tier_lbl, tier_sc = "Не проверен / Риск", 34.0

        is_danger = "Tier F" in tier_lbl or "Tier E" in tier_lbl or "Tier D/E" in tier_lbl or (cert == "Нет 80+" and w_i >= 500 and price < 25000)
        is_unverified_low = (tier_lbl == "Не проверен / Риск")
        if "Tier F" in tier_lbl or (cert == "Нет 80+" and w_i >= 600 and b_low not in PSU_TIER1_BRANDS):
            flags.append("psu_danger_bomb")
            rec_aud("psu_danger_bomb", title, price, f"Опасный/ненадёжный БП ({tier_lbl}, {cert}, {w_i} Вт)")
        elif is_danger:
            flags.append("psu_weak_tier")
            rec_aud("psu_weak_tier", title, price, f"Устаревшая схемотехника ({tier_lbl}) — не рекомендуется под мощные GPU")
        elif is_unverified_low:
            flags.append("psu_weak_tier")
            rec_aud("psu_weak_tier", title, price, f"Непроверенный БП ({brand}, {cert}, {w_i} Вт) — отсеян из чистого Парето")

        # 8 orthogonal sub-scores (0..100)
        # 1. Reliability / Tier List (most important for PSU!)
        score_tier = float(tier_sc)
        # 2. Power capacity (400W -> 1200W+)
        score_pow = round(float(np.clip((w_i - 350.0) / 850.0 * 100.0, 14.0, 100.0)), 1)
        # 3. 80 PLUS efficiency (score_eff)
        # 4. ATX 3.0 / 3.1 & actual 12V-2x6 / 12VHPWR connector presence
        has_16pin_conn = bool(hpwr_raw and hpwr_raw not in ("нет", "false", "0")) or bool(
            re.search(r"12v[\-\s]*2x6|12vhpwr|16[\-\s]*pin", full)
        )
        score_atx3 = (
            100.0 if (is_atx31 and has_16pin_conn)
            else (90.0 if (has_atx3 and has_16pin_conn)
            else (72.0 if is_atx31
            else (66.0 if has_atx3
            else (52.0 if (pcie_cnt and pcie_cnt >= 3)
            else 32.0))))
        )
        # 5. Protections — canonical 6-key set {ovp, uvp, scp, opp, ocp, otp} (no EN/RU double-counting!)
        p_low = prot_raw.lower()
        p_keys = set()
        for key, pats in (
            ("ovp", (r"\bovp\b", r"перенапр", r"повышен")),
            ("uvp", (r"\buvp\b", r"понижен")),
            ("scp", (r"\bscp\b", r"коротк")),
            ("opp", (r"\bopp\b", r"\bolp\b", r"перегруз")),
            ("ocp", (r"\bocp\b", r"сверхток", r"перегруз\w*\s+по\s+току", r"по току")),
            ("otp", (r"\botp\b", r"перегрев")),
        ):
            if any(re.search(pat, p_low) for pat in pats):
                p_keys.add(key)
        p_cnt = len(p_keys)
        score_prot = min(100.0, 34.0 + p_cnt * 11.0) if p_cnt else (84.0 if score_tier >= 85 else (66.0 if score_tier >= 65 else 35.0))
        # 6. Modularity & Connectors
        score_mod = (90.0 if is_mod else 46.0) + (10.0 if (cpu_cnt and cpu_cnt >= 2) else 0.0)
        score_mod = min(100.0, score_mod)
        # 7. Cooling & Quietness (135/140mm FDB, zero-RPM)
        has_big_fan = any(k in (cool_raw + " " + title).lower() for k in ("135", "140", "13.5 см", "14 см", "13,5 см", "silent", "zero rpm", "полупассив", "безвентил"))
        score_cool = 92.0 if has_big_fan else (76.0 if score_tier >= 80 else 58.0)
        # 8. Brand & Warranty
        score_brand = 95.0 if b_low in ("seasonic", "corsair", "be quiet", "be quiet!", "super flower", "fsp", "fsp group") else (84.0 if b_low in PSU_TIER1_BRANDS else 36.0)

        # Segment & Group
        if is_ind:
            seg, grp = "Серверные / TFX / DIN", "Промышленный / TFX"
        elif is_sfx:
            seg, grp = "SFX / Компактные (ITX)", "SFX Компакт"
        elif "Tier A" in tier_lbl:
            seg, grp = "Tier A · Топ надёжность (Gold/Plat/ATX 3.1)", "Tier A (Топ)"
        elif "Tier B" in tier_lbl:
            seg, grp = "Tier B · Хороший игровой", "Tier B (Хороший)"
        elif "Tier C" in tier_lbl:
            seg, grp = "Tier C · Бюджетный (Bronze)", "Tier C (Бюджет)"
        else:
            seg, grp = "Бюджет / Риск (Tier D–F / без 80+)", "Риск / Без 80+"

        if not cpu_cnt or not pcie_cnt:
            flags.append("missing_connectors")
        if not prot_raw:
            flags.append("missing_protections")
        if not cool_raw:
            flags.append("missing_cooling")

        is_main = (not is_ind)
        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, PSU_TIER1_BRANDS)
        is_susp = is_ind or ("psu_danger_bomb" in flags) or ("psu_weak_tier" in flags) or ("psu_fake_cert" in flags) or (not r.get("_ok")) or (b_low == "без бренда" and rev == 0) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if is_atx31:
            hl_parts.append("ATX 3.1 / 12V-2x6")
        elif has_atx3:
            hl_parts.append("ATX 3.0 / 12VHPWR")
        if is_mod:
            hl_parts.append("Модульный")
        if is_sfx:
            hl_parts.append("SFX")

        w_bucket = "1000 Вт+" if w_i >= 1000 else ("850 Вт" if w_i >= 800 else ("750 Вт" if w_i >= 700 else ("650 Вт" if w_i >= 600 else "≤550 Вт")))
        if tier_lbl == "Tier A":
            tier_bucket = "Tier A (Топ)"
        elif tier_lbl == "Tier A (оценка)":
            tier_bucket = "Tier A (оценка)"
        elif "Tier B" in tier_lbl:
            tier_bucket = "Tier B (Хороший)"
        elif "Tier C" in tier_lbl:
            tier_bucket = "Tier C (Бюджет)"
        else:
            tier_bucket = "Риск / Не проверен"

        sp = [
            ["Тир надёжности", f"{tier_lbl} (балл {int(tier_sc)}/100)"],
            ["Мощность и 80 PLUS", f"{w_i} Вт · {cert}"],
            ["ATX 3.x / Кабели", ("ATX 3.1 / 12V-2x6" if is_atx31 else ("ATX 3.0 / 12VHPWR" if has_atx3 else "Стандарт PCIe 8-pin")) + (" · Модульный" if is_mod else " · Немодульный")],
            ["Форм-фактор / Вес", f"{ff_raw or 'ATX'}" + (f" · {wt_kg:.2f} кг" if wt_kg else "")],
            ["Разъёмы CPU / PCIe", f"CPU: {int(cpu_cnt) if cpu_cnt else '—'} · PCIe: {int(pcie_cnt) if pcie_cnt else '—'}"],
            ["Защиты / Охлаждение", f"{prot_raw or '—'} · {cool_raw or '—'}"],
        ]
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        base_mk = make_mkey(brand, title, f"{w_i}|{cert}|{'m' if is_mod else 'n'}|{'3' if has_atx3 else '2'}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": cert, "f2": w_bucket, "f3": tier_bucket,
            "b1": has_atx3, "b2": is_mod,
            "m1": w_i, "m2": int(tier_sc),
            "c1": f"{w_i} Вт · {cert}", "c2": tier_lbl,
            "c3": "ATX 3.1" if is_atx31 else ("ATX 3.0" if has_atx3 else "ATX 2.x"),
            "c4": ("Модульный" if is_mod else "Немодульный") + (f" · {ff_raw}" if is_sfx else ""),
            "sp": sp,
            "s": [score_tier, score_pow, score_eff, score_atx3, score_prot, score_mod, score_cool, score_brand],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "psu", "title": format_multi_store_title("Блоки питания (PSU) ", raw), "icon": "psu",
        "all_main_label": "Все надёжные БП",
        "search_placeholder": "Поиск: Seasonic, Corsair RM850x, MSI A850GL, DeepCool PX/PN, 1STPLAYER NGDP, SFX, ATX 3.1, DNS...",
        "score_labels": [
            "Надёжность (Tier List)", "Мощность (Вт)", "КПД (80 PLUS)",
            "ATX 3.0/3.1 (12V-2x6)", "Защиты (OVP/OCP/OTP)", "Модульность и разъёмы",
            "Тишина / Вентилятор", "Бренд и гарантия"
        ],
        "presets": [
            {"id": "balanced", "label": "Универсальный",       "w": [30, 18, 14, 14, 8, 6, 4, 6]},
            {"id": "rtx50",    "label": "Под RTX 40 / 50 (ATX 3)", "w": [28, 22, 12, 22, 6, 6, 2, 2],
             "constraints": {"b1": True, "min_m1": 650}, "constraint_note": "Только ATX 3.0/3.1 (12VHPWR / 12V-2x6) мощностью от 650 Вт"},
            {"id": "top",      "label": "Макс. надёжность (Tier A)", "w": [40, 12, 16, 10, 8, 4, 4, 6],
             "constraints": {"f3": "Tier A (Топ)"}, "constraint_note": "Только подтверждённые модели Tier A"},
            {"id": "quiet",    "label": "Тихий ПК (Gold/Plat)",  "w": [26, 12, 20,  8, 6, 6, 16, 6]},
            {"id": "budget",   "label": "Безопасный бюджет",     "w": [34, 16, 16,  6, 10, 4, 4, 10]},
        ],
        "segments": [
            {"id": "Tier A · Топ надёжность (Gold/Plat/ATX 3.1)", "label": "Tier A (Топ)"},
            {"id": "Tier B · Хороший игровой",                    "label": "Tier B (Игровой)"},
            {"id": "Tier C · Бюджетный (Bronze)",                 "label": "Tier C (Бюджет)"},
            {"id": "SFX / Компактные (ITX)",                      "label": "SFX (ITX)"},
            {"id": "Бюджет / Риск (Tier D–F / без 80+)",          "label": "Риск / Tier D–F"},
            {"id": "Серверные / TFX / DIN",                       "label": "TFX / Сервер"},
        ],
        "budget_chips": [
            {"val": 35000, "label": "до 35k"}, {"val": 60000, "label": "до 60k"},
            {"val": 90000, "label": "до 90k"}, {"val": 140000, "label": "до 140k"}, {"val": 250000, "label": "до 250k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс БП (0–100)"},
            {"id": "m2",  "label": "Надёжность Tier List (0–100)"},
            {"id": "m1",  "label": "Мощность (Вт)"},
            {"id": "tr",  "label": "Индекс доверия"},
        ],
        "f1_label": "Сертификат", "f2_label": "Мощность",
        "f3_label": "Тир",
        "f3_options": [
            ["ALL", "Любой"],
            ["Tier A (Топ)", "Tier A (подтверждён)"],
            ["Tier A (оценка)", "Tier A (оценка)"],
            ["Tier B (Хороший)", "Tier B (Хороший)"],
            ["Tier C (Бюджет)", "Tier C (Бюджет)"],
            ["Риск / Не проверен", "Риск / Не проверен"],
        ],
        "b1_label": "ATX 3.0/3.1 (12VHPWR)", "b2_label": "Модульный",
        "grp_label": "Тир", "diamond_group": "Tier A (Топ)",
        "cols": ["Мощность / 80+", "Тир надёжности", "Стандарт", "Кабели / Формат"],
        "color_map": {
            "Tier A (Топ)": "#f59e0b", "Tier B (Хороший)": "#2563eb", "Tier C (Бюджет)": "#10b981",
            "SFX Компакт": "#7c3aed", "Риск / Без 80+": "#ef4444", "Промышленный / TFX": "#94a3b8",
        },
        "flag_text": {
            "psu_danger_bomb": "ОПАСНЫЙ БП (Tier F / без 80+ / дешёвая схемотехника) — отсеян из чистых рейтингов!",
            "psu_weak_tier": "Слабый/непроверенный БП (Tier D/E или без проверки) — вынесен из чистого Парето",
            "psu_fake_cert": "Подозрительный 80+ Titanium/Platinum в бюджетном сегменте — скорректировано",
            "datasheet_corrected": "Сертификат или модульность уточнены по официальному даташиту модели",
            "missing_connectors": "В карточке не указано количество разъёмов CPU/PCIe",
            "missing_protections": "В карточке не указаны системы защиты (OVP/OPP/SCP)",
            "missing_cooling": "В карточке не указан диаметр вентилятора / охлаждение",
        },
        "audit_labels": {
            "psu_danger_bomb": "Опасных БП (Tier F / без 80+) отсеяно",
            "psu_weak_tier": "Слабых / непроверенных БП отсеяно",
            "psu_fake_cert": "Ошибочных 80+ Titanium/Platinum скорректировано",
            "datasheet_corrected": "Уточнений по даташиту (80+ / модульность)",
            "industrial_separated": "Серверных / TFX / Майнинг / DIN вынесено",
            "duplicates_flagged": "Дублей карточек помечено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    ta_cnt = sum(1 for r in records if r["main"] and "Tier A" in r["grp"] and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}База PSU Tier List · {ta_cnt} моделей Tier A · {audit_c.get('psu_danger_bomb', 0)} опасных отсеяно",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("psu", cfg, records, audit)


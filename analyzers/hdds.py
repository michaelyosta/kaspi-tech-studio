from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

import numpy as np

from .brands import HDD_BRANDS
from .common import (
    apply_dedup_and_pareto,
    compute_trust,
    gspec,
    load_raw,
    make_mkey,
    parse_num,
    save_category_outputs,
    load_extra_store_raws,
    format_store_summary,
    format_multi_store_title,
)

# ==============================================================================
# DATASHEET HDD MODEL DATABASE (CMR vs SMR, Class, True RPM, Workload, Helium)
# Tuple: (regex, series_label, drive_class, rec_tech, rpm_default, workload_tb_yr, helium_min_tb, class_score)
# ==============================================================================
HDD_MODEL_DB: list[tuple[str, str, str, str, int, int, int, int]] = [
    # --- Western Digital / HGST Enterprise ---
    (r"wuh72\d+|huh72\d+",             "WD Ultrastar DC HC5xx (He)",   "Enterprise",          "CMR", 7200, 550, 12, 100),
    (r"wus72\d+|hus72\d+",             "WD/HGST Ultrastar DC HC3xx",   "Enterprise",          "CMR", 7200, 550, 14,  96),
    (r"wd\d+(?:kryz|fryz|fbyz)",       "WD Gold Enterprise",           "Enterprise",          "CMR", 7200, 550, 12,  98),

    # --- Western Digital Red Pro / Red Plus / Red SMR ---
    (r"wd\d+(?:kfgx|kfbx|ffbx|ffwx)",  "WD Red Pro (NAS 7200)",        "NAS Pro",             "CMR", 7200, 550, 12,  94),
    (r"wd\d+efgx",                     "WD Red Plus (NAS 7200 CMR)",   "NAS",                 "CMR", 7200, 180, 12,  86),
    (r"wd\d+(?:efpx|efzz|efzx|efrx)",  "WD Red Plus (NAS CMR)",        "NAS",                 "CMR", 5400, 180, 12,  84),
    (r"wd\d+efax",                     "WD Red (⚠️ SMR)",              "Десктоп",             "SMR", 5400, 180, 99,  46),

    # --- Western Digital Purple Pro / Purple ---
    (r"wd\d+purp",                     "WD Purple Pro (CCTV 7200)",    "Видеонаблюдение Pro", "CMR", 7200, 550, 10,  92),
    (r"wd\d+(?:pur[xzaum]|ejr[xz])",   "WD Purple (CCTV 24/7)",        "Видеонаблюдение",     "CMR", 5400, 180, 10,  76),

    # --- Western Digital Black / Blue / Green ---
    (r"wd\d+fz[eb]x",                  "WD Black Performance",         "Десктоп Pro",         "CMR", 7200, 300, 99,  84),
    (r"wd\d+(?:azlx|aaks)",            "WD Blue 7200 (CMR)",           "Десктоп",             "CMR", 7200,  55, 99,  64),
    (r"wd\d+(?:ezax|eaaz|ezrz|ezzx|earz|earx)", "WD Blue / Green (CMR)", "Десктоп",           "CMR", 5400,  55, 99,  58),
    (r"wd\d+ezbx",                     "WD Blue 7200 (SMR)",           "Десктоп",             "SMR", 7200,  55, 99,  46),
    (r"wd\d+ezaz",                     "WD Blue (SMR)",                "Десктоп",             "SMR", 5400,  55, 99,  44),
    (r"wd\d+spzx",                     "WD Blue 2.5\" (SMR)",          "Ноутбук 2.5\"",       "SMR", 5400,  55, 99,  42),
    (r"wd\d+(?:lpzx|lpcx|jpvx)",       "WD Blue 2.5\" (CMR)",          "Ноутбук 2.5\"",       "CMR", 5400,  55, 99,  54),

    # --- Seagate Exos / IronWolf Pro / IronWolf / SkyHawk AI / SkyHawk / BarraCuda ---
    (r"st\d+nm\d+[a-z0-9]*|\bexos\b",  "Seagate Exos Enterprise",      "Enterprise",          "CMR", 7200, 550, 12,  98),
    (r"st\d+nt\d+|ironwolf\s*pro",     "Seagate IronWolf Pro",         "NAS Pro",             "CMR", 7200, 550, 12,  95),
    (r"st\d+vn\d+|\bironwolf\b",       "Seagate IronWolf NAS",         "NAS",                 "CMR", 5400, 180, 10,  84),
    (r"st\d+ve\d+|skyhawk\s*ai",       "Seagate SkyHawk AI",           "Видеонаблюдение Pro", "CMR", 7200, 550, 10,  92),
    (r"st(?:2000vx015|4000vx005|4000vx013|6000vx0003)", "Seagate SkyHawk (⚠️ SMR)", "Видеонаблюдение", "SMR", 5900, 180, 99, 58),
    (r"st\d+vx\d+|\bskyhawk\b|ds\d+hkvs", "Seagate SkyHawk / OEM CCTV","Видеонаблюдение",     "CMR", 5400, 180, 10,  76),
    (r"st(?:500|1000)dm0(?:02|03|09|10)|st31000524ns", "Seagate BarraCuda (CMR)", "Десктоп",  "CMR", 7200,  55, 99,  62),
    (r"st\d+dm0(?:08|14)",             "Seagate BarraCuda 7200 (SMR)", "Десктоп",             "SMR", 7200,  55, 99,  46),
    (r"st\d+dm0(?:03|04|05)",          "Seagate BarraCuda (SMR)",      "Десктоп",             "SMR", 5400,  55, 99,  44),
    (r"st2000dl003",                   "Seagate Barracuda Green (CMR)","Десктоп",             "CMR", 5900,  55, 99,  54),
    (r"st500lm021",                    "Seagate Thin 2.5\" (CMR)",     "Ноутбук 2.5\"",       "CMR", 7200,  55, 99,  60),
    (r"st\d+lm0(?:15|30|35|48)",       "Seagate BarraCuda 2.5\" (SMR)","Ноутбук 2.5\"",       "SMR", 5400,  55, 99,  42),

    # --- Toshiba Enterprise MG / S300 AI / X300 / N300 / S300 / P300 / DT01 / L200 ---
    (r"s300\s*ai|mg\d{2}a[cd]a\d+te-v","Toshiba S300 AI Surveillance","Видеонаблюдение Pro","CMR", 7200, 550, 12,  92),
    (r"mg\d{2}a[cd]a\d+",              "Toshiba MG Enterprise",        "Enterprise",          "CMR", 7200, 550, 12,  98),
    (r"x300\s*(?:pro|performance)|hdwr[45]\d+|hdwf\d+", "Toshiba X300 Performance", "Десктоп Pro", "CMR", 7200, 300, 99, 82),
    (r"hdwr\d+|\bn300\b",              "Toshiba N300 NAS",             "NAS",                 "CMR", 7200, 180, 12,  88),
    (r"hdwt3\d+|s300\s*pro",           "Toshiba S300 Pro (CMR)",       "Видеонаблюдение Pro", "CMR", 7200, 180, 99,  84),
    (r"hdwt[78]\d+|\bs300\b",          "Toshiba S300 (SMR CCTV)",      "Видеонаблюдение",     "SMR", 5400, 180, 99,  58),
    (r"dt01aba",                       "Toshiba DT01ABA (CMR)",        "Десктоп",             "CMR", 5700,  55, 99,  58),
    (r"hdwd1\d+|dt01aca",              "Toshiba P300 / DT01 (CMR)",    "Десктоп",             "CMR", 7200,  55, 99,  64),
    (r"hdwd2\d+",                      "Toshiba P300 Gen2 (SMR)",      "Десктоп",             "SMR", 5400,  55, 99,  44),
    (r"mq01ab",                        "Toshiba MQ01 2.5\" (CMR)",     "Ноутбук 2.5\"",       "CMR", 5400,  55, 99,  54),
    (r"mq04ab|hdwl1\d+",               "Toshiba L200 / MQ04 2.5\" (SMR)", "Ноутбук 2.5\"",    "SMR", 5400,  55, 99,  42),

    # --- Synology NAS ---
    (r"hat53\d{2}",                    "Synology Enterprise HAT5300",  "Enterprise",          "CMR", 7200, 550, 12,  96),
    (r"hat33\d{2}",                    "Synology Plus HAT3300",        "NAS",                 "CMR", 5400, 180, 12,  84),

    # --- HGST / Hitachi ---
    (r"hts72\d+",                      "HGST Travelstar 7K 2.5\" (CMR)","Ноутбук 2.5\"",      "CMR", 7200,  55, 99,  62),
    (r"hts54\d+",                      "HGST Travelstar 5K 2.5\" (CMR)","Ноутбук 2.5\"",      "CMR", 5400,  55, 99,  54),
    (r"0a35831|hds72\d+",              "Hitachi Deskstar 7K (CMR)",    "Десктоп",             "CMR", 7200,  55, 99,  60),
]

HDD_TIER1_BRANDS = {"western digital", "wd", "seagate", "toshiba", "hgst", "hitachi", "synology"}
HDD_OEM_CCTV_BRANDS = {"dahua", "hikvision"}
HDD_SERVER_OEM_BRANDS = {"hp", "hpe", "dell", "huawei", "fujitsu", "ibm", "lenovo", "cisco"}
HDD_REFURB_SUSPECT_BRANDS = {"alihdd", "blackview", "без бренда"}

SAS_MODEL_RE = re.compile(
    r"al520\d|al1[45]seb|has53\d{2}|st\d+nm0(?:096|18b|25b|02g|13g|07h)|st\d+mm\d+|st3\d+ss|st3\d+lc|hus15\d+|c10k\d+|nlsas",
    re.IGNORECASE,
)


def _extract_cap_tb(cap_raw: str, title: str) -> tuple[float, bool]:
    """Return (capacity_tb, cap_fixed_from_part_number)."""
    cap_gb = parse_num(cap_raw)
    if cap_gb and ("тб" in cap_raw.lower() or "tb" in cap_raw.lower()) and cap_gb <= 40:
        cap_gb *= 1000.0
    if not cap_gb:
        m_tb = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:тб|tb)\b", title.lower())
        m_gb = re.search(r"\b(\d{3,5})\s*(?:гб|gb)\b", title.lower())
        if m_tb:
            cap_gb = float(m_tb.group(1).replace(",", ".")) * 1000.0
        elif m_gb:
            cap_gb = float(m_gb.group(1))
    # Normalize binary-like specs (2048 -> 2000, 4096 -> 4000, 8192 -> 8000, 18432 -> 18000)
    if cap_gb:
        for std_gb, bin_gb in ((1000, 1024), (2000, 2048), (4000, 4096), (6000, 6144), (8000, 8192), (10000, 10240), (12000, 12288), (16000, 16384), (18000, 18432), (20000, 20480)):
            if abs(cap_gb - bin_gb) <= 10:
                cap_gb = float(std_gb)
                break
    cap_tb = round((cap_gb or 1000.0) / 1000.0, 2)

    # Cross-check explicit Toshiba MG part numbers like MG11ACA18TE (18TB mislabeled as 20TB)
    m_mg = re.search(r"mg\d{2}a[cd]a(\d{2})te", title.lower())
    if m_mg:
        pn_tb = float(m_mg.group(1))
        if 4 <= pn_tb <= 32 and abs(pn_tb - cap_tb) >= 1.5:
            return pn_tb, True
    return cap_tb, False


def _cap_bucket(cap_tb: float) -> str:
    if cap_tb >= 22.0:
        return "22+ ТБ"
    if cap_tb >= 14.0:
        return "14–20 ТБ"
    if cap_tb >= 8.0:
        return "8–12 ТБ"
    if cap_tb >= 4.0:
        return "4–6 ТБ"
    if cap_tb >= 2.0:
        return "2–3 ТБ"
    return "≤1 ТБ"


def analyze_hdds():
    kaspi_raw = load_raw("hdds")
    dns_raw = load_extra_store_raws("hdds")
    raw = kaspi_raw + dns_raw
    dns_loaded = len(dns_raw)
    audit_c = Counter()
    audit_ex: dict[str, list] = {}
    records = []

    def rec_aud(flag: str, title: str, price: int, detail: str):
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

        ff_raw = gspec(r, "hard drives*form factor", "Форм-фактор") or (subcat if subcat in ('3.5"', '2.5"') else "")
        cap_raw = gspec(r, "hard drives*capacity", "Объем HDD", "Объем накопителя", "Объем", "Емкость")
        iface_raw = gspec(r, "hard drives*interfaces", "Интерфейс", "Интерфейсы")
        rpm_raw = gspec(r, "hard drives*spindle speed", "Скорость вращения шпинделя", "Скорость вращения")
        read_raw = gspec(r, "hard drives*speed reading", "Максимальная скорость передачи данных", "Скорость чтения")
        write_raw = gspec(r, "hard drives*recording speed", "Скорость записи")
        noise_raw = gspec(r, "hard drives*noise level", "Уровень шума во время работы", "Уровень шума")
        mtbf_raw = gspec(r, "hard drives*mtbf", "Время наработки на отказ")
        add_raw = gspec(r, "hard drives*additional information", "Дополнительная информация", "Особенности")
        rec_spec_raw = gspec(r, "Технология записи")
        he_spec_raw = gspec(r, "С гелиевым наполнением").lower()

        ff_low = ff_raw.lower()
        if_low = iface_raw.lower()

        # 1. Hard spam / non-HDD quarantine (LUCC bot listings, miscategorized SSDs, printer parts)
        is_lucc_spam = "lucc" in t_low
        is_non_hdd = (
            ff_low in ("m.2", "msata", "1.8", "1", "u.2")
            or any(k in if_low for k in ("pci", "nvme", "ide"))
            or b_low in ("kingspec", "target", "ocz", "xerox")
            or bool(re.search(r"\bhdd\s+1\s+(?:128|256|480|512)\s*гб", t_low))
        )
        if is_lucc_spam or is_non_hdd:
            reason = "Бот-спам LUCC (фиктивные карточки)" if is_lucc_spam else f"Не внутренний HDD ({ff_raw or '—'} / {iface_raw or '—'} / {brand})"
            rec_aud("spam_non_hdd_filtered", title, price, reason)
            continue

        flags: list[str] = []

        # 2. Capacity (with part-number sanity fix)
        cap_tb, cap_fixed = _extract_cap_tb(cap_raw, title)
        if cap_fixed:
            flags.append("cap_typo_fixed")
            rec_aud("cap_typo_fixed", title, price, f"Ёмкость исправлена по парт-номеру → {cap_tb:g} ТБ (в карточке было {cap_raw})")
        cap_disp = f"{cap_tb:g} ТБ" if cap_tb >= 1.0 else f"{int(round(cap_tb * 1000))} ГБ"
        price_per_tb = int(round(price / max(0.25, cap_tb)))
        cap_bkt = _cap_bucket(cap_tb)

        # 3. Interface & Form-Factor (catch mislabeled SAS drives!)
        rpm_spec = parse_num(rpm_raw)
        is_external = (
            "usb" in if_low
            or b_low in ("adata", "silicon power", "kesu", "lacie", "transcend", "verbatim")
            or any(k in t_low for k in ("ahd720", "ahd680", "ahd770", "hd770", "hdtp", "hdtb", "sp040tbphdd", "kesu", "portable", "внешн"))
        )
        sas_by_model = bool(SAS_MODEL_RE.search(title))
        is_sas_iface = any(k in if_low for k in ("sas", "scsi", "fibre"))
        is_server_rpm = bool(rpm_spec and rpm_spec >= 10000)
        is_server_oem = b_low in HDD_SERVER_OEM_BRANDS
        is_server_sas = is_sas_iface or sas_by_model or is_server_rpm or is_server_oem or (subcat == "Серверный" and "sas" in if_low)

        if sas_by_model and "sata" in if_low and not is_sas_iface:
            flags.append("sas_mislabeled_fixed")
            rec_aud("sas_mislabeled_fixed", title, price, f"Карточка указала {iface_raw}, но по парт-номеру это серверный SAS (несовместим с SATA ПК!)")

        # Determine form factor (rescue from subcat/model code if spec fetch failed)
        is_25_model = bool(re.search(r"st\d+lm|wd\d+(?:lp|jp|sp)|mq0[14]|hdwl|hts[57]|ds10hkvs-vx2", t_low))
        if ff_low in ("2.5", '2.5"') or "sff" in ff_low or "2.5" in ff_low or subcat == '2.5"' or (not ff_low and is_25_model):
            ff_num = "2.5\""
        elif ff_low in ("3.5", '3.5"') or "lff" in ff_low or "3.5" in ff_low or subcat == '3.5"' or not ff_low:
            ff_num = "3.5\""
        else:
            ff_num = ff_raw
        if not ff_raw or not iface_raw or not cap_raw:
            flags.append("specs_from_title_rescued")
            audit_c["specs_from_title_rescued"] += 1

        if is_external:
            ff_clean = "Внешний USB"
        elif is_server_sas:
            ff_clean = "Сервер SAS/SCSI"
        else:
            ff_clean = f"{ff_num} SATA"

        # 4. Refurb / Grey-market OEM detector (ALIHDD, Blackview, generic unbranded)
        is_refurb_brand = b_low in HDD_REFURB_SUSPECT_BRANDS
        if is_refurb_brand:
            flags.append("refurb_oem_risk")
            rec_aud("refurb_oem_separated", title, price, f"Бренд «{brand}» — высокий риск восстановленного / снятого с серверов диска (б/у)")

        # 5. Match datasheet model DB for CMR/SMR, series, class, true RPM, workload, helium
        db_hit = None
        for pat, slbl, dcls, rtech, drpm, wload, he_min, csc in HDD_MODEL_DB:
            if re.search(pat, t_low):
                db_hit = (slbl, dcls, rtech, drpm, wload, he_min, csc)
                break

        if db_hit:
            series_lbl, drive_cls, rec_tech, db_rpm, workload, he_min_tb, cls_sc = db_hit
            # High-capacity upgrades in series (e.g., IronWolf >=8TB & Purple >=10TB & HAT3310 >=12TB are 7200 RPM)
            if db_rpm == 5400 and cap_tb >= 10.0 and drive_cls in ("NAS", "Видеонаблюдение"):
                db_rpm = 7200
            elif db_rpm == 5400 and cap_tb >= 8.0 and "ironwolf" in series_lbl.lower() and "vn002" not in t_low:
                db_rpm = 7200
            audit_c["cmr_model_db_rescued"] += 1
            if "cmr" not in rec_spec_raw.lower() and "smr" not in rec_spec_raw.lower():
                flags.append("cmr_model_db_rescued")
        else:
            series_lbl = ""
            rs_up = rec_spec_raw.upper()
            explicit_rt = "SMR" if "SMR" in rs_up else ("CMR" if ("CMR" in rs_up or "PMR" in rs_up) else "Не указано")
            if is_external:
                drive_cls, rec_tech, db_rpm, workload, he_min_tb, cls_sc = "Внешний USB", explicit_rt, 5400, 55, 99, 50
            elif is_server_sas or subcat == "Серверный":
                drive_cls, rec_tech, db_rpm, workload, he_min_tb, cls_sc = "Enterprise", (explicit_rt if explicit_rt != "Не указано" else "CMR"), int(rpm_spec or (10000 if is_server_sas else 7200)), 550, 12, 92
            elif b_low in HDD_OEM_CCTV_BRANDS:
                drive_cls, rec_tech, db_rpm, workload, he_min_tb, cls_sc = "Видеонаблюдение", (explicit_rt if explicit_rt != "Не указано" else "CMR"), (7200 if cap_tb >= 8.0 else 5400), 180, 10, 74
            elif ff_num == "2.5\"":
                drive_cls, rec_tech, db_rpm, workload, he_min_tb, cls_sc = "Ноутбук 2.5\"", explicit_rt, 5400, 55, 99, 46
            else:
                drive_cls, rec_tech, db_rpm, workload, he_min_tb, cls_sc = "Десктоп", explicit_rt, 5400, 55, 99, 50
            if rec_tech == "Не указано" and not is_external and not is_refurb_brand:
                flags.append("cmr_estimated")

        # Real RPM: trust datasheet RPM over Kaspi 7200-RPM typos on known 5400/5900 RPM models (<10TB)
        if db_hit and db_rpm < 7200 and cap_tb < 10.0 and rpm_spec and rpm_spec >= 7200 and not is_server_sas:
            rpm = int(db_rpm)
            rpm_est = False
            flags.append("rpm_fixed")
            rec_aud("rpm_fixed", title, price, f"Kaspi указал {int(rpm_spec)} об/мин, но по даташиту {series_lbl} — {db_rpm} об/мин")
        elif rpm_spec and 4800 <= rpm_spec <= 15500:
            rpm = int(rpm_spec)
            rpm_est = False
        else:
            rpm = int(db_rpm)
            rpm_est = True
            if not is_external and not is_refurb_brand and not is_server_sas:
                flags.append("rpm_rescued")
                audit_c["rpm_rescued"] += 1

        if rec_tech == "SMR":
            flags.append("smr_warning")
            if "efax" in t_low:
                flags.append("smr_nas_trap")
                rec_aud("smr_nas_trap", title, price, "WD Red серии EFAX использует SMR — не подходит для ZFS / RAID!")
            else:
                audit_c["smr_drives_marked"] += 1

        is_helium = (he_spec_raw in ("да", "есть", "true")) or ((cap_tb >= he_min_tb) and rec_tech == "CMR" and ff_num == "3.5\"")
        is_cmr = rec_tech == "CMR"
        is_247 = drive_cls in ("Enterprise", "NAS Pro", "NAS", "Видеонаблюдение Pro", "Видеонаблюдение")

        # Read/write speeds (parse or estimate from class/RPM/density)
        r_spd = parse_num(read_raw)
        w_spd = parse_num(write_raw)
        if r_spd and (r_spd > 400 or r_spd < 40):
            r_spd = None
        if w_spd and (w_spd > 400 or w_spd < 40):
            w_spd = None
        est_spd = 265 if (is_helium and rpm >= 7200) else (225 if (rpm >= 7200 and cap_tb >= 4.0) else (190 if rpm >= 7200 else (165 if cap_tb >= 4.0 else 135)))
        if ff_num == "2.5\"":
            est_spd = min(est_spd, 130)
        spd_disp = f"{int(r_spd)} МБ/с" if r_spd else f"~{est_spd} МБ/с"

        # 6. Eight orthogonal pure-quality sub-scores (0..100, ZERO price leakage!)
        # s1: Capacity (log2 from 0.5 TB -> 28 TB)
        s1_cap = round(float(np.clip((math.log2(max(0.5, cap_tb)) - math.log2(0.5)) / (math.log2(28.0) - math.log2(0.5)) * 100.0, 12.0, 100.0)), 1)
        # s2: Recording tech (CMR vs Unknown vs SMR)
        s2_cmr = 100.0 if rec_tech == "CMR" else (55.0 if rec_tech == "Не указано" else 24.0)
        # s3: Drive class & annual workload (TB/yr)
        s3_cls = float(cls_sc)
        # s4: Spindle speed & sequential throughput
        if rpm >= 7200:
            s4_spd = 96.0 if is_helium else (90.0 if cap_tb >= 4.0 else 84.0)
        elif rpm >= 5640:
            s4_spd = 68.0
        else:
            s4_spd = 56.0 if ff_num == "3.5\"" else 48.0
        if rec_tech == "SMR":
            s4_spd = round(max(25.0, s4_spd - 18.0), 1)
        # s5: Helium-filled & areal density stability
        s5_he = 100.0 if is_helium else (76.0 if cap_tb >= 6.0 else (64.0 if cap_tb >= 2.0 else 46.0))
        # s6: 24/7 duty cycle & RV anti-vibration sensors
        s6_247 = 98.0 if drive_cls in ("Enterprise", "NAS Pro", "Видеонаблюдение Pro") else (84.0 if drive_cls in ("NAS", "Видеонаблюдение") else (66.0 if drive_cls == "Десктоп Pro" else 42.0))
        # s7: Acoustics & thermal efficiency
        s7_quiet = 92.0 if (is_helium or rpm <= 5640) else (82.0 if ff_num == "2.5\"" else 66.0)
        # s8: Brand & warranty/enterprise reliability class
        if b_low in HDD_TIER1_BRANDS:
            if drive_cls == "Enterprise":
                s8_brand = 98.0
            elif drive_cls in ("NAS Pro", "Видеонаблюдение Pro"):
                s8_brand = 94.0
            elif drive_cls in ("NAS", "Видеонаблюдение", "Десктоп Pro"):
                s8_brand = 88.0
            else:
                s8_brand = 80.0
        elif b_low in HDD_OEM_CCTV_BRANDS:
            s8_brand = 74.0
        elif is_refurb_brand:
            s8_brand = 22.0
        else:
            s8_brand = 52.0

        # 7. Segment & visual group
        if is_server_sas:
            seg, grp, is_main = "Серверные SAS / SCSI / 10K–15K", "Сервер SAS", False
            audit_c["server_sas_separated"] += 1
        elif is_refurb_brand:
            seg, grp, is_main = "Рефарб / OEM без гарантии (Риск Б/У)", "Риск Б/У", False
        elif is_external:
            seg, grp, is_main = "Внешние USB HDD", "Внешний USB", False
            audit_c["external_usb_separated"] += 1
        elif drive_cls == "Enterprise":
            seg, grp, is_main = "Enterprise / Серверные SATA", "Enterprise", True
        elif drive_cls in ("NAS Pro", "NAS"):
            seg, grp, is_main = "NAS / RAID (24/7)", "NAS (CMR)", True
        elif drive_cls in ("Видеонаблюдение Pro", "Видеонаблюдение"):
            seg, grp, is_main = "Видеонаблюдение (24/7)", "Видеонаблюдение", True
        elif ff_num == "2.5\"":
            seg, grp, is_main = "Ноутбук / Компакт 2.5\"", "2.5\" SATA", True
        else:
            seg, grp, is_main = "Десктоп 3.5\" (ПК / Архив)", ("Десктоп CMR" if is_cmr else "Десктоп SMR"), True

        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, HDD_TIER1_BRANDS | HDD_OEM_CCTV_BRANDS)
        is_susp = is_refurb_brand or ("smr_nas_trap" in flags) or (rat > 0 and rat < 3.6)

        hl_parts = []
        if is_cmr:
            hl_parts.append("CMR")
        elif rec_tech == "SMR":
            hl_parts.append("SMR")
        if is_helium:
            hl_parts.append("Helium")
        if rpm >= 7200 and not is_server_sas:
            hl_parts.append("7200 RPM")
        if workload >= 550:
            hl_parts.append("550 ТБ/г")

        rpm_str = f"{rpm} об/мин" if not rpm_est else f"~{rpm} об/мин (база)"
        sp = [
            ["Объём / Цена за ТБ", f"{cap_disp} · {price_per_tb:,} ₸/ТБ".replace(",", " ")],
            ["Технология записи", f"{rec_tech}" + (f" · {series_lbl}" if series_lbl else "")],
            ["Класс и ресурс", f"{drive_cls} · {workload} ТБ/год" + (" · Гелий (He)" if is_helium else "")],
            ["Обороты / Скорость", f"{rpm_str} · {spd_disp}"],
            ["Форм-фактор / Интерфейс", f"{ff_clean}" + (f" ({iface_raw})" if iface_raw and iface_raw.lower() not in ff_clean.lower() else "")],
            ["Шум / MTBF", f"{noise_raw or '—'} · {mtbf_raw or ('2.0–2.5 млн ч' if workload >= 550 else '1.0 млн ч')}"],
        ]
        if add_raw:
            sp.append(["Дополнительно", add_raw[:220]])
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        base_mk = make_mkey(brand, title, f"{int(round(cap_tb * 10))}|{ff_clean}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": cap_bkt, "f2": ff_clean, "f3": rec_tech,
            "b1": is_cmr, "b2": is_247,
            "m1": round(cap_tb, 2), "m2": rpm,
            "c1": f"{cap_disp} · {price_per_tb:,} ₸/ТБ".replace(",", " "),
            "c2": f"{rec_tech} · {rpm} RPM",
            "c3": f"{drive_cls} · {workload} ТБ/г" + (" · He" if is_helium else ""),
            "c4": f"{ff_clean}" + (f" · {series_lbl}" if series_lbl else ""),
            "sp": sp,
            "s": [s1_cap, s2_cmr, s3_cls, s4_spd, s5_he, s6_247, s7_quiet, s8_brand],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "hdds", "title": format_multi_store_title("Жёсткие диски (HDD) ", raw), "icon": "hdds",
        "all_main_label": "Все внутренние SATA HDD",
        "search_placeholder": "Поиск: Exos, IronWolf, WD Red Plus, WD Purple, Ultrastar, Toshiba MG, 8 ТБ, CMR, DNS...",
        "score_labels": [
            "Объём (ТБ)", "Технология записи (CMR vs SMR)", "Класс и ресурс (ТБ/год)",
            "Обороты и скорость (RPM)", "Гелий (He) и плотность", "Режим 24/7 и антивибрация RV",
            "Тишина и энергоэффективность", "Бренд и гарантия"
        ],
        "presets": [
            {"id": "balanced", "label": "Универсальный", "w": [22, 22, 18, 12, 8, 8, 4, 6]},
            {"id": "archive",  "label": "Архив (≥4 ТБ CMR)", "w": [38, 22, 14, 6, 10, 4, 2, 4],
             "constraints": {"min_m1": 4, "b1": True},
             "constraint_note": "Только диски от 4 ТБ с классической записью CMR (без SMR)"},
            {"id": "nas",      "label": "NAS / RAID 24/7 (CMR)", "w": [14, 26, 22, 10, 8, 12, 2, 6],
             "constraints": {"b1": True, "f2": "3.5\" SATA", "seg_in": ["Enterprise / Серверные SATA", "NAS / RAID (24/7)"]},
             "constraint_note": "Только 3.5\" SATA диски классов NAS / Enterprise с записью CMR (без WD Red EFAX SMR)"},
            {"id": "surv",     "label": "Видеонаблюдение 24/7", "w": [16, 20, 24, 6, 8, 16, 4, 6],
             "constraints": {"f2": "3.5\" SATA", "seg_in": ["Видеонаблюдение (24/7)", "Enterprise / Серверные SATA"]},
             "constraint_note": "Только 3.5\" SATA диски 24/7 для видеонаблюдения (Purple / SkyHawk / Enterprise)"},
            {"id": "perf",     "label": "Быстрый 7200 RPM (CMR)", "w": [18, 26, 16, 24, 6, 4, 0, 6],
             "constraints": {"b1": True, "min_m2": 7200, "f2": "3.5\" SATA"},
             "constraint_note": "Только 3.5\" SATA диски 7200 об/мин с записью CMR"},
            {"id": "laptop",   "label": "Ноутбук / 2.5\"", "w": [28, 24, 14, 12, 4, 4, 6, 8],
             "constraints": {"f2": "2.5\" SATA"},
             "constraint_note": "Только компактные 2.5\" SATA диски"},
        ],
        "segments": [
            {"id": "Enterprise / Серверные SATA",            "label": "Enterprise SATA"},
            {"id": "NAS / RAID (24/7)",                      "label": "NAS / RAID"},
            {"id": "Видеонаблюдение (24/7)",                 "label": "Видеонаблюдение"},
            {"id": "Десктоп 3.5\" (ПК / Архив)",             "label": "Десктоп 3.5\""},
            {"id": "Ноутбук / Компакт 2.5\"",                "label": "2.5\" SATA"},
            {"id": "Внешние USB HDD",                        "label": "Внешние USB"},
            {"id": "Серверные SAS / SCSI / 10K–15K",         "label": "Сервер SAS"},
            {"id": "Рефарб / OEM без гарантии (Риск Б/У)",   "label": "Риск Б/У / Рефарб"},
        ],
        "budget_chips": [
            {"val": 60000, "label": "до 60k"}, {"val": 130000, "label": "до 130k"},
            {"val": 250000, "label": "до 250k"}, {"val": 400000, "label": "до 400k"}, {"val": 700000, "label": "до 700k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс HDD (0–100)"},
            {"id": "m1",  "label": "Объём (ТБ)"},
            {"id": "m2",  "label": "Обороты (RPM)"},
            {"id": "tr",  "label": "Индекс доверия"},
        ],
        "f1_label": "Объём", "f2_label": "Форм-фактор",
        "f3_label": "Запись CMR/SMR",
        "f3_options": [
            ["ALL", "Любая"],
            ["CMR", "Только CMR"],
            ["SMR", "SMR (черепичная)"],
            ["Не указано", "Не указано"],
        ],
        "b1_label": "Только CMR (без SMR)", "b2_label": "Класс 24/7 (NAS / CCTV / Ent)",
        "grp_label": "Класс", "diamond_group": "Enterprise",
        "cols": ["Объём / ₸ за ТБ", "Запись / RPM", "Класс / Ресурс", "Форм-фактор / Серия"],
        "color_map": {
            "Enterprise": "#f59e0b", "NAS (CMR)": "#2563eb", "Видеонаблюдение": "#7c3aed",
            "Десктоп CMR": "#10b981", "Десктоп SMR": "#94a3b8", "2.5\" SATA": "#06b6d4",
            "Внешний USB": "#6366f1", "Сервер SAS": "#ec4899", "Риск Б/У": "#ef4444",
        },
        "flag_text": {
            "smr_warning": "Черепичная запись SMR — сильные просадки скорости при длительной записи и в RAID",
            "smr_nas_trap": "WD Red серии EFAX использует SMR! Не подходит для NAS/ZFS/RAID (выбирайте Red Plus EFPX/EFZZ)",
            "sas_mislabeled_fixed": "Карточка ошибочно указала SATA, но по парт-номеру это серверный SAS (не подключится к обычной материнской плате)",
            "cap_typo_fixed": "Опечатка объёма исправлена по точному парт-номеру производителя",
            "refurb_oem_risk": "Неофициальный OEM / бренд-перемаркировка (ALIHDD / Blackview / без бренда) — высокий риск б/у или рефарба",
            "rpm_rescued": "Обороты (RPM) не указаны на карточке — восстановлены из даташита линейки",
            "rpm_fixed": "Опечатка оборотов (7200 об/мин) исправлена по даташиту модели",
            "cmr_estimated": "Технология записи CMR/SMR не подтверждена по парт-номеру",
            "specs_from_title_rescued": "Неполные характеристики восстановлены из названия и парт-номера",
        },
        "audit_labels": {
            "spam_non_hdd_filtered": "Спам-карточек (LUCC) и ошибочных SSD/IDE удалено",
            "sas_mislabeled_fixed": "Ошибочно помеченных SATA (реально SAS) исправлено",
            "smr_nas_trap": "Ловушек WD Red EFAX (SMR для NAS) выявлено",
            "cap_typo_fixed": "Опечаток объёма исправлено по парт-номеру",
            "refurb_oem_separated": "Подозрительных рефарбов (ALIHDD/Blackview/OEM) вынесено",
            "server_sas_separated": "Серверных SAS/SCSI/10K–15K дисков вынесено",
            "external_usb_separated": "Внешних USB HDD вынесено",
            "cmr_model_db_rescued": "Серий и CMR/SMR распознано по базе парт-номеров",
            "rpm_rescued": "Оборотов (RPM) восстановлено из даташитов",
            "rpm_fixed": "Ошибочных 7200 RPM исправлено по даташиту",
            "specs_from_title_rescued": "Неполных карточек восстановлено из названия",
            "smr_drives_marked": "SMR-дисков помечено предупреждением",
            "duplicates_flagged": "Дублей карточек помечено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    cmr_cnt = sum(1 for r in records if r["main"] and r["b1"] and not r["susp"] and not r["dup"])
    smr_cnt = sum(1 for r in records if r["main"] and r["f3"] == "SMR" and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}База CMR/SMR по парт-номерам · {cmr_cnt} CMR · {smr_cnt} SMR · отсеяны LUCC-спам, SAS и рефарбы",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("hdds", cfg, records, audit)

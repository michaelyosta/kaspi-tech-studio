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
from .brands import MB_BRANDS

# ==============================================================================

MB_CHIPSET_SCORE = {
    # AM5
    "X870E": 100, "X870": 95, "X670E": 95, "X670": 90, "B850": 88, "B650E": 88, "B650": 82, "B840": 42, "A620A": 38, "A620": 40,
    # LGA1851
    "Z890": 100, "B860": 86, "H810": 58,
    # LGA1700
    "Z790": 88, "Z690": 82, "B760": 74, "B660": 68, "H670": 70, "Q670": 72, "H770": 74, "H610": 48,
    # AM4
    "X570": 70, "B550": 64, "X470": 54, "B450": 50, "A520": 46, "A320": 36,
    # Legacy / Server
    "WRX90": 96, "TRX50": 94, "Z590": 44, "B560": 40, "Z490": 40, "B460": 36, "H510": 32, "H470": 34, "H410": 30,
    "Z390": 32, "B365": 28, "B360": 26, "H310": 22, "X99": 28, "H97": 18, "H81": 16, "H61": 12, "H55": 10,
}

MB_TIER1_BRANDS = {"asus", "msi", "gigabyte", "asrock"}


def _parse_mb_chipset(chip_raw: str, title: str) -> str:
    txt = f"{chip_raw} {title}".upper()
    for code in ("X870E", "X870", "X670E", "X670", "B850", "B840", "B650E", "B650", "A620A", "A620",
                 "Z890", "B860", "H810", "Z790", "Z690", "B760", "B660", "H770", "H670", "Q670", "H610",
                 "X570", "B550", "X470", "B450", "A520", "A320", "WRX90", "TRX50",
                 "Z590", "B560", "Z490", "B460", "H510", "H470", "H410",
                 "Z390", "B365", "B360", "H310", "X99", "H97", "H81", "H61", "H55"):
        if re.search(rf"\b{code}\b|{code}[ME\-I]", txt):
            return code
    return chip_raw.replace("Intel ", "").replace("AMD ", "").strip()[:14] or "Прочий"


def analyze_motherboards():
    kaspi_raw = load_raw("motherboards")
    dns_raw = load_extra_store_raws("motherboards")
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

        sock_raw = gspec(r, "motherboards*socket", "Socket", "Сокет")
        chip_raw = gspec(r, "motherboards*chipset", "Чипсет Intel", "Чипсет AMD", "Чипсет мат. платы", "Чипсет")
        ff_raw = gspec(r, "motherboards*form factor", "Форм-фактор", "Формат платы")
        mtype_raw = gspec(r, "motherboards*memory type", "Тип поддерживаемой памяти", "Поддерживаемый тип памяти", "Тип памяти")
        mslots_raw = gspec(r, "motherboards*number of memory slots", "Количество слотов памяти", "Количество разъемов для оперативной памяти")
        mfreq_raw = gspec(
            r,
            "motherboards*memory #combined",
            "Максимальная частота памяти (JEDEC / без разгона)",
            "Максимальная частота памяти",
            "Максимальная частота ОЗУ",
            "Поддерживаемые частоты памяти, МГц",
            "Поддерживаемая частота памяти, Мгц",
            "Частота памяти",
        )
        mmax_raw = gspec(r, "Максимальный объем оперативной памяти, ГБ", "Максимальный объем памяти", "Maксимальный объем оперативной памяти")
        wifi_raw = gspec(r, "motherboards*wi-fi type", "Стандарт Wi-Fi", "Версия Wi-Fi", "Тип Wi-Fi", "Поддержка Wi-Fi", "Wi-Fi")
        bt_raw = gspec(r, "motherboards*bluetooth controller", "Версия Bluetooth", "Контроллер Bluetooth", "Bluetooth")
        eth_raw = gspec(r, "motherboards*ethernet controller", "Скорость сетевого адаптера", "Сетевой адаптер", "Сетевой контроллер", "Контроллер Ethernet", "Сеть")
        net_extra_raw = gspec(r, "Сетевые и беспроводные коммуникации")
        if not wifi_raw and net_extra_raw and "wi-fi" in net_extra_raw.lower():
            wifi_raw = net_extra_raw
        if not wifi_raw and eth_raw and re.search(r"wi-?fi", eth_raw, re.I):
            wifi_raw = eth_raw
        sound_raw = gspec(r, "motherboards*sound", "Чипсет звукового адаптера", "Аудиокодек", "Звуковая схема", "Звук")
        pwr_raw = gspec(r, "motherboards*power connectors", "Разъем питания процессора", "Коннектор питания процессора, pin", "Коннекторы питания")
        exp_raw = gspec(r, "motherboards*expansion slots", "Слоты расширения", "Количество слотов M.2")
        int_raw = " | ".join(filter(None, [
            gspec(r, "motherboards*internal connectors", "Внутренние коннекторы"),
            gspec(r, "Разъемы M.2 (M), PCIe линии процессора"),
            gspec(r, "Разъемы M.2 (M), PCIe линии чипсета"),
            gspec(r, "Внутренние USB Type-C разъемы"),
        ]))
        back_raw = " | ".join(filter(None, [
            gspec(r, "motherboards*back panel", "Порты на задней панели", "Задняя панель", "Разъемы на задней панели", "Прочие разъемы на задней панели"),
            gspec(r, "Порты USB Type-A"),
            ("USB Type-C: " + gspec(r, "Порты USB Type-C")) if gspec(r, "Порты USB Type-C") and gspec(r, "Порты USB Type-C").lower() not in ("нет", "false", "0") else "",
        ]))
        sata_raw = gspec(r, "motherboards*number of sata slots", "Количество портов SATA", "Портов SATA", "Количество разъемов SATA III", "Количество разъемов SATA")
        m2_direct_raw = gspec(r, "Количество разъемов M.2", "Количество слотов M.2")
        ssd_conn_raw = gspec(r, "Разъемы для SSD")
        full = f"{title} | {chip_raw} | {wifi_raw} | {eth_raw} | {net_extra_raw} | {sound_raw} | {back_raw} | {int_raw} | {exp_raw} | {ssd_conn_raw}".lower()

        # Filter out non-PC motherboards (Canon camera boards, BTC mining boards, SBC/BGA)
        is_non_pc = (b_low == "canon") or ("btc t37" in t_low) or ("pro btc" in t_low) or (ff_raw in ("SBC",)) or ("bga" in sock_raw.lower())
        if is_non_pc:
            flags.append("non_pc_board")
            rec_aud("non_pc_board", title, price, f"Не десктопная ПК-плата ({brand} / {sock_raw} / {ff_raw})")

        chip = _parse_mb_chipset(chip_raw, title)
        # Normalize socket
        sock = sock_raw.strip() or "Прочий"
        if chip in ("X870E", "X870", "X670E", "X670", "B850", "B840", "B650E", "B650", "A620A", "A620"):
            sock = "AM5"
        elif chip in ("Z890", "B860", "H810"):
            sock = "LGA1851"
        elif chip in ("Z790", "Z690", "B760", "B660", "H770", "H670", "Q670", "H610"):
            sock = "LGA1700"
        elif chip in ("X570", "B550", "X470", "B450", "A520", "A320"):
            sock = "AM4"

        is_server_x99 = (not is_non_pc) and (
            sock in ("LGA2011-3", "LGA2011", "LGA2066", "sTR5", "sWRX8", "SP5", "SP3", "LGA4677", "LGA4189", "LGA3647")
            or chip in ("X99", "WRX90", "TRX50")
            or ff_raw == "EEB"
            or b_low == "supermicro"
            or any(k in t_low for k in ("p12r-", "p13r-", "server", "серверн"))
        )
        if is_server_x99:
            audit_c["server_x99_separated"] += 1

        if chip == "B840":
            flags.append("b840_trap_note")
            rec_aud("b840_trap_note", title, price, "AMD B840 — урезанный чипсет без разгона CPU и без PCIe 5.0 (уровень A620)")

        # Form factor clean
        ff_low = ff_raw.lower()
        if "e-atx" in ff_low or "eatx" in ff_low:
            ff_clean = "E-ATX"
        elif "itx" in ff_low or "dtx" in ff_low:
            ff_clean = "mini-ITX"
        elif "micro" in ff_low or "matx" in ff_low:
            ff_clean = "microATX"
        elif "atx" in ff_low:
            ff_clean = "ATX"
        else:
            ff_clean = ff_raw or "Прочий"

        # 1. Chipset & Platform score
        score_chip = float(MB_CHIPSET_SCORE.get(chip, 30))

        # 2. VRM & Board Series Tier score (critical for high-TDP CPUs!)
        has_dual_eps = bool(re.search(r"2\s*[xх×]\s*8[\-\s]*pin|8[\-\s]*pin\s*[\+,]\s*8[\-\s]*pin|8\+8|8\+4", pwr_raw.lower()))
        if re.search(r"\b(godlike|maximus|crosshair|apex|extreme|taichi|aorus\s*xtreme|aorus\s*master|ace\b|meg\b|creator|proart|wrx90)\b", t_low):
            vrm_sc, tier_lbl = 98.0, "Флагман VRM"
        elif re.search(r"\b(rog\s*strix|aorus\s*pro|mpg\b|carbon|edge|unify|nova\b|velocita|aero\s*g|aero\s*d)\b", t_low):
            vrm_sc, tier_lbl = 90.0, "Топ VRM"
        elif re.search(r"\b(tomahawk|mortar|tuf\s*gaming|aorus\s*elite|steel\s*legend|riptide|eagle\b|torpedo|bazooka|b\d{3}m?\s*pro\s*rs|livemixer)\b", t_low):
            vrm_sc, tier_lbl = 82.0, "Сильный VRM"
        elif re.search(r"\b(gaming\s*plus|gaming\s*x|gaming\s*wifi|gaming\s*oc|pro\s*rs|pro\s*[bzx]\d|prime\s*[bzx]\d{3}m?\-a|prime\s*[bzx]\d{3}\-plus|ud\s*ac|ud\s*ax|force|ice\b)\b", t_low):
            vrm_sc, tier_lbl = 70.0, "Средний VRM"
        elif b_low in MB_TIER1_BRANDS:
            vrm_sc, tier_lbl = 54.0, "Базовый VRM"
        else:
            vrm_sc, tier_lbl = 36.0, "Бюджет / OEM"
        if has_dual_eps:
            vrm_sc = min(100.0, vrm_sc + 5.0)
        if chip in ("H610", "H810", "A620", "A620A", "A520", "B840"):
            vrm_sc = min(vrm_sc, 58.0)

        # 3. Memory (DDR5 / slots / MHz)
        is_ddr5 = "ddr5" in mtype_raw.lower() or "ddr5" in t_low or bool(re.search(r"\bd5\b", t_low)) or sock in ("AM5", "LGA1851")
        is_ddr4 = (not is_ddr5) and ("ddr4" in mtype_raw.lower() or "ddr4" in t_low or sock in ("AM4", "LGA1700", "LGA1200"))
        mslots = int(parse_num(mslots_raw) or (2 if ff_clean == "mini-ITX" else 4))
        freq_nums = [float(x) for x in re.findall(r"\b(\d{4,5})\b", mfreq_raw) if 800 <= float(x) <= 12000]
        mfreq = max(freq_nums) if freq_nums else parse_num(mfreq_raw)
        mfreq_disp = f"{int(mfreq)} МГц" if mfreq else mfreq_raw
        if is_ddr5:
            score_mem = 88.0 if mslots >= 4 else 80.0
            if mfreq and mfreq >= 7600:
                score_mem = min(100.0, score_mem + 10.0)
            elif mfreq and mfreq >= 6400:
                score_mem = min(100.0, score_mem + 5.0)
        elif is_ddr4:
            score_mem = 60.0 if mslots >= 4 else 46.0
        else:
            score_mem = 20.0
        mem_lbl = f"{'DDR5' if is_ddr5 else ('DDR4' if is_ddr4 else 'DDR3')} · {mslots} сл."

        # 4. Networking (Wi-Fi 7 / 6E / 6 + 2.5G/5G/10G LAN)
        wf_raw_l = wifi_raw.lower()
        has_wf7_title = bool(re.search(r"\bwf\s*7\b", t_low))
        has_wf6_title = bool(re.search(r"\bwf\s*6e?\b", t_low))
        has_wifi_title_marker = bool(re.search(r"wi-?fi|\bax\b|wireless|\bwf\s*[67]e?\b|\bac\b", t_low))
        is_integrated_wifi_series = bool(re.search(
            r"\b(godlike|maximus|crosshair|apex|extreme|taichi|aorus\s*(xtreme|master|ultra|pro|stealth|tachyon|elite\s*x3d)|ace\b|carbon|velocita|aero\s*[gd]|z\d{3}i\b|[xb]\d{3}e?i\b)\b",
            t_low,
        )) or chip in ("X870E", "X870", "Z890")
        # Kaspi sometimes attaches "802.11 ax" to non-Wi-Fi boards (e.g. ASRock B760M PRO RS/D4)
        wf_raw_trusted = wf_raw_l
        if store == "Kaspi.kz" and "ax" in wf_raw_l and not has_wifi_title_marker and not is_integrated_wifi_series:
            wf_raw_trusted = ""

        has_wifi6_explicit = ("ax" in wf_raw_trusted or "wi-fi 6" in full or "wifi 6" in full or "wifi6" in full or has_wf6_title)
        has_wifi7 = (
            "802.11be" in wf_raw_trusted or "wi-fi 7" in full or "wifi 7" in full or "wifi7" in full
            or has_wf7_title
            or (chip in ("X870E", "X870", "Z890") and "wifi" in t_low and not has_wifi6_explicit)
        )
        has_wifi5_explicit = ("802.11ac" in wf_raw_trusted or re.search(r"\bac\b", wf_raw_trusted) is not None) and ("ax" not in wf_raw_trusted)
        has_wifi6 = (not has_wifi7) and (has_wifi6_explicit or ((not has_wifi5_explicit) and ("wifi" in t_low or "ax" in t_low.split())))
        has_wifi5 = bool((not has_wifi7 and not has_wifi6) and (has_wifi5_explicit or "ac" in wf_raw_trusted or (wf_raw_trusted and wf_raw_trusted != "нет")))
        has_wifi = bool(has_wifi7 or has_wifi6 or has_wifi5)
        wifi_lbl = "Wi-Fi 7" if has_wifi7 else ("Wi-Fi 6/6E" if has_wifi6 else ("Wi-Fi 5" if has_wifi5 else "Нет Wi-Fi"))

        eth_low = f"{eth_raw} | {net_extra_raw}".lower()
        if "10 гбит" in eth_low or re.search(r"(?<![.\d])10\s*g(?:bps|be|b)?\b", eth_low):
            lan_g, lan_lbl = 10.0, "10G LAN"
        elif re.search(r"(?<![.\d])5\s*(?:гбит|g(?:bps|be|b)?\b)", eth_low):
            lan_g, lan_lbl = 5.0, "5G LAN"
        elif "2500" in eth_low or "2.5" in eth_low or chip in ("X870E", "X870", "B850", "Z890", "B860", "Z790"):
            lan_g, lan_lbl = 2.5, "2.5G LAN"
        elif "1000" in eth_low or "1 гбит" in eth_low:
            lan_g, lan_lbl = 1.0, "1G LAN"
        elif "10/100" in eth_low:
            lan_g, lan_lbl = 0.1, "100M LAN"
        else:
            lan_g, lan_lbl = 1.0, "1G LAN"

        lan_sc = 100.0 if lan_g >= 5.0 else (82.0 if lan_g >= 2.5 else (52.0 if lan_g >= 1.0 else 18.0))
        wf_sc = 100.0 if has_wifi7 else (86.0 if has_wifi6 else (68.0 if has_wifi5 else 24.0))
        score_net = round(0.55 * wf_sc + 0.45 * lan_sc, 1)

        # 5. M.2 / PCIe 5.0 / Storage slots
        m2_src_clean = re.sub(r"\d*\s*[xх×*]?\s*m\.2\s*key[\-\s]*e(?:\s*\([^)]*\))?", " ", f"{exp_raw} | {int_raw} | {ssd_conn_raw}".lower())
        m2_counts: list[int] = []
        for x in re.findall(r"(\d+)\s*[xх×*]\s*(?:nvme\s*)?m\.2", m2_src_clean):
            m2_counts.append(int(x))
        for x in re.findall(r"m\.2\s*[:=]\s*(\d+)", m2_src_clean):
            m2_counts.append(int(x))
        if not m2_counts and re.search(r"m\.2\s*(?:m-key|nvme|\(sata|с поддержкой)", m2_src_clean):
            m2_counts.append(1)
        m2_direct = int(parse_num(m2_direct_raw) or 0)
        m2_confirmed = m2_direct > 0 or bool(m2_counts)
        if m2_direct > 0:
            m2_cnt = m2_direct
        elif m2_counts:
            m2_cnt = max(m2_counts)
        else:
            m2_cnt = (
                4 if chip in ("X870E", "Z890", "Z790", "X670E") else (
                    3 if chip in ("X870", "B850", "B860", "X670", "B650E") else (
                        2 if chip in ("B650", "B760", "B660", "B550", "X570") else 1
                    )
                )
            )
        m2_cnt = min(6, max(0, m2_cnt))
        is_budget_no_pcie5_chip = chip in ("A620", "A620A", "B840", "A520", "H610", "H810")
        has_pcie5 = (not is_budget_no_pcie5_chip) and (
            chip in ("X870E", "X870", "B850", "B650E", "X670E", "Z890", "B860", "Z790", "Z690")
            or "pci-e 5.0" in full or "pcie 5.0" in full
        )
        score_stor = min(100.0, 28.0 + m2_cnt * 15.0 + (16.0 if has_pcie5 else 0.0))
        if is_budget_no_pcie5_chip:
            score_stor = min(score_stor, 58.0)

        # 6. Rear USB / USB4 / Type-C
        has_usb4 = "usb4" in full or "usb 4" in full or "thunderbolt" in full or chip in ("X870E", "X870", "Z890")
        has_usbc = has_usb4 or "type-c" in full or "usb-c" in full or "usb 3.2 gen 2" in full
        score_io = 98.0 if has_usb4 else (78.0 if has_usbc else (56.0 if "usb 3" in back_raw.lower() else 42.0))

        # 7. Audio codec & Extras
        snd_low = sound_raw.lower()
        if any(k in snd_low for k in ("4080", "4082", "1220", "1200", "sabre", "ess")):
            score_aud = 94.0
        elif "897" in snd_low or "892" in snd_low or "7.1" in snd_low:
            score_aud = 62.0
        else:
            score_aud = 38.0

        # 8. Brand & BIOS Ecosystem
        score_brand = 94.0 if b_low in MB_TIER1_BRANDS else (68.0 if b_low in ("colorful", "maxsun", "nzxt", "biostar") else 34.0)

        # Segment & Group
        if is_non_pc:
            seg, grp = "Не ПК (Canon / BTC / SBC)", "Не ПК"
        elif is_server_x99:
            seg, grp = "X99 / Серверные (LGA2011 / sTR5)", "X99 / Сервер"
        elif sock == "AM5":
            seg = "AM5 (DDR5 · Актуальная)"
            grp = "AM5 Топ (X870/X670)" if chip.startswith("X") else "AM5 (B850/B650)"
        elif sock == "LGA1851":
            seg, grp = "LGA1851 (Core Ultra)", "LGA1851"
        elif sock == "LGA1700":
            seg, grp = "LGA1700 (Intel 12–14 Gen)", "LGA1700"
        elif sock == "AM4":
            seg, grp = "AM4 (Бюджет / Апгрейд)", "AM4"
        else:
            seg, grp = "Архивные (LGA1200 / 115x)", "Архивный сокет"

        if not sound_raw:
            flags.append("missing_audio")
        if not sata_raw:
            flags.append("missing_sata")

        is_legacy_noname = (
            (not is_non_pc)
            and (not is_server_x99)
            and (b_low not in MB_TIER1_BRANDS)
            and (b_low not in ("colorful", "maxsun", "nzxt", "biostar", "supermicro"))
            and (
                sock in ("LGA775", "LGA1156", "LGA1155", "LGA1150", "AM3", "AM3+", "FM2", "FM2+")
                or chip in ("H81", "H61", "H55", "H67", "H97", "P43", "P45", "G41", "G31", "B75", "B85")
                or "ddr2" in mtype_raw.lower()
                or bool(re.search(r"\b(p43|p45|g41|g31|h81|h61|h55|b75|b85)\b", f"{t_low} {chip_raw.lower()}"))
            )
        )
        if is_legacy_noname:
            flags.append("legacy_noname")
            rec_aud("legacy_noname", title, price, f"Устаревшая no-name плата ({brand} / {sock} / {chip})")

        is_main = (not is_non_pc) and (not is_server_x99) and (not is_legacy_noname)
        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, MB_TIER1_BRANDS)
        is_susp = is_non_pc or is_legacy_noname or (not r.get("_ok")) or (b_low == "без бренда" and rev == 0) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if has_wifi7:
            hl_parts.append("Wi-Fi 7")
        elif has_wifi6:
            hl_parts.append("Wi-Fi 6E")
        if has_usb4:
            hl_parts.append("USB4")
        if has_pcie5:
            hl_parts.append("PCIe 5.0")

        m2_disp = f"{m2_cnt}× M.2" if m2_confirmed else f"~{m2_cnt}× M.2"
        mem_extra = []
        if mfreq_disp:
            mem_extra.append(f"до {mfreq_disp}")
        if mmax_raw:
            mem_extra.append(f"макс. {mmax_raw}")
        sp = [
            ["Сокет и чипсет", f"{sock} · {chip}"],
            ["Класс VRM / Питание", f"{tier_lbl}" + (f" · {pwr_raw}" if pwr_raw else "")],
            ["Память (ОЗУ)", f"{mem_lbl}" + (f" · {' · '.join(mem_extra)}" if mem_extra else "")],
            ["Сеть (Wi-Fi / LAN)", f"{wifi_lbl} · {lan_lbl}"],
            ["Форм-фактор / M.2", f"{ff_clean} · {m2_disp}" + (" · PCIe 5.0" if has_pcie5 else "")],
            ["Аудио / SATA", f"{sound_raw or '—'} · SATA: {sata_raw or '—'}"],
        ]
        if back_raw:
            sp.append(["Задняя панель", back_raw[:220]])
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        base_mk = make_mkey(brand, title, f"{sock}|{chip}|{ff_clean}|{'w' if has_wifi else 'n'}|{'d5' if is_ddr5 else 'd4'}")
        mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": sock, "f2": chip, "f3": ff_clean,
            "b1": has_wifi, "b2": is_ddr5,
            "m1": int(vrm_sc), "m2": int(score_net),
            "c1": f"{sock} · {chip}", "c2": f"{tier_lbl} · {ff_clean}",
            "c3": mem_lbl, "c4": f"{wifi_lbl} · {lan_lbl}",
            "sp": sp,
            "s": [score_chip, round(vrm_sc, 1), round(score_mem, 1), score_net,
                  round(score_stor, 1), round(score_io, 1), round(score_aud, 1), round(score_brand, 1)],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "motherboards", "title": format_multi_store_title("Материнские платы ", raw), "icon": "motherboards",
        "all_main_label": "Все десктопные платы",
        "search_placeholder": "Поиск: B650, B850, X870E, Z890, B760, Tomahawk, AORUS, TUF, Wi-Fi 7, ITX, DNS...",
        "score_labels": [
            "Чипсет / Сокет", "Питание VRM / Класс", "Память (DDR5 / Слоты)",
            "Сеть (Wi-Fi 7 / 2.5G+)", "M.2 / PCIe 5.0", "Порты (USB4 / USB-C)",
            "Аудиокодек", "Бренд и BIOS"
        ],
        "presets": [
            {"id": "balanced", "label": "Универсальный",   "w": [22, 22, 14, 14, 10, 8, 4, 6]},
            {"id": "vrm",      "label": "Топ VRM / Разгон", "w": [22, 34, 16,  8, 10, 4, 2, 4]},
            {"id": "gaming",   "label": "Игровой оптимум",  "w": [24, 24, 14, 14, 12, 4, 4, 4]},
            {"id": "network",  "label": "Сеть и USB4",      "w": [16, 14, 10, 28, 10, 14, 4, 4]},
            {"id": "budget",   "label": "Рациональный выбор","w": [24, 22, 16, 10, 10, 6, 4, 8]},
        ],
        "segments": [
            {"id": "AM5 (DDR5 · Актуальная)",            "label": "AM5 (DDR5)"},
            {"id": "LGA1851 (Core Ultra)",               "label": "LGA1851 (Ultra)"},
            {"id": "LGA1700 (Intel 12–14 Gen)",          "label": "LGA1700"},
            {"id": "AM4 (Бюджет / Апгрейд)",             "label": "AM4"},
            {"id": "Архивные (LGA1200 / 115x)",          "label": "Архивные"},
            {"id": "X99 / Серверные (LGA2011 / sTR5)",   "label": "X99 / Сервер"},
            {"id": "Не ПК (Canon / BTC / SBC)",          "label": "Не ПК"},
        ],
        "budget_chips": [
            {"val": 60000, "label": "до 60k"}, {"val": 100000, "label": "до 100k"},
            {"val": 160000, "label": "до 160k"}, {"val": 250000, "label": "до 250k"}, {"val": 400000, "label": "до 400k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс платы (0–100)"},
            {"id": "m1",  "label": "Мощность VRM / Класс (0–100)"},
            {"id": "m2",  "label": "Сеть Wi-Fi / LAN (0–100)"},
            {"id": "tr",  "label": "Индекс доверия"},
        ],
        "f1_label": "Сокет", "f2_label": "Чипсет",
        "f3_label": "Форм-фактор",
        "f3_options": [
            ["ALL", "Любой"],
            ["ATX", "ATX"],
            ["microATX", "microATX"],
            ["mini-ITX", "mini-ITX"],
            ["E-ATX", "E-ATX"],
        ],
        "b1_label": "С Wi-Fi", "b2_label": "DDR5",
        "grp_label": "Платформа", "diamond_group": "AM5 Топ (X870/X670)",
        "cols": ["Сокет / Чипсет", "VRM / Формат", "Память", "Сеть"],
        "color_map": {
            "AM5 Топ (X870/X670)": "#f59e0b", "AM5 (B850/B650)": "#ef4444", "LGA1851": "#7c3aed",
            "LGA1700": "#2563eb", "AM4": "#10b981", "Архивный сокет": "#94a3b8",
            "X99 / Сервер": "#ec4899", "Не ПК": "#cbd5e1",
        },
        "flag_text": {
            "non_pc_board": "Не десктопная ПК-плата (плата фотоаппарата Canon / майнинг BTC / SBC)",
            "b840_trap_note": "Чипсет AMD B840 — урезанный A620 без разгона CPU и PCIe 5.0 (лучше B650/B850)",
            "legacy_noname": "Устаревшая no-name плата (LGA775/115x, DDR2/H61/H81/P43) — выведена из основного рейтинга",
            "missing_audio": "В карточке не указан аудиокодек",
            "missing_sata": "В карточке не указано количество портов SATA",
        },
        "audit_labels": {
            "non_pc_board": "Не-ПК плат (Canon/BTC/SBC) отсеяно",
            "b840_trap_note": "Плат-ловушек AMD B840 помечено",
            "legacy_noname": "Устаревших no-name плат (P43/H61/H81) отсеяно",
            "server_x99_separated": "Китайских X99 / серверных вынесено",
            "duplicates_flagged": "Дублей карточек помечено",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    wf7_cnt = sum(1 for r in records if r["main"] and "Wi-Fi 7" in r["hl"] and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}Оценка VRM/чипсетов · {wf7_cnt} плат с Wi-Fi 7 · X99 и Canon отсеяны",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("motherboards", cfg, records, audit)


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

LAPTOP_TIER1 = {"apple", "lenovo", "asus", "hp", "dell", "msi", "acer", "lg", "huawei", "microsoft", "gigabyte", "razer", "aorus"}
LAPTOP_TIER2 = {"honor", "xiaomi", "redmi", "realme", "honor", "tecno", "infinix", "maibenben", "thunderobot", "machenike", "ardor gaming", "dexp", "haier", "samsung", "fujitsu", "chuwi"}
TRUSTED_LAPTOP_BRANDS = LAPTOP_TIER1 | LAPTOP_TIER2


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


def _score_cpu(model: str, cores: int | None, gen: str, has_npu: bool) -> float:
    ml = (model or "").lower()
    gl = (gen or "").lower()
    if not ml:
        return 42.0
    if any(k in ml for k in ("m5 max", "m4 max", "m3 max", "m2 max")):
        return 100.0
    if any(k in ml for k in ("m5 pro", "m4 pro", "m3 pro", "m2 pro", "m1 max", "core ultra 9", "i9-149", "i9-139", "ryzen 9 9", "ryzen 9 8", "ryzen ai 9 hx 37")):
        return 95.0
    if any(k in ml for k in ("m1 pro", "m5", "m4 ", "m4", "core ultra 7", "i9-129", "i7-147", "i7-146", "i7-137", "i7-136", "i7-127", "ryzen 9 7", "ryzen 7 8", "ryzen 7 250", "ryzen 7 253", "ryzen 7 7840", "ryzen 7 7735", "ryzen ai 9", "ryzen ai 7")):
        sc = 86.0 if ("pro" in ml or "ultra 7" in ml or "147" in ml or "137" in ml or "ryzen 9" in ml) else 80.0
        return min(98.0, sc + (3.0 if has_npu else 0.0))
    if any(k in ml for k in ("m3", "m2", "a18 pro", "core ultra 5", "i7-135", "i7-126", "i7-125", "i5-14", "i5-135", "i5-134", "i5-125", "i5-124", "ryzen 7 7", "ryzen 7 6", "ryzen 7 58", "ryzen 7 57", "ryzen 5 8", "ryzen 5 7640", "ryzen 5 7535", "snapdragon x elite")):
        sc = 72.0
        if "hx" in ml or "ultra 5" in ml or "m3" in ml:
            sc += 5.0
        if cores and cores >= 12:
            sc += 4.0
        return min(90.0, sc + (2.0 if has_npu else 0.0))
    if any(k in ml for k in ("m1", "i5-133", "i5-123", "i5-11", "i7-11", "i7-10", "ryzen 5 7520", "ryzen 5 7430", "ryzen 5 56", "ryzen 5 55", "ryzen 5 7", "ryzen 5 6", "core 5", "snapdragon x plus")):
        sc = 60.0
        if "h" in ml.split("-")[-1][:6] or "m1" in ml:
            sc += 6.0
        return min(78.0, sc)
    if any(k in ml for k in ("core 3", "i3-14", "i3-13", "i3-12", "i3-11", "i5-10", "ryzen 3 7", "ryzen 3 5", "ryzen 3 4")):
        return 46.0 if ("12" in ml or "13" in ml or "14" in ml or "core 3" in ml or "ryzen 3 7" in ml) else 40.0
    if any(k in ml for k in ("n100", "n150", "n200", "n95", "n97", "n305", "athlon", "celeron", "pentium", "n4020", "n4500", "n5100", "n6000")):
        if "n305" in ml:
            return 44.0
        if any(k in ml for k in ("n100", "n150", "n200", "n95", "n97")):
            return 34.0
        return 20.0
    if cores:
        return float(np.clip(22.0 + cores * 4.6 + (6.0 if "14" in gl or "13" in gl or "ryzen 7000" in gl or "ryzen 8000" in gl else 0.0), 22.0, 82.0))
    return 44.0


_DISCRETE_GPU_RE = re.compile(
    r"\b(?:"
    r"rtx\s*pro\s*\d{3,4}(?:\s*(?:blackwell|ada))?"
    r"|rtx\s*a\d{3,4}"
    r"|rtx\s*\d{3,4}(?:\s*(?:ti|super))?(?:\s*ada)?"
    r"|gtx\s*\d{3,4}(?:\s*ti)?"
    r"|rx\s*\d{4}[a-z]{0,2}(?:\s*xt)?"
    r"|arc\s*(?:pro\s*)?[ab]\d{3}m?"
    r"|mx\s*\d{3}"
    r")\b",
    re.I,
)


def _detect_discrete_gpu(*texts: str) -> str:
    """Normalized discrete GPU name (RTX/GTX/RX/Arc/MX) found in the first matching text, else ''."""
    for t in texts:
        m = _DISCRETE_GPU_RE.search(t or "")
        if m:
            g = re.sub(r"\s+", " ", m.group(0)).strip()
            g = re.sub(r"^(rtx|gtx|rx|mx)(?=\d)", r"\1 ", g, flags=re.I)
            parts = []
            for w in g.split(" "):
                wl = w.lower()
                parts.append(w.upper() if wl in ("rtx", "gtx", "rx", "mx", "super", "xt", "arc") and wl != "arc" else ("Arc" if wl == "arc" else (w.capitalize() if wl in ("ti", "ada", "blackwell", "pro") else w.upper() if re.match(r"^[a-z]\d", wl) else w)))
            g = " ".join(parts)
            return g
    return ""


def _score_gpu(disc: str, igpu: str, vram_gb: float | None, tgp_w: float | None, gpu_kind: str) -> tuple[float, bool]:
    dl = (disc or "").lower().strip()
    il = (igpu or "").lower().strip()
    has_disc = bool(
        dl
        and dl not in ("нет", "none", "-")
        and ("дискрет" in (gpu_kind or "").lower() or _DISCRETE_GPU_RE.search(dl))
    )
    if has_disc:
        base = 58.0
        if "5090" in dl:
            base = 100.0
        elif "5080" in dl:
            base = 96.0
        elif "4090" in dl or "5070 ti" in dl:
            base = 93.0
        elif "4080" in dl or "5070" in dl:
            base = 88.0
        elif "5060" in dl or "4070" in dl:
            base = 82.0
        elif "4060" in dl or "3080" in dl or "5050" in dl:
            base = 76.0
        elif "3070" in dl or "4050" in dl:
            base = 69.0
        elif "3060" in dl or "rx 7600" in dl or "rx 6700" in dl or "rx 6600" in dl:
            base = 64.0
        elif "3050" in dl or "2050" in dl or "1650" in dl or "1660" in dl:
            base = 54.0 if "3050" in dl else (48.0 if "1660" in dl else 44.0)
        elif "rx 9070" in dl:
            base = 86.0
        elif "rx 9060" in dl or "rx 7700" in dl or "rx 7800" in dl:
            base = 76.0
        elif "arc a" in dl or "arc b" in dl:
            base = 44.0
        elif "mx" in dl:
            base = 38.0
        if vram_gb and vram_gb >= 12:
            base += 3.0
        elif vram_gb and vram_gb >= 8:
            base += 1.5
        if tgp_w and tgp_w >= 115:
            base += 2.5
        elif tgp_w and tgp_w <= 55 and base >= 60:
            base -= 4.0
        return round(float(np.clip(base, 32.0, 100.0)), 1), True

    # Integrated GPU honesty
    if any(k in il for k in ("m5 max", "m4 max", "m3 max", "m2 max")):
        return 80.0, False
    if any(k in il for k in ("m5 pro", "m4 pro", "m3 pro", "m2 pro", "m1 max", "radeon 890m", "radeon 880m", "8060s", "8050s")):
        return 68.0, False
    if any(k in il for k in ("m1 pro", "radeon 780m", "radeon 760m", "arc 140v", "arc 130v", "arc 140t", "intel arc")):
        return 54.0, False
    if any(k in il for k in ("m5", "m4", "m3", "m2", "m1", "a18 pro", "radeon 680m", "radeon 660m", "iris xe", "adreno x1")):
        return 40.0, False
    if any(k in il for k in ("radeon graphics", "vega", "uhd")):
        return 28.0, False
    return 24.0, False


def _score_ram(ram_gb: int | None, ram_type: str, slots_raw: str, free_slots: str) -> float:
    if not ram_gb or ram_gb <= 0:
        return 30.0
    if ram_gb >= 64:
        sc = 88.0
    elif ram_gb >= 32:
        sc = 78.0
    elif ram_gb >= 24:
        sc = 70.0
    elif ram_gb >= 16:
        sc = 62.0
    elif ram_gb >= 12:
        sc = 46.0
    elif ram_gb >= 8:
        sc = 34.0
    else:
        sc = 18.0
    if ram_gb <= 8:
        sc -= 8.0  # soft penalty: <=8 GB is a real bottleneck for modern laptops
    rt = (ram_type or "").lower()
    if "lpddr5x" in rt:
        sc += 8.0
    elif "ddr5" in rt or "lpddr5" in rt:
        sc += 6.0
    elif "lpddr4x" in rt or "ddr4" in rt:
        sc += 2.0
    sl = (slots_raw or "").lower()
    fl = (free_slots or "").lower()
    if "интегрированная +" in sl or re.search(r"[24]", sl):
        sc += 4.0
        if fl in ("1", "2"):
            sc += 2.0
    elif "интегрированная" in sl and ram_gb <= 8:
        sc -= 6.0
    return round(float(np.clip(sc, 10.0, 100.0)), 1)


def _score_ssd(ssd_gb: int | None, ssd_type: str, free_ssd: str) -> float:
    if not ssd_gb or ssd_gb <= 0:
        return 24.0
    if ssd_gb >= 2000:
        sc = 90.0
    elif ssd_gb >= 1000:
        sc = 76.0
    elif ssd_gb >= 500:
        sc = 58.0
    elif ssd_gb >= 256:
        sc = 38.0
    else:
        sc = 22.0
    st = (ssd_type or "").lower()
    if "pcie" in st or "nvme" in st:
        sc += 5.0
    elif "sata" in st:
        sc += 1.0
    fs = (free_ssd or "").lower()
    if fs and fs not in ("нет", "none", "-"):
        sc += 5.0
    return round(float(np.clip(sc, 10.0, 100.0)), 1)


def _score_display(panel: str, res: str, hz: int | None, nits: float | None, gamut: str, hdr: str) -> tuple[float, str]:
    pl = (panel or "").upper().strip()
    if "OLED" in pl:
        sc = 86.0
        panel_grp = "OLED"
    elif "IPS" in pl:
        sc = 62.0
        panel_grp = "IPS ≥120 Гц" if (hz or 0) >= 120 else "IPS 60–90 Гц"
    elif "VA" in pl:
        sc = 48.0
        panel_grp = "VA / TN"
    elif "TN" in pl:
        sc = 26.0
        panel_grp = "VA / TN"
    else:
        sc = 46.0
        panel_grp = "VA / TN"

    m = re.search(r"(\d{3,4})\s*[xх×]\s*(\d{3,4})", res or "")
    if m:
        px = int(m.group(1)) * int(m.group(2))
        if px >= 3200 * 1800:
            sc += 10.0
        elif px >= 2500 * 1440:
            sc += 6.0
        elif px >= 1920 * 1080:
            sc += 2.0
        else:
            sc -= 10.0

    if hz:
        if hz >= 240:
            sc += 8.0
        elif hz >= 144:
            sc += 6.0
        elif hz >= 120:
            sc += 4.5
        elif hz >= 90:
            sc += 2.0

    if nits:
        if nits >= 500:
            sc += 5.0
        elif nits >= 400:
            sc += 3.0
        elif nits <= 250:
            sc -= 5.0

    gl = (gamut or "").lower()
    if "dci-p3" in gl or "100% srgb" in gl or "adobe" in gl:
        if "100% dci" in gl or "95% dci" in gl or "100% srgb" in gl:
            sc += 4.0
        elif "45% ntsc" in gl:
            sc -= 5.0
    elif "45% ntsc" in gl:
        sc -= 5.0

    hl = (hdr or "").lower()
    if hl and hl not in ("нет", "none"):
        sc += 2.5

    return round(float(np.clip(sc, 10.0, 100.0)), 1), panel_grp


def _score_battery_portability(bat_raw: str, weight_kg: float | None, is_gaming: bool) -> tuple[float, float]:
    wh = 0.0
    if bat_raw:
        mw = re.search(r"(\d+(?:[.,]\d+)?)\s*вт", bat_raw.lower())
        mm = re.search(r"(\d+(?:[.,]\d+)?)\s*ма", bat_raw.lower())
        if mw:
            wh = float(mw.group(1).replace(",", "."))
        elif mm:
            # Conservative Wh estimate from mAh at typical ~11.4V 3-cell pack
            wh = round(float(mm.group(1).replace(",", ".")) * 11.4 / 1000.0, 1)
    if wh > 0:
        bat_sc = float(np.clip((wh - 30.0) / (95.0 - 30.0) * 78.0 + 22.0, 20.0, 100.0))
    else:
        bat_sc = 18.0  # unknown capacity: below the 30 Wh floor score (22)

    if weight_kg and weight_kg > 0:
        if weight_kg <= 1.25:
            wt_sc = 100.0
        elif weight_kg <= 1.5:
            wt_sc = 90.0
        elif weight_kg <= 1.7:
            wt_sc = 78.0
        elif weight_kg <= 2.1:
            wt_sc = 62.0
        elif weight_kg <= 2.5:
            wt_sc = 48.0 if is_gaming else 42.0
        else:
            wt_sc = 32.0
    else:
        wt_sc = 48.0

    return round(float(np.clip(0.58 * bat_sc + 0.42 * wt_sc, 15.0, 100.0)), 1), round(wh, 1)


def _score_build_ports(body_mat: str, lid_mat: str, tb: str, pd: str, usbc: str, wifi: str, eth: str, fp: str, bl: str) -> float:
    bm = f"{body_mat} {lid_mat}".lower()
    if "магниев" in bm or "углерод" in bm or "карбон" in bm:
        sc = 54.0
    elif "алюминий" in bm and "пластик" not in (body_mat or "").lower():
        sc = 50.0
    elif "алюминий" in bm or "металл" in bm:
        sc = 40.0
    elif "пластик" in bm:
        sc = 26.0
    else:
        sc = 30.0

    if is_yes(tb) or "usb4" in (usbc or "").lower():
        sc += 16.0
    elif "3.2 gen2" in (usbc or "").lower():
        sc += 8.0
    elif "type-c" in (usbc or "").lower() or "3.2" in (usbc or "").lower():
        sc += 4.0

    if is_yes(pd):
        sc += 8.0

    wl = (wifi or "").lower()
    if "wi-fi 7" in wl or "802.11be" in wl:
        sc += 9.0
    elif "wi-fi 6e" in wl:
        sc += 7.0
    elif "wi-fi 6" in wl or "802.11ax" in wl:
        sc += 5.0

    el = (eth or "").lower()
    if "2.5" in el or "5 гбит" in el:
        sc += 5.0
    elif "1 гбит" in el:
        sc += 3.0

    if is_yes(fp):
        sc += 4.0
    if bl and bl.lower() not in ("нет", "none"):
        sc += 4.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_brand(brand: str, line: str, warranty_raw: str) -> float:
    bl = brand.strip().lower()
    if bl in LAPTOP_TIER1:
        sc = 88.0 if bl in ("apple", "lenovo", "asus", "dell", "hp") else 82.0
    elif bl in LAPTOP_TIER2:
        sc = 68.0
    elif not bl or bl == "без бренда":
        sc = 40.0
    else:
        sc = 52.0
    ll = (line or "").lower()
    if any(k in ll for k in ("thinkpad", "macbook", "elitebook", "latitude", "zenbook", "rog", "legion", "omen", "xps", "spectre", "probook", "thinkbook")):
        sc += 6.0
    wm = parse_num(warranty_raw)
    if wm and wm >= 24:
        sc += 4.0
    return round(float(np.clip(sc, 25.0, 100.0)), 1)


_COLOR_WORDS_RE = re.compile(
    r"\b(?:черный|чёрный|черная|белый|белая|серый|серая|серебристый|серебристая|синий|синяя|"
    r"голубой|красный|красная|розовый|розовая|золотой|золотистый|зеленый|зелёный|зеленая|"
    r"фиолетовый|фиолетовая|оранжевый|оранжевая|желтый|жёлтый|бежевый|коричневый|графитовый|"
    r"титановый|темно-серый|темно-синий|светло-серый|бронзовый|медный|black|white|silver|"
    r"grey|gray|blue|pink|gold|green|purple|orange|red|yellow|beige|graphite|titanium|brown)\b",
    re.I,
)


def _dns_mkey(brand: str, r: dict[str, Any], title: str, extra: str) -> str | None:
    b = re.sub(r"[^a-zа-яё0-9]", "", brand.lower())
    if not b or brand.lower() == "без бренда":
        return None
    model = gspec(r, "Модель") or title
    m = _COLOR_WORDS_RE.sub(" ", model.lower())
    m = re.sub(r"\.(?:bk|wh|w|b|s|sl|gr|gy|bl|rd|m|r|g|ss)\b", "", m)
    m = re.sub(r"[^a-zа-яё0-9]+", "-", m).strip("-")
    return f"{b}|{m}|{extra}|{r.get('store') or 'DNS-Shop.kz'}" if m else None


def analyze_laptops() -> None:
    raw = load_extra_store_raws("laptops")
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

        cpu_line = gspec(r, "Линейка процессора", "Процессор")
        cpu_model_raw = gspec(r, "Модель процессора")
        if cpu_model_raw and len(cpu_model_raw) <= 5 and cpu_line:
            line_parts = cpu_line.split()
            if line_parts and cpu_model_raw.lower().startswith(line_parts[-1].lower()) and len(line_parts) >= 2:
                cpu_model = f"{' '.join(line_parts[:-1])} {cpu_model_raw}".strip()
            else:
                cpu_model = f"{cpu_line} {cpu_model_raw}".strip()
        else:
            cpu_model = cpu_model_raw or cpu_line
        cpu_model = re.sub(r"(?i)\buitra\b", "Ultra", cpu_model or "")
        if "83q700d1kh" in title.lower():
            cpu_model = re.sub(r"\bryzen\s*7\s*253\b", "Ryzen 7 250", cpu_model, flags=re.I)
        cores = int(round(parse_num(gspec(r, "Общее количество ядер", "Количество ядер")) or 0)) or None
        cpu_gen = gspec(r, "Поколение процессоров")
        has_npu = is_yes(gspec(r, "Нейронный процессор"))

        gpu_kind = gspec(r, "Вид графического ускорителя")
        disc_gpu = gspec(r, "Модель дискретной видеокарты")
        if not disc_gpu or not _DISCRETE_GPU_RE.search(disc_gpu):
            # Sulpak / Technodom: GPU lives in other spec keys or only in the title
            alt_gpu = gspec(r, "Модель видеокарты", "Модель видеоадаптера", "Видеокарта", "Видеоадаптер")
            found = _detect_discrete_gpu(disc_gpu, alt_gpu, str(r.get("gpu_name") or ""), title)
            if found:
                disc_gpu = alt_gpu if (alt_gpu and _DISCRETE_GPU_RE.search(alt_gpu)) else found
        igpu = gspec(r, "Модель встроенной видеокарты", "Интегрированная в процессор графика")
        vram_gb = parse_num(gspec(r, "Объем видеопамяти"))
        tgp_w = parse_num(gspec(r, "Максимальное энергопотребление"))
        if not vram_gb and disc_gpu:
            mv = re.search(r"(\d{1,2})\s*(?:gb|гб)\b", disc_gpu, re.I) or re.search(r"\b(?:rtx|gtx|rx)\s*\w+[^,(]*?\b(\d{1,2})\s*(?:gb|гб)\b", title, re.I)
            if mv:
                vram_gb = float(mv.group(1))

        ram_val = parse_num(gspec(r, "Объем оперативной памяти"))
        ram_gb = int(round(ram_val)) if ram_val else None
        ram_type = gspec(r, "Тип оперативной памяти")
        slots_raw = gspec(r, "Количество слотов под модули памяти")
        free_slots = gspec(r, "Свободные слоты для оперативной памяти")

        ssd_raw_str = gspec(r, "Общий объем твердотельных накопителей (SSD)", "Объем SSD накопителя", "Тип и объем накопителя", "Твердотельный накопитель")
        ssd_val = parse_num(ssd_raw_str)
        if ssd_val and re.search(r"\b\d+(?:[.,]\d+)?\s*(?:tb|тб)\b", ssd_raw_str, re.I) and ssd_val <= 16:
            ssd_val *= 1024
        ssd_gb = int(round(ssd_val)) if ssd_val else None
        ssd_type = gspec(r, "Тип SSD диска", "Тип накопителя")
        free_ssd = gspec(r, "Свободные слоты для накопителей")

        diag = parse_num(gspec(r, "Диагональ экрана (дюйм)", "Диагональ дисплея", "Диагональ экрана", "Диагональ"))
        res = gspec(r, "Разрешение экрана", "Разрешение дисплея", "Разрешение")
        panel = gspec(r, "Тип экрана", "Тип матрицы экрана")
        hz_val = parse_num(gspec(r, "Максимальная частота обновления экрана", "Частота обновления экрана"))
        hz = int(round(hz_val)) if hz_val else None
        nits = parse_num(gspec(r, "Яркость (Нит)", "Яркость экрана", "Яркость"))
        gamut = gspec(r, "Цветовой охват")
        hdr = gspec(r, "HDR")

        bat_raw = gspec(r, "Емкость аккумулятора")
        weight_kg = parse_num(gspec(r, "Вес"))
        is_gaming = is_yes(gspec(r, "Игровой ноутбук")) or "игров" in gspec(r, "Класс ноутбука", "Категория").lower()

        body_mat = gspec(r, "Материал корпуса", "Материалы отделки")
        lid_mat = gspec(r, "Материал крышки")
        tb = gspec(r, "Thunderbolt")
        pd = gspec(r, "Поддержка USB Power Delivery", "USB Type-C Power Delivery")
        usbc = gspec(r, "Разъемы USB Type-C", "Количество разъемов USB Type-C", "Разъёмы на корпусе", "Разъемы на корпусе")
        if not tb and usbc and re.search(r"thunderbolt|usb\s*4", usbc, re.I):
            tb = "есть"
        wifi = gspec(r, "Беспроводной интерфейс")
        eth = gspec(r, "Порт Ethernet")
        fp = gspec(r, "Сканер отпечатка пальца")
        bl = gspec(r, "Подсветка клавиш")
        line = gspec(r, "Линейка")
        warranty = gspec(r, "Гарантия продавца / производителя", "Гарантия продавца")

        sc_cpu = _score_cpu(cpu_model, cores, cpu_gen, has_npu)
        igpu_for_score = igpu or (cpu_model if "a18 pro" in cpu_model.lower() else "")
        sc_gpu, has_disc = _score_gpu(disc_gpu, igpu_for_score, vram_gb, tgp_w, gpu_kind)
        sc_ram = _score_ram(ram_gb, ram_type, slots_raw, free_slots)
        sc_ssd = _score_ssd(ssd_gb, ssd_type, free_ssd)
        sc_disp, panel_grp = _score_display(panel, res, hz, nits, gamut, hdr)
        sc_bat, bat_wh = _score_battery_portability(bat_raw, weight_kg, is_gaming)
        sc_build = _score_build_ports(body_mat, lid_mat, tb, pd, usbc, wifi, eth, fp, bl)
        sc_brand = _score_brand(brand, line, warranty)

        if "ма" in (bat_raw or "").lower() and "вт" not in (bat_raw or "").lower():
            flags.append("battery_wh_estimated")
            rec_aud("battery_wh_estimated", title, price, f"Ёмкость указана в мА*ч ({bat_raw}) — пересчитано в ~{bat_wh:g} Вт*ч")
        if not nits:
            flags.append("missing_brightness")
            rec_aud("missing_brightness", title, price, "Яркость экрана (Кд/м²) не указана")
        if not body_mat:
            flags.append("missing_body_material")
            rec_aud("missing_body_material", title, price, "Материал корпуса не указан")
        if panel_grp == "VA / TN" and "TN" in (panel or "").upper():
            flags.append("tn_panel_note")
            rec_aud("tn_panel_note", title, price, "Бюджетная TN-матрица с узкими углами обзора")

        is_ultra = bool(weight_kg is not None and 0 < weight_kg <= 1.7)
        ssd_bucket = "≥512 ГБ" if (ssd_gb or 0) >= 512 else ("≤256 ГБ" if ssd_gb else "Не указано")

        if has_disc:
            seg = "Игровые и GPU-станции" if is_gaming else "Дискретная графика"
            grp = "Игровые / RTX"
        elif is_ultra:
            seg = "Ультрабуки (≤1.7 кг)"
            grp = "Ультрабук"
        elif (ram_gb or 0) >= 16 and (ssd_gb or 0) >= 512:
            seg = "Работа и разработка"
            grp = "Работа 16/512+"
        else:
            seg = "Учёба и офис"
            grp = "Офис / Учёба"

        tr = compute_trust(brand, rat, rev, flags, TRUSTED_LAPTOP_BRANDS)
        gpu_short = (
            re.sub(r"\s*для\s*ноутбуков", "", disc_gpu).replace("GeForce ", "")
            if has_disc
            else (
                "A18 Pro GPU"
                if (not igpu and "a18 pro" in cpu_model.lower())
                else (igpu.strip() if igpu.strip().lower() == "intel graphics" else (igpu.replace("Graphics", "").strip()[:22] or "iGPU"))
            )
        )
        ram_str = f"{ram_gb} ГБ {ram_type}".strip() if ram_gb else "—"
        ssd_str = f"{ssd_gb / 1000:g} ТБ" if (ssd_gb and ssd_gb >= 1000) else (f"{ssd_gb} ГБ" if ssd_gb else "—")
        bat_str = f"{bat_wh:g} Вт*ч" if bat_wh > 0 else "—"
        bat_note = f"~{bat_wh:g} Вт*ч (оценка из {bat_raw})" if ("ма" in (bat_raw or "").lower() and "вт" not in (bat_raw or "").lower()) else (bat_raw or "не указано")

        sp = [
            ["Процессор", cpu_model or "не указано"],
            ["Видеокарта", f"{disc_gpu} ({int(vram_gb)} ГБ)" if (has_disc and vram_gb) else (disc_gpu if has_disc else (igpu or "встроенная"))],
            ["Оперативная память", f"{ram_gb} ГБ ({ram_type or '—'}, {slots_raw or '—'})" if ram_gb else "не указано"],
            ["Накопитель SSD", f"{ssd_str} ({ssd_type or '—'})" if ssd_gb else "не указано"],
            ["Экран", f'{diag:g}" {panel or ""} {res or ""} {hz or ""} Гц'.strip() if diag else "не указано"],
            ["Яркость / охват", f"{int(nits)} нит · {gamut}" if (nits and gamut) else (f"{int(nits)} нит" if nits else (gamut or "не указано"))],
            ["Аккумулятор", bat_note],
            ["Вес", f"{weight_kg:g} кг" if weight_kg else "не указано"],
            ["Материал корпуса", body_mat or "не указано"],
            ["Thunderbolt / USB-C PD", f"TB: {tb or '—'} · PD: {pd or '—'}"],
        ]
        if avail:
            sp.append(["Наличие (DNS)", avail])

        hl_parts = [p for p in [
            f'{diag:g}" {panel}' if diag else "",
            f"{ram_gb}/{ssd_str}" if ram_gb else "",
            gpu_short if has_disc else "",
            f"{weight_kg:g} кг" if weight_kg else "",
        ] if p]

        rec: dict[str, Any] = {
            "id": str(r["id"]),
            "n": title,
            "b": brand,
            "u": str(r.get("url") or ""),
            "p": price,
            "st": store,
            "avail": avail,
            "subcat": "Игровой" if is_gaming else ("Ультрабук" if is_ultra else "Классический"),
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
            "cv": 1,
            "hl": " · ".join(hl_parts),
            "f1": panel_grp,
            "f2": brand,
            "f3": ssd_bucket,
            "b1": has_disc,
            "b2": is_ultra,
            "m1": int(ram_gb or 0),
            "m2": round(float(bat_wh), 1),
            "c1": f"{cpu_model[:22]} · {gpu_short[:18]}",
            "c2": f"{ram_str[:12]} · {ssd_str}",
            "c3": f'{diag:g}" {panel or "—"} {hz or "—"} Гц' if diag else "—",
            "c4": f"{bat_str} · {weight_kg:g} кг" if weight_kg else bat_str,
            "sp": sp,
            "s": [sc_cpu, sc_gpu, sc_ram, sc_ssd, sc_disp, sc_bat, sc_build, sc_brand],
            "_mkey": _dns_mkey(
                brand, r, title,
                f"{cpu_model}|{disc_gpu if has_disc else 'igpu'}|{ram_gb}|{ssd_gb}|{diag}|{panel_grp}|{hz}",
            ),
        }
        _attach_op(rec, r, price)
        records.append(rec)

    cfg = {
        "slug": "laptops",
        "title": "Ноутбуки" if len({str(r.get("store") or "DNS-Shop.kz") for r in raw}) > 1 else "Ноутбуки DNS",
        "icon": "laptops",
        "all_main_label": "Все ноутбуки",
        "search_placeholder": "Поиск: MacBook, ThinkPad, RTX 4060, OLED, 32 ГБ, Ryzen 7, Core Ultra, 1.4 кг...",
        "score_labels": [
            "Процессор (CPU)",
            "Графика (GPU / VRAM / TGP)",
            "ОЗУ (объём / тип / слоты)",
            "Накопитель SSD и апгрейд",
            "Экран (матрица / Гц / охват)",
            "Батарея (Вт*ч) и вес",
            "Корпус, порты и беспровод",
            "Бренд и серия",
        ],
        "presets": [
            {"id": "all", "label": "Все / Универсальный", "w": [22, 14, 15, 10, 15, 10, 8, 6]},
            {"id": "gaming", "label": "Игровой (RTX / GPU)", "w": [20, 32, 12, 8, 14, 4, 6, 4],
             "constraints": {"b1": True}, "constraint_note": "Только ноутбуки с дискретной видеокартой"},
            {"id": "ultrabook", "label": "Ультрабук (≤1.7 кг)", "w": [18, 6, 14, 8, 18, 20, 10, 6],
             "constraints": {"b2": True}, "constraint_note": "Только модели весом до 1.7 кг"},
            {"id": "work", "label": "Работа (16 ГБ / 512+)", "w": [24, 6, 18, 12, 14, 10, 10, 6],
             "constraints": {"min_m1": 16, "f3": "≥512 ГБ"}, "constraint_note": "Только от 16 ГБ ОЗУ и SSD ≥512 ГБ"},
            {"id": "budget_study", "label": "Учёба и офис", "w": [20, 4, 16, 10, 16, 18, 8, 8]},
        ],
        "segments": [
            {"id": "Игровые и GPU-станции", "label": "Игровые / GPU"},
            {"id": "Дискретная графика", "label": "Дискретная GPU"},
            {"id": "Ультрабуки (≤1.7 кг)", "label": "Ультрабуки"},
            {"id": "Работа и разработка", "label": "Работа 16/512+"},
            {"id": "Учёба и офис", "label": "Учёба и офис"},
        ],
        "budget_chips": [
            {"val": 250000, "label": "до 250k"},
            {"val": 400000, "label": "до 400k"},
            {"val": 600000, "label": "до 600k"},
            {"val": 900000, "label": "до 900k"},
            {"val": 1500000, "label": "до 1.5M"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс ноутбука (0–100)"},
            {"id": "m1", "label": "Объём ОЗУ (ГБ)"},
            {"id": "m2", "label": "Батарея (Вт*ч)"},
            {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Экран",
        "f2_label": "Бренд",
        "f3_label": "SSD",
        "f3_options": [
            ["ALL", "Любой"],
            ["≥512 ГБ", "≥512 ГБ"],
            ["≤256 ГБ", "≤256 ГБ"],
            ["Не указано", "Не указано"],
        ],
        "b1_label": "Дискретная GPU",
        "b2_label": "≤1.7 кг",
        "grp_label": "Класс",
        "diamond_group": "Игровые / RTX",
        "cols": ["CPU / GPU", "Память / SSD", "Экран", "Батарея / Вес"],
        "color_map": {
            "Игровые / RTX": "#dc2626",
            "Ультрабук": "#2563eb",
            "Работа 16/512+": "#10b981",
            "Офис / Учёба": "#64748b",
        },
        "flag_text": {
            "battery_wh_estimated": "Ёмкость батареи указана в мА*ч и ориентировочно пересчитана в Вт*ч",
            "missing_brightness": "Яркость экрана (Кд/м²) не указана в карточке DNS",
            "missing_body_material": "Материал корпуса не указан в карточке DNS",
            "tn_panel_note": "Бюджетная TN-матрица с низкими углами обзора и контрастом",
        },
        "audit_labels": {
            "out_of_stock_separated": "Нет в наличии / аналоги / без цены (исключено)",
            "battery_wh_estimated": "Батарея пересчитана из мА*ч в Вт*ч",
            "missing_brightness": "Без указанной яркости экрана",
            "missing_body_material": "Без указанного материала корпуса",
            "tn_panel_note": "Бюджетные TN-матрицы",
            "duplicates_flagged": "Дублей конфигураций/цветов помечено",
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
    save_category_outputs("laptops", cfg, records, audit)

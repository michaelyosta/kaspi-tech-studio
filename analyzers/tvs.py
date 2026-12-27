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

TV_TIER1 = {"lg", "samsung", "sony", "philips", "panasonic"}
TV_TIER2 = {"tcl", "hisense", "haier", "toshiba", "sharp", "xiaomi", "redmi", "skyworth", "thomson", "grundig", "kivi", "sber", "яндекс", "yandex", "hyundai", "bbk", "dexp", "aceline"}
TRUSTED_TV_BRANDS = TV_TIER1 | TV_TIER2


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


_PREMIUM_OLED_RE = re.compile(
    r"qd[\s-]*oled|\btandem\b|primary\s*rgb"
    r"|\bqe\d{2}s9[05]\w*"  # Samsung QD-OLED S90/S95
    r"|\boled\d{2}g[3-9]\w*"  # LG evo G4/G5/G6 (MLA / Tandem)
    r"|\boled\d{2}m[3-9]\w*"  # LG Signature M-series (wireless)
    r"|\b(?:xr-?\d{2}a95\w*|k-?\d{2}xr?a95\w*)",  # Sony A95 QD-OLED
    re.I,
)


def _score_panel(backlight: str, ext_tech: str, matrix: str, model_hint: str = "") -> tuple[float, str]:
    bl = (backlight or "").lower().replace("-", " ")
    et = (ext_tech or "").lower().replace("-", " ")
    mx = (matrix or "").lower()
    if "oled" in bl or "oled" in et:
        premium = bool(re.search(r"\bqd\b|\btandem\b", et)) or bool(_PREMIUM_OLED_RE.search(f"{backlight} {ext_tech} {model_hint}"))
        return (100.0 if premium else 97.0), "OLED"
    if re.search(r"micro\s*rgb|mini\s*led", bl) or re.search(r"micro\s*rgb|mini\s*led", et):
        if re.search(r"micro\s*rgb", bl) or re.search(r"micro\s*rgb", et):
            return 96.0, "Mini LED"
        return (94.0 if ("qled" in et or "rgb" in et) else 89.0), "Mini LED"
    if "qled" in et or "qned" in et:
        sc = 76.0 if "dual led" in et else 72.0
        if "direct" in bl:
            sc += 3.0
        return min(84.0, sc), "QLED / QNED"
    if "nanocell" in et or "rgb" in et or "sqd" in et:
        return 66.0, "NanoCell / RGB"
    if "direct" in bl:
        sc = 54.0
        if "hva" in mx or "va" in mx:
            sc += 4.0
        elif "ips" in mx:
            sc += 3.0
        return sc, "Direct LED"
    if "edge" in bl:
        return 46.0, "Edge LED"
    return 44.0, "Direct LED"


def _score_res_diag(res: str, diag: float | None) -> float:
    rl = (res or "").lower()
    if "8k" in rl or "7680" in rl:
        res_sc = 100.0
    elif "4k" in rl or "3840" in rl or "2160" in rl or "ultra hd" in rl or "uhd" in rl:
        res_sc = 86.0
    elif "fullhd" in rl or "full hd" in rl or "fhd" in rl or "1920" in rl or "1080" in rl:
        res_sc = 54.0
    elif "hd" in rl or "1366" in rl:
        res_sc = 28.0
    else:
        res_sc = 40.0

    if not diag:
        return round(res_sc * 0.85, 1)
    # Penalize low resolution on large diagonals, reward balanced 4K 50-75"
    if res_sc <= 30 and diag >= 40:
        res_sc -= 10.0
    elif res_sc <= 55 and diag >= 50:
        res_sc -= 12.0
    if diag >= 65:
        d_sc = 96.0
    elif diag >= 55:
        d_sc = 88.0
    elif diag >= 48:
        d_sc = 74.0
    elif diag >= 42:
        d_sc = 62.0
    elif diag >= 32:
        d_sc = 46.0
    else:
        d_sc = 32.0
    return round(float(np.clip(0.68 * res_sc + 0.32 * d_sc, 10.0, 100.0)), 1)


def _score_hz(hz: int | None) -> float:
    if not hz:
        return 42.0
    if hz >= 165:
        return 100.0
    if hz >= 144:
        return 96.0
    if hz >= 120:
        return 88.0
    if hz >= 100:
        return 76.0
    return 44.0


def _score_hdr_brightness(has_hdr: bool, hdr_tech: str, nits: float | None, dimming: str, contrast: float | None, panel_grp: str, premium_oled: bool = False) -> float:
    hl = (hdr_tech or "").lower()
    if panel_grp == "OLED":
        sc = 86.0
        if "dolby vision" in hl:
            sc += 8.0
        if "hdr10+" in hl:
            sc += 4.0
        if nits:
            if nits >= 1000:
                sc += 4.0
            elif nits >= 600:
                sc += 2.0
        if premium_oled:
            # QD-OLED / Tandem / MLA пиковая яркость на уровне Mini LED флагманов
            sc += 6.0
        return min(100.0, sc)
    if not has_hdr and not hl:
        sc = 28.0
    else:
        sc = 50.0
        if "dolby vision" in hl:
            sc += 14.0
        if "hdr10+" in hl or "iq" in hl:
            sc += 10.0
        elif "hdr10" in hl or "hlg" in hl:
            sc += 4.0
    if is_yes(dimming) or panel_grp == "Mini LED":
        sc += 12.0
    if nits:
        if nits >= 1000:
            sc += 20.0
        elif nits >= 600:
            sc += 12.0
        elif nits >= 400:
            sc += 6.0
        elif nits <= 240:
            sc -= 8.0
    if contrast and contrast >= 5000:
        sc += 4.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_gaming(hdmi_ver: str, hdmi_cnt: int | None, hdmi_feats: str, hz: int | None, is_gaming_flag: bool) -> tuple[float, bool]:
    hdmi_ver = (hdmi_ver or "").replace(",", ".")
    has_21 = "2.1" in hdmi_ver
    fl = (hdmi_feats or "").lower()
    has_vrr = "vrr" in fl
    has_allm = "allm" in fl
    has_earc = "earc" in fl
    sc = 24.0
    if has_21:
        sc += 32.0
    elif "2.0" in hdmi_ver:
        sc += 14.0
    if has_vrr:
        sc += 16.0
    if has_allm:
        sc += 10.0
    if has_earc:
        sc += 6.0
    if (hdmi_cnt or 0) >= 4:
        sc += 8.0
    elif (hdmi_cnt or 0) >= 3:
        sc += 4.0
    if (hz or 0) >= 120:
        sc += 6.0
    if is_gaming_flag:
        sc += 2.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1), has_21


def _score_smart(os_name: str, is_smart: bool, ram_gb: float | None, rom_gb: float | None, voice: bool, wifi: str, cast: str) -> float:
    ol = (os_name or "").lower().strip()
    if not is_smart or ol in ("нет", "none", ""):
        return 18.0
    if any(k in ol for k in ("webos", "tizen", "google tv")):
        sc = 72.0
    elif "android tv" in ol:
        sc = 66.0
    elif "vidaa" in ol or "yaos" in ol or "салют" in ol or "sber" in ol:
        sc = 58.0
    else:
        sc = 50.0
    if ram_gb:
        if ram_gb >= 3:
            sc += 10.0
        elif ram_gb >= 2:
            sc += 6.0
        elif ram_gb < 1.5:
            sc -= 4.0
    if rom_gb and rom_gb >= 16:
        sc += 6.0
    if voice:
        sc += 5.0
    if "airplay" in (cast or "").lower() or "chromecast" in (cast or "").lower():
        sc += 4.0
    if "802.11ac" in (wifi or "").lower() or "802.11ax" in (wifi or "").lower() or "6 (" in (wifi or "").lower():
        sc += 3.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_audio(watts: float | None, has_sub: bool, tech: str, surround: bool) -> float:
    if not watts:
        sc = 36.0
    elif watts >= 60:
        sc = 82.0
    elif watts >= 40:
        sc = 72.0
    elif watts >= 30:
        sc = 62.0
    elif watts >= 20:
        sc = 52.0
    elif watts >= 16:
        sc = 42.0
    else:
        sc = 28.0
    if has_sub:
        sc += 10.0
    tl = (tech or "").lower()
    if "dolby atmos" in tl:
        sc += 10.0
    elif "dolby" in tl or "dts" in tl:
        sc += 5.0
    if surround:
        sc += 3.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_brand(brand: str, warranty_raw: str) -> float:
    bl = brand.strip().lower()
    if bl in ("lg", "samsung", "sony"):
        sc = 96.0
    elif bl in TV_TIER1:
        sc = 88.0
    elif bl in ("tcl", "hisense"):
        sc = 82.0
    elif bl in TV_TIER2:
        sc = 70.0
    elif not bl or bl == "без бренда":
        sc = 40.0
    else:
        sc = 52.0
    wm = parse_num(warranty_raw)
    if wm and wm >= 24:
        sc += 3.0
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


def analyze_tvs() -> None:
    raw = load_extra_store_raws("tvs")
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

        dev_type = gspec(r, "Тип").lower()
        is_smart_mon = "смарт-монитор" in dev_type
        if is_smart_mon:
            flags.append("smart_monitor_separated")
            rec_aud("smart_monitor_separated", title, price, "Смарт-монитор вынесен из основного рейтинга ТВ")
        is_bundle = bool(re.search(r"\bкомплект\b", title, re.I))
        if is_bundle:
            flags.append("bundle_separated")
            rec_aud("bundle_separated", title, price, "Комплект из двух ТВ вынесен из основного рейтинга")

        backlight = gspec(r, "Тип подсветки экрана", "Технология", "Тип телевизора")
        ext_tech = gspec(r, "Расширенная технология экрана", "Технология", "Тип телевизора")
        matrix = gspec(r, "Тип матрицы")
        diag_raw = gspec(r, "Диагональ экрана (дюйм)", "Диагональ экрана", "Диагональ экрана, см", "Диагональ")
        m_in = re.search(r"(?<!\d)(\d{2,3}(?:[.,]\d)?)\s*[\"'″”]", diag_raw)
        if m_in:
            diag = float(m_in.group(1).replace(",", "."))
        else:
            d_num = parse_num(diag_raw)
            if d_num and "см" in diag_raw.lower() and d_num > 80 and not re.search(r"дюйм|inch", diag_raw, re.I):
                diag = round(d_num / 2.54, 1)
            else:
                diag = d_num
        extra_text = " | ".join(filter(None, [
            gspec(r, "Особенности"),
            gspec(r, "Видео"),
            gspec(r, "Дополнительно"),
        ]))
        res = gspec(r, "Разрешение экрана", "Максимальное разрешение", "Разрешение")
        if not res:
            res_hay = f"{title} | {extra_text}".lower()
            if re.search(r"\b8k\b|7680\s*[xх×]\s*4320", res_hay):
                res = "7680x4320 (8K)"
            elif re.search(r"\b4k\b|3840\s*[xх×]\s*2160|\buhd\b|ultra\s*hd", res_hay):
                res = "3840x2160 (4K UHD)"
            elif re.search(r"full\s*hd|\bfhd\b|1920\s*[xх×]\s*1080", res_hay):
                res = "1920x1080 (Full HD)"
            elif re.search(r"\bhd\s*ready\b|1366\s*[xх×]\s*768|1280\s*[xх×]\s*720", res_hay):
                res = "1366x768 (HD)"
        if diag and diag <= 32.0 and res and re.search(r"\b4k\b|3840|2160|\buhd\b|ultra\s*hd", res, re.I):
            if not re.search(r"\b(?:4k|uhd)\b", title, re.I):
                res = "1366x768 (HD)"
        hz_val = parse_num(gspec(r, "Частота обновления экрана", "Частота обновления дисплея", "Частота обновления, Гц", "Частота обновления"))
        if hz_val is None and extra_text:
            m_hz = re.search(r"\b(50|60|100|120|144|165|240)\s*(?:гц|hz)\b", extra_text.lower())
            if m_hz:
                hz_val = float(m_hz.group(1))
        hz = int(round(hz_val)) if hz_val else None
        max_hz_note = gspec(r, "Максимальная частота обновления экрана")

        hdr_tech = gspec(r, "Технология HDR", "Формат HDR")
        if not hdr_tech and extra_text:
            hdr_hits = []
            for lbl, pat in (("Dolby Vision", r"dolby\s*vision"), ("HDR10+", r"hdr10\s*\+|hdr10\s*plus"), ("HDR10", r"hdr10(?!\s*\+|\s*plus)"), ("HLG", r"\bhlg\b")):
                if re.search(pat, extra_text, re.I):
                    hdr_hits.append(lbl)
            if hdr_hits:
                hdr_tech = ", ".join(hdr_hits)
        has_hdr = is_yes(gspec(r, "Поддержка HDR")) or bool(hdr_tech)
        nits = parse_num(gspec(r, "Яркость"))
        if nits is None and extra_text:
            m_nits = re.search(r"\b(\d{3,4})\s*(?:нит|кд/м|cd/m)", extra_text.lower())
            if m_nits:
                nits = float(m_nits.group(1))
        dimming = gspec(r, "Технология затемнения")
        contrast = parse_num(gspec(r, "Контрастность"))

        hdmi_ver = gspec(r, "Версия HDMI").replace(",", ".")
        if not hdmi_ver and extra_text and re.search(r"hdmi\s*2\.1", extra_text, re.I):
            hdmi_ver = "HDMI 2.1"
        hdmi_cnt = int(round(parse_num(gspec(r, "Количество HDMI портов", "Количество HDMI", "HDMI")) or 0)) or None
        hdmi_feats = gspec(r, "Функции и технологии HDMI")
        if not hdmi_feats and extra_text:
            hf_hits = [k for k in ("VRR", "ALLM", "eARC") if re.search(rf"\b{k}\b", extra_text, re.I)]
            if hf_hits:
                hdmi_feats = ", ".join(hf_hits)
        is_gaming_flag = is_yes(gspec(r, "Игровой телевизор", "Игровой режим"))

        os_name = gspec(r, "Операционная система")
        is_smart = is_yes(gspec(r, "Поддержка Smart TV", 'Поддержка технологии "Smart TV"', "Технология Smart", "Smart TV"))
        if not is_smart and os_name:
            if re.search(r"tizen|webos|google\s*tv|android\s*tv|vidaa|yaos|салют|sber", os_name, re.I):
                is_smart = True
        ram_gb = parse_num(gspec(r, "Объем оперативной памяти"))
        rom_gb = parse_num(gspec(r, "Объем постоянной памяти"))
        voice = is_yes(gspec(r, "Распознавание голоса", "Управление голосом"))
        wifi = gspec(r, "Стандарт Wi-Fi", "Поддержка Wi-Fi")
        cast = gspec(r, "Беспроводная передача мультимедиа")

        audio_w = parse_num(gspec(r, "Мощность звука", "Мощность звуковой системы", "Выходная мощность аудио-системы"))
        if audio_w is None:
            _raw_sbn = r.get("specs_by_name") or {}
            _mw_exact = _raw_sbn.get("Мощность, Вт")
            if _mw_exact:
                audio_w = parse_num(str(_mw_exact))
        audio_tech_raw = " ".join(filter(None, [
            gspec(r, "Технология звука", "Технологии улучшения звука"),
            gspec(r, "Аудио"),
        ]))
        # Strip file-container/lossy-codec noise lists (AVI, MKV, MP3, WMA, etc.)
        audio_tech = re.sub(
            r"\b(?:avi|mkv|mp2|mp3|mp4|m4a|wma|wav|aac|he-?aac|flac|ogg|opus|vorbis|aiff|alac|ape|pcm|lpcm|ac3|ac4|eac3|mpeg-?[12])\b",
            "",
            audio_tech_raw,
            flags=re.I,
        )
        audio_tech = re.sub(r"[,;/\s]+", " ", audio_tech).strip()
        if re.fullmatch(r"[\d.,\s]+", audio_tech):
            audio_tech = ""
        if audio_w is None and audio_tech_raw:
            _m_sp = re.search(r"(\d+(?:[.,]\d+)?)\s*вт\s*\+\s*(\d+(?:[.,]\d+)?)\s*вт", audio_tech_raw.lower())
            if _m_sp:
                audio_w = float(_m_sp.group(1).replace(",", ".")) + float(_m_sp.group(2).replace(",", "."))
        if audio_w is not None and audio_w < 4:
            audio_w = None
        has_sub = is_yes(gspec(r, "Сабвуфер", "Встроенный сабвуфер"))
        surround = is_yes(gspec(r, "Объемное звучание"))
        warranty = gspec(r, "Гарантия продавца", "Гарантия продавца / производителя")

        sc_panel, panel_grp = _score_panel(backlight, ext_tech, matrix, model_hint=title)
        is_premium_oled = panel_grp == "OLED" and sc_panel >= 100.0
        sc_res = _score_res_diag(res, diag)
        sc_hz = _score_hz(hz)
        sc_hdr = _score_hdr_brightness(has_hdr, hdr_tech, nits, dimming, contrast, panel_grp, premium_oled=is_premium_oled)
        sc_game, has_hdmi21 = _score_gaming(hdmi_ver, hdmi_cnt, hdmi_feats, hz, is_gaming_flag)
        sc_smart = _score_smart(os_name, is_smart, ram_gb, rom_gb, voice, wifi, cast)
        sc_audio = _score_audio(audio_w, has_sub, audio_tech, surround)
        sc_brand = _score_brand(brand, warranty)

        if not nits and panel_grp != "OLED":
            flags.append("missing_brightness")
            rec_aud("missing_brightness", title, price, "Яркость (Кд/м²) не указана в карточке DNS")
        if max_hz_note and (hz or 0) < 120:
            flags.append("dlg_boost_ignored")
            rec_aud("dlg_boost_ignored", title, price, f"Учтена нативная {hz or '—'} Гц, а не маркетинг {max_hz_note}")
        if not hdmi_ver:
            flags.append("missing_hdmi_ver")
            rec_aud("missing_hdmi_ver", title, price, "Версия HDMI не указана")

        gaming_ready = bool((hz or 0) >= 120 or has_hdmi21)
        rl = res.lower()
        res_short = (
            "8K" if ("8k" in rl or "7680" in rl)
            else ("4K" if ("4k" in rl or "3840" in rl or "2160" in rl or "ultra hd" in rl or "uhd" in rl)
            else ("FHD" if ("full" in rl or "fhd" in rl or "1920" in rl or "1080" in rl) else "HD"))
        )
        diag_val = int(round(diag)) if diag else 0

        if is_smart_mon:
            seg = "Смарт-мониторы"
            grp = "Смарт-монитор"
        elif panel_grp == "OLED":
            seg = "OLED кинотеатр"
            grp = "OLED"
        elif panel_grp == "Mini LED":
            seg = "Mini LED HDR"
            grp = "Mini LED"
        elif panel_grp == "QLED / QNED":
            seg = "QLED / QNED"
            grp = "QLED / QNED"
        elif diag_val >= 55:
            seg = "Большие LED (≥55\")"
            grp = "LED ≥55\""
        else:
            seg = "Компактные и базовые"
            grp = "LED ≤50\""

        tr = compute_trust(brand, rat, rev, flags, TRUSTED_TV_BRANDS)
        diag_str = f'{diag_val}"' if diag_val else "—"
        hdmi_short = "HDMI 2.1" if has_hdmi21 else (hdmi_ver[:8] if hdmi_ver else "—")
        smart_short = os_name[:16] if (is_smart and os_name and os_name.lower() != "нет") else "Без Smart"

        sp = [
            ["Матрица / подсветка", f"{backlight or '—'} / {ext_tech or 'нет'}"],
            ["Диагональ / разрешение", f"{diag_str} · {res or 'не указано'}"],
            ["Частота (нативная)", f"{hz} Гц" if hz else "не указано"],
            ["HDR / яркость", f"{hdr_tech or ('есть' if has_hdr else 'нет')} · {int(nits)} нит" if nits else (hdr_tech or ("есть" if has_hdr else "нет"))],
            ["HDMI / игры", f"{hdmi_ver or 'не указано'} ({hdmi_cnt or '—'} шт) · {hdmi_feats or '—'}"],
            ["Smart TV / ОС", f"{os_name or 'нет'}" + (f" ({ram_gb:g}/{int(rom_gb)} ГБ)" if (ram_gb and rom_gb) else "")],
            ["Аудио", f"{int(audio_w)} Вт" + (" + сабвуфер" if has_sub else "") + (f" · {audio_tech}" if audio_tech else "") if audio_w else "не указано"],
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
            "subcat": "Комплект" if is_bundle else ("Смарт-монитор" if is_smart_mon else "Телевизор"),
            "main": (not is_smart_mon) and (not is_bundle),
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
            "hl": f"{diag_str} {res_short} · {panel_grp} · {hz or '—'} Гц",
            "f1": panel_grp,
            "f2": brand,
            "f3": res_short,
            "b1": gaming_ready,
            "b2": has_hdmi21,
            "m1": diag_val,
            "m2": int(hz or 0),
            "c1": f"{panel_grp} · {diag_str} {res_short}",
            "c2": f"{hz or '—'} Гц · {hdmi_short}",
            "c3": smart_short,
            "c4": f"{int(audio_w)} Вт" if audio_w else "—",
            "sp": sp,
            "s": [sc_panel, sc_res, sc_hz, sc_hdr, sc_game, sc_smart, sc_audio, sc_brand],
            "_mkey": _dns_mkey(brand, r, title, f"{diag_val}|{res_short}|{panel_grp}|{hz or 0}"),
        }
        _attach_op(rec, r, price)
        records.append(rec)

    cfg = {
        "slug": "tvs",
        "title": "Телевизоры" if len({str(r.get("store") or "DNS-Shop.kz") for r in raw}) > 1 else "Телевизоры DNS",
        "icon": "tvs",
        "all_main_label": "Все телевизоры",
        "search_placeholder": "Поиск: OLED, Mini LED, QLED, 55\", 65\", 120 Гц, 144 Гц, HDMI 2.1, LG, TCL, Samsung...",
        "score_labels": [
            "Панель (OLED / Mini LED / QLED)",
            "Разрешение и диагональ",
            "Нативная частота (Гц)",
            "HDR, яркость и димминг",
            "Игры (HDMI 2.1 / VRR / ALLM)",
            "Smart OS и память",
            "Акустика (Вт / Atmos / саб)",
            "Бренд и гарантия",
        ],
        "presets": [
            {"id": "all", "label": "Все / Универсальный", "w": [24, 15, 13, 14, 10, 9, 8, 7]},
            {"id": "gaming", "label": "Игры (от 120 Гц)", "w": [20, 12, 22, 12, 22, 4, 4, 4],
             "constraints": {"min_m2": 120}, "constraint_note": "Только ТВ с реальной нативной частотой от 120 Гц (50/60 Гц панели исключены, даже с HDMI 2.1)"},
            {"id": "cinema", "label": "Кино (OLED / Mini LED / QLED)", "w": [28, 14, 10, 20, 6, 6, 10, 6],
             "constraints": {"f1_in": ["OLED", "Mini LED", "QLED / QNED"]}, "constraint_note": "Только OLED, Mini LED, QLED или QNED"},
            {"id": "big55", "label": "Большой экран (≥55\")", "w": [24, 18, 12, 14, 10, 8, 8, 6],
             "constraints": {"min_m1": 55}, "constraint_note": "Только диагональ от 55 дюймов"},
            {"id": "compact", "label": "Компактный (≤43\")", "w": [22, 16, 10, 12, 8, 14, 10, 8],
             "constraints": {"max_m1": 43}, "constraint_note": "Только диагональ до 43 дюймов"},
        ],
        "segments": [
            {"id": "OLED кинотеатр", "label": "OLED"},
            {"id": "Mini LED HDR", "label": "Mini LED"},
            {"id": "QLED / QNED", "label": "QLED / QNED"},
            {"id": "Большие LED (≥55\")", "label": "LED ≥55\""},
            {"id": "Компактные и базовые", "label": "LED ≤50\""},
        ],
        "budget_chips": [
            {"val": 120000, "label": "до 120k"},
            {"val": 200000, "label": "до 200k"},
            {"val": 350000, "label": "до 350k"},
            {"val": 600000, "label": "до 600k"},
            {"val": 1000000, "label": "до 1M"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс телевизора (0–100)"},
            {"id": "m1", "label": "Диагональ (дюймы)"},
            {"id": "m2", "label": "Частота (Гц)"},
            {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Панель",
        "f2_label": "Бренд",
        "f3_label": "Разрешение",
        "f3_options": [
            ["ALL", "Любое"],
            ["8K", "8K"],
            ["4K", "4K"],
            ["FHD", "FHD"],
            ["HD", "HD"],
        ],
        "b1_label": "120 Гц / HDMI 2.1",
        "b2_label": "HDMI 2.1",
        "grp_label": "Сегмент",
        "diamond_group": "OLED",
        "cols": ["Панель / Размер", "Частота / HDMI", "Smart TV", "Звук"],
        "color_map": {
            "OLED": "#7c3aed",
            "Mini LED": "#d97706",
            "QLED / QNED": "#2563eb",
            "LED ≥55\"": "#10b981",
            "LED ≤50\"": "#64748b",
            "Смарт-монитор": "#94a3b8",
        },
        "flag_text": {
            "smart_monitor_separated": "Смарт-монитор отделён от основного рейтинга телевизоров",
            "bundle_separated": "Комплект из двух телевизоров отделён от основного рейтинга",
            "missing_brightness": "Яркость экрана (Кд/м²) не указана в карточке DNS",
            "dlg_boost_ignored": "В расчёте использована нативная частота панели, без маркетингового Game Boost/DLG",
            "missing_hdmi_ver": "Версия портов HDMI не указана",
        },
        "audit_labels": {
            "out_of_stock_separated": "Нет в наличии / аналоги / без цены (исключено)",
            "smart_monitor_separated": "Смарт-мониторов вынесено отдельно",
            "bundle_separated": "Комплектов (2 ТВ) вынесено отдельно",
            "missing_brightness": "Без указанной яркости",
            "dlg_boost_ignored": "Отфильтрован маркетинговый Game Boost/DLG",
            "missing_hdmi_ver": "Без указанной версии HDMI",
            "duplicates_flagged": "Дублей версий помечено",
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
    save_category_outputs("tvs", cfg, records, audit)

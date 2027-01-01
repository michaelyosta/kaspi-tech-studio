from __future__ import annotations

from collections import Counter
import re
from typing import Any

import numpy as np

from .common import (
    apply_dedup_and_pareto,
    compute_trust,
    is_yes,
    load_extra_store_raws,
    parse_num,
    save_category_outputs,
    summarize_availability,
)

TV_BOX_TIER1 = {"apple", "xiaomi", "google", "samsung", "sony"}
TV_BOX_TIER2 = {"sber", "sberbox", "dexp", "rombica", "aceline", "harper", "lumax", "barton"}
TRUSTED_TV_BOX_BRANDS = TV_BOX_TIER1 | TV_BOX_TIER2

_PLATFORM_GROUPS = {
    "Google TV",
    "Android TV",
    "tvOS",
    "Другие Smart OS",
    "DVB-T2 ресивер",
    "Без ОС / базовый",
}

_SKIP_TEXT_KEY_RE = re.compile(
    r"цена|бонус|кредит|рассрочк|прайс|экономите|упаковк|вес|ширин|глубин|высот|"
    r"габарит|размеры|ссылк|uid|код производител|страна|материал|цвет",
    re.I,
)

_COLOR_WORDS_RE = re.compile(
    r"\b(?:черный|чёрный|черная|белый|белая|серый|серая|серебристый|синий|голубой|"
    r"красный|золотой|зеленый|зелёный|фиолетовый|оранжевый|бежевый|коричневый|black|white|silver|"
    r"grey|gray|blue|red|gold|green|purple|orange|beige|graphite)\b",
    re.I,
)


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


def _norm_key(k: str) -> str:
    return re.sub(r"\s+", " ", str(k or "").strip().lower().replace("ё", "е")).rstrip(":")


def _sv(r: dict[str, Any], *keys: str) -> str:
    """Exact-first lookup in specs_by_name with a conservative substring fallback."""
    by = {_norm_key(k): str(v).strip() for k, v in (r.get("specs_by_name") or {}).items() if str(v or "").strip()}
    for k in keys:
        kn = _norm_key(k)
        if kn in by:
            return by[kn]
    for k in keys:
        kn = _norm_key(k)
        for nk, nv in by.items():
            if kn and kn in nk:
                return nv
    return ""


def _feature_text(r: dict[str, Any], title: str) -> str:
    parts = [title, str(r.get("short_specs") or "")]
    for k, v in (r.get("specs_by_name") or {}).items():
        if _SKIP_TEXT_KEY_RE.search(str(k)):
            continue
        val = str(v or "").strip()
        if val:
            parts.append(f"{k}: {val}")
    return " | ".join(parts)


def _extract_resolution(r: dict[str, Any], text: str) -> int:
    strong = " ".join(
        filter(
            None,
            [
                _sv(r, "Поддержка HD", "Максимальное разрешение видеозаписи", "Максимальное разрешение", "Стандарты HDTV", "Разрешение"),
                str(r.get("short_specs") or ""),
                str(r.get("title") or ""),
            ],
        )
    ).lower()
    for hay in (strong, text.lower()):
        if re.search(r"\b8k\b|4320", hay):
            return 4320
        if re.search(r"(?<![0-9])4\s*[kkк]\b|\buhd\b|ultra\s*hd|3840\s*[xх×]\s*2160|2160p", hay):
            return 2160
        if re.search(r"1080[pi]|full\s*hd|\bfhd\b|1920\s*[xх×]\s*1080", hay):
            return 1080
    low = text.lower()
    if re.search(r"720p|\bhd\s*ready\b|1280\s*[xх×]\s*720", low):
        return 720
    if re.search(r"576[pi]|480[pi]", low):
        return 576
    return 0


def _extract_hdr(r: dict[str, Any], text: str) -> tuple[bool, bool, bool]:
    hv = _sv(r, "Поддержка HDR").strip().lower()
    low = text.lower()
    has_dv = "dolby vision" in low
    has_hdr10p = bool(re.search(r"hdr10\s*\+|hdr10\s*plus", low))
    if hv in ("нет", "no", "none"):
        return False, has_dv, has_hdr10p
    has_hdr = is_yes(hv) or has_dv or has_hdr10p or bool(re.search(r"\bhdr(?:10)?\b|\bhlg\b", low))
    return has_hdr, has_dv, has_hdr10p


def _score_video(height: int, has_hdr: bool, has_dv: bool, has_hdr10p: bool) -> float:
    if height >= 4320:
        sc = 92.0
    elif height >= 2160:
        sc = 82.0
    elif height >= 1080:
        sc = 46.0
    elif height >= 720:
        sc = 30.0
    else:
        sc = 36.0
    if has_hdr:
        sc += 5.0
    if has_dv:
        sc += 7.0
    if has_hdr10p:
        sc += 4.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _extract_soc(r: dict[str, Any], text: str) -> tuple[str, str]:
    soc = _sv(r, "Название процессора / чипсета", "Процессор", "Чипсет").strip()
    if not soc:
        m = re.search(
            r"\b(apple\s+a\d+\w*|amlogic\s+s\d+\w*|s9\d\d[a-z0-9]*|allwinner\s+h\d+\w*|"
            r"rockchip\s+rk\d+\w*|mstar(?:\s+[a-z0-9]+)?|gx\d+\w*|sunplus\s+\d+|"
            r"(?:arm\s+)?cortex[\s-]*a\d+\+?)\b",
            text,
            re.I,
        )
        if m:
            soc = m.group(1).strip()
    gpu = _sv(r, "Графический процессор").strip()
    if not gpu:
        mg = re.search(r"\b(mali[\s-]?g?\d+\w*(?:\s*mp\d+)?|powervr\s*\w+|adreno\s*\d+\w*)\b", text, re.I)
        if mg:
            gpu = mg.group(1).strip()
    return soc, gpu


def _score_soc(soc_raw: str, gpu_raw: str) -> float:
    s = (soc_raw or "").lower()
    sc: float
    if not s:
        sc = 38.0
    elif "apple" in s:
        m = re.search(r"a(\d+)", s)
        gen = int(m.group(1)) if m else 0
        sc = 99.0 if gen >= 18 else (95.0 if gen >= 15 else 88.0)
    elif "s928" in s:
        sc = 96.0
    elif "s922" in s:
        sc = 92.0
    elif "s905x5" in s:
        sc = 92.0
    elif "s905x4" in s:
        sc = 88.0
    elif "s905x3" in s:
        sc = 84.0
    elif "s905y4" in s or "s905x2" in s:
        sc = 80.0
    elif "s905y2" in s:
        sc = 76.0
    elif "s905w" in s:
        sc = 66.0
    elif "s905" in s:
        sc = 72.0
    elif "s805" in s:
        sc = 50.0
    elif "rk3588" in s:
        sc = 96.0
    elif "rk356" in s:
        sc = 88.0
    elif "rk3528" in s:
        sc = 78.0
    elif "rk3328" in s:
        sc = 68.0
    elif "rk3318" in s:
        sc = 60.0
    elif "rk3229" in s:
        sc = 50.0
    elif "rk3036" in s:
        sc = 28.0
    elif "h618" in s:
        sc = 73.0
    elif "h616" in s:
        sc = 68.0
    elif "h313" in s:
        sc = 58.0
    elif "h6" in s:
        sc = 62.0
    elif "h5" in s:
        sc = 52.0
    elif "h3" in s:
        sc = 42.0
    elif "a76" in s or "a78" in s:
        sc = 82.0
    elif "a72" in s:
        sc = 78.0
    elif "a55" in s:
        sc = 64.0
    elif "a53" in s:
        sc = 52.0
    elif "a35" in s:
        sc = 46.0
    elif "a9" in s:
        sc = 30.0
    elif "a7" in s:
        sc = 20.0
    elif "gx670" in s:
        sc = 42.0
    elif "gx3235" in s:
        sc = 38.0
    elif "mstar" in s:
        sc = 38.0
    elif "sunplus" in s:
        sc = 34.0
    else:
        sc = 40.0
    if gpu_raw and sc > 0:
        sc += 2.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _extract_memory(r: dict[str, Any], text: str) -> tuple[float | None, float | None]:
    ram: float | None = None
    raw_ram = _sv(r, "Объем оперативной памяти", "Оперативная память, ГБ")
    if raw_ram:
        v = parse_num(raw_ram)
        if v is not None and 0 < v <= 64:
            ram = float(v)
    if ram is None:
        m = re.search(r"(?:оперативн\w*\s+памят\w*|озу)\s*[:=]?\s*(\d+(?:[.,]\d+)?)\s*(?:гб|gb)", text, re.I)
        if m:
            ram = float(m.group(1).replace(",", "."))
    if ram is None:
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:гб|gb)\s+озу", text, re.I)
        if m:
            ram = float(m.group(1).replace(",", "."))
    if ram is not None and not (0 < ram <= 64):
        ram = None

    st: float | None = None
    raw_st = _sv(r, "Встроенная память, ГБ", "Встроенная память", "Встроенный накопитель", "Флеш память")
    if raw_st:
        v = parse_num(raw_st)
        if v is not None and 0 <= v <= 2048:
            st = float(v)
    if st is None:
        m = re.search(
            r"(?:встроенн\w*\s+память|накопител\w*|флеш[\s-]*память|storage)\s*[:=]?\s*(\d+(?:[.,]\d+)?)\s*(?:гб|gb)",
            text,
            re.I,
        )
        if m:
            st = float(m.group(1).replace(",", "."))
    if st is None:
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:гб|gb)\s*(?:флеш|emmc|встроенн)", text, re.I)
        if m:
            st = float(m.group(1).replace(",", "."))
    if st is not None and not (0 <= st <= 2048):
        st = None
    return ram, st


def _score_memory(ram_gb: float | None, storage_gb: float | None) -> float:
    if ram_gb is None:
        ram_sc = 40.0
    elif ram_gb >= 6:
        ram_sc = 96.0
    elif ram_gb >= 4:
        ram_sc = 90.0
    elif ram_gb >= 3:
        ram_sc = 82.0
    elif ram_gb >= 2:
        ram_sc = 70.0
    elif ram_gb >= 1.5:
        ram_sc = 58.0
    elif ram_gb >= 1:
        ram_sc = 50.0
    elif ram_gb >= 0.5:
        ram_sc = 32.0
    else:
        ram_sc = 15.0
    st = storage_gb
    if st is None:
        st_sc = 38.0
    elif st >= 128:
        st_sc = 90.0
    elif st >= 64:
        st_sc = 80.0
    elif st >= 32:
        st_sc = 68.0
    elif st >= 16:
        st_sc = 54.0
    elif st >= 8:
        st_sc = 42.0
    elif st > 0:
        st_sc = 30.0
    else:
        st_sc = 20.0
    return round(float(np.clip(0.62 * ram_sc + 0.38 * st_sc, 15.0, 100.0)), 1)


def _extract_connectivity(r: dict[str, Any], text: str) -> tuple[bool, int, bool, bool, float, bool]:
    low = text.lower()
    wifi_adapter = "требуется адаптер" in low
    wifi_ctx = " ".join(
        filter(
            None,
            [
                _sv(r, "Wi-Fi", "Модуль Wi-Fi"),
                _sv(r, "Поддержка Wi-Fi"),
                _sv(r, "Беспроводная связь"),
                _sv(r, "Интерфейсы", "Интерфейс"),
            ],
        )
    ).lower()
    wifi_builtin = False
    if not wifi_adapter:
        if (
            "встроен" in wifi_ctx
            or is_yes(_sv(r, "Поддержка Wi-Fi"))
            or bool(re.search(r"\bwi-?fi\b", wifi_ctx))
        ):
            wifi_builtin = True
    wifi_std = 0
    if re.search(r"802\.11be|\bwi-?fi\s*7\b|\bwifi\s*7\b", low):
        wifi_std = 7
    elif re.search(r"802\.11ax|\bwi-?fi\s*6\b|\bwifi\s*6\b", low):
        wifi_std = 6
    elif re.search(r"802\.11ac|\bwi-?fi\s*5\b|\bwifi\s*5\b|\(ac\)", low):
        wifi_std = 5
    elif re.search(r"802\.11n|\bwi-?fi\s*4\b", low):
        wifi_std = 4
    elif re.search(r"802\.11g", low):
        wifi_std = 3

    bt_raw = _sv(r, "Bluetooth").strip().lower()
    bt_ver = 0.0
    bm = re.search(r"bluetooth[^\d]{0,14}(\d)[.,](\d)", low)
    if bm:
        bt_ver = float(f"{bm.group(1)}.{bm.group(2)}")
    bt_present = bt_ver > 0 or is_yes(bt_raw)
    if not bt_present and re.search(r"\bbluetooth\b|блютуз", low) and bt_raw not in ("нет", "no"):
        bt_present = True
    if bt_raw in ("нет", "no") and bt_ver == 0 and not re.search(r"bluetooth\s*[:\-]?\s*(?:есть|да|v?\d)", low):
        bt_present = False

    eth_ctx = " ".join(
        filter(
            None,
            [
                _sv(r, "Порт Ethernet"),
                _sv(r, "Подключение к интернету"),
                _sv(r, "Разъемы", "Разъёмы"),
                _sv(r, "Входные разьемы", "Входные разъёмы"),
                _sv(r, "Интерфейсы"),
                _sv(r, "Дополнительно"),
                _sv(r, "Особенности"),
            ],
        )
    ).lower()
    ethernet = is_yes(_sv(r, "Порт Ethernet")) or bool(re.search(r"\b(?:ethernet|rj-?45|lan\b)", eth_ctx))
    return wifi_builtin, wifi_std, wifi_adapter, bt_present, bt_ver, ethernet


def _score_connectivity(
    wifi_builtin: bool,
    wifi_std: int,
    wifi_adapter: bool,
    bt_present: bool,
    bt_ver: float,
    ethernet: bool,
) -> float:
    if wifi_builtin:
        sc = 30.0
        if wifi_std >= 7:
            sc += 24.0
        elif wifi_std == 6:
            sc += 20.0
        elif wifi_std == 5:
            sc += 14.0
        elif wifi_std == 4:
            sc += 8.0
        elif wifi_std == 3:
            sc += 3.0
    else:
        sc = 10.0 if wifi_adapter else 5.0
    if bt_ver >= 5.0:
        sc += 18.0
    elif bt_ver >= 4.0:
        sc += 10.0
    elif bt_present:
        sc += 7.0
    if ethernet:
        sc += 14.0
    return round(float(np.clip(sc, 10.0, 100.0)), 1)


def _extract_platform(r: dict[str, Any], text: str, is_dvb: bool) -> tuple[str, str]:
    """Return (platform_group, os_label)."""
    os_raw = _sv(r, "Операционная система").strip()
    os_l = os_raw.lower()
    if os_l in ("нет", "no", "none", "не указано", "отсутствует"):
        os_raw = ""
        os_l = ""
    low = text.lower()
    if is_dvb and not os_l:
        return "DVB-T2 ресивер", "DVB-T2"
    if os_l:
        if "tvos" in os_l or "apple" in os_l:
            return "tvOS", os_raw
        if "google tv" in os_l:
            return "Google TV", os_raw
        if "android tv" in os_l:
            return "Android TV", os_raw
        if "android" in os_l:
            return "Android TV", os_raw
        if any(k in os_l for k in ("staros", "sber", "yaos", "салют", "vidaa")):
            return "Другие Smart OS", os_raw
        if "linux" in os_l:
            return "Без ОС / базовый", os_raw
        return "Другие Smart OS", os_raw
    if "google tv" in low or "google tv os" in low:
        return "Google TV", "Google TV"
    if "android tv" in low:
        return "Android TV", "Android TV"
    if "tvos" in low or "apple tv" in low:
        return "tvOS", "tvOS"
    if "staros" in low or re.search(r"\bsber\b", low):
        return "Другие Smart OS", "StarOS"
    if "linux" in low:
        return "Без ОС / базовый", "Linux"
    # "Поддержка Android 5.0 и iOS 8" on casting dongles is sender compatibility, NOT box OS.
    m = re.search(r"\bandroid\s*(?:tv\s*)?(1[0-4]|[5-9])(?:\.\d+)?\b", low)
    if m and not re.search(r"поддержк\w*\s+android", low):
        return "Android TV", f"Android {m.group(1)}"
    return "Без ОС / базовый", ""


def _score_platform(platform_group: str, text_lower: str, is_dvb: bool) -> float:
    voice_like = bool(re.search(r"голосов\w*\s+управлен|google assistant|siri|alexa|voice control", text_lower))
    cast_like = bool(re.search(r"chromecast|airplay|dlna|miracast|трансл", text_lower))
    if platform_group == "tvOS":
        sc = 96.0
        if voice_like:
            sc += 3.0
        if cast_like:
            sc += 1.0
    elif platform_group == "Google TV":
        sc = 92.0
        if voice_like:
            sc += 3.0
        if cast_like:
            sc += 3.0
    elif platform_group == "Android TV":
        sc = 84.0
        if voice_like:
            sc += 4.0
        if cast_like:
            sc += 2.0
            if re.search(r"google play", text_lower):
                sc += 2.0
    elif platform_group == "Другие Smart OS":
        sc = 64.0
        if voice_like:
            sc += 5.0
        if cast_like:
            sc += 4.0
    elif platform_group == "DVB-T2 ресивер":
        sc = 28.0
        if "iptv" in text_lower or "ip-плейлист" in text_lower:
            sc += 8.0
        if "timeshift" in text_lower:
            sc += 4.0
        if "онлайн" in text_lower or "meecast" in text_lower or "kinо" in text_lower:
            sc += 4.0
        sc = min(sc, 50.0) if is_dvb else sc
    else:
        sc = 34.0
        if cast_like:
            sc += 8.0
        if voice_like:
            sc += 4.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _score_codecs(codec_blob: str, has_codec_info: bool) -> float:
    low = codec_blob.lower()
    if not has_codec_info:
        return 40.0
    sc = 30.0
    if re.search(r"h\.?265|hevc", low):
        sc += 20.0
    if re.search(r"\bav1\b", low):
        sc += 15.0
    if re.search(r"vp9|vp10", low):
        sc += 8.0
    if re.search(r"h\.?264|\bavc\b", low):
        sc += 8.0
    if re.search(r"divx|xvid|mpeg-?2|mpeg-?4", low):
        sc += 4.0
    containers = {c for c in ("mkv", "mp4", "avi", "mov", "ts", "m2ts", "vob", "wmv", "flv", "webm", "3gp") if re.search(rf"\b{c}\b", low)}
    if len(containers) >= 5:
        sc += 8.0
    elif len(containers) >= 3:
        sc += 5.0
    elif containers:
        sc += 2.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _extract_hdmi_usb_sd(r: dict[str, Any], text: str) -> tuple[str, bool, int, bool]:
    low = text.lower()
    hm = re.search(r"hdmi\s*(?:версии\s*)?(\d\.\d)", low)
    hdmi_ver = hm.group(1) if hm else ""
    has_hdmi = "hdmi" in low
    usb_raw = _sv(r, "Общее количество USB")
    usb_cnt = 0
    if usb_raw:
        v = parse_num(usb_raw)
        if v is not None:
            usb_cnt = int(round(v))
    if usb_cnt == 0:
        usb_ctx = " ".join(
            filter(
                None,
                [
                    _sv(r, "Общее количество USB"),
                    _sv(r, "Цифровые разъемы"),
                    _sv(r, "Разъемы"),
                    _sv(r, "Входные разьемы", "Входные разъёмы"),
                    _sv(r, "Интерфейсы"),
                    _sv(r, "Аудио- / видеовыходы"),
                    _sv(r, "Дополнительно"),
                    _sv(r, "Особенности"),
                    str(r.get("short_specs") or ""),
                    str(r.get("title") or ""),
                ],
            )
        ).lower()
        cnts = [int(x) for x in re.findall(r"(\d+)\s*[xх×]\s*usb", usb_ctx)]
        cnts += [int(x) for x in re.findall(r"usb(?:\s+\d(?:\.\d)?)?(?:\s+type-?a)?\s*[xх×]\s*(\d+)", usb_ctx)]
        if cnts:
            usb_cnt = max(cnts)
        else:
            usb_clean = re.sub(r"micro[\s-]*usb", " ", usb_ctx)
            usb_cnt = 1 if re.search(r"\busb\b", usb_clean) else 0
    sd_raw = " ".join(
        filter(
            None,
            [
                _sv(r, "Устройство чтения карт памяти"),
                _sv(r, "Поддержка карт"),
                _sv(r, "Разъемы"),
                _sv(r, "Дополнительно"),
                str(r.get("short_specs") or ""),
            ],
        )
    ).lower()
    sd_card = is_yes(_sv(r, "Устройство чтения карт памяти")) or is_yes(_sv(r, "Поддержка карт")) or bool(
        re.search(r"кард-?ридер|tf\s*card|карт[уы]\s+памяти|поддержка\s+карт", sd_raw)
    )
    return hdmi_ver, has_hdmi, usb_cnt, sd_card


def _extract_audio_control(r: dict[str, Any], text: str) -> tuple[str, bool, bool, bool, bool, bool]:
    audio_ctx = " ".join(
        filter(
            None,
            [
                _sv(r, "Аудио форматы"),
                _sv(r, "Формат аудиофайлов", "Форматы аудиофайлов", "Аудио файлы/кодеки"),
                _sv(r, "Поддержка Dolby Digital"),
                _sv(r, "Аудио- / видеовыходы"),
                _sv(r, "Разъемы"),
                _sv(r, "Дополнительно"),
                _sv(r, "Особенности"),
                text,
            ],
        )
    ).lower()
    voice = is_yes(_sv(r, "Голосовое управление")) or bool(
        re.search(r"голосов\w*\s+управлен|google assistant|siri|alexa|voice control", text.lower())
    )
    remote_raw = _sv(r, "Пульт ДУ", "Пульт ДУ в комплекте").strip().lower()
    remote = is_yes(remote_raw) or bool(re.search(r"пульт\s+ду", text.lower()))
    if remote_raw in ("нет", "no") and "пульт ду" not in _sv(r, "Комплектация").lower():
        remote = False
    timeshift = is_yes(_sv(r, "Функция TimeShift")) or "timeshift" in text.lower()
    pvr = is_yes(_sv(r, "Запись на внешний носитель")) or bool(re.search(r"\b(?:pvr|запись\s+передач|функция\s+записи)\b", text.lower()))
    iptv = is_yes(_sv(r, "Поддержка IPTV")) or "iptv" in text.lower() or "ip-плейлист" in text.lower()
    return audio_ctx, voice, remote, timeshift, pvr, iptv


def _score_ports_audio(
    hdmi_ver: str,
    has_hdmi: bool,
    usb_cnt: int,
    sd_card: bool,
    hdmi21: bool,
    audio_ctx: str,
    voice: bool,
    remote: bool,
    timeshift: bool,
    pvr: bool,
    iptv: bool,
) -> float:
    if hdmi_ver == "2.1" or hdmi21:
        sc = 28.0
    elif hdmi_ver == "2.0":
        sc = 21.0
    elif hdmi_ver in ("1.4", "1.3"):
        sc = 14.0
    elif has_hdmi:
        sc = 16.0
    else:
        sc = 5.0
    if usb_cnt >= 2:
        sc += 12.0
    elif usb_cnt == 1:
        sc += 6.0
    if sd_card:
        sc += 4.0
    if "dolby atmos" in audio_ctx:
        sc += 12.0
    if "dts" in audio_ctx:
        sc += 8.0
    if "dolby" in audio_ctx or "ac3" in audio_ctx:
        sc += 5.0
    if "flac" in audio_ctx:
        sc += 4.0
    if re.search(r"spdif|s/pdif|оптическ", audio_ctx):
        sc += 5.0
    if re.search(r"\brca\b|mini-?jack|3[.,]5", audio_ctx):
        sc += 3.0
    if voice:
        sc += 8.0
    if remote:
        sc += 5.0
    if timeshift:
        sc += 4.0
    if pvr:
        sc += 4.0
    if iptv:
        sc += 3.0
    return round(float(np.clip(sc, 15.0, 100.0)), 1)


def _parse_warranty_months(r: dict[str, Any]) -> int:
    for key in ("Гарантия продавца", "Гарантия продавца / производителя", "Срок гарантии (мес.)", "Гарантия"):
        raw = _sv(r, key)
        if not raw:
            continue
        v = parse_num(raw)
        if v and v > 0:
            return int(round(v * 12)) if ("год" in raw.lower() or "лет" in raw.lower()) else int(round(v))
    return 0


def _score_brand(brand: str, warranty_months: int) -> float:
    bl = brand.strip().lower().replace("ё", "е")
    if bl in ("apple",):
        sc = 98.0
    elif bl in ("xiaomi", "google", "samsung", "sony"):
        sc = 88.0
    elif bl in ("sber", "sberbox"):
        sc = 70.0
    elif bl in TV_BOX_TIER2:
        sc = 54.0
    elif not bl or bl == "без бренда":
        sc = 36.0
    else:
        sc = 46.0
    if warranty_months >= 24:
        sc += 5.0
    elif warranty_months >= 18:
        sc += 3.0
    elif warranty_months >= 12:
        sc += 1.0
    return round(float(np.clip(sc, 25.0, 100.0)), 1)


def _tv_box_mkey(brand: str, r: dict[str, Any], title: str, extra: str) -> str | None:
    """Store-scoped model key based on the explicit model name, never on category prefix words."""
    b = re.sub(r"[^a-zа-яё0-9]", "", brand.lower())
    if not b or brand.lower() == "без бренда":
        return None
    model = _sv(r, "Модель") or title
    m = _COLOR_WORDS_RE.sub(" ", model.lower())
    m = re.sub(r"[^a-zа-яё0-9]+", "-", m).strip("-")
    return f"{b}|{m}|{extra}" if m else None


def analyze_tv_boxes() -> None:
    raw = load_extra_store_raws("tv_boxes")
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
        text = _feature_text(r, title)
        low = text.lower()

        subcat = str(r.get("subcat") or "").strip()
        raw_type = _sv(r, "Тип").lower()
        is_dvb = (
            subcat == "Цифровая приставка"
            or "цифрового тв" in raw_type
            or "приставка для цифрового тв" in title.lower()
            or bool(re.search(r"dvb-[ct]\b|dvb-t2", low))
        )
        if is_dvb:
            subcat = "Цифровая приставка"

        height = _extract_resolution(r, text)
        has_hdr, has_dv, has_hdr10p = _extract_hdr(r, text)
        soc_raw, gpu_raw = _extract_soc(r, text)
        ram_gb, storage_gb = _extract_memory(r, text)
        wifi_builtin, wifi_std, wifi_adapter, bt_present, bt_ver, ethernet = _extract_connectivity(r, text)
        platform_group, os_name = _extract_platform(r, text, is_dvb)
        if platform_group not in _PLATFORM_GROUPS:
            platform_group = "Без ОС / базовый"
        is_smart = platform_group in {"Google TV", "Android TV", "tvOS", "Другие Smart OS"}
        hdmi_ver, has_hdmi, usb_cnt, sd_card = _extract_hdmi_usb_sd(r, text)
        audio_ctx, voice, remote, timeshift, pvr, iptv = _extract_audio_control(r, text)
        has_hdmi21 = hdmi_ver == "2.1" or bool(re.search(r"hdmi\s*2\.1", low))

        codec_blob = " ".join(
            filter(
                None,
                [
                    _sv(r, "Видеокодеки", "Формат сжатия видео", "Кодеки", "Видеоформаты", "Формат видеофайлов", "Форматы файлов", "Видео файлы", "Поддерживаемые форматы"),
                    low,
                ],
            )
        )
        has_codec_info = bool(re.search(r"h\.?26[45]|hevc|av1|vp9|divx|mpeg|xvid|\bavc\b", codec_blob.lower()))
        warranty_months = _parse_warranty_months(r)

        sc_video = _score_video(height, has_hdr, has_dv, has_hdr10p)
        sc_soc = _score_soc(soc_raw, gpu_raw)
        sc_mem = _score_memory(ram_gb, storage_gb)
        sc_net = _score_connectivity(wifi_builtin, wifi_std, wifi_adapter, bt_present, bt_ver, ethernet)
        sc_platform = _score_platform(platform_group, low, is_dvb)
        sc_codecs = _score_codecs(codec_blob, has_codec_info)
        sc_ports = _score_ports_audio(
            hdmi_ver, has_hdmi, usb_cnt, sd_card, has_hdmi21,
            audio_ctx, voice, remote, timeshift, pvr, iptv,
        )
        sc_brand = _score_brand(brand, warranty_months)

        if height == 0:
            flags.append("missing_res")
            rec_aud("missing_res", title, price, "Разрешение видео не указано")
        if not soc_raw:
            flags.append("missing_soc")
            rec_aud("missing_soc", title, price, "Чипсет / процессор не указан")
        if ram_gb is None:
            flags.append("missing_ram")
            rec_aud("missing_ram", title, price, "Объём оперативной памяти не указан")
        if storage_gb is None and not is_dvb:
            flags.append("missing_storage")
            rec_aud("missing_storage", title, price, "Встроенная память не указана")
        if not os_name and not is_dvb:
            flags.append("missing_os")
            rec_aud("missing_os", title, price, "Операционная система не указана")
        if wifi_builtin and wifi_std == 0:
            flags.append("missing_wifi_std")
            rec_aud("missing_wifi_std", title, price, "Стандарт Wi-Fi не указан")
        if not has_codec_info:
            flags.append("missing_codecs")
            rec_aud("missing_codecs", title, price, "Поддерживаемые видеокодеки не указаны")
        if not has_hdmi:
            flags.append("missing_hdmi")
            rec_aud("missing_hdmi", title, price, "HDMI-выход не указан")
        if wifi_adapter and not wifi_builtin:
            flags.append("wifi_adapter_only")
            rec_aud("wifi_adapter_only", title, price, "Wi-Fi только через внешний адаптер")

        if is_dvb:
            seg = "DVB-T2 ресиверы"
            grp = "DVB-T2 ресиверы"
        elif height >= 2160 and is_smart:
            seg = "4K Smart-приставки"
            grp = "4K Smart-приставки"
        elif height >= 2160:
            seg = "4K медиаплееры"
            grp = "4K медиаплееры"
        elif is_smart:
            seg = "Full HD Smart-приставки"
            grp = "Full HD Smart-приставки"
        else:
            seg = "Full HD медиаплееры"
            grp = "Full HD медиаплееры"

        res_label = (
            "4K" if height >= 2160
            else ("1080p" if height >= 1080 else ("720p" if height >= 720 else ("576p" if height > 0 else "HD")))
        )
        platform_short = platform_group
        tr = compute_trust(brand, rat, rev, flags, TRUSTED_TV_BOX_BRANDS)

        ram_str = f"{ram_gb:g}" if ram_gb is not None else "—"
        st_str = f"{storage_gb:g}" if storage_gb is not None else "—"
        mem_str = f"{ram_str} / {st_str} ГБ" if (ram_gb is not None or storage_gb is not None) else "не указано"
        soc_disp = f"{soc_raw}" + (f" · {gpu_raw}" if gpu_raw else "") if soc_raw else "не указано"
        hdr_str = "Dolby Vision" if has_dv else ("HDR10+" if has_hdr10p else ("HDR" if has_hdr else ""))
        res_sp = f"{res_label} {height}p" if height else "не указано"
        if hdr_str:
            res_sp += f" · {hdr_str}"
        if wifi_builtin:
            wifi_disp = f"Wi-Fi {wifi_std}" if wifi_std else "Wi-Fi (стандарт не указан)"
        else:
            wifi_disp = "Wi-Fi через адаптер" if wifi_adapter else "без Wi-Fi"
        bt_disp = f"BT {bt_ver:g}" if bt_ver else ("BT" if bt_present else "без BT")
        net_sp = f"{wifi_disp} · {bt_disp}" + (" · Ethernet" if ethernet else "")
        port_sp = f"HDMI {hdmi_ver}" if hdmi_ver else ("HDMI" if has_hdmi else "HDMI не указан")
        if usb_cnt:
            port_sp += f" · USB×{usb_cnt}"
        if sd_card:
            port_sp += " · кард-ридер"
        if voice:
            port_sp += " · голос"
        if remote:
            port_sp += " · пульт"
        if timeshift:
            port_sp += " · TimeShift"
        codec_bits: list[str] = []
        cb_low = codec_blob.lower()
        if re.search(r"h\.?265|hevc", cb_low):
            codec_bits.append("HEVC")
        if re.search(r"\bav1\b", cb_low):
            codec_bits.append("AV1")
        if re.search(r"h\.?264|\bavc\b", cb_low):
            codec_bits.append("H.264")
        if re.search(r"vp9|vp10", cb_low):
            codec_bits.append("VP9")
        codec_sp = ", ".join(codec_bits) if codec_bits else "не указано"
        plat_sp = f"{platform_group}" + (f" ({os_name})" if os_name and os_name not in (platform_group, "DVB-T2") else "")
        brand_sp = f"{brand} · гарантия {warranty_months} мес." if warranty_months else f"{brand} · гарантия не указана"

        sp = [
            ["Платформа / ОС", plat_sp],
            ["Разрешение / HDR", res_sp],
            ["Чипсет / GPU", soc_disp],
            ["ОЗУ / накопитель", mem_str],
            ["Сеть / Bluetooth", net_sp],
            ["Порты / управление", port_sp],
            ["Кодеки", codec_sp],
            ["Бренд / гарантия", brand_sp],
        ]
        if avail:
            sp.append(["Наличие (DNS)", avail])

        ram_val = round(float(ram_gb), 2) if ram_gb is not None else 0
        st_val = round(float(storage_gb), 2) if storage_gb is not None else 0
        rec: dict[str, Any] = {
            "id": str(r["id"]),
            "n": title,
            "b": brand,
            "u": str(r.get("url") or ""),
            "p": price,
            "st": store,
            "avail": avail,
            "subcat": "Цифровая приставка" if is_dvb else "Медиаплеер",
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
            "hl": f"{res_label} · {platform_short} · {ram_str}/{st_str} ГБ",
            "f1": platform_group,
            "f2": brand,
            "f3": "4K" if height >= 2160 else ("1080p" if height >= 1080 else ("720p" if height >= 720 else "HD")),
            "b1": height >= 2160,
            "b2": is_smart,
            "m1": ram_val,
            "m2": st_val,
            "c1": f"{platform_short} · {res_label}",
            "c2": f"{soc_disp.split(' · ')[0] if soc_raw else '—'} · {ram_str}/{st_str} ГБ",
            "c3": net_sp,
            "c4": port_sp,
            "sp": sp,
            "s": [sc_video, sc_soc, sc_mem, sc_net, sc_platform, sc_codecs, sc_ports, sc_brand],
            "_mkey": _tv_box_mkey(brand, r, title, f"{(ram_gb or 0):g}|{(storage_gb or 0):g}|{height}|{platform_group}"),
        }
        _attach_op(rec, r, price)
        records.append(rec)

    cfg = {
        "slug": "tv_boxes",
        "title": "Приставки для ТВ",
        "icon": "tv_boxes",
        "all_main_label": "Все приставки",
        "search_placeholder": "Поиск: Xiaomi, Apple TV, Google TV, Android TV, 4K, DVB-T2, HD, Netflix, YouTube...",
        "score_labels": [
            "Разрешение и HDR",
            "Чипсет и производительность",
            "ОЗУ и встроенная память",
            "Wi-Fi, Bluetooth и Ethernet",
            "Smart-платформа и экосистема",
            "Кодеки и форматы видео",
            "Порты, звук и управление",
            "Бренд, поддержка и гарантия",
        ],
        "presets": [
            {"id": "all", "label": "Все / Универсальный", "w": [20, 18, 14, 12, 16, 8, 6, 6]},
            {"id": "4k", "label": "4K и HDR", "w": [28, 16, 10, 10, 16, 8, 6, 6],
             "constraints": {"b1": True}, "constraint_note": "Только модели с выходом 4K UHD (2160p и выше)"},
            {"id": "smart", "label": "Smart-приставки", "w": [18, 16, 14, 10, 24, 8, 4, 6],
             "constraints": {"b2": True}, "constraint_note": "Только модели с Smart-платформой (Google TV, Android TV, tvOS и др.)"},
            {"id": "dvb", "label": "Цифровое ТВ (DVB-T2)", "w": [14, 10, 8, 12, 10, 14, 24, 8],
             "constraints": {"f1": "DVB-T2 ресивер"}, "constraint_note": "Только приставки цифрового телевидения DVB-T/T2/C"},
            {"id": "ram2", "label": "2+ ГБ ОЗУ", "w": [18, 16, 26, 10, 12, 6, 6, 6],
             "constraints": {"min_m1": 2}, "constraint_note": "Только модели с 2 ГБ оперативной памяти и больше"},
        ],
        "segments": [
            {"id": "4K Smart-приставки", "label": "4K Smart"},
            {"id": "Full HD Smart-приставки", "label": "Full HD Smart"},
            {"id": "4K медиаплееры", "label": "4K медиаплееры"},
            {"id": "Full HD медиаплееры", "label": "Full HD медиаплееры"},
            {"id": "DVB-T2 ресиверы", "label": "DVB-T2 ресиверы"},
        ],
        "budget_chips": [
            {"val": 10000, "label": "до 10k"},
            {"val": 20000, "label": "до 20k"},
            {"val": 35000, "label": "до 35k"},
            {"val": 60000, "label": "до 60k"},
            {"val": 150000, "label": "до 150k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс приставки (0–100)"},
            {"id": "m1", "label": "ОЗУ (ГБ)"},
            {"id": "m2", "label": "Накопитель (ГБ)"},
            {"id": "tr", "label": "Индекс доверия"},
        ],
        "f1_label": "Платформа",
        "f2_label": "Бренд",
        "f3_label": "Разрешение",
        "f3_options": [
            ["ALL", "Любое"],
            ["4K", "4K"],
            ["1080p", "1080p"],
            ["720p", "720p"],
            ["HD", "HD / нет данных"],
        ],
        "b1_label": "4K UHD",
        "b2_label": "Smart-платформа",
        "grp_label": "Сегмент",
        "diamond_group": "4K Smart-приставки",
        "cols": ["Платформа / Разрешение", "Чипсет / Память", "Сеть / Bluetooth", "Порты / Управление"],
        "color_map": {
            "4K Smart-приставки": "#7c3aed",
            "Full HD Smart-приставки": "#2563eb",
            "4K медиаплееры": "#d97706",
            "Full HD медиаплееры": "#64748b",
            "DVB-T2 ресиверы": "#10b981",
        },
        "flag_text": {
            "missing_res": "Разрешение видео не указано в карточке товара",
            "missing_soc": "Чипсет / процессор не указан",
            "missing_ram": "Объём оперативной памяти не указан",
            "missing_storage": "Встроенная память не указана",
            "missing_os": "Операционная система не указана",
            "missing_wifi_std": "Стандарт Wi-Fi не указан (оценка по базовому уровню)",
            "missing_codecs": "Поддерживаемые видеокодеки не указаны",
            "missing_hdmi": "HDMI-выход не указан",
            "wifi_adapter_only": "Wi-Fi работает только через внешний адаптер",
        },
        "audit_labels": {
            "out_of_stock_separated": "Нет в наличии / аналоги / без цены (исключено)",
            "missing_res": "Без указанного разрешения",
            "missing_soc": "Без указанного чипсета",
            "missing_ram": "Без указанного объёма ОЗУ",
            "missing_storage": "Без указанной встроенной памяти",
            "missing_os": "Без указанной операционной системы",
            "missing_wifi_std": "Без указанного стандарта Wi-Fi",
            "missing_codecs": "Без указанных видеокодеков",
            "missing_hdmi": "Без указанного HDMI",
            "wifi_adapter_only": "Wi-Fi только через адаптер",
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
    save_category_outputs("tv_boxes", cfg, records, audit)

#!/usr/bin/env python3
"""Offline read-only importer from DNS-Shop.kz SQLite dump to data/dns_*_raw.jsonl.

Strictly opens store.sqlite in read-only URI mode (?mode=ro). Never imports or runs
any network/scraper code.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sqlite3
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

DEFAULT_SQLITE_PATH = Path(
    "/home/misa/Документы/Проект по умолчанию/dns-shop-parser/data/store.sqlite"
)
DEFAULT_OUT_DIR = Path("data")
STORE_NAME = "DNS-Shop.kz"
DNS_BASE_URL = "https://www.dns-shop.kz"

# All 26 categories mapped to exact is_leaf=1 catalog URL slugs and deterministic subcat labels.
# Tuples: (leaf_url_slug, subcat_label, optional_required_url_id)
CATEGORY_SPECS: dict[str, list[tuple[str, str, str | None]]] = {
    # Existing 17
    "monitors": [("monitory", "", None)],
    "cpus": [("processory", "", None)],
    "gpus": [("videokarty", "", None)],
    "motherboards": [("materinskie-platy", "", None)],
    "ram": [
        ("operativnaa-pamat-dimm", "DIMM", None),
        ("operativnaa-pamat-so-dimm", "SO-DIMM", None),
    ],
    "ssds": [
        ("ssd-m2-nakopiteli", "M.2", None),
        ("ssd-nakopiteli", "SATA", None),
    ],
    "hdds": [
        ("zestkie-diski-35", '3.5"', None),
        ("zestkie-diski-25", '2.5"', None),
        ("servernye-hdd", "Серверный", None),
    ],
    "psu": [("bloki-pitania", "", None)],
    "coolers": [
        ("kulery-dla-processorov", "Воздушный", None),
        ("sistemy-zidkostnogo-ohlazdenia", "СЖО", None),
    ],
    "cases": [("korpusa", "", None)],
    "mice": [("mysi", "", None)],
    "keyboards": [("klaviatury", "", None)],
    "headphones": [("nausniki-i-garnitury", "", "17a9ef1716404e77")],
    "controllers": [
        ("kontrollery-i-gejmpady", "Геймпад", None),
        ("igrovye-ruli-i-rulevye-bazy", "Руль", None),
    ],
    "smartphones": [("smartfony", "", None)],
    "tablets": [("plansety", "", None)],
    "meat_grinders": [("masorubki", "", None)],
    # New 8
    "laptops": [("noutbuki", "", None)],
    "tvs": [("televizory", "", None)],
    "fridges": [("holodilniki", "", None)],
    "washers": [("stiralnye-masiny", "", None)],
    "vacuums": [("vertikalnye-pylesosy", "", None)],
    "robot_vacuums": [("roboty-pylesosy", "", None)],
    "coffee": [
        ("kofemasiny-avtomaticeskie", "Автоматическая", None),
        ("kofevarki-rozkovye", "Рожковая", None),
        ("kofevarki-kapelnye", "Капельная", None),
        ("kofemasiny-kapsulnye", "Капсульная", None),
    ],
    "kettles": [("elektrocajniki", "", None)],
    "tv_boxes": [
        ("mediapleery", "Медиаплеер", None),
        ("pristavki-dla-cifrovogo-tv", "Цифровая приставка", None),
    ],
}

# Longest multi-word brands checked before single-word extraction.
MULTI_WORD_BRANDS: tuple[tuple[str, str], ...] = (
    ("making oasis everywhere", "making Oasis everywhere"),
    ("zigmund & shtain", "Zigmund & Shtain"),
    ("bang & olufsen", "Bang & Olufsen"),
    ("bowers & wilkins", "Bowers & Wilkins"),
    ("harman kardon", "Harman Kardon"),
    ("audio-technica", "Audio-Technica"),
    ("turtle beach", "Turtle Beach"),
    ("ardor gaming", "ARDOR GAMING"),
    ("attack shark", "Attack Shark"),
    ("black shark", "Black Shark"),
    ("dark project", "Dark Project"),
    ("дарк проджект", "Dark Project"),
    ("red square", "Red Square"),
    ("red solution", "RED SOLUTION"),
    ("fractal design", "Fractal Design"),
    ("cooler master", "Cooler Master"),
    ("arctic cooling", "ARCTIC"),
    ("western digital", "WD"),
    ("super flower", "Super Flower"),
    ("team group", "Team Group"),
    ("lian li", "Lian Li"),
    ("be quiet!", "be quiet!"),
    ("be quiet", "be quiet!"),
    ("silicon power", "Silicon Power"),
    ("in win", "In Win"),
    ("silver stone", "SilverStone"),
    ("key pro", "KeyPro"),
    ("royal kludge", "Royal Kludge"),
    ("feker", "FEKER"),
    ("de'longhi", "De'Longhi"),
    ("de longhi", "De'Longhi"),
    ("bork", "BORK"),
    ("g.skill", "G.Skill"),
    ("red line", "Red Line"),
    ("blackview", "Blackview"),
    ("varmilo", "Varmilo"),
    ("canyon", "Canyon"),
    ("polaroid", "Polaroid"),
    ("oursson", "Oursson"),
    ("starwind", "Starwind"),
    ("centek", "Centek"),
    ("hotpoint-ariston", "Hotpoint-Ariston"),
    ("hotpoint ariston", "Hotpoint-Ariston"),
    ("gorenje", "Gorenje"),
    ("weissgauff", "Weissgauff"),
    ("electrolux", "Electrolux"),
    ("kitchenaid", "KitchenAid"),
    ("russell hobbs", "Russell Hobbs"),
    ("morphy richards", "Morphy Richards"),
    ("delonghi", "De'Longhi"),
)

BRAND_ALIASES: dict[str, str] = {
    "2е": "2E",
    "2e": "2E",
    "редмонд": "REDMOND",
    "redmond": "REDMOND",
    "бирюса": "Бирюса",
    "дарк": "Dark Project",
    "оклик": "Оклик",
    "аксион": "Аксион",
    "яндекс": "Яндекс",
    "hp": "HP",
    "lg": "LG",
    "wd": "WD",
    "kz": "KZ",
    "bq": "BQ",
    "xg": "XG",
    "tcl": "TCL",
    "jbl": "JBL",
    "jvc": "JVC",
    "msi": "MSI",
    "asus": "ASUS",
    "asrock": "ASRock",
    "gigabyte": "GIGABYTE",
    "adata": "ADATA",
    "deepcool": "DEEPCOOL",
    "id-cooling": "ID-COOLING",
    "steelseries": "SteelSeries",
    "honor": "HONOR",
    "huawei": "Huawei",
    "dexp": "DEXP",
    "aceline": "Aceline",
    "finepower": "FinePower",
    "ardor": "ARDOR GAMING",
    "arctic": "ARCTIC",
    "inno3d": "INNO3D",
    "kfa2": "KFA2",
    "pny": "PNY",
    "xfx": "XFX",
    "zotac": "ZOTAC",
    "nzxt": "NZXT",
    "amd": "AMD",
    "intel": "Intel",
    "nvidia": "NVIDIA",
    "1stplayer": "1STPLAYER",
    "1more": "1MORE",
    "8bitdo": "8BitDo",
    "a4tech": "A4Tech",
    "g.skill": "G.Skill",
    "hyperx": "HyperX",
    "delonghi": "De'Longhi",
    "de'longhi": "De'Longhi",
    "rondell-мбт": "Rondell",
    "кт-6656": "Kitfort",
    "ud858": "AGI",
    "krups": "Krups",
    "braun": "Braun",
    "bosch": "Bosch",
    "siemens": "Siemens",
    "miele": "Miele",
    "smeg": "SMEG",
    "bork": "BORK",
    "dyson": "Dyson",
    "dreame": "Dreame",
    "roborock": "Roborock",
    "ecovacs": "ECOVACS",
    "irobot": "iRobot",
    "tefal": "Tefal",
    "moulinex": "Moulinex",
    "polaris": "POLARIS",
    "scarlett": "Scarlett",
    "vitek": "Vitek",
    "kitfort": "Kitfort",
    "philips": "Philips",
    "samsung": "Samsung",
    "xiaomi": "Xiaomi",
    "redmi": "Redmi",
    "poco": "POCO",
    "apple": "Apple",
    "realme": "realme",
    "oneplus": "OnePlus",
    "infinix": "Infinix",
    "tecno": "TECNO",
    "oppo": "OPPO",
    "vivo": "vivo",
    "chuwi": "Chuwi",
    "maibenben": "Maibenben",
    "machenike": "Machenike",
    "thunderobot": "Thunderobot",
    "mechrev": "Mechrevo",
    "mechrevo": "Mechrevo",
    "hisense": "Hisense",
    "haier": "Haier",
    "indesit": "Indesit",
    "beko": "Beko",
    "atlant": "ATLANT",
    "атлант": "ATLANT",
    "candy": "Candy",
    "midea": "Midea",
    "hyundai": "Hyundai",
    "toshiba": "Toshiba",
    "hitachi": "Hitachi",
    "panasonic": "Panasonic",
    "sharp": "Sharp",
    "sony": "Sony",
    "sennheiser": "Sennheiser",
    "logitech": "Logitech",
    "razer": "Razer",
    "corsair": "Corsair",
    "kingston": "Kingston",
    "crucial": "Crucial",
    "patriot": "Patriot",
    "apacer": "Apacer",
    "netac": "Netac",
    "kioxia": "Kioxia",
    "seagate": "Seagate",
    "transcend": "Transcend",
    "sandisk": "SanDisk",
    "lexar": "Lexar",
    "cougar": "Cougar",
    "seasonic": "Seasonic",
    "chieftec": "Chieftec",
    "montech": "Montech",
    "phanteks": "Phanteks",
    "thermalright": "Thermalright",
    "noctua": "Noctua",
    "thermaltake": "Thermaltake",
    "lamzu": "LAMZU",
    "wlmouse": "WLMOUSE",
    "mchose": "MCHOSE",
    "ajazz": "AJAZZ",
    "keychron": "Keychron",
    "glorious": "Glorious",
    "moondrop": "Moondrop",
    "fiio": "FiiO",
    "edifier": "Edifier",
    "marshall": "Marshall",
    "creative": "Creative",
    "palit": "Palit",
    "sapphire": "Sapphire",
    "powercolor": "PowerColor",
    "gainward": "Gainward",
    "colorful": "Colorful",
    "acer": "Acer",
    "lenovo": "Lenovo",
    "dell": "Dell",
    "benq": "BenQ",
    "aoc": "AOC",
    "viewsonic": "ViewSonic",
    "iiyama": "iiyama",
    "titan": "Titan Army",
    "trouver": "Trouver",
    "garlyn": "Garlyn",
    "tuvio": "Tuvio",
    "sber": "Sber",
    "сбер": "Sber",
    "hartens": "Hartens",
    "hi": "Hi",
    "vixter": "Vixter",
    "hiper": "HIPER",
    "crown": "Crown",
    "gembird": "Gembird",
    "defender": "Defender",
    "sven": "SVEN",
    "rapoo": "Rapoo",
    "bloody": "A4Tech",
    "trust": "Trust",
    "redragon": "Redragon",
    "marvo": "Marvo",
    "oklick": "Оклик",
    "ritmix": "Ritmix",
    "canyon": "Canyon",
    "baseus": "Baseus",
    "ugreen": "UGREEN",
    "anker": "Anker",
    "soundcore": "Soundcore",
    "jabra": "Jabra",
    "shure": "Shure",
    "akg": "AKG",
    "beyerdynamic": "beyerdynamic",
    "focal": "Focal",
    "plantronics": "Poly",
    "poly": "Poly",
}

BAD_BRAND_TOKENS = {
    "", "с", "для", "от", "на", "в", "и", "без", "не", "из", "по",
    "монитор", "видеокарта", "процессор", "материнская", "плата",
    "оперативная", "память", "накопитель", "жесткий", "диск", "серверный",
    "блок", "питания", "кулер", "система", "жидкостного", "охлаждения",
    "корпус", "мышь", "клавиатура", "наушники", "гарнитура", "геймпад",
    "контроллер", "игровой", "игровая", "игровые", "руль", "смартфон",
    "планшет", "мясорубка", "электрическая", "ноутбук", "телевизор",
    "холодильник", "морозильник", "морозильником", "стиральная", "машина",
    "пылесос", "вертикальный", "робот-пылесос", "робот", "кофемашина",
    "приставка", "тв-приставка", "медиаприставка", "медиаплеер",
    "кофеварка", "автоматическая", "рожковая", "капельная", "капсульная",
    "электрочайник", "электрический", "чайник", "проводной", "проводная",
    "беспроводной", "беспроводная", "механическая", "оптическая", "ddr4",
    "ddr5", "sata", "nvme", "hdd", "ssd", "udimm", "so-dimm", "sodimm",
    "dimm", "usb", "bluetooth", "gaming", "wireless", "wired", "mini",
    "pro", "ultra", "max", "black", "white", "silver", "gray", "grey",
    "черный", "белый", "серый", "серебристый",
}

NAME_PREFIX_RE = re.compile(
    r"^(?:"
    r"\d+(?:[.,]\d+)?\s*(?:\"|''|дюйм\w*|см|гб|тб|мб|gb|tb|mb|л)(?:\s*\([^)]{1,20}\))?\s+|"
    r"2\.5\"\s+|3\.5\"\s+|"
    r"(?:sata|nvme|m\.2|ddr[345]|udimm|so-dimm|sodimm|dimm|pci-?e)\s+|"
    r"(?:монитор|видеокарта|процессор|материнская\s+плата|оперативная\s+память|"
    r"накопитель|жесткий\s+диск|серверный\s+hdd|серверный\s+жесткий\s+диск|"
    r"блок\s+питания|кулер\s+для\s+процессора|система\s+жидкостного\s+охлаждения|"
    r"корпус|мышь|клавиатура|наушники|гарнитура|геймпад|контроллер|"
    r"игровой\s+руль|рулевая\s+база|руль|смартфон|планшет|"
    r"мясорубка\s+электрическая|мясорубка|ноутбук|телевизор|"
    r"приставка\s+для\s+цифрового\s+тв|приставка\s+телевизионная|тв-приставка|"
    r"медиаприставка|медиаплеер|приставка|"
    r"холодильник\s+с\s+морозильником|холодильник|стиральная\s+машина|"
    r"вертикальный\s+пылесос|пылесос\s+вертикальный|пылесос|робот-пылесос|"
    r"кофемашина\s+автоматическая|кофемашина\s+капсульная|кофемашина|"
    r"кофеварка\s+рожковая|кофеварка\s+капельная|кофеварка|"
    r"электрический\s+чайник|электрочайник|чайник|"
    r"проводная|проводной|беспроводная|беспроводной|игровая|игровой|"
    r"механическая|оптическая|лазерная|встраиваемая|узкая|портативная|"
    r"внутриканальные|полноразмерные|накладные|tws|bluetooth|"
    r"моющий|ручной|компактный|инверторный|мини|с)\s+"
    r")+",
    re.IGNORECASE,
)

# Short single-letter or numeric-prefix valid brands explicitly allowed.
KNOWN_SHORT_BRANDS = {"hi", "lg", "hp", "wd", "kz", "2e", "bq", "xg", "g9"}


def _clean_text(v: Any) -> str:
    if v is None:
        return ""
    s = html.unescape(str(v)).replace("\ufeff", "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()


def _parse_json_dict(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def _flatten_specs(ch_groups_raw: Any, p_specs_raw: Any) -> tuple[dict[str, str], dict[str, str]]:
    """Return (p_specs_dict, flat_specs_by_name) without dropping any non-empty key."""
    p_specs_obj = _parse_json_dict(p_specs_raw)
    p_specs: dict[str, str] = {}
    for k, v in p_specs_obj.items():
        ck = _clean_text(k)
        cv = _clean_text(v)
        if ck and cv:
            p_specs[ck] = cv

    flat: dict[str, str] = {}
    groups_obj = _parse_json_dict(ch_groups_raw)
    for group_val in groups_obj.values():
        if not isinstance(group_val, dict):
            continue
        for k, v in group_val.items():
            ck = _clean_text(k)
            if not ck:
                continue
            cv = _clean_text(v)
            if not cv:
                continue
            # Never overwrite an existing non-empty value with empty; keep first non-empty.
            if not flat.get(ck):
                flat[ck] = cv

    # Merge p.specs keys if missing or empty in flattened characteristics.groups.
    for ck, cv in p_specs.items():
        if not flat.get(ck):
            flat[ck] = cv

    return p_specs, flat


def _brand_from_candidate(text: str) -> str:
    s = _clean_text(text).strip("\"'«»()[]")
    if not s:
        return ""
    s_low = s.lower()

    # Handle Cyrillic homoglyph in "2Е"
    if s_low.startswith("2е ") or s_low == "2е":
        return "2E"

    for prefix, canonical in MULTI_WORD_BRANDS:
        if s_low == prefix or s_low.startswith(prefix + " ") or s_low.startswith(prefix + "-"):
            return canonical

    # Extract first token preserving &, !, ., -, '
    m = re.match(r"([A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9.\-'!&]*)", s)
    if not m:
        return ""
    tok = m.group(1).strip(".,;:'\"-")
    tok_low = tok.lower()
    if tok_low in BAD_BRAND_TOKENS:
        return ""
    if tok_low in BRAND_ALIASES:
        return BRAND_ALIASES[tok_low]
    # Handle hyphenated tokens like "Rondell-МБТ" -> "Rondell" or "КТ-6656" -> "Kitfort"
    if "-" in tok:
        head = tok.split("-", 1)[0]
        head_low = head.lower()
        if head_low in ("кт", "kt") and re.match(r"^(?:кт|kt)-\d{3,5}$", tok_low):
            return "Kitfort"
        if head_low in BRAND_ALIASES:
            return BRAND_ALIASES[head_low]
        if len(head) >= 3 and head.isalpha() and re.search(r"[A-Za-zА-Яа-яЁё]", tok.split("-", 1)[1]):
            tok = head
            tok_low = head_low
    if len(tok) <= 1:
        return ""
    if len(tok) == 2 and tok_low not in KNOWN_SHORT_BRANDS and not tok.isupper():
        return ""
    # Reject pure digits or model codes like "X300" / "GT710" unless known brand
    if tok.isdigit():
        return ""
    if tok_low in BAD_BRAND_TOKENS:
        return ""
    # Canonicalize casing for single ALL-CAPS Cyrillic words like РЕДМОНД already aliased
    return tok


def extract_brand(specs_by_name: dict[str, str], name: str) -> str:
    """Extract canonical brand from explicit characteristics, Модель, or stripped title."""
    for key in ("Производитель", "Бренд"):
        val = specs_by_name.get(key)
        if val:
            b = _brand_from_candidate(val)
            if b:
                return b

    model_val = specs_by_name.get("Модель") or ""
    if model_val:
        b = _brand_from_candidate(model_val)
        if b:
            return b

    stripped = NAME_PREFIX_RE.sub("", _clean_text(name)).strip()
    if stripped:
        b = _brand_from_candidate(stripped)
        if b:
            return b

    return "Без бренда"


def _normalize_url(raw_url: Any) -> str:
    u = _clean_text(raw_url)
    if not u:
        return ""
    if u.startswith("/"):
        u = f"{DNS_BASE_URL}{u}"
    if u.startswith(("http://", "https://")):
        return u
    return ""


def _build_monitor_compat_fields(specs_by_name: dict[str, str], short_specs: str) -> dict[str, str]:
    """Populate legacy *_raw keys on monitors for smooth compatibility with analyze_monitors.py."""
    return {
        "diagonal_raw": specs_by_name.get("Диагональ экрана (дюйм)") or specs_by_name.get("Диагональ", ""),
        "resolution_raw": specs_by_name.get("Максимальное разрешение") or specs_by_name.get("Разрешение экрана", ""),
        "aspect_ratio_raw": specs_by_name.get("Соотношение сторон", ""),
        "matrix_type_raw": specs_by_name.get("Тип матрицы", ""),
        "refresh_rate_raw": (
            specs_by_name.get("Максимальная частота обновления экрана")
            or specs_by_name.get("Частота при максимальном разрешении")
            or specs_by_name.get("Частота обновления экрана", "")
        ),
        "brightness_raw": specs_by_name.get("Яркость", ""),
        "contrast_raw": specs_by_name.get("Контрастность", ""),
        "response_time_raw": (
            specs_by_name.get("Время отклика пикселя (GtG)")
            or specs_by_name.get("Время отклика пикселя (MPRT)")
            or specs_by_name.get("Время отклика пикселя", "")
        ),
        "inputs_raw": specs_by_name.get("Видеоразъемы", ""),
        "interfaces_raw": specs_by_name.get("Тип, версия и количество видеоразъемов", ""),
        "curved_raw": specs_by_name.get("Изогнутый экран", ""),
        "sync_tech_raw": specs_by_name.get("Технология динамического обновления экрана", ""),
        "height_adj_raw": specs_by_name.get("Регулировка по высоте", ""),
        "pivot_90_raw": specs_by_name.get("Поворот на 90° (портретный режим)", ""),
        "wall_mount_raw": specs_by_name.get("Размер VESA", ""),
        "portable_raw": specs_by_name.get("Портативный монитор", ""),
        "additionally_raw": _clean_text(short_specs),
    }


def _atomic_write_text(dest: Path, content: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, dest)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _open_readonly_sqlite(sqlite_path: Path) -> sqlite3.Connection:
    resolved = sqlite_path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"SQLite database not found: {resolved}")
    uri = f"file:{quote(str(resolved), safe='/')}?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    # Extra read-only safeguard at SQLite engine level.
    con.execute("PRAGMA query_only = ON")
    return con


def _resolve_leaf_urls(con: sqlite3.Connection) -> dict[tuple[str, str | None], list[str]]:
    leaf_rows = con.execute("SELECT url FROM categories WHERE is_leaf = 1").fetchall()
    by_key: dict[str, list[str]] = {}
    for r in leaf_rows:
        u = str(r["url"])
        seg = u.rstrip("/").split("/")[-1]
        by_key.setdefault(seg, []).append(u)

    resolved: dict[tuple[str, str | None], list[str]] = {}
    for spec_list in CATEGORY_SPECS.values():
        for leaf_slug, _subcat, req_id in spec_list:
            candidates = by_key.get(leaf_slug, [])
            if req_id:
                candidates = [u for u in candidates if f"/{req_id}/" in u]
            if not candidates:
                raise RuntimeError(
                    f"No is_leaf=1 category URL matched slug={leaf_slug!r} req_id={req_id!r}"
                )
            resolved[(leaf_slug, req_id)] = sorted(candidates)
    return resolved


def import_all(sqlite_path: Path, out_dir: Path) -> dict[str, Any]:
    con = _open_readonly_sqlite(sqlite_path)
    try:
        resolved_urls = _resolve_leaf_urls(con)
        summary_categories: dict[str, Any] = {}
        total_rows_written = 0
        unique_codes_global: set[str] = set()
        bogus_brands_check: Counter[str] = Counter()

        for slug, spec_list in CATEGORY_SPECS.items():
            url_to_meta: dict[str, tuple[int, str]] = {}
            all_urls: list[str] = []
            for prio, (leaf_slug, subcat, req_id) in enumerate(spec_list):
                for u in resolved_urls[(leaf_slug, req_id)]:
                    url_to_meta[u] = (prio, subcat)
                    all_urls.append(u)

            placeholders = ",".join("?" for _ in all_urls)
            rows = con.execute(
                f"""
                SELECT p.code, p.guid, p.name, p.url, p.price, p.old_price,
                       p.honest_price_text, p.availability, p.rating, p.reviews_count,
                       p.reviews_text, p.short_specs, p.specs, p.image, p.parsed_at,
                       ch.groups AS ch_groups, ch.fetched_at AS ch_fetched_at,
                       pc.category_url AS matched_category_url
                FROM product_categories pc
                JOIN categories c ON c.url = pc.category_url
                JOIN products p ON p.code = pc.code
                LEFT JOIN characteristics ch ON ch.code = p.code
                WHERE c.is_leaf = 1
                  AND pc.category_url IN ({placeholders})
                  AND p.price > 0
                  AND p.availability IN ('now', 'later')
                ORDER BY p.code ASC, pc.category_url ASC
                """,
                all_urls,
            ).fetchall()

            # Deduplicate deterministically by p.code using leaf order priority.
            best_rows: dict[str, tuple[int, str, sqlite3.Row]] = {}
            for row in rows:
                code = str(row["code"]).strip()
                if not code:
                    continue
                murl = str(row["matched_category_url"])
                prio, subcat = url_to_meta[murl]
                prev = best_rows.get(code)
                if prev is None or prio < prev[0]:
                    best_rows[code] = (prio, subcat, row)

            out_lines: list[str] = []
            now_cnt = 0
            later_cnt = 0
            disc_cnt = 0
            chars_cnt = 0
            subcat_counts: Counter[str] = Counter()
            ts_min = ""
            ts_max = ""

            for code in sorted(best_rows.keys(), key=lambda c: (int(c) if c.isdigit() else 0, c)):
                _prio, subcat, row = best_rows[code]
                price = int(row["price"])
                raw_old = row["old_price"]
                old_price = int(raw_old) if raw_old is not None and int(raw_old) > price else None
                availability = str(row["availability"]).strip()
                avail_label = "В наличии" if availability == "now" else "Под заказ"
                raw_name = str(row["name"] or "")
                title = _clean_text(raw_name)
                url = _normalize_url(row["url"])
                if not url:
                    raise RuntimeError(f"Invalid product URL for {slug} code={code}: {row['url']!r}")
                p_specs, specs_by_name = _flatten_specs(row["ch_groups"], row["specs"])
                has_chars = bool(row["ch_groups"] and _parse_json_dict(row["ch_groups"]))
                if has_chars:
                    chars_cnt += 1
                brand = extract_brand(specs_by_name, title)
                if brand == "Без бренда" or len(brand) <= 1:
                    bogus_brands_check[f"{slug}:{brand}:{specs_by_name.get('Модель') or title[:30]}"] += 1

                rating = round(float(row["rating"]), 2) if row["rating"] is not None else 0.0
                reviews = int(row["reviews_count"] or 0)
                parsed_at = _clean_text(row["parsed_at"])
                ch_fetched_at = _clean_text(row["ch_fetched_at"])

                if availability == "now":
                    now_cnt += 1
                else:
                    later_cnt += 1
                if old_price is not None:
                    disc_cnt += 1
                if subcat:
                    subcat_counts[subcat] += 1
                if parsed_at:
                    if not ts_min or parsed_at < ts_min:
                        ts_min = parsed_at
                    if not ts_max or parsed_at > ts_max:
                        ts_max = parsed_at

                rec: dict[str, Any] = {
                    "id": f"dns_{code}",
                    "code": code,
                    "dns_code": code,
                    "guid": _clean_text(row["guid"]),
                    "store": STORE_NAME,
                    "_ok": True,
                    "in_stock": True,
                    "title": title,
                    "raw_name": raw_name,
                    "brand": brand,
                    "url": url,
                    "image": _clean_text(row["image"]),
                    "price": price,
                    "sale_price": price,
                    "old_price": old_price,
                    "honest_price_text": _clean_text(row["honest_price_text"]),
                    "rating": rating,
                    "reviews": reviews,
                    "reviews_count": reviews,
                    "availability": availability,
                    "avail": avail_label,
                    "short_specs": _clean_text(row["short_specs"]),
                    "subcat": subcat,
                    "category_url": str(row["matched_category_url"]),
                    "scraped_at": parsed_at,
                    "price_updated_at": parsed_at,
                    "chars_fetched_at": ch_fetched_at,
                    "specs": p_specs,
                    "specs_by_name": specs_by_name,
                }
                if slug == "monitors":
                    rec.update(_build_monitor_compat_fields(specs_by_name, str(row["short_specs"] or "")))

                out_lines.append(json.dumps(rec, ensure_ascii=False))
                unique_codes_global.add(code)

            dest = out_dir / f"dns_{slug}_raw.jsonl"
            _atomic_write_text(dest, "\n".join(out_lines) + ("\n" if out_lines else ""))
            total_rows_written += len(out_lines)

            summary_categories[slug] = {
                "file": str(dest),
                "total": len(out_lines),
                "now": now_cnt,
                "later": later_cnt,
                "discounted": disc_cnt,
                "chars_present": chars_cnt,
                "subcats": dict(sorted(subcat_counts.items())),
                "scraped_at_min": ts_min,
                "scraped_at_max": ts_max,
                "leaf_urls": all_urls,
            }

        summary = {
            "source_sqlite": str(sqlite_path.resolve()),
            "generated_at": datetime.now(tz=timezone.utc).isoformat(),
            "store": STORE_NAME,
            "category_count": len(summary_categories),
            "total_rows": total_rows_written,
            "unique_product_codes": len(unique_codes_global),
            "unresolved_brands": dict(bogus_brands_check.most_common(50)),
            "categories": summary_categories,
        }
        _atomic_write_text(
            out_dir / "dns_sqlite_summary.json",
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        )
        return summary
    finally:
        con.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Export 26 DNS-Shop.kz categories from read-only SQLite.")
    parser.add_argument("--sqlite", type=Path, default=DEFAULT_SQLITE_PATH)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args()

    summary = import_all(args.sqlite, args.out_dir)
    print(
        f"[dns_sqlite_import] Exported {summary['category_count']} categories, "
        f"{summary['total_rows']} rows ({summary['unique_product_codes']} unique codes)"
    )
    for slug, info in summary["categories"].items():
        sc = f" subcats={info['subcats']}" if info["subcats"] else ""
        print(
            f"  {slug:14s}: total={info['total']:4d} now={info['now']:4d} "
            f"later={info['later']:4d} disc={info['discounted']:4d} "
            f"chars={info['chars_present']:4d}{sc}"
        )
    if summary["unresolved_brands"]:
        print(f"  Unresolved brands ({len(summary['unresolved_brands'])}):", list(summary["unresolved_brands"].items())[:10])


if __name__ == "__main__":
    main()

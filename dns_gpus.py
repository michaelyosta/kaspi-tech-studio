#!/usr/bin/env python3
"""
DNS-Shop.kz GPU catalog importer & normalizer.

Reads raw DNS-Shop Kazakhstan GPU catalog JSON (either a consolidated JSON file
or browser step dump files), saves a clean copy to `data/dns_gpus_catalog.json`,
and emits normalized records into `data/dns_gpus_raw.jsonl` compatible with
`analyzers/gpus.py` (with `store="DNS-Shop.kz"`).
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from typing import Any

DATA_DIR = Path("data")
DNS_CATALOG_PATH = DATA_DIR / "dns_gpus_catalog.json"
DNS_RAW_PATH = DATA_DIR / "dns_gpus_raw.jsonl"

CANONICAL_GPU_BRANDS: dict[str, str] = {
    "gigabyte": "GIGABYTE",
    "msi": "MSI",
    "asus": "ASUS",
    "palit": "Palit",
    "sapphire": "Sapphire",
    "inno3d": "INNO3D",
    "asrock": "ASRock",
    "kfa2": "KFA2",
    "zotac": "ZOTAC",
    "gainward": "Gainward",
    "maxsun": "MAXSUN",
    "xfx": "XFX",
    "pny": "PNY",
    "dexp": "DEXP",
    "afox": "AFOX",
    "powercolor": "PowerColor",
    "nvidia": "NVIDIA",
    "amd": "AMD",
    "intel": "Intel",
    "colorful": "Colorful",
    "galax": "GALAX",
    "acer": "Acer",
    "sparkle": "Sparkle",
    "biostar": "Biostar",
    "leadtek": "Leadtek",
}

FANS_3_RE = re.compile(
    r"(?:\b(?:3x|x3|3fan|triple|trio|infinity\s*3|python\s*iii|gamingpro|gamerock|gaming\s*trio|"
    r"rog\s*(?:strix|astral|matrix)|tuf\s*gaming|aorus|suprim|vanguard|taichi|red\s*devil|"
    r"merc|hellhound|quicksilver|magnetic\s*air|solid\s*(?:core|oc)?|amp\s*extreme|prime|aero|"
    r"pure(?:\s*gaming|\s*oc)?|vulcan|ichill|vision|proart|noctua|hof|ice\s*dragon|mlg\s*edition|toxic)\b|"
    r"nitro\+|gv-[nr]\w*wf3|\bwf3\w*|gigabyte.+gaming\b|kfa2.+\bsg\b|gainward.+phoenix\b|"
    r"sapphire.+(?:9070|7900|7800|6900|6800).+pulse\b|rtx\s*5060.*(?:low\s*profile|\blp\b))",
    re.I,
)
FANS_2_RE = re.compile(
    r"(?:\b(?:2x|2fan|dual|twin|infinity\s*2|ventus\s*2x|shadow\s*2x|windforce\s*(?:max|2x|oc)?|"
    r"pulse|fighter|ghost|swift|challenger|steel\s*legend|eagle|inspire\s*2x|gaming\s*x|white\s*oc|transformer)\b|"
    r"gv-[nr]\w*wf2|\bwf2\w*|dfxpb|msi.+gaming(?:\s*oc)?\b|asrock.+phantom\s*gaming|rtx\s*3050.*\blp\b)",
    re.I,
)
FANS_1_RE = re.compile(
    r"(?:\b(?:stormx|single|solo|aero\s*itx|challenger\s*itx|1fan|mini|low\s*profile|lp|a2000|pro\s*b60|ai\s*pro\s*r9700|max-q)\b|"
    r"asus.+phoenix\b|sapphire.+rx\s*6400.+pulse\b)",
    re.I,
)
PASSIVE_RE = re.compile(r"\b(silent|passive|пассивн|sl)\b", re.I)
LIQUID_RE = re.compile(r"\b(liquid|waterforce|suprim\s*liquid|aio|lc|frostbite|водян|жидкостн)\b", re.I)
WATERBLOCK_RE = re.compile(r"\b(wb|waterblock|hydro\s*copper|ekwb|frostbite)\b", re.I)
DNS_CHIP_RE = re.compile(
    r"((?:GeForce\s+)?(?:RTX|GTX|GT)\s*\d{3,4}(?:\s*(?:Ti|SUPER|D(?:\s*v2)?))?|"
    r"(?:AMD\s+)?Radeon\s+(?:RX\s*|AI\s+PRO\s+R)?\d{3,4}(?:\s*(?:XTX|XT|GRE))?|"
    r"Intel\s+Arc\s+(?:Pro\s+)?[AB]\d{2,3}|RTX\s+(?:PRO\s+|A)\d{4}(?:\s*Blackwell)?)",
    re.I,
)


def parse_dns_prices(price_text: str, installment_text: str = "") -> tuple[int, int | None, int | None, str]:
    """
    Parse DNS price strings cleanly.
    Handles discount strings like '539 990 ₸634 690' by taking the first KZT amount
    as the current price and capturing any second amount as old_price.
    """
    p_clean = str(price_text or "").replace("\xa0", " ").strip()
    m_first = re.search(r"(\d[\d ]*)\s*₸", p_clean)
    if m_first:
        price = int(m_first.group(1).replace(" ", ""))
        rest = p_clean[m_first.end():]
    else:
        nums = re.findall(r"\d[\d ]*", p_clean)
        price = int(nums[0].replace(" ", "")) if nums else 0
        rest = ""

    old_price: int | None = None
    if rest:
        m_old = re.search(r"(\d[\d ]{3,})", rest)
        if m_old:
            cand = int(m_old.group(1).replace(" ", ""))
            if cand > price:
                old_price = cand

    inst_clean = str(installment_text or "").replace("\xa0", " ").strip()
    inst_price: int | None = None
    inst_note = ""
    m_inst = re.search(r"(\d[\d ]*)\s*₸", inst_clean)
    if m_inst:
        inst_price = int(m_inst.group(1).replace(" ", ""))
    elif inst_clean:
        inst_note = inst_clean

    return price, old_price, inst_price, inst_note


def parse_dns_rating(rating_text: str, data_rating: Any = None) -> tuple[float, int]:
    rt = str(rating_text or "").replace("\xa0", " ").strip()
    if not rt or "нет отзывов" in rt.lower() or "рейтинг бренда" in rt.lower():
        return 0.0, 0

    rating = 0.0
    if data_rating is not None:
        try:
            rating = float(str(data_rating).replace(",", "."))
        except ValueError:
            rating = 0.0
    if rating <= 0:
        m_rat = re.match(r"(\d+(?:[.,]\d+)?)", rt)
        if m_rat:
            rating = float(m_rat.group(1).replace(",", "."))

    reviews = 0
    m_rev_k = re.search(r"\|\s*(\d+(?:[.,]\d+)?)\s*[kк]", rt, re.I)
    if m_rev_k:
        reviews = int(round(float(m_rev_k.group(1).replace(",", ".")) * 1000))
    else:
        m_rev = re.search(r"\|\s*(\d[\d ]*)", rt)
        if m_rev:
            reviews = int(m_rev.group(1).replace(" ", ""))
    return round(rating, 2), reviews


def parse_dns_brand_and_title(raw_title: str) -> tuple[str, str, bool]:
    t = re.sub(r"\s+", " ", str(raw_title or "").replace("\xa0", " ").strip())
    is_egpu = t.lower().startswith("внешний бокс") or "ai box" in t.lower()
    cleaned = re.sub(r"^(?:Видеокарта|Внешний бокс с видеокартой)\s+", "", t, flags=re.I).strip()
    first = cleaned.split()[0] if cleaned else ""
    brand = CANONICAL_GPU_BRANDS.get(first.lower(), first or "Без бренда")
    if is_egpu:
        cleaned = f"eGPU-бокс {cleaned}"
    return brand, cleaned, is_egpu


def parse_dns_memory(mem_str: str, title: str) -> tuple[str, str]:
    s = str(mem_str or "").replace("\xa0", " ").strip()
    vram_str = ""
    mtype_str = ""
    m_cap = re.search(r"(\d+)\s*(?:ГБ|GB)", s, re.I)
    if m_cap:
        vram_str = f"{m_cap.group(1)} ГБ"
    else:
        # Fallback from MPN / title like [PH-RTX3050-8G] or [AF740-4096D3L3]
        m_t = re.search(r"(?:^|[\s\-\[])(96|48|32|24|20|16|12|11|10|8|6|4|2|1)\s*(?:GB|ГБ|G\b)", title, re.I)
        if m_t:
            vram_str = f"{m_t.group(1)} ГБ"
        elif re.search(r"4096", title):
            vram_str = "4 ГБ"
        elif re.search(r"2048", title):
            vram_str = "2 ГБ"

    m_type = re.search(r"(GDDR7|GDDR6X|GDDR6|GDDR5X|GDDR5|GDDR3|SDDR4|DDR4|DDR3|HBM\d*)", s, re.I)
    if m_type:
        mtype_str = m_type.group(1).upper()
    return vram_str, mtype_str


def infer_dns_cooling(title: str, brand: str) -> tuple[int | None, str]:
    t_low = title.lower()
    if WATERBLOCK_RE.search(title):
        return 0, "водоблок (Custom Loop)"
    if LIQUID_RE.search(title):
        return 3, "жидкостное (СЖО)"
    if PASSIVE_RE.search(title):
        return 0, "пассивное"
    # Specific 1-fan ITX/workstation overrides before generic series
    if re.search(r"(?:challenger\s*itx|aero\s*itx|asus.+phoenix\b|sapphire.+rx\s*6400.+pulse\b)", t_low):
        return 1, "активное, 1 вентилятор"
    # Explicit 2-fan markers before 3-fan where series names overlap (WF2, DUAL, TWIN, EAGLE on 5060, Sapphire 2-fan PULSE, MSI non-Trio GAMING)
    if re.search(r"(?:\b(?:2x|2fan|dual|twin|infinity\s*2)\b|gv-[nr]\w*wf2|\bwf2\w*|dfxpb|rtx\s*5060.*eagle\b|asrock.+rx\s*6500\s*xt.+phantom|rtx\s*3050.*\blp\b)", t_low):
        return 2, "активное, 2 вентилятора"
    # Explicit 3-fan markers (including GIGABYTE WF3OC, Gainward Phoenix, RTX 5060 3-fan LP, Sapphire 9070 PULSE)
    if re.search(r"(?:\b(?:3x|x3|3fan|triple|trio|infinity\s*3|python\s*iii)\b|gv-[nr]\w*wf3|\bwf3\w*|gainward.+phoenix\b|rtx\s*5060.*(?:low\s*profile|\blp\b))", t_low):
        return 3, "активное, 3 вентилятора"
    # Sapphire 2-fan PULSE (non-9070/7900/7800/6900/6800) & MSI 2-fan GAMING (non-Trio)
    if re.search(r"sapphire.+pulse\b", t_low) and not re.search(r"(?:9070|7900|7800|6900|6800)", t_low):
        return 2, "активное, 2 вентилятора"
    if re.search(r"msi.+gaming(?:\s*oc)?\b", t_low) and "trio" not in t_low:
        return 2, "активное, 2 вентилятора"
    if FANS_3_RE.search(title):
        return 3, "активное, 3 вентилятора"
    if FANS_2_RE.search(title):
        return 2, "активное, 2 вентилятора"
    if FANS_1_RE.search(title) or re.search(r"\bgt\s*(710|730|740|1030)\b", t_low):
        return 1, "активное, 1 вентилятор"
    return None, "активное"


def normalize_dns_gpu_item(it: dict[str, Any], scraped_at: str = "", city: str = "Казахстан") -> dict[str, Any] | None:
    price, old_price, inst_price, inst_note = parse_dns_prices(
        str(it.get("price_text") or ""),
        str(it.get("installment_text") or ""),
    )
    if price <= 0:
        return None

    brand, title, is_egpu = parse_dns_brand_and_title(str(it.get("title") or ""))
    if not title:
        return None

    rating, reviews = parse_dns_rating(str(it.get("rating_text") or ""), it.get("data_rating"))
    raw_specs = it.get("specs") if isinstance(it.get("specs"), dict) else {}
    iface = str(raw_specs.get("Интерфейс") or "").strip()
    freq = str(raw_specs.get("Частота видеочипа") or "").strip()
    bus = str(raw_specs.get("Шина памяти") or "").strip()
    outputs = str(raw_specs.get("Видеоразъемы") or "").strip()
    vram_str, mtype_str = parse_dns_memory(str(raw_specs.get("Видеопамять") or ""), title)
    fans, cool_desc = infer_dns_cooling(title, brand)

    code = str(it.get("code") or "").strip()
    uid = code or str(it.get("id") or "").strip()
    if not uid:
        uid = re.sub(r"[^a-z0-9]", "", str(it.get("url") or "").lower())[-16:]

    specs: dict[str, str] = {}
    specs_by_name: dict[str, str] = {}
    m_chip = DNS_CHIP_RE.search(title)
    if m_chip:
        chip_txt = re.sub(r"\s+", " ", m_chip.group(1)).strip()
        specs["videocards*graphical processor"] = chip_txt
        specs_by_name["Графический процессор"] = chip_txt
    if iface:
        specs["videocards*interface"] = iface
        specs_by_name["Интерфейс"] = iface
    if freq:
        specs["videocards*gpu frequency"] = freq
        specs_by_name["Частота графического процессора"] = freq
    if vram_str:
        specs["videocards*gpu memory capacity"] = vram_str
        specs_by_name["Объем видеопамяти"] = vram_str
    if mtype_str:
        specs["videocards*gpu memory type"] = mtype_str
        specs_by_name["Тип видеопамяти"] = mtype_str
    if bus:
        specs["videocards*gpu memory bus"] = bus
        specs_by_name["Разрядность шины видеопамяти"] = bus
    if outputs:
        specs["videocards*outputs"] = outputs
        specs_by_name["Разъемы"] = outputs
    if cool_desc:
        specs["videocards*cooling"] = cool_desc
        specs_by_name["Охлаждение"] = cool_desc
    if fans is not None:
        specs["videocards*number of fans"] = str(fans)
        specs_by_name["Количество вентиляторов"] = str(fans)

    avail = re.sub(r"\s+", " ", str(it.get("avail_text") or "").replace("\xa0", " ").strip())

    return {
        "id": f"dns_{uid}",
        "dns_code": code,
        "store": "DNS-Shop.kz",
        "city": city,
        "title": title,
        "brand": brand,
        "price": price,
        "sale_price": price,
        "old_price": old_price,
        "installment_price": inst_price,
        "installment_note": inst_note,
        "url": str(it.get("url") or "").strip(),
        "rating": rating,
        "reviews_count": reviews,
        "color_variants": 1,
        "is_egpu": is_egpu,
        "avail": avail,
        "specs": specs,
        "specs_by_name": specs_by_name,
        "_ok": True,
        "in_stock": True,
        "price_updated_at": scraped_at or datetime.now(tz=timezone.utc).isoformat(timespec="seconds"),
    }


def collect_from_step_dir(step_dir: Path) -> list[dict[str, Any]]:
    files = sorted(
        step_dir.glob("step_*.json"),
        key=lambda p: int(m.group(1)) if (m := re.search(r"(\d+)", p.stem)) else 0,
    )
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for fp in files:
        try:
            payload = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            continue
        val = payload.get("value") if isinstance(payload, dict) else None
        arr = val.get("items") if isinstance(val, dict) else None
        if not isinstance(arr, list):
            continue
        for it in arr:
            if not isinstance(it, dict):
                continue
            key = str(it.get("url") or it.get("id") or "")
            if key and key not in seen:
                seen.add(key)
                items.append(it)
    return items


def import_dns_gpus(
    raw_items: list[dict[str, Any]],
    city: str = "Темиртау",
    scraped_at: str = "",
    catalog_out: Path = DNS_CATALOG_PATH,
    raw_out: Path = DNS_RAW_PATH,
    allow_shrink: bool = False,
) -> list[dict[str, Any]]:
    if not raw_items:
        raise ValueError("Refusing to import empty DNS-Shop.kz GPU catalog — existing data protected.")

    ts = scraped_at or datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for it in raw_items:
        rec = normalize_dns_gpu_item(it, scraped_at=ts, city=city)
        if rec and rec["id"] not in seen_ids:
            seen_ids.add(rec["id"])
            normalized.append(rec)

    if not normalized:
        raise ValueError("DNS-Shop.kz GPU normalization yielded 0 valid records — aborting write.")

    if not allow_shrink and catalog_out.exists():
        try:
            prev_cnt = len(json.loads(catalog_out.read_text(encoding="utf-8")).get("items") or [])
            if prev_cnt >= 20 and len(normalized) < max(5, int(prev_cnt * 0.35)):
                raise ValueError(
                    f"Suspicious DNS catalog shrink ({len(normalized)} vs previous {prev_cnt}). "
                    f"Aborting to protect local dataset; pass allow_shrink=True to override."
                )
        except ValueError:
            raise
        except Exception:
            pass

    catalog_out.parent.mkdir(parents=True, exist_ok=True)
    catalog_payload = {
        "source": "dns-shop.kz",
        "city": city,
        "scraped_at": ts,
        "count": len(raw_items),
        "items": raw_items,
    }
    tmp_cat = catalog_out.with_suffix(".json.tmp")
    tmp_cat.write_text(json.dumps(catalog_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_cat, catalog_out)

    raw_out.parent.mkdir(parents=True, exist_ok=True)
    tmp_raw = raw_out.with_suffix(".jsonl.tmp")
    with open(tmp_raw, "w", encoding="utf-8") as f:
        for rec in normalized:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    os.replace(tmp_raw, raw_out)
    return normalized


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Import & normalize DNS-Shop.kz GPUs into data/dns_gpus_raw.jsonl")
    parser.add_argument("--step-dir", type=Path, default=None, help="Directory of browser step_*.json extracts")
    parser.add_argument("--catalog", type=Path, default=DNS_CATALOG_PATH, help="Consolidated dns_gpus_catalog.json")
    parser.add_argument("--city", default="Темиртау", help="City label shown on DNS")
    parser.add_argument("--scraped-at", default="", help="ISO timestamp of scrape")
    parser.add_argument("--allow-shrink", action="store_true", help="Allow >65% catalog shrink")
    args = parser.parse_args(argv)

    if args.step_dir is not None:
        if not args.step_dir.exists():
            raise SystemExit(f"Specified --step-dir does not exist: {args.step_dir}")
        raw_items = collect_from_step_dir(args.step_dir)
        city = args.city
        ts = args.scraped_at or datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
    elif args.catalog.exists():
        doc = json.loads(args.catalog.read_text(encoding="utf-8"))
        raw_items = doc.get("items") or []
        city = doc.get("city") or args.city
        ts = args.scraped_at or doc.get("scraped_at") or datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
    else:
        raise SystemExit("Provide --step-dir or an existing data/dns_gpus_catalog.json")

    recs = import_dns_gpus(raw_items, city=city, scraped_at=ts, allow_shrink=args.allow_shrink)
    brands = Counter(r["brand"] for r in recs)
    print(f"[dns_gpus] Imported {len(recs)} DNS-Shop.kz GPUs -> {DNS_RAW_PATH} (top brands: {brands.most_common(8)})")


if __name__ == "__main__":
    main()

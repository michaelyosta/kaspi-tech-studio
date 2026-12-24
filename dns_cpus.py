#!/usr/bin/env python3
"""
DNS-Shop.kz CPU catalog importer & normalizer.

Reads raw DNS-Shop Kazakhstan CPU catalog JSON (either a consolidated JSON file
or browser step_*.json dump files), saves a clean copy to `data/dns_cpus_catalog.json`,
and emits normalized records into `data/dns_cpus_raw.jsonl` compatible with
`analyzers/cpus.py` (with `store="DNS-Shop.kz"`).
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

from dns_gpus import collect_from_step_dir, parse_dns_prices, parse_dns_rating

DATA_DIR = Path("data")
DNS_CPU_CATALOG_PATH = DATA_DIR / "dns_cpus_catalog.json"
DNS_CPU_RAW_PATH = DATA_DIR / "dns_cpus_raw.jsonl"

SOCKET_RE = re.compile(
    r"\b(AM5|AM4|AM3\+|FM2\+|LGA\s*1851|LGA\s*1700|LGA\s*1200|"
    r"LGA\s*1151[\s\-]*v2|LGA\s*1151|LGA\s*1155|LGA\s*1150|LGA\s*1156|"
    r"LGA\s*2011[\s\-]*3|LGA\s*2011|LGA\s*2066|LGA\s*3647|LGA\s*4189|LGA\s*4677|"
    r"sTR5|sWRX8|SP3)\b",
    re.I,
)

IGPU_POS_RE = re.compile(
    r"(?:uhd\s*graphics|hd\s*graphics|intel\s*graphics|iris\s*xe|xe[\-\s]*lpg|"
    r"radeon(?:\s+(?:graphics|vega|r[2357]|\d{3}m))|vega\s*\d+)",
    re.I,
)


def parse_dns_cpu_brand_and_title(raw_title: str) -> tuple[str, str]:
    t = re.sub(r"\s+", " ", str(raw_title or "").replace("\xa0", " ").strip())
    # Strip leading "Процессор "
    cleaned = re.sub(r"^Процессор\s+", "", t, flags=re.I).strip()
    # Strip trailing bracketed spec summary if DNS concatenated it into title
    cleaned = re.sub(r"\s*\[[^\]]*(?:ГГц|МБ|TDP|DDR|LGA|AM\d)[^\]]*\]\s*$", "", cleaned, flags=re.I).strip()
    t_low = cleaned.lower()
    if any(k in t_low for k in ("amd", "ryzen", "athlon", "epyc", "threadripper")) or re.search(r"\ba[4689]-\d", t_low):
        brand = "AMD"
    elif any(k in t_low for k in ("intel", "core ", "core\u00a0", "xeon", "pentium", "celeron")):
        brand = "Intel"
    else:
        first = cleaned.split()[0] if cleaned else ""
        brand = first or "Без бренда"
    return brand, cleaned


def _parse_freq_pair_mhz(text: str) -> tuple[int | None, int | None]:
    """Parse base and boost frequencies (in MHz) from DNS spec strings like '8 x 2.1 ГГц - 5.2 ГГц' or '6 x 3.7 ГГц'."""
    s = str(text or "").replace("\xa0", " ")
    # Range: "X x 2.1 ГГц - 5.2 ГГц" or "2.1 ГГц - 5.2 ГГц"
    m_rng = re.search(r"(\d+(?:[.,]\d+)?)\s*ГГц\s*[-–]\s*(\d+(?:[.,]\d+)?)\s*ГГц", s, re.I)
    if m_rng:
        b = int(round(float(m_rng.group(1).replace(",", ".")) * 1000))
        t = int(round(float(m_rng.group(2).replace(",", ".")) * 1000))
        return b, t
    # Single frequency after core count: "8P x 2.1 ГГц" or "16 x 4.3 ГГц"
    m_one = re.search(r"(?:\d+P?\s*[xх]\s*)(\d+(?:[.,]\d+)?)\s*ГГц", s, re.I)
    if m_one:
        b = int(round(float(m_one.group(1).replace(",", ".")) * 1000))
        return b, None
    return None, None


def parse_dns_cpu_specs(
    raw_specs: dict[str, Any],
    specs_raw: str,
    title_full: str,
    title_clean: str,
) -> tuple[dict[str, str], dict[str, str]]:
    """Extract Kaspi-compatible `specs` and `specs_by_name` dictionaries from DNS CPU card fields."""
    specs: dict[str, str] = {}
    specs_by_name: dict[str, str] = {}

    # Extract bracketed spec text from title_full if present
    m_brk = re.search(r"\[([^\]]+)\]", str(title_full or ""))
    bracket = m_brk.group(1) if m_brk else ""
    combined_specs = " | ".join(x for x in (str(specs_raw or ""), bracket) if x)

    # 1. Socket
    sock_val = str(raw_specs.get("Сокет") or "").strip()
    if not sock_val:
        m_s = SOCKET_RE.search(combined_specs)
        if m_s:
            sock_val = re.sub(r"\s+", " ", m_s.group(1)).strip()
    if sock_val:
        # Normalize DNS spacing ("LGA 1700" -> "LGA1700", "LGA 1151-v2" -> "LGA1151 v2")
        s_norm = re.sub(r"\s+", "", sock_val.upper())
        if s_norm in ("LGA1151-V2", "LGA1151V2"):
            sock_val = "LGA1151 v2"
        elif s_norm.startswith("LGA"):
            sock_val = s_norm
        specs["cpus*socket"] = sock_val
        specs_by_name["Сокет"] = sock_val

    # 2. Delivery type (WOF / BOX / OEM)
    t_up = title_clean.upper()
    if re.search(r"\bWOF\b", t_up):
        dlv = "WOF"
    elif re.search(r"\bBOX\b", t_up):
        dlv = "BOX"
    else:
        dlv = "OEM"
    specs["cpus*delivery type"] = dlv
    specs_by_name["Тип поставки"] = dlv

    # 3. Total cores
    cores_val: int | None = None
    c_raw = str(raw_specs.get("Общее количество ядер") or "").strip()
    if c_raw and re.search(r"\d+", c_raw):
        cores_val = int(re.search(r"\d+", c_raw).group(0))
    else:
        m_pe = re.search(r"(\d+)P\s*[xх].*?(\d+)E\s*[xх]", bracket, re.I)
        if m_pe:
            cores_val = int(m_pe.group(1)) + int(m_pe.group(2))
        else:
            m_c = re.search(r"(\d+)\s*[-–]?\s*ядер", bracket, re.I) or re.search(
                r"(\d+)\s*[xх]\s*\d+(?:[.,]\d+)?\s*ГГц", bracket, re.I
            )
            if m_c:
                cores_val = int(m_c.group(1))
    if cores_val and cores_val > 0:
        specs["cpus*number of cores"] = str(cores_val)
        specs_by_name["Количество ядер"] = str(cores_val)

    # 4. Base & Boost frequencies (MHz)
    p_core_str = str(raw_specs.get("Производительные ядра") or "")
    base_mhz, boost_mhz = _parse_freq_pair_mhz(p_core_str)
    if base_mhz is None:
        base_mhz, boost_mhz = _parse_freq_pair_mhz(bracket)
    if base_mhz:
        specs["cpus*cpu frequency"] = f"{base_mhz} МГц"
        specs_by_name["Базовая частота"] = f"{base_mhz} МГц"
    if boost_mhz:
        specs["cpus*maximum processor frequency"] = f"{boost_mhz} МГц"
        specs_by_name["Максимальная частота"] = f"{boost_mhz} МГц"

    # 5. L3 cache
    l3_m = re.search(r"L3\s*[-–:]\s*(\d+(?:[.,]\d+)?)\s*МБ", combined_specs, re.I)
    if l3_m:
        l3_str = f"{l3_m.group(1).replace(',', '.')} МБ"
        specs["cpus*l3 cache capacity"] = l3_str
        specs_by_name["Объем кэша L3"] = l3_str

    # 6. Memory support
    mem_m = re.search(r"(?:2\s*[xх]\s*)?(DDR\d(?:,\s*DDR\d)?(?:-\d+)?(?:\s*МГц)?)", bracket, re.I)
    if mem_m:
        mem_str = re.sub(r"\s+", " ", mem_m.group(1)).strip()
        specs["cpus*memory #combined"] = mem_str
        specs_by_name["Память"] = mem_str

    # 7. TDP
    tdp_str = str(raw_specs.get("Тепловыделение") or "").strip()
    if not tdp_str:
        m_tdp = re.search(r"TDP\s*(\d+)\s*Вт", combined_specs, re.I)
        if m_tdp:
            tdp_str = f"{m_tdp.group(1)} Вт"
    if tdp_str:
        specs["cpus*power dissipation"] = tdp_str
        specs_by_name["Рассеиваемая мощность"] = tdp_str

    # 8. Integrated graphics
    gfx_raw = str(raw_specs.get("Графика") or "").strip()
    has_f_suffix = bool(re.search(r"\d{3,5}[k]?f\b", title_clean.lower()))
    if gfx_raw and not re.search(r"нет|отсутств", gfx_raw, re.I):
        igpu_val = "true"
    elif IGPU_POS_RE.search(bracket):
        igpu_val = "true"
    elif has_f_suffix or bracket:
        igpu_val = "false"
    else:
        igpu_val = ""
    if igpu_val:
        specs["cpus*integrated graphics core"] = igpu_val
        specs_by_name["Интегрированное графическое ядро"] = igpu_val

    return specs, specs_by_name


def normalize_dns_cpu_item(it: dict[str, Any], scraped_at: str = "", city: str = "Казахстан") -> dict[str, Any] | None:
    price, old_price, inst_price, inst_note = parse_dns_prices(
        str(it.get("price_text") or ""),
        str(it.get("installment_text") or ""),
    )
    if price <= 0:
        return None

    raw_title = str(it.get("title") or "")
    title_attr = str(it.get("title_attr") or raw_title)
    brand, title = parse_dns_cpu_brand_and_title(raw_title)
    if not title:
        return None

    rating, reviews = parse_dns_rating(str(it.get("rating_text") or ""), it.get("data_rating"))
    raw_specs = it.get("specs") if isinstance(it.get("specs"), dict) else {}
    specs, specs_by_name = parse_dns_cpu_specs(raw_specs, str(it.get("specs_raw") or ""), title_attr, title)

    code = str(it.get("code") or "").strip()
    uid = code or str(it.get("id") or "").strip()
    if not uid:
        uid = re.sub(r"[^a-z0-9]", "", str(it.get("url") or "").lower())[-16:]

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
        "avail": avail,
        "specs": specs,
        "specs_by_name": specs_by_name,
        "_ok": True,
        "in_stock": True,
        "price_updated_at": scraped_at or datetime.now(tz=timezone.utc).isoformat(timespec="seconds"),
    }


def import_dns_cpus(
    raw_items: list[dict[str, Any]],
    city: str = "Темиртау",
    scraped_at: str = "",
    catalog_out: Path = DNS_CPU_CATALOG_PATH,
    raw_out: Path = DNS_CPU_RAW_PATH,
    allow_shrink: bool = False,
) -> list[dict[str, Any]]:
    if not raw_items:
        raise ValueError("Refusing to import empty DNS-Shop.kz CPU catalog — existing data protected.")

    ts = scraped_at or datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for it in raw_items:
        rec = normalize_dns_cpu_item(it, scraped_at=ts, city=city)
        if rec and rec["id"] not in seen_ids:
            seen_ids.add(rec["id"])
            normalized.append(rec)

    if not normalized:
        raise ValueError("DNS-Shop.kz CPU normalization yielded 0 valid records — aborting write.")

    if not allow_shrink and catalog_out.exists():
        try:
            prev_cnt = len(json.loads(catalog_out.read_text(encoding="utf-8")).get("items") or [])
            if prev_cnt >= 20 and len(normalized) < max(5, int(prev_cnt * 0.35)):
                raise ValueError(
                    f"Suspicious DNS CPU catalog shrink ({len(normalized)} vs previous {prev_cnt}). "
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
    parser = argparse.ArgumentParser(description="Import & normalize DNS-Shop.kz CPUs into data/dns_cpus_raw.jsonl")
    parser.add_argument("--json", type=Path, default=None, help="Consolidated JSON file with items")
    parser.add_argument("--step-dir", type=Path, default=None, help="Directory of browser step_*.json extracts")
    parser.add_argument("--catalog", type=Path, default=DNS_CPU_CATALOG_PATH, help="Consolidated dns_cpus_catalog.json")
    parser.add_argument("--city", default="Темиртау", help="City label shown on DNS")
    parser.add_argument("--scraped-at", default="", help="ISO timestamp of scrape")
    parser.add_argument("--allow-shrink", action="store_true", help="Allow >65% catalog shrink")
    args = parser.parse_args(argv)

    if args.json is not None:
        doc = json.loads(args.json.read_text(encoding="utf-8"))
        raw_items = doc.get("items") if isinstance(doc, dict) else doc
        city = (doc.get("city") if isinstance(doc, dict) else None) or args.city
        ts = args.scraped_at or (doc.get("scraped_at") if isinstance(doc, dict) else "") or datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
    elif args.step_dir is not None:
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
        raise SystemExit("Provide --json, --step-dir, or an existing data/dns_cpus_catalog.json")

    recs = import_dns_cpus(raw_items, city=city, scraped_at=ts, allow_shrink=args.allow_shrink)
    brands = Counter(r["brand"] for r in recs)
    socks = Counter(r["specs"].get("cpus*socket", "?") for r in recs)
    print(f"[dns_cpus] Imported {len(recs)} DNS-Shop.kz CPUs -> {DNS_CPU_RAW_PATH} (brands: {brands.most_common()}, top sockets: {socks.most_common(6)})")


if __name__ == "__main__":
    main()

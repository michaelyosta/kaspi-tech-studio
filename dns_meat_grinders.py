#!/usr/bin/env python3
"""
DNS-Shop.kz meat grinder catalog importer & normalizer.

Reads raw DNS-Shop Kazakhstan meat grinder catalog JSON (either a consolidated JSON file
or browser step_*.json dump files), saves a clean copy of all items (including unpriced
out-of-stock/analog cards) to `data/dns_meat_grinders_catalog.json`, and emits normalized
records into `data/dns_meat_grinders_raw.jsonl` (`store="DNS-Shop.kz"`).

Items without a price (`price <= 0`) or marked unavailable (`Аналоги`, `Уведомить`, `/product/analog/`)
are preserved in the raw JSONL with `in_stock=False` so `analyzers/common.py::load_raw()` excludes them
from rankings and Pareto charts while `analyzers/meat_grinders.py` reports the archived count in audit.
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
DNS_MG_CATALOG_PATH = DATA_DIR / "dns_meat_grinders_catalog.json"
DNS_MG_RAW_PATH = DATA_DIR / "dns_meat_grinders_raw.jsonl"

MULTI_WORD_BRANDS: list[tuple[str, str]] = [
    ("making oasis everywhere", "Oasis"),
    ("red solution", "RED SOLUTION"),
    ("profi cook", "Profi Cook"),
    ("zigmund & shtain", "Zigmund & Shtain"),
    ("galaxy line", "Galaxy LINE"),
]

BRAND_CANON_MAP: dict[str, str] = {
    "redmond": "REDMOND",
    "редмонд": "REDMOND",
    "polaris": "Polaris",
    "viatto": "Viatto",
    "brayer": "Brayer",
    "caso": "CASO",
    "galaxy": "Galaxy LINE",
    "oasis": "Oasis",
    "black+decker": "Black+Decker",
    "dexp": "DEXP",
    "aceline": "Aceline",
    "garlyn": "GARLYN",
    "hiberg": "HIBERG",
    "vatten": "VATTEN",
    "willmark": "WILLMARK",
    "teqqo": "TEQQO",
    "bbk": "BBK",
    "maunfeld": "MAUNFELD",
    "econ": "ECON",
    "bq": "BQ",
    "jvc": "JVC",
    "red": "RED SOLUTION",
}

MAT_TYPO_RE = re.compile(r"нержавеюш", re.I)
MAT_WORD_PAT = r"(?:нержавеющая\s+сталь|литой\s+алюминий|алюминий|металл|пластик)"


def _norm_mat_str(s: str) -> str:
    t = MAT_TYPO_RE.sub("нержавеющ", str(s or "").replace("\xa0", " ").strip().lower())
    t = re.sub(r"\s+", " ", t)
    return t.strip(" ,;")


def parse_dns_mg_brand_and_title(raw_title: str) -> tuple[str, str]:
    t = re.sub(r"\s+", " ", str(raw_title or "").replace("\xa0", " ").strip())
    cleaned = re.sub(r"^Мясорубка\s+(?:электрическая\s+)?", "", t, flags=re.I).strip()
    cleaned = re.sub(r"\s*\[[^\]]*\]\s*$", "", cleaned).strip()
    c_low = cleaned.lower()

    for prefix, canon in MULTI_WORD_BRANDS:
        if c_low.startswith(prefix + " ") or c_low == prefix:
            return canon, cleaned

    first = cleaned.split()[0] if cleaned else ""
    canon = BRAND_CANON_MAP.get(first.lower(), first or "Без бренда")
    return canon, cleaned


def parse_dns_mg_materials(title_attr: str, raw_mats: str) -> tuple[str, str, bool]:
    """Parse (body_material, tray_material, typo_fixed) preferring labeled title_attr bracket."""
    had_typo = bool(MAT_TYPO_RE.search(title_attr or "") or MAT_TYPO_RE.search(raw_mats or ""))
    body_mat = ""
    tray_mat = ""

    m_brk = re.search(r"\[([^\]]+)\]", str(title_attr or ""))
    bracket = MAT_TYPO_RE.sub("нержавеющ", m_brk.group(1) if m_brk else "")

    if bracket:
        mc = re.search(
            rf"корпус\s*-\s*({MAT_WORD_PAT}(?:\s*,\s*{MAT_WORD_PAT})?)",
            bracket,
            re.I,
        )
        ml = re.search(
            rf"лоток\s*-\s*({MAT_WORD_PAT}(?:\s*,\s*{MAT_WORD_PAT})?)",
            bracket,
            re.I,
        )
        if mc:
            body_mat = _norm_mat_str(mc.group(1))
        if ml:
            tray_mat = _norm_mat_str(ml.group(1))

    # Fallback ONLY when bracket omitted both labels and raw_mats gives a clear 2-part pair.
    if not body_mat and not tray_mat and raw_mats:
        norm_raw = _norm_mat_str(raw_mats)
        parts = [p.strip() for p in norm_raw.split(",") if p.strip()]
        if len(parts) == 2:
            body_mat, tray_mat = parts[0], parts[1]
        elif len(parts) == 3:
            body_mat = ", ".join(parts[:2])
            tray_mat = parts[2]

    return body_mat, tray_mat, had_typo


def parse_dns_mg_specs(
    raw_specs: dict[str, Any],
    specs_raw: str,
    title_attr: str,
) -> tuple[dict[str, str], dict[str, str], bool]:
    specs: dict[str, str] = {}
    specs_by_name: dict[str, str] = {}

    m_brk = re.search(r"\[([^\]]+)\]", str(title_attr or ""))
    bracket = m_brk.group(1) if m_brk else ""
    combined = " | ".join(x for x in (str(specs_raw or ""), bracket) if x)

    # 1. Max / locked-motor power (Вт)
    p_raw = str(raw_specs.get("Макс. мощность") or "").strip()
    m_pow = re.search(r"(\d{3,4})\s*Вт", p_raw or combined, re.I)
    if m_pow:
        val = f"{int(m_pow.group(1))} Вт"
        specs["mg*max_power"] = val
        specs_by_name["Макс. мощность"] = val

    # 2. Productivity (кг/мин)
    pr_raw = str(raw_specs.get("Производительность") or "").strip()
    m_pr = re.search(r"(\d+(?:[.,]\d+)?)\s*кг/мин", pr_raw or combined, re.I)
    if m_pr:
        num = float(m_pr.group(1).replace(",", "."))
        val = f"{num:g} кг/мин"
        specs["mg*productivity"] = val
        specs_by_name["Производительность"] = val

    # 3. Materials (explicitly separated into body vs tray)
    body_mat, tray_mat, had_typo = parse_dns_mg_materials(title_attr, str(raw_specs.get("Материалы") or ""))
    if body_mat:
        specs["mg*body_material"] = body_mat
        specs_by_name["Материал корпуса"] = body_mat
    if tray_mat:
        specs["mg*tray_material"] = tray_mat
        specs_by_name["Материал лотка"] = tray_mat
    if had_typo:
        specs["mg*mat_typo_fixed"] = "true"

    # 4. Reverse system
    rev_raw = str(raw_specs.get("Система реверса") or "").strip().lower()
    if rev_raw in ("есть", "да") or re.search(r"\bреверс\b", bracket, re.I):
        specs["mg*reverse"] = "true"
        specs_by_name["Система реверса"] = "есть"
    else:
        specs["mg*reverse"] = "false"
        specs_by_name["Система реверса"] = "не указано"

    # 5. Attachments
    att_raw = re.sub(r"\s+", " ", str(raw_specs.get("Насадки") or "").replace("\xa0", " ").strip())
    if att_raw:
        specs["mg*attachments"] = att_raw
        specs_by_name["Насадки"] = att_raw

    # 6. Dimensions (optional — ~23% of cards)
    dim_raw = re.sub(r"\s+", " ", str(raw_specs.get("Габариты") or "").replace("\xa0", " ").strip())
    if dim_raw:
        specs["mg*dimensions"] = dim_raw
        specs_by_name["Габариты"] = dim_raw

    return specs, specs_by_name, had_typo


def is_dns_mg_available(price: int, avail: str, url: str) -> bool:
    if price <= 0:
        return False
    av = (avail or "").lower()
    if "аналог" in av or "уведом" in av:
        return False
    if "/product/analog/" in (url or "").lower():
        return False
    return True


def normalize_dns_mg_item(it: dict[str, Any], scraped_at: str = "", city: str = "Темиртау") -> dict[str, Any] | None:
    raw_title = str(it.get("title") or "")
    title_attr = str(it.get("title_attr") or raw_title)
    brand, title = parse_dns_mg_brand_and_title(raw_title)
    if not title:
        return None

    price, old_price, inst_price, inst_note = parse_dns_prices(
        str(it.get("price_text") or ""),
        str(it.get("installment_text") or ""),
    )
    rating, reviews = parse_dns_rating(str(it.get("rating_text") or ""), it.get("data_rating"))
    raw_specs = it.get("specs") if isinstance(it.get("specs"), dict) else {}
    specs, specs_by_name, _ = parse_dns_mg_specs(raw_specs, str(it.get("specs_raw") or ""), title_attr)

    code = str(it.get("code") or "").strip()
    uid = code or str(it.get("id") or "").strip()
    if not uid:
        uid = re.sub(r"[^a-z0-9]", "", str(it.get("url") or "").lower())[-16:]

    avail = re.sub(r"\s+", " ", str(it.get("avail_text") or "").replace("\xa0", " ").strip())
    url = str(it.get("url") or "").strip()
    in_stock = is_dns_mg_available(price, avail, url)

    return {
        "id": f"dns_mg_{uid}",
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
        "url": url,
        "rating": rating,
        "reviews_count": reviews,
        "color_variants": 1,
        "avail": avail,
        "specs": specs,
        "specs_by_name": specs_by_name,
        "_ok": True,
        "in_stock": in_stock,
        "price_updated_at": scraped_at or datetime.now(tz=timezone.utc).isoformat(timespec="seconds"),
    }


def import_dns_meat_grinders(
    raw_items: list[dict[str, Any]],
    city: str = "Темиртау",
    scraped_at: str = "",
    catalog_out: Path = DNS_MG_CATALOG_PATH,
    raw_out: Path = DNS_MG_RAW_PATH,
    allow_shrink: bool = False,
) -> list[dict[str, Any]]:
    if not raw_items:
        raise ValueError("Refusing to import empty DNS-Shop.kz meat grinders catalog — existing data protected.")

    ts = scraped_at or datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for it in raw_items:
        rec = normalize_dns_mg_item(it, scraped_at=ts, city=city)
        if rec and rec["id"] not in seen_ids:
            seen_ids.add(rec["id"])
            normalized.append(rec)

    if not normalized:
        raise ValueError("DNS-Shop.kz meat grinder normalization yielded 0 valid records — aborting write.")

    if not allow_shrink and catalog_out.exists():
        try:
            prev_cnt = len(json.loads(catalog_out.read_text(encoding="utf-8")).get("items") or [])
            if prev_cnt >= 20 and len(normalized) < max(5, int(prev_cnt * 0.35)):
                raise ValueError(
                    f"Suspicious DNS meat grinder catalog shrink ({len(normalized)} vs previous {prev_cnt}). "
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
        "available_count": sum(1 for r in normalized if r["in_stock"]),
        "unavailable_count": sum(1 for r in normalized if not r["in_stock"]),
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
    parser = argparse.ArgumentParser(description="Import & normalize DNS-Shop.kz meat grinders into data/dns_meat_grinders_raw.jsonl")
    parser.add_argument("--json", type=Path, default=None, help="Consolidated JSON file with items")
    parser.add_argument("--step-dir", type=Path, default=None, help="Directory of browser step_*.json extracts")
    parser.add_argument("--catalog", type=Path, default=DNS_MG_CATALOG_PATH, help="Consolidated dns_meat_grinders_catalog.json")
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
        raise SystemExit("Provide --json, --step-dir, or an existing data/dns_meat_grinders_catalog.json")

    recs = import_dns_meat_grinders(raw_items, city=city, scraped_at=ts, allow_shrink=args.allow_shrink)
    avail = [r for r in recs if r["in_stock"]]
    brands = Counter(r["brand"] for r in avail)
    print(
        f"[dns_meat_grinders] Imported {len(recs)} items "
        f"(available={len(avail)}, unavailable={len(recs) - len(avail)}) -> {DNS_MG_RAW_PATH} "
        f"(top available brands: {brands.most_common(8)})"
    )


if __name__ == "__main__":
    main()

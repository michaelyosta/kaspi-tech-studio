#!/usr/bin/env python3
"""
DNS-Shop.kz Monitors catalog importer & normalizer.

Reads raw DNS-Shop Kazakhstan monitor catalog JSON (either a consolidated JSON file
or browser step_*.json dump files), saves a clean copy to `data/dns_monitors_catalog.json`,
and emits normalized records into `data/dns_monitors_raw.jsonl` compatible with
`analyze_monitors.py` (with `store="DNS-Shop.kz"`).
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
DNS_MON_CATALOG_PATH = DATA_DIR / "dns_monitors_catalog.json"
DNS_MON_RAW_PATH = DATA_DIR / "dns_monitors_raw.jsonl"

MULTIWORD_BRANDS: tuple[tuple[str, str], ...] = (
    ("ardor gaming", "ARDOR GAMING"),
    ("titan army", "Titan Army"),
    ("cooler master", "Cooler Master"),
    ("red square", "Red Square"),
    ("hi-level", "Hi-Level"),
    ("smart tech", "Smart Tech"),
    ("x-game", "X-game"),
)

CANONICAL_MON_BRANDS: dict[str, str] = {
    "lg": "LG",
    "samsung": "Samsung",
    "sumsung": "Samsung",  # DNS typo seen on some cards
    "asus": "ASUS",
    "msi": "MSI",
    "gigabyte": "GIGABYTE",
    "aorus": "AORUS",
    "acer": "Acer",
    "aopen": "AOpen",
    "aoc": "AOC",
    "dell": "Dell",
    "alienware": "Alienware",
    "benq": "BenQ",
    "zowie": "Zowie",
    "philips": "Philips",
    "xiaomi": "Xiaomi",
    "redmi": "Redmi",
    "huawei": "Huawei",
    "viewsonic": "ViewSonic",
    "lenovo": "Lenovo",
    "hp": "HP",
    "iiyama": "Iiyama",
    "dexp": "DEXP",
    "aceline": "Aceline",
    "keyron": "KEYRON",
    "ktc": "KTC",
    "hkc": "HKC",
    "koorui": "KOORUI",
    "dahua": "Dahua",
    "hikvision": "Hikvision",
    "apple": "Apple",
    "sony": "Sony",
    "asrock": "ASRock",
    "tcl": "TCL",
    "hisense": "Hisense",
    "innocn": "INNOCN",
    "machenike": "Machenike",
    "thunderobot": "Thunderobot",
    "redragon": "Redragon",
    "gamemax": "GameMax",
    "aiwa": "AIWA",
    "npc": "NPC",
    "tecno": "Tecno",
    "sanc": "Sanc",
    "2e": "2E",
    "x-game": "X-game",
}


def parse_dns_monitor_brand_and_title(raw_title: str) -> tuple[str, str, bool]:
    """Return (canonical_brand, cleaned_display_title, is_portable)."""
    t = re.sub(r"\s+", " ", str(raw_title or "").replace("\xa0", " ").strip())
    is_portable = "портативн" in t.lower() or "portable" in t.lower()
    # Strip trailing bracketed specs summary if concatenated into title
    t_no_brk = re.sub(r"\s*\[[^\]]*(?:x|х|×|Гц|Кд/м|нит|IPS|VA|OLED|TN)[^\]]*\]\s*$", "", t, flags=re.I).strip()
    # Strip leading diagonal + "Монитор" (keep diagonal in title for clarity? No, Kaspi keeps clean name or diag; keep diag for readability)
    after_word = re.sub(r'^(?:\d+(?:[.,]\d+)?["″]\s*)?(?:(?:Портативный|Игровой|Широкоформатный|Изогнутый)\s+)?Монитор\s+', "", t_no_brk, flags=re.I).strip()
    cleaned = after_word or t_no_brk

    low = cleaned.lower()
    for prefix, canon in MULTIWORD_BRANDS:
        if low.startswith(prefix):
            return canon, cleaned, is_portable

    first = cleaned.split()[0] if cleaned else ""
    brand = CANONICAL_MON_BRANDS.get(first.lower(), first or "Без бренда")
    # Fix typo inside display name ("Sumsung" -> "Samsung")
    if first.lower() == "sumsung":
        cleaned = "Samsung" + cleaned[len(first):]
    return brand, cleaned, is_portable


def _expand_contrast_raw(text: str) -> str:
    """Parse contrast from DNS bracket string, expanding '1.5M:1' -> '1500000:1' and '100K:1' -> '100000:1'."""
    m = re.search(r"(\d[\d.,\s]*)\s*([MmKkМмКк])?\s*:\s*1", text)
    if not m:
        return ""
    num_s = m.group(1).replace(" ", "").replace(",", ".")
    unit = (m.group(2) or "").upper()
    try:
        val = float(num_s)
    except ValueError:
        return ""
    if unit in ("M", "М"):
        val *= 1_000_000.0
    elif unit in ("K", "К"):
        val *= 1_000.0
    if val < 100:
        return ""
    return f"{int(round(val))}:1"


def _aspect_from_wh(w: int, h: int) -> str:
    if w <= 0 or h <= 0:
        return ""
    ar = w / h
    if ar >= 3.2:
        return "32:9"
    if ar >= 2.1:
        return "21:9"
    if 1.55 <= ar <= 1.65:
        return "16:10"
    if 1.72 <= ar <= 1.82:
        return "16:9"
    if 1.45 <= ar <= 1.54:
        return "3:2"
    if 1.2 <= ar <= 1.38:
        return "4:3"
    return ""


def _parse_ports_raw(bracket: str, title_clean: str) -> tuple[str, str]:
    """Extract clean inputs_raw and versioned interfaces_raw strings from DNS bracket summary."""
    b_low = f"{bracket} {title_clean}".lower()
    inputs: list[str] = []
    ifaces: list[str] = []

    m_dp = re.search(r"display\s*port(?:\s*(2\.1[a-z]?|1\.4[a-z]?|1\.2[a-z]?))?", b_low, re.I)
    if m_dp:
        inputs.append("DisplayPort")
        ifaces.append(f"DisplayPort {m_dp.group(1)}" if m_dp.group(1) else "DisplayPort")
    elif "mini displayport" in b_low or "minidp" in b_low:
        inputs.append("Mini DisplayPort")
        ifaces.append("Mini DisplayPort")

    m_hd = re.search(r"hdmi(?:\s*(2\.1|2\.0[ab]?|1\.4[ab]?|1\.3))?", b_low, re.I)
    if m_hd:
        inputs.append("HDMI")
        ifaces.append(f"HDMI {m_hd.group(1)}" if m_hd.group(1) else "HDMI")

    if "thunderbolt" in b_low:
        m_tb = re.search(r"thunderbolt\s*(\d)", b_low)
        lbl = f"Thunderbolt {m_tb.group(1)}" if m_tb else "Thunderbolt"
        inputs.append("USB Type-C")
        ifaces.append(lbl)
    elif "type-c" in b_low or "usb-c" in b_low:
        inputs.append("USB Type-C")
        ifaces.append("USB Type-C")

    if re.search(r"\busb\s*[xх×]\s*\d|\busb\s*[23](?:\.\d)?\b", b_low):
        inputs.append("USB")
        ifaces.append("USB-хаб")

    if "vga" in b_low or "d-sub" in b_low:
        inputs.append("VGA")
        ifaces.append("VGA (D-Sub)")
    if "dvi" in b_low:
        inputs.append("DVI")
        ifaces.append("DVI")

    return ", ".join(dict.fromkeys(inputs)), ", ".join(dict.fromkeys(ifaces))


def parse_dns_monitor_specs(
    raw_specs: dict[str, Any],
    specs_raw: str,
    title_full: str,
    title_clean: str,
    is_portable: bool = False,
) -> dict[str, str]:
    """Extract raw monitor fields matching `analyze_monitors.py` expectations."""
    m_brk = re.search(r"\[([^\]]+)\]", str(title_full or ""))
    bracket = m_brk.group(1) if m_brk else ""
    combined = " | ".join(x for x in (title_clean, str(specs_raw or ""), bracket) if x)
    c_low = combined.lower()

    # 1. Diagonal
    diag_raw = str(raw_specs.get("Диагональ") or "").strip()
    if not diag_raw:
        m_d = re.search(r'(\d+(?:[.,]\d+)?)\s*["″]', str(title_full or ""))
        if m_d:
            diag_raw = f"{m_d.group(1).replace(',', '.')}\""

    # 2. Resolution & aspect ratio
    res_raw = str(raw_specs.get("Разрешение экрана") or "").strip()
    w_i, h_i = 0, 0
    m_res = re.search(r"(\d{3,4})\s*[xх×]\s*(\d{3,4})", res_raw or bracket)
    if m_res:
        w_i, h_i = int(m_res.group(1)), int(m_res.group(2))
        res_raw = f"{w_i}x{h_i}"
    aspect_raw = _aspect_from_wh(w_i, h_i)

    # 3. Matrix type (preserve rich subtypes like QD-OLED, WOLED, Fast IPS, IPS Black, Rapid VA, Mini-LED!)
    mat_raw = str(raw_specs.get("Тип матрицы") or "").strip()
    if not mat_raw:
        m_m = re.search(r"\b(QD-OLED|WOLED|OLED|IPS|VA|TN)\b", bracket, re.I)
        if m_m:
            mat_raw = m_m.group(1)
    # Check title/bracket for QD-OLED / WOLED / Mini-LED hints
    if "qd-oled" in c_low and "qd-oled" not in mat_raw.lower():
        mat_raw = "OLED (QD-OLED)"
    elif "woled" in c_low and "woled" not in mat_raw.lower():
        mat_raw = "OLED (WOLED)"
    elif ("mini-led" in c_low or "mini led" in c_low or "miniled" in c_low) and "mini" not in mat_raw.lower():
        mat_raw = f"Mini-LED {mat_raw}" if mat_raw else "Mini-LED"

    # 4. Refresh rate
    hz_raw = str(raw_specs.get("Частота обновления экрана") or "").strip()
    if not hz_raw:
        m_hz = re.search(r"@\s*(\d{2,3})\s*Гц", bracket, re.I) or re.search(r"(\d{2,3})\s*Гц", bracket, re.I)
        if m_hz:
            hz_raw = f"{m_hz.group(1)} Гц"

    # 5. Brightness (e.g. "350 Кд/м²" or "1000 Кд/м²")
    br_raw = ""
    m_br = re.search(r"(\d{2,4})\s*(?:кд/м|cd/m|нит|nit)", bracket, re.I)
    if m_br:
        br_raw = f"{m_br.group(1)} кд/м²"

    # 6. Contrast (expand 1.5M:1 / 1M:1)
    cr_raw = _expand_contrast_raw(bracket)

    # 7. Response time (e.g. "0.03 мс", "0.5 мс", "1 мс", "6 мс")
    rt_raw = ""
    m_rt = re.search(r"(\d+(?:[.,]\d+)?)\s*мс", bracket, re.I)
    if m_rt:
        rt_raw = f"{m_rt.group(1).replace(',', '.')} мс"

    # 8. Ports & versioned interfaces
    inputs_raw, interfaces_raw = _parse_ports_raw(bracket, title_clean)

    # 9. Curved screen
    is_curved = bool(re.search(r"\b(?:1[058]00r|800r|2[03]00r|3000r|3800r|curved|изогнут)\b", c_low, re.I))
    curved_raw = "true" if is_curved else "false"

    # 10. Sync tech
    sync_parts: list[str] = []
    if re.search(r"g-?sync\s*ultimate", c_low):
        sync_parts.append("NVIDIA G-Sync Ultimate")
    elif re.search(r"g-?sync\s*compatible", c_low):
        sync_parts.append("NVIDIA G-Sync Compatible")
    elif re.search(r"g-?sync", c_low):
        sync_parts.append("NVIDIA G-Sync")
    if re.search(r"freesync\s*premium\s*pro", c_low):
        sync_parts.append("AMD FreeSync Premium Pro")
    elif re.search(r"freesync\s*premium", c_low):
        sync_parts.append("AMD FreeSync Premium")
    elif re.search(r"freesync", c_low):
        sync_parts.append("AMD FreeSync")
    if "adaptive-sync" in c_low or "adaptive sync" in c_low:
        sync_parts.append("Adaptive-Sync")
    sync_raw = ", ".join(dict.fromkeys(sync_parts))

    # 11. Ergonomics / stand clues if present
    height_adj_raw = "true" if re.search(r"регулировк\S*\s+(?:по\s+)?высот", c_low) else ""
    pivot_90_raw = "true" if re.search(r"поворот\S*\s+на\s+90|pivot|портретн", c_low) else ""
    wall_mount_raw = "true" if "vesa" in c_low else ""

    return {
        "diagonal_raw": diag_raw,
        "resolution_raw": res_raw,
        "aspect_ratio_raw": aspect_raw,
        "matrix_type_raw": mat_raw,
        "refresh_rate_raw": hz_raw,
        "brightness_raw": br_raw,
        "contrast_raw": cr_raw,
        "response_time_raw": rt_raw,
        "inputs_raw": inputs_raw,
        "interfaces_raw": interfaces_raw,
        "curved_raw": curved_raw,
        "sync_tech_raw": sync_raw,
        "height_adj_raw": height_adj_raw,
        "pivot_90_raw": pivot_90_raw,
        "wall_mount_raw": wall_mount_raw,
        "portable_raw": "true" if is_portable else "",
        "additionally_raw": bracket,
    }


def normalize_dns_monitor_item(it: dict[str, Any], scraped_at: str = "", city: str = "Казахстан") -> dict[str, Any] | None:
    price, old_price, inst_price, inst_note = parse_dns_prices(
        str(it.get("price_text") or ""),
        str(it.get("installment_text") or ""),
    )
    if price <= 0:
        return None

    raw_title = str(it.get("title") or "")
    title_attr = str(it.get("title_attr") or raw_title)
    brand, title, is_portable = parse_dns_monitor_brand_and_title(raw_title)
    if not title:
        return None

    rating, reviews = parse_dns_rating(str(it.get("rating_text") or ""), it.get("data_rating"))
    raw_specs = it.get("specs") if isinstance(it.get("specs"), dict) else {}
    mon_fields = parse_dns_monitor_specs(
        raw_specs, str(it.get("specs_raw") or ""), title_attr, title, is_portable=is_portable
    )

    code = str(it.get("code") or "").strip()
    uid = code or str(it.get("id") or "").strip()
    if not uid:
        uid = re.sub(r"[^a-z0-9]", "", str(it.get("url") or "").lower())[-16:]

    avail = re.sub(r"\s+", " ", str(it.get("avail_text") or "").replace("\xa0", " ").strip())

    rec: dict[str, Any] = {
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
        "_ok": True,
        "in_stock": True,
        "price_updated_at": scraped_at or datetime.now(tz=timezone.utc).isoformat(timespec="seconds"),
    }
    rec.update(mon_fields)
    return rec


def import_dns_monitors(
    raw_items: list[dict[str, Any]],
    city: str = "Темиртау",
    scraped_at: str = "",
    catalog_out: Path = DNS_MON_CATALOG_PATH,
    raw_out: Path = DNS_MON_RAW_PATH,
    allow_shrink: bool = False,
) -> list[dict[str, Any]]:
    if not raw_items:
        raise ValueError("Refusing to import empty DNS-Shop.kz monitors catalog — existing data protected.")

    ts = scraped_at or datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for it in raw_items:
        rec = normalize_dns_monitor_item(it, scraped_at=ts, city=city)
        if rec and rec["id"] not in seen_ids:
            seen_ids.add(rec["id"])
            normalized.append(rec)

    if not normalized:
        raise ValueError("DNS-Shop.kz monitors normalization yielded 0 valid records — aborting write.")

    if not allow_shrink and catalog_out.exists():
        try:
            prev_cnt = len(json.loads(catalog_out.read_text(encoding="utf-8")).get("items") or [])
            if prev_cnt >= 20 and len(normalized) < max(5, int(prev_cnt * 0.35)):
                raise ValueError(
                    f"Suspicious DNS monitors catalog shrink ({len(normalized)} vs previous {prev_cnt}). "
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
    parser = argparse.ArgumentParser(description="Import & normalize DNS-Shop.kz monitors into data/dns_monitors_raw.jsonl")
    parser.add_argument("--json", type=Path, default=None, help="Consolidated JSON file with items")
    parser.add_argument("--step-dir", type=Path, default=None, help="Directory of browser step_*.json extracts")
    parser.add_argument("--catalog", type=Path, default=DNS_MON_CATALOG_PATH, help="Consolidated dns_monitors_catalog.json")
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
        raise SystemExit("Provide --json, --step-dir, or an existing data/dns_monitors_catalog.json")

    recs = import_dns_monitors(raw_items, city=city, scraped_at=ts, allow_shrink=args.allow_shrink)
    brands = Counter(r["brand"] for r in recs)
    mats = Counter(r["matrix_type_raw"].split()[0] if r.get("matrix_type_raw") else "?" for r in recs)
    print(f"[dns_monitors] Imported {len(recs)} DNS-Shop.kz monitors -> {DNS_MON_RAW_PATH} (top brands: {brands.most_common(8)}, mats: {mats.most_common(6)})")


if __name__ == "__main__":
    main()

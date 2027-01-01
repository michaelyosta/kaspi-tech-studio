"""Polite Shop.kz (Белый Ветер) scraper using public catalog & product HTML."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .common import (
    ALL_CATEGORIES,
    BlockedError,
    CATEGORY_MIN_PRICE,
    DATA_DIR,
    PoliteClient,
    append_record,
    compact_jsonl,
    fetch_products_concurrent,
    is_robot_vacuum,
    is_markdown_or_used,
    is_vertical_vacuum,
    load_existing_ids,
    make_record,
    parse_float,
    parse_price,
    raw_path_for,
    strip_tags,
)

BASE_URL = "https://shop.kz"
STORE_NAME = "Shop.kz"
PREFIX = "shopkz"

CATEGORY_SOURCES: dict[str, list[tuple[str, str]]] = {
    "monitors": [("/offers/monitory/", "")],
    "cpus": [("/offers/protsessory/", "")],
    "gpus": [("/offers/videokarty/", "")],
    "motherboards": [("/offers/materinskie-platy/", "")],
    "ram": [("/offers/operativnaya-pamyat/", "")],
    "ssds": [("/offers/ssd-diski/", "")],
    "hdds": [("/offers/zhestkie-diski/", "")],
    "psu": [("/offers/bloki-pitaniya/", "")],
    "coolers": [
        ("/offers/kulery-dlya-protsessora/", "Воздушный"),
        ("/offers/vodyanoe-okhlazhdenie/", "СЖО"),
    ],
    "cases": [("/offers/korpusa/", "")],
    "laptops": [("/offers/noutbuki/", "")],
    "smartphones": [("/offers/smartfony/", "")],
    "tablets": [("/offers/planshety/", "")],
    "tvs": [("/offers/televizory/", "")],
    "tv_boxes": [("/offers/mediapleery/", "")],
    "mice": [("/offers/myshi/", "")],
    "keyboards": [("/offers/klaviatury/", "")],
    "headphones": [("/offers/naushniki-i-garnitury/", "")],
    "controllers": [("/offers/dzhoystiki-ruli-geympady/", "")],
    "fridges": [("/offers/kholodilniki/", "")],
    "washers": [("/offers/stiralnye-mashiny/", "")],
    "vacuums": [("/offers/pylesosy/", "")],
    "robot_vacuums": [("/offers/pylesosy/", "")],
    "coffee": [("/offers/kofevarki-kofemashiny/", "")],
    "kettles": [("/offers/chayniki-termopoty/", "")],
    "meat_grinders": [("/offers/elektromyasorubki/", "")],
}

_CARD_START_RE = re.compile(r'<div[^>]+class="[^"]*bx_catalog_item[^"]*"[^>]*data-product=\'([^\']+)\'[^>]*>', re.S)
_OFFER_HREF_RE = re.compile(r'href="(/offer/[^"#?]+)"')
_OLD_PRICE_RE = re.compile(r'class="[^"]*(?:old_price|old-price|price_old|item_old_price)[^"]*"[^>]*>(.*?)</', re.S | re.I)
_LD_JSON_RE = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)
_DOTTED_RE = re.compile(
    r'class="dotted-item__title"[^>]*>(.*?)</div>\s*(?:<div[^>]*class="dotted-item__dots"[^>]*>.*?</div>\s*)?<div[^>]*class="dotted-item__value"[^>]*>(.*?)</div>',
    re.S,
)
_REMOVE_INFO_BTN_RE = re.compile(r'<a[^>]+class="[^"]*show_info[^"]*"[^>]*>.*?</a>', re.S | re.I)


def parse_catalog_page(html: str, page: int = 1) -> tuple[list[dict[str, Any]], int, bool]:
    """Return (available_items, total_cards_on_page, has_next_page)."""
    matches = list(_CARD_START_RE.finditer(html or ""))
    items: list[dict[str, Any]] = []
    for idx, m in enumerate(matches):
        try:
            dp = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        dim3 = str(dp.get("dimension3") or "").strip().lower()
        if dim3 != "available":
            continue
        start = m.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(html), start + 6000)
        chunk = html[start:end]
        hm = _OFFER_HREF_RE.search(chunk)
        if not hm:
            continue
        item_id = str(dp.get("item_id") or dp.get("product_id") or "").strip()
        if not item_id:
            continue
        op = 0
        om = _OLD_PRICE_RE.search(chunk)
        if om:
            op = parse_price(strip_tags(om.group(1)))
        items.append(
            {
                "item_id": item_id,
                "title": str(dp.get("item_name") or "").strip(),
                "brand": str(dp.get("item_brand") or "").strip(),
                "price": parse_price(dp.get("price")),
                "old_price": op,
                "href": hm.group(1),
            }
        )
    has_next = bool(
        re.search(r'<link[^>]+rel=["\']next["\']', html or "", re.I)
        or re.search(rf"PAGEN_1={page + 1}\b", html or "")
    )
    return items, len(matches), has_next


def parse_product_page(html: str, fallback: dict[str, Any], *, slug: str, subcat: str = "") -> dict[str, Any] | None:
    """Parse Shop.kz /offer/... page (JSON-LD + dotted-item specs)."""
    ld_prod: dict[str, Any] = {}
    for m in _LD_JSON_RE.finditer(html or ""):
        raw = m.group(1).strip()
        if '"Product"' not in raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("@type") == "Product":
            ld_prod = obj
            break

    offers = ld_prod.get("offers") if isinstance(ld_prod.get("offers"), dict) else {}
    avail = str(offers.get("availability") or "")
    price = parse_price(offers.get("price")) or parse_price(fallback.get("price"))
    in_stock = (price > 0) and (("OutOfStock" not in avail) if avail else True)

    old_price = parse_price(fallback.get("old_price"))
    if not old_price:
        om = _OLD_PRICE_RE.search(html or "")
        if om:
            old_price = parse_price(strip_tags(om.group(1)))

    agg = ld_prod.get("aggregateRating") if isinstance(ld_prod.get("aggregateRating"), dict) else {}
    rating = parse_float(agg.get("ratingValue"))
    reviews = parse_price(agg.get("reviewCount") or agg.get("ratingCount"))

    specs: dict[str, str] = {}
    for k_raw, v_raw in _DOTTED_RE.findall(html or ""):
        k_clean = strip_tags(_REMOVE_INFO_BTN_RE.sub("", k_raw)).rstrip(":").strip()
        v_clean = strip_tags(v_raw).strip()
        if not k_clean or not v_clean:
            continue
        prev = specs.get(k_clean, "")
        if not prev or len(v_clean) > len(prev):
            specs[k_clean] = v_clean

    title = str(ld_prod.get("name") or fallback.get("title") or "").strip()
    brand_raw = ld_prod.get("brand")
    if isinstance(brand_raw, dict):
        brand = str(brand_raw.get("name") or "").strip()
    else:
        brand = str(brand_raw or fallback.get("brand") or "").strip()
    if not brand:
        brand = str(fallback.get("brand") or "").strip()

    href = str(fallback.get("href") or "")
    url = f"{BASE_URL}{href}" if href.startswith("/") else href
    item_id = str(fallback.get("item_id") or "").strip()
    if not item_id or not title:
        return None

    return make_record(
        item_id=f"sh_{item_id}",
        store=STORE_NAME,
        title=title,
        brand=brand,
        price=price,
        old_price=old_price or None,
        url=url,
        rating=rating,
        reviews=reviews,
        in_stock=in_stock,
        subcat=subcat,
        specs_by_name=specs,
        ok=bool(specs) or (not in_stock),
        source_category=slug,
    )


def _passes_slug_filter(slug: str, title: str, min_price: int, price: int) -> bool:
    if price < min_price:
        return False
    if slug == "robot_vacuums":
        return is_robot_vacuum(title)
    if slug == "vacuums":
        return is_vertical_vacuum(title)
    if slug == "kettles":
        if re.search(r"термопот|заварочн|для\s+плит|эмалирован|свистк", title, re.I):
            return False
    return True


def scrape_store(
    categories: list[str] | None = None,
    *,
    max_per_cat: int | None = None,
    delay_s: float = 0.30,
    workers: int = 3,
    out_dir: Path = DATA_DIR,
) -> dict[str, Any]:
    targets = [c for c in (categories or ALL_CATEGORIES) if c in CATEGORY_SOURCES]
    client = PoliteClient(STORE_NAME, delay_s=delay_s)
    catalog_cache: dict[str, list[dict[str, Any]]] = {}
    summary: dict[str, Any] = {"store": STORE_NAME, "categories": {}, "blocked": False}

    def fetch_catalog(cat_path: str) -> list[dict[str, Any]]:
        if cat_path in catalog_cache:
            return catalog_cache[cat_path]
        collected: list[dict[str, Any]] = []
        seen: set[str] = set()
        page = 1
        while page <= 40:
            url = f"{BASE_URL}{cat_path}" + (f"?PAGEN_1={page}" if page > 1 else "")
            html = client.get_text(url)
            if not html:
                break
            avail_items, total_cards, has_next = parse_catalog_page(html, page)
            if total_cards == 0 or not avail_items:
                break
            added = 0
            for it in avail_items:
                iid = it["item_id"]
                if iid in seen:
                    continue
                seen.add(iid)
                collected.append(it)
                added += 1
            if added == 0 or (not has_next and len(avail_items) < total_cards):
                break
            if not has_next:
                break
            page += 1
        catalog_cache[cat_path] = collected
        return collected

    try:
        for slug in targets:
            out_path = raw_path_for(PREFIX, slug, out_dir)
            done = load_existing_ids(out_path)
            min_price = CATEGORY_MIN_PRICE.get(slug, 1000)
            candidates: list[tuple[dict[str, Any], str]] = []
            seen_ids: set[str] = set()
            for cat_path, subcat in CATEGORY_SOURCES[slug]:
                for it in fetch_catalog(cat_path):
                    iid = it["item_id"]
                    if iid in seen_ids:
                        continue
                    if is_markdown_or_used(iid, f"{it['title']} {it.get('href', '')}"):
                        continue
                    if not _passes_slug_filter(slug, it["title"], min_price, it["price"]):
                        continue
                    seen_ids.add(iid)
                    candidates.append((it, subcat))

            if max_per_cat is not None:
                candidates = candidates[:max_per_cat]

            pending: list[tuple[dict[str, Any], str]] = []
            skipped_cached = 0
            for it, subcat in candidates:
                rid = f"sh_{it['item_id']}"
                if rid in done:
                    skipped_cached += 1
                    continue
                pending.append((it, subcat))

            def _fetch_one(it: dict[str, Any], subcat: str) -> dict[str, Any] | None:
                p_html = client.get_text(f"{BASE_URL}{it['href']}")
                if not p_html:
                    return None
                rec = parse_product_page(p_html, it, slug=slug, subcat=subcat)
                if rec:
                    append_record(out_path, rec)
                return rec

            recs = fetch_products_concurrent(pending, _fetch_one, workers=workers)
            fetched = len(recs)
            for r in recs:
                done.add(r["id"])

            total_u, stock_ok = compact_jsonl(out_path)
            summary["categories"][slug] = {
                "candidates": len(candidates),
                "fetched": fetched,
                "cached": skipped_cached,
                "total": total_u,
                "in_stock_ok": stock_ok,
            }
            print(
                f"[{STORE_NAME}] {slug:14s}: cand={len(candidates):4d} new={fetched:4d} "
                f"cached={skipped_cached:4d} saved_ok={stock_ok:4d}",
                flush=True,
            )
    except BlockedError as exc:
        summary["blocked"] = True
        summary["error"] = str(exc)
        print(f"[{STORE_NAME}] STOPPED (anti-bot/403, no bypass): {exc}", flush=True)

    summary["requests"] = client.requests_made
    summary["errors"] = client.errors
    return summary

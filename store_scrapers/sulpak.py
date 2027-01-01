"""Polite Sulpak.kz scraper using public catalog & product HTML."""
from __future__ import annotations

import html as htmllib
import re
from pathlib import Path
from typing import Any

from .common import (
    ALL_CATEGORIES,
    BlockedError,
    CATEGORY_MIN_PRICE,
    DATA_DIR,
    PoliteClient,
    _AIO_COOLER_RE,
    _SSD_RE,
    append_record,
    compact_jsonl,
    fetch_products_concurrent,
    is_controller_or_wheel,
    is_markdown_or_used,
    load_existing_ids,
    make_record,
    parse_float,
    parse_price,
    raw_path_for,
    strip_tags,
)

BASE_URL = "https://www.sulpak.kz"
STORE_NAME = "Sulpak.kz"
PREFIX = "sulpak"

# Exact paths verified from https://www.sulpak.kz/sitemap-almaty-ru.xml
CATEGORY_SOURCES: dict[str, list[tuple[str, str]]] = {
    "monitors": [("/f/monitoriy", "")],
    "cpus": [("/f/processoriy", "")],
    "gpus": [("/f/videokartiy", "")],
    "motherboards": [("/f/materinskie_platiy", "")],
    "ram": [("/f/operativnaya_pamyat", "")],
    "ssds": [("/f/zhestkie_diski_hdd_i_ssd", "")],
    "hdds": [("/f/vnutrennie_nakopiteli_hdd", "")],
    "psu": [("/f/bloki_pitaniya", "")],
    "coolers": [("/f/sistemiy_ohlazhdeniya", "")],
    "cases": [("/f/korpusa", "")],
    "laptops": [("/f/noutbuki", "")],
    "smartphones": [("/f/smartfoniy", "")],
    "tablets": [("/f/planshetiy", "")],
    "tvs": [("/f/led_oled_televizoriy", "")],
    "tv_boxes": [("/f/mediapleeriy", "")],
    "mice": [("/f/kompyuterniye_miyshi", "")],
    "keyboards": [("/f/klaviaturiy", "")],
    "headphones": [("/f/naushniki", "")],
    "controllers": [("/f/igroviye_manipulyatoriy", "")],
    "fridges": [("/f/holodilniki", "")],
    "washers": [("/f/stiralniye_mashiniy", "")],
    "vacuums": [("/f/vertikalniye_piylesosiy", "")],
    "robot_vacuums": [("/f/robotiy_piylesosiy", "")],
    "coffee": [
        ("/f/kofemashiniy", "Автоматическая"),
        ("/f/kofevarki_espresso", "Рожковая"),
    ],
    "kettles": [("/f/elektrochajniki", "")],
    "meat_grinders": [("/f/myasorubki", "")],
}

_CARD_RE = re.compile(r'<div[^>]+class="product__item product__item-js[^"]*"[^>]*>', re.S)
_ATTR_RE = re.compile(r'data-(name|code|price|brand)="([^"]*)"')
_PROD_HREF_RE = re.compile(r'href="(/g/[^"#?]+)"')
_OLD_PRICE_RE = re.compile(r'class="[^"]*(?:old-price|price-old|old_price|price__old)[^"]*"[^>]*>(.*?)</', re.S | re.I)
_CHAR_PAIR_RE = re.compile(
    r'class="product__characteristics-item-title"[^>]*>(.*?)</div>\s*<div[^>]+class="product__characteristics-item-val"[^>]*>(.*?)</div>',
    re.S,
)
_REMOVE_TOOLTIP_RE = re.compile(r'<a[^>]+class="[^"]*tooltip[^"]*"[^>]*>.*?</a>', re.S | re.I)
_OOS_WORDS_RE = re.compile(r"нет\s+в\s+наличии|товар\s+распродан|уведомить\s+о\s+поступлении|закончился", re.I)


def parse_catalog_page(html: str) -> tuple[list[dict[str, Any]], int, int]:
    """Return (available_items, total_cards_on_page, max_page)."""
    matches = list(_CARD_RE.finditer(html or ""))
    items: list[dict[str, Any]] = []
    for idx, m in enumerate(matches):
        attrs = {k: htmllib.unescape(v).strip() for k, v in _ATTR_RE.findall(m.group(0))}
        code = attrs.get("code", "")
        if not code:
            continue
        start = m.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(html), start + 6500)
        chunk = html[start:end]
        if _OOS_WORDS_RE.search(chunk):
            continue
        hm = _PROD_HREF_RE.search(chunk)
        if not hm:
            continue
        price = parse_price(attrs.get("price"))
        if price <= 0:
            continue
        op = 0
        om = _OLD_PRICE_RE.search(chunk)
        if om:
            op = parse_price(strip_tags(om.group(1)))
        items.append(
            {
                "code": code,
                "title": attrs.get("name", ""),
                "brand": attrs.get("brand", ""),
                "price": price,
                "old_price": op,
                "href": hm.group(1),
            }
        )
    pnums = [int(x) for x in re.findall(r"[?&]page=(\d+)", html or "")]
    max_page = max(pnums) if pnums else 1
    return items, len(matches), max_page


def parse_product_page(html: str, fallback: dict[str, Any], *, slug: str, subcat: str = "") -> dict[str, Any] | None:
    """Parse Sulpak /g/... HTML characteristics table."""
    specs: dict[str, str] = {}
    for k_raw, v_raw in _CHAR_PAIR_RE.findall(html or ""):
        k_clean = strip_tags(_REMOVE_TOOLTIP_RE.sub("", k_raw)).rstrip(":").strip()
        v_clean = strip_tags(v_raw).strip()
        if k_clean and v_clean and k_clean not in specs:
            specs[k_clean] = v_clean

    old_price = parse_price(fallback.get("old_price"))
    if not old_price:
        om = _OLD_PRICE_RE.search(html or "")
        if om:
            old_price = parse_price(strip_tags(om.group(1)))

    # Rating/review count from product header if present
    rating = 0.0
    reviews = 0
    rm = re.search(r'itemprop="ratingValue"[^>]*content="([^"]+)"', html or "")
    if rm:
        rating = parse_float(rm.group(1))
    cm = re.search(r'itemprop="reviewCount"[^>]*content="([^"]+)"', html or "")
    if cm:
        reviews = parse_price(cm.group(1))

    title = str(fallback.get("title") or "").strip()
    if not title:
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", html or "", re.S | re.I)
        if h1:
            title = strip_tags(h1.group(1))
    href = str(fallback.get("href") or "")
    url = f"{BASE_URL}{href}" if href.startswith("/") else href
    code = str(fallback.get("code") or "").strip()
    if not code or not title:
        return None

    inferred_subcat = subcat
    if slug == "coolers" and not inferred_subcat:
        inferred_subcat = "СЖО" if _AIO_COOLER_RE.search(title) else "Воздушный"

    return make_record(
        item_id=f"su_{code}",
        store=STORE_NAME,
        title=title,
        brand=str(fallback.get("brand") or "").strip(),
        price=parse_price(fallback.get("price")),
        old_price=old_price or None,
        url=url,
        rating=rating,
        reviews=reviews,
        in_stock=True,
        subcat=inferred_subcat,
        specs_by_name=specs,
        ok=bool(specs),
        source_category=slug,
    )


def _passes_slug_filter(slug: str, title: str, min_price: int, price: int) -> bool:
    if price < min_price:
        return False
    if slug == "ssds":
        return bool(_SSD_RE.search(title or ""))
    if slug == "controllers":
        return is_controller_or_wheel(title)
    return True


def scrape_store(
    categories: list[str] | None = None,
    *,
    max_per_cat: int | None = None,
    delay_s: float = 0.35,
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
        max_page = 1
        while page <= max_page and page <= 40:
            url = f"{BASE_URL}{cat_path}" + (f"?page={page}" if page > 1 else "")
            html = client.get_text(url)
            if not html:
                break
            avail_items, total_cards, pg_max = parse_catalog_page(html)
            if pg_max > max_page:
                max_page = pg_max
            if total_cards == 0:
                break
            if not avail_items:
                # Sulpak lists in-stock items first; stop once a whole page is OOS.
                break
            added = 0
            for it in avail_items:
                cid = it["code"]
                if cid in seen:
                    continue
                seen.add(cid)
                collected.append(it)
                added += 1
            if added == 0:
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
            seen_codes: set[str] = set()
            for cat_path, subcat in CATEGORY_SOURCES[slug]:
                for it in fetch_catalog(cat_path):
                    cid = it["code"]
                    if cid in seen_codes:
                        continue
                    if is_markdown_or_used(cid, f"{it['title']} {it.get('href', '')}"):
                        continue
                    if not _passes_slug_filter(slug, it["title"], min_price, it["price"]):
                        continue
                    seen_codes.add(cid)
                    candidates.append((it, subcat))

            if max_per_cat is not None:
                candidates = candidates[:max_per_cat]

            pending: list[tuple[dict[str, Any], str]] = []
            skipped_cached = 0
            for it, subcat in candidates:
                rid = f"su_{it['code']}"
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

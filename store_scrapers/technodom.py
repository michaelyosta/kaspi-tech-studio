"""Polite Technodom.kz scraper using public SSR __NEXT_DATA__ JSON."""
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
    is_controller_or_wheel,
    is_markdown_or_used,
    is_robot_vacuum,
    is_vertical_vacuum,
    load_existing_ids,
    make_record,
    parse_float,
    parse_price,
    raw_path_for,
)

BASE_URL = "https://www.technodom.kz"
STORE_NAME = "Technodom.kz"
PREFIX = "technodom"

# Exact paths verified from https://www.technodom.kz/astana/categories-server-sitemap.xml
CATEGORY_SOURCES: dict[str, list[tuple[str, str]]] = {
    "monitors": [("/catalog/noutbuki-i-komp-jutery/komp-jutery-i-monitory/monitory", "")],
    "cpus": [("/catalog/noutbuki-i-komp-jutery/komplektujuschie/processory", "")],
    "gpus": [("/catalog/noutbuki-i-komp-jutery/komplektujuschie/videokarty", "")],
    "motherboards": [("/catalog/noutbuki-i-komp-jutery/komplektujuschie/materinskie-platy", "")],
    "ram": [("/catalog/noutbuki-i-komp-jutery/komplektujuschie/operativnaja-pamjat", "")],
    "ssds": [("/catalog/noutbuki-i-komp-jutery/komplektujuschie/ssd-diski", "")],
    "psu": [("/catalog/noutbuki-i-komp-jutery/komplektujuschie/bloki-pitanija", "")],
    "coolers": [
        ("/catalog/noutbuki-i-komp-jutery/komplektujuschie/kulery-dlja-processorov", "Воздушный"),
        ("/catalog/noutbuki-i-komp-jutery/komplektujuschie/sistemy-zhidkostnogo-ohlazhdenija", "СЖО"),
    ],
    "cases": [("/catalog/noutbuki-i-komp-jutery/komplektujuschie/kejsy", "")],
    "laptops": [("/catalog/noutbuki-i-komp-jutery/noutbuki-i-aksessuary/noutbuki", "")],
    "smartphones": [("/catalog/smartfony-i-gadzhety/smartfony-i-telefony/smartfony", "")],
    "tablets": [("/catalog/smartfony-i-gadzhety/planshety-i-jelektronnye-knigi/planshety", "")],
    "tvs": [("/catalog/tv-audio-foto-video/televizory/led-televizory", "")],
    "tv_boxes": [("/catalog/tv-audio-foto-video/aksessuary-dlja-televizorov/mediapleery", "")],
    "mice": [("/catalog/noutbuki-i-komp-jutery/komp-juternye-aksessuary/myshi", "")],
    "keyboards": [("/catalog/noutbuki-i-komp-jutery/komp-juternye-aksessuary/klaviatury", "")],
    "headphones": [("/catalog/smartfony-i-gadzhety/naushniki/vse-naushniki", "")],
    "controllers": [("/catalog/vsjo-dlja-gejmerov/aksessuary-dlja-igr/igrovye-aksessuary", "")],
    "fridges": [("/catalog/bytovaja-tehnika/hranenie-produktov-i-napitkov/holodil-niki", "")],
    "washers": [("/catalog/bytovaja-tehnika/uhod-za-odezhdoj/stiral-nye-mashiny", "")],
    "vacuums": [("/catalog/bytovaja-tehnika/uhod-za-domom/pylesosy", "")],
    "robot_vacuums": [("/catalog/bytovaja-tehnika/uhod-za-domom/pylesosy", "")],
    "coffee": [
        ("/catalog/tehnika-dlja-kuhni/prigotovlenie-kofe/kofemashiny", "Автоматическая"),
        ("/catalog/tehnika-dlja-kuhni/prigotovlenie-kofe/kofevarki", ""),
    ],
    "kettles": [("/catalog/tehnika-dlja-kuhni/prigotovlenie-napitkov/jelektricheskie-chajniki", "")],
    "meat_grinders": [("/catalog/tehnika-dlja-kuhni/obrabotka-produktov/mjasorubki", "")],
}

_NEXT_DATA_RE = re.compile(r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', re.S)


def extract_next_data(html: str) -> dict[str, Any] | None:
    m = _NEXT_DATA_RE.search(html or "")
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def parse_catalog_page(html: str) -> tuple[list[dict[str, Any]], int, int]:
    """Return (items, current_page, total_pages) from Technodom catalog HTML."""
    nd = extract_next_data(html)
    if not nd:
        return [], 1, 1
    pl = (
        nd.get("props", {})
        .get("pageProps", {})
        .get("initialState", {})
        .get("productList", {})
    )
    items = pl.get("items") or []
    pg = pl.get("paginationData") or {}
    cur = int(pg.get("currentPage") or 1)
    tot = int(pg.get("totalPages") or 1)
    return [x for x in items if isinstance(x, dict)], cur, max(1, tot)


def parse_product_page(html: str, fallback: dict[str, Any], *, slug: str, subcat: str = "") -> dict[str, Any] | None:
    """Parse Technodom /p/<uri> SSR JSON into normalized record."""
    nd = extract_next_data(html)
    if not nd:
        return None
    pinfo = (
        nd.get("props", {})
        .get("pageProps", {})
        .get("initialState", {})
        .get("productInfoStore", {})
        .get("productInfo", {})
    )
    if not isinstance(pinfo, dict) or not pinfo:
        return None

    sku = str(pinfo.get("sku") or fallback.get("sku") or "").strip()
    if not sku:
        return None
    title = str(pinfo.get("title") or fallback.get("title") or "").strip()
    brand_raw = pinfo.get("brand") or fallback.get("brand") or ""
    if isinstance(brand_raw, dict):
        brand = str(brand_raw.get("title") or brand_raw.get("name") or "").strip()
    else:
        brand = str(brand_raw).strip()
    price = parse_price(pinfo.get("price")) or parse_price(fallback.get("price"))
    old_price = parse_price(pinfo.get("oldPrice")) or parse_price(fallback.get("oldPrice"))
    is_avail = pinfo.get("isAvailable")
    in_stock = (is_avail is not False) and (price > 0)
    uri = str(pinfo.get("uri") or fallback.get("uri") or "").strip()
    url = f"{BASE_URL}/p/{uri}" if uri else ""
    rating = parse_float(pinfo.get("rating") if pinfo.get("rating") is not None else fallback.get("rating"))
    if rating > 5.0:
        rating = min(5.0, rating / 20.0)
    reviews = int(parse_price(pinfo.get("reviews") if pinfo.get("reviews") is not None else fallback.get("reviews")))

    specs: dict[str, str] = {}
    for grp in (pinfo.get("attributes") or []):
        if not isinstance(grp, dict):
            continue
        for it in (grp.get("items") or []):
            if not isinstance(it, dict):
                continue
            k = str(it.get("title") or "").strip().rstrip(":")
            v = str(it.get("value") or "").strip()
            if k and v and k not in specs:
                specs[k] = v
    if not specs:
        for ch in (pinfo.get("characteristics") or []):
            if isinstance(ch, dict):
                k = str(ch.get("title") or ch.get("name") or "").strip().rstrip(":")
                v = str(ch.get("value") or "").strip()
                if k and v and k not in specs:
                    specs[k] = v

    return make_record(
        item_id=f"td_{sku}",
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
    if slug == "controllers":
        return is_controller_or_wheel(title)
    if slug == "robot_vacuums":
        return is_robot_vacuum(title)
    if slug == "vacuums":
        return is_vertical_vacuum(title)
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
        total_pages = 1
        while page <= total_pages and page <= 45:
            url = f"{BASE_URL}{cat_path}" + (f"?page={page}" if page > 1 else "")
            html = client.get_text(url)
            if not html:
                break
            items, cur, tot = parse_catalog_page(html)
            if page == 1:
                total_pages = tot
            if not items:
                break
            added = 0
            for it in items:
                sku = str(it.get("sku") or "").strip()
                if not sku or sku in seen:
                    continue
                seen.add(sku)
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
            seen_sku: set[str] = set()
            for cat_path, subcat in CATEGORY_SOURCES[slug]:
                for it in fetch_catalog(cat_path):
                    sku = str(it.get("sku") or "").strip()
                    uri = str(it.get("uri") or "").strip()
                    if not sku or not uri or sku in seen_sku:
                        continue
                    price = parse_price(it.get("price"))
                    title = str(it.get("title") or "").strip()
                    if is_markdown_or_used(sku, f"{title} {uri}"):
                        continue
                    if not _passes_slug_filter(slug, title, min_price, price):
                        continue
                    seen_sku.add(sku)
                    candidates.append((it, subcat))

            if max_per_cat is not None:
                candidates = candidates[:max_per_cat]

            pending: list[tuple[dict[str, Any], str]] = []
            skipped_cached = 0
            for it, subcat in candidates:
                rid = f"td_{str(it.get('sku')).strip()}"
                if rid in done:
                    skipped_cached += 1
                    continue
                pending.append((it, subcat))

            def _fetch_one(it: dict[str, Any], subcat: str) -> dict[str, Any] | None:
                p_html = client.get_text(f"{BASE_URL}/p/{it['uri']}")
                if not p_html:
                    return None
                rec = parse_product_page(p_html, it, slug=slug, subcat=subcat)
                if rec:
                    append_record(out_path, rec)
                return rec

            recs = fetch_products_concurrent(pending, _fetch_one, workers=workers)
            fetched = len(recs)
            ok_specs = sum(1 for r in recs if r["in_stock"] and r["specs_by_name"])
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

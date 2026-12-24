import asyncio
import json
import os
import time
from typing import Any

import aiohttp

CATALOG_URL = (
    "https://kaspi.kz/yml/product-view/pl/results"
    "?page={page}"
    "&q=%3Acategory%3AMonitors%3AavailableInZones%3AMagnum_ZONE1"
    "&text&sort=price-asc&qs&ui=d&i=-1&c=750000000"
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://kaspi.kz/shop/c/monitors/",
}

CATALOG_CACHE = "kaspi_catalog_raw.json"
PRODUCTS_CACHE = "kaspi_monitors_raw.jsonl"

SPEC_CODES = {
    "monitors*display diagonal": "diagonal_raw",
    "monitors*display resolution": "resolution_raw",
    "monitors*lcd type": "matrix_type_raw",
    "monitors*max frequency": "refresh_rate_raw",
    "monitors*brightness": "brightness_raw",
    "monitors*contrast ratio": "contrast_raw",
    "monitors*response time": "response_time_raw",
    "monitors*inputs #filter#": "inputs_raw",
    "monitors*interfaces": "interfaces_raw",
    "monitors*height adjustment": "height_adj_raw",
    "monitors*90 degrees rotation": "pivot_90_raw",
    "monitors*curved screen": "curved_raw",
    "monitors*gaming monitor": "gaming_raw",
    "monitors*portable": "portable_raw",
    "monitors*aspect ratio": "aspect_ratio_raw",
    "monitors*wall mount": "wall_mount_raw",
    "monitors*dynamic screen refresh technology": "sync_tech_raw",
    "monitors*additionally": "additionally_raw",
}


async def fetch_catalog_page(
    session: aiohttp.ClientSession, page: int, sem: asyncio.Semaphore
) -> list[dict[str, Any]]:
    url = CATALOG_URL.format(page=page)
    headers = dict(HEADERS)
    headers["Accept"] = "application/json, text/*"
    async with sem:
        for attempt in range(5):
            try:
                async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        return data.get("data", [])
                    elif resp.status in (429, 500, 502, 503, 504):
                        await asyncio.sleep(1.5 * (attempt + 1))
                    else:
                        return []
            except Exception:
                await asyncio.sleep(1.0 * (attempt + 1))
    return []


async def fetch_all_catalog(session: aiohttp.ClientSession) -> list[dict[str, Any]]:
    if os.path.exists(CATALOG_CACHE):
        with open(CATALOG_CACHE, "r", encoding="utf-8") as f:
            cached = json.load(f)
        if cached:
            print(f"Loaded {len(cached)} catalog items from {CATALOG_CACHE}")
            return cached

    sem = asyncio.Semaphore(15)
    # Fetch pages in batches of 30 until an empty page is encountered
    all_items: dict[str, dict[str, Any]] = {}
    page = 1
    while True:
        batch_pages = list(range(page, page + 30))
        results = await asyncio.gather(
            *(fetch_catalog_page(session, p, sem) for p in batch_pages)
        )
        got_any = False
        empty_seen = False
        for p, items in zip(batch_pages, results):
            if not items:
                empty_seen = True
                continue
            got_any = True
            for it in items:
                pid = str(it.get("id"))
                if pid not in all_items:
                    all_items[pid] = {
                        "id": pid,
                        "title": it.get("title"),
                        "brand": it.get("brand"),
                        "price": it.get("unitPrice"),
                        "sale_price": it.get("unitSalePrice"),
                        "shop_link": it.get("shopLink"),
                        "url": f"https://kaspi.kz/shop{it.get('shopLink', '')}",
                        "rating": it.get("rating"),
                        "reviews_count": it.get("reviewsQuantity"),
                    }
        print(f"Catalog pages {batch_pages[0]}-{batch_pages[-1]}: total unique={len(all_items)}")
        if not got_any or empty_seen:
            break
        page += 30

    items_list = list(all_items.values())
    with open(CATALOG_CACHE, "w", encoding="utf-8") as f:
        json.dump(items_list, f, ensure_ascii=False, indent=2)
    print(f"Saved {len(items_list)} unique monitors to {CATALOG_CACHE}")
    return items_list


def extract_specs_from_html(html: str) -> dict[str, Any]:
    marker = "BACKEND.components.item = "
    idx = html.find(marker)
    if idx == -1:
        return {}
    start = idx + len(marker)
    dec = json.JSONDecoder()
    try:
        obj, _ = dec.raw_decode(html, start)
    except Exception:
        return {}

    specs: dict[str, Any] = {}
    for group in obj.get("specifications", []):
        for feat in group.get("features", []):
            code = feat.get("code", "")
            vals = [str(v.get("value", "")).strip() for v in feat.get("featureValues", []) if v.get("value") is not None]
            val_str = ", ".join(vals) if vals else None
            if code in SPEC_CODES:
                specs[SPEC_CODES[code]] = val_str
            # Also catch tilt / swivel if present
            name_low = (feat.get("name") or "").lower()
            if "наклон" in name_low and "tilt_raw" not in specs:
                specs["tilt_raw"] = val_str
            elif "поворот" in name_low and "90" not in name_low and "swivel_raw" not in specs:
                specs["swivel_raw"] = val_str
    return specs


async def fetch_product_specs(
    session: aiohttp.ClientSession,
    item: dict[str, Any],
    sem: asyncio.Semaphore,
) -> dict[str, Any]:
    url = item["url"]
    async with sem:
        for attempt in range(4):
            try:
                async with session.get(url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=25)) as resp:
                    if resp.status == 200:
                        html = await resp.text()
                        specs = extract_specs_from_html(html)
                        out = dict(item)
                        out.update(specs)
                        out["_ok"] = bool(specs)
                        return out
                    elif resp.status in (429, 500, 502, 503, 504):
                        await asyncio.sleep(1.5 * (attempt + 1))
                    else:
                        out = dict(item)
                        out["_ok"] = False
                        out["_status"] = resp.status
                        return out
            except Exception as e:
                await asyncio.sleep(1.0 * (attempt + 1))
    out = dict(item)
    out["_ok"] = False
    return out


async def main():
    t0 = time.time()
    connector = aiohttp.TCPConnector(limit=30, ttl_dns_cache=300)
    async with aiohttp.ClientSession(connector=connector) as session:
        catalog = await fetch_all_catalog(session)

        # Load already scraped IDs
        done_ids: set[str] = set()
        if os.path.exists(PRODUCTS_CACHE):
            with open(PRODUCTS_CACHE, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        rec = json.loads(line)
                        if rec.get("_ok"):
                            done_ids.add(str(rec["id"]))

        todo = [it for it in catalog if str(it["id"]) not in done_ids]
        print(f"Already scraped: {len(done_ids)}, remaining: {len(todo)}")

        sem = asyncio.Semaphore(25)
        batch_size = 100
        ok_count = len(done_ids)
        fail_count = 0

        with open(PRODUCTS_CACHE, "a", encoding="utf-8") as out_f:
            for i in range(0, len(todo), batch_size):
                batch = todo[i : i + batch_size]
                results = await asyncio.gather(
                    *(fetch_product_specs(session, it, sem) for it in batch)
                )
                for rec in results:
                    if rec.get("_ok"):
                        ok_count += 1
                    else:
                        fail_count += 1
                    out_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                out_f.flush()
                elapsed = time.time() - t0
                print(
                    f"Progress: {min(i + batch_size, len(todo))}/{len(todo)} "
                    f"(ok={ok_count}, fail={fail_count}, elapsed={elapsed:.1f}s)"
                )

    print(f"Done in {time.time() - t0:.1f}s. Total ok={ok_count}, fail={fail_count}")


if __name__ == "__main__":
    asyncio.run(main())

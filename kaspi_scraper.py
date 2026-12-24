import asyncio
import json
import os
import re
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiohttp

from domain_analyzers import (
    MICE_BRANDS, KB_BRANDS, AUDIO_BRANDS, CTRL_BRANDS, PHONE_BRANDS, TABLET_BRANDS,
    CPU_BRANDS, GPU_BRANDS, SSD_BRANDS, HDD_BRANDS, MB_BRANDS, RAM_BRANDS,
    PSU_BRANDS, COOLER_BRANDS, CASE_BRANDS,
)

DATA_DIR = Path("data")
DATA_DIR.mkdir(exist_ok=True)

CATEGORIES: dict[str, dict[str, Any]] = {
    "controllers":  {"kaspi": "Controllers",  "min_price": 4000,  "mid_price": 15000,  "brands": CTRL_BRANDS,   "label": "Геймпады"},
    "tablets":      {"kaspi": "Tablets",      "min_price": 25000, "mid_price": 80000,  "brands": TABLET_BRANDS, "label": "Планшеты"},
    "smartphones":  {"kaspi": "Smartphones",  "min_price": 25000, "mid_price": 100000, "brands": PHONE_BRANDS,  "label": "Смартфоны"},
    "keyboards":    {"kaspi": "Keyboards",    "min_price": 5000,  "mid_price": 20000,  "brands": KB_BRANDS,     "label": "Клавиатуры"},
    "mice":         {"kaspi": "Mice",         "min_price": 3000,  "mid_price": 15000,  "brands": MICE_BRANDS,   "label": "Мышки"},
    "headphones":   {"kaspi": "Headphones",   "min_price": 5000,  "mid_price": 25000,  "brands": AUDIO_BRANDS,  "label": "Наушники"},
    "cpus":         {"kaspi": "CPUs",         "min_price": 1000,  "mid_price": 1000,   "brands": CPU_BRANDS,    "label": "Процессоры"},
    "gpus":         {"kaspi": "Videocards",   "min_price": 10000, "mid_price": 10000,  "brands": GPU_BRANDS,    "label": "Видеокарты"},
    "ssds":         {"kaspi": "Hard drives",  "min_price": 4000,  "mid_price": 4000,   "brands": SSD_BRANDS,    "label": "SSD-накопители", "extra_q": ":Hard drives*Type:SSD"},
    "hdds":         {"kaspi": "Hard drives",  "min_price": 4000,  "mid_price": 4000,   "brands": HDD_BRANDS,    "label": "Жёсткие диски (HDD)", "extra_q": ":Hard drives*Type:HDD"},
    "motherboards": {"kaspi": "Motherboards", "min_price": 10000, "mid_price": 10000,  "brands": MB_BRANDS,     "label": "Материнские платы"},
    "ram":          {"kaspi": "RAM",               "min_price": 4000,  "mid_price": 4000,   "brands": RAM_BRANDS,    "label": "Оперативная память"},
    "psu":          {"kaspi": "Power supplies",    "min_price": 6000,  "mid_price": 15000,  "brands": PSU_BRANDS,    "label": "Блоки питания"},
    "air_coolers":  {"kaspi": "CPU Air Cooler",    "min_price": 3000,  "mid_price": 8000,   "brands": COOLER_BRANDS, "label": "Воздушные кулеры"},
    "aio_coolers":  {"kaspi": "CPU Liquid Cooler", "min_price": 15000, "mid_price": 15000,  "brands": COOLER_BRANDS, "label": "СЖО (Водянка)"},
    "cases":        {"kaspi": "Computer cases",    "min_price": 10000, "mid_price": 30000,  "brands": CASE_BRANDS,   "label": "Корпуса"},
}

JSON_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/*",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://kaspi.kz/shop/",
}

HTML_HEADERS = {
    **JSON_HEADERS,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

COLOR_WORDS_RE = re.compile(
    r"\b("
    r"черный|чёрный|черная|белый|белая|серый|серая|серебристый|серебристая|синий|синяя|"
    r"голубой|красный|красная|розовый|розовая|золотой|золотистый|зеленый|зелёный|зеленая|"
    r"фиолетовый|фиолетовая|оранжевый|оранжевая|желтый|жёлтый|бежевый|коричневый|бирюзовый|"
    r"бордовый|лавандовый|мятный|графитовый|титановый|темно-серый|темно-синий|светло-серый|"
    r"светло-голубой|темно-зеленый|коралловый|пурпурный|сиреневый|бронзовый|медный|мультиколор|"
    r"разноцветный|прозрачный|хаки|шампань|кремовый|персиковый|изумрудный|вишневый|песочный|"
    r"black|white|silver|grey|gray|blue|pink|gold|green|purple|orange|red|yellow|beige|titanium|graphite"
    r")(?!\s*(?:switch|switches|свитч|переключат))\b",
    re.IGNORECASE,
)


def parse_bucket_bounds(facet_id: str) -> tuple[int, int]:
    """Parse Kaspi price facet like ':price:10 000 - 49 999 т' into (lo, hi)."""
    s = facet_id.replace("\xa0", " ").lower()
    nums = [int(x.replace(" ", "")) for x in re.findall(r"\d[\d ]*", s)]
    if "до" in s and nums:
        return 0, nums[0]
    if "более" in s and nums:
        return nums[0], 999_999_999
    if len(nums) >= 2:
        return nums[0], nums[1]
    return 0, 999_999_999


async def fetch_json(session: aiohttp.ClientSession, url: str, sem: asyncio.Semaphore) -> dict[str, Any] | None:
    async with sem:
        for attempt in range(5):
            try:
                async with session.get(url, headers=JSON_HEADERS, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                    if resp.status == 200:
                        return await resp.json(content_type=None)
                    if resp.status in (429, 500, 502, 503, 504):
                        await asyncio.sleep(1.2 * (attempt + 1))
                    else:
                        return None
            except Exception:
                await asyncio.sleep(1.0 * (attempt + 1))
    return None


async def fetch_price_buckets(session: aiohttp.ClientSession, kaspi_cat: str, sem: asyncio.Semaphore, extra_q: str = "") -> list[dict[str, Any]]:
    q = urllib.parse.quote(f":category:{kaspi_cat}{extra_q}:availableInZones:Magnum_ZONE1", safe="")
    url = f"https://kaspi.kz/yml/product-view/pl/filters?q={q}&text&all=false&fl=true&ui=d&i=-1&c=750000000"
    data = await fetch_json(session, url, sem)
    if not data:
        return []
    for flt in data.get("data", {}).get("filters", []):
        if str(flt.get("id", "")).lower() == "price":
            buckets = []
            for row in flt.get("rows", []):
                fid = row.get("id", "")
                cnt = int(row.get("count") or 0)
                lo, hi = parse_bucket_bounds(fid)
                if cnt > 0:
                    buckets.append({"id": fid, "title": row.get("title"), "count": cnt, "lo": lo, "hi": hi})
            return buckets
    return []


async def fetch_bucket_items(
    session: aiohttp.ClientSession,
    kaspi_cat: str,
    bucket: dict[str, Any],
    min_price: int,
    sem: asyncio.Semaphore,
    extra_q: str = "",
) -> list[dict[str, Any]]:
    """Fetch all items in a Kaspi price bucket, avoiding the 300-page pagination cap."""
    fid = bucket["id"]
    cnt = bucket["count"]
    lo, hi = bucket["lo"], bucket["hi"]
    q_raw = f":category:{kaspi_cat}{extra_q}{fid}:availableInZones:Magnum_ZONE1"
    q_enc = urllib.parse.quote(q_raw, safe="")

    # Choose sort passes:
    # - If bucket starts below min_price, scan price-desc and stop when price < min_price!
    # - If bucket has > 3000 items, scan BOTH price-asc and price-desc to guarantee 100% coverage!
    if lo < min_price:
        passes = [("price-desc", True)]
    elif cnt > 3000:
        passes = [("price-asc", False), ("price-desc", False)]
    else:
        passes = [("price-asc", False)]

    collected: dict[str, dict[str, Any]] = {}
    for sort_mode, stop_below_min in passes:
        page = 0
        batch_sz = 20
        while page < 301:
            batch_pages = list(range(page, min(page + batch_sz, 301)))
            urls = [
                f"https://kaspi.kz/yml/product-view/pl/results?page={p}&q={q_enc}&text&sort={sort_mode}&qs&ui=d&i=-1&c=750000000"
                for p in batch_pages
            ]
            results = await asyncio.gather(*(fetch_json(session, u, sem) for u in urls))
            stop = False
            net_fails = 0
            for res in results:
                if res is None:
                    net_fails += 1
                    continue
                items = res.get("data", [])
                if not items:
                    stop = True
                    continue
                for it in items:
                    price = it.get("unitPrice") or 0
                    if stop_below_min and price < min_price:
                        stop = True
                        continue
                    if price < min_price:
                        continue
                    pid = str(it.get("id"))
                    if pid not in collected:
                        collected[pid] = {
                            "id": pid,
                            "title": it.get("title"),
                            "brand": it.get("brand"),
                            "price": price,
                            "sale_price": it.get("unitSalePrice"),
                            "shop_link": it.get("shopLink"),
                            "url": f"https://kaspi.kz/shop{it.get('shopLink', '')}",
                            "rating": it.get("rating"),
                            "reviews_count": it.get("reviewsQuantity"),
                        }
            if net_fails == len(results):
                break
            if stop:
                break
            page += batch_sz
    return list(collected.values())


def collapse_color_variants(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Collapse exact color-only variants of the same SKU before HTML spec fetching.
    Keeps the cheapest listing (for honest Pareto) while aggregating total reviews
    and best rating across color variants so popular models aren't penalized!
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        title = str(it.get("title") or "")
        brand = str(it.get("brand") or "").strip().lower()
        # Strip pure color tokens, normalize whitespace
        base = COLOR_WORDS_RE.sub(" ", title)
        base = re.sub(r"\s+", " ", base).strip().lower()
        key = f"{brand}||{base}" if (brand and brand != "без бренда" and len(base) >= 6) else f"id||{it['id']}"
        groups.setdefault(key, []).append(it)

    kept = []
    for grp in groups.values():
        grp.sort(key=lambda x: (x.get("price") or 999_999_999, -(x.get("reviews_count") or 0)))
        primary = dict(grp[0])
        if len(grp) > 1:
            # Keep only siblings within 45% price of cheapest (guard against misnamed higher-tier variants)
            p0 = primary.get("price") or 1
            siblings = [g for g in grp if (g.get("price") or 0) <= p0 * 1.45]
            outliers = [g for g in grp if (g.get("price") or 0) > p0 * 1.45]

            total_rev = sum(int(g.get("reviews_count") or 0) for g in siblings)
            weighted_rat_num = sum(float(g.get("rating") or 0) * int(g.get("reviews_count") or 0) for g in siblings)
            best_rat = round(weighted_rat_num / total_rev, 2) if total_rev > 0 else primary.get("rating")
            primary["reviews_count_own"] = primary.get("reviews_count")
            primary["reviews_count"] = total_rev
            primary["rating"] = best_rat
            primary["color_variants"] = len(siblings)
            kept.append(primary)
            for o in outliers:
                o_copy = dict(o)
                o_copy["color_variants"] = 1
                kept.append(o_copy)
        else:
            primary["color_variants"] = 1
            kept.append(primary)
    kept.sort(key=lambda x: x.get("price") or 0)
    return kept


def extract_all_specs_from_html(html: str) -> tuple[dict[str, str], dict[str, str]]:
    marker = "BACKEND.components.item = "
    idx = html.find(marker)
    if idx == -1:
        return {}, {}
    try:
        obj, _ = json.JSONDecoder().raw_decode(html, idx + len(marker))
    except Exception:
        return {}, {}

    by_code: dict[str, str] = {}
    by_name: dict[str, str] = {}
    for group in obj.get("specifications", []):
        for feat in group.get("features", []):
            code = str(feat.get("code") or "").strip()
            name = str(feat.get("name") or "").strip()
            vals = [str(v.get("value", "")).strip() for v in feat.get("featureValues", []) if v.get("value") is not None]
            val_str = ", ".join(v for v in vals if v)
            if not val_str:
                continue
            if code:
                by_code[code] = val_str
            if name and name not in by_name:
                by_name[name] = val_str
    return by_code, by_name


async def fetch_product_specs(
    session: aiohttp.ClientSession,
    item: dict[str, Any],
) -> dict[str, Any]:
    url = item["url"]
    timeout = aiohttp.ClientTimeout(connect=6, sock_read=10, total=16)
    for attempt in range(3):
        try:
            async with session.get(url, headers=HTML_HEADERS, timeout=timeout) as resp:
                if resp.status == 200:
                    html = await resp.text()
                    by_code, by_name = extract_all_specs_from_html(html)
                    out = dict(item)
                    out["specs"] = by_code
                    out["specs_by_name"] = by_name
                    out["_ok"] = bool(by_code or by_name)
                    return out
                if resp.status in (429, 500, 502, 503, 504):
                    await asyncio.sleep(2.0 * (attempt + 1))
                else:
                    out = dict(item)
                    out["_ok"] = False
                    out["_status"] = resp.status
                    return out
        except Exception:
            await asyncio.sleep(1.5 * (attempt + 1))
    out = dict(item)
    out["_ok"] = False
    return out


def sync_catalog_prices(
    raw_path: Path,
    catalog_all: list[dict[str, Any]],
    targets: list[dict[str, Any]] | None = None,
    now_iso: str | None = None,
    allow_mass_delist: bool = False,
) -> dict[str, int]:
    """
    Synchronize fresh catalog prices, ratings, reviews, and availability into existing raw HTML records
    without re-fetching unchanged HTML specification pages.
    Refuses empty catalogs or mass-delisting outages to prevent wiping existing raw data.
    """
    if not raw_path.exists():
        return {"total": 0, "updated": 0, "price_changed": 0, "delisted": 0}
    if not catalog_all:
        raise ValueError(f"Refusing to sync empty catalog into {raw_path} — would mark all items out of stock")

    ts = now_iso or datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
    cat_by_id: dict[str, dict[str, Any]] = {str(it["id"]): it for it in catalog_all if it.get("id") is not None}
    if not cat_by_id:
        raise ValueError(f"Catalog has no valid item IDs — refusing to sync into {raw_path}")
    # Preserve aggregated color-variant ratings & review totals instead of clobbering them with single-color raw values!
    collapsed_src = targets if targets is not None else collapse_color_variants(catalog_all)
    agg_by_id: dict[str, dict[str, Any]] = {
        str(it["id"]): it for it in collapsed_src if it.get("id") is not None
    }

    # Deduplicate existing raw lines, preferring _ok=True and latest entry (crash-safe on truncated lines)
    recs: dict[str, dict[str, Any]] = {}
    with open(raw_path, "r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                print(f"[sync] Warning: skipping truncated JSONL line {lineno} in {raw_path}", flush=True)
                continue
            pid = str(r["id"])
            prev = recs.get(pid)
            if prev is None or (r.get("_ok") and not prev.get("_ok")) or (r.get("_ok") == prev.get("_ok")):
                recs[pid] = r

    prev_in_stock = sum(1 for r in recs.values() if r.get("in_stock", True) is not False)
    matched_now = sum(1 for pid in recs if pid in cat_by_id)
    if not allow_mass_delist and prev_in_stock >= 10 and matched_now < max(1, int(prev_in_stock * 0.25)):
        raise ValueError(
            f"Safety abort: catalog sync would delist {prev_in_stock - matched_now}/{prev_in_stock} active items "
            f"in {raw_path} (only {matched_now} matched). Likely Kaspi outage/rate-limit."
        )

    updated = 0
    price_changed = 0
    delisted = 0
    for pid, r in recs.items():
        fresh = cat_by_id.get(pid)
        if fresh is not None:
            agg = agg_by_id.get(pid)
            old_p = int(r.get("price") or 0)
            new_p = int((agg.get("price") if agg and agg.get("price") else fresh.get("price")) or old_p)
            if new_p > 0 and new_p != old_p:
                r["price"] = new_p
                price_changed += 1
            elif new_p > 0:
                r["price"] = new_p
            rat_src = agg if (agg and agg.get("rating") is not None) else fresh
            rev_src = agg if (agg and agg.get("reviews_count") is not None) else fresh
            if rat_src.get("rating") is not None:
                r["rating"] = rat_src["rating"]
            if rev_src.get("reviews_count") is not None:
                r["reviews_count"] = rev_src["reviews_count"]
            if agg and agg.get("reviews_count_own") is not None:
                r["reviews_count_own"] = agg["reviews_count_own"]
            if fresh.get("url"):
                r["url"] = fresh["url"]
            if fresh.get("title"):
                r["title"] = fresh["title"]
            if agg and agg.get("color_variants") is not None:
                r["color_variants"] = int(agg["color_variants"])
            r["in_stock"] = True
            r["price_updated_at"] = ts
            updated += 1
        else:
            r["in_stock"] = False
            r["price_updated_at"] = ts
            delisted += 1

    tmp_path = raw_path.with_suffix(".jsonl.tmp")
    with open(tmp_path, "w", encoding="utf-8") as out_f:
        for r in recs.values():
            out_f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp_path, raw_path)
    return {"total": len(recs), "updated": updated, "price_changed": price_changed, "delisted": delisted}


async def scrape_category(
    cat_key: str,
    catalog_only: bool = False,
    refresh_catalog: bool = False,
    refresh_prices: bool = False,
    prices_only: bool = False,
    allow_shrink: bool = False,
):
    cfg = CATEGORIES[cat_key]
    kaspi_cat = cfg["kaspi"]
    min_price = cfg["min_price"]
    catalog_path = DATA_DIR / f"{cat_key}_catalog.json"
    raw_path = DATA_DIR / f"{cat_key}_raw.jsonl"
    if refresh_prices or prices_only:
        refresh_catalog = True

    t0 = time.time()
    print(f"\n================ [{cat_key.upper()}] ({cfg['label']}, min_price={min_price:,} ₸) ================", flush=True)

    connector = aiohttp.TCPConnector(limit=16, ttl_dns_cache=300)
    async with aiohttp.ClientSession(connector=connector) as session:
        cat_sem = asyncio.Semaphore(12)
        catalog_fetched_live = False
        if catalog_path.exists() and not refresh_catalog:
            with open(catalog_path, "r", encoding="utf-8") as f:
                catalog_all = json.load(f)
            if not catalog_all:
                raise RuntimeError(f"[{cat_key}] Cached catalog {catalog_path} is empty! Re-run with --refresh-catalog.")
            catalog_ts = datetime.fromtimestamp(catalog_path.stat().st_mtime, tz=timezone.utc).isoformat(timespec="seconds")
            print(f"[{cat_key}] Loaded cached catalog ({catalog_ts[:10]}): {len(catalog_all)} items (no network refresh)", flush=True)
        else:
            prev_count = 0
            if catalog_path.exists():
                try:
                    with open(catalog_path, "r", encoding="utf-8") as pf:
                        prev_count = len(json.load(pf))
                except Exception:
                    prev_count = 0

            extra_q = cfg.get("extra_q", "")
            buckets = await fetch_price_buckets(session, kaspi_cat, cat_sem, extra_q=extra_q)
            if not buckets:
                raise RuntimeError(f"[{cat_key}] Failed to fetch price buckets from Kaspi — aborting without modifying local data!")
            print(f"[{cat_key}] Price buckets: {[(b['title'], b['count']) for b in buckets]}", flush=True)
            all_by_id: dict[str, dict[str, Any]] = {}
            for b in buckets:
                if b["hi"] < min_price:
                    continue
                b_items = await fetch_bucket_items(session, kaspi_cat, b, min_price, cat_sem, extra_q=extra_q)
                for it in b_items:
                    all_by_id[it["id"]] = it
                print(f"[{cat_key}]   bucket '{b['title']}' ({b['count']}): fetched {len(b_items)} -> total unique {len(all_by_id)}", flush=True)
            catalog_all = sorted(all_by_id.values(), key=lambda x: x.get("price") or 0)

            if not catalog_all:
                raise RuntimeError(f"[{cat_key}] Kaspi returned 0 catalog items — aborting to protect existing catalog & raw data!")
            if not allow_shrink and prev_count >= 20 and len(catalog_all) < max(5, int(prev_count * 0.35)):
                raise RuntimeError(
                    f"[{cat_key}] Suspicious catalog drop: fetched {len(catalog_all)} vs previous {prev_count} items "
                    f"(>65% drop). Aborting to protect data; pass --allow-shrink to override."
                )

            catalog_fetched_live = True
            catalog_ts = datetime.now(tz=timezone.utc).isoformat(timespec="seconds")

        targets_all = collapse_color_variants(catalog_all)
        bset = cfg["brands"]
        mid_p = cfg["mid_price"]
        targets = [
            it for it in targets_all
            if (str(it.get("brand") or "").strip().lower() in bset)
            or (int(it.get("reviews_count") or 0) >= 2)
            or (int(it.get("price") or 0) >= mid_p)
        ]
        print(
            f"[{cat_key}] Unique models: {len(targets_all)} -> high-signal targets: {len(targets)} "
            f"(skipped {len(targets_all) - len(targets)} unreviewed no-name budget cards)",
            flush=True,
        )

        # Validate & synchronize live catalog prices BEFORE overwriting cached catalog_path!
        if catalog_fetched_live and raw_path.exists() and not catalog_only:
            sync_stats = sync_catalog_prices(
                raw_path, catalog_all, targets=targets_all, now_iso=catalog_ts, allow_mass_delist=allow_shrink
            )
            print(
                f"[{cat_key}] Synced live catalog prices into raw: total={sync_stats['total']}, "
                f"in_stock={sync_stats['updated']}, price_changed={sync_stats['price_changed']}, "
                f"delisted={sync_stats['delisted']}",
                flush=True,
            )

        if catalog_fetched_live:
            tmp_cat = catalog_path.with_suffix(".json.tmp")
            with open(tmp_cat, "w", encoding="utf-8") as f:
                json.dump(catalog_all, f, ensure_ascii=False, indent=2)
            os.replace(tmp_cat, catalog_path)
            print(f"[{cat_key}] Saved {len(catalog_all)} unique catalog items to {catalog_path}", flush=True)

        if catalog_only:
            return
        if prices_only:
            if catalog_fetched_live and raw_path.exists():
                print(f"[{cat_key}] Prices-only refresh DONE in {time.time() - t0:.1f}s!", flush=True)
            else:
                print(f"[{cat_key}] No existing raw file to sync prices into.", flush=True)
            return

        # Resume already scraped (crash-safe on truncated lines)
        done_ids: set[str] = set()
        if raw_path.exists():
            with open(raw_path, "r", encoding="utf-8") as f:
                for lineno, line in enumerate(f, 1):
                    if line.strip():
                        try:
                            rec = json.loads(line)
                        except json.JSONDecodeError:
                            print(f"[{cat_key}] Warning: skipping truncated JSONL line {lineno} in {raw_path}", flush=True)
                            continue
                        if rec.get("_ok"):
                            done_ids.add(str(rec["id"]))

        todo = [it for it in targets if str(it["id"]) not in done_ids]
        print(f"[{cat_key}] Already scraped ok: {len(done_ids)}, remaining: {len(todo)}", flush=True)

        if todo:
            t_spec = time.time()
            q_items: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
            for it in todo:
                q_items.put_nowait(it)
            num_workers = 8
            for _ in range(num_workers):
                q_items.put_nowait(None)

            ok_cnt = len(done_ids)
            fail_cnt = 0
            done_now = 0
            consec_fails = 0
            cooldown_lock = asyncio.Lock()

            with open(raw_path, "a", encoding="utf-8") as out_f:
                async def worker():
                    nonlocal ok_cnt, fail_cnt, done_now, consec_fails
                    while True:
                        item = await q_items.get()
                        if item is None:
                            q_items.task_done()
                            return
                        rec = await fetch_product_specs(session, item)
                        rec["in_stock"] = True
                        rec["price_updated_at"] = catalog_ts
                        if rec.get("_ok"):
                            ok_cnt += 1
                            consec_fails = 0
                        else:
                            fail_cnt += 1
                            consec_fails += 1
                            if consec_fails >= 5:
                                async with cooldown_lock:
                                    if consec_fails >= 5:
                                        print(f"[{cat_key}] Rate-limit cooldown (28s)...", flush=True)
                                        await asyncio.sleep(28)
                                        consec_fails = 0
                        done_now += 1
                        out_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        if done_now % 100 == 0 or done_now == len(todo):
                            out_f.flush()
                            dt = time.time() - t_spec
                            rate = done_now / dt if dt > 0 else 0
                            print(
                                f"[{cat_key}] Specs: {done_now}/{len(todo)} (ok={ok_cnt}, fail={fail_cnt}, {rate:.1f}/s, elapsed={dt:.1f}s)",
                                flush=True,
                            )
                        q_items.task_done()
                        await asyncio.sleep(0.12)

                workers = [asyncio.create_task(worker()) for _ in range(num_workers)]
                await asyncio.gather(*workers)
        else:
            ok_cnt, fail_cnt = len(done_ids), 0

    print(f"[{cat_key}] DONE in {time.time() - t0:.1f}s! ok={ok_cnt}, fail={fail_cnt}", flush=True)


async def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    catalog_only = "--catalog-only" in sys.argv[1:]
    refresh_catalog = "--refresh-catalog" in sys.argv[1:]
    refresh_prices = "--refresh-prices" in sys.argv[1:]
    prices_only = "--prices-only" in sys.argv[1:]
    allow_shrink = "--allow-shrink" in sys.argv[1:]
    cats = args if args else list(CATEGORIES.keys())
    for c in cats:
        if c not in CATEGORIES:
            print(f"Unknown category: {c}. Valid: {list(CATEGORIES.keys())}")
            sys.exit(1)
    t_all = time.time()
    for c in cats:
        await scrape_category(
            c,
            catalog_only=catalog_only,
            refresh_catalog=refresh_catalog,
            refresh_prices=refresh_prices,
            prices_only=prices_only,
            allow_shrink=allow_shrink,
        )
    print(f"\nALL CATEGORIES COMPLETE in {time.time() - t_all:.1f}s!", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

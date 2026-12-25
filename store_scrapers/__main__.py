"""CLI runner for polite KZ store scrapers (one thread per host)."""
from __future__ import annotations

import argparse
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from . import shopkz, sulpak, technodom
from .common import ALL_CATEGORIES

STORE_MODULES = {
    "technodom": technodom,
    "shopkz": shopkz,
    "sulpak": sulpak,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Polite KZ retail store scrapers (zero bypass)")
    parser.add_argument("--stores", default="technodom,shopkz,sulpak", help="Comma-separated store keys")
    parser.add_argument("--categories", default="all", help="'all' or comma-separated category slugs")
    parser.add_argument("--max-per-cat", type=int, default=None, help="Optional cap per category (for smoke tests)")
    parser.add_argument("--delay", type=float, default=0.30, help="Polite per-host delay in seconds")
    parser.add_argument("--workers", type=int, default=3, help="Polite per-host product workers (1..4, default 3)")
    args = parser.parse_args(argv)
    workers = max(1, min(4, int(args.workers)))

    stores = [s.strip().lower() for s in args.stores.split(",") if s.strip()]
    unknown_stores = [s for s in stores if s not in STORE_MODULES]
    if unknown_stores:
        parser.error(f"Unknown stores: {unknown_stores}. Available: {list(STORE_MODULES)}")

    if args.categories.strip().lower() == "all":
        cats = list(ALL_CATEGORIES)
    else:
        cats = [c.strip().lower() for c in args.categories.split(",") if c.strip()]
        bad = [c for c in cats if c not in ALL_CATEGORIES]
        if bad:
            parser.error(f"Unknown categories: {bad}")

    t0 = time.monotonic()
    results: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=len(stores)) as pool:
        futs = {
            pool.submit(
                STORE_MODULES[st].scrape_store,
                cats,
                max_per_cat=args.max_per_cat,
                delay_s=args.delay,
                workers=workers,
            ): st
            for st in stores
        }
        for fut in as_completed(futs):
            st = futs[fut]
            results[st] = fut.result()

    elapsed = time.monotonic() - t0
    print("\n================ SCRAPE SUMMARY ================", flush=True)
    for st in stores:
        res = results.get(st, {})
        tot_ok = sum(v.get("in_stock_ok", 0) for v in res.get("categories", {}).values())
        tot_new = sum(v.get("fetched", 0) for v in res.get("categories", {}).values())
        status = "BLOCKED" if res.get("blocked") else "OK"
        print(
            f"  {res.get('store', st):14s} [{status:7s}] cats={len(res.get('categories', {})):2d} "
            f"new={tot_new:5d} saved_ok={tot_ok:5d} req={res.get('requests', 0):5d} err={res.get('errors', 0)}",
            flush=True,
        )
    print(f"Elapsed: {elapsed:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

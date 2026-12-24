"""
Enrich existing kaspi_monitors_raw.jsonl with full Kaspi specification fields,
specifically the [Питание] group (`monitors*power supply unit`, `monitors*power consumption`),
weight, dimensions, interfaces, and description text.
Resumable cache saved to data/monitors_psu_cache.jsonl.
"""
import asyncio
import html as html_lib
import json
import time
from pathlib import Path
from typing import Any

import aiohttp

RAW_PATH = Path("kaspi_monitors_raw.jsonl")
CACHE_PATH = Path("data/monitors_psu_cache.jsonl")
CACHE_PATH.parent.mkdir(exist_ok=True)

HTML_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8",
}


def extract_item_payload(page_html: str) -> tuple[dict[str, str], dict[str, str], str]:
    marker = "BACKEND.components.item = "
    idx = page_html.find(marker)
    if idx == -1:
        return {}, {}, ""
    try:
        obj, _ = json.JSONDecoder().raw_decode(page_html, idx + len(marker))
    except Exception:
        return {}, {}, ""

    by_code: dict[str, str] = {}
    by_name: dict[str, str] = {}
    for group in obj.get("specifications", []):
        for feat in group.get("features", []):
            code = str(feat.get("code") or "").strip()
            name = html_lib.unescape(str(feat.get("name") or "")).strip()
            vals = [
                html_lib.unescape(str(v.get("value", ""))).strip()
                for v in feat.get("featureValues", [])
                if v.get("value") is not None
            ]
            val_str = ", ".join(v for v in vals if v)
            if not val_str:
                continue
            if code:
                by_code[code] = val_str
            if name and name not in by_name:
                by_name[name] = val_str

    desc = html_lib.unescape(str(obj.get("description") or "")).strip()
    return by_code, by_name, desc[:2000]


async def fetch_one(session: aiohttp.ClientSession, rec: dict[str, Any]) -> dict[str, Any]:
    url = rec["url"]
    pid = str(rec["id"])
    timeout = aiohttp.ClientTimeout(connect=6, sock_read=10, total=16)
    for attempt in range(3):
        try:
            async with session.get(url, headers=HTML_HEADERS, timeout=timeout) as resp:
                if resp.status == 200:
                    page_html = await resp.text()
                    by_code, by_name, desc = extract_item_payload(page_html)
                    ok = bool(by_code or by_name)
                    return {
                        "id": pid,
                        "psu_raw": by_code.get("monitors*power supply unit", ""),
                        "power_consumption_raw": by_code.get("monitors*power consumption", ""),
                        "weight_raw": by_code.get("monitors*weight", ""),
                        "dimensions_raw": by_code.get("monitors*dimensions #wxdxh#", ""),
                        "interfaces_raw": by_code.get("monitors*interfaces", ""),
                        "additionally_raw": by_code.get("monitors*additionally", ""),
                        "description": desc,
                        "specs": by_code,
                        "_ok": ok,
                    }
                if resp.status in (429, 500, 502, 503, 504):
                    await asyncio.sleep(2.0 * (attempt + 1))
                else:
                    return {"id": pid, "_ok": False, "_status": resp.status}
        except Exception:
            await asyncio.sleep(1.5 * (attempt + 1))
    return {"id": pid, "_ok": False}


async def main():
    t0 = time.time()
    items = []
    with open(RAW_PATH, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                items.append(json.loads(line))

    done_ids: set[str] = set()
    if CACHE_PATH.exists():
        with open(CACHE_PATH, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    r = json.loads(line)
                    if r.get("_ok"):
                        done_ids.add(str(r["id"]))

    todo = [it for it in items if str(it["id"]) not in done_ids]
    print(f"[monitors_psu] Total={len(items)}, already_ok={len(done_ids)}, remaining={len(todo)}", flush=True)
    if not todo:
        print("[monitors_psu] Nothing to fetch!", flush=True)
        return

    connector = aiohttp.TCPConnector(limit=16, ttl_dns_cache=300)
    async with aiohttp.ClientSession(connector=connector) as session:
        q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        for it in todo:
            q.put_nowait(it)
        num_workers = 8
        for _ in range(num_workers):
            q.put_nowait(None)

        ok_cnt = len(done_ids)
        fail_cnt = 0
        done_now = 0
        psu_hits = 0
        consec_fails = 0
        cooldown_lock = asyncio.Lock()

        with open(CACHE_PATH, "a", encoding="utf-8") as out_f:
            async def worker():
                nonlocal ok_cnt, fail_cnt, done_now, psu_hits, consec_fails
                while True:
                    it = await q.get()
                    if it is None:
                        q.task_done()
                        return
                    res = await fetch_one(session, it)
                    if res.get("_ok"):
                        ok_cnt += 1
                        consec_fails = 0
                        if res.get("psu_raw"):
                            psu_hits += 1
                    else:
                        fail_cnt += 1
                        consec_fails += 1
                        if consec_fails >= 5:
                            async with cooldown_lock:
                                if consec_fails >= 5:
                                    print("[monitors_psu] Rate-limit cooldown (28s)...", flush=True)
                                    await asyncio.sleep(28)
                                    consec_fails = 0
                    done_now += 1
                    out_f.write(json.dumps(res, ensure_ascii=False) + "\n")
                    if done_now % 100 == 0 or done_now == len(todo):
                        out_f.flush()
                        dt = time.time() - t0
                        rate = done_now / dt if dt > 0 else 0
                        print(
                            f"[monitors_psu] {done_now}/{len(todo)} (ok={ok_cnt}, fail={fail_cnt}, psu_explicit={psu_hits}, {rate:.1f}/s, {dt:.1f}s)",
                            flush=True,
                        )
                    q.task_done()
                    await asyncio.sleep(0.12)

            workers = [asyncio.create_task(worker()) for _ in range(num_workers)]
            await asyncio.gather(*workers)

    print(f"[monitors_psu] DONE in {time.time() - t0:.1f}s! ok={ok_cnt}, fail={fail_cnt}, psu_explicit={psu_hits}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

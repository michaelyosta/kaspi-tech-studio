"""Shared polite HTTP client, HTML helpers, and resumable JSONL storage."""
from __future__ import annotations

import html as htmllib
import json
import os
import random
import re
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

USER_AGENT = "ParetoKZ-CatalogBot/1.0 (+https://pareto.showalove.ru)"
DATA_DIR = Path("data")

ALL_CATEGORIES: tuple[str, ...] = (
    "monitors", "cpus", "gpus", "motherboards", "ram", "ssds", "hdds", "psu", "coolers", "cases",
    "laptops", "smartphones", "tablets", "tvs", "tv_boxes",
    "mice", "keyboards", "headphones", "controllers",
    "fridges", "washers", "vacuums", "robot_vacuums", "coffee", "kettles", "meat_grinders",
)

# Conservative floor prices (KZT) matching spam/accessory cutoffs so we avoid
# fetching product spec pages for cables, adapters, filters, and stickers.
CATEGORY_MIN_PRICE: dict[str, int] = {
    "monitors": 20000,
    "cpus": 8000,
    "gpus": 15000,
    "motherboards": 12000,
    "ram": 4000,
    "ssds": 4000,
    "hdds": 8000,
    "psu": 5000,
    "coolers": 1500,
    "cases": 6000,
    "laptops": 80000,
    "smartphones": 20000,
    "tablets": 20000,
    "tvs": 35000,
    "tv_boxes": 2500,
    "mice": 1500,
    "keyboards": 2500,
    "headphones": 2000,
    "controllers": 3000,
    "fridges": 50000,
    "washers": 60000,
    "vacuums": 12000,
    "robot_vacuums": 25000,
    "coffee": 8000,
    "kettles": 2500,
    "meat_grinders": 10000,
}

_CHALLENGE_PATTERNS = (
    "just a moment...",
    "cf-chl-bypass",
    "cf_chl_opt",
    "challenge-platform",
    "enable javascript and cookies to continue",
    "attention required! | cloudflare",
)


class BlockedError(RuntimeError):
    """Raised immediately on 403 / WAF / Cloudflare JS challenge / CAPTCHA."""


def _is_challenge_html(text: str) -> bool:
    head = (text or "")[:8192].lower()
    if any(p in head for p in _CHALLENGE_PATTERNS):
        return True
    if "<title>" in head:
        m = re.search(r"<title[^>]*>(.*?)</title>", head, re.S)
        if m and ("captcha" in m.group(1) or "just a moment" in m.group(1)):
            return True
    return False


class PoliteClient:
    """Single-host polite HTTP fetcher with strict anti-block circuit breaker."""

    def __init__(self, store_name: str, delay_s: float = 0.30, timeout: int = 18):
        self.store_name = store_name
        # Never hammer a host even if a caller passes --delay 0: keep at least 100 ms between requests.
        self.delay_s = max(0.10, float(delay_s))
        self.timeout = int(timeout)
        self._lock = threading.Lock()
        # One in-flight request per host: polite scraping, even with several parsing workers.
        self._req_lock = threading.Lock()
        self._last_ts = 0.0
        self.requests_made = 0
        self.errors = 0
        self._local = threading.local()

    def _get_session(self) -> requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update(
                {
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
                    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.7",
                    "Accept-Encoding": "gzip, deflate",
                }
            )
            self._local.session = sess
        return sess

    def get_text(self, url: str) -> str | None:
        """Fetch URL politely; returns None on 404/410, raises BlockedError on 403/challenge."""
        sess = self._get_session()
        for attempt in range(3):
            resp = None
            net_exc: requests.RequestException | None = None
            # One in-flight request per host; quiet gap counts from the previous response.
            with self._req_lock:
                with self._lock:
                    wait = self.delay_s - (time.monotonic() - self._last_ts)
                if wait > 0:
                    time.sleep(wait + random.uniform(0.0, 0.12))
                try:
                    resp = sess.get(url, timeout=self.timeout)
                except requests.RequestException as exc:
                    net_exc = exc
                with self._lock:
                    self._last_ts = time.monotonic()
                    if resp is not None:
                        self.requests_made += 1
                    else:
                        self.errors += 1

            if resp is None:
                if attempt >= 2:
                    print(f"[{self.store_name}] WARN network err {url}: {net_exc}", flush=True)
                    return None
                time.sleep(1.5 * (attempt + 1))
                continue

            code = resp.status_code
            if code == 403:
                raise BlockedError(f"{self.store_name} returned HTTP 403 for {url}")
            if code in (404, 410):
                return None
            if code in (429, 500, 502, 503, 504):
                with self._lock:
                    self.errors += 1
                if attempt >= 2:
                    print(f"[{self.store_name}] WARN HTTP {code} for {url}", flush=True)
                    return None
                retry_wait = 2.0 * (attempt + 1)
                if code == 429:
                    ra = (resp.headers.get("Retry-After") or "").strip()
                    if ra.isdigit():
                        retry_wait = max(retry_wait, min(30.0, float(ra)))
                time.sleep(retry_wait)
                continue
            if code >= 400:
                with self._lock:
                    self.errors += 1
                return None

            text = resp.text or ""
            if _is_challenge_html(text):
                raise BlockedError(f"{self.store_name} returned bot challenge for {url}")
            return text
        return None


def strip_tags(raw_html: str) -> str:
    if not raw_html:
        return ""
    s = re.sub(r"<!--.*?-->", " ", raw_html, flags=re.S)
    s = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = htmllib.unescape(s).replace("\ufeff", "").replace("\u00a0", " ")
    return re.sub(r"\s+", " ", s).strip()


def parse_price(val: Any) -> int:
    if val is None or isinstance(val, bool):
        return 0
    if isinstance(val, (int, float)):
        p = int(round(val))
        return p if p > 0 else 0
    s = str(val).replace("\u00a0", "").replace("\u202f", "").replace(" ", "")
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    m = re.search(r"(\d+)(?:[.,](\d{1,2}))?", s)
    if not m:
        return 0
    p = int(m.group(1))
    return p if p > 0 else 0


def parse_float(val: Any) -> float:
    if val is None or isinstance(val, bool):
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).replace(",", ".").strip()
    m = re.search(r"\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else 0.0


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _deep_unescape(val: Any) -> str:
    s = str(val or "").replace("\ufeff", "")
    for _ in range(2):
        u = htmllib.unescape(s)
        if u == s:
            break
        s = u
    return re.sub(r"\s+", " ", s.replace("\u00a0", " ")).strip()


def make_record(
    *,
    item_id: str,
    store: str,
    title: str,
    brand: str,
    price: int,
    old_price: int | None,
    url: str,
    rating: float = 0.0,
    reviews: int = 0,
    in_stock: bool = True,
    subcat: str = "",
    specs_by_name: dict[str, str] | None = None,
    ok: bool = True,
    source_category: str = "",
) -> dict[str, Any]:
    clean_specs = {
        _deep_unescape(k).rstrip(":"): _deep_unescape(v)
        for k, v in (specs_by_name or {}).items()
        if _deep_unescape(k).rstrip(":") and _deep_unescape(v)
    }
    op_val = int(old_price) if old_price and price > 0 and int(old_price) > int(price) else None
    return {
        "id": str(item_id),
        "store": str(store),
        "title": _deep_unescape(title),
        "brand": _deep_unescape(brand),
        "price": int(price) if price > 0 else 0,
        "old_price": op_val,
        "url": str(url or "").strip(),
        "rating": round(float(rating or 0.0), 2),
        "reviews": max(0, int(reviews or 0)),
        "in_stock": bool(in_stock),
        "subcat": str(subcat or "").strip(),
        "specs_by_name": clean_specs,
        "specs": dict(clean_specs),
        "_ok": bool(ok),
        "price_updated_at": utc_now_iso(),
        "source_category": str(source_category or "").strip(),
    }


def raw_path_for(prefix: str, slug: str, out_dir: Path = DATA_DIR) -> Path:
    return out_dir / f"{prefix}_{slug}_raw.jsonl"


def load_existing_ids(path: Path) -> set[str]:
    """Return IDs already fetched cleanly (ok + specs, or confirmed out-of-stock)."""
    if not path.exists():
        return set()
    done: set[str] = set()
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            rid = str(r.get("id") or "")
            if not rid:
                continue
            if r.get("_ok") and (r.get("specs_by_name") or r.get("in_stock") is False):
                done.add(rid)
    return done


_APPEND_LOCK = threading.Lock()


def append_record(path: Path, rec: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(rec, ensure_ascii=False) + "\n"
    with _APPEND_LOCK:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line)
            f.flush()


def fetch_products_concurrent(
    pending: list[tuple[Any, str]],
    fetch_one: Any,
    *,
    workers: int = 3,
) -> list[dict[str, Any]]:
    """Fetch product pages concurrently with bounded polite parallelism (1..4).

    Stops scheduling new work and re-raises BlockedError immediately if any worker
    encounters HTTP 403 / bot challenge / CAPTCHA.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    max_w = max(1, min(4, int(workers or 1)))
    if max_w == 1 or len(pending) <= 1:
        out: list[dict[str, Any]] = []
        for it, subcat in pending:
            rec = fetch_one(it, subcat)
            if rec:
                out.append(rec)
        return out

    stop_ev = threading.Event()
    out = []

    def _run(pair: tuple[Any, str]) -> dict[str, Any] | None:
        if stop_ev.is_set():
            return None
        try:
            return fetch_one(pair[0], pair[1])
        except BlockedError:
            stop_ev.set()
            raise

    first_block: BlockedError | None = None
    with ThreadPoolExecutor(max_workers=max_w) as pool:
        futs = [pool.submit(_run, pair) for pair in pending]
        for fut in as_completed(futs):
            try:
                rec = fut.result()
                if rec:
                    out.append(rec)
            except BlockedError as exc:
                stop_ev.set()
                if first_block is None:
                    first_block = exc
    if first_block is not None:
        raise first_block
    return out


def compact_jsonl(path: Path) -> tuple[int, int]:
    """Deduplicate JSONL by id (keeping latest record) and write atomically (0o644)."""
    if not path.exists():
        return 0, 0
    latest: dict[str, dict[str, Any]] = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            rid = str(r.get("id") or "")
            if not rid:
                continue
            prev = latest.get(rid)
            if prev is None or (r.get("_ok") and not prev.get("_ok")) or (r.get("_ok") == prev.get("_ok")):
                latest[rid] = r
    if not latest and path.stat().st_size > 0:
        print(f"[store_scrapers] WARN refusing to zero out non-empty {path} (0 valid JSON lines)", flush=True)
        return 0, 0
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    in_stock_cnt = 0
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            for rec in latest.values():
                tmp.write(json.dumps(rec, ensure_ascii=False) + "\n")
                if rec.get("in_stock", True) and rec.get("_ok") and rec.get("specs_by_name"):
                    in_stock_cnt += 1
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
    return len(latest), in_stock_cnt


_ROBOT_VAC_RE = re.compile(r"робот[\s-]*(?:пылесос|уборщ|мойщик)|robot\s*vac", re.I)
_VERTICAL_VAC_RE = re.compile(r"вертикальн|беспроводн|ручн(?:ой|ого)\s+пылесос|stick|аккумуляторн|швабр", re.I)
_GAMEPAD_CTRL_RE = re.compile(
    r"геймпад|джойстик|контроллер|gamepad|joystick|controller|dualshock|dualsense|xbox|руль|рулев|wheel|штурвал|flydigi|8bitdo|gamesir",
    re.I,
)
_SSD_RE = re.compile(r"\bssd\b|твердотельн|\bnvme\b|m\.2", re.I)
_HDD_RE = re.compile(r"\bhdd\b|жестк(?:ий|ие)\s+диск|винчестер", re.I)
_AIO_COOLER_RE = re.compile(r"сжо|жидкостн|водян|\baio\b|water\s*cool|liquid", re.I)


def is_robot_vacuum(title: str) -> bool:
    return bool(_ROBOT_VAC_RE.search(title or ""))


def is_vertical_vacuum(title: str) -> bool:
    t = title or ""
    return bool(_VERTICAL_VAC_RE.search(t)) and not is_robot_vacuum(t)


MARKDOWN_USED_RE = re.compile(
    r"\(sn:|уцен|витрин|\brdu\b|б/у|\bused\b|refurb|восстановлен|дефект|после\s+ремонта|"
    r"\b(?:demo|демо)\b|выставоч|демонстрацион|экспозицион|open[\s-]?box|second[\s-]?hand|некондиц|без\s+коробк",
    re.I,
)


def is_markdown_or_used(item_id: str, title: str) -> bool:
    return ("+" in str(item_id or "")) or bool(MARKDOWN_USED_RE.search(str(title or "")))


def is_controller_or_wheel(title: str) -> bool:
    t = title or ""
    if re.search(r"чехол|держател|подставк|зарядн|станци|аккумулятор|кабел|накладк|стик|адаптер|сумк|коврик", t, re.I):
        if not re.search(r"беспроводн.*геймпад|геймпад.*(?:док|станц|подставк)|контроллер.*(?:док|станц)", t, re.I):
            return False
    return bool(_GAMEPAD_CTRL_RE.search(t))

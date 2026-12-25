import asyncio
import base64
import hashlib
import http.client
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest
from urllib.parse import urlsplit

try:
    import aiohttp
except ImportError:  # pragma: no cover
    aiohttp = None

from serve import start_studio_server

STUDIO_DIR = Path("studio")
WEB_DIR = Path("web")
EXPECTED_GROUPS = {
    "pc": 10,
    "devices": 4,
    "peripherals": 4,
    "home": 7,
}
EXPECTED_SLUGS = [
    "monitors", "cpus", "gpus", "motherboards", "ram", "ssds", "hdds", "psu", "coolers", "cases",
    "laptops", "smartphones", "tablets", "tvs",
    "mice", "keyboards", "headphones", "controllers",
    "fridges", "washers", "vacuums", "robot_vacuums", "coffee", "kettles", "meat_grinders",
]
EXPECTED_ASSETS = [
    "theme.css",
    "app.css",
    "icons.js",
    "utils.js",
    "app.js",
    "hub.js",
    "category.js",
]


def _raw_http_get(base_url: str, raw_target: str) -> tuple[int, dict[str, str], bytes]:
    parsed = urlsplit(base_url)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=10)
    try:
        conn.putrequest("GET", raw_target, skip_accept_encoding=True)
        conn.endheaders()
        resp = conn.getresponse()
        body = resp.read()
        headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, headers, body
    finally:
        conn.close()


def _raw_http_post_json(base_url: str, raw_target: str, payload: dict, content_type: str = "application/json") -> tuple[int, dict[str, str], bytes]:
    parsed = urlsplit(base_url)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=10)
    try:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        conn.request("POST", raw_target, body=body, headers={"Content-Type": content_type, "Content-Length": str(len(body))})
        resp = conn.getresponse()
        data = resp.read()
        headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, headers, data
    finally:
        conn.close()


class TestStudioBuild(unittest.TestCase):
    def test_spa_bundle_layout_no_legacy_html_and_metadata_valid(self):
        # Only index.html at studio/ root
        root_html = sorted(
            p.name for p in STUDIO_DIR.iterdir() if p.is_file() and p.suffix.lower() == ".html"
        )
        self.assertEqual(root_html, ["index.html"])
        self.assertFalse((STUDIO_DIR / "404.html").exists())
        self.assertFalse((STUDIO_DIR / "global_monitors.html").exists())
        for slug in EXPECTED_SLUGS:
            self.assertFalse((STUDIO_DIR / f"{slug}.html").exists(), f"Legacy studio/{slug}.html remains")

        # Exactly 7 SPA assets present (no monitors-db.js)
        actual_assets = sorted(p.name for p in (STUDIO_DIR / "assets").iterdir() if p.is_file())
        self.assertEqual(actual_assets, sorted(EXPECTED_ASSETS))
        self.assertFalse((STUDIO_DIR / "assets" / "monitors-db.js").exists())

        # Lazy JSON datasets present; global_monitors.json retired; Pages Function present
        self.assertTrue((STUDIO_DIR / "data" / "manifest.json").is_file())
        self.assertTrue((STUDIO_DIR / "data" / "methodology.json").is_file())
        self.assertTrue((STUDIO_DIR / "functions" / "api" / "report.js").is_file())
        self.assertFalse((STUDIO_DIR / "data" / "global_monitors.json").exists())
        actual_cats = sorted(p.stem for p in (STUDIO_DIR / "data" / "categories").glob("*.json"))
        self.assertEqual(actual_cats, sorted(EXPECTED_SLUGS))

        # Retired legacy repo files remain deleted
        for legacy in (
            Path("build_dashboard.py"),
            Path("kaspi_monitors_dashboard.html"),
            Path("studio.zip"),
            Path("global_monitors.py"),
            WEB_DIR / "assets" / "monitors-db.js",
        ):
            self.assertFalse(legacy.exists(), f"Retired legacy file should be deleted: {legacy}")

        # _redirects: NO /index.html -> / loop rule; exact 27 rules (25 slugs + 2 global_monitors -> /monitors)
        redirects = (STUDIO_DIR / "_redirects").read_text(encoding="utf-8")
        redirect_lines = [ln.strip() for ln in redirects.splitlines() if ln.strip()]
        self.assertEqual(len(redirect_lines), 27, f"Expected 27 redirects, got {len(redirect_lines)}: {redirect_lines}")
        self.assertFalse(
            any(re.match(r"^/index\.html\s+/\s+301$", ln) for ln in redirect_lines),
            f"Forbidden /index.html / 301 loop rule found in _redirects:\n{redirects}",
        )
        self.assertIn("/global_monitors /monitors 301", redirect_lines)
        self.assertIn("/global_monitors.html /monitors 301", redirect_lines)
        for slug in EXPECTED_SLUGS:
            self.assertIn(f"/{slug}.html /{slug} 301", redirect_lines)

        # _headers security, cache, and exact CSP SHA-256 hash (no 'unsafe-inline' in script-src)
        headers = (STUDIO_DIR / "_headers").read_text(encoding="utf-8")
        for required in (
            "X-Content-Type-Options: nosniff",
            "Content-Security-Policy:",
            "X-Frame-Options: DENY",
            "max-age=0, must-revalidate",
        ):
            self.assertIn(required, headers, f"Missing {required!r} in studio/_headers")

        csp_match = re.search(r"Content-Security-Policy:\s*(.+)", headers)
        self.assertIsNotNone(csp_match)
        csp = csp_match.group(1)
        script_src_match = re.search(r"script-src\s+([^;]+)", csp)
        self.assertIsNotNone(script_src_match, f"Missing script-src in CSP: {csp}")
        script_src = script_src_match.group(1)
        self.assertNotIn("'unsafe-inline'", script_src, f"unsafe-inline forbidden in script-src: {script_src}")

        index_html = (STUDIO_DIR / "index.html").read_text(encoding="utf-8")
        inline_script_match = re.search(r"<script>([\s\S]*?)</script>", index_html)
        self.assertIsNotNone(inline_script_match, "Inline bootstrap <script> not found in index.html")
        digest = base64.b64encode(hashlib.sha256(inline_script_match.group(1).encode("utf-8")).digest()).decode("ascii")
        expected_hash_token = f"'sha256-{digest}'"
        self.assertIn(expected_hash_token, script_src, f"CSP script-src missing exact hash {expected_hash_token}")

        # robots.txt present
        robots = (STUDIO_DIR / "robots.txt").read_text(encoding="utf-8")
        self.assertIn("User-agent:", robots)

    def test_studio_files_are_world_readable(self):
        non_0644 = []
        for entry in sorted(STUDIO_DIR.rglob("*")):
            if not entry.is_file():
                continue
            mode = entry.stat().st_mode & 0o777
            if mode != 0o644:
                non_0644.append(f"{entry.as_posix()} ({oct(mode)})")
        self.assertEqual(non_0644, [], f"Files in studio/ not 0o644: {non_0644}")

    def test_no_builder_html_links_anywhere(self):
        hits = []
        for base in (WEB_DIR, STUDIO_DIR / "data"):
            for p in sorted(base.rglob("*")):
                if p.is_file() and p.suffix.lower() in {".html", ".js", ".css", ".json"}:
                    txt = p.read_text(encoding="utf-8")
                    if "builder.html" in txt:
                        hits.append(p.as_posix())
        self.assertEqual(hits, [], f"Stale builder.html references found: {hits}")

    def test_manifest_math_and_methodology_alignment(self):
        from analyzers.methodology import INDEX_METHODOLOGY, get_methodology

        manifest = json.loads((STUDIO_DIR / "data" / "manifest.json").read_text(encoding="utf-8"))
        cats = manifest["categories"]
        self.assertEqual(manifest["category_count"], 25)
        self.assertEqual(len(cats), 25)
        self.assertEqual({c["slug"] for c in cats}, set(EXPECTED_SLUGS))
        self.assertNotIn("global_monitors", {c["slug"] for c in cats})

        groups = manifest["groups"]
        self.assertEqual(len(groups), 4)
        actual_groups = {g["id"]: len(g["slugs"]) for g in groups}
        self.assertEqual(actual_groups, EXPECTED_GROUPS)

        totals = manifest["totals"]
        self.assertEqual(totals["analyzed"], sum(int(c["total_models"]) for c in cats))
        self.assertEqual(totals["clean"], sum(int(c["clean_count"]) for c in cats))
        self.assertEqual(totals["pareto"], sum(int(c["pareto_count"]) for c in cats))
        self.assertEqual(totals["errors"], sum(int(c["errors"]) for c in cats))
        self.assertEqual(totals["inferred"], sum(int(c["inferred"]) for c in cats))
        self.assertEqual(totals["duplicates"], sum(int(c["duplicates"]) for c in cats))

        # Methodology 25x8 alignment across Python source, exported methodology.json, and score_labels
        expected_all = set(EXPECTED_SLUGS)
        self.assertEqual(set(INDEX_METHODOLOGY.keys()), expected_all)
        meth_json = json.loads((STUDIO_DIR / "data" / "methodology.json").read_text(encoding="utf-8"))
        self.assertEqual(set(meth_json.keys()), expected_all)
        self.assertNotIn("global_monitors", meth_json)

        for slug in sorted(expected_all):
            for source_name, m in (("py", get_methodology(slug)), ("json", meth_json[slug])):
                for key in ("summary", "sources", "anti_fake"):
                    self.assertIsInstance(m.get(key), str, f"{slug} ({source_name}) missing {key}")
                    self.assertGreater(len(m[key].strip()), 10, f"{slug} ({source_name}) empty {key}")
                crits = m.get("criteria")
                self.assertIsInstance(crits, list)
                self.assertEqual(len(crits), 8, f"{slug} ({source_name}) must define exactly 8 criteria")
                for idx, c in enumerate(crits):
                    for ck in ("specs", "how", "anchors"):
                        self.assertTrue(
                            c.get(ck) and len(c[ck].strip()) > 3,
                            f"{slug} ({source_name})[{idx}] missing {ck}",
                        )

        for slug in EXPECTED_SLUGS:
            cat_json = json.loads((STUDIO_DIR / "data" / "categories" / f"{slug}.json").read_text(encoding="utf-8"))
            self.assertEqual(len(cat_json["cfg"]["score_labels"]), 8, f"{slug}.json score_labels != 8")

    def test_category_payloads_have_confidence_and_breakdown(self):
        for slug in EXPECTED_SLUGS:
            payload = json.loads((STUDIO_DIR / "data" / "categories" / f"{slug}.json").read_text(encoding="utf-8"))
            aud = payload["audit"]
            self.assertIn("breakdown", aud, f"Missing audit breakdown in {slug}.json")
            self.assertIn("data_updated_at", aud, f"Missing data_updated_at in {slug}.json")
            bd = aud["breakdown"]
            for k in ("errors", "inferred", "duplicates", "separated"):
                self.assertIn(k, bd)

            recs = payload["records"]
            self.assertGreater(len(recs), 0, f"No records in {slug}.json")
            sample = recs[0]
            self.assertIn(sample.get("cf"), ("high", "med", "low"))
            self.assertIsInstance(sample.get("cfp"), int)
            self.assertTrue(bool(sample.get("cfn")))

    def test_security_helpers_and_spa_source_guards(self):
        import build_studio

        dumped = build_studio.safe_json_for_script({"x": "</script><img src=x>&\u2028"})
        self.assertNotIn("</script>", dumped)
        self.assertIn("\\u003c/script\\u003e", dumped)
        self.assertEqual(build_studio.safe_http_url("javascript:alert(1)"), "#")
        self.assertEqual(build_studio.safe_http_url("https://kaspi.kz/p/1"), "https://kaspi.kz/p/1")
        rendered = build_studio.render_template_single_pass(
            "A=__X__ B=__Y__", {"__X__": "__Y__", "__Y__": "SAFE"}
        )
        self.assertEqual(rendered, "A=__Y__ B=SAFE")

        cat_js = (WEB_DIR / "assets" / "category.js").read_text(encoding="utf-8")
        utils_js = (WEB_DIR / "assets" / "utils.js").read_text(encoding="utf-8")
        shell_html = (WEB_DIR / "index.html").read_text(encoding="utf-8")

        # Pareto dots must NOT be gated by state.yAxis === 'idx'
        self.assertNotIn('if (state.yAxis === "idx") {\n    for (const d of paretoList)', cat_js)
        self.assertNotIn('if (state.yAxis === "idx" && paretoList.length > 1)', cat_js)
        self.assertIn("for (const d of paretoList)", cat_js)

        # Favorites must NOT bypass preset constraints
        self.assertNotIn("!state.onlyFav && !matchesPresetConstraints", cat_js)
        self.assertIn("if (!matchesPresetConstraints(d, activePr)) return false;", cat_js)

        # Inspector alternatives enforce preset & store filters
        self.assertIn("matchesPresetConstraints(x, activePr)", cat_js)
        self.assertIn('state.store === "ALL" || (x.st || "Kaspi.kz") === state.store', cat_js)

        # Shared XSS/CSV helpers & methodology modal shell
        self.assertIn("export function csvCell(v)", utils_js)
        self.assertIn("export function safeUrl(u)", utils_js)
        self.assertIn("export function esc(s)", utils_js)
        self.assertIn("cmdPaletteModal", utils_js)
        self.assertIn('id="methodologyModal"', shell_html)

    def test_serve_py_redirects_404s_and_spa_fallback(self):
        with start_studio_server(STUDIO_DIR) as base_url:
            for path, expected_loc in (
                ("/gpus.html", "/gpus"),
                ("/meat_grinders.html?x=1", "/meat_grinders?x=1"),
                ("/global_monitors", "/monitors"),
                ("/global_monitors?ref=old", "/monitors?ref=old"),
                ("/global_monitors.html", "/monitors"),
                ("/global_monitors.html?q=oled&store=dns", "/monitors?q=oled&store=dns"),
                ("/index.html", "/"),
            ):
                with self.subTest(redirect=path):
                    status, hdrs, _ = _raw_http_get(base_url, path)
                    self.assertEqual(status, 301, f"{path} returned {status}")
                    self.assertEqual(hdrs.get("location"), expected_loc)

            for path in (
                "/assets/missing.js",
                "/data/missing.json",
                "/data/categories/global_monitors.json",
                "/_redirects",
                "/_headers",
                "/functions/api/report.js",
                "/functions/nonexistent",
                "/../README.md",
            ):
                with self.subTest(not_found=path):
                    status, _, _ = _raw_http_get(base_url, path)
                    self.assertEqual(status, 404, f"{path} returned {status}")

            # POST /api/report validation & honeypot checks
            valid_payload = {
                "category": "monitors",
                "item_id": "dns_5626535",
                "item_title": "MSI MPG 274URDFW E16M",
                "store": "DNS-Shop.kz",
                "price": 271250,
                "reason": "price_outdated",
                "note": "Test report",
            }
            st_ok, hdrs_ok, body_ok = _raw_http_post_json(base_url, "/api/report", valid_payload)
            self.assertEqual(st_ok, 201)
            self.assertIn("no-store", hdrs_ok.get("cache-control", ""))
            self.assertTrue(json.loads(body_ok)["ok"])
            for bad_mut in (
                {"category": "global_monitors"},
                {"reason": "bogus_reason"},
                {"item_id": ""},
                {"website": "https://spam.example"},
            ):
                st_bad, _, _ = _raw_http_post_json(base_url, "/api/report", {**valid_payload, **bad_mut})
                self.assertEqual(st_bad, 400, f"Expected 400 for {bad_mut}, got {st_bad}")
            st_ct, _, _ = _raw_http_post_json(base_url, "/api/report", valid_payload, content_type="text/plain")
            self.assertEqual(st_ct, 415)

            status, hdrs, body = _raw_http_get(base_url, "/gpus")
            self.assertEqual(status, 200)
            self.assertIn("text/html", hdrs.get("content-type", ""))
            self.assertIn(b'id="appRoot"', body)

    @unittest.skipUnless(
        shutil.which("chromium") and aiohttp is not None,
        "headless chromium or aiohttp not available",
    )
    def test_live_spa_e2e_and_responsive_cdp(self):
        """Single loopback server + single Chromium session for v2 SPA, multi-store Pareto, mobile Ladder UX & Escape stack."""
        with start_studio_server(STUDIO_DIR) as base_url:
            async def run_all_cdp() -> dict:
                proc = subprocess.Popen(
                    [
                        "chromium", "--headless", "--disable-gpu", "--no-sandbox",
                        "--disable-dev-shm-usage", "--remote-debugging-port=0", "about:blank",
                    ],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )
                js_exceptions: list[str] = []
                bad_responses: list[str] = []
                failed_loads: list[str] = []
                req_urls: dict[str, str] = {}
                results: dict = {}

                try:
                    loop = asyncio.get_running_loop()
                    ws_pat = re.compile(rb"ws://127\.0\.0\.1:(\d+)/devtools/browser/\S+")
                    port = None
                    deadline = loop.time() + 15
                    err_buf = b""
                    while loop.time() < deadline:
                        line = await loop.run_in_executor(None, proc.stderr.readline)
                        if not line:
                            break
                        err_buf += line
                        m = ws_pat.search(line)
                        if m:
                            port = m.group(1).decode("ascii")
                            break
                    self.assertIsNotNone(port, f"Chromium DevTools port not found: {err_buf[:400]!r}")

                    origin = base_url.rstrip("/")
                    async with aiohttp.ClientSession() as session:
                        async with session.get(f"http://127.0.0.1:{port}/json/list") as resp:
                            targets = await resp.json()
                        page_ws = next(t["webSocketDebuggerUrl"] for t in targets if t.get("type") == "page")

                        async with session.ws_connect(page_ws, max_msg_size=64 * 1024 * 1024) as ws:
                            seq = 0

                            def handle_event(msg: dict) -> None:
                                method = msg.get("method")
                                params = msg.get("params") or {}
                                if method == "Runtime.exceptionThrown":
                                    det = params.get("exceptionDetails") or {}
                                    js_exceptions.append(det.get("text") or str(det))
                                elif method == "Network.requestWillBeSent":
                                    rid = params.get("requestId")
                                    url = (params.get("request") or {}).get("url", "")
                                    if rid and url:
                                        req_urls[rid] = url
                                elif method == "Network.responseReceived":
                                    resp_obj = params.get("response") or {}
                                    url = resp_obj.get("url", "")
                                    status = int(resp_obj.get("status") or 0)
                                    if url.startswith(origin) and status >= 400:
                                        bad_responses.append(f"{status} {url}")
                                elif method == "Network.loadingFailed":
                                    rid = params.get("requestId")
                                    url = req_urls.get(rid, "")
                                    err_txt = str(params.get("errorText") or "")
                                    if url.startswith(origin) and not params.get("canceled") and "ERR_ABORTED" not in err_txt:
                                        failed_loads.append(f"{err_txt} {url}")

                            async def send(method: str, params: dict | None = None) -> dict:
                                nonlocal seq
                                seq += 1
                                mid = seq
                                payload: dict = {"id": mid, "method": method}
                                if params:
                                    payload["params"] = params
                                await ws.send_json(payload)
                                while True:
                                    msg = await ws.receive_json(timeout=25)
                                    if msg.get("id") == mid:
                                        if "error" in msg:
                                            raise RuntimeError(f"CDP {method} error: {msg['error']}")
                                        return msg.get("result", {})
                                    handle_event(msg)

                            async def ev(expr: str):
                                res = await send(
                                    "Runtime.evaluate",
                                    {"expression": expr, "returnByValue": True, "awaitPromise": True},
                                )
                                if "exceptionDetails" in res:
                                    raise RuntimeError(f"JS error: {res['exceptionDetails']}")
                                return res.get("result", {}).get("value")

                            async def set_vp(w: int, h: int, dpr: int = 1, mobile: bool = False):
                                await send(
                                    "Emulation.setDeviceMetricsOverride",
                                    {"width": w, "height": h, "deviceScaleFactor": dpr, "mobile": mobile},
                                )

                            async def wait_for(expr: str, timeout: float = 15.0):
                                end = loop.time() + timeout
                                while loop.time() < end:
                                    if await ev(expr):
                                        return
                                    await asyncio.sleep(0.05)
                                raise AssertionError(f"Timed out waiting for: {expr}")

                            async def load_url(path: str, ready_expr: str):
                                await send("Page.navigate", {"url": f"{origin}{path}"})
                                await wait_for(f"document.readyState === 'complete' && ({ready_expr})")
                                await asyncio.sleep(0.15)

                            async def spa_nav(path: str, ready_expr: str):
                                await ev(f"window.__APP_DEBUG__.navigate({path!r})")
                                await wait_for(ready_expr)
                                await asyncio.sleep(0.15)

                            async def press_escape():
                                await ev("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))")
                                await asyncio.sleep(0.06)

                            async def set_theme(theme: str):
                                await ev(f"""(() => {{
                                    const b = document.getElementById('btnTheme');
                                    if (document.documentElement.dataset.theme !== {theme!r} && b) b.click();
                                }})()""")
                                await asyncio.sleep(0.08)

                            await send("Page.enable")
                            await send("Runtime.enable")
                            await send("Network.enable")

                            # --- 1. Desktop Hub load + utils.js csvCell / safeUrl / esc checks ---
                            await set_vp(1440, 900, dpr=1, mobile=False)
                            await load_url("/", "document.querySelectorAll('.cat-card').length === 25")

                            results["utils"] = await ev("""(async () => {
                                const u = await import('/assets/utils.js');
                                return {
                                    csvEq: u.csvCell('=SUM(A1:A2)'),
                                    csvPlus: u.csvCell('+1'),
                                    csvMinus: u.csvCell('-1'),
                                    csvAt: u.csvCell('@cmd'),
                                    csvPipe: u.csvCell('|pipe'),
                                    csvTab: u.csvCell('\\tfoo'),
                                    csvLeadNlEq: u.csvCell('\\n=SUM(A1:A2)'),
                                    csvLeadSpaceEq: u.csvCell('  =SUM(A1:A2)'),
                                    csvQuote: u.csvCell('24" FHD'),
                                    safeBad: u.safeUrl('javascript:alert(1)'),
                                    safeGood: u.safeUrl('https://kaspi.kz/p/1'),
                                    escVal: u.esc('<script>"\\\'&'),
                                };
                            })()""")

                            # --- 2. Hub UI: 25 cards, 4 group filter pills, search + empty reset ---
                            results["hub"] = await ev("""(() => {
                                const initCards = document.querySelectorAll('.cat-card').length;
                                const title = document.title;
                                const groupCounts = {};
                                ['pc', 'devices', 'peripherals', 'home'].forEach(g => {
                                    document.querySelector(`.hub-group-pill[data-group="${g}"]`).click();
                                    groupCounts[g] = document.querySelectorAll('.cat-card').length;
                                });
                                document.querySelector('.hub-group-pill[data-group="ALL"]').click();
                                const allRestored = document.querySelectorAll('.cat-card').length;
                                const s = document.getElementById('hubSearch');
                                s.value = 'zzzz_no_such_category';
                                s.dispatchEvent(new Event('input', { bubbles: true }));
                                const emptyShown = Boolean(document.querySelector('.hub-empty'));
                                document.getElementById('hubResetBtn').click();
                                const afterReset = document.querySelectorAll('.cat-card').length;
                                return { initCards, title, groupCounts, allRestored, emptyShown, afterReset };
                            })()""")

                            # --- 3. Client-side SPA nav: Hub card -> /gpus, Ctrl+K -> /meat_grinders ---
                            await ev("window.__SPA_MARKER__ = 42; document.querySelector('a[data-nav=\"/gpus\"]').click();")
                            await wait_for("window.__STUDIO_DEBUG__?.slug === 'gpus' && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                            marker_after_card = await ev("window.__SPA_MARKER__")

                            await ev("""(() => {
                                document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true }));
                                const inp = document.getElementById('cmdSearch');
                                inp.value = 'мяс';
                                inp.dispatchEvent(new Event('input', { bubbles: true }));
                                inp.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
                            })()""")
                            await wait_for("window.__STUDIO_DEBUG__?.slug === 'meat_grinders' && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                            marker_after_cmd = await ev("window.__SPA_MARKER__")
                            cmd_closed_after_enter = await ev("!document.getElementById('cmdPaletteModal').classList.contains('open')")
                            results["spa_nav"] = {
                                "marker_after_card": marker_after_card,
                                "marker_after_cmd": marker_after_cmd,
                                "cmd_closed_after_enter": cmd_closed_after_enter,
                            }

                            # --- 4. Single-store DNS-only checks on /meat_grinders & /fridges ---
                            single_store_res = {}
                            for slug in ("meat_grinders", "fridges"):
                                await spa_nav(f"/{slug}", f"window.__STUDIO_DEBUG__?.slug === {slug!r} && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                                single_store_res[slug] = await ev("""(() => {
                                    const dbg = window.__STUDIO_DEBUG__;
                                    const isHidden = (id) => {
                                        const el = document.getElementById(id);
                                        return !el || getComputedStyle(el).display === 'none';
                                    };
                                    const multi = dbg.hasMultiStores();
                                    return {
                                        hasMulti: multi,
                                        storeBarHidden: isHidden('storeBar'),
                                        btnStoreLinesHidden: isHidden('btnStoreLines'),
                                        ladderStorePillsHidden: isHidden('ladderStorePills'),
                                        consistent: multi ? !isHidden('storeBar') : isHidden('storeBar'),
                                        hasDns: dbg.getFiltered().some(x => x.st === 'DNS-Shop.kz'),
                                    };
                                })()""")
                            results["single_store"] = single_store_res

                            # --- 5. /ram AM5 gaming + Favorites constraint regression ---
                            await spa_nav("/ram", "window.__STUDIO_DEBUG__?.slug === 'ram' && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                            results["ram"] = await ev("""(() => {
                                const dbg = window.__STUDIO_DEBUG__;
                                const st = dbg.getState();
                                const raw = dbg.getRawData();
                                const ddr4 = raw.find(x => x.main && !x.susp && !x.dup && x.f1 === 'DDR4');
                                const prevFav = new Set(st.favorites);
                                st.preset = 'gaming';
                                st.onlyFav = false;
                                dbg.applyFiltersAndRender();
                                const filteredAllDdr5 = dbg.getFiltered().every(x => x.f1 === 'DDR5');
                                const mid = dbg.getFiltered()[Math.floor(dbg.getFiltered().length / 2)];
                                dbg.openInspector(mid.id);
                                const ids = [...document.querySelectorAll('#insBody .alt-item[data-open]')].map(e => e.dataset.open);
                                const alts = ids.map(id => raw.find(x => x.id === id)).filter(Boolean);
                                if (ddr4) st.favorites.add(ddr4.id);
                                st.onlyFav = true;
                                dbg.applyFiltersAndRender();
                                const ddr4Leaked = ddr4 ? dbg.getFiltered().some(x => x.id === ddr4.id) : false;
                                const favFilteredAllDdr5 = dbg.getFiltered().every(x => x.f1 === 'DDR5');
                                st.onlyFav = false;
                                st.favorites.clear();
                                prevFav.forEach(id => st.favorites.add(id));
                                dbg.closeAllOverlays();
                                return {
                                    hasDdr4Sample: Boolean(ddr4),
                                    filteredAllDdr5,
                                    altCount: alts.length,
                                    allDdr5Alts: alts.every(x => x.f1 === 'DDR5'),
                                    ddr4Leaked,
                                    favFilteredAllDdr5,
                                };
                            })()""")

                            # --- 6. Dual-store Pareto curves, Bug #4 (non-idx Y-axis), and decisionPair/paretoLadder parity ---
                            dual_store_res = {}
                            for slug, non_idx_axis in (("monitors", "m1"), ("gpus", "m2")):
                                await spa_nav(f"/{slug}", f"window.__STUDIO_DEBUG__?.slug === {slug!r} && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                                dual_store_res[slug] = await ev(f"""(async () => {{
                                    const dbg = window.__STUDIO_DEBUG__;
                                    const st = dbg.getState();
                                    dbg.setDesktopView('chart');
                                    st.store = 'ALL';
                                    st.showStoreLines = true;
                                    st.onlyPareto = false;
                                    st.yAxis = 'idx';
                                    dbg.applyFiltersAndRender();
                                    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                                    const countColors = () => {{
                                        const cv = document.getElementById('paretoCanvas');
                                        const ctx = cv.getContext('2d');
                                        const img = ctx.getImageData(0, 0, cv.width, cv.height).data;
                                        let redPx = 0, bluePx = 0;
                                        for (let i = 0; i < img.length; i += 4) {{
                                            const r = img[i], g = img[i + 1], b = img[i + 2], a = img[i + 3];
                                            if (a < 100) continue;
                                            if (r > 180 && g < 110 && b < 110) redPx++;
                                            if (b > 170 && r < 110 && g < 150) bluePx++;
                                        }}
                                        return {{ redPx, bluePx }};
                                    }};
                                    const idxColors = countColors();
                                    // Verify decisionPair & paretoLadder price/ID parity
                                    const optCard = document.querySelector('#decisionPair .dp-card.is-opt');
                                    const optId = optCard ? optCard.dataset.open : null;
                                    const optPriceTxt = optCard ? (optCard.querySelector('.dp-price')?.textContent || '').replace(/[^\\d]/g, '') : '';
                                    const ladderOpt = document.querySelector('#paretoLadder .ladder-step.is-opt');
                                    const ladderOptId = ladderOpt ? ladderOpt.dataset.open : null;
                                    const ladderOptPriceTxt = ladderOpt ? (ladderOpt.querySelector('.ladder-price')?.textContent || '').replace(/[^\\d]/g, '') : '';
                                    // Bug #4: switch to non-idx Y-axis and confirm Pareto dots remain painted
                                    st.yAxis = {non_idx_axis!r};
                                    const selY = document.getElementById('fYAxis');
                                    if (selY) selY.value = {non_idx_axis!r};
                                    dbg.applyFiltersAndRender();
                                    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                                    const nonIdxColors = countColors();
                                    return {{
                                        hasMulti: dbg.hasMultiStores(),
                                        storeBarShown: getComputedStyle(document.getElementById('storeBar')).display !== 'none',
                                        btnStoreLinesShown: getComputedStyle(document.getElementById('btnStoreLines')).display !== 'none',
                                        ladderPillsShown: getComputedStyle(document.getElementById('ladderStorePills')).display !== 'none',
                                        idxRedPx: idxColors.redPx,
                                        idxBluePx: idxColors.bluePx,
                                        nonIdxRedPx: nonIdxColors.redPx,
                                        nonIdxBluePx: nonIdxColors.bluePx,
                                        optId,
                                        ladderOptId,
                                        optPriceTxt,
                                        ladderOptPriceTxt,
                                    }};
                                }})()""")
                            results["dual_store"] = dual_store_res

                            # --- 7. Mobile 390x844 UX: Hub h-scroll, preset/store h-scroll, btnResetBudget, onlyPareto, filterSheet, Escape stack ---
                            await set_vp(390, 844, dpr=2, mobile=True)
                            await load_url("/", "document.querySelectorAll('.cat-card').length === 25")
                            results["mob_hub"] = await ev("""(() => {
                                const el = document.getElementById('hubGroups');
                                const cs = getComputedStyle(el);
                                return {
                                    overflowX: cs.overflowX,
                                    scrollW: el.scrollWidth,
                                    clientW: el.clientWidth,
                                    docSW: document.documentElement.scrollWidth,
                                    winW: window.innerWidth,
                                };
                            })()""")

                            # Load /monitors fresh on mobile so isInitialMobile === true
                            await load_url("/monitors", "window.__STUDIO_DEBUG__?.slug === 'monitors' && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                            results["mob_monitors"] = await ev("""(() => {
                                const dbg = window.__STUDIO_DEBUG__;
                                const st = dbg.getState();
                                const pb = document.getElementById('presetBar');
                                const sb = document.getElementById('storeBar');
                                const btnReset = document.getElementById('btnResetBudget');
                                const resetHiddenInit = btnReset.hidden || getComputedStyle(btnReset).display === 'none' || btnReset.getBoundingClientRect().width === 0;
                                // Move budget slider -> btnResetBudget becomes visible
                                const prices = dbg.getFiltered().map(d => d.p).sort((a, b) => a - b);
                                const midP = prices[Math.floor(prices.length / 2)];
                                dbg.setBudgetSlider(midP);
                                const resetVisibleAfter = !btnReset.hidden && getComputedStyle(btnReset).display !== 'none' && btnReset.getBoundingClientRect().width > 0;
                                dbg.setBudgetSlider(null);
                                // Verify mobile onlyPareto default does NOT shrink Catalog
                                const onlyParetoInit = st.onlyPareto;
                                const catCountWithPareto = dbg.getFiltered().length;
                                st.onlyPareto = false;
                                dbg.applyFiltersAndRender();
                                const catCountWithoutPareto = dbg.getFiltered().length;
                                st.onlyPareto = onlyParetoInit;
                                dbg.applyFiltersAndRender();
                                return {
                                    presetOverflowX: getComputedStyle(pb).overflowX,
                                    presetScrollW: pb.scrollWidth,
                                    presetClientW: pb.clientWidth,
                                    storeOverflowX: getComputedStyle(sb).overflowX,
                                    storeScrollW: sb.scrollWidth,
                                    storeClientW: sb.clientWidth,
                                    docSW: document.documentElement.scrollWidth,
                                    winW: window.innerWidth,
                                    resetHiddenInit,
                                    resetVisibleAfter,
                                    onlyParetoInit,
                                    catCountWithPareto,
                                    catCountWithoutPareto,
                                };
                            })()""")

                            # #filterSheet bottom-sheet (84dvh, scroll lock, apply button)
                            results["filter_sheet"] = await ev("""(() => {
                                const dbg = window.__STUDIO_DEBUG__;
                                const sheet = document.getElementById('filterSheet');
                                dbg.openFilterSheet();
                                const open = sheet.classList.contains('open');
                                const panel = sheet.querySelector('.sheet-panel') || sheet.firstElementChild;
                                const maxH = panel ? getComputedStyle(panel).maxHeight : '';
                                const panelRect = panel ? panel.getBoundingClientRect() : null;
                                const bodyLocked = document.body.classList.contains('modal-open');
                                const applyBtn = document.getElementById('btnSheetApply');
                                const applyExists = Boolean(applyBtn);
                                if (applyBtn) applyBtn.click();
                                const closedAfterApply = !sheet.classList.contains('open');
                                return {
                                    open,
                                    maxH,
                                    panelH: panelRect ? Math.round(panelRect.height) : 0,
                                    vh: window.innerHeight,
                                    bodyLocked,
                                    applyExists,
                                    closedAfterApply,
                                };
                            })()""")

                            # EXACT single-layer Escape stack:
                            # Open Inspector -> Methodology -> FilterSheet -> Command Palette
                            # 4 Escape presses must close strictly 1 layer each time:
                            # #cmdPaletteModal -> #filterSheet -> #methodologyModal -> #inspectorDrawer
                            await ev("""(() => {
                                const dbg = window.__STUDIO_DEBUG__;
                                dbg.closeAllOverlays();
                                const firstId = dbg.getFiltered()[0].id;
                                dbg.openInspector(firstId);
                                document.getElementById('insMethBtn').click();
                                dbg.openFilterSheet();
                                document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true }));
                            })()""")
                            await asyncio.sleep(0.08)
                            stack_snap_expr = """({
                                cmd: document.getElementById('cmdPaletteModal').classList.contains('open'),
                                sheet: document.getElementById('filterSheet').classList.contains('open'),
                                meth: document.getElementById('methodologyModal').classList.contains('open'),
                                ins: document.getElementById('inspectorDrawer').classList.contains('open'),
                            })"""
                            esc_states = [await ev(stack_snap_expr)]
                            for _ in range(4):
                                await press_escape()
                                esc_states.append(await ev(stack_snap_expr))
                            results["escape_stack"] = esc_states

                            # --- 7b. Dark default theme + quiet flag error report popover ---
                            await ev("localStorage.removeItem('kts_theme')")
                            await load_url("/monitors", "window.__STUDIO_DEBUG__?.slug === 'monitors' && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                            default_theme = await ev("document.documentElement.dataset.theme")
                            await ev("window.__STUDIO_DEBUG__.openInspector(window.__STUDIO_DEBUG__.getFiltered()[0].id)")
                            await asyncio.sleep(0.06)
                            await ev("document.getElementById('btnReportError').click()")
                            await asyncio.sleep(0.06)
                            rep_open = await ev("({popVisible: !document.getElementById('reportPopover').hidden, insOpen: document.getElementById('inspectorDrawer').classList.contains('open'), ariaExp: document.getElementById('btnReportError').getAttribute('aria-expanded')})")
                            await press_escape()
                            rep_esc = await ev("({popVisible: !document.getElementById('reportPopover').hidden, insOpen: document.getElementById('inspectorDrawer').classList.contains('open')})")
                            await ev("document.getElementById('btnReportError').click()")
                            await asyncio.sleep(0.04)
                            await ev("document.getElementById('btnReportSubmit').click()")
                            await wait_for("document.getElementById('reportStatus')?.textContent.includes('Записано')", timeout=5.0)
                            rep_status = await ev("document.getElementById('reportStatus').textContent")
                            await ev("window.__STUDIO_DEBUG__.closeAllOverlays()")
                            results["dark_and_report"] = {
                                "default_theme": default_theme,
                                "rep_open": rep_open,
                                "rep_esc": rep_esc,
                                "rep_status": rep_status,
                            }

                            # --- 8b. Pareto v3 checks: Logo #3, Hub deals, Deal Radar, Small Multiples, Bump Chart, Radar Compare & 5 mobile tabs ---
                            await set_vp(1440, 900, dpr=1, mobile=False)
                            await spa_nav("/", "document.querySelectorAll('.cat-card').length === 25")
                            v3_hub = await ev("""(() => ({
                                hasLogoSvg: Boolean(document.querySelector('.pareto-logo-svg')),
                                hubTitle: document.title,
                                h1: document.querySelector('h1')?.textContent || '',
                                hubDealCards: document.querySelectorAll('#hubDealsSection .deal-radar-card').length,
                                hasBrandFavicon: (document.querySelector('link[rel=\"icon\"]')?.getAttribute('href') || '').includes('ef4444'),
                            }))()""")
                            await spa_nav("/monitors", "window.__STUDIO_DEBUG__?.slug === 'monitors' && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                            await set_theme("dark")
                            v3_mon = await ev("""(() => {
                                const dbg = window.__STUDIO_DEBUG__;
                                const dealCards = document.querySelectorAll('#dealRadarSection .deal-radar-card').length;
                                dbg.setDesktopView('specs');
                                const smPanels = document.querySelectorAll('#smallMultiplesGrid .sm-panel').length;
                                dbg.setDesktopView('scenarios');
                                const bumpSeries = document.querySelectorAll('#bumpChartWrap .bump-series').length;
                                const bumpNodes = document.querySelectorAll('#bumpChartWrap circle').length;
                                dbg.setDesktopView('chart');
                                const items = dbg.getFiltered();
                                dbg.openInspector(items[0].id);
                                const hasVerdict = Boolean(document.querySelector('#insBody .ins-verdict .verdict-pill'));
                                const hasStandout = Boolean(document.querySelector('#insBody .bd-fill-standout'));
                                const st = dbg.getState();
                                st.compare = [items[0].id, items[1].id];
                                document.getElementById('btnOpenCompare').click();
                                const hasRadar = Boolean(document.querySelector('#compareBody .radar-svg'));
                                dbg.closeAllOverlays();
                                st.compare = [];
                                return { dealCards, smPanels, bumpSeries, bumpNodes, hasVerdict, hasStandout, hasRadar };
                            })()""")
                            await set_vp(390, 844, dpr=2, mobile=True)
                            v3_mob_tabs = await ev("""(() => {
                                const dbg = window.__STUDIO_DEBUG__;
                                const out = {};
                                for (const t of ['ladder', 'deals', 'chart', 'specs', 'catalog']) {
                                    dbg.setMobileView(t);
                                    out[t] = { sw: document.documentElement.scrollWidth, iw: window.innerWidth };
                                }
                                dbg.setMobileView('ladder');
                                return out;
                            })()""")
                            results["v3"] = {"hub": v3_hub, "mon": v3_mon, "mob_tabs": v3_mob_tabs}

                            # --- 8. Responsive sweep: 390x844 (light/dark), 768x1024, 1440x900 ---
                            pages = [
                                ("/", "document.querySelectorAll('.cat-card').length === 25"),
                                ("/gpus", "window.__STUDIO_DEBUG__?.slug === 'gpus' && window.__STUDIO_DEBUG__.getFiltered().length > 0"),
                                ("/laptops", "window.__STUDIO_DEBUG__?.slug === 'laptops' && window.__STUDIO_DEBUG__.getFiltered().length > 0"),
                                ("/fridges", "window.__STUDIO_DEBUG__?.slug === 'fridges' && window.__STUDIO_DEBUG__.getFiltered().length > 0"),
                                ("/meat_grinders", "window.__STUDIO_DEBUG__?.slug === 'meat_grinders' && window.__STUDIO_DEBUG__.getFiltered().length > 0"),
                            ]
                            vp_results: dict = {}
                            for route_path, ready_expr in pages:
                                page_res: dict = {}
                                for vp_key, (w, h, dpr, mob) in (
                                    ("390x844", (390, 844, 2, True)),
                                    ("768x1024", (768, 1024, 1, True)),
                                    ("1440x900", (1440, 900, 1, False)),
                                ):
                                    await set_vp(w, h, dpr=dpr, mobile=mob)
                                    await spa_nav(route_path, ready_expr)
                                    await set_theme("light")
                                    page_res[vp_key] = await ev("""(() => {
                                        const iw = window.innerWidth;
                                        const sw = document.documentElement.scrollWidth;
                                        const navInner = document.querySelector('.studio-nav-inner');
                                        const navOverflow = Boolean(navInner && navInner.scrollWidth > navInner.clientWidth + 1);
                                        return { iw, sw, navOverflow };
                                    })()""")
                                    if vp_key == "390x844":
                                        await set_theme("dark")
                                        page_res["390x844_dark"] = await ev(
                                            "({iw: window.innerWidth, sw: document.documentElement.scrollWidth, theme: document.documentElement.dataset.theme})"
                                        )
                                        await set_theme("light")
                                vp_results[route_path] = page_res
                            results["responsive"] = vp_results
                            results["runtime"] = {
                                "js_exceptions": js_exceptions,
                                "bad_responses": bad_responses,
                                "failed_loads": failed_loads,
                            }
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                return results

            res = asyncio.run(run_all_cdp())

        # --- Runtime hygiene ---
        rt = res["runtime"]
        self.assertEqual(rt["js_exceptions"], [], f"Uncaught JS exceptions: {rt['js_exceptions']}")
        self.assertEqual(rt["bad_responses"], [], f"HTTP >=400 same-origin responses: {rt['bad_responses']}")
        self.assertEqual(rt["failed_loads"], [], f"Failed same-origin network loads: {rt['failed_loads']}")

        # --- utils.js csvCell / safeUrl / esc ---
        u = res["utils"]
        self.assertEqual(u["csvEq"], '"\'=SUM(A1:A2)"')
        self.assertEqual(u["csvPlus"], '"\'+1"')
        self.assertEqual(u["csvMinus"], '"\'-1"')
        self.assertEqual(u["csvAt"], '"\'@cmd"')
        self.assertEqual(u["csvPipe"], '"\'|pipe"')
        self.assertTrue(u["csvTab"].startswith('"\''), f"Leading tab not neutralized: {u['csvTab']!r}")
        self.assertTrue(u["csvLeadNlEq"].startswith('"\''), f"Leading newline formula not neutralized: {u['csvLeadNlEq']!r}")
        self.assertTrue(u["csvLeadSpaceEq"].startswith('"\''), f"Leading space formula not neutralized: {u['csvLeadSpaceEq']!r}")
        self.assertEqual(u["csvQuote"], '"24"" FHD"')
        self.assertEqual(u["safeBad"], "#")
        self.assertEqual(u["safeGood"], "https://kaspi.kz/p/1")
        self.assertEqual(u["escVal"], "&lt;script&gt;&quot;&#39;&amp;")

        # --- Hub ---
        hub = res["hub"]
        self.assertEqual(hub["initCards"], 25)
        self.assertIn("(25 категорий)", hub["title"])
        self.assertEqual(hub["groupCounts"], EXPECTED_GROUPS)
        self.assertEqual(hub["allRestored"], 25)
        self.assertTrue(hub["emptyShown"])
        self.assertEqual(hub["afterReset"], 25)

        # --- Client-side SPA nav ---
        nav = res["spa_nav"]
        self.assertEqual(nav["marker_after_card"], 42, "Hub card click triggered full page reload")
        self.assertEqual(nav["marker_after_cmd"], 42, "Ctrl+K navigation triggered full page reload")
        self.assertTrue(nav["cmd_closed_after_enter"])

        # --- Single-store hides store controls; multi-store shows them ---
        for slug, ss in res["single_store"].items():
            self.assertTrue(ss["hasDns"], f"{slug} missing DNS-Shop.kz records")
            if ss["hasMulti"]:
                self.assertFalse(ss["storeBarHidden"], f"{slug} #storeBar should be visible for multi-store")
                self.assertFalse(ss["btnStoreLinesHidden"], f"{slug} #btnStoreLines should be visible for multi-store")
            else:
                self.assertTrue(ss["storeBarHidden"], f"{slug} #storeBar should be hidden")
                self.assertTrue(ss["btnStoreLinesHidden"], f"{slug} #btnStoreLines should be hidden")
                self.assertTrue(ss["ladderStorePillsHidden"], f"{slug} #ladderStorePills should be hidden")

        # --- RAM AM5 + Favorites ---
        ram = res["ram"]
        self.assertTrue(ram["hasDdr4Sample"])
        self.assertTrue(ram["filteredAllDdr5"])
        self.assertGreater(ram["altCount"], 0)
        self.assertTrue(ram["allDdr5Alts"])
        self.assertFalse(ram["ddr4Leaked"], "DDR4 leaked into AM5 gaming preset via Favorites")
        self.assertTrue(ram["favFilteredAllDdr5"])

        # --- Dual-store Pareto curves, Bug #4, and decisionPair/paretoLadder parity ---
        for slug, ds in res["dual_store"].items():
            self.assertTrue(ds["hasMulti"], slug)
            self.assertTrue(ds["storeBarShown"], f"{slug} #storeBar hidden")
            self.assertTrue(ds["btnStoreLinesShown"], f"{slug} #btnStoreLines hidden")
            self.assertTrue(ds["ladderPillsShown"], f"{slug} #ladderStorePills hidden")
            self.assertGreater(ds["idxRedPx"], 10, f"{slug} missing Kaspi red Pareto curve on idx")
            self.assertGreater(ds["idxBluePx"], 10, f"{slug} missing DNS blue Pareto curve on idx")
            self.assertGreater(ds["nonIdxRedPx"] + ds["nonIdxBluePx"], 10, f"{slug} Bug #4: Pareto dots missing on non-idx Y-axis")
            self.assertIsNotNone(ds["optId"], f"{slug} #decisionPair missing optimum card")
            self.assertEqual(ds["optId"], ds["ladderOptId"], f"{slug} decisionPair/paretoLadder ID mismatch")
            self.assertEqual(ds["optPriceTxt"], ds["ladderOptPriceTxt"], f"{slug} decisionPair/paretoLadder price mismatch")

        # --- Mobile Hub & Monitors horizontal scroll, budget reset, onlyPareto ---
        mh = res["mob_hub"]
        self.assertIn(mh["overflowX"], ("auto", "scroll"))
        self.assertGreater(mh["scrollW"], mh["clientW"], "#hubGroups did not overflow horizontally on 390px")
        self.assertLessEqual(mh["docSW"], mh["winW"] + 1)

        mm = res["mob_monitors"]
        self.assertIn(mm["presetOverflowX"], ("auto", "scroll"))
        self.assertGreater(mm["presetScrollW"], mm["presetClientW"], "#presetBar did not overflow horizontally on 390px")
        self.assertIn(mm["storeOverflowX"], ("auto", "scroll"))
        self.assertLessEqual(mm["docSW"], mm["winW"] + 1)
        self.assertTrue(mm["resetHiddenInit"], "#btnResetBudget must be hidden at Любой бюджет")
        self.assertTrue(mm["resetVisibleAfter"], "#btnResetBudget must appear when slider moved")
        self.assertTrue(mm["onlyParetoInit"], "Mobile chart default onlyPareto should be true")
        self.assertEqual(
            mm["catCountWithPareto"], mm["catCountWithoutPareto"],
            "Mobile onlyPareto must NOT shrink Catalog",
        )

        # --- #filterSheet bottom-sheet ---
        fs = res["filter_sheet"]
        self.assertTrue(fs["open"])
        self.assertTrue(fs["bodyLocked"], "#filterSheet did not lock body scroll")
        self.assertLessEqual(fs["panelH"], int(fs["vh"] * 0.85) + 1, f"#filterSheet exceeds ~84dvh: {fs}")
        self.assertTrue(fs["applyExists"])
        self.assertTrue(fs["closedAfterApply"])

        # --- Exact single-layer Escape stack ---
        expected_stack = [
            {"cmd": True,  "sheet": True,  "meth": True,  "ins": True},
            {"cmd": False, "sheet": True,  "meth": True,  "ins": True},
            {"cmd": False, "sheet": False, "meth": True,  "ins": True},
            {"cmd": False, "sheet": False, "meth": False, "ins": True},
            {"cmd": False, "sheet": False, "meth": False, "ins": False},
        ]
        self.assertEqual(res["escape_stack"], expected_stack, f"Escape stack mismatch: {res['escape_stack']}")

        # --- Dark default theme + quiet flag popover + live POST /api/report ---
        dr = res["dark_and_report"]
        self.assertEqual(dr["default_theme"], "dark", "Default theme must be dark when kts_theme is unset")
        self.assertTrue(dr["rep_open"]["popVisible"])
        self.assertTrue(dr["rep_open"]["insOpen"])
        self.assertEqual(dr["rep_open"]["ariaExp"], "true")
        self.assertFalse(dr["rep_esc"]["popVisible"], "Escape should close #reportPopover first")
        self.assertTrue(dr["rep_esc"]["insOpen"], "Escape on #reportPopover must NOT close #inspectorDrawer")
        self.assertIn("Записано", dr["rep_status"])

        # --- Pareto v3 assertions ---
        v3 = res["v3"]
        self.assertTrue(v3["hub"]["hasLogoSvg"], "Missing Logo #3 inline SVG")
        self.assertTrue(v3["hub"]["hasBrandFavicon"], "Missing Logo #3 SVG favicon")
        self.assertIn("Pareto", v3["hub"]["hubTitle"])
        self.assertIn("переплата", v3["hub"]["h1"])
        self.assertGreaterEqual(v3["hub"]["hubDealCards"], 4, "Hub Deal Radar should show >= 4 cross-store deals")
        self.assertGreaterEqual(v3["mon"]["dealCards"], 2, "Monitors Deal Radar should show >= 2 deals")
        self.assertEqual(v3["mon"]["smPanels"], 4, "Small Multiples should render 4 real-unit panels")
        self.assertGreaterEqual(v3["mon"]["bumpSeries"], 2, "Bump Chart should render model series")
        self.assertGreaterEqual(v3["mon"]["bumpNodes"], 8, "Bump Chart should render numbered rank nodes")
        self.assertTrue(v3["mon"]["hasVerdict"], "Inspector missing plain-language verdict")
        self.assertTrue(v3["mon"]["hasRadar"], "Compare modal missing 8-axis Radar SVG")
        for tab, m in v3["mob_tabs"].items():
            self.assertLessEqual(m["sw"], m["iw"] + 1, f"Mobile tab {tab!r} overflowed: {m}")

        # --- Responsive sweep ---
        for route_path, pr in res["responsive"].items():
            for vp in ("390x844", "768x1024", "1440x900"):
                m = pr[vp]
                self.assertLessEqual(m["sw"], m["iw"] + 1, f"{route_path} overflows at {vp}: {m}")
            dk = pr["390x844_dark"]
            self.assertEqual(dk["theme"], "dark", f"{route_path} dark theme toggle failed")
            self.assertLessEqual(dk["sw"], dk["iw"] + 1, f"{route_path} overflows in dark 390x844: {dk}")
            self.assertFalse(pr["1440x900"]["navOverflow"], f"{route_path} desktop nav overflowed at 1440x900")


if __name__ == "__main__":
    unittest.main()

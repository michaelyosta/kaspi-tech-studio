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
    "devices": 5,
    "peripherals": 4,
    "home": 7,
}
EXPECTED_SLUGS = [
    "monitors", "cpus", "gpus", "motherboards", "ram", "ssds", "hdds", "psu", "coolers", "cases",
    "laptops", "smartphones", "tablets", "tvs", "tv_boxes",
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

        # _redirects: NO /index.html -> / loop rule; exact 28 rules (26 slugs + 2 global_monitors -> /monitors)
        redirects = (STUDIO_DIR / "_redirects").read_text(encoding="utf-8")
        redirect_lines = [ln.strip() for ln in redirects.splitlines() if ln.strip()]
        self.assertEqual(len(redirect_lines), 28, f"Expected 28 redirects, got {len(redirect_lines)}: {redirect_lines}")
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

        # Deterministic content-hash cache busting across index.html and ES module imports
        ver_m = re.search(r'/assets/app\.js\?v=([0-9a-f]{10})', index_html)
        self.assertIsNotNone(ver_m, "studio/index.html missing ?v=<10-hex> on /assets/app.js")
        ver = ver_m.group(1)
        self.assertIn(f'/assets/theme.css?v={ver}', index_html)
        self.assertIn(f'/assets/app.css?v={ver}', index_html)
        self.assertIn(f'/assets/app.js?v={ver}', index_html)
        built_app_js = (STUDIO_DIR / "assets" / "app.js").read_text(encoding="utf-8")
        built_cat_js = (STUDIO_DIR / "assets" / "category.js").read_text(encoding="utf-8")
        self.assertIn(f'import("./category.js?v={ver}")', built_app_js)
        self.assertIn(f'from "./utils.js?v={ver}"', built_cat_js)
        self.assertIn(f'from "./icons.js?v={ver}"', built_cat_js)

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
        self.assertEqual(manifest["category_count"], 26)
        self.assertEqual(len(cats), 26)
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

        # Methodology 26x8 alignment across Python source, exported methodology.json, and score_labels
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
                            await load_url("/", "document.querySelectorAll('.cat-card').length === 26")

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

                            # --- 2. Hub UI: 26 cards, 4 group filter pills, search + empty reset ---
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
                                        btnStoreLinesHidden: isHidden('lineModeToggle'),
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
                                        btnStoreLinesShown: getComputedStyle(document.getElementById('lineModeToggle')).display !== 'none',
                                        idxRedPx: idxColors.redPx,
                                        idxBluePx: idxColors.bluePx,
                                        nonIdxRedPx: nonIdxColors.redPx,
                                        nonIdxBluePx: nonIdxColors.bluePx,
                                    }};
                                }})()""")
                            results["dual_store"] = dual_store_res

                            # --- 7. Mobile 390x844 UX: Hub h-scroll, preset/store h-scroll, btnResetBudget, onlyPareto, filterSheet, Escape stack ---
                            await set_vp(390, 844, dpr=2, mobile=True)
                            await load_url("/", "document.querySelectorAll('.cat-card').length === 26")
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
                                // Move budget slider on 'deals' tab -> btnResetBudget becomes visible
                                dbg.setMobileView('deals');
                                const prices = dbg.getFiltered().map(d => d.p).sort((a, b) => a - b);
                                const midP = prices[Math.floor(prices.length / 2)];
                                dbg.setBudgetSlider(midP);
                                const resetVisibleAfter = !btnReset.hidden && getComputedStyle(btnReset).display !== 'none' && btnReset.getBoundingClientRect().width > 0;
                                dbg.setBudgetSlider(null);
                                dbg.setMobileView('chart');
                                const chips = document.getElementById('catChipsShell');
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
                                    presetHidden: getComputedStyle(pb).display === 'none',
                                    storeOverflowX: getComputedStyle(chips || sb).overflowX,
                                    storeScrollW: (chips || sb).scrollWidth,
                                    storeClientW: (chips || sb).clientWidth,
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
                            await spa_nav("/", "document.querySelectorAll('.cat-card').length === 26")
                            v3_hub = await ev("""(() => ({
                                hasLogoSvg: Boolean(document.querySelector('.pareto-logo-svg')),
                                hubTitle: document.title,
                                h1: document.querySelector('h1')?.textContent || '',
                                hubDealCards: document.querySelectorAll('#hubDealsSection .deal-radar-card').length,
                                explainerSteps: document.querySelectorAll('.hero-explainer .he-step').length,
                                hasBrandFavicon: (document.querySelector('link[rel=\"icon\"]')?.getAttribute('href') || '').includes('ef4444'),
                            }))()""")
                            await spa_nav("/monitors", "window.__STUDIO_DEBUG__?.slug === 'monitors' && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                            await set_theme("dark")
                            v3_mon = await ev("""(() => {
                                const dbg = window.__STUDIO_DEBUG__;
                                const dealCards = document.querySelectorAll('#dealRadarSection .deal-radar-card').length;
                                const geekBtn = document.getElementById('btnGeekMode');
                                const geekPanel = document.getElementById('geekPanel');
                                const geekHiddenInit = Boolean(geekPanel && geekPanel.hidden);
                                if (geekBtn) geekBtn.click();
                                const geekShownAfter = Boolean(geekPanel && !geekPanel.hidden && document.getElementById('weightsPanel') && document.getElementById('btnAudit'));
                                if (geekBtn) geekBtn.click();
                                const desktopTabsGone = !document.getElementById('desktopViewTabs');
                                const items = dbg.getFiltered();
                                dbg.openInspector(items[0].id);
                                const hasVerdict = Boolean(document.querySelector('#insBody .ins-verdict .verdict-pill'));
                                const hasStandout = Boolean(document.querySelector('#insBody .bd-fill-standout'));
                                const bdAnchors = document.querySelectorAll('#insBody .bd-anchor').length;
                                document.getElementById('insMethBtn').click();
                                const methProofCards = document.querySelectorAll('#methBody .meth-ex-card').length;
                                const methAnchorItems = document.querySelectorAll('#methBody .meth-anchor-item').length;
                                dbg.closeAllOverlays();
                                const st = dbg.getState();
                                st.compare = [items[0].id, items[1].id];
                                document.getElementById('btnOpenCompare').click();
                                const hasRadar = Boolean(document.querySelector('#compareBody .radar-svg'));
                                dbg.closeAllOverlays();
                                st.compare = [];
                                return { dealCards, geekHiddenInit, geekShownAfter, desktopTabsGone, hasVerdict, hasStandout, bdAnchors, methProofCards, methAnchorItems, hasRadar };
                            })()""")

                            # --- 8c. Wave 4 checks: sweet zone, store legend highlight, zoom+pan, clipping, contrast, mobile fixed bar / carousel / tap preview ---
                            await set_vp(1440, 900, dpr=1, mobile=False)
                            w4_desktop = {}
                            for w4_slug in ("monitors", "gpus", "laptops", "washers", "headphones", "mice"):
                                await spa_nav(f"/{w4_slug}", f"window.__STUDIO_DEBUG__?.slug === {w4_slug!r} && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                                await set_theme("dark")
                                w4_desktop[w4_slug] = await ev("""(async () => {
                                    const dbg = window.__STUDIO_DEBUG__;
                                    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                                    const cv = document.getElementById('paretoCanvas');
                                    const cvRect = cv.getBoundingClientRect();
                                    const b = dbg.getChartBounds();
                                    return {
                                        sweetCount: Number(cv.dataset.sweetCount || '0'),
                                        showStoreLinesDefault: dbg.getState().showStoreLines,
                                        canvasTop: Math.round(cvRect.top),
                                        canvasHeight: Math.round(cvRect.height),
                                        rawMinP: b ? b.rawMinP : null,
                                        minP: b ? b.minP : null,
                                    };
                                })()""")

                            # Interactive legend highlight, focus sweet zone, drag-pan & dblclick reset on /monitors
                            await spa_nav("/monitors", "window.__STUDIO_DEBUG__?.slug === 'monitors' && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                            await set_theme("light")
                            w4_interact = await ev("""(async () => {
                                const dbg = window.__STUDIO_DEBUG__;
                                const st = dbg.getState();
                                await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                                const btnSL = document.getElementById('btnStoreLines');
                                const btnSingle = document.getElementById('btnLineSingle');
                                const slInit = st.showStoreLines;
                                const slAriaInit = btnSL.getAttribute('aria-pressed');
                                btnSL.click();
                                const slAfter = st.showStoreLines;
                                const slAriaAfter = btnSL.getAttribute('aria-pressed');
                                await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                                const legBtn = document.querySelector('#chartLegend [data-leg-store]');
                                const legStore = legBtn ? legBtn.dataset.legStore : null;
                                if (legBtn) legBtn.click();
                                const hlAfterClick = st.highlightStore;
                                if (legBtn) legBtn.click();
                                const hlAfterToggle = st.highlightStore;
                                btnSingle.click(); // restore default false via segmented toggle
                                const slAriaRestore = btnSL.getAttribute('aria-pressed');

                                // Focus sweet zone -> zoomBox active, reset button visible
                                const cv = document.getElementById('paretoCanvas');
                                const sweetBefore = Number(cv.dataset.sweetCount || '0');
                                const szBefore = dbg.getChartBounds()?.sweetZone ? { ...dbg.getChartBounds().sweetZone } : null;
                                const btnFocus = document.getElementById('btnFocusSweet');
                                const btnReset = document.getElementById('btnResetZoom');
                                const resetHiddenInit = btnReset.hidden && getComputedStyle(btnReset).display === 'none';
                                btnFocus.click();
                                await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                                const z1 = st.zoomBox ? { ...st.zoomBox } : null;
                                const resetVisibleZoomed = !btnReset.hidden;
                                const sweetAfterFocus = Number(cv.dataset.sweetCount || '0');
                                const szAfterFocus = dbg.getChartBounds()?.sweetZone ? { ...dbg.getChartBounds().sweetZone } : null;

                                // Drag-pan canvas while zoomed (simulate mouse pointerdown -> move -> up)
                                const cr = cv.getBoundingClientRect();
                                const sx = cr.left + cr.width * 0.5;
                                const sy = cr.top + cr.height * 0.5;
                                cv.dispatchEvent(new PointerEvent('pointerdown', { clientX: sx, clientY: sy, button: 0, pointerType: 'mouse', pointerId: 1, bubbles: true }));
                                cv.dispatchEvent(new PointerEvent('pointermove', { clientX: sx - 120, clientY: sy + 30, button: 0, pointerType: 'mouse', pointerId: 1, bubbles: true }));
                                cv.dispatchEvent(new PointerEvent('pointerup', { clientX: sx - 120, clientY: sy + 30, button: 0, pointerType: 'mouse', pointerId: 1, bubbles: true }));
                                await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                                const z2 = st.zoomBox ? { ...st.zoomBox } : null;
                                const sweetAfterPan = Number(cv.dataset.sweetCount || '0');
                                const szAfterPan = dbg.getChartBounds()?.sweetZone ? { ...dbg.getChartBounds().sweetZone } : null;

                                // Double-click resets zoomBox to null
                                cv.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
                                await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                                const zAfterDbl = st.zoomBox;
                                const resetHiddenAfterDbl = btnReset.hidden;
                                const sweetAfterReset = Number(cv.dataset.sweetCount || '0');

                                // Real box-drag zoom across the sweet zone while unzoomed
                                const bx1 = cr.left + 80;
                                const by1 = cr.top + 40;
                                const bx2 = cr.left + cr.width * 0.45;
                                const by2 = cr.top + cr.height * 0.45;
                                cv.dispatchEvent(new PointerEvent('pointerdown', { clientX: bx1, clientY: by1, button: 0, pointerType: 'mouse', pointerId: 3, bubbles: true }));
                                cv.dispatchEvent(new PointerEvent('pointermove', { clientX: bx2, clientY: by2, button: 0, pointerType: 'mouse', pointerId: 3, bubbles: true }));
                                cv.dispatchEvent(new PointerEvent('pointerup', { clientX: bx2, clientY: by2, button: 0, pointerType: 'mouse', pointerId: 3, bubbles: true }));
                                await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                                const zBox = st.zoomBox ? { ...st.zoomBox } : null;
                                const sweetAfterBox = Number(cv.dataset.sweetCount || '0');
                                const szAfterBox = dbg.getChartBounds()?.sweetZone ? { ...dbg.getChartBounds().sweetZone } : null;
                                cv.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
                                await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));

                                // WCAG AA contrast checks in Light theme
                                const parseRgb = (str) => {
                                    const m = String(str || '').match(/rgba?\\(([^)]+)\\)/);
                                    if (!m) {
                                        const h = String(str || '').trim().replace('#', '');
                                        if (h.length === 6) return [parseInt(h.slice(0,2),16), parseInt(h.slice(2,4),16), parseInt(h.slice(4,6),16), 1];
                                        return [0,0,0,1];
                                    }
                                    const p = m[1].split(',').map(s => parseFloat(s.trim()));
                                    return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1];
                                };
                                const blend = (fg, bg) => {
                                    const a = fg[3];
                                    return [fg[0]*a + bg[0]*(1-a), fg[1]*a + bg[1]*(1-a), fg[2]*a + bg[2]*(1-a), 1];
                                };
                                const lum = ([r,g,b]) => {
                                    const c = [r,g,b].map(v => { v /= 255; return v <= 0.03928 ? v/12.92 : Math.pow((v+0.055)/1.055, 2.4); });
                                    return 0.2126*c[0] + 0.7152*c[1] + 0.0722*c[2];
                                };
                                const ratio = (a, b) => {
                                    const l1 = lum(a), l2 = lum(b);
                                    return (Math.max(l1,l2) + 0.05) / (Math.min(l1,l2) + 0.05);
                                };
                                const cs = getComputedStyle(document.documentElement);
                                const cardSoft = parseRgb(cs.getPropertyValue('--card-soft'));
                                const ttBg = blend(parseRgb(cs.getPropertyValue('--tooltip-bg')), parseRgb(cs.getPropertyValue('--card')));
                                const ttAcc = parseRgb(cs.getPropertyValue('--tooltip-accent'));
                                const greenInk = parseRgb(cs.getPropertyValue('--green-ink'));
                                const greenBg = blend(parseRgb(cs.getPropertyValue('--green-soft')), cardSoft);
                                const amberInk = parseRgb(cs.getPropertyValue('--amber-ink'));
                                const goldBg = blend(parseRgb(cs.getPropertyValue('--gold-soft')), cardSoft);
                                const techLine = parseRgb(cs.getPropertyValue('--technodom'));
                                const white = [255,255,255,1];
                                const probe = document.createElement('a');
                                probe.className = 'btn-primary store-shopkz';
                                probe.textContent = 'Shop.kz';
                                document.querySelector('.view-cat').appendChild(probe);
                                const pCs = getComputedStyle(probe);
                                const shopkzBtnContrast = Number(ratio(parseRgb(pCs.color), parseRgb(pCs.backgroundColor)).toFixed(2));
                                probe.remove();

                                return {
                                    slInit, slAfter, slAriaInit, slAriaAfter, slAriaRestore,
                                    legStore, hlAfterClick, hlAfterToggle,
                                    resetHiddenInit, z1, resetVisibleZoomed, z2, zAfterDbl, resetHiddenAfterDbl,
                                    sweetBefore, sweetAfterFocus, sweetAfterPan, sweetAfterReset,
                                    zBox, sweetAfterBox, szAfterBox,
                                    szBefore, szAfterFocus, szAfterPan,
                                    ttHintContrast: Number(ratio(ttAcc, ttBg).toFixed(2)),
                                    greenSoftContrast: Number(ratio(greenInk, greenBg).toFixed(2)),
                                    amberSoftContrast: Number(ratio(amberInk, goldBg).toFixed(2)),
                                    technodomLineContrast: Number(ratio(techLine, white).toFixed(2)),
                                    shopkzBtnContrast,
                                };
                            })()""")

                            # Mobile 390x844 & 360x780 Wave 4 checks
                            w4_mobile = {}
                            for vp_key, (mw, mh) in (("390x844", (390, 844)), ("360x780", (360, 780))):
                                await set_vp(mw, mh, dpr=2, mobile=True)
                                await set_theme("dark" if vp_key == "390x844" else "light")
                                await spa_nav("/", "document.querySelectorAll('.cat-card').length === 26")
                                hub_m = await ev("""(() => {
                                    const tracks = [...document.querySelectorAll('#hubDealsSection .dr-track')].map(el => Math.round(el.getBoundingClientRect().width));
                                    const heroH = Math.round(document.querySelector('.hero').getBoundingClientRect().height);
                                    const coreLabels = [...document.querySelectorAll('.hs-core .l')];
                                    const coreTruncated = coreLabels.some(el => el.scrollWidth > el.clientWidth + 1 || getComputedStyle(el).textOverflow === 'ellipsis');
                                    const dealsCnt = document.querySelector('.hub-deals-section .hub-section-cnt');
                                    const dealsCntText = dealsCnt ? dealsCnt.textContent.trim() : '';
                                    const dealsCntTruncated = dealsCnt ? (dealsCnt.scrollWidth > dealsCnt.clientWidth + 1 || getComputedStyle(dealsCnt).textOverflow === 'ellipsis') : false;
                                    const badge = document.querySelector('.hero-badge');
                                    const badgeOverflow = badge ? badge.scrollWidth > badge.clientWidth + 1 : false;
                                    const storesStrip = document.querySelector('.hero-stats-stores');
                                    const storesOverflow = storesStrip ? storesStrip.scrollWidth > storesStrip.clientWidth + 1 : false;
                                    const hubSearch = document.getElementById('hubSearch');
                                    const hsCs = hubSearch ? getComputedStyle(hubSearch) : null;
                                    const bodyMapMode = document.body.classList.contains('mobile-map-mode');
                                    const htmlMapMode = document.documentElement.classList.contains('mobile-map-mode');
                                    return {
                                        sw: document.documentElement.scrollWidth,
                                        iw: window.innerWidth,
                                        dealCards: document.querySelectorAll('#hubDealsSection .deal-radar-card').length,
                                        minDrTrack: tracks.length ? Math.min(...tracks) : 0,
                                        heroH,
                                        coreTruncated,
                                        dealsCntText,
                                        dealsCntTruncated,
                                        badgeOverflow,
                                        storesOverflow,
                                        hubSearchFont: hsCs ? hsCs.fontFamily : '',
                                        hubSearchSize: hsCs ? parseFloat(hsCs.fontSize) : 0,
                                        bodyMapMode,
                                        htmlMapMode,
                                    };
                                })()""")
                                await spa_nav("/monitors", "window.__STUDIO_DEBUG__?.slug === 'monitors' && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                                mon_m = await ev("""(async () => {
                                    const dbg = window.__STUDIO_DEBUG__;
                                    const tabs = document.getElementById('mobileViewTabs');
                                    const tcs = getComputedStyle(tabs);
                                    const btns = [...tabs.querySelectorAll('.vt-btn')];
                                    const btnTops = new Set(btns.map(b => Math.round(b.getBoundingClientRect().top)));
                                    const btnClipped = btns.some(b => {
                                        const sp = b.querySelector('span');
                                        return sp && sp.scrollWidth > sp.clientWidth + 1;
                                    });
                                    const defaultMobileView = dbg.getState().mobileView;
                                    const scrollPadBottom = parseFloat(getComputedStyle(document.documentElement).scrollPaddingBottom || '0');
                                    // Full-screen zero-scroll mobile Pareto map + floating bottom place-card on dot tap
                                    dbg.setMobileView('chart');
                                    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                                    const cv = document.getElementById('paretoCanvas');
                                    const cr = cv.getBoundingClientRect();
                                    const mSearch = document.getElementById('mSearch');
                                    const msCs = mSearch ? getComputedStyle(mSearch) : null;
                                    const docSH = document.documentElement.scrollHeight;
                                    const winH = window.innerHeight;
                                    const mapModeActive = document.body.classList.contains('mobile-map-mode') && document.documentElement.classList.contains('mobile-map-mode');
                                    const b = dbg.getChartBounds();
                                    const p0 = dbg.getStoreParetos().combined[0];
                                    const tapX = cr.left + b.xScale(p0.p);
                                    const tapY = cr.top + b.yScale(p0.idx);
                                    cv.dispatchEvent(new PointerEvent('pointerdown', { clientX: tapX, clientY: tapY, pointerType: 'touch', pointerId: 2, bubbles: true }));
                                    cv.dispatchEvent(new PointerEvent('pointerup', { clientX: tapX, clientY: tapY, pointerType: 'touch', pointerId: 2, bubbles: true }));
                                    cv.dispatchEvent(new MouseEvent('click', { clientX: tapX, clientY: tapY, bubbles: true }));
                                    await new Promise(r => requestAnimationFrame(r));
                                    const cms = document.getElementById('chartMobileSelection');
                                    const cmsShown = Boolean(cms && !cms.hidden && cms.textContent.trim().length > 0);
                                    const cmsRect = cmsShown ? cms.getBoundingClientRect() : null;
                                    const tabsRect = tabs.getBoundingClientRect();
                                    const cmsAboveTabs = cmsRect ? (cmsRect.bottom <= tabsRect.top + 2 && cmsRect.top >= 0) : false;
                                    const ttHidden = getComputedStyle(document.getElementById('tooltip')).display === 'none';
                                    return {
                                        sw: document.documentElement.scrollWidth,
                                        iw: window.innerWidth,
                                        docSH,
                                        winH,
                                        canvasW: Math.round(cr.width),
                                        canvasH: Math.round(cr.height),
                                        mapModeActive,
                                        hasBtnFont: Boolean(document.getElementById('btnFont')),
                                        hasSbtnFont: Boolean(document.getElementById('sbtnFont')),
                                        hasSbtnTheme: Boolean(document.getElementById('sbtnTheme')),
                                        fontAttr: document.documentElement.dataset.font || '',
                                        bodyFont: getComputedStyle(document.body).fontFamily || '',
                                        mSearchFont: msCs ? msCs.fontFamily : '',
                                        mSearchSize: msCs ? parseFloat(msCs.fontSize) : 0,
                                        tabsPos: tcs.position,
                                        tabsCount: btns.length,
                                        tabsRows: btnTops.size,
                                        btnClipped,
                                        defaultMobileView,
                                        scrollPadBottom,
                                        cmsShown,
                                        cmsAboveTabs,
                                        ttHidden,
                                    };
                                })()""")
                                w4_mobile[vp_key] = {"hub": hub_m, "mon": mon_m}
                            # Landscape phone 852x393 stays in mobile-map-mode with left rail & >=90% canvas area
                            await set_vp(852, 393, dpr=2, mobile=True)
                            await set_theme("dark")
                            await spa_nav("/monitors", "window.__STUDIO_DEBUG__?.slug === 'monitors' && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                            w4_landscape = await ev("""(async () => {
                                const dbg = window.__STUDIO_DEBUG__;
                                dbg.setMobileView('chart');
                                await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                                const cv = document.getElementById('paretoCanvas');
                                const cr = cv.getBoundingClientRect();
                                const tabs = document.getElementById('mobileViewTabs');
                                const tr = tabs ? tabs.getBoundingClientRect() : null;
                                return {
                                    winW: window.innerWidth,
                                    winH: window.innerHeight,
                                    docSW: document.documentElement.scrollWidth,
                                    docSH: document.documentElement.scrollHeight,
                                    mapModeActive: document.body.classList.contains('mobile-map-mode') && document.documentElement.classList.contains('mobile-map-mode'),
                                    hasLandscapeRail: document.body.classList.contains('has-landscape-rail'),
                                    canvasW: Math.round(cr.width),
                                    canvasH: Math.round(cr.height),
                                    tabsRect: tr ? { x: Math.round(tr.left), y: Math.round(tr.top), w: Math.round(tr.width), h: Math.round(tr.height) } : null,
                                    hasBtnFont: Boolean(document.getElementById('btnFont')),
                                    hasSbtnFont: Boolean(document.getElementById('sbtnFont')),
                                    hasSbtnTheme: Boolean(document.getElementById('sbtnTheme')),
                                    fontAttr: document.documentElement.dataset.font || '',
                                    bodyFont: getComputedStyle(document.body).fontFamily || '',
                                };
                            })()""")
                            # Tablet 768x1024 /monitors must stay out of mobile-map-mode
                            await set_vp(768, 1024, dpr=1, mobile=True)
                            await spa_nav("/monitors", "window.__STUDIO_DEBUG__?.slug === 'monitors' && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                            w4_tablet = await ev("""(() => ({
                                mapModeBody: document.body.classList.contains('mobile-map-mode'),
                                mapModeHtml: document.documentElement.classList.contains('mobile-map-mode'),
                                hasLandscapeRail: document.body.classList.contains('has-landscape-rail'),
                                hasBtnFont: Boolean(document.getElementById('btnFont')),
                                hasSbtnFont: Boolean(document.getElementById('sbtnFont')),
                                fontAttr: document.documentElement.dataset.font || '',
                                bodyFont: getComputedStyle(document.body).fontFamily || '',
                            }))()""")
                            results["w4"] = {"desktop": w4_desktop, "interact": w4_interact, "mobile": w4_mobile, "landscape": w4_landscape, "tablet": w4_tablet}
                            await set_vp(390, 844, dpr=2, mobile=True)
                            v3_mob_tabs = await ev("""(() => {
                                const dbg = window.__STUDIO_DEBUG__;
                                const out = {};
                                for (const t of ['chart', 'deals', 'catalog']) {
                                    dbg.setMobileView(t);
                                    out[t] = { sw: document.documentElement.scrollWidth, iw: window.innerWidth };
                                }
                                dbg.setMobileView('chart');
                                return out;
                            })()""")
                            results["v3"] = {"hub": v3_hub, "mon": v3_mon, "mob_tabs": v3_mob_tabs}

                            # --- 8. Responsive sweep: 390x844 (light/dark), 768x1024, 1440x900 ---
                            pages = [
                                ("/", "document.querySelectorAll('.cat-card').length === 26"),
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
                                        const mapMode = document.body.classList.contains('mobile-map-mode') || document.documentElement.classList.contains('mobile-map-mode');
                                        const hasLandscapeRail = document.body.classList.contains('has-landscape-rail');
                                        const hasBtnFont = Boolean(document.getElementById('btnFont'));
                                        const fontAttr = document.documentElement.dataset.font || '';
                                        const bodyFont = getComputedStyle(document.body).fontFamily || '';
                                        return { iw, sw, navOverflow, mapMode, hasLandscapeRail, hasBtnFont, fontAttr, bodyFont };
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
        self.assertEqual(hub["initCards"], 26)
        self.assertIn("(26 категорий)", hub["title"])
        self.assertEqual(hub["groupCounts"], EXPECTED_GROUPS)
        self.assertEqual(hub["allRestored"], 26)
        self.assertTrue(hub["emptyShown"])
        self.assertEqual(hub["afterReset"], 26)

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
                self.assertFalse(ss["btnStoreLinesHidden"], f"{slug} #lineModeToggle should be visible for multi-store")
            else:
                self.assertTrue(ss["storeBarHidden"], f"{slug} #storeBar should be hidden")
                self.assertTrue(ss["btnStoreLinesHidden"], f"{slug} #lineModeToggle should be hidden")

        # --- RAM AM5 + Favorites ---
        ram = res["ram"]
        self.assertTrue(ram["hasDdr4Sample"])
        self.assertTrue(ram["filteredAllDdr5"])
        self.assertGreater(ram["altCount"], 0)
        self.assertTrue(ram["allDdr5Alts"])
        self.assertFalse(ram["ddr4Leaked"], "DDR4 leaked into AM5 gaming preset via Favorites")
        self.assertTrue(ram["favFilteredAllDdr5"])

        # --- Dual-store Pareto curves and Bug #4 (non-idx Y-axis) ---
        for slug, ds in res["dual_store"].items():
            self.assertTrue(ds["hasMulti"], slug)
            self.assertTrue(ds["storeBarShown"], f"{slug} #storeBar hidden")
            self.assertTrue(ds["btnStoreLinesShown"], f"{slug} #lineModeToggle hidden")
            self.assertGreater(ds["idxRedPx"], 10, f"{slug} missing Kaspi red Pareto curve on idx")
            self.assertGreater(ds["idxBluePx"], 10, f"{slug} missing DNS blue Pareto curve on idx")
            self.assertGreater(ds["nonIdxRedPx"] + ds["nonIdxBluePx"], 10, f"{slug} Bug #4: Pareto dots missing on non-idx Y-axis")

        # --- Mobile Hub & Monitors horizontal scroll, budget reset, onlyPareto ---
        mh = res["mob_hub"]
        self.assertIn(mh["overflowX"], ("auto", "scroll"))
        self.assertGreater(mh["scrollW"], mh["clientW"], "#hubGroups did not overflow horizontally on 390px")
        self.assertLessEqual(mh["docSW"], mh["winW"] + 1)

        mm = res["mob_monitors"]
        self.assertTrue(mm["presetHidden"], "/monitors has no hard constraints so #presetBar should be hidden")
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
        self.assertGreaterEqual(v3["hub"]["hubDealCards"], 12, "Hub Deal Radar should show all 12 cross-store deals")
        self.assertEqual(v3["hub"]["explainerSteps"], 3, "Hub hero should render 3-step Pareto explainer")
        self.assertGreaterEqual(v3["mon"]["dealCards"], 2, "Monitors Deal Radar should show >= 2 deals")
        self.assertTrue(v3["mon"]["geekHiddenInit"], "#geekPanel must start collapsed")
        self.assertTrue(v3["mon"]["geekShownAfter"], "#btnGeekMode must reveal #geekPanel with #weightsPanel and #btnAudit")
        self.assertTrue(v3["mon"]["desktopTabsGone"], "#desktopViewTabs must be removed")
        self.assertTrue(v3["mon"]["hasVerdict"], "Inspector missing plain-language verdict")
        self.assertGreaterEqual(v3["mon"]["bdAnchors"], 4, "Inspector missing .bd-anchor scale proofs")
        self.assertEqual(v3["mon"]["methProofCards"], 2, "Methodology modal missing live Pareto example pair")
        self.assertGreaterEqual(v3["mon"]["methAnchorItems"], 2, "Methodology modal missing real-model scale anchors")
        self.assertTrue(v3["mon"]["hasRadar"], "Compare modal missing 8-axis Radar SVG")
        for tab, m in v3["mob_tabs"].items():
            self.assertLessEqual(m["sw"], m["iw"] + 1, f"Mobile tab {tab!r} overflowed: {m}")

        # --- Wave 4 / v4.2 assertions ---
        w4 = res["w4"]
        for slug in ("monitors", "gpus", "laptops", "washers"):
            d = w4["desktop"][slug]
            self.assertGreaterEqual(d["sweetCount"], 1, f"{slug} sweet zone must contain >= 1 model")
            self.assertFalse(d["showStoreLinesDefault"], f"{slug} showStoreLines default must be false")
        for slug in ("monitors", "gpus"):
            self.assertLess(w4["desktop"][slug]["canvasTop"], 620, f"{slug} canvas should sit above the fold on 1440x900")
            self.assertGreaterEqual(w4["desktop"][slug]["canvasHeight"], 460, f"{slug} desktop Pareto canvas should be large (>=460px)")
        for slug in ("headphones", "mice"):
            self.assertLess(w4["desktop"][slug]["rawMinP"], 1000, f"{slug} minP must allow < 1000 KZT items without clipping")

        wi = w4["interact"]
        self.assertFalse(wi["slInit"])
        self.assertTrue(wi["slAfter"])
        self.assertEqual(wi["slAriaInit"], "false")
        self.assertEqual(wi["slAriaAfter"], "true")
        self.assertEqual(wi["slAriaRestore"], "false")
        self.assertIsNotNone(wi["legStore"])
        self.assertEqual(wi["hlAfterClick"], wi["legStore"])
        self.assertIsNone(wi["hlAfterToggle"])
        self.assertTrue(wi["resetHiddenInit"])
        self.assertIsNotNone(wi["z1"], "Focus sweet zone must activate zoomBox")
        self.assertTrue(wi["resetVisibleZoomed"])
        self.assertIsNotNone(wi["z2"], "Pan must preserve zoomBox")
        self.assertGreater(wi["z2"]["minP"], wi["z1"]["minP"], "Drag-pan left must shift minP higher")
        self.assertIsNone(wi["zAfterDbl"], "Double-click must reset zoomBox to null")
        self.assertTrue(wi["resetHiddenAfterDbl"])
        self.assertGreaterEqual(wi["sweetBefore"], 1, "Unzoomed sweet zone must contain >= 1 model")
        self.assertEqual(wi["sweetBefore"], wi["sweetAfterFocus"], "Sweet zone count must NOT change on focus zoom")
        self.assertEqual(wi["sweetBefore"], wi["sweetAfterPan"], "Sweet zone count must NOT change on drag-pan")
        self.assertEqual(wi["sweetBefore"], wi["sweetAfterReset"], "Sweet zone count must NOT change after reset")
        self.assertIsNotNone(wi["szBefore"])
        self.assertIsNotNone(wi["szAfterFocus"])
        self.assertIsNotNone(wi["szAfterPan"])
        self.assertEqual(wi["szBefore"]["count"], wi["sweetBefore"])
        self.assertEqual(wi["szBefore"]["maxP"], wi["szAfterFocus"]["maxP"], "Sweet zone maxP must stay fixed on zoom")
        self.assertEqual(wi["szBefore"]["maxP"], wi["szAfterPan"]["maxP"], "Sweet zone maxP must stay fixed on pan")
        self.assertEqual(wi["szBefore"]["minY"], wi["szAfterFocus"]["minY"], "Sweet zone minY must stay fixed on zoom")
        self.assertEqual(wi["szBefore"]["minY"], wi["szAfterPan"]["minY"], "Sweet zone minY must stay fixed on pan")
        self.assertIsNotNone(wi["zBox"], "Box-drag zoom across sweet zone must activate zoomBox")
        self.assertEqual(wi["sweetBefore"], wi["sweetAfterBox"], "Sweet zone count must NOT change on box-drag zoom")
        self.assertIsNotNone(wi["szAfterBox"])
        self.assertEqual(wi["szBefore"]["maxP"], wi["szAfterBox"]["maxP"], "Sweet zone maxP must stay fixed on box-drag zoom")
        self.assertEqual(wi["szBefore"]["minY"], wi["szAfterBox"]["minY"], "Sweet zone minY must stay fixed on box-drag zoom")
        self.assertGreaterEqual(wi["ttHintContrast"], 4.5, f".tt-hint light contrast failed: {wi['ttHintContrast']}")
        self.assertGreaterEqual(wi["greenSoftContrast"], 4.5, f"--green-ink on --card-soft light failed: {wi['greenSoftContrast']}")
        self.assertGreaterEqual(wi["amberSoftContrast"], 4.5, f"--amber-ink on --card-soft light failed: {wi['amberSoftContrast']}")
        self.assertGreaterEqual(wi["technodomLineContrast"], 4.5, f"--technodom light line contrast failed: {wi['technodomLineContrast']}")
        self.assertGreaterEqual(wi["shopkzBtnContrast"], 4.5, f".btn-primary.store-shopkz light contrast failed: {wi['shopkzBtnContrast']}")

        for vp_key, wm in w4["mobile"].items():
            hm = wm["hub"]
            mm4 = wm["mon"]
            self.assertLessEqual(hm["sw"], hm["iw"] + 1, f"Hub overflow at {vp_key}: {hm}")
            self.assertGreaterEqual(hm["dealCards"], 12, f"Hub deals missing at {vp_key}")
            self.assertGreaterEqual(hm["minDrTrack"], 100, f"Hub .dr-track too narrow at {vp_key}: {hm['minDrTrack']}")
            self.assertLessEqual(hm["heroH"], 440, f"Mobile hub hero too tall at {vp_key}: {hm['heroH']}")
            self.assertFalse(hm["coreTruncated"], f".hs-core .l truncated at {vp_key}")
            self.assertFalse(hm["dealsCntTruncated"], f".hub-deals-section .hub-section-cnt truncated at {vp_key}: {hm['dealsCntText']!r}")
            self.assertRegex(hm["dealsCntText"], r"до\s*−\d+%", f"Deal discount hidden at {vp_key}: {hm['dealsCntText']!r}")
            self.assertFalse(hm["badgeOverflow"], f".hero-badge clipped at {vp_key}")
            self.assertFalse(hm["storesOverflow"], f".hero-stats-stores clipped at {vp_key}")
            self.assertIn("IBM Plex Sans", hm["hubSearchFont"], f"Hub search font mismatch at {vp_key}: {hm['hubSearchFont']}")
            self.assertLessEqual(hm["hubSearchSize"], 14.5, f"Hub search font too large at {vp_key}: {hm['hubSearchSize']}")
            self.assertFalse(hm["bodyMapMode"], f"Hub must clear body.mobile-map-mode at {vp_key}")
            self.assertFalse(hm["htmlMapMode"], f"Hub must clear html.mobile-map-mode at {vp_key}")
            self.assertLessEqual(mm4["sw"], mm4["iw"] + 1, f"Monitors overflow at {vp_key}: {mm4}")
            self.assertLessEqual(mm4["docSH"], mm4["winH"] + 2, f"Mobile map mode must not vertically scroll at {vp_key}: {mm4}")
            min_canvas_h = 520 if vp_key == "390x844" else 460
            self.assertGreaterEqual(mm4["canvasH"], min_canvas_h, f"Mobile map canvas too short at {vp_key}: {mm4['canvasH']}")
            self.assertGreaterEqual(mm4["canvasH"] / mm4["winH"], 0.90, f"Portrait mobile canvasH/winH < 0.90 at {vp_key}: {mm4['canvasH']}/{mm4['winH']}")
            self.assertTrue(mm4["mapModeActive"], f"mobile-map-mode missing in chart view at {vp_key}")
            self.assertFalse(mm4["hasBtnFont"], f"#btnFont must be removed at {vp_key}")
            self.assertFalse(mm4["hasSbtnFont"], f"#sbtnFont must be removed at {vp_key}")
            self.assertTrue(mm4["hasSbtnTheme"], f"#sbtnTheme missing at {vp_key}")
            self.assertEqual(mm4["fontAttr"], "plex", f"dataset.font must be locked to plex at {vp_key}")
            self.assertIn("IBM Plex Sans", mm4["bodyFont"], f"Body font must remain IBM Plex Sans at {vp_key}: {mm4['bodyFont']}")
            self.assertIn("IBM Plex Sans", mm4["mSearchFont"], f"Category search font mismatch at {vp_key}: {mm4['mSearchFont']}")
            self.assertLessEqual(mm4["mSearchSize"], 14.5, f"Category search font too large at {vp_key}: {mm4['mSearchSize']}")
            self.assertEqual(mm4["tabsPos"], "fixed", f"Bottom tab bar must be fixed at {vp_key}")
            self.assertEqual(mm4["tabsCount"], 3, f"Bottom tab bar must have 3 tabs at {vp_key}")
            self.assertEqual(mm4["tabsRows"], 1, f"Bottom tab bar must be 1 row at {vp_key}")
            self.assertEqual(mm4["defaultMobileView"], "chart", f"Default mobile tab must be chart at {vp_key}")
            self.assertFalse(mm4["btnClipped"], f"Bottom tab label clipped at {vp_key}")
            self.assertGreaterEqual(mm4["scrollPadBottom"], 64, f"Missing scroll-padding-bottom at {vp_key}: {mm4['scrollPadBottom']}")
            self.assertTrue(mm4["cmsShown"], f"#chartMobileSelection did not appear on tap at {vp_key}")
            self.assertTrue(mm4["cmsAboveTabs"], f"#chartMobileSelection must float cleanly above bottom tabs at {vp_key}")
            self.assertTrue(mm4["ttHidden"], f"Floating .tooltip must stay hidden on mobile at {vp_key}")

        wl = w4["landscape"]
        self.assertTrue(wl["mapModeActive"], f"Landscape 852x393 must stay in mobile-map-mode: {wl}")
        self.assertTrue(wl["hasLandscapeRail"], f"Landscape 852x393 must set has-landscape-rail: {wl}")
        self.assertLessEqual(wl["docSW"], wl["winW"] + 1, f"Landscape 852x393 horizontal overflow: {wl}")
        self.assertLessEqual(wl["docSH"], wl["winH"] + 2, f"Landscape 852x393 vertical overflow: {wl}")
        self.assertGreaterEqual(wl["canvasH"], wl["winH"] - 2, f"Landscape canvasH too short: {wl}")
        self.assertGreaterEqual(
            (wl["canvasW"] * wl["canvasH"]) / (wl["winW"] * wl["winH"]),
            0.90,
            f"Landscape canvas area ratio < 0.90: {wl}",
        )
        self.assertIsNotNone(wl["tabsRect"], f"Landscape left tab rail missing: {wl}")
        self.assertLessEqual(wl["tabsRect"]["x"], 1, f"Landscape rail not docked left: {wl['tabsRect']}")
        self.assertTrue(48 <= wl["tabsRect"]["w"] <= 62, f"Landscape rail width unexpected: {wl['tabsRect']}")
        self.assertGreaterEqual(wl["tabsRect"]["h"], wl["winH"] - 2, f"Landscape rail height incomplete: {wl['tabsRect']}")
        self.assertFalse(wl["hasBtnFont"], "Landscape #btnFont must be removed")
        self.assertFalse(wl["hasSbtnFont"], "Landscape #sbtnFont must be removed")
        self.assertTrue(wl["hasSbtnTheme"], "Landscape #sbtnTheme missing")
        self.assertEqual(wl["fontAttr"], "plex")
        self.assertIn("IBM Plex Sans", wl["bodyFont"])

        wt = w4["tablet"]
        self.assertFalse(wt["mapModeBody"], f"768x1024 /monitors must stay out of body.mobile-map-mode: {wt}")
        self.assertFalse(wt["mapModeHtml"], f"768x1024 /monitors must stay out of html.mobile-map-mode: {wt}")
        self.assertFalse(wt["hasLandscapeRail"], f"768x1024 /monitors must not set has-landscape-rail: {wt}")
        self.assertFalse(wt["hasBtnFont"])
        self.assertFalse(wt["hasSbtnFont"])
        self.assertEqual(wt["fontAttr"], "plex")
        self.assertIn("IBM Plex Sans", wt["bodyFont"])

        # --- Responsive sweep ---
        for route_path, pr in res["responsive"].items():
            for vp in ("390x844", "768x1024", "1440x900"):
                m = pr[vp]
                self.assertLessEqual(m["sw"], m["iw"] + 1, f"{route_path} overflows at {vp}: {m}")
                self.assertFalse(m["hasBtnFont"], f"{route_path} #btnFont must be removed at {vp}")
                self.assertEqual(m["fontAttr"], "plex", f"{route_path} dataset.font != plex at {vp}")
                self.assertIn("IBM Plex Sans", m["bodyFont"], f"{route_path} bodyFont mismatch at {vp}: {m['bodyFont']}")
                if vp in ("768x1024", "1440x900"):
                    self.assertFalse(m["mapMode"], f"{route_path} must stay out of mobile-map-mode at {vp}")
                    self.assertFalse(m["hasLandscapeRail"], f"{route_path} must not set has-landscape-rail at {vp}")
            dk = pr["390x844_dark"]
            self.assertEqual(dk["theme"], "dark", f"{route_path} dark theme toggle failed")
            self.assertLessEqual(dk["sw"], dk["iw"] + 1, f"{route_path} overflows in dark 390x844: {dk}")
            self.assertFalse(pr["1440x900"]["navOverflow"], f"{route_path} desktop nav overflowed at 1440x900")


if __name__ == "__main__":
    unittest.main()

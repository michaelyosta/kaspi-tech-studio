import asyncio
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
EXPECTED_SLUGS = [
    "monitors", "cpus", "gpus", "motherboards", "ram", "ssds", "hdds", "psu", "coolers", "cases",
    "mice", "keyboards", "headphones", "controllers", "smartphones", "tablets", "meat_grinders",
]
EXPECTED_ASSETS = [
    "theme.css",
    "app.css",
    "icons.js",
    "utils.js",
    "app.js",
    "hub.js",
    "category.js",
    "monitors-db.js",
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

        # All 8 SPA assets present
        for name in EXPECTED_ASSETS:
            self.assertTrue((STUDIO_DIR / "assets" / name).is_file(), f"Missing studio/assets/{name}")

        # Lazy JSON datasets present and global_monitors.json within budget
        self.assertTrue((STUDIO_DIR / "data" / "manifest.json").is_file())
        self.assertTrue((STUDIO_DIR / "data" / "methodology.json").is_file())
        gm = STUDIO_DIR / "data" / "global_monitors.json"
        self.assertTrue(gm.is_file())
        self.assertLess(gm.stat().st_size, 3_500_000, "global_monitors.json exceeds 3.5MB budget")
        for slug in EXPECTED_SLUGS:
            self.assertTrue(
                (STUDIO_DIR / "data" / "categories" / f"{slug}.json").is_file(),
                f"Missing studio/data/categories/{slug}.json",
            )

        # Retired legacy repo files remain deleted
        for legacy in (Path("build_dashboard.py"), Path("kaspi_monitors_dashboard.html"), Path("studio.zip")):
            self.assertFalse(legacy.exists(), f"Retired legacy file should be deleted: {legacy}")

        # _redirects: NO /index.html -> / loop rule; all 18 legacy slug rules present
        redirects = (STUDIO_DIR / "_redirects").read_text(encoding="utf-8")
        redirect_lines = [ln.strip() for ln in redirects.splitlines() if ln.strip()]
        self.assertFalse(
            any(re.match(r"^/index\.html\s+/\s+301$", ln) for ln in redirect_lines),
            f"Forbidden /index.html / 301 loop rule found in _redirects:\n{redirects}",
        )
        for slug in (*EXPECTED_SLUGS, "global_monitors"):
            self.assertIn(f"/{slug}.html /{slug} 301", redirect_lines)

        # _headers security & cache headers
        headers = (STUDIO_DIR / "_headers").read_text(encoding="utf-8")
        for required in (
            "X-Content-Type-Options: nosniff",
            "Content-Security-Policy:",
            "X-Frame-Options: DENY",
            "max-age=0, must-revalidate",
        ):
            self.assertIn(required, headers, f"Missing {required!r} in studio/_headers")

        # robots.txt present
        robots = (STUDIO_DIR / "robots.txt").read_text(encoding="utf-8")
        self.assertIn("User-agent:", robots)

    def test_studio_files_are_world_readable(self):
        unreadable = []
        for entry in sorted(STUDIO_DIR.rglob("*")):
            if not entry.is_file():
                continue
            mode = entry.stat().st_mode
            if (mode & 0o444) != 0o444:
                unreadable.append(f"{entry.as_posix()} ({oct(mode & 0o777)})")
        self.assertEqual(unreadable, [], f"Non-world-readable files in studio/: {unreadable}")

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
        import global_monitors

        manifest = json.loads((STUDIO_DIR / "data" / "manifest.json").read_text(encoding="utf-8"))
        cats = manifest["categories"]
        self.assertEqual(manifest["category_count"], 17)
        self.assertEqual(len(cats), 17)
        self.assertEqual({c["slug"] for c in cats}, set(EXPECTED_SLUGS))

        totals = manifest["totals"]
        self.assertEqual(totals["analyzed"], sum(int(c["total_models"]) for c in cats))
        self.assertEqual(totals["clean"], sum(int(c["clean_count"]) for c in cats))
        self.assertEqual(totals["pareto"], sum(int(c["pareto_count"]) for c in cats))
        self.assertEqual(totals["errors"], sum(int(c["errors"]) for c in cats))
        self.assertEqual(totals["inferred"], sum(int(c["inferred"]) for c in cats))
        self.assertEqual(totals["duplicates"], sum(int(c["duplicates"]) for c in cats))

        # Methodology 18x8 alignment across Python source, exported methodology.json, and score_labels
        expected_all = set(EXPECTED_SLUGS) | {"global_monitors"}
        self.assertEqual(set(INDEX_METHODOLOGY.keys()), expected_all)
        meth_json = json.loads((STUDIO_DIR / "data" / "methodology.json").read_text(encoding="utf-8"))
        self.assertEqual(set(meth_json.keys()), expected_all)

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

        self.assertEqual(len(global_monitors.SCORE_LABELS), 8)
        gm_json = json.loads((STUDIO_DIR / "data" / "global_monitors.json").read_text(encoding="utf-8"))
        self.assertEqual(len(gm_json["score_labels"]), 8)
        self.assertEqual(len(gm_json["methodology"]["criteria"]), 8)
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
        gm_js = (WEB_DIR / "assets" / "monitors-db.js").read_text(encoding="utf-8")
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
        self.assertIn("cmdPaletteModal", gm_js)
        self.assertIn('id="methodologyModal"', shell_html)

    def test_serve_py_redirects_404s_and_spa_fallback(self):
        with start_studio_server(STUDIO_DIR) as base_url:
            for path, expected_loc in (
                ("/gpus.html", "/gpus"),
                ("/meat_grinders.html?x=1", "/meat_grinders?x=1"),
                ("/index.html", "/"),
            ):
                with self.subTest(redirect=path):
                    status, hdrs, _ = _raw_http_get(base_url, path)
                    self.assertEqual(status, 301, f"{path} returned {status}")
                    self.assertEqual(hdrs.get("location"), expected_loc)

            for path in (
                "/assets/missing.js",
                "/data/missing.json",
                "/_redirects",
                "/../README.md",
            ):
                with self.subTest(not_found=path):
                    status, _, _ = _raw_http_get(base_url, path)
                    self.assertEqual(status, 404, f"{path} returned {status}")

            status, hdrs, body = _raw_http_get(base_url, "/gpus")
            self.assertEqual(status, 200)
            self.assertIn("text/html", hdrs.get("content-type", ""))
            self.assertIn(b'id="appRoot"', body)

    @unittest.skipUnless(
        shutil.which("chromium") and aiohttp is not None,
        "headless chromium or aiohttp not available",
    )
    def test_live_spa_e2e_and_responsive_cdp(self):
        """Single loopback server + single Chromium session testing SPA navigation, JS invariants, XSS/CSV, and responsive viewports."""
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

                            async def set_theme(theme: str):
                                await ev(f"""(() => {{
                                    const b = document.getElementById('btnTheme');
                                    if (document.documentElement.dataset.theme !== {theme!r} && b) b.click();
                                }})()""")
                                await asyncio.sleep(0.08)

                            await send("Page.enable")
                            await send("Runtime.enable")
                            await send("Network.enable")

                            # --- 1. Desktop Hub load + utils.js direct unit checks ---
                            await set_vp(1440, 900, dpr=1, mobile=False)
                            await load_url("/", "document.querySelectorAll('.cat-card').length === 17")

                            results["utils"] = await ev("""(async () => {
                                const u = await import('/assets/utils.js');
                                return {
                                    csvEq: u.csvCell('=SUM(A1:A2)'),
                                    csvLeadSpace: u.csvCell(' =SUM(A1:A2)'),
                                    csvLeadNl: u.csvCell('\\n=SUM(A1:A2)'),
                                    csvPlus: u.csvCell('+ игровой набор'),
                                    csvQuote: u.csvCell('24" FHD'),
                                    safeBad: u.safeUrl('javascript:alert(1)'),
                                    safeGood: u.safeUrl('https://kaspi.kz/p/1'),
                                    escVal: u.esc('<script>"\\\'&'),
                                };
                            })()""")

                            # --- 2. Hub UI: 17 cards, title, group filter pills, search + empty reset ---
                            results["hub"] = await ev("""(() => {
                                const initCards = document.querySelectorAll('.cat-card').length;
                                const title = document.title;
                                document.querySelector('.hub-group-pill[data-group="peripherals"]').click();
                                const periphCards = document.querySelectorAll('.cat-card').length;
                                document.querySelector('.hub-group-pill[data-group="ALL"]').click();
                                const allRestored = document.querySelectorAll('.cat-card').length;
                                const s = document.getElementById('hubSearch');
                                s.value = 'zzzz_no_such_category';
                                s.dispatchEvent(new Event('input', { bubbles: true }));
                                const emptyShown = Boolean(document.querySelector('.hub-empty'));
                                document.getElementById('hubResetBtn').click();
                                const afterReset = document.querySelectorAll('.cat-card').length;
                                return { initCards, title, periphCards, allRestored, emptyShown, afterReset };
                            })()""")

                            # --- 3. Client-side SPA nav: Hub card click -> /gpus, Ctrl+K ("мяс" -> Enter) -> /meat_grinders ---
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

                            # --- 4. /meat_grinders functional checks ---
                            results["meat_grinders"] = await ev("""(() => {
                                const dbg = window.__STUDIO_DEBUG__;
                                const st = dbg.getState();
                                st.preset = 'metal'; dbg.applyFiltersAndRender();
                                const metalCnt = dbg.getFiltered().length;
                                const allMetal = dbg.getFiltered().every(x => x.b2 === true);
                                st.preset = 'heavy'; dbg.applyFiltersAndRender();
                                const heavyCnt = dbg.getFiltered().length;
                                const allHeavy = dbg.getFiltered().every(x => x.m1 >= 2.5 && x.b1 === true);
                                st.preset = 'balanced'; dbg.applyFiltersAndRender();
                                document.getElementById('btnMethodology').click();
                                const methOpen = document.getElementById('methodologyModal').classList.contains('open');
                                const methRows = document.querySelectorAll('#methBody .meth-row').length;
                                const methWtSum = [...document.querySelectorAll('#methBody [data-meth-wt]')].reduce((a, el) => a + Number(el.dataset.methWt), 0);
                                document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
                                const methClosed = !document.getElementById('methodologyModal').classList.contains('open');
                                const analogHits = dbg.getRawData().filter(r => String(r.u || '').toLowerCase().includes('/product/analog/')).length;
                                const tBefore = document.documentElement.dataset.theme;
                                document.getElementById('btnTheme').click();
                                const tAfter = document.documentElement.dataset.theme;
                                document.getElementById('btnTheme').click();
                                return { metalCnt, allMetal, heavyCnt, allHeavy, methOpen, methRows, methWtSum, methClosed, analogHits, themeFlipped: tBefore !== tAfter };
                            })()""")

                            # --- 5. /ram AM5 gaming + Favorites regression test ---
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
                                // Now favorite a DDR4 kit and enable onlyFav -> DDR4 MUST NOT bypass AM5 constraint
                                if (ddr4) st.favorites.add(ddr4.id);
                                st.onlyFav = true;
                                dbg.applyFiltersAndRender();
                                const ddr4Leaked = ddr4 ? dbg.getFiltered().some(x => x.id === ddr4.id) : false;
                                const favFilteredAllDdr5 = dbg.getFiltered().every(x => x.f1 === 'DDR5');
                                // Cleanup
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

                            # --- 6. /gpus: ai + DNS-Shop.kz Inspector alts, trustWeight=15 -> 9 rows, Pareto dots on non-idx Y-axis ---
                            await spa_nav("/gpus", "window.__STUDIO_DEBUG__?.slug === 'gpus' && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                            results["gpus"] = await ev("""(async () => {
                                const dbg = window.__STUDIO_DEBUG__;
                                const st = dbg.getState();
                                const raw = dbg.getRawData();
                                st.preset = 'ai';
                                st.store = 'DNS-Shop.kz';
                                dbg.applyFiltersAndRender();
                                const mid = dbg.getFiltered()[Math.floor(dbg.getFiltered().length / 2)];
                                dbg.openInspector(mid.id);
                                const ids = [...document.querySelectorAll('#insBody .alt-item[data-open]')].map(e => e.dataset.open);
                                const alts = ids.map(id => raw.find(x => x.id === id)).filter(Boolean);
                                st.trustWeight = 15;
                                dbg.recomputeScores();
                                document.getElementById('insMethBtn').click();
                                const methOpen = document.getElementById('methodologyModal').classList.contains('open');
                                const methRows = document.querySelectorAll('#methBody .meth-row').length;
                                const methWtSum = [...document.querySelectorAll('#methBody [data-meth-wt]')].reduce((a, el) => a + Number(el.dataset.methWt), 0);
                                document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
                                const methClosed = !document.getElementById('methodologyModal').classList.contains('open');
                                // Switch to non-idx Y-axis (m2) and verify Pareto dots painted on canvas
                                dbg.closeAllOverlays();
                                st.trustWeight = 0;
                                st.preset = 'balanced';
                                st.store = 'ALL';
                                st.yAxis = 'm2';
                                const selY = document.getElementById('fYAxis');
                                if (selY) selY.value = 'm2';
                                dbg.applyFiltersAndRender();
                                await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                                const cv = document.getElementById('paretoCanvas');
                                const ctx = cv.getContext('2d');
                                const img = ctx.getImageData(0, 0, cv.width, cv.height).data;
                                let paretoPixels = 0;
                                for (let i = 0; i < img.length; i += 4) {
                                    const r = img[i], g = img[i + 1], b = img[i + 2], a = img[i + 3];
                                    if (a > 120 && ((r > 180 && g < 100 && b < 100) || (r > 160 && g > 70 && g < 130 && b < 50))) {
                                        paretoPixels++;
                                    }
                                }
                                const tblTxt = document.getElementById('tableCount').textContent || '';
                                return {
                                    altCount: alts.length,
                                    allDns: alts.every(x => (x.st || 'Kaspi.kz') === 'DNS-Shop.kz'),
                                    allNv12: alts.every(x => x.b2 === true && x.m2 >= 12),
                                    methOpen, methRows, methWtSum, methClosed,
                                    yAxis: st.yAxis, paretoPixels, tblTxt,
                                };
                            })()""")

                            # --- 7. /cpus & /monitors multi-store checks ---
                            for slug in ("cpus", "monitors"):
                                await spa_nav(f"/{slug}", f"window.__STUDIO_DEBUG__?.slug === {slug!r} && window.__STUDIO_DEBUG__.getFiltered().length > 0")
                                results[slug] = await ev("""(() => {
                                    const dbg = window.__STUDIO_DEBUG__;
                                    const st = dbg.getState();
                                    const raw = dbg.getRawData();
                                    const hasMulti = dbg.hasMultiStores();
                                    st.store = 'DNS-Shop.kz';
                                    dbg.applyFiltersAndRender();
                                    const dnsCnt = dbg.getFiltered().length;
                                    const allDnsFiltered = dbg.getFiltered().every(x => x.st === 'DNS-Shop.kz');
                                    const mid = dbg.getFiltered()[Math.floor(dbg.getFiltered().length / 2)];
                                    dbg.openInspector(mid.id);
                                    const ids = [...document.querySelectorAll('#insBody .alt-item[data-open]')].map(e => e.dataset.open);
                                    const alts = ids.map(id => raw.find(x => x.id === id)).filter(Boolean);
                                    document.getElementById('insMethBtn').click();
                                    const methHasDns = (document.getElementById('methBody').textContent || '').includes('DNS-Shop.kz');
                                    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
                                    dbg.closeAllOverlays();
                                    return {
                                        hasMulti, dnsCnt, allDnsFiltered,
                                        altCount: alts.length,
                                        allDnsAlts: alts.every(x => x.st === 'DNS-Shop.kz'),
                                        methHasDns,
                                    };
                                })()""")

                            # --- 8. /global_monitors functional checks + Escape guard + Compare tray opacity ---
                            await spa_nav("/global_monitors", "window.__GM_DEBUG__ && window.__GM_DEBUG__.getFiltered().length > 0")
                            results["global_monitors"] = await ev("""(async () => {
                                const dbg = window.__GM_DEBUG__;
                                const st = dbg.getState();
                                st.vizTab = 'heatmap';
                                dbg.renderHeatmap();
                                const cols = ['FHD 1080p', 'QHD 1440p', 'Ultrawide', '4K UHD', '5K / 6K+'];
                                const colCounts = {};
                                cols.forEach(c => {
                                    colCounts[c] = dbg.getComputed().filter(d => dbg.heatmapResBucket(d) === c).length;
                                });
                                const hmCells = document.querySelectorAll('#pane_heatmap .hm-cell').length;

                                st.gpuKey = '4060';
                                document.getElementById('btnApplyGpu').click();
                                const rtx4060 = dbg.getFiltered().length;

                                document.getElementById('btnResetAll').click();
                                const gpuAfterReset = st.gpuKey;

                                st.minUsd = 300;
                                st.maxUsd = 600;
                                document.querySelector('[data-src="kaspi_all"]').click();
                                const kaspiCount = dbg.getFiltered().length;
                                const minUsdAfter = st.minUsd;

                                // Methodology modal from header
                                document.getElementById('btnMethodology').click();
                                const methOpen = document.getElementById('methodologyModal').classList.contains('open');
                                const methRows = document.querySelectorAll('#methBody .meth-row').length;
                                const methWtSum = [...document.querySelectorAll('#methBody [data-meth-wt]')].reduce((a, el) => a + Number(el.dataset.methWt), 0);
                                document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
                                const methClosedOnEsc = !document.getElementById('methodologyModal').classList.contains('open');

                                // Inspector + #insMethBtn
                                dbg.openInspector(dbg.getFiltered()[0].id);
                                document.getElementById('insMethBtn').click();
                                const methOpenFromIns = document.getElementById('methodologyModal').classList.contains('open');
                                document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));

                                // Escape inside #cmdPaletteModal must NOT close Inspector underneath
                                dbg.openInspector(dbg.getFiltered()[0].id);
                                document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true }));
                                const cmdOpenedOverIns = document.getElementById('cmdPaletteModal').classList.contains('open');
                                document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
                                const cmdClosedOverIns = !document.getElementById('cmdPaletteModal').classList.contains('open');
                                const insKeptOpen = document.getElementById('inspectorDrawer').classList.contains('open');

                                // Escape inside #cmdPaletteModal must NOT close Methodology underneath
                                document.getElementById('insMethBtn').click();
                                const methOpenPreCmd = document.getElementById('methodologyModal').classList.contains('open');
                                document.getElementById('cmdPaletteModal').classList.add('open');
                                document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
                                const cmdClosedOverMeth = !document.getElementById('cmdPaletteModal').classList.contains('open');
                                const methKeptOpen = document.getElementById('methodologyModal').classList.contains('open');
                                dbg.closeAllOverlays();

                                // Compare tray hidden (opacity === '0') when modal open (wait for CSS opacity transition)
                                const b0 = document.querySelectorAll('#tblBody [data-cmp]')[0];
                                if (b0) b0.click();
                                const b1 = document.querySelectorAll('#tblBody [data-cmp]')[1];
                                if (b1) b1.click();
                                await new Promise(r => setTimeout(r, 260));
                                const tray = document.getElementById('compareTray');
                                const trayVisible = tray.classList.contains('visible');
                                const trayOpNoModal = getComputedStyle(tray).opacity;
                                document.getElementById('btnMethodology').click();
                                await new Promise(r => setTimeout(r, 260));
                                const trayOpWithModal = getComputedStyle(tray).opacity;
                                dbg.closeAllOverlays();
                                document.getElementById('btnClearCompare').click();

                                return {
                                    hmCells, colCounts, rtx4060, gpuAfterReset, kaspiCount, minUsdAfter,
                                    methOpen, methRows, methWtSum, methClosedOnEsc, methOpenFromIns,
                                    cmdOpenedOverIns, cmdClosedOverIns, insKeptOpen,
                                    methOpenPreCmd, cmdClosedOverMeth, methKeptOpen,
                                    trayVisible, trayOpNoModal, trayOpWithModal,
                                    xssUrl: dbg.safeUrl('javascript:alert(1)'),
                                    csvF: dbg.csvCell('=SUM(A1:A2)'),
                                    csvLeadSpace: dbg.csvCell(' =SUM(A1:A2)'),
                                    csvLeadNl: dbg.csvCell('\\n=SUM(A1:A2)'),
                                };
                            })()""")

                            # --- 9. TRUE CDP Responsive sweep: 390x844 (light/dark), 768x1024, 1440x900 ---
                            pages = [
                                ("/", "document.querySelectorAll('.cat-card').length === 17"),
                                ("/gpus", "window.__STUDIO_DEBUG__?.slug === 'gpus' && document.querySelectorAll('#tableBody tr').length > 0"),
                                ("/meat_grinders", "window.__STUDIO_DEBUG__?.slug === 'meat_grinders' && document.querySelectorAll('#tableBody tr').length > 0"),
                                ("/global_monitors", "window.__GM_DEBUG__ && document.querySelectorAll('#tblBody tr').length > 0"),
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
                                    m = await ev("""(() => {
                                        const iw = window.innerWidth;
                                        const sw = document.documentElement.scrollWidth;
                                        const tbody = document.getElementById('tblBody') || document.getElementById('tableBody');
                                        const tbl = tbody ? tbody.closest('table') : document.querySelector('table');
                                        const thead = tbl ? tbl.querySelector('thead') : null;
                                        const firstRow = tbody ? tbody.querySelector('tr') : null;
                                        const rr = firstRow ? firstRow.getBoundingClientRect() : null;
                                        const specTd = tbody ? tbody.querySelector('td.c-spec') : null;
                                        const specCs = specTd ? getComputedStyle(specTd) : null;
                                        const navInner = document.querySelector('.studio-nav-inner');
                                        const navGroups = document.querySelector('.nav-groups');
                                        const navOverflow = Boolean(
                                            (navInner && navInner.scrollWidth > navInner.clientWidth + 1) ||
                                            (navGroups && navGroups.scrollWidth > navGroups.clientWidth + 1)
                                        );
                                        return {
                                            iw, sw,
                                            theadDisplay: thead ? getComputedStyle(thead).display : null,
                                            firstRowRight: rr ? Math.round(rr.right) : null,
                                            specPaddingLeft: specCs ? parseFloat(specCs.paddingLeft) : null,
                                            specBorderTopWidth: specCs ? parseFloat(specCs.borderTopWidth) : null,
                                            navOverflow,
                                        };
                                    })()""")
                                    page_res[vp_key] = m

                                    if vp_key == "390x844":
                                        await set_theme("dark")
                                        page_res["390x844_dark"] = await ev(
                                            "({iw: window.innerWidth, sw: document.documentElement.scrollWidth, theme: document.documentElement.dataset.theme})"
                                        )
                                        await set_theme("light")

                                        if route_path == "/":
                                            page_res["hub_stats"] = await ev("""(() => {
                                                const cards = [...document.querySelectorAll('.hero-stats .hs')];
                                                const lastW = cards.length ? Math.round(cards[cards.length - 1].getBoundingClientRect().width) : 0;
                                                return { count: cards.length, lastW };
                                            })()""")
                                        else:
                                            page_res["filter_toggle"] = await ev("""(() => {
                                                const btn = document.getElementById('btnToggleFilters');
                                                const sec = document.getElementById('extraFilterRow') || document.getElementById('filtersSecondary');
                                                const before = getComputedStyle(sec).display;
                                                btn.click();
                                                const opened = getComputedStyle(sec).display;
                                                const swOpen = document.documentElement.scrollWidth;
                                                btn.click();
                                                const closed = getComputedStyle(sec).display;
                                                return { before, opened, closed, swOpen };
                                            })()""")
                                            page_res["meth"] = await ev("""(() => {
                                                document.getElementById('btnMethodology').click();
                                                const modal = document.querySelector('#methodologyModal .modal');
                                                const r = modal.getBoundingClientRect();
                                                const open = document.getElementById('methodologyModal').classList.contains('open');
                                                document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
                                                return { open, left: Math.round(r.left), right: Math.round(r.right), w: Math.round(r.width) };
                                            })()""")
                                            if route_path == "/global_monitors":
                                                tabs = {}
                                                for tab in ("scatter", "heatmap", "ladder", "scale"):
                                                    await ev(f'document.querySelector(\'#vizTabs [data-viz="{tab}"]\').click()')
                                                    await asyncio.sleep(0.08)
                                                    tabs[tab] = await ev("({iw: window.innerWidth, sw: document.documentElement.scrollWidth})")
                                                page_res["viz_tabs"] = tabs
                                                await ev('document.querySelector(\'#vizTabs [data-viz="scatter"]\').click()')
                                                page_res["hdr_icon_w"] = await ev(
                                                    "Math.round(document.getElementById('hdrIcon').getBoundingClientRect().width)"
                                                )
                                            page_res["drawer"] = await ev("""(() => {
                                                const row = document.querySelector('#tblBody tr') || document.querySelector('#tableBody tr');
                                                const rowId = row ? row.dataset.id : null;
                                                const rowCls = row ? row.className : null;
                                                const rowCnt = document.querySelectorAll('#tblBody tr, #tableBody tr').length;
                                                const urlNow = location.pathname;
                                                if (row) row.click();
                                                const dr = document.getElementById('inspectorDrawer');
                                                const r = dr.getBoundingClientRect();
                                                const closeBtn = document.getElementById('btnCloseDrawer').getBoundingClientRect();
                                                const bdBad = [...document.querySelectorAll('.bd-row')].some(el => {
                                                    const lbl = el.children[0].getBoundingClientRect();
                                                    const trk = el.querySelector('.bd-track');
                                                    return trk ? lbl.bottom > trk.getBoundingClientRect().top + 1 : false;
                                                });
                                                const activeId = (window.__STUDIO_DEBUG__ || window.__GM_DEBUG__)?.getState?.()?.activeId ?? null;
                                                const isOpen = dr.classList.contains('open');
                                                document.getElementById('btnCloseDrawer').click();
                                                return {
                                                    open: isOpen,
                                                    rowId, rowCls, rowCnt, urlNow, activeId,
                                                    w: Math.round(r.width),
                                                    closeW: Math.round(closeBtn.width),
                                                    closeH: Math.round(closeBtn.height),
                                                    bdBad,
                                                };
                                            })()""")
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

        # --- utils.js ---
        u = res["utils"]
        self.assertEqual(u["csvEq"], '"\'=SUM(A1:A2)"')
        self.assertTrue(u["csvLeadSpace"].startswith('"\''), f"Leading-space formula not neutralized: {u['csvLeadSpace']!r}")
        self.assertTrue(u["csvLeadNl"].startswith('"\''), f"Leading-newline formula not neutralized: {u['csvLeadNl']!r}")
        self.assertEqual(u["csvPlus"], '"\'+ игровой набор"')
        self.assertEqual(u["csvQuote"], '"24"" FHD"')
        self.assertEqual(u["safeBad"], "#")
        self.assertEqual(u["safeGood"], "https://kaspi.kz/p/1")
        self.assertEqual(u["escVal"], "&lt;script&gt;&quot;&#39;&amp;")

        # --- Hub ---
        hub = res["hub"]
        self.assertEqual(hub["initCards"], 17)
        self.assertIn("(17 категорий)", hub["title"])
        self.assertEqual(hub["periphCards"], 4)
        self.assertEqual(hub["allRestored"], 17)
        self.assertTrue(hub["emptyShown"])
        self.assertEqual(hub["afterReset"], 17)

        # --- Client-side SPA nav ---
        nav = res["spa_nav"]
        self.assertEqual(nav["marker_after_card"], 42, "Hub card click triggered full page reload")
        self.assertEqual(nav["marker_after_cmd"], 42, "Ctrl+K navigation triggered full page reload")
        self.assertTrue(nav["cmd_closed_after_enter"])

        # --- Meat Grinders ---
        mg = res["meat_grinders"]
        self.assertGreater(mg["metalCnt"], 40)
        self.assertTrue(mg["allMetal"])
        self.assertGreater(mg["heavyCnt"], 40)
        self.assertTrue(mg["allHeavy"])
        self.assertTrue(mg["methOpen"])
        self.assertEqual(mg["methRows"], 8)
        self.assertGreaterEqual(mg["methWtSum"], 98)
        self.assertLessEqual(mg["methWtSum"], 102)
        self.assertTrue(mg["methClosed"])
        self.assertEqual(mg["analogHits"], 0)
        self.assertTrue(mg["themeFlipped"])

        # --- RAM AM5 + Favorites ---
        ram = res["ram"]
        self.assertTrue(ram["hasDdr4Sample"])
        self.assertTrue(ram["filteredAllDdr5"])
        self.assertGreater(ram["altCount"], 0)
        self.assertTrue(ram["allDdr5Alts"])
        self.assertFalse(ram["ddr4Leaked"], "DDR4 leaked into AM5 gaming preset via Favorites")
        self.assertTrue(ram["favFilteredAllDdr5"])

        # --- GPUs ---
        gpu = res["gpus"]
        self.assertGreater(gpu["altCount"], 0)
        self.assertTrue(gpu["allDns"])
        self.assertTrue(gpu["allNv12"])
        self.assertTrue(gpu["methOpen"])
        self.assertEqual(gpu["methRows"], 9)
        self.assertGreaterEqual(gpu["methWtSum"], 98)
        self.assertLessEqual(gpu["methWtSum"], 102)
        self.assertTrue(gpu["methClosed"])
        self.assertEqual(gpu["yAxis"], "m2")
        self.assertGreater(gpu["paretoPixels"], 10, f"Pareto dots missing on non-idx Y-axis: {gpu}")

        # --- CPUs & Monitors multi-store ---
        for slug, min_cnt in (("cpus", 150), ("monitors", 500)):
            sr = res[slug]
            self.assertTrue(sr["hasMulti"])
            self.assertGreater(sr["dnsCnt"], min_cnt)
            self.assertTrue(sr["allDnsFiltered"])
            self.assertGreater(sr["altCount"], 0)
            self.assertTrue(sr["allDnsAlts"])
            self.assertTrue(sr["methHasDns"])

        # --- Global Monitors ---
        gm = res["global_monitors"]
        self.assertGreaterEqual(gm["hmCells"], 20)
        self.assertTrue(all(v > 0 for v in gm["colCounts"].values()), f"Empty heatmap column: {gm['colCounts']}")
        self.assertGreater(gm["rtx4060"], 300)
        self.assertEqual(gm["gpuAfterReset"], "none")
        self.assertGreater(gm["kaspiCount"], 1000)
        self.assertIsNone(gm["minUsdAfter"])
        self.assertTrue(gm["methOpen"])
        self.assertEqual(gm["methRows"], 8)
        self.assertGreaterEqual(gm["methWtSum"], 98)
        self.assertLessEqual(gm["methWtSum"], 102)
        self.assertTrue(gm["methClosedOnEsc"])
        self.assertTrue(gm["methOpenFromIns"])
        self.assertTrue(gm["cmdOpenedOverIns"])
        self.assertTrue(gm["cmdClosedOverIns"])
        self.assertTrue(gm["insKeptOpen"], "Escape inside #cmdPaletteModal closed Inspector underneath")
        self.assertTrue(gm["methOpenPreCmd"])
        self.assertTrue(gm["cmdClosedOverMeth"])
        self.assertTrue(gm["methKeptOpen"], "Escape inside #cmdPaletteModal closed Methodology underneath")
        self.assertTrue(gm["trayVisible"])
        self.assertEqual(gm["trayOpNoModal"], "1")
        self.assertEqual(gm["trayOpWithModal"], "0", "Compare tray remained visible while modal was open")
        self.assertEqual(gm["xssUrl"], "#")
        self.assertEqual(gm["csvF"], '"\'=SUM(A1:A2)"')
        self.assertTrue(gm["csvLeadSpace"].startswith('"\''))
        self.assertTrue(gm["csvLeadNl"].startswith('"\''))

        # --- Responsive sweep ---
        for route_path, pr in res["responsive"].items():
            for vp in ("390x844", "768x1024", "1440x900"):
                m = pr[vp]
                self.assertLessEqual(m["sw"], m["iw"] + 1, f"{route_path} overflows at {vp}: {m}")
            dk = pr["390x844_dark"]
            self.assertEqual(dk["theme"], "dark", f"{route_path} dark theme toggle failed")
            self.assertLessEqual(dk["sw"], dk["iw"] + 1, f"{route_path} overflows in dark 390x844: {dk}")
            self.assertFalse(pr["1440x900"]["navOverflow"], f"{route_path} desktop nav overflowed at 1440x900")

            if route_path == "/":
                if pr["hub_stats"]["count"] % 2 == 1:
                    self.assertGreaterEqual(pr["hub_stats"]["lastW"], 340, f"Orphan hub stat card: {pr['hub_stats']}")
            else:
                m390 = pr["390x844"]
                self.assertEqual(m390["theadDisplay"], "none", f"{route_path} thead visible on 390px")
                self.assertLessEqual(m390["firstRowRight"], 390, f"{route_path} mobile card overflows 390px")
                self.assertEqual(pr["1440x900"]["theadDisplay"], "table-header-group", f"{route_path} thead hidden on desktop")
                if route_path in ("/gpus", "/meat_grinders"):
                    self.assertIsNotNone(m390["specPaddingLeft"], f"{route_path} missing td.c-spec on 390px")
                    self.assertGreater(m390["specPaddingLeft"], 0, f"{route_path} td.c-spec paddingLeft collapsed to 0")
                    self.assertGreater(m390["specBorderTopWidth"], 0, f"{route_path} td.c-spec borderTopWidth collapsed to 0")

                ft = pr["filter_toggle"]
                self.assertEqual(ft["before"], "none", f"{route_path} secondary filters not collapsed on mobile")
                self.assertNotEqual(ft["opened"], "none", f"{route_path} filter toggle did not open")
                self.assertEqual(ft["closed"], "none", f"{route_path} filter toggle did not close")
                self.assertLessEqual(ft["swOpen"], 391, f"{route_path} overflows when filters open")

                dr = pr["drawer"]
                self.assertTrue(dr["open"], f"{route_path} drawer failed to open from row click: {dr}")
                self.assertEqual(dr["w"], 390, f"{route_path} drawer width != 390 on 390px: {dr}")
                self.assertEqual(dr["closeW"], 40, f"{route_path} drawer close button width != 40px: {dr}")
                self.assertEqual(dr["closeH"], 40, f"{route_path} drawer close button height != 40px: {dr}")
                self.assertFalse(dr["bdBad"], f"{route_path} drawer breakdown label overlaps bar")

                mm = pr["meth"]
                self.assertTrue(mm["open"], f"{route_path} methodologyModal did not open")
                self.assertGreaterEqual(mm["left"], 0)
                self.assertLessEqual(mm["right"], 390)
                self.assertLessEqual(mm["w"], 390)

        gm_vp = res["responsive"]["/global_monitors"]
        self.assertLessEqual(gm_vp["hdr_icon_w"], 40, f"global_monitors #hdrIcon stretched: {gm_vp['hdr_icon_w']}px")
        for tab, tm in gm_vp["viz_tabs"].items():
            self.assertLessEqual(tm["sw"], tm["iw"] + 1, f"/global_monitors viz tab {tab} overflows 390px: {tm}")


if __name__ == "__main__":
    unittest.main()

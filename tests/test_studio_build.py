import asyncio
import html as hlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

try:
    import aiohttp
except ImportError:  # pragma: no cover
    aiohttp = None

STUDIO_DIR = Path("studio")
EXPECTED_SLUGS = [
    "monitors", "cpus", "gpus", "motherboards", "ram", "ssds", "hdds", "psu", "coolers", "cases",
    "mice", "keyboards", "headphones", "controllers", "smartphones", "tablets", "meat_grinders",
]


class TestStudioBuild(unittest.TestCase):
    def test_all_17_category_pages_and_hub_exist(self):
        self.assertTrue((STUDIO_DIR / "index.html").exists())
        for slug in EXPECTED_SLUGS:
            p = STUDIO_DIR / f"{slug}.html"
            self.assertTrue(p.exists(), f"Missing studio/{slug}.html")

    def test_pareto_chart_fix_present_in_studio_dashboards(self):
        """Regression test for user bug #4: Pareto dots must NOT be gated by state.yAxis === 'idx'."""
        for html_path in (STUDIO_DIR / "monitors.html", STUDIO_DIR / "ram.html", STUDIO_DIR / "gpus.html"):
            text = html_path.read_text(encoding="utf-8")
            self.assertNotIn('if (state.yAxis === "idx") {\n    for (const d of paretoList)', text, f"Old chart bug found in {html_path}")
            self.assertNotIn('if (state.yAxis === "idx" && paretoList.length > 1)', text, f"Old Pareto line guard found in {html_path}")
            self.assertIn("for (const d of paretoList)", text)

    def test_retired_legacy_files_absent_and_global_monitors_compact(self):
        for legacy in (Path("build_dashboard.py"), Path("kaspi_monitors_dashboard.html"), Path("studio.zip")):
            self.assertFalse(legacy.exists(), f"Retired legacy file should be deleted: {legacy}")
        gm = STUDIO_DIR / "global_monitors.html"
        self.assertTrue(gm.exists())
        self.assertLess(gm.stat().st_size, 3_500_000, "global_monitors.html payload bloat regressed (>3.5MB)")

    def test_security_safe_json_single_pass_and_ui_constraints(self):
        import build_studio
        dumped = build_studio.safe_json_for_script({"x": "</script><img src=x>&\u2028"})
        self.assertNotIn("</script>", dumped)
        self.assertIn("\\u003c/script\\u003e", dumped)
        self.assertEqual(build_studio.safe_http_url("javascript:alert(1)"), "#")
        self.assertEqual(build_studio.safe_http_url("https://kaspi.kz/p/1"), "https://kaspi.kz/p/1")
        rendered = build_studio.render_template_single_pass("A=__X__ B=__Y__", {"__X__": "__Y__", "__Y__": "SAFE"})
        self.assertEqual(rendered, "A=__Y__ B=SAFE")

        # Verify Inspector alternatives enforce preset & store filters and CSV export uses RFC 4180 + formula safety
        gpus_html = (STUDIO_DIR / "gpus.html").read_text(encoding="utf-8")
        self.assertIn("matchesPresetConstraints(x, activePr)", gpus_html)
        self.assertIn('state.store === "ALL" || x.st === state.store', gpus_html)
        self.assertIn("function csvCell(v)", gpus_html)
        self.assertIn("function safeUrl(u)", gpus_html)
        self.assertIn("global_monitors.html", gpus_html)

    def test_hub_separates_errors_inferred_and_duplicates(self):
        hub = (STUDIO_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn("ошибок, скама и опасных отсеяно", hub)
        self.assertIn("спек восстановлено / эвристик", hub)
        self.assertIn("дублей карточек отсеяно", hub)
        self.assertEqual(hub.count('<article class="cat-card">'), 17)
        self.assertIn("по 17 категориям", hub)
        self.assertNotIn("builder.html", hub)

    def test_no_pc_configurator_links_in_category_pages(self):
        for slug in EXPECTED_SLUGS:
            text = (STUDIO_DIR / f"{slug}.html").read_text(encoding="utf-8")
            self.assertNotIn("builder.html", text, f"Stale builder.html link found in studio/{slug}.html")

    def test_favorites_do_not_bypass_preset_constraints(self):
        """Regression test: Favorites filter must still respect active preset compatibility constraints."""
        text = (STUDIO_DIR / "ram.html").read_text(encoding="utf-8")
        self.assertNotIn("!state.onlyFav && !matchesPresetConstraints", text)
        self.assertIn("if (!matchesPresetConstraints(d, activePr)) return false;", text)

    def test_methodology_complete_and_aligned_with_all_18_pages(self):
        from analyzers.methodology import INDEX_METHODOLOGY, get_methodology
        import global_monitors

        expected_all = set(EXPECTED_SLUGS) | {"global_monitors"}
        self.assertEqual(set(INDEX_METHODOLOGY.keys()), expected_all)

        for slug in sorted(expected_all):
            m = get_methodology(slug)
            for key in ("summary", "sources", "anti_fake"):
                self.assertIsInstance(m.get(key), str, f"{slug} missing {key}")
                self.assertGreater(len(m[key].strip()), 10, f"{slug} empty {key}")
            crits = m.get("criteria")
            self.assertIsInstance(crits, list)
            self.assertEqual(len(crits), 8, f"{slug} must define exactly 8 criteria")
            for idx, c in enumerate(crits):
                for ck in ("specs", "how", "anchors"):
                    self.assertTrue(c.get(ck) and len(c[ck].strip()) > 3, f"{slug}[{idx}] missing {ck}")

        # Verify 1-to-1 length alignment with every Studio JSON + global_monitors.SCORE_LABELS
        self.assertEqual(len(global_monitors.SCORE_LABELS), 8)
        for p in sorted(Path("data").glob("*_studio.json")):
            cfg = json.loads(p.read_text(encoding="utf-8")).get("cfg", {})
            slug = cfg.get("slug")
            self.assertIn(slug, INDEX_METHODOLOGY)
            self.assertEqual(len(cfg.get("score_labels", [])), 8, f"{p.name} score_labels != 8")

    def test_methodology_ui_present_in_all_generated_html(self):
        for slug in EXPECTED_SLUGS:
            text = (STUDIO_DIR / f"{slug}.html").read_text(encoding="utf-8")
            self.assertIn('id="methodologyModal"', text, f"Missing methodologyModal in {slug}.html")
            self.assertIn("function openMethodologyModal()", text, f"Missing openMethodologyModal in {slug}.html")
            self.assertIn('id="btnMethodology"', text, f"Missing btnMethodology in {slug}.html")
            self.assertIn('"methodology":{"summary":', text, f"Missing embedded methodology JSON in {slug}.html")

        gm_text = (STUDIO_DIR / "global_monitors.html").read_text(encoding="utf-8")
        self.assertIn('id="methodologyModal"', gm_text)
        self.assertIn("function openMethodologyModal()", gm_text)
        self.assertIn('id="btnMethodology"', gm_text)
        self.assertIn("const METHODOLOGY = {", gm_text)

    def test_embedded_payloads_have_confidence_and_breakdown(self):
        for slug in EXPECTED_SLUGS:
            text = (STUDIO_DIR / f"{slug}.html").read_text(encoding="utf-8")
            m_aud = re.search(r"const AUDIT = (\{.*?\});\n", text)
            self.assertIsNotNone(m_aud, f"AUDIT payload missing in {slug}.html")
            aud = json.loads(m_aud.group(1))
            self.assertIn("breakdown", aud, f"Missing audit breakdown in {slug}.html")
            self.assertIn("data_updated_at", aud, f"Missing data_updated_at in {slug}.html")
            bd = aud["breakdown"]
            for k in ("errors", "inferred", "duplicates", "separated"):
                self.assertIn(k, bd)

            m_data = re.search(r"const RAW_DATA = (\[.*?\]);\n", text)
            self.assertIsNotNone(m_data, f"RAW_DATA missing in {slug}.html")
            recs = json.loads(m_data.group(1))
            self.assertGreater(len(recs), 0)
            sample = recs[0]
            self.assertIn(sample.get("cf"), ("high", "med", "low"))
            self.assertIsInstance(sample.get("cfp"), int)
            self.assertTrue(bool(sample.get("cfn")))

    @unittest.skipUnless(shutil.which("chromium"), "headless chromium not available")
    def test_headless_chromium_js_behavior_global_monitors_gpus_ram(self):
        """Real JS execution tests via headless Chromium for Heatmap, RTX 4060 Advisor, Inspector constraints, CSV & XSS."""
        def run_probe(src_html: Path, probe_js: str) -> dict:
            txt = src_html.read_text(encoding="utf-8")
            injected = txt.replace(
                "</body>",
                "<script>window.__PROBE__=(function(){try{return "
                + probe_js
                + ";}catch(e){return {error:String(e)};}})();"
                "document.body.setAttribute('data-probe',JSON.stringify(window.__PROBE__));</script></body>",
            )
            with tempfile.NamedTemporaryFile("w", dir=str(src_html.parent), prefix="_probe_", suffix=".html", delete=False, encoding="utf-8") as tf:
                tf.write(injected)
                tp = Path(tf.name)
            try:
                res = subprocess.run(
                    ["chromium", "--headless", "--disable-gpu", "--no-sandbox", "--window-size=1440,900", "--virtual-time-budget=3500", "--dump-dom", tp.resolve().as_uri()],
                    capture_output=True, text=True, timeout=30,
                )
                m = re.search(r'data-probe="([^"]*)"', res.stdout)
                self.assertIsNotNone(m, f"Probe missing for {src_html.name}: {res.stderr[:300]}")
                return json.loads(hlib.unescape(m.group(1)))
            finally:
                tp.unlink(missing_ok=True)

        # 1. Global Monitors: 5/5 Heatmap columns, RTX 4060 > 0, resetAll resets gpuKey, source switch clears USD filter, CSV & safeUrl
        gm = run_probe(STUDIO_DIR / "global_monitors.html", """(() => {
          state.vizTab = 'heatmap'; renderHeatmap();
          const cols = ['FHD 1080p','QHD 1440p','Ultrawide','4K UHD','5K / 6K+'];
          const colCounts = {};
          cols.forEach(c => { colCounts[c] = computed.filter(d => heatmapResBucket(d) === c).length; });
          const hmCells = document.querySelectorAll('#pane_heatmap .hm-cell').length;
          state.gpuKey = '4060'; document.getElementById('btnApplyGpu').click();
          const rtx4060 = filtered.length;
          document.getElementById('btnResetAll').click();
          const gpuAfterReset = state.gpuKey;
          state.minUsd = 300; state.maxUsd = 600;
          document.querySelector('[data-src="kaspi_all"]').click();
          const kaspiCount = filtered.length;
          const minUsdAfter = state.minUsd;
          // Verify Methodology modal opens from header, renders 8 criteria summing to ~100%, closes on Escape, and opens from Inspector
          document.getElementById('btnMethodology').click();
          const methOpen = document.getElementById('methodologyModal').classList.contains('open');
          const methRows = document.querySelectorAll('#methBody .meth-row').length;
          const methWtSum = [...document.querySelectorAll('#methBody [data-meth-wt]')].reduce((a, el) => a + Number(el.dataset.methWt), 0);
          document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
          const methClosedOnEsc = !document.getElementById('methodologyModal').classList.contains('open');
          openInspector(filtered[0].id);
          document.getElementById('insMethBtn').click();
          const methOpenFromIns = document.getElementById('methodologyModal').classList.contains('open');
          return {
            hmCells, colCounts, rtx4060, gpuAfterReset, kaspiCount, minUsdAfter,
            methOpen, methRows, methWtSum, methClosedOnEsc, methOpenFromIns,
            xssUrl: safeUrl('javascript:alert(1)'),
            csvF: csvCell('=SUM(A1:A2)'),
            csvQ: csvCell('24" FHD'),
          };
        })()""")
        self.assertNotIn("error", gm)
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
        self.assertEqual(gm["xssUrl"], "#")
        self.assertEqual(gm["csvF"], '"\'=SUM(A1:A2)"')
        self.assertEqual(gm["csvQ"], '"24"" FHD"')

        # 2. Studio GPUs: Inspector alternatives strictly obey AI preset (NVIDIA >=12GB) AND DNS-Shop.kz store filter + Methodology modal
        gpu = run_probe(STUDIO_DIR / "gpus.html", """(() => {
          state.preset = 'ai'; state.store = 'DNS-Shop.kz'; applyFiltersAndRender();
          const mid = filtered[Math.floor(filtered.length / 2)];
          openInspector(mid.id);
          const ids = [...document.querySelectorAll('#insBody .alt-item[data-open]')].map(e => e.dataset.open);
          const alts = ids.map(id => RAW_DATA.find(x => x.id === id)).filter(Boolean);
          // Test Methodology modal with active AI preset + 15% Trust weight -> 9 rows (8 hw + 1 trust) summing to ~100%
          state.trustWeight = 15; recomputeScores();
          document.getElementById('insMethBtn').click();
          const methOpen = document.getElementById('methodologyModal').classList.contains('open');
          const methRows = document.querySelectorAll('#methBody .meth-row').length;
          const methWtSum = [...document.querySelectorAll('#methBody [data-meth-wt]')].reduce((a, el) => a + Number(el.dataset.methWt), 0);
          document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
          const methClosed = !document.getElementById('methodologyModal').classList.contains('open');
          return {
            altCount: alts.length,
            allDns: alts.every(x => (x.st || 'Kaspi.kz') === 'DNS-Shop.kz'),
            allNv12: alts.every(x => x.b2 === true && x.m2 >= 12),
            methOpen, methRows, methWtSum, methClosed,
            csvF: csvCell('+ игровой набор'),
            xssUrl: safeUrl('javascript:alert(1)'),
          };
        })()""")
        self.assertNotIn("error", gpu)
        self.assertGreater(gpu["altCount"], 0)
        self.assertTrue(gpu["allDns"])
        self.assertTrue(gpu["allNv12"])
        self.assertTrue(gpu["methOpen"])
        self.assertEqual(gpu["methRows"], 9)
        self.assertGreaterEqual(gpu["methWtSum"], 98)
        self.assertLessEqual(gpu["methWtSum"], 102)
        self.assertTrue(gpu["methClosed"])
        self.assertEqual(gpu["csvF"], '"\'+ игровой набор"')
        self.assertEqual(gpu["xssUrl"], "#")

        # 3. Studio RAM: AM5 preset Inspector alternatives strictly obey DDR5-only constraint
        ram = run_probe(STUDIO_DIR / "ram.html", """(() => {
          state.preset = 'gaming'; applyFiltersAndRender();
          const mid = filtered[Math.floor(filtered.length / 2)];
          openInspector(mid.id);
          const ids = [...document.querySelectorAll('#insBody .alt-item[data-open]')].map(e => e.dataset.open);
          const alts = ids.map(id => RAW_DATA.find(x => x.id === id)).filter(Boolean);
          return { altCount: alts.length, allDdr5: alts.every(x => x.f1 === 'DDR5') };
        })()""")
        self.assertNotIn("error", ram)
        self.assertGreater(ram["altCount"], 0)
        self.assertTrue(ram["allDdr5"])

        # 4. Studio CPUs: Multi-store Kaspi + DNS-Shop.kz switching, Inspector store filter & Methodology mentions DNS
        cpu = run_probe(STUDIO_DIR / "cpus.html", """(() => {
          const hasMulti = HAS_MULTI_STORES;
          state.store = 'DNS-Shop.kz'; applyFiltersAndRender();
          const dnsCnt = filtered.length;
          const allDnsFiltered = filtered.every(x => x.st === 'DNS-Shop.kz');
          const mid = filtered[Math.floor(filtered.length / 2)];
          openInspector(mid.id);
          const ids = [...document.querySelectorAll('#insBody .alt-item[data-open]')].map(e => e.dataset.open);
          const alts = ids.map(id => RAW_DATA.find(x => x.id === id)).filter(Boolean);
          document.getElementById('insMethBtn').click();
          const methText = document.getElementById('methBody').textContent || '';
          return {
            hasMulti, dnsCnt, allDnsFiltered,
            altCount: alts.length,
            allDnsAlts: alts.every(x => x.st === 'DNS-Shop.kz'),
            methHasDns: methText.includes('DNS-Shop.kz'),
          };
        })()""")
        self.assertNotIn("error", cpu)
        self.assertTrue(cpu["hasMulti"])
        self.assertGreater(cpu["dnsCnt"], 150)
        self.assertTrue(cpu["allDnsFiltered"])
        self.assertGreater(cpu["altCount"], 0)
        self.assertTrue(cpu["allDnsAlts"])
        self.assertTrue(cpu["methHasDns"])

        # 5. Studio Monitors: Multi-store Kaspi + DNS-Shop.kz switching, Inspector store filter & Methodology mentions DNS
        mon = run_probe(STUDIO_DIR / "monitors.html", """(() => {
          const hasMulti = HAS_MULTI_STORES;
          state.store = 'DNS-Shop.kz'; applyFiltersAndRender();
          const dnsCnt = filtered.length;
          const allDnsFiltered = filtered.every(x => x.st === 'DNS-Shop.kz');
          const mid = filtered[Math.floor(filtered.length / 2)];
          openInspector(mid.id);
          const ids = [...document.querySelectorAll('#insBody .alt-item[data-open]')].map(e => e.dataset.open);
          const alts = ids.map(id => RAW_DATA.find(x => x.id === id)).filter(Boolean);
          document.getElementById('insMethBtn').click();
          const methText = document.getElementById('methBody').textContent || '';
          return {
            hasMulti, dnsCnt, allDnsFiltered,
            altCount: alts.length,
            allDnsAlts: alts.every(x => x.st === 'DNS-Shop.kz'),
            methHasDns: methText.includes('DNS-Shop.kz'),
          };
        })()""")
        self.assertNotIn("error", mon)
        self.assertTrue(mon["hasMulti"])
        self.assertGreater(mon["dnsCnt"], 500)
        self.assertTrue(mon["allDnsFiltered"])
        self.assertGreater(mon["altCount"], 0)
        self.assertTrue(mon["allDnsAlts"])
        self.assertTrue(mon["methHasDns"])

        # 6. Studio Meat Grinders: 19 nav links fit 1440px, constraints hold, methodology modal renders 8 criteria, theme toggles
        mg = run_probe(STUDIO_DIR / "meat_grinders.html", """(() => {
          const nav = document.querySelector('.studio-links');
          const navOverflow = nav ? nav.scrollWidth > nav.clientWidth + 1 : true;
          const linkCount = document.querySelectorAll('.studio-link').length;
          state.preset = 'metal'; applyFiltersAndRender();
          const metalCnt = filtered.length;
          const allMetal = filtered.every(x => x.b2 === true);
          state.preset = 'heavy'; applyFiltersAndRender();
          const heavyCnt = filtered.length;
          const allHeavy = filtered.every(x => x.m1 >= 2.5 && x.b1 === true);
          state.preset = 'balanced'; applyFiltersAndRender();
          document.getElementById('btnMethodology').click();
          const methOpen = document.getElementById('methodologyModal').classList.contains('open');
          const methRows = document.querySelectorAll('#methBody .meth-row').length;
          const methWtSum = [...document.querySelectorAll('#methBody [data-meth-wt]')].reduce((a, el) => a + Number(el.dataset.methWt), 0);
          document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
          const tBefore = document.documentElement.dataset.theme;
          document.getElementById('btnTheme').click();
          const tAfter = document.documentElement.dataset.theme;
          return { navOverflow, linkCount, metalCnt, allMetal, heavyCnt, allHeavy, methOpen, methRows, methWtSum, themeFlipped: tBefore !== tAfter };
        })()""")
        self.assertNotIn("error", mg)
        self.assertFalse(mg["navOverflow"], "Top nav overflowed horizontally on meat_grinders.html")
        self.assertEqual(mg["linkCount"], 19)
        self.assertGreater(mg["metalCnt"], 40)
        self.assertTrue(mg["allMetal"])
        self.assertGreater(mg["heavyCnt"], 40)
        self.assertTrue(mg["allHeavy"])
        self.assertTrue(mg["methOpen"])
        self.assertEqual(mg["methRows"], 8)
        self.assertGreaterEqual(mg["methWtSum"], 98)
        self.assertLessEqual(mg["methWtSum"], 102)
        self.assertTrue(mg["themeFlipped"])

    @unittest.skipUnless(shutil.which("chromium") and aiohttp is not None, "headless chromium or aiohttp not available")
    def test_mobile_responsive_cdp(self):
        """True mobile viewport (390x844 light/dark, 768x1024, 1440x900) via CDP Emulation.setDeviceMetricsOverride."""
        gm_bytes = (STUDIO_DIR / "global_monitors.html").stat().st_size
        self.assertLess(gm_bytes, 3_500_000, "global_monitors.html payload bloat regressed (>3.5MB)")

        async def run_cdp_audit() -> dict:
            proc = subprocess.Popen(
                [
                    "chromium", "--headless", "--disable-gpu", "--no-sandbox",
                    "--disable-dev-shm-usage", "--remote-debugging-port=0", "about:blank",
                ],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            results = {}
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

                async with aiohttp.ClientSession() as session:
                    async with session.get(f"http://127.0.0.1:{port}/json/list") as resp:
                        targets = await resp.json()
                    page_ws = next(t["webSocketDebuggerUrl"] for t in targets if t.get("type") == "page")

                    async with session.ws_connect(page_ws, max_msg_size=64 * 1024 * 1024) as ws:
                        seq = 0

                        async def send(method, params=None):
                            nonlocal seq
                            seq += 1
                            mid = seq
                            payload = {"id": mid, "method": method}
                            if params:
                                payload["params"] = params
                            await ws.send_json(payload)
                            while True:
                                msg = await ws.receive_json(timeout=20)
                                if msg.get("id") == mid:
                                    if "error" in msg:
                                        raise RuntimeError(f"CDP {method} error: {msg['error']}")
                                    return msg.get("result", {})

                        async def ev(expr):
                            res = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
                            if "exceptionDetails" in res:
                                raise RuntimeError(f"JS error: {res['exceptionDetails']}")
                            return res.get("result", {}).get("value")

                        async def set_vp(w, h, dpr=2, mobile=True):
                            await send("Emulation.setDeviceMetricsOverride", {
                                "width": w, "height": h, "deviceScaleFactor": dpr, "mobile": mobile,
                            })

                        async def nav(url):
                            await send("Page.navigate", {"url": url})
                            for _ in range(100):
                                if await ev("document.readyState") == "complete":
                                    break
                                await asyncio.sleep(0.05)
                            await asyncio.sleep(0.25)

                        async def set_theme(theme):
                            await ev(f"""(() => {{
                                const b = document.getElementById('btnTheme');
                                if (document.documentElement.dataset.theme !== {theme!r} && b) b.click();
                            }})()""")
                            await asyncio.sleep(0.1)

                        await send("Page.enable")
                        await send("Runtime.enable")

                        for page_name in ("index.html", "gpus.html", "meat_grinders.html", "global_monitors.html"):
                            url = (STUDIO_DIR / page_name).resolve().as_uri()
                            page_res = {}
                            for vp_key, (w, h, dpr, mob) in (
                                ("390x844", (390, 844, 2, True)),
                                ("768x1024", (768, 1024, 1, True)),
                                ("1440x900", (1440, 900, 1, False)),
                            ):
                                await set_vp(w, h, dpr=dpr, mobile=mob)
                                await nav(url)
                                await set_theme("light")
                                m = await ev("""(() => {
                                    const iw = window.innerWidth;
                                    const sw = document.documentElement.scrollWidth;
                                    const tbl = document.getElementById('tblBody') ? document.getElementById('tblBody').closest('table') : document.querySelector('table');
                                    const thead = tbl ? tbl.querySelector('thead') : null;
                                    const firstRow = document.getElementById('tblBody') ? document.querySelector('#tblBody tr') : document.querySelector('tbody tr');
                                    const rr = firstRow ? firstRow.getBoundingClientRect() : null;
                                    const links = document.querySelector('.studio-links');
                                    return {
                                        iw, sw,
                                        theadDisplay: thead ? getComputedStyle(thead).display : null,
                                        firstRowRight: rr ? Math.round(rr.right) : null,
                                        firstRowW: rr ? Math.round(rr.width) : null,
                                        navOverflow: links ? links.scrollWidth > links.clientWidth + 1 : null,
                                        linkCount: document.querySelectorAll('.studio-link').length,
                                    };
                                })()""")
                                page_res[vp_key] = m

                                if vp_key == "390x844":
                                    await set_theme("dark")
                                    page_res["390x844_dark"] = await ev("({iw: window.innerWidth, sw: document.documentElement.scrollWidth, theme: document.documentElement.dataset.theme})")
                                    await set_theme("light")

                                    if page_name == "index.html":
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
                                        if page_name == "global_monitors.html":
                                            tabs = {}
                                            for tab in ("scatter", "heatmap", "ladder", "scale"):
                                                await ev(f"document.querySelector('#vizTabs [data-viz=\"{tab}\"]').click()")
                                                await asyncio.sleep(0.1)
                                                tabs[tab] = await ev("({iw: window.innerWidth, sw: document.documentElement.scrollWidth})")
                                            page_res["viz_tabs"] = tabs
                                            await ev("document.querySelector('#vizTabs [data-viz=\"scatter\"]').click()")
                                            page_res["hdr_icon_w"] = await ev("Math.round(document.getElementById('hdrIcon').getBoundingClientRect().width)")
                                        page_res["drawer"] = await ev("""(() => {
                                            const row = document.querySelector('#tblBody tr') || document.querySelector('tbody tr');
                                            row.click();
                                            const dr = document.querySelector('.drawer');
                                            const r = dr.getBoundingClientRect();
                                            const bdBad = [...document.querySelectorAll('.bd-row')].some(el => {
                                                const lbl = el.children[0].getBoundingClientRect();
                                                const trk = el.querySelector('.bd-track');
                                                return trk ? lbl.bottom > trk.getBoundingClientRect().top + 1 : false;
                                            });
                                            return { open: dr.classList.contains('open'), w: Math.round(r.width), bdBad };
                                        })()""")
                            results[page_name] = page_res
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
            return results

        res = asyncio.run(run_cdp_audit())
        for page_name, pr in res.items():
            for vp in ("390x844", "768x1024", "1440x900"):
                m = pr[vp]
                self.assertLessEqual(m["sw"], m["iw"] + 1, f"{page_name} overflows at {vp}: {m}")
            dk = pr["390x844_dark"]
            self.assertEqual(dk["theme"], "dark", f"{page_name} dark theme toggle failed")
            self.assertLessEqual(dk["sw"], dk["iw"] + 1, f"{page_name} overflows in dark 390x844: {dk}")

            if page_name == "index.html":
                if pr["hub_stats"]["count"] % 2 == 1:
                    self.assertGreaterEqual(pr["hub_stats"]["lastW"], 340, f"Orphan hub stat card: {pr['hub_stats']}")
            else:
                # Mobile cards fit <= 390px and thead hidden; desktop thead visible
                self.assertEqual(pr["390x844"]["theadDisplay"], "none", f"{page_name} thead visible on 390px")
                self.assertLessEqual(pr["390x844"]["firstRowRight"], 390, f"{page_name} mobile card overflows 390px")
                self.assertEqual(pr["1440x900"]["theadDisplay"], "table-header-group", f"{page_name} thead hidden on desktop")
                # Filter toggle opens/closes secondary filters
                ft = pr["filter_toggle"]
                self.assertEqual(ft["before"], "none", f"{page_name} secondary filters not collapsed by default on mobile")
                self.assertNotEqual(ft["opened"], "none", f"{page_name} filter toggle did not open secondary filters")
                self.assertEqual(ft["closed"], "none", f"{page_name} filter toggle did not close secondary filters")
                self.assertLessEqual(ft["swOpen"], 391, f"{page_name} overflows when filters open")
                # Inspector drawer opens full-width at 390px
                dr = pr["drawer"]
                self.assertTrue(dr["open"], f"{page_name} drawer failed to open from table card click")
                self.assertGreaterEqual(dr["w"], 380, f"{page_name} drawer not full-width on 390px: {dr}")
                self.assertFalse(dr["bdBad"], f"{page_name} drawer breakdown label overlaps bar")
                # Methodology modal fits 390px viewport
                mm = pr["meth"]
                self.assertTrue(mm["open"], f"{page_name} methodologyModal did not open")
                self.assertGreaterEqual(mm["left"], 0)
                self.assertLessEqual(mm["right"], 390)
                self.assertLessEqual(mm["w"], 390)

        # global_monitors.html: all 4 viz tabs zero overflow + header icon not stretched
        gm_res = res["global_monitors.html"]
        self.assertLessEqual(gm_res["hdr_icon_w"], 40, f"global_monitors #hdrIcon stretched: {gm_res['hdr_icon_w']}px")
        for tab, tm in gm_res["viz_tabs"].items():
            self.assertLessEqual(tm["sw"], tm["iw"] + 1, f"global_monitors viz tab {tab} overflows 390px: {tm}")

        # meat_grinders.html desktop 1440x900: all 19 nav links fit with navOverflow: false
        mg_desk = res["meat_grinders.html"]["1440x900"]
        self.assertFalse(mg_desk["navOverflow"], "meat_grinders.html desktop nav overflowed")
        self.assertEqual(mg_desk["linkCount"], 19)


if __name__ == "__main__":
    unittest.main()

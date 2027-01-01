"""Regression tests for Wave 2 home/peripherals/mobile/deals/infra fixes."""
from __future__ import annotations

import ast
import base64
import contextlib
import hashlib
import http.client
import inspect
import json
from pathlib import Path
import re
import tempfile
import textwrap
import unittest
from unittest.mock import patch

from analyzers import (
    coffee,
    common as an_common,
    fridges,
    kettles,
    laptops,
    meat_grinders,
    mobile,
    peripherals,
    robot_vacuums,
    tvs,
    vacuums,
    washers,
)
import build_studio
import publish
import serve
from store_scrapers import common as sc_common


def _capture_analyzer(mod, fn):
    captured: dict = {}

    def _fake_save(slug, cfg, records, audit):
        for r in records:
            cf, cfp, cfn = an_common.compute_spec_confidence(r)
            r["cf"], r["cfp"], r["cfn"] = cf, cfp, cfn
        captured["slug"] = slug
        captured["cfg"] = cfg
        captured["records"] = records
        captured["audit"] = audit

    with patch.object(mod, "save_category_outputs", _fake_save):
        fn()
    return captured


class TestMarkdownDemoAndScrapers(unittest.TestCase):
    def test_demo_and_display_unit_regex_and_no_lfd_false_positive(self):
        positives = (
            "Apple MacBook Pro M2 DEMO",
            "iPhone 16 Pro (Demo)",
            "Смартфон Samsung демо-образец",
            "Выставочный экземпляр",
            "Демонстрационный образец",
            "Экспозиционный ТВ",
            "Laptop Open-Box",
            "Laptop open box",
            "Second-hand phone",
            "Некондиция",
            "Без коробки",
        )
        negatives = (
            "XFX Speedster RX-68XTALFD9",
            "SSD P3LFD16I2TBA",
            "Вытяжка LEX LFD595IxID",
            "iPhone 16 Pro 256GB Black",
        )
        for title in positives:
            with self.subTest(pos=title):
                self.assertTrue(sc_common.is_markdown_or_used("su_1", title))
                self.assertTrue(an_common._is_extra_markdown_or_used({"id": "su_1", "title": title}))
        for title in negatives:
            with self.subTest(neg=title):
                self.assertFalse(sc_common.is_markdown_or_used("sh_1", title))
                self.assertFalse(an_common._is_extra_markdown_or_used({"id": "sh_1", "title": title}))

    def test_parse_price_handles_nnbsp_and_comma_thousands(self):
        self.assertEqual(sc_common.parse_price("1,299,000"), 1299000)
        self.assertEqual(sc_common.parse_price("1\u202f299\u202f000 ₸"), 1299000)
        self.assertEqual(sc_common.parse_price("1 299,50 ₸"), 1299)
        self.assertEqual(sc_common.parse_price("45,000.00"), 45000)

    def test_compact_jsonl_refuses_to_zero_out_corrupt_nonempty_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "test.jsonl"
            p.write_text("{broken json\nnot json at all\n", encoding="utf-8")
            total, ok = sc_common.compact_jsonl(p)
            self.assertEqual((total, ok), (0, 0))
            self.assertGreater(p.stat().st_size, 0)


class TestCommonHelpers(unittest.TestCase):
    def test_parse_weight_g_converts_kg_and_preserves_tws_grams(self):
        self.assertAlmostEqual(an_common.parse_weight_g("0,07 кг", bare_kg_max=5.0, g_as_kg_below=5.0), 70.0)
        self.assertAlmostEqual(an_common.parse_weight_g("0.63 кг", bare_kg_max=5.0, g_as_kg_below=5.0), 630.0)
        self.assertAlmostEqual(an_common.parse_weight_g("0.275 кг- наушники", bare_kg_max=5.0, g_as_kg_below=1.0), 275.0)
        self.assertAlmostEqual(an_common.parse_weight_g("0.36 г", bare_kg_max=5.0, g_as_kg_below=5.0), 360.0)
        self.assertAlmostEqual(an_common.parse_weight_g("0.55", bare_kg_max=5.0, g_as_kg_below=5.0), 550.0)
        self.assertAlmostEqual(an_common.parse_weight_g("4.1 г", bare_kg_max=5.0, g_as_kg_below=1.0), 4.1)

    def test_compute_spec_confidence_marks_double_dash_compound_sp_empty(self):
        rec = {
            "sp": [
                ["CPU / PCIe", "CPU: — · PCIe: —"],
                ["B", "— · —"],
                ["C", "ok"],
                ["D", "ok"],
                ["E", "ok"],
                ["F", "ok"],
            ],
            "fl": [],
            "c1": "A", "c2": "B", "c3": "C", "c4": "D",
            "susp": False,
        }
        lv, pct, note = an_common.compute_spec_confidence(rec)
        # 2 empty_sp -> 96 - 22 = 74 -> 'med', NOT 'high'
        self.assertEqual(lv, "med")
        self.assertEqual(pct, 74)
        self.assertIn("4/6", note)


class TestPeripheralsPurityAndFixes(unittest.TestCase):
    def test_peripherals_scoring_does_not_leak_price(self):
        src = Path("analyzers/peripherals.py").read_text(encoding="utf-8")
        # Ensure removed price thresholds never return in scoring logic
        for forbidden in ("price >= 18000", "price < 10000", "price >= 25000"):
            self.assertNotIn(forbidden, src)

    def test_mice_keyboards_headphones_controllers_real_regressions(self):
        mice_out = _capture_analyzer(peripherals, peripherals.analyze_mice)
        su_mice_missing = sum(1 for r in mice_out["records"] if r["st"] == "Sulpak.kz" and r["c2"] == "—")
        self.assertLess(su_mice_missing, 30)
        self.assertEqual(sum(1 for r in mice_out["records"] if r["main"] and "коврик" in r["n"].lower()), 0)

        kb_out = _capture_analyzer(peripherals, peripherals.analyze_keyboards)
        by_kb = {r["id"]: r for r in kb_out["records"]}
        self.assertFalse(by_kb["dns_9123405"]["main"])
        self.assertLess(sum(1 for r in kb_out["records"] if r["st"] == "Shop.kz" and r["m1"] == 650), 20)
        self.assertLess(sum(1 for r in kb_out["records"] if r["st"] == "Sulpak.kz" and r["m1"] == 650), 10)

        hp_out = _capture_analyzer(peripherals, peripherals.analyze_headphones)
        by_hp = {r["id"]: r for r in hp_out["records"]}
        self.assertFalse(by_hp["dns_1089636"]["b1"], "JBL C100SI must NOT get ANC")
        self.assertEqual(by_hp["td_258981"]["c3"], "Bluetooth")
        self.assertEqual(by_hp["td_258981"]["c2"], "30 ч")
        self.assertTrue(by_hp["td_258981"]["b1"])
        self.assertEqual(
            sum(1 for r in hp_out["records"] if any(k == "Импеданс / Вес" and " 0 г" in v for k, v in r["sp"])),
            0,
        )
        for acc_id in ("sh_159796", "sh_154859", "sh_178286", "182762433", "183497964", "183497978"):
            if acc_id in by_hp:
                self.assertFalse(by_hp[acc_id]["main"], f"{acc_id} must be main=False")

        ctrl_out = _capture_analyzer(peripherals, peripherals.analyze_controllers)
        by_ctrl = {r["id"]: r for r in ctrl_out["records"]}
        for cid in ("dns_5432303", "dns_5444506", "dns_5443925", "122069269", "140752244"):
            if cid in by_ctrl:
                self.assertNotIn("TMR", by_ctrl[cid]["c1"], f"{cid} falsely labeled TMR")
        self.assertTrue(by_ctrl["dns_5432303"]["b1"])
        self.assertNotIn("hall_tmr_rescued", by_ctrl["dns_5432303"]["fl"])
        for acc_id in ("sh_151814", "179457868", "sh_187125", "sh_187720"):
            if acc_id in by_ctrl:
                self.assertFalse(by_ctrl[acc_id]["main"], f"{acc_id} must be main=False")


class TestHomeAndMobileAnalyzers(unittest.TestCase):
    def test_washers_semi_auto_dryers_bundles_combos_and_inverters(self):
        out = _capture_analyzer(washers, washers.analyze_washers)
        by_id = {r["id"]: r for r in out["records"]}
        for non_main_id in ("td_263376", "td_263378", "sh_199612", "sh_188757", "sh_187151", "su_9000072478"):
            self.assertFalse(by_id[non_main_id]["main"], non_main_id)
        self.assertNotEqual(by_id["td_263378"]["f1"], "С сушкой")
        for combo_id in ("td_295804", "td_293917", "td_263761"):
            self.assertEqual(by_id[combo_id]["f1"], "С сушкой", combo_id)
        self.assertGreaterEqual(sum(1 for r in out["records"] if r["st"] == "Technodom.kz" and r["b1"]), 125)
        self.assertGreaterEqual(sum(1 for r in out["records"] if r["st"] == "Sulpak.kz" and r["b1"]), 200)
        self.assertGreaterEqual(sum(1 for r in out["records"] if r["st"] == "Sulpak.kz" and "DD" in r["c2"]), 55)
        self.assertIn("DNS:", out["audit"]["summary_note"])
        self.assertIn("остальные магазины:", out["audit"]["summary_note"])
        self.assertEqual(sum(1 for r in out["records"] if any(k == "Наличие (DNS)" and v in ("", "не указано") for k, v in r["sp"])), 0)

    def test_coffee_separates_chemistry_frothers_moka_and_no_auto_default(self):
        self.assertEqual(coffee._normalize_subcat("", ""), "Прочие")
        self.assertEqual(coffee._normalize_subcat("", "Полуавтоматическая эспрессо-машина"), "Рожковая")
        out = _capture_analyzer(coffee, coffee.analyze_coffee)
        by_id = {r["id"]: r for r in out["records"]}
        for non_main_id in ("sh_150406", "sh_150407", "sh_188018", "sh_188017", "td_228553"):
            self.assertFalse(by_id[non_main_id]["main"], non_main_id)
        self.assertEqual(sum(1 for r in out["records"] if any(k == "Наличие (DNS)" and v in ("", "не указано") for k, v in r["sp"])), 0)

    def test_tvs_fridges_vacuums_robots_kettles_meat_grinders_mobile_laptops(self):
        tv_out = _capture_analyzer(tvs, tvs.analyze_tvs)
        by_tv = {r["id"]: r for r in tv_out["records"]}
        self.assertEqual(by_tv["td_296645"]["f3"], "4K")
        self.assertEqual(by_tv["sh_193880"]["f3"], "4K")
        # After closing single missing_* cf=high loophole (missing_brightness caps at med), Sulpak TVs remain mostly med+high
        self.assertGreater(sum(1 for r in tv_out["records"] if r["st"] == "Sulpak.kz" and r["cf"] == "high"), 40)
        self.assertGreater(sum(1 for r in tv_out["records"] if r["st"] == "Sulpak.kz" and r["cf"] in ("high", "med")), 250)

        fr_out = _capture_analyzer(fridges, fridges.analyze_fridges)
        muxx_su = [r for r in fr_out["records"] if r["st"] == "Sulpak.kz" and "muxx" in r["n"].lower() and r["b1"]]
        self.assertGreaterEqual(len(muxx_su), 10)
        self.assertGreater(sum(1 for r in fr_out["records"] if r["st"] == "Technodom.kz" and r["cf"] == "high"), 80)

        vac_out = _capture_analyzer(vacuums, vacuums.analyze_vacuums)
        by_vac = {r["id"]: r for r in vac_out["records"]}
        for mid in ("su_619505", "su_619506", "su_619507"):
            self.assertFalse(by_vac[mid]["main"], mid)

        rv_out = _capture_analyzer(robot_vacuums, robot_vacuums.analyze_robot_vacuums)
        self.assertGreater(
            sum(1 for r in rv_out["records"] if r["st"] == "Sulpak.kz" and any(k == "Контейнеры" and "вода 0." in v for k, v in r["sp"])),
            50,
        )

        kt_out = _capture_analyzer(kettles, kettles.analyze_kettles)
        by_kt = {r["id"]: r for r in kt_out["records"]}
        for kid in ("su_621755", "sh_179170", "td_291095", "su_328278", "sh_144903", "su_498143"):
            self.assertFalse(by_kt[kid]["main"], kid)

        mg_out = _capture_analyzer(meat_grinders, meat_grinders.analyze_meat_grinders)
        self.assertGreater(sum(1 for r in mg_out["records"] if r["st"] == "Shop.kz" and r["cf"] == "high"), 25)

        sc, lbl, _ = mobile.score_soc("Unisoc Tiger T616", "Tablet", "Doogee")
        self.assertGreater(sc, 0)
        self.assertNotEqual(sc, 38.0)
        self.assertEqual(mobile.score_soc("Tiger T310", "Phone", "BQ")[1], "Unisoc T310")

        sp_out = _capture_analyzer(mobile, mobile.analyze_smartphones)
        by_sp = {r["id"]: r for r in sp_out["records"]}
        self.assertEqual([r["id"] for r in sp_out["records"] if "demo" in r["n"].lower()], [])
        self.assertIn("OLED", by_sp["su_636828"]["c2"])

        tb_out = _capture_analyzer(mobile, mobile.analyze_tablets)
        by_tb = {r["id"]: r for r in tb_out["records"]}
        self.assertTrue(by_tb["155283210"]["susp"])
        self.assertTrue(by_tb["183032842"]["susp"])

        lp_out = _capture_analyzer(laptops, laptops.analyze_laptops)
        by_lp = {r["id"]: r for r in lp_out["records"]}
        self.assertEqual([r["id"] for r in lp_out["records"] if "demo" in r["n"].lower()], [])
        self.assertEqual(by_lp["sh_195217"]["c1"], "Intel N150 · Intel Graphics")
        self.assertIn("Ryzen 7 250", by_lp["su_657707"]["c1"])
        self.assertGreaterEqual(by_lp["su_656590"]["s"][0], 70.0)
        self.assertGreaterEqual(by_lp["su_656590"]["s"][1], 38.0)


class TestDealsMatcherAndInfra(unittest.TestCase):
    def test_cross_store_deals_blocks_false_variants_and_keeps_exact_matches(self):
        # 1. Brand token exclusion (1STPLAYER)
        coolers_recs = [
            {"id": "a", "st": "Sulpak.kz", "b": "1STPLAYER", "n": "1STPLAYER FIREMOON M3-W COMBO 3в1", "p": 8404, "main": True, "susp": False, "dup": False, "s": [70]*8, "m1": 120, "m2": 0},
            {"id": "b", "st": "Kaspi.kz", "b": "1STPLAYER", "n": "1STPLAYER FR1 кулер для процессора", "p": 15000, "main": True, "susp": False, "dup": False, "s": [70]*8, "m1": 120, "m2": 0},
        ]
        self.assertEqual(build_studio.compute_cross_store_deals(coolers_recs, [1]*8, "coolers"), [])

        # 2. OEM vs BOX/WOF
        cpu_recs = [
            {"id": "a", "st": "DNS-Shop.kz", "b": "Intel", "n": "Процессор Intel Core i7-14700KF OEM", "p": 150000, "main": True, "susp": False, "dup": False, "s": [90]*8, "m1": 20, "m2": 0},
            {"id": "b", "st": "Kaspi.kz", "b": "Intel", "n": "Процессор Intel Core i7-14700KF WOF", "p": 240000, "main": True, "susp": False, "dup": False, "s": [90]*8, "m1": 20, "m2": 0},
        ]
        self.assertEqual(build_studio.compute_cross_store_deals(cpu_recs, [1]*8, "cpus"), [])

        # 3. Storage/RAM mismatch
        phone_recs = [
            {"id": "a", "st": "Sulpak.kz", "b": "Samsung", "n": "Samsung Galaxy Z Flip7 FE 8/128GB Black", "p": 469890, "main": True, "susp": False, "dup": False, "s": [80]*8, "m1": 87, "m2": 4000, "c3": "8 / 128 ГБ"},
            {"id": "b", "st": "Kaspi.kz", "b": "Samsung", "n": "Samsung Galaxy Z Flip7 FE 8/256GB Black", "p": 599990, "main": True, "susp": False, "dup": False, "s": [81]*8, "m1": 87, "m2": 4000, "c3": "8 / 256 ГБ"},
        ]
        self.assertEqual(build_studio.compute_cross_store_deals(phone_recs, [1]*8, "smartphones"), [])

        # 4. Evolve2 55 vs 75
        hp_recs = [
            {"id": "a", "st": "Sulpak.kz", "b": "Jabra", "n": "Гарнитура Jabra Evolve2 55 Link380c MS Stereo", "p": 90000, "main": True, "susp": False, "dup": False, "s": [75]*8, "m1": 18, "m2": 32},
            {"id": "b", "st": "Kaspi.kz", "b": "Jabra", "n": "Наушники Jabra Evolve2 75 Link380c MS Stereo", "p": 170000, "main": True, "susp": False, "dup": False, "s": [76]*8, "m1": 18, "m2": 32},
        ]
        self.assertEqual(build_studio.compute_cross_store_deals(hp_recs, [1]*8, "headphones"), [])

        # 5. Full MPN mismatch (>12 chars)
        ram_recs = [
            {"id": "a", "st": "DNS-Shop.kz", "b": "ADATA", "n": "ADATA XPG Lancer AX5U6000C3024G-DTLABRBK 48GB", "p": 100000, "main": True, "susp": False, "dup": False, "s": [85]*8, "m1": 48, "m2": 6000},
            {"id": "b", "st": "Kaspi.kz", "b": "ADATA", "n": "ADATA XPG Lancer AX5U6000C3024G-DTLABRWH 48GB", "p": 180000, "main": True, "susp": False, "dup": False, "s": [85]*8, "m1": 48, "m2": 6000},
        ]
        self.assertEqual(build_studio.compute_cross_store_deals(ram_recs, [1]*8, "ram"), [])

        # 6. Exact same phone across stores STILL matches
        ok_recs = [
            {"id": "a", "st": "Technodom.kz", "b": "HONOR", "n": "HONOR Magic7 Pro 512Gb Grey", "p": 499990, "main": True, "susp": False, "dup": False, "s": [90]*8, "m1": 92, "m2": 5850, "c3": "12 / 512 ГБ"},
            {"id": "b", "st": "Shop.kz", "b": "HONOR", "n": "HONOR Magic7 Pro 12 GB 512 GB Black", "p": 559990, "main": True, "susp": False, "dup": False, "s": [90]*8, "m1": 92, "m2": 5850, "c3": "12 / 512 ГБ"},
        ]
        deals = build_studio.compute_cross_store_deals(ok_recs, [1]*8, "smartphones")
        self.assertEqual(len(deals), 1)
        self.assertEqual(deals[0]["save_kzt"], 60000)

    def test_publish_validate_studio_checks_headers_redirects_perms_and_report_js(self):
        with tempfile.TemporaryDirectory() as tmp:
            studio = Path(tmp) / "studio"
            studio.mkdir()
            inline_js = "console.log(1);"
            good_hash = f"'sha256-{base64.b64encode(hashlib.sha256(inline_js.encode()).digest()).decode()}'"
            (studio / "index.html").write_text(
                f"<!doctype html><link rel='stylesheet' href='/assets/theme.css?v=0123456789'>"
                f"<link rel='stylesheet' href='/assets/app.css?v=0123456789'>"
                f"<script src='/assets/app.js?v=0123456789'></script>"
                f"<script>{inline_js}</script>",
                encoding="utf-8",
            )
            (studio / "_redirects").write_text("/gpus.html /gpus 301\n", encoding="utf-8")
            (studio / "_headers").write_text(f"/*\n  Content-Security-Policy: default-src 'self'; script-src 'self' {good_hash}\n", encoding="utf-8")
            (studio / "robots.txt").write_text("User-agent: *\nAllow: /\n", encoding="utf-8")
            (studio / "assets").mkdir()
            for a in publish.EXPECTED_ASSET_FILES:
                (studio / "assets" / a).write_text("/*ok*/", encoding="utf-8")
            (studio / "data" / "categories").mkdir(parents=True)
            (studio / "data" / "manifest.json").write_text(
                json.dumps({"asset_version": "0123456789", "category_count": 26, "categories": [{"slug": s} for s in publish.EXPECTED_CATEGORY_SLUGS]}),
                encoding="utf-8",
            )
            (studio / "data" / "methodology.json").write_text(
                json.dumps({s: {} for s in publish.EXPECTED_CATEGORY_SLUGS}),
                encoding="utf-8",
            )
            for s in publish.EXPECTED_CATEGORY_SLUGS:
                (studio / "data" / "categories" / f"{s}.json").write_text("{}", encoding="utf-8")
            (studio / "functions" / "api").mkdir(parents=True)
            cats_js = json.dumps(list(publish.EXPECTED_CATEGORY_SLUGS))
            (studio / "functions" / "api" / "report.js").write_text(f"const ALLOWED_CATEGORIES = new Set({cats_js});\n", encoding="utf-8")
            for p in studio.rglob("*"):
                if p.is_file():
                    p.chmod(0o644)

            publish.validate_studio_dir(studio, exact_0644=True)

            # Non-0o644 permission rejected in strict mode
            (studio / "robots.txt").chmod(0o664)
            with self.assertRaisesRegex(ValueError, "non-0o644"):
                publish.validate_studio_dir(studio, exact_0644=True)
            (studio / "robots.txt").chmod(0o644)

            # World-writable / non-readable / executable rejected even in default mode
            (studio / "robots.txt").chmod(0o600)
            with self.assertRaisesRegex(ValueError, "non-0o644"):
                publish.validate_studio_dir(studio)
            (studio / "robots.txt").chmod(0o644)

            # Bad redirect
            (studio / "_redirects").write_text("/index.html / 301\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Forbidden redirect"):
                publish.validate_studio_dir(studio)
            (studio / "_redirects").write_text("/gpus.html /gpus 301\n", encoding="utf-8")

            # unsafe-inline in script-src
            (studio / "_headers").write_text(f"/*\n  Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline' {good_hash}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unsafe-inline"):
                publish.validate_studio_dir(studio)
            (studio / "_headers").write_text(f"/*\n  Content-Security-Policy: default-src 'self'; script-src 'self' {good_hash}\n", encoding="utf-8")

            # ALLOWED_CATEGORIES mismatch
            (studio / "functions" / "api" / "report.js").write_text('const ALLOWED_CATEGORIES = new Set(["monitors"]);\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "ALLOWED_CATEGORIES mismatch"):
                publish.validate_studio_dir(studio)

    def test_serve_origin_options_type_validation_and_chunked(self):
        with tempfile.TemporaryDirectory() as tmp:
            studio = Path(tmp) / "studio"
            studio.mkdir()
            (studio / "index.html").write_text("<!doctype html><html>ok</html>", encoding="utf-8")
            with serve.start_studio_server(studio) as base_url:
                host_port = base_url.replace("http://", "")
                host, port_s = host_port.split(":")
                conn = http.client.HTTPConnection(host, int(port_s), timeout=5)
                try:
                    # Forbidden origin -> 403
                    conn.request("OPTIONS", "/api/report", headers={"Origin": "https://evil.example"})
                    resp = conn.getresponse()
                    resp.read()
                    self.assertEqual(resp.status, 403)

                    # Allowed origin OPTIONS -> 204
                    conn.request("OPTIONS", "/api/report", headers={"Origin": "https://pareto.showalove.ru"})
                    resp = conn.getresponse()
                    resp.read()
                    self.assertEqual(resp.status, 204)

                    # Non-string field -> 400
                    bad_body = json.dumps({"category": "gpus", "item_id": 123, "item_title": "X", "reason": "other"}).encode()
                    conn.request("POST", "/api/report", body=bad_body, headers={"Content-Type": "application/json", "Origin": "https://pareto.showalove.ru"})
                    resp = conn.getresponse()
                    resp.read()
                    self.assertEqual(resp.status, 400)

                    # Chunked valid payload -> 201
                    payload = json.dumps({"category": "gpus", "item_id": "1", "item_title": "RTX", "reason": "other", "page_url": "https://pareto.showalove.ru/gpus"}).encode()
                    chunked = f"{len(payload):x}\r\n".encode() + payload + b"\r\n0\r\n\r\n"
                    conn.putrequest("POST", "/api/report")
                    conn.putheader("Content-Type", "application/json")
                    conn.putheader("Transfer-Encoding", "chunked")
                    conn.putheader("Origin", "https://pareto.showalove.ru")
                    conn.endheaders()
                    conn.send(chunked)
                    resp = conn.getresponse()
                    data = json.loads(resp.read().decode())
                    self.assertEqual(resp.status, 201)
                    self.assertTrue(data["ok"])
                finally:
                    conn.close()

    def test_report_js_keeps_honeypot_400_adds_get_405_and_page_url_check(self):
        txt = Path("web/functions/api/report.js").read_text(encoding="utf-8")
        self.assertIn("export function onRequestGet()", txt)
        self.assertIn("405", txt)
        self.assertIn("invalid_page_url", txt)
        self.assertIn('error: "invalid_request" }, 400', txt)


if __name__ == "__main__":
    unittest.main()

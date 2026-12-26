"""Regression tests for Wave 2 critical audit fixes (data purity, Deal Radar, cache-busting, serve.py, publish.py)."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlsplit

import build_studio
import publish
from serve import start_studio_server


def _req(base_url: str, method: str, target: str, body: bytes | None = None, headers: dict[str, str] | None = None):
    p = urlsplit(base_url)
    conn = http.client.HTTPConnection(p.hostname, p.port, timeout=10)
    try:
        hdrs = dict(headers or {})
        if body is not None:
            hdrs.setdefault("Content-Length", str(len(body)))
        conn.request(method, target, body=body, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, data
    finally:
        conn.close()


class TestAuditWave2Fixes(unittest.TestCase):
    def test_deal_radar_blocks_wave2_false_matches(self):
        def rec(rid, brand, title, price, st="DNS-Shop.kz", idx=70.0, **kw):
            base = {"id": rid, "b": brand, "n": title, "p": price, "st": st, "_idx": idx, "m1": 0, "m2": 0, "f1": "", "f2": "", "b1": False, "b2": False}
            base.update(kw)
            return base

        # Live mice false pair: numeric hyphenated Logitech MPNs
        self.assertFalse(build_studio._deals_compatible(
            rec("1", "Logitech", "Logitech G305X Superlight Black (910-007739)", 35000),
            rec("2", "Logitech", "Logitech G305X Superlight (910-007747)", 40000, "Kaspi.kz"),
            "mice",
        ))
        # Kaspi "8 ГБ/256 ГБ" vs "12/256"
        self.assertFalse(build_studio._deals_compatible(
            rec("1", "Xiaomi", "Redmi Note 14 Pro 8 ГБ/256 ГБ", 120000),
            rec("2", "Xiaomi", "Redmi Note 14 Pro 12/256GB", 140000, "Kaspi.kz"),
            "smartphones",
        ))
        # RAM kit split: 2x16GB vs 1x32GB
        self.assertFalse(build_studio._deals_compatible(
            rec("1", "Kingston", "Kingston Fury KF560C30-32 2x16GB", 60000),
            rec("2", "Kingston", "Kingston Fury KF560C30-32 1x32GB", 70000, "Kaspi.kz"),
            "ram",
        ))
        # Pack count: 2 шт vs 1 шт
        self.assertFalse(build_studio._deals_compatible(
            rec("1", "TP-Link", "TP-Link Deco X50 2 шт", 90000),
            rec("2", "TP-Link", "TP-Link Deco X50 1 шт", 50000, "Kaspi.kz"),
            "cases",
        ))
        # Connectivity f2 guard (wired vs wireless headset)
        self.assertFalse(build_studio._deals_compatible(
            rec("1", "HyperX", "HyperX Cloud II", 30000, f2="Проводные"),
            rec("2", "HyperX", "HyperX Cloud II Wireless", 55000, "Kaspi.kz", f2="Беспроводные"),
            "headphones",
        ))
        # Cellular b2 guard on tablets
        self.assertFalse(build_studio._deals_compatible(
            rec("1", "Samsung", "Galaxy Tab S9 Wi-Fi 128GB", 280000, b2=False),
            rec("2", "Samsung", "Galaxy Tab S9 5G 128GB", 350000, "Kaspi.kz", b2=True),
            "tablets",
        ))
        # Shared long MPN cannot mask OLED vs IPS panel conflict
        self.assertFalse(build_studio._deals_compatible(
            rec("1", "LG", "LG UltraGear 27GS95QE-B OLED 240Hz", 350000),
            rec("2", "LG", "LG UltraGear 27GS95QE-B IPS 240Hz", 200000, "Kaspi.kz"),
            "monitors",
        ))
        # Version token v1 vs omitted
        self.assertFalse(build_studio._deals_compatible(
            rec("1", "DeepCool", "DeepCool AK400 V1", 15000),
            rec("2", "DeepCool", "DeepCool AK400", 19000, "Kaspi.kz"),
            "coolers",
        ))

    def test_version_js_imports_and_index_html_edge_cases(self):
        js = (
            'import { a } from "./utils.js";\n'
            "import './side.mjs';\n"
            'import { b } from "../shared.js";\n'
            'const m = import("./category.js");\n'
        )
        out = build_studio._version_js_imports(js, "abcdef1234")
        self.assertIn('from "./utils.js?v=abcdef1234"', out)
        self.assertIn("import './side.mjs?v=abcdef1234'", out)
        self.assertIn('from "../shared.js?v=abcdef1234"', out)
        self.assertIn('import("./category.js?v=abcdef1234")', out)

        html = "<link rel='stylesheet' href='/assets/app.css'><script src=\"/assets/app.js\"></script>"
        hout = build_studio._version_index_html(html, "abcdef1234")
        self.assertIn("href='/assets/app.css?v=abcdef1234'", hout)
        self.assertIn('src="/assets/app.js?v=abcdef1234"', hout)

    def test_serve_py_api_methods_and_empty_body_parity(self):
        studio = Path("studio")
        with start_studio_server(studio) as base_url:
            for method in ("GET", "HEAD", "PUT", "DELETE", "PATCH"):
                st, hdrs, _ = _req(base_url, method, "/api/report")
                self.assertEqual(st, 405, f"{method} /api/report expected 405, got {st}")
                self.assertIn("POST", hdrs.get("allow", ""))
            st_unk, _, _ = _req(base_url, "GET", "/api/nonexistent")
            self.assertEqual(st_unk, 404)
            st_emp, _, body = _req(base_url, "POST", "/api/report", body=b"", headers={"Content-Type": "application/json"})
            self.assertEqual(st_emp, 400)
            self.assertIn(b"empty_body", body)

    def test_manifest_data_version_and_publish_validation_fail_closed(self):
        manifest = json.loads(Path("studio/data/manifest.json").read_text(encoding="utf-8"))
        self.assertRegex(manifest.get("data_version", ""), r"^[0-9a-f]{10}$")
        self.assertRegex(manifest.get("asset_version", ""), r"^[0-9a-f]{10}$")

        # Validate built studio passes strict checks
        publish.validate_studio_dir("studio", exact_0644=True)

        # Ensure app.js collapses double-slash paths and versions data fetches
        app_js = Path("web/assets/app.js").read_text(encoding="utf-8")
        self.assertIn('path = "/" + path.replace(/^\\/+/, "");', app_js)
        self.assertIn('cache: "no-cache"', app_js)
        self.assertIn("dataVersionQuery()", app_js)

        # Ensure icons.js uses Object.hasOwn
        icons_js = Path("web/assets/icons.js").read_text(encoding="utf-8")
        self.assertIn("Object.hasOwn(SVG_PATHS, name)", icons_js)

        # Ensure report.js uses streaming bounded read + atomic rate limit + Retry-After + strict number price
        rep_js = Path("web/functions/api/report.js").read_text(encoding="utf-8")
        self.assertIn("readBoundedText", rep_js)
        self.assertIn("export function onRequest(", rep_js)
        self.assertIn('"Retry-After": "10"', rep_js)
        self.assertIn('typeof body.price === "number"', rep_js)
        self.assertIn("Content-Security-Policy", rep_js)

        # Ensure app.css uses green-ink for .report-status.ok and no undefined --amber-soft/--amber-border
        app_css = Path("web/assets/app.css").read_text(encoding="utf-8")
        self.assertIn(".report-status.ok { color: var(--green-ink); }", app_css)
        self.assertNotIn("--amber-soft", app_css)
        self.assertNotIn("--amber-border", app_css)


if __name__ == "__main__":
    unittest.main()

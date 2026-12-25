import csv
import json
from pathlib import Path
import tempfile
import unittest

from global_monitors import (
    PRESETS,
    _safe_json_for_script,
    analyze_global_monitors,
    build_global_monitors_dashboard,
    export_global_monitors_json,
    filter_global_monitors_for_preset,
    parse_buildcores_monitor,
    parse_kaspi_monitor,
)


def _sample_open_db_monitors() -> list[dict]:
    return [
        # Modern QD-OLED 4K 240Hz with structured display_inputs
        {
            "opendb_id": "oled-1",
            "screen_size": 31.5,
            "resolution": {"horizontalRes": 3840, "verticalRes": 2160},
            "refresh_rate": 240,
            "panel_type": "QD-OLED",
            "response_time": 0.03,
            "aspect_ratio": "16:9",
            "max_brightness": 1000,
            "hdr": "DisplayHDR True Black 400",
            "adaptive_sync": "G-Sync Compatible, FreeSync Premium Pro",
            "display_inputs": [
                {"connector": "displayport", "version_label": "2.1a", "mode_claims": [{"refresh_rate": 240, "hdr": "supported"}]},
                {"connector": "hdmi", "version_label": "2.1"},
                {"connector": "usb-c", "version_label": "90W PD"},
            ],
            "metadata": {"name": "ASUS ROG Swift OLED PG32UCDM", "manufacturer": "ASUS", "part_numbers": ["PG32UCDM"]},
            "identifiers": {"identifiers": [{"type": "mpn", "value": "PG32UCDM"}, {"type": "ean", "value": "4711387412345"}]},
        },
        # Exact duplicate by MPN (lower completeness) -> must deduplicate cleanly
        {
            "opendb_id": "oled-1-dup",
            "screen_size": 31.5,
            "resolution": {"horizontalRes": 3840, "verticalRes": 2160},
            "refresh_rate": 240,
            "panel_type": "QD-OLED",
            "metadata": {"name": "ASUS PG32UCDM Duplicate", "manufacturer": "ASUS", "part_numbers": ["PG32UCDM"]},
        },
        # Legacy connectors format: 27" 1440p 180Hz IPS office/gaming monitor
        {
            "opendb_id": "ips-1",
            "screen_size": 27,
            "resolution": {"horizontalRes": 2560, "verticalRes": 1440},
            "refresh_rate": 180,
            "panel_type": "Fast IPS",
            "response_time": 1,
            "aspect_ratio": "16:9",
            "connectors": "2 x HDMI 2.0 1 x DisplayPort 1.4 1 x USB Type-C",
            "max_brightness": 400,
            "hdr": "HDR400",
            "adaptive_sync": "FreeSync",
            "metadata": {"name": "Dell G2724D 27\" 1440p IPS", "manufacturer": "Dell", "part_numbers": ["G2724D"]},
        },
        # Ultrawide 34" VA 165Hz
        {
            "opendb_id": "uw-1",
            "screen_size": 34,
            "resolution": {"horizontalRes": 3440, "verticalRes": 1440},
            "refresh_rate": 165,
            "panel_type": "VA",
            "response_time": 1,
            "aspect_ratio": "21:9",
            "curved": True,
            "connectors": "2 x HDMI 2.0 2 x DisplayPort 1.4",
            "max_brightness": 350,
            "adaptive_sync": "FreeSync Premium",
            "metadata": {"name": "Gigabyte G34WQC A 34\" Curved", "manufacturer": "Gigabyte", "part_numbers": ["G34WQC-A"]},
        },
        # Esports 24.5" 360Hz TN
        {
            "opendb_id": "tn-360",
            "screen_size": 24.5,
            "resolution": {"horizontalRes": 1920, "verticalRes": 1080},
            "refresh_rate": 360,
            "panel_type": "TN",
            "response_time": 0.5,
            "aspect_ratio": "16:9",
            "connectors": "3 x HDMI 2.0 1 x DisplayPort 1.4",
            "max_brightness": 320,
            "metadata": {"name": "BenQ ZOWIE XL2566K 24.5\" 360Hz", "manufacturer": "BenQ", "part_numbers": ["XL2566K"]},
        },
        # Broken incomplete record (missing resolution) -> skipped
        {
            "opendb_id": "bad-1",
            "screen_size": 27,
            "metadata": {"name": "Broken Monitor Without Res", "manufacturer": "Unknown"},
        },
    ]


class TestGlobalMonitors(unittest.TestCase):
    def test_parse_both_structured_and_legacy_connectors_and_usd_match(self):
        usd = {"tok:pg32ucdm": 1199.0, "tok:g2724d": 199.0}
        rec = parse_buildcores_monitor(_sample_open_db_monitors()[0], usd_lookup=usd)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["panel"], "QD-OLED")
        self.assertEqual(rec["res"], "4K UHD")
        self.assertEqual(rec["pu"], 1199)
        self.assertTrue(rec["dp21"])
        self.assertTrue(rec["h21"])
        self.assertTrue(rec["usbc"])
        self.assertIn("kaspi.kz/shop/search/?text=ASUS%20PG32UCDM", rec["ku"])
        self.assertNotIn("HDMI HDMI", rec["c4"])
        self.assertGreater(rec["ppi"], 135)

        rec_ips = parse_buildcores_monitor(_sample_open_db_monitors()[2], usd_lookup=usd)
        self.assertEqual(rec_ips["panel"], "Fast/Nano IPS")
        self.assertEqual(rec_ips["pu"], 199)
        self.assertTrue(rec_ips["usbc"])
        self.assertFalse(rec_ips["dp21"])

    def test_hex_mpn_filtered_ean_dedup_and_clean_ports(self):
        raw = [
            {
                "opendb_id": "s1", "screen_size": 27, "resolution": {"horizontalRes": 2560, "verticalRes": 1440},
                "refresh_rate": 500, "panel_type": "QD-OLED", "response_time": 0.03,
                "display_inputs": [{"connector": "hdmi", "version_label": "HDMI 2.1"}, {"connector": "usb_c", "version_label": "USB-C 90W"}],
                "metadata": {"name": "Samsung Odyssey OLED G6 G60SF 27\"", "manufacturer": "Samsung", "part_numbers": ["8285f8c77e54ce1a"]},
                "identifiers": {"identifiers": [{"type": "ean", "value": "0198957119378"}]},
            },
            {
                "opendb_id": "s2", "screen_size": 27, "resolution": {"horizontalRes": 2560, "verticalRes": 1440},
                "refresh_rate": 500, "panel_type": "QD-OLED",
                "metadata": {"name": "Samsung Odyssey OLED G6 G60SF Dup", "manufacturer": "Samsung", "part_numbers": ["be5a0d371ea5f185"]},
                "identifiers": {"identifiers": [{"type": "ean", "value": "0198957119378"}]},
            },
        ]
        recs, meta = analyze_global_monitors(raw, kaspi_csv=None, kaspi_raw=None)
        self.assertEqual(meta["clean_total"], 1)
        self.assertEqual(meta["duplicates_removed"], 1)
        self.assertEqual(recs[0]["mpn"], "")
        self.assertTrue(recs[0]["usbc"])
        self.assertNotIn("HDMI HDMI", recs[0]["c4"])
        self.assertIn("Samsung%20G60SF", recs[0]["ku"])

    def test_analyze_deduplicates_skips_broken_and_enforces_all_presets(self):
        usd = {"tok:pg32ucdm": 1199.0, "tok:g2724d": 199.0, "tok:xl2566k": 599.0}
        records, meta = analyze_global_monitors(
            _sample_open_db_monitors(), usd_lookup=usd, kaspi_csv=None, kaspi_raw=None
        )
        self.assertEqual(meta["skipped_incomplete"], 1)
        self.assertEqual(meta["duplicates_removed"], 1)
        self.assertEqual(meta["clean_total"], 4)
        self.assertEqual(meta["priced_usd_count"], 3)
        self.assertGreaterEqual(meta["pareto_usd_count"], 2)

        # Verify hard preset constraints
        by_id = {p["id"]: p for p in PRESETS}
        esports = filter_global_monitors_for_preset(records, by_id["esports"])
        self.assertTrue(all(r["hz"] >= 240 and r["rt"] <= 1.5 for r in esports))

        oled = filter_global_monitors_for_preset(records, by_id["oled"])
        self.assertEqual([r["mpn"] for r in oled], ["PG32UCDM"])

        code = filter_global_monitors_for_preset(records, by_id["code"])
        self.assertTrue(all(r["ppi"] >= 105 and r["w"] >= 2560 and r["panel"] not in ("TN", "VA") for r in code))

        uw = filter_global_monitors_for_preset(records, by_id["ultrawide"])
        self.assertEqual([r["mpn"] for r in uw], ["G34WQC-A"])

    def test_kaspi_merge_enriches_matched_adds_chinese_and_guards_hz_mismatch(self):
        open_db = _sample_open_db_monitors() + [
            # Xiaomi A24i 2026 (144 Hz) — must NOT falsely merge with older 100 Hz Kaspi A24i
            {
                "opendb_id": "xiaomi-a24i-2026",
                "screen_size": 23.8,
                "resolution": {"horizontalRes": 1920, "verticalRes": 1080},
                "refresh_rate": 144,
                "panel_type": "IPS",
                "response_time": 6,
                "metadata": {"name": "Xiaomi A24i 2026 23.8\" 144Hz", "manufacturer": "Xiaomi", "part_numbers": ["A24I"]},
            }
        ]
        kaspi_rows = [
            # 1. Exact physical match with Dell G2724D (uppercase brand DELL -> canonical Dell, src="both")
            {
                "id": "k1", "name": '27" DELL G2724D черный', "brand": "DELL", "url": "https://kaspi.kz/shop/p/dell-g2724d-1/",
                "price": 129990, "device_class": "desktop", "is_suspicious": False, "is_duplicate": False,
                "diagonal_inch": 27.0, "resolution": "2560x1440", "refresh_rate_hz": 180,
                "matrix_type": "IPS", "matrix_sub": "Fast IPS", "response_time_ms": 1.0,
                "brightness_cdm2": 400, "ports": "DisplayPort, HDMI", "has_usbc": False,
                "curved": False, "psu_type": "Встроенный", "rating": 4.9, "reviews_count": 42,
            },
            # 2. Same model token A24i but 100 Hz vs 144 Hz -> must NOT falsely merge!
            {
                "id": "k2", "name": '23.8" Xiaomi A24i черный', "brand": "Xiaomi", "url": "https://kaspi.kz/shop/p/xiaomi-a24i-2/",
                "price": 49990, "device_class": "desktop", "is_suspicious": False, "is_duplicate": False,
                "diagonal_inch": 23.8, "resolution": "1920x1080", "refresh_rate_hz": 100,
                "matrix_type": "IPS", "matrix_sub": "IPS", "response_time_ms": 6.0,
                "brightness_cdm2": 250, "ports": "HDMI, DisplayPort", "has_usbc": False,
                "curved": False, "psu_type": "Внешний", "rating": 4.8, "reviews_count": 150,
            },
            # 3. Chinese Mini-LED monitor absent from Open DB (uppercase brand TITAN ARMY -> canonical Titan Army)
            {
                "id": "k3", "name": '27" TITAN ARMY P275MR черный', "brand": "TITAN ARMY", "url": "https://kaspi.kz/shop/p/titan-p275mr-3/",
                "price": 135581, "device_class": "desktop", "is_suspicious": False, "is_duplicate": False,
                "diagonal_inch": 27.0, "resolution": "2560x1440", "refresh_rate_hz": 180,
                "matrix_type": "Mini-LED", "matrix_sub": "Mini-LED IPS", "response_time_ms": 1.0,
                "brightness_cdm2": 1000, "ports": "HDMI 2.0, DisplayPort 1.4", "has_usbc": False,
                "curved": False, "psu_type": "Внешний", "rating": 5.0, "reviews_count": 12,
            },
            # 4. Chinese budget monitor Sanc -> src="kaspi"
            {
                "id": "k4", "name": '23.8" Sanc M2453FXG черный', "brand": "Sanc", "url": "https://kaspi.kz/shop/p/sanc-m2453fxg-4/",
                "price": 41389, "device_class": "desktop", "is_suspicious": False, "is_duplicate": False,
                "diagonal_inch": 23.8, "resolution": "1920x1080", "refresh_rate_hz": 144,
                "matrix_type": "IPS", "matrix_sub": "IPS", "response_time_ms": 1.0,
                "brightness_cdm2": 300, "ports": "HDMI, DisplayPort", "has_usbc": False,
                "curved": False, "psu_type": "Внешний", "rating": 4.9, "reviews_count": 25,
            },
            # 5. Excluded rows: suspicious, duplicate, and portable
            {
                "id": "k_bad1", "name": '27" Scam OLED', "brand": "NoName", "url": "https://kaspi.kz/shop/p/scam-5/",
                "price": 15000, "device_class": "desktop", "is_suspicious": True, "is_duplicate": False,
                "diagonal_inch": 27.0, "resolution": "3840x2160", "refresh_rate_hz": 240,
                "matrix_type": "OLED", "matrix_sub": "OLED", "response_time_ms": 0.03,
                "brightness_cdm2": 1000, "ports": "HDMI", "has_usbc": False,
                "curved": False, "psu_type": "", "rating": 0, "reviews_count": 0,
            },
            {
                "id": "k_bad2", "name": '15.6" Portable Monitor', "brand": "Sibolan", "url": "https://kaspi.kz/shop/p/port-6/",
                "price": 55000, "device_class": "portable", "is_suspicious": False, "is_duplicate": False,
                "diagonal_inch": 15.6, "resolution": "1920x1080", "refresh_rate_hz": 60,
                "matrix_type": "IPS", "matrix_sub": "IPS", "response_time_ms": 5.0,
                "brightness_cdm2": 300, "ports": "USB-C", "has_usbc": True,
                "curved": False, "psu_type": "", "rating": 4.7, "reviews_count": 5,
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            csv_p = Path(td) / "kaspi.csv"
            raw_p = Path(td) / "kaspi.jsonl"
            with open(csv_p, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(kaspi_rows[0].keys()))
                w.writeheader()
                w.writerows(kaspi_rows)
            raw_p.write_text(json.dumps({"id": "k3", "additionally_raw": "DisplayHDR 1000", "sync_tech_raw": "FreeSync"}) + "\n", encoding="utf-8")

            records, meta = analyze_global_monitors(
                open_db,
                usd_lookup={"tok:pg32ucdm": 1199.0, "tok:g2724d": 199.0},
                kaspi_csv=csv_p,
                kaspi_raw=raw_p,
            )

        self.assertEqual(meta["matched_both_count"], 1)
        self.assertEqual(meta["kaspi_only_count"], 3)  # Xiaomi 100Hz, Titan Army, Sanc (scam & portable excluded!)
        self.assertEqual(meta["global_only_count"], 4)  # PG32UCDM, G34WQC, XL2566K, Xiaomi A24i 144Hz
        self.assertGreaterEqual(meta["pareto_kzt_count"], 2)

        by_id = {r["id"]: r for r in records}
        # Dell G2724D enriched to "both", preserves Open DB USB-C spec + gets Kaspi KZT price & PSU
        dell = by_id["ips-1"]
        self.assertEqual(dell["src"], "both")
        self.assertEqual(dell["b"], "Dell")
        self.assertEqual(dell["pk"], 129990)
        self.assertEqual(dell["psu"], "Встроенный")
        self.assertEqual(dell["rev"], 42)
        self.assertTrue(dell["usbc"])
        self.assertEqual(dell["ku"], "https://kaspi.kz/shop/p/dell-g2724d-1/")

        # Xiaomi 144Hz did NOT falsely absorb 100Hz Kaspi card
        self.assertEqual(by_id["xiaomi-a24i-2026"]["src"], "global")
        self.assertIsNone(by_id["xiaomi-a24i-2026"]["pk"])
        self.assertEqual(by_id["kaspi_k2"]["src"], "kaspi")
        self.assertEqual(by_id["kaspi_k2"]["hz"], 100)

        # Titan Army canonical brand + Mini-LED HDR1000 parsed onto exact same scale
        ta = by_id["kaspi_k3"]
        self.assertEqual(ta["b"], "Titan Army")
        self.assertEqual(ta["panel"], "Mini-LED")
        self.assertEqual(ta["src"], "kaspi")
        self.assertTrue(ta["par_k"])
        self.assertGreater(ta["idx"], by_id["kaspi_k4"]["idx"])

    def test_dashboard_html_generation(self):
        records, meta = analyze_global_monitors(
            _sample_open_db_monitors(), usd_lookup={"tok:pg32ucdm": 1199.0}, kaspi_csv=None, kaspi_raw=None
        )
        with tempfile.TemporaryDirectory() as td:
            out_compat = build_global_monitors_dashboard(records, meta, out_path=Path(td) / "global_monitors.json")
            out_direct = export_global_monitors_json(records, meta, out_path=Path(td) / "gm_direct.json")
            self.assertTrue(out_compat.exists())
            self.assertTrue(out_direct.exists())
            raw_text = out_compat.read_text(encoding="utf-8")
            self.assertEqual(raw_text, out_direct.read_text(encoding="utf-8"))
            self.assertLess(len(raw_text.encode("utf-8")), 3_500_000)
            self.assertTrue(raw_text.startswith("{"))
            self.assertNotIn("<script", raw_text.lower())

            payload = json.loads(raw_text)
            for key in ("meta", "presets", "score_labels", "methodology", "records"):
                self.assertIn(key, payload)
            self.assertEqual(payload["meta"]["clean_total"], len(payload["records"]))
            self.assertEqual(len(payload["score_labels"]), 8)
            self.assertEqual(len(payload["methodology"]["criteria"]), 8)
            self.assertGreaterEqual(len(payload["presets"]), 4)
            self.assertTrue(any("PG32UCDM" in r["n"] for r in payload["records"]))

        # Verify SPA module retains dashboard views & interactive builders
        gm_js = Path("web/assets/monitors-db.js").read_text(encoding="utf-8")
        for token in (
            "sourceBar",
            "selPsu",
            "vizTabs",
            "pane_heatmap",
            "pane_ladder",
            "pane_scale",
            "buildRadarSVG",
            "buildScaleSVG",
            "findSmartAlternatives",
        ):
            self.assertIn(token, gm_js, f"Missing {token} in web/assets/monitors-db.js")

    def test_panel_classification_avoids_philips_ips_and_va1903h_va(self):
        philips_va = {
            "opendb_id": "ph-va", "screen_size": 42.5, "resolution": {"horizontalRes": 3840, "verticalRes": 2160},
            "refresh_rate": 60, "panel_type": "VA",
            "metadata": {"name": "Philips 439P1 42.5\" 4K 60Hz VA Monitor", "manufacturer": "Philips", "part_numbers": ["439P1/00"]},
        }
        vs_tn = {
            "opendb_id": "vs-tn", "screen_size": 18.5, "resolution": {"horizontalRes": 1366, "verticalRes": 768},
            "refresh_rate": 60, "panel_type": "TN",
            "metadata": {"name": "ViewSonic VA1903H 18.5\" Value Line Monitor", "manufacturer": "ViewSonic", "part_numbers": ["VA1903H"]},
        }
        r_ph = parse_buildcores_monitor(philips_va)
        r_vs = parse_buildcores_monitor(vs_tn)
        self.assertEqual(r_ph["panel"], "VA")
        self.assertEqual(r_vs["panel"], "TN")

    def test_short_mpn_never_deletes_different_physical_monitors(self):
        raw = [
            {
                "opendb_id": "p1", "screen_size": 27, "resolution": {"horizontalRes": 2560, "verticalRes": 1440},
                "refresh_rate": 165, "panel_type": "IPS",
                "metadata": {"name": "Philips 27M1N", "manufacturer": "Philips", "part_numbers": ["00"]},
            },
            {
                "opendb_id": "p2", "screen_size": 34, "resolution": {"horizontalRes": 3440, "verticalRes": 1440},
                "refresh_rate": 175, "panel_type": "QD-OLED",
                "metadata": {"name": "Philips Evnia 34M2C6500 QD-OLED", "manufacturer": "Philips", "part_numbers": ["00"]},
            },
        ]
        recs, meta = analyze_global_monitors(raw, kaspi_csv=None, kaspi_raw=None)
        self.assertEqual(meta["clean_total"], 2)
        self.assertEqual(meta["duplicates_removed"], 0)

    def test_strict_usd_matching_rejects_mismatched_res_or_panel(self):
        usd_lookup = {
            "tok:ex2710u": [
                {"price": 270.0, "brand": "benq", "diag": 27.0, "w": 2560, "h": 1440, "hz": 165, "is_oled": False, "name_k": "benqex2710q"},
                {"price": 799.0, "brand": "benq", "diag": 27.0, "w": 3840, "h": 2160, "hz": 144, "is_oled": False, "name_k": "benqex2710u"},
            ],
            "tok:321cup": [
                {"price": 390.0, "brand": "msi", "diag": 31.5, "w": 3840, "h": 2160, "hz": 160, "is_oled": False, "name_k": "msimag321cup"},
            ],
        }
        benq_4k = {
            "opendb_id": "bq", "screen_size": 27, "resolution": {"horizontalRes": 3840, "verticalRes": 2160},
            "refresh_rate": 144, "panel_type": "IPS",
            "metadata": {"name": "BenQ MOBIUZ EX2710U", "manufacturer": "BenQ", "part_numbers": ["EX2710U"]},
        }
        msi_oled = {
            "opendb_id": "ms", "screen_size": 31.5, "resolution": {"horizontalRes": 3840, "verticalRes": 2160},
            "refresh_rate": 165, "panel_type": "QD-OLED",
            "metadata": {"name": "MSI MAG 321CUP QD-OLED", "manufacturer": "MSI", "part_numbers": ["321CUP"]},
        }
        self.assertEqual(parse_buildcores_monitor(benq_4k, usd_lookup=usd_lookup)["pu"], 799)
        self.assertIsNone(parse_buildcores_monitor(msi_oled, usd_lookup=usd_lookup)["pu"])

    def test_xss_script_breakout_escaped_and_ui_fixes_present(self):
        evil = _sample_open_db_monitors()[0]
        evil["metadata"]["name"] = "ASUS PG32UCDM </script><script>alert(1)</script>"
        records, meta = analyze_global_monitors([evil], kaspi_csv=None, kaspi_raw=None)
        with tempfile.TemporaryDirectory() as td:
            out = export_global_monitors_json(records, meta, out_path=Path(td) / "evil.json")
            raw_json = out.read_text(encoding="utf-8")
            # Output is pure valid JSON (no HTML shell / unescaped structure corruption)
            self.assertTrue(raw_json.startswith("{"))
            parsed = json.loads(raw_json)
            self.assertEqual(parsed["records"][0]["n"], evil["metadata"]["name"])
            self.assertEqual(len(parsed["records"]), 1)

        escaped_inline = _safe_json_for_script({"n": evil["metadata"]["name"]})
        self.assertNotIn("</script><script>alert(1)", escaped_inline)
        self.assertIn("\\u003c/script\\u003e", escaped_inline)

        # Verify P0 UI/XSS fixes retained in SPA JS modules
        gm_js = Path("web/assets/monitors-db.js").read_text(encoding="utf-8")
        utils_js = Path("web/assets/utils.js").read_text(encoding="utf-8")

        for token in (
            "FHD 1080p",
            "function heatmapResBucket(d)",
            "buildRadarSVG",
            "buildScaleSVG",
            "findSmartAlternatives",
            "cmdPaletteModal",
            "+ ((a.pk || 9e8) - (b.pk || 9e8)) / 50000",
        ):
            self.assertIn(token, gm_js, f"Missing {token} in web/assets/monitors-db.js")

        for token in ("export function safeUrl(u)", "export function csvCell(v)", "cmdPaletteModal"):
            self.assertIn(token, utils_js, f"Missing {token} in web/assets/utils.js")


if __name__ == "__main__":
    unittest.main()

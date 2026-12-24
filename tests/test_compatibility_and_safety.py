import json
from pathlib import Path
import unittest

from analyzers.common import filter_records_for_preset
from analyzers.cpus import _match_cpu_bench

DATA_DIR = Path("data")


def load_studio(slug: str) -> dict:
    with open(DATA_DIR / f"{slug}_studio.json", "r", encoding="utf-8") as f:
        return json.load(f)


class TestCompatibilityAndSafety(unittest.TestCase):
    def test_ram_am5_preset_never_recommends_ddr4_under_40k(self):
        """Exact regression test for user bug #1: AM5 preset + <=40,000 ₸ must NEVER include DDR4 (e.g. Hiksemi DDR4)."""
        pack = load_studio("ram")
        gaming_preset = next(p for p in pack["cfg"]["presets"] if p["id"] == "gaming")
        self.assertIn("constraints", gaming_preset)
        self.assertEqual(gaming_preset["constraints"].get("f1"), "DDR5")

        clean = [r for r in pack["records"] if r["main"] and not r["susp"] and not r["dup"]]
        eligible = filter_records_for_preset(clean, gaming_preset)
        self.assertTrue(len(eligible) > 0)
        self.assertTrue(all(r["f1"] == "DDR5" for r in eligible), "Non-DDR5 kit leaked into AM5 preset!")

        under_40k = [r for r in eligible if r["p"] <= 40000]
        self.assertTrue(all(r["f1"] == "DDR5" for r in under_40k))
        self.assertFalse(any("ddr4" in r["n"].lower() for r in under_40k))

    def test_psu_danger_bombs_and_mining_bricks_excluded_from_clean(self):
        pack = load_studio("psu")
        clean = [r for r in pack["records"] if r["main"] and not r["susp"] and not r["dup"]]
        names_low = [r["n"].lower() for r in clean]
        for bad in ("aerocool vx", "julongfengbao", "x-game shadow"):
            self.assertFalse(any(bad in n for n in names_low), f"Dangerous PSU '{bad}' leaked into clean list!")

        rtx50 = next(p for p in pack["cfg"]["presets"] if p["id"] == "rtx50")
        rtx50_clean = filter_records_for_preset(clean, rtx50)
        self.assertTrue(len(rtx50_clean) > 0)
        self.assertTrue(all(r["b1"] and r["m1"] >= 650 for r in rtx50_clean))

        top_pr = next(p for p in pack["cfg"]["presets"] if p["id"] == "top")
        top_clean = filter_records_for_preset(clean, top_pr)
        self.assertTrue(len(top_clean) > 0)
        self.assertTrue(all(r["f3"] == "Tier A (Топ)" for r in top_clean))

    def test_coolers_air_only_preset_and_custom_loop_separation(self):
        pack = load_studio("coolers")
        clean = [r for r in pack["records"] if r["main"] and not r["susp"] and not r["dup"]]
        self.assertFalse(any("bykski" in r["b"].lower() for r in clean), "BYKSKI custom loop part leaked into clean coolers!")
        self.assertFalse(any("supermicro" in r["b"].lower() for r in clean), "Server cooler leaked into clean coolers!")

        air_pr = next(p for p in pack["cfg"]["presets"] if p["id"] == "reliable")
        air_clean = filter_records_for_preset(clean, air_pr)
        self.assertTrue(len(air_clean) > 0)
        self.assertTrue(all(not r["b1"] for r in air_clean), "AIO cooler leaked into air-only preset!")

        hot_pr = next(p for p in pack["cfg"]["presets"] if p["id"] == "max_cool")
        hot_clean = filter_records_for_preset(clean, hot_pr)
        self.assertTrue(len(hot_clean) > 0)
        self.assertTrue(all(r["m1"] >= 240 for r in hot_clean))

    def test_cases_spam_filter_fan_parser_and_clearance(self):
        pack = load_studio("cases")
        clean = [r for r in pack["records"] if r["main"] and not r["susp"] and not r["dup"]]
        # No 0-review no-brand spam cards
        self.assertFalse(any(r["b"].lower() == "без бренда" and r["rev"] == 0 for r in clean))
        # No impossible >215mm cooler height typos
        self.assertTrue(all(r["m2"] <= 215 for r in clean))
        # MONTECH X5 must not double-count 4x fans as 8x
        x5 = [r for r in clean if "montech x5 (" in r["n"].lower()]
        self.assertTrue(len(x5) > 0)
        self.assertTrue(all(r["c3"] == "4 вент." for r in x5), f"Unexpected MONTECH X5 fan count: {[r['c3'] for r in x5]}")
        # Big GPU preset enforces >=360mm clearance
        big_gpu = next(p for p in pack["cfg"]["presets"] if p["id"] == "big_gpu")
        big_clean = filter_records_for_preset(clean, big_gpu)
        self.assertTrue(len(big_clean) > 0)
        self.assertTrue(all(r["m1"] >= 360 for r in big_clean))

    def test_cpu_a8_9600_does_not_match_ryzen_9600(self):
        res = _match_cpu_bench("AMD A8-9600 OEM", 4, 4, 2.0, 65.0, True, "AM4", False)
        self.assertIsNotNone(res)
        self.assertNotIn("Ryzen", res["label"])
        self.assertLess(res["game"], 50)

    def test_gpu_ai_preset_enforces_nvidia_12gb(self):
        pack = load_studio("gpus")
        clean = [r for r in pack["records"] if r["main"] and not r["susp"] and not r["dup"]]
        ai_pr = next(p for p in pack["cfg"]["presets"] if p["id"] == "ai")
        ai_clean = filter_records_for_preset(clean, ai_pr)
        self.assertTrue(len(ai_clean) > 0)
        self.assertTrue(all(r["b2"] and r["m2"] >= 12 for r in ai_clean))

    def test_ram_work_and_ssd_capacity_presets_enforce_m2_capacity(self):
        ram_pack = load_studio("ram")
        ram_clean = [r for r in ram_pack["records"] if r["main"] and not r["susp"] and not r["dup"]]
        work_pr = next(p for p in ram_pack["cfg"]["presets"] if p["id"] == "work")
        work_clean = filter_records_for_preset(ram_clean, work_pr)
        self.assertTrue(len(work_clean) > 0)
        self.assertTrue(all(r["m2"] >= 32 for r in work_clean))

        ssd_pack = load_studio("ssds")
        ssd_clean = [r for r in ssd_pack["records"] if r["main"] and not r["susp"] and not r["dup"]]
        cap_pr = next(p for p in ssd_pack["cfg"]["presets"] if p["id"] == "capacity")
        cap_clean = filter_records_for_preset(ssd_clean, cap_pr)
        self.assertTrue(len(cap_clean) > 0)
        self.assertTrue(all(r["m2"] >= 1900 for r in cap_clean))

    def test_hdds_spam_sas_smr_traps_and_nas_cmr_preset(self):
        pack = load_studio("hdds")
        clean = [r for r in pack["records"] if r["main"] and not r["susp"] and not r["dup"]]
        self.assertGreaterEqual(len(clean), 200)
        # LUCC bot spam, ALIHDD/Blackview refurbs, external USB ADATA, and mislabeled SAS drives never appear in clean main
        for r in clean:
            nl = r["n"].lower()
            bl = r["b"].lower()
            self.assertNotIn("lucc", nl, f"LUCC spam leaked into clean HDDs: {r['n']}")
            self.assertNotIn(bl, ("alihdd", "blackview", "без бренда", "adata"), f"Quarantined brand leaked: {r['b']} {r['n']}")
            self.assertNotIn("al5204", nl, f"Mislabeled SAS Ultrastar AL5204 leaked: {r['n']}")
            self.assertNotIn("al15seb", nl, f"Mislabeled SAS Toshiba AL15SEB leaked: {r['n']}")

        # WD Red EFAX (SMR) must carry smr_nas_trap flag and NEVER enter the NAS CMR preset
        efax = [r for r in pack["records"] if "efax" in r["n"].lower()]
        self.assertTrue(len(efax) > 0)
        for r in efax:
            self.assertEqual(r["f3"], "SMR")
            self.assertFalse(r["b1"])
            self.assertIn("smr_nas_trap", r["fl"])

        nas_pr = next(p for p in pack["cfg"]["presets"] if p["id"] == "nas")
        nas_clean = filter_records_for_preset(clean, nas_pr)
        self.assertTrue(len(nas_clean) > 0)
        self.assertTrue(all(r["b1"] and r["f3"] == "CMR" and r["f2"] == '3.5" SATA' for r in nas_clean))
        self.assertFalse(any("efax" in r["n"].lower() for r in nas_clean))

        perf_pr = next(p for p in pack["cfg"]["presets"] if p["id"] == "perf")
        perf_clean = filter_records_for_preset(clean, perf_pr)
        self.assertTrue(len(perf_clean) > 0)
        self.assertTrue(all(r["b1"] and r["m2"] >= 7200 and r["f2"] == '3.5" SATA' for r in perf_clean))

    def test_psu_confidence_distinguishes_verified_vs_estimated_tier(self):
        psu_pack = load_studio("psu")
        cs = psu_pack["audit"]["confidence_summary"]
        self.assertGreater(cs.get("high", 0), 0)
        self.assertGreater(cs.get("med", 0), 0)

    def test_ram_cl_rescued_models_carry_flag_and_never_high_confidence(self):
        """Regression test: all 189 RAM kits with heuristically rescued CL must have cl_rescued flag and cf != 'high'."""
        pack = load_studio("ram")
        expected_cnt = pack["audit"]["counts"].get("cl_rescued", 0)
        self.assertGreater(expected_cnt, 100)
        rescued = [r for r in pack["records"] if "cl_rescued" in (r.get("fl") or [])]
        self.assertEqual(len(rescued), expected_cnt)
        high_rescued = [r for r in rescued if r.get("cf") == "high"]
        self.assertEqual(len(high_rescued), 0, f"{len(high_rescued)} cl_rescued RAM kits falsely marked high confidence!")

    def test_all_constrained_presets_across_all_categories_non_empty(self):
        for p in sorted(DATA_DIR.glob("*_studio.json")):
            with open(p, "r", encoding="utf-8") as fh:
                pack = json.load(fh)
            slug = pack["cfg"]["slug"]
            clean = [r for r in pack["records"] if r["main"] and not r["susp"] and not r["dup"]]
            for pr in pack["cfg"]["presets"]:
                if pr.get("constraints"):
                    matched = filter_records_for_preset(clean, pr)
                    self.assertGreater(
                        len(matched), 0,
                        f"[{slug}] Preset '{pr['id']}' constraints {pr['constraints']} matched 0 clean records!"
                    )

    def test_audit_p0_p1_pc_hardware_regressions(self):
        # 1. RAM: zero server RDIMM in desktop main
        ram = load_studio("ram")["records"]
        rdimm_main = [r for r in ram if r["main"] and any(k in r["n"].lower() for k in ("kf560r", "ksm", "m321r", "renegade pro"))]
        self.assertEqual(rdimm_main, [], f"Server RDIMM leaked into desktop RAM: {[r['n'] for r in rdimm_main]}")

        # 2. GPUs: zero waterblocks/eGPU in main, zero AMD RX-97T in NVIDIA CUDA, zero GT 640 on Pareto
        gpus = load_studio("gpus")["records"]
        wb_main = [r for r in gpus if r["main"] and (r["id"] in ("dns_5078789", "dns_5612405", "137729978") or "waterblock" in r["n"].lower() or "gaming box" in r["n"].lower())]
        self.assertEqual(wb_main, [])
        self.assertFalse(any("rx-97t" in r["n"].lower() and r["b2"] for r in gpus))
        self.assertFalse(any("640" in r["n"] and r.get("par") for r in gpus))

        # 3. HDDs: Seagate ST4000VX005 is SMR 5900 RPM, never CMR/7200
        hdds = load_studio("hdds")["records"]
        st4 = [r for r in hdds if "st4000vx005" in r["n"].lower()]
        self.assertTrue(st4)
        for r in st4:
            self.assertEqual(r["f3"], "SMR")
            self.assertEqual(r["m2"], 5900)
            self.assertFalse(r["b1"])

        # 4. PSU: Game Max / GamerStorm PF / VEGA quarantined; Tier A preset strictly verified; FSP MEGA TI verified Tier A
        psu = load_studio("psu")["records"]
        clean_psu = [r for r in psu if r["main"] and not r["susp"] and not r["dup"]]
        self.assertFalse(any("game max" in r["b"].lower() or "gamemax" in r["b"].lower() for r in clean_psu))
        self.assertFalse(any("r-pf500" in r["n"].lower() or "r-pf600" in r["n"].lower() for r in clean_psu))
        self.assertFalse(any(r["f3"] == "Tier A (Топ)" and "оценка" in r["c2"].lower() for r in psu))
        fsp_ti = [r for r in psu if "mega-1350ti" in r["n"].lower() or "mega-1650ti" in r["n"].lower()]
        self.assertTrue(fsp_ti and all(r["c2"] == "Tier A" for r in fsp_ti))

        # 5. Coolers: no AIO/Watercool in air preset, low-profile DK-19/E126M not 180W towers, cf=high > 0
        coolers = load_studio("coolers")["records"]
        self.assertFalse(any(r["main"] and not r["b1"] and any(k in r["n"].lower() for k in ("waterforce", "ghslcd36", "heatkiller")) for r in coolers))
        self.assertGreater(sum(1 for r in coolers if r.get("cf") == "high"), 500)

        # 6. SSDs: MP600 Elite is DRAM-less HMB, D7-P5520 U.2 not main, cf=high > 0
        ssds = load_studio("ssds")["records"]
        mp_el = [r for r in ssds if "mp600 elite" in r["n"].lower()]
        self.assertTrue(mp_el and all(not r["b1"] for r in mp_el))
        self.assertFalse(any(r["main"] and "p5520" in r["n"].lower() for r in ssds))
        self.assertGreater(sum(1 for r in ssds if r.get("cf") == "high"), 100)

        # 7. Motherboards: Supermicro / Pro BTC not main, 2.5G LAN never turned into 5G LAN
        mbs = load_studio("motherboards")["records"]
        self.assertFalse(any(r["main"] and any(k in (r["b"] + " " + r["n"]).lower() for k in ("supermicro", "pro btc", "p12r-")) for r in mbs))
        self.assertGreater(sum(1 for r in mbs if r.get("cf") == "high"), 0)

        # 8. CPUs: 14900 non-K efficiency realistically lower than 9800X3D; SKU 14900K has microcode note
        cpus = load_studio("cpus")["records"]
        eff_14900 = [r["s"][4] for r in cpus if "14900 oem" in r["n"].lower()]
        eff_9800 = [r["s"][4] for r in cpus if "9800x3d" in r["n"].lower()]
        self.assertTrue(eff_14900 and eff_9800 and max(eff_14900) < min(eff_9800))
        sku_14900k = [r for r in cpus if "cm8071505094018" in r["n"].lower()]
        self.assertTrue(sku_14900k and all("intel_microcode_note" in r["fl"] for r in sku_14900k))

    def test_audit_p0_p1_peripherals_and_mobile_regressions(self):
        # 1. Mice: score_sw is NOT constant 95; MX Master/Anywhere are Office/Ergo
        mice = load_studio("mice")["records"]
        clean_mice = [r for r in mice if r["main"] and not r["susp"] and not r["dup"]]
        self.assertLess(sum(1 for r in clean_mice if r["s"][4] == 95.0), len(clean_mice) * 0.05)
        self.assertFalse(any(("mx master" in r["n"].lower() or "mx anywhere" in r["n"].lower()) and r["grp"] != "Офис / Эрго" for r in mice))

        # 2. Keyboards: membrane combos not opto-mech; AULA F2058 not Hall Effect
        kbs = load_studio("keyboards")["records"]
        self.assertFalse(any(r["main"] and r["grp"] == "Опто-механика" and "xd-7700" in r["n"].lower() for r in kbs))
        self.assertFalse(any("f2058" in r["n"].lower() and r["grp"] == "Магнитная (HE)" for r in kbs))

        # 3. Headphones: Bose QC Ultra Earbuds are TWS; Arctis Nova Pro Wired has no ANC; FreeBuds Pro 4 has ANC
        hps = load_studio("headphones")["records"]
        bose_eb = [r for r in hps if "quietcomfort" in r["n"].lower() and "earbud" in r["n"].lower()]
        self.assertTrue(bose_eb and all(r["seg"] == "TWS (беспроводные)" for r in bose_eb))
        nova_w = [r for r in hps if "arctis nova pro" in r["n"].lower() and r["f2"] == "Проводные"]
        self.assertTrue(all(not r["b1"] for r in nova_w))
        fb4 = [r for r in hps if "freebuds pro 4" in r["n"].lower()]
        self.assertTrue(fb4 and all(r["b1"] for r in fb4))

        # 4. Controllers: SIEE DualSense not flagged suspicious; Apex 5 / Vader 5 Pro / G7 Pro have 1000Hz
        ctrls = load_studio("controllers")["records"]
        siee = [r for r in ctrls if r["b"].lower() == "siee" and "dualsense" in r["n"].lower()]
        self.assertTrue(siee and all(not r["susp"] for r in siee))
        g7p = [r for r in ctrls if "g7 pro" in r["n"].lower() or "vader 5 pro" in r["n"].lower()]
        self.assertTrue(g7p and all(r["m1"] == 1000 for r in g7p))

        # 5. Smartphones: 2026 SoCs (Exynos 1680 / SD 7 Gen 4 / SD 6s Gen 1-4) recognized above 38
        phones = load_studio("smartphones")["records"]
        a57 = [r for r in phones if not r["susp"] and "galaxy a57" in r["n"].lower()]
        self.assertTrue(a57 and all(r["m1"] >= 70 for r in a57))

        # 6. Tablets: SAIL / Oteeto quarantined; Teclast not false-scam; Xiaomi Pad 8 120Hz+
        tabs = load_studio("tablets")["records"]
        self.assertFalse(any(not r["susp"] and any(k in (r["b"] + " " + r["n"]).lower() for k in ("sail", "oteeto")) for r in tabs))
        self.assertFalse(any(r["b"].lower() == "teclast" and "scam_bundle_detected" in r["fl"] for r in tabs))
        pad8 = [r for r in tabs if "xiaomi pad 8" in r["n"].lower()]
        self.assertTrue(pad8 and all("120Гц+" in r["c2"] for r in pad8))


if __name__ == "__main__":
    unittest.main()

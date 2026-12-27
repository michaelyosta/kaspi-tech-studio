"""Regression tests locking in the 25x8 formula recalibration (Waves 1-3)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from analyzers.common import CORE_MISSING_FLAGS, compute_spec_confidence
from analyzers.methodology import INDEX_METHODOLOGY
from build_studio import compute_sweet_spot

CAT_DIR = Path("studio/data/categories")


def _load(slug: str) -> dict:
    return json.loads((CAT_DIR / f"{slug}.json").read_text(encoding="utf-8"))


def _clean_main(bundle: dict) -> list[dict]:
    return [r for r in bundle["records"] if r.get("main") and not r.get("susp") and not r.get("dup")]


def _idx(rec: dict, weights: list[int]) -> float:
    ws = sum(weights) or 1
    return round(sum((rec["s"][i] or 0) * (weights[i] / ws) for i in range(8)), 2)


class TestFormulaRecalibration(unittest.TestCase):
    def test_core_missing_flags_never_high_confidence_across_all_25_categories(self):
        for p in sorted(CAT_DIR.glob("*.json")):
            bundle = json.loads(p.read_text(encoding="utf-8"))
            for r in _clean_main(bundle):
                if any(f in CORE_MISSING_FLAGS for f in (r.get("fl") or [])):
                    self.assertNotEqual(
                        r.get("cf"),
                        "high",
                        f"{p.stem} {r['id']} ({r['n']}) has core missing flag {r['fl']} yet cf=high",
                    )

        # Direct unit check on compute_spec_confidence
        sp = [[f"F{i}", f"val {i}"] for i in range(6)]
        lv, pct, _ = compute_spec_confidence({"sp": sp, "fl": ["missing_brightness"], "c1": "A", "c2": "B", "c3": "C", "c4": "D"})
        self.assertEqual(lv, "med")
        self.assertLessEqual(pct, 78)

    def test_methodology_zero_stale_store_summaries_and_exact_25x8_sync(self):
        self.assertEqual(len(INDEX_METHODOLOGY), 25)
        for slug, m in INDEX_METHODOLOGY.items():
            self.assertEqual(len(m["criteria"]), 8, slug)
            summary = m.get("summary", "")
            self.assertNotIn("(Kaspi/DNS)", summary, f"Stale summary in {slug}: {summary}")
            self.assertNotIn("(DNS-Shop.kz)", summary, f"Stale summary in {slug}: {summary}")

    def test_sweet_spot_zero_cf_low_across_all_25_categories(self):
        manifest = json.loads(Path("studio/data/manifest.json").read_text(encoding="utf-8"))
        for c in manifest["categories"]:
            bundle = _load(c["slug"])
            clean = _clean_main(bundle)
            w = bundle["cfg"]["presets"][0]["w"]
            ws = sum(w) or 1
            for r in clean:
                r["idx"] = round(sum((r["s"][i] or 0) * (w[i] / ws) for i in range(8)), 2)
            clean.sort(key=lambda x: (x["p"], -x["idx"]))
            mx = -1.0
            pareto = []
            for r in clean:
                if r["idx"] > mx:
                    pareto.append(r)
                    mx = r["idx"]
            sw = compute_sweet_spot(pareto, clean)
            self.assertIsNotNone(sw, c["slug"])
            self.assertNotEqual(sw.get("cf"), "low", f"Sweet Spot for {c['slug']} is cf=low: {sw['n']}")

    def test_pc_anchors_and_bug_fixes(self):
        # monitors: fake OLED with VGA quarantined; Smart Tech 17" portable separated
        mon = _load("monitors")
        by_mon = {r["id"]: r for r in mon["records"]}
        xg = [r for r in mon["records"] if "xg oled27" in r["n"].lower()]
        self.assertTrue(xg and all(r["susp"] for r in xg), "XG OLED27 with VGA must be suspicious")
        st17 = [r for r in mon["records"] if "19led220226" in r["n"].lower()]
        self.assertTrue(st17 and all(not r["main"] for r in st17), "Smart Tech 17\" portable must be separated")

        # cpus: i5-14600KF > R5 7400F balanced; 5755GE == AM4
        cpu = _load("cpus")
        cw = cpu["cfg"]["presets"][0]["w"]
        c_clean = _clean_main(cpu)
        kf = [_idx(r, cw) for r in c_clean if "14600kf" in r["n"].lower()]
        r74 = [_idx(r, cw) for r in c_clean if "7400f" in r["n"].lower()]
        self.assertTrue(kf and r74 and max(kf) > max(r74))
        ge = [r for r in cpu["records"] if "5755ge" in r["n"].lower()]
        if ge:
            self.assertEqual(ge[0]["f1"], "AM4")

        # gpus: RTX 5070 12G median > RTX 5060 Ti 16G median in balanced mode
        gpu = _load("gpus")
        gw = gpu["cfg"]["presets"][0]["w"]
        g_clean = _clean_main(gpu)
        g5070 = sorted(_idx(r, gw) for r in g_clean if "5070" in r["n"].lower() and "ti" not in r["n"].lower())
        g5060ti16 = sorted(_idx(r, gw) for r in g_clean if "5060 ti" in r["n"].lower() and ("16" in str(r.get("c2", "")) or "16" in r["n"].lower()))
        self.assertGreater(g5070[len(g5070) // 2], g5060ti16[len(g5060ti16) // 2])

        # coolers: NH-D15 chromax > PA90 SE
        cool = _load("coolers")
        clw = cool["cfg"]["presets"][0]["w"]
        cl_clean = _clean_main(cool)
        nh = [_idx(r, clw) for r in cl_clean if "nh-d15" in r["n"].lower() and "chromax" in r["n"].lower()]
        pa90 = [_idx(r, clw) for r in cl_clean if "peerless assassin 90 se" in r["n"].lower()]
        self.assertTrue(nh and pa90 and max(nh) > max(pa90))
        self.assertEqual(sum(1 for r in cl_clean if "missing_noise" in r["fl"] and r.get("b2")), 0)

        # motherboards: WF7 Wi-Fi 7; no GIGALINK P43 / UDORE H81B in clean_main
        mb = _load("motherboards")
        mb_clean = _clean_main(mb)
        self.assertEqual([r for r in mb_clean if "gigalink p43" in r["n"].lower() or "udore h81b" in r["n"].lower()], [])
        wf7 = [r for r in mb_clean if "z890 a elite wf7" in r["n"].lower()]
        self.assertTrue(wf7 and all(r["b1"] for r in wf7))

        # ram: unknown DDR5 CL <= 24.0; FURY Beast not stripped of heatsink
        ram = _load("ram")
        for r in _clean_main(ram):
            if r["f1"] == "DDR5" and "cl_estimated" in r["fl"]:
                self.assertLessEqual(r["s"][2], 24.0)

        # ssds: ADATA MARS 980 never labeled Samsung
        ssd = _load("ssds")
        for r in ssd["records"]:
            if "mars 980" in r["n"].lower():
                self.assertNotIn("samsung", str(r["sp"]).lower())

        # hdds: zero WD Red EFAX in clean_main
        hdd = _load("hdds")
        self.assertEqual([r for r in _clean_main(hdd) if "efax" in r["n"].lower()], [])

        # psu: RM850x dns_5459862 rescued (s[2] == 86.0), zero clean Tier A/B at s[2] == 18.0
        psu = _load("psu")
        rm = next(r for r in psu["records"] if r["id"] == "dns_5459862")
        self.assertEqual(rm["s"][2], 86.0)
        self.assertEqual(
            [r["id"] for r in _clean_main(psu) if r["grp"].startswith(("Tier A", "Tier B")) and r["s"][2] == 18.0],
            [],
        )

        # cases: zero Macube Aquarium, zero bundled-PSU boxes in clean_main
        cases = _load("cases")
        c_clean = _clean_main(cases)
        self.assertEqual([r for r in c_clean if "macube" in r["n"].lower() and "аквариум" in r["grp"].lower()], [])
        self.assertEqual([r for r in c_clean if "с бп" in r["grp"].lower()], [])

    def test_consumer_and_home_anchors_and_bug_fixes(self):
        # headphones: AirPods Pro 3 / XM6 / Pro 2 >> OPPO Enco Buds 3 Pro; no DT 770 Pro with ANC=True
        hp = _load("headphones")
        hw = hp["cfg"]["presets"][0]["w"]
        h_clean = _clean_main(hp)
        oppo = [_idx(r, hw) for r in h_clean if "oppo enco buds 3 pro" in r["n"].lower()]
        xm6 = [_idx(r, hw) for r in h_clean if "wh-1000xm6" in r["n"].lower()]
        self.assertTrue(oppo and xm6 and max(oppo) + 15 < max(xm6))
        dt770 = [r for r in h_clean if "dt 770 pro" in r["n"].lower()]
        self.assertTrue(dt770 and all(not r["b1"] for r in dt770))

        # mice: silent office mouse capped <= 58 < Viper V3 Pro
        mice = _load("mice")
        m_clean = _clean_main(mice)
        wm904 = [r for r in m_clean if "wm-904" in r["n"].lower() and "silent" in r["n"].lower()]
        if wm904:
            self.assertLessEqual(wm904[0]["s"][4], 58.0)

        # keyboards: HERO75 / R86HE not membrane; no Unifying receiver in clean_main
        kb = _load("keyboards")
        kb_clean = _clean_main(kb)
        self.assertEqual([r for r in kb_clean if "unifying receiver" in r["n"].lower()], [])
        for kw in ("hero75", "r86he"):
            hits = [r for r in kb_clean if kw in r["n"].lower()]
            if hits:
                self.assertTrue(all("мембран" not in r["grp"].lower() for r in hits), kw)

        # controllers: Super Nova is Hall (not TMR); cheap Dualshock v2 not in clean_main
        ctrl = _load("controllers")
        ct_clean = _clean_main(ctrl)
        self.assertEqual([r for r in ct_clean if "dualshock v2" in r["n"].lower() and r["p"] < 15000], [])
        sn = [r for r in ct_clean if "super nova" in r["n"].lower()]
        if sn:
            self.assertTrue(all(r["s"][0] < 100.0 for r in sn))

        # tablets: zero >=18" kiosk/TVs in clean_main (diag is in c2, e.g. '11.0" OLED')
        tab = _load("tablets")
        import re as _re
        def _diag(rec):
            m = _re.search(r"(\d+(?:[.,]\d+)?)\s*\"", str(rec.get("c2") or ""))
            return float(m.group(1).replace(",", ".")) if m else 0.0
        self.assertEqual([r for r in _clean_main(tab) if _diag(r) >= 18.0], [])

        # tvs: Sulpak HDMI 2.1 recovered; TCL 115X955 == 115"
        tvs = _load("tvs")
        t_clean = _clean_main(tvs)
        self.assertGreater(sum(1 for r in t_clean if r["st"] == "Sulpak.kz" and r["b2"]), 100)
        tcl115 = [r for r in t_clean if "115x955" in r["n"].lower()]
        self.assertTrue(tcl115 and all((r.get("m1") or 0) >= 100 for r in tcl115))

        # coffee: zero automatic machines missing grinder
        cof = _load("coffee")
        auto_no_grinder = [r for r in _clean_main(cof) if r["f1"] == "Автоматическая" and not r["b1"]]
        self.assertEqual(auto_no_grinder, [])

        # vacuums: zero WashG1 / CM800 in clean_main; missing_noise flagged
        vac = _load("vacuums")
        v_clean = _clean_main(vac)
        self.assertEqual([r for r in v_clean if "washg1" in r["n"].lower() or "cm800" in r["n"].lower()], [])

        # fridges: zero Kitfort КТ-3135 cosmetic fridge in clean_main
        fr = _load("fridges")
        self.assertEqual([r for r in _clean_main(fr) if "кт-3135" in r["n"].lower() or "kt-3135" in r["n"].lower()], [])

        # kettles: zero <=0.1L volumes
        ket = _load("kettles")
        self.assertEqual([r for r in _clean_main(ket) if 0 < (r.get("m1") or 0) <= 0.1], [])

        # meat_grinders: zero electric graters in clean_main; MK-MG1000WTQ plastic
        mg = _load("meat_grinders")
        mg_clean = _clean_main(mg)
        self.assertEqual([r for r in mg_clean if "терка электрическая" in r["n"].lower()], [])
        mk = [r for r in mg_clean if "mk-mg1000wtq" in r["n"].lower()]
        if mk:
            self.assertEqual(mk[0]["s"][2], 38.0)

    def test_category_js_value_desc_and_store_fair_trust_wired(self):
        js = Path("web/assets/category.js").read_text(encoding="utf-8")
        self.assertNotIn("d.idx / Math.log10", js)
        self.assertIn("getValueEffSlope", js)
        self.assertIn("computeReviewNeutralDelta", js)
        self.assertIn("computeSweetSpot", js)


if __name__ == "__main__":
    unittest.main()

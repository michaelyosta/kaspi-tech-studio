from collections import Counter
import unittest

from analyzers.common import (
    apply_dedup_and_pareto,
    classify_audit_counts,
    compute_spec_confidence,
    compute_trust,
    filter_records_for_preset,
    make_mkey,
)


class TestCommonUtilities(unittest.TestCase):
    def test_classify_audit_counts_separates_buckets(self):
        counts = {
            "duplicates_flagged": 2429,
            "scam_tablet_detected": 777,
            "psu_danger_bomb": 256,
            "cl_rescued": 189,
            "chip_rescued": 290,
            "sodimm_separated": 423,
            "psu_internal_found": 370,
        }
        bd = classify_audit_counts(counts)
        self.assertEqual(bd["errors"], 777 + 256)
        self.assertEqual(bd["inferred"], 189 + 290 + 370)
        self.assertEqual(bd["duplicates"], 2429)
        self.assertEqual(bd["separated"], 423)
        self.assertNotIn("duplicates_flagged", bd["by_bucket"]["errors"])
        self.assertNotIn("cl_rescued", bd["by_bucket"]["errors"])

    def test_apply_dedup_and_pareto_monotonic_frontier(self):
        records = [
            {"id": "1", "p": 10000, "main": True, "susp": False, "dup": False, "twp": None, "s": [50]*8, "_mkey": "a|m1|1"},
            {"id": "2", "p": 12000, "main": True, "susp": False, "dup": False, "twp": None, "s": [50]*8, "_mkey": "a|m1|1"},  # pricier dup
            {"id": "3", "p": 15000, "main": True, "susp": False, "dup": False, "twp": None, "s": [45]*8, "_mkey": "b|m2|1"},  # dominated
            {"id": "4", "p": 18000, "main": True, "susp": False, "dup": False, "twp": None, "s": [80]*8, "_mkey": "c|m3|1"},  # pareto
            {"id": "5", "p": 11000, "main": True, "susp": True,  "dup": False, "twp": None, "s": [95]*8, "_mkey": "d|m4|1"},  # suspicious
        ]
        ac = Counter()
        apply_dedup_and_pareto(records, [1]*8, ac)
        by_id = {r["id"]: r for r in records}

        self.assertTrue(by_id["1"]["_pareto"])
        self.assertTrue(by_id["2"]["dup"])
        self.assertEqual(by_id["2"]["twp"], 10000)
        self.assertFalse(by_id["2"]["_pareto"])
        self.assertFalse(by_id["3"]["_pareto"])
        self.assertTrue(by_id["4"]["_pareto"])
        self.assertFalse(by_id["5"]["_pareto"])
        self.assertEqual(ac["duplicates_flagged"], 1)

    def test_compute_spec_confidence_levels(self):
        high_rec = {
            "sp": [["A", "100"], ["B", "200"], ["C", "300"], ["D", "400"], ["E", "500"], ["F", "600"]],
            "fl": [], "c1": "DDR5", "c2": "CL30", "c3": "6000", "c4": "Радиатор", "susp": False,
        }
        med_rec = {
            "sp": [["A", "100"], ["B", "200"], ["C", "~250 Вт"], ["D", "400"], ["E", "500"], ["F", "—"]],
            "fl": ["cl_rescued"], "c1": "DDR5", "c2": "CL30 (оценка)", "c3": "6000", "c4": "Радиатор", "susp": False,
        }
        low_rec = {
            "sp": [["A", "—"], ["B", "—"], ["C", "Не указано"], ["D", "—"], ["E", "—"], ["F", "—"]],
            "fl": ["psu_danger_bomb", "psu_fake_cert"], "c1": "—", "c2": "Не проверен", "c3": "—", "c4": "—", "susp": True,
        }
        lv_h, pct_h, _ = compute_spec_confidence(high_rec)
        lv_m, pct_m, _ = compute_spec_confidence(med_rec)
        lv_l, pct_l, _ = compute_spec_confidence(low_rec)
        self.assertEqual(lv_h, "high")
        self.assertEqual(lv_m, "med")
        self.assertEqual(lv_l, "low")
        self.assertGreater(pct_h, pct_m)
        self.assertGreater(pct_m, pct_l)

    def test_filter_records_for_preset_constraints(self):
        recs = [
            {"id": "ddr4", "f1": "DDR4", "b1": True,  "m1": 32},
            {"id": "ddr5_16", "f1": "DDR5", "b1": False, "m1": 16},
            {"id": "ddr5_32", "f1": "DDR5", "b1": True,  "m1": 32},
        ]
        am5_preset = {"id": "gaming", "constraints": {"f1": "DDR5"}}
        res = filter_records_for_preset(recs, am5_preset)
        self.assertEqual([r["id"] for r in res], ["ddr5_16", "ddr5_32"])

        combo_preset = {"id": "work", "constraints": {"f1": "DDR5", "b1": True, "min_m1": 32}}
        res2 = filter_records_for_preset(recs, combo_preset)
        self.assertEqual([r["id"] for r in res2], ["ddr5_32"])

    def test_apply_dedup_is_scoped_per_store_kaspi_and_dns_same_mkey_kept_separately(self):
        """Same model key in Kaspi.kz and DNS-Shop.kz must NEVER collapse into each other."""
        def rec(rid, store, price, mkey="msi|mpg274|1", idx=60):
            return {
                "id": rid, "st": store, "p": price, "main": True, "susp": False, "dup": False,
                "twp": None, "s": [idx] * 8, "_mkey": mkey,
            }

        records = [
            rec("k1", "Kaspi.kz", 100000),
            rec("d1", "DNS-Shop.kz", 90000),
            rec("k2", "Kaspi.kz", 120000),       # pricier Kaspi twin -> dup within Kaspi only
            rec("d2", "DNS-Shop.kz", 95000),     # pricier DNS twin -> dup within DNS only
        ]
        ac = Counter()
        apply_dedup_and_pareto(records, [1] * 8, ac)
        by_id = {r["id"]: r for r in records}
        self.assertFalse(by_id["k1"]["dup"], "Cheapest Kaspi listing was collapsed into DNS")
        self.assertFalse(by_id["d1"]["dup"], "Cheapest DNS listing was collapsed into Kaspi")
        self.assertTrue(by_id["k2"]["dup"])
        self.assertTrue(by_id["d2"]["dup"])
        # Cheaper-twin price must come from the SAME store
        self.assertEqual(by_id["k2"]["twp"], 100000)
        self.assertEqual(by_id["d2"]["twp"], 90000)
        self.assertEqual(ac["duplicates_flagged"], 2)

        # Only one listing per store -> nothing flagged at all
        solo = [rec("k", "Kaspi.kz", 100000), rec("d", "DNS-Shop.kz", 100000)]
        ac2 = Counter()
        apply_dedup_and_pareto(solo, [1] * 8, ac2)
        self.assertEqual([r["dup"] for r in solo], [False, False])
        self.assertEqual(ac2["duplicates_flagged"], 0)

    def test_compute_spec_confidence_penalizes_missing_flags(self):
        base_sp = [[f"F{i}", f"value {i}"] for i in range(8)]
        clean = {"sp": base_sp, "fl": [], "c1": "A", "c2": "B", "c3": "C", "c4": "D", "susp": False}
        one = dict(clean, fl=["missing_brightness"])
        three = dict(clean, fl=["missing_brightness", "missing_hdmi_ver", "missing_body_material"])
        _, pct_clean, _ = compute_spec_confidence(clean)
        lv_one, pct_one, _ = compute_spec_confidence(one)
        _, pct_three, _ = compute_spec_confidence(three)
        self.assertEqual(pct_clean, 96)
        self.assertLess(pct_one, pct_clean, "missing_* flag must lower spec confidence")
        self.assertNotEqual(pct_one, 96)
        self.assertLess(pct_three, pct_one, "More missing_* flags must lower confidence further")
        self.assertIn(lv_one, ("high", "med"))
        # Never penalize unrelated informational flags
        info = dict(clean, fl=["intel_microcode_note"])
        self.assertEqual(compute_spec_confidence(info)[1], 96)

    def test_filter_records_for_preset_supports_seg_and_seg_in(self):
        recs = [
            {"id": "mob", "seg": "Мобильные геймпады"},
            {"id": "pc", "seg": "ПК-геймпады"},
            {"id": "console", "seg": "Консольные (PS5 / Xbox / Switch)"},
        ]
        seg_pr = {"id": "mobile", "constraints": {"seg": "Мобильные геймпады"}}
        self.assertEqual([r["id"] for r in filter_records_for_preset(recs, seg_pr)], ["mob"])
        seg_in_pr = {"id": "console", "constraints": {"seg_in": ["Консольные (PS5 / Xbox / Switch)", "ПК-геймпады"]}}
        self.assertEqual([r["id"] for r in filter_records_for_preset(recs, seg_in_pr)], ["pc", "console"])
        # Unknown segment => empty, never "match everything"
        self.assertEqual(filter_records_for_preset(recs, {"constraints": {"seg": "Нет такого"}}), [])

    def test_compute_trust_penalizes_scam_and_danger(self):
        clean_tr = compute_trust("Seasonic", 4.9, 50, [], {"seasonic"})
        scam_tr = compute_trust("NoName", 4.9, 50, ["psu_danger_bomb"], {"seasonic"})
        self.assertGreater(clean_tr, 70)
        self.assertLess(scam_tr, clean_tr - 40)

    def test_make_mkey_ignores_nobrand(self):
        self.assertIsNone(make_mkey("Без бренда", "Корпус ABC1234", "atx"))
        k1 = make_mkey("Kingston", "Kingston KF560C30BBEK2-32 + подарок", "32")
        k2 = make_mkey("Kingston", "Kingston KF560C30BBEK2-32 черный", "32")
        self.assertIsNotNone(k1)
        self.assertEqual(k1, k2)

    def test_make_mkey_avoids_brand_and_capacity_false_merges_and_collapses_colors(self):
        # Brands containing digits must NEVER collapse different models
        self.assertNotEqual(
            make_mkey("A4Tech", "A4Tech Bloody B810R черный", "mech"),
            make_mkey("A4Tech", "A4Tech Bloody S510R черный", "mech"),
        )
        self.assertNotEqual(
            make_mkey("1STPLAYER", "1STPLAYER NGDP 850W Gold черный", "850"),
            make_mkey("1STPLAYER", "1STPLAYER DK Premium 700W черный", "700"),
        )
        self.assertNotEqual(
            make_mkey("8BitDo", "8BitDo Ultimate 2 Wireless черный", "tmr"),
            make_mkey("8BitDo", "8BitDo Pro 3 Wireless черный", "tmr"),
        )
        # Capacity tokens (512Gb / 256Gb) must NEVER merge different phone/tablet models
        self.assertNotEqual(
            make_mkey("Apple", "Смартфон Apple iPhone 15 Pro Max 512Gb черный", "8|512"),
            make_mkey("Apple", "Смартфон Apple iPhone 17 512Gb черный", "8|512"),
        )
        self.assertNotEqual(
            make_mkey("GIGABYTE", "GIGABYTE Z890 EAGLE WIFI7", "LGA1851|Z890"),
            make_mkey("GIGABYTE", "GIGABYTE Z890 AORUS ELITE WIFI7 ICE", "LGA1851|Z890"),
        )
        self.assertNotEqual(
            make_mkey("Corsair", "SSD Corsair MP600 Elite 1 ТБ", "1 ТБ|PCIe 4.0"),
            make_mkey("Corsair", "SSD Corsair MP600 PRO 1 ТБ", "1 ТБ|PCIe 4.0"),
        )
        # Same smartphone in two colors MUST collapse to identical key
        self.assertEqual(
            make_mkey("Poco", "Смартфон Poco C85 8 ГБ/256 ГБ черный", "8|256|s"),
            make_mkey("Poco", "Смартфон Poco C85 8 ГБ/256 ГБ синий + подарок", "8|256|s"),
        )

    def test_apply_dedup_suspicious_and_non_main_never_shadow_clean_main(self):
        records = [
            {"id": "susp_cheap", "p": 5000, "main": True,  "susp": True,  "dup": False, "twp": None, "s": [90]*8, "_mkey": "brand|m1|1"},
            {"id": "non_main",   "p": 6000, "main": False, "susp": False, "dup": False, "twp": None, "s": [90]*8, "_mkey": "brand|m1|1"},
            {"id": "clean_main", "p": 9000, "main": True,  "susp": False, "dup": False, "twp": None, "s": [80]*8, "_mkey": "brand|m1|1"},
        ]
        ac = Counter()
        apply_dedup_and_pareto(records, [1]*8, ac)
        by_id = {r["id"]: r for r in records}
        self.assertFalse(by_id["clean_main"]["dup"])
        self.assertTrue(by_id["clean_main"]["_pareto"])

    def test_compute_spec_confidence_penalizes_partial_missing_and_error_flags(self):
        rec = {
            "sp": [["A", "100 · —"], ["B", "— · 200"], ["C", "300"], ["D", "400"], ["E", "500"], ["F", "600"]],
            "fl": ["psu_weak_tier"], "c1": "A", "c2": "B", "c3": "C", "c4": "1000 Гц · ? кн.", "susp": False,
        }
        lv, pct, _ = compute_spec_confidence(rec)
        self.assertNotEqual(lv, "high")
        self.assertLess(pct, 75)


if __name__ == "__main__":
    unittest.main()

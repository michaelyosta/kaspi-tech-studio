"""Regression tests for Wave 6 P0/P1 data integrity, Deal Radar, and confidence fixes."""
from __future__ import annotations

import re
import unittest
from unittest.mock import patch

from analyzers import (
    coffee,
    common as an_common,
    coolers,
    kettles,
    laptops,
    mobile,
    peripherals,
    robot_vacuums,
    tvs,
    vacuums,
    washers,
)
import build_studio


def _capture(mod, fn):
    captured: dict = {}

    def _fake_save(slug, cfg, records, audit):
        for r in records:
            r["cf"], r["cfp"], r["cfn"] = an_common.compute_spec_confidence(r)
        captured["slug"] = slug
        captured["cfg"] = cfg
        captured["records"] = records
        captured["audit"] = audit

    with patch.object(mod, "save_category_outputs", _fake_save):
        fn()
    return captured


class TestWave6CoolersFixes(unittest.TestCase):
    def test_parse_fan_count_rejects_diameters_and_out_of_range(self):
        self.assertEqual(coolers._parse_fan_count("120x120 мм"), 0)
        self.assertEqual(coolers._parse_fan_count("92 мм"), 0)
        self.assertEqual(coolers._parse_fan_count("140"), 0)
        self.assertEqual(coolers._parse_fan_count("4-pin"), 0)
        self.assertEqual(coolers._parse_fan_count("7 шт"), 0)
        self.assertEqual(coolers._parse_fan_count("3 шт"), 3)
        self.assertEqual(coolers._parse_fan_count("2"), 2)
        self.assertEqual(coolers._parse_fan_count("1 шт"), 1)

    def test_coolers_real_regressions_240_not_upgraded_and_no_min_noise(self):
        out = _capture(coolers, coolers.analyze_coolers)
        by_id = {r["id"]: r for r in out["records"]}

        for rid in ("120133359", "116512763"):
            r = by_id[rid]
            self.assertEqual(r["seg"], "СЖО 240 / 280 мм", rid)
            self.assertEqual(r["c1"], "СЖО 240 мм", rid)
            self.assertNotIn("120 вент.", r["sp"][0][1], rid)

        self.assertEqual(by_id["112866972"]["seg"], "СЖО 240 / 280 мм")
        self.assertEqual(by_id["112866972"]["c1"], "СЖО 280 мм")
        self.assertNotEqual(by_id["115174351"]["c3"], "≤10 дБ")

        bad_fans = [
            r for r in out["records"]
            if r["main"] and any(re.search(r"·\s*(?:[5-9]|\d{2,})\s*вент\.", str(v)) for _, v in r["sp"])
        ]
        self.assertEqual(bad_fans, [])

    def test_wave8_coolers_air_in_aio_and_active_low_noise(self):
        out = _capture(coolers, coolers.analyze_coolers)
        by_id = {r["id"]: r for r in out["records"]}

        r94 = by_id["td_303107"]
        self.assertFalse(r94["b1"])
        self.assertEqual(r94["seg"], "Компакт / Low-Profile")
        self.assertIn("kind_fixed_air", r94["fl"])

        rt500 = by_id["td_303111"]
        self.assertFalse(rt500["b1"])
        self.assertEqual(rt500["seg"], "Башни (1 секция · Оптимум)")
        self.assertIn("kind_fixed_air", rt500["fl"])

        ag300 = by_id["115739747"]
        self.assertEqual(ag300["c3"], "—")
        self.assertIn("missing_noise", ag300["fl"])

        nhp1 = by_id["108635503"]
        self.assertEqual(nhp1["c3"], "≤10 дБ")

        rave3 = by_id["115740010"]
        self.assertEqual(rave3["c3"], "—")


class TestWave8HeadphonesBatteryFixes(unittest.TestCase):
    def test_parse_headphone_hours_units_and_bounds(self):
        self.assertEqual(peripherals._parse_headphone_hours("Время разговора до 6000 мин ,Время ожидания до 129600 мин"), 100.0)
        self.assertEqual(
            peripherals._parse_headphone_hours(
                "Время автономной работы наушников Philips TAH2020 составляет до 60 часов в режиме воспроизведения музыки."
            ),
            60.0,
        )
        self.assertEqual(peripherals._parse_headphone_hours("в режиме ожидания до 300 часов, в режиме воспроизведения до 60 часов"), 60.0)
        self.assertEqual(peripherals._parse_headphone_hours("Разговор 240 мин, ожидание 360"), 4.0)
        self.assertIsNone(peripherals._parse_headphone_hours("2000 мАч"))
        self.assertIsNone(peripherals._parse_headphone_hours("212 г"))
        self.assertIsNone(peripherals._parse_headphone_hours("до 1440 ч"))
        self.assertIsNone(peripherals._parse_headphone_hours("до 500 часов в режиме ожидания"))
        self.assertIsNone(peripherals._parse_headphone_hours("2 ч зарядки"))
        self.assertIsNone(peripherals._parse_headphone_hours("не ограничено"))
        self.assertEqual(peripherals._parse_headphone_hours("120"), 120.0)

    def test_headphones_real_battery_regressions(self):
        out = _capture(peripherals, peripherals.analyze_headphones)
        by_id = {r["id"]: r for r in out["records"]}

        self.assertEqual(by_id["129953009"]["m1"], 100)
        self.assertEqual(by_id["163988339"]["m1"], 60)
        self.assertEqual(by_id["156507701"]["m1"], 0)
        self.assertEqual(by_id["dns_5616640"]["m1"], 0)
        self.assertEqual(by_id["4802297"]["m1"], 0)
        self.assertEqual(by_id["4802297"]["c2"], "Провод")

        for r in out["records"]:
            self.assertGreaterEqual(r["m1"], 0, r["id"])
            self.assertLessEqual(r["m1"], 200, r["id"])
            if r["f2"] == "Проводные":
                self.assertEqual(r["m1"], 0, r["id"])


class TestWave6DealRadarFixes(unittest.TestCase):
    def _pair(self, slug, brand, na, pa, nb, pb, m1a=0, m1b=0, m2a=0, m2b=0):
        recs = [
            {"id": "a", "st": "DNS-Shop.kz", "b": brand, "n": na, "p": pa, "main": True, "susp": False, "dup": False, "s": [80]*8, "m1": m1a, "m2": m2a},
            {"id": "b", "st": "Kaspi.kz",    "b": brand, "n": nb, "p": pb, "main": True, "susp": False, "dup": False, "s": [80]*8, "m1": m1b, "m2": m2b},
        ]
        return build_studio.compute_cross_store_deals(recs, [1]*8, slug=slug)

    def test_false_pairs_from_wave5_audit_are_blocked(self):
        cases = [
            ("motherboards", "MSI", "Материнская плата MSI MEG X870E Ace Max, AM5", 480000, "MSI MEG X870E GODLIKE MAX", 976000, 0, 0),
            ("coolers", "ID-COOLING", "Система охлаждения ID-COOLING FX360 INF черная", 32000, "Водоблок ID-COOLING FX360 LCD", 69769, 350, 350),
            ("coolers", "Corsair", "Система охлаждения Corsair iCUE H150i Elite Capellix", 138000, "Corsair iCUE H150i ELITE LCD XT", 256349, 350, 350),
            ("cpus", "Intel", "Процессор Intel Core i5 14600K, LGA1700, OEM", 110000, "Процессор Intel Core i7-14700, LGA1700, OEM", 200000, 14, 20),
            ("headphones", "JBL", "JBL Tune 770NC черный", 45000, "JBL LIVE 770NC черный", 79000, 70, 65),
            ("motherboards", "GIGABYTE", "GIGABYTE B850M EAGLE WIFI6E", 90000, "GIGABYTE B850M AORUS ELITE WIFI6E", 158000, 0, 0),
            ("motherboards", "ASUS", "ASUS Prime B650M-A WiFi", 65000, "ASUS Prime B650M-A WiFi II", 125000, 0, 0),
            ("keyboards", "Varmilo", "Клавиатура ALU87B Bushido", 50000, "Клавиатура ALU87B Celestial", 102000, 1200, 1200),
            ("keyboards", "Varmilo", "Клавиатура ALU81A Terra Nostra", 55000, "Клавиатура ALU81A Terra Nova", 89000, 1100, 1100),
            ("coolers", "DeepCool", "DeepCool AG400 BK", 12000, "DeepCool AG400 Digital WH", 21000, 220, 220),
            ("coolers", "DeepCool", "DeepCool AK400", 15000, "DeepCool AK400 Digital WH", 23000, 220, 220),
            ("coolers", "Cooler Master", "Cooler Master MA410P", 18000, "Cooler Master MA410P TUF Gaming Edition", 29500, 180, 180),
            ("coolers", "Zalman", "Zalman ALPHA2 A36 черный", 40000, "Zalman Alpha2 DS A36 черный", 69000, 350, 350),
            ("cases", "AeroCool", "AeroCool P500C", 39000, "AeroCool P500C EVO-G-WT-V1", 60000, 0, 0),
            ("psu", "Zalman", "Zalman ZM850-TMX2 WH", 52000, "Zalman ZM850-TMX2 VIEW", 70000, 850, 850),
            ("mice", "Logitech", "Logitech M650L черный", 21000, "Logitech M650L Left Signature", 30000, 111, 111),
            ("motherboards", "GIGABYTE", "GIGABYTE B760 DS3H AX DDR4", 65000, "GIGABYTE B760 DS3H WIFI6E GEN5", 118000, 0, 0),
            ("motherboards", "GIGABYTE", "GIGABYTE B760M DS3H AX", 58000, "GIGABYTE B760M DS3H WiFi6E Gen5", 98000, 0, 0),
            ("motherboards", "MSI", "MSI PRO Z890-S WIFI6E", 110000, "MSI PRO Z890-S WIFI", 175000, 0, 0),
        ]
        for slug, brand, na, pa, nb, pb, m1a, m1b in cases:
            with self.subTest(slug=slug, na=na, nb=nb):
                self.assertEqual(self._pair(slug, brand, na, pa, nb, pb, m1a, m1b), [])

    def test_exact_same_models_and_shared_long_mpn_still_match(self):
        # Shared exact MPN >= 8 chars keeps SkyHawk AI match
        d1 = self._pair(
            "hdds", "Seagate",
            "16 ТБ Жесткий диск Seagate SkyHawk AI [ST16000VE004]", 480000,
            "HDD Seagate ST16000VE004 16000 Гб", 890109,
            16000, 16000,
        )
        self.assertEqual(len(d1), 1)
        # Same motherboard with casing difference
        d2 = self._pair(
            "motherboards", "MSI",
            "Материнская плата MSI MAG B850M MORTAR WIFI", 140000,
            "MSI MAG B850M MORTAR WIFI", 311098,
        )
        self.assertEqual(len(d2), 1)
        # Same CPU model
        d3 = self._pair(
            "cpus", "AMD",
            "AMD Ryzen 5 7400F OEM", 70000,
            "Процессор AMD Ryzen 5 7400F, AM5, OEM", 125000,
            6, 6,
        )
        self.assertEqual(len(d3), 1)


class TestWave6NonTargetMlAndConfidence(unittest.TestCase):
    def test_non_target_and_spam_items_removed_from_clean_main(self):
        ctrl = {r["id"]: r for r in _capture(peripherals, peripherals.analyze_controllers)["records"]}
        self.assertFalse(ctrl["sh_187703"]["main"])

        hp = {r["id"]: r for r in _capture(peripherals, peripherals.analyze_headphones)["records"]}
        for hid in ("sh_188777", "117262475", "su_9000076628", "su_9000076630", "su_9000076626"):
            self.assertFalse(hp[hid]["main"], hid)

        mice = {r["id"]: r for r in _capture(peripherals, peripherals.analyze_mice)["records"]}
        self.assertFalse(mice["sh_157259"]["main"])
        self.assertFalse(mice["sh_154849"]["main"])
        self.assertTrue(mice["184994375"]["susp"])
        self.assertTrue(mice["185034440"]["susp"])

        vac = {r["id"]: r for r in _capture(vacuums, vacuums.analyze_vacuums)["records"]}
        self.assertFalse(vac["su_484586"]["main"])

        sp = {r["id"]: r for r in _capture(mobile, mobile.analyze_smartphones)["records"]}
        self.assertTrue(sp["141971145"]["susp"])
        self.assertIn("scam_bundle_detected", sp["141971145"]["fl"])

    def test_coffee_and_kettles_ml_converted_to_liters(self):
        cf_recs = _capture(coffee, coffee.analyze_coffee)["records"]
        cf_by_id = {r["id"]: r for r in cf_recs}
        self.assertEqual(cf_by_id["dns_5050288"]["m2"], 1.5)
        self.assertEqual(cf_by_id["dns_9982479"]["m2"], 0.6)
        self.assertEqual(cf_by_id["dns_1168634"]["m2"], 1.2)
        self.assertEqual([r["id"] for r in cf_recs if r["main"] and (r.get("m2") or 0) >= 10], [])

        kt_recs = _capture(kettles, kettles.analyze_kettles)["records"]
        kt_by_id = {r["id"]: r for r in kt_recs}
        for kid in ("td_301704", "td_297576", "td_296933"):
            self.assertEqual(kt_by_id[kid]["m1"], 1.7, kid)
        self.assertEqual([r["id"] for r in kt_recs if (r.get("m1") or 0) >= 10], [])

    def test_spec_confidence_caps_two_or_more_dashes_in_sp_at_med(self):
        two_rows = {
            "sp": [["A", "100 · —"], ["B", "— · 200"], ["C", "ok"], ["D", "ok"], ["E", "ok"], ["F", "ok"]],
            "fl": [], "c1": "A", "c2": "B", "c3": "C", "c4": "D", "susp": False,
        }
        one_row_double = {
            "sp": [["A", "— · — · Android"], ["B", "ok"], ["C", "ok"], ["D", "ok"], ["E", "ok"], ["F", "ok"]],
            "fl": [], "c1": "A", "c2": "B", "c3": "C", "c4": "D", "susp": False,
        }
        for rec in (two_rows, one_row_double):
            lv, pct, _ = an_common.compute_spec_confidence(rec)
            self.assertEqual(lv, "med")
            self.assertLessEqual(pct, 79)

    def test_russian_spec_aliases_recovered_honestly(self):
        wa = _capture(washers, washers.analyze_washers)["records"]
        sh_leak = [r for r in wa if r["st"] == "Shop.kz" and "missing_leak_prot" not in r["fl"]]
        td_leak = [r for r in wa if r["st"] == "Technodom.kz" and "missing_leak_prot" not in r["fl"]]
        self.assertGreaterEqual(len(sh_leak), 10)
        self.assertGreaterEqual(len(td_leak), 10)

        tv = _capture(tvs, tvs.analyze_tvs)["records"]
        self.assertGreater(sum(1 for r in tv if r["st"] == "Technodom.kz" and r["c4"] != "—"), 100)
        self.assertGreater(sum(1 for r in tv if r["st"] == "Shop.kz" and r["c4"] != "—"), 30)

        rv = _capture(robot_vacuums, robot_vacuums.analyze_robot_vacuums)["records"]
        self.assertTrue(any(r["st"] == "Sulpak.kz" and "высота 9.7 см" in str(r["sp"]) for r in rv))

        lp = _capture(laptops, laptops.analyze_laptops)["records"]
        self.assertGreaterEqual(sum(1 for r in lp if r["st"] == "Technodom.kz"), 100)


if __name__ == "__main__":
    unittest.main()

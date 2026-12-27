from __future__ import annotations

import unittest

import analyze_monitors as mon
import analyzers.cases as cases
import analyzers.common as common
import analyzers.coolers as coolers
import analyzers.cpus as cpus
import analyzers.gpus as gpus
import analyzers.motherboards as motherboards
import analyzers.psu as psu
import analyzers.ssds as ssds


def _run_analyzer_capture(mod, fn_name: str) -> tuple[dict, list[dict], dict]:
    """Run an analyzer function in-memory without overwriting data/*.json."""
    captured: dict = {}
    orig_save = mod.save_category_outputs

    def _cap(slug, cfg, records, audit):
        for r in records:
            cf, cfp, cfn = common.compute_spec_confidence(r)
            r["cf"] = cf
            r["cfp"] = cfp
            r["cfn"] = cfn
        captured["cfg"] = cfg
        captured["records"] = records
        captured["audit"] = audit

    mod.save_category_outputs = _cap
    try:
        getattr(mod, fn_name)()
    finally:
        mod.save_category_outputs = orig_save
    return captured["cfg"], captured["records"], captured["audit"]


class TestWave2PcFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.coolers_cfg, cls.coolers_recs, _ = _run_analyzer_capture(coolers, "analyze_coolers")
        cls.cases_cfg, cls.cases_recs, _ = _run_analyzer_capture(cases, "analyze_cases")
        cls.psu_cfg, cls.psu_recs, _ = _run_analyzer_capture(psu, "analyze_psu")
        cls.mb_cfg, cls.mb_recs, _ = _run_analyzer_capture(motherboards, "analyze_motherboards")
        cls.ssds_cfg, cls.ssds_recs, _ = _run_analyzer_capture(ssds, "analyze_ssds")
        cls.cpus_cfg, cls.cpus_recs, _ = _run_analyzer_capture(cpus, "analyze_cpus")
        cls.gpus_cfg, cls.gpus_recs, _ = _run_analyzer_capture(gpus, "analyze_gpus")

        cls.coolers_by_id = {r["id"]: r for r in cls.coolers_recs}
        cls.cases_by_id = {r["id"]: r for r in cls.cases_recs}
        cls.psu_by_id = {r["id"]: r for r in cls.psu_recs}
        cls.mb_by_id = {r["id"]: r for r in cls.mb_recs}
        cls.ssds_by_id = {r["id"]: r for r in cls.ssds_recs}
        cls.cpus_by_id = {r["id"]: r for r in cls.cpus_recs}
        cls.gpus_by_id = {r["id"]: r for r in cls.gpus_recs}

    def test_all_pc_score_labels_length_8(self):
        for cfg in (
            self.coolers_cfg,
            self.cases_cfg,
            self.psu_cfg,
            self.mb_cfg,
            self.ssds_cfg,
            self.cpus_cfg,
            self.gpus_cfg,
        ):
            self.assertEqual(len(cfg["score_labels"]), 8, f"{cfg['slug']} score_labels != 8")

    # --- P0: coolers ---
    def test_coolers_quarantine_case_fans_hubs_and_custom_loop_kits(self):
        for bad_id in (
            "su_3000009313",  # 1STPLAYER FIREMOON M3-W COMBO 3в1
            "su_3000036487",  # Gamemax V4.0 ARGB+PWM HUB
            "su_625098",
            "su_625666",
            "su_3000042485",
            "su_3000010551",
            "su_623494",
            "td_301203",      # Кулер для кейса ARCTIC P14 Pro
            "105652738",      # Thermaltake Pacific C360 Hard Tube Kit
            "sh_169223",      # Pacific C360 Soft Tube
            "sh_169224",      # Pacifice C360 Hard Tube
        ):
            rec = self.coolers_by_id.get(bad_id)
            self.assertIsNotNone(rec, f"Expected cooler record {bad_id}")
            self.assertFalse(rec["main"], f"{bad_id} leaked into main coolers: {rec['n']}")
            self.assertTrue(rec["susp"], f"{bad_id} should be susp=True")

        # Real Kaspi towers/AIOs misnamed by sellers as fan models MUST stay clean
        for keep_id in ("138071955", "139022048", "135465522", "114754318"):
            rec = self.coolers_by_id[keep_id]
            self.assertTrue(rec["main"], f"Real cooler {keep_id} was wrongly filtered out")
            self.assertFalse(rec["susp"], f"Real cooler {keep_id} was wrongly marked suspicious")

    def test_coolers_russian_aliases_and_dns_9271746_honest_flags(self):
        # Shop.kz / Sulpak / Technodom coverage must rise dramatically from 0%
        sh_clean = [r for r in self.coolers_recs if r["st"] == "Shop.kz" and r["main"] and not r["susp"] and not r["dup"]]
        su_clean = [r for r in self.coolers_recs if r["st"] == "Sulpak.kz" and r["main"] and not r["susp"] and not r["dup"]]
        td_clean = [r for r in self.coolers_recs if r["st"] == "Technodom.kz" and r["main"] and not r["susp"] and not r["dup"]]
        self.assertGreater(sum(1 for r in sh_clean if r["cf"] == "high") / len(sh_clean), 0.85)
        # Sulpak raw lacks bearing & radiator material (0/116), so Wave 6's honest >=2 '—' cap puts them at 'med' (79) instead of false 'high' (86)
        self.assertGreater(sum(1 for r in su_clean if r["cf"] in ("high", "med")) / len(su_clean), 0.15)
        # Technodom raw lacks noise/tdp/weight on many cards; after removing COOLER_ELITE_RE faking and capping core missing_* at med
        self.assertGreater(sum(1 for r in td_clean if r["cf"] == "high") / len(td_clean), 0.05)
        self.assertGreater(sum(1 for r in td_clean if r["cf"] in ("high", "med")) / len(td_clean), 0.20)

        # Shop.kz must read "Вес изделия", not "Вес с упаковкой"
        for r in sh_clean[:20]:
            mat_wt = r["sp"][5][1]
            self.assertNotIn("упаковк", mat_wt.lower())

        # dns_9271746 must explain its low confidence with explicit missing_* flags
        lf3 = self.coolers_by_id["dns_9271746"]
        self.assertEqual(lf3["cf"], "low")
        for fl in ("missing_tdp", "missing_noise", "missing_weight"):
            self.assertIn(fl, lf3["fl"])

    # --- P0: monitors ---
    def test_monitors_mspec_normalization_and_store_aliases(self):
        rec_td = {
            "specs_by_name": {
                "Диагональ, дюйм": "27",
                "Разрешение экрана": "2560x1440",
                "Частота обновления кадров, Гц": "180",
                "Яркость матрицы, кд/м²": "350",
                "Время отклика, мс": "1",
                "Статическая контрастность": "1000:1",
                "Интерфейс": "2x HDMI, 1x DP",
                "Формат крепления VESA": "100x100 мм",
                "Регулировка положения экрана": "Наклон, Высота, Портрет",
                "Потребление энергии, Вт": "30",
                "Вес с подставкой, кг": "5.1",
            }
        }
        rec_yo = {"specs_by_name": {"Разрешение ёкрана": "1920x1080"}}
        self.assertEqual(mon._mspec(rec_td, "Разрешение экрана"), "2560x1440")
        self.assertEqual(mon._mspec(rec_td, "разрешение   экрана"), "2560x1440")
        self.assertEqual(mon._mspec(rec_yo, "Разрешение екрана"), "1920x1080")
        self.assertEqual(mon._parse_diag_inch("27″ - 68,6 см"), 27.0)
        self.assertEqual(mon._parse_diag_inch("23.8"), 23.8)
        self.assertEqual(mon._parse_weight_kg("2.3 кг - без подставки 2.7 кг - с подставкой"), 2.7)
        self.assertEqual(mon._parse_weight_kg("4.4 кг"), 4.4)

    # --- P1: cases ---
    def test_cases_standard_atx_aliases_and_3u_non_rackmount(self):
        for cid in ("dns_5630436", "dns_5623223", "dns_5456080", "dns_1615607", "dns_5040372"):
            self.assertEqual(self.cases_by_id[cid]["f1"], "ATX", f"{cid} misclassified as {self.cases_by_id[cid]['f1']}")

        for non_rack_id in ("sh_181703", "104030228"):
            rec = self.cases_by_id[non_rack_id]
            self.assertTrue(rec["main"], f"-3U desktop case {non_rack_id} wrongly treated as rackmount")
            self.assertNotIn("Сервер", rec["seg"])

        sh_clean = [r for r in self.cases_recs if r["st"] == "Shop.kz" and r["main"] and not r["susp"] and not r["dup"]]
        td_clean = [r for r in self.cases_recs if r["st"] == "Technodom.kz" and r["main"] and not r["susp"] and not r["dup"]]
        self.assertGreater(sum(1 for r in sh_clean if r["cf"] == "high") / len(sh_clean), 0.85)
        self.assertGreater(sum(1 for r in td_clean if r["cf"] == "high") / len(td_clean), 0.40)
        self.assertGreater(sum(1 for r in td_clean if r["c3"] != "Без вент."), 20)

    # --- P1: psu ---
    def test_psu_verified_fixes_aliases_and_honest_confidence(self):
        thor = self.psu_by_id["dns_9197949"]
        self.assertEqual(thor["f1"], "80+ Platinum")
        self.assertIn("datasheet_corrected", thor["fl"])

        pn750 = self.psu_by_id["sh_186200"]
        self.assertEqual(pn750["f1"], "80+ Gold")
        self.assertFalse(pn750["b2"])  # non-modular

        sp850 = self.psu_by_id["sh_193769"]
        self.assertEqual(sp850["f1"], "80+ Gold")
        self.assertTrue(sp850["b2"])   # modular SFX

        # Ensure Shop.kz PSUs do NOT leak dangerous Tier E/F units into clean list
        sh_clean = [r for r in self.psu_recs if r["st"] == "Shop.kz" and r["main"] and not r["susp"] and not r["dup"]]
        self.assertTrue(all("Tier F" not in r["c2"] and "Tier E" not in r["c2"] for r in sh_clean))
        # Ensure PSUs missing connectors/protections/cooling carry explicit flags
        for r in self.psu_recs:
            if "CPU: —" in r["sp"][4][1] or "PCIe: —" in r["sp"][4][1]:
                self.assertIn("missing_connectors", r["fl"])

    def test_psu_sulpak_boolean_protections_and_non_modular_space(self):
        orig_load_raw = psu.load_raw
        orig_extra = psu.load_extra_store_raws
        try:
            psu.load_raw = lambda slug: []
            psu.load_extra_store_raws = lambda slug: [{
                "id": "su_test_psu",
                "title": "Блок питания DeepCool PK650D 650W",
                "brand": "DeepCool",
                "url": "https://www.sulpak.kz/g/test",
                "price": 32000,
                "store": "Sulpak.kz",
                "_ok": True,
                "specs_by_name": {
                    "Мощность": "650 Вт",
                    "Форм-фактор БП": "ATX",
                    "Система кабелей": "Не модульная",
                    "Разъемы для питания процессора (CPU)": "8",
                    "Разъемы для питания видеокарты (PCI-E)": "3",
                    "Система охлаждения": "Вентилятор 12 см",
                    "Защита от короткого замыкания (SCP)": "Да",
                    "Защита от перегрузки (OPP/OLP)": "Да",
                    "Защита от перенапряжения (OVP/UVP)": "Да",
                },
            }]
            _, recs, _ = _run_analyzer_capture(psu, "analyze_psu")
            r = recs[0]
            self.assertFalse(r["b2"])
            self.assertIn("SCP", r["sp"][5][1])
            self.assertIn("OPP/OLP", r["sp"][5][1])
            self.assertIn("OVP/UVP", r["sp"][5][1])
        finally:
            psu.load_raw = orig_load_raw
            psu.load_extra_store_raws = orig_extra

    # --- P1: motherboards ---
    def test_motherboards_shopkz_sulpak_technodom_parsing(self):
        sh_clean = [r for r in self.mb_recs if r["st"] == "Shop.kz" and r["main"] and not r["susp"] and not r["dup"]]
        su_clean = [r for r in self.mb_recs if r["st"] == "Sulpak.kz" and r["main"] and not r["susp"] and not r["dup"]]
        self.assertGreater(sum(1 for r in sh_clean if r["cf"] == "high") / len(sh_clean), 0.85)
        self.assertTrue(all("~" not in r["sp"][4][1] for r in sh_clean))  # M.2 parsed directly from "Разъемы для SSD"
        self.assertTrue(any("missing_audio" in r["fl"] for r in su_clean))
        self.assertTrue(any("256" in r["sp"][2][1] for r in sh_clean))  # Latin 'a' typo key "Maксимальный объем..."

        # Technodom B760/A520 formats, DDR type, Wi-Fi
        td_228210 = self.mb_by_id["td_228210"]
        self.assertEqual(td_228210["f3"], "microATX")
        self.assertEqual(td_228210["f2"], "A520")

    # --- P1/P2: ssds ---
    def test_ssds_tbw_small_capacity_and_raw_sku_filter(self):
        # <64 GB drives must show "—" instead of distorted TBW/TB
        self.assertIn("(—)", self.ssds_by_id["149597603"]["sp"][4][1])
        self.assertIn("(—)", self.ssds_by_id["147799570"]["sp"][4][1])
        # >=64 GB drives with missing TBW now use honest lower fallback (200 TBW/ТБ -> ~24 TBW for 120 GB)
        self.assertIn("200 TBW/ТБ", self.ssds_by_id["171505082"]["sp"][4][1])

        for sku_id in ("171505082", "178776801", "192291179"):
            rec = self.ssds_by_id[sku_id]
            self.assertTrue(rec["susp"], f"Raw SKU SSD {sku_id} should be susp=True")
            self.assertIn("raw_sku_nobrand", rec["fl"])

    # --- P1: cpus & gpus ---
    def test_cpus_socket_freq_and_sulpak_750w_tdp_guard(self):
        self.assertEqual(cpus._normalize_socket("", "Intel Core i3 Processor 10105F 1200"), "LGA1200")
        i3 = self.cpus_by_id["su_624016"]
        self.assertEqual(i3["f1"], "LGA1200")
        self.assertIn("3.7 ГГц", i3["c3"])

        td_cpu = self.cpus_by_id["td_285710"]
        self.assertIn("3.7–5.0 ГГц", td_cpu["c3"])

        # Sulpak "Расчетная мощность: 750 Вт" must NOT corrupt Ryzen 7 9800X3D TDP
        r9800 = self.cpus_by_id["su_633310"]
        self.assertIn("120 Вт", r9800["c3"])
        self.assertNotIn("750", r9800["c3"])

        # Shop.kz CPUs missing year must carry missing_year
        sh_cpu = self.cpus_by_id["sh_173575"]
        self.assertIn("missing_year", sh_cpu["fl"])
        self.assertIn("3.5–3.8 ГГц", sh_cpu["c3"])

    def test_gpus_dns_fan_counts_and_no_bogus_1fan_fallback(self):
        self.assertEqual(self.gpus_by_id["dns_4825018"]["c3"], "3 вент.")
        self.assertEqual(self.gpus_by_id["dns_5078731"]["c3"], "3 вент.")
        self.assertEqual(self.gpus_by_id["dns_5633412"]["c3"], "2 вент.")
        self.assertEqual(self.gpus_by_id["sh_192905"]["c3"], "1 вент.")
        self.assertEqual(self.gpus_by_id["sh_192905"]["c4"], "300 Вт")

        # Synthetic GPU with "Активное" cooling and NO fan count must NOT be tagged "1 вент. / пассив"
        orig_load_raw = gpus.load_raw
        orig_extra = gpus.load_extra_store_raws
        try:
            gpus.load_raw = lambda slug: []
            gpus.load_extra_store_raws = lambda slug: [{
                "id": "dns_test_unknown_fans",
                "title": "Видеокарта Custom RTX 4070",
                "brand": "PNY",
                "url": "https://www.dns-shop.kz/product/test",
                "price": 320000,
                "store": "DNS-Shop.kz",
                "_ok": True,
                "specs_by_name": {
                    "Графический процессор": "GeForce RTX 4070",
                    "Объем видеопамяти": "12 ГБ",
                    "Тип охлаждения": "активное воздушное",
                },
            }]
            _, recs, _ = _run_analyzer_capture(gpus, "analyze_gpus")
            r = recs[0]
            self.assertEqual(r["f3"], "Не указано")
            self.assertIn("missing_fans", r["fl"])
            self.assertIn("missing_freq", r["fl"])
        finally:
            gpus.load_raw = orig_load_raw
            gpus.load_extra_store_raws = orig_extra


if __name__ == "__main__":
    unittest.main()

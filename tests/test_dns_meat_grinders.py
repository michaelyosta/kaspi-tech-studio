import json
from pathlib import Path
import unittest

from analyzers.common import filter_records_for_preset
from dns_meat_grinders import (
    normalize_dns_mg_item,
    parse_dns_mg_brand_and_title,
    parse_dns_mg_materials,
)


class TestDnsMeatGrinders(unittest.TestCase):
    def test_brand_canonicalization_and_multiword_brands(self):
        self.assertEqual(
            parse_dns_mg_brand_and_title("Мясорубка электрическая РЕДМОНД RMG-1216 черный"),
            ("REDMOND", "РЕДМОНД RMG-1216 черный"),
        )
        self.assertEqual(
            parse_dns_mg_brand_and_title("Мясорубка электрическая Redmond RMG-1235 черный"),
            ("REDMOND", "Redmond RMG-1235 черный"),
        )
        self.assertEqual(
            parse_dns_mg_brand_and_title("Мясорубка электрическая VIATTO VA-MG82S серый"),
            ("Viatto", "VIATTO VA-MG82S серый"),
        )
        self.assertEqual(
            parse_dns_mg_brand_and_title("Мясорубка электрическая making Oasis everywhere MG-DM1 серый"),
            ("Oasis", "making Oasis everywhere MG-DM1 серый"),
        )
        self.assertEqual(
            parse_dns_mg_brand_and_title("Мясорубка электрическая Galaxy GL2400 серый"),
            ("Galaxy LINE", "Galaxy GL2400 серый"),
        )
        self.assertEqual(
            parse_dns_mg_brand_and_title("Мясорубка электрическая Zigmund & Shtain ZMG-043 черный"),
            ("Zigmund & Shtain", "Zigmund & Shtain ZMG-043 черный"),
        )
        self.assertEqual(
            parse_dns_mg_brand_and_title("Мясорубка электрическая POLARIS PMG 2590 черный"),
            ("Polaris", "POLARIS PMG 2590 черный"),
        )

    def test_materials_bracket_parsing_and_typo_fix(self):
        body, tray, typo = parse_dns_mg_materials(
            "Мясорубка электрическая Bosch MFW 68640 [2200 Вт, 4.3 кг/мин, корпус - металл, пластик, лоток - нержавеюшая сталь, реверс]",
            "металл, пластик, нержавеюшая сталь",
        )
        self.assertEqual(body, "металл, пластик")
        self.assertEqual(tray, "нержавеющая сталь")
        self.assertTrue(typo)

        # Single labeled material in bracket must NOT copy into the missing part
        body2, tray2, typo2 = parse_dns_mg_materials(
            "Мясорубка электрическая Kenwood MG510 [корпус - алюминий, реверс]",
            "алюминий",
        )
        self.assertEqual(body2, "алюминий")
        self.assertEqual(tray2, "")
        self.assertFalse(typo2)

    def test_normalize_priced_and_unpriced_items(self):
        priced_item = {
            "code": "1360140",
            "title": "Мясорубка электрическая DEXP MGL-2200S серый",
            "title_attr": "Мясорубка электрическая DEXP MGL-2200S серый [2200 Вт, 3 кг/мин, корпус - металл, лоток - металл, реверс]",
            "url": "https://www.dns-shop.kz/product/b477489566521b80/masorubka-elektriceskaa-dexp-mgl-2200s-seryj/",
            "price_text": "44 270 ₸",
            "installment_text": "46 600 ₸ в рассрочку",
            "rating_text": "4.76 |1.5k отзывов",
            "specs": {
                "Макс. мощность": "2200 Вт",
                "Производительность": "3 кг/мин",
                "Система реверса": "есть",
                "Материалы": "металл, металл",
                "Насадки": "для приготовления колбас, для кеббе",
            },
            "avail_text": "В наличии в 4 магазинах",
        }
        rec = normalize_dns_mg_item(priced_item, scraped_at="2026-12-24T00:00:00+00:00", city="Темиртау")
        self.assertIsNotNone(rec)
        self.assertTrue(rec["in_stock"])
        self.assertEqual(rec["id"], "dns_mg_1360140")
        self.assertEqual(rec["store"], "DNS-Shop.kz")
        self.assertEqual(rec["price"], 44270)
        self.assertEqual(rec["installment_price"], 46600)
        self.assertEqual(rec["reviews_count"], 1500)
        self.assertEqual(rec["specs"]["mg*body_material"], "металл")
        self.assertEqual(rec["specs"]["mg*tray_material"], "металл")
        self.assertEqual(rec["specs"]["mg*reverse"], "true")

        unpriced_item = dict(priced_item, code="999999", price_text="", avail_text="Уведомить")
        rec_u = normalize_dns_mg_item(unpriced_item, scraped_at="2026-12-24T00:00:00+00:00", city="Темиртау")
        self.assertIsNotNone(rec_u)
        self.assertFalse(rec_u["in_stock"])
        self.assertEqual(rec_u["price"], 0)

        # Priced cards marked as "Аналоги", "Уведомить", or /product/analog/ must also be excluded
        for bad_avail, bad_url in [
            ("Аналоги", priced_item["url"]),
            ("Уведомить", priced_item["url"]),
            ("", "https://www.dns-shop.kz/product/analog/abc123/masorubka-test/"),
        ]:
            bad_item = dict(priced_item, code="888888", avail_text=bad_avail, url=bad_url)
            rec_b = normalize_dns_mg_item(bad_item, scraped_at="2026-12-24T00:00:00+00:00", city="Темиртау")
            self.assertIsNotNone(rec_b)
            self.assertFalse(rec_b["in_stock"], f"Expected unavailable for avail={bad_avail!r}, url={bad_url!r}")

    def test_studio_bundle_presets_methodology_and_spa_json(self):
        bundle = json.loads(Path("data/meat_grinders_studio.json").read_text(encoding="utf-8"))
        cfg, recs, audit = bundle["cfg"], bundle["records"], bundle["audit"]

        self.assertEqual(cfg["slug"], "meat_grinders")
        self.assertEqual(len(cfg["score_labels"]), 8)
        self.assertGreaterEqual(len(recs), 140)
        self.assertTrue(all(r["p"] > 0 for r in recs))
        self.assertTrue(all(r.get("st") == "DNS-Shop.kz" for r in recs))
        for r in recs:
            self.assertNotIn("/product/analog/", r["u"].lower())
            av = str(dict(r["sp"]).get("Наличие (DNS)", "")).lower()
            self.assertNotIn("аналог", av)
            self.assertNotIn("уведом", av)
            self.assertTrue(av, f"Expected non-empty availability status on {r['n']}")
        # Fresh store.sqlite import: 148 DNS meat grinders (69 in stock, 79 on order), 144 clean
        self.assertEqual(audit["total_models"], 148)
        self.assertEqual(len(recs), 148)
        self.assertEqual(audit["clean_main_models"], 144)
        self.assertEqual(audit["breakdown"]["separated"], 0)
        self.assertEqual(audit["store_totals"], {"DNS-Shop.kz": 148})
        self.assertEqual(audit["store_counts"], {"DNS-Shop.kz": 144})

        # Every constrained preset must be non-empty and obey its constraints
        for pr in cfg["presets"]:
            sub = [r for r in filter_records_for_preset(recs, pr) if not r["dup"]]
            self.assertGreater(len(sub), 0, f"Preset {pr['id']} returned 0 clean models")
            if pr["id"] == "metal":
                self.assertTrue(all(r["b2"] is True for r in sub))
            elif pr["id"] == "heavy":
                self.assertTrue(all(r["m1"] >= 2.5 and r["b1"] is True for r in sub))
            elif pr["id"] == "home":
                self.assertTrue(all(r["b1"] is True for r in sub))

        # Studio SPA category JSON & methodology check (no legacy HTML)
        self.assertFalse(Path("studio/meat_grinders.html").exists(), "Legacy studio/meat_grinders.html should be removed")
        spa_path = Path("studio/data/categories/meat_grinders.json")
        self.assertTrue(spa_path.is_file(), f"Missing {spa_path}")
        spa_bundle = json.loads(spa_path.read_text(encoding="utf-8"))
        self.assertIn("Мясорубки DNS", spa_bundle["cfg"]["title"])
        self.assertIn("Производительность (кг/мин)", spa_bundle["cfg"]["score_labels"])
        spa_recs = spa_bundle["records"]
        self.assertEqual(len(spa_recs), 148)
        self.assertEqual(spa_bundle["audit"]["total_models"], 148)
        self.assertTrue(all(r.get("st") == "DNS-Shop.kz" for r in spa_recs))
        self.assertTrue(all("dns-shop.kz/product/" in str(r.get("u", "")) for r in spa_recs))
        self.assertTrue(all("/product/analog/" not in str(r.get("u", "")).lower() for r in spa_recs))

        meth_all = json.loads(Path("studio/data/methodology.json").read_text(encoding="utf-8"))
        self.assertIn("meat_grinders", meth_all)
        self.assertEqual(len(meth_all["meat_grinders"]["criteria"]), 8)

        shell_html = Path("web/index.html").read_text(encoding="utf-8")
        self.assertIn('id="methodologyModal"', shell_html)


if __name__ == "__main__":
    unittest.main()

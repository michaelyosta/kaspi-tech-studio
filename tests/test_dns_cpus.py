import json
from pathlib import Path
import unittest

from dns_cpus import (
    normalize_dns_cpu_item,
    parse_dns_cpu_brand_and_title,
    parse_dns_cpu_specs,
)


class TestDnsCpus(unittest.TestCase):
    def test_parse_dns_cpu_brand_and_title(self):
        b, t = parse_dns_cpu_brand_and_title("Процессор AMD Ryzen 9 9950X3D2 BOX")
        self.assertEqual(b, "AMD")
        self.assertEqual(t, "AMD Ryzen 9 9950X3D2 BOX")

        b2, t2 = parse_dns_cpu_brand_and_title(
            "Процессор Intel Core i7-13700 BOX [LGA 1700, 16-ядерный, 8P x 2.1 ГГц, TDP 219 Вт]"
        )
        self.assertEqual(b2, "Intel")
        self.assertEqual(t2, "Intel Core i7-13700 BOX")

    def test_parse_dns_cpu_specs_am5_and_hybrid_lga1700(self):
        # AM5 single-core-group + Radeon 740M iGPU + L3 + DDR5
        specs, _ = parse_dns_cpu_specs(
            {"Сокет": "AM5", "Общее количество ядер": "6", "Производительные ядра": "6 x 3.5 ГГц - 5.0 ГГц", "Тепловыделение": "65 Вт"},
            "",
            "Процессор AMD Ryzen 5 8500G OEM [AM5, 6-ядерный, 6 x 3.5 ГГц, L2 - 6 МБ, L3 - 16 МБ, 2 х DDR5-5200 МГц, AMD Radeon 740M, TDP 65 Вт]",
            "AMD Ryzen 5 8500G OEM",
        )
        self.assertEqual(specs["cpus*socket"], "AM5")
        self.assertEqual(specs["cpus*delivery type"], "OEM")
        self.assertEqual(specs["cpus*number of cores"], "6")
        self.assertEqual(specs["cpus*cpu frequency"], "3500 МГц")
        self.assertEqual(specs["cpus*maximum processor frequency"], "5000 МГц")
        self.assertEqual(specs["cpus*l3 cache capacity"], "16 МБ")
        self.assertEqual(specs["cpus*integrated graphics core"], "true")

        # Hybrid LGA1700 P+E cores parsed cleanly from bracket fallback + socket spacing normalized
        specs2, _ = parse_dns_cpu_specs(
            {},
            "",
            "Процессор Intel Core i5-14400F BOX [LGA 1700, 6P x 2.5 ГГц, 4E x 1.8 ГГц, L2 - 9.5 МБ, L3 - 20 МБ, 2 х DDR4, DDR5-4800 МГц, TDP 65 Вт]",
            "Intel Core i5-14400F BOX",
        )
        self.assertEqual(specs2["cpus*socket"], "LGA1700")
        self.assertEqual(specs2["cpus*delivery type"], "BOX")
        self.assertEqual(specs2["cpus*number of cores"], "10")
        self.assertEqual(specs2["cpus*cpu frequency"], "2500 МГц")
        self.assertEqual(specs2["cpus*l3 cache capacity"], "20 МБ")
        self.assertEqual(specs2["cpus*integrated graphics core"], "false")

    def test_normalize_dns_cpu_item(self):
        item = {
            "id": "7a08887c-1a5a-47b3-a738-80c30f8e78a7",
            "code": "9360060",
            "title": "Процессор AMD Ryzen 9 9950X3D2 BOX",
            "title_attr": "Процессор AMD Ryzen 9 9950X3D2 BOX [AM5, 16-ядерный, 16 x 4.3 ГГц, L2 - 16 МБ, L3 - 192 МБ, 2 х DDR5-5600 МГц, AMD Radeon Graphics, TDP 200 Вт]",
            "url": "https://www.dns-shop.kz/product/7a08887c1a5ae78a/processor-amd-ryzen-9-9950x3d2-box/",
            "price_text": "591 190 ₸",
            "installment_text": "622 290 ₸ в рассрочку",
            "rating_text": "4.98 |28 отзывов",
            "specs": {
                "Графика": "AMD Radeon Graphics",
                "Общее количество ядер": "16",
                "Производительные ядра": "16 x 4.3 ГГц - 5.6 ГГц",
                "Сокет": "AM5",
                "Тепловыделение": "200 Вт",
            },
            "avail_text": "При заказе послезавтра",
        }
        rec = normalize_dns_cpu_item(item, scraped_at="2026-12-21T19:33:00+00:00", city="Темиртау")
        self.assertIsNotNone(rec)
        self.assertEqual(rec["id"], "dns_9360060")
        self.assertEqual(rec["store"], "DNS-Shop.kz")
        self.assertEqual(rec["brand"], "AMD")
        self.assertEqual(rec["price"], 591190)
        self.assertEqual(rec["installment_price"], 622290)
        self.assertEqual(rec["rating"], 4.98)
        self.assertEqual(rec["reviews_count"], 28)
        self.assertEqual(rec["specs"]["cpus*socket"], "AM5")
        self.assertEqual(rec["specs"]["cpus*l3 cache capacity"], "192 МБ")

    def test_studio_cpus_bundle_and_spa_json_include_both_stores(self):
        bundle = json.loads(Path("data/cpus_studio.json").read_text(encoding="utf-8"))
        recs = bundle["records"]
        stores = {r.get("st") for r in recs}
        self.assertIn("Kaspi.kz", stores)
        self.assertIn("DNS-Shop.kz", stores)

        dns_recs = [r for r in recs if r.get("st") == "DNS-Shop.kz"]
        self.assertGreaterEqual(len(dns_recs), 200)
        # Fresh store.sqlite import: exactly 278 DNS CPUs
        self.assertEqual(len(dns_recs), 278)
        high_cf = sum(1 for r in dns_recs if r.get("cf") == "high")
        self.assertGreater(high_cf / len(dns_recs), 0.90, "Expected >90% of DNS CPUs to have high confidence (honest cpu_estimated cap)")

        # Verify popular DNS-only / China-spec F models matched properly
        r_13490 = [r for r in dns_recs if "13490F" in r["n"]]
        self.assertTrue(r_13490)
        self.assertEqual(r_13490[0]["f1"], "LGA1700")
        self.assertGreaterEqual(r_13490[0]["s"][0], 70)

        # Verify Studio SPA category JSON has multi-store title & DNS product links (and no legacy HTML)
        self.assertFalse(Path("studio/cpus.html").exists(), "Legacy studio/cpus.html should be removed")
        spa_path = Path("studio/data/categories/cpus.json")
        self.assertTrue(spa_path.is_file(), f"Missing {spa_path}")
        spa_bundle = json.loads(spa_path.read_text(encoding="utf-8"))
        self.assertIn("Процессоры", spa_bundle["cfg"]["title"])
        spa_recs = spa_bundle["records"]
        spa_stores = {r.get("st") for r in spa_recs}
        self.assertIn("Kaspi.kz", spa_stores)
        self.assertIn("DNS-Shop.kz", spa_stores)
        spa_dns = [r for r in spa_recs if r.get("st") == "DNS-Shop.kz"]
        self.assertGreaterEqual(len(spa_dns), 200)
        self.assertEqual(len(spa_dns), 278)
        self.assertTrue(any("dns-shop.kz/product/" in str(r.get("u", "")) for r in spa_dns))


if __name__ == "__main__":
    unittest.main()

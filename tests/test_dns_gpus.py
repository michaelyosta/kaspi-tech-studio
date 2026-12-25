import json
from pathlib import Path
import unittest

from dns_gpus import (
    infer_dns_cooling,
    normalize_dns_gpu_item,
    parse_dns_brand_and_title,
    parse_dns_memory,
    parse_dns_prices,
    parse_dns_rating,
)


class TestDnsGpus(unittest.TestCase):
    def test_parse_dns_prices_handles_discounts_and_installments(self):
        p, old, inst, note = parse_dns_prices("539 990 ₸634 690", "568 410 ₸ в рассрочку")
        self.assertEqual(p, 539990)
        self.assertEqual(old, 634690)
        self.assertEqual(inst, 568410)
        self.assertEqual(note, "")

        p2, old2, inst2, note2 = parse_dns_prices("13 954 990\xa0₸", "Требуется предоплата")
        self.assertEqual(p2, 13954990)
        self.assertIsNone(old2)
        self.assertIsNone(inst2)
        self.assertEqual(note2, "Требуется предоплата")

    def test_parse_dns_rating_and_brand_and_cooling(self):
        self.assertEqual(parse_dns_rating("4.89 |750 отзывов"), (4.89, 750))
        self.assertEqual(parse_dns_rating("нет отзывов"), (0.0, 0))
        self.assertEqual(parse_dns_rating("4.7 |1.2K отзывов"), (4.7, 1200))

        brand, title, is_egpu = parse_dns_brand_and_title(
            "Внешний бокс с видеокартой GIGABYTE GeForce RTX 5060 Ti AORUS AI BOX [GV-N506TIXEB-16GD]"
        )
        self.assertEqual(brand, "GIGABYTE")
        self.assertTrue(is_egpu)
        self.assertTrue(title.startswith("eGPU-бокс "))

        b2, t2, e2 = parse_dns_brand_and_title("Видеокарта Inno3D GeForce RTX 5080 X3 OC [N50803-16D7X-17603930]")
        self.assertEqual(b2, "INNO3D")
        self.assertFalse(e2)
        fans, _ = infer_dns_cooling(t2, b2)
        self.assertEqual(fans, 3)

        fans_nitro, _ = infer_dns_cooling("Sapphire AMD Radeon RX 9070 XT NITRO+ OC [11348-01-20G]", "Sapphire")
        self.assertEqual(fans_nitro, 3)
        fans_inf2, _ = infer_dns_cooling("Palit GeForce RTX 5060 Infinity 2 OC", "Palit")
        self.assertEqual(fans_inf2, 2)

        vram_s, mt_s = parse_dns_memory("GDDR6", "ASUS GeForce RTX 3050 Phoenix [PH-RTX3050-8G]")
        self.assertEqual(vram_s, "8 ГБ")
        self.assertEqual(mt_s, "GDDR6")

    def test_normalize_dns_gpu_item(self):
        item = {
            "id": "abc-123",
            "code": "5626206",
            "title": "Видеокарта GIGABYTE AMD Radeon 9070 XT GAMING OC [GV-R9070XTGAMING OC-16GD]",
            "url": "https://www.dns-shop.kz/product/test-9070xt/",
            "price_text": "529 990 ₸",
            "installment_text": "557 890 ₸ в рассрочку",
            "rating_text": "4.95 |21 отзыв",
            "specs": {
                "Интерфейс": "PCIe 5.0",
                "Частота видеочипа": "от 2400 МГц до 3060 МГц",
                "Видеопамять": "16 ГБ GDDR6",
                "Шина памяти": "256 бит",
                "Видеоразъемы": "2 x DisplayPort, 2 x HDMI",
            },
            "avail_text": "В наличии в 1 магазине",
        }
        rec = normalize_dns_gpu_item(item, scraped_at="2026-12-21T02:52:50+00:00", city="Темиртау")
        self.assertIsNotNone(rec)
        self.assertEqual(rec["id"], "dns_5626206")
        self.assertEqual(rec["store"], "DNS-Shop.kz")
        self.assertEqual(rec["brand"], "GIGABYTE")
        self.assertEqual(rec["price"], 529990)
        self.assertEqual(rec["installment_price"], 557890)
        self.assertEqual(rec["specs"]["videocards*gpu memory capacity"], "16 ГБ")
        self.assertEqual(rec["specs"]["videocards*gpu memory type"], "GDDR6")
        self.assertEqual(rec["specs"]["videocards*number of fans"], "3")

    def test_studio_gpus_bundle_and_spa_json_include_both_stores(self):
        bundle = json.loads(Path("data/gpus_studio.json").read_text(encoding="utf-8"))
        recs = bundle["records"]
        stores = {r.get("st") for r in recs}
        self.assertIn("Kaspi.kz", stores)
        self.assertIn("DNS-Shop.kz", stores)

        # Verify GIGABYTE Radeon 9070 XT (without "RX") recognized properly
        gb_9070 = [r for r in recs if r.get("st") == "DNS-Shop.kz" and "GV-R9070XTGAMING" in r["n"]]
        self.assertTrue(gb_9070, "Expected GIGABYTE Radeon 9070 XT DNS record")
        self.assertEqual(gb_9070[0]["c1"], "RX 9070 XT")
        self.assertTrue(gb_9070[0]["main"])

        # Verify external eGPU box is cleanly separated
        egpu = [r for r in recs if "AI BOX" in r["n"]]
        self.assertTrue(egpu, "Expected eGPU AI BOX DNS record")
        self.assertFalse(egpu[0]["main"])
        self.assertEqual(egpu[0]["seg"], "Внешние eGPU-боксы")

        # Verify Studio SPA category JSON includes multi-store title & DNS product links (and no legacy HTML)
        self.assertFalse(Path("studio/gpus.html").exists(), "Legacy studio/gpus.html should be removed")
        spa_path = Path("studio/data/categories/gpus.json")
        self.assertTrue(spa_path.is_file(), f"Missing {spa_path}")
        spa_bundle = json.loads(spa_path.read_text(encoding="utf-8"))
        self.assertIn("Видеокарты (Kaspi + DNS)", spa_bundle["cfg"]["title"])
        spa_recs = spa_bundle["records"]
        spa_stores = {r.get("st") for r in spa_recs}
        self.assertIn("Kaspi.kz", spa_stores)
        self.assertIn("DNS-Shop.kz", spa_stores)
        self.assertTrue(any("dns-shop.kz/product/" in str(r.get("u", "")) for r in spa_recs))
        # Fresh store.sqlite import: exactly 272 DNS GPUs flow through to the SPA bundle
        self.assertEqual(sum(1 for r in spa_recs if r.get("st") == "DNS-Shop.kz"), 272)

        # Store switcher UI stays present in SPA category module
        cat_js = Path("web/assets/category.js").read_text(encoding="utf-8")
        self.assertIn("storeBar", cat_js)

    def test_dns_audit_fixes_rating_ddr4_fans_and_high_confidence(self):
        # 1. Brand rating placeholder must NOT produce fake 5.0 rating
        self.assertEqual(parse_dns_rating("5.0 | рейтинг бренда"), (0.0, 0))
        self.assertEqual(parse_dns_rating("4.95 рейтинг бренда"), (0.0, 0))

        # 2. DDR4 GT 1030 memory parsed properly
        self.assertEqual(parse_dns_memory("2 ГБ DDR4", "MSI GT 1030 2G LP"), ("2 ГБ", "DDR4"))

        # 3. Brand-scoped cooling fan rules & Custom Loop waterblocks
        self.assertEqual(infer_dns_cooling("Gainward GeForce RTX 5080 Phoenix", "Gainward")[0], 3)
        self.assertEqual(infer_dns_cooling("ASUS GeForce RTX 3050 Phoenix", "ASUS")[0], 1)
        self.assertEqual(infer_dns_cooling("GIGABYTE GeForce RTX 5080 WINDFORCE OC SFF [GV-N5080WF3OC-16GD]", "GIGABYTE")[0], 3)
        self.assertEqual(infer_dns_cooling("Sapphire AMD Radeon RX 9070 XT PULSE", "Sapphire")[0], 3)
        self.assertEqual(infer_dns_cooling("Sapphire AMD Radeon RX 9060 XT PULSE", "Sapphire")[0], 2)
        self.assertEqual(infer_dns_cooling("Sapphire AMD Radeon RX 6400 PULSE", "Sapphire")[0], 1)
        self.assertIn("жидкост", infer_dns_cooling("ASUS ROG Astral LC GeForce RTX 5090", "ASUS")[1].lower())
        fans_wb, cool_wb = infer_dns_cooling("GIGABYTE GeForce RTX 5080 AORUS XTREME WATERFORCE WB", "GIGABYTE")
        self.assertEqual(fans_wb, 0)
        self.assertIn("водоблок", cool_wb.lower())

        # 4. Real Studio DNS records have cf=='high' and WB cards separated from main
        bundle = json.loads(Path("data/gpus_studio.json").read_text(encoding="utf-8"))
        dns_recs = [r for r in bundle["records"] if r.get("st") == "DNS-Shop.kz"]
        high_dns = sum(1 for r in dns_recs if r.get("cf") == "high")
        self.assertGreaterEqual(high_dns, int(len(dns_recs) * 0.9), f"Too few high-confidence DNS GPUs: {high_dns}/{len(dns_recs)}")
        wb_in_main = [r for r in dns_recs if r["main"] and r["id"] in ("dns_5078789", "dns_5612405")]
        self.assertEqual(wb_in_main, [])


if __name__ == "__main__":
    unittest.main()

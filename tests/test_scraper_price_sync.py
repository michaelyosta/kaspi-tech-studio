import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import analyzers.common as common
import kaspi_scraper
from kaspi_scraper import scrape_category, sync_catalog_prices


class TestScraperPriceSync(unittest.TestCase):
    def test_sync_updates_prices_preserves_specs_and_marks_delisted(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            raw_path = td_path / "ram_raw.jsonl"
            # Seed existing raw file: id=100 (price will change), id=200 (delisted), id=100 old failed line
            initial = [
                {"id": "100", "title": "Kingston DDR5", "price": 50000, "rating": 4.8, "reviews_count": 10, "_ok": False},
                {
                    "id": "100", "title": "Kingston DDR5", "price": 50000, "rating": 4.8, "reviews_count": 10,
                    "_ok": True, "specs": {"ram*type": "DDR5", "ram*cas latency": "CL30"},
                },
                {
                    "id": "200", "title": "Old Discontinued Kit", "price": 30000, "rating": 4.5, "reviews_count": 5,
                    "_ok": True, "specs": {"ram*type": "DDR4"},
                },
            ]
            with open(raw_path, "w", encoding="utf-8") as f:
                for rec in initial:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")

            fresh_catalog = [
                {"id": "100", "title": "Kingston DDR5 6000", "price": 42990, "rating": 4.9, "reviews_count": 24, "url": "https://kaspi.kz/100"},
                {"id": "300", "title": "Brand New Kit", "price": 65000, "rating": 5.0, "reviews_count": 1, "url": "https://kaspi.kz/300"},
            ]
            stats = sync_catalog_prices(raw_path, fresh_catalog, now_iso="2026-12-15T19:30:00+00:00")
            self.assertEqual(stats["total"], 2)
            self.assertEqual(stats["updated"], 1)
            self.assertEqual(stats["price_changed"], 1)
            self.assertEqual(stats["delisted"], 1)

            # Verify raw file contents directly
            lines = [json.loads(l) for l in raw_path.read_text(encoding="utf-8").splitlines() if l.strip()]
            by_id = {r["id"]: r for r in lines}
            self.assertEqual(by_id["100"]["price"], 42990)
            self.assertEqual(by_id["100"]["reviews_count"], 24)
            self.assertEqual(by_id["100"]["specs"]["ram*cas latency"], "CL30")
            self.assertTrue(by_id["100"]["in_stock"])
            self.assertEqual(by_id["100"]["price_updated_at"], "2026-12-15T19:30:00+00:00")
            self.assertFalse(by_id["200"]["in_stock"])

            # Verify load_raw excludes delisted (in_stock=False) records
            with patch.object(common, "DATA_DIR", td_path):
                loaded = common.load_raw("ram")
                self.assertEqual([r["id"] for r in loaded], ["100"])
                self.assertEqual(loaded[0]["price"], 42990)

    def test_sync_refuses_empty_catalog_and_mass_delist(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            raw_path = td_path / "ram_raw.jsonl"
            records = [
                {"id": str(i), "title": f"Kit {i}", "price": 20000 + i, "_ok": True, "in_stock": True, "price_updated_at": "2026-01-01T00:00:00+00:00"}
                for i in range(1, 21)
            ]
            raw_path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
            orig_bytes = raw_path.read_bytes()

            with self.assertRaises(ValueError):
                sync_catalog_prices(raw_path, [], now_iso="2026-12-15T19:40:00+00:00")
            self.assertEqual(raw_path.read_bytes(), orig_bytes)

            # Partial outage returning only 1 of 20 items must abort without wiping raw data
            with self.assertRaises(ValueError):
                sync_catalog_prices(raw_path, [{"id": "1", "price": 20001}], now_iso="2026-12-15T19:40:00+00:00")
            self.assertEqual(raw_path.read_bytes(), orig_bytes)

    def test_scrape_category_kaspi_outage_does_not_overwrite_catalog_or_delist(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            cat_path = td_path / "ram_catalog.json"
            raw_path = td_path / "ram_raw.jsonl"
            orig_cat = [{"id": "100", "title": "Kingston DDR5", "brand": "Kingston", "price": 50000, "reviews_count": 5}]
            orig_raw = {"id": "100", "title": "Kingston DDR5", "brand": "Kingston", "price": 50000, "_ok": True, "in_stock": True, "price_updated_at": "2026-01-01T00:00:00+00:00"}
            cat_path.write_text(json.dumps(orig_cat), encoding="utf-8")
            raw_path.write_text(json.dumps(orig_raw) + "\n", encoding="utf-8")

            with patch.object(kaspi_scraper, "DATA_DIR", td_path), \
                 patch.object(kaspi_scraper, "fetch_price_buckets", new=AsyncMock(return_value=[])):
                with self.assertRaises(RuntimeError):
                    asyncio.run(scrape_category("ram", refresh_catalog=True))

            self.assertEqual(json.loads(cat_path.read_text(encoding="utf-8")), orig_cat)
            saved_raw = json.loads(raw_path.read_text(encoding="utf-8").strip())
            self.assertTrue(saved_raw["in_stock"])
            self.assertEqual(saved_raw["price_updated_at"], "2026-01-01T00:00:00+00:00")

    def test_cached_catalog_run_does_not_fake_fresh_price_timestamp(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            cat_path = td_path / "ram_catalog.json"
            raw_path = td_path / "ram_raw.jsonl"
            orig_cat = [{"id": "100", "title": "Kingston DDR5", "brand": "Kingston", "price": 50000, "reviews_count": 5}]
            orig_raw = {"id": "100", "title": "Kingston DDR5", "brand": "Kingston", "price": 50000, "_ok": True, "in_stock": True, "price_updated_at": "2026-01-01T00:00:00+00:00"}
            cat_path.write_text(json.dumps(orig_cat), encoding="utf-8")
            raw_path.write_text(json.dumps(orig_raw) + "\n", encoding="utf-8")

            with patch.object(kaspi_scraper, "DATA_DIR", td_path):
                asyncio.run(scrape_category("ram", refresh_catalog=False))

            saved_raw = json.loads(raw_path.read_text(encoding="utf-8").strip())
            self.assertEqual(saved_raw["price_updated_at"], "2026-01-01T00:00:00+00:00")

    def test_sync_preserves_collapsed_color_variant_reviews(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            raw_path = td_path / "smartphones_raw.jsonl"
            initial = {
                "id": "100", "title": "HONOR X9d 8/256 черный", "brand": "HONOR", "price": 150000,
                "rating": 4.9, "reviews_count": 168, "_ok": True, "in_stock": True, "specs": {"ram": "8"},
            }
            raw_path.write_text(json.dumps(initial, ensure_ascii=False) + "\n", encoding="utf-8")

            # Cheapest color variant (id=100) has 0 own reviews; pricier silver variant (id=101) has 168 reviews
            fresh_catalog = [
                {"id": "100", "title": "HONOR X9d 8/256 черный", "brand": "HONOR", "price": 145000, "rating": 0.0, "reviews_count": 0, "url": "https://kaspi.kz/100"},
                {"id": "101", "title": "HONOR X9d 8/256 серебристый", "brand": "HONOR", "price": 149000, "rating": 4.9, "reviews_count": 168, "url": "https://kaspi.kz/101"},
            ]
            sync_catalog_prices(raw_path, fresh_catalog, now_iso="2026-12-21T00:00:00+00:00")
            saved = json.loads(raw_path.read_text(encoding="utf-8").strip())
            self.assertEqual(saved["price"], 145000)
            self.assertEqual(saved["reviews_count"], 168)
            self.assertGreaterEqual(saved["rating"], 4.8)
            self.assertEqual(saved["color_variants"], 2)

    def test_color_words_regex_does_not_collapse_mechanical_switch_colors(self):
        items = [
            {"id": "1", "title": "Razer BlackWidow V4 Green Switch черный", "brand": "Razer", "price": 60000, "rating": 4.9, "reviews_count": 12},
            {"id": "2", "title": "Razer BlackWidow V4 Yellow Switch черный", "brand": "Razer", "price": 62000, "rating": 4.8, "reviews_count": 8},
        ]
        collapsed = kaspi_scraper.collapse_color_variants(items)
        self.assertEqual(len(collapsed), 2)


if __name__ == "__main__":
    unittest.main()

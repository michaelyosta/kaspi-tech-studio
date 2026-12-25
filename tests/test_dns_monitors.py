import json
from pathlib import Path
import unittest

import pandas as pd

from dns_monitors import (
    _expand_contrast_raw,
    normalize_dns_monitor_item,
    parse_dns_monitor_brand_and_title,
    parse_dns_monitor_specs,
)


class TestDnsMonitors(unittest.TestCase):
    def test_parse_dns_monitor_brand_and_title(self):
        b, t, port = parse_dns_monitor_brand_and_title('27" Монитор ARDOR GAMING INFINITY PRO AQ27H1 черный')
        self.assertEqual(b, "ARDOR GAMING")
        self.assertEqual(t, "ARDOR GAMING INFINITY PRO AQ27H1 черный")
        self.assertFalse(port)

        b2, t2, _ = parse_dns_monitor_brand_and_title('24" Монитор Sumsung S24D300 черный')
        self.assertEqual(b2, "Samsung")
        self.assertTrue(t2.startswith("Samsung "))

        b3, t3, port3 = parse_dns_monitor_brand_and_title(
            '15.6" Портативный монитор ASUS ZenScreen MB166C [1920x1080@60 Гц, IPS]'
        )
        self.assertEqual(b3, "ASUS")
        self.assertEqual(t3, "ASUS ZenScreen MB166C")
        self.assertTrue(port3)

    def test_expand_contrast_and_parse_specs(self):
        self.assertEqual(_expand_contrast_raw("OLED, 1.5M:1, 1000 Кд/м²"), "1500000:1")
        self.assertEqual(_expand_contrast_raw("IPS, 1M:1, 400 Кд/м²"), "1000000:1")
        self.assertEqual(_expand_contrast_raw("VA, 5000:1, 300 Кд/м²"), "5000:1")

        specs = parse_dns_monitor_specs(
            {"Диагональ": '31.5"', "Разрешение экрана": "3840x2160", "Тип матрицы": "OLED", "Частота обновления экрана": "240 Гц"},
            "",
            '31.5" Монитор MSI MPG 321URX QD-OLED черный [3840x2160@240 Гц, OLED, 1.5M:1, 1000 Кд/м², 178°/178°, DisplayPort 1.4a, HDMI 2.1 x2, USB Type-C, USB х2 шт, Adaptive-Sync]',
            "MSI MPG 321URX QD-OLED черный",
        )
        self.assertEqual(specs["diagonal_raw"], '31.5"')
        self.assertEqual(specs["resolution_raw"], "3840x2160")
        self.assertEqual(specs["aspect_ratio_raw"], "16:9")
        self.assertEqual(specs["matrix_type_raw"], "OLED (QD-OLED)")
        self.assertEqual(specs["refresh_rate_raw"], "240 Гц")
        self.assertEqual(specs["brightness_raw"], "1000 кд/м²")
        self.assertEqual(specs["contrast_raw"], "1500000:1")
        self.assertIn("DisplayPort 1.4a", specs["interfaces_raw"])
        self.assertIn("HDMI 2.1", specs["interfaces_raw"])
        self.assertIn("USB Type-C", specs["interfaces_raw"])
        self.assertIn("Adaptive-Sync", specs["sync_tech_raw"])
        self.assertEqual(specs["curved_raw"], "false")

        specs_va = parse_dns_monitor_specs(
            {"Диагональ": '27"', "Разрешение экрана": "2560x1440", "Тип матрицы": "VA (Fast VA)", "Частота обновления экрана": "180 Гц"},
            "",
            '27" Монитор ASUS TUF Gaming VG27WQ3B черный [2560x1440@180 Гц, VA, LED, 0.5 мс, 5000:1, 300 Кд/м², 178°/178°, DisplayPort 1.4, HDMI 2.0 x2: 1500R, AMD FreeSync]',
            "ASUS TUF Gaming VG27WQ3B черный",
        )
        self.assertEqual(specs_va["curved_raw"], "true")
        self.assertEqual(specs_va["response_time_raw"], "0.5 мс")
        self.assertEqual(specs_va["sync_tech_raw"], "AMD FreeSync")

    def test_normalize_dns_monitor_item(self):
        item = {
            "id": "8dac9306-9fa7-4bc9-961b-d351577bc314",
            "code": "9101339",
            "title": '19.5" Монитор Aceline CF20N2 черный',
            "title_attr": '19.5" Монитор Aceline CF20N2 черный [1600x900@75 Гц, TN, LED, 600:1, 220 Кд/м², 140°/110°, HDMI 1.4, VGA (D-Sub)]',
            "url": "https://www.dns-shop.kz/product/8dac93069fa7bc31/195-monitor-aceline-cf20n2-cernyj/",
            "price_text": "27 990\xa0₸30 220",
            "installment_text": "29 460 ₸ в рассрочку",
            "rating_text": "4.58 |91 отзыв",
            "specs": {"Диагональ": '19.5"', "Разрешение экрана": "1600x900", "Тип матрицы": "TN", "Частота обновления экрана": "75 Гц"},
            "avail_text": "В наличии",
        }
        rec = normalize_dns_monitor_item(item, scraped_at="2026-12-22T20:53:00+00:00", city="Темиртау")
        self.assertIsNotNone(rec)
        self.assertEqual(rec["id"], "dns_9101339")
        self.assertEqual(rec["store"], "DNS-Shop.kz")
        self.assertEqual(rec["brand"], "Aceline")
        self.assertEqual(rec["price"], 27990)
        self.assertEqual(rec["old_price"], 30220)
        self.assertEqual(rec["installment_price"], 29460)
        self.assertEqual(rec["rating"], 4.58)
        self.assertEqual(rec["reviews_count"], 91)

    def test_outputs_and_dashboards_include_dns_monitors(self):
        df = pd.read_csv("kaspi_monitors_analysis.csv")
        stores = set(df["store"].dropna().unique())
        self.assertIn("Kaspi.kz", stores)
        self.assertIn("DNS-Shop.kz", stores)
        self.assertGreaterEqual(int((df["store"] == "DNS-Shop.kz").sum()), 600)
        self.assertEqual(int((df["store"] == "DNS-Shop.kz").sum()), 699)

        self.assertFalse(Path("studio/monitors.html").exists(), "Legacy studio/monitors.html should be removed")
        mon_path = Path("studio/data/categories/monitors.json")
        self.assertTrue(mon_path.is_file(), f"Missing {mon_path}")
        mon_bundle = json.loads(mon_path.read_text(encoding="utf-8"))
        self.assertIn("Мониторы (Kaspi + DNS)", mon_bundle["cfg"]["title"])
        mon_recs = mon_bundle["records"]
        mon_stores = {r.get("st") for r in mon_recs}
        self.assertIn("Kaspi.kz", mon_stores)
        self.assertIn("DNS-Shop.kz", mon_stores)
        self.assertGreaterEqual(sum(1 for r in mon_recs if r.get("st") == "DNS-Shop.kz"), 600)
        self.assertTrue(any("dns-shop.kz/product/" in str(r.get("u", "")) for r in mon_recs))

        # Fresh store.sqlite import: exactly 699 DNS monitors flow through to the SPA bundle
        summary = json.loads(Path("data/dns_sqlite_summary.json").read_text(encoding="utf-8"))
        self.assertEqual(
            sum(1 for r in mon_recs if r.get("st") == "DNS-Shop.kz"),
            summary["categories"]["monitors"]["total"],
        )
        self.assertEqual(summary["categories"]["monitors"]["total"], 699)

        # global_monitors was retired in v2: no legacy page/data may remain
        self.assertFalse(Path("studio/global_monitors.html").exists(), "Legacy studio/global_monitors.html should be removed")
        self.assertFalse(Path("studio/data/global_monitors.json").exists(), "Retired global_monitors.json must not exist")


if __name__ == "__main__":
    unittest.main()

"""Unit tests for polite zero-bypass KZ store scrapers and N-store pipeline."""
from __future__ import annotations

import json
import threading
import time
import unittest

from analyzers.common import apply_dedup_and_pareto
from build_studio import compute_cross_store_deals
from store_scrapers import common as sc_common
from store_scrapers import shopkz, sulpak, technodom


class TestStoreScrapers(unittest.TestCase):
    def test_blocked_challenge_detection(self):
        self.assertTrue(sc_common._is_challenge_html("<html><title>Just a moment...</title></html>"))
        self.assertTrue(sc_common._is_challenge_html("<html><script>window._cf_chl_opt={};</script></html>"))
        self.assertFalse(sc_common._is_challenge_html("<html><title>Видеокарты — купить</title><div>RTX 5060</div></html>"))

    def test_deep_unescape_and_rating_record_schema(self):
        rec = sc_common.make_record(
            item_id="sh_1",
            store="Shop.kz",
            title='Монитор 24&amp;quot; Samsung&nbsp;G3',
            brand="Samsung",
            price=47500,
            old_price=49990,
            url="https://shop.kz/offer/test/",
            rating=4.8,
            reviews=12,
            specs_by_name={"Тип матрицы:": "IPS", "": "skip", "Пусто": "   "},
            source_category="monitors",
        )
        self.assertEqual(rec["title"], 'Монитор 24" Samsung G3')
        self.assertEqual(rec["old_price"], 49990)
        self.assertEqual(rec["specs_by_name"], {"Тип матрицы": "IPS"})

    def test_technodom_catalog_and_product_parser(self):
        cat_nd = {
            "props": {
                "pageProps": {
                    "initialState": {
                        "productList": {
                            "paginationData": {"currentPage": 1, "totalPages": 2},
                            "items": [{"sku": "301797", "title": "RTX 5070", "price": "593990", "oldPrice": "848990", "uri": "rtx-5070-301797"}],
                        }
                    }
                }
            }
        }
        cat_html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(cat_nd)}</script>'
        items, cur, tot = technodom.parse_catalog_page(cat_html)
        self.assertEqual((len(items), cur, tot), (1, 1, 2))

        prod_nd = {
            "props": {
                "pageProps": {
                    "initialState": {
                        "productInfoStore": {
                            "productInfo": {
                                "sku": "301797",
                                "title": "Gigabyte RTX 5070 12GB",
                                "brand": {"title": "Gigabyte"},
                                "price": 593990,
                                "oldPrice": 848990,
                                "rating": 90,
                                "reviews": 4,
                                "isAvailable": True,
                                "uri": "rtx-5070-301797",
                                "attributes": [{"items": [{"title": "Объем видеопамяти", "value": "12 ГБ"}]}],
                            }
                        }
                    }
                }
            }
        }
        prod_html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(prod_nd)}</script>'
        rec = technodom.parse_product_page(prod_html, items[0], slug="gpus")
        self.assertIsNotNone(rec)
        self.assertEqual(rec["id"], "td_301797")
        self.assertEqual(rec["store"], "Technodom.kz")
        self.assertEqual(rec["rating"], 4.5)  # 90/20 normalized to 0-5
        self.assertEqual(rec["old_price"], 848990)
        self.assertEqual(rec["specs_by_name"]["Объем видеопамяти"], "12 ГБ")

    def test_shopkz_catalog_and_product_parser(self):
        dp_avail = json.dumps({"item_id": 200103, "item_name": "MSI RTX 5060", "item_brand": "MSI", "price": 349990, "dimension3": "available"})
        dp_oos = json.dumps({"item_id": 200104, "item_name": "Old GPU", "item_brand": "MSI", "price": 99990, "dimension3": ""})
        cat_html = (
            f'<div class="bx_catalog_item" data-product=\'{dp_avail}\'><a href="/offer/msi-rtx-5060/">x</a>'
            f'<span class="bx_catalog_item_old_price">359 990 ₸</span></div>'
            f'<div class="bx_catalog_item" data-product=\'{dp_oos}\'><a href="/offer/old/">x</a></div>'
            '<link rel="next" href="https://shop.kz/offers/videokarty/?PAGEN_1=2" />'
        )
        items, total_cards, has_next = shopkz.parse_catalog_page(cat_html, 1)
        self.assertEqual((len(items), total_cards, has_next), (1, 2, True))
        self.assertEqual(items[0]["old_price"], 359990)

        ld = json.dumps({"@type": "Product", "name": "MSI RTX 5060", "offers": {"price": "349990", "availability": "InStock"}})
        prod_html = (
            f'<script type="application/ld+json">{ld}</script>'
            '<div class="dotted-item__title"><span class="glossary-term">Объем видеопамяти</span>'
            '<a class="show_info" href="#">?</a></div>'
            '<div class="dotted-item__dots"></div>'
            '<div class="dotted-item__value">8 ГБ</div>'
        )
        rec = shopkz.parse_product_page(prod_html, items[0], slug="gpus")
        self.assertIsNotNone(rec)
        self.assertEqual(rec["id"], "sh_200103")
        self.assertEqual(rec["store"], "Shop.kz")
        self.assertEqual(rec["specs_by_name"]["Объем видеопамяти"], "8 ГБ")

    def test_sulpak_catalog_and_product_parser(self):
        cat_html = (
            '<div class="product__item product__item-js tile-container" data-name="Монитор Samsung 27&quot;" '
            'data-code="624033" data-price="79990" data-brand="Samsung">'
            '<a href="/g/monitor-samsung"></a><span class="old-price">104 990 ₸</span><span>В наличии</span></div>'
            '<div class="product__item product__item-js tile-container" data-name="Old Monitor" '
            'data-code="624034" data-price="59990" data-brand="Samsung">'
            '<a href="/g/old"></a><span>Нет в наличии</span></div>'
            '<a href="/f/monitoriy?page=3">3</a>'
        )
        items, total_cards, max_page = sulpak.parse_catalog_page(cat_html)
        self.assertEqual((len(items), total_cards, max_page), (1, 2, 3))
        self.assertEqual(items[0]["old_price"], 104990)

        prod_html = (
            '<div class="product__characteristics-item-title">'
            '<a class="link__svg tooltip-right-js" title="help">tip</a>Частота обновления</div>'
            '<div class="product__characteristics-item-val">180 Гц</div>'
        )
        rec = sulpak.parse_product_page(prod_html, items[0], slug="monitors")
        self.assertIsNotNone(rec)
        self.assertEqual(rec["id"], "su_624033")
        self.assertEqual(rec["store"], "Sulpak.kz")
        self.assertEqual(rec["specs_by_name"]["Частота обновления"], "180 Гц")

    def test_markdown_and_used_filter(self):
        self.assertTrue(sc_common.is_markdown_or_used("sh_145506+MMTJ5EE001109", "Монитор Acer Predator"))
        self.assertTrue(sc_common.is_markdown_or_used("sh_133600", "Монитор 27\" AOC G2778VQ (SN:GHZJ5HA032080)"))
        self.assertTrue(sc_common.is_markdown_or_used("su_636834", "Смартфон Samsung Galaxy Z Flip7 RDU (Витрина)"))
        self.assertTrue(sc_common.is_markdown_or_used("su_624530", "Смартфон Samsung S22 Ultra (восстановленный)"))
        self.assertFalse(sc_common.is_markdown_or_used("sh_200103", "Видеокарта MSI RTX 5060 8G Inspire ITX"))
        self.assertFalse(sc_common.is_markdown_or_used("su_624033", "Монитор Samsung 27″ Odyssey G3"))

    def test_polite_client_serializes_per_host_and_enforces_min_delay(self):
        class _Resp:
            status_code = 200
            text = "<html><title>Каталог</title><body>ok</body></html>"
            headers: dict[str, str] = {}

        class _Sess:
            def __init__(self):
                self.active = 0
                self.max_active = 0

            def get(self, url, timeout=None):
                self.active += 1
                self.max_active = max(self.max_active, self.active)
                time.sleep(0.02)
                self.active -= 1
                return _Resp()

        sess = _Sess()
        client = sc_common.PoliteClient("TestStore", delay_s=0)
        self.assertGreaterEqual(client.delay_s, 0.1)
        client._get_session = lambda: sess  # type: ignore[method-assign]
        threads = [
            threading.Thread(target=client.get_text, args=(f"https://example.test/{i}",))
            for i in range(3)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(client.requests_made, 3)
        self.assertEqual(sess.max_active, 1, "PoliteClient must not run parallel requests to one host")

    def test_five_store_dedup_isolation_and_n_store_deals(self):
        stores = ["Kaspi.kz", "DNS-Shop.kz", "Technodom.kz", "Shop.kz", "Sulpak.kz"]
        prices = [240000, 225000, 210000, 195000, 250000]
        recs = [
            {
                "id": f"r_{i}",
                "st": st,
                "n": "Samsung Odyssey G5 LS27CG550EIXCI 27",
                "b": "Samsung",
                "p": p,
                "main": True,
                "susp": False,
                "dup": False,
                "s": [75, 70, 80, 65, 70, 72, 60, 55],
                "m1": 165,
                "m2": 109,
                "_mkey": "samsung|ls27cg550eixci",
                "rev": 5,
                "rat": 4.8,
            }
            for i, (st, p) in enumerate(zip(stores, prices))
        ]
        apply_dedup_and_pareto(recs, [24, 22, 16, 10, 10, 6, 6, 6], {})
        # None of the 5 distinct stores may collapse into each other
        self.assertEqual(sum(1 for r in recs if not r["dup"]), 5)

        deals = compute_cross_store_deals(recs, [24, 22, 16, 10, 10, 6, 6, 6], slug="monitors")
        self.assertEqual(len(deals), 1)
        self.assertEqual(deals[0]["cheap_store"], "Shop.kz")
        self.assertEqual(deals[0]["dear_store"], "Sulpak.kz")
        self.assertEqual(deals[0]["save_kzt"], 55000)
        self.assertEqual(deals[0]["save_pct"], 22)


if __name__ == "__main__":
    unittest.main()

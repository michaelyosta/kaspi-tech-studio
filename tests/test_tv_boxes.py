"""Tests for the TV boxes / media players category (tv_boxes)."""
from __future__ import annotations

import ast
import inspect
import json
import math
from pathlib import Path
import re
import textwrap
import unittest
from unittest.mock import patch

from analyzers import common as an_common
from analyzers import tv_boxes
from analyzers.common import CORE_MISSING_FLAGS, filter_records_for_preset
from analyzers.methodology import INDEX_METHODOLOGY

STUDIO_CAT = Path("studio/data/categories/tv_boxes.json")
FORBIDDEN_SCORE_NAMES = {
    "price", "old_price", "sale_price", "installment_price", "rating", "reviews", "reviews_count",
    "p", "op", "rat", "rev",
}


def _load() -> dict:
    return json.loads(STUDIO_CAT.read_text(encoding="utf-8"))


def _clean_main(bundle: dict) -> list[dict]:
    return [r for r in bundle["records"] if r.get("main") and not r.get("susp") and not r.get("dup")]


def _capture(raw_override: list[dict] | None = None) -> list[dict]:
    captured: dict[str, list[dict]] = {}

    def _fake_save(slug, cfg, records, audit):
        captured["records"] = records

    raw = raw_override if raw_override is not None else an_common.load_extra_store_raws("tv_boxes")
    with patch.object(tv_boxes, "load_extra_store_raws", lambda slug: [dict(r) for r in raw]), patch.object(
        tv_boxes, "save_category_outputs", _fake_save
    ):
        tv_boxes.analyze_tv_boxes()
    return captured["records"]


class TestTvBoxesCategory(unittest.TestCase):
    def test_bundle_has_records_and_pure_scores_independent_of_price_rating_reviews(self):
        bundle = _load()
        recs = bundle["records"]
        clean = _clean_main(bundle)
        self.assertGreaterEqual(len(recs), 30)
        self.assertGreaterEqual(len(clean), 20)
        self.assertEqual(len(bundle["cfg"]["score_labels"]), 8)

        # Every record has 8 finite quality scores in 0..100 and real positive price.
        for r in recs:
            self.assertGreater(r["p"], 0)
            self.assertEqual(len(r["s"]), 8)
            for v in r["s"]:
                self.assertTrue(isinstance(v, (int, float)) and math.isfinite(v) and 0 <= v <= 100)
            self.assertIn(r["cf"], ("high", "med", "low"))

        # Mutating price, old price, rating and reviews must NOT change any quality score.
        raw = an_common.load_extra_store_raws("tv_boxes")
        base = {r["id"]: r for r in _capture(raw)}
        mutated_raw = [
            {**r, "price": int(r["price"]) * 3 + 1000, "old_price": int(r["price"]) * 6, "rating": 1.0, "reviews": 0}
            for r in raw
        ]
        mutated = {r["id"]: r for r in _capture(mutated_raw)}
        self.assertEqual(set(base), set(mutated))
        for rid, br in base.items():
            self.assertEqual(br["s"], mutated[rid]["s"], f"Quality scores changed when price/rating changed for {rid}")
            self.assertEqual(br["m1"], mutated[rid]["m1"])
            self.assertEqual(br["m2"], mutated[rid]["m2"])
            self.assertEqual(br["b1"], mutated[rid]["b1"])
            self.assertEqual(br["b2"], mutated[rid]["b2"])

        # No _score_* helper may reference price/rating/reviews names.
        checked = 0
        for name, fn in inspect.getmembers(tv_boxes, inspect.isfunction):
            if not name.startswith("_score") or fn.__module__ != tv_boxes.__name__:
                continue
            checked += 1
            tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
            used: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.arg):
                    used.add(node.arg)
                elif isinstance(node, ast.Name):
                    used.add(node.id)
                elif isinstance(node, ast.Attribute):
                    used.add(node.attr)
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                    if node.args and isinstance(node.args[0], ast.Constant):
                        used.add(str(node.args[0].value))
            self.assertFalse(used & FORBIDDEN_SCORE_NAMES, f"{name} leaks price/rating: {used & FORBIDDEN_SCORE_NAMES}")
        self.assertGreaterEqual(checked, 8)

    def test_presets_constraints_are_strict_non_empty_and_discriminative(self):
        bundle = _load()
        cfg = bundle["cfg"]
        clean = _clean_main(bundle)
        presets = {pr["id"]: pr for pr in cfg["presets"]}
        self.assertGreaterEqual(len(presets), 3)
        for pid, pr in presets.items():
            with self.subTest(preset=pid):
                self.assertEqual(len(pr["w"]), 8)
                self.assertEqual(sum(pr["w"]), 100)

        matched_4k = filter_records_for_preset(clean, presets["4k"])
        self.assertTrue(matched_4k)
        self.assertTrue(all(r["b1"] is True for r in matched_4k))
        self.assertLess(len(matched_4k), len(clean))

        matched_smart = filter_records_for_preset(clean, presets["smart"])
        self.assertTrue(matched_smart)
        self.assertTrue(all(r["b2"] is True for r in matched_smart))
        self.assertLess(len(matched_smart), len(clean))

        matched_dvb = filter_records_for_preset(clean, presets["dvb"])
        self.assertTrue(matched_dvb)
        self.assertTrue(all(r["f1"] == "DVB-T2 ресивер" for r in matched_dvb))
        self.assertTrue(all(r["seg"] == "DVB-T2 ресиверы" for r in matched_dvb))
        self.assertLess(len(matched_dvb), len(clean))

        matched_ram = filter_records_for_preset(clean, presets["ram2"])
        self.assertTrue(matched_ram)
        self.assertTrue(all(float(r["m1"] or 0) >= 2 for r in matched_ram))
        self.assertLess(len(matched_ram), len(clean))

        # Unique constraint payloads across constrained presets.
        keys = [json.dumps(pr["constraints"], sort_keys=True) for pr in presets.values() if pr.get("constraints")]
        self.assertEqual(len(keys), len(set(keys)))

    def test_demo_markdown_junk_and_out_of_stock_are_filtered(self):
        bundle = _load()
        records = bundle["records"]
        ids = [r["id"] for r in records]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(bundle["audit"]["total_models"], len(records))
        known_stores = {"Kaspi.kz", "DNS-Shop.kz", "Technodom.kz", "Shop.kz", "Sulpak.kz"}
        self.assertTrue({r["st"] for r in records}.issubset(known_stores))
        banned_title = re.compile(r"\(sn:|уцен|витрин|\brdu\b|восстановлен|демо|demo|open[\s-]?box|б/у", re.I)
        for r in records:
            self.assertGreater(r["p"], 0)
            self.assertNotRegex(r["n"], banned_title)
            self.assertNotIn("/product/analog/", r["u"].lower())
            self.assertNotIn("demo", r["u"].lower())
            self.assertNotIn("не-для-продажи", r["u"].lower())
        # Sulpak's demo / "not for sale" Apple TV listing must not leak into the category.
        self.assertNotIn("su_656131", ids)
        # Unavailable / zero-price raw records are excluded.
        self.assertFalse(tv_boxes._is_available({"price": 0, "in_stock": True}))
        self.assertFalse(tv_boxes._is_available({"price": 9990, "in_stock": False}))
        self.assertFalse(tv_boxes._is_available({"price": 9990, "in_stock": True, "avail": "Нет в наличии"}))
        self.assertTrue(tv_boxes._is_available({"price": 9990, "in_stock": True, "avail": "В наличии"}))

    def test_missing_flags_reduce_confidence_and_parsing_is_accurate(self):
        bundle = _load()
        by_id = {r["id"]: r for r in bundle["records"]}
        for r in bundle["records"]:
            flags = r.get("fl") or []
            if any(str(f).startswith("missing_") for f in flags):
                self.assertLess(r["cfp"], 96, f"{r['id']} {flags} cfp={r['cfp']}")
            if any(f in CORE_MISSING_FLAGS for f in flags):
                self.assertNotEqual(r["cf"], "high", f"{r['id']} has core missing flag but cf=high")

        # Linux DEXP stick has an explicit OS and must not be marked missing_os.
        anycast = by_id["dns_1206381"]
        self.assertEqual(anycast["f1"], "Без ОС / базовый")
        self.assertNotIn("missing_os", anycast["fl"])
        self.assertLess(anycast["m1"], 0.5)

        # 4K Google TV box: parsed resolution/platform/memory and high confidence.
        mibox = by_id["dns_5633502"]
        self.assertEqual(mibox["f1"], "Google TV")
        self.assertTrue(mibox["b1"])
        self.assertTrue(mibox["b2"])
        self.assertEqual(mibox["m1"], 2)
        self.assertEqual(mibox["m2"], 32)
        self.assertEqual(mibox["seg"], "4K Smart-приставки")
        self.assertIn(mibox["cf"], ("high", "med"))
        self.assertIn("missing_codecs", mibox["fl"])

        # DVB-T2 set-top box: honest segment, adapter-only Wi-Fi flag and no Smart flag.
        dt03 = by_id["dns_9273130"]
        self.assertEqual(dt03["f1"], "DVB-T2 ресивер")
        self.assertFalse(dt03["b1"])
        self.assertFalse(dt03["b2"])
        self.assertIn("wifi_adapter_only", dt03["fl"])
        self.assertIn("missing_ram", dt03["fl"])

        # Apple TV is recognised as tvOS even when the store card omits the OS field.
        appletv = by_id["td_307042"]
        self.assertEqual(appletv["f1"], "tvOS")
        self.assertTrue(appletv["b2"])
        self.assertEqual(appletv["m2"], 128)

        # Cast-only dongle without an OS is flagged missing_os and placed in the basic segment.
        cast_d1 = by_id["sh_188902"]
        self.assertEqual(cast_d1["f1"], "Без ОС / базовый")
        self.assertIn("missing_os", cast_d1["fl"])
        self.assertEqual(cast_d1["seg"], "Full HD медиаплееры")

    def test_methodology_matches_score_labels_and_criteria(self):
        bundle = _load()
        labels = bundle["cfg"]["score_labels"]
        meth = INDEX_METHODOLOGY["tv_boxes"]
        crits = meth["criteria"]
        self.assertEqual(len(labels), 8)
        self.assertEqual(len(crits), 8)
        for key in ("summary", "sources", "anti_fake"):
            self.assertGreater(len(meth[key].strip()), 10)
        for c in crits:
            for key in ("specs", "how", "anchors"):
                self.assertGreater(len(c[key].strip()), 3)


if __name__ == "__main__":
    unittest.main()

"""v2 regression suite: DNS store.sqlite import, 8 new DNS-only categories and all Wave 2 fixes."""

import ast
import csv
import inspect
import json
import math
import os
from pathlib import Path
import re
import textwrap
import unittest

from analyzers.common import compute_spec_confidence, filter_records_for_preset
import publish

DATA_DIR = Path("data")
STUDIO_CATS = Path("studio/data/categories")
STUDIO_DATA = Path("studio/data")

ALL_SLUGS = tuple(publish.EXPECTED_CATEGORY_SLUGS)
NEW_SLUGS = ("laptops", "tvs", "tv_boxes", "fridges", "washers", "vacuums", "robot_vacuums", "coffee", "kettles")
DNS_ONLY_SLUGS = (*NEW_SLUGS, "meat_grinders")
DNS = "DNS-Shop.kz"
KASPI = "Kaspi.kz"

FORBIDDEN_SCORE_NAMES = {
    "price", "old_price", "sale_price", "installment_price", "rating", "reviews", "reviews_count",
    "p", "op", "rat", "rev",
}
HTML_ENTITY_RE = re.compile(r"&(?:lt|gt|amp|quot|apos|nbsp|#\d+|#x[0-9a-fA-F]+);")
DIMS_RE = re.compile(r"\d+\s*[x×х]\s*\d+", re.IGNORECASE)

_CACHE: dict[str, dict] = {}


def load_cat(slug: str) -> dict:
    if slug not in _CACHE:
        _CACHE[slug] = json.loads((STUDIO_CATS / f"{slug}.json").read_text(encoding="utf-8"))
    return _CACHE[slug]


def clean_records(slug: str) -> list[dict]:
    return [r for r in load_cat(slug)["records"] if r["main"] and not r["susp"] and not r["dup"]]


def iter_jsonl(path: Path):
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def balanced_frontier(slug: str) -> set[str]:
    """Default (first preset) Pareto frontier: price ascending, strictly rising index."""
    cfg = load_cat(slug)["cfg"]
    w = cfg["presets"][0]["w"]
    tw = sum(w) or 1
    items = []
    for r in clean_records(slug):
        idx = sum((r["s"][i] or 0) * w[i] / tw for i in range(8))
        items.append((r["p"], -idx, idx, r["id"]))
    items.sort()
    mx = -1.0
    out: set[str] = set()
    for _, _, idx, rid in items:
        if idx > mx:
            out.add(rid)
            mx = idx
    return out


class TestDnsSqliteImport(unittest.TestCase):
    def test_summary_covers_all_26_categories(self):
        summary_path = DATA_DIR / "dns_sqlite_summary.json"
        self.assertTrue(summary_path.is_file())
        self.assertEqual(oct(os.stat(summary_path).st_mode & 0o777), "0o644")
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        self.assertEqual(summary["store"], DNS)
        self.assertEqual(summary["category_count"], 26)
        self.assertEqual(set(summary["categories"]), set(ALL_SLUGS))
        self.assertNotIn("global_monitors", summary["categories"])
        self.assertEqual(summary["unresolved_brands"], {}, "Unresolved DNS brands remain")
        self.assertEqual(sum(c["total"] for c in summary["categories"].values()), summary["total_rows"])
        self.assertEqual(summary["unique_product_codes"], summary["total_rows"])
        for slug, c in summary["categories"].items():
            self.assertEqual(c["file"], f"data/dns_{slug}_raw.jsonl")
            self.assertGreater(c["total"], 0, slug)
            self.assertEqual(c["now"] + c["later"], c["total"], slug)

    def test_all_26_raw_jsonl_valid_world_readable_and_consistent(self):
        summary = json.loads((DATA_DIR / "dns_sqlite_summary.json").read_text(encoding="utf-8"))
        seen_codes: set[str] = set()
        for slug in ALL_SLUGS:
            path = DATA_DIR / f"dns_{slug}_raw.jsonl"
            with self.subTest(slug=slug):
                self.assertTrue(path.is_file(), f"Missing {path}")
                self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o644", f"{path} not 0644")
                rows = list(iter_jsonl(path))
                self.assertEqual(len(rows), summary["categories"][slug]["total"])
                discounted = 0
                for r in rows:
                    self.assertEqual(r.get("store"), DNS, f"{slug}:{r.get('id')} wrong store")
                    self.assertTrue(str(r.get("id", "")).startswith("dns_"))
                    self.assertTrue(str(r.get("brand") or "").strip(), f"{slug}:{r['id']} unresolved brand")
                    self.assertIn("specs_by_name", r, f"{slug}:{r['id']} missing specs_by_name")
                    self.assertIsInstance(r["specs_by_name"], dict)
                    self.assertIn("dns-shop.kz/product/", str(r.get("url", "")))
                    op, price = r.get("old_price"), r.get("price")
                    if op is not None:
                        self.assertTrue(price and op > price, f"{slug}:{r['id']} old_price {op} <= price {price}")
                        discounted += 1
                    seen_codes.add(str(r.get("code")))
                self.assertEqual(discounted, summary["categories"][slug]["discounted"])
        self.assertEqual(len(seen_codes), summary["unique_product_codes"])


class TestNewDnsOnlyCategories(unittest.TestCase):
    def test_methodology_has_exactly_26_by_8_and_no_global_monitors(self):
        meth = json.loads((STUDIO_DATA / "methodology.json").read_text(encoding="utf-8"))
        self.assertEqual(set(meth), set(ALL_SLUGS))
        self.assertEqual(len(meth), 26)
        self.assertNotIn("global_monitors", meth)
        self.assertEqual(sum(len(m["criteria"]) for m in meth.values()), 26 * 8)
        for slug, m in meth.items():
            self.assertEqual(len(m["criteria"]), 8, slug)
            # score_labels in the category JSON align 1:1 with the methodology criteria
            self.assertEqual(len(load_cat(slug)["cfg"]["score_labels"]), 8, slug)
        manifest = json.loads((STUDIO_DATA / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["category_count"], 26)
        for grp, n in (("pc", 10), ("devices", 5), ("peripherals", 4), ("home", 7)):
            self.assertEqual(len(next(g for g in manifest["groups"] if g["id"] == grp)["slugs"]), n)

    def test_score_functions_are_pure_quality_no_price_rating_reviews(self):
        import analyze_monitors
        import importlib

        modules = [importlib.import_module(f"analyzers.{s}") for s in (*NEW_SLUGS, "meat_grinders")]
        modules.append(analyze_monitors)
        checked = 0
        for mod in modules:
            for name, fn in inspect.getmembers(mod, inspect.isfunction):
                if not name.startswith("_score") or fn.__module__ != mod.__name__:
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
                    elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
                        used.add(str(node.slice.value))
                    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                        if node.args and isinstance(node.args[0], ast.Constant):
                            used.add(str(node.args[0].value))
                leaked = used & FORBIDDEN_SCORE_NAMES
                self.assertFalse(leaked, f"{mod.__name__}.{name} leaks price/rating/reviews into the index: {leaked}")
        self.assertGreater(checked, 40, "Expected many _score_* functions across the 9 DNS-only analyzers")

    def test_new_categories_are_dns_only_with_valid_scores_and_discounts(self):
        for slug in DNS_ONLY_SLUGS:
            with self.subTest(slug=slug):
                payload = load_cat(slug)
                recs = payload["records"]
                min_expected = 20 if slug == "tv_boxes" else 100
                self.assertGreater(len(recs), min_expected)
                ids = [r["id"] for r in recs]
                self.assertEqual(len(ids), len(set(ids)), "duplicate ids")
                stores = {r.get("st") for r in recs}
                self.assertIn(DNS, stores)
                self.assertTrue(stores.issubset({DNS, "Technodom.kz", "Shop.kz", "Sulpak.kz"}))
                dns_recs = [r for r in recs if r.get("st") == DNS]
                self.assertTrue(all(r["id"].startswith("dns_") for r in dns_recs))
                self.assertTrue(all("dns-shop.kz/product/" in r["u"] for r in dns_recs))
                self.assertTrue(all("/product/analog/" not in r["u"].lower() for r in dns_recs))
                aud = payload["audit"]
                self.assertEqual(aud["store_totals"].get(DNS), len(dns_recs))
                self.assertEqual(aud["store_counts"].get(DNS), len([r for r in clean_records(slug) if r.get("st") == DNS]))
                self.assertEqual(aud["total_models"], len(recs))
                for r in recs:
                    self.assertGreater(r["p"], 0)
                    self.assertEqual(len(r["s"]), 8)
                    for v in r["s"]:
                        self.assertTrue(isinstance(v, (int, float)) and math.isfinite(v) and 0 <= v <= 100)
                    self.assertIn(r["cf"], ("high", "med", "low"))
                    if "op" in r:
                        self.assertIsInstance(r["op"], int)
                        self.assertGreater(r["op"], r["p"], f"{r['id']} invalid op")
                        self.assertLess((r["op"] - r["p"]) / r["op"], 0.75, f"{r['id']} bogus discount")
                self.assertEqual(aud["discounted_count"], sum(1 for r in clean_records(slug) if "op" in r))
                # Quality index is independent from price: cheapest and priciest can both be high/low
                prices = sorted(r["p"] for r in recs)
                self.assertGreater(prices[-1], prices[0] * 2)

    def test_new_categories_presets_non_empty_discriminative_and_unique(self):
        for slug in ALL_SLUGS:
            with self.subTest(slug=slug):
                cfg = load_cat(slug)["cfg"]
                clean = clean_records(slug)
                min_clean = 20 if slug == "tv_boxes" else 50
                self.assertGreater(len(clean), min_clean)
                self.assertGreaterEqual(len(cfg["presets"]), 3)
                seen: dict[str, str] = {}
                for pr in cfg["presets"]:
                    self.assertEqual(len(pr["w"]), 8)
                    self.assertEqual(sum(pr["w"]), 100, f"{slug}.{pr['id']} weights != 100")
                    cons = pr.get("constraints")
                    if cons:
                        matched = filter_records_for_preset(clean, pr)
                        self.assertGreater(len(matched), 0, f"{slug}.{pr['id']} matched 0 clean records")
                        key = json.dumps(cons, sort_keys=True, ensure_ascii=False)
                        self.assertNotIn(key, seen, f"{slug}.{pr['id']} duplicates constraints of {seen.get(key)}")
                        seen[key] = pr["id"]
        # Weight-only presets must still use weights distinct from the default preset
        for slug, pid in (("vacuums", "powerful"), ("laptops", "budget_study")):
            pres = {p["id"]: p for p in load_cat(slug)["cfg"]["presets"]}
            self.assertNotEqual(pres[pid]["w"], pres["all"]["w"], f"{slug}.{pid} weights identical to all")

    def test_confidence_not_over_reported_on_missing_flags(self):
        # Clean records carrying missing_* flags must never claim the full 96% 'direct specs' confidence.
        for slug in NEW_SLUGS:
            with self.subTest(slug=slug):
                for r in load_cat(slug)["records"]:
                    if any(str(f).startswith("missing_") for f in r["fl"]):
                        self.assertLess(r["cfp"], 96, f"{slug}:{r['id']} {r['fl']} cfp={r['cfp']}")
        tvs_missing = [r for r in load_cat("tvs")["records"] if "missing_brightness" in r["fl"]]
        self.assertGreater(len(tvs_missing), 50)
        self.assertTrue(all(r["cfp"] != 96 for r in tvs_missing))
        dns_9933560 = next((r for r in load_cat("tvs")["records"] if r["id"] == "dns_9933560"), None)
        if dns_9933560 and "missing_brightness" in dns_9933560["fl"]:
            self.assertNotEqual(dns_9933560["cfp"], 96)


class TestWave2Regressions(unittest.TestCase):
    def test_controllers_mobile_preset_filters_strictly(self):
        cfg = load_cat("controllers")["cfg"]
        pr = next(p for p in cfg["presets"] if p["id"] == "mobile")
        clean = clean_records("controllers")
        self.assertGreater(len(clean), 500)
        sub = filter_records_for_preset(clean, pr)
        self.assertGreater(len(sub), 0, "controllers.mobile matched 0")
        self.assertLess(len(sub), len(clean) * 0.1, "controllers.mobile is degenerate (matches nearly all)")
        self.assertLess(len(sub), 100)
        self.assertTrue(all(r["seg"] == "Мобильные геймпады" for r in sub))
        self.assertEqual(
            len(sub), sum(1 for r in clean if r["seg"] == "Мобильные геймпады"),
            "mobile preset must match every clean mobile gamepad and nothing else",
        )

    def test_controllers_budget_preset_distinct_from_pc_pro(self):
        cfg = load_cat("controllers")["cfg"]
        pres = {p["id"]: p for p in cfg["presets"]}
        self.assertNotEqual(pres["budget"].get("constraints"), pres["pc_pro"].get("constraints"))
        clean = clean_records("controllers")
        budget_ids = {r["id"] for r in filter_records_for_preset(clean, pres["budget"])}
        pro_ids = {r["id"] for r in filter_records_for_preset(clean, pres["pc_pro"])}
        self.assertTrue(budget_ids, "controllers.budget is empty")
        self.assertNotEqual(budget_ids, pro_ids, "controllers.budget duplicates pc_pro")
        self.assertNotEqual(pres["budget"]["w"], pres["pc_pro"]["w"])

    def test_tvs_gaming_preset_is_strict_120hz(self):
        cfg = load_cat("tvs")["cfg"]
        gaming = next(p for p in cfg["presets"] if p["id"] == "gaming")
        clean = clean_records("tvs")
        sub = filter_records_for_preset(clean, gaming)
        self.assertGreater(len(sub), 20)
        slow = [r["id"] for r in sub if float(r["m2"] or 0) < 120]
        self.assertEqual(slow, [], f"50/60 Hz TVs leaked into tvs.gaming: {slow[:5]}")
        self.assertLess(len(sub), len(clean) * 0.5)

    def test_kaspi_afox_gt710_gt730_are_not_gddr6_and_not_on_pareto(self):
        gpus = {r["id"]: r for r in load_cat("gpus")["records"]}
        for rid in ("179644176", "179673833", "179644185"):
            with self.subTest(rid=rid):
                r = gpus[rid]
                self.assertEqual(r["st"], KASPI)
                blob = " ".join([r["c2"], *(str(v) for _, v in r["sp"])]).upper()
                self.assertNotIn("GDDR6", blob, f"{rid} still labeled GDDR6")
                self.assertIn("DDR3", blob)
                # A DDR3 office GT 710/730 must keep a low VRAM-quality score (was inflated 14 -> 74)
                self.assertLess(r["s"][5], 40, f"{rid} VRAM score still inflated: {r['s'][5]}")
        frontier = balanced_frontier("gpus")
        self.assertNotIn("179644185", frontier, "AFOX GT 730 DDR3 beat GT 1030 onto GPUs Pareto frontier")

    def test_monitors_dns_vesa_dims_kvm_entities_and_miniled_confidence(self):
        recs = load_cat("monitors")["records"]
        dns = [r for r in recs if r["st"] == DNS]
        self.assertEqual(len(dns), 699)
        vesa = []
        for r in dns:
            stand = next((str(v) for k, v in r["sp"] if k.startswith("Подставка")), "")
            if "VESA" in stand:
                vesa.append(stand)
        self.assertGreater(len(vesa), 500)
        with_dims = [s for s in vesa if DIMS_RE.search(s)]
        self.assertGreater(len(with_dims) / len(vesa), 0.95, "DNS VESA entries dropped exact dimensions")
        kaspi_vesa = [
            str(v) for r in recs if r["st"] == KASPI for k, v in r["sp"] if k.startswith("Подставка") and "VESA" in str(v)
        ]
        self.assertGreater(sum(1 for s in kaspi_vesa if DIMS_RE.search(s)) / len(kaspi_vesa), 0.8)

        # KVM detected on DNS monitors (analysis CSV carries the boolean column)
        with open("kaspi_monitors_analysis.csv", newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        dns_rows = [r for r in rows if r["store"] == DNS]
        self.assertEqual(len(dns_rows), 699)
        self.assertGreater(sum(1 for r in dns_rows if r["has_kvm"] == "True"), 0, "DNS has_kvm still 0")
        self.assertTrue(all(DIMS_RE.search(r["vesa_size"]) for r in dns_rows if r["has_vesa"] == "True" and r["vesa_size"]))

        # Zero HTML entities anywhere in monitor sp
        bad = [
            (r["id"], k, v) for r in recs for k, v in r["sp"]
            if HTML_ENTITY_RE.search(str(v)) or any(e in str(v) for e in ("&lt;", "&gt;", "&amp;", "&#39;"))
        ]
        self.assertEqual(bad, [], f"HTML entities left in monitor sp: {bad[:3]}")

        # DNS MSI MPG 274URDFW E16M (explicit miniLED, 10/10 fields) must not be unfairly capped
        msi = next(r for r in recs if r["id"] == "dns_5626535")
        self.assertEqual(msi["st"], DNS)
        self.assertEqual(msi["f1"], "Mini-LED")
        self.assertEqual(msi["cf"], "high", f"MSI MPG 274URDFW E16M capped: cf={msi['cf']} cfp={msi['cfp']} fl={msi['fl']}")

    def test_compute_spec_confidence_penalizes_missing_flags_unit(self):
        sp = [[f"F{i}", f"v{i}"] for i in range(8)]
        base = {"sp": sp, "fl": [], "c1": "A", "c2": "B", "c3": "C", "c4": "D", "susp": False}
        flagged = dict(base, fl=["missing_brightness"])
        self.assertEqual(compute_spec_confidence(base)[1], 96)
        self.assertLess(compute_spec_confidence(flagged)[1], 96)

    def test_filter_records_for_preset_supports_seg_and_seg_in(self):
        recs = [{"id": "a", "seg": "X"}, {"id": "b", "seg": "Y"}, {"id": "c", "seg": "Z"}]
        self.assertEqual([r["id"] for r in filter_records_for_preset(recs, {"constraints": {"seg": "X"}})], ["a"])
        self.assertEqual(
            [r["id"] for r in filter_records_for_preset(recs, {"constraints": {"seg_in": ["Y", "Z"]}})], ["b", "c"]
        )

    def test_web_matches_preset_constraints_supports_seg_and_seg_in(self):
        utils_js = Path("web/assets/utils.js").read_text(encoding="utf-8")
        i = utils_js.index("matchesPresetConstraints")
        body = utils_js[i:i + 3000]
        self.assertRegex(body, r"cons\.seg\s*!==\s*undefined")
        self.assertRegex(body, r"cons\.seg_in\s*!==\s*undefined")


class TestDualStoreIntegrity(unittest.TestCase):
    def test_store_membership_per_category(self):
        known = {KASPI, DNS, "Technodom.kz", "Shop.kz", "Sulpak.kz"}
        for slug in ALL_SLUGS:
            with self.subTest(slug=slug):
                stores = {r["st"] for r in load_cat(slug)["records"]}
                self.assertTrue(stores.issubset(known), f"{slug} unknown stores: {stores - known}")
                if slug in DNS_ONLY_SLUGS:
                    self.assertIn(DNS, stores)
                else:
                    self.assertTrue({KASPI, DNS}.issubset(stores))

    def test_same_model_kept_separately_in_kaspi_and_dns(self):
        # Within the same store, an identical SKU price-twin is flagged dup; across stores NEVER.
        for slug in ("monitors", "gpus", "ram"):
            recs = load_cat(slug)["records"]
            for r in recs:
                if r["dup"] and r["twp"] is not None:
                    same_store_cheaper = [
                        x for x in recs if x["st"] == r["st"] and x["p"] == r["twp"] and not x["dup"]
                    ]
                    self.assertTrue(
                        same_store_cheaper,
                        f"[{slug}] {r['id']} flagged dup of a price ({r['twp']}) that exists in no same-store listing",
                    )


if __name__ == "__main__":
    unittest.main()

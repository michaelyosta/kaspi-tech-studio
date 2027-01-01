from __future__ import annotations

import html
import json
import math
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

DATA_DIR = Path("data")

EXTRA_STORE_PREFIXES: tuple[str, ...] = ("dns", "technodom", "shopkz", "sulpak")
EXTRA_STORE_NAMES: dict[str, str] = {
    "dns": "DNS-Shop.kz",
    "technodom": "Technodom.kz",
    "shopkz": "Shop.kz",
    "sulpak": "Sulpak.kz",
}
STORE_ORDER: tuple[str, ...] = ("Kaspi.kz", "DNS-Shop.kz", "Technodom.kz", "Shop.kz", "Sulpak.kz")

# Legacy name kept for backward compatibility: these 9 categories were originally DNS-only,
# but now hold 4 stores (DNS-Shop.kz, Technodom.kz, Shop.kz, Sulpak.kz) and have no Kaspi raw file.
DNS_ONLY_SLUGS = {
    "meat_grinders",
    "laptops",
    "tvs",
    "tv_boxes",
    "fridges",
    "washers",
    "vacuums",
    "robot_vacuums",
    "coffee",
    "kettles",
}


def _atomic_chmod_replace(tmp_path: Path, dest_path: Path) -> None:
    os.chmod(tmp_path, 0o644)
    os.replace(tmp_path, dest_path)

# ==============================================================================
# AUDIT CLASSIFICATION (HONEST SEPARATION OF ERRORS, HEURISTICS & DUPLICATES)
# ==============================================================================

ERROR_AUDIT_KEYS = {
    "scam_tablet_detected", "scam_bundle_detected", "replica_suspected",
    "psu_danger_bomb", "psu_weak_tier", "psu_fake_cert",
    "nobrand_spam_case", "case_spec_typo", "tdp_inflated_note",
    "fake_oled_fixed", "fake_brightness_fixed", "dynamic_contrast_fixed",
    "diag_cm_fixed", "res_typo_fixed", "res_aspect_mismatch",
    "gen5_speed_fixed", "cap_typo_fixed", "dpi_unverified",
    "igpu_fixed", "spec_corrected", "unverified_cpu_model",
    "non_pc_board", "b840_trap_note", "scrape_incomplete",
}

INFERRED_AUDIT_KEYS = {
    "chip_rescued", "cl_rescued", "sensor_rescued",
    "magnetic_he_rescued", "hall_tmr_rescued", "nand_dram_rescued",
    "miniled_rescued", "oled_hdr_peak_normalized", "dual_mode_normalized",
    "socket_normalized", "dp_hz_corrected", "datasheet_corrected",
    "psu_internal_found", "psu_external_found",
    "mat_typo_fixed",  # benign cosmetic material-name normalization, not a spec error
}

DUPLICATE_AUDIT_KEYS = {"duplicates_flagged"}

# Absent core specs: the criterion is estimated from nothing, so even ONE such flag caps confidence at 'med'.
CORE_MISSING_FLAGS = {
    "missing_brightness", "missing_runtime", "missing_suction_pa", "missing_suction_spec",
    "missing_tdp", "missing_weight", "missing_noise", "missing_nand", "missing_speed",
    "missing_cl", "missing_power", "missing_ram", "missing_battery", "missing_hz",
    "missing_res", "missing_fans", "missing_leak_prot", "missing_audio",
}


def classify_audit_counts(counts: dict[str, int] | None) -> dict[str, Any]:
    """Split audit counters into 4 transparent buckets so duplicates & heuristics never inflate error counts."""
    counts = counts or {}
    errors = 0
    inferred = 0
    duplicates = 0
    separated = 0
    by_bucket: dict[str, dict[str, int]] = {
        "errors": {},
        "inferred": {},
        "duplicates": {},
        "separated": {},
    }
    for k, v in counts.items():
        iv = int(v or 0)
        if iv <= 0:
            continue
        if k in DUPLICATE_AUDIT_KEYS:
            duplicates += iv
            by_bucket["duplicates"][k] = iv
        elif k.endswith("_separated") or "separated" in k:
            separated += iv
            by_bucket["separated"][k] = iv
        elif k in INFERRED_AUDIT_KEYS or k.endswith("_rescued") or k.endswith("_normalized"):
            inferred += iv
            by_bucket["inferred"][k] = iv
        elif k in ERROR_AUDIT_KEYS or any(t in k for t in ("scam", "fake", "danger", "spam", "typo", "fixed", "unverified", "trap", "weak", "replica")):
            errors += iv
            by_bucket["errors"][k] = iv
        else:
            inferred += iv
            by_bucket["inferred"][k] = iv
    return {
        "errors": errors,
        "inferred": inferred,
        "duplicates": duplicates,
        "separated": separated,
        "by_bucket": by_bucket,
    }


# ==============================================================================
# SHARED TEXT, SPEC & MATH UTILITIES
# ==============================================================================

def _clean_text(v: Any) -> Any:
    if isinstance(v, str):
        return html.unescape(v).replace("\ufeff", "").strip()
    return v


def load_raw(slug: str) -> list[dict[str, Any]]:
    path = DATA_DIR / f"{slug}_raw.jsonl"
    if not path.exists():
        return []
    recs: dict[str, dict[str, Any]] = {}
    with open(path, "r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                print(f"[common] Warning: skipping truncated/corrupt JSONL line {lineno} in {path}", flush=True)
                continue
            pid = str(r["id"])
            # Prefer _ok record, or newer line when both are _ok
            prev = recs.get(pid)
            if prev is None or (r.get("_ok") and not prev.get("_ok")) or (r.get("_ok") == prev.get("_ok")):
                if "title" in r:
                    r["title"] = _clean_text(r["title"])
                if "brand" in r:
                    r["brand"] = _clean_text(r["brand"])
                if isinstance(r.get("specs"), dict):
                    r["specs"] = {k: _clean_text(v) for k, v in r["specs"].items()}
                if isinstance(r.get("specs_by_name"), dict):
                    r["specs_by_name"] = {_clean_text(k): _clean_text(v) for k, v in r["specs_by_name"].items()}
                recs[pid] = r
    return [r for r in recs.values() if r.get("in_stock", True) is not False]


_EXTRA_MARKDOWN_USED_RE = re.compile(
    r"\(sn:|уцен|витрин|\brdu\b|б/у|\bused\b|refurb|восстановлен|дефект|после\s+ремонта|"
    r"\b(?:demo|демо)\b|выставоч|демонстрацион|экспозицион|open[\s-]?box|second[\s-]?hand|некондиц|без\s+коробк",
    re.I,
)


def _is_extra_markdown_or_used(rec: dict[str, Any]) -> bool:
    av_low = str(rec.get("avail") or "").lower()
    if "аналог" in av_low or "уведом" in av_low or "/product/analog/" in str(rec.get("url") or "").lower():
        return True
    return ("+" in str(rec.get("id") or "")) or bool(_EXTRA_MARKDOWN_USED_RE.search(str(rec.get("title") or "")))


def load_extra_store_raws(slug: str) -> list[dict[str, Any]]:
    """Load raw records from all non-Kaspi store prefixes for a category slug."""
    out: list[dict[str, Any]] = []
    for prefix in EXTRA_STORE_PREFIXES:
        rows = load_raw(f"{prefix}_{slug}")
        default_store = EXTRA_STORE_NAMES.get(prefix, prefix)
        for r in rows:
            if _is_extra_markdown_or_used(r):
                continue
            if not r.get("store"):
                r["store"] = default_store
            out.append(r)
    return out


def format_store_summary(raw_records: list[dict[str, Any]]) -> str:
    """Format canonical store count prefix like 'Kaspi.kz (120) + DNS-Shop.kz (80) · '."""
    counts: Counter[str] = Counter()
    for r in raw_records:
        st = str(r.get("store") or "Kaspi.kz").strip() or "Kaspi.kz"
        counts[st] += 1
    if not counts:
        return ""
    ordered = [st for st in STORE_ORDER if st in counts]
    ordered.extend(sorted(st for st in counts if st not in STORE_ORDER))
    if len(ordered) == 1 and ordered[0] == "Kaspi.kz":
        return ""
    return " + ".join(f"{st} ({counts[st]})" for st in ordered) + " · "


def format_multi_store_title(base_title: str, raw_records: list[dict[str, Any]]) -> str:
    """Keep crisp category title; show '(Kaspi + DNS)' only when strictly those two exist."""
    stores = {str(r.get("store") or "Kaspi.kz").strip() for r in raw_records}
    if len(stores) <= 1:
        return base_title
    if stores == {"Kaspi.kz", "DNS-Shop.kz"}:
        return f"{base_title} (Kaspi + DNS)"
    return base_title


def get_dataset_freshness(slug: str) -> str:
    """Return latest ISO date (YYYY-MM-DD) of actual price/catalog fetch for a category."""
    extra_raw_paths = [DATA_DIR / f"{p}_{slug}_raw.jsonl" for p in EXTRA_STORE_PREFIXES]
    if slug == "coolers":
        raw_paths = [DATA_DIR / "air_coolers_raw.jsonl", DATA_DIR / "aio_coolers_raw.jsonl", *extra_raw_paths]
        cat_paths = [DATA_DIR / "air_coolers_catalog.json", DATA_DIR / "aio_coolers_catalog.json", *extra_raw_paths]
    elif slug == "monitors":
        raw_paths = [Path("kaspi_monitors_raw.jsonl"), *extra_raw_paths]
        cat_paths = [Path("kaspi_monitors_raw.jsonl"), Path("kaspi_monitors_analysis.csv"), *extra_raw_paths]
    elif slug in DNS_ONLY_SLUGS:
        raw_paths = list(extra_raw_paths)
        cat_paths = [DATA_DIR / f"dns_{slug}_catalog.json", *extra_raw_paths]
    else:
        raw_paths = [DATA_DIR / f"{slug}_raw.jsonl", *extra_raw_paths]
        cat_paths = [DATA_DIR / f"{slug}_catalog.json", DATA_DIR / f"{slug}_raw.jsonl", *extra_raw_paths]

    explicit_ts: list[str] = []
    for p in raw_paths:
        if p.exists():
            try:
                with open(p, "rb") as bf:
                    bf.seek(0, os.SEEK_END)
                    sz = bf.tell()
                    bf.seek(max(0, sz - 65536))
                    tail = bf.read().decode("utf-8", errors="ignore").splitlines()
                for line in reversed(tail):
                    if "price_updated_at" in line or "scraped_at" in line or "parsed_at" in line:
                        obj = json.loads(line)
                        ts = obj.get("price_updated_at") or obj.get("scraped_at") or obj.get("parsed_at")
                        if ts:
                            explicit_ts.append(str(ts)[:10])
                            break
            except Exception:
                pass
    if explicit_ts:
        # Use min() across multi-source files so stale prices in one store aren't masked by a fresher store
        return min(explicit_ts)

    mtimes = [p.stat().st_mtime for p in cat_paths if p.exists()]
    if mtimes:
        dt = datetime.fromtimestamp(max(mtimes), tz=timezone.utc)
        return dt.strftime("%Y-%m-%d")
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")


def _norm_key(k: str) -> str:
    return str(k or "").lower().replace("ё", "е").strip()


def is_yes(val: str | None) -> bool:
    if not val:
        return False
    return str(val).strip().lower() in ("есть", "да", "true", "1", "yes")


def gspec(rec: dict, *keys: str) -> str:
    """Get first non-empty value from specs (by code) or specs_by_name (by substring, ё==е)."""
    by_code = rec.get("specs") or {}
    by_name = rec.get("specs_by_name") or {}
    for k in keys:
        if k in by_code and by_code[k]:
            return str(by_code[k]).strip()
        if k in by_name and by_name[k]:
            return str(by_name[k]).strip()
    low_map = {_norm_key(nk): nv for nk, nv in by_name.items()}
    for k in keys:
        kl = _norm_key(k)
        if kl in low_map and low_map[kl]:
            return str(low_map[kl]).strip()
    for k in keys:
        kl = _norm_key(k)
        for nk, nv in low_map.items():
            if kl in nk and nv:
                return str(nv).strip()
    return ""


def parse_num(val: str | None) -> float | None:
    if not val:
        return None
    s = str(val).replace("\xa0", " ").replace("\u202f", " ").replace(" ", "")
    m = re.search(r"(\d+(?:[.,]\d+)?)", s)
    return float(m.group(1).replace(",", ".")) if m else None


def parse_weight_g(
    val: str | None,
    *,
    bare_kg_max: float = 5.0,
    g_as_kg_below: float = 0.0,
) -> float | None:
    """Parse weight string into grams, converting kg/кг (and bare/mistyped < threshold values) × 1000."""
    if not val:
        return None
    s = str(val).replace("\xa0", " ").replace("\u202f", " ").strip().lower()
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(кг|kg|гр|gr|г|g)?(?![a-zа-яё])", s)
    if not m:
        return None
    v = float(m.group(1).replace(",", "."))
    if v <= 0:
        return None
    unit = m.group(2) or ""
    if unit in ("кг", "kg"):
        return v * 1000.0
    if not unit and v < bare_kg_max:
        return v * 1000.0
    if unit in ("г", "g", "гр", "gr") and g_as_kg_below > 0 and v < g_as_kg_below:
        return v * 1000.0
    return v


def summarize_availability(records: list[dict[str, Any]], raw_records: list[dict[str, Any]]) -> str:
    """Format honest availability summary separating DNS ('в наличии'/'под заказ') from other stores."""
    prefix = format_store_summary(raw_records)
    dns_recs = [r for r in records if str(r.get("st") or "") == "DNS-Shop.kz"]
    other_recs = [r for r in records if str(r.get("st") or "") != "DNS-Shop.kz"]
    if dns_recs and other_recs:
        dns_now = sum(1 for r in dns_recs if "в наличии" in str(r.get("avail") or "").lower())
        dns_later = len(dns_recs) - dns_now
        return f"{prefix}DNS: {dns_now} в наличии, {dns_later} под заказ · остальные магазины: {len(other_recs)} в продаже"
    if dns_recs:
        dns_now = sum(1 for r in dns_recs if "в наличии" in str(r.get("avail") or "").lower())
        return f"{prefix}{dns_now} в наличии, {len(dns_recs) - dns_now} под заказ"
    return f"{prefix}{len(other_recs)} в продаже"


def parse_int_from(val: str | None, pattern: str) -> int | None:
    if not val:
        return None
    m = re.search(pattern, str(val), re.IGNORECASE)
    if not m:
        return None
    return int(float(m.group(1).replace(",", ".")))


def compute_trust(brand: str, rating: float, reviews: int, flags: list[str], trusted_brands: set[str]) -> float:
    b_low = brand.strip().lower()
    bayes = (rating * reviews + 4.3 * 5) / (reviews + 5) if rating > 0 else 4.2
    rev_sc = min(1.0, math.log10(reviews + 1) / math.log10(250)) * 48.0
    rat_sc = max(0.0, (bayes - 3.0) / 2.0) * 32.0
    brand_sc = 20.0 if b_low in trusted_brands else (10.0 if b_low and b_low != "без бренда" else 0.0)
    pen = 0.0
    for fl in flags:
        if fl == "mat_typo_fixed":
            continue  # benign cosmetic normalization: never penalizes trust
        if any(k in fl for k in ("scam", "replica", "fake", "danger", "smr_nas_trap", "nobrand_spam", "non_pc_board")):
            pen += 40.0
        elif any(k in fl for k in ("fixed", "unverified", "mismatch", "suspect", "typo", "weak", "trap", "inflated", "refurb")):
            pen += 14.0
        elif "incomplete" in fl:
            pen += 15.0
    return round(float(np.clip(rev_sc + rat_sc + brand_sc - pen, 0.0, 100.0)), 1)


def compute_spec_confidence(rec: dict[str, Any]) -> tuple[str, int, str]:
    """
    Evaluate how directly verified vs heuristically inferred a record's specifications are.
    Returns (level: 'high'|'med'|'low', pct: 0..100, note: str).
    """
    sp = rec.get("sp") or []
    flags = rec.get("fl") or []
    total_sp = len(sp) or 1
    empty_sp = 0
    partial_missing = 0
    dash_segments = 0
    heuristic_hits = 0

    for _, val in sp:
        vs = str(val or "").strip()
        vl = vs.lower()
        row_dashes = len(re.findall(r"(?:^|[\s·(/,:])—(?=$|[\s·)/,;])", vs))
        dash_segments += row_dashes
        if not vs or vl in ("—", "-", "нет данных", "не указано", "не указано / нет") or re.fullmatch(r"[—\-·\s/]+", vs):
            empty_sp += 1
        elif "не указано" in vl or "— · —" in vl or "неизвестн" in vl or vs.count("—") >= 2:
            empty_sp += 1
        elif "· —" in vs or "— ·" in vs or "? кн." in vl:
            partial_missing += 1
        if any(k in vl for k in ("оценка", "~", "из sku", "база ", "не проверен")):
            heuristic_hits += 1

    c_vals = [str(rec.get(k) or "").strip() for k in ("c1", "c2", "c3", "c4")]
    c_joined = " ".join(c_vals).lower()
    if "оценка" in c_joined or "~" in c_joined:
        heuristic_hits = max(heuristic_hits, 1)
    for cv in c_vals:
        cvl = cv.lower()
        if cv in ("—", "-") or "неизвестн" in cvl:
            partial_missing += 1

    inferred_flags = [
        f for f in flags
        if any(t in f for t in ("rescued", "estimated", "datasheet", "corrected")) or f == "missing_suction_spec"
    ]
    error_flags = [
        f for f in flags
        if f != "mat_typo_fixed"  # benign cosmetic normalization, not an error
        and any(t in f for t in ("scam", "fake", "danger", "typo", "unverified", "mismatch", "inflated", "spam", "incomplete", "fixed", "weak", "trap", "replica"))
    ]

    # Explicit missing_* flags (e.g. missing_brightness) mean a key spec was never published by the store:
    # the card may look "filled" (no '—' cell) but the underlying criterion is estimated from nothing.
    missing_flags = [f for f in flags if str(f).startswith("missing_")]

    score = 96
    score -= min(38, empty_sp * 11 + partial_missing * 5)
    if dash_segments >= 2 or empty_sp >= 2:
        score = min(score, 79)  # >=2 absent '—' segments in sp can never be 'high'
    if missing_flags:
        score -= min(30, len(missing_flags) * 10)
        if len(missing_flags) >= 2:
            score = min(score, 79)  # two or more absent key specs can never be 'high'
    has_heuristic = bool(heuristic_hits or inferred_flags)
    if has_heuristic:
        score -= min(28, 18 + (heuristic_hits + len(inferred_flags) - 1) * 5)
        score = min(score, 78)  # Any model relying on heuristic/estimated core specs caps at 'med'
    if any(f in CORE_MISSING_FLAGS for f in flags):
        score = min(score, 78)  # a single absent core spec can never be 'high'
    if error_flags:
        score -= min(35, 22 + (len(error_flags) - 1) * 8)
    if rec.get("susp"):
        score -= 12
    score = int(max(18, min(98, score)))

    filled = max(0, total_sp - empty_sp)
    if score >= 80:
        level = "high"
        if missing_flags:
            note = f"Прямые спеки ({filled}/{total_sp}), не указано в карточке: {len(missing_flags)}"
        else:
            note = f"Прямые спеки ({filled}/{total_sp})"
    elif score >= 58:
        level = "med"
        if heuristic_hits or inferred_flags:
            note = f"Частично эвристика/база ({filled}/{total_sp} полей)"
        elif missing_flags:
            note = f"Неполная карточка ({filled}/{total_sp} полей, не указано: {len(missing_flags)})"
        else:
            note = f"Неполная карточка ({filled}/{total_sp} полей)"
    else:
        level = "low"
        if error_flags:
            note = f"Есть аномалии/опечатки ({filled}/{total_sp} полей)"
        else:
            note = f"Мало данных / оценка ({filled}/{total_sp} полей)"
    return level, score, note


def filter_records_for_preset(records: list[dict[str, Any]], preset: dict[str, Any]) -> list[dict[str, Any]]:
    """Apply hard compatibility constraints attached to a preset (mirrors frontend JS filter exactly)."""
    cons = preset.get("constraints")
    if not cons:
        return list(records)
    out = []
    for d in records:
        ok = True
        for k, v in cons.items():
            if k == "f1" and d.get("f1") != v:
                ok = False
            elif k == "f1_in" and d.get("f1") not in v:
                ok = False
            elif k == "f2" and d.get("f2") != v:
                ok = False
            elif k == "f3" and d.get("f3") != v:
                ok = False
            elif k == "b1" and bool(d.get("b1")) is not bool(v):
                ok = False
            elif k == "b2" and bool(d.get("b2")) is not bool(v):
                ok = False
            elif k == "min_m1" and float(d.get("m1") or 0) < float(v):
                ok = False
            elif k == "max_m1" and float(d.get("m1") or 0) > float(v):
                ok = False
            elif k == "min_m2" and float(d.get("m2") or 0) < float(v):
                ok = False
            elif k == "seg" and d.get("seg") != v:
                ok = False
            elif k == "seg_in" and d.get("seg") not in v:
                ok = False
            if not ok:
                break
        if ok:
            out.append(d)
    return out


def apply_dedup_and_pareto(records: list[dict], weights: list[int], audit_counts: Counter) -> None:
    """Sort by price, flag exact pricier SKU duplicates, compute default balanced Pareto."""
    w_sum = sum(weights) or 1
    nw = [w / w_sum for w in weights]
    for r in records:
        r["_idx"] = round(sum((r["s"][i] or 0) * nw[i] for i in range(8)), 2)

    records.sort(key=lambda x: (x["p"], -x["_idx"]))
    # Scope dedup by (main, store, mk) so Kaspi.kz and DNS-Shop.kz listings never collapse into each other,
    # and NEVER allow susp=True records to poison clean records!
    best_by_key: dict[tuple[bool, str, str], tuple[int, float]] = {}
    for r in records:
        mk = r.get("_mkey")
        if not mk or r.get("susp"):
            continue
        scope_key = (bool(r.get("main")), str(r.get("st") or ""), mk)
        if scope_key not in best_by_key:
            best_by_key[scope_key] = (r["p"], r["_idx"])
        else:
            bp, bidx = best_by_key[scope_key]
            if bidx >= r["_idx"] - 1.0:
                r["dup"] = True
                r["twp"] = bp
                audit_counts["duplicates_flagged"] += 1
            elif r["_idx"] > bidx + 1.0:
                best_by_key[scope_key] = (r["p"], r["_idx"])

    mx = -1.0
    for r in records:
        if r["main"] and not r["susp"] and not r["dup"] and r["_idx"] > mx:
            r["_pareto"] = True
            mx = r["_idx"]
        else:
            r["_pareto"] = False


def save_category_outputs(slug: str, cfg: dict, records: list[dict], audit: dict):
    clean_recs = []
    rows_csv = []
    conf_counts = Counter()

    for r in records:
        cf, cfp, cfn = compute_spec_confidence(r)
        r["cf"] = cf
        r["cfp"] = cfp
        r["cfn"] = cfn
        if r["main"] and not r["susp"] and not r["dup"]:
            conf_counts[cf] += 1

        clean_r = {k: v for k, v in r.items() if not k.startswith("_")}
        op_val: int | None = None
        if "op" in clean_r:
            raw_op = clean_r.get("op")
            try:
                parsed_op = int(raw_op) if raw_op not in (None, "") else 0
            except (TypeError, ValueError):
                parsed_op = 0
            if parsed_op > int(clean_r.get("p") or 0):
                clean_r["op"] = parsed_op
                op_val = parsed_op
            else:
                clean_r.pop("op", None)
        clean_recs.append(clean_r)
        row_out = {
            "id": r["id"], "name": r["n"], "brand": r["b"], "url": r["u"], "price": r["p"],
            "old_price": op_val, "store": r.get("st") or "Kaspi.kz",
            "is_main": r["main"], "segment": r["seg"], "group": r["grp"],
            "index_balanced": r["_idx"], "is_pareto": r["_pareto"],
            "trust_score": r["tr"], "rating": r["rat"], "reviews": r["rev"],
            "spec_confidence": cf, "spec_confidence_pct": cfp, "spec_confidence_note": cfn,
            "is_suspicious": r["susp"], "is_duplicate": r["dup"], "cheaper_twin": r["twp"],
            "flags": ",".join(r["fl"]),
            cfg["cols"][0]: r["c1"], cfg["cols"][1]: r["c2"],
            cfg["cols"][2]: r["c3"], cfg["cols"][3]: r["c4"],
            **{f"s_{i+1}_{lbl}": r["s"][i] for i, lbl in enumerate(cfg["score_labels"])},
        }
        rows_csv.append(row_out)

    df = pd.DataFrame(rows_csv)
    if df.empty:
        par_df = df.copy()
        seg_par_df = df.copy()
    else:
        tmp_csv = DATA_DIR / f"{slug}_analysis.csv.tmp"
        df.to_csv(tmp_csv, index=False, encoding="utf-8-sig")
        _atomic_chmod_replace(tmp_csv, DATA_DIR / f"{slug}_analysis.csv")

        par_df = df[df["is_pareto"]].copy()
        tmp_par = DATA_DIR / f"{slug}_pareto.csv.tmp"
        par_df.to_csv(tmp_par, index=False, encoding="utf-8-sig")
        _atomic_chmod_replace(tmp_par, DATA_DIR / f"{slug}_pareto.csv")

        seg_par_rows = []
        for _, g in df[df["is_main"] & (~df["is_suspicious"]) & (~df["is_duplicate"])].groupby("segment"):
            mx = -1.0
            for _, row in g.sort_values(["price", "index_balanced"], ascending=[True, False]).iterrows():
                if row["index_balanced"] > mx:
                    seg_par_rows.append(row)
                    mx = row["index_balanced"]
        seg_par_df = pd.DataFrame(seg_par_rows)

        tmp_xlsx = DATA_DIR / f"{slug}_analysis.tmp.xlsx"
        with pd.ExcelWriter(tmp_xlsx, engine="openpyxl") as writer:
            df[df["is_main"]].to_excel(writer, sheet_name="Основные модели", index=False)
            par_df.to_excel(writer, sheet_name="Граница Парето", index=False)
            if len(seg_par_df):
                seg_par_df.to_excel(writer, sheet_name="Парето по сегментам", index=False)
            df[df["flags"] != ""].to_excel(writer, sheet_name="Аудит и аномалии", index=False)
        _atomic_chmod_replace(tmp_xlsx, DATA_DIR / f"{slug}_analysis.xlsx")

    store_counts_clean = Counter(
        str(r.get("st") or "Kaspi.kz")
        for r in clean_recs
        if r.get("main") and not r.get("susp") and not r.get("dup")
    )
    store_counts_total = Counter(str(r.get("st") or "Kaspi.kz") for r in clean_recs)
    disc_count = sum(
        1 for r in clean_recs
        if r.get("main") and not r.get("susp") and not r.get("dup") and r.get("op") and r["op"] > r["p"]
    )
    audit["pareto_count"] = int(len(par_df))
    audit["breakdown"] = classify_audit_counts(audit.get("counts"))
    audit["confidence_summary"] = dict(conf_counts)
    audit["store_counts"] = dict(sorted(store_counts_clean.items()))
    audit["store_totals"] = dict(sorted(store_counts_total.items()))
    audit["discounted_count"] = int(disc_count)
    audit["data_updated_at"] = get_dataset_freshness(slug)

    tmp_aud = DATA_DIR / f"{slug}_audit.json.tmp"
    with open(tmp_aud, "w", encoding="utf-8") as f:
        json.dump(audit, f, ensure_ascii=False, indent=2)
    _atomic_chmod_replace(tmp_aud, DATA_DIR / f"{slug}_audit.json")

    tmp_stu = DATA_DIR / f"{slug}_studio.json.tmp"
    with open(tmp_stu, "w", encoding="utf-8") as f:
        json.dump({"cfg": cfg, "records": clean_recs, "audit": audit}, f, ensure_ascii=False)
    _atomic_chmod_replace(tmp_stu, DATA_DIR / f"{slug}_studio.json")

    bd = audit["breakdown"]
    print(
        f"[{slug}] Saved! total={len(df)}, clean_main={audit['clean_main_models']}, pareto={len(par_df)}, "
        f"errors={bd['errors']}, inferred={bd['inferred']}, dups={bd['duplicates']}, sep={bd['separated']}"
    )
    for i, (_, row) in enumerate(par_df.head(12).iterrows(), 1):
        print(
            f"  {i:2d}. {int(row['price']):>9,} ₸ | idx={row['index_balanced']:5.1f} | "
            f"rev={int(row['reviews']):4d} | {row['group']:16s} | {row[cfg['cols'][0]]} | {row['name'][:52]}"
        )


_MKEY_COLORS_RE = re.compile(
    r"\b(?:черный|чёрный|черная|белый|белая|серый|серая|серебристый|серебристая|синий|синяя|"
    r"голубой|красный|красная|розовый|розовая|золотой|золотистый|зеленый|зелёный|зеленая|"
    r"фиолетовый|фиолетовая|оранжевый|оранжевая|желтый|жёлтый|бежевый|коричневый|бирюзовый|"
    r"бордовый|лавандовый|мятный|графитовый|титановый|темно-серый|темно-синий|светло-серый|"
    r"песочный|пустынный|коралловый|пурпурный|сиреневый|бронзовый|медный|мультиколор|прозрачный|"
    r"black|white|silver|grey|gray|blue|pink|gold|green|purple|orange|red|yellow|beige|"
    r"titanium|graphite|midnight|starlight|space|desert|natural|ultramarine|teal|lavender|mint)"
    r"(?!\s*(?:switch|свитч|переключат))\b",
    re.I,
)
_MKEY_UNITS_RE = re.compile(
    r"(?:^\d+(?:[.,]\d+)?(?:gb|tb|mb|гб|тб|мб|w|вт|mhz|мгц|hz|гц|mm|мм|mah|мач|pin|bit|бит|rpm|dpi|g|г|кг|kg|in|\"|')$|"
    r"^\d+/\d+(?:gb|tb|гб|тб)?$|"
    r"^ddr[345]$|^gddr[567]x?$|^pcie\d*(?:\.\d)?$|^usb\d*(?:\.\d)?$|^bt\d*(?:\.\d)?$)",
    re.I,
)
_MKEY_STOPWORDS = {
    "игровая", "игровой", "беспроводная", "беспроводной", "проводная", "проводной",
    "механическая", "механический", "оптическая", "лазерная", "магнитная", "мембранная",
    "наушники", "гарнитура", "геймпад", "клавиатура", "мышь", "мышка", "смартфон", "планшет",
    "видеокарта", "процессор", "материнская", "плата", "блок", "питания", "корпус", "накопитель",
    "жесткий", "диск", "оперативная", "память", "модуль", "памяти", "кулер", "система",
    "охлаждения", "сжо", "hdd", "ssd", "nvme", "sata", "usb", "type-c", "bluetooth", "wireless",
    "wired", "gaming", "edition", "global", "eac", "oem", "box", "tray", "bulk", "rgb", "argb",
    "led", "pwm", "lhr", "new", "original", "оригинал", "версия", "version", "with", "для", "пк",
    "pc", "mac", "and", "the", "for", "dual", "sim", "esim", "5g", "4g", "lte", "nfc", "ru", "eu", "kz", "cn",
    "гб", "тб", "мб", "вт", "мм", "гц", "мгц", "об/мин", "gb", "tb", "mb",
}


def make_mkey(brand: str, title: str, extra: str = "") -> str | None:
    """
    Build a collision-resistant model deduplication key:
    - Strips brand tokens (so digit-bearing brands like A4Tech/1STPLAYER/8BitDo/1MORE/INNO3D never collide).
    - Strips colors, '+ подарок' suffixes, category prefixes, and generic storage/power/unit tokens
      (so 256gb/512gb/750w never merge different phones/tablets/PSUs).
    - Preserves up to 4 distinctive model/series tokens (so Z890 EAGLE != Z890 AORUS ELITE,
      iPhone 15 Pro Max != iPhone 17, MP600 Elite != MP600 PRO, and Cyrillic/short SKUs like Poco C85 dedup cleanly).
    """
    b = re.sub(r"[^a-z0-9]", "", brand.lower())
    if not b or brand.lower() == "без бренда":
        return None

    s = re.sub(r"\+\s*подарок.*$", "", title.lower())
    s = re.sub(r"\([^)]*(?:подарок|чехол|стекло|кабель)[^)]*\)", " ", s)
    # Remove explicit Russian capacity expressions like "6 гб/128 гб", "512 гб", "750 вт"
    s = re.sub(r"\b\d+(?:[.,]\d+)?\s*(?:гб|тб|мб|вт|мгц|гц|мм|мач|об/мин|gb|tb|mb|mhz|hz|mm|mah)\b", " ", s)
    s = _MKEY_COLORS_RE.sub(" ", s)

    # Strip brand tokens (both full spaced brand words and compacted alphanumeric form)
    brand_words = {w for w in re.findall(r"[a-z0-9а-яё]+", brand.lower()) if len(w) >= 2}
    brand_words.add(b)

    raw_toks = re.findall(r"[a-z0-9а-яё][a-z0-9а-яё\-]{0,28}", s)
    sig_toks: list[str] = []
    for raw_t in raw_toks:
        t = raw_t.strip("-")
        if not t or len(t) < 2 and not t.isdigit():
            continue
        t_alnum = re.sub(r"[^a-z0-9а-яё]", "", t)
        if not t_alnum:
            continue
        if t in brand_words or t_alnum in brand_words:
            continue
        if t in _MKEY_STOPWORDS or t_alnum in _MKEY_STOPWORDS:
            continue
        if _MKEY_UNITS_RE.match(t) or _MKEY_UNITS_RE.match(t_alnum):
            continue
        # Skip isolated 1-digit numbers unless paired with a series token (e.g. "pro 3", "ultimate 2", "pad 7")
        if t.isdigit() and len(t) == 1 and not sig_toks:
            continue
        if t not in sig_toks:
            sig_toks.append(t)
        if len(sig_toks) >= 4:
            break

    if not sig_toks:
        return None
    # Require at least one digit or a distinctive >=3 char model token
    if not any(re.search(r"\d", t) or len(t) >= 3 for t in sig_toks):
        return None
    model_sig = "-".join(sig_toks)
    return f"{b}|{model_sig}|{extra}"

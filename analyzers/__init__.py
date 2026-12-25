"""Modular Kaspi Tech Studio domain analyzers."""
from __future__ import annotations

import sys

from .brands import (
    AUDIO_BRANDS,
    AUDIOPHILE_BRANDS,
    CASE_BRANDS,
    COOLER_BRANDS,
    CPU_BRANDS,
    CTRL_BRANDS,
    GPU_BRANDS,
    HDD_BRANDS,
    KB_BRANDS,
    MB_BRANDS,
    MICE_BRANDS,
    PHONE_BRANDS,
    PSU_BRANDS,
    RAM_BRANDS,
    RUGGED_BRANDS,
    SSD_BRANDS,
    TABLET_BRANDS,
)
from .cases import analyze_cases
from .common import (
    DATA_DIR,
    EXTRA_STORE_PREFIXES,
    apply_dedup_and_pareto,
    classify_audit_counts,
    compute_spec_confidence,
    compute_trust,
    filter_records_for_preset,
    format_multi_store_title,
    format_store_summary,
    get_dataset_freshness,
    gspec,
    load_extra_store_raws,
    load_raw,
    make_mkey,
    parse_int_from,
    parse_num,
    save_category_outputs,
)
from .coffee import analyze_coffee
from .coolers import analyze_coolers
from .cpus import analyze_cpus
from .fridges import analyze_fridges
from .gpus import analyze_gpus
from .hdds import analyze_hdds
from .kettles import analyze_kettles
from .laptops import analyze_laptops
from .meat_grinders import analyze_meat_grinders
from .mobile import analyze_smartphones, analyze_tablets, score_soc
from .motherboards import analyze_motherboards
from .peripherals import (
    analyze_controllers,
    analyze_headphones,
    analyze_keyboards,
    analyze_mice,
)
from .psu import analyze_psu
from .ram import analyze_ram
from .robot_vacuums import analyze_robot_vacuums
from .ssds import analyze_ssds
from .tvs import analyze_tvs
from .vacuums import analyze_vacuums
from .washers import analyze_washers

DNS_ONLY_SLUGS = {
    "meat_grinders",
    "laptops",
    "tvs",
    "fridges",
    "washers",
    "vacuums",
    "robot_vacuums",
    "coffee",
    "kettles",
}

ANALYZERS = {
    "mice": analyze_mice,
    "keyboards": analyze_keyboards,
    "headphones": analyze_headphones,
    "controllers": analyze_controllers,
    "smartphones": analyze_smartphones,
    "tablets": analyze_tablets,
    "cpus": analyze_cpus,
    "gpus": analyze_gpus,
    "ssds": analyze_ssds,
    "hdds": analyze_hdds,
    "motherboards": analyze_motherboards,
    "ram": analyze_ram,
    "psu": analyze_psu,
    "coolers": analyze_coolers,
    "cases": analyze_cases,
    "meat_grinders": analyze_meat_grinders,
    "laptops": analyze_laptops,
    "tvs": analyze_tvs,
    "fridges": analyze_fridges,
    "washers": analyze_washers,
    "vacuums": analyze_vacuums,
    "robot_vacuums": analyze_robot_vacuums,
    "coffee": analyze_coffee,
    "kettles": analyze_kettles,
}


def run_analyzers(cats: list[str] | None = None) -> None:
    targets = cats if cats else list(ANALYZERS.keys())
    for c in targets:
        if c not in ANALYZERS:
            print(f"Unknown category: {c}")
            continue
        has_extra = any((DATA_DIR / f"{p}_{c}_raw.jsonl").exists() for p in EXTRA_STORE_PREFIXES)
        if c == "coolers":
            has_any = (
                (DATA_DIR / "air_coolers_raw.jsonl").exists()
                or (DATA_DIR / "aio_coolers_raw.jsonl").exists()
                or has_extra
            )
            if not has_any:
                print("[coolers] Skipping — no air/aio/extra coolers_raw.jsonl yet")
                continue
        elif c in DNS_ONLY_SLUGS:
            if not has_extra:
                print(f"[{c}] Skipping — no extra store raw JSONL yet")
                continue
        elif not (DATA_DIR / f"{c}_raw.jsonl").exists() and not has_extra:
            print(f"[{c}] Skipping — no data/{c}_raw.jsonl or extra store raw JSONL yet")
            continue
        ANALYZERS[c]()


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    run_analyzers(args or None)

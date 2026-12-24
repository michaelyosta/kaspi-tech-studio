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
    apply_dedup_and_pareto,
    classify_audit_counts,
    compute_spec_confidence,
    compute_trust,
    filter_records_for_preset,
    get_dataset_freshness,
    gspec,
    load_raw,
    make_mkey,
    parse_int_from,
    parse_num,
    save_category_outputs,
)
from .coolers import analyze_coolers
from .cpus import analyze_cpus
from .gpus import analyze_gpus
from .hdds import analyze_hdds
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
from .ssds import analyze_ssds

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
}


def run_analyzers(cats: list[str] | None = None) -> None:
    targets = cats if cats else list(ANALYZERS.keys())
    for c in targets:
        if c not in ANALYZERS:
            print(f"Unknown category: {c}")
            continue
        if c == "coolers":
            if not (DATA_DIR / "air_coolers_raw.jsonl").exists() and not (DATA_DIR / "aio_coolers_raw.jsonl").exists():
                print("[coolers] Skipping — no data/air_coolers_raw.jsonl or aio_coolers_raw.jsonl yet")
                continue
        elif c == "meat_grinders":
            if not (DATA_DIR / "dns_meat_grinders_raw.jsonl").exists():
                print("[meat_grinders] Skipping — no data/dns_meat_grinders_raw.jsonl yet")
                continue
        elif not (DATA_DIR / f"{c}_raw.jsonl").exists():
            print(f"[{c}] Skipping — no data/{c}_raw.jsonl yet")
            continue
        ANALYZERS[c]()


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    run_analyzers(args or None)

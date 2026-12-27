from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

import numpy as np

from .common import (
    DATA_DIR,
    apply_dedup_and_pareto,
    compute_trust,
    gspec,
    load_raw,
    make_mkey,
    parse_int_from,
    parse_num,
    save_category_outputs,
    load_extra_store_raws,
    format_store_summary,
    format_multi_store_title,
)
from .brands import CPU_BRANDS

# Real-world desktop & server CPU benchmark table:
# (regex, canonical_label, cores, threads, l3_mb, tdp_w, igpu_tier, game_sc, mt_sc, st_sc, arch)
# igpu_tier: 0..100 (12=none/F, 45=old UHD, 54=RDNA2 2CU, 62-68=UHD730/770, 74-78=Vega7/8 or Xe-LPG, 80-100=740M/760M/780M)
CPU_BENCH_DB: list[tuple[str, str, int, int, int, int, int, int, int, int, str]] = [
    # --- AMD AM5 Zen 5 (9000 series + X3D) ---
    (r"\b9950x3d2\b", "Ryzen 9 9950X3D2", 16, 32, 192, 200, 54, 100, 98, 100, "Zen 5 Dual-3D"),
    (r"\b9950x3d\b",  "Ryzen 9 9950X3D",  16, 32, 128, 170, 54,  99, 97,  99, "Zen 5 3D"),
    (r"\b9900x3d\b",  "Ryzen 9 9900X3D",  12, 24, 128, 120, 54,  96, 87,  97, "Zen 5 3D"),
    (r"\b9850x3d\b",  "Ryzen 7 9850X3D",   8, 16,  96, 120, 54, 100, 77,  99, "Zen 5 3D"),
    (r"\b9800x3d\b",  "Ryzen 7 9800X3D",   8, 16,  96, 120, 54,  99, 76,  97, "Zen 5 3D"),
    (r"\b9950x\b",    "Ryzen 9 9950X",    16, 32,  64, 170, 54,  88, 97,  99, "Zen 5"),
    (r"\b9900x\b",    "Ryzen 9 9900X",    12, 24,  64, 120, 54,  86, 87,  97, "Zen 5"),
    (r"\b9700x\b",    "Ryzen 7 9700X",     8, 16,  32,  65, 54,  87, 75,  98, "Zen 5"),
    (r"\b9600x\b",    "Ryzen 5 9600X",     6, 12,  32,  65, 54,  84, 65,  96, "Zen 5"),
    (r"ryzen.*?\b9600\b", "Ryzen 5 9600",   6, 12,  32,  65, 54,  82, 63,  94, "Zen 5"),
    (r"\b9500f\b",    "Ryzen 5 9500F",     6, 12,  32,  65, 12,  81, 62,  92, "Zen 5"),
    # --- AMD AM5 Zen 4 (7000 series + X3D) ---
    (r"\b7950x3d\b",  "Ryzen 9 7950X3D",  16, 32, 128, 120, 54,  93, 92,  89, "Zen 4 3D"),
    (r"\b7900x3d\b",  "Ryzen 9 7900X3D",  12, 24, 128, 120, 54,  89, 83,  88, "Zen 4 3D"),
    (r"\b7800x3d\b",  "Ryzen 7 7800X3D",   8, 16,  96, 120, 54,  94, 70,  86, "Zen 4 3D"),
    (r"\b7600x3d\b",  "Ryzen 5 7600X3D",   6, 12,  96,  65, 54,  90, 59,  84, "Zen 4 3D"),
    (r"\b7500x3d\b",  "Ryzen 5 7500X3D",   6, 12,  96,  65, 54,  89, 58,  83, "Zen 4 3D"),
    (r"\b7950x\b",    "Ryzen 9 7950X",    16, 32,  64, 170, 54,  84, 94,  90, "Zen 4"),
    (r"\b7900x\b",    "Ryzen 9 7900X",    12, 24,  64, 170, 54,  82, 85,  89, "Zen 4"),
    (r"ryzen.*?\b7900\b", "Ryzen 9 7900",     12, 24,  64,  65, 54,  80, 82,  87, "Zen 4"),
    (r"ryzen.*?\b7700x\b", "Ryzen 7 7700X",   8, 16,  32, 105, 54,  82, 73,  89, "Zen 4"),
    (r"ryzen.*?\b7700\b",  "Ryzen 7 7700",    8, 16,  32,  65, 54,  81, 71,  87, "Zen 4"),
    (r"ryzen.*?\b7600x\b", "Ryzen 5 7600X",   6, 12,  32, 105, 54,  80, 62,  88, "Zen 4"),
    (r"ryzen.*?\b7600\b",  "Ryzen 5 7600",    6, 12,  32,  65, 54,  79, 60,  86, "Zen 4"),
    (r"\b7500f\b",    "Ryzen 5 7500F",     6, 12,  32,  65, 12,  79, 60,  85, "Zen 4"),
    (r"\b7400f\b",    "Ryzen 5 7400F",     6, 12,  32,  65, 12,  76, 57,  82, "Zen 4"),
    # --- AMD AM5 8000 APU/F ---
    (r"\b8700g\b",    "Ryzen 7 8700G",     8, 16,  16,  65,100,  74, 68,  83, "Zen 4 APU"),
    (r"\b8700f\b",    "Ryzen 7 8700F",     8, 16,  16,  65, 12,  73, 67,  82, "Zen 4 (16MB)"),
    (r"\b8600g\b",    "Ryzen 5 8600G",     6, 12,  16,  65, 92,  72, 57,  82, "Zen 4 APU"),
    (r"\b8500g\b",    "Ryzen 5 8500G",     6, 12,  16,  65, 80,  66, 51,  78, "Zen 4/4c APU"),
    (r"\b8400f\b",    "Ryzen 5 8400F",     6, 12,  16,  65, 12,  71, 56,  80, "Zen 4 (16MB)"),
    # --- Intel LGA1851 Core Ultra 200S (Arrow Lake & Plus) ---
    (r"\b285k\b",     "Core Ultra 9 285K",     24, 24, 36, 125, 76, 84, 96, 100, "Arrow Lake"),
    (r"\b285\b",      "Core Ultra 9 285",      24, 24, 36,  65, 76, 82, 92,  98, "Arrow Lake"),
    (r"\b270k\s*plus\b", "Core Ultra 7 270K Plus", 24, 24, 36, 125, 76, 85, 94,  98, "Arrow Lake+"),
    (r"\b265kf\b",    "Core Ultra 7 265KF",    20, 20, 30, 125, 12, 83, 89,  97, "Arrow Lake"),
    (r"\b265k\b",     "Core Ultra 7 265K",     20, 20, 30, 125, 76, 83, 89,  97, "Arrow Lake"),
    (r"\b265f\b",     "Core Ultra 7 265F",     20, 20, 30,  65, 12, 80, 85,  94, "Arrow Lake"),
    (r"\b265\b",      "Core Ultra 7 265",      20, 20, 30,  65, 76, 80, 85,  94, "Arrow Lake"),
    (r"\b250kf\s*plus\b", "Core Ultra 5 250KF Plus", 18, 18, 24, 125, 12, 81, 84, 95, "Arrow Lake+"),
    (r"\b250k\s*plus\b",  "Core Ultra 5 250K Plus",  18, 18, 24, 125, 76, 81, 84, 95, "Arrow Lake+"),
    (r"\b245kf\b|at807680640f", "Core Ultra 5 245KF", 14, 14, 24, 125, 12, 78, 77, 94, "Arrow Lake"),
    (r"\b245k\b",     "Core Ultra 5 245K",     14, 14, 24, 125, 76, 78, 77,  94, "Arrow Lake"),
    (r"\b245\b",      "Core Ultra 5 245",      14, 14, 24,  65, 76, 76, 74,  91, "Arrow Lake"),
    (r"\b235\b",      "Core Ultra 5 235",      14, 14, 24,  65, 76, 75, 73,  90, "Arrow Lake"),
    (r"\b230f\b",     "Core Ultra 5 230F",     10, 10, 24,  65, 12, 73, 63,  89, "Arrow Lake"),
    (r"\b225f\b",     "Core Ultra 5 225F",     10, 10, 20,  65, 12, 72, 62,  88, "Arrow Lake"),
    (r"\b225\b",      "Core Ultra 5 225",      10, 10, 20,  65, 76, 72, 62,  88, "Arrow Lake"),
    # --- Intel LGA1700 14th Gen (Raptor Lake Refresh) ---
    (r"\b14900ks\b",  "Core i9-14900KS", 24, 32, 36, 150, 68, 89, 94, 96, "Raptor Lake-R"),
    (r"\b14900kf\b",  "Core i9-14900KF", 24, 32, 36, 125, 12, 88, 93, 95, "Raptor Lake-R"),
    (r"\b14900k\b|cm8071505094018",  "Core i9-14900K",  24, 32, 36, 125, 68, 88, 93, 95, "Raptor Lake-R"),
    (r"\b14900f\b",   "Core i9-14900F",  24, 32, 36,  65, 12, 84, 88, 92, "Raptor Lake-R"),
    (r"\b14900\b",    "Core i9-14900",   24, 32, 36,  65, 68, 84, 88, 92, "Raptor Lake-R"),
    (r"\b14700kf\b|cm8071504820817", "Core i7-14700KF", 20, 28, 33, 125, 12, 86, 88, 92, "Raptor Lake-R"),
    (r"\b14700k\b|cm8071504820816",  "Core i7-14700K",  20, 28, 33, 125, 68, 86, 88, 92, "Raptor Lake-R"),
    (r"\b14790f\b",   "Core i7-14790F",  16, 24, 36,  65, 12, 81, 79, 89, "Raptor Lake-R"),
    (r"\b14700f\b",   "Core i7-14700F",  20, 28, 33,  65, 12, 82, 83, 89, "Raptor Lake-R"),
    (r"\b14700t\b",   "Core i7-14700T",  20, 28, 33,  35, 68, 74, 72, 85, "Raptor Lake-R"),
    (r"\b14700\b",    "Core i7-14700",   20, 28, 33,  65, 68, 82, 83, 89, "Raptor Lake-R"),
    (r"\b14600kf\b",  "Core i5-14600KF", 14, 20, 24, 125, 12, 83, 76, 89, "Raptor Lake-R"),
    (r"\b14600k\b|cm8071505093104",  "Core i5-14600K",  14, 20, 24, 125, 68, 83, 76, 89, "Raptor Lake-R"),
    (r"\b14600t\b",   "Core i5-14600T",  14, 20, 24,  35, 68, 71, 61, 82, "Raptor Lake-R"),
    (r"\b14600\b",    "Core i5-14600",   14, 20, 24,  65, 68, 79, 72, 86, "Raptor Lake-R"),
    (r"\b14500\b",    "Core i5-14500",   14, 20, 24,  65, 68, 76, 70, 84, "Raptor Lake-R"),
    (r"\b14400f\b",   "Core i5-14400F",  10, 16, 20,  65, 12, 72, 62, 81, "Raptor Lake-R"),
    (r"\b14400t\b",   "Core i5-14400T",  10, 16, 20,  35, 62, 65, 53, 77, "Raptor Lake-R"),
    (r"\b14400\b",    "Core i5-14400",   10, 16, 20,  65, 62, 72, 62, 81, "Raptor Lake-R"),
    (r"\b14100f\b",   "Core i3-14100F",   4,  8, 12,  58, 12, 61, 44, 79, "Raptor Lake-R"),
    (r"\b14100t\b",   "Core i3-14100T",   4,  8, 12,  35, 62, 55, 38, 74, "Raptor Lake-R"),
    (r"\b14100\b",    "Core i3-14100",    4,  8, 12,  60, 62, 61, 44, 79, "Raptor Lake-R"),
    # --- Intel LGA1700 13th Gen (Raptor Lake) ---
    (r"\b13900ks\b",  "Core i9-13900KS", 24, 32, 36, 150, 68, 87, 92, 94, "Raptor Lake"),
    (r"\b13900kf\b",  "Core i9-13900KF", 24, 32, 36, 125, 12, 86, 91, 93, "Raptor Lake"),
    (r"\b13900k\b",   "Core i9-13900K",  24, 32, 36, 125, 68, 86, 91, 93, "Raptor Lake"),
    (r"\b13900f\b",   "Core i9-13900F",  24, 32, 36,  65, 12, 82, 86, 90, "Raptor Lake"),
    (r"\b13900\b",    "Core i9-13900",   24, 32, 36,  65, 68, 82, 86, 90, "Raptor Lake"),
    (r"\b13790f\b",   "Core i7-13790F",  16, 24, 33,  65, 12, 80, 79, 88, "Raptor Lake"),
    (r"\b13700kf\b",  "Core i7-13700KF", 16, 24, 30, 125, 12, 83, 83, 90, "Raptor Lake"),
    (r"\b13700k\b",   "Core i7-13700K",  16, 24, 30, 125, 68, 83, 83, 90, "Raptor Lake"),
    (r"\b13700f\b",   "Core i7-13700F",  16, 24, 30,  65, 12, 79, 78, 87, "Raptor Lake"),
    (r"\b13700t\b",   "Core i7-13700T",  16, 24, 30,  35, 68, 72, 68, 83, "Raptor Lake"),
    (r"\b13700\b",    "Core i7-13700",   16, 24, 30,  65, 68, 79, 78, 87, "Raptor Lake"),
    (r"\b13600kf\b",  "Core i5-13600KF", 14, 20, 24, 125, 12, 81, 74, 87, "Raptor Lake"),
    (r"\b13600k\b",   "Core i5-13600K",  14, 20, 24, 125, 68, 81, 74, 87, "Raptor Lake"),
    (r"\b13600\b",    "Core i5-13600",   14, 20, 24,  65, 68, 76, 70, 84, "Alder/Raptor"),
    (r"\b13500\b",    "Core i5-13500",   14, 20, 24,  65, 68, 74, 69, 82, "Alder/Raptor"),
    (r"\b13490f\b",   "Core i5-13490F",  10, 16, 24,  65, 12, 73, 63, 82, "Raptor Lake"),
    (r"\b13400f\b|cm8071504821112", "Core i5-13400F", 10, 16, 20, 65, 12, 70, 61, 80, "Alder/Raptor"),
    (r"\b13400\b|bx8071513400", "Core i5-13400", 10, 16, 20, 65, 62, 70, 61, 80, "Alder/Raptor"),
    (r"\b13100f\b",   "Core i3-13100F",   4,  8, 12,  58, 12, 59, 42, 77, "Alder/Raptor"),
    (r"\b13100\b",    "Core i3-13100",    4,  8, 12,  60, 62, 59, 42, 77, "Alder/Raptor"),
    # --- Intel LGA1700 12th Gen (Alder Lake) ---
    (r"\b12900ks\b",  "Core i9-12900KS", 16, 24, 30, 150, 68, 79, 80, 88, "Alder Lake"),
    (r"\b12900kf\b",  "Core i9-12900KF", 16, 24, 30, 125, 12, 78, 79, 86, "Alder Lake"),
    (r"\b12900k\b",   "Core i9-12900K",  16, 24, 30, 125, 68, 78, 79, 86, "Alder Lake"),
    (r"\b12900t\b",   "Core i9-12900T",  16, 24, 30,  35, 68, 69, 65, 79, "Alder Lake"),
    (r"\b12900f?\b",  "Core i9-12900",   16, 24, 30,  65, 68, 75, 75, 83, "Alder Lake"),
    (r"\b12700kf\b",  "Core i7-12700KF", 12, 20, 25, 125, 12, 76, 73, 84, "Alder Lake"),
    (r"\b12700k\b",   "Core i7-12700K",  12, 20, 25, 125, 68, 76, 73, 84, "Alder Lake"),
    (r"\b12700f\b",   "Core i7-12700F",  12, 20, 25,  65, 12, 74, 70, 82, "Alder Lake"),
    (r"\b12700t\b",   "Core i7-12700T",  12, 20, 25,  35, 68, 67, 61, 78, "Alder Lake"),
    (r"\b12700\b",    "Core i7-12700",   12, 20, 25,  65, 68, 74, 70, 82, "Alder Lake"),
    (r"\b12600kf\b",  "Core i5-12600KF", 10, 16, 20, 125, 12, 74, 65, 83, "Alder Lake"),
    (r"\b12600k\b",   "Core i5-12600K",  10, 16, 20, 125, 68, 74, 65, 83, "Alder Lake"),
    (r"\b12600\b",    "Core i5-12600",    6, 12, 18,  65, 68, 69, 55, 81, "Alder Lake"),
    (r"\b12500t\b",   "Core i5-12500T",   6, 12, 18,  35, 68, 61, 46, 74, "Alder Lake"),
    (r"\b12500\b",    "Core i5-12500",    6, 12, 18,  65, 68, 68, 54, 79, "Alder Lake"),
    (r"\b12490f\b",   "Core i5-12490F",   6, 12, 20,  65, 12, 69, 55, 79, "Alder Lake"),
    (r"\b12400f\b",   "Core i5-12400F",   6, 12, 18,  65, 12, 67, 53, 77, "Alder Lake"),
    (r"\b12400t\b",   "Core i5-12400T",   6, 12, 18,  35, 62, 60, 45, 72, "Alder Lake"),
    (r"\b12400\b",    "Core i5-12400",    6, 12, 18,  65, 62, 67, 53, 77, "Alder Lake"),
    (r"\b12100f\b",   "Core i3-12100F",   4,  8, 12,  58, 12, 57, 40, 75, "Alder Lake"),
    (r"\b12100\b",    "Core i3-12100",    4,  8, 12,  60, 62, 57, 40, 75, "Alder Lake"),
    (r"\bg7400\b",    "Pentium Gold G7400", 2, 4, 6,  46, 56, 32, 22, 68, "Alder Lake"),
    (r"\bg6900\b",    "Celeron G6900",    2,  2,  4,  46, 54, 24, 15, 60, "Alder Lake"),
    # --- AMD AM4 Zen 3 (5000 series + X3D) ---
    (r"\b5800x3d\b",  "Ryzen 7 5800X3D",   8, 16,  96, 105, 12, 81, 61, 72, "Zen 3 3D"),
    (r"\b5700x3d\b",  "Ryzen 7 5700X3D",   8, 16,  96, 105, 12, 79, 59, 69, "Zen 3 3D"),
    (r"\b5500x3d\b",  "Ryzen 5 5500X3D",   6, 12,  96, 105, 12, 76, 51, 68, "Zen 3 3D"),
    (r"\b5950x\b",    "Ryzen 9 5950X",    16, 32,  64, 105, 12, 71, 81, 75, "Zen 3"),
    (r"\b5900xt\b",   "Ryzen 9 5900XT",   16, 32,  64, 105, 12, 71, 80, 74, "Zen 3"),
    (r"\b5900x\b",    "Ryzen 9 5900X",    12, 24,  64, 105, 12, 71, 74, 75, "Zen 3"),
    (r"\b5800xt\b",   "Ryzen 7 5800XT",    8, 16,  32, 105, 12, 70, 64, 76, "Zen 3"),
    (r"\b5800x\b",    "Ryzen 7 5800X",     8, 16,  32, 105, 12, 70, 63, 75, "Zen 3"),
    (r"\b5700x\b",    "Ryzen 7 5700X",     8, 16,  32,  65, 12, 69, 61, 74, "Zen 3"),
    (r"\b5700g\b|\b5750g\b|\b5755ge?\b", "Ryzen 7 5700G/PRO", 8, 16, 16, 65, 78, 63, 59, 71, "Zen 3 APU"),
    (r"\b5700\b",     "Ryzen 7 5700",      8, 16,  16,  65, 12, 62, 58, 70, "Zen 3 (16MB)"),
    (r"\b5600xt\b",   "Ryzen 5 5600XT",    6, 12,  32,  65, 12, 68, 53, 75, "Zen 3"),
    (r"\b5600x\b",    "Ryzen 5 5600X",     6, 12,  32,  65, 12, 68, 53, 74, "Zen 3"),
    (r"\b5600t\b",    "Ryzen 5 5600T",     6, 12,  32,  65, 12, 67, 52, 73, "Zen 3"),
    (r"\b5600g[te]?\b|\b5650ge?\b|\b5655g\b", "Ryzen 5 5600G/GT", 6, 12, 16, 65, 74, 60, 50, 70, "Zen 3 APU"),
    (r"\b5600\b",     "Ryzen 5 5600",      6, 12,  32,  65, 12, 67, 52, 72, "Zen 3"),
    (r"\b5500gt\b",   "Ryzen 5 5500GT",    6, 12,  16,  65, 74, 59, 49, 69, "Zen 3 APU"),
    (r"\b5500\b",     "Ryzen 5 5500",      6, 12,  16,  65, 12, 59, 49, 69, "Zen 3 (16MB)"),
    # --- AMD AM4 Zen 2 / Zen+ / Zen (1000-4000) ---
    (r"\b3950x\b",    "Ryzen 9 3950X",    16, 32,  64, 105, 12, 60, 74, 63, "Zen 2"),
    (r"\b3900x\b",    "Ryzen 9 3900X",    12, 24,  64, 105, 12, 59, 67, 62, "Zen 2"),
    (r"\b3800xt?\b|\b3700x?\b", "Ryzen 7 3700X/3800X", 8, 16, 32, 95, 12, 57, 55, 62, "Zen 2"),
    (r"\b4750g\b|\b4650g\b|\b4600g\b", "Ryzen 4000G APU", 8, 16, 8, 65, 70, 54, 53, 62, "Zen 2 APU"),
    (r"\b3600x?\b",   "Ryzen 5 3600",      6, 12,  32,  65, 12, 55, 46, 60, "Zen 2"),
    (r"\b3500x?\b",   "Ryzen 5 3500X",     6,  6,  32,  65, 12, 50, 36, 58, "Zen 2"),
    (r"\b4500\b",     "Ryzen 5 4500",      6, 12,   8,  65, 12, 49, 42, 57, "Zen 2 (8MB)"),
    (r"\b4100\b",     "Ryzen 3 4100",      4,  8,   4,  65, 12, 42, 32, 55, "Zen 2"),
    (r"\b3400ge?\b",  "Ryzen 5 3400G",     4,  8,   4,  65, 68, 43, 32, 52, "Zen+ APU"),
    (r"\b3200g\b",    "Ryzen 3 3200G",     4,  4,   4,  65, 62, 36, 25, 49, "Zen+ APU"),
    (r"\b2700x?\b",   "Ryzen 7 2700X",     8, 16,  16, 105, 12, 47, 50, 52, "Zen+"),
    (r"\b2600x?\b",   "Ryzen 5 2600",      6, 12,  16,  65, 12, 45, 40, 50, "Zen+"),
    (r"\b2400ge?\b",  "Ryzen 5 2400G",     4,  8,   4,  65, 64, 40, 30, 48, "Zen APU"),
    (r"\b2300x\b",    "Ryzen 3 2300X",     4,  4,   8,  65, 12, 35, 24, 48, "Zen+"),
    (r"\b2200g\b",    "Ryzen 3 2200G",     4,  4,   4,  65, 58, 34, 23, 46, "Zen APU"),
    (r"ryzen.*?\b1600x?\b", "Ryzen 5 1600",    6, 12,  16,  65, 12, 41, 36, 46, "Zen"),
    (r"ryzen.*?\b1400\b",   "Ryzen 5 1400",    4,  8,   8,  65, 12, 35, 27, 45, "Zen"),
    (r"ryzen.*?\b1200\b",   "Ryzen 3 1200",    4,  4,   8,  65, 12, 32, 22, 44, "Zen"),
    (r"\b3000g\b|\b200ge\b|\b300ge\b", "Athlon 200GE/3000G", 2, 4, 4, 35, 50, 24, 15, 42, "Zen APU"),
    (r"\ba8[\-\s]*9600\b", "AMD A8-9600", 4, 4, 2, 65, 42, 18, 12, 28, "Excavator Legacy"),
    (r"\ba6[\-\s]*9500\b", "AMD A6-9500", 2, 2, 1, 65, 36, 12,  7, 24, "Excavator Legacy"),
    # --- Intel LGA1200 (10th / 11th Gen) ---
    (r"\b11900k[f]?\b", "Core i9-11900K",  8, 16, 16, 125, 62, 65, 57, 73, "Rocket Lake"),
    (r"\b11900[ft]?\b", "Core i9-11900",   8, 16, 16,  65, 62, 63, 55, 71, "Rocket Lake"),
    (r"\b11700k[f]?\b|\b11700[ft]?\b", "Core i7-11700", 8, 16, 16, 95, 62, 63, 55, 71, "Rocket Lake"),
    (r"\b11600k[f]?\b", "Core i5-11600K",  6, 12, 12, 125, 62, 61, 47, 70, "Rocket Lake"),
    (r"\b11400[ft]?\b|\b11500t?\b", "Core i5-11400/11500", 6, 12, 12, 65, 62, 59, 45, 68, "Rocket Lake"),
    (r"\b10900k[f]?\b|\b10850k\b|\b10900[ft]?\b", "Core i9-10900", 10, 20, 20, 125, 52, 63, 60, 65, "Comet Lake"),
    (r"\b10700k[f]?\b|\b10700[ft]?\b", "Core i7-10700", 8, 16, 16, 95, 52, 60, 53, 63, "Comet Lake"),
    (r"\b10600k[f]?\b", "Core i5-10600K",  6, 12, 12, 125, 52, 57, 44, 62, "Comet Lake"),
    (r"\b10400[ft]?\b|\b10500t?\b", "Core i5-10400/10500", 6, 12, 12, 65, 52, 55, 42, 60, "Comet Lake"),
    (r"\b1010[05][ft]?\b", "Core i3-10100/10105", 4, 8, 6, 65, 52, 46, 30, 57, "Comet Lake"),
    # --- Intel Legacy (LGA1151 / 1150 / 1155) ---
    (r"\b9900k[fs]?\b", "Core i9-9900K",   8, 16, 16,  95, 50, 58, 50, 62, "Coffee Lake-R"),
    (r"\b9700k?[ft]?\b", "Core i7-9700",   8,  8, 12,  95, 50, 53, 42, 60, "Coffee Lake-R"),
    (r"\b9600k[f]?\b|\b9500t?\b|\b9400[ft]?\b", "Core i5-9400/9600", 6, 6, 9, 65, 50, 48, 34, 57, "Coffee Lake-R"),
    (r"\b8700[kt]?\b",   "Core i7-8700",   6, 12, 12,  95, 50, 52, 42, 58, "Coffee Lake"),
    (r"\b8400t?\b|\b8500t?\b|\b8600[kt]?\b", "Core i5-8400/8600", 6, 6, 9, 65, 50, 46, 33, 55, "Coffee Lake"),
    (r"\b9100[ft]?\b|\b8100t?\b", "Core i3-8100/9100", 4, 4, 6, 65, 48, 36, 22, 52, "Coffee Lake"),
    (r"(?:intel|core).*?\b(?:7700k?|6700k?)\b", "Core i7-6700/7700", 4, 8, 8, 91, 46, 42, 28, 52, "Skylake/Kaby"),
    (r"(?:intel|core).*?\b(?:7600k?|7500t?|7400t?|6600k?|6500t?|6400t?)\b", "Core i5-6xxx/7xxx", 4, 4, 6, 65, 46, 36, 23, 48, "Skylake/Kaby"),
    (r"(?:intel|core).*?\b(?:7100t?|6100t?)\b", "Core i3-6100/7100", 2, 4, 3, 51, 45, 28, 17, 46, "Skylake/Kaby"),
    (r"(?:intel|core).*?\b(?:4590s?|4440|4460|4570)\b", "Core i5-4xxx", 4, 4, 6, 65, 42, 30, 20, 42, "Haswell"),
    (r"(?:intel|core).*?\b(?:3470s?|3340|3570)\b", "Core i5-3xxx", 4, 4, 6, 77, 40, 26, 18, 38, "Ivy Bridge"),
    (r"(?:intel|core).*?\b(?:3240|3220)\b", "Core i3-32xx", 2, 4, 3, 55, 38, 22, 14, 35, "Ivy Bridge"),
    # --- Server / HEDT ---
    (r"\b7980x\b",    "Threadripper 7980X", 64, 128, 256, 350, 12, 74, 100, 86, "Zen 4 HEDT"),
    (r"\b5975wx\b",   "Threadripper PRO 5975WX", 32, 64, 128, 280, 12, 66, 95, 72, "Zen 3 HEDT"),
    (r"\b10980xe\b",  "Core i9-10980XE",   18, 36, 25, 165, 12, 54, 70, 58, "Cascade Lake-X"),
    (r"\b7453\b",     "EPYC 7453",         28, 56, 64, 225, 12, 46, 86, 56, "Zen 3 Server"),
    (r"\b7443\b",     "EPYC 7443",         24, 48, 128, 200, 12, 48, 84, 58, "Zen 3 Server"),
    (r"\b7413\b",     "EPYC 7413",         24, 48, 128, 180, 12, 47, 82, 56, "Zen 3 Server"),
    (r"\b6530\b",     "Xeon Gold 6530",    32, 64, 160, 270, 12, 52, 92, 68, "Emerald Rapids"),
    (r"\b6526y\b",    "Xeon Gold 6526Y",   16, 32, 37, 195, 12, 54, 78, 70, "Emerald Rapids"),
    (r"\be5[\-\s]*2680\s*v4\b", "Xeon E5-2680 v4", 14, 28, 35, 120, 12, 38, 48, 38, "Broadwell-EP"),
]


def _normalize_socket(sock_raw: str, title: str) -> str:
    s = (sock_raw or "").strip().upper().replace("FCLGA", "LGA").replace(" ", "")
    t = title.lower()
    if s == "AM5" or re.search(r"\bam5\b", t) or (re.search(r"\b(7400f|7500f|7500x3d|7600x?3?d?|7700x?|7800x3d|7900x?3?d?|7950x?3?d?|8400f|8500g|8600g|8700[fg]|9500f|9600x?|9700x|9800x3d|9850x3d|9900x3?d?|9950x3?d?2?)\b", t) and "ryzen" in t):
        return "AM5"
    if s == "LGA1851" or s == "1851" or "core ultra" in t:
        return "LGA1851"
    if s == "LGA1700" or s == "1700" or re.search(r"\b1[234][145679][09]0", t):
        return "LGA1700"
    if s == "AM4" or re.search(r"\bam4\b", t) or (re.search(r"\b[12345][12456789][05]0|\b[45][67][05]5g?e?\b", t) and ("ryzen" in t or "athlon" in t)):
        return "AM4"
    if s == "LGA1200" or s == "1200" or (re.search(r"\b1[01][145679]0[05][kft]?\b", t) and re.search(r"\b(i[3579]|core|1200)\b", t)):
        return "LGA1200"
    if "1151V2" in s or "1151-V2" in s:
        return "LGA1151 v2"
    if s == "LGA1151":
        return "LGA1151"
    if s in ("LGA1150", "LGA1155", "LGA1156"):
        return s
    if "2011" in s:
        return "LGA2011-3" if ("3" in s or "v3" in t or "v4" in t) else "LGA2011"
    if s in ("LGA3647", "LGA4189", "LGA4677", "LGA2066", "SP3", "SWRX8", "STR5"):
        return sock_raw.strip().replace("FCLGA", "LGA").replace(" ", "")
    return sock_raw.strip() or "Прочий"


def _match_cpu_bench(title: str, cores_raw: int | None, threads_raw: int | None, l3_mb_raw: float | None, tdp_raw: float | None, igpu_raw: bool | None, sock: str, is_server: bool):
    # Normalize Cyrillic Сore -> Core
    clean_t = title.replace("Сore", "Core").replace("соre", "core")
    t_low = clean_t.lower()
    for pat, label, c, thr, l3, tdp, igpu_t, g_sc, mt_sc, st_sc, arch in CPU_BENCH_DB:
        if re.search(pat, t_low):
            # Adjust igpu if F-suffix in title for combined regexes (e.g. 10400f?, 11400f?, 12900f?)
            has_f = bool(re.search(r"\d{3,5}[k]?f\b", t_low))
            eff_igpu = 12 if has_f else igpu_t
            return {
                "matched": True, "label": label, "cores": c, "threads": thr,
                "l3_mb": l3, "tdp": tdp, "igpu_tier": eff_igpu,
                "has_igpu": eff_igpu >= 40, "game": g_sc, "mt": mt_sc, "st": st_sc, "arch": arch,
            }

    # Fallback heuristic for older/unlisted CPUs (Xeons, 3rd-7th gen i3/i5, Celeron/Pentium)
    cores = cores_raw or 4
    threads = threads_raw or cores
    tdp = int(tdp_raw) if tdp_raw else (95 if is_server else 65)
    l3 = int(round(l3_mb_raw)) if l3_mb_raw else max(4, cores * 2)
    has_f = bool(re.search(r"\d{3,5}[k]?f\b", t_low))
    has_igpu = (not has_f) and (not is_server) and (bool(igpu_raw) if igpu_raw is not None else ("intel" in t_low))

    if is_server:
        # Modern Xeon (LGA4677/4189/3647) vs ancient LGA2011
        gen_bonus = 24 if sock in ("LGA4677", "SP3", "sTR5") else (16 if sock == "LGA4189" else (8 if sock == "LGA3647" else 0))
        st_sc = min(72, 36 + gen_bonus)
        mt_sc = min(94, int(28 + math.log2(max(2, cores)) * 11 + gen_bonus * 0.7))
        g_sc = min(58, 30 + gen_bonus)
        arch = "HEDT / Core-X" if ("core" in t_low or sock == "LGA2066") else ("Server / Xeon" if "xeon" in t_low else "Server / EPYC")
    elif "celeron" in t_low or "pentium" in t_low or "athlon" in t_low or re.search(r"\ba[68]-", t_low):
        st_sc, mt_sc, g_sc, arch = 36, 18, 22, "Entry / Legacy"
    else:
        # Older desktop Intel 3rd-9th gen or unknown
        st_sc = 50 if sock in ("LGA1151", "LGA1151 v2", "LGA1200") else 38
        mt_sc = min(56, int(14 + cores * 4.5 + (threads - cores) * 1.2))
        g_sc = min(54, int(st_sc * 0.65 + min(cores, 8) * 2.2))
        arch = "Legacy Desktop"

    return {
        "matched": False, "label": clean_t[:26], "cores": cores, "threads": threads,
        "l3_mb": l3, "tdp": tdp, "igpu_tier": (46 if has_igpu else 12),
        "has_igpu": has_igpu, "game": g_sc, "mt": mt_sc, "st": st_sc, "arch": arch,
    }


def analyze_cpus():
    kaspi_raw = load_raw("cpus")
    dns_raw = load_extra_store_raws("cpus")
    raw = kaspi_raw + dns_raw
    dns_loaded = len(dns_raw)
    audit_c = Counter()
    audit_ex: dict[str, list] = {}
    records = []

    def rec_aud(flag, title, price, detail):
        audit_c[flag] += 1
        audit_ex.setdefault(flag, [])
        if len(audit_ex[flag]) < 10:
            audit_ex[flag].append({"name": title, "price": int(price), "detail": detail})

    for r in raw:
        price = int(r.get("price") or 0)
        if price <= 0:
            continue
        store = str(r.get("store") or "Kaspi.kz")
        title_orig = str(r.get("title") or "")
        title = title_orig.replace("Сore", "Core").replace("соre", "core")
        t_low = title.lower()
        brand_raw = str(r.get("brand") or "").strip()
        b_low = brand_raw.lower()
        if b_low == "ryzen" or "ryzen" in t_low or "athlon" in t_low or "epyc" in t_low or "threadripper" in t_low or re.search(r"\bamd\b", t_low):
            brand = "AMD"
        elif b_low == "dell" and "xeon" in t_low or "intel" in t_low or "xeon" in t_low or "core " in t_low or "pentium" in t_low or "celeron" in t_low:
            brand = "Intel"
        else:
            brand = brand_raw or "Без бренда"
        b_low = brand.lower()
        flags = []

        sock_raw = gspec(r, "cpus*socket", "Socket", "Сокет", "Поддерживаемые сокеты", "Поддерживаемые разъемы")
        dlv_raw = gspec(r, "cpus*delivery type", "Тип поставки", "Тип упаковки", "Упаковка")
        cores_raw = parse_num(gspec(r, "cpus*number of cores", "Общее количество ядер", "Количество ядер"))
        threads_raw = parse_num(gspec(r, "cpus*number of threads", "Максимальное число потоков", "Количество потоков"))
        base_ghz_raw = gspec(r, "cpus*cpu frequency", "Базовая тактовая частота, ГГц", "Тактовая частота, ГГц", "Базовая частота процессора", "Базовая частота", "Тактовая частота")
        base_mhz = parse_num(base_ghz_raw)
        if base_mhz and ("ггц" in base_ghz_raw.lower() or "ghz" in base_ghz_raw.lower() or base_mhz < 15):
            base_mhz *= 1000.0
        boost_ghz_raw = gspec(r, "cpus*maximum processor frequency", "Максимальная тактовая частота с технологией Turbo Boost, ГГц", "Максимальная тактовая частота, ГГц", "Максимальная частота в турбо режиме", "Максимальная частота")
        boost_mhz = parse_num(boost_ghz_raw)
        if boost_mhz and ("ггц" in boost_ghz_raw.lower() or "ghz" in boost_ghz_raw.lower() or boost_mhz < 15):
            boost_mhz *= 1000.0
        tdp_raw_val = parse_num(gspec(r, "cpus*power dissipation", "Тепловыделение (TDP)", "Тепловыделение, Вт", "Максимальная расчетная мощность (TDP), Вт", "Базовая расчетная мощность (TDP), Вт", "Рассеиваемая мощность", "Расчетная мощность"))
        # Ignore PSU wattage typos like Sulpak's "Расчетная мощность: 750 Вт" on Ryzen 7 9800X3D
        tdp_raw = tdp_raw_val if (tdp_raw_val and 10 <= tdp_raw_val <= 400) else None
        igpu_str = gspec(r, "cpus*integrated graphics core", "Интегрированное графическое ядро").lower()
        igpu_model_str = gspec(r, "Модель графического процессора", "Интегрированная графическая система", "Интегрированная графика", "Графика").lower()
        if igpu_str in ("true", "есть", "да"):
            igpu_raw = True
        elif igpu_str in ("false", "нет"):
            igpu_raw = False
        elif igpu_model_str and not any(x in igpu_model_str for x in ("нет", "отсутств", "false")):
            igpu_raw = True
        elif igpu_model_str:
            igpu_raw = False
        else:
            igpu_raw = None
        l3_str = gspec(r, "cpus*l3 cache capacity", "Объем кэша L3", "Объем кэша")
        l3_num = parse_num(l3_str)
        l3_mb_raw = (l3_num / 1024.0) if (l3_num and ("кб" in l3_str.lower() or "kb" in l3_str.lower() or l3_num > 512)) else l3_num
        mem_raw = gspec(r, "cpus*memory #combined", "Тип поддерживаемой памяти", "Поддерживаемый тип оперативной памяти", "Тип памяти", "Память")
        proc_raw = gspec(r, "cpus*process technology", "Техпроцесс, Нм", "Техпроцесс")
        year_raw = gspec(r, "cpus*cpu model", "Год релиза", "Дата выпуска")
        core_type_raw = gspec(r, "cpus*core type", "Ядро", "Микроархитектура", "Тип ядра")

        sock = _normalize_socket(sock_raw, title)
        if sock_raw and sock != sock_raw.strip():
            flags.append("socket_normalized")
            audit_c["socket_normalized"] += 1

        # Delivery type (BOX / WOF / OEM)
        dlv_up = dlv_raw.strip().upper()
        if dlv_up in ("BOX", "WOF", "OEM"):
            dlv = dlv_up
        elif "wof" in t_low:
            dlv = "WOF"
        elif "box" in t_low:
            dlv = "BOX"
        else:
            dlv = "OEM"

        is_server = any(k in t_low for k in ("xeon", "epyc", "threadripper", "10980xe", "thinksystem")) or sock in (
            "LGA3647", "LGA4189", "LGA4677", "LGA2066", "LGA2011", "LGA2011-3", "SP3", "sWRX8", "sTR5"
        )
        if is_server:
            audit_c["server_separated"] += 1

        # Catch non-existent / broken cards on Kaspi (e.g. "7700X3D", "Ryzen 5 Ryzen BOX", "RYZEN Ryzen 5 Amd OEM")
        is_unverified_card = bool(
            re.search(r"\b7700x3d\b", t_low)
            or re.fullmatch(r"(?:amd\s+)?(?:ryzen\s+\d?\s*)+(?:amd\s+)?(?:box|oem|wof)", t_low.strip())
            or (brand == "AMD" and "ryzen" in t_low and not re.search(r"\d{4}", t_low))
        )
        if is_unverified_card:
            flags.append("unverified_cpu_model")
            rec_aud("unverified_cpu_model", title, price, "Некорректная/несуществующая модель в названии карточки Kaspi")

        bm = _match_cpu_bench(
            title,
            int(cores_raw) if cores_raw else None,
            int(threads_raw) if threads_raw else None,
            l3_mb_raw,
            tdp_raw,
            igpu_raw,
            sock,
            is_server,
        )

        # Audit spec corrections vs Kaspi
        if bm["matched"]:
            if igpu_raw is not None and igpu_raw != bm["has_igpu"]:
                flags.append("igpu_fixed")
                rec_aud("igpu_fixed", title, price, f"Встройка на Kaspi: {'да' if igpu_raw else 'нет'} → реально: {'есть' if bm['has_igpu'] else 'нет'}")
            if cores_raw and int(cores_raw) != bm["cores"]:
                flags.append("spec_corrected")
                rec_aud("spec_corrected", title, price, f"Ядер на Kaspi: {int(cores_raw)} → реально {bm['cores']}/{bm['threads']}")
            elif l3_mb_raw and abs(l3_mb_raw - bm["l3_mb"]) > max(8, bm["l3_mb"] * 0.35):
                flags.append("spec_corrected")
                rec_aud("spec_corrected", title, price, f"L3 кэш на Kaspi: {l3_str} → реально {bm['l3_mb']} МБ")

        # Informative domain warnings (not penalties, helpful buyer notes; match canonical label too for SKU titles!)
        match_str = f"{t_low} {bm['label'].lower()}"
        if re.search(r"\b1[34][679]00k[fs]?\b", match_str):
            flags.append("intel_microcode_note")
        if re.search(r"\b(5700|5500|8400f|8700f)\b", match_str) and not re.search(r"5700x|5700g|5500x3d|5500gt", match_str):
            flags.append("cut_cache_note")

        is_x3d = "x3d" in t_low and not is_unverified_card
        cores = bm["cores"]
        threads = bm["threads"]
        l3_mb = bm["l3_mb"]
        tdp = bm["tdp"]
        has_igpu = bm["has_igpu"]

        # 8 orthogonal sub-scores (0..100)
        score_game = float(bm["game"])
        score_mt = float(bm["mt"])
        score_st = float(bm["st"])

        # 4. Platform & Upgrade path
        plat_map = {
            "AM5": 100.0, "sTR5": 92.0, "LGA1851": 84.0, "LGA4677": 82.0,
            "LGA1700": 78.0, "AM4": 54.0, "sWRX8": 58.0, "SP3": 56.0, "LGA4189": 55.0,
            "LGA1200": 32.0, "LGA3647": 36.0, "LGA1151 v2": 24.0, "LGA2066": 26.0,
            "LGA1151": 16.0, "LGA2011-3": 18.0, "LGA2011": 14.0, "LGA1150": 12.0, "LGA1155": 10.0,
        }
        score_plat = plat_map.get(sock, 20.0)

        # 5. Power Efficiency (performance per watt & thermal sanity; realistic PL2/load power!)
        avg_perf = 0.52 * score_game + 0.48 * score_mt
        real_w = tdp
        if re.search(r"\b1[34]900k[fs]?\b", match_str):
            real_w = 253
        elif re.search(r"\b1[34]700k[f]?\b", match_str):
            real_w = 230
        elif re.search(r"\b285k\b", match_str):
            real_w = 210
        elif re.search(r"\b1[34]900f?\b", match_str):
            real_w = 200
        elif re.search(r"\b(7950x|9950x|9950x3d|7900x)\b", match_str):
            real_w = 195
        elif re.search(r"\b(?:1[34]7[09]0f?|265k[f]?|270k)\b", match_str):
            real_w = 180
        elif re.search(r"\b1[34]600k[f]?\b", match_str):
            real_w = 175
        elif re.search(r"\b285\b", match_str):
            real_w = 165
        elif re.search(r"\b265f?\b", match_str):
            real_w = 145
        elif re.search(r"\b(7800x3d|9800x3d|9850x3d)\b", match_str):
            real_w = 88  # Famous X3D low real power draw!
        eff_ratio = avg_perf / max(35.0, float(real_w))
        # Calibrate: 9800X3D -> ~74, 7800X3D -> ~71, 7500F -> ~78, 14900K -> ~39, 14600KF -> ~45
        score_eff = round(float(np.clip(20.0 + eff_ratio * 55.0, 20.0, 100.0)), 1)

        # 6. L3 Cache / 3D V-Cache
        if l3_mb >= 128:
            score_cache = 100.0
        elif l3_mb >= 96:
            score_cache = 96.0
        elif l3_mb >= 64:
            score_cache = 86.0
        elif l3_mb >= 32:
            score_cache = 74.0
        elif l3_mb >= 24:
            score_cache = 66.0
        elif l3_mb >= 16:
            score_cache = 52.0
        elif l3_mb >= 12:
            score_cache = 42.0
        else:
            score_cache = 28.0

        # 7. Integrated Graphics (iGPU)
        score_igpu = float(bm["igpu_tier"])

        # 8. Cooling ease & Delivery (BOX warranty/cooler vs hot chip OEM)
        # Mild thermal ladder: the watt draw is already priced into s[4] (efficiency), so s[7] must not double-count TDP
        cool_base = 82.0 if real_w <= 65 else (78.0 if real_w <= 105 else (74.0 if real_w <= 150 else (68.0 if real_w <= 200 else 62.0)))
        dlv_bonus = 14.0 if dlv == "BOX" else (8.0 if dlv == "WOF" else 0.0)
        score_cool = min(100.0, cool_base + dlv_bonus)

        # Segment & Group
        if is_server:
            seg, grp = "Серверные / HEDT (Xeon / EPYC / TR)", "Серверный / HEDT"
        elif sock == "AM5":
            seg = "AM5 (DDR5 · Актуальная)"
            grp = "AM5 3D V-Cache" if is_x3d else "AM5 (DDR5)"
        elif sock == "LGA1851":
            seg, grp = "LGA1851 (Core Ultra)", "LGA1851 Ultra"
        elif sock == "LGA1700":
            seg, grp = "LGA1700 (Intel 12–14 Gen)", "LGA1700"
        elif sock == "AM4":
            seg = "AM4 (Бюджет / Апгрейд)"
            grp = "AM4 3D V-Cache" if is_x3d else "AM4"
        else:
            seg, grp = "Архивные (LGA1200 / 115x)", "Архивный сокет"

        if not bm["matched"] and not is_unverified_card:
            flags.append("cpu_estimated")
        if not base_mhz and not boost_mhz:
            flags.append("missing_freq")
        if not proc_raw:
            flags.append("missing_process")
        if not year_raw:
            flags.append("missing_year")

        is_main = not is_server
        rat = float(r.get("rating") or 0.0)
        rc_raw = r.get("reviews_count")
        rev = int(rc_raw if rc_raw is not None else (r.get("reviews") or 0))
        tr = compute_trust(brand, rat, rev, flags, CPU_BRANDS)
        is_susp = is_unverified_card or (not r.get("_ok")) or (rat > 0 and rat < 3.8)

        hl_parts = []
        if is_x3d:
            hl_parts.append(f"3D V-Cache {l3_mb} МБ")
        if has_igpu:
            hl_parts.append("APU 780M/760M" if score_igpu >= 90 else "iGPU")
        if dlv in ("BOX", "WOF"):
            hl_parts.append(dlv)

        freq_str = ""
        if base_mhz and boost_mhz:
            freq_str = f"{base_mhz/1000:.1f}–{boost_mhz/1000:.1f} ГГц"
        elif boost_mhz:
            freq_str = f"до {boost_mhz/1000:.1f} ГГц"
        elif base_mhz:
            freq_str = f"{base_mhz/1000:.1f} ГГц"
        else:
            freq_str = "—"

        igpu_lbl = "Radeon 780M/760M" if score_igpu >= 90 else (
            "Radeon Vega / Xe-LPG" if score_igpu >= 74 else (
                "Intel UHD" if (brand == "Intel" and has_igpu) else (
                    "Radeon RDNA2" if has_igpu else "Нет (дискр. GPU)"
                )
            )
        )

        sp = [
            ["Модель / Архитектура", f"{bm['label']} · {bm['arch']}"],
            ["Сокет и память", f"{sock}" + (f" · {mem_raw}" if mem_raw else "")],
            ["Ядра / Потоки / L3", f"{cores} ядер / {threads} потоков · L3 {l3_mb} МБ"],
            ["Частота / TDP", f"{freq_str} · TDP {tdp} Вт" + (f" (пик до {real_w} Вт)" if real_w > tdp + 30 else "")],
            ["Встроенная графика", igpu_lbl],
            ["Тип поставки", "BOX (коробка/кулер)" if dlv == "BOX" else ("WOF (коробка без кулера)" if dlv == "WOF" else "OEM / Tray (без кулера)")],
        ]
        if proc_raw or year_raw:
            sp.append(["Техпроцесс / Год", f"{proc_raw or '—'} · {year_raw or '—'}"])
        if r.get("installment_price"):
            sp.append(["Цена в рассрочку (DNS)", f"{int(r['installment_price']):,} ₸".replace(",", " ")])
        elif r.get("installment_note"):
            sp.append(["Условия оплаты (DNS)", str(r["installment_note"])])
        if r.get("old_price"):
            sp.append(["Цена до скидки", f"{int(r['old_price']):,} ₸".replace(",", " ")])
        if r.get("avail"):
            sp.append(["Наличие (DNS)", str(r["avail"])])

        # Dedup key includes store so Kaspi.kz and DNS-Shop.kz remain comparable side-by-side!
        if bm["matched"]:
            mkey = f"{store}|{b_low}|{bm['label'].lower()}|{dlv}"
        else:
            base_mk = make_mkey(brand, title, f"{sock}|{dlv}")
            mkey = f"{store}|{base_mk}" if base_mk else None

        rec = {
            "id": str(r["id"]), "n": title, "b": brand, "u": r["url"], "p": price,
            "st": store,
            "main": is_main, "seg": seg, "grp": grp, "tr": tr, "susp": is_susp,
            "dup": False, "twp": None, "fl": flags, "rat": round(rat, 1), "rev": rev,
            "cv": int(r.get("color_variants") or 1), "hl": " · ".join(hl_parts),
            "f1": sock, "f2": brand, "f3": dlv,
            "b1": is_x3d, "b2": has_igpu,
            "m1": int(round(score_game)), "m2": int(round(score_mt)),
            "c1": f"{sock} · {bm['arch']}",
            "c2": f"{cores}C/{threads}T · {l3_mb} МБ",
            "c3": f"{freq_str} · {tdp} Вт",
            "c4": f"{dlv} · " + ("iGPU" if has_igpu else "без видео"),
            "sp": sp,
            "s": [round(score_game, 1), round(score_mt, 1), round(score_st, 1), round(score_plat, 1),
                  round(score_eff, 1), round(score_cache, 1), round(score_igpu, 1), round(score_cool, 1)],
            "_mkey": mkey,
        }
        old_p = r.get("old_price")
        if isinstance(old_p, (int, float)) and not isinstance(old_p, bool) and int(old_p) > price:
            rec["op"] = int(old_p)
        records.append(rec)

    cfg = {
        "slug": "cpus", "title": format_multi_store_title("Процессоры ", raw), "icon": "cpus",
        "all_main_label": "Все десктопные CPU",
        "search_placeholder": "Поиск: 7500F, 7800X3D, 9800X3D, 9950X, 14600K, Ultra 7 265K, AM5, BOX, DNS...",
        "score_labels": [
            "Игры (FPS / X3D)", "Многопоток (Рендер/Код)", "Однопоток (IPC/Отклик)",
            "Платформа (Сокет/DDR5)", "Эффективность (FPS/Вт)", "Кэш L3 / 3D V-Cache",
            "Встройка (iGPU)", "Охлаждение / Поставка"
        ],
        "presets": [
            {"id": "balanced", "label": "Универсальный",      "w": [28, 22, 16, 12, 10, 6, 3, 3]},
            {"id": "gaming",   "label": "Игры (FPS / X3D)",   "w": [44,  8, 16, 10, 10, 10, 0, 2]},
            {"id": "work",     "label": "Рендер / Код",       "w": [ 6, 44, 18, 12, 10, 4, 4, 2]},
            {"id": "value",    "label": "Апгрейд / Оптимум",  "w": [30, 22, 16, 10, 12, 4, 2, 4]},
            {"id": "igpu",     "label": "Мини-ПК / Без видео","w": [10, 14, 16, 10, 14, 2, 26, 8],
             "constraints": {"b2": True}, "constraint_note": "Только процессоры со встроенной графикой (iGPU)"},
        ],
        "segments": [
            {"id": "AM5 (DDR5 · Актуальная)",             "label": "AM5 (DDR5)"},
            {"id": "LGA1851 (Core Ultra)",                "label": "LGA1851 (Ultra)"},
            {"id": "LGA1700 (Intel 12–14 Gen)",           "label": "LGA1700 (12–14 Gen)"},
            {"id": "AM4 (Бюджет / Апгрейд)",              "label": "AM4"},
            {"id": "Архивные (LGA1200 / 115x)",           "label": "Архивные"},
            {"id": "Серверные / HEDT (Xeon / EPYC / TR)", "label": "Серверные / HEDT"},
        ],
        "budget_chips": [
            {"val": 60000, "label": "до 60k"}, {"val": 100000, "label": "до 100k"},
            {"val": 160000, "label": "до 160k"}, {"val": 250000, "label": "до 250k"}, {"val": 400000, "label": "до 400k"},
        ],
        "y_axes": [
            {"id": "idx", "label": "Индекс процессора (0–100)"},
            {"id": "m1",  "label": "Игры (FPS рейтинг 0–100)"},
            {"id": "m2",  "label": "Многопоток (Рендер 0–100)"},
            {"id": "tr",  "label": "Индекс доверия"},
        ],
        "f1_label": "Сокет", "f2_label": "Бренд",
        "f3_label": "Поставка",
        "f3_options": [
            ["ALL", "Любая"],
            ["OEM", "OEM / Tray"],
            ["BOX", "BOX (коробка)"],
            ["WOF", "WOF (коробка без кулера)"],
        ],
        "b1_label": "3D V-Cache (X3D)", "b2_label": "Со встройкой (iGPU)",
        "grp_label": "Платформа", "diamond_group": "AM5 3D V-Cache",
        "cols": ["Сокет / Архит.", "Ядра / L3", "Частота / TDP", "Поставка / iGPU"],
        "color_map": {
            "AM5 3D V-Cache": "#f59e0b", "AM5 (DDR5)": "#ef4444", "LGA1851 Ultra": "#7c3aed",
            "LGA1700": "#2563eb", "AM4 3D V-Cache": "#d97706", "AM4": "#10b981",
            "Архивный сокет": "#94a3b8", "Серверный / HEDT": "#ec4899",
        },
        "flag_text": {
            "igpu_fixed": "Исправлено наличие встроенной графики (ошибка карточки)",
            "spec_corrected": "Ядра / L3 кэш уточнены по официальной спецификации",
            "cpu_estimated": "Модель не в базе бенчмарков — производительность оценена по ядрам и поколению",
            "unverified_cpu_model": "Некорректная или несуществующая модель CPU в карточке",
            "intel_microcode_note": "Intel 13/14 Gen K: обязательно обновите BIOS материнской платы (микрокод 0x12B+)",
            "cut_cache_note": "Урезанный L3 кэш (16 МБ) — в играх заметно слабее версий с 32 МБ L3",
            "missing_freq": "В карточке не указана тактовая частота процессора",
            "missing_process": "В карточке не указан техпроцесс (нм)",
            "missing_year": "В карточке не указан год релиза",
        },
        "audit_labels": {
            "igpu_fixed": "Ошибок встройки Kaspi исправлено",
            "spec_corrected": "Ошибок ядер / L3 кэша исправлено",
            "unverified_cpu_model": "Кривых/фейк карточек отсеяно",
            "socket_normalized": "Сокетов нормализовано (FCLGA и др.)",
            "duplicates_flagged": "Дублей карточек помечено",
            "server_separated": "Серверных (Xeon/EPYC/TR) вынесено в сегмент",
        },
    }

    apply_dedup_and_pareto(records, cfg["presets"][0]["w"], audit_c)
    clean_main = sum(1 for r in records if r["main"] and not r["susp"] and not r["dup"])
    x3d_cnt = sum(1 for r in records if r["b1"] and not r["susp"] and not r["dup"])
    store_note = format_store_summary(raw)
    audit = {
        "total_models": len(records), "clean_main_models": clean_main,
        "summary_note": f"{store_note}База реальных бенчмарков · {x3d_cnt} моделей X3D · {audit_c.get('server_separated', 0)} Xeon/EPYC в отдельном сегменте",
        "counts": dict(audit_c), "examples": audit_ex,
    }
    save_category_outputs("cpus", cfg, records, audit)


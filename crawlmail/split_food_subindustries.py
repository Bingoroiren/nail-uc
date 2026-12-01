# -*- coding: utf-8 -*-
"""
SPLIT LITHUANIAN FOOD SUB-INDUSTRIES & CLEAN FOOD MASTER DATASET
=================================================================
Per user request & GEMINI.md:
1. Extract NACE 10.11 (Chế biến thịt / Meat processing) -> LT_MEAT_...
2. Extract NACE 10.12 + 10.13 (Chế biến gia cầm / Poultry & meat products) -> LT_POUL_...
3. Remove 10.11, 10.12+10.13, 10.20 from the original FOOD dataset (LT_FOOD_...).
   (10.20 Fish was already extracted into LT_FISH_...).
4. "ko cần backup" -> No backup files needed.
5. All CSVs exported as UTF-8 with BOM (utf-8-sig).
6. 2COL files maintain:
   - 100% email rows sorted to top.
   - Phone numbers with leading single quote (').
   - Clean sequential No. column (1..N).
   - ONLY_EMAILS_READY files created for instant cold emailing.
7. Syncs all files to csdl_mlt/.
"""

import sys
from pathlib import Path
import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
CSDL_DIR = ROOT_DIR / "csdl_mlt"
CSDL_DIR.mkdir(parents=True, exist_ok=True)


def clean_phone(p):
    if not isinstance(p, str) or not p.strip():
        return ""
    p_str = p.strip()
    return f"'{p_str}" if not p_str.startswith("'") else p_str


def sort_2col_and_renumber(df: pd.DataFrame) -> pd.DataFrame:
    df_out = df.copy()
    has_em = df_out["Email"].fillna("").str.strip() != ""
    with_em = df_out[has_em].copy()
    without_em = df_out[~has_em].copy()
    res = pd.concat([with_em, without_em], ignore_index=True)
    res["No."] = list(range(1, len(res) + 1))
    if "SĐT" in res.columns:
        res["SĐT"] = res["SĐT"].apply(clean_phone)
    return res


def extract_ready_emails(df_2col: pd.DataFrame) -> pd.DataFrame:
    has_em = df_2col["Email"].fillna("").str.strip() != ""
    ready = df_2col[has_em].copy()
    ready["No."] = list(range(1, len(ready) + 1))
    return ready


def save_csv(df: pd.DataFrame, path: Path, sync_csdl: bool = True) -> None:
    df.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"  [SAVED] {path.name:35s} ({len(df):4d} rows)")
    if sync_csdl:
        csdl_path = CSDL_DIR / path.name
        df.to_csv(csdl_path, index=False, encoding="utf-8-sig")


def main():
    print("=" * 80)
    print("🚀  SPLITTING FOOD DATASET INTO MEAT (10.11), POULTRY (10.12+10.13), AND FOOD")
    print("=" * 80)

    # 1. Load source datasets
    path_ltor_0raw = ROOT_DIR / "LT_FOOD_LTOR_0RAW.csv"
    path_ltor_2col = ROOT_DIR / "LT_FOOD_LTOR_2COL.csv"
    path_inlt_1enr = ROOT_DIR / "LT_FOOD_INLT_1ENR.csv"
    path_inlt_2col = ROOT_DIR / "LT_FOOD_INLT_2COL.csv"

    df_ltor_0raw = pd.read_csv(path_ltor_0raw, dtype=str)
    df_ltor_2col = pd.read_csv(path_ltor_2col, dtype=str)
    df_inlt_1enr = pd.read_csv(path_inlt_1enr, dtype=str)
    df_inlt_2col = pd.read_csv(path_inlt_2col, dtype=str)

    print(f"Loaded source files (Total rows: {len(df_inlt_1enr):,})")

    # Define segment filters based on Category
    def is_meat(cat):
        return isinstance(cat, str) and cat.strip().startswith("10.11")

    def is_poul(cat):
        return isinstance(cat, str) and (cat.strip().startswith("10.12") or cat.strip().startswith("10.13"))

    def is_fish(cat):
        return isinstance(cat, str) and cat.strip().startswith("10.20")

    def is_food_remaining(cat):
        if not isinstance(cat, str):
            return True
        c = cat.strip()
        return not (c.startswith("10.11") or c.startswith("10.12") or c.startswith("10.13") or c.startswith("10.20"))

    # =========================================================================
    # PART A: EXTRACT MEAT (10.11)
    # =========================================================================
    print("\n--- 🥩 1. GENERATING LT_MEAT (NACE 10.11 - Chế biến thịt) ---")
    mask_meat_0raw = df_ltor_0raw["Category"].apply(is_meat)
    mask_meat_2col = df_ltor_2col["Category"].apply(is_meat)
    mask_meat_1enr = df_inlt_1enr["Category"].apply(is_meat)
    mask_meat_in2c = df_inlt_2col["Category"].apply(is_meat)

    # 0RAW
    meat_0raw = df_ltor_0raw[mask_meat_0raw].copy()
    meat_0raw["No."] = list(range(1, len(meat_0raw) + 1))
    save_csv(meat_0raw, ROOT_DIR / "LT_MEAT_LTOR_0RAW.csv")

    # LTOR 2COL
    meat_ltor_2col = sort_2col_and_renumber(df_ltor_2col[mask_meat_2col])
    save_csv(meat_ltor_2col, ROOT_DIR / "LT_MEAT_LTOR_2COL.csv")

    # INLT 1ENR
    meat_1enr = df_inlt_1enr[mask_meat_1enr].copy()
    meat_1enr["No."] = list(range(1, len(meat_1enr) + 1))
    save_csv(meat_1enr, ROOT_DIR / "LT_MEAT_INLT_1ENR.csv")

    # INLT 2COL
    meat_inlt_2col = sort_2col_and_renumber(df_inlt_2col[mask_meat_in2c])
    save_csv(meat_inlt_2col, ROOT_DIR / "LT_MEAT_INLT_2COL.csv")

    # INLT ONLY_EMAILS_READY
    meat_ready = extract_ready_emails(meat_inlt_2col)
    save_csv(meat_ready, ROOT_DIR / "LT_MEAT_INLT_ONLY_EMAILS_READY.csv")

    # =========================================================================
    # PART B: EXTRACT POULTRY (10.12 + 10.13)
    # =========================================================================
    print("\n--- 🍗 2. GENERATING LT_POUL (NACE 10.12 + 10.13 - Chế biến gia cầm) ---")
    mask_poul_0raw = df_ltor_0raw["Category"].apply(is_poul)
    mask_poul_2col = df_ltor_2col["Category"].apply(is_poul)
    mask_poul_1enr = df_inlt_1enr["Category"].apply(is_poul)
    mask_poul_in2c = df_inlt_2col["Category"].apply(is_poul)

    # 0RAW
    poul_0raw = df_ltor_0raw[mask_poul_0raw].copy()
    poul_0raw["No."] = list(range(1, len(poul_0raw) + 1))
    save_csv(poul_0raw, ROOT_DIR / "LT_POUL_LTOR_0RAW.csv")

    # LTOR 2COL
    poul_ltor_2col = sort_2col_and_renumber(df_ltor_2col[mask_poul_2col])
    save_csv(poul_ltor_2col, ROOT_DIR / "LT_POUL_LTOR_2COL.csv")

    # INLT 1ENR
    poul_1enr = df_inlt_1enr[mask_poul_1enr].copy()
    poul_1enr["No."] = list(range(1, len(poul_1enr) + 1))
    save_csv(poul_1enr, ROOT_DIR / "LT_POUL_INLT_1ENR.csv")

    # INLT 2COL
    poul_inlt_2col = sort_2col_and_renumber(df_inlt_2col[mask_poul_in2c])
    save_csv(poul_inlt_2col, ROOT_DIR / "LT_POUL_INLT_2COL.csv")

    # INLT ONLY_EMAILS_READY
    poul_ready = extract_ready_emails(poul_inlt_2col)
    save_csv(poul_ready, ROOT_DIR / "LT_POUL_INLT_ONLY_EMAILS_READY.csv")

    # =========================================================================
    # PART C: CLEAN FOOD DATASET (REMOVE 10.11, 10.12+10.13, 10.20)
    # =========================================================================
    print("\n--- 🍞 3. CLEANING REMAINING LT_FOOD DATASET (REMOVING 10.11, 10.12, 10.13, 10.20) ---")
    mask_food_0raw = df_ltor_0raw["Category"].apply(is_food_remaining)
    mask_food_2col = df_ltor_2col["Category"].apply(is_food_remaining)
    mask_food_1enr = df_inlt_1enr["Category"].apply(is_food_remaining)
    mask_food_in2c = df_inlt_2col["Category"].apply(is_food_remaining)

    # 0RAW
    food_0raw = df_ltor_0raw[mask_food_0raw].copy()
    food_0raw["No."] = list(range(1, len(food_0raw) + 1))
    save_csv(food_0raw, path_ltor_0raw)

    # LTOR 2COL
    food_ltor_2col = sort_2col_and_renumber(df_ltor_2col[mask_food_2col])
    save_csv(food_ltor_2col, path_ltor_2col)

    # INLT 1ENR
    food_1enr = df_inlt_1enr[mask_food_1enr].copy()
    food_1enr["No."] = list(range(1, len(food_1enr) + 1))
    save_csv(food_1enr, path_inlt_1enr)

    # INLT 2COL
    food_inlt_2col = sort_2col_and_renumber(df_inlt_2col[mask_food_in2c])
    save_csv(food_inlt_2col, path_inlt_2col)

    # INLT ONLY_EMAILS_READY
    food_ready = extract_ready_emails(food_inlt_2col)
    save_csv(food_ready, ROOT_DIR / "LT_FOOD_INLT_ONLY_EMAILS_READY.csv")

    # Summary report
    print("\n" + "=" * 80)
    print("🏆  ALL SUB-INDUSTRIES SPLIT AND CLEANED SUCCESSFULLY!")
    print("=" * 80)
    print(f"  1. LT_MEAT (10.11)         : {len(meat_inlt_2col):4d} companies | {len(meat_ready):3d} emails | {meat_inlt_2col['SĐT'].fillna('').str.strip().ne('').sum():3d} phones")
    print(f"  2. LT_POUL (10.12+10.13)   : {len(poul_inlt_2col):4d} companies | {len(poul_ready):3d} emails | {poul_inlt_2col['SĐT'].fillna('').str.strip().ne('').sum():3d} phones")
    print(f"  3. LT_FISH (10.20)         :   87 companies |  34 emails |  63 phones (already split)")
    print(f"  4. LT_FOOD (Remaining)     : {len(food_inlt_2col):4d} companies | {len(food_ready):3d} emails | {food_inlt_2col['SĐT'].fillna('').str.strip().ne('').sum():4d} phones")
    print("=" * 80)


if __name__ == "__main__":
    main()

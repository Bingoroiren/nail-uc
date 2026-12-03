# -*- coding: utf-8 -*-
"""
FORMATTER & MAIL TRACKER DEDUP - LITHUANIA CLEANING SERVICES (LT_CLEN_GMAP)
===========================================================================
Re-cleans, verifies against Mail Tracker - mail.csv & permanent blacklist,
enforces leading apostrophe (') on Lithuanian phones, deduplicates 2COL rows,
sorts 100% email rows to the top, and writes LT_CLEN_GMAP_2COL.csv cleanly.
"""

import argparse
from pathlib import Path
import sys
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "crawlmail"))
import preprocess_csv_clen_lt as prep


def main() -> None:
    parser = argparse.ArgumentParser(description="Format LT_CLEN_GMAP Cold Mail CSV")
    parser.add_argument("--export-ready", action="store_true", help="Explicitly export extra _ONLY_EMAILS_READY.csv")
    args = parser.parse_args()

    enr_path = prep.ARCHIVE_DIR / prep.ENR1_NAME
    if not enr_path.exists():
        enr_path = prep.FORMATTED_DIR / prep.ENR1_NAME
    if not enr_path.exists():
        print(f"[-] Khong tim thay {prep.ENR1_NAME}. Hay chay crawlmail\\preprocess_csv_clen_lt.py truoc.", flush=True)
        return

    df = pd.read_csv(enr_path, encoding="utf-8-sig", dtype=str).fillna("")
    rows = [r.to_dict() for _, r in df.iterrows() if not prep.is_blacklisted_company(r.get("Name", ""))]
    blocked_emails, blocked_domains = prep.load_tracker_blocks()
    total_cnt, email_cnt = prep.export_all_outputs(rows, blocked_emails, blocked_domains, export_ready=args.export_ready)

    print("=" * 75, flush=True)
    print(f"[+] Da format chuan Cold Mail 20 cot cho {total_cnt:,} doanh nghiep Litva!", flush=True)
    print(f"[+] So Email sach duy nhat (top): {email_cnt:,}", flush=True)
    print(f"[+] File Cold Mail (root): {prep.ROOT_DIR / prep.COL2_NAME}", flush=True)
    if args.export_ready:
        print(f"[+] File Ready           : {prep.ROOT_DIR / prep.READY_NAME}", flush=True)
    print("=" * 75, flush=True)


if __name__ == "__main__":
    main()

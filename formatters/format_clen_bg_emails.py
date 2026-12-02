# -*- coding: utf-8 -*-
"""
FORMATTER & MAIL TRACKER DEDUP - BULGARIA CLEANING SERVICES (BG_CLEN_GMAP)
==========================================================================
Re-cleans, verifies against Mail Tracker - mail.csv & permanent blacklist,
enforces leading apostrophe (') on Bulgarian phones, sorts 100% email rows
to the top, and syncs BG_CLEN_GMAP_2COL.csv & BG_CLEN_GMAP_ONLY_EMAILS_READY.csv.
"""

from pathlib import Path
import sys
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "crawlmail"))
import preprocess_csv_clen_bg as prep


def main() -> None:
    enr_path = prep.ROOT_DIR / prep.ENR1_NAME
    if not enr_path.exists():
        enr_path = prep.ARCHIVE_DIR / prep.ENR1_NAME
    if not enr_path.exists():
        print(f"[-] Khong tim thay {prep.ENR1_NAME}. Hay chay preprocess_csv_clen_bg.py truoc.", flush=True)
        return

    df = pd.read_csv(enr_path, encoding="utf-8-sig", dtype=str).fillna("")
    rows = [r.to_dict() for _, r in df.iterrows() if not prep.is_blacklisted_company(r.get("Name", ""))]
    blocked_emails, blocked_domains = prep.load_tracker_blocks()
    total_cnt, ready_cnt = prep.export_all_outputs(rows, blocked_emails, blocked_domains)

    print("=" * 75, flush=True)
    print(f"[+] Da format chuan Cold Mail 20 cot cho {total_cnt:,} doanh nghiep Bulgaria!", flush=True)
    print(f"[+] So Email sach san sang gui ngay: {ready_cnt:,}", flush=True)
    print(f"[+] File Cold Mail: {prep.ROOT_DIR / prep.COL2_NAME}", flush=True)
    print(f"[+] File Ready    : {prep.ROOT_DIR / prep.READY_NAME}", flush=True)
    print("=" * 75, flush=True)


if __name__ == "__main__":
    main()

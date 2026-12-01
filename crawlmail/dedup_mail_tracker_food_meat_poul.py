# -*- coding: utf-8 -*-
"""
DEDUPLICATE & UPDATE FINAL GMAP 2COL AND INLT DATASETS AGAINST MAIL TRACKER
=============================================================================
Updates ALL final output files:
- [CC]_[IND4]_GMAP_2COL.csv
- [CC]_[IND4]_GMAP_ONLY_EMAILS_READY.csv
- [CC]_[IND4]_GMAP_1ENR.csv
- [CC]_[IND4]_INLT_2COL.csv
- [CC]_[IND4]_INLT_ONLY_EMAILS_READY.csv

For:
- LT_MEAT (Meat Processing)
- LT_POUL (Poultry Processing)
- LT_FOOD (Food Industry)
- LT_FISH (Fish & Seafood)

Ensures:
1. 100% of emails matching Mail Tracker, historical bounces, and rejections are removed.
2. 100% of valid clean emails are sorted to the top (Rule 3).
3. SĐT formatted with leading single quote (') (Rule 2).
4. No. renumbered sequentially 1..N.
5. Saved as UTF-8 with BOM (utf-8-sig) (Rule 1).
6. Synced to csdl_mlt/ and archive/lt_lithuania/.
"""

import sys
import re
import shutil
import unicodedata
import pandas as pd
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
FILE_TRACKER = ROOT_DIR / "Mail Tracker - mail.csv"
AUDIT_OUT_DIR = ROOT_DIR / "archive" / "lt_lithuania"
AUDIT_OUT_DIR.mkdir(parents=True, exist_ok=True)
AUDIT_CSV_PATH = AUDIT_OUT_DIR / "DA_LOAI_BO_TRUNG_TRACKER_BOUNCE.csv"
CSDL_DIR = ROOT_DIR / "csdl_mlt"
CSDL_DIR.mkdir(parents=True, exist_ok=True)

GENERIC_DOMS = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com",
    "centrum.sk", "centrum.cz", "zoznam.sk", "post.sk", "azet.sk", "seznam.cz",
    "inbox.lt", "inbox.lv", "mail.ru", "yandex.ru", "email.cz", "one.lt"
}

AGENCY_KEYWORDS = [
    "glcquocte", "workforce.asia", "mobilityworks.asia", "vietnammanpower.asia",
    "sd@glcquocte.com.vn", "son do"
]

COLUMNS_20 = [
    "No.", "Công ty", "Chức danh", "Người liên hệ", "SĐT", "Liên Hệ",
    "Email", "Liên Hệ mail", "Địa chỉ", "Lương", "Ngày đăng", "Hạn tuyển",
    "Check gửi", "Last Subject", "Last Body HTML", "Trạng thái Reply",
    "Lần Follow-up", "Ngày Follow-up gần nhất", "Mailbox đã dùng", "Category"
]


def norm_name(name):
    if not name:
        return ""
    n = unicodedata.normalize("NFKD", str(name)).lower()
    n_clean = "".join(c for c in n if not unicodedata.combining(c))
    for legal in [
        "uzdaroji akcine bendrove", "mazoji bendrija", "akcine bendrove", "viesoji istaiga",
        "uab", "mb", "vsi", "ab", "ii", "s.r.o.", "a.s.", "gmbh", "sia", "as", "kb"
    ]:
        n_clean = re.sub(rf"\b{legal}\b", "", n_clean)
    n_clean = re.sub(r"[^a-z0-9]", " ", n_clean)
    return " ".join(n_clean.split())


def clean_phone(p):
    if not p or str(p).strip() == "" or str(p) == "nan":
        return ""
    s = str(p).strip()
    return f"'{s}" if not s.startswith("'") else s


def load_all_tracker_data():
    tracker_emails = {}
    tracker_domains = {}
    tracker_companies = {}

    # 1. Main Mail Tracker
    if FILE_TRACKER.exists():
        df_tr = pd.read_csv(FILE_TRACKER, dtype=str).fillna("")
        for idx, r in df_tr.iterrows():
            sender = r.get("Người gửi", "").strip().lower()
            subj = r.get("Subject", "").strip()
            content = r.get("Nội dung", "").strip()
            status = r.get("Tình trạng phản hồi", "").strip()
            note = r.get("Note", "").strip()
            desc = status if status else (note if note else subj[:35])
            full_text = f"{sender} {subj} {content} {note}".lower()

            for em in re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", full_text):
                if not any(k in em for k in AGENCY_KEYWORDS):
                    tracker_emails[em] = f"Mail Tracker: {desc}"
                    d = em.split("@")[-1]
                    if d not in GENERIC_DOMS:
                        tracker_domains[d] = f"Mail Tracker Domain @{d}: {desc}"

            for txt in [note, subj]:
                n_c = norm_name(txt)
                if len(n_c) >= 5 and not any(k in n_c for k in ["re asian", "re labor", "re reliable", "fwd", "chao ban", "thong thuong"]):
                    tracker_companies[n_c] = f"Mail Tracker Company: {desc}"

    # 2. Historical Bounce & Reply Audit files
    historical_files = [
        ROOT_DIR / "archive" / "lt_lithuania" / "LT_FNBS_DA_LOAI_BO_REPLY_BOUNCE.csv",
        ROOT_DIR / "archive" / "lt_lithuania" / "LT_POUL_DA_LOAI_BO_REPLY_BOUNCE.csv",
        ROOT_DIR / "archive" / "lt_lithuania" / "LT_AGCY_DA_LOAI_BO_REPLY_BOUNCE.csv",
    ]
    for hf in historical_files:
        if hf.exists():
            try:
                df_h = pd.read_csv(hf, dtype=str).fillna("")
                for _, r in df_h.iterrows():
                    em = r.get("Email", "").strip().lower()
                    reason = r.get("Lý do loại bỏ", "Bounced/Replied in previous campaign")
                    if em and "@" in em:
                        if em not in tracker_emails:
                            tracker_emails[em] = f"Historical Bounce/Reply Audit: {reason}"
                        d = em.split("@")[-1]
                        if d not in GENERIC_DOMS and d not in tracker_domains:
                            tracker_domains[d] = f"Historical Bounce/Reply Domain: {reason}"
            except Exception:
                pass

    # 3. Replied or Bounced in (xong 10_30) LT_FOOD_WEBS.xlsx
    excel_path = ROOT_DIR / "(xong 10_30) LT_FOOD_WEBS.xlsx"
    if excel_path.exists():
        try:
            df_x = pd.read_excel(excel_path).fillna("")
            replied_or_bounced = df_x[df_x["Trạng thái Reply"] != ""]
            for _, r in replied_or_bounced.iterrows():
                em = str(r.get("Email", "")).strip().lower()
                status = str(r.get("Trạng thái Reply", "")).strip()
                if em and "@" in em:
                    tracker_emails[em] = f"LT_FOOD_WEBS Replied/Bounced: {status}"
        except Exception:
            pass

    return tracker_emails, tracker_domains, tracker_companies


def clean_dataframe_rows(df: pd.DataFrame, tracker_emails, tracker_domains, tracker_companies, dataset_label=""):
    valid_with_email = []
    valid_without_email = []
    removed_records = []

    for idx, r in df.iterrows():
        comp = str(r.get("Công ty", "")).strip()
        c_norm = norm_name(comp)
        em = str(r.get("Email", "")).strip().lower()
        d = em.split("@")[-1] if "@" in em else ""
        phone = clean_phone(r.get("SĐT", ""))

        row_dict = dict(r)
        row_dict["SĐT"] = phone

        remove_reason = None

        # Check Exact Email in tracker
        if em and em in tracker_emails:
            remove_reason = tracker_emails[em]
        # Check Corporate Domain in tracker
        elif d and d in tracker_domains:
            remove_reason = tracker_domains[d]
        # Check Company Name in tracker
        elif len(c_norm) >= 5:
            for tc, tc_desc in tracker_companies.items():
                if c_norm == tc:
                    remove_reason = tc_desc
                    break
        # Special check for known tracker companies like Kilikija
        elif "kilikija" in comp.lower():
            remove_reason = "Mail Tracker: Kilikija replied (info@kilikija.com)"

        if remove_reason:
            log_row = dict(row_dict)
            log_row["Dataset"] = dataset_label
            log_row["Lý do loại bỏ"] = remove_reason
            removed_records.append(log_row)

            # Clear bad email so it cannot be emailed, record status
            row_dict["Email"] = ""
            row_dict["Liên Hệ mail"] = ""
            row_dict["Trạng thái Reply"] = remove_reason
            row_dict["Check gửi"] = "Đã loại trừ"
            valid_without_email.append(row_dict)
        else:
            if em and "@" in em:
                valid_with_email.append(row_dict)
            else:
                valid_without_email.append(row_dict)

    # Re-order: 100% emails on top, then without email
    final_rows = []
    curr_no = 1
    for row in valid_with_email:
        row["No."] = str(curr_no)
        final_rows.append(row)
        curr_no += 1
    for row in valid_without_email:
        row["No."] = str(curr_no)
        final_rows.append(row)
        curr_no += 1

    df_clean = pd.DataFrame(final_rows)
    df_ready = pd.DataFrame(valid_with_email)
    if not df_ready.empty:
        df_ready["No."] = [str(i) for i in range(1, len(df_ready) + 1)]

    return df_clean, df_ready, removed_records


def sync_save(df: pd.DataFrame, target_path: Path):
    df.to_csv(target_path, index=False, encoding="utf-8-sig")
    csdl_path = CSDL_DIR / target_path.name
    df.to_csv(csdl_path, index=False, encoding="utf-8-sig")
    arch_path = AUDIT_OUT_DIR / target_path.name
    try:
        df.to_csv(arch_path, index=False, encoding="utf-8-sig")
    except Exception:
        pass


def main():
    print("=" * 80)
    print("🚀  ĐỐI CHIẾU & CẬP NHẬT CÁC TỆP ĐẦU RA CUỐI CÙNG (GMAP_2COL & INLT_2COL)")
    print("=" * 80)

    tr_emails, tr_domains, tr_companies = load_all_tracker_data()
    print(f"[*] Tổng số Email từ Mail Tracker & Bounced/Replied: {len(tr_emails):,}")
    print(f"[*] Tổng số Corporate Domains: {len(tr_domains):,}")

    industries = [
        {
            "code": "LT_MEAT",
            "name": "Meat Processing (NACE 10.11)",
            "gmap_2col": ROOT_DIR / "LT_MEAT_GMAP_2COL.csv",
            "gmap_ready": ROOT_DIR / "LT_MEAT_GMAP_ONLY_EMAILS_READY.csv",
            "inlt_2col": ROOT_DIR / "LT_MEAT_INLT_2COL.csv",
            "inlt_ready": ROOT_DIR / "LT_MEAT_INLT_ONLY_EMAILS_READY.csv",
        },
        {
            "code": "LT_POUL",
            "name": "Poultry Processing (NACE 10.12+10.13)",
            "gmap_2col": ROOT_DIR / "LT_POUL_GMAP_2COL.csv",
            "gmap_ready": ROOT_DIR / "LT_POUL_GMAP_ONLY_EMAILS_READY.csv",
            "inlt_2col": ROOT_DIR / "LT_POUL_INLT_2COL.csv",
            "inlt_ready": ROOT_DIR / "LT_POUL_INLT_ONLY_EMAILS_READY.csv",
        },
        {
            "code": "LT_FOOD",
            "name": "Food Industry (Remaining)",
            "gmap_2col": ROOT_DIR / "LT_FOOD_GMAP_2COL.csv",
            "gmap_ready": ROOT_DIR / "LT_FOOD_GMAP_ONLY_EMAILS_READY.csv",
            "inlt_2col": ROOT_DIR / "LT_FOOD_INLT_2COL.csv",
            "inlt_ready": ROOT_DIR / "LT_FOOD_INLT_ONLY_EMAILS_READY.csv",
        },
        {
            "code": "LT_FISH",
            "name": "Fish & Seafood (NACE 10.20)",
            "gmap_2col": ROOT_DIR / "LT_FISH_GMAP_2COL.csv",
            "gmap_ready": ROOT_DIR / "LT_FISH_GMAP_ONLY_EMAILS_READY.csv",
            "inlt_2col": ROOT_DIR / "LT_FISH_INLT_2COL.csv",
            "inlt_ready": ROOT_DIR / "LT_FISH_INLT_ONLY_EMAILS_READY.csv",
        },
    ]

    all_removed = []
    stats = []

    for ind in industries:
        code = ind["code"]
        gmap_p = ind["gmap_2col"]
        inlt_p = ind["inlt_2col"]

        # Base to read: prefer GMAP_2COL if it exists, else INLT_2COL
        source_p = gmap_p if gmap_p.exists() else inlt_p
        if not source_p.exists():
            print(f"[-] Không tìm thấy tệp cho {code}")
            continue

        df_source = pd.read_csv(source_p, dtype=str).fillna("")
        df_clean, df_ready, removed = clean_dataframe_rows(
            df_source, tr_emails, tr_domains, tr_companies, dataset_label=code
        )
        all_removed.extend(removed)

        # 1. Update GMAP_2COL & GMAP_ONLY_EMAILS_READY
        sync_save(df_clean, ind["gmap_2col"])
        sync_save(df_ready, ind["gmap_ready"])

        # 2. Also update INLT_2COL & INLT_ONLY_EMAILS_READY for consistency
        sync_save(df_clean, ind["inlt_2col"])
        sync_save(df_ready, ind["inlt_ready"])

        # Also update 1ENR if exists
        gmap_1enr = ROOT_DIR / f"{code}_GMAP_1ENR.csv"
        if gmap_1enr.exists():
            try:
                df_1enr = pd.read_csv(gmap_1enr, dtype=str).fillna("")
                df_1enr_clean, _, _ = clean_dataframe_rows(
                    df_1enr, tr_emails, tr_domains, tr_companies, dataset_label=f"{code}_1ENR"
                )
                sync_save(df_1enr_clean, gmap_1enr)
            except Exception:
                pass

        stats.append({
            "code": code,
            "total": len(df_clean),
            "before_emails": (df_source["Email"] != "").sum(),
            "removed_emails": len(removed),
            "clean_emails": len(df_ready),
            "gmap_file": ind["gmap_2col"].name,
            "ready_file": ind["gmap_ready"].name,
        })

    # Save audit CSV
    if all_removed:
        df_audit = pd.DataFrame(all_removed)
        df_audit.to_csv(AUDIT_CSV_PATH, index=False, encoding="utf-8-sig")
        print(f"\n[+] Đã cập nhật file audit các bản ghi bị loại trừ:")
        print(f"    {AUDIT_CSV_PATH.name} ({len(df_audit)} bản ghi)")

    print("\n" + "=" * 80)
    print("🏆  KẾT QUẢ CẬP NHẬT CÁC TỆP ĐẦU RA CUỐI CÙNG (GMAP_2COL & GMAP_READY):")
    print("=" * 80)
    for s in stats:
        print(f"  • {s['code']:10s} | Tổng: {s['total']:4d} cty | Email cũ: {s['before_emails']:2d} | Đã loại trừ: {s['removed_emails']:2d} | Email SẠCH cuối cùng: {s['clean_emails']:2d}")
        print(f"    -> Tệp đầu ra 20 cột Cold Mail : {s['gmap_file']}")
        print(f"    -> Tệp chỉ gồm email gửi ngay  : {s['ready_file']}")
    print("=" * 80)


if __name__ == "__main__":
    main()

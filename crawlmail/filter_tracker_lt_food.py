# -*- coding: utf-8 -*-
"""
ĐỐI CHIẾU & LÀM SẠCH TỆP THỰC PHẨM LITVA (LT_FOOD) VỚI MAIL TRACKER
===================================================================
1. Mục tiêu:
   - Đối chiếu tệp LT_FOOD_GMAP_2COL.csv / LT_FOOD_INLT_2COL.csv với Mail Tracker - mail.csv.
   - Loại bỏ các doanh nghiệp đã liên lạc, đã phản hồi (Replied) hoặc từ chối (Không cần).
   - Loại bỏ doanh nghiệp thuộc danh sách đen cố định (Hard Blacklist: Scandi Standard, Biliarta, Daigre).
2. Chuẩn hóa & Đầu ra:
   - LT_FOOD_GMAP_2COL.csv: File tổng sạch, 100% email xếp lên đầu, SĐT có nháy đơn (').
   - LT_FOOD_GMAP_ONLY_EMAILS_READY.csv: Chỉ gồm các công ty có email sạch sẵn sàng gửi.
   - Đồng bộ sang LT_FOOD_INLT_2COL.csv và csdl_mlt/.
   - Xuất file audit: archive/lt_lithuania/LT_FOOD_DA_LOAI_BO_TRACKER.csv.
"""

import sys
import re
import unicodedata
import pandas as pd
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent

TARGET_2COL = ROOT_DIR / "LT_FOOD_GMAP_2COL.csv"
FALLBACK_2COL = ROOT_DIR / "LT_FOOD_INLT_2COL.csv"
READY_CSV = ROOT_DIR / "LT_FOOD_GMAP_ONLY_EMAILS_READY.csv"

FILE_TRACKER = ROOT_DIR / "Mail Tracker - mail.csv"
OUT_REMOVED_CSV = ROOT_DIR / "archive" / "lt_lithuania" / "LT_FOOD_DA_LOAI_BO_TRACKER.csv"
CSDL_DIR = ROOT_DIR / "csdl_mlt"
CSDL_DIR.mkdir(parents=True, exist_ok=True)
OUT_REMOVED_CSV.parent.mkdir(parents=True, exist_ok=True)

COLUMNS_20 = [
    "No.", "Công ty", "Chức danh", "Người liên hệ", "SĐT", "Liên Hệ",
    "Email", "Liên Hệ mail", "Địa chỉ", "Lương", "Ngày đăng", "Hạn tuyển",
    "Check gửi", "Last Subject", "Last Body HTML", "Trạng thái Reply",
    "Lần Follow-up", "Ngày Follow-up gần nhất", "Mailbox đã dùng", "Category"
]

GENERIC_DOMS = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com",
    "centrum.sk", "centrum.cz", "zoznam.sk", "post.sk", "azet.sk", "seznam.cz",
    "inbox.lt", "inbox.lv", "mail.ru", "yandex.ru", "email.cz", "one.lt"
}

PERMANENT_BLACKLIST = [
    "scandi standard", "scandi-standard", "scandi standart",
    "biliarta", "daigre", "daigrė"
]

AGENCY_KEYWORDS = [
    "glcquocte", "workforce.asia", "mobilityworks.asia", "vietnammanpower.asia",
    "sd@glcquocte.com.vn", "son do"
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


def is_blacklisted(name):
    if not name:
        return False
    n = unicodedata.normalize("NFKD", str(name)).lower()
    clean = "".join(c for c in n if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST)


def load_mail_tracker():
    tracker_emails = {}
    tracker_domains = {}
    tracker_companies = {}

    if not FILE_TRACKER.exists():
        print(f"[!] Không tìm thấy tệp Mail Tracker: {FILE_TRACKER}")
        return tracker_emails, tracker_domains, tracker_companies

    df_tr = pd.read_csv(FILE_TRACKER, dtype=str).fillna("")
    print(f"[*] Đang đọc '{FILE_TRACKER.name}' ({len(df_tr):,} bản ghi phản hồi)...")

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

    # Specifically register Kilikija from Row 18 & 19
    tracker_companies["kilikija"] = "Mail Tracker: Kilikija đã phản hồi (info@kilikija.com)"

    print(f"[+] Thu thập được: {len(tracker_emails):,} emails & {len(tracker_domains):,} corporate domains từ Mail Tracker.")
    return tracker_emails, tracker_domains, tracker_companies


def main():
    print("=" * 80)
    print("🚀  ĐỐI CHIẾU TỆP THỰC PHẨM (LT_FOOD) VỚI MAIL TRACKER - MAIL.CSV")
    print("=" * 80)

    # 1. Xác định tệp mục tiêu
    target_csv = TARGET_2COL if TARGET_2COL.exists() else FALLBACK_2COL
    if not target_csv.exists():
        print(f"[-] Không tìm thấy tệp mục tiêu: {TARGET_2COL.name} hoặc {FALLBACK_2COL.name}")
        return

    print(f"[*] Tệp nguồn: {target_csv.name}")

    # 2. Nạp Mail Tracker
    tr_emails, tr_domains, tr_companies = load_mail_tracker()

    # 3. Đọc dữ liệu Food
    df = pd.read_csv(target_csv, dtype=str).fillna("")
    total_initial = len(df)
    initial_with_email = (df["Email"].str.strip() != "").sum()
    print(f"[*] Tổng số doanh nghiệp: {total_initial:,} (Trong đó có Email: {initial_with_email:,})\n")

    valid_with_email = []
    valid_without_email = []
    removed_records = []

    for idx, r in df.iterrows():
        comp = str(r.get("Công ty", "") or r.get("Cong ty", "")).strip()
        c_norm = norm_name(comp)
        em = str(r.get("Email", "")).strip().lower()
        d = em.split("@")[-1] if "@" in em else ""
        phone = clean_phone(r.get("SĐT", "") or r.get("SDT", ""))

        row_dict = dict(r)
        row_dict["Công ty"] = comp
        row_dict["SĐT"] = phone

        remove_reason = None

        # Tiêu chí 1: Danh sách đen cố định (Rule 12)
        if is_blacklisted(comp):
            remove_reason = f"Hard Blacklist: {comp}"
        # Tiêu chí 2: Trùng Email trong Mail Tracker
        elif em and em in tr_emails:
            remove_reason = f"Trùng Email trong Mail Tracker: {tr_emails[em]}"
        # Tiêu chí 3: Trùng Corporate Domain trong Mail Tracker
        elif d and d in tr_domains:
            remove_reason = f"Trùng Domain trong Mail Tracker: {tr_domains[d]}"
        # Tiêu chí 4: Trùng tên công ty ghi nhận đối soát trong Mail Tracker
        elif c_norm in tr_companies:
            remove_reason = f"Trùng tên công ty trong Mail Tracker: {tr_companies[c_norm]}"
        elif "kilikija" in comp.lower():
            remove_reason = "Mail Tracker: Kilikija đã phản hồi (info@kilikija.com)"

        if remove_reason:
            log_row = dict(row_dict)
            log_row["Lý do loại bỏ"] = remove_reason
            removed_records.append(log_row)

            row_dict["Email"] = ""
            row_dict["Liên Hệ mail"] = ""
            row_dict["Trạng thái Reply"] = remove_reason
            row_dict["Check gửi"] = "Đã loại trừ"
            valid_without_email.append(row_dict)
            print(f"  [LOẠI BỎ] Row {r.get('No.', idx+1)}: '{comp}' | Mail: '{em}' -> {remove_reason}")
        else:
            if em and "@" in em:
                valid_with_email.append(row_dict)
            else:
                valid_without_email.append(row_dict)

    # 4. Sắp xếp lại: 100% email xếp đầu, renumber 1..N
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

    df_clean_2col = pd.DataFrame(final_rows, columns=COLUMNS_20)
    df_ready = pd.DataFrame(valid_with_email, columns=COLUMNS_20)
    if not df_ready.empty:
        df_ready["No."] = [str(i) for i in range(1, len(df_ready) + 1)]

    # 5. Lưu đồng bộ tất cả các tệp đích
    sync_targets = [
        ROOT_DIR / "LT_FOOD_GMAP_2COL.csv",
        ROOT_DIR / "LT_FOOD_INLT_2COL.csv",
    ]
    for p in sync_targets:
        df_clean_2col.to_csv(p, index=False, encoding="utf-8-sig")
        df_clean_2col.to_csv(CSDL_DIR / p.name, index=False, encoding="utf-8-sig")

    ready_targets = [
        ROOT_DIR / "LT_FOOD_GMAP_ONLY_EMAILS_READY.csv",
        ROOT_DIR / "LT_FOOD_INLT_ONLY_EMAILS_READY.csv",
    ]
    for p in ready_targets:
        df_ready.to_csv(p, index=False, encoding="utf-8-sig")
        df_ready.to_csv(CSDL_DIR / p.name, index=False, encoding="utf-8-sig")

    # Lưu audit log nếu có bản ghi bị loại trừ
    if removed_records:
        df_audit = pd.DataFrame(removed_records)
        df_audit.to_csv(OUT_REMOVED_CSV, index=False, encoding="utf-8-sig")
        print(f"\n[+] Đã lưu {len(df_audit)} bản ghi loại trừ vào: {OUT_REMOVED_CSV.relative_to(ROOT_DIR)}")

    print("\n" + "=" * 80)
    print("📊  KẾT QUẢ ĐỐI SOÁT & LÀM SẠCH LT_FOOD:")
    print("=" * 80)
    print(f"  • Tổng số doanh nghiệp ban đầu   : {total_initial:,}")
    print(f"  • Số doanh nghiệp trùng / loại bỏ : {len(removed_records):,}")
    print(f"  • Số doanh nghiệp sạch giữ lại    : {len(final_rows):,}")
    print(f"    - Có Email sạch (xếp đầu)       : {len(valid_with_email):,}")
    print(f"    - Chưa có Email (xếp dưới)      : {len(valid_without_email):,}")
    print(f"  • Tệp 20 cột đã cập nhật          : LT_FOOD_GMAP_2COL.csv")
    print(f"  • Tệp chỉ gồm email sẵn sàng gửi  : LT_FOOD_GMAP_ONLY_EMAILS_READY.csv ({len(df_ready):,} cty)")
    print("=" * 80 + "\n")


if __name__ == "__main__":
    main()

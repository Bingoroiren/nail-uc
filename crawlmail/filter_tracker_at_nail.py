# -*- coding: utf-8 -*-
"""
ĐỐI CHIẾU & LÀM SẠCH TỆP TIỆM NAIL ÁO (AT_NAIL) VỚI MAIL TRACKER
================================================================
Mục tiêu theo quy chuẩn GEMINI.md:
1. Đối chiếu tệp AT_NAIL_ALL_2COL.csv (và AT_NAIL_GMAP_2COL.csv) với 'Mail Tracker - mail.csv'.
2. Loại bỏ các cơ sở đã phản hồi (Replied) hoặc từ chối (Không cần) để tránh gửi trùng lặp.
3. Loại bỏ 100% doanh nghiệp thuộc blacklist cố định (Rule 12: Scandi Standard, Biliarta, Daigre).
4. Chuẩn hóa & Đầu ra:
   - AT_NAIL_ALL_2COL.csv: File tổng sạch, 100% email xếp lên đầu, SĐT có nháy đơn (').
   - AT_NAIL_ALL_ONLY_EMAILS_READY.csv: Chỉ gồm các tiệm có email sạch sẵn sàng gửi.
   - Đồng bộ sang data/formatted/, csdl_mlt/ và archive/at_austria/.
   - Xuất file audit log: archive/at_austria/AT_NAIL_DA_LOAI_BO_TRACKER.csv (nếu có bản ghi loại trừ).
"""

import sys
import re
import unicodedata
from pathlib import Path
import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent

FILE_TRACKER = ROOT_DIR / "Mail Tracker - mail.csv"
OUT_AUDIT_CSV = ROOT_DIR / "archive" / "at_austria" / "AT_NAIL_DA_LOAI_BO_TRACKER.csv"
OUT_AUDIT_CSV.parent.mkdir(parents=True, exist_ok=True)

COLUMNS_20 = [
    "No.", "Công ty", "Chức danh", "Người liên hệ", "SĐT", "Liên Hệ",
    "Email", "Liên Hệ mail", "Địa chỉ", "Lương", "Ngày đăng", "Hạn tuyển",
    "Check gửi", "Last Subject", "Last Body HTML", "Trạng thái Reply",
    "Lần Follow-up", "Ngày Follow-up gần nhất", "Mailbox đã dùng", "Category"
]

GENERIC_DOMS = {
    "gmail.com", "yahoo.com", "yahoo.de", "hotmail.com", "outlook.com", "outlook.at", "live.com", "live.at",
    "gmx.at", "gmx.de", "gmx.net", "aon.at", "chello.at", "web.de", "t-online.de", "freenet.de",
    "icloud.com", "me.com", "mail.com", "zoho.com", "a1.net", "inode.at", "liwest.at",
    "inbox.lv", "inbox.lt", "centrum.sk", "centrum.cz", "zoznam.sk", "post.sk", "azet.sk", "seznam.cz", "email.cz", "mail.ru", "yandex.ru", "one.lt"
}

PERMANENT_BLACKLIST = [
    'scandi standard', 'scandi-standard', 'scandi standart',
    'biliarta', 'daigre', 'daigrė'
]

AGENCY_KEYWORDS = [
    "glcquocte", "workforce.asia", "mobilityworks.asia", "vietnammanpower.asia",
    "sd@glcquocte.com.vn", "son do"
]

def norm_name(name):
    if not name or pd.isna(name):
        return ""
    s = re.sub(r'[\(\[\{].*?[\)\]\}]', ' ', str(name))
    n = unicodedata.normalize("NFKD", s).lower()
    clean = "".join(c for c in n if not unicodedata.combining(c)).replace('ß', 'ss')
    for legal in [
        "gmbh", "gesmbh", "ag", "kg", "og", "e.u.", "flexco", "inhaber", "inh",
        "uab", "mb", "s.r.o.", "a.s."
    ]:
        clean = re.sub(rf"\b{legal}\b", "", clean)
    clean = re.sub(r"[^a-z0-9]", " ", clean)
    return " ".join(clean.split())

def clean_phone(p):
    if not p or str(p).strip() == "" or str(p) == "nan":
        return ""
    p_str = str(p)
    p_str = re.sub(r'[\ue000-\uf8ff]', '', p_str)
    p_str = p_str.replace('\n', ' ').replace('\r', '').strip().strip("'")
    p_clean = re.sub(r'[^\d+\s]', '', p_str).strip()
    p_clean = re.sub(r'\s+', ' ', p_clean)
    return f"'{p_clean}" if p_clean else ""

def is_blacklisted(name):
    if not name:
        return False
    norm = unicodedata.normalize('NFKD', str(name)).lower()
    clean = ''.join(c for c in norm if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST)

def load_mail_tracker():
    tracker_emails = {}
    tracker_domains = {}
    tracker_companies = {}

    if not FILE_TRACKER.exists():
        print(f"[!] Không tìm thấy tệp Mail Tracker: {FILE_TRACKER}")
        return tracker_emails, tracker_domains, tracker_companies

    df_tr = pd.read_csv(FILE_TRACKER, dtype=str).fillna("")
    print(f"[*] Đang đọc '{FILE_TRACKER.name}' ({len(df_tr):,} bản ghi phản hồi/từ chối)...")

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
            if len(n_c) >= 5 and not any(k in n_c for k in ["re asian", "re labor", "re reliable", "fwd", "chao ban", "thong thuong", "don tu choi"]):
                tracker_companies[n_c] = f"Mail Tracker Company: {desc}"

    print(f"[+] Thu thập được: {len(tracker_emails):,} emails & {len(tracker_domains):,} corporate domains từ Mail Tracker.")
    return tracker_emails, tracker_domains, tracker_companies

def filter_dataset(file_path, ready_path, tr_emails, tr_domains, tr_companies):
    p = Path(file_path)
    if not p.exists():
        print(f"[-] Không tìm thấy file: {p.name}")
        return

    print(f"\n=======================================================")
    print(f"[*] Đang đối soát tệp: {p.name}")
    print(f"=======================================================")

    df = pd.read_csv(p, dtype=str).fillna("")
    total_initial = len(df)
    initial_with_email = (df["Email"].str.strip() != "").sum()
    print(f"  • Tổng số doanh nghiệp ban đầu   : {total_initial:,}")
    print(f"  • Trong đó có Email ban đầu       : {initial_with_email:,}")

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
        row_dict["Công ty"] = comp
        row_dict["SĐT"] = phone

        remove_reason = None

        # Tiêu chí 1: Danh sách đen cố định (Rule 12)
        if is_blacklisted(comp):
            remove_reason = f"Hard Blacklist (Rule 12): {comp}"
        # Tiêu chí 2: Trùng Email trong Mail Tracker
        elif em and em in tr_emails:
            remove_reason = f"Trùng Email trong Mail Tracker: {tr_emails[em]}"
        # Tiêu chí 3: Trùng Corporate Domain trong Mail Tracker
        elif d and d in tr_domains:
            remove_reason = f"Trùng Domain trong Mail Tracker: {tr_domains[d]}"
        # Tiêu chí 4: Trùng tên công ty ghi nhận đối soát trong Mail Tracker
        elif c_norm and c_norm in tr_companies:
            remove_reason = f"Trùng tên công ty trong Mail Tracker: {tr_companies[c_norm]}"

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

    # Khử trùng lặp trên nhóm có email
    seen_em = set()
    unique_with_email = []
    for r in valid_with_email:
        e_low = r["Email"].lower().strip()
        if e_low not in seen_em:
            seen_em.add(e_low)
            unique_with_email.append(r)

    # Sắp xếp lại: 100% email xếp đầu, đánh số No. từ 1 đến N
    final_rows = []
    curr_no = 1
    for row in unique_with_email:
        row["No."] = str(curr_no)
        final_rows.append(row)
        curr_no += 1
    for row in valid_without_email:
        row["No."] = str(curr_no)
        final_rows.append(row)
        curr_no += 1

    df_clean_2col = pd.DataFrame(final_rows, columns=COLUMNS_20)
    df_ready = pd.DataFrame(unique_with_email, columns=COLUMNS_20)
    if not df_ready.empty:
        df_ready["No."] = [str(i) for i in range(1, len(df_ready) + 1)]
        df_ready["Check gửi"] = "Chưa gửi"

    # Lưu tệp 2COL
    sync_targets = [
        p,
        ROOT_DIR / "data" / "formatted" / p.name,
        ROOT_DIR / "csdl_mlt" / p.name,
        ROOT_DIR / "archive" / "at_austria" / p.name
    ]
    for target in sync_targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        df_clean_2col.to_csv(target, index=False, encoding="utf-8-sig")

    # Lưu tệp READY
    p_ready = Path(ready_path)
    ready_targets = [
        p_ready,
        ROOT_DIR / "csdl_mlt" / p_ready.name,
        ROOT_DIR / "archive" / "at_austria" / p_ready.name
    ]
    for target in ready_targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        df_ready.to_csv(target, index=False, encoding="utf-8-sig")

    print(f"\n  [+] KẾT QUẢ ĐỐI SOÁT {p.name}:")
    print(f"    - Tổng số cơ sở độc nhất giữ lại : {len(final_rows):,}")
    print(f"    - Cơ sở có Email sạch (xếp đầu)   : {len(df_ready):,}")
    print(f"    - Cơ sở chưa có Email (xếp dưới)  : {len(valid_without_email):,}")
    print(f"    - Bản ghi bị loại trừ/trùng khớp  : {len(removed_records):,}")
    print(f"    - Cập nhật thành công: {p.name} & {p_ready.name}")

    return removed_records

def main():
    print("=" * 80)
    print("🚀  ĐỐI CHIẾU & LỌC TỆP TIỆM NAIL ÁO (AT_NAIL) VỚI MAIL TRACKER")
    print("=" * 80)

    tr_emails, tr_domains, tr_companies = load_mail_tracker()

    all_removed = []

    # 1. Lọc tệp Master tổng hợp toàn quốc (AT_NAIL_ALL_2COL.csv)
    rem_all = filter_dataset(
        ROOT_DIR / "AT_NAIL_ALL_2COL.csv",
        ROOT_DIR / "AT_NAIL_ALL_ONLY_EMAILS_READY.csv",
        tr_emails, tr_domains, tr_companies
    )
    if rem_all:
        all_removed.extend(rem_all)

    # 2. Lọc tệp Google Maps (AT_NAIL_GMAP_2COL.csv)
    rem_gmap = filter_dataset(
        ROOT_DIR / "AT_NAIL_GMAP_2COL.csv",
        ROOT_DIR / "AT_NAIL_GMAP_ONLY_EMAILS_READY.csv",
        tr_emails, tr_domains, tr_companies
    )
    if rem_gmap:
        all_removed.extend(rem_gmap)

    # Lưu audit log nếu có bản ghi bị loại trừ
    if all_removed:
        df_audit = pd.DataFrame(all_removed)
        df_audit.to_csv(OUT_AUDIT_CSV, index=False, encoding="utf-8-sig")
        print(f"\n[+] Đã lưu {len(df_audit)} bản ghi loại trừ vào: {OUT_AUDIT_CSV.relative_to(ROOT_DIR)}")
    else:
        print(f"\n[+] Đối soát 100% hoàn hảo: 0 bản ghi trùng khớp với các mail đã từ chối/phản hồi.")

    print("\n" + "=" * 80)
    print("🏆  HOÀN TẤT ĐỐI CHIẾU MAIL TRACKER CHO TIỆM NAIL ÁO!")
    print("=" * 80 + "\n")

if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
ĐỐI CHIẾU & LÀM SẠCH LT_AGCY_REKV_2COL.csv VỚI MAIL TRACKER VÀ CLEANDATA
========================================================================
Mục tiêu:
1. Đối chiếu file LT_AGCY_REKV_2COL.csv với:
   - 'Mail Tracker - mail.csv'
   - '(xong 10_24) LT_AGCY_REKV - CleanData.csv'
2. Loại bỏ triệt để:
   - Mail lỗi / Bounce (Email hỏng, trả về lỗi không tồn tại).
   - Mail đã phản hồi (Replied, Từ chối, Không có nhu cầu).
   - Doanh nghiệp thuộc Hard Blacklist (Scandi Standard, Biliarta, Daigre per Rule 12).
3. Phân loại trạng thái gửi cho các email sạch giữ lại:
   - 'Da_Gui_Truoc': Đã từng gửi đợt 24/10/2026 trong CleanData (dùng cho chiến dịch Follow-up).
   - 'Chưa gửi': 100% Doanh nghiệp mới hoàn toàn chưa từng liên hệ.
4. Xuất các file dữ liệu chuẩn hóa 20 cột (GEMINI.md):
   - LT_AGCY_REKV_2COL.csv (Tệp tổng hợp đã làm sạch, 100% email lên đầu).
   - LT_AGCY_REKV_ONLY_EMAILS_READY.csv (Toàn bộ 326 email sạch).
   - LT_AGCY_REKV_BRAND_NEW_READY.csv (150 email mới toanh chưa từng gửi).
   - archive/lt_lithuania/LT_AGCY_DA_LOAI_BO_REPLY_BOUNCE.csv (Audit 24 công ty bị loại bỏ kèm lý do chi tiết).
"""

import sys
import os
import re
import csv
import shutil
import unicodedata
from pathlib import Path

# Cấu hình UTF-8 cho Windows Console
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
ARCHIVE_DIR = ROOT_DIR / "archive" / "lt_lithuania"
CSDL_DIR = ROOT_DIR / "csdl_mlt"

TARGET_CSV = ROOT_DIR / "LT_AGCY_REKV_2COL.csv"
BACKUP_CSV = ARCHIVE_DIR / "LT_AGCY_REKV_2COL_pre_filter_backup.csv"

FILE_TRACKER = ROOT_DIR / "Mail Tracker - mail.csv"
FILE_CLEANDATA = ROOT_DIR / "(xong 10_24) LT_AGCY_REKV - CleanData.csv"
if not FILE_CLEANDATA.exists():
    FILE_CLEANDATA = ARCHIVE_DIR / "(xong 10_24) LT_AGCY_REKV - CleanData.csv"

OUT_REMOVED_CSV = ARCHIVE_DIR / "LT_AGCY_DA_LOAI_BO_REPLY_BOUNCE.csv"
OUT_2COL_ROOT = ROOT_DIR / "LT_AGCY_REKV_2COL.csv"
OUT_READY_ROOT = ROOT_DIR / "LT_AGCY_REKV_ONLY_EMAILS_READY.csv"
OUT_NEW_ROOT = ROOT_DIR / "LT_AGCY_REKV_BRAND_NEW_READY.csv"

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
    "biliarta",
    "daigre", "daigrė"
]

def clean_phone(p):
    if not p or str(p).strip() == "" or str(p).lower() == "nan":
        return ""
    s = str(p).strip()
    return f"'{s}" if not s.startswith("'") else s

def norm_name(name):
    if not name:
        return ""
    n = unicodedata.normalize("NFKD", str(name)).lower()
    n_clean = "".join(c for c in n if not unicodedata.combining(c))
    for legal in [
        "uzdaroji akcine bendrove", "mazoji bendrija", "akcine bendrove", "viesoji istaiga",
        "uab", "mb", "vsi", "ab", "ii", "s.r.o.", "a.s.", "gmbh"
    ]:
        n_clean = re.sub(rf"\b{legal}\b", "", n_clean)
    n_clean = re.sub(r"[^a-z0-9]", " ", n_clean)
    return " ".join(n_clean.split())

def is_blacklisted(name):
    if not name:
        return False
    n = unicodedata.normalize("NFKD", str(name)).lower()
    n_clean = "".join(c for c in n if not unicodedata.combining(c))
    return any(b in n_clean for b in PERMANENT_BLACKLIST)

def main():
    print("=" * 80)
    print(" ĐỐI CHIẾU & LÀM SẠCH LT_AGCY_REKV_2COL.csv")
    print(" LOẠI BỎ EMAIL BOUNCE, EMAIL ĐÃ PHẢN HỒI QUA MAIL TRACKER & CLEANDATA")
    print("=" * 80 + "\n")

    if not TARGET_CSV.exists():
        print(f"[-] Không tìm thấy tệp mục tiêu: {TARGET_CSV}")
        return

    # 1. Nạp Mail Tracker
    tracker_emails = {}
    tracker_domains = {}
    tracker_companies = {}

    if FILE_TRACKER.exists():
        with open(FILE_TRACKER, "r", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                sender = r.get("Người gửi", "").strip().lower()
                subj = r.get("Subject", "").strip()
                content = r.get("Nội dung", "").strip()
                status = r.get("Tình trạng phản hồi", "").strip()
                note = r.get("Note", "").strip()
                desc = status if status else (note if note else subj[:35])

                for em in re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", f"{sender} {subj} {content} {note}".lower()):
                    if not any(k in em for k in ["glcquocte", "workforce.asia", "mobilityworks.asia", "vietnammanpower.asia"]):
                        tracker_emails[em] = f"Tracker: {em} ({desc})"
                        d = em.split("@")[-1]
                        if d not in GENERIC_DOMS:
                            tracker_domains[d] = f"Tracker Domain: @{d} ({desc})"

                for txt in [note, subj]:
                    n_comp = norm_name(txt)
                    if len(n_comp) >= 5 and not any(k in n_comp for k in ["re asian", "re labor", "re reliable", "fwd", "re personnel", "re nail"]):
                        tracker_companies[n_comp] = f"Tracker Company: '{txt[:30]}' ({desc})"

        print(f"[+] Đã nạp từ Mail Tracker: {len(tracker_emails):,} emails & {len(tracker_domains):,} corporate domains.")
    else:
        print(f"[!] Không tìm thấy file: {FILE_TRACKER}")

    # 2. Nạp CleanData (xong 10_24)
    cleandata_bounced = {}
    cleandata_replied = {}
    cleandata_already_sent = set()

    if FILE_CLEANDATA.exists():
        with open(FILE_CLEANDATA, "r", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                em = r.get("Email", "").strip().lower()
                rep = r.get("Trạng thái Reply", "").strip()
                chk = r.get("Check gửi", "").strip()

                if em:
                    if "reply" in rep.lower() or "phản hồi" in rep.lower():
                        cleandata_replied[em] = f"CleanData Replied ({rep})"
                    elif any(k in rep.lower() for k in ["bounce", "không dùng được", "khong dung duoc", "lỗi", "loi"]):
                        cleandata_bounced[em] = f"CleanData Bounced ({rep})"
                    elif chk in ["Da_Gui_Truoc", "OK"]:
                        cleandata_already_sent.add(em)
        print(f"[+] Đã nạp từ CleanData 10_24: {len(cleandata_bounced):,} bounced, {len(cleandata_replied):,} replied, {len(cleandata_already_sent):,} đã gửi trước.")
    else:
        print(f"[!] Không tìm thấy file CleanData: {FILE_CLEANDATA}")

    # 3. Tạo bản sao lưu backup an toàn
    BACKUP_CSV.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(TARGET_CSV, BACKUP_CSV)
    print(f"[+] Đã tạo backup an toàn tại: {BACKUP_CSV.name}\n")

    # 4. Đọc dữ liệu LT_AGCY_REKV_2COL.csv
    with open(TARGET_CSV, "r", encoding="utf-8-sig") as f:
        target_rows = list(csv.DictReader(f))

    total_initial = len(target_rows)
    initial_with_email = len([1 for r in target_rows if r.get("Email", "").strip()])
    print(f"[*] Tổng số doanh nghiệp ban đầu : {total_initial:,}")
    print(f"[*] Doanh nghiệp có Email ban đầu: {initial_with_email:,}\n")

    # 5. Phân loại và lọc bỏ
    valid_with_email = []
    valid_without_email = []
    removed_records = []

    for idx, r in enumerate(target_rows, 1):
        comp = r.get("Công ty", "").strip()
        c_norm = norm_name(comp)
        em = r.get("Email", "").strip().lower()
        phone = clean_phone(r.get("SĐT", ""))

        row_dict = {col: r.get(col, "") for col in COLUMNS_20}
        row_dict["SĐT"] = phone

        remove_reason = None

        # Tiêu chí 1: Danh sách đen vĩnh viễn (Hard Blacklist)
        if is_blacklisted(comp):
            remove_reason = f"Danh sách đen vĩnh viễn (Rule 12): {comp}"

        # Tiêu chí 2: Đã phản hồi trong CleanData
        elif em and em in cleandata_replied:
            remove_reason = f"Đã phản hồi trong CleanData: {cleandata_replied[em]}"

        # Tiêu chí 3: Mail lỗi / Bounce trong CleanData
        elif em and em in cleandata_bounced:
            remove_reason = f"Mail lỗi / Bounce trong CleanData: {cleandata_bounced[em]}"

        # Tiêu chí 4: Trùng Email trong Mail Tracker
        elif em and em in tracker_emails:
            remove_reason = f"Trùng Email trong Mail Tracker: {tracker_emails[em]}"

        # Tiêu chí 5: Trùng Corporate Domain trong Mail Tracker
        elif em and "@" in em and em.split("@")[-1] in tracker_domains:
            d = em.split("@")[-1]
            remove_reason = f"Trùng Domain trong Mail Tracker: {tracker_domains[d]}"

        # Tiêu chí 6: Trùng tên công ty ghi nhận đối soát trong Mail Tracker
        elif len(c_norm) >= 5:
            for t_comp, t_desc in tracker_companies.items():
                if c_norm == t_comp or (len(c_norm) >= 6 and (c_norm in t_comp or t_comp in c_norm)):
                    remove_reason = f"Trùng tên công ty trong Mail Tracker: {t_desc}"
                    break

        if remove_reason:
            log_row = dict(row_dict)
            log_row["Lý do loại bỏ"] = remove_reason
            removed_records.append(log_row)
            print(f"  [XÓA] Row {r.get('No.')}: '{comp[:28]}' | Mail: '{em}' -> {remove_reason}")
        else:
            row_dict["Trạng thái Reply"] = ""
            # Ghi nhận trạng thái Check gửi: Đã gửi trước hay Chưa gửi
            if em and "@" in em:
                if em in cleandata_already_sent:
                    row_dict["Check gửi"] = "Da_Gui_Truoc"
                else:
                    row_dict["Check gửi"] = "Chưa gửi"
                valid_with_email.append(row_dict)
            else:
                row_dict["Check gửi"] = "Chưa gửi"
                valid_without_email.append(row_dict)

    # 6. Thống kê kết quả
    brand_new_emails = [r for r in valid_with_email if r["Check gửi"] == "Chưa gửi"]
    sent_before_emails = [r for r in valid_with_email if r["Check gửi"] == "Da_Gui_Truoc"]

    print("\n" + "=" * 80)
    print(" KẾT QUẢ ĐỐI SOÁT & LÀM SẠCH")
    print("=" * 80)
    print(f"[*] Tổng số doanh nghiệp ban đầu   : {total_initial:,}")
    print(f"[*] Số doanh nghiệp bị loại bỏ       : {len(removed_records):,}")
    print(f"    - Mail lỗi / Bounce             : {sum(1 for x in removed_records if 'bounce' in x['Lý do loại bỏ'].lower() or 'lỗi' in x['Lý do loại bỏ'].lower()):,}")
    print(f"    - Doanh nghiệp đã Reply/Từ chối : {sum(1 for x in removed_records if 'reply' in x['Lý do loại bỏ'].lower() or 'phản hồi' in x['Lý do loại bỏ'].lower()):,}")
    print(f"    - Hard Blacklist               : {sum(1 for x in removed_records if 'blacklist' in x['Lý do loại bỏ'].lower()):,}")
    print(f"[*] Số doanh nghiệp sạch giữ lại    : {len(valid_with_email) + len(valid_without_email):,}")
    print(f"    - Có Email hợp lệ (xếp đầu)    : {len(valid_with_email):,}")
    print(f"      + MỚI TOANH (Chưa gửi bao giờ): {len(brand_new_emails):,}")
    print(f"      + Đã gửi trước (24/10/2026)   : {len(sent_before_emails):,}")
    print(f"    - Chưa có Email (xếp dưới)     : {len(valid_without_email):,}")
    print("=" * 80 + "\n")

    # 7. Đánh số lại No. liên tục & Ghép danh sách
    final_rows = []
    curr_no = 1
    for r in valid_with_email:
        r["No."] = str(curr_no)
        final_rows.append(r)
        curr_no += 1

    for r in valid_without_email:
        r["No."] = str(curr_no)
        final_rows.append(r)
        curr_no += 1

    # 8. Xuất file Audit các bản ghi bị loại bỏ
    if removed_records:
        OUT_REMOVED_CSV.parent.mkdir(parents=True, exist_ok=True)
        audit_fields = COLUMNS_20 + ["Lý do loại bỏ"]
        with open(OUT_REMOVED_CSV, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=audit_fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(removed_records)
        print(f"[✔] Đã xuất file audit bản ghi loại bỏ: {OUT_REMOVED_CSV.name}")

    # 9. Xuất file LT_AGCY_REKV_2COL.csv (Master sạch)
    for p in [OUT_2COL_ROOT, ARCHIVE_DIR / "LT_AGCY_REKV_2COL.csv", CSDL_DIR / "LT_AGCY_REKV_2COL.csv"]:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS_20, extrasaction="ignore")
            w.writeheader()
            w.writerows(final_rows)
    print(f"[✔] Đã cập nhật file Cold Mail 20 cột chuẩn: {OUT_2COL_ROOT.name} ({len(final_rows):,} dòng)")

    # 10. Xuất file chỉ doanh nghiệp có Email (326 email)
    for p in [OUT_READY_ROOT, ARCHIVE_DIR / "LT_AGCY_REKV_ONLY_EMAILS_READY.csv", CSDL_DIR / "LT_AGCY_REKV_ONLY_EMAILS_READY.csv"]:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS_20, extrasaction="ignore")
            w.writeheader()
            w.writerows(valid_with_email)
    print(f"[✔] Đã xuất file toàn bộ email sạch: {OUT_READY_ROOT.name} ({len(valid_with_email):,} dòng)")

    # 11. Xuất file chỉ doanh nghiệp MỚI TOANH (150 email)
    for p in [OUT_NEW_ROOT, ARCHIVE_DIR / "LT_AGCY_REKV_BRAND_NEW_READY.csv", CSDL_DIR / "LT_AGCY_REKV_BRAND_NEW_READY.csv"]:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS_20, extrasaction="ignore")
            w.writeheader()
            # Đánh số No. từ 1 đến hết cho danh sách mới
            for n_idx, n_row in enumerate(brand_new_emails, 1):
                n_row_copy = dict(n_row)
                n_row_copy["No."] = str(n_idx)
                w.writerow(n_row_copy)
    print(f"[✔] Đã xuất file 100% doanh nghiệp MỚI CHƯA TỪNG GỬI: {OUT_NEW_ROOT.name} ({len(brand_new_emails):,} dòng)")

    print("\n" + "=" * 80)
    print(" HOÀN TẤT TOÀN BỘ QUY TRÌNH ĐỐI SOÁT & LỌC DỮ LIỆU!")
    print("=" * 80)

if __name__ == "__main__":
    main()

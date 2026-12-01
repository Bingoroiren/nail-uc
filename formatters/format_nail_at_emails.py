# -*- coding: utf-8 -*-
"""
CHUẨN HÓA & ĐỊNH DẠNG FILE COLD MAIL TIỆM NAIL ÁO (AT_NAIL_GMAP_2COL.csv)
=============================================================================
Quy chuẩn GEMINI.md & data-standards:
1. Định dạng 20 cột Cold Mail tiêu chuẩn.
2. 100% doanh nghiệp CÓ EMAIL ĐƯỢC ĐẨY LÊN ĐẦU (dòng 1..N).
3. SĐT luôn có dấu nháy đơn (') (+43...).
4. Làm sạch triệt để ký tự lạ (\\u00a0, %20, \\u200b), lọc sạch mail rác.
5. Bộ chấm điểm B2B tuyển chọn DUY NHẤT 1 EMAIL tối ưu nhất (Rule 3).
6. Dịch danh mục tiếng Đức sang tiếng Việt thân thiện.
7. Xuất đồng bộ cả file tổng 20 cột và file AT_NAIL_GMAP_ONLY_EMAILS_READY.csv.
8. Đồng bộ sang root, csdl_mlt/ và archive/at_austria/.
"""

import csv
import os
import shutil
import re
import urllib.parse
import sys
import unicodedata

# Đảm bảo UTF-8 cho Windows Console
if sys.platform.startswith('win'):
    try:
        sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
        sys.stderr.reconfigure(encoding='utf-8', line_buffering=True)
    except Exception:
        pass

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INPUT_1ENR_CSV = os.path.join(ROOT_DIR, "data", "formatted", "AT_NAIL_GMAP_1ENR.csv")
CLEAN_0RAW_CSV = os.path.join(ROOT_DIR, "data", "formatted", "AT_NAIL_GMAP_0RAW_clean.csv")

OUTPUT_FORMATTED_DIR = os.path.join(ROOT_DIR, "data", "formatted")
OUTPUT_COLDMAIL_CSV = os.path.join(OUTPUT_FORMATTED_DIR, "AT_NAIL_GMAP_2COL.csv")
ROOT_COLDMAIL_CSV = os.path.join(ROOT_DIR, "AT_NAIL_GMAP_2COL.csv")
CSDL_COLDMAIL_CSV = os.path.join(ROOT_DIR, "csdl_mlt", "AT_NAIL_GMAP_2COL.csv")
ARCHIVE_COLDMAIL_CSV = os.path.join(ROOT_DIR, "archive", "at_austria", "AT_NAIL_GMAP_2COL.csv")

READY_CSV = os.path.join(ROOT_DIR, "AT_NAIL_GMAP_ONLY_EMAILS_READY.csv")
CSDL_READY_CSV = os.path.join(ROOT_DIR, "csdl_mlt", "AT_NAIL_GMAP_ONLY_EMAILS_READY.csv")

COLDMAIL_FIELDNAMES = [
    "No.",
    "Công ty",
    "Chức danh",
    "Người liên hệ",
    "SĐT",
    "Liên Hệ",
    "Email",
    "Liên Hệ mail",
    "Địa chỉ",
    "Lương",
    "Ngày đăng",
    "Hạn tuyển",
    "Check gửi",
    "Last Subject",
    "Last Body HTML",
    "Trạng thái Reply",
    "Lần Follow-up",
    "Ngày Follow-up gần nhất",
    "Mailbox đã dùng",
    "Category"
]

CATEGORY_TRANSLATIONS = {
    "Nagelstudio": "Tiệm nail / Chăm sóc móng (Nagelstudio)",
    "Kosmetikstudio": "Viện thẩm mỹ / Chăm sóc da (Kosmetikstudio)",
    "Schönheitssalon": "Salon làm đẹp (Schönheitssalon)",
    "Fußpflege": "Chăm sóc móng chân / Pedicure (Fußpflege)",
    "Nail salon": "Tiệm nail (Nail salon)",
    "Beauty salon": "Salon làm đẹp (Beauty salon)",
    "Permanent Make-up Studio": "Phun xăm thẩm mỹ (Permanent Make-up)",
    "Kosmetikerin": "Chuyên viên làm đẹp / Kosmetik"
}

GENERIC_DOMAINS = {
    "gmail.com", "yahoo.com", "yahoo.de", "hotmail.com", "outlook.com",
    "gmx.at", "gmx.de", "gmx.net", "aon.at", "chello.at", "web.de", "t-online.de",
    "icloud.com", "me.com", "live.com", "mail.com", "zoho.com"
}

def clean_email(email):
    if not email or not isinstance(email, str):
        return ""
    em = urllib.parse.unquote(str(email).strip())
    for bad in ['\u00a0', '\xa0', '&nbsp;', '%20', '\u200b', '\u200e', '\u200f', '\ufeff', '\u202f', '\u3000']:
        em = em.replace(bad, '')
    em = re.sub(r'^(?:mailto:|https?://)\s*', '', em, flags=re.I)
    em = re.sub(r'\s+', '', em)
    em = em.strip(" .,;:\"'<>[](){}\\/")
    em = em.lower()

    # Cắt các đuôi website hoặc SĐT bị dính liền
    em = re.sub(r'(\.[a-z]{2,6})www\..*$', r'\1', em, flags=re.I)
    em = re.sub(r'(\.[a-z]{2,6})(?:tel|mob|phone|\+?\d{6,}).*$', r'\1', em, flags=re.I)

    if not re.match(r'^[a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}$', em):
        return ""
        
    bad_prefixes = [
        'youremail', 'your-email', 'your_email', 'your.email', 'yourname',
        'someone', 'john.doe', 'example', 'name@', 'email@', 'user@',
        'your@', 'yourcompany', 'sentry', 'wix', 'wordpress', 'no-reply',
        'donotreply', 'privacy', 'gdpr'
    ]
    bad_domains = [
        'example.com', 'example.org', 'example.net', 'domain.com', 'company.com',
        'email.com', 'email', 'sentry.io', 'wixpress.com', 'wordpress.com',
        'wixsite.com', 'squarespace.com'
    ]
    if any(em.startswith(b) for b in bad_prefixes) or any(em.endswith(b) for b in bad_domains):
        return ""
    return em

def clean_phone(phone):
    if not phone:
        return ""
    p = str(phone).strip()
    if not p.startswith("'"):
        p = f"'{p}"
    return p

def extract_domain(website_or_email):
    if not website_or_email:
        return ""
    u = website_or_email.strip().lower()
    if "@" in u:
        return u.split("@")[-1]
    u = re.sub(r'^https?://', '', u)
    u = re.sub(r'^www\.', '', u)
    return u.split('/')[0].split('?')[0]

def score_email_b2b(email, website=""):
    """
    Hàm chấm điểm email B2B cho thị trường Áo theo Rule 3:
    - Trùng domain website (+50đ)
    - Tuyển dụng / Nhân sự / Việc làm: karriere@, jobs@, bewerbung@, hr@ (+50đ)
    - Ban Lãnh đạo / Chủ tiệm / Quản lý: inhaber@, geschaeftsfuehrung@, management@, ceo@, salonleitung@ (+45đ)
    - Cổng liên hệ chính thức: office@, kontakt@, info@, impressum@, termin@ (+40đ)
    - Email đích danh cá nhân theo domain riêng (+25đ)
    - Webmail phổ thông: @gmail.com, @gmx.at, @aon.at... (+10đ)
    - Kỹ thuật / Hỗ trợ: support@, admin@, buchhaltung@ (+5đ)
    - Rác / Template / Không hợp lệ: 0đ
    """
    if not email or "@" not in email:
        return 0
    em = email.lower().strip()
    username, domain = em.split("@", 1)

    score = 0

    # 1. Trùng domain website chính thức
    web_dom = extract_domain(website)
    if web_dom and domain and (domain == web_dom or domain.endswith("." + web_dom) or web_dom.endswith("." + domain)):
        score += 50

    # 2. Bộ phận tuyển dụng / Nhân sự
    recruitment_prefixes = ["karriere", "jobs", "job", "bewerbung", "personal", "hr", "recruitment", "recruiting", "arbeit"]
    if any(username == p or username.startswith(p + ".") or username.startswith(p + "_") for p in recruitment_prefixes):
        score += 50

    # 3. Lãnh đạo / Chủ tiệm / Giám đốc
    leadership_prefixes = ["inhaber", "geschaeftsfuehrung", "geschaeftsfuehrer", "leitung", "salonleitung", "management", "ceo", "director", "chefin", "chef"]
    if any(username == p or username.startswith(p + ".") or username.startswith(p + "_") for p in leadership_prefixes):
        score += 45

    # 4. Đầu mối liên hệ chính thức / Đặt lịch
    official_prefixes = ["office", "kontakt", "contact", "info", "impressum", "termin", "empfang", "anfrage", "service", "salon"]
    if any(username == p or username.startswith(p + ".") or username.startswith(p + "_") for p in official_prefixes):
        score += 40

    # 5. Email cá nhân theo domain riêng
    if domain not in GENERIC_DOMAINS and ("." in username or len(username) >= 5):
        score += 25

    # 6. Webmail miễn phí (dùng khi không có email domain)
    if domain in GENERIC_DOMAINS:
        score += 10

    # 7. Kỹ thuật / Kế toán
    tech_prefixes = ["buchhaltung", "rechnung", "support", "admin", "webmaster"]
    if any(username == p for p in tech_prefixes):
        score += 5

    return score

def select_best_email(raw_emails, website=""):
    """Tuyển chọn DUY NHẤT 1 EMAIL có điểm B2B cao nhất."""
    if not raw_emails:
        return ""
    candidates = []
    for potential in re.split(r'[,;\s|]+', str(raw_emails)):
        c = clean_email(potential)
        if c:
            candidates.append(c)

    if not candidates:
        return ""

    # Khử trùng lặp giữ nguyên thứ tự
    seen = set()
    unique_candidates = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            unique_candidates.append(c)

    # Chấm điểm & chọn email cao nhất
    scored = [(em, score_email_b2b(em, website)) for em in unique_candidates]
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[0][0]

def translate_category(cat_str):
    if not cat_str:
        return "Tiệm nail / Chăm sóc móng (Nagelstudio)"
    for de_k, vn_k in CATEGORY_TRANSLATIONS.items():
        if de_k.lower() in cat_str.lower():
            return vn_k
    return cat_str

def format_dataset():
    input_file = INPUT_1ENR_CSV
    if not os.path.exists(input_file):
        if os.path.exists(CLEAN_0RAW_CSV):
            print(f"[*] Chưa có file 1ENR, sử dụng file sạch: {CLEAN_0RAW_CSV}")
            input_file = CLEAN_0RAW_CSV
        else:
            print(f"[ERROR] Không tìm thấy file dữ liệu đầu vào tại {INPUT_1ENR_CSV}!")
            return

    print("=" * 75)
    print("  CHUẨN HÓA DỮ LIỆU TIỆM NAIL ÁO (AT_NAIL) THÀNH FILE COLD MAIL 20 CỘT")
    print(f"  Tệp nguồn: {input_file}")
    print("=" * 75)

    with open(input_file, mode="r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    print(f"[*] Đã tải {len(rows):,} bản ghi từ file nguồn.")

    formatted_rows = []
    for r in rows:
        name = r.get("Name", "").strip()
        raw_email = r.get("Email", "") or r.get("Emails", "")
        website = r.get("Website", "").strip()
        
        # Áp dụng bộ chấm điểm B2B tuyển chọn 1 email giá trị nhất
        best_email = select_best_email(raw_email, website)

        phone = clean_phone(r.get("Phone", ""))
        address = r.get("Address", "").strip()
        cat = translate_category(r.get("Category", ""))

        formatted_rows.append({
            "No.": "",
            "Công ty": name,
            "Chức danh": "",
            "Người liên hệ": "",
            "SĐT": phone,
            "Liên Hệ": website,
            "Email": best_email,
            "Liên Hệ mail": f"mailto:{best_email}" if best_email else "",
            "Địa chỉ": address,
            "Lương": "",
            "Ngày đăng": "",
            "Hạn tuyển": "",
            "Check gửi": "Chưa gửi" if best_email else "",
            "Last Subject": "",
            "Last Body HTML": "",
            "Trạng thái Reply": "",
            "Lần Follow-up": "",
            "Ngày Follow-up gần nhất": "",
            "Mailbox đã dùng": "",
            "Category": cat
        })

    # PHÂN LOẠI & ĐẨY 100% CÔNG TY CÓ EMAIL LÊN ĐẦU (Rule 3)
    rows_with_email = [r for r in formatted_rows if r["Email"]]
    rows_without_email = [r for r in formatted_rows if not r["Email"]]

    sorted_rows = rows_with_email + rows_without_email

    for idx, r in enumerate(sorted_rows, 1):
        r["No."] = str(idx)

    # Xuất ra các đích đồng bộ tệp 20 cột
    destinations = [OUTPUT_COLDMAIL_CSV, ROOT_COLDMAIL_CSV, CSDL_COLDMAIL_CSV, ARCHIVE_COLDMAIL_CSV]
    for dest in destinations:
        os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
        with open(dest, mode="w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=COLDMAIL_FIELDNAMES)
            writer.writeheader()
            writer.writerows(sorted_rows)

    # Xuất tệp AT_NAIL_GMAP_ONLY_EMAILS_READY.csv (chỉ gồm công ty có email sạch)
    ready_rows = []
    for idx, r in enumerate(rows_with_email, 1):
        r_ready = dict(r)
        r_ready["No."] = str(idx)
        ready_rows.append(r_ready)

    ready_destinations = [READY_CSV, CSDL_READY_CSV]
    for rdest in ready_destinations:
        os.makedirs(os.path.dirname(os.path.abspath(rdest)), exist_ok=True)
        with open(rdest, mode="w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=COLDMAIL_FIELDNAMES)
            writer.writeheader()
            writer.writerows(ready_rows)

    print(f"\n[+] TỔNG KẾT BẢN GHI:")
    print(f"  - Tổng số tiệm nail: {len(sorted_rows):,}")
    print(f"  - Số tiệm CÓ EMAIL B2B (đã đẩy lên dòng 1..{len(rows_with_email)}): {len(rows_with_email):,} ({len(rows_with_email)/len(sorted_rows)*100:.1f}%)" if sorted_rows else "  - Không có dữ liệu")
    print(f"  - Số tiệm chưa có email (xếp dưới): {len(rows_without_email):,}")
    print(f"  - Xuất thành công tệp Cold Mail 20 cột: {OUTPUT_COLDMAIL_CSV}")
    print(f"  - Xuất thành công tệp email sẵn sàng: {READY_CSV} ({len(ready_rows):,} tiệm)")
    print(f"  - Đồng bộ tự động sang csdl_mlt/ và archive/at_austria/: HOÀN TẤT!")
    print("=" * 75 + "\n")

if __name__ == "__main__":
    format_dataset()

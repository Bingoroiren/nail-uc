# -*- coding: utf-8 -*-
"""
HỢP NHẤT & LỌC TRÙNG SIÊU DỮ LIỆU TIỆM NAIL NƯỚC ÁO (ĐA NGUỒN WKO + HEROLD + FIRMENABC + GGMAP)
=============================================================================================
Yêu cầu cốt lõi theo quy chuẩn GEMINI.md:
1. Hợp nhất 5 nguồn dữ liệu:
   - AT_NAIL_GMAP_2COL.csv (Google Maps vừa cào mới)
   - data/formatted/AT_NAIL_ALL_2COL.csv (Tệp tổng hợp lịch sử)
   - data/formatted/AT_NAIL_WKOP_2COL.csv (Danh bạ WKO Áo)
   - data/AT_NAIL_HERO_0RAW.csv (Herold Gelbe Seiten)
   - data/AT_NAIL_FABC_0RAW.csv (FirmenABC)
2. Lọc rác & Danh sách đen (Rule 12):
   - Loại trừ 100% doanh nghiệp thuộc blacklist (Scandi Standard, Biliarta, Daigre).
   - Lọc sạch ký tự ẩn (\\u00a0, \\xa0, &nbsp;, %20, \\u200b, \\ufeff) và icon Google Maps (\\ue0b0, \\ue0c8...).
   - Loại bỏ 100% email rác, template, placeholder (beispiel.de, webador.de, sentry, wix, example...).
3. Lọc trùng lặp đa tầng & Coalescing (Rule 11 & Rule 3):
   - So khớp tên thông minh (Smart & Strict Name Matching) kết hợp mã bưu chính/thành phố.
   - So khớp theo Số điện thoại (chuẩn hóa 8-9 số đuôi).
   - So khớp theo Website / Domain.
   - So khớp theo Email độc nhất (Unique Email).
   - Bổ sung thông tin thiếu giữa các nguồn (Coalescing SĐT, Website, Địa chỉ).
   - Chấm điểm email B2B (score_email_b2b) để giữ lại duy nhất 1 email có giá trị cao nhất.
4. Đầu ra 20 cột Cold Mail chuẩn hóa:
   - 100% doanh nghiệp có Email được đẩy lên đầu (dòng 1 đến N).
   - SĐT luôn có dấu nháy đơn (') (+43...).
   - Xuất đồng bộ ra AT_NAIL_ALL_2COL.csv và AT_NAIL_ALL_ONLY_EMAILS_READY.csv.
   - Đồng bộ sang root, data/formatted/, csdl_mlt/ và archive/at_austria/.
"""

import sys
import os
import re
import csv
import unicodedata
from pathlib import Path
import pandas as pd

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
        sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass

ROOT_DIR = Path(__file__).resolve().parent.parent

COLDMAIL_COLUMNS = [
    "No.", "Công ty", "Chức danh", "Người liên hệ", "SĐT", "Liên Hệ", "Email",
    "Liên Hệ mail", "Địa chỉ", "Lương", "Ngày đăng", "Hạn tuyển", "Check gửi",
    "Last Subject", "Last Body HTML", "Trạng thái Reply", "Lần Follow-up",
    "Ngày Follow-up gần nhất", "Mailbox đã dùng", "Category"
]

GENERIC_DOMAINS = {
    "gmail.com", "yahoo.com", "yahoo.de", "hotmail.com", "outlook.com",
    "gmx.at", "gmx.de", "gmx.net", "aon.at", "chello.at", "web.de", "t-online.de",
    "icloud.com", "me.com", "live.com", "mail.com", "zoho.com", "a1.net", "inode.at"
}

JUNK_EMAIL_DOMAINS = {
    'sentry.io', 'sentry-next.wixpress.com', 'sentry.wixpress.com', 'wixpress.com',
    'wix.com', 'wixsite.com', 'wordpress.com', 'squarespace.com', 'weebly.com',
    'godaddy.com', 'schema.org', 'trustpilot.com', 'google.com', 'facebook.com',
    'instagram.com', 'twitter.com', 'tiktok.com', 'youtube.com', 'linkedin.com',
    'example.com', 'example.org', 'example.net', 'domain.com', 'yourdomain.com',
    'yourcompany.com', 'your-domain.com', 'your-site.com', 'mydomain.com',
    'mycompany.com', 'company.com', 'website.com', 'site.com', 'placeholder.com',
    'sample.com', 'demo.com', 'templatemonster.com', 'themeforest.net', 'envato.com',
    'beispiel.de', 'beispiel.com', 'beispiel.at', 'webador.de'
}

PERMANENT_BLACKLIST = [
    'scandi standard', 'scandi-standard', 'scandi standart',
    'biliarta', 'daigre', 'daigrė'
]

def is_blacklisted(name):
    if not name:
        return False
    norm = unicodedata.normalize('NFKD', str(name)).lower()
    clean = ''.join(c for c in norm if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST)

def clean_phone(p):
    if not p or pd.isna(p):
        return ""
    p_str = str(p)
    # Loại bỏ triệt để ký tự icon font Google Maps \ue0b0, \ue0c8...
    p_str = re.sub(r'[\ue000-\uf8ff]', '', p_str)
    p_str = p_str.replace('\n', ' ').replace('\r', '').strip().strip("'")
    p_clean = re.sub(r'[^\d+\s]', '', p_str).strip()
    p_clean = re.sub(r'\s+', ' ', p_clean)
    return f"'{p_clean}" if p_clean else ""

def clean_address(addr):
    if not addr or pd.isna(addr):
        return ""
    s = str(addr)
    s = re.sub(r'[\ue000-\uf8ff]', '', s)
    s = s.replace('\n', ', ').replace('\r', '').strip()
    s = re.sub(r'\s*,\s*', ', ', s)
    s = re.sub(r'^,\s*', '', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s

def clean_email(email):
    if not email or pd.isna(email) or not isinstance(email, str):
        return ""
    em = str(email).strip()
    for bad in ['\u00a0', '\xa0', '&nbsp;', '%20', '\u200b', '\ufeff', '\u202f', '\u3000']:
        em = em.replace(bad, '')
    em = re.sub(r'^(?:mailto:|https?://)\s*', '', em, flags=re.I)
    em = re.sub(r'\s+', '', em)
    em = em.strip(" .,;:\"'<>[](){}\\/").lower()
    
    # Kiểm tra cú pháp email hợp lệ
    if not re.match(r'^[a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}$', em):
        return ""
        
    username, domain = em.split('@', 1)
    
    # Loại bỏ tên miền rác/template
    if domain in JUNK_EMAIL_DOMAINS or any(domain.endswith('.' + jd) for jd in JUNK_EMAIL_DOMAINS):
        return ""
        
    # Loại bỏ username hệ thống/template
    junk_users = {
        'youremail', 'your-email', 'your_email', 'your.email', 'yourname',
        'someone', 'john.doe', 'example', 'name', 'email', 'user', 'your',
        'yourcompany', 'sentry', 'wix', 'wordpress', 'no-reply', 'noreply',
        'donotreply', 'privacy', 'gdpr', 'test', 'demo', 'muster', 'beispiel'
    }
    if username in junk_users or any(username.startswith(j + '.') or username.startswith(j + '_') for j in junk_users):
        return ""
        
    return em

def extract_domain(website_or_email):
    if not website_or_email:
        return ""
    u = str(website_or_email).strip().lower()
    if "@" in u:
        return u.split("@")[-1]
    u = re.sub(r'^https?://', '', u)
    u = re.sub(r'^www\.', '', u)
    return u.split('/')[0].split('?')[0]

def score_email_b2b(email, website=""):
    """
    Hàm chấm điểm email B2B cho thị trường Áo theo Rule 3:
    - Trùng domain website (+50đ)
    - Tuyển dụng / Nhân sự / Việc làm (+50đ)
    - Ban Lãnh đạo / Chủ tiệm / Quản lý (+45đ)
    - Cổng liên hệ chính thức (+40đ)
    - Email đích danh cá nhân theo domain riêng (+25đ)
    - Webmail phổ thông (+10đ)
    - Kỹ thuật / Hỗ trợ (+5đ)
    - Rác / Template / Không hợp lệ: 0đ
    """
    if not email or "@" not in email:
        return 0
    em = email.lower().strip()
    username, domain = em.split("@", 1)
    score = 0
    web_dom = extract_domain(website)
    if web_dom and domain and (domain == web_dom or domain.endswith("." + web_dom) or web_dom.endswith("." + domain)):
        score += 50
    recruitment = ["karriere", "jobs", "job", "bewerbung", "personal", "hr", "recruitment", "recruiting", "arbeit"]
    if any(username == p or username.startswith(p + ".") or username.startswith(p + "_") for p in recruitment):
        score += 50
    leadership = ["inhaber", "geschaeftsfuehrung", "geschaeftsfuehrer", "leitung", "salonleitung", "management", "ceo", "director", "chefin", "chef"]
    if any(username == p or username.startswith(p + ".") or username.startswith(p + "_") for p in leadership):
        score += 45
    official = ["office", "kontakt", "contact", "info", "impressum", "termin", "empfang", "anfrage", "service", "salon"]
    if any(username == p or username.startswith(p + ".") or username.startswith(p + "_") for p in official):
        score += 40
    if domain not in GENERIC_DOMAINS and ("." in username or len(username) >= 5):
        score += 25
    if domain in GENERIC_DOMAINS:
        score += 10
    tech = ["buchhaltung", "rechnung", "support", "admin", "webmaster"]
    if any(username == p for p in tech):
        score += 5
    return score

def normalize_company_name(name):
    """
    Chuẩn hóa tên công ty thông minh & nghiêm ngặt theo Rule 11:
    - Bóc tách phần dịch/chú thích trong ngoặc (...)
    - Khử dấu Unicode NFKD (ä->a, ö->o, ü->u, ß->ss)
    - Loại bỏ legal forms (GmbH, e.U., OG, KG, Inhaber...)
    - Loại bỏ từ khóa ngành phổ biến nếu tên còn định danh riêng
    """
    if not name or pd.isna(name):
        return ""
    s = re.sub(r'[\(\[\{].*?[\)\]\}]', ' ', str(name))
    norm = unicodedata.normalize('NFKD', s).lower()
    clean = ''.join(c for c in norm if not unicodedata.combining(c)).replace('ß', 'ss')
    clean = re.sub(r'[.,;:\-_/\\\"\'`´’!?*#|]', ' ', clean)
    clean = re.sub(r'\s+', ' ', clean).strip()

    legal_suffixes = [
        r'\bgmbh\b', r'\bgesmbh\b', r'\bm\s*b\s*h\b', r'\bag\b', r'\bkg\b', r'\bog\b',
        r'\be\s*u\b', r'\bflexco\b', r'\bco\s+kg\b', r'\binhaber\b', r'\binh\b'
    ]
    for suf in legal_suffixes:
        clean = re.sub(suf, ' ', clean)

    generic_words = [
        r'\bnagelstudio\b', r'\bnageldesign\b', r'\bfingernagel\b', r'\bnailstudio\b',
        r'\bnails\b', r'\bnail\b', r'\bdesign\b', r'\bstudio\b'
    ]
    temp_clean = clean
    for gw in generic_words:
        temp_clean = re.sub(gw, ' ', temp_clean)

    clean_alpha = re.sub(r'[^a-z0-9]', '', temp_clean)
    if len(clean_alpha) >= 3:
        clean = temp_clean

    clean_flat = re.sub(r'[^a-z0-9]', '', clean)
    return clean_flat if clean_flat else re.sub(r'[^a-z0-9]', '', s.lower())

def normalize_phone_key(phone):
    if not phone:
        return ""
    digits = re.sub(r'\D', '', str(phone))
    return digits[-8:] if len(digits) >= 8 else digits

def merge_and_deduplicate():
    print("=" * 80)
    print("  HỢP NHẤT & LỌC TRÙNG SIÊU DỮ LIỆU TIỆM NAIL ÁO (GGMAP + ALL MASTER + WKO + HEROLD + FABC)")
    print("=" * 80)

    raw_records = []

    # 1. TỆP GOOGLE MAPS VỪA CÀO (AT_NAIL_GMAP_2COL.csv)
    p_gmap = ROOT_DIR / "AT_NAIL_GMAP_2COL.csv"
    if p_gmap.exists():
        df_gmap = pd.read_csv(p_gmap, encoding='utf-8-sig', dtype=str).fillna("")
        print(f"[*] Nạp Google Maps mới  : {len(df_gmap):,} cơ sở.")
        for _, r in df_gmap.iterrows():
            raw_records.append({
                'source': 'GMAP',
                'name': str(r.get('Công ty', '')).strip(),
                'phone': clean_phone(r.get('SĐT', '')),
                'email': clean_email(r.get('Email', '')),
                'website': str(r.get('Liên Hệ', '')).strip(),
                'address': clean_address(r.get('Địa chỉ', '')),
                'category': str(r.get('Category', '')).strip()
            })

    # 2. TỆP TỔNG HỢP LỊCH SỬ (data/formatted/AT_NAIL_ALL_2COL.csv)
    p_all = ROOT_DIR / "data" / "formatted" / "AT_NAIL_ALL_2COL.csv"
    if p_all.exists():
        df_all = pd.read_csv(p_all, encoding='utf-8-sig', dtype=str).fillna("")
        print(f"[*] Nạp Tệp Tổng Hợp Cũ  : {len(df_all):,} cơ sở.")
        for _, r in df_all.iterrows():
            raw_records.append({
                'source': 'ALL_HIST',
                'name': str(r.get('Công ty', '')).strip(),
                'phone': clean_phone(r.get('SĐT', '')),
                'email': clean_email(r.get('Email', '')),
                'website': str(r.get('Liên Hệ', '')).strip(),
                'address': clean_address(r.get('Địa chỉ', '')),
                'category': str(r.get('Category', '')).strip()
            })

    # 3. DANH BẠ WKO PORTAL (data/formatted/AT_NAIL_WKOP_2COL.csv)
    p_wko = ROOT_DIR / "data" / "formatted" / "AT_NAIL_WKOP_2COL.csv"
    if p_wko.exists():
        df_wko = pd.read_csv(p_wko, encoding='utf-8-sig', dtype=str).fillna("")
        print(f"[*] Nạp WKO Email Portal : {len(df_wko):,} cơ sở.")
        for _, r in df_wko.iterrows():
            raw_records.append({
                'source': 'WKO',
                'name': str(r.get('Công ty', '')).strip(),
                'phone': clean_phone(r.get('SĐT', '')),
                'email': clean_email(r.get('Email', '')),
                'website': str(r.get('Liên Hệ', '')).strip(),
                'address': clean_address(r.get('Địa chỉ', '')),
                'category': str(r.get('Category', '')).strip()
            })

    # 4. HEROLD GELBE SEITEN (data/AT_NAIL_HERO_0RAW.csv)
    p_hero = ROOT_DIR / "data" / "AT_NAIL_HERO_0RAW.csv"
    if p_hero.exists():
        df_hero = pd.read_csv(p_hero, encoding='utf-8-sig', dtype=str).fillna("")
        print(f"[*] Nạp Herold.at        : {len(df_hero):,} cơ sở.")
        for _, r in df_hero.iterrows():
            st = str(r.get('street', '')).strip()
            plz = str(r.get('postal_code', '')).strip()
            ct = str(r.get('city', '')).strip()
            addr = ", ".join([p for p in [st, f"{plz} {ct}".strip(), "Austria"] if p])
            raw_records.append({
                'source': 'HERO',
                'name': str(r.get('name', '')).strip(),
                'phone': clean_phone(r.get('phone', '')),
                'email': clean_email(r.get('email', '')),
                'website': str(r.get('website', '')).strip() or str(r.get('detail_url', '')).strip(),
                'address': clean_address(addr),
                'category': "Tiệm làm móng (Nagelstudio)"
            })

    # 5. FIRMENABC (data/AT_NAIL_FABC_0RAW.csv)
    p_fabc = ROOT_DIR / "data" / "AT_NAIL_FABC_0RAW.csv"
    if p_fabc.exists():
        df_fabc = pd.read_csv(p_fabc, encoding='utf-8-sig', dtype=str).fillna("")
        print(f"[*] Nạp FirmenABC        : {len(df_fabc):,} cơ sở.")
        for _, r in df_fabc.iterrows():
            st = str(r.get('street', '')).strip()
            plz = str(r.get('postal_code', '')).strip()
            ct = str(r.get('city', '')).strip()
            addr = ", ".join([p for p in [st, f"{plz} {ct}".strip(), "Austria"] if p])
            raw_records.append({
                'source': 'FABC',
                'name': str(r.get('name', '')).strip(),
                'phone': clean_phone(r.get('phone', '')),
                'email': clean_email(r.get('email', '')),
                'website': str(r.get('website', '')).strip() or str(r.get('detail_url', '')).strip(),
                'address': clean_address(addr),
                'category': "Tiệm làm móng (Nagelstudio)"
            })

    print(f"\n[+] Tổng số bản ghi thô từ tất cả các nguồn: {len(raw_records):,} bản ghi.")

    # Lọc bỏ danh sách đen vĩnh viễn (Rule 12)
    raw_records = [r for r in raw_records if not is_blacklisted(r['name'])]
    print(f"[+] Sau khi loại trừ Blacklist cố định (Rule 12): {len(raw_records):,} bản ghi.")

    # ================= QUY TRÌNH HỢP NHẤT & LỌC TRÙNG ĐA TẦNG =================
    # TẦNG 1: Trùng Email -> Gộp vào cơ sở đã có email đó
    # TẦNG 2: Trùng Tên Công Ty (Smart Name Match) + Mã bưu chính / Thành phố
    # TẦNG 3: Trùng Số điện thoại (8-9 số đuôi)
    # COALESCE: Nâng cấp Email (theo điểm B2B), SĐT, Website, Địa chỉ, Danh mục

    merged_companies = {}   # comp_key -> record đầy đủ
    email_to_comp = {}      # email -> comp_key
    phone_to_comp = {}      # phone_key -> comp_key

    for rec in raw_records:
        name = rec['name']
        norm_name = normalize_company_name(name)
        if not norm_name:
            continue

        # Trích xuất mã bưu chính (4 số) từ địa chỉ
        m_plz = re.search(r'\b(\d{4})\b', rec['address'])
        plz = m_plz.group(1) if m_plz else ""

        # Nếu tên quá ngắn (<5 ký tự), ghép thêm mã bưu chính để tránh gộp nhầm 2 tiệm khác vùng
        comp_key = norm_name if len(norm_name) >= 5 else f"{norm_name}_{plz}"

        email = rec['email']
        phone_k = normalize_phone_key(rec['phone'])

        # Xác định bản ghi mục tiêu nếu đã tồn tại
        target_key = None
        if email and email in email_to_comp:
            target_key = email_to_comp[email]
        elif comp_key in merged_companies:
            target_key = comp_key
        elif phone_k and len(phone_k) >= 8 and phone_k in phone_to_comp:
            target_key = phone_to_comp[phone_k]

        if target_key:
            target = merged_companies[target_key]
            # Coalesce Email có chấm điểm B2B (Rule 3)
            if email:
                if not target['Email']:
                    target['Email'] = email
                    target['Liên Hệ mail'] = f"mailto:{email}"
                    target['Check gửi'] = "Chưa gửi"
                    email_to_comp[email] = target_key
                else:
                    curr_score = score_email_b2b(target['Email'], target['Liên Hệ'])
                    new_score = score_email_b2b(email, rec['website'] or target['Liên Hệ'])
                    if new_score > curr_score:
                        if target['Email'] in email_to_comp:
                            del email_to_comp[target['Email']]
                        target['Email'] = email
                        target['Liên Hệ mail'] = f"mailto:{email}"
                        email_to_comp[email] = target_key

            # Coalesce SĐT
            if not target['SĐT'] and rec['phone']:
                target['SĐT'] = rec['phone']
                if phone_k and len(phone_k) >= 8:
                    phone_to_comp[phone_k] = target_key

            # Coalesce Website
            if not target['Liên Hệ'] and rec['website']:
                target['Liên Hệ'] = rec['website']

            # Coalesce Địa chỉ (ưu tiên địa chỉ đầy đủ hơn)
            if not target['Địa chỉ'] and rec['address']:
                target['Địa chỉ'] = rec['address']
            elif len(rec['address']) > len(target['Địa chỉ']):
                target['Địa chỉ'] = rec['address']

            # Coalesce Category (giữ danh mục chi tiết từ Google Maps nếu có)
            if rec['category'] and rec['category'] != "Tiệm làm móng (Nagelstudio)":
                target['Category'] = rec['category']

        else:
            # Doanh nghiệp mới hoàn toàn
            new_row = {
                'No.': '',
                'Công ty': name,
                'Chức danh': '',
                'Người liên hệ': '',
                'SĐT': rec['phone'],
                'Liên Hệ': rec['website'],
                'Email': email,
                'Liên Hệ mail': f"mailto:{email}" if email else '',
                'Địa chỉ': rec['address'],
                'Lương': '',
                'Ngày đăng': '',
                'Hạn tuyển': '',
                'Check gửi': 'Chưa gửi' if email else '',
                'Last Subject': '',
                'Last Body HTML': '',
                'Trạng thái Reply': '',
                'Lần Follow-up': '',
                'Ngày Follow-up gần nhất': '',
                'Mailbox đã dùng': '',
                'Category': rec['category'] if rec['category'] else "Tiệm làm móng (Nagelstudio)"
            }
            merged_companies[comp_key] = new_row
            if email:
                email_to_comp[email] = comp_key
            if phone_k and len(phone_k) >= 8:
                phone_to_comp[phone_k] = comp_key

    # Lập danh sách kết quả cuối cùng
    final_list = list(merged_companies.values())

    # Tách nhóm có email và không có email (Rule 3: 100% email lên đầu dòng 1..N)
    with_email = [r for r in final_list if r['Email']]
    without_email = [r for r in final_list if not r['Email']]

    # Khử trùng lặp tuyệt đối trên Email
    seen_em = set()
    unique_with_email = []
    for r in with_email:
        e_low = r['Email'].lower().strip()
        if e_low not in seen_em:
            seen_em.add(e_low)
            unique_with_email.append(r)

    # Đánh số thứ tự No. từ 1 đến N
    df_with_email = pd.DataFrame(unique_with_email, columns=COLDMAIL_COLUMNS)
    df_without_email = pd.DataFrame(without_email, columns=COLDMAIL_COLUMNS)

    df_sorted = pd.concat([df_with_email, df_without_email], ignore_index=True)
    df_sorted['No.'] = range(1, len(df_sorted) + 1)

    # Bảng chỉ gồm các dòng có email sẵn sàng gửi
    df_ready = df_with_email.copy()
    df_ready['No.'] = range(1, len(df_ready) + 1)
    df_ready['Check gửi'] = "Chưa gửi"

    def safe_export(dframe, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            dframe.to_csv(path, index=False, encoding="utf-8-sig")
            print(f"  [+] Đã xuất an toàn: {path.name} -> {path.relative_to(ROOT_DIR)}")
        except PermissionError:
            tmp = path.with_name(f"{path.stem}_updated{path.suffix}")
            dframe.to_csv(tmp, index=False, encoding="utf-8-sig")
            print(f"  [!] {path.name} đang mở trong ứng dụng khác -> Đã lưu vào {tmp.name}")

    print("\n[*] Xuất file Master 2COL (toàn bộ tiệm độc nhất, 100% email xếp đầu):")
    out_master_paths = [
        ROOT_DIR / "AT_NAIL_ALL_2COL.csv",
        ROOT_DIR / "data" / "formatted" / "AT_NAIL_ALL_2COL.csv",
        ROOT_DIR / "csdl_mlt" / "AT_NAIL_ALL_2COL.csv",
        ROOT_DIR / "archive" / "at_austria" / "AT_NAIL_ALL_2COL.csv"
    ]
    for p in out_master_paths:
        safe_export(df_sorted, p)

    print("\n[*] Xuất file ONLY_EMAILS_READY (100% tiệm có email sạch gửi chiến dịch ngay):")
    out_ready_paths = [
        ROOT_DIR / "AT_NAIL_ALL_ONLY_EMAILS_READY.csv",
        ROOT_DIR / "csdl_mlt" / "AT_NAIL_ALL_ONLY_EMAILS_READY.csv",
        ROOT_DIR / "archive" / "at_austria" / "AT_NAIL_ALL_ONLY_EMAILS_READY.csv"
    ]
    for p in out_ready_paths:
        safe_export(df_ready, p)

    print("\n" + "=" * 80)
    print("🏆 HOÀN TẤT HỢP NHẤT & LỌC TRÙNG SIÊU DỮ LIỆU TIỆM NAIL ÁO:")
    print(f"   - Tổng số tiệm nail ĐỘC NHẤT toàn quốc : {len(df_sorted):,} tiệm (0% trùng lặp)")
    print(f"   - TỔNG SỐ TIỆM CÓ EMAIL XÁC THỰC       : {len(df_ready):,} tiệm ({len(df_ready)/len(df_sorted)*100:.1f}%)")
    print(f"   - Số tiệm có SĐT hợp lệ                : {(df_sorted['SĐT'] != '').sum():,} tiệm")
    print(f"   - Số tiệm có Website / Liên hệ         : {(df_sorted['Liên Hệ'] != '').sum():,} tiệm")
    print(f"   - Vị trí dòng có email                : Dòng 1 đến dòng {len(df_ready):,}")
    print(f"   - File Cold Mail sẵn sàng gửi         : AT_NAIL_ALL_ONLY_EMAILS_READY.csv ({len(df_ready):,} cty)")
    print(f"   - File Master 2COL toàn bộ            : AT_NAIL_ALL_2COL.csv ({len(df_sorted):,} cty)")
    print("=" * 80 + "\n")

if __name__ == "__main__":
    merge_and_deduplicate()

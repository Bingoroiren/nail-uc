# -*- coding: utf-8 -*-
"""
HỆ THỐNG THỐNG KÊ TIỀN TỐ & ĐOÁN EMAIL THEO DOMAIN (DE_AGCY_WEBD)
=============================================================================
1. Thống kê toàn bộ các tiền tố (prefix) xuất hiện nhiều nhất ở các email thật.
2. Trích xuất Domain sạch từ Website của các doanh nghiệp chưa có email.
3. Ghép tiền tố phổ biến nhất (info@<domain>) cho các doanh nghiệp có web.
4. Lọc trùng lặp & loại trừ các chi nhánh đóng cửa (- CLOSED).
5. Sắp xếp đẩy 100% doanh nghiệp có Email lên đầu file (Rule 3).
6. Đồng bộ sang root, csdl_mlt/ và archive/de_germany/.
"""

import os
import sys
import re
import urllib.parse
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
import pandas as pd

# UTF-8 Console
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
CSDL_DIR = ROOT_DIR / "csdl_mlt"
ARCHIVE_DIR = ROOT_DIR / "archive" / "de_germany"

COL2_CSV_PATH = ROOT_DIR / "DE_AGCY_WEBD_2COL.csv"
ENR1_CSV_PATH = ROOT_DIR / "DE_AGCY_WEBD_1ENR.csv"
READY_CSV_PATH = ROOT_DIR / "DE_AGCY_WEBD_ONLY_EMAILS_READY.csv"

COLUMNS_20 = [
    'No.', 'Công ty', 'Chức danh', 'Người liên hệ', 'SĐT', 'Liên Hệ',
    'Email', 'Liên Hệ mail', 'Địa chỉ', 'Lương', 'Ngày đăng', 'Hạn tuyển',
    'Check gửi', 'Last Subject', 'Last Body HTML', 'Trạng thái Reply',
    'Lần Follow-up', 'Ngày Follow-up gần nhất', 'Mailbox đã dùng', 'Category'
]


def extract_clean_domain(url: str) -> str:
    if not url or pd.isna(url): return ""
    u = str(url).strip()
    if not u or u.lower() == 'nan': return ""
    if not u.startswith(('http://', 'https://')):
        u = 'http://' + u
    try:
        p = urllib.parse.urlparse(u)
        netloc = p.netloc.lower()
        if netloc.startswith('www.'):
            netloc = netloc[4:]
        netloc = netloc.split(':')[0]
        # Bỏ các trang MXH, danh bạ
        if any(bad in netloc for bad in [
            'facebook.com', 'instagram.com', 'linkedin.com', 'google.com',
            'gelbeseiten.de', 'wer-zu-wem.de', 'xing.com', 'stepstone.de', 'indeed.com'
        ]):
            return ""
        if '.' in netloc:
            parts = netloc.split('.')
            if len(parts) >= 2 and len(parts[-1]) >= 2:
                return netloc
    except Exception:
        pass
    return ""


def run_prefix_stats_and_guessing():
    print("=" * 80)
    print("📧  THỐNG KÊ TIỀN TỐ & ĐOÁN EMAIL THEO DOMAIN DOANH NGHIỆP ĐỨC (DE_AGCY_WEBD)")
    print("=" * 80)

    if not COL2_CSV_PATH.exists():
        print(f"[!] Không tìm thấy file: {COL2_CSV_PATH}")
        return

    df = pd.read_csv(COL2_CSV_PATH, encoding='utf-8-sig')
    print(f"[*] Tổng số doanh nghiệp trong tệp: {len(df):,}")

    # Bước 1: Thống kê tiền tố của các email đã có
    with_email_mask = df['Email'].apply(lambda x: bool(pd.notna(x) and str(x).strip() and str(x).strip().lower() != 'nan'))
    with_email_df = df[with_email_mask].copy()
    without_email_df = df[~with_email_mask].copy()

    print(f"[*] Doanh nghiệp đã có Email thật/chuẩn: {len(with_email_df):,}")
    print(f"[*] Doanh nghiệp chưa có Email: {len(without_email_df):,}")

    prefixes = []
    for em in with_email_df['Email']:
        em = str(em).strip().lower()
        if '@' in em:
            user = em.split('@')[0]
            prefixes.append(user)

    pref_counter = Counter(prefixes)
    print("\n" + "=" * 60)
    print("📊 BẢNG THỐNG KÊ TIỀN TỐ (PREFIX) PHỔ BIẾN NHẤT:")
    print("=" * 60)
    print(f"{'Xếp hạng':<10}{'Tiền tố':<20}{'Số lần':<12}{'Tỷ lệ (%)':<10}")
    print("-" * 60)
    for idx, (p, cnt) in enumerate(pref_counter.most_common(12), start=1):
        rate = cnt * 100 / len(with_email_df)
        print(f"#{idx:<9}{p:<20}{cnt:<12}{rate:.2f}%")
    print("-" * 60)
    top_prefix = pref_counter.most_common(1)[0][0]
    print(f"-> TIỀN TỐ ÁP ĐẢO TUYỆT ĐỐI LÀ: '{top_prefix}@' (Chiếm {pref_counter[top_prefix]*100/len(with_email_df):.1f}%)\n")

    # Bước 2: Đoán email theo domain (info@<domain>)
    existing_emails = set(with_email_df['Email'].str.strip().str.lower())
    
    # Loại trừ chi nhánh đóng cửa nếu có trong without_email
    valid_without_email = []
    for idx, r in without_email_df.iterrows():
        cname = str(r.get('Công ty', '')).strip()
        if '- CLOSED' in cname.upper() or 'DURHAFT GESCHLOSSEN' in cname.upper():
            continue
        valid_without_email.append(r)

    guessed_emails_list = []
    no_web_list = []
    seen_guessed_domains = set()

    for r in valid_without_email:
        row_dict = dict(r)
        web = str(row_dict.get('Liên Hệ', '')).strip()
        dom = extract_clean_domain(web)
        
        if dom:
            guessed_em = f"{top_prefix}@{dom}"
            # Tránh trùng lặp với email đã có sẵn hoặc domain đã đoán trước đó
            if guessed_em not in existing_emails and dom not in seen_guessed_domains:
                seen_guessed_domains.add(dom)
                row_dict['Email'] = guessed_em
                row_dict['Liên Hệ mail'] = f"mailto:{guessed_em}"
                guessed_emails_list.append(row_dict)
            else:
                # Nếu domain đã có người đại diện khác sở hữu email này
                no_web_list.append(row_dict)
        else:
            no_web_list.append(row_dict)

    print(f"[*] Số doanh nghiệp đoán được email thành công: {len(guessed_emails_list):,} (ghép {top_prefix}@{'{domain}'})")
    print(f"[*] Số doanh nghiệp không có Website hoặc link MXH: {len(no_web_list):,}")

    # Bước 3: Hợp nhất danh sách & Đẩy 100% doanh nghiệp có Email lên đầu
    with_email_rows = with_email_df.to_dict('records')
    total_with_email = with_email_rows + guessed_emails_list
    total_combined = total_with_email + no_web_list

    for idx, r in enumerate(total_combined, start=1):
        r['No.'] = idx

    df_out = pd.DataFrame(total_combined, columns=COLUMNS_20)
    df_ready = pd.DataFrame(total_with_email, columns=COLUMNS_20)
    for idx, r in enumerate(df_ready.iterrows(), start=1):
        pass
    df_ready['No.'] = range(1, len(df_ready) + 1)

    # Bước 4: Lưu file và đồng bộ
    target_dirs = [ROOT_DIR, CSDL_DIR, ARCHIVE_DIR]
    for d in target_dirs:
        d.mkdir(parents=True, exist_ok=True)
        df_out.to_csv(d / "DE_AGCY_WEBD_2COL.csv", index=False, encoding="utf-8-sig")
        df_out.to_csv(d / "DE_AGCY_WEBD_1ENR.csv", index=False, encoding="utf-8-sig")
        df_ready.to_csv(d / "DE_AGCY_WEBD_ONLY_EMAILS_READY.csv", index=False, encoding="utf-8-sig")

    print("\n" + "=" * 80)
    print("🏆 KẾT QUẢ ĐOÁN MAIL VÀ CẬP NHẬT HOÀN TẤT!")
    print(f"  - Doanh nghiệp có Email ban đầu   : {len(with_email_df):,}")
    print(f"  - Doanh nghiệp đoán Email mới     : +{len(guessed_emails_list):,} ({top_prefix}@{'{domain}'})")
    print(f"  - TỔNG CỘNG DOANH NGHIỆP CÓ EMAIL : {len(df_ready):,} / {len(df_out):,} ({len(df_ready)*100/len(df_out):.2f}%)")
    print(f"  - Doanh nghiệp chưa có web/email  : {len(no_web_list):,}")
    print(f"  - Vị trí Email trên file CSV      : 100% nằm ở {len(df_ready):,} dòng đầu tiên!")
    print(f"  - Đồng bộ tự động sang            : csdl_mlt/ & archive/de_germany/")
    print("=" * 80 + "\n")


if __name__ == "__main__":
    run_prefix_stats_and_guessing()

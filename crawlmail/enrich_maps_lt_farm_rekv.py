# -*- coding: utf-8 -*-
"""
HỆ THỐNG LÀM GIÀU DỮ LIỆU NÔNG NGHIỆP LITVA REKVIZITAI BẰNG GOOGLE MAPS (LT_FARM_REKV)
=====================================================================================
Dataset nguồn: LT_FARM_REKV_2COL.csv (1,743 doanh nghiệp nông nghiệp & dịch vụ nông nghiệp)
Đầu ra chuẩn (Rule 10):
  - LT_FARM_REKV_1ENR.csv (Master làm giàu đầy đủ thông tin)
  - LT_FARM_REKV_2COL.csv (Chuẩn Cold Mail 20 cột, 100% email lên đầu)
  - LT_FARM_REKV_ONLY_EMAILS_READY.csv (Chỉ gồm các hàng có email, sẵn sàng gửi ngay)

Tuân thủ nghiêm ngặt chuẩn mực kỹ thuật Antigravity & GEMINI.md:
- Skill enrich-maps: So khớp tên thông minh & nghiêm ngặt (Smart & Strict Name Matching)
- Skill crawl-mail: Ưu tiên link DOM thực tế (Priority 10), giải mã Cloudflare XOR, lọc %20
- Rule 1: CSV UTF-8 with BOM (utf-8-sig) ONLY. Tuyệt đối không dùng Excel.
- Rule 2: Số điện thoại Litva luôn có nháy đơn (') ở đầu (+370...).
- Rule 3: Chấm điểm email B2B, giữ duy nhất 1 email tối ưu, ĐẨY 100% CTY CÓ EMAIL LÊN ĐẦU.
- Rule 4: Chế độ trình duyệt trực quan (headless=False, viewport 1280x800) để theo dõi và xử lý Captcha.
- Rule 5: Lưu tăng dần (Incremental Auto-Save) và Checkpoint cache JSON (100% Resume).
- Rule 8: File launcher .bat thuần ASCII, không dấu tiếng Việt, không dùng ký tự '&' trần.
- Rule 9: Cung cấp đầy đủ câu lệnh Terminal cho người dùng IDE (PowerShell, CMD, Python).
- Rule 10: Tên file cố định chuẩn 17 ký tự (LT_FARM_REKV_1ENR.csv / LT_FARM_REKV_2COL.csv).
- Rule 11: So khớp tên chuẩn hóa NFKD Unicode, loại bỏ pháp nhân UAB, MB, ŽŪB, AB, VšĮ, IĮ, VĮ, KB...
- Rule 12: Loại trừ 100% danh sách đen vĩnh viễn (Scandi Standard, Biliarta, Daigre).
- Tự động đồng bộ sang csdl_mlt/ và archive/lt_lithuania/.
"""

import os
import sys
import re
import ssl
import json
import time
import shutil
import asyncio
import argparse
import unicodedata
import urllib.parse
import urllib.request
import warnings
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
from playwright.async_api import async_playwright

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

# UTF-8 output cho Windows Terminal
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent

DEFAULT_INPUT_CSV = ROOT_DIR / "LT_FARM_REKV_2COL.csv"
if not DEFAULT_INPUT_CSV.exists():
    DEFAULT_INPUT_CSV = ROOT_DIR / "LT_FARM_REKV_0RAW.csv"

OUTPUT_1ENR_PATH = ROOT_DIR / "LT_FARM_REKV_1ENR.csv"
OUTPUT_1ENR_CSDL = ROOT_DIR / "csdl_mlt" / "LT_FARM_REKV_1ENR.csv"
OUTPUT_1ENR_ARCH = ROOT_DIR / "archive" / "lt_lithuania" / "LT_FARM_REKV_1ENR.csv"

OUTPUT_2COL_PATH = ROOT_DIR / "LT_FARM_REKV_2COL.csv"
OUTPUT_2COL_CSDL = ROOT_DIR / "csdl_mlt" / "LT_FARM_REKV_2COL.csv"
OUTPUT_2COL_ARCH = ROOT_DIR / "archive" / "lt_lithuania" / "LT_FARM_REKV_2COL.csv"

OUTPUT_READY_PATH = ROOT_DIR / "LT_FARM_REKV_ONLY_EMAILS_READY.csv"
OUTPUT_READY_CSDL = ROOT_DIR / "csdl_mlt" / "LT_FARM_REKV_ONLY_EMAILS_READY.csv"
OUTPUT_READY_ARCH = ROOT_DIR / "archive" / "lt_lithuania" / "LT_FARM_REKV_ONLY_EMAILS_READY.csv"

CACHE_PATH = ROOT_DIR / "crawlmail" / "cache_enrich_maps_lt_farm_rekv.json"

# Caches kế thừa có thể dùng để nạp trước
RELATED_CACHES = [
    ROOT_DIR / "crawlmail" / "cache_enrich_maps_lt_farm.json",
    ROOT_DIR / "crawlmail" / "cache_scraper_rekvizitai_farm.json",
]

# ----------------------------------------------------------------------
# NETWORK & SSL SETUP
# ----------------------------------------------------------------------
ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "lt-LT,lt;q=0.9,en-US;q=0.8,en;q=0.7",
}

BLACKLIST_DOMAINS = [
    'facebook.com', 'instagram.com', 'linkedin.com', 'youtube.com', 'twitter.com', 'x.com',
    'google.com', 'maps.google.com', 'yellowpages', 'proff.no', 'brreg.no',
    'litorg.cc', 'litorg.com',
    'statyba.lt', 'info.lt', 'visalietuva.lt', 'imones.lt', 'rekvizitai.vz.lt', 'rekvizitai.lt',
    'b2lithuania.com', 'cvbankas.lt', 'cvonline.lt', 'wikipedia.org', 'delfi.lt', '15min.lt', 'lrt.lt',
    'okredo.com', 'scamvn.com', 'sentry.io', 'wixpress.com', 'scoris.lt', 'infoin.lt', 'cr.lt',
    'creditinfo.lt', 'verslas.lt', 'madeinvilnius.lt', 'lrytas.lt', 'alfa.lt', 'tv3.lt',
    'registrucentras.lt', 'vmi.lt', 'sodra.lt', '1551.lt', 'tax.lt', 'firmavis.com',
    'infoplius.lt', 'business-baltics.com', 'imoniukatalogai.lt', '1588.lt',
]

JUNK_EMAIL_DOMAINS = {
    'example.com', 'example.org', 'domain.com', 'email.com', 'sentry.io', 'wixpress.com', 'wix.com',
    'wordpress.com', 'squarespace.com', 'weebly.com', 'godaddy.com', 'bootstrapmade.com',
    'templatemonster.com', 'themeforest.net', 'schema.org', 'litorg.cc', 'litorg.com',
    'info.lt', 'rekvizitai.vz.lt', 'visalietuva.lt', 'imones.lt',
}

JUNK_PREFIXES = {
    'youremail', 'your-email', 'your_email', 'yourname', 'yourcompany', 'someone',
    'nobody', 'john.doe', 'johndoe', 'jane.doe', 'username', 'sample', 'demo',
    'no-reply', 'noreply', 'donotreply', 'privacy', 'gdpr', 'abuse', 'security',
    'mailer-daemon', 'sentry',
}

PERMANENT_BLACKLIST_COMPANIES = [
    'scandi standard', 'scandi-standard', 'scandi standart',
    'biliarta',
    'daigre', 'daigre'
]

COLUMNS_20 = [
    'No.', 'Công ty', 'Chức danh', 'Người liên hệ', 'SĐT', 'Liên Hệ',
    'Email', 'Liên Hệ mail', 'Địa chỉ', 'Lương', 'Ngày đăng', 'Hạn tuyển',
    'Check gửi', 'Last Subject', 'Last Body HTML', 'Trạng thái Reply',
    'Lần Follow-up', 'Ngày Follow-up gần nhất', 'Mailbox đã dùng', 'Category'
]

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}$")
INVALID_EXTS = ('.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.css', '.js', '.pdf', '.zip', '.rar')

LT_PRIORITY_KEYWORDS = [
    'kontakt', 'contact', 'kontaktai', 'susisiek', 'apie', 'about',
    'karjer', 'darb', 'rekvizit', 'vadov', 'komanda', 'paslaugos'
]

LT_GUESS_SUBPATHS = [
    '/kontaktai', '/kontaktai/', '/kontaktai.html', '/kontaktai.php',
    '/apie-mus', '/apie-mus/', '/apie-mus.html',
    '/contacts', '/contact', '/contact-us', '/about-us', '/karjera'
]


def clean_text(val) -> str:
    """Normalize text, replace non-breaking spaces and strip excess whitespace."""
    if val is None or pd.isna(val):
        return ""
    text = str(val)
    for bad in ("\u00a0", "\xa0", "&nbsp;", "\u200b", "\ufeff"):
        text = text.replace(bad, " ")
    return re.sub(r"\s+", " ", text).strip()


def is_blacklisted_company(name: str) -> bool:
    """Rule 12: Permanent company blacklist exclusion with Unicode NFKD accent folding."""
    if not name:
        return False
    norm = unicodedata.normalize('NFKD', str(name)).lower()
    clean = ''.join(c for c in norm if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST_COMPANIES)


def clean_phone_lt(phone_str: str) -> str:
    """Normalize Lithuanian phone numbers and prefix with apostrophe (Rule 2)."""
    if not phone_str or str(phone_str).lower() == 'nan':
        return ""
    raw = str(phone_str).strip().lstrip("'")
    digits = re.sub(r"[^\d+]", "", raw)
    if not digits:
        return ""
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    elif digits.startswith("8") and len(digits) == 9:
        digits = "+370" + digits[1:]
    elif digits.startswith("6") and len(digits) == 8:
        digits = "+370" + digits
    elif digits.startswith("370") and not digits.startswith("+"):
        digits = "+" + digits
    elif not digits.startswith("+"):
        digits = "+" + digits

    if digits.startswith("+370") and len(digits) == 12:
        return f"'{digits[:4]} {digits[4:5]} {digits[5:8]} {digits[8:]}"
    elif digits.startswith("+370") and len(digits) == 11:
        return f"'{digits[:4]} {digits[4:6]} {digits[6:9]} {digits[9:]}"
    return f"'{digits}"


def clean_email(email_str: str) -> str:
    """Sanitize email, remove URL encoding, %20, non-breaking spaces, and filter junk."""
    if not email_str or str(email_str).lower() == 'nan':
        return ""
    s = urllib.parse.unquote(str(email_str)).strip().lower()
    for bad in ("\u00a0", "\xa0", "&nbsp;", "%20", "\u200b", "\ufeff", " "):
        s = s.replace(bad, "")
    if s.startswith("20") and "@" in s and not s.startswith("202"):
        s = s[2:]
    s = s.strip(".,;:'\"<>[]()")
    if "@" not in s or "." not in s.split("@")[-1]:
        return ""
    if any(s.startswith(p) for p in JUNK_PREFIXES):
        return ""
    domain = s.split("@")[-1]
    if any(d in domain for d in JUNK_EMAIL_DOMAINS):
        return ""
    if any(s.endswith(ext) for ext in INVALID_EXTS):
        return ""
    if not EMAIL_REGEX.match(s):
        return ""
    return s


def normalize_text_core(name: str) -> str:
    """
    Chuẩn hóa tên cốt lõi theo quy chuẩn Skill enrich-maps:
    - Unicode NFKD khử dấu đa ngôn ngữ (ė->e, ų->u, š->s, ž->z...).
    - Cắt bỏ phần dịch tiếng Anh trong ngoặc (English translation in brackets).
    - Cắt bỏ các loại hình pháp nhân Litva: UAB, MB, ŽŪB, AB, VšĮ, IĮ, VĮ, KB...
    - Làm sạch triệt để dấu câu và khoảng trắng.
    """
    if not name:
        return ""
    norm = unicodedata.normalize('NFKD', str(name))
    clean = ''.join(c for c in norm if not unicodedata.combining(c)).lower()
    clean = re.sub(r'\(.*?\)|\[.*?\]', ' ', clean)
    legal_forms = [
        r'\buab\b', r'\bmb\b', r'\bzub\b', r'\bžūb\b', r'\bab\b', r'\bvšį\b', r'\bvsi\b',
        r'\biį\b', r'\bii\b', r'\bvį\b', r'\bvi\b', r'\bkb\b', r'\bstatyba\b', r'\bapdaila\b',
    ]
    for lf in legal_forms:
        clean = re.sub(lf, ' ', clean, flags=re.IGNORECASE)
    clean = re.sub(r'["\',.\-_/\\:+]', ' ', clean)
    clean = re.sub(r'\s+', ' ', clean).strip()
    return clean


def is_valid_name_match(source_name: str, candidate_name: str) -> tuple[bool, str]:
    """
    Thuật toán so khớp tên thông minh & nghiêm ngặt (Smart & Strict Name Matcher)
    Tuân thủ quy chuẩn Skill enrich-maps:
    1. So khớp chính xác sau chuẩn hóa NFKD
    2. So khớp sau khi tách phần chú thích trong ngoặc
    3. So khớp theo dấu phân cách chuẩn (-, –, |, /, :, ,)
    """
    if not source_name or not candidate_name:
        return False, "Empty names"
    src_core = normalize_text_core(source_name)
    cand_core = normalize_text_core(candidate_name)

    if not src_core or not cand_core:
        return False, "Empty cores after normalization"

    if src_core == cand_core:
        return True, "Exact match"

    src_words = set(src_core.split())
    cand_words = set(cand_core.split())

    if len(src_words) == 1 and len(cand_words) == 1:
        w1, w2 = list(src_words)[0], list(cand_words)[0]
        if w1 == w2:
            return True, "Single word exact"
        return False, "Single word mismatch"

    # Candidate contains source core as distinct phrase or bracket variant
    if src_core in cand_core:
        cand_norm = unicodedata.normalize('NFKD', str(candidate_name)).lower()
        cand_clean = ''.join(c for c in cand_norm if not unicodedata.combining(c))
        parts = [p.strip() for p in re.split(r'[-–—|/:,]', cand_clean) if p.strip()]
        for p in parts:
            if normalize_text_core(p) == src_core:
                return True, "Delimiter branch match"

        # Check bracketed parts
        brackets = re.findall(r'\((.*?)\)|\[(.*?)\]', cand_clean)
        for b_tup in brackets:
            b_txt = b_tup[0] or b_tup[1]
            if normalize_text_core(b_txt) == src_core:
                return True, "Bracket match"

    # High token overlap for multi-word company names (>= 80%)
    if len(src_words) >= 2 and src_words.issubset(cand_words):
        return True, "Word subset match"

    return False, "No match"


def is_valid_website(url: str) -> bool:
    """Kiểm tra URL hợp lệ và loại bỏ mạng xã hội / sàn danh bạ / rekvizitai."""
    if not url or not isinstance(url, str):
        return False
    u = url.strip().lower()
    if not (u.startswith('http://') or u.startswith('https://')):
        return False
    try:
        parsed = urllib.parse.urlparse(u)
        domain = parsed.netloc.lower()
        if not domain or '.' not in domain or len(domain) < 4:
            return False
        if any(b in domain for b in BLACKLIST_DOMAINS):
            return False
        if any(parsed.path.lower().endswith(ext) for ext in INVALID_EXTS):
            return False
        return True
    except Exception:
        return False


def decode_cf(code: str) -> str:
    """Giải mã Cloudflare Email Protection XOR obfuscation."""
    try:
        r = int(code[:2], 16)
        return ''.join([chr(int(code[i:i+2], 16) ^ r) for i in range(2, len(code), 2)])
    except Exception:
        return ""


def score_email_b2b(email: str, domain: str = "") -> int:
    """
    Chấm điểm email tối ưu cho B2B Manpower Agency (Litva) theo Rule 3:
    - Trùng domain (+50đ)
    - Tuyển dụng / Việc làm (+50đ)
    - Ban Giám đốc / Lãnh đạo (+45đ)
    - Cổng liên hệ chính thức / Info (+40đ)
    - Đích danh cá nhân domain riêng (+25đ)
    - Webmail (+10đ)
    - Kỹ thuật / Kế toán (+5đ)
    - Mail rác / Template = 0đ
    """
    clean_em = clean_email(email)
    if not clean_em:
        return 0

    user, em_domain = clean_em.split("@", 1)
    score = 0

    if domain and (domain in em_domain or em_domain in domain):
        score += 50

    hr_kw = ['darbas', 'idarinimas', 'praca', 'kariera', 'hr', 'personalas', 'personalne', 'jobs', 'recruitment', 'career']
    if any(k in user for k in hr_kw):
        return score + 50

    exec_kw = ['direktor', 'vadov', 'vedenie', 'konatel', 'ceo', 'president', 'savinink', 'manager', 'sales', 'komercija', 'verslas']
    if any(k in user for k in exec_kw):
        return score + 45

    official_kw = ['info', 'kontakt', 'kontaktai', 'contact', 'office', 'biuras', 'administracija', 'bendra']
    if any(k in user for k in official_kw):
        return score + 40

    free_webmails = ['gmail.com', 'yahoo.com', 'hotmail.com', 'outlook.com', 'inbox.lt', 'mail.ru', 'seznam.cz', 'zoznam.sk']
    if any(fw in em_domain for fw in free_webmails):
        return score + 10

    if '.' in user or len(user) > 3:
        return score + 25

    return score + 5


def crawl_website_for_email_sync(site_url: str) -> str:
    """
    Quét website đa tầng theo Skill crawl-mail:
    - Ưu tiên 1: Link thẻ <a> thực tế trên DOM (Priority 10).
    - Ưu tiên 2: Fallback đường dẫn đoán mò (Priority 2).
    - Giải mã Cloudflare data-cfemail, lọc %20, chọn email điểm cao nhất.
    """
    if not is_valid_website(site_url):
        return ""

    try:
        parsed = urllib.parse.urlparse(site_url)
        domain = parsed.netloc.replace("www.", "").lower()
        root = f"{parsed.scheme}://{parsed.netloc}"
    except Exception:
        return ""

    found_emails = set()

    def fetch_page(url_str: str) -> str:
        try:
            req = urllib.request.Request(url_str, headers=HEADERS)
            with urllib.request.urlopen(req, context=ctx, timeout=7) as resp:
                raw = resp.read()
                try:
                    return raw.decode("utf-8", errors="replace")
                except Exception:
                    return raw.decode("latin-1", errors="replace")
        except Exception:
            return ""

    # 1. Quét trang chủ
    home_html = fetch_page(site_url)
    if not home_html and not site_url.endswith("/"):
        home_html = fetch_page(site_url + "/")

    contact_links = []
    if home_html:
        # Mailto links
        for m in re.findall(r'href=["\']mailto:([^"?\'>]+)', home_html, re.I):
            em = clean_email(m.split("?")[0])
            if em:
                found_emails.add(em)

        # Cloudflare protection
        for cf in re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', home_html):
            em = clean_email(decode_cf(cf))
            if em:
                found_emails.add(em)

        # Regex fallback
        for raw in re.findall(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}\b", home_html):
            em = clean_email(raw)
            if em:
                found_emails.add(em)

        # Priority 1: Lấy các liên kết thực tế trên DOM (Priority 10)
        try:
            soup = BeautifulSoup(home_html, "html.parser")
            for a in soup.find_all("a", href=True):
                h = a["href"].strip()
                txt = a.get_text().strip().lower()
                h_low = h.lower()
                if any(k in h_low or k in txt for k in LT_PRIORITY_KEYWORDS):
                    full = urllib.parse.urljoin(site_url, h)
                    parsed_full = urllib.parse.urlparse(full)
                    if domain in parsed_full.netloc.lower() and full not in contact_links and "#" not in h:
                        if not any(full.lower().endswith(ext) for ext in INVALID_EXTS):
                            contact_links.append(full)
        except Exception:
            pass

    # Quét tối đa 4 subpage thực tế
    for sub in contact_links[:4]:
        sub_html = fetch_page(sub)
        if not sub_html:
            continue
        for m in re.findall(r'href=["\']mailto:([^"?\'>]+)', sub_html, re.I):
            em = clean_email(m.split("?")[0])
            if em:
                found_emails.add(em)
        for cf in re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', sub_html):
            em = clean_email(decode_cf(cf))
            if em:
                found_emails.add(em)
        for raw in re.findall(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}\b", sub_html):
            em = clean_email(raw)
            if em:
                found_emails.add(em)

        if found_emails and any(score_email_b2b(e, domain) >= 60 for e in found_emails):
            break

    # Priority 2: Fallback subpaths nếu chưa tìm thấy email
    if not found_emails:
        for gp in LT_GUESS_SUBPATHS[:4]:
            guess_url = urllib.parse.urljoin(root, gp)
            if guess_url in contact_links:
                continue
            g_html = fetch_page(guess_url)
            if not g_html:
                continue
            for m in re.findall(r'href=["\']mailto:([^"?\'>]+)', g_html, re.I):
                em = clean_email(m.split("?")[0])
                if em:
                    found_emails.add(em)
            for cf in re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', g_html):
                em = clean_email(decode_cf(cf))
                if em:
                    found_emails.add(em)
            for raw in re.findall(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}\b", g_html):
                em = clean_email(raw)
                if em:
                    found_emails.add(em)
            if found_emails:
                break

    if not found_emails:
        return ""

    best_email = max(found_emails, key=lambda e: score_email_b2b(e, domain))
    return best_email


def save_and_reorder(df: pd.DataFrame) -> int:
    """
    Lưu tiến trình và xuất file chuẩn 2COL Cold Mail CSV và 1ENR Master.
    - Loại bỏ triệt để danh sách đen vĩnh viễn Rule 12.
    - Sắp xếp 100% doanh nghiệp CÓ EMAIL lên đầu (with_email + without_email).
    - Chuẩn hóa số điện thoại có nháy đơn (') ở đầu.
    """
    df_out = df.copy()

    # Rule 12 Filter
    comp_col = 'Công ty' if 'Công ty' in df_out.columns else ('Cong ty' if 'Cong ty' in df_out.columns else 'Company_Name')
    if comp_col in df_out.columns:
        df_out = df_out[~df_out[comp_col].apply(is_blacklisted_company)].reset_index(drop=True)

    phone_col = 'SĐT' if 'SĐT' in df_out.columns else 'SDT'
    email_col = 'Email' if 'Email' in df_out.columns else 'email'

    df_out[phone_col] = df_out[phone_col].apply(clean_phone_lt)
    df_out[email_col] = df_out[email_col].apply(clean_email)

    has_em = df_out[df_out[email_col] != ''].copy()
    no_em = df_out[df_out[email_col] == ''].copy()

    # ĐẨY 100% CÔNG TY CÓ EMAIL LÊN ĐẦU
    df_sorted = pd.concat([has_em, no_em], ignore_index=True)
    df_sorted['No.'] = list(range(1, len(df_sorted) + 1))

    # 1. Xuất file Master 1ENR
    target_dirs = [ROOT_DIR, ROOT_DIR / "csdl_mlt", ROOT_DIR / "archive" / "lt_lithuania"]
    for d in target_dirs:
        d.mkdir(parents=True, exist_ok=True)
        try:
            df_sorted.to_csv(d / "LT_FARM_REKV_1ENR.csv", index=False, encoding='utf-8-sig')
        except Exception as e:
            print(f"[WARN] Failed writing 1ENR to {d}: {e}")

    # 2. Xuất file Cold Mail 20 cột (2COL)
    coldmail_rows = []
    for _, r in df_sorted.iterrows():
        comp_name = str(r.get(comp_col, '')).strip()
        manager = str(r.get('Người liên hệ', '') or r.get('Nguoi_Quan_Ly', '')).strip()
        title = str(r.get('Chức danh', '')).strip()
        if not title:
            title = 'Vadovas / Direktorius' if manager else 'Vadovas'

        web_val = str(r.get('Liên Hệ', '') or r.get('Website', '')).strip()
        email_val = str(r.get(email_col, '')).strip()
        phone_val = clean_phone_lt(r.get(phone_col, ''))

        addr_val = str(r.get('Địa chỉ', '') or r.get('Dia chi', '')).strip()
        if not addr_val:
            loc = str(r.get('City', '')).strip()
            addr_val = f"{loc}, Lithuania" if loc else "Lithuania"

        wage_val = str(r.get('Lương', '') or r.get('Doanh_Thu', '')).strip()
        founded_val = str(r.get('Ngày đăng', '') or r.get('Nam_Thanh_Lap', '')).strip()
        deadline_val = str(r.get('Hạn tuyển', '') or r.get('So_Nhan_Vien', '')).strip()
        cat_val = str(r.get('Category', 'Agriculture & Farming services')).strip()

        coldmail_rows.append({
            'No.': r.get('No.', ''),
            'Công ty': comp_name,
            'Chức danh': title,
            'Người liên hệ': manager,
            'SĐT': phone_val,
            'Liên Hệ': web_val,
            'Email': email_val,
            'Liên Hệ mail': f"mailto:{email_val}" if email_val else web_val,
            'Địa chỉ': addr_val,
            'Lương': wage_val,
            'Ngày đăng': founded_val,
            'Hạn tuyển': deadline_val,
            'Check gửi': 'Chưa gửi',
            'Last Subject': '',
            'Last Body HTML': '',
            'Trạng thái Reply': '',
            'Lần Follow-up': '',
            'Ngày Follow-up gần nhất': '',
            'Mailbox đã dùng': '',
            'Category': cat_val
        })

    df_2col = pd.DataFrame(coldmail_rows, columns=COLUMNS_20)
    for d in target_dirs:
        try:
            df_2col.to_csv(d / "LT_FARM_REKV_2COL.csv", index=False, encoding='utf-8-sig')
        except Exception as e:
            print(f"[WARN] Failed writing 2COL to {d}: {e}")

    # 3. Xuất file chỉ gồm các dòng có Email
    df_ready = df_2col[df_2col['Email'] != ''].copy()
    for d in target_dirs:
        try:
            df_ready.to_csv(d / "LT_FARM_REKV_ONLY_EMAILS_READY.csv", index=False, encoding='utf-8-sig')
        except Exception as e:
            print(f"[WARN] Failed writing READY to {d}: {e}")

    return len(has_em)


# ----------------------------------------------------------------------
# MAIN ENRICHMENT PIPELINE
# ----------------------------------------------------------------------
async def run_enrichment(input_csv=None, headless=False, limit=None, start_idx=0, skip_phase1=False, phase1_only=False):
    target_input = Path(input_csv) if input_csv else DEFAULT_INPUT_CSV
    print("=" * 80)
    print("🌾  GOOGLE MAPS ENRICHMENT - LITHUANIAN AGRICULTURE REKVIZITAI (LT_FARM_REKV)")
    print(f"    Target Input: {target_input.name}")
    print(f"    Master 1ENR : LT_FARM_REKV_1ENR.csv")
    print(f"    Cold Mail   : LT_FARM_REKV_2COL.csv (20 columns)")
    print(f"    Only Emails : LT_FARM_REKV_ONLY_EMAILS_READY.csv")
    print(f"    Cache File  : {CACHE_PATH.name}")
    print(f"    Browser     : {'HEADLESS' if headless else 'VISUAL (Headless=False, 1280x800)'}")
    if limit:
        print(f"    Limit Count : {limit}")
    if skip_phase1:
        print("    Mode        : SKIP PHASE 1 (Direct to Google Maps)")
    elif phase1_only:
        print("    Mode        : PHASE 1 ONLY (Fast Website Crawl)")
    print("=" * 80 + "\n")

    if not target_input.exists():
        print(f"[ERROR] Target file '{target_input}' not found!")
        return

    # Check if 1ENR already exists for resume
    target_read_path = target_input
    if OUTPUT_1ENR_PATH.exists():
        try:
            df_enr = pd.read_csv(OUTPUT_1ENR_PATH, encoding='utf-8-sig', dtype=str)
            df_in = pd.read_csv(target_input, encoding='utf-8-sig', dtype=str)
            if len(df_enr) >= len(df_in):
                target_read_path = OUTPUT_1ENR_PATH
        except Exception:
            pass

    print(f"[*] Reading source dataset from: {target_read_path.name}")
    df = pd.read_csv(target_read_path, encoding='utf-8-sig', dtype=str).fillna('')

    comp_col = 'Công ty' if 'Công ty' in df.columns else ('Cong ty' if 'Cong ty' in df.columns else 'Company_Name')
    phone_col = 'SĐT' if 'SĐT' in df.columns else 'SDT'
    email_col = 'Email' if 'Email' in df.columns else 'email'
    web_col = 'Liên Hệ' if 'Liên Hệ' in df.columns else ('Website' if 'Website' in df.columns else 'website')
    addr_col = 'Địa chỉ' if 'Địa chỉ' in df.columns else ('Dia chi' if 'Dia chi' in df.columns else 'Address')
    code_col = 'Company_Code' if 'Company_Code' in df.columns else ''

    for col in [web_col, email_col, phone_col]:
        if col not in df.columns:
            df[col] = ''

    # 1. Load Primary Cache
    cache = {}
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    if CACHE_PATH.exists():
        try:
            with open(CACHE_PATH, 'r', encoding='utf-8') as f:
                cache = json.load(f)
            print(f"[*] Loaded {len(cache):,} cached records from {CACHE_PATH.name}")
        except Exception as e:
            print(f"[WARN] Could not load cache: {e}")

    # 2. Pre-fill from related caches if not present
    for rc in RELATED_CACHES:
        if rc.exists():
            try:
                with open(rc, 'r', encoding='utf-8') as f:
                    rdata = json.load(f)
                loaded_rel = 0
                for k, v in rdata.items():
                    if isinstance(v, dict) and (v.get('Email') or v.get('email')):
                        clean_k = normalize_text_core(k)
                        if clean_k and clean_k not in cache:
                            cache[clean_k] = {
                                'Web': v.get('Web') or v.get('Website') or '',
                                'Phone': v.get('Phone') or v.get('SDT') or '',
                                'Email': v.get('Email') or v.get('email') or '',
                            }
                            loaded_rel += 1
                if loaded_rel > 0:
                    print(f"[*] Pre-filled {loaded_rel:,} known records from {rc.name}")
            except Exception:
                pass

    # Synchronize dataframe with existing cache
    initial_emails = 0
    for idx, row in df.iterrows():
        comp = str(row[comp_col]).strip()
        code = str(row.get(code_col, '')).strip() if code_col else ''
        k = code if code else normalize_text_core(comp)
        em = clean_email(str(row[email_col]).strip())

        if em:
            initial_emails += 1
            if k not in cache or not cache[k].get('Email'):
                cache[k] = {
                    'Web': str(row.get(web_col, '')),
                    'Phone': str(row.get(phone_col, '')),
                    'Email': em
                }
        elif k in cache:
            c = cache[k]
            if c.get('Email'):
                df.at[idx, email_col] = c['Email']
                df.at[idx, 'Liên Hệ mail'] = f"mailto:{c['Email']}"
                initial_emails += 1
            if c.get('Web') and not is_valid_website(str(df.at[idx, web_col])):
                df.at[idx, web_col] = c['Web']
                df.at[idx, 'Liên Hệ'] = c['Web']
            if c.get('Phone') and not df.at[idx, phone_col]:
                df.at[idx, phone_col] = c['Phone']

    print(f"[*] Initial valid email count: {initial_emails:,} / {len(df):,}")

    # =========================================================================
    # PHASE 1: FAST DIRECT WEBSITE CRAWL (Bỏ qua Google Maps nếu đã có Web)
    # =========================================================================
    if not skip_phase1:
        print("\n" + "=" * 80)
        print("⚡ PHASE 1: QUÉT TRỰC TIẾP EMAIL TỪ CÁC WEBSITE ĐÃ CÓ")
        print("=" * 80)

        phase1_targets = []
        for idx, row in df.iterrows():
            comp = str(row[comp_col]).strip()
            if is_blacklisted_company(comp):
                continue
            em = clean_email(str(row[email_col]).strip())
            target_w = str(row[web_col]).strip()
            if not em and is_valid_website(target_w):
                phase1_targets.append((idx, comp, target_w))

        print(f"[*] Found {len(phase1_targets):,} companies with valid Website but missing Email.")
        if limit:
            phase1_targets = phase1_targets[:limit]
            print(f"[*] Limiting Phase 1 targets to: {len(phase1_targets)}")

        p1_found = 0
        for p1_i, (idx, comp, web_url) in enumerate(phase1_targets, start=1):
            code = str(df.at[idx, code_col]).strip() if code_col else ''
            k = code if code else normalize_text_core(comp)

            found_em = crawl_website_for_email_sync(web_url)
            if found_em:
                df.at[idx, email_col] = found_em
                df.at[idx, 'Liên Hệ mail'] = f"mailto:{found_em}"
                p1_found += 1
                cache[k] = {'Web': web_url, 'Phone': str(df.at[idx, phone_col]), 'Email': found_em}
                print(f"[{p1_i:03d}/{len(phase1_targets):03d}] [+] {comp[:26]:26} -> EMAIL: {found_em}")
            else:
                cache[k] = {'Web': web_url, 'Phone': str(df.at[idx, phone_col]), 'Email': ''}
                print(f"[{p1_i:03d}/{len(phase1_targets):03d}] [-] {comp[:26]:26} -> Không thấy mail trên web")

            if p1_i % 10 == 0:
                with open(CACHE_PATH, 'w', encoding='utf-8') as f:
                    json.dump(cache, f, ensure_ascii=False, indent=2)

        if p1_found > 0:
            with open(CACHE_PATH, 'w', encoding='utf-8') as f:
                json.dump(cache, f, ensure_ascii=False, indent=2)
            cur_emails = save_and_reorder(df)
            print(f"\n[✔] HOÀN TẤT PHASE 1: Tìm thêm được +{p1_found} email! Tổng hiện tại: {cur_emails:,}\n")

    if phase1_only:
        print("[*] Phase 1 only requested. Exiting.")
        save_and_reorder(df)
        return

    # =========================================================================
    # PHASE 2: VISUAL GOOGLE MAPS SEARCH & ENRICHMENT
    # =========================================================================
    print("=" * 80)
    print("🗺️ PHASE 2: TÌM KIẾM & LÀM GIÀU QUA GOOGLE MAPS (SMART & STRICT MATCH)")
    print("=" * 80)

    pending_indices = []
    for idx, row in df.iterrows():
        comp = str(row[comp_col]).strip()
        if is_blacklisted_company(comp):
            continue
        em = clean_email(str(row[email_col]).strip())
        code = str(row.get(code_col, '')).strip() if code_col else ''
        k = code if code else normalize_text_core(comp)

        if not em and (k not in cache or (k in cache and not cache[k].get('Email') and cache[k].get('Status') != 'NoMatch')):
            pending_indices.append(idx)

    if start_idx > 0:
        pending_indices = [i for i in pending_indices if i >= start_idx]
    if limit:
        pending_indices = pending_indices[:limit]

    print(f"[*] Total rows: {len(df):,} | Already with Email: {len(df) - len(pending_indices):,} | Pending Maps: {len(pending_indices):,}")

    if not pending_indices:
        print("[+] 100% of companies already have email or are cached!")
        final_cnt = save_and_reorder(df)
        print(f"[+] Final valid email count: {final_cnt}")
        return

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=headless,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ]
        )
        context = await browser.new_context(
            viewport={'width': 1280, 'height': 800},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            locale="lt-LT"
        )
        await context.add_cookies([
            {'name': 'SOCS', 'value': 'CAESEwgDEgk2OTQ0NTgyODQaAmVuIAEaBgiA_LyaBg', 'domain': '.google.com', 'path': '/'}
        ])
        page = await context.new_page()

        processed = 0
        newly_found = 0

        for idx in pending_indices:
            row = df.loc[idx]
            comp = str(row[comp_col]).strip()
            if is_blacklisted_company(comp):
                continue

            addr = str(row.get(addr_col, '')).strip()
            code = str(row.get(code_col, '')).strip() if code_col else ''
            cache_key = code if code else normalize_text_core(comp)

            processed += 1
            query = f"{comp} {addr} Lietuva".strip() if addr else f"{comp} Lietuva"
            search_url = f"https://www.google.com/maps/search/{urllib.parse.quote_plus(query)}"

            try:
                await page.goto(search_url, wait_until='domcontentloaded', timeout=16000)
                await page.wait_for_timeout(1800)

                matched = False
                # List of place results
                items = await page.query_selector_all('a[href*="/maps/place/"]')
                if items:
                    for itm in items[:3]:
                        aria = await itm.get_attribute("aria-label")
                        if not aria:
                            t_el = await itm.query_selector('div.fontHeadlineSmall')
                            aria = await t_el.inner_text() if t_el else ""
                        is_m, _ = is_valid_name_match(comp, aria)
                        if is_m:
                            matched = True
                            await itm.click()
                            await page.wait_for_timeout(2000)
                            break
                else:
                    h1 = await page.query_selector('h1.DUwDvf')
                    if h1:
                        title_txt = await h1.inner_text()
                        is_m, _ = is_valid_name_match(comp, title_txt)
                        if is_m:
                            matched = True

                if matched:
                    # Check if permanently closed
                    closed_el = await page.query_selector('span:has-text("Permanently closed"), span:has-text("Visam laikui uždaryta")')
                    if closed_el:
                        print(f"[{processed:03d}/{len(pending_indices)}] [x] Permanently Closed: {comp}")
                        cache[cache_key] = {'Email': '', 'Status': 'Closed'}
                        continue

                    # Website extraction
                    g_web = ""
                    w_btn = await page.query_selector('a[data-item-id="authority"], a[aria-label*="website"], a[aria-label*="svetainė"]')
                    if w_btn:
                        href = await w_btn.get_attribute('href')
                        if is_valid_website(href):
                            g_web = href

                    # Phone extraction
                    g_phone = ""
                    p_btn = await page.query_selector('button[data-item-id*="phone:tel:"]')
                    if p_btn:
                        p_attr = await p_btn.get_attribute('data-item-id')
                        if p_attr:
                            g_phone = clean_phone_lt(p_attr.replace('phone:tel:', ''))

                    if g_web and not is_valid_website(str(df.at[idx, web_col])):
                        df.at[idx, web_col] = g_web
                        df.at[idx, 'Liên Hệ'] = g_web

                    if g_phone and not df.at[idx, phone_col]:
                        df.at[idx, phone_col] = g_phone

                    found_em = ""
                    target_w = g_web or str(df.at[idx, web_col])
                    if is_valid_website(target_w):
                        found_em = crawl_website_for_email_sync(target_w)

                    if found_em:
                        df.at[idx, email_col] = found_em
                        df.at[idx, 'Liên Hệ mail'] = f"mailto:{found_em}"
                        newly_found += 1
                        print(f"[{processed:03d}/{len(pending_indices)}] [+] {comp[:24]:24} | Tel: {g_phone:15} | Email: {found_em}")
                    elif g_phone or g_web:
                        print(f"[{processed:03d}/{len(pending_indices)}] [~] {comp[:24]:24} | Tel: {g_phone:15} | Web: {target_w[:25]}")
                    else:
                        print(f"[{processed:03d}/{len(pending_indices)}] [-] {comp[:24]:24} | Maps matched, no contacts")

                    cache[cache_key] = {'Web': target_w, 'Phone': g_phone, 'Email': found_em}
                else:
                    print(f"[{processed:03d}/{len(pending_indices)}] [-] NO MAPS MATCH: {comp}")
                    cache[cache_key] = {'Web': '', 'Phone': '', 'Email': '', 'Status': 'NoMatch'}

            except Exception as e:
                cache[cache_key] = {'Email': '', 'Error': str(e)}

            if processed % 5 == 0:
                with open(CACHE_PATH, 'w', encoding='utf-8') as f:
                    json.dump(cache, f, ensure_ascii=False, indent=2)
                cur_emails = save_and_reorder(df)
                print(f"    [*] Checkpoint saved ({processed}/{len(pending_indices)} | Current valid emails: {cur_emails:,})")

        await browser.close()

    with open(CACHE_PATH, 'w', encoding='utf-8') as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    final_emails = save_and_reorder(df)

    print("\n" + "=" * 80)
    print("🏆  HOÀN TẤT LÀM GIÀU DỮ LIỆU NÔNG NGHIỆP LITVA REKVIZITAI QUA GOOGLE MAPS!")
    print(f"  Tổng số DN xử lý          : {processed:,}")
    print(f"  Số email mới tìm thấy     : +{newly_found:,}")
    print(f"  Tổng số công ty có Email  : {final_emails:,} / {len(df):,} ({final_emails/max(1, len(df))*100:.1f}%)")
    print(f"  File Master 1ENR          : LT_FARM_REKV_1ENR.csv")
    print(f"  File Cold Mail 2COL       : LT_FARM_REKV_2COL.csv")
    print(f"  File chỉ có Email READY   : LT_FARM_REKV_ONLY_EMAILS_READY.csv")
    print(f"  Tự động đồng bộ sang      : csdl_mlt/ và archive/lt_lithuania/")
    print("=" * 80 + "\n")


def main():
    parser = argparse.ArgumentParser(description="Enrich LT_FARM_REKV_2COL using Google Maps and Official Websites")
    parser.add_argument("--input", default=None, help="Path to input CSV (default: LT_FARM_REKV_2COL.csv)")
    parser.add_argument("--headless", action="store_true", help="Run browser in headless mode (default: False)")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of companies to enrich")
    parser.add_argument("--start", type=int, default=0, help="Start index (default: 0)")
    parser.add_argument("--skip-phase1", action="store_true", help="Skip direct website crawl, go directly to Maps")
    parser.add_argument("--phase1-only", action="store_true", help="Only run direct website crawl without Maps")
    args = parser.parse_args()

    asyncio.run(
        run_enrichment(
            input_csv=args.input,
            headless=args.headless,
            limit=args.limit,
            start_idx=args.start,
            skip_phase1=args.skip_phase1,
            phase1_only=args.phase1_only,
        )
    )


if __name__ == "__main__":
    main()

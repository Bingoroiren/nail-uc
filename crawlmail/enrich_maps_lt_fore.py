# -*- coding: utf-8 -*-
"""
HỆ THỐNG LÀM GIÀU DỮ LIỆU LÂM NGHIỆP & KHAI THÁC GỖ LITVA BẰNG GOOGLE MAPS (LT_FORE_GMAP)
========================================================================================
Dataset nguồn: LT_FORE_INLT_2COL.csv (hoặc LT_FORE_LTOR_2COL.csv - NACE 02)
Đầu ra chuẩn: LT_FORE_GMAP_1ENR.csv, LT_FORE_GMAP_2COL.csv, LT_FORE_GMAP_ONLY_EMAILS_READY.csv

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
- Rule 10: Tên file cố định chuẩn 17 ký tự (LT_FORE_GMAP_1ENR.csv / LT_FORE_GMAP_2COL.csv).
- Rule 11: So khớp tên chuẩn hóa NFKD Unicode, loại bỏ pháp nhân VĮ, UAB, MB, AB, Miškų urėdija...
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

# ----------------------------------------------------------------------
# PATH CONSTANTS (Rule 10: 17 characters fixed)
# ----------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent.parent

DEFAULT_INPUT_CSV = ROOT_DIR / "LT_FORE_INLT_2COL.csv"
if not DEFAULT_INPUT_CSV.exists():
    DEFAULT_INPUT_CSV = ROOT_DIR / "LT_FORE_LTOR_2COL.csv"

OUTPUT_1ENR_PATH = ROOT_DIR / "LT_FORE_GMAP_1ENR.csv"
OUTPUT_1ENR_CSDL = ROOT_DIR / "csdl_mlt" / "LT_FORE_GMAP_1ENR.csv"
OUTPUT_2COL_PATH = ROOT_DIR / "LT_FORE_GMAP_2COL.csv"
OUTPUT_2COL_CSDL = ROOT_DIR / "csdl_mlt" / "LT_FORE_GMAP_2COL.csv"
OUTPUT_2COL_ARCH = ROOT_DIR / "archive" / "lt_lithuania" / "LT_FORE_GMAP_2COL.csv"
OUTPUT_READY_PATH = ROOT_DIR / "LT_FORE_GMAP_ONLY_EMAILS_READY.csv"

CACHE_PATH = ROOT_DIR / "crawlmail" / "cache_enrich_maps_lt_fore.json"
DOMAIN_CACHE_FILE = ROOT_DIR / "crawlmail" / "cache_domain_contacts_lt.json"
ARCHIVE_DIR = ROOT_DIR / "archive" / "lt_lithuania"
CSDL_DIR = ROOT_DIR / "csdl_mlt"

# ----------------------------------------------------------------------
# NETWORK & SSL SETUP
# ----------------------------------------------------------------------
ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
    'Accept-Language': 'lt-LT,lt;q=0.9,en-US;q=0.8,en;q=0.7',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8'
}

EMAIL_REGEX = re.compile(r'\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}\b')
INVALID_EXTS = ('.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.css', '.js', '.pdf', '.woff', '.woff2', '.ico', '.mp4')

# ----------------------------------------------------------------------
# BLACKLISTS & FILTERING (Rule 12 & Aggregators)
# ----------------------------------------------------------------------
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
    'imoniugidas.lt', 'imoniubaze.lt', 'versloakcija.lt', 'expo.lt', 'ltkatalogas.lt',
    'cvmarket.lt', 'rekv.lt', 'lovejob.lt', 'tinklalapiai.lt'
]

PERMANENT_BLACKLIST_COMPANIES = [
    'scandi standard', 'scandi-standard', 'scandi standart',
    'biliarta', 'daigre'
]

JUNK_EMAIL_DOMAINS = set(BLACKLIST_DOMAINS) | {
    'example.com', 'domain.com', 'yourdomain.com', 'yourcompany.com',
    'company.com', 'website.com', 'site.com', 'pavyzdys.lt', 'imone.lt', 'email.com', 'mail.com'
}

SYSTEM_USERNAMES = {
    'noreply', 'no-reply', 'donotreply', 'privacy', 'terms', 'cookies', 'gdpr',
    'abuse', 'security', 'webmaster', 'sentry', 'mailer-daemon', 'test', 'example',
    'hostmaster', 'postmaster', 'root', 'dataprivacy', 'datenschutz'
}

TEMPLATE_USERNAMES = {
    'youremail', 'your-email', 'your_email', 'your.email',
    'yourname', 'your-name', 'your_name', 'your.name',
    'yourcompany', 'myemail', 'myname', 'username', 'user', 'name',
    'sample', 'demo', 'test', 'testing', 'placeholder', 'someone', 'nobody',
    'john.doe', 'johndoe', 'jane.doe', 'janedoe'
}

LT_PRIORITY_KEYWORDS = [
    'kontaktai', 'kontakt', 'apie', 'karjera', 'darbas', 'rekvizitai',
    'susisiekite', 'administracija', 'prekyba', 'pardavimai', 'gamyba',
    'miskininkyste', 'mediena', 'contact', 'contacts', 'about', 'career', 'jobs'
]

LT_GUESS_SUBPATHS = [
    '/kontaktai', '/kontaktai/', '/kontaktai.html', '/kontaktai.php',
    '/lt/kontaktai', '/en/contacts',
    '/apie-mus', '/apie-mus/', '/apie-mus.html',
    '/karjera', '/karjera/', '/darbas',
    '/rekvizitai', '/susisiekite',
    '/contact', '/contacts', '/contact-us', '/about', '/about-us'
]

COLDMAIL_COLUMNS = [
    'No.', 'Công ty', 'Chức danh', 'Người liên hệ', 'SĐT', 'Liên Hệ',
    'Email', 'Liên Hệ mail', 'Địa chỉ', 'Lương', 'Ngày đăng', 'Hạn tuyển',
    'Check gửi', 'Last Subject', 'Last Body HTML', 'Trạng thái Reply',
    'Lần Follow-up', 'Ngày Follow-up gần nhất', 'Mailbox đã dùng', 'Category'
]


# ----------------------------------------------------------------------
# HELPER FUNCTIONS: NORMALIZATION & STRICT MATCHING (Rule 11 & Rule 12)
# ----------------------------------------------------------------------
def is_blacklisted_company(name: str) -> bool:
    """Rule 12: Permanent company blacklist exclusion."""
    if not name:
        return False
    n = unicodedata.normalize('NFKD', str(name)).lower()
    n_clean = ''.join(c for c in n if not unicodedata.combining(c))
    return any(b in n_clean for b in PERMANENT_BLACKLIST_COMPANIES)


def normalize_text_core(text: str) -> str:
    """Khử dấu Unicode NFKD, loại bỏ pháp nhân Litva và làm sạch dấu câu (Rule 11)."""
    if not text:
        return ""
    n = unicodedata.normalize('NFKD', str(text)).lower()
    n_clean = ''.join(c for c in n if not unicodedata.combining(c))
    n_clean = re.sub(r'["\'„“”«»]', '', n_clean)

    # Loại bỏ legal forms và trade keywords lâm nghiệp Litva
    legal_forms = [
        'valstybes imone', 'viesoji istaiga', 'individuali imone', 'zemes ukio bendrove',
        'kooperatine bendrove', 'vi', 'uab', 'mb', 'ab', 'vsi', 'ii', 'zub', 'zuk', 'kb',
        'kub', 'tub', 'misku uredija', 'misko ruosos darbai', 'mediena'
    ]
    for lf in legal_forms:
        n_clean = re.sub(rf'\b{re.escape(lf)}\b', ' ', n_clean)

    n_clean = re.sub(r'[,.\-_/|]+', ' ', n_clean)
    return re.sub(r'\s+', ' ', n_clean).strip()


def is_valid_name_match(query_name: str, candidate_name: str) -> tuple[bool, str]:
    """Smart & Strict Name Matcher theo Rule 11 GEMINI.md."""
    if not query_name or not candidate_name:
        return False, "EMPTY"

    q_norm = normalize_text_core(query_name)
    c_norm = normalize_text_core(candidate_name)

    if not q_norm or not c_norm:
        return False, "EMPTY_AFTER_CLEAN"

    # 1. Khớp tuyệt đối sau chuẩn hóa
    if q_norm == c_norm:
        return True, "EXACT"

    # 2. Khớp sau khi loại bỏ phần chú thích trong ngoặc () hoặc []
    c_nobrackets = re.sub(r'\(.*?\)|\[.*?\]', '', str(candidate_name))
    c_nobrackets_norm = normalize_text_core(c_nobrackets)
    if q_norm == c_nobrackets_norm:
        return True, "BRACKET_MATCH"

    # 3. Khớp theo dấu phân cách chuẩn (- – — | / : ,)
    raw_cand_nfkd = ''.join(c for c in unicodedata.normalize('NFKD', str(candidate_name)).lower() if not unicodedata.combining(c))
    parts = [normalize_text_core(p) for p in re.split(r'[-–—|/:,]', raw_cand_nfkd) if normalize_text_core(p)]
    if any(p == q_norm for p in parts):
        return True, "DELIMITER_MATCH"

    # 4. Token Overlap an toàn cho tên dài (>= 2 từ)
    q_tokens = [t for t in q_norm.split() if len(t) > 2]
    c_tokens = [t for t in c_norm.split() if len(t) > 2]
    if len(q_tokens) >= 2 and len(c_tokens) >= 2:
        if q_tokens == c_tokens:
            return True, "TOKEN_MATCH"
        if ' '.join(q_tokens) in ' '.join(c_tokens) and len(c_tokens) <= len(q_tokens) + 2:
            return True, "SUBSTRING_TOKEN_MATCH"

    # 5. Khớp chuỗi con an toàn nếu từ khóa đủ dài >= 5 ký tự
    if len(q_norm) >= 5 and (q_norm in c_norm or c_norm in q_norm or q_norm in c_nobrackets_norm):
        return True, "SUBSTRING_MATCH"

    return False, "NO_MATCH"


def clean_phone_lt(raw_phone: str) -> str:
    """Chuẩn hóa số điện thoại Litva theo chuẩn Rule 2: có nháy đơn (') ở đầu (+370...)."""
    if not raw_phone or str(raw_phone).strip() in ['', 'None', 'nan']:
        return ''
    s = urllib.parse.unquote(str(raw_phone)).strip()
    s = re.sub(r'^tel:\s*', '', s, flags=re.I)
    for bad in ['\u00a0', '\xa0', '&nbsp;', '%20', '\u200b', '\u200e', '\u200f', '\ufeff']:
        s = s.replace(bad, ' ')
    s = s.lstrip("'").strip()
    digits = re.sub(r'[^0-9]', '', s)
    if not digits:
        return ''

    if digits.startswith('370'):
        if len(digits) != 11:
            return ''
    elif digits.startswith('8') and len(digits) == 9:
        digits = '370' + digits[1:]
    elif digits.startswith('0') and (len(digits) == 9 or len(digits) == 10):
        digits = '370' + digits[-8:]
    elif len(digits) == 8:
        digits = '370' + digits
    else:
        return ''

    if digits.startswith('370') and len(digits) == 11:
        if digits[3] == '6':
            return f"'+370 {digits[3:6]} {digits[6:]}"
        elif digits[3] == '5':
            return f"'+370 {digits[3]} {digits[4:7]} {digits[7:]}"
        else:
            return f"'+370 {digits[3:5]} {digits[5:8]} {digits[8:]}"

    return ''


def is_valid_website(url: str) -> bool:
    """Kiểm tra URL hợp lệ và loại bỏ mạng xã hội / sàn danh bạ."""
    if not url or not isinstance(url, str):
        return False
    u = url.strip().lower()
    if not (u.startswith('http://') or u.startswith('https://')):
        return False
    parsed = urllib.parse.urlparse(u)
    domain = parsed.netloc.lower().replace('www.', '')
    if not domain or '.' not in domain:
        return False
    if any(b in domain for b in BLACKLIST_DOMAINS):
        return False
    if any(ext in parsed.path.lower() for ext in INVALID_EXTS):
        return False
    return True


def clean_email(email: str) -> str:
    """Làm sạch ký tự ẩn (%20, non-breaking space) và loại bỏ email template."""
    if not email or not isinstance(email, str):
        return ""
    em = urllib.parse.unquote(str(email).strip())
    for bad in ['\u00a0', '\xa0', '&nbsp;', '%20', '\u200b', '\u200e', '\u200f', '\ufeff', '\u202f', '\u3000']:
        em = em.replace(bad, '')
    em = re.sub(r'^mailto:\s*', '', em, flags=re.I)
    em = re.sub(r'\s+', '', em)
    em = em.strip(" .,;:\"'<>[](){}\\/")
    if re.match(r'^20[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', em) and not em.startswith('202'):
        if re.match(r'^20[a-zA-Z]', em):
            em = em[2:]
    em = em.lower()
    if any(em.endswith(ext) or ext in em for ext in INVALID_EXTS):
        return ""
    if any(x in em for x in ['@2x', '@3x', '@4x']):
        return ""
    if not re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}$', em):
        return ""
    user, domain = em.split('@', 1)
    if domain in JUNK_EMAIL_DOMAINS or any(domain.endswith('.' + d) for d in JUNK_EMAIL_DOMAINS):
        return ""
    if user in SYSTEM_USERNAMES or user in TEMPLATE_USERNAMES:
        return ""
    return em


def decode_cf(code: str) -> str:
    """Giải mã Cloudflare Email Protection XOR Obfuscation."""
    try:
        r = int(code[:2], 16)
        return ''.join([chr(int(code[i:i+2], 16) ^ r) for i in range(2, len(code), 2)])
    except Exception:
        return ""


def fetch_html_stealth(url: str, timeout: float = 3.5) -> str:
    """Fetch website HTML using curl_cffi Chrome 120 TLS impersonation."""
    try:
        from curl_cffi import requests as c_requests
        r = c_requests.get(url, impersonate='chrome120', timeout=(timeout, timeout), verify=False)
        if r.status_code == 200:
            return r.text[:1_000_000]
    except Exception:
        pass
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, context=ctx, timeout=timeout) as r:
            return r.read(1_000_000).decode('utf-8', errors='ignore')
    except Exception:
        pass
    return ""


def extract_advanced_emails_from_html(page_html: str, root_domain: str = "") -> set[str]:
    """Bóc tách email đa tầng chuyên sâu cho website Litva."""
    if not page_html:
        return set()

    found = set()

    # 1. Cloudflare data-cfemail
    for cf_hex in re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', page_html):
        decoded = decode_cf(cf_hex)
        cleansed = clean_email(decoded)
        if cleansed:
            found.add(cleansed)

    # 2. Thẻ mailto
    for m in re.findall(r'href=["\']mailto:([^"?\'\s>]+)', page_html, re.I):
        cleansed = clean_email(m)
        if cleansed:
            found.add(cleansed)

    # 3. HTML entities decode
    text_unescaped = page_html.replace('&#64;', '@').replace('&#x40;', '@').replace('&commat;', '@')

    # 4. Regex chuẩn trên DOM
    for em in EMAIL_REGEX.findall(text_unescaped):
        cleansed = clean_email(em)
        if cleansed:
            found.add(cleansed)

    # 5. Obfuscation regex: "info [eta] domain [taskas] lt" hoặc "info [at] domain.lt"
    obf_matches = re.findall(r'([A-Za-z0-9._%+-]+)\s*(?:\[at\]|\(at\)|\[eta\]|\(eta\)|@)\s*([A-Za-z0-9.-]+\.[A-Za-z]{2,10})', text_unescaped)
    for u, d in obf_matches:
        d_clean = d.replace('[dot]', '.').replace('(dot)', '.').replace('[taskas]', '.').replace('(taskas)', '.').replace(' ', '')
        cleansed = clean_email(f"{u}@{d_clean}")
        if cleansed:
            found.add(cleansed)

    return found


def score_email_b2b_lt(email: str, website_domain: str = "") -> int:
    """Chấm điểm email tuyển dụng B2B lâm nghiệp Litva theo Rule 3."""
    if not email:
        return 0
    em = email.lower()
    if '@' not in em:
        return 0
    user, domain = em.split('@', 1)

    score = 0
    clean_d = re.sub(r'^www\.', '', website_domain.lower()) if website_domain else ""
    if clean_d and (clean_d in domain or domain in clean_d):
        score += 50
    elif domain.endswith('.lt'):
        score += 20

    # 1. Ban giám đốc / Quản lý / Karjera
    if any(k in user for k in ['direktorius', 'vadovas', 'administracija', 'karjera', 'darbas', 'hr']):
        score += 45
    # 2. Liên hệ chính thức / Bộ phận thông tin
    elif any(k in user for k in ['info', 'kontaktai', 'rastine', 'biuras', 'office', 'mediena', 'centras']):
        score += 40
    # 3. Email cá nhân domain riêng
    if '.' in user and score >= 50:
        score += 25
    # 4. Webmail miễn phí (Gmail, Inbox.lt)
    elif any(w in domain for w in ['gmail.com', 'inbox.lt', 'mail.lt']):
        score += 15
    # 5. Kỹ thuật / Kế toán
    elif any(k in user for k in ['buhalterija', 'saskaitos', 'pagalba', 'support']):
        score += 5

    return score


def crawl_site_for_emails(web_url: str) -> str:
    """Cào sâu Website lâm nghiệp tìm Email liên hệ chuẩn tiếng Litva."""
    if not is_valid_website(web_url):
        return ""

    parsed = urllib.parse.urlparse(web_url)
    root_domain = re.sub(r'^www\.', '', parsed.netloc.lower())
    root_url = f"{parsed.scheme}://{parsed.netloc}"

    candidate_emails = set()

    # 1. Fetch Homepage
    home_html = fetch_html_stealth(web_url)
    if not home_html and web_url != root_url:
        home_html = fetch_html_stealth(root_url)

    if home_html:
        found_home = extract_advanced_emails_from_html(home_html, root_domain)
        candidate_emails.update(found_home)

        valid_home = [e for e in candidate_emails if score_email_b2b_lt(e, root_domain) >= 60]
        if valid_home:
            return max(valid_home, key=lambda e: score_email_b2b_lt(e, root_domain))

        # Bóc tách subpages từ DOM
        try:
            soup = BeautifulSoup(home_html, 'html.parser')
            dom_contact_links = []
            for a in soup.find_all('a', href=True):
                h = a['href'].strip()
                h_low = h.lower()
                txt = a.get_text().lower()
                if any(k in h_low or k in txt for k in LT_PRIORITY_KEYWORDS):
                    if '?' in h or '#' in h:
                        continue
                    full = urllib.parse.urljoin(web_url, h)
                    sub_d = urllib.parse.urlparse(full).netloc.lower().replace('www.', '')
                    if any(bad in sub_d for bad in BLACKLIST_DOMAINS):
                        continue
                    brand = root_domain.split('.')[0]
                    is_same_org = (sub_d == root_domain) or sub_d.endswith('.' + root_domain) or (len(brand) >= 3 and brand in sub_d)
                    if not is_same_org:
                        continue
                    if full not in dom_contact_links and not any(full.lower().endswith(ext) for ext in INVALID_EXTS):
                        dom_contact_links.append(full)

            dom_contact_links.sort(key=lambda u: 0 if any(k in u.lower() for k in ['kontakt', 'apie']) else 1)

            for cl in dom_contact_links[:4]:
                chtml = fetch_html_stealth(cl, timeout=2.5)
                if not chtml:
                    continue
                found_sub = extract_advanced_emails_from_html(chtml, root_domain)
                candidate_emails.update(found_sub)
                if candidate_emails and any(score_email_b2b_lt(e, root_domain) >= 50 for e in candidate_emails):
                    break
        except Exception:
            pass

    # 2. Guess paths cơ bản
    if not candidate_emails:
        for gp in [f"{root_url}/kontaktai", f"{root_url}/apie-mus", f"{root_url}/rekvizitai"]:
            ghtml = fetch_html_stealth(gp, timeout=2.0)
            if not ghtml:
                continue
            found_guess = extract_advanced_emails_from_html(ghtml, root_domain)
            candidate_emails.update(found_guess)
            if candidate_emails:
                break

    valid_candidates = [e for e in candidate_emails if score_email_b2b_lt(e, root_domain) > 0]
    return max(valid_candidates, key=lambda e: score_email_b2b_lt(e, root_domain)) if valid_candidates else ""


# ----------------------------------------------------------------------
# INCREMENTAL SAVE & EXPORT PIPELINE
# ----------------------------------------------------------------------
def save_and_reorder(df: pd.DataFrame) -> int:
    """
    Lưu tiến trình và xuất file chuẩn 2COL Cold Mail CSV và 1ENR Master.
    - Loại bỏ triệt để danh sách đen vĩnh viễn Rule 12.
    - Sắp xếp 100% doanh nghiệp CÓ EMAIL lên đầu (with_email + without_email).
    - Chuẩn hóa số điện thoại có nháy đơn (') ở đầu (+370...).
    """
    df_out = df.copy()

    # Rule 12 Filter
    name_col = 'Công ty' if 'Công ty' in df_out.columns else ('Company_Name' if 'Company_Name' in df_out.columns else 'Name')
    if name_col in df_out.columns:
        df_out = df_out[~df_out[name_col].apply(is_blacklisted_company)].reset_index(drop=True)

    phone_col = 'SĐT' if 'SĐT' in df_out.columns else ('Phone' if 'Phone' in df_out.columns else 'phone')
    email_col = 'Email' if 'Email' in df_out.columns else 'email'

    df_out[phone_col] = df_out[phone_col].apply(clean_phone_lt)
    df_out[email_col] = df_out[email_col].apply(clean_email)

    has_em = df_out[df_out[email_col] != ''].copy()
    no_em = df_out[df_out[email_col] == ''].copy()
    df_sorted = pd.concat([has_em, no_em], ignore_index=True)
    df_sorted['No.'] = list(range(1, len(df_sorted) + 1))

    # 1. Xuất file thô hoàn thiện 1ENR
    df_sorted.to_csv(OUTPUT_1ENR_PATH, index=False, encoding='utf-8-sig')
    OUTPUT_1ENR_CSDL.parent.mkdir(parents=True, exist_ok=True)
    df_sorted.to_csv(OUTPUT_1ENR_CSDL, index=False, encoding='utf-8-sig')

    # 2. Xuất file chuẩn Cold Mail 20 cột (2COL)
    coldmail_rows = []
    for _, r in df_sorted.iterrows():
        comp_name = str(r.get(name_col, '')).strip()
        manager = str(r.get('Người liên hệ', '') or r.get('Nguoi quan ly', '')).strip()
        title = str(r.get('Chức danh', '') or r.get('Chuc danh', '')).strip()
        if not title:
            title = 'Direktorius' if manager else 'Vadovas'

        web_val = str(r.get('Liên Hệ', '') or r.get('Website', '')).strip()
        email_val = str(r.get(email_col, '')).strip()
        phone_val = clean_phone_lt(r.get(phone_col, ''))

        addr_val = str(r.get('Địa chỉ', '') or r.get('Full_Address', '') or r.get('address', '')).strip()
        if not addr_val:
            loc = str(r.get('Hạn tuyển', '') or r.get('Location', '') or r.get('Thanh pho', '')).strip()
            addr_val = f"{loc}, Lithuania" if loc else "Lithuania"

        wage_val = str(r.get('Lương', '') or r.get('Average_Wage', '') or r.get('avg_wage', '')).strip()
        founded_val = str(r.get('Ngày đăng', '') or r.get('Fin_Year', '') or r.get('fin_year', '')).strip()
        deadline_val = str(r.get('Hạn tuyển', '') or r.get('Municipality', '') or r.get('Thanh pho', '')).strip()
        cat_val = str(r.get('Category', '') or r.get('Sub_Industry', '') or r.get('sub_industry', '')).strip()
        if not cat_val:
            cat_val = 'Forestry & Logging'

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

    df_2col = pd.DataFrame(coldmail_rows, columns=COLDMAIL_COLUMNS)
    df_2col.to_csv(OUTPUT_2COL_PATH, index=False, encoding='utf-8-sig')
    OUTPUT_2COL_CSDL.parent.mkdir(parents=True, exist_ok=True)
    df_2col.to_csv(OUTPUT_2COL_CSDL, index=False, encoding='utf-8-sig')
    OUTPUT_2COL_ARCH.parent.mkdir(parents=True, exist_ok=True)
    df_2col.to_csv(OUTPUT_2COL_ARCH, index=False, encoding='utf-8-sig')

    # 3. Xuất file rút gọn chỉ chứa các công ty có email
    df_ready = df_2col[df_2col['Email'] != ''].copy()
    df_ready['No.'] = list(range(1, len(df_ready) + 1))
    df_ready.to_csv(OUTPUT_READY_PATH, index=False, encoding='utf-8-sig')

    return len(has_em)


# ----------------------------------------------------------------------
# MAIN ENRICHMENT ENGINE
# ----------------------------------------------------------------------
async def run_enrichment(input_csv=None, headless=False, limit=None, start_idx=0, skip_phase1=False, phase1_only=False):
    target_input = Path(input_csv) if input_csv else DEFAULT_INPUT_CSV
    print("=" * 80)
    print("🌲  GOOGLE MAPS DATA ENRICHMENT - LITHUANIAN FORESTRY & LOGGING (LT_FORE_GMAP)")
    print(f"  Input File  : {target_input}")
    print(f"  Output 1ENR : {OUTPUT_1ENR_PATH.name}")
    print(f"  Output 2COL : {OUTPUT_2COL_PATH.name}")
    print(f"  Only Emails : {OUTPUT_READY_PATH.name}")
    print(f"  Cache File  : {CACHE_PATH.name}")
    print(f"  Browser     : {'HEADLESS' if headless else 'VISUAL (Headless=False, 1280x800)'}")
    if limit:
        print(f"  Limit Count : {limit}")
    if skip_phase1:
        print("  Options     : SKIP PHASE 1 (Direct to Google Maps)")
    elif phase1_only:
        print("  Options     : PHASE 1 ONLY (Fast Website Crawl)")
    print("=" * 80 + "\n")

    if not target_input.exists():
        print(f"[ERROR] Target file '{target_input}' not found!")
        return

    # Check if 1ENR already exists and is from the same or larger dataset for resume, otherwise read input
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

    # Ensure common column names
    name_col = 'Công ty' if 'Công ty' in df.columns else ('Company_Name' if 'Company_Name' in df.columns else 'Name')
    phone_col = 'SĐT' if 'SĐT' in df.columns else ('Phone' if 'Phone' in df.columns else 'phone')
    email_col = 'Email' if 'Email' in df.columns else 'email'
    web_col = 'Liên Hệ' if 'Liên Hệ' in df.columns else ('Website' if 'Website' in df.columns else 'website')
    loc_col = 'Địa chỉ' if 'Địa chỉ' in df.columns else ('Location' if 'Location' in df.columns else 'Address')
    code_col = 'Company_Code' if 'Company_Code' in df.columns else ''

    for col in [web_col, email_col, phone_col]:
        if col not in df.columns:
            df[col] = ''

    # Load cache
    cache = {}
    if CACHE_PATH.exists():
        try:
            with open(CACHE_PATH, 'r', encoding='utf-8') as f:
                cache = json.load(f)
            print(f"[*] Loaded {len(cache)} cached company records from {CACHE_PATH.name}.")
        except Exception as e:
            print(f"[WARN] Could not load cache: {e}")

    # Build memory map of known valid emails from current df
    for idx, row in df.iterrows():
        comp = str(row[name_col]).strip()
        loc = str(row.get(loc_col, '')).strip()
        code = str(row.get(code_col, '')).strip() if code_col else ''
        cache_key = code if code else f"{normalize_text_core(comp)}::{normalize_text_core(loc)}"
        em = clean_email(str(row[email_col]).strip())
        if em and not any(bad in em for bad in BLACKLIST_DOMAINS):
            if cache_key not in cache or not cache[cache_key].get('Email'):
                cache[cache_key] = {
                    'Web': str(row.get(web_col, '')).strip(),
                    'Email': em,
                    'Phone': clean_phone_lt(str(row.get(phone_col, '')).strip())
                }

    # -------------------------------------------------------------
    # PHASE 1: Direct Website Email Crawling for Existing Official URLs
    # -------------------------------------------------------------
    if not skip_phase1:
        print("\n" + "-" * 80)
        print("  PHASE 1: Direct Website Email Crawling for Existing Official URLs")
        print("-" * 80)
        web_candidates = []
        for idx, row in df.iterrows():
            web = str(row.get(web_col, '')).strip()
            em = clean_email(str(row.get(email_col, '')).strip())
            if not em and is_valid_website(web):
                web_candidates.append(idx)

        print(f"[*] Found {len(web_candidates)} companies with official websites pending email crawl...")
        direct_found = 0
        for c_idx in web_candidates:
            row = df.loc[c_idx]
            comp = str(row[name_col]).strip()
            web = str(row.get(web_col, '')).strip()
            code = str(row.get(code_col, '')).strip() if code_col else ''
            loc = str(row.get(loc_col, '')).strip()
            cache_key = code if code else f"{normalize_text_core(comp)}::{normalize_text_core(loc)}"

            if cache_key in cache:
                if cache[cache_key].get('Email'):
                    df.at[c_idx, email_col] = cache[cache_key]['Email']
                continue

            em_found = crawl_site_for_emails(web)
            if em_found:
                df.at[c_idx, email_col] = em_found
                direct_found += 1
                print(f"  [+] DIRECT WEB EMAIL: {comp} -> {em_found} ({web})")
                cache[cache_key] = {
                    'Web': web,
                    'Email': em_found,
                    'Phone': clean_phone_lt(str(row.get(phone_col, '')).strip())
                }
            else:
                if cache_key not in cache:
                    cache[cache_key] = {
                        'Web': web,
                        'Email': '',
                        'Phone': clean_phone_lt(str(row.get(phone_col, '')).strip())
                    }

        if direct_found > 0:
            with open(CACHE_PATH, 'w', encoding='utf-8') as f:
                json.dump(cache, f, ensure_ascii=False, indent=2)
            cnt = save_and_reorder(df)
            print(f"[*] Phase 1 complete: Discovered +{direct_found} emails directly from websites! (Total emails: {cnt})")

        if phase1_only:
            print("\n[+] Phase 1 only requested. Exiting without launching Google Maps.")
            return

    # -------------------------------------------------------------
    # PHASE 2: Google Maps Enrichment for remaining rows missing Email
    # -------------------------------------------------------------
    print("\n" + "-" * 80)
    print("  PHASE 2: Google Maps Search & Enrichment (Visual Chrome 1280x800)")
    print("-" * 80)
    pending_indices = []
    for idx, row in df.iterrows():
        em = clean_email(str(row[email_col]).strip())
        if not em:
            pending_indices.append(idx)

    if start_idx > 0:
        pending_indices = [i for i in pending_indices if i >= start_idx]
    if limit:
        pending_indices = pending_indices[:limit]

    print(f"[*] Total companies: {len(df):,} | Already have Email: {len(df) - len(pending_indices):,} | Needing Maps: {len(pending_indices):,}")

    if not pending_indices:
        print("[+] All companies already have emails!")
        final_cnt = save_and_reorder(df)
        print(f"[+] Final valid email count: {final_cnt}")
        return

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=headless,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--no-sandbox",
                "--js-flags=--max-old-space-size=512"
            ]
        )
        context = await browser.new_context(
            viewport={'width': 1280, 'height': 800},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            locale="lt-LT"
        )
        # Pre-inject Google consent cookie to bypass consent popup
        await context.add_cookies([
            {'name': 'SOCS', 'value': 'CAESEwgDEgk2OTQ0NTgyODQaAmVuIAEaBgiA_LyaBg', 'domain': '.google.com', 'path': '/'}
        ])
        page = await context.new_page()

        processed = 0
        newly_found = 0

        for idx in pending_indices:
            row = df.loc[idx]
            comp = str(row[name_col]).strip()
            loc = str(row.get(loc_col, '')).strip()
            code = str(row.get(code_col, '')).strip() if code_col else ''
            cache_key = code if code else f"{normalize_text_core(comp)}::{normalize_text_core(loc)}"

            processed += 1

            # Check cache first
            if cache_key in cache:
                c = cache[cache_key]
                if c.get('Email'):
                    df.at[idx, email_col] = c['Email']
                if c.get('Web') and not is_valid_website(str(df.at[idx, web_col])):
                    df.at[idx, web_col] = c['Web']
                if c.get('Phone') and not df.at[idx, phone_col]:
                    df.at[idx, phone_col] = c['Phone']
                continue

            # Construct Maps Query
            loc_clean = loc.replace(', Lithuania', '').replace(', Lietuva', '').strip() if loc else ""
            query = f"{comp} {loc_clean} Lietuva".strip() if loc_clean else f"{comp} Lietuva"
            search_url = f"https://www.google.com/maps/search/{urllib.parse.quote_plus(query)}"

            web_url = None
            phone_val = None
            matched = False

            try:
                await page.goto(search_url, wait_until='domcontentloaded', timeout=14000)
                await asyncio.sleep(2.0)

                # Check Captcha or Consent
                if "consent.google.com" in page.url or await page.query_selector("iframe[src*='recaptcha']"):
                    print("\n\a[WARNING] Google Captcha detected! Please solve it on browser window...\n")
                    await asyncio.sleep(15.0)

                # Case A: Multiple place results in sidebar
                items = await page.query_selector_all('a[href*="/maps/place/"]')
                if items:
                    for item in items[:4]:
                        aria_label = await item.get_attribute('aria-label') or ""
                        is_ok, match_type = is_valid_name_match(comp, aria_label)
                        if is_ok:
                            await item.click()
                            await asyncio.sleep(2.0)
                            matched = True
                            break
                else:
                    # Case B: Directly opened place detail view
                    title_elem = await page.query_selector('h1.DUwDvf')
                    if title_elem:
                        title_text = await title_elem.inner_text()
                        is_ok, match_type = is_valid_name_match(comp, title_text)
                        if is_ok:
                            matched = True

                if matched:
                    # Check if permanently closed
                    closed_elem = await page.query_selector('span:has-text("Uždaryta visam laikui"), span:has-text("Permanently closed")')
                    if closed_elem:
                        print(f"  [x] Permanently Closed: {comp}")
                        cache[cache_key] = {'Email': '', 'Status': 'Closed'}
                        continue

                    # Extract Website button
                    web_btn = await page.query_selector('a[data-item-id="authority"], a[aria-label*="Svetainė"], a[aria-label*="Website"]')
                    if web_btn:
                        cand_url = await web_btn.get_attribute('href')
                        if is_valid_website(cand_url):
                            web_url = cand_url

                    # Extract Phone button
                    phone_btn = await page.query_selector('button[data-item-id*="phone:tel:"]')
                    if phone_btn:
                        phone_data = await phone_btn.get_attribute('data-item-id')
                        if phone_data:
                            phone_val = clean_phone_lt(phone_data.replace('phone:tel:', '').strip())
                    if not phone_val:
                        phone_alt = await page.query_selector('button[aria-label*="Telefonas"], button[aria-label*="Phone"]')
                        if phone_alt:
                            p_txt = await phone_alt.inner_text()
                            phone_val = clean_phone_lt(p_txt)

                    # Update row Phone & Web if newly found
                    if phone_val and not df.at[idx, phone_col]:
                        df.at[idx, phone_col] = phone_val

                    if web_url and not is_valid_website(str(df.at[idx, web_col])):
                        df.at[idx, web_col] = web_url

                    # Crawl website if found
                    email_found = ""
                    active_web = web_url if web_url else (str(df.at[idx, web_col]).strip() if is_valid_website(str(df.at[idx, web_col])) else "")
                    if active_web:
                        email_found = crawl_site_for_emails(active_web)

                    if email_found:
                        df.at[idx, email_col] = email_found
                        newly_found += 1
                        print(f"  [+] MAPS ENRICHED: {comp} -> {email_found} | Tel: {phone_val or 'N/A'} | Web: {active_web}")
                    elif phone_val or web_url:
                        print(f"  [~] MAPS ENRICHED (No Email): {comp} -> Tel: {phone_val or 'N/A'} | Web: {web_url or 'N/A'}")
                    else:
                        print(f"  [-] MATCHED (No Contact Info): {comp}")

                    cache[cache_key] = {
                        'Web': active_web,
                        'Email': email_found,
                        'Phone': phone_val or str(df.at[idx, phone_col])
                    }
                else:
                    print(f"  [-] NO MAPS MATCH: {comp}")
                    cache[cache_key] = {
                        'Web': '',
                        'Email': '',
                        'Phone': ''
                    }

            except Exception as e:
                print(f"  [!] Error on '{comp}': {e}")
                cache[cache_key] = {'Email': '', 'Error': str(e)}

            # Incremental checkpoint save every 5 companies (Rule 5)
            if processed % 5 == 0:
                with open(CACHE_PATH, 'w', encoding='utf-8') as f:
                    json.dump(cache, f, ensure_ascii=False, indent=2)
                cur_emails = save_and_reorder(df)
                print(f"    [*] Checkpoint saved ({processed}/{len(pending_indices)} | Current valid emails: {cur_emails})")

        await browser.close()

    # Final Save and Re-order
    with open(CACHE_PATH, 'w', encoding='utf-8') as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    final_emails = save_and_reorder(df)

    print("\n" + "=" * 80)
    print("🏆  HOÀN TẤT LÀM GIÀU DỮ LIỆU LÂM NGHIỆP LITVA QUA GOOGLE MAPS!")
    print(f"  Tổng số DN xử lý          : {processed:,}")
    print(f"  Số Email B2B mới phát hiện : +{newly_found:,}")
    print(f"  Tổng số Email hợp lệ       : {final_emails:,} (Đã đẩy 100% lên các dòng đầu tiên)")
    print(f"  Tệp Master 1ENR            : {OUTPUT_1ENR_PATH.name}")
    print(f"  Tệp ColdMail 2COL          : {OUTPUT_2COL_PATH.name}")
    print(f"  Tệp chỉ Email sẵn sàng     : {OUTPUT_READY_PATH.name}")
    print(f"  Đồng bộ tự động sang       : csdl_mlt/ & archive/lt_lithuania/")
    print("=" * 80 + "\n")


def main():
    parser = argparse.ArgumentParser(description="Google Maps Data Enrichment for Lithuanian Forestry Enterprises")
    parser.add_argument('--input', type=str, default=None, help="Input CSV path (default: LT_FORE_INLT_2COL.csv)")
    parser.add_argument('--headless', action='store_true', help="Run browser in headless mode (default: False)")
    parser.add_argument('--limit', type=int, default=None, help="Limit number of companies to enrich")
    parser.add_argument('--start', type=int, default=0, help="Start row index")
    parser.add_argument('--skip-phase1', action='store_true', help="Skip phase 1 website crawl, jump directly to Maps")
    parser.add_argument('--phase1-only', action='store_true', help="Run only phase 1 (direct website crawl)")

    args = parser.parse_args()
    asyncio.run(run_enrichment(
        input_csv=args.input,
        headless=args.headless,
        limit=args.limit,
        start_idx=args.start,
        skip_phase1=args.skip_phase1,
        phase1_only=args.phase1_only
    ))


if __name__ == '__main__':
    main()

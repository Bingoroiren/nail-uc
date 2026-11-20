# -*- coding: utf-8 -*-
"""
HỆ THỐNG LÀM GIÀU DỮ LIỆU TIỆM NAIL TÂY BAN NHA BẰNG GOOGLE MAPS (ES_NAIL_NFLD)
================================================================================
Tuân thủ toàn bộ quy chuẩn tại GEMINI.md, skill enrich-maps và crawl-mail:
- Rule 1: CSV UTF-8 with BOM (utf-8-sig) ONLY. Tuyệt đối không xuất Excel.
- Rule 2: Số điện thoại Tây Ban Nha luôn có nháy đơn (') ở đầu (+34...).
- Rule 3: Bộ chấm điểm B2B tối ưu tiệm nail, lọc sạch 100% mail rác/template.
          ĐẨY 100% CÔNG TY CÓ EMAIL LÊN ĐẦU DANH SÁCH.
- Rule 4: Chế độ trực quan (headless=False) với viewport 1280x800 để người dùng theo dõi và giải Captcha.
- Rule 5: Lưu tăng dần mỗi 5 dòng và Checkpoint cache JSON cho phép Resume 100%.
- Rule 8: File launcher .bat thuần ASCII, không dùng dấu tiếng Việt, không dùng ký tự '&' trần.
- Rule 9: Cung cấp đầy đủ câu lệnh Terminal cho người dùng IDE (PowerShell, CMD, Python).
- Rule 10: Tên file cố định chuẩn 17 ký tự (ES_NAIL_NFLD_1ENR.csv / ES_NAIL_NFLD_2COL.csv).
- Rule 11: So khớp tên nghiêm ngặt & thông minh (Smart & Strict Name Matcher, NFKD, loại bỏ S.L., S.A., Peluquería...).
- Rule 12: Loại trừ 100% danh sách đen vĩnh viễn (Scandi Standard, Biliarta, Daigre).
- Tự động đồng bộ sang archive/es_spain/ và csdl_mlt/.
"""

import os
import sys
import re
import ssl
import json
import html
import shutil
import argparse
import asyncio
import unicodedata
import urllib.parse
import urllib.request
import warnings
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
from playwright.async_api import async_playwright

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

# UTF-8 Output cho Windows Terminal
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

# ----------------------------------------------------------------------
# PATH CONSTANTS (Rule 10: 17 characters fixed)
# ----------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent.parent

RAW_CSV_PATH = ROOT_DIR / "ES_NAIL_NFLD_0RAW.csv"
ENR1_CSV_PATH = ROOT_DIR / "ES_NAIL_NFLD_1ENR.csv"
COL2_CSV_PATH = ROOT_DIR / "ES_NAIL_NFLD_2COL.csv"
READY_CSV_PATH = ROOT_DIR / "ES_NAIL_NFLD_ONLY_EMAILS_READY.csv"

CACHE_PATH = ROOT_DIR / "crawlmail" / "cache_enrich_maps_es_nail.json"
DOMAIN_CACHE_FILE = ROOT_DIR / "crawlmail" / "cache_domain_contacts_es.json"
ARCHIVE_DIR = ROOT_DIR / "archive" / "es_spain"
CSDL_DIR = ROOT_DIR / "csdl_mlt"

# Rule 12: Permanent Blacklist
PERMANENT_BLACKLIST_COMPANIES = [
    'scandi standard', 'scandi-standard', 'scandi standart',
    'biliarta', 'daigre'
]

COLUMNS_20 = [
    'No.', 'Công ty', 'Chức danh', 'Người liên hệ', 'SĐT', 'Liên Hệ',
    'Email', 'Liên Hệ mail', 'Địa chỉ', 'Lương', 'Ngày đăng', 'Hạn tuyển',
    'Check gửi', 'Last Subject', 'Last Body HTML', 'Trạng thái Reply',
    'Lần Follow-up', 'Ngày Follow-up gần nhất', 'Mailbox đã dùng', 'Category'
]

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
    'Accept-Language': 'es-ES,es;q=0.9,en-US;q=0.8,en;q=0.7',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8'
}

BLACKLIST_DOMAINS = [
    'facebook.com', 'instagram.com', 'linkedin.com', 'youtube.com', 'twitter.com', 'x.com',
    'google.com', 'maps.google.com', 'yellowpages', 'wikipedia.org', 'schema.org',
    'nailsfeed.com', 'dockialabs.com', 'amazon.es', 'amazon.com', 'overturemaps.org',
    'treatwell.es', 'treatwell.com', 'paginasamarillas.es', 'milanuncios.com'
]

JUNK_EMAIL_DOMAINS = {
    'sentry.io', 'wix.com', 'wixpress.com', 'wordpress.com', 'wordpress.org',
    'example.com', 'domain.com', 'email.com', 'yourcompany.com', 'yourdomain.com',
    'schema.org', 'google.com', 'nailsfeed.com', 'dockialabs.com'
}

JUNK_EMAIL_PREFIXES = {
    'youremail', 'your-email', 'yourname', 'yourcompany', 'someone', 'john.doe',
    'user', 'name', 'example', 'domain', 'no-reply', 'noreply', 'donotreply',
    'privacy', 'gdpr', 'abuse', 'webmaster', 'postmaster', 'sample', 'hello'
}

ES_PRIORITY_KEYWORDS = [
    'contacto', 'contact', 'cita', 'reservar', 'pedir-cita', 'sobre-nosotros',
    'quienes-somos', 'aviso-legal', 'donde-estamos', 'ubicacion', 'politica-privacidad'
]

EMAIL_REGEX = re.compile(r'\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}\b')
INVALID_EXTS = ('.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.css', '.js', '.pdf', '.woff', '.woff2', '.ico', '.mp4')

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

domain_contacts_cache = {}
if DOMAIN_CACHE_FILE.exists():
    try:
        with open(DOMAIN_CACHE_FILE, 'r', encoding='utf-8') as f:
            domain_contacts_cache = json.load(f)
    except Exception:
        domain_contacts_cache = {}


# ----------------------------------------------------------------------
# HELPER FUNCTIONS: NORMALIZATION & RULE COMPLIANCE
# ----------------------------------------------------------------------
def is_blacklisted_company(name: str) -> bool:
    """Rule 12: Permanent Blacklist check."""
    if not name:
        return False
    n = unicodedata.normalize('NFKD', str(name)).lower()
    n_clean = ''.join(c for c in n if not unicodedata.combining(c))
    return any(b in n_clean for b in PERMANENT_BLACKLIST_COMPANIES)


def clean_phone_es(raw_phone: str) -> str:
    """Chuẩn hóa số điện thoại Tây Ban Nha theo chuẩn Rule 2: có nháy đơn (') ở đầu (+34...)."""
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

    if digits.startswith('0034'):
        digits = digits[4:]
    elif digits.startswith('34') and len(digits) >= 11:
        digits = digits[2:]

    if len(digits) == 9:
        return f"'+34 {digits[:3]} {digits[3:5]} {digits[5:7]} {digits[7:]}"
    elif len(digits) > 9:
        return f"'+{digits}"
    return f"'+34 {digits}"


def clean_email_es(raw_email: str) -> str:
    """Làm sạch email theo Rule 3: cắt bỏ ký tự ẩn \\xa0, %20, lọc rác."""
    if not raw_email or str(raw_email).strip() in ['', 'None', 'nan']:
        return ''
    em = urllib.parse.unquote(str(raw_email)).strip().lower()
    for bad in ['\u00a0', '\xa0', '&nbsp;', '%20', '\u200b', '\u200e', '\u200f', '\ufeff', ' ']:
        em = em.replace(bad, '')
    if em.startswith('20') and '@' in em and not em.startswith('202'):
        em = em[2:]
    em = em.strip(".,;:'\"<>[]()")
    if '@' not in em or '.' not in em.split('@')[-1]:
        return ''
    user, dom = em.split('@', 1)
    if user in JUNK_EMAIL_PREFIXES:
        return ''
    if any(jd in dom for jd in JUNK_EMAIL_DOMAINS):
        return ''
    if any(em.endswith(ext) for ext in INVALID_EXTS):
        return ''
    if not EMAIL_REGEX.match(em):
        return ''
    return em


def score_email_b2b_es(email: str, website_domain: str = "", city: str = "") -> int:
    """
    Chấm điểm email salon làm đẹp B2B theo chuẩn Rule 3 (Tây Ban Nha):
    - Trùng domain website (+50đ)
    - Quản lý / Chủ salon / Dirección (+45đ)
    - Đặt lịch / Liên hệ / Cita / Contacto / Info (+40đ)
    - Trùng tên salon hoặc tên thành phố (+35đ)
    - Email cá nhân theo domain riêng (+25đ)
    - Webmail miễn phí (Gmail, Hotmail, Outlook - phổ biến cho tiệm nail nhỏ) (+15đ)
    - Kỹ thuật / Hỗ trợ (+5đ)
    """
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
    elif domain.endswith('.es'):
        score += 20

    # 1. Ban Quản lý / Chủ salon / Dirección
    if any(k in user for k in ['gerencia', 'direccion', 'director', 'admin', 'propietaria', 'encargada']):
        score += 45
    # 2. Đặt lịch / Cổng liên hệ chính thức
    elif any(k in user for k in ['cita', 'reserva', 'contacto', 'contact', 'info', 'hola', 'salon', 'unas', 'nails']):
        score += 40
    # 3. Trùng thành phố (vd: valencia@... hoặc madrid@...)
    if city:
        c_city = re.sub(r'[^a-z0-9]', '', unicodedata.normalize('NFKD', city).lower())
        if len(c_city) >= 4 and c_city in user:
            score += 35
    # 4. Email cá nhân domain riêng
    if '.' in user and score >= 50:
        score += 25
    # 5. Webmail miễn phí (Cực kỳ phổ biến tại Tây Ban Nha cho tiệm nail)
    elif any(w in domain for w in ['gmail.com', 'hotmail.com', 'yahoo.es', 'outlook.es', 'outlook.com', 'icloud.com']):
        score += 15
    # 6. Kỹ thuật / Support
    elif any(k in user for k in ['support', 'soporte', 'webmaster']):
        score += 5

    return score


def normalize_text_core(s: str) -> str:
    """Khử dấu Unicode NFKD, loại bỏ pháp nhân Tây Ban Nha và làm sạch dấu câu (Rule 11)."""
    if not s:
        return ""
    s_norm = unicodedata.normalize('NFKD', str(s))
    s_norm = ''.join(c for c in s_norm if not unicodedata.combining(c)).lower()
    s_norm = re.sub(r'["\'„“”«»]', '', s_norm)

    # Loại bỏ legal forms và trade keywords Tây Ban Nha
    legal_forms = [
        's.l.u.', 's.l.', 'slu', 'sl', 's.a.u.', 's.a.', 'sau', 'sa',
        'c.b.', 'cb', 's.c.p.', 'scp', 's.c.', 'sc',
        'salon de unas', 'salon de manucura', 'estudio de unas',
        'centro de estetica', 'peluqueria y estetica', 'peluqueria',
        'nail salon', 'nails & beauty', 'nail studio', 'beauty salon'
    ]
    for lf in legal_forms:
        s_norm = re.sub(rf'\b{re.escape(lf)}\b', ' ', s_norm)

    s_norm = re.sub(r'^[,.\-_/|\s]+|[,.\-_/|\s]+$', '', s_norm)
    s_norm = re.sub(r'\s+', ' ', s_norm).strip()
    return s_norm


def is_valid_name_match(query_name: str, candidate_name: str) -> tuple[bool, str]:
    """Smart & Strict Name Matcher theo Rule 11 GEMINI.md."""
    if not query_name or not candidate_name:
        return False, "EMPTY"

    q_clean = normalize_text_core(query_name)
    c_clean = normalize_text_core(candidate_name)

    if not q_clean or not c_clean:
        return False, "EMPTY_AFTER_CLEAN"

    # 1. Khớp tuyệt đối sau làm sạch
    if q_clean == c_clean:
        return True, "EXACT"

    # 2. Bỏ phần dịch/chú thích trong ngoặc đơn/vuông của Google Maps (vd: "Nail salon")
    c_nobrackets = re.sub(r'\(.*?\)|\[.*?\]', '', candidate_name)
    c_nobrackets_clean = normalize_text_core(c_nobrackets)
    if q_clean == c_nobrackets_clean:
        return True, "BRACKET_MATCH"

    # 3. Dấu ngăn cách phân tách (-, |, /, :)
    parts = [normalize_text_core(p) for p in re.split(r'[-–—|/:,]', candidate_name) if p.strip()]
    if any(p == q_clean for p in parts if p):
        return True, "DELIMITER_MATCH"

    # 4. Khớp chuỗi con an toàn (nếu từ khóa đủ dài >= 5 ký tự)
    if len(q_clean) >= 5 and (q_clean in c_clean or c_clean in q_clean or q_clean in c_nobrackets_clean or c_nobrackets_clean in q_clean):
        return True, "SUBSTRING_MATCH"

    return False, "NO_MATCH"


def decode_cf(cf_hex: str) -> str:
    """Decode Cloudflare XOR data-cfemail."""
    try:
        r = int(cf_hex[:2], 16)
        return ''.join([chr(int(cf_hex[i:i+2], 16) ^ r) for i in range(2, len(cf_hex), 2)])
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
    """Bóc tách email đa tầng chuyên sâu cho website tiếng Tây Ban Nha."""
    if not page_html:
        return set()

    found = set()

    # 1. Decode Cloudflare data-cfemail
    cf_matches = re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', page_html)
    for cf_hex in cf_matches:
        decoded = decode_cf(cf_hex)
        cleansed = clean_email_es(decoded)
        if cleansed:
            found.add(cleansed)

    # 2. Thẻ mailto
    mailto_matches = re.findall(r'href=["\']mailto:([^"?\'\s>]+)', page_html, re.I)
    for m in mailto_matches:
        cleansed = clean_email_es(m)
        if cleansed:
            found.add(cleansed)

    # 3. HTML entities decode
    text_unescaped = html.unescape(page_html)
    text_unescaped = text_unescaped.replace('&#64;', '@').replace('&#x40;', '@').replace('&commat;', '@')

    # 4. Regex chuẩn trên DOM
    for em in EMAIL_REGEX.findall(text_unescaped):
        cleansed = clean_email_es(em)
        if cleansed:
            found.add(cleansed)

    # 5. Obfuscation regex: "nombre [at] dominio [dot] com"
    obf_matches = re.findall(r'([A-Za-z0-9._%+-]+)\s*(?:\[at\]|\(at\)|@)\s*([A-Za-z0-9.-]+\.[A-Za-z]{2,10})', text_unescaped)
    for u, d in obf_matches:
        d_clean = d.replace('[dot]', '.').replace('(dot)', '.').replace(' ', '')
        cleansed = clean_email_es(f"{u}@{d_clean}")
        if cleansed:
            found.add(cleansed)

    return found


def crawl_site_for_emails(web_url: str, city: str = "") -> str:
    """Cào sâu Website tiệm nail tìm Email liên hệ chuẩn tiếng Tây Ban Nha."""
    if not web_url or not isinstance(web_url, str):
        return ""
    web_url = web_url.strip()
    if not web_url.startswith('http'):
        web_url = f"https://{web_url}"
    if any(bad in web_url.lower() for bad in BLACKLIST_DOMAINS):
        return ""

    parsed = urllib.parse.urlparse(web_url)
    root_domain = re.sub(r'^www\.', '', parsed.netloc.lower())
    root_url = f"{parsed.scheme}://{parsed.netloc}"

    if root_domain in domain_contacts_cache and domain_contacts_cache[root_domain].get('email'):
        return domain_contacts_cache[root_domain]['email']

    candidate_emails = set()
    fb_links = []

    # 1. Fetch Homepage
    home_html = fetch_html_stealth(web_url)
    if not home_html and web_url != root_url:
        home_html = fetch_html_stealth(root_url)

    if home_html:
        found_home = extract_advanced_emails_from_html(home_html, root_domain)
        candidate_emails.update(found_home)

        valid_home = [e for e in candidate_emails if score_email_b2b_es(e, root_domain, city) >= 60]
        if valid_home:
            best_home = max(valid_home, key=lambda e: score_email_b2b_es(e, root_domain, city))
            domain_contacts_cache[root_domain] = {'email': best_home}
            return best_home

        # Bóc tách subpages & Facebook links từ DOM
        try:
            soup = BeautifulSoup(home_html, 'html.parser')
            dom_contact_links = []
            for a in soup.find_all('a', href=True):
                h = a['href'].strip()
                h_low = h.lower()
                txt = a.get_text().lower()
                if 'facebook.com/' in h_low and not any(bad in h_low for bad in ['sharer', 'share.php', 'plugins']):
                    if h not in fb_links:
                        fb_links.append(h)
                if any(k in h_low or k in txt for k in ES_PRIORITY_KEYWORDS):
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

            dom_contact_links.sort(key=lambda u: 0 if any(k in u.lower() for k in ['contacto', 'cita', 'reservar']) else 1)

            for cl in dom_contact_links[:4]:
                chtml = fetch_html_stealth(cl, timeout=2.5)
                if not chtml:
                    continue
                found_sub = extract_advanced_emails_from_html(chtml, root_domain)
                candidate_emails.update(found_sub)
                if candidate_emails and any(score_email_b2b_es(e, root_domain) >= 50 for e in candidate_emails):
                    break
        except Exception:
            pass

    # 2. Guess paths cơ bản
    if not candidate_emails:
        for gp in [f"{root_url}/contacto", f"{root_url}/contacto.html", f"{root_url}/aviso-legal"]:
            ghtml = fetch_html_stealth(gp, timeout=2.0)
            if not ghtml:
                continue
            found_guess = extract_advanced_emails_from_html(ghtml, root_domain)
            candidate_emails.update(found_guess)
            if candidate_emails:
                break

    # 3. Facebook Fallback
    if not candidate_emails and fb_links:
        for fbl in fb_links[:1]:
            fb_html = fetch_html_stealth(fbl, timeout=3.0)
            if fb_html:
                found_fb = extract_advanced_emails_from_html(fb_html, root_domain)
                candidate_emails.update(found_fb)

    valid_candidates = [e for e in candidate_emails if score_email_b2b_es(e, root_domain, city) > 0]
    best_final = max(valid_candidates, key=lambda e: score_email_b2b_es(e, root_domain, city)) if valid_candidates else ""
    if best_final:
        domain_contacts_cache[root_domain] = {'email': best_final}
    return best_final


def crawl_facebook_bio_email(fb_url: str) -> str:
    """Bóc tách email từ Facebook Fanpage Bio bằng Googlebot User-Agent."""
    if not fb_url or 'facebook.com' not in fb_url.lower():
        return ""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx_fb = browser.new_context(
                user_agent="Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
                viewport={'width': 1280, 'height': 800}
            )
            page = ctx_fb.new_page()
            page.goto(fb_url, timeout=18000, wait_until='networkidle')
            page.wait_for_timeout(2000)
            body_text = page.locator("body").inner_text()
            html_content = page.content()
            browser.close()

            emails = EMAIL_REGEX.findall(body_text + " " + html_content)
            clean = [clean_email_es(e) for e in emails if clean_email_es(e) and 'facebook' not in e and 'sentry' not in e]
            if clean:
                return clean[0]
    except Exception:
        pass
    return ""


# ----------------------------------------------------------------------
# INCREMENTAL SAVE & EXPORT PIPELINE
# ----------------------------------------------------------------------
def save_and_reorder_files(df: pd.DataFrame, output_0raw: Path, output_1enr: Path, output_2col: Path, output_ready: Path) -> int:
    """
    Xuất file 0RAW, 1ENR, 2COL và ONLY_EMAILS_READY chuẩn Rule 1, 2, 3, 10.
    ĐẨY 100% DOANH NGHIỆP CÓ EMAIL LÊN ĐẦU DANH SÁCH.
    """
    df_out = df.copy()

    # Chuẩn hóa SĐT Rule 2
    if 'Phone' in df_out.columns:
        df_out['Phone'] = df_out['Phone'].apply(clean_phone_es)
    if 'SĐT' in df_out.columns:
        df_out['SĐT'] = df_out['SĐT'].apply(clean_phone_es)

    # Phân loại có email và không có email để đẩy 100% email lên đầu (Rule 3)
    em_col = 'Email' if 'Email' in df_out.columns else None
    if em_col:
        is_valid_em = df_out[em_col].notna() & (df_out[em_col].astype(str).str.strip() != '') & (df_out[em_col].astype(str).str.strip().str.lower() != 'nan') & (df_out[em_col].astype(str).str.contains('@'))
        has_em = df_out[is_valid_em].copy()
        no_em = df_out[~is_valid_em].copy()
        df_sorted = pd.concat([has_em, no_em], ignore_index=True)
    else:
        df_sorted = df_out.copy()

    df_sorted['No.'] = list(range(1, len(df_sorted) + 1))

    # Xuất file 2COL
    df_sorted.to_csv(output_2col, index=False, encoding='utf-8-sig')
    df_sorted.to_csv(output_1enr, index=False, encoding='utf-8-sig')

    # Xuất file ONLY_EMAILS_READY
    df_ready = df_sorted[df_sorted['Email'].notna() & (df_sorted['Email'].str.strip() != '') & (df_sorted['Email'].str.contains('@'))].copy()
    df_ready['No.'] = range(1, len(df_ready) + 1)
    df_ready.to_csv(output_ready, index=False, encoding='utf-8-sig')

    # Đồng bộ sang csdl_mlt và archive
    for target_dir in [ARCHIVE_DIR, CSDL_DIR]:
        target_dir.mkdir(parents=True, exist_ok=True)
        for p in [output_1enr, output_2col, output_ready]:
            shutil.copy2(p, target_dir / p.name)

    return len(df_ready)


# ----------------------------------------------------------------------
# GOOGLE MAPS PLAYWRIGHT ENRICHMENT RUNNER
# ----------------------------------------------------------------------
async def run_enrichment(headless: bool = False, limit: int = 0, reset_cache: bool = False):
    print("=" * 80)
    print("💅  HỆ THỐNG LÀM GIÀU DỮ LIỆU TIỆM NAIL TÂY BAN NHA BẰNG GOOGLE MAPS (ES_NAIL_NFLD)")
    print("    Tuân thủ: GEMINI.md - Rule 1, 2, 3, 4, 5, 8, 9, 10, 11, 12")
    print("=" * 80)
    print(f"[*] CSDL Nguồn          : {COL2_CSV_PATH.name}")
    print(f"[*] CSDL Làm giàu (1ENR): {ENR1_CSV_PATH.name}")
    print(f"[*] Cold Mail 20 cột    : {COL2_CSV_PATH.name}")
    print(f"[*] Tệp sẵn sàng gửi    : {READY_CSV_PATH.name}")
    print(f"[*] Checkpoint cache    : {CACHE_PATH.name}")
    print(f"[*] Chế độ trình duyệt  : {'Headless=True (Ẩn)' if headless else 'Headless=False (Trực quan 1280x800)'}")
    print("=" * 80 + "\n")

    if not COL2_CSV_PATH.exists():
        print(f"[!] Không tìm thấy file: {COL2_CSV_PATH}")
        return

    df = pd.read_csv(COL2_CSV_PATH, encoding='utf-8-sig', dtype=str).fillna('')

    name_col = 'Công ty' if 'Công ty' in df.columns else 'Name'
    web_col = 'Liên Hệ' if 'Liên Hệ' in df.columns else 'Website'
    phone_col = 'SĐT' if 'SĐT' in df.columns else 'Phone'
    city_col = 'Hạn tuyển' if 'Hạn tuyển' in df.columns else 'City'
    addr_col = 'Địa chỉ' if 'Địa chỉ' in df.columns else 'Address'

    # Lọc danh sách các tiệm đang thiếu Email để làm giàu
    missing_mask = (df['Email'].str.strip() == '') | (df['Email'].str.strip() == 'nan') | (~df['Email'].str.contains('@'))
    missing_indices = df[missing_mask].index.tolist()

    print(f"[*] Tổng số tiệm nail trong CSDL   : {len(df):,}")
    print(f"[*] Đã có Email B2B hợp lệ         : {len(df) - len(missing_indices):,}")
    print(f"[*] CẦN LÀM GIÀU (Đang thiếu Email): {len(missing_indices):,} tiệm\n")

    if not missing_indices:
        print("[+] 100% tiệm nail đã có Email đầy đủ! Hoàn tất xuất file.")
        save_and_reorder_files(df, RAW_CSV_PATH, ENR1_CSV_PATH, COL2_CSV_PATH, READY_CSV_PATH)
        return

    # Checkpoint Cache
    cache = {}
    if reset_cache and CACHE_PATH.exists():
        CACHE_PATH.unlink()
    elif CACHE_PATH.exists():
        try:
            with open(CACHE_PATH, 'r', encoding='utf-8') as f:
                cache = json.load(f)
            print(f"[*] Nạp thành công {len(cache):,} tiệm từ checkpoint cache.")
        except Exception:
            cache = {}

    # Đồng bộ dữ liệu đã có từ cache vào dataframe trước
    cached_sync_emails = 0
    pending_indices = []
    for idx in missing_indices:
        comp = str(df.at[idx, name_col]).strip()
        cache_key = comp.lower()
        if cache_key in cache:
            c = cache[cache_key]
            if c.get('Email'):
                df.at[idx, 'Email'] = c['Email']
                df.at[idx, 'Liên Hệ mail'] = f"mailto:{c['Email']}"
                cached_sync_emails += 1
            if c.get('Website') and not df.at[idx, web_col]:
                df.at[idx, web_col] = c['Website']
                df.at[idx, 'Liên Hệ'] = c['Website']
            if c.get('Phone') and not df.at[idx, phone_col]:
                df.at[idx, phone_col] = c['Phone']
        else:
            pending_indices.append(idx)

    print(f"[*] Đã xử lý trong cache             : {len(cache):,} tiệm (+{cached_sync_emails} email đồng bộ)")
    print(f"[*] THỰC SỰ CẦN LÀM GIÀU TIẾP (Chưa quét): {len(pending_indices):,} tiệm\n")

    if not pending_indices:
        print("[+] 100% tiệm nail đã được xử lý qua! Hoàn tất xuất file.")
        save_and_reorder_files(df, RAW_CSV_PATH, ENR1_CSV_PATH, COL2_CSV_PATH, READY_CSV_PATH)
        return

    target_list = pending_indices if limit == 0 else pending_indices[:limit]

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
            locale="es-ES"
        )
        # Google Cookie bypass
        await context.add_cookies([
            {'name': 'SOCS', 'value': 'CAESEwgDEgk2OTQ0NTgyODQaAmVuIAEaBgiA_LyaBg', 'domain': '.google.com', 'path': '/'}
        ])
        page = await context.new_page()

        processed = 0
        rescued_emails = 0
        rescued_webs = 0
        rescued_phones = 0

        for idx in target_list:
            comp = str(df.at[idx, name_col]).strip()
            city = str(df.at[idx, city_col]).strip()
            addr = str(df.at[idx, addr_col]).strip()

            if is_blacklisted_company(comp):
                continue

            processed += 1
            cache_key = comp.lower()
            curr_web = str(df.at[idx, web_col]).strip()
            curr_phone = str(df.at[idx, phone_col]).strip()
            found_email = ""

            # Bỏ qua link nailsfeed hoặc link rác ở cột Web
            if any(bad in curr_web.lower() for bad in ['nailsfeed.com/profile', 'dockialabs.com']):
                curr_web = ""

            # 1. Nếu đã có Website riêng sẵn -> Quét sâu website trước
            if curr_web and curr_web != 'nan' and not any(bad in curr_web.lower() for bad in BLACKLIST_DOMAINS):
                found_email = crawl_site_for_emails(curr_web, city)
                if found_email:
                    df.at[idx, 'Email'] = found_email
                    df.at[idx, 'Liên Hệ mail'] = f"mailto:{found_email}"
                    rescued_emails += 1
                    cache[cache_key] = {
                        'Phone': str(df.at[idx, phone_col]),
                        'Website': curr_web,
                        'Email': found_email
                    }
                    print(f"[{processed:04d}/{len(target_list)}] [+] (DIRECT WEB) {comp[:24]:24} | Email: {found_email}")
                    if processed % 5 == 0:
                        with open(CACHE_PATH, 'w', encoding='utf-8') as f:
                            json.dump(cache, f, ensure_ascii=False, indent=2)
                        save_and_reorder_files(df, RAW_CSV_PATH, ENR1_CSV_PATH, COL2_CSV_PATH, READY_CSV_PATH)
                    continue

            # 2. Nếu chưa có Web hoặc chưa tìm được Email -> Tìm Google Maps
            matched = False
            gmap_web = None
            gmap_phone = None
            gmap_addr = None

            if not found_email:
                core_name = normalize_text_core(comp)
                # Ghép tìm kiếm theo địa chỉ cụ thể hoặc thành phố
                if addr and len(addr) >= 10:
                    q_term = f"{core_name} {addr}".strip()
                elif city:
                    q_term = f"{core_name} {city} España".strip()
                else:
                    q_term = f"{core_name} España".strip()

                url = f"https://www.google.com/maps/search/{urllib.parse.quote_plus(q_term)}"

                try:
                    await page.goto(url, wait_until='domcontentloaded', timeout=14000)
                    await page.wait_for_timeout(2000)

                    # Phát hiện Captcha
                    if "consent.google.com" in page.url or await page.query_selector("iframe[src*='recaptcha']"):
                        print("\n\a" + "=" * 70)
                        print("[CẢNH BÁO] Google Maps yêu cầu Captcha!")
                        print("Vui lòng bấm giải Captcha trực tiếp trên cửa sổ Chrome, sau đó nhấn Enter tại đây...")
                        print("=" * 70 + "\n")
                        await asyncio.get_event_loop().run_in_executor(None, input, "Nhấn Enter sau khi giải Captcha:")
                        await page.wait_for_timeout(2000)

                    # Kiểm tra Danh sách kết quả (List view)
                    items = await page.query_selector_all('a[href*="/maps/place/"]')
                    if items:
                        for itm in items[:4]:
                            aria_label = await itm.get_attribute("aria-label")
                            if not aria_label:
                                txt_elem = await itm.query_selector('div.fontHeadlineSmall')
                                aria_label = await txt_elem.inner_text() if txt_elem else ""

                            is_match, reason = is_valid_name_match(comp, aria_label)
                            if is_match:
                                matched = True
                                await itm.click()
                                await page.wait_for_timeout(2200)
                                break
                    else:
                        # Kết quả trực tiếp (Single Place)
                        h1 = await page.query_selector('h1.DUwDvf')
                        if h1:
                            place_title = await h1.inner_text()
                            is_match, reason = is_valid_name_match(comp, place_title)
                            if is_match:
                                matched = True

                    if matched:
                        # Kiểm tra Đóng cửa vĩnh viễn (Permanently Closed)
                        closed_el = await page.query_selector('span:has-text("Cerrado permanentemente"), span:has-text("Permanently closed")')
                        if closed_el:
                            print(f"  [x] Tiệm đã đóng cửa vĩnh viễn: {comp}")
                            cache[cache_key] = {'Status': 'Closed'}
                            continue

                        # Bóc tách Website
                        w_btn = await page.query_selector('a[data-item-id="authority"], a[aria-label*="sitio web"], a[aria-label*="website"]')
                        if w_btn:
                            href = await w_btn.get_attribute('href')
                            if href and not any(bad in href.lower() for bad in BLACKLIST_DOMAINS):
                                gmap_web = href

                        # Bóc tách Số điện thoại
                        p_btn = await page.query_selector('button[data-item-id*="phone:tel:"]')
                        if p_btn:
                            phone_attr = await p_btn.get_attribute('data-item-id')
                            if phone_attr:
                                gmap_phone = phone_attr.replace('phone:tel:', '').strip()
                        if not gmap_phone:
                            tel_btn = await page.query_selector('button[aria-label*="Teléfono"], button[aria-label*="phone"]')
                            if tel_btn:
                                t_text = await tel_btn.inner_text()
                                if any(c.isdigit() for c in t_text):
                                    gmap_phone = t_text.strip()

                        # Cập nhật Website & Phone mới
                        if gmap_web and (not curr_web or curr_web == 'nan'):
                            df.at[idx, web_col] = gmap_web
                            df.at[idx, 'Liên Hệ'] = gmap_web
                            curr_web = gmap_web
                            rescued_webs += 1

                        if gmap_phone and (not curr_phone or curr_phone == 'nan'):
                            clean_p = clean_phone_es(gmap_phone)
                            df.at[idx, phone_col] = clean_p
                            rescued_phones += 1

                        # Quét Website tìm Email
                        if curr_web and curr_web != 'nan' and not any(bad in curr_web.lower() for bad in BLACKLIST_DOMAINS):
                            found_email = crawl_site_for_emails(curr_web, city)
                            if found_email:
                                df.at[idx, 'Email'] = found_email
                                df.at[idx, 'Liên Hệ mail'] = f"mailto:{found_email}"
                                rescued_emails += 1

                except Exception as ex:
                    pass

            # 4. Checkpoint cache save
            cache[cache_key] = {
                'Phone': str(df.at[idx, phone_col]),
                'Website': str(df.at[idx, web_col]),
                'Email': found_email
            }

            # In tiến trình
            if found_email:
                print(f"[{processed:04d}/{len(target_list)}] [+] {comp[:26]:26} | Tel: {str(df.at[idx, phone_col])[:15]:15} | Email: {found_email}")
            elif matched and (gmap_web or gmap_phone):
                print(f"[{processed:04d}/{len(target_list)}] [~] {comp[:26]:26} | Maps Enriched (Web/Tel)")
            else:
                print(f"[{processed:04d}/{len(target_list)}] [-] {comp[:26]:26} | Chưa có mail")

            # Lưu tăng dần mỗi 5 dòng (Rule 5)
            if processed % 5 == 0:
                with open(CACHE_PATH, 'w', encoding='utf-8') as f:
                    json.dump(cache, f, ensure_ascii=False, indent=2)
                cur_ready = save_and_reorder_files(df, RAW_CSV_PATH, ENR1_CSV_PATH, COL2_CSV_PATH, READY_CSV_PATH)
                print(f"    [*] Checkpoint Saved ({processed}/{len(target_list)} | Tổng Email sẵn sàng: {cur_ready:,} | +{rescued_emails} mới)")

        await browser.close()

    # Lưu cuối cùng
    with open(CACHE_PATH, 'w', encoding='utf-8') as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    tot_ready = save_and_reorder_files(df, RAW_CSV_PATH, ENR1_CSV_PATH, COL2_CSV_PATH, READY_CSV_PATH)

    print("\n" + "=" * 80)
    print("🏆 HOÀN TẤT LÀM GIÀU DỮ LIỆU TIỆM NAIL TÂY BAN NHA BẰNG GOOGLE MAPS!")
    print(f"  - Số salon đã xử lý               : {processed:,}")
    print(f"  - Email mới tìm được từ Maps/Web : +{rescued_emails:,}")
    print(f"  - Website mới bổ sung             : +{rescued_webs:,}")
    print(f"  - Số điện thoại mới (+34)         : +{rescued_phones:,}")
    print(f"  - TỔNG CỘNG EMAIL SẴN SÀNG GỬI    : {tot_ready:,} ({tot_ready*100/len(df):.1f}%)")
    print(f"  - File Cold Mail chuẩn 20 cột     : {COL2_CSV_PATH.name}")
    print(f"  - File chỉ chứa Email sẵn sàng    : {READY_CSV_PATH.name}")
    print(f"  - Tự động đồng bộ sang            : csdl_mlt/ & archive/es_spain/")
    print("=" * 80 + "\n")


def main():
    parser = argparse.ArgumentParser(description="Làm giàu dữ liệu tiệm nail Tây Ban Nha bằng Google Maps")
    parser.add_argument("--limit", type=int, default=0, help="Giới hạn số salon cần enrich (0 = tất cả)")
    parser.add_argument("--headless", action="store_true", help="Chạy chế độ trình duyệt ẩn (Mặc định: False trực quan)")
    parser.add_argument("--reset-cache", action="store_true", help="Xóa cache checkpoint cũ và enrich lại từ đầu")
    args = parser.parse_args()

    asyncio.run(run_enrichment(headless=args.headless, limit=args.limit, reset_cache=args.reset_cache))


if __name__ == "__main__":
    main()

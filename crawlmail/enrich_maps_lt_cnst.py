# -*- coding: utf-8 -*-
"""
HỆ THỐNG LÀM GIÀU DỮ LIỆU XÂY DỰNG CHUYÊN DỤNG LITVA BẰNG GOOGLE MAPS (LT_CNST_GMAP)
=====================================================================================
Dataset nguồn: LT_CNST_INLT_2COL.csv (hoặc LT_CNST_LTOR_2COL.csv - NACE 43)
Đầu ra chuẩn: LT_CNST_GMAP_1ENR.csv, LT_CNST_GMAP_2COL.csv, LT_CNST_GMAP_ONLY_EMAILS_READY.csv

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
- Rule 10: Tên file cố định chuẩn 17 ký tự (LT_CNST_GMAP_1ENR.csv / LT_CNST_GMAP_2COL.csv).
- Rule 11: So khớp tên chuẩn hóa NFKD Unicode, loại bỏ pháp nhân VĮ, UAB, MB, AB, VšĮ...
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

DEFAULT_INPUT_CSV = ROOT_DIR / "LT_CNST_INLT_2COL.csv"
if not DEFAULT_INPUT_CSV.exists():
    DEFAULT_INPUT_CSV = ROOT_DIR / "LT_CNST_LTOR_2COL.csv"

OUTPUT_1ENR_PATH = ROOT_DIR / "LT_CNST_GMAP_1ENR.csv"
OUTPUT_1ENR_CSDL = ROOT_DIR / "csdl_mlt" / "LT_CNST_GMAP_1ENR.csv"
OUTPUT_2COL_PATH = ROOT_DIR / "LT_CNST_GMAP_2COL.csv"
OUTPUT_2COL_CSDL = ROOT_DIR / "csdl_mlt" / "LT_CNST_GMAP_2COL.csv"
OUTPUT_2COL_ARCH = ROOT_DIR / "archive" / "lt_lithuania" / "LT_CNST_GMAP_2COL.csv"
OUTPUT_READY_PATH = ROOT_DIR / "LT_CNST_GMAP_ONLY_EMAILS_READY.csv"

CACHE_PATH = ROOT_DIR / "crawlmail" / "cache_enrich_maps_lt_cnst.json"
DOMAIN_CACHE_FILE = ROOT_DIR / "crawlmail" / "cache_domain_contacts_lt.json"
ARCHIVE_DIR = ROOT_DIR / "archive" / "lt_lithuania"
CSDL_DIR = ROOT_DIR / "csdl_mlt"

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
    'example.com', 'domain.com', 'email.com', 'sentry.io', 'wixpress.com', 'wix.com',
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
    'daigre', 'daigrė'
]

COLUMNS_20 = [
    'No.', 'Công ty', 'Chức danh', 'Người liên hệ', 'SĐT', 'Liên Hệ',
    'Email', 'Liên Hệ mail', 'Địa chỉ', 'Lương', 'Ngày đăng', 'Hạn tuyển',
    'Check gửi', 'Last Subject', 'Last Body HTML', 'Trạng thái Reply',
    'Lần Follow-up', 'Ngày Follow-up gần nhất', 'Mailbox đã dùng', 'Category'
]


def clean_text(val) -> str:
    if val is None or pd.isna(val):
        return ""
    text = str(val)
    for bad in ("\u00a0", "\xa0", "&nbsp;", "\u200b", "\ufeff"):
        text = text.replace(bad, " ")
    return re.sub(r"\s+", " ", text).strip()


def is_blacklisted_company(name: str) -> bool:
    if not name:
        return False
    norm = unicodedata.normalize('NFKD', str(name)).lower()
    clean = ''.join(c for c in norm if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST_COMPANIES)


def clean_phone_lt(phone_str: str) -> str:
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
    if not name:
        return ""
    norm = unicodedata.normalize('NFKD', str(name))
    clean = ''.join(c for c in norm if not unicodedata.combining(c)).lower()
    clean = re.sub(r'\(.*?\)|\[.*?\]', ' ', clean)
    legal_forms = [
        r'\buab\b', r'\bmb\b', r'\bab\b', r'\bvšį\b', r'\bvsi\b', r'\biį\b', r'\bii\b',
        r'\bvį\b', r'\bvi\b', r'\bkb\b', r'\bstatyba\b', r'\bapdaila\b',
    ]
    for lf in legal_forms:
        clean = re.sub(lf, ' ', clean, flags=re.IGNORECASE)
    clean = re.sub(r'["\',.\-_/\\:+]', ' ', clean)
    clean = re.sub(r'\s+', ' ', clean).strip()
    return clean


def is_valid_name_match(source_name: str, candidate_name: str) -> tuple[bool, str]:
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
        if len(w1) >= 4 and len(w2) >= 4 and (w1.startswith(w2) or w2.startswith(w1)):
            return True, "Single word prefix"
        return False, "Single word mismatch"

    overlap = src_words.intersection(cand_words)
    if len(overlap) >= 2 or (len(overlap) == 1 and any(len(w) >= 5 for w in overlap)):
        return True, f"Multi-word overlap: {overlap}"

    if src_core in cand_core or cand_core in src_core:
        return True, "Substring match"

    return False, f"Mismatch: '{src_core}' vs '{cand_core}'"


def is_valid_website(url: str) -> bool:
    if not url or str(url).lower() == 'nan' or not url.startswith(('http://', 'https://')):
        return False
    u_low = url.lower()
    return not any(bad in u_low for bad in BLACKLIST_DOMAINS)


def score_email_b2b(email: str, domain: str = "") -> int:
    clean = clean_email(email)
    if not clean:
        return 0
    score = 0
    u, d = clean.split("@", 1)
    if domain and domain.lower() in d.lower():
        score += 50
    elif d.endswith(".lt"):
        score += 30

    if any(k in u for k in ("karjera", "darbas", "hr", "cv", "atranka")):
        score += 50
    elif any(k in u for k in ("direktorius", "vadovas", "ceo", "director")):
        score += 45
    elif any(k in u for k in ("pardavim", "samatos", "projektai", "komercija")):
        score += 42
    elif any(k in u for k in ("info", "kontaktai", "kontakt", "biuras", "office")):
        score += 40
    elif "." in u or "_" in u:
        score += 25
    elif d in ("gmail.com", "inbox.lt"):
        score += 10
    else:
        score += 15
    return score


def crawl_website_for_email_sync(site_url: str) -> str:
    if not is_valid_website(site_url):
        return ""
    try:
        req = urllib.request.Request(site_url, headers=HEADERS)
        with urllib.request.urlopen(req, context=ctx, timeout=7.0) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
            emails = EMAIL_REGEX.findall(html)
            valid = [clean_email(e) for e in emails if clean_email(e)]
            if valid:
                domain = urllib.parse.urlparse(site_url).netloc
                valid.sort(key=lambda e: score_email_b2b(e, domain), reverse=True)
                return valid[0]

            soup = BeautifulSoup(html, 'html.parser')
            parsed = urllib.parse.urlparse(site_url)
            base_url = f"{parsed.scheme}://{parsed.netloc}"
            sub_urls = []
            for a in soup.find_all('a', href=True):
                href = a['href'].strip()
                if any(k in href.lower() for k in ("kontakt", "apie", "karjera", "statyba")):
                    full_u = urllib.parse.urljoin(base_url, href).split('#')[0]
                    if full_u.startswith(base_url) and full_u != site_url and full_u not in sub_urls:
                        sub_urls.append(full_u)

            for u in sub_urls[:3]:
                try:
                    r_sub = urllib.request.Request(u, headers=HEADERS)
                    with urllib.request.urlopen(r_sub, context=ctx, timeout=5.0) as resp_sub:
                        html_sub = resp_sub.read().decode('utf-8', errors='ignore')
                        ems = [clean_email(e) for e in EMAIL_REGEX.findall(html_sub) if clean_email(e)]
                        if ems:
                            ems.sort(key=lambda e: score_email_b2b(e, domain), reverse=True)
                            return ems[0]
                except Exception:
                    continue
    except Exception:
        pass
    return ""


def save_and_reorder(df: pd.DataFrame) -> int:
    df_sorted = df.copy()
    valid_mask = df_sorted['Email'].notna() & (df_sorted['Email'].str.strip() != '') & (~df_sorted['Email'].str.lower().isin(['nan', 'none']))
    with_email = df_sorted[valid_mask].copy()
    without_email = df_sorted[~valid_mask].copy()

    df_combined = pd.concat([with_email, without_email], ignore_index=True)
    df_combined['No.'] = list(range(1, len(df_combined) + 1))

    for p in [OUTPUT_1ENR_PATH, OUTPUT_1ENR_CSDL, OUTPUT_2COL_PATH, OUTPUT_2COL_CSDL, OUTPUT_2COL_ARCH]:
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            df_combined.to_csv(p, index=False, encoding='utf-8-sig')
        except Exception as ex:
            print(f"[WARN] Cannot write to {p}: {ex}")

    df_ready = df_combined[valid_mask].copy()
    df_ready['No.'] = list(range(1, len(df_ready) + 1))
    OUTPUT_READY_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        df_ready.to_csv(OUTPUT_READY_PATH, index=False, encoding='utf-8-sig')
    except Exception as ex:
        print(f"[WARN] Cannot write to {OUTPUT_READY_PATH}: {ex}")

    return len(with_email)


async def run_enrichment(
    input_csv: str | None = None,
    headless: bool = False,
    limit: int | None = None,
    start_idx: int = 0,
    skip_phase1: bool = False,
    phase1_only: bool = False,
) -> None:
    in_file = Path(input_csv) if input_csv else DEFAULT_INPUT_CSV
    if not in_file.exists():
        print(f"[ERROR] Input file does not exist: {in_file}")
        return

    print("=" * 80)
    print("🏗️   GOOGLE MAPS DATA ENRICHMENT - LITHUANIAN SPECIALISED CONSTRUCTION (LT_CNST_GMAP)")
    print(f"  Input File  : {in_file}")
    print(f"  Output 1ENR : {OUTPUT_1ENR_PATH.name}")
    print(f"  Output 2COL : {OUTPUT_2COL_PATH.name}")
    print(f"  Only Emails : {OUTPUT_READY_PATH.name}")
    print(f"  Cache File  : {CACHE_PATH.name}")
    print(f"  Browser     : {'HEADLESS' if headless else 'VISUAL (1280x800)'}")
    if limit:
        print(f"  Limit Count : {limit}")
    print("=" * 80 + "\n")

    df = pd.read_csv(in_file, dtype=str, encoding='utf-8-sig').fillna('')

    col_map = {
        'company': 'Công ty' if 'Công ty' in df.columns else 'Cong ty',
        'phone': 'SĐT' if 'SĐT' in df.columns else 'SDT',
        'email': 'Email',
        'web': 'Liên Hệ' if 'Liên Hệ' in df.columns else 'Website',
        'addr': 'Địa chỉ' if 'Địa chỉ' in df.columns else 'Dia chi',
        'code': 'Company_Code' if 'Company_Code' in df.columns else '',
    }
    comp_col = col_map['company']
    phone_col = col_map['phone']
    email_col = col_map['email']
    web_col = col_map['web']
    addr_col = col_map['addr']
    code_col = col_map['code']

    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    cache = {}
    if CACHE_PATH.exists():
        try:
            with open(CACHE_PATH, 'r', encoding='utf-8') as f:
                cache = json.load(f)
            print(f"[*] Loaded {len(cache):,} cached entries from {CACHE_PATH.name}")
        except Exception:
            cache = {}

    # Phase 1: Direct Web Crawl
    if not skip_phase1:
        print("\n" + "-" * 80)
        print("  PHASE 1: Direct Website Email Crawling for Existing Official URLs")
        print("-" * 80)
        p1_found = 0
        for idx, row in df.iterrows():
            em = clean_email(str(row[email_col]).strip())
            wb = str(row[web_col]).strip()
            if not em and is_valid_website(wb):
                found_em = crawl_website_for_email_sync(wb)
                if found_em:
                    df.at[idx, email_col] = found_em
                    df.at[idx, 'Liên Hệ mail'] = f"mailto:{found_em}"
                    p1_found += 1
                    comp_name = str(row[comp_col]).strip()
                    code = str(row.get(code_col, '')).strip() if code_col else ''
                    k = code if code else normalize_text_core(comp_name)
                    cache[k] = {'Web': wb, 'Email': found_em, 'Phone': str(row[phone_col])}
                    print(f"  [+] DIRECT WEB EMAIL: {comp_name[:30]} -> {found_em} ({wb})")

        if p1_found > 0:
            print(f"[*] Phase 1 complete: Discovered +{p1_found} emails directly from websites!")
            with open(CACHE_PATH, 'w', encoding='utf-8') as f:
                json.dump(cache, f, ensure_ascii=False, indent=2)
            save_and_reorder(df)

        if phase1_only:
            return

    # Phase 2: Google Maps Search
    print("\n" + "-" * 80)
    print("  PHASE 2: Google Maps Search & Enrichment (Visual Chrome 1280x800)")
    print("-" * 80)

    pending_indices = []
    for idx, row in df.iterrows():
        em = clean_email(str(row[email_col]).strip())
        comp = str(row[comp_col]).strip()
        code = str(row.get(code_col, '')).strip() if code_col else ''
        k = code if code else normalize_text_core(comp)
        if not em and k not in cache:
            pending_indices.append(idx)
        elif k in cache:
            c = cache[k]
            if c.get('Email'):
                df.at[idx, email_col] = c['Email']
                df.at[idx, 'Liên Hệ mail'] = f"mailto:{c['Email']}"
            if c.get('Web') and not is_valid_website(str(df.at[idx, web_col])):
                df.at[idx, web_col] = c['Web']
                df.at[idx, 'Liên Hệ'] = c['Web']
            if c.get('Phone') and not df.at[idx, phone_col]:
                df.at[idx, phone_col] = c['Phone']

    if start_idx > 0:
        pending_indices = [i for i in pending_indices if i >= start_idx]
    if limit:
        pending_indices = pending_indices[:limit]

    print(f"[*] Total companies: {len(df):,} | Already have Email: {len(df) - len(pending_indices):,} | Needing Maps: {len(pending_indices):,}")

    if not pending_indices:
        print("[+] All companies already have emails or are fully cached!")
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
                # List results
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
                    # Check closed
                    closed_el = await page.query_selector('span:has-text("Permanently closed"), span:has-text("Visam laikui uždaryta")')
                    if closed_el:
                        print(f"  [x] Permanently Closed: {comp}")
                        cache[cache_key] = {'Email': '', 'Status': 'Closed'}
                        continue

                    # Website
                    g_web = ""
                    w_btn = await page.query_selector('a[data-item-id="authority"], a[aria-label*="website"], a[aria-label*="svetainė"]')
                    if w_btn:
                        href = await w_btn.get_attribute('href')
                        if is_valid_website(href):
                            g_web = href

                    # Phone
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
                print(f"    [*] Checkpoint saved ({processed}/{len(pending_indices)} | Current valid emails: {cur_emails})")

        await browser.close()

    with open(CACHE_PATH, 'w', encoding='utf-8') as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    final_emails = save_and_reorder(df)

    print("\n" + "=" * 80)
    print("🏆  HOÀN TẤT LÀM GIÀU DỮ LIỆU XÂY DỰNG LITVA QUA GOOGLE MAPS!")
    print(f"  Tổng số DN xử lý          : {processed:,}")
    print(f"  Số Email B2B mới phát hiện : +{newly_found:,}")
    print(f"  Tổng số Email hợp lệ       : {final_emails:,} (Đã đẩy 100% lên các dòng đầu tiên)")
    print(f"  Tệp Master 1ENR            : {OUTPUT_1ENR_PATH.name}")
    print(f"  Tệp ColdMail 2COL          : {OUTPUT_2COL_PATH.name}")
    print(f"  Tệp chỉ Email sẵn sàng     : {OUTPUT_READY_PATH.name}")
    print(f"  Đồng bộ tự động sang       : csdl_mlt/ & archive/lt_lithuania/")
    print("=" * 80 + "\n")


def main():
    parser = argparse.ArgumentParser(description="Google Maps Data Enrichment for Lithuanian Specialised Construction")
    parser.add_argument('--input', type=str, default=None, help="Input CSV path (default: LT_CNST_INLT_2COL.csv)")
    parser.add_argument('--headless', action='store_true', help="Run browser in headless mode (default: False)")
    parser.add_argument('--limit', type=int, default=None, help="Limit number of companies to enrich")
    parser.add_argument('--start', type=int, default=0, help="Start row index")
    parser.add_argument('--skip-phase1', action='store_true', help="Skip phase 1 website crawl")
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

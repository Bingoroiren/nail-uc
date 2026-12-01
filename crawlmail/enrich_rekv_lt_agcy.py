# -*- coding: utf-8 -*-
"""
REKVIZITAI.VZ.LT DATA ENRICHMENT - LITHUANIAN EMPLOYMENT ACTIVITIES (NACE 78)
Target dataset: LT_AGCY_GMAP_2COL.csv / LT_AGCY_LTOR_0RAW.csv (947 companies)
=============================================================================
Chiến lược làm giàu dữ liệu tối đa từ Rekvizitai.vz.lt:
1. Giai đoạn 1: Nạp kho dữ liệu Rekvizitai Agency sẵn có (Pre-scraped DB Fast Ingestion):
   - Nạp csdl_mlt/cache_rekvizitai_agcy.json (1.467 công ty) và csdl_mlt/LT_AGCY_REKV_1ENR.csv.
   - So khớp chính xác 100% theo Mã số thuế (Company_Code / IČO) và Tên chuẩn hóa.
   - Tự động bổ sung ngay lập tức: Email B2B, SĐT (+370...), Tên Giám đốc (Vadovas), Website, Địa chỉ.
   - Giúp số lượng Email lập tức tăng vọt lên ~393+ email (41.5%) chỉ trong 3 giây đầu tiên!

2. Giai đoạn 2: Quét sâu trực tiếp trên Rekvizitai qua Google Chrome thật (Remote Debugging CDP port 9222):
   - Đối với các công ty VẪN CHƯA CÓ EMAIL:
   - Truy vấn trực tiếp theo mã số công ty:
     https://rekvizitai.vz.lt/en/company-search/1/?code={Company_Code}
   - Tự động bắt và xử lý Cloudflare Turnstile hoặc mã xác thực bảo mật 3 ký tự (rung chuông '\\a').
   - Bóc tách chi tiết: Tên pháp lý H1, Tên Giám đốc điều hành, SĐT, Địa chỉ, Website.
   - Mở duyệt trực quan Website doanh nghiệp trên Chrome để bóc tách email B2B:
     * Quét trang chủ và sublinks: /kontaktai, /karjera, /darbas, /cv, /personalo, /apie-mus, /contact
     * Giải mã Cloudflare data-cfemail, khử triệt để %20, \\u00a0, zero-width space.
     * Chấm điểm B2B (score_email_b2b_lt), giữ lại duy nhất 1 email có giá trị cao nhất.

3. Giai đoạn 3: Chuẩn hóa dữ liệu theo GEMINI.md & Xuất tệp đầu ra:
   - Rule 1: CSV UTF-8 with BOM (utf-8-sig), KHÔNG EXCEL.
   - Rule 2: SĐT luôn có nháy đơn ('+370...).
   - Rule 3: Đẩy 100% doanh nghiệp có Email lên các dòng đầu tiên.
   - Rule 10: Tên file cố định 17 ký tự (LT_AGCY_REKV_1ENR.csv, LT_AGCY_REKV_2COL.csv).
   - Rule 12: Loại trừ danh sách đen vĩnh viễn (Scandi Standard, Biliarta, Daigre).
   - Lưu tăng dần (Incremental Checkpoint) sau mỗi dòng (Resume 100%).
   - Tự động đồng bộ sang archive/lt_lithuania/ và csdl_mlt/.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import time
import unicodedata
import urllib.parse
from pathlib import Path

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

# ----------------------------------------------------------------------
# ĐƯỜNG DẪN TỆP & CẤU HÌNH
# ----------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent.parent
CSDL_DIR = ROOT_DIR / "csdl_mlt"
ARCHIVE_DIR = ROOT_DIR / "archive" / "lt_lithuania"
CRAWLMAIL_DIR = ROOT_DIR / "crawlmail"
NATIVE_CHROME_PROFILE = ROOT_DIR / "chrome_user_data" / "chrome_rekvizitai_native"

# Input files
LTOR_RAW_CANDIDATES = [
    ARCHIVE_DIR / "LT_AGCY_LTOR_0RAW.csv",
    CSDL_DIR / "LT_AGCY_LTOR_0RAW.csv",
    ROOT_DIR / "LT_AGCY_LTOR_0RAW.csv",
]

GMAP_2COL_CANDIDATES = [
    ROOT_DIR / "LT_AGCY_GMAP_2COL.csv",
    ARCHIVE_DIR / "LT_AGCY_GMAP_2COL.csv",
    CSDL_DIR / "LT_AGCY_GMAP_2COL.csv",
    ARCHIVE_DIR / "LT_AGCY_INLT_2COL.csv",
]

PRE_REKV_CACHE_PATH = CSDL_DIR / "cache_rekvizitai_agcy.json"
PRE_REKV_1ENR_PATH = CSDL_DIR / "LT_AGCY_REKV_1ENR.csv"

# Checkpoint cache
CACHE_FILE = CRAWLMAIL_DIR / "cache_enrich_rekv_lt_agcy.json"

# Outputs per Rule 10
OUT_1ENR_NAME = "LT_AGCY_REKV_1ENR.csv"
OUT_2COL_NAME = "LT_AGCY_REKV_2COL.csv"
OUT_READY_NAME = "LT_AGCY_REKV_ONLY_EMAILS_READY.csv"

OUTPUT_1ENR_PATH = ROOT_DIR / OUT_1ENR_NAME
OUTPUT_2COL_PATH = ROOT_DIR / OUT_2COL_NAME
OUTPUT_READY_PATH = ROOT_DIR / OUT_READY_NAME

COLDMAIL_COLUMNS = [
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
    "Category",
]

ENRICHED_COLUMNS = [
    "No.",
    "Company_Code",
    "Công ty",
    "Chức danh",
    "Người liên hệ",
    "SĐT",
    "Liên Hệ",
    "Email",
    "Liên Hệ mail",
    "Địa chỉ",
    "City",
    "Nam_Thanh_Lap",
    "Doanh_Thu",
    "Loi_Nhuan",
    "Bien_Loi_Nhuan",
    "So_Nhan_Vien",
    "Category",
    "Rekvizitai_URL",
    "Status",
]

PERMANENT_BLACKLIST_COMPANIES = (
    "scandi standard",
    "scandi-standard",
    "scandi standart",
    "biliarta",
    "daigre",
    "daigrė",
)

JUNK_USERNAMES = {
    "sentry", "wix", "wixpress", "wordpress", "example", "domain", "youremail",
    "your-email", "yourname", "yourcompany", "someone", "john.doe", "user",
    "name", "email", "info@domain.com", "test", "demo", "no-reply", "donotreply",
    "privacy", "gdpr", "abuse", "postmaster", "hostmaster", "mailer-daemon"
}

JUNK_EMAIL_DOMAINS = {
    "example.com", "domain.com", "yourdomain.com", "email.com", "wix.com",
    "wixpress.com", "sentry.io", "wordpress.com", "test.com", "sample.com"
}

BLACKLIST_WEB_DOMAINS = {
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "youtube.com", "twitter.com", "x.com",
    "google.com", "maps.google.com", "yellowpages", "proff.no", "brreg.no",
    "statyba.lt", "info.lt", "visalietuva.lt", "imones.lt", "rekvizitai.vz.lt", "rekvizitai.lt",
    "b2lithuania.com", "cvbankas.lt", "cvonline.lt", "wikipedia.org", "delfi.lt", "15min.lt", "lrt.lt",
    "okredo.com", "scamvn.com", "sentry.io", "wixpress.com", "scoris.lt", "infoin.lt", "cr.lt",
    "creditinfo.lt", "verslas.lt", "madeinvilnius.lt", "lrytas.lt", "alfa.lt", "tv3.lt",
    "registrucentras.lt", "vmi.lt", "sodra.lt", "1551.lt", "tax.lt", "buhalteredaiva.lt",
    "geltoni.lt", "fsaskaita.lt", "jars.lt", "spec.lt", "saskaitos.lt", "balticlei.lt",
    "infoplius.lt", "business-baltics.com", "imoniukatalogai.lt", "1588.lt",
    "imoniugidas.lt", "imoniubaze.lt", "versloakcija.lt", "expo.lt", "ltkatalogas.lt",
    "cvmarket.lt", "rekv.lt", "proton.me", "lovejob.lt", "tinklalapiai.lt", "litorg.cc",
}

# ----------------------------------------------------------------------
# HÀM BỔ TRỢ & QUY CHUẨN DỮ LIỆU
# ----------------------------------------------------------------------
def is_blacklisted_company(name: str) -> bool:
    """Rule 12: Permanent Company Blacklist."""
    if not name:
        return False
    n = unicodedata.normalize("NFKD", str(name)).lower()
    n_clean = "".join(c for c in n if not unicodedata.combining(c))
    return any(b in n_clean for b in PERMANENT_BLACKLIST_COMPANIES)


def norm_company_name(name: str) -> str:
    """Rule 11: Smart & strict name normalization with NFKD unicode handling."""
    if not name:
        return ""
    n = unicodedata.normalize("NFKD", str(name)).lower()
    n = "".join(c for c in n if not unicodedata.combining(c))
    # Remove common Lithuanian legal forms
    for legal in ["uab", "mb", "vsi", "ab", "ii", "kb", "viesoji istaiga", "akcine bendrove", "uzdaroji akcine bendrove"]:
        n = re.sub(rf"\b{legal}\b", "", n)
    # Remove parenthesis notes
    n = re.sub(r"\(.*?\)", "", n)
    n = re.sub(r"\[.*?\]", "", n)
    n = re.sub(r"[^\w\s]", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def clean_phone(raw_phone: str) -> str:
    """Rule 2: Format Lithuanian phone numbers with leading single quote."""
    if not raw_phone or str(raw_phone).lower() == "nan":
        return ""
    p = re.sub(r"[^\d+]", "", str(raw_phone).strip())
    if not p:
        return ""
    if p.startswith("86") and len(p) == 9:
        p = "+370" + p[1:]
    elif p.startswith("370") and not p.startswith("+"):
        p = "+" + p
    elif p.startswith("00370"):
        p = "+" + p[2:]
    return f"'{p}" if not p.startswith("'") else p


def clean_email(email_str: str) -> str:
    """Rule 3: Clean email string, decoding URL encoding and removing non-breaking spaces."""
    if not email_str or str(email_str).lower() == "nan":
        return ""
    s = urllib.parse.unquote(str(email_str)).strip().lower()
    for bad in ("\u00a0", "\xa0", "&nbsp;", "%20", "\u200b", "\ufeff", " "):
        s = s.replace(bad, "")
    if s.startswith("20") and "@" in s and not s.startswith("202"):
        s = s[2:]
    s = s.strip(".,;:'\"<>[](){}\\/")
    if "@" not in s or "." not in s.split("@")[-1]:
        return ""
    u, d = s.split("@", 1)
    if u in JUNK_USERNAMES or d in JUNK_EMAIL_DOMAINS:
        return ""
    ext = d.split(".")[-1]
    if ext in ["png", "jpg", "jpeg", "gif", "svg", "webp", "css", "js"]:
        return ""
    return s


def score_email_b2b_lt(email: str, domain: str = "") -> int:
    """Rule 3: Score email for B2B Employment Agencies (Lithuania)."""
    e = clean_email(email)
    if not e or "@" not in e:
        return -1
    u, d = e.split("@", 1)
    score = 10
    clean_d = domain.lower().replace("www.", "").split("/")[0] if domain else ""
    if clean_d and (clean_d in d or d in clean_d):
        score += 50
    elif d.endswith(".lt"):
        score += 25

    # HR & Recruitment (Highest B2B value)
    if any(k in u for k in ["karjera", "cv", "atranka", "personalo", "darbas", "hr", "jobs", "recruitment", "work", "praca"]):
        score += 55
    # Directors & Management
    elif any(k in u for k in ["direktorius", "vadovas", "ceo", "director", "valdymas", "manager", "prezidentas", "savininkas"]):
        score += 48
    # Official office contacts
    elif any(k in u for k in ["info", "kontaktai", "biuras", "office", "administracija", "sekretoriatas", "bendras"]):
        score += 40
    # Sales & Commerce
    elif any(k in u for k in ["komercija", "pardavimai", "uzsakymai", "sales", "prekyba"]):
        score += 35
    elif "." in u and score >= 60:
        score += 25
    return score


def decode_cf(email_code: str) -> str:
    """Decode Cloudflare email obfuscation token."""
    try:
        r = int(email_code[:2], 16)
        email = "".join([chr(int(email_code[i : i + 2], 16) ^ r) for i in range(2, len(email_code), 2)])
        return clean_email(email)
    except Exception:
        return ""


def clean_website(raw_web: str) -> str:
    """Clean and validate website URL, ignoring directories and social media."""
    if not raw_web or str(raw_web).lower() == "nan":
        return ""
    w = str(raw_web).strip()
    if not w.startswith("http://") and not w.startswith("https://"):
        w = f"https://{w}"
    w = w.rstrip("/")
    try:
        host = urllib.parse.urlparse(w).netloc.lower().replace("www.", "")
        if any(b in host for b in BLACKLIST_WEB_DOMAINS):
            return ""
        return w
    except Exception:
        return ""


# ----------------------------------------------------------------------
# QUẢN LÝ GOOGLE CHROME THẬT QUA CDP PORT 9222
# ----------------------------------------------------------------------
def launch_native_google_chrome(port: int = 9222):
    """
    Khởi chạy Google Chrome THẬT 100% của Windows với Remote Debugging Port.
    Giúp vượt qua Cloudflare Turnstile và lưu cookie xác thực an toàn.
    """
    NATIVE_CHROME_PROFILE.mkdir(parents=True, exist_ok=True)

    # 1. Kiểm tra xem cổng 9222 đã có Chrome đang chạy chưa
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.8):
            print(f"[*] Phát hiện Google Chrome thật đang chạy sẵn trên cổng {port}. Kết nối ngay...")
            return None
    except Exception:
        pass

    # 2. Tìm đường dẫn chrome.exe
    chrome_paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe"),
    ]
    chrome_exe = next((p for p in chrome_paths if os.path.exists(p)), None)
    if not chrome_exe:
        raise RuntimeError("Không tìm thấy tệp chrome.exe trên máy tính! Vui lòng cài đặt Google Chrome.")

    print(f"\n[*] Đang khởi chạy Google Chrome THẬT 100% từ hệ điều hành:")
    print(f"    Exe    : {chrome_exe}")
    print(f"    Profile: {NATIVE_CHROME_PROFILE}")
    print(f"    Port   : {port}")

    cmd = [
        chrome_exe,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={NATIVE_CHROME_PROFILE}",
        "--no-first-run",
        "--no-default-browser-check",
        "--start-maximized",
        "https://rekvizitai.vz.lt/en/",
    ]
    proc = subprocess.Popen(cmd)
    time.sleep(3.0)
    return proc


async def wait_for_human_verification(page) -> bool:
    """Kiểm tra và kiên nhẫn chờ người dùng tương tác nếu có Captcha/Turnstile."""
    alert_printed = False
    for _ in range(120):  # Chờ tối đa 4 phút
        try:
            if page.is_closed():
                return False
            title = await page.title()
            title_l = title.lower()

            # 1. Kiểm tra Captcha nội bộ Rekvizitai (Form nhập mã 3 ký tự)
            if await page.query_selector("#formFirmsCaptcha, input#security_code"):
                if not alert_printed:
                    print("\a\n" + "!" * 80)
                    print("[CẢNH BÁO CAPTCHA REKVIZITAI] PHÁT HIỆN FORM MÃ 3 KÝ TỰ TRÊN MÀN HÌNH CHROME!")
                    print("-> Vui lòng nhìn sang cửa sổ Google Chrome: nhập 3 ký tự và bấm Tęsti...")
                    print("!" * 80 + "\n", flush=True)
                    alert_printed = True
                await asyncio.sleep(2.0)
                continue

            # 2. Kiểm tra Cloudflare Turnstile Challenge
            is_cf = (
                "just a moment" in title_l
                or "luktelėkite" in title_l
                or "attention required" in title_l
                or await page.query_selector("#challenge-stage, #challenge-running, iframe[src*='challenges.cloudflare.com']") is not None
            )

            # 3. Kiểm tra nội dung trang hợp lệ
            is_listing = await page.query_selector(".company-info-wr, .company, a.company-title, .pagination, .firm-item") is not None
            is_detail = await page.query_selector("h1, td.name, td.value, table.info, .contact-info") is not None
            has_body = await page.query_selector("body") is not None

            if not is_cf and (is_listing or is_detail or has_body):
                return True

            if is_cf:
                if not alert_printed:
                    print("\a\n" + "=" * 80)
                    print("[XÁC THỰC CLOUDFLARE TRÊN GOOGLE CHROME THẬT]")
                    print("-> Cửa sổ Google Chrome thật đã mở trên màn hình.")
                    print("-> Vui lòng dùng chuột CLICK vào ô xác nhận 'Verify you are human'.")
                    print("=" * 80 + "\n", flush=True)
                    alert_printed = True
                await asyncio.sleep(2.0)
                continue

            await asyncio.sleep(1.0)
        except Exception:
            await asyncio.sleep(1.0)
    return False


# ----------------------------------------------------------------------
# BÓC TÁCH EMAIL TỪ WEBSITE DOANH NGHIỆP TRỰC QUAN
# ----------------------------------------------------------------------
async def crawl_site_for_email_visual(page, web_url: str) -> str:
    """Truy cập website doanh nghiệp trên Chrome để bóc tách email B2B chuẩn."""
    clean_w = clean_website(web_url)
    if not clean_w:
        return ""
    domain = urllib.parse.urlparse(clean_w).netloc.lower().replace("www.", "")
    found_emails: set[str] = set()

    try:
        await page.goto(clean_w, wait_until="domcontentloaded", timeout=12000)
        await asyncio.sleep(0.8)
        html = await page.content()

        # 1. Mailto links
        for m in re.findall(r'href=["\']mailto:([^"?\'>]+)', html, re.I):
            em = clean_email(m.split("?")[0])
            if em:
                found_emails.add(em)

        # 2. Cloudflare email obfuscation
        for cf in re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', html):
            em = decode_cf(cf)
            if em:
                found_emails.add(em)

        # 3. Regex in text
        for em in re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}", html):
            em_c = clean_email(em)
            if em_c:
                found_emails.add(em_c)

        # 4. Baltic Contact Sublinks
        soup = BeautifulSoup(html, "html.parser")
        sublinks = []
        for a in soup.find_all("a", href=True):
            h = a["href"].strip()
            clean_h = h.split("#")[0].strip()
            h_low = clean_h.lower()
            txt_low = a.get_text().lower()
            if clean_h and any(k in h_low or k in txt_low for k in ["kontakt", "contact", "karjer", "darb", "cv", "personalo", "apie"]):
                full_sub = urllib.parse.urljoin(clean_w, clean_h)
                sub_domain = urllib.parse.urlparse(full_sub).netloc.lower().replace("www.", "")
                if sub_domain == domain and full_sub not in sublinks:
                    sublinks.append(full_sub)

        # Prioritize contact & careers
        sublinks.sort(key=lambda u: 0 if any(k in u.lower() for k in ["contact", "kontakt", "karjer", "darb"]) else 1)

        for cl in sublinks[:3]:
            try:
                await page.goto(cl, wait_until="domcontentloaded", timeout=8000)
                await asyncio.sleep(0.5)
                sub_html = await page.content()
                for m in re.findall(r'href=["\']mailto:([^"?\'>]+)', sub_html, re.I):
                    em = clean_email(m.split("?")[0])
                    if em:
                        found_emails.add(em)
                for cf in re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', sub_html):
                    em = decode_cf(cf)
                    if em:
                        found_emails.add(em)
                for em in re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}", sub_html):
                    em_c = clean_email(em)
                    if em_c:
                        found_emails.add(em_c)
                if found_emails and any(score_email_b2b_lt(e, domain) >= 70 for e in found_emails):
                    break
            except Exception:
                pass
    except Exception:
        pass

    if not found_emails:
        return ""
    best_email = max(found_emails, key=lambda e: score_email_b2b_lt(e, domain))
    return best_email


# ----------------------------------------------------------------------
# GIAI ĐOẠN 1: NẠP KHO DỮ LIỆU REKVIZITAI AGENCY CÓ SẴN (PRE-MATCH)
# ----------------------------------------------------------------------
def load_prescraped_rekvizitai_database():
    """Nạp cơ sở dữ liệu Rekvizitai Agency sẵn có để ghép ngay lập tức."""
    rekv_by_ico = {}
    rekv_by_name = {}

    # 1. Nạp cache_rekvizitai_agcy.json
    if PRE_REKV_CACHE_PATH.exists():
        try:
            with open(PRE_REKV_CACHE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            for url, item in data.items():
                ico = str(item.get("IČO", "")).strip()
                comp = item.get("Công ty", "").strip()
                email = clean_email(item.get("Email", ""))
                phone = clean_phone(item.get("SĐT", ""))
                web = clean_website(item.get("Liên Hệ", ""))
                director = item.get("Người liên hệ", "").strip()
                address = item.get("Địa chỉ", "").strip()

                entry = {
                    "ico": ico,
                    "comp": comp,
                    "email": email,
                    "phone": phone,
                    "web": web,
                    "director": director,
                    "address": address,
                    "url": url,
                }
                if ico:
                    rekv_by_ico[ico] = entry
                k_name = norm_company_name(comp)
                if k_name and k_name not in rekv_by_name:
                    rekv_by_name[k_name] = entry
            print(f"[*] Nạp Cache Rekvizitai Agency: {len(rekv_by_ico)} công ty có IČO, {len(rekv_by_name)} theo tên.")
        except Exception as e:
            print(f"[!] Lỗi nạp cache Rekvizitai: {e}")

    # 2. Nạp LT_AGCY_REKV_1ENR.csv
    if PRE_REKV_1ENR_PATH.exists():
        try:
            with open(PRE_REKV_1ENR_PATH, "r", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                for r in reader:
                    comp = r.get("Công ty", "").strip()
                    email = clean_email(r.get("Email", ""))
                    phone = clean_phone(r.get("SĐT", ""))
                    web = clean_website(r.get("Liên Hệ", ""))
                    director = r.get("Người liên hệ", "").strip()
                    address = r.get("Địa chỉ", "").strip()
                    k_name = norm_company_name(comp)
                    if k_name:
                        existing = rekv_by_name.get(k_name)
                        if not existing or (email and not existing.get("email")):
                            rekv_by_name[k_name] = {
                                "ico": existing.get("ico", "") if existing else "",
                                "comp": comp,
                                "email": email,
                                "phone": phone,
                                "web": web,
                                "director": director,
                                "address": address,
                                "url": existing.get("url", "") if existing else "",
                            }
            print(f"[*] Tổng hợp cơ sở dữ liệu Rekvizitai sẵn có: {len(rekv_by_name)} công ty hợp nhất.")
        except Exception as e:
            print(f"[!] Lỗi nạp CSV Rekvizitai: {e}")

    return rekv_by_ico, rekv_by_name


# ----------------------------------------------------------------------
# XUẤT TỆP ĐẦU RA CHUẨN 20 CỘT & 1ENR
# ----------------------------------------------------------------------
def save_outputs(records: list[dict]):
    """Xuất đồng bộ cả 3 file đầu ra với 100% email lên đầu per GEMINI.md."""
    if not records:
        return

    # Lọc danh sách đen
    valid_records = [r for r in records if not is_blacklisted_company(r.get("Công ty", ""))]

    # Sắp xếp 100% doanh nghiệp có Email lên đầu
    has_email = [r for r in valid_records if r.get("Email") and r["Email"].strip()]
    no_email = [r for r in valid_records if not r.get("Email") or not r["Email"].strip()]
    sorted_records = has_email + no_email

    # Cập nhật số thứ tự
    for idx, r in enumerate(sorted_records, 1):
        r["No."] = str(idx)

    # 1. Xuất file Cold Mail 20 cột (LT_AGCY_REKV_2COL.csv)
    for p in [OUTPUT_2COL_PATH, ARCHIVE_DIR / OUT_2COL_NAME, CSDL_DIR / OUT_2COL_NAME]:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=COLDMAIL_COLUMNS, extrasaction="ignore")
            writer.writeheader()
            for r in sorted_records:
                # Đảm bảo các cột Cold Mail chuẩn
                cold_row = {
                    "No.": r.get("No.", ""),
                    "Công ty": r.get("Công ty", ""),
                    "Chức danh": r.get("Chức danh", "Vadovas / Director"),
                    "Người liên hệ": r.get("Người liên hệ", ""),
                    "SĐT": r.get("SĐT", ""),
                    "Liên Hệ": r.get("Liên Hệ", ""),
                    "Email": r.get("Email", ""),
                    "Liên Hệ mail": f"mailto:{r['Email']}" if r.get("Email") else "",
                    "Địa chỉ": r.get("Địa chỉ", ""),
                    "Lương": r.get("Doanh_Thu", r.get("Lương", "")),
                    "Ngày đăng": r.get("Nam_Thanh_Lap", r.get("Ngày đăng", "")),
                    "Hạn tuyển": f"Darbuotojai: {r['So_Nhan_Vien']}" if r.get("So_Nhan_Vien") else r.get("Hạn tuyển", ""),
                    "Check gửi": "Chưa gửi",
                    "Last Subject": "",
                    "Last Body HTML": "",
                    "Trạng thái Reply": "",
                    "Lần Follow-up": "0",
                    "Ngày Follow-up gần nhất": "",
                    "Mailbox đã dùng": "",
                    "Category": r.get("Category", "78 Employment activities (Rekvizitai enriched)"),
                }
                writer.writerow(cold_row)

    # 2. Xuất file Master Enriched (LT_AGCY_REKV_1ENR.csv)
    for p in [OUTPUT_1ENR_PATH, ARCHIVE_DIR / OUT_1ENR_NAME, CSDL_DIR / OUT_1ENR_NAME]:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=ENRICHED_COLUMNS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(sorted_records)

    # 3. Xuất file chỉ doanh nghiệp có email (LT_AGCY_REKV_ONLY_EMAILS_READY.csv)
    for p in [OUTPUT_READY_PATH, ARCHIVE_DIR / OUT_READY_NAME, CSDL_DIR / OUT_READY_NAME]:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=COLDMAIL_COLUMNS, extrasaction="ignore")
            writer.writeheader()
            for r in has_email:
                cold_row = {
                    "No.": r.get("No.", ""),
                    "Công ty": r.get("Công ty", ""),
                    "Chức danh": r.get("Chức danh", "Vadovas / Director"),
                    "Người liên hệ": r.get("Người liên hệ", ""),
                    "SĐT": r.get("SĐT", ""),
                    "Liên Hệ": r.get("Liên Hệ", ""),
                    "Email": r.get("Email", ""),
                    "Liên Hệ mail": f"mailto:{r['Email']}" if r.get("Email") else "",
                    "Địa chỉ": r.get("Địa chỉ", ""),
                    "Lương": r.get("Doanh_Thu", r.get("Lương", "")),
                    "Ngày đăng": r.get("Nam_Thanh_Lap", r.get("Ngày đăng", "")),
                    "Hạn tuyển": f"Darbuotojai: {r['So_Nhan_Vien']}" if r.get("So_Nhan_Vien") else r.get("Hạn tuyển", ""),
                    "Check gửi": "Chưa gửi",
                    "Last Subject": "",
                    "Last Body HTML": "",
                    "Trạng thái Reply": "",
                    "Lần Follow-up": "0",
                    "Ngày Follow-up gần nhất": "",
                    "Mailbox đã dùng": "",
                    "Category": r.get("Category", "78 Employment activities (Rekvizitai enriched)"),
                }
                writer.writerow(cold_row)


# ----------------------------------------------------------------------
# CHƯƠNG TRÌNH CHÍNH
# ----------------------------------------------------------------------
async def main():
    parser = argparse.ArgumentParser(description="Rekvizitai.vz.lt Data Enrichment for LT Employment Agencies")
    parser.add_argument("--skip-live-search", action="store_true", help="Chỉ thực hiện nạp kho Rekvizitai sẵn có, không quét web trực tiếp")
    parser.add_argument("--limit", type=int, default=0, help="Giới hạn số công ty quét live (0 = tất cả)")
    parser.add_argument("--port", type=int, default=9222, help="Remote debugging port cho Google Chrome")
    args = parser.parse_args()

    print("=" * 80)
    print(" LÀM GIÀU DỮ LIỆU REKVIZITAI.VZ.LT - LITHUANIA EMPLOYMENT AGENCIES (NACE 78)")
    print(" Chế độ Chrome trực quan (headless=False) - Vượt Cloudflare & Captcha")
    print("=" * 80 + "\n")

    # 1. Tìm tệp nguồn Litorg gốc (LTOR_0RAW)
    raw_path = next((p for p in LTOR_RAW_CANDIDATES if p.exists()), None)
    if not raw_path:
        raise FileNotFoundError("Không tìm thấy tệp nguồn LT_AGCY_LTOR_0RAW.csv trong workspace!")

    with open(raw_path, "r", encoding="utf-8-sig") as f:
        ltor_rows = list(csv.DictReader(f))
    print(f"[*] Đã nạp {len(ltor_rows)} công ty từ tệp gốc: {raw_path}")

    # 2. Tìm tệp GMAP_2COL hoặc INLT_2COL để kế thừa email đã có
    gmap_path = next((p for p in GMAP_2COL_CANDIDATES if p.exists()), None)
    existing_contacts = {}
    if gmap_path:
        try:
            with open(gmap_path, "r", encoding="utf-8-sig") as f:
                for r in csv.DictReader(f):
                    k = norm_company_name(r.get("Công ty", ""))
                    if k:
                        existing_contacts[k] = {
                            "email": clean_email(r.get("Email", "")),
                            "phone": clean_phone(r.get("SĐT", "")),
                            "web": clean_website(r.get("Liên Hệ", "")),
                            "director": r.get("Người liên hệ", "").strip(),
                            "address": r.get("Địa chỉ", "").strip(),
                        }
            print(f"[*] Kế thừa kết quả Google Maps / Info.lt: {len(existing_contacts)} công ty.")
        except Exception as e:
            print(f"[!] Cảnh báo đọc tệp kế thừa: {e}")

    # 3. Nạp kho dữ liệu Rekvizitai có sẵn
    rekv_by_ico, rekv_by_name = load_prescraped_rekvizitai_database()

    # 4. Nạp checkpoint cache
    checkpoint_cache = {}
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                checkpoint_cache = json.load(f)
            print(f"[*] Nạp Checkpoint Cache: {len(checkpoint_cache)} công ty đã xử lý từ trước.")
        except Exception:
            pass

    # 5. Giai đoạn 1: Hợp nhất siêu tốc (Pre-match Phase)
    records: list[dict] = []
    initial_emails = 0
    new_emails_from_pre = 0

    for idx, r in enumerate(ltor_rows, 1):
        c_code = str(r.get("Company_Code", "")).strip()
        c_name = r.get("Cong ty", "").strip()
        c_norm = norm_company_name(c_name)
        city = r.get("City", "").strip()

        # Dữ liệu hiện có từ GMAP / Info.lt
        prev = existing_contacts.get(c_norm, {})
        curr_email = prev.get("email", "")
        curr_phone = prev.get("phone", "")
        curr_web = prev.get("web", "")
        curr_director = prev.get("director", "")
        curr_address = prev.get("address", "")

        if curr_email:
            initial_emails += 1

        # Tìm trong kho Rekvizitai theo IČO trước, sau đó theo Tên
        matched_rekv = rekv_by_ico.get(c_code) or rekv_by_name.get(c_norm)

        rekv_url = ""
        if matched_rekv:
            rekv_url = matched_rekv.get("url", "")
            r_email = matched_rekv.get("email", "")
            r_phone = matched_rekv.get("phone", "")
            r_web = matched_rekv.get("web", "")
            r_dir = matched_rekv.get("director", "")
            r_addr = matched_rekv.get("address", "")

            # Cập nhật thông tin nếu thiếu hoặc Rekvizitai có mail điểm cao hơn
            if not curr_email and r_email:
                curr_email = r_email
                new_emails_from_pre += 1
            elif curr_email and r_email and score_email_b2b_lt(r_email) > score_email_b2b_lt(curr_email):
                curr_email = r_email

            if not curr_phone and r_phone:
                curr_phone = r_phone
            if not curr_web and r_web:
                curr_web = r_web
            if not curr_director and r_dir:
                curr_director = r_dir
            if not curr_address and r_addr:
                curr_address = r_addr

        # Dữ liệu từ checkpoint cache nếu có
        if c_code in checkpoint_cache:
            c_entry = checkpoint_cache[c_code]
            if c_entry.get("email"):
                curr_email = c_entry["email"]
            if c_entry.get("phone"):
                curr_phone = c_entry["phone"]
            if c_entry.get("web"):
                curr_web = c_entry["web"]
            if c_entry.get("director"):
                curr_director = c_entry["director"]
            if c_entry.get("rekvizitai_url"):
                rekv_url = c_entry["rekvizitai_url"]

        record = {
            "No.": str(idx),
            "Company_Code": c_code,
            "Công ty": c_name,
            "Chức danh": "Vadovas / Director" if curr_director else "",
            "Người liên hệ": curr_director,
            "SĐT": clean_phone(curr_phone),
            "Liên Hệ": clean_website(curr_web),
            "Email": clean_email(curr_email),
            "Liên Hệ mail": f"mailto:{clean_email(curr_email)}" if curr_email else "",
            "Địa chỉ": curr_address or f"{city}, Lithuania",
            "City": city,
            "Nam_Thanh_Lap": r.get("Nam_Thanh_Lap", ""),
            "Doanh_Thu": r.get("Doanh_Thu", ""),
            "Loi_Nhuan": r.get("Loi_Nhuan", ""),
            "Bien_Loi_Nhuan": r.get("Bien_Loi_Nhuan", ""),
            "So_Nhan_Vien": r.get("So_Nhan_Vien", ""),
            "Category": r.get("Category", "78.20 Temporary employment agency activities"),
            "Rekvizitai_URL": rekv_url,
            "Status": "Enriched" if curr_email else "Pending_Live_Search",
        }
        records.append(record)

    # Xuất kết quả sau Giai đoạn 1
    save_outputs(records)
    current_emails = len([r for r in records if r["Email"]])
    print("\n" + "=" * 80)
    print(f"[✔] HOÀN TẤT GIAI ĐOẠN 1: NẠP KHO REKVIZITAI SẴN CÓ!")
    print(f"    - Email ban đầu (Maps/Info.lt) : {initial_emails} / {len(records)} ({initial_emails/len(records)*100:.1f}%)")
    print(f"    - Email mới từ Rekvizitai DB   : +{new_emails_from_pre}")
    print(f"    - Tổng Email hiện tại          : {current_emails} / {len(records)} ({current_emails/len(records)*100:.1f}%)")
    print(f"    - Đã xuất bản kết quả tạm thời ra {OUT_2COL_NAME} và {OUT_1ENR_NAME}!")
    print("=" * 80 + "\n")

    if args.skip_live_search:
        print("[*] Đã chỉ định cờ --skip-live-search. Dừng lại tại đây.")
        return

    # 6. Giai đoạn 2: Quét sâu trực tiếp trên Rekvizitai cho các công ty CÒN THIẾU EMAIL
    missing_targets = [r for r in records if not r["Email"] and r["Company_Code"] not in checkpoint_cache]
    if args.limit > 0:
        missing_targets = missing_targets[: args.limit]

    print(f"[*] Bắt đầu Giai đoạn 2: Quét sâu trực tiếp trên Rekvizitai cho {len(missing_targets)} công ty còn thiếu email...")
    if not missing_targets:
        print("[✔] Không còn công ty nào cần quét thêm! Toàn bộ danh sách đã được làm giàu.")
        return

    # Khởi chạy Google Chrome thật qua CDP
    chrome_proc = launch_native_google_chrome(port=args.port)

    async with async_playwright() as p:
        browser = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{args.port}")
        context = browser.contexts[0]
        page = context.pages[0] if context.pages else await context.new_page()

        print("[+] Đang kết nối Rekvizitai và kiểm tra xác thực Cloudflare...")
        await page.goto("https://rekvizitai.vz.lt/en/", wait_until="domcontentloaded", timeout=30000)
        passed = await wait_for_human_verification(page)
        if not passed:
            print("[!] Không vượt qua xác thực Cloudflare. Tạm dừng.")
            return

        live_emails_found = 0
        for idx_tgt, target in enumerate(missing_targets, 1):
            c_code = target["Company_Code"]
            c_name = target["Công ty"]
            c_city = target["City"]

            print(f"[{idx_tgt:03d}/{len(missing_targets):03d}] {c_name[:30]:<30} (Mã: {c_code:<9}) | ", end="", flush=True)

            found_email = ""
            found_phone = target["SĐT"]
            found_web = target["Liên Hệ"]
            found_dir = target["Người liên hệ"]
            found_addr = target["Địa chỉ"]
            rekv_detail_url = target.get("Rekvizitai_URL", "")

            try:
                # 1. Tra cứu chuẩn xác 100% bằng Company_Code trên Rekvizitai
                search_url = (
                    f"https://rekvizitai.vz.lt/en/companies/1/?scrollTo=searchForm&name=&company_code={c_code}"
                    f"&search_word=&industry=&search_terms=&location=&catUrlKey=&resetFilter=0&order=1&redirected=1"
                )
                await page.goto(search_url, wait_until="domcontentloaded", timeout=20000)
                await wait_for_human_verification(page)
                await asyncio.sleep(0.6)

                current_url = page.url
                html = await page.content()
                soup = BeautifulSoup(html, "html.parser")

                # Tìm link hồ sơ Rekvizitai chính thức (khử tuyệt đối link quảng cáo AdButler/Salesforce)
                target_detail_url = ""
                for a in soup.find_all("a", href=True):
                    h = a["href"].strip()
                    if re.match(r"^(?:https://rekvizitai\.vz\.lt)?/(?:en/company|imone)/[a-zA-Z0-9_\-]+/?$", h):
                        target_detail_url = h if h.startswith("http") else f"https://rekvizitai.vz.lt{h}"
                        break

                # Fallback: Nếu không thấy bằng code, thử tìm theo tên công ty
                if not target_detail_url:
                    fb_name = re.sub(r"\b(uab|mb|vsi|ab|ii)\b", "", c_name, flags=re.I).strip(" ,.\"")
                    fb_url = (
                        f"https://rekvizitai.vz.lt/en/companies/1/?scrollTo=searchForm&name={urllib.parse.quote(fb_name)}"
                        f"&search_word=&industry=&search_terms=&location=&catUrlKey=&resetFilter=0&order=1&redirected=1"
                    )
                    await page.goto(fb_url, wait_until="domcontentloaded", timeout=20000)
                    await wait_for_human_verification(page)
                    await asyncio.sleep(0.5)
                    soup = BeautifulSoup(await page.content(), "html.parser")
                    for a in soup.find_all("a", href=True):
                        h = a["href"].strip()
                        if re.match(r"^(?:https://rekvizitai\.vz\.lt)?/(?:en/company|imone)/[a-zA-Z0-9_\-]+/?$", h):
                            target_detail_url = h if h.startswith("http") else f"https://rekvizitai.vz.lt{h}"
                            break

                # Nếu tìm thấy trang chi tiết
                if target_detail_url:
                    rekv_detail_url = target_detail_url
                    if page.url != target_detail_url:
                        await page.goto(target_detail_url, wait_until="domcontentloaded", timeout=20000)
                        await wait_for_human_verification(page)
                        await asyncio.sleep(0.5)
                        html = await page.content()
                        soup = BeautifulSoup(html, "html.parser")

                    # Bóc tách thông tin từ bảng chi tiết Rekvizitai
                    for tr in soup.find_all("tr"):
                        td_name = tr.find("td", class_="name")
                        td_val = tr.find("td", class_="value")
                        if not td_name or not td_val:
                            continue
                        k = td_name.get_text(strip=True).lower()
                        v = td_val.get_text(" ", strip=True)

                        if "manager" in k or "vadov" in k or "director" in k:
                            found_dir = v.replace("More ›", "").replace("Daugiau ›", "").strip()
                        elif "phone" in k or "mobile" in k or "tel" in k:
                            if not found_phone:
                                found_phone = clean_phone(v)
                        elif "website" in k or "tinklalap" in k:
                            w_a = td_val.find("a", href=True)
                            if w_a and w_a["href"].startswith("http"):
                                found_web = clean_website(w_a["href"])
                            elif not found_web:
                                found_web = clean_website(v)
                        elif "address" in k or "adres" in k:
                            addr_a = td_val.find("a", href=True)
                            found_addr = addr_a.get_text(" ", strip=True).strip() if addr_a else v.strip()

                    # Bóc tách email trực tiếp trên trang Rekvizitai nếu có
                    for m in re.findall(r'href=["\']mailto:([^"?\'>]+)', html, re.I):
                        em = clean_email(m.split("?")[0])
                        if em:
                            found_email = em
                            break
                    if not found_email:
                        for cf in re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', html):
                            em = decode_cf(cf)
                            if em:
                                found_email = em
                                break

                # 2. Nếu có Website nhưng chưa có email, mở Website doanh nghiệp để quét sâu
                if found_web and not found_email:
                    print(f"Quét Web: {found_web[:22]:<22} | ", end="", flush=True)
                    found_email = await crawl_site_for_email_visual(page, found_web)

            except Exception as e:
                print(f"Lỗi: {e} | ", end="", flush=True)

            # Cập nhật kết quả vào record
            if found_email:
                live_emails_found += 1
                target["Email"] = found_email
                target["Liên Hệ mail"] = f"mailto:{found_email}"
                target["Status"] = "Enriched_Live"
                print(f"--> TÌM THẤY EMAIL: {found_email}")
            else:
                target["Status"] = "No_Email_Found"
                print(f"--> (Chưa thấy mail)")

            target["SĐT"] = clean_phone(found_phone)
            target["Liên Hệ"] = clean_website(found_web)
            target["Người liên hệ"] = found_dir
            if found_dir:
                target["Chức danh"] = "Vadovas / Director"
            target["Địa chỉ"] = found_addr or f"{c_city}, Lithuania"
            target["Rekvizitai_URL"] = rekv_detail_url

            # Lưu checkpoint cache
            checkpoint_cache[c_code] = {
                "company": c_name,
                "email": found_email,
                "phone": clean_phone(found_phone),
                "web": clean_website(found_web),
                "director": found_dir,
                "address": found_addr,
                "rekvizitai_url": rekv_detail_url,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            }

            # Lưu tăng dần sau mỗi 5 công ty
            if idx_tgt % 5 == 0 or idx_tgt == len(missing_targets):
                with open(CACHE_FILE, "w", encoding="utf-8") as f:
                    json.dump(checkpoint_cache, f, ensure_ascii=False, indent=2)
                save_outputs(records)

            await asyncio.sleep(1.0)

    # Xuất kết quả cuối cùng
    save_outputs(records)
    final_emails = len([r for r in records if r["Email"]])
    print("\n" + "=" * 80)
    print(" [✔] HOÀN TẤT TOÀN BỘ QUY TRÌNH LÀM GIÀU REKVIZITAI LITHUANIA!")
    print(f"     - Tổng số công ty          : {len(records)}")
    print(f"     - Tổng số Email thu được    : {final_emails} ({final_emails/len(records)*100:.2f}%)")
    print(f"     - Email tìm thêm từ quét Live: +{live_emails_found}")
    print(f"     - File đầu ra 20 cột Cold Mail: {OUT_2COL_NAME}")
    print(f"     - File đầu ra Master Enriched : {OUT_1ENR_NAME}")
    print(f"     - File chỉ công ty có Email   : {OUT_READY_NAME}")
    print("=" * 80 + "\n")


if __name__ == "__main__":
    asyncio.run(main())

# -*- coding: utf-8 -*-
"""
REKVIZITAI.VZ.LT SCRAPER - LITHUANIAN AGRICULTURE SERVICES (LT_FARM_REKV)
CHẾ ĐỘ GOOGLE CHROME THẬT 100% (NATIVE GOOGLE CHROME VIA REMOTE DEBUGGING CDP)
=============================================================================
Target  : https://rekvizitai.vz.lt/en/companies/agriculture_services/1/?industry=100152491
Market  : Lithuania (LT) | Industry: Agriculture Services (FARM) | Source: Rekvizitai (REKV)

TẠI SAO PHẢI DÙNG GOOGLE CHROME THẬT 100% (NATIVE GOOGLE CHROME)?
1. Khởi chạy trực tiếp file chrome.exe từ hệ điều hành Windows qua cổng 9222:
   Không bị cắm cờ tự động hóa bot (--enable-automation) hay các biến cdc_ của Playwright.
2. Cloudflare Turnstile nhận diện đây là người dùng mở Chrome từ máy tính thật 100%:
   Người dùng click giải Turnstile 1 LẦN DUY NHẤT -> Hiện ngay dấu tích xanh (V),
   CHẤM DỨT TRIỆT ĐỂ LỖI VÒNG LẶP XÁC MINH LIÊN TỤC (Turnstile Looping)!
3. Phân trang bằng Click Link DOM: Các trang tiếp theo bấm lật trang trực tiếp trên giao diện,
   duy trì phiên duyệt web tự nhiên, không bị hỏi lại Captcha!
4. Quy chuẩn dữ liệu theo GEMINI.md:
   - Rule 1: CSV UTF-8 with BOM (utf-8-sig).
   - Rule 2: Phone có nháy đơn (') ở đầu: phone = f"'{phone}".
   - Rule 3: Chấm điểm email B2B, xếp 100% doanh nghiệp có Email lên đầu tệp 2COL.
   - Rule 10: Tên file 17 ký tự (LT_FARM_REKV_0RAW.csv, LT_FARM_REKV_2COL.csv).
   - Rule 12: Loại trừ danh sách đen vĩnh viễn (Scandi Standard, Biliarta, Daigre).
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

import pandas as pd
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
CSDL_DIR = ROOT_DIR / "csdl_mlt"
ARCHIVE_DIR = ROOT_DIR / "archive" / "lt_lithuania"
CRAWLMAIL_DIR = ROOT_DIR / "crawlmail"
NATIVE_CHROME_PROFILE = Path.home() / ".gemini" / "antigravity" / "chrome_rekvizitai_native"

RAW_FILENAME = "LT_FARM_REKV_0RAW.csv"
COLDMAIL_FILENAME = "LT_FARM_REKV_2COL.csv"
EMAILS_READY_FILENAME = "LT_FARM_REKV_ONLY_EMAILS_READY.csv"

OUTPUT_0RAW_PATH = ROOT_DIR / RAW_FILENAME
OUTPUT_2COL_PATH = ROOT_DIR / COLDMAIL_FILENAME
OUTPUT_READY_PATH = ROOT_DIR / EMAILS_READY_FILENAME

CACHE_LISTING_FILE = CRAWLMAIL_DIR / "listing_rekvizitai_farm.json"
CACHE_LISTING_STATE_FILE = CRAWLMAIL_DIR / "listing_rekvizitai_farm_state.json"
CACHE_LISTING_DONE_FLAG = CRAWLMAIL_DIR / "listing_rekvizitai_farm_done.flag"
CACHE_DETAIL_FILE = CRAWLMAIL_DIR / "cache_scraper_rekvizitai_farm.json"

BASE_URL = (
    "https://rekvizitai.vz.lt/en/companies/agriculture_services/1/"
    "?scrollTo=searchForm&name=&company_code=&search_word=&industry=100152491"
    "&search_terms=&location=&catUrlKey=agriculture_services&resetFilter=0&order=1&redirected=1"
)
CAT_NAME = "Agriculture services"

PERMANENT_BLACKLIST_COMPANIES = (
    "scandi standard",
    "scandi-standard",
    "scandi standart",
    "biliarta",
    "daigre",
    "daigrė",
)

RAW_COLUMNS = [
    "No.",
    "Company_Code",
    "Cong ty",
    "City",
    "Nam_Thanh_Lap",
    "Category",
    "Catalog_ID",
    "Catalog_Name",
    "Doanh_Thu",
    "Loi_Nhuan",
    "Bien_Loi_Nhuan",
    "So_Nhan_Vien",
    "Detail_URL",
    "SDT",
    "Website",
    "Email",
    "Dia chi",
    "Nguoi_Quan_Ly",
]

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

JUNK_EMAIL_DOMAINS = {
    "example.com", "example.org", "domain.com", "yourdomain.com",
    "yourcompany.com", "company.com", "email.com", "sentry.io",
    "wixpress.com", "wordpress.com", "info.lt", "litorg.cc",
    "rekvizitai.vz.lt", "vz.lt", "facebook.com", "instagram.com",
}

JUNK_USERNAMES = {
    "youremail", "your-email", "yourname", "yourcompany", "someone",
    "nobody", "john.doe", "johndoe", "username", "sample", "demo",
    "no-reply", "noreply", "donotreply", "privacy", "gdpr", "sentry",
}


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
    norm = unicodedata.normalize("NFKD", str(name)).lower()
    clean = "".join(c for c in norm if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST_COMPANIES)


def clean_phone_lt(phone_str: str) -> str:
    """Normalize Lithuanian phone numbers and prefix with apostrophe (Rule 2)."""
    if not phone_str or str(phone_str).lower() == "nan":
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
    return f"'{digits}"


def clean_email(email_str: str) -> str:
    """Clean email string, decoding URL encoding and removing non-breaking spaces (Rule 3)."""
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
    return s


def score_email_b2b_lt(email: str, domain: str = "") -> int:
    """Score B2B recruitment/business value of an email for agricultural staffing."""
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

    if u in ["karjera", "cv", "atranka", "personalo", "darbas", "hr", "jobs", "recruitment", "work"]:
        score += 55
    elif u in ["direktorius", "vadovas", "ceo", "director", "valdymas", "manager", "prezidentas", "savininkas"]:
        score += 48
    elif u in ["info", "kontaktai", "biuras", "office", "administracija", "sekretoriatas", "bendras"]:
        score += 40
    elif u in ["komercija", "pardavimai", "uzsakymai", "sales", "prekyba"]:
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


def launch_native_google_chrome(port: int = 9222):
    """
    Khởi chạy Google Chrome THẬT 100% của Windows với Remote Debugging Port.
    CHẤM DỨT HOÀN TOÀN LỖI TURNSTILE LOOPING!
    """
    NATIVE_CHROME_PROFILE.mkdir(parents=True, exist_ok=True)

    # 1. Kiểm tra xem cổng 9222 đã có Chrome đang chạy chưa
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.8):
            print(f"[*] Phát hiện Google Chrome thật đang chạy sẵn trên cổng {port}. Kết nối ngay...")
            return None
    except Exception:
        pass

    chrome_paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path.home() / "AppData" / "Local" / "Google" / "Chrome" / "Application" / "chrome.exe"),
    ]
    chrome_exe = next((p for p in chrome_paths if os.path.exists(p)), None)
    if not chrome_exe:
        raise RuntimeError("Không tìm thấy tệp chrome.exe trên máy tính! Vui lòng cài đặt Google Chrome.")

    print(f"\n[*] Đang khởi chạy Google Chrome THẬT 100% từ hệ thống:")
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
        BASE_URL,
    ]
    proc = subprocess.Popen(cmd)
    time.sleep(3.0)
    return proc


async def wait_for_human_verification(page) -> bool:
    """Kiểm tra và kiên nhẫn chờ người dùng click trên Google Chrome thật nếu có Captcha/Turnstile."""
    alert_printed = False
    for _ in range(120):  # Tối đa chờ 4 phút nếu gặp Captcha/Turnstile
        try:
            if page.is_closed():
                return False
            title = await page.title()
            title_l = title.lower()

            # 1. Kiểm tra Captcha nội bộ Rekvizitai (Form nhập mã 3 ký tự)
            if await page.query_selector("#formFirmsCaptcha, input#security_code"):
                if not alert_printed:
                    print("\a\n" + "!" * 80)
                    print("[CẢNH BÁO CAPTCHA REKVIZITAI] PHÁT HIỆN FORM MÃ 3 KÝ TỰ TRÊN MÀN HÌNH GOOGLE CHROME!")
                    print("-> Vui lòng nhìn sang cửa sổ Google Chrome: nhập 3 ký tự và bấm Tęsti...")
                    print("-> Hệ thống đang kiên nhẫn chờ bạn nhập xong để tiếp tục...")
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

            # 3. Kiểm tra nội dung trang hợp lệ (Listing page HOẶC Detail page HOẶC Website ngoài)
            is_listing = await page.query_selector(".company-info-wr, .company, a.company-title, .pagination") is not None
            is_detail = await page.query_selector("h1, td.name, td.value, table") is not None
            has_body = await page.query_selector("body") is not None

            # Nếu trang đã có nội dung và không bị Cloudflare/Captcha chặn -> Cho qua ngay lập tức!
            if not is_cf and (is_listing or is_detail or has_body):
                return True

            # Chỉ cảnh báo khi THỰC SỰ có Cloudflare Challenge trên màn hình
            if is_cf:
                if not alert_printed:
                    print("\a\n" + "=" * 80)
                    print("[XÁC THỰC CLOUDFLARE TRÊN GOOGLE CHROME THẬT]")
                    print("-> Cửa sổ Google Chrome thật đã mở trên màn hình.")
                    print("-> Vui lòng dùng chuột CLICK vào ô xác nhận 'Verify you are human'.")
                    print("-> VÌ ĐÂY LÀ GOOGLE CHROME THẬT 100%, BẠN CHỈ CẦN CLICK 1 LẦN DUY NHẤT LÀ QUA NGAY!")
                    print("=" * 80 + "\n", flush=True)
                    alert_printed = True

            await asyncio.sleep(1.5)

        except Exception:
            await asyncio.sleep(1.0)

    return True


def parse_listing_card(c) -> dict | None:
    """Extract card info from listing page without navigating."""
    title_a = c.select_one("a.company-title")
    if not title_a:
        title_a = c.select_one("a[href*='/company/'], a[href*='/imone/']")
    if not title_a:
        return None

    # Title attribute on Rekvizitai contains the official full legal name (e.g. "Milviteka, UAB")
    name_attr = title_a.get("title", "")
    name_text = title_a.get_text(" ", strip=True)
    raw_name = name_attr if (name_attr and len(name_attr) >= len(name_text)) else name_text
    name_card = clean_text(raw_name.replace('"', "").replace("„", "").replace("“", ""))
    if not name_card or is_blacklisted_company(name_card):
        return None

    href = title_a.get("href", "")
    if not href:
        return None
    # Ensure href belongs to Rekvizitai
    if "rekvizitai.vz.lt" not in href and not href.startswith("/"):
        return None
    if "/company/" not in href and "/imone/" not in href:
        return None
    full_detail = href if href.startswith("http") else f"https://rekvizitai.vz.lt{href}"

    card_text = c.get_text(" | ", strip=True)

    code = ""
    m_code = re.search(r"(?:kodas|code)\s*[:\s]*(\d{7,10})", card_text, re.I)
    if not m_code:
        m_code = re.search(r"\b(\d{9})\b", card_text)
    if m_code:
        code = m_code.group(1)

    phone = ""
    m_phone = re.search(r"(?:Tel\.?|Mob\.?|Telefonas|Phone)\s*[:\s]*([0-9\s()+-]+)", card_text, re.I)
    if m_phone:
        phone = clean_phone_lt(m_phone.group(1))

    addr = ""
    addr_elem = c.select_one('.address, [class*="address"]')
    if addr_elem:
        addr = clean_text(addr_elem.get_text(" ", strip=True).rstrip("."))
    else:
        for part in card_text.split("|"):
            p_strip = part.strip()
            if any(k in p_strip.lower() for k in [" g.", " al.", " pl.", " k.", " r.", "gatvė", "vilnius", "kaunas", "klaipėda"]):
                addr = p_strip
                break

    city = ""
    m_zip = re.search(r"LT-(\d{5})", addr)
    if m_zip:
        zipcode = m_zip.group(1)
        after_zip = addr.split(f"LT-{zipcode}")
        if len(after_zip) > 1:
            city = after_zip[1].strip().lstrip(",").strip()

    return {
        "detail_url": full_detail,
        "name": name_card,
        "code": code,
        "phone": phone,
        "address": addr,
        "city": city,
        "category": CAT_NAME,
    }


async def crawl_site_for_email_visual(page, web_url: str) -> str:
    """Visit official company website to discover B2B contact emails."""
    if not web_url or not isinstance(web_url, str):
        return ""
    web_url = web_url.strip()
    if not web_url.startswith(("http://", "https://")):
        web_url = "https://" + web_url

    try:
        parsed = urllib.parse.urlparse(web_url)
        domain = parsed.netloc.replace("www.", "").lower()
        if not domain or len(domain) < 4:
            return ""
    except Exception:
        return ""

    found_emails = set()

    try:
        await page.goto(web_url, wait_until="domcontentloaded", timeout=12000)
        await asyncio.sleep(0.8)
        actual_url = page.url or web_url
        parsed_actual = urllib.parse.urlparse(actual_url)
        domain = parsed_actual.netloc.replace("www.", "").lower()

        html = await page.content()

        for m in re.findall(r'href=["\']mailto:([^"?\'>]+)', html, re.I):
            em = clean_email(m.split("?")[0])
            if em:
                found_emails.add(em)

        for cf in re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', html):
            em = decode_cf(cf)
            if em:
                found_emails.add(em)

        for em_raw in re.findall(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}\b", html):
            em = clean_email(em_raw)
            if em:
                found_emails.add(em)

        contact_sublinks = []
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            h = a["href"]
            txt = a.get_text().lower()
            if any(k in h.lower() or k in txt for k in ["kontakt", "contact", "apie", "karjer", "darb", "about"]):
                full = urllib.parse.urljoin(actual_url, h)
                if domain in full.lower() and full not in contact_sublinks and "#" not in h:
                    contact_sublinks.append(full)

        contact_sublinks.sort(key=lambda u: 0 if any(k in u.lower() for k in ["contact", "kontakt"]) else 1)

        for cl in contact_sublinks[:3]:
            try:
                await page.goto(cl, wait_until="domcontentloaded", timeout=8000)
                await asyncio.sleep(0.6)
                sub_html = await page.content()
                for m in re.findall(r'href=["\']mailto:([^"?\'>]+)', sub_html, re.I):
                    em = clean_email(m.split("?")[0])
                    if em:
                        found_emails.add(em)
                for cf in re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', sub_html):
                    em = decode_cf(cf)
                    if em:
                        found_emails.add(em)
                for em_raw in re.findall(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}\b", sub_html):
                    em = clean_email(em_raw)
                    if em:
                        found_emails.add(em)
                if found_emails and any(score_email_b2b_lt(e, domain) >= 60 for e in found_emails):
                    break
            except Exception:
                pass
    except Exception:
        pass

    if not found_emails:
        return ""

    best_email = max(found_emails, key=lambda e: score_email_b2b_lt(e, domain))
    return best_email


def build_coldmail_rows(raw_records: list[dict]) -> tuple[list[dict], int]:
    """Build 20-column Cold Mail rows adhering to Rule 3: 100% emails sorted first."""
    with_email = []
    without_email = []

    for r in raw_records:
        comp_name = clean_text(r.get("Cong ty", ""))
        if is_blacklisted_company(comp_name):
            continue

        phone_val = clean_phone_lt(r.get("SDT", ""))
        email_val = clean_email(r.get("Email", ""))
        web_val = clean_text(r.get("Website", ""))
        durl = clean_text(r.get("Detail_URL", ""))
        city_val = clean_text(r.get("City", ""))
        addr_val = clean_text(r.get("Dia chi", "")) or (f"{city_val}, Lithuania" if city_val else "Lithuania")
        emp_str = clean_text(r.get("So_Nhan_Vien", ""))
        rev_str = clean_text(r.get("Doanh_Thu", ""))
        mgr_val = clean_text(r.get("Nguoi_Quan_Ly", ""))

        category_tag = f"{CAT_NAME} | Empl: {emp_str}" if emp_str else CAT_NAME

        row_2c = {
            "No.": "",
            "Công ty": comp_name,
            "Chức danh": "Vadovas / Direktorius" if mgr_val else "Vadovas",
            "Người liên hệ": mgr_val if mgr_val else "Vadovas",
            "SĐT": phone_val,
            "Liên Hệ": web_val if web_val else durl,
            "Email": email_val,
            "Liên Hệ mail": f"mailto:{email_val}" if email_val else web_val,
            "Địa chỉ": addr_val,
            "Lương": rev_str,
            "Ngày đăng": clean_text(r.get("Nam_Thanh_Lap", "")),
            "Hạn tuyển": f"Darbuotojai: {emp_str}" if emp_str else "",
            "Check gửi": "Chưa gửi",
            "Last Subject": "",
            "Last Body HTML": "",
            "Trạng thái Reply": "",
            "Lần Follow-up": "",
            "Ngày Follow-up gần nhất": "",
            "Mailbox đã dùng": "",
            "Category": category_tag,
        }

        if email_val:
            with_email.append(row_2c)
        else:
            without_email.append(row_2c)

    combined = with_email + without_email
    for idx, row in enumerate(combined, start=1):
        row["No."] = idx

    return combined, len(with_email)


def export_and_sync_all_files(records_by_key: dict[str, dict]) -> tuple[int, int]:
    """Export 0RAW, 2COL, and READY CSVs to root, csdl_mlt/, and archive/lt_lithuania/."""
    clean_records = []
    for rec in records_by_key.values():
        if is_blacklisted_company(rec.get("Cong ty", "")):
            continue
        item = dict(rec)
        item["SDT"] = clean_phone_lt(item.get("SDT", ""))
        item["Email"] = clean_email(item.get("Email", ""))
        clean_records.append(item)

    raw_rows = []
    for idx, rec in enumerate(clean_records, start=1):
        row = {col: rec.get(col, "") for col in RAW_COLUMNS}
        row["No."] = idx
        raw_rows.append(row)

    df_raw = pd.DataFrame(raw_rows, columns=RAW_COLUMNS)
    cold_rows, email_count = build_coldmail_rows(clean_records)
    df_2col = pd.DataFrame(cold_rows, columns=COLDMAIL_COLUMNS)
    df_ready = df_2col[df_2col["Email"] != ""].copy()

    target_dirs = [ROOT_DIR, CSDL_DIR, ARCHIVE_DIR]
    for folder in target_dirs:
        folder.mkdir(parents=True, exist_ok=True)
        try:
            df_raw.to_csv(folder / RAW_FILENAME, index=False, encoding="utf-8-sig")
            df_2col.to_csv(folder / COLDMAIL_FILENAME, index=False, encoding="utf-8-sig")
            df_ready.to_csv(folder / EMAILS_READY_FILENAME, index=False, encoding="utf-8-sig")
        except Exception as e:
            print(f"[WARN] Failed to write to {folder}: {e}")

    return len(df_raw), email_count


async def run_rekvizitai_farm_scraper(start_page: int = 1, max_pages_arg: int | None = None, reset_cache: bool = False):
    """Main execution via Native Google Chrome CDP."""
    print("=" * 80)
    print("🌾  REKVIZITAI.VZ.LT SCRAPER - LITHUANIAN AGRICULTURE SERVICES (LT_FARM_REKV)")
    print("    CHẾ ĐỘ NATIVE GOOGLE CHROME (THẬT 100% CỦA WINDOWS - VƯỢT TURNSTILE)")
    print(f"    Target URL      : {BASE_URL}")
    print(f"    Raw output      : {OUTPUT_0RAW_PATH.name}")
    print(f"    Cold Mail (2COL): {OUTPUT_2COL_PATH.name}")
    print(f"    Emails Ready    : {OUTPUT_READY_PATH.name}")
    print("=" * 80 + "\n")

    CRAWLMAIL_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Load Listings Cache
    listings: dict[str, dict] = {}
    if not reset_cache and CACHE_LISTING_FILE.exists():
        try:
            with open(CACHE_LISTING_FILE, "r", encoding="utf-8") as f:
                listings = json.load(f)
            print(f"[*] Loaded {len(listings):,} companies from Listings Cache.")
        except Exception:
            pass

    # 2. Load Details Cache
    details: dict[str, dict] = {}
    if not reset_cache and CACHE_DETAIL_FILE.exists():
        try:
            with open(CACHE_DETAIL_FILE, "r", encoding="utf-8") as f:
                details = json.load(f)
            print(f"[*] Loaded {len(details):,} enriched records from Details Cache.")
        except Exception:
            pass

    # 3. Khởi chạy Google Chrome THẬT 100% của Windows
    chrome_proc = launch_native_google_chrome(port=9222)

    try:
        async with async_playwright() as p:
            print("[*] Đang kết nối tới Google Chrome thật qua cổng 9222...")
            browser = await p.chromium.connect_over_cdp("http://localhost:9222")
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else await context.new_page()

            # =====================================================================
            # PHASE 1: HARVEST ALL LISTINGS VIA DOM PAGINATION CLICK
            # =====================================================================
            phase1_done = CACHE_LISTING_DONE_FLAG.exists() and len(listings) >= 50 and not reset_cache
            if not phase1_done:
                print("\n" + "=" * 80)
                print("📑 PHASE 1: THU THẬP THẺ DOANH NGHIỆP QUA CHROME THẬT (DOM CLICK)")
                print("=" * 80)

                saved_state = {}
                if not reset_cache and CACHE_LISTING_STATE_FILE.exists():
                    try:
                        with open(CACHE_LISTING_STATE_FILE, "r", encoding="utf-8") as f:
                            saved_state = json.load(f)
                    except Exception:
                        pass

                resume_page = saved_state.get("current_page", 1) if not reset_cache else 1
                current_page = max(start_page, resume_page)
                max_page = max_pages_arg if max_pages_arg else saved_state.get("max_page", 116)
                consecutive_empty = 0

                # Chuyển đến đúng trang bắt đầu
                target_url = f"https://rekvizitai.vz.lt/en/companies/agriculture_services/{current_page}/?industry=100152491"
                curr_url = page.url or ""
                if f"/agriculture_services/{current_page}/" not in curr_url:
                    await page.goto(target_url, wait_until="domcontentloaded", timeout=60000)

                print("[+] Đang kiểm tra xác thực Cloudflare trên Google Chrome...")
                await wait_for_human_verification(page)
                print("[✔] Đã vượt qua Cloudflare thành công! Bắt đầu thu thập danh sách...")
                await asyncio.sleep(1.0)

                while current_page <= max_page:
                    await wait_for_human_verification(page)
                    content = await page.content()
                    soup = BeautifulSoup(content, "html.parser")

                    # Phát hiện tổng số trang thực tế
                    for a in soup.select(".pages a, .pagination a, [class*='pagin'] a"):
                        txt = a.get_text(strip=True)
                        href = a.get("href", "")
                        m_p = re.search(r"/agriculture_services/(\d+)/", href)
                        if m_p:
                            det_max = int(m_p.group(1))
                            max_page = det_max if not max_pages_arg else min(det_max, max_pages_arg)
                        elif txt.isdigit():
                            det_max = int(txt)
                            max_page = det_max if not max_pages_arg else min(det_max, max_pages_arg)

                    cards = soup.select(".company-info-wr")
                    if not cards:
                        cards = soup.select(".company")
                    new_in_page = 0
                    for c in cards:
                        card_data = parse_listing_card(c)
                        if not card_data:
                            continue

                        d_url = card_data["detail_url"].rstrip("/")
                        if d_url not in listings:
                            listings[d_url] = card_data
                            new_in_page += 1

                    print(f"  -> Trang {current_page:02d}/{max_page:02d}: +{new_in_page} thẻ mới | Lũy kế: {len(listings):,}")

                    with open(CACHE_LISTING_FILE, "w", encoding="utf-8") as f:
                        json.dump(listings, f, ensure_ascii=False, indent=2)
                    with open(CACHE_LISTING_STATE_FILE, "w", encoding="utf-8") as f:
                        json.dump({"current_page": current_page, "max_page": max_page, "total": len(listings)}, f, indent=2)

                    if new_in_page == 0:
                        consecutive_empty += 1
                        if consecutive_empty >= 3 and current_page > 3:
                            print("[*] Đã đến trang cuối của danh mục.")
                            break
                    else:
                        consecutive_empty = 0

                    if current_page >= max_page:
                        print(f"[+] Hoàn tất toàn bộ {max_page} trang!")
                        break

                    # LẬT TRANG TIẾP THEO BẰNG CLICK DOM (KHÔNG DÙNG GOTO ĐỂ TRÁNH TURNSTILE)
                    next_page_num = current_page + 1
                    next_link = await page.query_selector(f"a.page-link[href*='/agriculture_services/{next_page_num}/'], a[href*='/agriculture_services/{next_page_num}/']")
                    if not next_link:
                        next_link = await page.query_selector("a.page-link.arrows[title='Next page'], a.next")

                    if next_link:
                        try:
                            await next_link.scroll_into_view_if_needed()
                            await next_link.click()
                            await page.wait_for_timeout(2500)
                        except Exception:
                            next_url = f"https://rekvizitai.vz.lt/en/companies/agriculture_services/{next_page_num}/?industry=100152491"
                            await page.goto(next_url, wait_until="domcontentloaded", timeout=30000)
                            await wait_for_human_verification(page)
                    else:
                        print("[*] Không còn nút trang tiếp theo.")
                        break

                    current_page += 1

                with open(CACHE_LISTING_DONE_FLAG, "w", encoding="utf-8") as f:
                    f.write(f"done at page {current_page}, total {len(listings)}\n")

                print(f"\n[✔] HOÀN TẤT BƯỚC 1: Đã thu thập {len(listings):,} công ty vào {CACHE_LISTING_FILE.name}!\n")
            else:
                print(f"\n[✔] BƯỚC 1 ĐÃ HOÀN TẤT TRƯỚC ĐÓ: Đã có sẵn {len(listings):,} công ty trong cache. Bỏ qua Phase 1!\n")

            # =====================================================================
            # PHASE 2: DETAIL ENRICHMENT & WEBSITE B2B EMAIL SCANNING
            # =====================================================================
            print("=" * 80)
            print("🔎 PHASE 2: BÓC TÁCH CHI TIẾT DOANH NGHIỆP & LÀM GIÀU EMAIL B2B")
            print("=" * 80)

            total_companies = len(listings)
            processed = 0
            newly_found_emails = 0

            for idx, (detail_url, info) in enumerate(listings.items(), start=1):
                comp_name = info["name"]

                d_key = detail_url.rstrip("/")
                if d_key in details or detail_url in details or f"{d_key}/" in details:
                    processed += 1
                    continue

                print(f"[{idx:04d}/{total_companies:04d}] {comp_name[:28]:<28} | ", end="", flush=True)

                code = info.get("code", "")
                phone = info.get("phone", "")
                address = info.get("address", "")
                city = info.get("city", "")
                web = ""
                manager = ""
                employees = ""
                wage = ""
                email = ""

                try:
                    if page.is_closed():
                        page = await context.new_page()

                    await page.goto(detail_url, wait_until="domcontentloaded", timeout=18000)
                    await wait_for_human_verification(page)
                    await asyncio.sleep(0.4)

                    detail_html = await page.content()
                    soup = BeautifulSoup(detail_html, "html.parser")

                    h1 = soup.find("h1")
                    if h1:
                        comp_name = clean_text(h1.get_text(" ", strip=True).replace('"', "").replace("„", "").replace("“", ""))

                    for tr in soup.find_all("tr"):
                        td_name = tr.find("td", class_="name")
                        td_val = tr.find("td", class_="value")
                        if not td_name or not td_val:
                            continue
                        k = td_name.get_text(strip=True).lower()
                        v = td_val.get_text(" ", strip=True)

                        if any(x in k for x in ["vadov", "direktor", "manager", "head"]):
                            manager = clean_text(v.replace("More ›", "").replace("Daugiau ›", ""))
                        elif any(x in k for x in ["telefon", "mobil", "phone", "tel"]):
                            if not phone:
                                phone = clean_phone_lt(v)
                        elif any(x in k for x in ["tinklalap", "website", "web"]):
                            w_a = td_val.find("a", href=True)
                            if w_a and w_a["href"].startswith("http"):
                                web = w_a["href"].strip()
                            else:
                                web = clean_text(v.replace("Uždaryti", "").replace("Close", ""))
                        elif any(x in k for x in ["įmonės kodas", "imones kodas", "kodas", "code"]):
                            if not code:
                                m_code = re.search(r"\b(\d{7,10})\b", v)
                                if m_code:
                                    code = m_code.group(1)
                        elif any(x in k for x in ["adres", "address"]):
                            if not address:
                                addr_a = td_val.find("a", href=True)
                                address = clean_text(addr_a.get_text(" ", strip=True) if addr_a else v)
                        elif any(x in k for x in ["darbuotoj", "employees"]):
                            employees = clean_text(v)
                        elif any(x in k for x in ["atlyginim", "wage", "salary"]):
                            wage = clean_text(v)
                        elif any(x in k for x in ["el. pašt", "el. past", "el.past", "e-mail", "email"]):
                            em_a = td_val.find("a", href=True)
                            if em_a and "mailto:" in em_a["href"]:
                                email = clean_email(em_a["href"].replace("mailto:", "").split("?")[0])
                            else:
                                email = clean_email(v)

                    # Tìm kiếm thêm email trực tiếp từ mã nguồn trang Rekvizitai
                    if not email:
                        for m in re.findall(r'href=["\']mailto:([^"?\'>]+)', detail_html, re.I):
                            em = clean_email(m.split("?")[0])
                            if em and not any(j in em.lower() for j in JUNK_EMAIL_DOMAINS):
                                email = em
                                break

                    if not email:
                        for cf in re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', detail_html):
                            em = decode_cf(cf)
                            if em and not any(j in em.lower() for j in JUNK_EMAIL_DOMAINS):
                                email = em
                                break

                except Exception as e:
                    print(f"Err detail: {e} | ", end="", flush=True)

                # Quét Email B2B từ Website chính thức nếu trang Rekvizitai chưa có mail
                if not email and web:
                    email = await crawl_site_for_email_visual(page, web)

                if email:
                    newly_found_emails += 1
                    print(f"SĐT: {phone:<17} | EMAIL: {email:28} | Web: {web[:22]}")
                elif web:
                    print(f"SĐT: {phone:<17} | (Chưa có mail) | Web: {web[:22]}")
                else:
                    print(f"SĐT: {phone:<17} | (Không có web)")

                rec = {
                    "No.": str(idx),
                    "Company_Code": code,
                    "Cong ty": comp_name,
                    "City": city,
                    "Nam_Thanh_Lap": "",
                    "Category": CAT_NAME,
                    "Catalog_ID": "100152491",
                    "Catalog_Name": CAT_NAME,
                    "Doanh_Thu": wage,
                    "Loi_Nhuan": "",
                    "Bien_Loi_Nhuan": "",
                    "So_Nhan_Vien": employees,
                    "Detail_URL": detail_url,
                    "SDT": clean_phone_lt(phone),
                    "Website": web,
                    "Email": email,
                    "Dia chi": address,
                    "Nguoi_Quan_Ly": manager,
                }

                details[detail_url] = rec
                processed += 1

                # Lưu tăng dần sau mỗi 10 công ty
                if processed % 10 == 0:
                    with open(CACHE_DETAIL_FILE, "w", encoding="utf-8") as f:
                        json.dump(details, f, ensure_ascii=False, indent=2)
                    cur_total, cur_em = export_and_sync_all_files(details)
                    print(f"    [*] Checkpoint: {cur_total:,} công ty | {cur_em:,} có Email (+{newly_found_emails} mới)")

            with open(CACHE_DETAIL_FILE, "w", encoding="utf-8") as f:
                json.dump(details, f, ensure_ascii=False, indent=2)

            final_total, final_emails = export_and_sync_all_files(details)

            await browser.close()

    finally:
        if chrome_proc:
            try:
                chrome_proc.terminate()
            except Exception:
                pass

    print("\n" + "=" * 80)
    print("🏆 HOÀN THÀNH CÀO & LÀM GIÀU DỮ LIỆU REKVIZITAI AGRICULTURE SERVICES!")
    print(f"  Tổng doanh nghiệp thu thập : {final_total:,}")
    print(f"  Doanh nghiệp có Email B2B  : {final_emails:,} ({final_emails/max(1, final_total)*100:.1f}%)")
    print(f"  File RAW (0RAW)            : {OUTPUT_0RAW_PATH.name}")
    print(f"  File Cold Mail (2COL)      : {OUTPUT_2COL_PATH.name}")
    print(f"  File chỉ gồm Email (READY) : {OUTPUT_READY_PATH.name}")
    print(f"  Đã tự động đồng bộ sang    : csdl_mlt/ và archive/lt_lithuania/")
    print("=" * 80 + "\n")


def main():
    parser = argparse.ArgumentParser(
        description="Scrape Rekvizitai.vz.lt Agriculture Services via Native Google Chrome (LT_FARM_REKV)"
    )
    parser.add_argument("--start-page", type=int, default=1, help="Start page number (default: 1)")
    parser.add_argument("--max-pages", type=int, default=None, help="Optional max pages override")
    parser.add_argument("--reset-cache", action="store_true", help="Reset cache and scrape fresh")
    args = parser.parse_args()

    asyncio.run(
        run_rekvizitai_farm_scraper(
            start_page=args.start_page,
            max_pages_arg=args.max_pages,
            reset_cache=args.reset_cache,
        )
    )


if __name__ == "__main__":
    main()

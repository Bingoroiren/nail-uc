# -*- coding: utf-8 -*-
"""
REKVIZITAI.VZ.LT SCRAPER - LITHUANIAN AGRICULTURE SERVICES (LT_FARM_REKV)
=============================================================================
Target  : https://rekvizitai.vz.lt/en/companies/agriculture_services/1/?industry=100152491
Market  : Lithuania (LT) | Industry: Agriculture Services (FARM) | Source: Rekvizitai (REKV)

Features:
  1. Persistent Chrome profile in visual mode (headless=False) to preserve Cloudflare clearance.
  2. Native audio bell (\a) alert for Cloudflare Turnstile and Rekvizitai internal 3-char captchas.
  3. DOM-click pagination preserving browser session without repeated security challenges.
  4. Two-phase pipeline:
     - Phase 1: Fast pagination harvesting all cards (Name, Code, Phone, Address, Detail URL).
     - Phase 2: Detail page enrichment extracting Manager (Vadovas), Official Website, Employees,
       and multi-level website crawler scanning B2B emails.
  5. Strict compliance with GEMINI.md rules:
     - Rule 1: CSV UTF-8 with BOM (utf-8-sig).
     - Rule 2: Phone with leading single quote: phone = f"'{phone}".
     - Rule 3: B2B recruitment email scoring, exactly 1 optimal email, with_email sorted first.
     - Rule 5: Incremental auto-save and thread-safe checkpoint JSON for 100% resume capability.
     - Rule 10: 17-character fixed filenames (LT_FARM_REKV_0RAW.csv, LT_FARM_REKV_2COL.csv).
     - Rule 12: Permanent blacklist filtering (Scandi Standard, Biliarta, Daigre).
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
CHROME_PROFILE_DIR = ROOT_DIR / "chrome_user_data" / "rekvizitai_farm_profile"

RAW_FILENAME = "LT_FARM_REKV_0RAW.csv"
COLDMAIL_FILENAME = "LT_FARM_REKV_2COL.csv"
EMAILS_READY_FILENAME = "LT_FARM_REKV_ONLY_EMAILS_READY.csv"

OUTPUT_0RAW_PATH = ROOT_DIR / RAW_FILENAME
OUTPUT_2COL_PATH = ROOT_DIR / COLDMAIL_FILENAME
OUTPUT_READY_PATH = ROOT_DIR / EMAILS_READY_FILENAME

CACHE_LISTING_FILE = CRAWLMAIL_DIR / "listing_rekvizitai_farm.json"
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


async def wait_for_human_or_captcha(page) -> bool:
    """Wait for Cloudflare Turnstile or Rekvizitai internal 3-char captcha with audio alert."""
    alert_printed = False
    while True:
        try:
            if page.is_closed():
                return False
            title = await page.title()
            content = await page.content()

            # 1. Internal Rekvizitai 3-char security code
            has_internal = await page.query_selector("#formFirmsCaptcha, input#security_code")
            if has_internal:
                if not alert_printed:
                    print("\a\n" + "!" * 80)
                    print("[CAPTCHA REKVIZITAI] PHAT HIEN FORM MA 3 KY TU TREN MAN HINH GOOGLE CHROME!")
                    print("-> Vui long nhin sang cua so Chrome: nhap 3 ky tu va bam Testi...")
                    print("!" * 80, flush=True)
                    alert_printed = True
                await asyncio.sleep(2.0)
                continue

            # 2. Cloudflare Turnstile verification
            is_cf = (
                "just a moment" in title.lower()
                or "luktelėkite" in title.lower()
                or "verify you are human" in content.lower()
                or "cf-turnstile" in content.lower()
                or "challenges.cloudflare.com" in content.lower()
            )

            has_cards = await page.query_selector(".company-title, .company, [class*='firm'], a[href*='/imone/']")

            if is_cf and not has_cards:
                if not alert_printed:
                    print("\a\n" + "!" * 80)
                    print("[CLOUDFLARE TURNSTILE] YEU CAU XAC THUC NGUOI DUNG TREN CHROME!")
                    print("-> Vui long tich o xac nhan tren cua so Google Chrome dang mo...")
                    print("!" * 80, flush=True)
                    alert_printed = True

                # Try auto-click turnstile checkbox in frames if possible
                for f in page.frames:
                    try:
                        if "cloudflare" in f.url or "challenge" in f.url:
                            chk = await f.query_selector("input[type='checkbox'], .cb-lb, #challenge-stage")
                            if chk:
                                await chk.click()
                    except Exception:
                        pass

                await asyncio.sleep(2.5)
                continue

            # Normal page content loaded
            return True

        except Exception:
            await asyncio.sleep(1.5)


def parse_listing_card(c) -> dict | None:
    """Extract card info from listing page without navigating."""
    title_a = c.select_one('a.company-title, a.title, a[href*="/imone/"]')
    if not title_a:
        return None
    name_card = clean_text(title_a.get_text(" ", strip=True).replace('"', "").replace("„", "").replace("“", ""))
    if not name_card or is_blacklisted_company(name_card):
        return None

    href = title_a.get("href", "")
    if not href or "/imone/" not in href:
        return None
    full_detail = href if href.startswith("http") else f"https://rekvizitai.vz.lt{href}"

    card_text = c.get_text(" | ", strip=True)

    code = ""
    m_code = re.search(r"kodas\s*[:\s]*(\d{7,10})", card_text, re.I)
    if not m_code:
        m_code = re.search(r"\b(\d{9})\b", card_text)
    if m_code:
        code = m_code.group(1)

    phone = ""
    m_phone = re.search(r"(?:Tel\.?|Mob\.?|Telefonas)\s*[:\s]*([0-9\s()+-]+)", card_text, re.I)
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

        # Look for contact / karjera subpages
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
    """Main execution orchestrating Phase 1 (Listings) & Phase 2 (Detail + Email Enrichment)."""
    print("=" * 80)
    print("🌾  REKVIZITAI.VZ.LT SCRAPER - LITHUANIAN AGRICULTURE SERVICES (LT_FARM_REKV)")
    print(f"    Target URL      : {BASE_URL}")
    print(f"    Profile Dir     : {CHROME_PROFILE_DIR}")
    print(f"    Raw output      : {OUTPUT_0RAW_PATH.name}")
    print(f"    Cold Mail (2COL): {OUTPUT_2COL_PATH.name}")
    print(f"    Emails Ready    : {OUTPUT_READY_PATH.name}")
    print("=" * 80 + "\n")

    CRAWLMAIL_DIR.mkdir(parents=True, exist_ok=True)
    CHROME_PROFILE_DIR.mkdir(parents=True, exist_ok=True)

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

    async with async_playwright() as p:
        print("[*] Launching persistent visual Chrome context (headless=False)...")
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(CHROME_PROFILE_DIR.resolve()),
            channel="chrome",
            headless=False,
            viewport={"width": 1280, "height": 800},
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
            locale="en-US",
        )

        page = context.pages[0] if context.pages else await context.new_page()

        # =====================================================================
        # PHASE 1: HARVEST ALL LISTINGS
        # =====================================================================
        if len(listings) < 100:  # Need to harvest/re-harvest
            print("\n" + "=" * 80)
            print("📑 PHASE 1: HARVESTING LISTING CARDS VIA DOM PAGINATION")
            print("=" * 80)

            print(f"[+] Navigating to page 1: {BASE_URL}")
            try:
                await page.goto(BASE_URL, wait_until="domcontentloaded", timeout=45000)
            except Exception as e:
                print(f"[!] Navigation error: {e}")

            await wait_for_human_or_captcha(page)
            await asyncio.sleep(1.0)

            current_page = 1
            max_page = 50

            while current_page <= max_page:
                await wait_for_human_or_captcha(page)
                content = await page.content()
                soup = BeautifulSoup(content, "html.parser")

                # Detect max page from pagination
                for a in soup.select(".pages a, .pagination a, [class*='pagin'] a"):
                    txt = a.get_text(strip=True)
                    href = a.get("href", "")
                    m_p = re.search(r"/agriculture_services/(\d+)/", href)
                    if m_p:
                        max_page = max(max_page, int(m_p.group(1)))
                    elif txt.isdigit():
                        max_page = max(max_page, int(txt))

                cards = soup.select(".company-info-wr, .company, [class*='firm'], .firm-item")
                new_in_page = 0
                for c in cards:
                    card_data = parse_listing_card(c)
                    if not card_data:
                        continue

                    d_url = card_data["detail_url"].rstrip("/")
                    if d_url not in listings:
                        listings[d_url] = card_data
                        new_in_page += 1

                print(f"  -> Page {current_page:02d}/{max_page:02d}: +{new_in_page} new cards | Total gathered: {len(listings):,}")

                # Save listing cache
                with open(CACHE_LISTING_FILE, "w", encoding="utf-8") as f:
                    json.dump(listings, f, ensure_ascii=False, indent=2)

                if current_page >= max_page:
                    print(f"[+] Reached final catalog page {max_page}!")
                    break

                # Next page via DOM click
                next_page_num = current_page + 1
                next_link = await page.query_selector(f"a[href*='/agriculture_services/{next_page_num}/']")
                if next_link:
                    try:
                        await next_link.click()
                        await page.wait_for_timeout(2500)
                    except Exception:
                        next_url = f"https://rekvizitai.vz.lt/en/companies/agriculture_services/{next_page_num}/?industry=100152491"
                        await page.goto(next_url, wait_until="domcontentloaded", timeout=30000)
                else:
                    next_btn = await page.query_selector("a.next, .pagination a:has-text('›'), .pages a:has-text('›')")
                    if next_btn:
                        try:
                            await next_btn.click()
                            await page.wait_for_timeout(2500)
                        except Exception:
                            break
                    else:
                        print("[*] No further pagination links found.")
                        break

                current_page += 1

            print(f"\n[✔] PHASE 1 COMPLETE: Harvested {len(listings):,} companies into {CACHE_LISTING_FILE.name}!\n")

        # =====================================================================
        # PHASE 2: DETAIL ENRICHMENT & WEBSITE B2B EMAIL SCANNING
        # =====================================================================
        print("=" * 80)
        print("🔎 PHASE 2: DETAIL ENRICHMENT & WEBSITE B2B EMAIL SCANNING")
        print("=" * 80)

        total_companies = len(listings)
        processed = 0
        newly_found_emails = 0

        for idx, (detail_url, info) in enumerate(listings.items(), start=1):
            comp_name = info["name"]

            if detail_url in details:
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
                await wait_for_human_or_captcha(page)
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

            except Exception as e:
                print(f"Err detail: {e} | ", end="", flush=True)

            # Website crawler for B2B email
            if web:
                email = await crawl_site_for_email_visual(page, web)
                if email:
                    newly_found_emails += 1
                    print(f"SĐT: {phone:<17} | EMAIL: {email:28} | Web: {web[:22]}")
                else:
                    print(f"SĐT: {phone:<17} | (No email found) | Web: {web[:22]}")
            else:
                print(f"SĐT: {phone:<17} | (No website)")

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

            # Incremental checkpoint save every 10 companies
            if processed % 10 == 0:
                with open(CACHE_DETAIL_FILE, "w", encoding="utf-8") as f:
                    json.dump(details, f, ensure_ascii=False, indent=2)
                cur_total, cur_em = export_and_sync_all_files(details)
                print(f"    [*] Checkpoint saved: {cur_total:,} companies | {cur_em:,} with valid email (+{newly_found_emails} new)")

        # Final export
        with open(CACHE_DETAIL_FILE, "w", encoding="utf-8") as f:
            json.dump(details, f, ensure_ascii=False, indent=2)

        final_total, final_emails = export_and_sync_all_files(details)

        await context.close()

    print("\n" + "=" * 80)
    print("🏆 REKVIZITAI AGRICULTURE SERVICES SCRAPING & ENRICHMENT COMPLETED!")
    print(f"  Total companies harvested  : {final_total:,}")
    print(f"  Companies with valid Email : {final_emails:,} ({final_emails/max(1, final_total)*100:.1f}%)")
    print(f"  Raw Dataset (0RAW)         : {OUTPUT_0RAW_PATH.name}")
    print(f"  Cold Mail 20-col (2COL)    : {OUTPUT_2COL_PATH.name}")
    print(f"  Emails Ready Only          : {OUTPUT_READY_PATH.name}")
    print(f"  Synced automatically to    : csdl_mlt/ and archive/lt_lithuania/")
    print("=" * 80 + "\n")


def main():
    parser = argparse.ArgumentParser(
        description="Scrape Rekvizitai.vz.lt Agriculture Services (LT_FARM_REKV)"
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

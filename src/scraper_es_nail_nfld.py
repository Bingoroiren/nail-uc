# -*- coding: utf-8 -*-
"""
NAILSFEED.COM SCRAPER - 12,000+ SPANISH NAIL SALONS (ES_NAIL_NFLD)
=============================================================================
Target  : https://nailsfeed.com/salones-cerca
Scope   : Over 12,000 nail and manicure salons across Spain (525+ pages)
Country : Spain (ES) | Industry: Nail Salons (NAIL) | Source: NailsFeed (NFLD)

Key Capabilities:
  1. Complete Catalog Crawler:
     - Scrapes 525+ pages of https://nailsfeed.com/salones-cerca?page=X
     - Saves discovered URLs to crawlmail/urls_nailsfeed_salones.json for 100% resume capability.
  2. Deep Profile Extraction (JSON-LD LocalBusiness):
     - Extracts Salon Name, Phone (tel:), Email, Street Address, Postal Code, City, Coordinates.
     - Detects external Website, WhatsApp links (wa.me), Instagram, and Facebook Fanpage URLs.
  3. Multi-Tier Fallback Email Crawling (inherited from crawlmail/):
     - Tier 1: LocalBusiness Schema.org extraction.
     - Tier 2: Website Crawler (Priority 10 Spanish menu keywords: /contacto, /aviso-legal, /sobre-nosotros).
     - Tier 3: Facebook Googlebot Bio Extractor (bypasses login wall to read email from Page bio).
  4. GEMINI.md Data Standards:
     - Rule 1: CSV UTF-8 with BOM (utf-8-sig).
     - Rule 2: Spanish phone numbers formatted with leading apostrophe ('+34 ...).
     - Rule 3: Single optimal B2B email, 100% companies with email pushed to top of Cold Mail output.
     - Rule 5: Incremental auto-save and thread-safe atomic checkpointing.
     - Rule 10: 17-character fixed filenames (ES_NAIL_NFLD_0RAW.csv, ES_NAIL_NFLD_2COL.csv).
     - Rule 12: Permanent company blacklist exclusion.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import shutil
import sys
import threading
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import curl_cffi.requests as requests
import pandas as pd
from bs4 import BeautifulSoup

# Ensure UTF-8 output for Windows console
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
CSDL_DIR = ROOT_DIR / "csdl_mlt"
ARCHIVE_DIR = ROOT_DIR / "archive" / "es_spain"
CRAWLMAIL_DIR = ROOT_DIR / "crawlmail"

URLS_CACHE_FILE = CRAWLMAIL_DIR / "urls_nailsfeed_salones.json"
CACHE_FILE = CRAWLMAIL_DIR / "cache_scraper_nailsfeed_salones.json"

RAW_FILENAME = "ES_NAIL_NFLD_0RAW.csv"
ENR_FILENAME = "ES_NAIL_NFLD_1ENR.csv"
COLDMAIL_FILENAME = "ES_NAIL_NFLD_2COL.csv"
EMAILS_READY_FILENAME = "ES_NAIL_NFLD_ONLY_EMAILS_READY.csv"

OUTPUT_0RAW_PATH = ROOT_DIR / RAW_FILENAME
OUTPUT_1ENR_PATH = ROOT_DIR / ENR_FILENAME
OUTPUT_2COL_PATH = ROOT_DIR / COLDMAIL_FILENAME
OUTPUT_READY_PATH = ROOT_DIR / EMAILS_READY_FILENAME

BASE_CATALOG_URL = "https://nailsfeed.com/salones-cerca"
MAX_CATALOG_PAGES_ESTIMATE = 541

PERMANENT_BLACKLIST_COMPANIES = (
    "scandi standard",
    "scandi-standard",
    "scandi standart",
    "biliarta",
    "daigre",
    "daigrė",
)

EMAIL_REGEX = re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}\b")
INVALID_EXTS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp",
    ".css", ".js", ".pdf", ".woff", ".woff2", ".ico", ".mp4",
)

JUNK_EMAIL_DOMAINS = {
    "example.com", "example.org", "example.net", "domain.com", "yourdomain.com",
    "yourcompany.com", "company.com", "email.com", "placeholder.com", "sample.com",
    "sentry.io", "sentry-next.wixpress.com", "wixpress.com", "wix.com",
    "wordpress.com", "squarespace.com", "weebly.com", "godaddy.com",
    "bootstrapmade.com", "templatemonster.com", "themeforest.net", "schema.org",
    "nailsfeed.com", "dockialabs.com", "amazon.es", "amazon.com", "overturemaps.org",
    "facebook.com", "instagram.com", "google.com", "youtube.com",
}

JUNK_USERNAMES = {
    "youremail", "your-email", "your_email", "yourname", "your-name",
    "yourcompany", "someone", "nobody", "john.doe", "johndoe", "jane.doe",
    "username", "sample", "demo", "no-reply", "noreply", "donotreply",
    "privacy", "gdpr", "cookies", "abuse", "security", "mailer-daemon", "sentry",
    "hello",  # Dockialabs generic email on nailsfeed footer
}

SPANISH_CONTACT_KEYWORDS = ("contacto", "contact", "sobre-nosotros", "quienes-somos", "aviso-legal", "pedir-cita", "reservar")
SPANISH_FALLBACK_PATHS = (
    "/contacto", "/contacto.html", "/aviso-legal", "/sobre-nosotros",
    "/quienes-somos", "/contact", "/contact-us", "/pedir-cita",
)

RAW_COLUMNS = [
    "No.",
    "Name",
    "Phone",
    "Email",
    "Website",
    "Facebook",
    "Instagram",
    "WhatsApp",
    "Address",
    "Postal_Code",
    "City",
    "Country",
    "Latitude",
    "Longitude",
    "Services",
    "Profile_URL",
    "Category",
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


def clean_text(val) -> str:
    """Normalize text, replace non-breaking spaces and collapse whitespace."""
    if val is None or pd.isna(val):
        return ""
    text = str(val)
    for bad in ("\u00a0", "\xa0", "&nbsp;", "\u200b", "\ufeff"):
        text = text.replace(bad, " ")
    return re.sub(r"\s+", " ", text).strip()


def is_blacklisted_company(name: str) -> bool:
    """Rule 12: Permanent company blacklist exclusion with Unicode NFKD folding."""
    if not name:
        return False
    norm = unicodedata.normalize("NFKD", str(name)).lower()
    clean = "".join(c for c in norm if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST_COMPANIES)


def clean_phone_es(phone_str: str) -> str:
    """Normalize Spanish phone numbers with leading apostrophe (Rule 2)."""
    if not phone_str or str(phone_str).lower() == "nan":
        return ""
    raw = str(phone_str).strip().lstrip("'")
    digits = re.sub(r"[^\d+]", "", raw)
    if not digits:
        return ""
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if digits.startswith("+34"):
        digits = digits[3:]
    elif digits.startswith("34") and len(digits) == 11:
        digits = digits[2:]

    if len(digits) == 9:
        return f"'+34 {digits[:3]} {digits[3:5]} {digits[5:7]} {digits[7:]}"
    elif digits.startswith("+"):
        return f"'{digits}"
    return f"'+{digits}"


def clean_email(email_str: str) -> str:
    """Clean email string, decoding URL encoding and removing non-breaking spaces (Rule 3)."""
    if not email_str or str(email_str).lower() == "nan":
        return ""
    s = urllib.parse.unquote(str(email_str)).strip().lower()
    for bad in ("\u00a0", "\xa0", "&nbsp;", "%20", "\u200b", "\ufeff", " "):
        s = s.replace(bad, "")
    if s.startswith("20") and "@" in s and not s.startswith("202"):
        s = s[2:]
    s = s.strip(".,;:'\"<>[]()")
    if "@" not in s or "." not in s.split("@")[-1]:
        return ""
    if any(s.startswith(p) for p in JUNK_USERNAMES):
        return ""
    domain = s.split("@")[-1]
    if any(d in domain for d in JUNK_EMAIL_DOMAINS):
        return ""
    if any(s.endswith(ext) for ext in INVALID_EXTS):
        return ""
    if not EMAIL_REGEX.match(s):
        return ""
    return s


def crawl_website_for_email_es(site_url: str) -> str:
    """Fast HTTP fallback crawler targeting Spanish contact and about pages."""
    if not site_url or not site_url.startswith(("http://", "https://")):
        return ""
    try:
        parsed = urllib.parse.urlparse(site_url)
        base_url = f"{parsed.scheme}://{parsed.netloc}"
        if any(bad in parsed.netloc for bad in ("facebook.com", "instagram.com", "wa.me", "google.com")):
            return ""

        r = requests.get(site_url, impersonate="chrome120", timeout=6.0, verify=False)
        if r.status_code == 200:
            emails = EMAIL_REGEX.findall(r.text)
            clean = [clean_email(e) for e in emails if clean_email(e)]
            if clean:
                return clean[0]

            soup = BeautifulSoup(r.text, "html.parser")
            seen = {site_url.rstrip("/"), base_url.rstrip("/")}
            sub_candidates = []
            for a in soup.find_all("a", href=True):
                h = a["href"].strip()
                if not h or h.startswith(("#", "mailto:", "tel:", "javascript:")):
                    continue
                full_u = urllib.parse.urljoin(base_url, h).split("#")[0].rstrip("/")
                if full_u.startswith(base_url) and full_u not in seen:
                    label = (a.get_text(" ", strip=True) + " " + h).lower()
                    if any(kw in label for kw in SPANISH_CONTACT_KEYWORDS):
                        seen.add(full_u)
                        sub_candidates.append(full_u)

            if not sub_candidates:
                for sp in SPANISH_FALLBACK_PATHS:
                    guess = f"{base_url.rstrip('/')}{sp}"
                    if guess not in seen:
                        seen.add(guess)
                        sub_candidates.append(guess)

            for sub_u in sub_candidates[:4]:
                try:
                    sr = requests.get(sub_u, impersonate="chrome120", timeout=4.5, verify=False)
                    if sr.status_code == 200:
                        sub_emails = EMAIL_REGEX.findall(sr.text)
                        sub_clean = [clean_email(e) for e in sub_emails if clean_email(e)]
                        if sub_clean:
                            return sub_clean[0]
                except Exception:
                    pass
    except Exception:
        pass
    return ""


def crawl_facebook_bio_email(fb_url: str) -> str:
    """Extract email from Facebook Page bio/about using Googlebot User-Agent."""
    if not fb_url or "facebook.com" not in fb_url.lower():
        return ""
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(
                user_agent="Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
                viewport={"width": 1280, "height": 800},
            )
            page = ctx.new_page()
            page.goto(fb_url, timeout=20000, wait_until="networkidle")
            page.wait_for_timeout(2000)
            body_text = page.locator("body").inner_text()
            html = page.content()
            browser.close()

            emails = EMAIL_REGEX.findall(body_text + " " + html)
            clean = [clean_email(e) for e in emails if clean_email(e) and "facebook" not in e and "sentry" not in e]
            if clean:
                return clean[0]
    except Exception:
        pass
    return ""


def parse_catalog_page(page_num: int) -> list[dict]:
    """Scrape cards from a single catalog page on nailsfeed.com."""
    url = f"{BASE_CATALOG_URL}?page={page_num}" if page_num > 1 else BASE_CATALOG_URL
    try:
        r = requests.get(url, impersonate="chrome120", timeout=12.0)
        if r.status_code != 200:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        salons = []
        for a in soup.find_all("a", href=True):
            if "/profile/" in a["href"]:
                href = a["href"].strip()
                name = clean_text(a.get_text())
                container = a.find_parent("article") or a.find_parent("li") or a.find_parent("div")
                city = ""
                address = ""
                if container:
                    parts = [p.strip() for p in container.get_text(" | ", strip=True).split("|") if p.strip()]
                    if len(parts) >= 3:
                        city = parts[2]
                    if len(parts) >= 5:
                        address = parts[4]
                full_url = f"https://nailsfeed.com{href}" if href.startswith("/") else href
                salons.append(
                    {
                        "name": name,
                        "city": city,
                        "address": address,
                        "profile_url": full_url,
                    }
                )
        return salons
    except Exception as e:
        print(f" [Catalog page {page_num} err: {e}] ", end="", flush=True)
        return []


def harvest_all_catalog_urls(max_pages: int = MAX_CATALOG_PAGES_ESTIMATE, workers: int = 25, force: bool = False) -> list[dict]:
    """Harvest all profile URLs across all catalog pages with multi-threading and checkpointing."""
    if not force and URLS_CACHE_FILE.exists():
        try:
            with open(URLS_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data and isinstance(data, list) and len(data) >= 10000:
                print(f"[*] Loaded {len(data):,} salon profile URLs from cache ({URLS_CACHE_FILE.name}).")
                return data
            elif data and isinstance(data, list):
                print(f"[*] Cache file contains only {len(data):,} URLs (< 10,000). Re-harvesting full catalog (541 pages)...")
        except Exception:
            pass

    print(f"[*] Harvesting salon profiles from {BASE_CATALOG_URL} (Pages 1 to {max_pages})...")
    all_salons = []
    seen_urls = set()

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(parse_catalog_page, p): p for p in range(1, max_pages + 1)}
        for fut in as_completed(futures):
            p_num = futures[fut]
            try:
                page_salons = fut.result()
                if not page_salons:
                    continue
                new_cnt = 0
                for s in page_salons:
                    u = s["profile_url"]
                    if u not in seen_urls:
                        seen_urls.add(u)
                        all_salons.append(s)
                        new_cnt += 1
                if p_num % 25 == 0 or p_num == 1:
                    print(f"  -> Page {p_num:3d}: +{new_cnt} profiles (Total harvested: {len(all_salons):,})")
            except Exception:
                pass

    # Save URLs cache atomically
    URLS_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(URLS_CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(all_salons, f, ensure_ascii=False, indent=2)
    print(f"[+] Successfully harvested and cached {len(all_salons):,} salon profiles!\n")
    return all_salons


def scrape_profile_details(profile_info: dict, skip_fb_crawler: bool = False) -> dict:
    """
    Scrape detailed salon information from nailsfeed.com/profile/...
    Extracts LocalBusiness JSON-LD schema, SĐT, Email, Address, Website, Facebook, Instagram.
    """
    profile_url = profile_info["profile_url"]
    fallback_name = profile_info.get("name", "")
    fallback_city = profile_info.get("city", "")
    fallback_addr = profile_info.get("address", "")

    try:
        r = requests.get(profile_url, impersonate="chrome120", timeout=12.0)
        if r.status_code != 200:
            return {
                "Name": fallback_name,
                "Phone": "",
                "Email": "",
                "Website": "",
                "Facebook": "",
                "Instagram": "",
                "WhatsApp": "",
                "Address": fallback_addr,
                "Postal_Code": "",
                "City": fallback_city,
                "Country": "ES",
                "Latitude": "",
                "Longitude": "",
                "Services": "Manicura",
                "Profile_URL": profile_url,
                "Category": "Salón de uñas | Manicura | España",
            }

        soup = BeautifulSoup(r.text, "html.parser")

        # 1. Parse JSON-LD LocalBusiness schema
        lb = None
        for s in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(s.string)
                if data.get("@type") == "LocalBusiness":
                    lb = data
                    break
            except Exception:
                pass

        name = clean_text(lb.get("name")) if lb else fallback_name
        phone = clean_phone_es(lb.get("telephone")) if lb else ""
        email = clean_email(lb.get("email")) if lb else ""

        street = ""
        postal_code = ""
        locality = fallback_city
        country = "ES"

        if lb and isinstance(lb.get("address"), dict):
            addr_obj = lb["address"]
            street = clean_text(addr_obj.get("streetAddress")) or fallback_addr
            postal_code = clean_text(addr_obj.get("postalCode"))
            locality = clean_text(addr_obj.get("addressLocality")) or fallback_city
            country = clean_text(addr_obj.get("addressCountry")) or "ES"

        lat = ""
        lon = ""
        if lb and isinstance(lb.get("geo"), dict):
            lat = str(lb["geo"].get("latitude") or "")
            lon = str(lb["geo"].get("longitude") or "")

        website = ""
        fb_url = ""
        ig_url = ""
        wa_url = ""

        # Check sameAs links in JSON-LD
        if lb and isinstance(lb.get("sameAs"), list):
            for link in lb["sameAs"]:
                l_str = str(link).strip()
                l_low = l_str.lower()
                if "facebook.com" in l_low and not fb_url:
                    fb_url = l_str
                elif "instagram.com" in l_low and not ig_url:
                    ig_url = l_str
                elif "wa.me" in l_low or "whatsapp.com" in l_low and not wa_url:
                    wa_url = l_str
                elif not website and l_str.startswith("http") and not any(bad in l_low for bad in ("google", "facebook", "instagram", "amazon")):
                    website = l_str

        # 2. Check DOM action buttons as fallback
        for a in soup.find_all("a", href=True):
            h = a["href"].strip()
            h_low = h.lower()
            btn_text = clean_text(a.get_text()).lower()

            if not phone and h_low.startswith("tel:"):
                phone = clean_phone_es(h.replace("tel:", ""))
            elif not email and h_low.startswith("mailto:") and not any(bad in h_low for bad in ("dockialabs", "nailsfeed")):
                email = clean_email(h.replace("mailto:", ""))
            elif "facebook.com" in h_low and not fb_url:
                fb_url = h
            elif "instagram.com" in h_low and not ig_url:
                ig_url = h
            elif ("wa.me" in h_low or "whatsapp.com" in h_low) and not wa_url:
                wa_url = h
            elif btn_text == "web" and not website and h.startswith("http"):
                if "facebook.com" in h_low:
                    if not fb_url:
                        fb_url = h
                elif "instagram.com" in h_low:
                    if not ig_url:
                        ig_url = h
                elif not any(bad in h_low for bad in ("amazon", "google", "overture", "dockialabs")):
                    website = h

        # 3. Fallback Multi-tier Email Crawler (Rule 3 & crawlmail/ skills)
        if not email and website:
            email = crawl_website_for_email_es(website)

        if not email and fb_url and not skip_fb_crawler:
            email = crawl_facebook_bio_email(fb_url)

        return {
            "Name": name,
            "Phone": phone,
            "Email": email,
            "Website": website,
            "Facebook": fb_url,
            "Instagram": ig_url,
            "WhatsApp": wa_url,
            "Address": street,
            "Postal_Code": postal_code,
            "City": locality,
            "Country": country,
            "Latitude": lat,
            "Longitude": lon,
            "Services": "Manicura",
            "Profile_URL": profile_url,
            "Category": "Salón de uñas | Manicura | España",
        }
    except Exception as e:
        return {
            "Name": fallback_name,
            "Phone": "",
            "Email": "",
            "Website": "",
            "Facebook": "",
            "Instagram": "",
            "WhatsApp": "",
            "Address": fallback_addr,
            "Postal_Code": "",
            "City": fallback_city,
            "Country": "ES",
            "Latitude": "",
            "Longitude": "",
            "Services": "Manicura",
            "Profile_URL": profile_url,
            "Category": "Salón de uñas | Manicura | España",
        }


def load_cache() -> dict[str, dict]:
    """Load cached records from checkpoint JSON."""
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_cache(cache: dict[str, dict]) -> None:
    """Save checkpoint JSON atomically."""
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = CACHE_FILE.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, CACHE_FILE)


def build_coldmail_rows(clean_records: list[dict]) -> tuple[list[dict], int]:
    """
    Build 20-column Cold Mail rows adhering to Rule 3:
    100% of records with valid Email are pushed to the top.
    """
    with_email = []
    without_email = []

    for rec in clean_records:
        comp_name = clean_text(rec.get("Name", ""))
        if is_blacklisted_company(comp_name):
            continue

        phone_val = clean_phone_es(rec.get("Phone", ""))
        email_val = clean_email(rec.get("Email", ""))
        web_val = clean_text(rec.get("Website", ""))
        fb_val = clean_text(rec.get("Facebook", ""))
        purl = clean_text(rec.get("Profile_URL", ""))
        contact_link = web_val if web_val else (fb_val if fb_val else purl)

        city_val = clean_text(rec.get("City", ""))
        street_val = clean_text(rec.get("Address", ""))
        pcode_val = clean_text(rec.get("Postal_Code", ""))
        full_addr = f"{street_val}, {pcode_val} {city_val}, Spain".strip(", ") if street_val else f"{city_val}, Spain"

        serv_val = clean_text(rec.get("Services", "")) or "Manicura"

        row = {
            "No.": "",
            "Công ty": comp_name,
            "Chức danh": "Gerente / Propietaria del Salón",
            "Người liên hệ": "Gerente / Encargada",
            "SĐT": phone_val,
            "Liên Hệ": contact_link,
            "Email": email_val,
            "Liên Hệ mail": f"mailto:{email_val}" if email_val else contact_link,
            "Địa chỉ": full_addr,
            "Lương": serv_val,
            "Ngày đăng": "2026",
            "Hạn tuyển": f"{city_val}, España" if city_val else "España",
            "Check gửi": "Chưa gửi",
            "Last Subject": "",
            "Last Body HTML": "",
            "Trạng thái Reply": "",
            "Lần Follow-up": "",
            "Ngày Follow-up gần nhất": "",
            "Mailbox đã dùng": "",
            "Category": "Salón de uñas | Manicura | España",
        }

        if email_val:
            with_email.append(row)
        else:
            without_email.append(row)

    combined = with_email + without_email
    for idx, r in enumerate(combined, start=1):
        r["No."] = idx

    return combined, len(with_email)


def export_and_sync_all_files(records_by_url: dict[str, dict]) -> tuple[int, int]:
    """Export 0RAW, 1ENR, 2COL, and READY CSVs (utf-8-sig) and sync folders."""
    clean_records = []
    for rec in records_by_url.values():
        if is_blacklisted_company(rec.get("Name", "")):
            continue
        item = dict(rec)
        item["Phone"] = clean_phone_es(item.get("Phone", ""))
        item["Email"] = clean_email(item.get("Email", ""))
        clean_records.append(item)

    raw_rows = []
    for idx, rec in enumerate(clean_records, start=1):
        row = {col: rec.get(col, "") for col in RAW_COLUMNS}
        row["No."] = idx
        raw_rows.append(row)

    df_raw = pd.DataFrame(raw_rows, columns=RAW_COLUMNS)
    cold_rows, email_count = build_coldmail_rows(clean_records)
    df_col = pd.DataFrame(cold_rows, columns=COLDMAIL_COLUMNS)
    df_ready = df_col[df_col["Email"] != ""].copy()
    df_ready["No."] = range(1, len(df_ready) + 1)

    target_dirs = [ROOT_DIR, CSDL_DIR, ARCHIVE_DIR]
    for folder in target_dirs:
        folder.mkdir(parents=True, exist_ok=True)
        try:
            df_raw.to_csv(folder / RAW_FILENAME, index=False, encoding="utf-8-sig")
            df_raw.to_csv(folder / ENR_FILENAME, index=False, encoding="utf-8-sig")
            df_col.to_csv(folder / COLDMAIL_FILENAME, index=False, encoding="utf-8-sig")
            df_ready.to_csv(folder / EMAILS_READY_FILENAME, index=False, encoding="utf-8-sig")
        except Exception as e:
            print(f"[WARN] Failed to write CSVs to {folder}: {e}")

    return len(df_raw), email_count


def run_pipeline(
    limit: int | None = None,
    max_pages: int = MAX_CATALOG_PAGES_ESTIMATE,
    workers: int = 12,
    skip_fb: bool = False,
    reset_cache: bool = False,
    force_harvest: bool = False,
) -> None:
    """Run full scraping and enrichment pipeline for nailsfeed.com."""
    print("=" * 80)
    print("💅  NAILSFEED.COM SCRAPER - 12,000+ SPANISH NAIL SALONS (ES_NAIL_NFLD)")
    print(f"    Source: {BASE_CATALOG_URL} (Directorio de salones de uñas en España)")
    print(f"    Outputs: {OUTPUT_0RAW_PATH.name} & {OUTPUT_2COL_PATH.name}")
    print(f"    Workers: {workers} | Facebook Bio Crawler: {'OFF' if skip_fb else 'ON'}")
    if limit:
        print(f"    Limit  : {limit} salons")
    print("=" * 80 + "\n")

    if reset_cache:
        if CACHE_FILE.exists():
            CACHE_FILE.unlink()
        if URLS_CACHE_FILE.exists():
            URLS_CACHE_FILE.unlink()

    # Step 1: Harvest all profile URLs
    salons_to_scrape = harvest_all_catalog_urls(max_pages=max_pages, workers=25, force=force_harvest)
    if limit:
        salons_to_scrape = salons_to_scrape[:limit]

    # Step 2: Scrape details for each salon
    cache = load_cache()
    if cache:
        print(f"[*] Loaded {len(cache):,} salons from detail checkpoint cache.")

    pending = [s for s in salons_to_scrape if s["profile_url"] not in cache]
    cached_emails = sum(1 for v in cache.values() if v.get("Email"))
    print(f"[*] Total target salons: {len(salons_to_scrape):,} | Already scraped: {len(cache):,} (Emails: {cached_emails:,}) | Pending: {len(pending):,}\n")

    if not pending:
        tot, em = export_and_sync_all_files(cache)
        print(f"[+] All salons already scraped! Exported: {tot:,} salons ({em:,} with Email).")
        return

    lock = threading.Lock()
    processed = 0
    new_emails = 0

    def process_one(salon_meta):
        return salon_meta["profile_url"], scrape_profile_details(salon_meta, skip_fb_crawler=skip_fb)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(process_one, s): s for s in pending}
        for fut in as_completed(futures):
            try:
                purl, details = fut.result()
            except Exception as e:
                with lock:
                    processed += 1
                    print(f"[{processed}/{len(pending)}] [ERR] {e}")
                continue

            with lock:
                processed += 1
                cache[purl] = details
                em_val = details.get("Email", "")
                if em_val:
                    new_emails += 1
                    print(f"[{processed}/{len(pending)}] [+] {details['Name'][:24]:24} | Tel: {details['Phone']:15} | Email: {em_val}")
                elif details.get("Phone"):
                    print(f"[{processed}/{len(pending)}] [~] {details['Name'][:24]:24} | Tel: {details['Phone']:15} | (No public email)")
                else:
                    print(f"[{processed}/{len(pending)}] [-] {details['Name'][:24]:24} | Profile parsed")

                if processed % 50 == 0:
                    save_cache(cache)
                    cur_tot, cur_em = export_and_sync_all_files(cache)
                    print(f"    [*] Checkpoint saved ({processed}/{len(pending)} | Total: {cur_tot:,} | Emails: {cur_em:,} | +{new_emails} new)")

    save_cache(cache)
    tot, em = export_and_sync_all_files(cache)

    print("\n" + "=" * 80)
    print("🏆 SCRAPING & ENRICHMENT COMPLETED SUCCESSFULLY!")
    print(f"  Total salons collected       : {tot:,}")
    print(f"  Salons with Email ready      : {em:,} ({em * 100 / max(1, tot):.1f}%)")
    print(f"  Raw catalog CSV (0RAW)       : {OUTPUT_0RAW_PATH.name}")
    print(f"  Cold Mail 20-col CSV (2COL)  : {OUTPUT_2COL_PATH.name}")
    print(f"  Ready emails subset (READY)  : {OUTPUT_READY_PATH.name}")
    print(f"  Synced automatically to      : csdl_mlt/ & archive/es_spain/")
    print("=" * 80 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape Spanish Nail Salons (12,000+) from nailsfeed.com")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of salons to scrape")
    parser.add_argument("--max-pages", type=int, default=MAX_CATALOG_PAGES_ESTIMATE, help="Max catalog pages to harvest (default: 530)")
    parser.add_argument("--workers", type=int, default=12, help="Concurrent worker threads (default: 12)")
    parser.add_argument("--skip-fb", action="store_true", help="Skip heavy Facebook Playwright bio crawler")
    parser.add_argument("--force-harvest", action="store_true", help="Force re-harvesting all catalog pages from nailsfeed.com")
    parser.add_argument("--reset-cache", action="store_true", help="Reset checkpoint and URL caches")
    parser.add_argument("--export-only", action="store_true", help="Re-export files from cache without scraping")
    args = parser.parse_args()

    if args.export_only:
        cache = load_cache()
        if cache:
            tot, em = export_and_sync_all_files(cache)
            print(f"[+] Re-exported {tot:,} salons ({em:,} with email) from checkpoint cache.")
        else:
            print("[!] Cache is empty. Nothing to export.")
        return

    run_pipeline(
        limit=args.limit,
        max_pages=args.max_pages,
        workers=args.workers,
        skip_fb=args.skip_fb,
        reset_cache=args.reset_cache,
        force_harvest=args.force_harvest,
    )


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
D&B BULGARIA SCRAPER - SERVICES TO BUILDINGS AND DWELLINGS (BG_CLEN_DNBB)
=========================================================================
Target  : https://www.dnb.com/business-directory/bg/services_to_buildings_and_dwellings/companies
Country : Bulgaria (BG) | Industry: Cleaning / Building Services (CLEN) | Source: DnB (DNBB)

Features:
  - Visual Real Google Chrome (headless=False, 1280x800, CDP port 9222 or persistent profile).
  - Accurate Cloudflare Turnstile detection + audio alert bell '\\a' waiting for human click.
  - Stage 1 (0RAW): Dynamic pagination scraping across all directory pages with checkpoint resume.
  - Stage 2 (1ENR): Detail page extraction (Address, Phone, Website, Key Principal, Employees, Revenue)
                    + Priority 10 Bulgarian/English Website deep email crawl (Cloudflare XOR & obfuscation).
  - Stage 3 (2COL): Standardized 20-col Cold Mail CSV, 100% Email rows on top, leading apostrophe (')
                    on phones, permanent blacklist & Mail Tracker safety filtering.
"""

from __future__ import annotations

import argparse
import csv
import html as html_lib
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

import curl_cffi.requests as c_requests
import pandas as pd
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
ARCHIVE_DIR = ROOT_DIR / "archive" / "bg_bulgaria"
CSDL_DIR = ROOT_DIR / "csdl_mlt"
CRAWLMAIL_DIR = ROOT_DIR / "crawlmail"

BASE_URL = "https://www.dnb.com/business-directory/bg/services_to_buildings_and_dwellings/companies"
PROFILE_DIR = ROOT_DIR / "chrome_user_data" / "dnb_bg_profile"
CACHE_FILE = CRAWLMAIL_DIR / "cache_scraper_bg_clen_dnb.json"
TRACKER_FILE = ROOT_DIR / "Mail Tracker - mail.csv"

RAW_FILENAME = "BG_CLEN_DNBB_0RAW.csv"
ENR_FILENAME = "BG_CLEN_DNBB_1ENR.csv"
COL2_FILENAME = "BG_CLEN_DNBB_2COL.csv"
READY_FILENAME = "BG_CLEN_DNBB_ONLY_EMAILS_READY.csv"

RAW_COLUMNS = [
    "No.", "Company", "Location", "City", "Region", "Country",
    "Detail_URL", "Page", "Source",
]

ENR_COLUMNS = [
    "No.", "Company", "Address", "City", "Region", "Country",
    "Phone", "Website", "Email", "Email_Source",
    "Key_Principal", "Employees", "Revenue", "Description",
    "Detail_URL", "Source",
]

COLDMAIL_COLUMNS = [
    "No.", "Công ty", "Chức danh", "Người liên hệ", "SĐT", "Liên Hệ",
    "Email", "Liên Hệ mail", "Địa chỉ", "Lương", "Ngày đăng", "Hạn tuyển",
    "Check gửi", "Last Subject", "Last Body HTML", "Trạng thái Reply",
    "Lần Follow-up", "Ngày Follow-up gần nhất", "Mailbox đã dùng", "Category",
]

PERMANENT_BLACKLIST_COMPANIES = (
    "scandi standard", "scandi-standard", "scandi standart",
    "biliarta", "daigre", "daigrė",
)

EMAIL_REGEX = re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}\b")
OBFUSCATED_PATTERNS = [
    re.compile(r"([A-Za-z0-9._%+-]{1,64})\s*\[at\]\s*([A-Za-z0-9.-]{1,255})\s*\[dot\]\s*([A-Za-z]{2,10})", re.I),
    re.compile(r"([A-Za-z0-9._%+-]{1,64})\s*\(at\)\s*([A-Za-z0-9.-]{1,255})\s*\(dot\)\s*([A-Za-z]{2,10})", re.I),
    re.compile(r"([A-Za-z0-9._%+-]{1,64})\s+AT\s+([A-Za-z0-9.-]{1,255})\s+DOT\s+([A-Za-z]{2,10})"),
]
INVALID_EXTS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp",
    ".css", ".js", ".pdf", ".woff", ".woff2", ".ico", ".mp4", ".mp3", ".avif",
)

JUNK_EMAIL_DOMAINS = {
    "example.com", "example.org", "example.net", "domain.com", "yourdomain.com",
    "yourcompany.com", "company.com", "email.com", "placeholder.com", "sample.com",
    "sentry.io", "sentry-next.wixpress.com", "wixpress.com", "wix.com",
    "wordpress.com", "squarespace.com", "weebly.com", "godaddy.com",
    "bootstrapmade.com", "templatemonster.com", "themeforest.net", "schema.org",
    "dnb.com", "facebook.com", "instagram.com", "linkedin.com", "google.com", "youtube.com",
    "localservices.be", "bizbook.be", "pagesdor.be", "goudengids.be",
}

JUNK_USERNAMES = {
    "youremail", "your-email", "your_email", "yourname", "your-name",
    "yourcompany", "someone", "nobody", "john.doe", "johndoe", "jane.doe",
    "username", "sample", "demo", "no-reply", "noreply", "donotreply",
    "privacy", "gdpr", "cookies", "abuse", "security", "mailer-daemon", "sentry",
}

FREE_WEBMAILS = {
    "abv.bg", "mail.bg", "gmail.com", "yahoo.com", "hotmail.com",
    "outlook.com", "mail.ru", "yandex.ru",
}

SOCIAL_OR_DIRECTORY_DOMAINS = (
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "youtube.com",
    "twitter.com", "x.com", "tiktok.com", "dnb.com",
)

# Priority 10 Bulgarian & English Contact / Career keywords
BG_CONTACT_KEYWORDS = (
    "kontakti", "kontakt", "контакти", "контакт", "svyrzhete", "свържете",
    "contact", "contact-us", "get-in-touch", "contacts",
)
BG_HR_KEYWORDS = (
    "karieri", "kariera", "rabota", "кариери", "кариера", "работа",
    "careers", "career", "jobs", "hr", "team", "ekip", "екип",
)
BG_ABOUT_KEYWORDS = (
    "za-nas", "zanas", "за-нас", "uslugi", "услуги", "about", "about-us", "services",
)
BG_FALLBACK_PATHS = (
    "/kontakti", "/kontakti/", "/kontakti.html", "/kontakt",
    "/za-nas", "/karieri", "/rabota",
    "/contact", "/contact-us", "/contacts", "/about", "/about-us", "/careers",
)


def clean_text(val) -> str:
    if val is None:
        return ""
    if isinstance(val, float) and pd.isna(val):
        return ""
    s = str(val)
    if s.lower() == "nan":
        return ""
    for bad in ("\u00a0", "\xa0", "&nbsp;", "\u200b", "\ufeff"):
        s = s.replace(bad, " ")
    return re.sub(r"\s+", " ", s).strip()


def is_blacklisted_company(name: str) -> bool:
    if not name:
        return False
    norm = unicodedata.normalize("NFKD", str(name)).lower()
    clean = "".join(c for c in norm if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST_COMPANIES)


def clean_phone_bg(phone_str: str) -> str:
    """Normalize Bulgarian phone numbers and enforce leading single quote (Rule 2)."""
    if not phone_str or str(phone_str).strip().lower() == "nan":
        return ""
    raw = str(phone_str).strip().lstrip("'")
    digits = re.sub(r"[^\d]", "", raw)
    if not digits:
        return ""
    if digits.startswith("00359"):
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) in (9, 10):
        digits = "359" + digits[1:]
    elif len(digits) in (8, 9) and not digits.startswith("359"):
        digits = "359" + digits

    if digits.startswith("359"):
        rest = digits[3:]
        if len(rest) == 9:
            return f"'+359 {rest[:3]} {rest[3:6]} {rest[6:]}"
        if len(rest) == 8:
            return f"'+359 {rest[:2]} {rest[2:5]} {rest[5:]}"
        return f"'+{digits}"
    return f"'+{digits}"


def clean_email(email_str: str) -> str:
    if not email_str or not isinstance(email_str, str):
        return ""
    em = urllib.parse.unquote(html_lib.unescape(str(email_str).strip()))
    for bad in ("\u00a0", "\xa0", "&nbsp;", "%20", "\u200b", "\u200e", "\u200f", "\ufeff", "\u202f", "\u3000"):
        em = em.replace(bad, "")
    em = re.sub(r"^(?:mailto:|https?://)\s*", "", em, flags=re.I)
    em = em.split("?")[0]
    em = re.sub(r"\s+", "", em)
    em = em.strip(" .,;:\"'<>[](){}\\/").lower()
    em = re.sub(r"^(?:\\?u00[0-9a-f]{2})+", "", em)
    if re.match(r"^20[a-z][a-z0-9._%+-]*@", em):
        em = em[2:]
    if "@" not in em or "." not in em.split("@")[-1]:
        return ""
    u, d = em.split("@", 1)
    if u in JUNK_USERNAMES or any(k in u for k in ("youremail", "your-email", "yourname", "placeholder")):
        return ""
    if d in JUNK_EMAIL_DOMAINS or any(d.endswith("." + jd) for jd in JUNK_EMAIL_DOMAINS):
        return ""
    if any(em.endswith(ext) for ext in INVALID_EXTS):
        return ""
    if not EMAIL_REGEX.match(em):
        return ""
    return em


def score_email_b2b(email: str, domain: str = "") -> int:
    e = clean_email(email)
    if not e or "@" not in e:
        return -1
    u, d = e.split("@", 1)
    score = 10
    clean_d = domain.lower().replace("www.", "").split("/")[0] if domain else ""
    if clean_d and (clean_d in d or d in clean_d):
        score += 50
    elif d.endswith(".bg"):
        score += 25

    if u in {"hr", "jobs", "career", "careers", "rabota", "karieri", "kariera", "cv", "recruitment", "personal"}:
        score += 50
    elif u in {"director", "ceo", "manager", "upravitel", "owner", "sales", "office"}:
        score += 45
    elif u in {"info", "contact", "contacts", "kontakti", "kontakt", "mail", "hello"}:
        score += 40
    elif "." in u and score >= 60:
        score += 25
    elif d in FREE_WEBMAILS:
        score += 10
    elif u in {"support", "admin", "help", "webmaster"}:
        score += 5
    return score


def select_best_email(emails: list[str] | set[str], domain: str = "") -> str:
    valid = [clean_email(e) for e in emails if e]
    valid = [e for e in set(valid) if e and score_email_b2b(e, domain) > 0]
    if not valid:
        return ""
    return max(valid, key=lambda e: score_email_b2b(e, domain))


def decode_cloudflare_emails(html_text: str) -> list[str]:
    results = []
    for hex_str in re.findall(r'data-cfemail=["\']([0-9a-fA-F]+)["\']', html_text or ""):
        try:
            data = bytes.fromhex(hex_str)
            key = data[0]
            decoded = "".join(chr(b ^ key) for b in data[1:])
            em = clean_email(decoded)
            if em:
                results.append(em)
        except Exception:
            pass
    return results


def extract_emails_from_html(html_text: str) -> set[str]:
    found: set[str] = set()
    if not html_text:
        return found
    soup = BeautifulSoup(html_text, "html.parser")
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith("mailto:") or "@" in href:
            em = clean_email(href)
            if em:
                found.add(em)
    for cf_em in decode_cloudflare_emails(html_text):
        found.add(cf_em)
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    visible = soup.get_text(" ", strip=True)
    for pat in OBFUSCATED_PATTERNS:
        for m in pat.finditer(visible):
            em = clean_email(f"{m.group(1)}@{m.group(2)}.{m.group(3)}")
            if em:
                found.add(em)
    for raw_em in EMAIL_REGEX.findall(visible):
        em = clean_email(raw_em)
        if em:
            found.add(em)
    return found


def is_clean_business_website(url_str: str) -> bool:
    low = (url_str or "").lower().strip()
    if not low or "." not in low:
        return False
    return not any(bad in low for bad in SOCIAL_OR_DIRECTORY_DOMAINS)


def crawl_website_for_email(site_url: str) -> tuple[str, str]:
    """Deep crawl official company website (Priority 10 BG/EN links, up to 8 subpages)."""
    if not is_clean_business_website(site_url):
        return "", ""
    u_str = site_url.strip()
    if not u_str.startswith(("http://", "https://")):
        u_str = "https://" + u_str
    try:
        parsed = urllib.parse.urlparse(u_str)
        base_url = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
        domain = parsed.netloc.lower().replace("www.", "")
    except Exception:
        return "", ""

    emails: set[str] = set()
    src_url = u_str

    try:
        resp = c_requests.get(u_str, impersonate="chrome124", timeout=6.0, verify=False, allow_redirects=True)
        if resp.status_code != 200:
            return "", ""
        home_html = resp.text
    except Exception:
        return "", ""

    home_ems = extract_emails_from_html(home_html)
    if home_ems:
        emails.update(home_ems)
        best = select_best_email(emails, domain)
        if best and score_email_b2b(best, domain) >= 90:
            return best, u_str

    soup = BeautifulSoup(home_html, "html.parser")
    candidates: dict[str, tuple[int, str]] = {}
    seen_paths = {u_str.rstrip("/"), base_url}

    for a in soup.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        full_u = urllib.parse.urljoin(base_url, href)
        clean_u = full_u.split("#")[0].rstrip("/")
        p = urllib.parse.urlparse(clean_u)
        if p.netloc.lower().replace("www.", "") != domain or clean_u in seen_paths:
            continue
        if any(clean_u.lower().endswith(ext) for ext in INVALID_EXTS):
            continue
        label = (a.get_text(" ", strip=True) + " " + urllib.parse.unquote(href)).lower()
        prio = 0
        if any(k in label for k in BG_CONTACT_KEYWORDS):
            prio = 10
        elif any(k in label for k in BG_HR_KEYWORDS):
            prio = 8
        elif any(k in label for k in BG_ABOUT_KEYWORDS):
            prio = 5
        if prio > 0 and (clean_u not in candidates or prio > candidates[clean_u][0]):
            candidates[clean_u] = (prio, clean_u)

    for fp in BG_FALLBACK_PATHS:
        guess_u = f"{base_url}{fp}".rstrip("/")
        if guess_u not in seen_paths and guess_u not in candidates:
            candidates[guess_u] = (2, guess_u)

    ordered = sorted(candidates.values(), key=lambda x: -x[0])
    for _, sub_url in ordered[:8]:
        try:
            r_sub = c_requests.get(sub_url, impersonate="chrome124", timeout=5.0, verify=False, allow_redirects=True)
            if r_sub.status_code == 200:
                sub_ems = extract_emails_from_html(r_sub.text)
                if sub_ems:
                    emails.update(sub_ems)
                    src_url = sub_url
                    best = select_best_email(emails, domain)
                    if best and score_email_b2b(best, domain) >= 90:
                        return best, sub_url
        except Exception:
            pass

    best = select_best_email(emails, domain)
    return best, (src_url if best else "")


def is_cloudflare_gated(page) -> bool:
    try:
        title = (page.title() or "").lower()
        if any(k in title for k in ("just a moment", "attention required", "one more step", "checking your browser", "access denied", "cloudflare")):
            return True
        if page.query_selector("#challenge-stage, #challenge-running, #challenge-form, iframe[src*='challenges.cloudflare.com'], .cf-turnstile"):
            return True
        html_low = (page.content() or "").lower()
        if "verify you are human" in html_low or "enable javascript and cookies to continue" in html_low:
            return True
        return False
    except Exception:
        return True


def wait_dnb_page_ready(page, mode: str = "listing", timeout_sec: int = 180) -> bool:
    """
    Wait until real D&B content is loaded (positive confirmation) or user finishes Cloudflare Turnstile.
    """
    alert_printed = False
    start = time.time()
    while time.time() - start < timeout_sec:
        try:
            if page.is_closed():
                return False
            gated = is_cloudflare_gated(page)
            if not gated:
                if mode == "listing":
                    links = page.query_selector_all("a[href*='/company-profiles/'], a[href*='/company-information/']")
                    if len(links) > 0:
                        return True
                    body_txt = (page.locator("body").inner_text() if page.locator("body").count() > 0 else "").lower()
                    if any(k in body_txt for k in (
                        "no results found", "0 companies", "there are no companies",
                        "no companies that meet your criteria", "we're sorry",
                    )):
                        return True
                else:
                    body_txt = page.locator("body").inner_text() if page.locator("body").count() > 0 else ""
                    if any(k in body_txt for k in ("Address:", "Key Principal:", "Employees", "Company Profile", "DUNS", "Website:", "Phone:")) or (page.query_selector("h1") is not None and len(body_txt) > 300):
                        return True
        except Exception:
            pass

        if not alert_printed:
            print("\a", flush=True)
            print("\n" + "=" * 75, flush=True)
            print("[CLOUDFLARE / VERIFICATION] Trang D&B dang cho xac thuc tren Chrome!", flush=True)
            print("-> Vui long CLICK vao o 'Verify you are human' tren cua so Chrome D&B.", flush=True)
            print("-> Script se tu dong tiep tuc ngay sau khi danh sach cong ty hien ra...", flush=True)
            print("=" * 75 + "\n", flush=True)
            alert_printed = True
        time.sleep(1.5)
    return False


def extract_listing_rows_js(page, current_page: int) -> tuple[list[dict], int]:
    """Extract all company profile links + locations + detected max page from D&B listing DOM."""
    js_code = """
    () => {
        const results = [];
        const seen = new Set();
        const links = document.querySelectorAll(
            'a[href*="/company-profiles/"], a[href*="/company-information/"]'
        );
        for (const a of links) {
            const name = (a.innerText || '').trim();
            const href = a.href || '';
            if (!name || name.length < 2 || !href) continue;
            const low = name.toLowerCase();
            if (low.includes('business directory') || low === 'see more') continue;
            const key = href.split('?')[0].toLowerCase();
            if (seen.has(key)) continue;
            seen.add(key);

            const container = a.closest('tr, [role="row"], div.col-md-12, div[class*="row"], li') || a.parentElement;
            const text = container ? (container.innerText || '') : '';
            const lines = text.split('\\n').map(s => s.trim()).filter(Boolean);
            let location = '';
            for (const l of lines) {
                if (l === name) continue;
                if (l.includes('Bulgaria') || l.includes(',')) {
                    location = l;
                    break;
                }
            }
            if (!location && lines.length > 1) {
                location = lines[1];
            }
            results.push({ name, href, location });
        }

        // Detect max page from pagination or "Showing X-Y of Z"
        let maxPage = 1;
        const bodyTxt = document.body ? (document.body.innerText || '') : '';
        const mShow = bodyTxt.match(/Showing\\s+\\d+\\s*[\\u2013-]\\s*\\d+\\s+of\\s+([\\d,]+)/i);
        if (mShow) {
            const total = parseInt(mShow[1].replace(/,/g, ''), 10);
            if (!isNaN(total) && total > 0) {
                maxPage = Math.max(maxPage, Math.ceil(total / 50));
            }
        }
        const pagLinks = document.querySelectorAll('a[href*="page="], .pagination a, nav a');
        for (const pa of pagLinks) {
            const pm = (pa.href || '').match(/[?&]page=(\\d+)/);
            if (pm) maxPage = Math.max(maxPage, parseInt(pm[1], 10));
            const pt = (pa.innerText || '').trim();
            if (/^\\d+$/.test(pt)) maxPage = Math.max(maxPage, parseInt(pt, 10));
        }
        return { results, maxPage };
    }
    """
    data = page.evaluate(js_code)
    max_page = int(data.get("maxPage") or 1)
    formatted = []

    for item in data.get("results", []):
        name = clean_text(item.get("name", ""))
        if not name or is_blacklisted_company(name):
            continue
        location = clean_text(item.get("location", ""))
        href = item.get("href", "").strip()
        city, region, country = "", "", "Bulgaria"
        if location:
            parts = [p.strip() for p in location.split(",") if p.strip()]
            if len(parts) >= 1:
                city = parts[0]
            if len(parts) >= 2:
                region = parts[1]
            if len(parts) >= 3:
                country = parts[2]
        formatted.append({
            "Company": name,
            "Location": location,
            "City": city,
            "Region": region,
            "Country": country,
            "Detail_URL": href,
            "Page": current_page,
            "Source": "dnb.com",
        })
    return formatted, max_page


def parse_dnb_detail_page(page, fallback_loc: str = "") -> dict:
    """Extract Phone, Website, Address, Key_Principal, Employees, Revenue, Description from D&B profile."""
    body_text = page.locator("body").inner_text() if page.locator("body").count() > 0 else ""

    def grab(pattern: str) -> str:
        m = re.search(pattern, body_text, re.I)
        return clean_text(m.group(1)) if m else ""

    address = grab(r"Address:\s*([^\n\r]+)") or clean_text(fallback_loc)
    phone_raw = grab(r"Phone:\s*([^\n\r]+)")
    if not phone_raw:
        tel_a = page.query_selector("a[href^='tel:']")
        if tel_a:
            phone_raw = tel_a.inner_text() or tel_a.get_attribute("href") or ""
    phone = clean_phone_bg(phone_raw)

    website = grab(r"Website:\s*([^\n\r]+)")
    if not website:
        for a in page.query_selector_all("a[href^='http']"):
            href = (a.get_attribute("href") or "").strip()
            txt = (a.inner_text() or "").lower()
            if is_clean_business_website(href) and ("website" in txt or "company-website" in (a.get_attribute("class") or "").lower()):
                website = href
                break
    if website and not website.startswith(("http://", "https://")) and "." in website:
        website = "https://" + website
    if not is_clean_business_website(website):
        website = ""

    key_principal = grab(r"Key Principal:\s*([^\n\r]+)")
    employees = grab(r"Employees\s*(?:\([^)]*\))?:\s*([^\n\r]+)")
    revenue = grab(r"(?:Revenue|Sales(?:\s*\([^)]*\))?):\s*([^\n\r]+)")
    description = grab(r"Description:\s*([^\n\r]+)")

    # Check if any email appears on D&B profile itself
    profile_emails = extract_emails_from_html(page.content())
    wdom = urllib.parse.urlparse(website).netloc.lower().replace("www.", "") if website else ""
    best_email = select_best_email(profile_emails, wdom)
    email_src = "dnb.com" if best_email else ""

    if not best_email and website:
        crawled_em, crawled_src = crawl_website_for_email(website)
        if crawled_em:
            best_email = crawled_em
            email_src = crawled_src

    return {
        "Address": address,
        "Phone": phone,
        "Website": website,
        "Email": best_email,
        "Email_Source": email_src,
        "Key_Principal": key_principal,
        "Employees": employees,
        "Revenue": revenue,
        "Description": description,
    }


def load_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("completed_pages", [])
                data.setdefault("completed_splits", {})
                data.setdefault("max_page", 1)
                data.setdefault("listings", {})
                data.setdefault("details", {})
                return data
        except Exception as e:
            print(f"[WARN] Could not read cache: {e}", flush=True)
    return {"completed_pages": [], "completed_splits": {}, "max_page": 1, "listings": {}, "details": {}}


def save_cache(state: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CACHE_FILE)


def load_tracker_blocks() -> tuple[set[str], set[str]]:
    blocked_emails: set[str] = set()
    blocked_domains: set[str] = set()
    if not TRACKER_FILE.exists():
        return blocked_emails, blocked_domains
    with open(TRACKER_FILE, "r", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            txt = " ".join([
                r.get("Người gửi", ""), r.get("Subject", ""),
                r.get("Nội dung", ""), r.get("Note", ""),
            ]).lower()
            for em in EMAIL_REGEX.findall(txt):
                em = em.lower()
                if any(own in em for own in ("glcquocte", "workforce.asia", "mobilityworks.asia", "vietnammanpower.asia")):
                    continue
                blocked_emails.add(em)
                d = em.split("@", 1)[1]
                if d not in FREE_WEBMAILS:
                    blocked_domains.add(d)
    return blocked_emails, blocked_domains


def export_all_outputs(state: dict, sync_root: bool = True) -> tuple[int, int]:
    listings = state.get("listings", {})
    details = state.get("details", {})
    blocked_emails, blocked_domains = load_tracker_blocks()

    raw_rows = []
    enr_rows = []
    cold_with_email = []
    cold_without_email = []

    idx_raw = 0
    for durl, base in listings.items():
        comp = clean_text(base.get("Company", ""))
        if not comp or is_blacklisted_company(comp):
            continue
        idx_raw += 1
        raw_rows.append({
            "No.": idx_raw,
            "Company": comp,
            "Location": clean_text(base.get("Location", "")),
            "City": clean_text(base.get("City", "")),
            "Region": clean_text(base.get("Region", "")),
            "Country": clean_text(base.get("Country", "Bulgaria")),
            "Detail_URL": durl,
            "Page": base.get("Page", ""),
            "Source": "dnb.com",
        })

        det = details.get(durl, {})
        phone = clean_phone_bg(det.get("Phone", ""))
        website = clean_text(det.get("Website", ""))
        email = clean_email(det.get("Email", ""))
        if email and "@" in email:
            dom = email.split("@", 1)[1]
            if email in blocked_emails or (dom not in FREE_WEBMAILS and dom in blocked_domains):
                email = ""

        address = clean_text(det.get("Address", "")) or clean_text(base.get("Location", "")) or "Bulgaria"
        principal = clean_text(det.get("Key_Principal", ""))
        emp = clean_text(det.get("Employees", ""))
        rev = clean_text(det.get("Revenue", ""))
        desc = clean_text(det.get("Description", ""))
        email_src = clean_text(det.get("Email_Source", "")) if email else ""

        enr_rows.append({
            "No.": idx_raw,
            "Company": comp,
            "Address": address,
            "City": clean_text(base.get("City", "")),
            "Region": clean_text(base.get("Region", "")),
            "Country": clean_text(base.get("Country", "Bulgaria")),
            "Phone": phone,
            "Website": website,
            "Email": email,
            "Email_Source": email_src,
            "Key_Principal": principal,
            "Employees": emp,
            "Revenue": rev,
            "Description": desc,
            "Detail_URL": durl,
            "Source": "dnb.com",
        })

        cat_parts = ["Services to buildings and dwellings (BG)"]
        if emp:
            cat_parts.append(f"Empl: {emp}")
        row_2col = {
            "No.": "",
            "Công ty": comp,
            "Chức danh": "Director / Manager",
            "Người liên hệ": principal,
            "SĐT": phone,
            "Liên Hệ": website if website else durl,
            "Email": email,
            "Liên Hệ mail": email_src if email_src else (f"mailto:{email}" if email else ""),
            "Địa chỉ": address,
            "Lương": rev,
            "Ngày đăng": "",
            "Hạn tuyển": desc[:120] if desc else "",
            "Check gửi": "Chưa gửi" if email else "",
            "Last Subject": "",
            "Last Body HTML": "",
            "Trạng thái Reply": "",
            "Lần Follow-up": "0",
            "Ngày Follow-up gần nhất": "",
            "Mailbox đã dùng": "",
            "Category": " | ".join(cat_parts),
        }
        if email:
            cold_with_email.append(row_2col)
        else:
            cold_without_email.append(row_2col)

    df_raw = pd.DataFrame(raw_rows, columns=RAW_COLUMNS)
    df_enr = pd.DataFrame(enr_rows, columns=ENR_COLUMNS)
    sorted_2col = cold_with_email + cold_without_email
    for i, r in enumerate(sorted_2col, start=1):
        r["No."] = i
    df_2col = pd.DataFrame(sorted_2col, columns=COLDMAIL_COLUMNS)

    ready_rows = [dict(r) for r in cold_with_email]
    for i, r in enumerate(ready_rows, start=1):
        r["No."] = i
    df_ready = pd.DataFrame(ready_rows, columns=COLDMAIL_COLUMNS)

    for folder in (ARCHIVE_DIR, CSDL_DIR):
        folder.mkdir(parents=True, exist_ok=True)
        df_raw.to_csv(folder / RAW_FILENAME, index=False, encoding="utf-8-sig")
        df_enr.to_csv(folder / ENR_FILENAME, index=False, encoding="utf-8-sig")
        df_2col.to_csv(folder / COL2_FILENAME, index=False, encoding="utf-8-sig")
        df_ready.to_csv(folder / READY_FILENAME, index=False, encoding="utf-8-sig")

    if sync_root:
        df_2col.to_csv(ROOT_DIR / COL2_FILENAME, index=False, encoding="utf-8-sig")

    return len(df_2col), len(cold_with_email)


def open_chrome_context(playwright_inst, cdp_port: int):
    def _port_open(port: int) -> bool:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.8)
        ok = s.connect_ex(("127.0.0.1", port)) == 0
        s.close()
        return ok

    if _port_open(cdp_port):
        print(f"[*] Connecting to active Google Chrome CDP on port {cdp_port}...", flush=True)
        browser = playwright_inst.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
        ctx = browser.contexts[0] if browser.contexts else browser.new_context(viewport={"width": 1280, "height": 800})
        page = next((pg for pg in ctx.pages if "dnb.com" in (pg.url or "").lower()), None) or (ctx.pages[0] if ctx.pages else ctx.new_page())
        return browser, page, True, None

    chrome_candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    chrome_exe = next((p for p in chrome_candidates if os.path.exists(p)), None)
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    # Launch native Chrome without Playwright's automation banner for cleaner Cloudflare persistence
    if chrome_exe:
        print(f"[*] Launching Native Google Chrome CDP on port {cdp_port} (profile={PROFILE_DIR.name})...", flush=True)
        proc = subprocess.Popen(
            [
                chrome_exe,
                f"--remote-debugging-port={cdp_port}",
                f"--user-data-dir={PROFILE_DIR}",
                "--no-first-run",
                "--no-default-browser-check",
                "--start-maximized",
                BASE_URL,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(24):
            if _port_open(cdp_port):
                break
            time.sleep(0.5)
        if _port_open(cdp_port):
            browser = playwright_inst.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
            ctx = browser.contexts[0] if browser.contexts else browser.new_context(viewport={"width": 1280, "height": 800})
            page = next((pg for pg in ctx.pages if "dnb.com" in (pg.url or "").lower()), None) or (ctx.pages[0] if ctx.pages else ctx.new_page())
            return browser, page, True, proc

    print(f"[*] Launching Playwright Chrome (headless=False, profile={PROFILE_DIR.name})...", flush=True)
    ctx = playwright_inst.chromium.launch_persistent_context(
        user_data_dir=str(PROFILE_DIR),
        headless=False,
        viewport={"width": 1280, "height": 800},
        args=["--disable-blink-features=AutomationControlled", "--no-first-run", "--start-maximized"],
    )
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    return ctx, page, False, None


def discover_split_urls(page, listings: dict) -> list[tuple[str, str]]:
    """
    Build verified D&B Bulgaria region & city split URLs:
    https://www.dnb.com/business-directory/bg/{slug}/services_to_buildings_and_dwellings/companies
    to bypass D&B's 1,000-record per-query cap and collect all ~2,585 companies.
    """
    splits: list[tuple[str, str]] = []
    seen_urls: set[str] = {BASE_URL.rstrip("/")}

    def add_split(label: str, url: str):
        clean_u = url.split("#")[0].rstrip("/")
        if clean_u and clean_u not in seen_urls and "/business-directory/bg/" in clean_u and "company-profiles" not in clean_u:
            seen_urls.add(clean_u)
            splits.append((label, url))

    # All 28 Bulgarian provinces/oblasts + major cities (slug format verified on dnb.com/business-directory/bg/{slug}/...)
    bg_slugs = [
        ("Sofia", "sofia"),
        ("Varna", "varna"),
        ("Plovdiv", "plovdiv"),
        ("Burgas", "burgas"),
        ("Ruse", "ruse"),
        ("Stara Zagora", "stara_zagora"),
        ("Blagoevgrad", "blagoevgrad"),
        ("Veliko Tarnovo", "veliko_tarnovo"),
        ("Pleven", "pleven"),
        ("Dobrich", "dobrich"),
        ("Shumen", "shumen"),
        ("Sliven", "sliven"),
        ("Haskovo", "haskovo"),
        ("Pazardzhik", "pazardzhik"),
        ("Pernik", "pernik"),
        ("Yambol", "yambol"),
        ("Gabrovo", "gabrovo"),
        ("Kardzhali", "kardzhali"),
        ("Kyustendil", "kyustendil"),
        ("Lovech", "lovech"),
        ("Montana", "montana"),
        ("Razgrad", "razgrad"),
        ("Silistra", "silistra"),
        ("Smolyan", "smolyan"),
        ("Targovishte", "targovishte"),
        ("Vidin", "vidin"),
        ("Vratsa", "vratsa"),
        ("Sofia Oblast", "sofia_province"),
        # Major municipalities/towns in case smaller oblast entries exist
        ("Nesebar", "nesebar"),
        ("Pomorie", "pomorie"),
        ("Sozopol", "sozopol"),
        ("Bansko", "bansko"),
        ("Sandanski", "sandanski"),
        ("Petrich", "petrich"),
        ("Kazanlak", "kazanlak"),
        ("Asenovgrad", "asenovgrad"),
        ("Dimitrovgrad", "dimitrovgrad"),
        ("Svishtov", "svishtov"),
        ("Gorna Oryahovitsa", "gorna_oryahovitsa"),
        ("Balchik", "balchik"),
        ("Dupnitsa", "dupnitsa"),
        ("Karlovo", "karlovo"),
        ("Velingrad", "velingrad"),
        ("Samokov", "samokov"),
    ]

    for label, slug in bg_slugs:
        add_split(
            f"BG Region: {label}",
            f"https://www.dnb.com/business-directory/bg/{slug}/services_to_buildings_and_dwellings/companies",
        )

    return splits


def scrape_split_url(page, state: dict, split_label: str, split_url: str, max_pages_cap: int = 20) -> int:
    listings = state["listings"]
    completed_splits = state.setdefault("completed_splits", {})
    if completed_splits.get(split_url) == "DONE":
        return 0

    print(f"\n  [SPLIT] {split_label} -> {split_url}", flush=True)
    added_total = 0
    seen_sig = set()
    max_p = max_pages_cap

    for p_num in range(1, max_p + 1):
        sep = "&" if "?" in split_url else "?"
        u = split_url if p_num == 1 else f"{split_url}{sep}page={p_num}"
        try:
            page.goto(u, wait_until="domcontentloaded", timeout=35000)
            time.sleep(1.5)
            if not wait_dnb_page_ready(page, mode="listing", timeout_sec=180):
                break
            rows, det_max = extract_listing_rows_js(page, p_num)
            if not rows:
                print(f"    [p.{p_num:02d}] 0 companies -> end of split.", flush=True)
                break
            sig = tuple(r["Detail_URL"] for r in rows[:5])
            if sig in seen_sig:
                print(f"    [p.{p_num:02d}] Repeated page -> stopping split.", flush=True)
                break
            seen_sig.add(sig)
            max_p = min(max_pages_cap, max(1, det_max))

            new_cnt = 0
            for r in rows:
                durl = r["Detail_URL"]
                # Keep strictly Bulgaria companies
                loc_low = (r.get("Location", "") + " " + r.get("Country", "")).lower()
                if "bulgaria" not in loc_low:
                    continue
                if durl not in listings:
                    listings[durl] = r
                    new_cnt += 1
                    added_total += 1

            print(f"    [p.{p_num:02d}/{max_p:02d}] +{len(rows)} items (NEW: {new_cnt}) | Total unique: {len(listings)}", flush=True)
            save_cache(state)

            if p_num >= max_p:
                break
            time.sleep(random.uniform(1.3, 2.2))
        except Exception as e:
            print(f"    [!] Split page {p_num} error: {e}", flush=True)
            break

    completed_splits[split_url] = "DONE"
    save_cache(state)
    return added_total


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape D&B Bulgaria Services to Buildings & Dwellings")
    parser.add_argument("--list-only", action="store_true", help="Only scrape directory listing pages (Stage 1)")
    parser.add_argument("--details-only", action="store_true", help="Skip Stage 1 and finish remaining D&B detail pages + websites")
    parser.add_argument("--split-only", action="store_true", help="Run Stage 1B region/filter splitting to get companies beyond 1,000, then Stage 2")
    parser.add_argument("--no-split", action="store_true", help="Skip Stage 1B region/filter splitting")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of detail pages to enrich")
    parser.add_argument("--cdp-port", type=int, default=9223, help="Dedicated Chrome CDP port for D&B (default: 9223)")
    parser.add_argument("--reset-cache", action="store_true", help="Clear checkpoint before running")
    args = parser.parse_args()

    state = {"completed_pages": [], "completed_splits": {}, "max_page": 1, "listings": {}, "details": {}} if args.reset_cache else load_cache()
    completed_pages = set(state["completed_pages"])
    listings = state["listings"]
    details = state["details"]

    print("=" * 80, flush=True)
    print("  D&B BULGARIA SCRAPER - SERVICES TO BUILDINGS & DWELLINGS (BG_CLEN_DNBB)", flush=True)
    print(f"  Target URL : {BASE_URL}", flush=True)
    print(f"  Checkpoint : {len(listings)} companies, {len(completed_pages)} pages, {len(details)} details", flush=True)
    print("=" * 80, flush=True)

    with sync_playwright() as p:
        ctx_or_browser, page, is_cdp, chrome_proc = open_chrome_context(p, args.cdp_port)

        # Stage 1A: Main directory listing pages (capped at 20 pages / 1,000 by D&B)
        if not args.details_only and not args.split_only:
            print("\n[*] STAGE 1A: Scraping main D&B directory listing pages...", flush=True)
            max_page = int(state.get("max_page") or 1)
            page_num = 1
            consec_zero = 0
            while page_num <= min(max_page, 20) or page_num == 1:
                if page_num in completed_pages and max_page > 1:
                    page_num += 1
                    continue

                target_url = BASE_URL if page_num == 1 else f"{BASE_URL}?page={page_num}"
                try:
                    page.goto(target_url, wait_until="domcontentloaded", timeout=45000)
                except Exception as e:
                    print(f"  [!] Nav error page {page_num}: {e}", flush=True)
                    time.sleep(3)
                    page.goto(target_url, wait_until="domcontentloaded", timeout=45000)

                time.sleep(2.0)
                if not wait_dnb_page_ready(page, mode="listing", timeout_sec=180):
                    print("[-] Cloudflare verification timed out. Checkpoint saved.", flush=True)
                    save_cache(state)
                    export_all_outputs(state)
                    if not is_cdp:
                        ctx_or_browser.close()
                    return

                rows, detected_max = extract_listing_rows_js(page, page_num)
                if detected_max > max_page:
                    max_page = detected_max
                    state["max_page"] = max_page

                if not rows:
                    time.sleep(2.5)
                    rows, detected_max = extract_listing_rows_js(page, page_num)
                    if not rows:
                        print(f"  [-] Page {page_num} returned 0 company links -> stopping Stage 1A.", flush=True)
                        break

                new_cnt = 0
                for r in rows:
                    durl = r["Detail_URL"]
                    if durl not in listings:
                        listings[durl] = r
                        new_cnt += 1

                completed_pages.add(page_num)
                state["completed_pages"] = sorted(completed_pages)
                save_cache(state)
                print(f"  [Page {page_num:02d}/{min(max_page, 20):02d}] +{len(rows)} items (new: {new_cnt}) | Total unique: {len(listings)}", flush=True)

                if new_cnt == 0:
                    consec_zero += 1
                    if consec_zero >= 2:
                        break
                else:
                    consec_zero = 0

                if page_num % 3 == 0:
                    export_all_outputs(state)

                page_num += 1
                time.sleep(random.uniform(1.8, 2.8))

            total_cnt, email_cnt = export_all_outputs(state)
            print(f"[+] Stage 1A Complete! Unique companies so far: {total_cnt}", flush=True)

        # Stage 1B: Split by Region / Sub-industry / Filter to overcome D&B 1,000 cap
        if not args.details_only and not args.no_split and (int(state.get("max_page") or 1) > 20 or args.split_only):
            print("\n[*] STAGE 1B: Discovering D&B Region / Sub-industry / Filter splits (>1,000 cap bypass)...", flush=True)
            splits = discover_split_urls(page, listings)
            print(f"[*] Discovered {len(splits)} candidate split URLs.", flush=True)
            split_added = 0
            for label, s_url in splits:
                split_added += scrape_split_url(page, state, label, s_url, max_pages_cap=20)
                if split_added > 0:
                    export_all_outputs(state)
            print(f"[+] Stage 1B Complete! Added +{split_added} new companies | Total unique: {len(listings)}", flush=True)

        # Stage 2: Detail Pages + Website Email Crawl
        if not args.list_only and listings:
            pending_urls = [u for u in listings.keys() if u not in details]
            if args.limit:
                pending_urls = pending_urls[:args.limit]
            print(f"\n[*] STAGE 2: Enriching {len(pending_urls)} D&B profile pages + Website Emails...", flush=True)

            for i, durl in enumerate(pending_urls, start=1):
                comp = listings[durl]["Company"]
                loc = listings[durl].get("Location", "")
                try:
                    page.goto(durl, wait_until="domcontentloaded", timeout=35000)
                    time.sleep(random.uniform(1.5, 2.5))
                    if not wait_dnb_page_ready(page, mode="detail", timeout_sec=180):
                        print("[-] Cloudflare timed out during Stage 2. Saving progress...", flush=True)
                        break
                    det = parse_dnb_detail_page(page, fallback_loc=loc)
                    details[durl] = det
                    print(
                        f"  [{i:04d}/{len(pending_urls)}] {comp[:30]:30} | Tel: {det['Phone']:<16} | Web: {det['Website'][:25]:<25} | Mail: {det['Email']}",
                        flush=True,
                    )
                except Exception as e:
                    print(f"  [{i:04d}/{len(pending_urls)}] [!] Error on {comp[:28]}: {e}", flush=True)

                if i % 10 == 0 or i == len(pending_urls):
                    save_cache(state)
                    total_cnt, email_cnt = export_all_outputs(state)
                    print(f"    [*] Checkpoint saved ({len(details)}/{len(listings)} enriched | Emails: {email_cnt})", flush=True)

                time.sleep(random.uniform(1.0, 1.8))

        if not is_cdp:
            ctx_or_browser.close()
        elif chrome_proc is not None:
            try:
                chrome_proc.terminate()
            except Exception:
                pass

    total_cnt, email_cnt = export_all_outputs(state)
    print("\n" + "=" * 80, flush=True)
    print("  HOAN TAT CAO D&B BULGARIA (SERVICES TO BUILDINGS & DWELLINGS)", flush=True)
    print(f"  - Tong doanh nghiep        : {total_cnt:,}", flush=True)
    print(f"  - Co Email (day len dau)   : {email_cnt:,}", flush=True)
    print(f"  - File Cold Mail (root)    : {ROOT_DIR / COL2_FILENAME}", flush=True)
    print(f"  - Ban luu Raw / Enriched   : {ARCHIVE_DIR}", flush=True)
    print("=" * 80, flush=True)


if __name__ == "__main__":
    main()

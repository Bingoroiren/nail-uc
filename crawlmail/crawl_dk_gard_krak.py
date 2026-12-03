# -*- coding: utf-8 -*-
"""
KRAK.DK DENMARK SCRAPER - GARTNER / HORTICULTURE & LANDSCAPING (DK_GARD_KRAK)
=============================================================================
Target  : https://www.krak.dk/gartner/firmaer (pages 1..400)
Country : Denmark (DK) | Industry: Gardener / Horticulture (GARD) | Source: Krak.dk (KRAK)

Features:
  - Extracts full unmasked Phone (+45 ... with '), Name, Address, PostalCode, City,
    Coordinates, CVR/CustomerNumber, Categories, and official Website from JSON-LD + RSC + DOM.
  - Excludes Danish ad-protection badge links (datacvr.virk.dk/artikel/reklamebeskyttelse).
  - Deep Website Email Crawl (Danish Priority 10: kontakt, kontakt-os, om-os, job, karriere...)
    with Cloudflare data-cfemail XOR, obfuscation decoding, Facebook fallback & B2B scoring.
  - Cross-checks Mail Tracker - mail.csv & permanent blacklist (Rule 12).
  - Incremental atomic checkpoint (crawlmail/cache_dk_gard_krak.json) for 100% resume.
  - Outputs 17-char files: DK_GARD_KRAK_0RAW.csv, DK_GARD_KRAK_1ENR.csv,
    DK_GARD_KRAK_2COL.csv, DK_GARD_KRAK_ONLY_EMAILS_READY.csv.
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
import sys
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup
from curl_cffi import requests

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
ARCHIVE_DIR = ROOT_DIR / "archive" / "dk_denmark"
CSDL_DIR = ROOT_DIR / "csdl_mlt"
CRAWLMAIL_DIR = ROOT_DIR / "crawlmail"

BASE_URL = "https://www.krak.dk/gartner/firmaer"
CACHE_FILE = CRAWLMAIL_DIR / "cache_dk_gard_krak.json"
TRACKER_FILE = ROOT_DIR / "Mail Tracker - mail.csv"

RAW_NAME = "DK_GARD_KRAK_0RAW.csv"
ENR1_NAME = "DK_GARD_KRAK_1ENR.csv"
COL2_NAME = "DK_GARD_KRAK_2COL.csv"
READY_NAME = "DK_GARD_KRAK_ONLY_EMAILS_READY.csv"

COLUMNS_20 = [
    "No.", "Công ty", "Chức danh", "Người liên hệ", "SĐT", "Liên Hệ",
    "Email", "Liên Hệ mail", "Địa chỉ", "Lương", "Ngày đăng", "Hạn tuyển",
    "Check gửi", "Last Subject", "Last Body HTML", "Trạng thái Reply",
    "Lần Follow-up", "Ngày Follow-up gần nhất", "Mailbox đã dùng", "Category",
]

PERMANENT_BLACKLIST_COMPANIES = (
    "scandi standard", "scandi-standard", "scandi standart",
    "biliarta", "daigre", "daigrė",
)

BAD_WEB_DOMAINS = {
    "krak.dk", "eniro.dk", "eniro.com", "datacvr.virk.dk", "virk.dk",
    "degulesider.dk", "proff.dk", "cvrapi.dk", "lasso.dk", "ownr.dk",
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "youtube.com",
    "twitter.com", "x.com", "tiktok.com", "google.com", "cookiebot.com",
}

JUNK_EMAIL_DOMAINS = {
    "krak.dk", "eniro.dk", "virk.dk", "sentry.io", "sentry-next.wixpress.com",
    "wixpress.com", "wix.com", "wixsite.com", "wordpress.com", "wordpress.org", "squarespace.com",
    "weebly.com", "godaddy.com", "example.com", "example.org", "example.net",
    "eksempel.dk", "grouponline.dk", "standoutmedia.dk", "webador.com", "webnode.dk",
    "dynamicweb.com", "one.com", "simply.com", "dandomain.dk", "mono.net",
    "123hjemmeside.dk", "shopify.com",
    "domain.com", "yourdomain.com", "yourcompany.com", "company.com", "email.com",
    "placeholder.com", "sample.com", "demo.com", "schema.org", "trustpilot.com",
    "bootstrapmade.com", "templatemonster.com", "themeforest.net",
} | BAD_WEB_DOMAINS

JUNK_USERNAMES = {
    "youremail", "your-email", "your_email", "yourname", "your-name",
    "yourcompany", "someone", "nobody", "john.doe", "johndoe", "jane.doe",
    "din", "ditnavn", "navn", "firmanavn", "eksempel", "mrsmith", "mrssmith",
    "username", "sample", "demo", "no-reply", "noreply", "donotreply",
    "privacy", "gdpr", "cookies", "abuse", "security", "mailer-daemon", "sentry",
    "test", "kundeservice", "privatperson",
}

GENERIC_WEBMAIL_PLACEHOLDERS = {
    ("info", "mail.dk"), ("kontakt", "mail.dk"), ("mail", "mail.dk"), ("test", "mail.dk"),
    ("info", "email.dk"), ("kontakt", "email.dk"), ("mail", "email.dk"),
}

FREE_WEBMAILS = {
    "gmail.com", "yahoo.com", "yahoo.dk", "hotmail.com", "outlook.com", "outlook.dk",
    "live.dk", "msn.com", "mail.dk", "email.dk", "stofanet.dk", "jubii.dk",
    "post.tele.dk", "mail.tele.dk", "post10.tele.dk", "tdcadsl.dk",
    "youmail.dk", "sol.dk", "ofir.dk", "c.dk", "os.dk", "privat.dk",
}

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

# Priority 10 Danish & English contact/HR keywords (per crawl-mail SKILL.md)
DK_CONTACT_KEYWORDS = (
    "kontakt", "kontakt-os", "kontaktoplysninger", "find-os", "skriv-til-os",
    "contact", "contact-us", "contacts", "get-in-touch",
)
DK_HR_KEYWORDS = (
    "job", "karriere", "ledige-stillinger", "medarbejdere", "ansatte", "team",
    "careers", "career", "jobs", "hr",
)
DK_ABOUT_KEYWORDS = (
    "om-os", "omos", "ydelser", "services", "about", "about-us",
)
DK_FALLBACK_PATHS = (
    "/kontakt", "/kontakt/", "/kontakt-os", "/kontakt-os/", "/kontakt.html",
    "/om-os", "/om-os/", "/job", "/karriere", "/medarbejdere",
    "/contact", "/contact-us", "/about", "/about-us", "/careers",
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "da-DK,da;q=0.9,en-US;q=0.8,en;q=0.7",
}


def is_blacklisted_company(name: str) -> bool:
    if not name:
        return False
    n = unicodedata.normalize("NFKD", str(name)).lower()
    clean = "".join(c for c in n if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST_COMPANIES)


def clean_phone_dk(raw_phone: str) -> str:
    if not raw_phone or str(raw_phone).strip().lower() == "nan":
        return ""
    p = str(raw_phone).strip().lstrip("'")
    digits = re.sub(r"[^\d]", "", p)
    if not digits:
        return ""
    if digits.startswith("0045"):
        digits = digits[2:]
    elif len(digits) == 8:
        digits = "45" + digits
    if digits.startswith("45") and len(digits) == 10:
        d8 = digits[2:]
        return f"'+45 {d8[0:2]} {d8[2:4]} {d8[4:6]} {d8[6:8]}"
    return f"'{p}" if p.startswith("+") else f"'+{digits}"


def normalize_website(url: str) -> tuple[str, str]:
    if not url or str(url).strip().lower() == "nan":
        return "", ""
    u = str(url).strip()
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    try:
        p = urllib.parse.urlparse(u)
        dom = p.netloc.lower().replace("www.", "")
        if not dom or "." not in dom:
            return "", ""
        if "facebook.com" in dom or "fb.com" in dom:
            return "", u.split("?")[0].rstrip("/")
        if any(bd == dom or dom.endswith("." + bd) for bd in BAD_WEB_DOMAINS):
            return "", ""
        return f"{p.scheme}://{p.netloc}{p.path}".rstrip("/"), ""
    except Exception:
        return "", ""


def clean_email(email_str: str) -> str:
    if not email_str or not isinstance(email_str, str):
        return ""
    em = urllib.parse.unquote(html_lib.unescape(str(email_str).strip()))
    for bad in ("\u00a0", "\xa0", "&nbsp;", "%20", "\u200b", "\u200e", "\u200f", "\ufeff", "\u202f", "\u3000"):
        em = em.replace(bad, "")
    em = re.sub(r"^(?:mailto:|https?://)\s*", "", em, flags=re.I)
    em = em.split("?")[0]
    em = re.sub(r"\s+", "", em).strip(" .,;:\"'<>[](){}\\/").lower()
    em = re.sub(r"^(?:\\?u00[0-9a-f]{2})+", "", em)
    if re.match(r"^20[a-z][a-z0-9._%+-]*@", em):
        em = em[2:]
    if "@" not in em or "." not in em.split("@")[-1]:
        return ""
    u, d = em.split("@", 1)
    if (u, d) in GENERIC_WEBMAIL_PLACEHOLDERS:
        return ""
    if u in JUNK_USERNAMES or any(k in u for k in ("youremail", "your-email", "yourname", "placeholder")):
        return ""
    if d in JUNK_EMAIL_DOMAINS or any(d.endswith("." + jd) for jd in JUNK_EMAIL_DOMAINS):
        return ""
    if any(em.endswith(ext) for ext in INVALID_EXTS):
        return ""
    if not EMAIL_REGEX.match(em):
        return ""
    return em


def score_email_b2b_dk(email: str, website_domain: str = "") -> int:
    e = clean_email(email)
    if not e:
        return -1
    u, d = e.split("@", 1)
    score = 10
    clean_d = website_domain.lower().replace("www.", "").split("/")[0] if website_domain else ""
    is_free = d in FREE_WEBMAILS
    if clean_d and (clean_d in d or d in clean_d):
        score += 60
    elif not is_free and d.endswith(".dk"):
        score += 15

    if is_free:
        score += 5
    elif u in {"hr", "job", "jobs", "karriere", "career", "careers", "ansogning", "personale", "recruitment"}:
        score += 50
    elif u in {"direktor", "ceo", "director", "chef", "leder", "manager", "ejer", "owner", "salg", "sales"}:
        score += 45
    elif u in {"info", "kontakt", "contact", "kontor", "office", "mail", "post", "hej", "gartner"}:
        score += 40
    elif "." in u and score >= 70:
        score += 25
    elif u in {"support", "admin", "help", "webmaster", "faktura"}:
        score += 5
    return score


def select_best_email(emails: set[str] | list[str], domain: str = "") -> str:
    valid = [clean_email(e) for e in emails if e]
    valid = [e for e in set(valid) if e and score_email_b2b_dk(e, domain) > 0]
    if not valid:
        return ""
    return max(valid, key=lambda e: score_email_b2b_dk(e, domain))


def decode_cf(hex_str: str) -> str:
    try:
        r = int(hex_str[:2], 16)
        return clean_email("".join(chr(int(hex_str[i:i + 2], 16) ^ r) for i in range(2, len(hex_str), 2)))
    except Exception:
        return ""


def extract_emails_from_html(html_text: str, soup: BeautifulSoup | None = None) -> set[str]:
    found: set[str] = set()
    if not html_text:
        return found
    if soup is None:
        soup = BeautifulSoup(html_text, "html.parser")
    for a in soup.find_all("a", href=re.compile(r"^mailto:", re.I)):
        ce = clean_email(a.get("href", ""))
        if ce:
            found.add(ce)
    for tag in soup.select("[data-cfemail]"):
        ce = decode_cf(tag.get("data-cfemail", ""))
        if ce:
            found.add(ce)
    for a in soup.select('a[href*="/cdn-cgi/l/email-protection#"]'):
        ce = decode_cf(a.get("href", "").split("#")[-1])
        if ce:
            found.add(ce)
    visible = soup.get_text(" ", strip=True)
    for pat in OBFUSCATED_PATTERNS:
        for m in pat.findall(visible):
            ce = clean_email(f"{m[0]}@{m[1]}.{m[2]}")
            if ce:
                found.add(ce)
    unesc = html_lib.unescape(html_text)
    for txt in (visible, unesc):
        for m in EMAIL_REGEX.findall(txt):
            ce = clean_email(m)
            if ce:
                found.add(ce)
    return found


def parse_krak_page(html_text: str, page_num: int) -> tuple[list[dict], int]:
    """Parse JSON-LD + RSC metadata + card website links from one krak.dk listing page."""
    soup = BeautifulSoup(html_text, "html.parser")

    # 1. Detect max page from pagination links
    max_p = page_num
    for a in soup.find_all("a", href=True):
        m = re.match(r"^/gartner/firmaer/(\d+)$", a.get("href", "").strip())
        if m:
            max_p = max(max_p, int(m.group(1)))

    # 2. Extract JSON-LD LocalBusiness items (has FULL unmasked phone + address + geo)
    jsonld_items = []
    for sc in soup.find_all("script", type="application/ld+json"):
        try:
            d = json.loads(sc.string or "{}")
            for it in d.get("@graph", []):
                if it.get("@type") == "ItemList":
                    jsonld_items = [x.get("item", {}) for x in it.get("itemListElement", []) if isinstance(x, dict)]
                    break
        except Exception:
            pass
        if jsonld_items:
            break

    # 3. Extract RSC metadata (customerNumber/CVR, categories, municipality)
    rsc_meta: dict[str, dict] = {}
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', html_text, re.S)
    joined = "".join(chunks).replace('\\"', '"').replace("\\\\", "\\")
    for m in re.finditer(r'\{"eniroId":"(\d+)","name":".*?"categories":(\[[^\]]*\]).*?"municipality":"([^"]*)"', joined):
        eid = m.group(1)
        snippet = m.group(0)
        cvr_m = re.search(r'"customerNumber":"(\d+)"', snippet)
        cvr = cvr_m.group(1) if cvr_m else ""
        try:
            cats = [c.get("name", "") for c in json.loads(m.group(2)) if c.get("name")]
        except Exception:
            cats = []
        muni = "" if m.group(3) == "$undefined" else m.group(3)
        rsc_meta[eid] = {"cvr": cvr, "categories": ", ".join(cats), "municipality": muni}

    # 4. Match card websites & fallback DOM extraction
    rows = []
    for item in jsonld_items:
        url = item.get("url", "").strip()
        name = item.get("name", "").strip()
        if not name or is_blacklisted_company(name):
            continue
        m_id = re.search(r"/(\d+)/firma", url)
        eid = m_id.group(1) if m_id else url

        phone = clean_phone_dk(item.get("telephone", ""))
        addr_obj = item.get("address") or {}
        street = addr_obj.get("streetAddress", "")
        postal = addr_obj.get("postalCode", "")
        city = addr_obj.get("addressLocality", "")
        full_addr = ", ".join(x for x in (street, f"{postal} {city}".strip(), "Denmark") if x)

        # Find official website / Facebook link on card DOM
        website = ""
        fb_url = ""
        if eid and eid.isdigit():
            a_el = soup.find("a", href=re.compile(rf"/{eid}/firma"))
            if a_el:
                card = a_el
                best_card = None
                for _ in range(8):
                    if not card.parent:
                        break
                    parent = card.parent
                    firms = set(re.findall(r"/(\d+)/firma", " ".join(x.get("href", "") for x in parent.find_all("a", href=True))))
                    if len(firms) > 1:
                        break
                    best_card = parent
                    card = parent
                if best_card:
                    for la in best_card.find_all("a", href=True):
                        lh = la.get("href", "").strip()
                        lt = la.get_text(" ", strip=True).lower()
                        norm_w, norm_fb = normalize_website(lh)
                        if norm_fb and not fb_url:
                            fb_url = norm_fb
                        if norm_w:
                            if "hjemmeside" in lt:
                                website = norm_w
                                break
                            if not website:
                                website = norm_w

        meta = rsc_meta.get(eid, {})
        rows.append({
            "Eniro_ID": eid,
            "Company": name,
            "CVR": meta.get("cvr", ""),
            "Phone": phone,
            "Website": website,
            "Facebook_URL": fb_url,
            "Email": "",
            "Email_Source": "",
            "Address": full_addr,
            "Street": street,
            "Postal_Code": postal,
            "City": city,
            "Municipality": meta.get("municipality", ""),
            "Category": meta.get("categories", "") or "Gartner",
            "Krak_URL": url,
            "Page": page_num,
        })

    return rows, max_p


def fetch_krak_page(page_num: int) -> tuple[int, list[dict], int, int]:
    url = BASE_URL if page_num == 1 else f"{BASE_URL}/{page_num}"
    session = requests.Session(impersonate="chrome124")
    backoff = (4, 10, 20)
    for attempt in range(4):
        try:
            r = session.get(url, headers=HEADERS, timeout=22)
            if r.status_code == 200 and len(r.text) > 5000:
                rows, max_p = parse_krak_page(r.text, page_num)
                return page_num, rows, max_p, 200
            if r.status_code in (403, 429, 500, 502, 503, 504) and attempt < len(backoff):
                time.sleep(backoff[attempt])
                continue
            return page_num, [], page_num, r.status_code
        except Exception:
            if attempt < len(backoff):
                time.sleep(backoff[attempt])
            else:
                return page_num, [], page_num, 0
    return page_num, [], page_num, 0


def crawl_website_for_email(website_url: str, existing_fb: str = "") -> tuple[str, str, str]:
    session = requests.Session(impersonate="chrome124")
    found_emails: set[str] = set()
    email_src = ""
    fb_url = existing_fb

    if website_url:
        parsed = urllib.parse.urlparse(website_url)
        base_url = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
        domain = parsed.netloc.lower().replace("www.", "")

        def scan(u: str, timeout_s: float = 8.0):
            nonlocal fb_url
            try:
                r = session.get(u, headers=HEADERS, timeout=timeout_s, verify=False, allow_redirects=True)
                if r.status_code != 200 or not r.text:
                    return None, set()
                soup = BeautifulSoup(r.text, "html.parser")
                if not fb_url:
                    for a in soup.find_all("a", href=True):
                        h = a["href"].strip()
                        if ("facebook.com/" in h.lower() or "fb.com/" in h.lower()) and "sharer" not in h.lower():
                            fb_url = h
                            break
                return soup, extract_emails_from_html(r.text, soup)
            except Exception:
                return None, set()

        home_soup, home_ems = scan(website_url, timeout_s=9.0)
        if home_ems:
            found_emails.update(home_ems)
            email_src = website_url
            best = select_best_email(found_emails, domain)
            if best and score_email_b2b_dk(best, domain) >= 90:
                return best, email_src, fb_url

        candidates: dict[str, tuple[int, str]] = {}
        seen = {website_url.rstrip("/"), base_url}

        if home_soup:
            for a in home_soup.find_all("a", href=True):
                href = a.get("href", "").strip()
                if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                    continue
                full = urllib.parse.urljoin(website_url, href)
                clean_u = full.split("#")[0].rstrip("/")
                p = urllib.parse.urlparse(clean_u)
                if p.netloc.lower().replace("www.", "") != domain or clean_u in seen:
                    continue
                if any(clean_u.lower().endswith(ext) for ext in INVALID_EXTS):
                    continue
                label = (a.get_text(" ", strip=True) + " " + urllib.parse.unquote(href)).lower()
                prio = 0
                if any(k in label for k in DK_CONTACT_KEYWORDS):
                    prio = 10
                elif any(k in label for k in DK_HR_KEYWORDS):
                    prio = 8
                elif any(k in label for k in DK_ABOUT_KEYWORDS):
                    prio = 5
                if prio > 0 and (clean_u not in candidates or prio > candidates[clean_u][0]):
                    candidates[clean_u] = (prio, clean_u)

        for fp in DK_FALLBACK_PATHS:
            gu = f"{base_url}{fp}".rstrip("/")
            if gu not in seen and gu not in candidates:
                candidates[gu] = (2, gu)

        ordered = sorted(candidates.values(), key=lambda x: -x[0])
        for _, sub_url in ordered[:8]:
            _, sub_ems = scan(sub_url, timeout_s=6.5)
            if sub_ems:
                found_emails.update(sub_ems)
                if not email_src:
                    email_src = sub_url
                best = select_best_email(found_emails, domain)
                if best and score_email_b2b_dk(best, domain) >= 90:
                    return best, sub_url, fb_url
    else:
        domain = ""

    if not found_emails and fb_url:
        try:
            fb_target = fb_url.rstrip("/") + "/about" if "/about" not in fb_url.lower() else fb_url
            r_fb = session.get(fb_target, headers=HEADERS, timeout=8.0, verify=False, allow_redirects=True)
            if r_fb.status_code == 200:
                fb_ems = extract_emails_from_html(r_fb.text)
                if fb_ems:
                    found_emails.update(fb_ems)
                    email_src = fb_target
        except Exception:
            pass

    best = select_best_email(found_emails, domain)
    return best, (email_src if best else ""), fb_url


def load_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("completed_pages", [])
                data.setdefault("max_page", 1)
                data.setdefault("records", {})
                data.setdefault("web_emails", {})
                return data
        except Exception:
            pass
    return {"completed_pages": [], "max_page": 1, "records": {}, "web_emails": {}}


def save_cache(state: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CACHE_FILE)


def load_tracker_blocks() -> tuple[set[str], set[str]]:
    ems, doms = set(), set()
    if not TRACKER_FILE.exists():
        return ems, doms
    with open(TRACKER_FILE, "r", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            txt = " ".join([r.get("Người gửi", ""), r.get("Subject", ""), r.get("Nội dung", ""), r.get("Note", "")]).lower()
            for em in EMAIL_REGEX.findall(txt):
                em = em.lower()
                if any(own in em for own in ("glcquocte", "workforce.asia", "mobilityworks.asia", "vietnammanpower.asia")):
                    continue
                ems.add(em)
                d = em.split("@", 1)[1]
                if d not in FREE_WEBMAILS:
                    doms.add(d)
    return ems, doms


def export_all_outputs(state: dict, final: bool = False, export_ready: bool = False) -> tuple[int, int]:
    records = list(state.get("records", {}).values())
    blocked_emails, blocked_domains = load_tracker_blocks()

    clean_records = []
    for rec in records:
        if is_blacklisted_company(rec.get("Company", "")):
            continue
        r = dict(rec)
        r["Phone"] = clean_phone_dk(r.get("Phone", ""))
        em = clean_email(r.get("Email", ""))
        if em and "@" in em:
            dom = em.split("@", 1)[1]
            if em in blocked_emails or (dom not in FREE_WEBMAILS and dom in blocked_domains):
                em = ""
        r["Email"] = em
        if not em:
            r["Email_Source"] = ""
        clean_records.append(r)

    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    CSDL_DIR.mkdir(parents=True, exist_ok=True)

    df_raw = pd.DataFrame(clean_records)
    df_raw.to_csv(ARCHIVE_DIR / RAW_NAME, index=False, encoding="utf-8-sig")
    df_raw.to_csv(CSDL_DIR / RAW_NAME, index=False, encoding="utf-8-sig")

    if not final:
        return len(clean_records), 0

    df_raw.to_csv(ARCHIVE_DIR / ENR1_NAME, index=False, encoding="utf-8-sig")
    df_raw.to_csv(CSDL_DIR / ENR1_NAME, index=False, encoding="utf-8-sig")

    with_em, without_em = [], []
    for r in clean_records:
        em = r.get("Email", "")
        web = r.get("Website", "") or r.get("Krak_URL", "")
        cat = r.get("Category", "Gartner")
        if r.get("CVR"):
            cat = f"{cat} | CVR: {r['CVR']}"
        row = {
            "No.": "",
            "Công ty": r.get("Company", ""),
            "Chức danh": "Direktør / Ejer",
            "Người liên hệ": "",
            "SĐT": r.get("Phone", ""),
            "Liên Hệ": web,
            "Email": em,
            "Liên Hệ mail": r.get("Email_Source", "") if em else "",
            "Địa chỉ": r.get("Address", "") or "Denmark",
            "Lương": "",
            "Ngày đăng": "",
            "Hạn tuyển": "",
            "Check gửi": "Chưa gửi" if em else "",
            "Last Subject": "",
            "Last Body HTML": "",
            "Trạng thái Reply": "",
            "Lần Follow-up": "0",
            "Ngày Follow-up gần nhất": "",
            "Mailbox đã dùng": "",
            "Category": cat,
        }
        if em:
            with_em.append(row)
        else:
            without_em.append(row)

    sorted_rows = with_em + without_em
    for i, row in enumerate(sorted_rows, start=1):
        row["No."] = i
    df_2col = pd.DataFrame(sorted_rows, columns=COLUMNS_20)

    seen_em = set()
    ready_rows = []
    for row in with_em:
        em_l = row["Email"].lower()
        if em_l not in seen_em:
            seen_em.add(em_l)
            rc = dict(row)
            rc["No."] = len(ready_rows) + 1
            ready_rows.append(rc)
    df_ready = pd.DataFrame(ready_rows, columns=COLUMNS_20)

    df_2col.to_csv(ROOT_DIR / COL2_NAME, index=False, encoding="utf-8-sig")
    for folder in (ARCHIVE_DIR, CSDL_DIR):
        df_2col.to_csv(folder / COL2_NAME, index=False, encoding="utf-8-sig")

    if export_ready:
        df_ready.to_csv(ROOT_DIR / READY_NAME, index=False, encoding="utf-8-sig")
        for folder in (ARCHIVE_DIR, CSDL_DIR):
            df_ready.to_csv(folder / READY_NAME, index=False, encoding="utf-8-sig")

    return len(df_2col), len(df_ready)


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape https://www.krak.dk/gartner/firmaer & crawl websites for emails")
    parser.add_argument("--max-page", type=int, default=0, help="Optional max page cap (0 = auto-detect, up to 400)")
    parser.add_argument("--reset-cache", action="store_true", help="Reset checkpoint before running")
    parser.add_argument("--export-ready", action="store_true", help="Explicitly export extra _ONLY_EMAILS_READY.csv file")
    args = parser.parse_args()

    state = {"completed_pages": [], "max_page": 1, "records": {}, "web_emails": {}} if args.reset_cache else load_cache()
    completed_pages = set(state["completed_pages"])
    records = state["records"]
    web_emails = state["web_emails"]

    print("=" * 80, flush=True)
    print("  KRAK.DK DENMARK SCRAPER - GARTNER / HORTICULTURE (DK_GARD_KRAK)", flush=True)
    print(f"  Target URL : {BASE_URL}", flush=True)
    print(f"  Checkpoint : {len(records):,} unique companies, {len(completed_pages)} pages", flush=True)
    print("=" * 80, flush=True)

    # Phase 1: Page 1 to detect max_page
    if 1 not in completed_pages or int(state.get("max_page") or 1) <= 1:
        pno, rows1, det_max, st = fetch_krak_page(1)
        if not rows1:
            print(f"[-] Failed loading page 1 (HTTP {st}).", flush=True)
            return
        state["max_page"] = det_max
        new_c = 0
        for r in rows1:
            k = r["Eniro_ID"]
            if k not in records:
                records[k] = r
                new_c += 1
        completed_pages.add(1)
        state["completed_pages"] = sorted(completed_pages)
        save_cache(state)
        print(f"  [Page 001/{det_max:03d}] +{len(rows1)} items (new: {new_c}) | Total unique: {len(records):,}", flush=True)

    max_page = int(state.get("max_page") or 1)
    if args.max_page > 0:
        max_page = min(max_page, args.max_page)

    pending_pages = [p for p in range(1, max_page + 1) if p not in completed_pages]
    print(f"\n[*] Phase 1: Scraping {len(pending_pages)} remaining pages (out of {max_page})...", flush=True)

    if pending_pages:
        done_p = 0
        # Polite concurrency = 3 to stay fast (~2-3 min) while avoiding 403/429
        with ThreadPoolExecutor(max_workers=3) as ex:
            fut_map = {ex.submit(fetch_krak_page, p): p for p in pending_pages}
            for fut in as_completed(fut_map):
                pno, rows, _, st = fut.result()
                done_p += 1
                if rows:
                    new_c = 0
                    for r in rows:
                        k = r["Eniro_ID"]
                        if k not in records:
                            records[k] = r
                            new_c += 1
                    completed_pages.add(pno)
                    state["completed_pages"] = sorted(completed_pages)
                else:
                    print(f"  [!] Page {pno:03d} returned 0 rows (HTTP {st})", flush=True)

                if done_p % 15 == 0 or done_p == len(pending_pages):
                    save_cache(state)
                    print(f"  [Progress {done_p:03d}/{len(pending_pages):03d}] Page {pno:03d} | Total unique companies: {len(records):,}", flush=True)
                if done_p % 50 == 0:
                    export_all_outputs(state, final=False)

    save_cache(state)
    export_all_outputs(state, final=False)

    # Phase 2: Crawl discovered Websites for Danish B2B Emails
    to_crawl = []
    for eid, rec in records.items():
        web = rec.get("Website", "")
        fb = rec.get("Facebook_URL", "")
        ckey = web or fb
        if not ckey:
            continue
        if ckey in web_emails:
            rec["Email"] = web_emails[ckey].get("email", "")
            rec["Email_Source"] = web_emails[ckey].get("source", "")
        else:
            to_crawl.append((eid, ckey, web, fb))

    print(f"\n[*] Phase 2: Crawling {len(to_crawl)} official company websites/Facebook pages for B2B emails...", flush=True)
    if to_crawl:
        done_w = 0
        with ThreadPoolExecutor(max_workers=10) as ex:
            fut_map = {
                ex.submit(crawl_website_for_email, web, fb): (eid, ckey)
                for eid, ckey, web, fb in to_crawl
            }
            for fut in as_completed(fut_map):
                eid, ckey = fut_map[fut]
                done_w += 1
                try:
                    em, src_u, fb_u = fut.result()
                except Exception:
                    em, src_u, fb_u = "", "", ""
                web_emails[ckey] = {"email": em, "source": src_u, "fb": fb_u}
                if em:
                    records[eid]["Email"] = em
                    records[eid]["Email_Source"] = src_u
                    print(f"  [{done_w}/{len(to_crawl)}] + {em:<32} | {records[eid]['Company']}", flush=True)
                if done_w % 25 == 0 or done_w == len(to_crawl):
                    save_cache(state)

    save_cache(state)
    total_cnt, ready_cnt = export_all_outputs(state, final=True, export_ready=args.export_ready)
    with_phone = sum(1 for r in records.values() if r.get("Phone"))
    with_web = sum(1 for r in records.values() if r.get("Website"))

    print("\n" + "=" * 80, flush=True)
    print("  HOAN TAT CAO KRAK.DK GARTNER DENMARK (DK_GARD_KRAK)", flush=True)
    print(f"  - Tong doanh nghiep duy nhat  : {total_cnt:,}", flush=True)
    print(f"  - Co So Dien Thoai ('+45...)  : {with_phone:,}", flush=True)
    print(f"  - Co Website chinh thuc       : {with_web:,}", flush=True)
    print(f"  - Email duy nhat san sang     : {ready_cnt:,}", flush=True)
    print(f"  - File 2COL (root)            : {ROOT_DIR / COL2_NAME}", flush=True)
    if args.export_ready:
        print(f"  - File ONLY EMAILS READY      : {ROOT_DIR / READY_NAME}", flush=True)
    print("=" * 80, flush=True)


if __name__ == "__main__":
    main()

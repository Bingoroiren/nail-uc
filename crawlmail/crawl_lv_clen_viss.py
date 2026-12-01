# -*- coding: utf-8 -*-
"""
Latvia Cleaning Services Scraper & Multi-Stage Enrichment (viss.lv)
==================================================================
Sources:
  1. https://viss.lv/en/search?keywords=cleaning (paginated /en?keywords=cleaning&page=N)
  2. https://viss.lv/en/directory/cleaning_services/latvia/?page=N

Outputs:
  - archive/lv_latvia/LV_CLEN_VISS_0RAW.csv (raw merged & deduplicated)
  - archive/lv_latvia/LV_CLEN_VISS_1ENR.csv (enriched via official websites + Facebook fallback)
  - archive/lv_latvia/LV_CLEN_VISS_2COL.csv (20-col Cold Mail ready, Mail Tracker verified)
  - LV_CLEN_VISS_2COL.csv (root copy for immediate use)
"""

import csv
import html as html_lib
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from bs4 import BeautifulSoup
from curl_cffi import requests

if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
        sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass

ROOT_DIR = Path(__file__).resolve().parent.parent
ARCHIVE_DIR = ROOT_DIR / "archive" / "lv_latvia"
ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)

OUTPUT_0RAW = ARCHIVE_DIR / "LV_CLEN_VISS_0RAW.csv"
OUTPUT_1ENR = ARCHIVE_DIR / "LV_CLEN_VISS_1ENR.csv"
OUTPUT_2COL_ARCHIVE = ARCHIVE_DIR / "LV_CLEN_VISS_2COL.csv"
OUTPUT_2COL_ROOT = ROOT_DIR / "LV_CLEN_VISS_2COL.csv"

CACHE_FILE = ROOT_DIR / "crawlmail" / "cache_lv_clen_viss.json"
TRACKER_FILE = ROOT_DIR / "Mail Tracker - mail.csv"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,lv;q=0.8",
}

COLUMNS_20 = [
    "No.", "Công ty", "Chức danh", "Người liên hệ", "SĐT", "Liên Hệ",
    "Email", "Liên Hệ mail", "Địa chỉ", "Lương", "Ngày đăng", "Hạn tuyển",
    "Check gửi", "Last Subject", "Last Body HTML", "Trạng thái Reply",
    "Lần Follow-up", "Ngày Follow-up gần nhất", "Mailbox đã dùng", "Category"
]

PERMANENT_BLACKLIST_COMPANIES = [
    "scandi standard", "scandi-standard", "scandi standart",
    "biliarta",
    "daigre",
]

EMAIL_REGEX = re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,255}\.[A-Za-z]{2,10}\b")
INVALID_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".pdf",
    ".css", ".js", ".ico", ".woff", ".woff2", ".mp4", ".mp3", ".avif"
)

OBFUSCATED_PATTERNS = [
    re.compile(r"([A-Za-z0-9._%+-]{1,64})\s*\[at\]\s*([A-Za-z0-9.-]{1,255})\s*\[dot\]\s*([A-Za-z]{2,10})", re.I),
    re.compile(r"([A-Za-z0-9._%+-]{1,64})\s*\(at\)\s*([A-Za-z0-9.-]{1,255})\s*\(dot\)\s*([A-Za-z]{2,10})", re.I),
    re.compile(r"([A-Za-z0-9._%+-]{1,64})\s+AT\s+([A-Za-z0-9.-]{1,255})\s+DOT\s+([A-Za-z]{2,10})"),
]

# Latvia + English localized contact keywords & subpaths (Priority 10 / 5 / 2)
LATVIAN_CONTACT_KEYWORDS = [
    "kontakti", "kontakt", "rakstiet-mums", "rakstiet", "sazinaties",
    "par-mums", "parmums", "par_mums", "atrast-mus",
    "contact", "contact-us", "contactus", "get-in-touch", "reach-us", "about", "about-us",
]
LATVIAN_SECONDARY_KEYWORDS = [
    "vakances", "karjera", "darbs", "komanda", "pakalpojumi",
    "careers", "career", "jobs", "team", "services", "rekviziti", "impressum",
]
LATVIAN_SUBPATHS = [
    "/kontakti", "/kontakti/", "/kontakti.html", "/kontakti.php",
    "/par-mums", "/par-mums/", "/par-mums.html", "/parmums",
    "/contact", "/contact/", "/contact-us", "/contact.html",
    "/about", "/about-us", "/vakances", "/karjera",
]

JUNK_DOMAINS = {
    "1188.lv", "viss.lv", "viss.lt", "crediweb.lv", "crefocert.lv", "lursoft.lv",
    "firmas.lv", "facebook.com", "fb.com", "instagram.com", "linkedin.com",
    "twitter.com", "x.com", "youtube.com", "tiktok.com", "tet.lv",
    "maptiler.com", "openstreetmap.org", "leafletjs.com", "waze.com",
    "google.com", "trustpilot.com", "schema.org",
    "sentry.io", "sentry-next.wixpress.com", "sentry.wixpress.com", "wixpress.com",
    "wix.com", "wixsite.com", "wordpress.com", "squarespace.com", "weebly.com",
    "godaddy.com", "example.com", "example.org", "example.net", "domain.com",
    "yourdomain.com", "yourcompany.com", "your-domain.com", "your-site.com",
    "mydomain.com", "mycompany.com", "company.com", "website.com", "site.com",
    "placeholder.com", "sample.com", "demo.com", "templatemonster.com",
    "themeforest.net", "envato.com", "colorlib.com", "bootstrapmade.com",
    "htmlstream.com", "nicepage.com", "mobirise.com",
}

SOCIAL_DOMAINS = ("facebook.com", "fb.com", "instagram.com", "linkedin.com", "youtube.com", "tiktok.com")

SYSTEM_USERNAMES = {
    "noreply", "no-reply", "donotreply", "privacy", "terms", "cookies", "gdpr",
    "abuse", "security", "webmaster", "sentry", "mailer-daemon", "test", "example",
    "hostmaster", "postmaster", "root",
}

TEMPLATE_USERNAMES = {
    "youremail", "your-email", "your_email", "your.email",
    "yourname", "your-name", "your_name", "your.name",
    "yourcompany", "myemail", "myname", "username", "user", "name",
    "sample", "demo", "testing", "placeholder", "someone", "nobody",
    "john.doe", "johndoe", "jane.doe", "janedoe", "first.last", "firstname.lastname",
}

TEMPLATE_USERNAME_PATTERNS = [
    re.compile(r"^(your|my)[-_.]?(email|mail|name|domain|company)", re.I),
    re.compile(r"^(sample|demo|test|testing|placeholder|fake|template)", re.I),
    re.compile(r"^(john\.doe|jane\.doe|johndoe|janedoe)$", re.I),
]

FREE_WEBMAILS = {
    "inbox.lv", "gmail.com", "apollo.lv", "tvnet.lv", "mail.ru",
    "yahoo.com", "hotmail.com", "outlook.com", "yandex.ru", "one.lv", "inbox.lt",
}


def is_blacklisted_company(name: str) -> bool:
    if not name:
        return False
    n = unicodedata.normalize("NFKD", str(name)).lower()
    n_clean = "".join(c for c in n if not unicodedata.combining(c))
    return any(b in n_clean for b in PERMANENT_BLACKLIST_COMPANIES)


def clean_phone(phone_str: str) -> str:
    if not phone_str or str(phone_str).strip().lower() == "nan":
        return ""
    p = str(phone_str).strip()
    p = re.sub(r"^(?:Tel|T\.|Tālr\.|Tālrunis)[:\s]*", "", p, flags=re.I).strip()
    p = re.sub(r"[\(\)\-\s]", "", p)
    if p.startswith("+371"):
        num = p[4:]
    elif p.startswith("00371"):
        num = p[5:]
    elif p.startswith("371") and len(p) == 11:
        num = p[3:]
    else:
        num = p

    if len(num) == 8 and num.isdigit():
        formatted = f"+371 {num}"
    elif p.startswith("+"):
        formatted = p
    elif num:
        formatted = p
    else:
        formatted = ""

    if formatted and not formatted.startswith("'"):
        formatted = f"'{formatted}"
    return formatted


def clean_email(email: str) -> str:
    if not email or not isinstance(email, str):
        return ""
    em = urllib.parse.unquote(html_lib.unescape(str(email).strip()))
    for bad in ["\u00a0", "\xa0", "&nbsp;", "%20", "\u200b", "\u200e", "\u200f", "\ufeff", "\u202f", "\u3000"]:
        em = em.replace(bad, "")
    em = re.sub(r"^mailto:\s*", "", em, flags=re.I)
    em = em.split("?")[0]
    em = re.sub(r"\s+", "", em)
    em = em.strip(" .,;:\"'<>[](){}\\/")
    if re.match(r"^20[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", em) and not em.startswith("202"):
        if re.match(r"^20[a-zA-Z]", em):
            em = em[2:]
    em = em.lower()
    if not EMAIL_REGEX.match(em):
        return ""
    return em


def score_email_b2b(email: str, website_domain: str = "") -> int:
    e = clean_email(email)
    if not e or "@" not in e:
        return -1
    u, d = e.split("@", 1)

    if d in JUNK_DOMAINS or any(d.endswith("." + jd) for jd in JUNK_DOMAINS):
        return -1
    if u in SYSTEM_USERNAMES or u in TEMPLATE_USERNAMES:
        return -1
    if any(p.search(u) for p in TEMPLATE_USERNAME_PATTERNS):
        return -1
    if any(k in u for k in ["youremail", "your-email", "yourname", "your-name"]):
        return -1
    if u in ("email", "mail") and d in ("email.com", "mail.com", "domain.com", "company.com"):
        return -1
    if e in ("viss@viss.lv", "info@viss.lv", "info@1188.lv"):
        return -1
    if any(e.endswith(ext) for ext in INVALID_EXTENSIONS):
        return -1

    score = 10
    clean_domain = website_domain.lower().replace("www.", "").split("/")[0] if website_domain else ""
    if clean_domain and (clean_domain in d or d in clean_domain):
        score += 50

    # Priority 1: HR / Recruitment / Jobs
    if u in {
        "cv", "vakances", "darbs", "hr", "recruitment", "jobs", "karjera",
        "personals", "staff", "talent", "career", "careers", "people",
        "praca", "kariera", "personalne",
    }:
        score += 50
    # Priority 2: Management / Executives / Sales
    elif u in {
        "vadiba", "direktors", "ceo", "manager", "director", "valde",
        "owner", "president", "management", "sales", "obchod",
    }:
        score += 45
    # Priority 3: Official Contact Desk
    elif u in {
        "info", "kontakti", "kontakt", "contact", "birojs", "office",
        "pasts", "reception", "mail", "hello", "pasutijumi", "orders",
    }:
        score += 40
    elif "." in u and score >= 60:
        score += 25
    elif d in FREE_WEBMAILS:
        score += 10
    elif u in {"support", "admin", "help", "servis", "faktury", "rekini"}:
        score += 5

    return score


def select_best_email(found_emails, website_domain: str = "") -> str:
    valid = []
    for raw in found_emails:
        ce = clean_email(raw)
        if ce and score_email_b2b(ce, website_domain) > 0:
            valid.append(ce)
    if not valid:
        return ""
    return max(set(valid), key=lambda e: score_email_b2b(e, website_domain))


def decode_cloudflare_email(cf_hex: str) -> str:
    try:
        r = int(cf_hex[:2], 16)
        return "".join(chr(int(cf_hex[i:i + 2], 16) ^ r) for i in range(2, len(cf_hex), 2))
    except Exception:
        return ""


def extract_emails_from_html(html_text: str, soup: BeautifulSoup) -> set:
    found = set()
    # 1. mailto links
    for a in soup.find_all("a", href=re.compile(r"^mailto:", re.I)):
        ce = clean_email(a.get("href", ""))
        if ce:
            found.add(ce)
    # 2. Cloudflare obfuscated emails
    for tag in soup.select("[data-cfemail]"):
        dec = decode_cloudflare_email(tag.get("data-cfemail", ""))
        ce = clean_email(dec)
        if ce:
            found.add(ce)
    for a in soup.select('a[href*="/cdn-cgi/l/email-protection#"]'):
        cf_hex = a.get("href", "").split("#")[-1]
        dec = decode_cloudflare_email(cf_hex)
        ce = clean_email(dec)
        if ce:
            found.add(ce)
    # 3. Obfuscated patterns
    visible = soup.get_text(" ", strip=True)
    for pat in OBFUSCATED_PATTERNS:
        for m in pat.findall(visible):
            ce = clean_email(f"{m[0]}@{m[1]}.{m[2]}")
            if ce:
                found.add(ce)
    # 4. Regex on visible text & raw HTML (after unescaping entities)
    unescaped = html_lib.unescape(html_text)
    for txt in (visible, unescaped):
        for m in EMAIL_REGEX.findall(txt):
            ce = clean_email(m)
            if ce:
                found.add(ce)
    return found


def normalize_website_url(raw_url: str) -> str:
    if not raw_url:
        return ""
    u = raw_url.strip()
    if not u.startswith(("http://", "https://")):
        u = "https://" + u.lstrip("/")
    p = urllib.parse.urlparse(u)
    if not p.netloc or "." not in p.netloc:
        return ""
    dom = p.netloc.lower()
    if any(jd == dom or dom.endswith("." + jd) for jd in JUNK_DOMAINS):
        return ""
    return f"{p.scheme}://{p.netloc}{p.path}".rstrip("/")


# -----------------------------------------------------------------------------
# PHASE 1: Scrape Both Lists from viss.lv
# -----------------------------------------------------------------------------
def parse_viss_listing_page(html_text: str, list_label: str) -> list:
    soup = BeautifulSoup(html_text, "html.parser")
    blist = soup.find("ul", id="business_list")
    if not blist:
        return []

    rows = []
    for li in blist.find_all("li", recursive=False):
        title_a = li.find("a", href=lambda h: h and "?p=" in h)
        if not title_a:
            continue

        href = title_a.get("href", "").strip()
        m_id = re.search(r"[?&]p=(\d+)", href)
        place_id = m_id.group(1) if m_id else ""

        raw_title = title_a.get("title", "").strip()
        if not raw_title:
            div_t = title_a.find("div")
            raw_title = div_t.get_text(" ", strip=True) if div_t else title_a.get_text(" ", strip=True)
        comp_name = re.sub(r"\s+", " ", raw_title).strip()
        if not comp_name or is_blacklisted_company(comp_name):
            continue

        addr_tag = li.find("address")
        address = re.sub(r"\s+", " ", addr_tag.get_text(" ", strip=True)).strip() if addr_tag else ""

        phones = []
        for tel_a in li.find_all("a", href=re.compile(r"^tel:", re.I)):
            cp = clean_phone(tel_a.get("href", "").replace("tel:", "").strip() or tel_a.get_text(strip=True))
            if cp and cp not in phones:
                phones.append(cp)
        phone = phones[0] if phones else ""

        emails_raw = []
        for mail_a in li.find_all("a", href=re.compile(r"^mailto:", re.I)):
            ce = clean_email(mail_a.get("href", ""))
            if ce:
                emails_raw.append(ce)

        website = ""
        fb_url = ""
        for a in li.find_all("a", href=True):
            ahref = a.get("href", "").strip()
            acls = " ".join(a.get("class") or [])
            if a.has_attr("data-el") or "ourl" in acls or (
                ahref.startswith(("http://", "https://")) and "viss.lv" not in ahref.lower()
            ):
                low = ahref.lower()
                if any(sd in low for sd in ("facebook.com", "fb.com")):
                    if not fb_url:
                        fb_url = ahref
                else:
                    norm_w = normalize_website_url(ahref)
                    if norm_w and not website:
                        website = norm_w

        # Category text is usually the last <a href="/en/?p=..."> inside the inner div
        category = ""
        inner_div = li.find("div", recursive=False)
        if inner_div:
            cat_links = [
                a for a in inner_div.find_all("a", href=lambda h: h and "?p=" in h, recursive=False)
                if not a.find("address") and not a.find("div")
            ]
            if cat_links:
                category = re.sub(r"\s+", " ", cat_links[-1].get_text(" ", strip=True)).strip()

        detail_url = f"https://viss.lv{href}" if href.startswith("/") else href
        dom = urllib.parse.urlparse(website).netloc.lower().replace("www.", "") if website else ""
        best_email = select_best_email(emails_raw, dom)

        # Deduce website from corporate email if website wasn't explicitly linked
        if not website and best_email and "@" in best_email:
            edom = best_email.split("@", 1)[1]
            if edom not in FREE_WEBMAILS and edom not in JUNK_DOMAINS:
                website = f"https://www.{edom}"

        rows.append({
            "Place_ID": place_id,
            "Công ty": comp_name,
            "SĐT": phone,
            "All_Phones": " | ".join(phones),
            "Liên Hệ": website,
            "Email": best_email,
            "All_Emails_Raw": " | ".join(sorted(set(emails_raw))),
            "Liên Hệ mail": detail_url if best_email else "",
            "Địa chỉ": address,
            "Category": category or list_label,
            "Source_List": list_label,
            "Profile_URL": detail_url,
            "Facebook_URL": fb_url,
            "Email_Source": "viss.lv" if best_email else "",
        })
    return rows


def scrape_viss_paginated(session, base_label: str, url_builder, max_pages: int = 50) -> list:
    print(f"\n[*] Scraping [{base_label}]...", flush=True)
    all_rows = []
    seen_page_sigs = set()

    for page in range(1, max_pages + 1):
        url = url_builder(page)
        try:
            r = session.get(url, headers=HEADERS, timeout=20)
            if r.status_code != 200:
                print(f"  [-] Page {page} HTTP {r.status_code} -> stopping.", flush=True)
                break
            rows = parse_viss_listing_page(r.text, base_label)
            if not rows:
                print(f"  [-] Page {page} returned 0 items -> finished [{base_label}].", flush=True)
                break
            sig = tuple(x["Place_ID"] or x["Công ty"] for x in rows[:5])
            if sig in seen_page_sigs:
                print(f"  [-] Page {page} repeated previous page -> finished [{base_label}].", flush=True)
                break
            seen_page_sigs.add(sig)
            all_rows.extend(rows)
            with_mail = sum(1 for x in rows if x["Email"])
            with_web = sum(1 for x in rows if x["Liên Hệ"])
            print(f"  [Page {page:02d}] +{len(rows)} items (Email: {with_mail}, Web: {with_web}) | URL: {url}", flush=True)
            time.sleep(0.25)
        except Exception as e:
            print(f"  [!] Page {page} error: {e}", flush=True)
            break
    return all_rows


def norm_company_key(name: str) -> str:
    n = unicodedata.normalize("NFKD", str(name)).lower()
    n = "".join(c for c in n if not unicodedata.combining(c))
    n = re.sub(r"\b(sia|as|ik|uab|mb|biedriba|latvija)\b", " ", n)
    n = re.sub(r"[^a-z0-9]", "", n)
    return n.strip()


def merge_and_dedup(raw_rows: list) -> list:
    by_id = {}
    by_name = {}
    merged = []

    for r in raw_rows:
        pid = r.get("Place_ID", "").strip()
        nkey = norm_company_key(r["Công ty"])
        target = None

        if pid and pid in by_id:
            target = by_id[pid]
        elif nkey and nkey in by_name:
            # Confirm same phone/address or exact normalized key
            target = by_name[nkey]

        if target is None:
            copy_r = dict(r)
            merged.append(copy_r)
            if pid:
                by_id[pid] = copy_r
            if nkey:
                by_name[nkey] = copy_r
        else:
            if not target["SĐT"] and r["SĐT"]:
                target["SĐT"] = r["SĐT"]
            if not target["Liên Hệ"] and r["Liên Hệ"]:
                target["Liên Hệ"] = r["Liên Hệ"]
            if not target["Email"] and r["Email"]:
                target["Email"] = r["Email"]
                target["Liên Hệ mail"] = r["Liên Hệ mail"]
                target["Email_Source"] = r["Email_Source"]
            if not target["Địa chỉ"] and r["Địa chỉ"]:
                target["Địa chỉ"] = r["Địa chỉ"]
            if not target["Facebook_URL"] and r["Facebook_URL"]:
                target["Facebook_URL"] = r["Facebook_URL"]
            if r["Source_List"] not in target["Source_List"]:
                target["Source_List"] = f"{target['Source_List']} + {r['Source_List']}"
            if r["Category"] and r["Category"] not in target["Category"]:
                target["Category"] = f"{target['Category']} | {r['Category']}"

    print(f"\n[+] Merge & Deduplicate: {len(raw_rows)} raw -> {len(merged)} unique companies.", flush=True)
    return merged


# -----------------------------------------------------------------------------
# PHASE 2: Deep Website Crawl (Priority 10 Latvian & English Subpages)
# -----------------------------------------------------------------------------
def crawl_website_for_email(website_url: str) -> tuple:
    if not website_url or not website_url.startswith("http"):
        return "", "", ""

    session = requests.Session(impersonate="chrome124")
    parsed = urllib.parse.urlparse(website_url)
    base_url = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
    base_netloc = parsed.netloc.lower().replace("www.", "")

    found_emails = set()
    email_src = ""
    fb_url = ""

    def scan_url(u: str, timeout_sec: int = 10):
        nonlocal fb_url
        try:
            r = session.get(u, headers=HEADERS, timeout=timeout_sec, allow_redirects=True)
            if r.status_code != 200 or not r.text:
                return None, set()
            soup = BeautifulSoup(r.text, "html.parser")
            if not fb_url:
                for a in soup.find_all("a", href=True):
                    h = a["href"].strip()
                    if any(sd in h.lower() for sd in ("facebook.com/", "fb.com/")) and "sharer" not in h.lower():
                        fb_url = h
                        break
            ems = extract_emails_from_html(r.text, soup)
            return soup, ems
        except Exception:
            return None, set()

    # 1. Homepage
    home_soup, home_emails = scan_url(website_url, timeout_sec=10)
    if home_emails:
        found_emails.update(home_emails)
        email_src = website_url

    # Check if we already have a strong corporate email
    best_home = select_best_email(found_emails, base_netloc)
    if best_home and score_email_b2b(best_home, base_netloc) >= 90:
        return best_home, email_src, fb_url

    # 2. Build prioritized subpage queue (Priority 10 real DOM links > Priority 5 > Priority 2 fallback)
    candidates = {}  # clean_url -> (priority, full_url)

    def add_candidate(raw_u: str, prio: int):
        u_no_frag = raw_u.split("#")[0].strip()
        if not u_no_frag:
            return
        clean_u = u_no_frag.rstrip("/")
        if not clean_u or clean_u == base_url or clean_u == website_url.rstrip("/"):
            return
        if any(clean_u.lower().endswith(ext) for ext in INVALID_EXTENSIONS):
            return
        p = urllib.parse.urlparse(clean_u)
        p_dom = p.netloc.lower().replace("www.", "")
        if p_dom != base_netloc:
            return
        if clean_u not in candidates or prio > candidates[clean_u][0]:
            candidates[clean_u] = (prio, u_no_frag)

    if home_soup:
        for a in home_soup.find_all("a", href=True):
            href = a.get("href", "").strip()
            if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
                continue
            full = urllib.parse.urljoin(website_url, href)
            txt = (a.get_text(" ", strip=True) + " " + href).lower()
            if any(k in txt for k in LATVIAN_CONTACT_KEYWORDS):
                add_candidate(full, 10)
            elif any(k in txt for k in LATVIAN_SECONDARY_KEYWORDS):
                add_candidate(full, 5)

    for fb_path in LATVIAN_SUBPATHS:
        add_candidate(urllib.parse.urljoin(base_url, fb_path), 2)

    ordered = sorted(candidates.values(), key=lambda x: x[0], reverse=True)
    for _, sub_url in ordered[:8]:
        _, sub_emails = scan_url(sub_url, timeout_sec=8)
        if sub_emails:
            found_emails.update(sub_emails)
            if not email_src:
                email_src = sub_url
            best_now = select_best_email(found_emails, base_netloc)
            if best_now and score_email_b2b(best_now, base_netloc) >= 90:
                return best_now, sub_url, fb_url

    best = select_best_email(found_emails, base_netloc)
    return best, (email_src if best else ""), fb_url


def load_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_cache(cache: dict):
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


# -----------------------------------------------------------------------------
# PHASE 3: Mail Tracker Cross-Reference & Final 2COL Formatting
# -----------------------------------------------------------------------------
def load_tracker_blocks():
    blocked_emails = set()
    blocked_domains = set()
    if not TRACKER_FILE.exists():
        return blocked_emails, blocked_domains

    with open(TRACKER_FILE, "r", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            sender = r.get("Người gửi", "").strip().lower()
            subj = r.get("Subject", "").strip()
            content = r.get("Nội dung", "").strip()
            status = r.get("Tình trạng phản hồi", "").strip()
            note = r.get("Note", "").strip()
            text = f"{sender} {subj} {content} {note}".lower()
            # Only block if bounce, blacklist, or negative/replied
            for em in EMAIL_REGEX.findall(text):
                em = em.lower()
                if any(own in em for own in ("glcquocte", "workforce.asia", "mobilityworks.asia", "vietnammanpower.asia")):
                    continue
                blocked_emails.add(em)
                d = em.split("@", 1)[1]
                if d not in FREE_WEBMAILS:
                    blocked_domains.add(d)
    return blocked_emails, blocked_domains


def export_csv(path: Path, fieldnames: list, rows: list):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main():
    print("=" * 80, flush=True)
    print("  LATVIA CLEANING SERVICES SCRAPER (VISS.LV) -> LV_CLEN_VISS_2COL.csv", flush=True)
    print("=" * 80, flush=True)

    session = requests.Session(impersonate="chrome124")

    # 1. Scrape both lists
    rows_search = scrape_viss_paginated(
        session,
        "Search: cleaning",
        lambda p: "https://viss.lv/en/search?keywords=cleaning" if p == 1 else f"https://viss.lv/en?keywords=cleaning&page={p}",
        max_pages=40,
    )
    rows_dir = scrape_viss_paginated(
        session,
        "Directory: Cleaning services Latvia",
        lambda p: f"https://viss.lv/en/directory/cleaning_services/latvia/?page={p}",
        max_pages=20,
    )

    all_raw = rows_dir + rows_search  # Prefer directory category first when merging
    unique_rows = merge_and_dedup(all_raw)
    unique_rows = [r for r in unique_rows if not is_blacklisted_company(r["Công ty"])]

    if not unique_rows:
        print("[-] No rows scraped. Exiting.", flush=True)
        return

    raw_fields = list(unique_rows[0].keys())
    export_csv(OUTPUT_0RAW, raw_fields, unique_rows)
    print(f"[+] Saved 0RAW: {OUTPUT_0RAW} ({len(unique_rows)} companies)", flush=True)

    # 2. Enrich websites for companies missing Email (or having only free webmail when corporate website exists)
    cache = load_cache()
    to_crawl = []
    for idx, r in enumerate(unique_rows):
        web = r.get("Liên Hệ", "").strip()
        em = r.get("Email", "").strip()
        need_crawl = False
        if web and not em:
            need_crawl = True
        elif web and em and "@" in em:
            edom = em.split("@", 1)[1].lower()
            wdom = urllib.parse.urlparse(web).netloc.lower().replace("www.", "")
            if edom in FREE_WEBMAILS and wdom and wdom not in edom:
                need_crawl = True

        if need_crawl:
            if web in cache:
                c_em = cache[web].get("email", "")
                c_src = cache[web].get("source", "")
                c_fb = cache[web].get("fb", "")
                if c_fb and not r["Facebook_URL"]:
                    r["Facebook_URL"] = c_fb
                if c_em:
                    wdom = urllib.parse.urlparse(web).netloc.lower().replace("www.", "")
                    best = select_best_email([em, c_em] if em else [c_em], wdom)
                    if best and best != em:
                        r["Email"] = best
                        r["Liên Hệ mail"] = c_src or web
                        r["Email_Source"] = "Website"
            else:
                to_crawl.append((idx, web))

    print(f"\n[*] Deep Website Crawling for {len(to_crawl)} companies (Priority 10 Latvian subpages)...", flush=True)
    if to_crawl:
        completed = 0
        with ThreadPoolExecutor(max_workers=10) as ex:
            fut_map = {ex.submit(crawl_website_for_email, web): (idx, web) for idx, web in to_crawl}
            for fut in as_completed(fut_map):
                idx, web = fut_map[fut]
                completed += 1
                try:
                    best_em, src_u, fb_u = fut.result()
                except Exception:
                    best_em, src_u, fb_u = "", "", ""
                cache[web] = {"email": best_em, "source": src_u, "fb": fb_u}
                r = unique_rows[idx]
                if fb_u and not r["Facebook_URL"]:
                    r["Facebook_URL"] = fb_u
                if best_em:
                    wdom = urllib.parse.urlparse(web).netloc.lower().replace("www.", "")
                    combined = select_best_email([r["Email"], best_em] if r["Email"] else [best_em], wdom)
                    if combined and combined != r["Email"]:
                        r["Email"] = combined
                        r["Liên Hệ mail"] = src_u or web
                        r["Email_Source"] = "Website"
                        print(f"  [{completed}/{len(to_crawl)}] + FOUND {combined} ({r['Công ty']})", flush=True)
                if completed % 25 == 0 or completed == len(to_crawl):
                    save_cache(cache)
                    export_csv(OUTPUT_1ENR, raw_fields, unique_rows)

    export_csv(OUTPUT_1ENR, raw_fields, unique_rows)
    print(f"[+] Saved 1ENR: {OUTPUT_1ENR} ({len(unique_rows)} companies)", flush=True)

    # 3. Cross-check with Mail Tracker & Format 20-col 2COL
    blocked_emails, blocked_domains = load_tracker_blocks()
    tracker_cleared = 0
    rows_2col = []
    for r in unique_rows:
        if is_blacklisted_company(r["Công ty"]):
            continue
        em = clean_email(r.get("Email", ""))
        if em:
            dom = em.split("@", 1)[1]
            if em in blocked_emails or (dom not in FREE_WEBMAILS and dom in blocked_domains):
                em = ""
                tracker_cleared += 1

        row = {c: "" for c in COLUMNS_20}
        row["Công ty"] = r["Công ty"]
        row["Chức danh"] = "Cleaning Services / Management"
        row["SĐT"] = clean_phone(r.get("SĐT", ""))
        row["Liên Hệ"] = r.get("Liên Hệ", "") or r.get("Profile_URL", "")
        row["Email"] = em
        row["Liên Hệ mail"] = r.get("Liên Hệ mail", "") if em else ""
        row["Địa chỉ"] = r.get("Địa chỉ", "")
        row["Check gửi"] = "Chưa gửi" if em else ""
        row["Lần Follow-up"] = "0"
        row["Category"] = f"{r.get('Category', '')} [{r.get('Source_List', '')}]".strip()
        rows_2col.append(row)

    with_email = [x for x in rows_2col if x["Email"].strip()]
    without_email = [x for x in rows_2col if not x["Email"].strip()]
    sorted_rows = with_email + without_email

    for i, row in enumerate(sorted_rows, start=1):
        row["No."] = str(i)

    export_csv(OUTPUT_2COL_ARCHIVE, COLUMNS_20, sorted_rows)
    export_csv(OUTPUT_2COL_ROOT, COLUMNS_20, sorted_rows)

    print("\n" + "=" * 80, flush=True)
    print(f"  HOAN TAT CAO & HOP NHAT VISS.LV -> {OUTPUT_2COL_ROOT.name}", flush=True)
    print(f"  - Tong so doanh nghiep duy nhat : {len(sorted_rows)}", flush=True)
    print(f"  - Co Email (da day len dau)     : {len(with_email)} ({len(with_email)/len(sorted_rows)*100:.1f}%)", flush=True)
    print(f"  - Khong co Email                : {len(without_email)}", flush=True)
    print(f"  - Loai bo email trung Tracker   : {tracker_cleared}", flush=True)
    print("=" * 80, flush=True)


if __name__ == "__main__":
    main()

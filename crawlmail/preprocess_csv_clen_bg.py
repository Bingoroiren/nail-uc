# -*- coding: utf-8 -*-
"""
PREPROCESS & DEEP B2B EMAIL CRAWLER - BULGARIA CLEANING SERVICES (BG_CLEN_GMAP)
=============================================================================
Input:  BG_CLEN_GMAP_0RAW.csv (hoặc data/raw/BG_CLEN_GMAP_0RAW.csv)
Outputs:
  - BG_CLEN_GMAP_1ENR.csv (Master enriched dataset + checkpointed cache)
  - BG_CLEN_GMAP_2COL.csv (Cold Mail 20 columns, 100% emails on top)
  - BG_CLEN_GMAP_ONLY_EMAILS_READY.csv (Unique email rows ready to send)
  - Synced to data/formatted/, archive/bg_bulgaria/, csdl_mlt/
"""

from __future__ import annotations

import csv
import html as html_lib
import json
import os
import re
import shutil
import sys
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import curl_cffi.requests as c_requests
import pandas as pd
from bs4 import BeautifulSoup

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
ARCHIVE_DIR = ROOT_DIR / "archive" / "bg_bulgaria"
FORMATTED_DIR = ROOT_DIR / "data" / "formatted"
RAW_DIR = ROOT_DIR / "data" / "raw"
CSDL_DIR = ROOT_DIR / "csdl_mlt"

RAW_CANDIDATES = [
    ROOT_DIR / "BG_CLEN_GMAP_0RAW.csv",
    RAW_DIR / "BG_CLEN_GMAP_0RAW.csv",
    ARCHIVE_DIR / "BG_CLEN_GMAP_0RAW.csv",
]

ENR1_NAME = "BG_CLEN_GMAP_1ENR.csv"
COL2_NAME = "BG_CLEN_GMAP_2COL.csv"
READY_NAME = "BG_CLEN_GMAP_ONLY_EMAILS_READY.csv"

CACHE_FILE = ROOT_DIR / "crawlmail" / "cache_clen_bg.json"
TRACKER_FILE = ROOT_DIR / "Mail Tracker - mail.csv"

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

SOCIAL_DIRECTORY_DOMAINS = {
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "youtube.com",
    "twitter.com", "x.com", "tiktok.com", "pinterest.com", "google.com",
    "maps.google.com", "goldenpages.bg", "business.bg", "b2b.bg", "papagal.bg",
    "alo.bg", "olx.bg", "bazar.bg", "firmite.bg", "catalog.bg", "grab.bg",
    "dnb.com", "wikipedia.org", "viber.com", "whatsapp.com", "t.me",
}

JUNK_EMAIL_DOMAINS = {
    "sentry.io", "sentry-next.wixpress.com", "wixpress.com", "wix.com",
    "wordpress.com", "wordpress.org", "squarespace.com", "weebly.com",
    "godaddy.com", "example.com", "example.org", "example.net", "domain.com",
    "yourdomain.com", "yourcompany.com", "company.com", "email.com",
    "placeholder.com", "sample.com", "demo.com", "schema.org", "trustpilot.com",
    "bootstrapmade.com", "templatemonster.com", "themeforest.net",
} | SOCIAL_DIRECTORY_DOMAINS

JUNK_USERNAMES = {
    "youremail", "your-email", "your_email", "yourname", "your-name",
    "yourcompany", "someone", "nobody", "john.doe", "johndoe", "jane.doe",
    "username", "sample", "demo", "no-reply", "noreply", "donotreply",
    "privacy", "gdpr", "cookies", "abuse", "security", "mailer-daemon", "sentry", "test",
}

FREE_WEBMAILS = {
    "abv.bg", "mail.bg", "gmail.com", "yahoo.com", "hotmail.com",
    "outlook.com", "mail.ru", "yandex.ru",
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

BG_CONTACT_KEYWORDS = (
    "kontakti", "kontakt", "контакти", "контакт", "svyrzhete", "свържете",
    "contact", "contact-us", "contacts", "get-in-touch",
)
BG_HR_KEYWORDS = (
    "karieri", "kariera", "rabota", "кариери", "кариера", "работа",
    "careers", "career", "jobs", "hr", "ekip", "екип", "team",
)
BG_ABOUT_KEYWORDS = (
    "za-nas", "zanas", "за-нас", "uslugi", "услуги", "about", "about-us", "services",
)
BG_FALLBACK_PATHS = (
    "/kontakti", "/kontakti/", "/kontakti.html", "/kontakti.php", "/kontakt",
    "/za-nas", "/za-nas/", "/karieri", "/rabota",
    "/contact", "/contact-us", "/contacts", "/contact.html", "/about", "/about-us", "/careers",
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept-Language": "bg-BG,bg;q=0.9,en-US;q=0.8,en;q=0.7",
}


def is_blacklisted_company(name: str) -> bool:
    if not name:
        return False
    n = unicodedata.normalize("NFKD", str(name)).lower()
    clean = "".join(c for c in n if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST_COMPANIES)


def clean_phone_bg(raw_phone: str) -> str:
    if not raw_phone or str(raw_phone).strip().lower() == "nan":
        return ""
    p = str(raw_phone).strip().lstrip("'")
    digits = re.sub(r"[^\d]", "", p)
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
    return f"'{p}" if p.startswith("+") else f"'+{p}"


def normalize_website(url: str) -> tuple[str, str]:
    """Return (clean_business_website, fb_url_if_social)."""
    if not url or str(url).strip().lower() == "nan":
        return "", ""
    u = str(url).strip()
    if "google.com/url?q=" in u:
        m = re.search(r"google\.com/url\?q=([^&]+)", u)
        if m:
            u = urllib.parse.unquote(m.group(1))
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    try:
        p = urllib.parse.urlparse(u)
        dom = p.netloc.lower().replace("www.", "")
        if not dom or "." not in dom:
            return "", ""
        if "facebook.com" in dom or "fb.com" in dom:
            return "", u.split("?")[0].rstrip("/")
        if any(sd in dom for sd in SOCIAL_DIRECTORY_DOMAINS):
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
    if u in JUNK_USERNAMES or any(k in u for k in ("youremail", "your-email", "yourname", "placeholder")):
        return ""
    if d in JUNK_EMAIL_DOMAINS or any(d.endswith("." + jd) for jd in JUNK_EMAIL_DOMAINS):
        return ""
    if any(em.endswith(ext) for ext in INVALID_EXTS):
        return ""
    if not EMAIL_REGEX.match(em):
        return ""
    return em


def score_email_b2b_bg(email: str, website_domain: str = "") -> int:
    e = clean_email(email)
    if not e:
        return -1
    u, d = e.split("@", 1)
    score = 10
    clean_d = website_domain.lower().replace("www.", "").split("/")[0] if website_domain else ""
    if clean_d and (clean_d in d or d in clean_d):
        score += 50
    elif d.endswith(".bg"):
        score += 30

    if u in {"hr", "jobs", "career", "careers", "rabota", "karieri", "kariera", "cv", "recruitment", "personal"}:
        score += 50
    elif u in {"director", "ceo", "manager", "upravitel", "owner", "sales", "office"}:
        score += 45
    elif u in {"info", "contact", "contacts", "kontakti", "kontakt", "mail", "hello", "cleaning", "clean"}:
        score += 40
    elif "." in u and score >= 60:
        score += 25
    elif d in FREE_WEBMAILS:
        score += 10
    elif u in {"support", "admin", "help", "webmaster"}:
        score += 5
    return score


def select_best_email(emails: set[str] | list[str], domain: str = "") -> str:
    valid = [clean_email(e) for e in emails if e]
    valid = [e for e in set(valid) if e and score_email_b2b_bg(e, domain) > 0]
    if not valid:
        return ""
    return max(valid, key=lambda e: score_email_b2b_bg(e, domain))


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


def crawl_website_for_email(website_url: str, existing_fb: str = "") -> tuple[str, str, str]:
    """Priority 10 Bulgarian/English website deep crawl (up to 8 subpages) + Facebook fallback."""
    session = c_requests.Session(impersonate="chrome124")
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
            if best and score_email_b2b_bg(best, domain) >= 90:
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
                if any(k in label for k in BG_CONTACT_KEYWORDS):
                    prio = 10
                elif any(k in label for k in BG_HR_KEYWORDS):
                    prio = 8
                elif any(k in label for k in BG_ABOUT_KEYWORDS):
                    prio = 5
                if prio > 0 and (clean_u not in candidates or prio > candidates[clean_u][0]):
                    candidates[clean_u] = (prio, clean_u)

        for fp in BG_FALLBACK_PATHS:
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
                if best and score_email_b2b_bg(best, domain) >= 90:
                    return best, sub_url, fb_url
    else:
        domain = ""

    # Facebook Fanpage Fallback if Website has no email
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
                return json.load(f)
        except Exception:
            pass
    return {}


def save_cache(cache: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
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


def export_all_outputs(rows: list[dict], blocked_emails: set[str], blocked_domains: set[str]) -> tuple[int, int]:
    for r in rows:
        em = clean_email(r.get("Email", ""))
        if em and "@" in em:
            dom = em.split("@", 1)[1]
            if em in blocked_emails or (dom not in FREE_WEBMAILS and dom in blocked_domains):
                em = ""
        r["Email"] = em
        if not em:
            r["Email_Source"] = ""

    df_1enr = pd.DataFrame(rows)
    with_em_2col, without_em_2col = [], []

    for r in rows:
        em = r.get("Email", "")
        web = r.get("Website", "") or r.get("URL", "")
        phone = clean_phone_bg(r.get("Phone", ""))
        item = {
            "No.": "",
            "Công ty": r.get("Name", ""),
            "Chức danh": "Director / Manager",
            "Người liên hệ": "",
            "SĐT": phone,
            "Liên Hệ": web,
            "Email": em,
            "Liên Hệ mail": r.get("Email_Source", "") if em else "",
            "Địa chỉ": r.get("Address", "") or f"{r.get('Location_Name', '')}, Bulgaria",
            "Lương": f"Rating: {r.get('Rating', '')}" if r.get("Rating") else "",
            "Ngày đăng": "",
            "Hạn tuyển": "",
            "Check gửi": "Chưa gửi" if em else "",
            "Last Subject": "",
            "Last Body HTML": "",
            "Trạng thái Reply": "",
            "Lần Follow-up": "0",
            "Ngày Follow-up gần nhất": "",
            "Mailbox đã dùng": "",
            "Category": f"{r.get('Category', '')} [{r.get('Search_Query', '')}]".strip(),
        }
        if em:
            with_em_2col.append(item)
        else:
            without_em_2col.append(item)

    sorted_2col = with_em_2col + without_em_2col
    for i, row in enumerate(sorted_2col, start=1):
        row["No."] = i
    df_2col = pd.DataFrame(sorted_2col, columns=COLUMNS_20)

    # Deduplicate by email for ONLY_EMAILS_READY
    seen_ready = set()
    ready_rows = []
    for row in with_em_2col:
        em = row["Email"].lower()
        if em not in seen_ready:
            seen_ready.add(em)
            rc = dict(row)
            rc["No."] = len(ready_rows) + 1
            ready_rows.append(rc)
    df_ready = pd.DataFrame(ready_rows, columns=COLUMNS_20)

    for folder in (ROOT_DIR, FORMATTED_DIR, ARCHIVE_DIR, CSDL_DIR):
        folder.mkdir(parents=True, exist_ok=True)
        df_1enr.to_csv(folder / ENR1_NAME, index=False, encoding="utf-8-sig")
        df_2col.to_csv(folder / COL2_NAME, index=False, encoding="utf-8-sig")
        df_ready.to_csv(folder / READY_NAME, index=False, encoding="utf-8-sig")

    return len(df_2col), len(df_ready)


def main() -> None:
    src = next((p for p in RAW_CANDIDATES if p.exists() and p.stat().st_size > 0), None)
    if not src:
        print("[-] Chua tim thay file BG_CLEN_GMAP_0RAW.csv. Hay chay src\\scraper_clen_bg.py truoc.", flush=True)
        return

    print("=" * 80, flush=True)
    print("  PREPROCESS & DEEP EMAIL CRAWLER - BULGARIA CLEANING SERVICES (BG_CLEN_GMAP)", flush=True)
    print(f"  Input Raw : {src}", flush=True)
    print("=" * 80, flush=True)

    df_raw = pd.read_csv(src, encoding="utf-8-sig", dtype=str).fillna("")
    print(f"[*] Loaded raw rows: {len(df_raw):,}", flush=True)

    # Dedup & clean raw records
    seen_keys = set()
    cleaned_rows = []
    for _, r in df_raw.iterrows():
        name = str(r.get("Name", "")).strip()
        if not name or is_blacklisted_company(name):
            continue
        pid = str(r.get("Place_ID", "")).strip().lower()
        phone = clean_phone_bg(r.get("Phone", ""))
        web, fb = normalize_website(r.get("Website", ""))
        key = pid if pid else f"{name.lower()}::{phone}::{web}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        row_d = r.to_dict()
        row_d["Phone"] = phone
        row_d["Website"] = web
        row_d["Facebook_URL"] = fb
        row_d["Email"] = ""
        row_d["Email_Source"] = ""
        cleaned_rows.append(row_d)

    print(f"[+] Unique valid companies after dedup & blacklist: {len(cleaned_rows):,}", flush=True)

    cache = load_cache()
    blocked_emails, blocked_domains = load_tracker_blocks()

    to_crawl = []
    for idx, r in enumerate(cleaned_rows):
        web = r["Website"]
        fb = r["Facebook_URL"]
        c_key = web or fb
        if not c_key:
            continue
        if c_key in cache:
            r["Email"] = cache[c_key].get("email", "")
            r["Email_Source"] = cache[c_key].get("source", "")
            if cache[c_key].get("fb") and not r["Facebook_URL"]:
                r["Facebook_URL"] = cache[c_key]["fb"]
        else:
            to_crawl.append((idx, c_key, web, fb))

    print(f"[*] Crawling {len(to_crawl):,} websites/Facebook pages for B2B emails...", flush=True)
    if to_crawl:
        done = 0
        with ThreadPoolExecutor(max_workers=10) as ex:
            fut_map = {
                ex.submit(crawl_website_for_email, web, fb): (idx, c_key)
                for idx, c_key, web, fb in to_crawl
            }
            for fut in as_completed(fut_map):
                idx, c_key = fut_map[fut]
                done += 1
                try:
                    em, src_u, fb_u = fut.result()
                except Exception:
                    em, src_u, fb_u = "", "", ""
                cache[c_key] = {"email": em, "source": src_u, "fb": fb_u}
                if em:
                    cleaned_rows[idx]["Email"] = em
                    cleaned_rows[idx]["Email_Source"] = src_u
                    print(f"  [{done}/{len(to_crawl)}] + {em:<30} | {cleaned_rows[idx]['Name']}", flush=True)
                if fb_u and not cleaned_rows[idx]["Facebook_URL"]:
                    cleaned_rows[idx]["Facebook_URL"] = fb_u
                if done % 25 == 0 or done == len(to_crawl):
                    save_cache(cache)
                    export_all_outputs(cleaned_rows, blocked_emails, blocked_domains)

    save_cache(cache)
    total_cnt, ready_cnt = export_all_outputs(cleaned_rows, blocked_emails, blocked_domains)
    print("\n" + "=" * 80, flush=True)
    print("  HOAN TAT TIEN XU LY & BOC TACH EMAIL (BG_CLEN_GMAP)", flush=True)
    print(f"  - Tong doanh nghiep        : {total_cnt:,}", flush=True)
    print(f"  - Email duy nhat san sang  : {ready_cnt:,}", flush=True)
    print(f"  - File 2COL (root)         : {ROOT_DIR / COL2_NAME}", flush=True)
    print(f"  - File READY (root)        : {ROOT_DIR / READY_NAME}", flush=True)
    print("=" * 80, flush=True)


if __name__ == "__main__":
    main()

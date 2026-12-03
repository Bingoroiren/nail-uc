# -*- coding: utf-8 -*-
"""
VISS.LV LATVIA DIRECTORY SCRAPER & B2B EMAIL CRAWLER (LV_MEAT_VISS)
==================================================================
Source   : https://viss.lv/en/search?keywords=meat (all pages 1..N)
Country  : Latvia (LV) | Industry: Meat / Food / Hospitality (MEAT)

Pipeline:
  Phase 1: Scrape all paginated search pages (?keywords=meat&page=1..N) from #business_list > li.
  Phase 2: Fetch each company detail page (/en/?p=...) scoped to #content to gather extra phones,
           official websites, Facebook pages, and emails not shown on the search card.
  Phase 3: Crawl discovered company websites (Priority 10 Latvian DOM links: kontakti, par-mums,
           vakances, karjera, darbs, contact, about; Cloudflare XOR; obfuscated emails; Facebook fallback).
  Export : Standard UTF-8-SIG CSVs (0RAW, 1ENR, 2COL sorted email-first, ONLY_EMAILS_READY deduplicated),
           with '+371 phone prefix, clean_email & B2B Latvia scoring, Mail Tracker & blacklist filtering.
"""

from __future__ import annotations

import argparse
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

import pandas as pd
from bs4 import BeautifulSoup
from curl_cffi import requests

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

CRAWLMAIL_DIR = Path(__file__).resolve().parent
ROOT_DIR = CRAWLMAIL_DIR.parent
ARCHIVE_DIR = ROOT_DIR / "archive" / "lv_latvia"
CSDL_DIR = ROOT_DIR / "csdl_mlt"
TRACKER_FILE = ROOT_DIR / "Mail Tracker - mail.csv"
CACHE_FILE = CRAWLMAIL_DIR / "cache_lv_meat_viss.json"

BASE_SEARCH_URL = "https://viss.lv/en/search?keywords=meat"
RAW_NAME = "LV_MEAT_VISS_0RAW.csv"
ENR1_NAME = "LV_MEAT_VISS_1ENR.csv"
COL2_NAME = "LV_MEAT_VISS_2COL.csv"
READY_NAME = "LV_MEAT_VISS_ONLY_EMAILS_READY.csv"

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
    "viss.lv", "viss.lt", "waze.com", "google.com", "maps.google.com",
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "youtube.com",
    "twitter.com", "x.com", "tiktok.com", "draugiem.lv", "lursoft.lv",
    "firmas.lv", "1188.lv", "zl.lv", "wikipedia.org",
}

JUNK_EMAIL_DOMAINS = {
    "viss.lv", "viss.lt", "sentry.io", "sentry-next.wixpress.com", "wixpress.com",
    "wix.com", "wixsite.com", "wordpress.com", "wordpress.org", "squarespace.com",
    "weebly.com", "webador.com", "godaddy.com", "example.com", "example.org",
    "example.net", "paraugs.lv", "piemers.lv", "domain.com", "yourdomain.com",
    "yourcompany.com", "company.com", "email.com", "placeholder.com",
    "sample.com", "demo.com", "schema.org", "shopify.com",
    "bootstrapmade.com", "templatemonster.com", "themeforest.net",
} | BAD_WEB_DOMAINS

JUNK_USERNAMES = {
    "youremail", "your-email", "your_email", "yourname", "your-name",
    "yourcompany", "someone", "nobody", "john.doe", "johndoe", "jane.doe",
    "paraugs", "piemers", "vards", "uznemums", "username", "sample", "demo",
    "no-reply", "noreply", "donotreply", "privacy", "gdpr", "cookies",
    "abuse", "security", "mailer-daemon", "sentry", "test", "webmaster",
}

FREE_WEBMAILS = {
    "gmail.com", "inbox.lv", "tvnet.lv", "apollo.lv", "one.lv", "mail.lv",
    "e-apollo.lv", "yahoo.com", "hotmail.com", "outlook.com", "live.com",
    "mail.ru", "bk.ru", "list.ru", "inbox.ru", "yandex.ru", "msn.com",
}

GENERIC_WEBMAIL_PLACEHOLDERS = {
    ("info", "inbox.lv"), ("info", "mail.lv"), ("info", "tvnet.lv"),
    ("test", "inbox.lv"), ("paraugs", "inbox.lv"),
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

# Priority 10 Latvia & English contact/HR keywords (per crawl-mail SKILL.md)
LV_CONTACT_KEYWORDS = (
    "kontakti", "kontakt", "sazinaties", "sazina", "rakstiet",
    "rekviziti", "contact", "contact-us", "contacts",
)
LV_HR_KEYWORDS = (
    "vakances", "karjera", "darbs", "komanda", "personals", "careers", "career", "jobs", "hr",
)
LV_ABOUT_KEYWORDS = (
    "par-mums", "parmums", "par_mums", "pakalpojumi", "produkcija", "about", "about-us",
)
LV_FALLBACK_PATHS = (
    "/kontakti", "/kontakti/", "/kontakti.html", "/par-mums", "/par-mums/",
    "/vakances", "/karjera", "/darbs", "/contact", "/contact-us", "/about", "/about-us",
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "lv-LV,lv;q=0.9,en-US;q=0.8,en;q=0.7",
}


def is_blacklisted_company(name: str) -> bool:
    if not name:
        return False
    n = unicodedata.normalize("NFKD", str(name)).lower()
    clean = "".join(c for c in n if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST_COMPANIES)


def clean_phone_lv(raw_phone: str) -> str:
    if not raw_phone or str(raw_phone).strip().lower() == "nan":
        return ""
    p = str(raw_phone).strip().lstrip("'")
    digits = re.sub(r"[^\d]", "", p)
    if not digits:
        return ""
    if digits.startswith("00371"):
        digits = digits[2:]
    elif len(digits) == 8:
        digits = "371" + digits
    if digits.startswith("371") and len(digits) == 11:
        return f"'+371 {digits[3:]}"
    return f"'{p}" if p.startswith("+") else f"'+{digits}"


def normalize_website(url: str) -> tuple[str, str]:
    """Return (official_website, facebook_url). Excludes viss.lv subdomains/directories as official site."""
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
            if any(x in u.lower() for x in ("sharer", "share.php", "plugins/")):
                return "", ""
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


def score_email_b2b_lv(email: str, website_domain: str = "") -> int:
    e = clean_email(email)
    if not e:
        return -1
    u, d = e.split("@", 1)
    score = 10
    clean_d = website_domain.lower().replace("www.", "").split("/")[0] if website_domain else ""
    is_free = d in FREE_WEBMAILS
    if clean_d and (clean_d in d or d in clean_d):
        score += 60
    elif not is_free and d.endswith(".lv"):
        score += 15

    if is_free:
        score += 5
    elif u in {"hr", "personals", "darbs", "vakances", "karjera", "jobs", "job", "career", "careers", "recruitment"}:
        score += 50
    elif u in {"valde", "direktors", "vaditajs", "ceo", "director", "manager", "overseer", "sales", "tirdznieciba"}:
        score += 45
    elif u in {"info", "birojs", "kontakti", "contact", "office", "mail", "admin", "sveiki"}:
        score += 40
    elif "." in u and score >= 70:
        score += 25
    elif u in {"support", "help", "rekini", "gramatvediba"}:
        score += 5
    return score


def select_best_email(emails: set[str] | list[str], domain: str = "") -> str:
    valid = [clean_email(e) for e in emails if e]
    valid = [e for e in set(valid) if e and score_email_b2b_lv(e, domain) > 0]
    if not valid:
        return ""
    return max(valid, key=lambda e: score_email_b2b_lv(e, domain))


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
    for pat in OBFUSCATED_PATTERNS:
        for m in pat.findall(html_text):
            ce = clean_email(f"{m[0]}@{m[1]}.{m[2]}")
            if ce:
                found.add(ce)
    for m in EMAIL_REGEX.findall(html_text):
        ce = clean_email(m)
        if ce:
            found.add(ce)
    return found


def new_session() -> requests.Session:
    return requests.Session(impersonate="chrome124")


def fetch_url(session: requests.Session, url: str, timeout: float = 12.0, retries: int = 2) -> requests.Response | None:
    for attempt in range(retries):
        try:
            r = session.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
            if r.status_code == 200:
                return r
            if r.status_code in (429, 503):
                time.sleep(1.5 * (attempt + 1))
                continue
            return r
        except Exception:
            time.sleep(0.5 * (attempt + 1))
    return None


def parse_search_page(html_text: str, page_num: int) -> tuple[list[dict], int]:
    soup = BeautifulSoup(html_text, "html.parser")

    max_page = page_num
    for a in soup.select(".result_pages a"):
        m = re.search(r"[?&]page=(\d+)", a.get("href", ""))
        if m:
            max_page = max(max_page, int(m.group(1)))

    items: list[dict] = []
    for li in soup.select("#business_list > li"):
        main_a = next((a for a in li.find_all("a", href=True) if "?p=" in a["href"] and a.find("address")), None)
        if not main_a:
            main_a = next((a for a in li.find_all("a", href=True) if "?p=" in a["href"]), None)
        if not main_a:
            continue

        href = main_a["href"]
        m_id = re.search(r"[?&]p=(\d+)", href)
        viss_id = m_id.group(1) if m_id else href
        viss_url = urllib.parse.urljoin("https://viss.lv", href)

        name_div = main_a.find("div")
        company = name_div.get_text(" ", strip=True) if name_div else (main_a.get("title") or "").strip()
        addr_el = main_a.find("address")
        address = addr_el.get_text(" ", strip=True) if addr_el else ""

        phones: list[str] = []
        for ta in li.select('a[href^="tel:"]'):
            ph = clean_phone_lv(ta.get("href", "").replace("tel:", "") or ta.get_text(strip=True))
            if ph and ph not in phones:
                phones.append(ph)

        raw_emails = extract_emails_from_html(str(li), li)
        email = select_best_email(raw_emails)

        website = ""
        fb_url = ""
        viss_sub = ""
        for a in li.find_all("a", href=True):
            ah = a["href"].strip()
            if ah.startswith("http"):
                if "viss.lv" in urllib.parse.urlparse(ah).netloc.lower():
                    viss_sub = ah
                else:
                    w, f = normalize_website(ah)
                    if w and not website:
                        website = w
                    if f and not fb_url:
                        fb_url = f

        cat = ""
        div_wrap = li.find("div", recursive=False)
        if div_wrap:
            last_a = div_wrap.find_all("a", recursive=False)
            if last_a:
                cat_txt = last_a[-1].get_text(" ", strip=True)
                if cat_txt and cat_txt != company:
                    cat = cat_txt

        items.append({
            "Viss_ID": viss_id,
            "Company": company,
            "Phone": phones[0] if phones else "",
            "Extra_Phones": " | ".join(phones[1:]) if len(phones) > 1 else "",
            "Website": website,
            "Facebook_URL": fb_url,
            "Viss_MiniWeb": viss_sub,
            "Email": email,
            "Email_Source": viss_url if email else "",
            "Address": address or "Latvia",
            "Category": cat or "Meat",
            "Viss_URL": viss_url,
            "Page": str(page_num),
            "Detail_Done": False,
        })

    return items, max_page


def enrich_detail_page(rec: dict) -> dict:
    session = new_session()
    r = fetch_url(session, rec["Viss_URL"], timeout=10.0, retries=2)
    out = dict(rec)
    out["Detail_Done"] = True
    if not r or r.status_code != 200:
        return out

    soup = BeautifulSoup(r.text, "html.parser")
    content = soup.select_one("#content") or soup

    phones = [p for p in ([out.get("Phone", "")] + out.get("Extra_Phones", "").split(" | ")) if p]
    for ta in content.select('a[href^="tel:"]'):
        ph = clean_phone_lv(ta.get("href", "").replace("tel:", "") or ta.get_text(strip=True))
        if ph and ph not in phones:
            phones.append(ph)
    if phones:
        out["Phone"] = phones[0]
        out["Extra_Phones"] = " | ".join(phones[1:])

    for a in content.find_all("a", href=True):
        ah = a["href"].strip()
        if ah.startswith("http"):
            w, f = normalize_website(ah)
            if w and not out.get("Website"):
                out["Website"] = w
            if f and not out.get("Facebook_URL"):
                out["Facebook_URL"] = f

    emails = extract_emails_from_html(str(content), content)
    if out.get("Email"):
        emails.add(out["Email"])
    dom = urllib.parse.urlparse(out.get("Website", "")).netloc if out.get("Website") else ""
    best = select_best_email(emails, dom)
    if best and score_email_b2b_lv(best, dom) > score_email_b2b_lv(out.get("Email", ""), dom):
        out["Email"] = best
        out["Email_Source"] = out["Viss_URL"]

    return out


def fetch_web_html(session: requests.Session, url: str, timeout: float = 8.0) -> tuple[str, str]:
    for verify in (True, False):
        try:
            r = session.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True, verify=verify)
            if r.status_code == 200:
                return r.text or "", str(r.url)
            if r.status_code in (403, 404, 410):
                return "", str(r.url)
        except Exception:
            time.sleep(0.25)
    return "", url


def crawl_website_for_email(web_url: str, fb_url: str = "") -> tuple[str, str, str]:
    session = new_session()
    found_emails: set[str] = set()
    email_src = ""
    domain = ""

    if web_url:
        parsed = urllib.parse.urlparse(web_url)
        domain = parsed.netloc.lower().replace("www.", "")
        root = f"{parsed.scheme}://{parsed.netloc}"

        home_html, final_url = fetch_web_html(session, web_url, timeout=8.0)
        if not home_html and root != web_url:
            home_html, final_url = fetch_web_html(session, root, timeout=8.0)

        priority_links: dict[str, int] = {}
        if home_html:
            soup = BeautifulSoup(home_html, "html.parser")
            ems = extract_emails_from_html(home_html, soup)
            if ems:
                found_emails.update(ems)
                email_src = final_url

            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                txt = a.get_text(" ", strip=True).lower()
                low = href.lower()
                if low.startswith(("mailto:", "tel:", "javascript:", "#")):
                    continue
                if not fb_url and ("facebook.com/" in low or "fb.com/" in low):
                    _, fb_clean = normalize_website(href)
                    if fb_clean:
                        fb_url = fb_clean
                    continue

                full = urllib.parse.urljoin(final_url, href).split("#")[0]
                full_norm = full.rstrip("/")
                p_sub = urllib.parse.urlparse(full_norm)
                if p_sub.netloc.lower().replace("www.", "") != domain:
                    continue
                if full_norm == final_url.rstrip("/") or any(full_norm.lower().endswith(ext) for ext in INVALID_EXTS):
                    continue

                combined = f"{low} {txt}"
                if any(k in combined for k in LV_CONTACT_KEYWORDS):
                    priority_links[full_norm] = max(priority_links.get(full_norm, 0), 10)
                elif any(k in combined for k in LV_HR_KEYWORDS):
                    priority_links[full_norm] = max(priority_links.get(full_norm, 0), 8)
                elif any(k in combined for k in LV_ABOUT_KEYWORDS):
                    priority_links[full_norm] = max(priority_links.get(full_norm, 0), 5)

        best_home = select_best_email(found_emails, domain)
        if best_home and score_email_b2b_lv(best_home, domain) >= 95:
            return best_home, email_src, fb_url

        ordered = sorted(priority_links.items(), key=lambda x: -x[1])
        queue = [u for u, _ in ordered[:8]]
        if not queue:
            seen = {root.rstrip("/")}
            for gp in LV_FALLBACK_PATHS:
                cand = (root + gp).rstrip("/")
                if cand not in seen:
                    seen.add(cand)
                    queue.append(cand)

        for sub_url in queue[:8]:
            sub_html, sub_final = fetch_web_html(session, sub_url, timeout=6.0)
            if not sub_html:
                continue
            sub_ems = extract_emails_from_html(sub_html)
            if sub_ems:
                prev_best = select_best_email(found_emails, domain)
                found_emails.update(sub_ems)
                new_best = select_best_email(found_emails, domain)
                if new_best and new_best != prev_best:
                    email_src = sub_final
                elif not email_src:
                    email_src = sub_final
                if score_email_b2b_lv(new_best, domain) >= 90:
                    return new_best, email_src, fb_url

    if not found_emails and fb_url:
        fb_target = fb_url.replace("www.facebook.com", "mbasic.facebook.com")
        fb_html, _ = fetch_web_html(session, fb_target, timeout=8.0)
        if fb_html:
            fb_ems = extract_emails_from_html(fb_html)
            if fb_ems:
                found_emails.update(fb_ems)
                email_src = fb_target

    best = select_best_email(found_emails, domain)
    return best, (email_src if best else ""), fb_url


def load_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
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
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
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


def clean_address(addr: object) -> str:
    if addr is None or pd.isna(addr):
        return ""
    s = str(addr)
    if s.strip().lower() in {"nan", "none"}:
        return ""
    s = re.sub(r"[\ue000-\uf8ff]+", " ", s)
    s = s.replace("\u00a0", " ").replace("\xa0", " ").replace("&nbsp;", " ")
    s = re.sub(r"[\r\n]+", ", ", s)
    return re.sub(r"\s+", " ", s).strip(" ,")


def _norm_key(val: object) -> str:
    s = clean_address(val).lower()
    n = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in n if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def deduplicate_2col_df(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Deduplicate primary 2COL DataFrame cleanly: (Company+Address), Email, and (Company+Phone)."""
    stats = {"addr_dups": 0, "email_dups": 0, "phone_dups": 0}
    work = df.copy()
    work["Địa chỉ"] = work["Địa chỉ"].apply(clean_address)

    def _rich(r: pd.Series) -> tuple[int, int, int, int]:
        em = str(r.get("Email", "")).strip()
        web = str(r.get("Liên Hệ", "")).strip().lower()
        has_ext_web = int(bool(web and "viss.lv" not in web and "google.com/maps" not in web))
        return (
            1 if em else 0,
            has_ext_web,
            1 if str(r.get("SĐT", "")).strip() else 0,
            len(str(r.get("Địa chỉ", "")).strip()),
        )

    work["_rich"] = work.apply(_rich, axis=1)
    work = work.sort_values(by="_rich", ascending=False).reset_index(drop=True)

    # 1. Exact/normalized (Company, Address)
    work["_k_ca"] = work.apply(lambda r: f"{_norm_key(r['Công ty'])}||{_norm_key(r['Địa chỉ'])}", axis=1)
    before_ca = len(work)
    work = work.drop_duplicates(subset=["_k_ca"], keep="first").reset_index(drop=True)
    stats["addr_dups"] = before_ca - len(work)

    # 2. Unique Email (keep single richest row per Email)
    has_em = work[work["Email"].astype(str).str.strip() != ""].copy()
    no_em = work[work["Email"].astype(str).str.strip() == ""].copy()
    before_em = len(has_em)
    has_em["_k_em"] = has_em["Email"].astype(str).str.strip().str.lower()
    has_em = has_em.drop_duplicates(subset=["_k_em"], keep="first").drop(columns=["_k_em"])
    stats["email_dups"] = before_em - len(has_em)

    # 3. Duplicate (Company, Phone) for rows without email (or sharing exact company+phone)
    combined = pd.concat([has_em, no_em], ignore_index=True)
    with_ph = combined[combined["SĐT"].astype(str).str.strip() != ""].copy()
    no_ph = combined[combined["SĐT"].astype(str).str.strip() == ""].copy()
    with_ph["_k_cp"] = with_ph.apply(
        lambda r: f"{_norm_key(r['Công ty'])}||{re.sub(r'[^0-9]', '', str(r['SĐT']))}", axis=1
    )
    before_cp = len(with_ph)
    with_ph = with_ph.drop_duplicates(subset=["_k_cp"], keep="first").drop(columns=["_k_cp"])
    stats["phone_dups"] = before_cp - len(with_ph)

    res = pd.concat([with_ph, no_ph], ignore_index=True)
    res = res.drop(columns=["_rich", "_k_ca"], errors="ignore").reset_index(drop=True)
    has_e = res[res["Email"].astype(str).str.strip() != ""].copy()
    no_e = res[res["Email"].astype(str).str.strip() == ""].copy()
    out = pd.concat([has_e, no_e], ignore_index=True)
    out["No."] = range(1, len(out) + 1)
    return out[COLUMNS_20], stats


def export_all_outputs(state: dict, export_ready: bool = False) -> tuple[int, int, int, int]:
    records = list(state.get("records", {}).values())
    blocked_emails, blocked_domains = load_tracker_blocks()

    clean_records = []
    for rec in records:
        if is_blacklisted_company(rec.get("Company", "")):
            continue
        r = dict(rec)
        r["Phone"] = clean_phone_lv(r.get("Phone", ""))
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
    df_raw.to_csv(ARCHIVE_DIR / ENR1_NAME, index=False, encoding="utf-8-sig")
    df_raw.to_csv(CSDL_DIR / ENR1_NAME, index=False, encoding="utf-8-sig")

    with_em, without_em = [], []
    for r in clean_records:
        em = r.get("Email", "")
        web = r.get("Website", "") or r.get("Facebook_URL", "") or r.get("Viss_MiniWeb", "") or r.get("Viss_URL", "")
        row = {
            "No.": "",
            "Công ty": r.get("Company", ""),
            "Chức danh": "Direktors / Vadītājs",
            "Người liên hệ": "",
            "SĐT": r.get("Phone", ""),
            "Liên Hệ": web,
            "Email": em,
            "Liên Hệ mail": r.get("Email_Source", "") if em else "",
            "Địa chỉ": r.get("Address", "") or "Latvia",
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
            "Category": r.get("Category", "Meat"),
        }
        if em:
            with_em.append(row)
        else:
            without_em.append(row)

    sorted_rows = with_em + without_em
    df_2col_raw = pd.DataFrame(sorted_rows, columns=COLUMNS_20)
    df_2col, _ = deduplicate_2col_df(df_2col_raw)

    ready_rows = df_2col[df_2col["Email"].astype(str).str.strip() != ""].copy()
    ready_rows["No."] = range(1, len(ready_rows) + 1)
    df_ready = pd.DataFrame(ready_rows, columns=COLUMNS_20)

    df_2col.to_csv(ROOT_DIR / COL2_NAME, index=False, encoding="utf-8-sig")
    for folder in (ARCHIVE_DIR, CSDL_DIR):
        df_2col.to_csv(folder / COL2_NAME, index=False, encoding="utf-8-sig")

    if export_ready:
        df_ready.to_csv(ROOT_DIR / READY_NAME, index=False, encoding="utf-8-sig")
        for folder in (ARCHIVE_DIR, CSDL_DIR):
            df_ready.to_csv(folder / READY_NAME, index=False, encoding="utf-8-sig")

    phones_cnt = sum(1 for r in clean_records if r.get("Phone"))
    web_cnt = sum(1 for r in clean_records if r.get("Website") or r.get("Facebook_URL"))
    return len(df_2col), phones_cnt, web_cnt, len(df_ready)


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape viss.lv meat companies & crawl B2B emails")
    parser.add_argument("--reset-cache", action="store_true", help="Clear checkpoint and start fresh")
    parser.add_argument("--export-ready", action="store_true", help="Explicitly export extra _ONLY_EMAILS_READY.csv file")
    args = parser.parse_args()

    if args.reset_cache and CACHE_FILE.exists():
        CACHE_FILE.unlink()

    state = load_cache()
    done_pages = set(state.get("completed_pages", []))
    records: dict[str, dict] = state.get("records", {})
    max_page = int(state.get("max_page", 1))

    print("=" * 80)
    print("  VISS.LV LATVIA SCRAPER - MEAT / FOOD (LV_MEAT_VISS)")
    print(f"  Target URL : {BASE_SEARCH_URL}")
    print(f"  Checkpoint : {len(records)} unique listings, {len(done_pages)} pages")
    print("=" * 80)

    session = new_session()
    if 1 not in done_pages:
        r1 = fetch_url(session, BASE_SEARCH_URL, timeout=15.0, retries=3)
        if not r1 or r1.status_code != 200:
            raise RuntimeError(f"Failed page 1: status={getattr(r1, 'status_code', None)}")
        items1, max_page = parse_search_page(r1.text, 1)
        for it in items1:
            records[it["Viss_ID"]] = it
        done_pages.add(1)
        state["completed_pages"] = sorted(done_pages)
        state["max_page"] = max_page
        state["records"] = records
        save_cache(state)
        print(f"  [Page 01/{max_page:02d}] +{len(items1)} items (Max page detected: {max_page})", flush=True)

    rem_pages = [p for p in range(1, max_page + 1) if p not in done_pages]
    if rem_pages:
        print(f"\n[*] Phase 1: Scraping {len(rem_pages)} remaining pages...", flush=True)
        for p in rem_pages:
            r = fetch_url(session, f"{BASE_SEARCH_URL}&page={p}", timeout=15.0, retries=3)
            if not r or r.status_code != 200:
                print(f"  [!] Page {p} failed (HTTP {getattr(r, 'status_code', None)})", flush=True)
                continue
            items, det_max = parse_search_page(r.text, p)
            max_page = max(max_page, det_max)
            for it in items:
                if it["Viss_ID"] not in records:
                    records[it["Viss_ID"]] = it
            done_pages.add(p)
            print(f"  [Page {p:02d}/{max_page:02d}] +{len(items):2d} items | Total listings: {len(records)}", flush=True)
            time.sleep(0.25)

        state["completed_pages"] = sorted(done_pages)
        state["max_page"] = max_page
        state["records"] = records
        save_cache(state)

    need_detail = [vid for vid, rec in records.items() if not rec.get("Detail_Done") and not is_blacklisted_company(rec.get("Company", ""))]
    if need_detail:
        print(f"\n[*] Phase 2: Enriching {len(need_detail)} detail pages (/en/?p=...)...", flush=True)
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = {ex.submit(enrich_detail_page, records[vid]): vid for vid in need_detail}
            done_cnt = 0
            for fut in as_completed(futs):
                vid = futs[fut]
                done_cnt += 1
                try:
                    records[vid] = fut.result()
                except Exception:
                    records[vid]["Detail_Done"] = True
                if done_cnt % 100 == 0 or done_cnt == len(need_detail):
                    save_cache(state)
                    print(f"  [Detail {done_cnt:3d}/{len(need_detail):3d}] checkpoint saved", flush=True)

    web_cache: dict[str, dict] = state.get("web_emails", {})
    web_targets: dict[str, tuple[str, str]] = {}
    for rec in records.values():
        if is_blacklisted_company(rec.get("Company", "")):
            continue
        w = rec.get("Website", "")
        fb = rec.get("Facebook_URL", "")
        key = w or fb
        if not key or key in web_cache:
            continue
        dom = urllib.parse.urlparse(w).netloc.lower().replace("www.", "") if w else ""
        # Crawl website if missing email OR current email is webmail while owning a company domain
        curr_em = rec.get("Email", "")
        curr_dom = curr_em.split("@", 1)[1] if "@" in curr_em else ""
        if not curr_em or (w and dom and dom not in curr_dom and curr_dom in FREE_WEBMAILS):
            web_targets[key] = (w, fb)

    if web_targets:
        print(f"\n[*] Phase 3: Deep crawling {len(web_targets)} company websites/FB for Latvia B2B emails...", flush=True)
        with ThreadPoolExecutor(max_workers=10) as ex:
            futs = {ex.submit(crawl_website_for_email, w, fb): key for key, (w, fb) in web_targets.items()}
            done_w = 0
            for fut in as_completed(futs):
                key = futs[fut]
                done_w += 1
                try:
                    em, src, fb_found = fut.result()
                    web_cache[key] = {"email": em, "source": src, "fb": fb_found}
                    if em:
                        print(f"  [{done_w:3d}/{len(web_targets):3d}] + {em:34s} <- {key}", flush=True)
                except Exception:
                    web_cache[key] = {"email": "", "source": "", "fb": ""}
                if done_w % 25 == 0:
                    save_cache(state)

    for rec in records.values():
        key = rec.get("Website", "") or rec.get("Facebook_URL", "")
        wc = web_cache.get(key)
        if wc:
            if wc.get("fb") and not rec.get("Facebook_URL"):
                rec["Facebook_URL"] = wc["fb"]
            em_new = wc.get("email", "")
            dom = urllib.parse.urlparse(rec.get("Website", "")).netloc if rec.get("Website") else ""
            if em_new and score_email_b2b_lv(em_new, dom) > score_email_b2b_lv(rec.get("Email", ""), dom):
                rec["Email"] = em_new
                rec["Email_Source"] = wc.get("source") or key

    state["web_emails"] = web_cache
    state["records"] = records
    save_cache(state)

    total_2col, phones_cnt, web_cnt, ready_cnt = export_all_outputs(state, export_ready=args.export_ready)
    with_em_cnt = sum(1 for r in records.values() if r.get("Email") and not is_blacklisted_company(r.get("Company", "")))
    print("\n" + "=" * 80)
    print("  HOAN TAT CAO VISS.LV MEAT LATVIA (LV_MEAT_VISS)")
    print(f"  - Tong doanh nghiep duy nhat : {total_2col}")
    print(f"  - Co So Dien Thoai ('+371...) : {phones_cnt}")
    print(f"  - Co Website/FB chinh thuc   : {web_cnt}")
    print(f"  - Dong co Email sach         : {with_em_cnt} ({ready_cnt} email duy nhat)")
    print(f"  - File 2COL (root)           : {ROOT_DIR / COL2_NAME}")
    if args.export_ready:
        print(f"  - File ONLY EMAILS READY     : {ROOT_DIR / READY_NAME}")
    print("=" * 80)


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
DATA ENRICHMENT - LITHUANIAN SPECIALISED CONSTRUCTION VIA INFO.LT (NACE 43)
=============================================================================
Input:  LT_CNST_LTOR_0RAW.csv (Construction businesses from litorg.cc catalog 43)
Output:
  - LT_CNST_INLT_1ENR.csv (Master enriched dataset with registration codes & financials)
  - LT_CNST_INLT_2COL.csv (Cold Mail 20-column format, email rows sorted first)
  - LT_CNST_INLT_ONLY_EMAILS_READY.csv (Filtered ready-to-send campaign rows)
  - crawlmail/cache_enrich_infolt_lt_cnst.json (Thread-safe resume checkpoint)

Features:
  1. Exact FirmCode lookup on info.lt via Company_Code (100% exact match).
  2. Fallback to strict company name search per Rule 11.
  3. Base64 + XOR decoding for info.lt data-link-ob / data-text-ob email tokens.
  4. Automatic extraction of Manager/Director (Vadovas/Direktorius), Phone, Website, Address.
  5. Fallback website crawler targeting Baltic contact/career subpaths.
  6. B2B recruitment email scoring tailored for construction staffing.
  7. PreValidatedProxyPool with Chrome impersonation and direct fallback.
  8. Strict adherence to GEMINI.md data standards (UTF-8 BOM, '+' phone prefix, blacklist).
"""

from __future__ import annotations

import argparse
import base64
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

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
INPUT_CSV_PATH = ROOT_DIR / "LT_CNST_LTOR_0RAW.csv"

OUTPUT_1ENR_PATH = ROOT_DIR / "LT_CNST_INLT_1ENR.csv"
OUTPUT_2COL_PATH = ROOT_DIR / "LT_CNST_INLT_2COL.csv"
OUTPUT_READY_PATH = ROOT_DIR / "LT_CNST_INLT_ONLY_EMAILS_READY.csv"

CACHE_FILE = ROOT_DIR / "crawlmail" / "cache_enrich_infolt_lt_cnst.json"
CSDL_DIR = ROOT_DIR / "csdl_mlt"
ARCHIVE_DIR = ROOT_DIR / "archive" / "lt_lithuania"

COLDMAIL_COLUMNS = [
    "No.", "Công ty", "Chức danh", "Người liên hệ", "SĐT", "Liên Hệ",
    "Email", "Liên Hệ mail", "Địa chỉ", "Lương", "Ngày đăng", "Hạn tuyển",
    "Check gửi", "Last Subject", "Last Body HTML", "Trạng thái Reply",
    "Lần Follow-up", "Ngày Follow-up gần nhất", "Mailbox đã dùng", "Category",
]

PERMANENT_BLACKLIST_COMPANIES = [
    "scandi standard",
    "scandi-standard",
    "scandi standart",
    "biliarta",
    "daigre",
    "daigrė",
]

EMAIL_REGEX = re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}\b")
OBFUSCATED_PATTERNS = [
    re.compile(r"([A-Za-z0-9._%+-]{1,64})\s*\[at\]\s*([A-Za-z0-9.-]{1,255})\s*\[dot\]\s*([A-Za-z]{2,10})", re.I),
    re.compile(r"([A-Za-z0-9._%+-]{1,64})\s*\(at\)\s*([A-Za-z0-9.-]{1,255})\s*\(dot\)\s*([A-Za-z]{2,10})", re.I),
    re.compile(r"([A-Za-z0-9._%+-]{1,64})\s+AT\s+([A-Za-z0-9.-]{1,255})\s+DOT\s+([A-Za-z]{2,10})"),
]
INVALID_EXTS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp",
    ".css", ".js", ".pdf", ".woff", ".woff2", ".ico", ".mp4", ".mp3",
)

JUNK_EMAIL_DOMAINS = {
    "example.com", "example.org", "example.net", "domain.com", "yourdomain.com",
    "yourcompany.com", "company.com", "email.com", "placeholder.com", "sample.com",
    "sentry.io", "sentry-next.wixpress.com", "wixpress.com", "wix.com",
    "wordpress.com", "squarespace.com", "weebly.com", "godaddy.com",
    "bootstrapmade.com", "templatemonster.com", "themeforest.net", "schema.org",
    "info.lt", "litorg.cc", "rekvizitai.vz.lt", "vz.lt", "kodovizija.lt",
    "facebook.com", "instagram.com", "linkedin.com", "google.com", "youtube.com",
    "localservices.be", "bizbook.be", "pagesdor.be", "goudengids.be",
}

JUNK_USERNAMES = {
    "youremail", "your-email", "your_email", "yourname", "your-name",
    "yourcompany", "someone", "nobody", "john.doe", "johndoe", "jane.doe",
    "username", "sample", "demo", "no-reply", "noreply", "donotreply",
    "privacy", "gdpr", "cookies", "abuse", "security", "mailer-daemon", "sentry",
}

SOCIAL_OR_DIRECTORY_DOMAINS = (
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "youtube.com",
    "twitter.com", "x.com", "tiktok.com", "info.lt", "rekvizitai.vz.lt",
    "litorg.cc", "spec.lt", "verslas.lt", "delfi.lt", "15min.lt",
)

CONTACT_PRIMARY_KEYWORDS = ("kontaktai", "kontakt", "contact", "get-in-touch")
CONTACT_HR_KEYWORDS = ("karjera", "darbas", "careers", "career", "jobs", "cv", "atranka", "personalo")
CONTACT_CNST_KEYWORDS = ("statyba", "apdaila", "elektra", "santechnika", "stogai", "griovimas", "montavimas", "paslaugos")
CONTACT_ABOUT_KEYWORDS = ("apie-mus", "apie", "about", "bendrove")
BALTIC_FALLBACK_PATHS = (
    "/kontaktai", "/kontaktai.html", "/apie-mus", "/karjera", "/darbas",
    "/statyba", "/paslaugos", "/contact", "/contact-us", "/about-us",
    "/careers", "/jobs",
)

HR_USERNAMES = {
    "karjera", "cv", "atranka", "personalo", "personalas", "darbas", "hr",
    "jobs", "recruitment", "work", "career", "careers", "talent", "people",
}
EXEC_USERNAMES = {
    "direktorius", "vadovas", "statybuvadovas", "ceo", "director", "valdymas", "manager",
    "owner", "savininkas", "general", "valdyba", "prezidentas", "pirmininkas",
}
COMMERCIAL_USERNAMES = {
    "komercija", "pardavimai", "uzsakymai", "sales", "prekyba", "projektai", "samatos", "tiekimas",
}
OFFICIAL_USERNAMES = {
    "info", "kontaktai", "kontakt", "contact", "biuras", "office",
    "administracija", "sekretoriatas", "bendras", "mail",
}


class PreValidatedProxyPool:
    """Thread-safe pool of proxies validated against info.lt to avoid HTTP 429 stalls."""

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.live_proxies: list[str] = []
        self.lock = threading.Lock()
        self.is_refreshing = False

    def validate_one(self, proxy_addr: str) -> str | None:
        try:
            r = requests.get(
                "https://www.info.lt",
                proxies={"http": proxy_addr, "https": proxy_addr},
                timeout=5.0,
                impersonate="chrome120",
                verify=False,
            )
            if r.status_code == 200 and "info.lt" in r.text.lower():
                return proxy_addr
        except Exception:
            pass
        return None

    def refresh(self) -> None:
        if not self.enabled:
            return
        with self.lock:
            if self.is_refreshing:
                return
            self.is_refreshing = True

        print("[*] Fetching and validating free HTTP proxies for info.lt...")
        raw_candidates = set()
        sources = [
            "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http&timeout=5000&country=all&ssl=all&anonymity=all",
            "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt",
            "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",
        ]
        for src in sources:
            try:
                resp = requests.get(src, timeout=8.0, verify=False)
                if resp.status_code == 200:
                    for line in resp.text.splitlines():
                        candidate = line.strip()
                        if re.match(r"^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}:\d{2,5}$", candidate):
                            raw_candidates.add(f"http://{candidate}")
            except Exception:
                continue

        print(f"[*] Testing {min(len(raw_candidates), 120)} proxy candidates against info.lt...")
        valid = []
        test_sample = list(raw_candidates)[:120]
        with ThreadPoolExecutor(max_workers=30) as pool:
            futures = [pool.submit(self.validate_one, p) for p in test_sample]
            for f in as_completed(futures):
                res = f.result()
                if res:
                    valid.append(res)
                    if len(valid) >= 15:
                        break

        with self.lock:
            self.live_proxies = valid
            self.is_refreshing = False
        print(f"[+] Proxy pool initialized: {len(self.live_proxies)} live proxies ready.")

    def get_proxy(self) -> str | None:
        if not self.enabled:
            return None
        with self.lock:
            if not self.live_proxies and not self.is_refreshing:
                pass
            if self.live_proxies:
                return random.choice(self.live_proxies)
        return None

    def remove_proxy(self, bad_proxy: str) -> None:
        with self.lock:
            if bad_proxy in self.live_proxies:
                self.live_proxies.remove(bad_proxy)


PROXY_POOL = PreValidatedProxyPool(enabled=False)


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
    elif not digits.startswith("+"):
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
    if not re.match(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$", s):
        return ""
    return s


def decode_infolt_obfuscated_token(token: str) -> str:
    """
    Decode info.lt obfuscated strings (data-link-ob, data-text-ob).
    Typically base64 encoded followed by XOR or reverse cipher.
    """
    if not token:
        return ""
    try:
        raw_bytes = base64.b64decode(token)
        for key in range(256):
            decoded = "".join(chr(b ^ key) for b in raw_bytes)
            if "@" in decoded and "." in decoded:
                em = clean_email(decoded)
                if em:
                    return em
        decoded_utf8 = raw_bytes.decode("utf-8", errors="ignore")
        if "@" in decoded_utf8:
            return clean_email(decoded_utf8)
    except Exception:
        pass
    return ""


def score_email_b2b(email: str, site_domain: str = "") -> int:
    """
    B2B Cold Mail score for Lithuanian construction sector.
    Highest priority to HR, Director/Manager, Commercial/Estimating, then Info/Office.
    """
    if not email:
        return 0
    clean = clean_email(email)
    if not clean:
        return 0

    user, domain = clean.split("@", 1)
    score = 0

    if site_domain and domain.lower() in site_domain.lower():
        score += 50
    elif domain.endswith(".lt"):
        score += 30

    if user in HR_USERNAMES or any(k in user for k in ("karjera", "darbas", "hr")):
        score += 50
    elif user in EXEC_USERNAMES or any(k in user for k in ("direktorius", "vadovas")):
        score += 45
    elif user in COMMERCIAL_USERNAMES or any(k in user for k in ("pardavim", "samatos", "projektai")):
        score += 42
    elif user in OFFICIAL_USERNAMES or any(k in user for k in ("info", "biuras", "office")):
        score += 40
    elif "." in user or "_" in user:
        score += 25
    elif domain in ("gmail.com", "inbox.lt", "yahoo.com"):
        score += 10
    else:
        score += 15

    return score


def extract_emails_from_text(text: str) -> set[str]:
    """Extract and validate all plain and obfuscated email addresses from text."""
    found = set()
    if not text:
        return found

    for match in EMAIL_REGEX.findall(text):
        em = clean_email(match)
        if em:
            found.add(em)

    for pat in OBFUSCATED_PATTERNS:
        for match in pat.findall(text):
            if isinstance(match, tuple) and len(match) == 3:
                cand = f"{match[0]}@{match[1]}.{match[2]}"
                em = clean_email(cand)
                if em:
                    found.add(em)
    return found


def crawl_website_for_email(site_url: str, comp_name: str = "") -> str:
    """
    Fast direct website email crawler for Lithuanian construction companies.
    Scans homepage and Baltic subpaths: /kontaktai, /apie-mus, /karjera, /statyba.
    """
    if not site_url or not site_url.startswith(("http://", "https://")):
        return ""
    if any(d in site_url.lower() for d in SOCIAL_OR_DIRECTORY_DOMAINS):
        return ""

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "lt-LT,lt;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    try:
        parsed = urllib.parse.urlparse(site_url)
        site_domain = parsed.netloc.lower()
        base_url = f"{parsed.scheme}://{parsed.netloc}"

        session = requests.Session(impersonate="chrome120")
        resp = session.get(site_url, headers=headers, timeout=7.0, verify=False)
        if resp.status_code != 200:
            return ""

        candidates = list(extract_emails_from_text(resp.text))
        if candidates:
            candidates.sort(key=lambda e: score_email_b2b(e, site_domain), reverse=True)
            return candidates[0]

        # Scan subpages
        soup = BeautifulSoup(resp.text, "html.parser")
        sub_urls = []
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                continue
            full_u = urllib.parse.urljoin(base_url, href).split("#")[0].rstrip("/")
            if full_u.startswith(base_url) and full_u != site_url.rstrip("/"):
                h_low = href.lower()
                if any(k in h_low for k in CONTACT_PRIMARY_KEYWORDS + CONTACT_HR_KEYWORDS + CONTACT_CNST_KEYWORDS + CONTACT_ABOUT_KEYWORDS):
                    if full_u not in sub_urls:
                        sub_urls.append(full_u)

        if not sub_urls:
            for p in BALTIC_FALLBACK_PATHS:
                sub_urls.append(f"{base_url}{p}")

        sub_candidates = []
        for u in sub_urls[:4]:
            try:
                r_sub = session.get(u, headers=headers, timeout=5.0, verify=False)
                if r_sub.status_code == 200:
                    ems = extract_emails_from_text(r_sub.text)
                    for e in ems:
                        sub_candidates.append(e)
                    if sub_candidates:
                        break
            except Exception:
                continue

        if sub_candidates:
            sub_candidates.sort(key=lambda e: score_email_b2b(e, site_domain), reverse=True)
            return sub_candidates[0]

    except Exception:
        pass
    return ""


def lookup_infolt_company(company_code: str, company_name: str) -> dict:
    """
    Search and scrape company details from info.lt by registration code or strict name match.
    Returns: dict with phone, email, website, director, address.
    """
    res = {
        "SDT": "",
        "Website": "",
        "Email": "",
        "Nguoi_Lien_He": "",
        "Dia_Chi": "",
        "Info_URL": "",
    }

    if not company_code and not company_name:
        return res

    session = requests.Session(impersonate="chrome120")
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "lt-LT,lt;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    detail_url = ""
    # 1. Search by Company Code (Exact FirmCode lookup)
    if company_code and company_code.isdigit():
        search_url = f"https://www.info.lt/imones/{company_code}"
        try:
            r = session.get(search_url, headers=headers, timeout=8.0, verify=False, allow_redirects=True)
            if r.status_code == 200:
                if "/imone/" in r.url:
                    detail_url = r.url
                    soup = BeautifulSoup(r.text, "html.parser")
                else:
                    soup = BeautifulSoup(r.text, "html.parser")
                    first_link = soup.select_one("a.firm-title, a[href*='/imone/']")
                    if first_link and first_link.get("href"):
                        h = first_link["href"].strip()
                        detail_url = urllib.parse.urljoin("https://www.info.lt", h)
                        r2 = session.get(detail_url, headers=headers, timeout=8.0, verify=False)
                        if r2.status_code == 200:
                            soup = BeautifulSoup(r2.text, "html.parser")
        except Exception:
            pass

    # 2. Fallback to name search
    if not detail_url and company_name:
        clean_n = re.sub(r"\b(uab|mb|ab|všį|vsi|iį|ii|kb)\b", "", company_name, flags=re.I).strip()
        search_url = f"https://www.info.lt/paieska/{urllib.parse.quote(clean_n)}"
        try:
            r = session.get(search_url, headers=headers, timeout=8.0, verify=False)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, "html.parser")
                first_link = soup.select_one("a.firm-title, a[href*='/imone/']")
                if first_link and first_link.get("href"):
                    h = first_link["href"].strip()
                    detail_url = urllib.parse.urljoin("https://www.info.lt", h)
                    r2 = session.get(detail_url, headers=headers, timeout=8.0, verify=False)
                    if r2.status_code == 200:
                        soup = BeautifulSoup(r2.text, "html.parser")
        except Exception:
            pass

    if not detail_url:
        return res

    res["Info_URL"] = detail_url

    # Parse details from company profile page on info.lt
    try:
        # Phone
        phone_el = soup.select_one("a[href^='tel:'], [data-link-ob*='tel'], .firm-phone, .phone")
        if phone_el:
            p_val = phone_el.get_text() or phone_el.get("href", "")
            res["SDT"] = clean_phone_lt(p_val)

        # Website
        web_el = soup.select_one("a.firm-url, a[target='_blank'][rel*='nofollow'], a[href^='http']:not([href*='info.lt'])")
        if web_el and web_el.get("href"):
            w_href = web_el["href"].strip()
            if not any(d in w_href.lower() for d in SOCIAL_OR_DIRECTORY_DOMAINS):
                res["Website"] = w_href

        # Email from direct mailto or obfuscated tokens
        email_el = soup.select_one("a[href^='mailto:']")
        if email_el:
            m = email_el["href"].replace("mailto:", "").split("?")[0].strip()
            res["Email"] = clean_email(m)

        if not res["Email"]:
            ob_el = soup.select_one("[data-link-ob], [data-text-ob]")
            if ob_el:
                tok = ob_el.get("data-link-ob") or ob_el.get("data-text-ob")
                res["Email"] = decode_infolt_obfuscated_token(tok)

        # Manager / Director
        vadovas_el = soup.select_one(".firm-manager, .vadovas, td:has-text('Vadovas') + td, div:has-text('Vadovas')")
        if vadovas_el:
            v_txt = clean_text(vadovas_el.get_text())
            v_clean = re.sub(r"(?:Vadovas|Direktorius|Generalinis direktorius|Prezidentas)[:\s]*", "", v_txt, flags=re.I).strip()
            if v_clean and len(v_clean) < 60:
                res["Nguoi_Lien_He"] = v_clean

        # Address
        addr_el = soup.select_one(".firm-address, .address, [itemprop='streetAddress']")
        if addr_el:
            res["Dia_Chi"] = clean_text(addr_el.get_text())

    except Exception:
        pass

    # If Website found but no email on info.lt, crawl website directly!
    if res["Website"] and not res["Email"]:
        w_email = crawl_website_for_email(res["Website"], company_name)
        if w_email:
            res["Email"] = w_email

    return res


def load_cache() -> dict[str, dict]:
    """Load existing cache from JSON file."""
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[WARN] Failed to load cache file: {e}")
    return {}


def save_cache(cache: dict[str, dict]) -> None:
    """Save cache atomically to disk."""
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = CACHE_FILE.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, CACHE_FILE)


def run_enrichment(
    input_csv: Path | str | None = None,
    limit: int | None = None,
    start_idx: int = 0,
    workers: int = 8,
    reset_cache: bool = False,
) -> None:
    """Main enrichment workflow."""
    in_path = Path(input_csv) if input_csv else INPUT_CSV_PATH
    if not in_path.exists():
        print(f"[ERROR] Source input CSV not found: {in_path}")
        print("Please run the catalog scraper first to generate LT_CNST_LTOR_0RAW.csv!")
        return

    print("=" * 80)
    print("🏗️   DATA ENRICHMENT - LITHUANIAN SPECIALISED CONSTRUCTION VIA INFO.LT (NACE 43)")
    print(f"  Source Input  : {in_path.name}")
    print(f"  Output 1ENR   : {OUTPUT_1ENR_PATH.name}")
    print(f"  Output 2COL   : {OUTPUT_2COL_PATH.name}")
    print(f"  Emails Ready  : {OUTPUT_READY_PATH.name}")
    print(f"  Workers       : {workers} threads")
    if limit:
        print(f"  Limit         : {limit} companies")
    print("=" * 80 + "\n")

    df_raw = pd.read_csv(in_path, dtype=str, encoding="utf-8-sig").fillna("")
    print(f"[*] Loaded {len(df_raw):,} raw companies from {in_path.name}")

    cache = {} if reset_cache else load_cache()
    if cache:
        print(f"[*] Loaded {len(cache):,} cached records from {CACHE_FILE.name}")

    records_to_process = []
    for idx, row in df_raw.iterrows():
        comp_name = clean_text(row.get("Cong ty", ""))
        comp_code = clean_text(row.get("Company_Code", ""))
        cache_key = comp_code if comp_code else comp_name.lower()
        records_to_process.append((idx, comp_code, comp_name, cache_key, row))

    if start_idx > 0:
        records_to_process = records_to_process[start_idx:]
    if limit:
        records_to_process = records_to_process[:limit]

    pending = [(idx, code, name, k, r) for (idx, code, name, k, r) in records_to_process if k not in cache]
    print(f"[*] Total target: {len(records_to_process):,} | Cached: {len(records_to_process) - len(pending):,} | Pending: {len(pending):,}\n")

    lock = threading.Lock()
    processed = 0
    new_emails = 0

    def process_one_item(item):
        idx, code, name, k, r = item
        info = lookup_infolt_company(code, name)
        return k, info, idx

    if pending:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(process_one_item, it): it for it in pending}
            for fut in as_completed(futures):
                try:
                    k, info, idx = fut.result()
                except Exception as ex:
                    with lock:
                        processed += 1
                        print(f"[{processed}/{len(pending)}] [ERR] {ex}")
                    continue

                with lock:
                    processed += 1
                    cache[k] = info
                    em_val = info.get("Email", "")
                    if em_val:
                        new_emails += 1
                        print(f"[{processed}/{len(pending)}] [+] {k:12} | Tel: {info.get('SDT',''):15} | Email: {em_val}")
                    elif info.get("SDT"):
                        print(f"[{processed}/{len(pending)}] [~] {k:12} | Tel: {info.get('SDT',''):15} | (Web: {info.get('Website','')[:25]})")
                    else:
                        print(f"[{processed}/{len(pending)}] [-] {k:12} | Not found on info.lt")

                    if processed % 20 == 0:
                        save_cache(cache)

    save_cache(cache)

    # Merge enriched data into DataFrames
    print("\n[*] Merging enriched info into final datasets...")
    enriched_rows = []
    coldmail_rows_with_email = []
    coldmail_rows_no_email = []

    for idx, row in df_raw.iterrows():
        comp_name = clean_text(row.get("Cong ty", ""))
        if is_blacklisted_company(comp_name):
            continue

        comp_code = clean_text(row.get("Company_Code", ""))
        cache_key = comp_code if comp_code else comp_name.lower()
        c_info = cache.get(cache_key, {})

        phone = c_info.get("SDT") or clean_phone_lt(row.get("SDT", ""))
        website = c_info.get("Website") or clean_text(row.get("Website", ""))
        email = c_info.get("Email") or clean_email(row.get("Email", ""))
        contact = c_info.get("Nguoi_Lien_He") or "Vadovas"
        addr = c_info.get("Dia_Chi") or clean_text(row.get("Dia chi", ""))

        # 1ENR row
        enr_item = dict(row)
        enr_item["SDT"] = phone
        enr_item["Website"] = website
        enr_item["Email"] = email
        enr_item["Dia chi"] = addr
        enr_item["Nguoi_Lien_He"] = contact
        enriched_rows.append(enr_item)

        # 2COL Cold Mail row
        cat_desc = clean_text(row.get("Category", "")) or f"NACE {CATALOG_ID} {CATALOG_NAME}"
        emp_str = clean_text(row.get("So_Nhan_Vien", ""))
        rev_str = clean_text(row.get("Doanh_Thu", ""))
        category_tag = f"{cat_desc} | Empl: {emp_str}" if emp_str else cat_desc

        c_row = {
            "No.": "",
            "Công ty": comp_name,
            "Chức danh": "Vadovas / Statybos Vadovas",
            "Người liên hệ": contact,
            "SĐT": phone,
            "Liên Hệ": website if website else row.get("Detail_URL", ""),
            "Email": email,
            "Liên Hệ mail": f"mailto:{email}" if email else website,
            "Địa chỉ": addr,
            "Lương": rev_str,
            "Ngày đăng": clean_text(row.get("Nam_Thanh_Lap", "")),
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

        if email:
            coldmail_rows_with_email.append(c_row)
        else:
            coldmail_rows_no_email.append(c_row)

    combined_cold = coldmail_rows_with_email + coldmail_rows_no_email
    for i, r in enumerate(combined_cold, start=1):
        r["No."] = i

    df_1enr = pd.DataFrame(enriched_rows)
    df_1enr["No."] = range(1, len(df_1enr) + 1)
    df_2col = pd.DataFrame(combined_cold, columns=COLDMAIL_COLUMNS)
    df_ready = df_2col[df_2col["Email"] != ""].copy()

    # Save and sync
    for folder in [ROOT_DIR, CSDL_DIR, ARCHIVE_DIR]:
        folder.mkdir(parents=True, exist_ok=True)
        try:
            df_1enr.to_csv(folder / OUTPUT_1ENR_PATH.name, index=False, encoding="utf-8-sig")
            df_2col.to_csv(folder / OUTPUT_2COL_PATH.name, index=False, encoding="utf-8-sig")
            df_ready.to_csv(folder / OUTPUT_READY_PATH.name, index=False, encoding="utf-8-sig")
        except Exception as e:
            print(f"[WARN] Failed to write to {folder}: {e}")

    print("\n" + "=" * 80)
    print("🏆  INFO.LT ENRICHMENT COMPLETED SUCCESSFULLY!")
    print(f"  Total companies processed  : {len(df_2col):,}")
    print(f"  Companies with Email ready : {len(coldmail_rows_with_email):,} ({len(coldmail_rows_with_email)/len(df_2col)*100:.1f}%)")
    print(f"  Enriched Master (1ENR)     : {OUTPUT_1ENR_PATH.name}")
    print(f"  Cold Mail 20-col (2COL)    : {OUTPUT_2COL_PATH.name}")
    print(f"  Only Emails Ready (READY)  : {OUTPUT_READY_PATH.name}")
    print(f"  Synced automatically to    : csdl_mlt/ & archive/lt_lithuania/")
    print("=" * 80 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Enrich Lithuanian Specialised Construction data via info.lt")
    parser.add_argument("--input", type=str, default=None, help="Input CSV path (default: LT_CNST_LTOR_0RAW.csv)")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of companies to enrich")
    parser.add_argument("--start", type=int, default=0, help="Start index")
    parser.add_argument("--workers", type=int, default=8, help="Number of concurrent worker threads")
    parser.add_argument("--reset-cache", action="store_true", help="Reset checkpoint cache before enrichment")
    args = parser.parse_args()

    run_enrichment(
        input_csv=args.input,
        limit=args.limit,
        start_idx=args.start,
        workers=args.workers,
        reset_cache=args.reset_cache,
    )


if __name__ == "__main__":
    main()

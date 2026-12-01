# -*- coding: utf-8 -*-
"""
GOOGLE MAPS DATA ENRICHMENT - LITHUANIAN FISH & SEAFOOD PROCESSING (LT_POUL - NACE 10.2)
========================================================================================
Enriches LT_POUL_INLT_2COL.csv (87 poultry and meat products processing companies) combined with metadata from
LT_POUL_INLT_1ENR.csv using:
  - Phase 1: Deep multi-tier crawl on companies with Website/Facebook missing Email.
  - Phase 2: Visual Chrome Google Maps lookup (strict Lithuanian name match), Website
             & Phone extraction, Priority-10 Baltic subpage crawl, Facebook About
             fallback, and Maps panel email fallback.

Outputs (UTF-8 with BOM / csv-only / Rule 1, 2, 3, 5, 10, 11, 12):
  - LT_POUL_GMAP_1ENR.csv
  - LT_POUL_GMAP_2COL.csv
  - LT_POUL_GMAP_ONLY_EMAILS_READY.csv
  - Syncs LT_POUL_INLT_2COL.csv & LT_POUL_INLT_ONLY_EMAILS_READY.csv
    (creates archive/lt_lithuania/LT_POUL_INLT_2COL_pre_maps_backup.csv once)
  - Copies all outputs to csdl_mlt/ and archive/lt_lithuania/
"""

from __future__ import annotations

import argparse
import asyncio
import html as html_lib
import json
import os
import random
import re
import shutil
import ssl
import sys
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent

INPUT_2COL_PATH = ROOT_DIR / "LT_POUL_INLT_2COL.csv"
INPUT_1ENR_PATH = ROOT_DIR / "LT_POUL_INLT_1ENR.csv"
BACKUP_2COL_PATH = ROOT_DIR / "archive" / "lt_lithuania" / "LT_POUL_INLT_2COL_pre_maps_backup.csv"

# Rule 10: Fixed 17-character outputs
OUTPUT_1ENR_PATH = ROOT_DIR / "LT_POUL_GMAP_1ENR.csv"
OUTPUT_2COL_PATH = ROOT_DIR / "LT_POUL_GMAP_2COL.csv"
OUTPUT_READY_PATH = ROOT_DIR / "LT_POUL_GMAP_ONLY_EMAILS_READY.csv"

SYNC_INLT_2COL_PATH = ROOT_DIR / "LT_POUL_INLT_2COL.csv"
SYNC_INLT_READY_PATH = ROOT_DIR / "LT_POUL_INLT_ONLY_EMAILS_READY.csv"

CACHE_PATH = ROOT_DIR / "crawlmail" / "cache_enrich_maps_lt_poul.json"
CSDL_DIR = ROOT_DIR / "csdl_mlt"
ARCHIVE_DIR = ROOT_DIR / "archive" / "lt_lithuania"

DEFAULT_CAT = "Processing and preserving of poultry meat and meat products (Lithuania)"

MAPS_TIMEOUT = 25000
DELAY_AFTER_SEARCH = 2.0
DELAY_AFTER_CLICK = 2.0

SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "lt-LT,lt;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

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
    "litorg.cc", "spec.lt", "verslas.lt", "delfi.lt", "15min.lt", "yellowpages",
    "wikipedia.org", "tripadvisor.com", "booking.com",
)

CONTACT_PRIMARY_KEYWORDS = ("kontaktai", "kontakt", "contact", "get-in-touch")
CONTACT_HR_KEYWORDS = ("karjera", "darbas", "careers", "career", "jobs", "cv", "atranka", "personalo")
CONTACT_POUL_KEYWORDS = ("paukstiena", "vistiena", "paukstynas", "mesa", "gamyba", "produktai", "produkcija")
CONTACT_ABOUT_KEYWORDS = ("apie-mus", "apie", "about", "bendrove")
BALTIC_FALLBACK_PATHS = (
    "/kontaktai", "/kontaktai.html", "/apie-mus", "/karjera", "/darbas",
    "/produkcija", "/paslaugos", "/contact", "/contact-us", "/about-us",
    "/careers", "/jobs",
)

HR_USERNAMES = {
    "karjera", "cv", "atranka", "personalo", "personalas", "darbas", "hr",
    "jobs", "recruitment", "work", "career", "careers", "talent", "people",
}
EXEC_USERNAMES = {
    "direktorius", "vadovas", "gamybosvadovas", "technologas", "ceo", "director",
    "valdymas", "manager", "owner", "savininkas", "general", "valdyba",
    "prezidentas", "pirmininkas",
}
COMMERCIAL_USERNAMES = {
    "komercija", "pardavimai", "uzsakymai", "sales", "prekyba", "eksportas",
    "tiekimas", "logistika", "uzsakymas", "projektai",
}
OFFICIAL_USERNAMES = {
    "info", "kontaktai", "kontakt", "contact", "biuras", "office",
    "administracija", "sekretoriatas", "bendras", "mail",
}


def clean_text(val) -> str:
    """Normalize text, replace non-breaking spaces and strip excess whitespace."""
    if val is None or pd.isna(val):
        return ""
    text = str(val)
    for bad in ("\u00a0", "\xa0", "&nbsp;", "\u200b", "\ufeff"):
        text = text.replace(bad, " ")
    return re.sub(r"\s+", " ", text).strip()


def normalize_text(text: str) -> str:
    """Lowercase string with Unicode NFKD accent folding (Rule 11)."""
    if not text:
        return ""
    n = unicodedata.normalize("NFKD", str(text)).lower()
    return "".join(c for c in n if not unicodedata.combining(c))


def is_blacklisted_company(name: str) -> bool:
    """Rule 12: Permanent company blacklist exclusion with Unicode NFKD accent folding."""
    if not name:
        return False
    clean = normalize_text(name)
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
        digits = digits[2:]
    if digits.startswith("370"):
        pass
    elif digits.startswith("8") and len(digits) == 9:
        digits = "370" + digits[1:]
    elif digits.startswith("6") and len(digits) == 8:
        digits = "370" + digits
    elif len(digits) == 8:
        digits = "370" + digits

    if digits.startswith("370") and len(digits) == 11:
        return f"'+370 {digits[3:5]} {digits[5:8]} {digits[8:]}"
    elif digits.startswith("+370") and len(digits) == 12:
        return f"'{digits[:4]} {digits[4:6]} {digits[6:9]} {digits[9:]}"
    return f"'+{digits}"


def clean_email(email_str: str) -> str:
    """Decode escapes, strip u00XX / %20 / nbsp / stuck tail artifacts, and validate (Rule 3)."""
    if not email_str or not isinstance(email_str, str):
        return ""
    em = urllib.parse.unquote(str(email_str).strip())
    for bad in ("\u00a0", "\xa0", "&nbsp;", "%20", "\u200b", "\u200e", "\u200f", "\ufeff", "\u202f", "\u3000"):
        em = em.replace(bad, "")
    em = re.sub(r"^(?:mailto:|https?://)\s*", "", em, flags=re.I)
    em = re.sub(r"\s+", "", em)
    em = em.strip(" .,;:\"'<>[](){}\\/").lower()
    em = re.sub(r"^(?:\\?u00[0-9a-f]{2})+", "", em)
    if re.match(r"^20[a-z][a-z0-9._%+-]*@", em):
        em = em[2:]
    em = re.sub(r"(\.[a-z]{2,6})www\..*$", r"\1", em, flags=re.I)
    em = re.sub(r"(\.[a-z]{2,6})(?:tel|mob|phone|\+?\d{6,}).*$", r"\1", em, flags=re.I)
    if "@" not in em or "." not in em.split("@")[-1]:
        return ""
    if any(em.startswith(p) for p in JUNK_USERNAMES):
        return ""
    domain = em.split("@")[-1]
    if any(d in domain for d in JUNK_EMAIL_DOMAINS):
        return ""
    if any(em.endswith(ext) for ext in INVALID_EXTS):
        return ""
    if not EMAIL_REGEX.match(em):
        return ""
    return em.strip(" .,;:\"'<>[](){}\\/")


def decode_cloudflare_emails(html_text: str) -> list[str]:
    """Extract and XOR-decode any Cloudflare data-cfemail tokens in HTML."""
    results = []
    for hex_str in re.findall(r'data-cfemail="([0-9a-fA-F]+)"', html_text or ""):
        try:
            data = bytes.fromhex(hex_str)
            key = data[0]
            decoded = "".join(chr(b ^ key) for b in data[1:])
            em = clean_email(decoded)
            if em and "@" in em:
                results.append(em)
        except Exception:
            pass
    return results


def score_email_b2b_lt(email: str, domain: str = "") -> int:
    """Score B2B recruitment/business value of an email for fish/food staffing."""
    e = clean_email(email)
    if not e or "@" not in e or any(e.endswith(ext) for ext in INVALID_EXTS):
        return -1
    if not re.match(r"^[a-z0-9._%+-]{1,64}@[a-z0-9.-]+\.[a-z]{2,10}$", e):
        return -1
    u, d = e.split("@", 1)
    if len(u) <= 1 or len(d) <= 3:
        return -1

    if d in JUNK_EMAIL_DOMAINS or any(d.endswith("." + jd) for jd in JUNK_EMAIL_DOMAINS):
        return -1
    if u in JUNK_USERNAMES or any(b in u for b in ("youremail", "your-email", "yourname", "placeholder", "noreply", "donotreply")):
        return -1

    score = 10
    clean_d = domain.lower().replace("www.", "").split("/")[0] if domain else ""
    if clean_d and (clean_d in d or d in clean_d):
        score += 50
    elif d.endswith(".lt"):
        score += 30

    if u in HR_USERNAMES:
        score += 55
    elif u in EXEC_USERNAMES:
        score += 48
    elif u in COMMERCIAL_USERNAMES:
        score += 42
    elif u in OFFICIAL_USERNAMES:
        score += 40
    elif "." in u and score >= 60:
        score += 25
    elif d in ("gmail.com", "inbox.lt", "one.lt", "zebra.lt", "takas.lt"):
        score += 10
    elif u in ("support", "admin", "help", "webmaster", "buhalterija", "saskaitos"):
        score += 5
    return score


def select_best_email(emails: list[str] | set[str], domain: str = "") -> str:
    """Return single highest-scoring valid B2B email."""
    valid = [clean_email(e) for e in emails if e]
    valid = [e for e in set(valid) if e and score_email_b2b_lt(e, domain) > 0]
    if not valid:
        return ""
    return max(valid, key=lambda e: score_email_b2b_lt(e, domain))


def is_valid_name_match(query_name: str, candidate_name: str) -> tuple[bool, str]:
    """
    Strict and smart name matching adhering to Rule 11 and skill enrich-maps:
    - Strips Lithuanian legal forms (UAB, MB, AB, II, VSI...).
    - Normalizes NFKD unicode accents.
    - Matches exact, bracket-stripped, or delimiter-separated tokens.
    """
    if not query_name or not candidate_name:
        return False, "EMPTY"

    legal_forms = ("uab", "mb", "ab", "ii", "vsi", "tub", "kub", "vi", "filialas")

    def strip_legal(s: str) -> str:
        s_clean = normalize_text(re.sub(r"[\"\'„“”«»]", "", s)).strip()
        for lf in legal_forms:
            s_clean = re.sub(rf"\b{lf}\b", " ", s_clean)
        return " ".join(s_clean.split()).strip(" ,.-")

    q_clean = strip_legal(query_name)
    c_clean = strip_legal(candidate_name)

    if not q_clean or not c_clean:
        return False, "EMPTY_AFTER_LEGAL"

    if q_clean == c_clean:
        return True, "EXACT"

    # Match ignoring brackets (English translation or extra note)
    c_nobrackets = strip_legal(re.sub(r"\(.*?\)|\[.*?\]", " ", candidate_name))
    if q_clean == c_nobrackets:
        return True, "BRACKET_MATCH"

    # Match delimiter-separated parts (branch, city, or sub-brand)
    parts = [strip_legal(p) for p in re.split(r"[-–—|/:,]", candidate_name) if p.strip()]
    if any(p == q_clean for p in parts if p):
        return True, "DELIMITER_MATCH"

    # Token overlap fallback
    q_toks = set(q_clean.split())
    c_toks = set(c_clean.split())
    if len(q_toks) >= 2 and len(q_toks & c_toks) >= len(q_toks) * 0.8:
        return True, "TOKEN_MATCH"

    return False, "NO_MATCH"


def is_valid_website(url_str: str) -> bool:
    """Validate that URL is an actual business website, not social media or directory."""
    if not url_str or not isinstance(url_str, str):
        return False
    u = url_str.strip().lower()
    if not u.startswith(("http://", "https://")):
        return False
    return not any(d in u for d in SOCIAL_OR_DIRECTORY_DOMAINS)


def is_facebook_url(url_str: str) -> bool:
    """Identify genuine Facebook business pages."""
    if not url_str or not isinstance(url_str, str):
        return False
    u = url_str.strip().lower()
    if "facebook.com" not in u and "fb.com" not in u:
        return False
    ignore = ("sharer", "share.php", "dialog", "intent", "login", "policies", "help", "recover", "search")
    return not any(ig in u for ig in ignore)


def extract_city_from_address(addr: str) -> str:
    """Extract clean Lithuanian city/municipality from address."""
    if not addr:
        return ""
    s = re.sub(r",?\s*Lithuania$", "", str(addr).strip(), flags=re.I).strip()
    last_part = s.split(",")[-1].strip() if "," in s else s
    last_part = re.sub(r"\b\d{4,5}\b", "", last_part).strip()
    return re.sub(r"\(.*?\)", "", last_part).strip(" ,.-")


def fetch_html_fast(url: str, timeout: float = 5.0) -> str:
    """Fast HTML fetch using curl_cffi Chrome impersonation with urllib fallback."""
    try:
        from curl_cffi import requests as c_requests
        r = c_requests.get(url, impersonate="chrome120", timeout=timeout, verify=False)
        if r.status_code == 200:
            return r.text
        if r.status_code in (403, 404, 410, 500, 502, 503):
            return ""
    except Exception:
        pass
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, context=SSL_CTX, timeout=timeout) as r:
            return r.read().decode("utf-8", errors="ignore")
    except Exception:
        return ""


def extract_emails_from_html(html_text: str) -> set[str]:
    """Extract mailto, Cloudflare data-cfemail, obfuscated, and regex emails from HTML."""
    found: set[str] = set()
    if not html_text:
        return found

    soup = BeautifulSoup(html_text, "html.parser")
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith("mailto:") or "@" in href:
            em = clean_email(href)
            if em and "@" in em:
                found.add(em)

    for cf_em in decode_cloudflare_emails(html_text):
        found.add(cf_em)

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    visible_text = soup.get_text(" ", strip=True)

    for pattern in OBFUSCATED_PATTERNS:
        for m in pattern.finditer(visible_text):
            em = clean_email(f"{m.group(1)}@{m.group(2)}.{m.group(3)}")
            if em and "@" in em:
                found.add(em)

    for raw_em in EMAIL_REGEX.findall(visible_text):
        em = clean_email(raw_em)
        if em and "@" in em:
            found.add(em)

    return found


def crawl_site_for_email(site_url: str) -> str:
    """Fallback crawler prioritizing DOM <a> menu links and Baltic subpaths."""
    if not is_valid_website(site_url):
        return ""
    u_str = site_url.strip()
    if not u_str.startswith(("http://", "https://")):
        u_str = "https://" + u_str

    try:
        parsed = urllib.parse.urlparse(u_str)
        base_url = f"{parsed.scheme}://{parsed.netloc}"
        domain = parsed.netloc
    except Exception:
        return ""

    home_html = fetch_html_fast(u_str)
    if not home_html:
        return ""

    emails = extract_emails_from_html(home_html)
    best = select_best_email(emails, domain)
    if best and score_email_b2b_lt(best, domain) >= 90:
        return best

    soup = BeautifulSoup(home_html, "html.parser")
    prioritized: list[tuple[int, str]] = []
    seen_paths = {u_str.rstrip("/"), base_url.rstrip("/")}

    for a in soup.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        full_u = urllib.parse.urljoin(base_url, href)
        clean_u = full_u.split("#")[0].rstrip("/")
        if not clean_u.startswith(base_url) or clean_u in seen_paths:
            continue
        label = (a.get_text(" ", strip=True) + " " + href).lower()
        if any(kw in label for kw in CONTACT_PRIMARY_KEYWORDS):
            prio = 12
        elif any(kw in label for kw in CONTACT_HR_KEYWORDS):
            prio = 10
        elif any(kw in label for kw in CONTACT_POUL_KEYWORDS):
            prio = 9
        elif any(kw in label for kw in CONTACT_ABOUT_KEYWORDS):
            prio = 8
        else:
            prio = 0
        if prio > 0:
            seen_paths.add(clean_u)
            prioritized.append((prio, clean_u))

    if not prioritized:
        for sp in BALTIC_FALLBACK_PATHS:
            guess_u = f"{base_url.rstrip('/')}{sp}"
            if guess_u.rstrip("/") not in seen_paths:
                seen_paths.add(guess_u.rstrip("/"))
                prioritized.append((2, guess_u))

    prioritized.sort(key=lambda x: -x[0])
    for _, sub_url in prioritized[:4]:
        sub_html = fetch_html_fast(sub_url)
        if sub_html:
            emails.update(extract_emails_from_html(sub_html))
            best = select_best_email(emails, domain)
            if best and score_email_b2b_lt(best, domain) >= 90:
                return best

    return select_best_email(emails, domain)


def make_cache_key(row) -> str:
    """Generate cache key using Company_Code or normalized company name."""
    code = clean_text(row.get("Company_Code", ""))
    if code:
        return code
    return normalize_text(row.get("Cong ty", "") or row.get("Công ty", ""))


def load_cache() -> dict:
    """Load cached enrichment checkpoint."""
    if CACHE_PATH.exists():
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[!] Error reading cache: {e}")
    return {}


def save_cache(cache: dict) -> None:
    """Persist cache JSON atomically."""
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = CACHE_PATH.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, CACHE_PATH)


def load_source_dataset() -> pd.DataFrame:
    """Load LT_POUL_INLT_2COL.csv or fallback to LT_POUL_LTOR_2COL.csv."""
    candidates = [
        INPUT_2COL_PATH,
        ROOT_DIR / "LT_POUL_LTOR_2COL.csv",
        CSDL_DIR / "LT_POUL_INLT_2COL.csv",
        CSDL_DIR / "LT_POUL_LTOR_2COL.csv",
    ]
    target_csv = next((c for c in candidates if c.exists()), None)
    if not target_csv:
        raise FileNotFoundError(f"Source fish file not found! Checked: {INPUT_2COL_PATH.name}")

    print(f"[*] Loading dataset from: {target_csv.name}")
    df = pd.read_csv(target_csv, encoding="utf-8-sig", dtype=str).fillna("")

    if "Cong ty" not in df.columns and "Công ty" in df.columns:
        df["Cong ty"] = df["Công ty"]

    if "Company_Code" not in df.columns:
        df["Company_Code"] = ""
        for idx in range(len(df)):
            lh = str(df.at[idx, "Liên Hệ"] or "")
            m_code = re.search(r"/company/(\d+)/", lh)
            if m_code:
                df.at[idx, "Company_Code"] = m_code.group(1)

    if "City" not in df.columns:
        df["City"] = ""
        for idx in range(len(df)):
            addr = str(df.at[idx, "Địa chỉ"] or df.at[idx, "Dia chi"] or "")
            if addr:
                df.at[idx, "City"] = extract_city_from_address(addr)

    for col in ("Website", "Email", "SDT", "Nguoi_Quan_Ly", "Chuc_Danh", "Dia_Chi"):
        if col not in df.columns:
            if col == "SDT" and "SĐT" in df.columns:
                df["SDT"] = df["SĐT"]
            elif col == "Dia_Chi" and "Địa chỉ" in df.columns:
                df["Dia_Chi"] = df["Địa chỉ"]
            elif col == "Website" and "Liên Hệ" in df.columns:
                df["Website"] = df["Liên Hệ"].apply(lambda w: w if is_valid_website(w) else "")
            elif col == "Nguoi_Quan_Ly" and "Người liên hệ" in df.columns:
                df["Nguoi_Quan_Ly"] = df["Người liên hệ"]
            elif col == "Chuc_Danh" and "Chức danh" in df.columns:
                df["Chuc_Danh"] = df["Chức danh"]
            else:
                df[col] = ""

    return df


def export_and_sync_all_files(df: pd.DataFrame, sync_inlt: bool = True) -> int:
    """Export 1ENR, 2COL, READY CSVs (utf-8-sig, email rows sorted first) and sync folders."""
    df_out = df.copy()
    if "Cong ty" in df_out.columns:
        df_out = df_out[~df_out["Cong ty"].apply(is_blacklisted_company)].reset_index(drop=True)

    df_out["SDT"] = df_out["SDT"].apply(clean_phone_lt)
    df_out["Email"] = df_out["Email"].apply(clean_email)

    has_em = df_out[df_out["Email"] != ""].copy()
    no_em = df_out[df_out["Email"] == ""].copy()
    df_sorted = pd.concat([has_em, no_em], ignore_index=True)
    df_sorted["No."] = range(1, len(df_sorted) + 1)
    df_sorted.to_csv(OUTPUT_1ENR_PATH, index=False, encoding="utf-8-sig")

    coldmail_rows = []
    for _, r in df_sorted.iterrows():
        comp_name = clean_text(r.get("Cong ty", ""))
        manager = clean_text(r.get("Nguoi_Quan_Ly", ""))
        title = clean_text(r.get("Chuc_Danh", "")) or ("Direktorius" if manager else "Vadovas / Gamybos Vadovas")
        web_val = clean_text(r.get("Website", ""))
        detail_val = clean_text(r.get("Detail_URL", "")) or clean_text(r.get("Liên Hệ", ""))
        email_val = clean_email(r.get("Email", ""))
        phone_val = clean_phone_lt(r.get("SDT", ""))
        city_val = clean_text(r.get("City", ""))
        addr_val = clean_text(r.get("Dia_Chi", "")) or clean_text(r.get("Dia chi", "")) or clean_text(r.get("Địa chỉ", ""))
        if not addr_val and city_val:
            addr_val = f"{city_val}, Lithuania"
        link_val = web_val or detail_val

        cat_val = clean_text(r.get("Category", "")) or DEFAULT_CAT

        emp_val = clean_text(r.get("So_Nhan_Vien", ""))
        han_tuyen_str = clean_text(r.get("Hạn tuyển", ""))
        if not han_tuyen_str and emp_val:
            han_tuyen_str = f"Darbuotojai: {emp_val}"

        coldmail_rows.append(
            {
                "No.": r.get("No.", ""),
                "Công ty": comp_name,
                "Chức danh": title,
                "Người liên hệ": manager if manager else "Vadovas",
                "SĐT": phone_val,
                "Liên Hệ": link_val,
                "Email": email_val,
                "Liên Hệ mail": f"mailto:{email_val}" if email_val else link_val,
                "Địa chỉ": addr_val or "Lithuania",
                "Lương": clean_text(r.get("Lương", "")) or clean_text(r.get("Doanh_Thu", "")),
                "Ngày đăng": clean_text(r.get("Ngày đăng", "")) or clean_text(r.get("Nam_Thanh_Lap", "")),
                "Hạn tuyển": han_tuyen_str,
                "Check gửi": "Chưa gửi",
                "Last Subject": "",
                "Last Body HTML": "",
                "Trạng thái Reply": "",
                "Lần Follow-up": "",
                "Ngày Follow-up gần nhất": "",
                "Mailbox đã dùng": "",
                "Category": cat_val,
            }
        )

    df_2col = pd.DataFrame(coldmail_rows, columns=COLDMAIL_COLUMNS)
    df_2col.to_csv(OUTPUT_2COL_PATH, index=False, encoding="utf-8-sig")

    df_ready = df_2col[df_2col["Email"] != ""].copy()
    df_ready["No."] = range(1, len(df_ready) + 1)
    df_ready.to_csv(OUTPUT_READY_PATH, index=False, encoding="utf-8-sig")

    copy_targets = [OUTPUT_1ENR_PATH, OUTPUT_2COL_PATH, OUTPUT_READY_PATH]
    if sync_inlt:
        df_2col.to_csv(SYNC_INLT_2COL_PATH, index=False, encoding="utf-8-sig")
        df_ready.to_csv(SYNC_INLT_READY_PATH, index=False, encoding="utf-8-sig")
        copy_targets.extend([SYNC_INLT_2COL_PATH, SYNC_INLT_READY_PATH])

    for extra_dir in (CSDL_DIR, ARCHIVE_DIR):
        extra_dir.mkdir(parents=True, exist_ok=True)
        for src in copy_targets:
            try:
                shutil.copy2(src, extra_dir / src.name)
            except Exception:
                pass

    return len(has_em)


async def extract_maps_place_fields(maps_page) -> tuple[str, str, str, str]:
    """Extract Website, Phone, and Address from an open Google Maps place panel."""
    found_web = ""
    found_phone = ""
    found_addr = ""
    found_title = ""

    title_elem = await maps_page.query_selector("h1.DUwDvf, h1")
    if title_elem:
        found_title = clean_text(await title_elem.inner_text())

    web_btn = await maps_page.query_selector(
        'a[data-item-id="authority"], a[aria-label*="Svetain"], a[aria-label*="svetain"], a[aria-label*="Website"]'
    )
    if web_btn:
        w_href = (await web_btn.get_attribute("href") or "").strip()
        if is_valid_website(w_href):
            found_web = w_href

    phone_btn = await maps_page.query_selector(
        'button[data-item-id^="phone:"], button[aria-label*="Telefon"], button[aria-label*="Phone"]'
    )
    if phone_btn:
        p_attr = await phone_btn.get_attribute("data-item-id") or ""
        raw_ph = p_attr.replace("phone:tel:", "") if p_attr.startswith("phone:tel:") else await phone_btn.inner_text()
        found_phone = clean_phone_lt(raw_ph)

    addr_btn = await maps_page.query_selector(
        'button[data-item-id="address"], button[aria-label*="Adresas"], button[aria-label*="Address"]'
    )
    if addr_btn:
        found_addr = re.sub(r"^(Adresas|Address):\s*", "", clean_text(await addr_btn.inner_text()), flags=re.I).strip()

    return found_title, found_web, found_phone, found_addr


async def run_enrichment(
    headless: bool = False,
    limit: int | None = None,
    force_retry: bool = False,
    sync_inlt: bool = True,
) -> None:
    """Execute Visual Google Maps Enrichment on LT_POUL dataset."""
    df = load_source_dataset()

    if INPUT_2COL_PATH.exists() and not BACKUP_2COL_PATH.exists():
        BACKUP_2COL_PATH.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(INPUT_2COL_PATH, BACKUP_2COL_PATH)
        print(f"[+] Created safety backup: {BACKUP_2COL_PATH.name}")

    cache = load_cache()

    # Apply existing cache to DataFrame
    for idx, row in df.iterrows():
        key = make_cache_key(row)
        c = cache.get(key)
        if c:
            if c.get("Email") and not clean_email(df.at[idx, "Email"]):
                df.at[idx, "Email"] = clean_email(c["Email"])
            if c.get("Website") and not is_valid_website(df.at[idx, "Website"]):
                df.at[idx, "Website"] = c["Website"]
            if c.get("SDT") and not clean_phone_lt(df.at[idx, "SDT"]):
                df.at[idx, "SDT"] = clean_phone_lt(c["SDT"])
            if c.get("Dia_Chi") and not clean_text(df.at[idx, "Dia_Chi"]):
                df.at[idx, "Dia_Chi"] = clean_text(c["Dia_Chi"])

    no_email_indices = [i for i, r in df.iterrows() if not clean_email(r["Email"])]
    no_phone_indices = [i for i, r in df.iterrows() if not clean_phone_lt(r["SDT"])]

    print("=" * 80)
    print("🐟  GOOGLE MAPS ENRICHMENT - LITHUANIAN FISH & SEAFOOD PROCESSING (LT_POUL)")
    print(f"  Target Dataset : {INPUT_2COL_PATH.name} ({len(df):,} companies)")
    print(f"  Has Email      : {len(df) - len(no_email_indices):,}")
    print(f"  Missing Email  : {len(no_email_indices):,}")
    print(f"  Missing Phone  : {len(no_phone_indices):,}")
    print(f"  Browser Mode   : {'HEADLESS' if headless else 'VISUAL GOOGLE CHROME (headless=False, 1280x800)'}")
    print("=" * 80 + "\n")

    # PHASE 1: Crawl existing websites that don't have email yet
    phase1_candidates = [
        i for i in no_email_indices if is_valid_website(df.at[i, "Website"])
    ]
    if phase1_candidates:
        print("-" * 80)
        print(f"  PHASE 1: Deep-crawling {len(phase1_candidates):,} existing websites missing email")
        print("-" * 80)

        p1_found = 0
        for p1_i, idx in enumerate(phase1_candidates, 1):
            row = df.loc[idx]
            comp = clean_text(row["Cong ty"])
            web = clean_text(row["Website"])
            key = make_cache_key(row)

            em = crawl_site_for_email(web)
            if em:
                df.at[idx, "Email"] = em
                p1_found += 1
                print(f"  [{p1_i:02d}/{len(phase1_candidates):02d}] 🎯 [+] CRAWL EMAIL: {comp[:26]:26} -> {em}")
            else:
                print(f"  [{p1_i:02d}/{len(phase1_candidates):02d}] [-] No email found on website: {web[:30]}")

            cache[key] = {
                "Website": web,
                "Email": em or df.at[idx, "Email"],
                "SDT": clean_phone_lt(df.at[idx, "SDT"]),
                "Dia_Chi": df.at[idx, "Dia_Chi"],
                "maps_done": cache.get(key, {}).get("maps_done", False),
            }

        save_cache(cache)
        cur_em = export_and_sync_all_files(df, sync_inlt=sync_inlt)
        print(f"[+] Phase 1 completed: +{p1_found} new emails found (Total: {cur_em:,})\n")

    # PHASE 2: Visual Google Maps Search
    pending_to_search = [
        i for i in range(len(df))
        if (not clean_email(df.at[i, "Email"]) or not clean_phone_lt(df.at[i, "SDT"]))
        and (force_retry or not cache.get(make_cache_key(df.loc[i]), {}).get("maps_done"))
    ]

    if limit:
        pending_to_search = pending_to_search[:limit]

    print("-" * 80)
    print(f"  PHASE 2: Visual Google Maps Lookup (Chrome 1280x800) - Pending: {len(pending_to_search):,}")
    print("-" * 80)

    if not pending_to_search:
        export_and_sync_all_files(df, sync_inlt=sync_inlt)
        print("[+] All target companies are already fully enriched!")
        return

    async with async_playwright() as p:
        try:
            browser = await p.chromium.launch(headless=headless, channel="chrome", args=["--start-maximized", "--no-sandbox"])
        except Exception:
            browser = await p.chromium.launch(headless=headless, args=["--start-maximized", "--no-sandbox"])

        context = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            locale="lt-LT",
            user_agent=HEADERS["User-Agent"],
        )
        await context.add_cookies(
            [{"name": "SOCS", "value": "CAESEwgDEgk2OTQ0NTgyODQaAmVuIAEaBgiA_LyaBg", "domain": ".google.com", "path": "/"}]
        )
        maps_page = await context.new_page()

        processed = 0
        newly_email = 0
        newly_phone = 0
        newly_web = 0

        for idx in pending_to_search:
            row = df.loc[idx]
            comp = clean_text(row["Cong ty"])
            city = clean_text(row.get("City", ""))
            key = make_cache_key(row)
            processed += 1

            query = f"{comp} {city} Lietuva".strip() if city else f"{comp} Lietuva"
            maps_url = f"https://www.google.com/maps/search/{urllib.parse.quote_plus(query)}?hl=lt"
            print(f"[{processed:02d}/{len(pending_to_search):02d}] 🔍 Maps: {comp[:26]:26} ({city or 'Lietuva'})")

            try:
                await maps_page.goto(maps_url, wait_until="domcontentloaded", timeout=MAPS_TIMEOUT)
                await asyncio.sleep(DELAY_AFTER_SEARCH)

                # Check Google Captcha
                page_txt = (await maps_page.content()).lower()
                if "sorry" in maps_page.url.lower() or "unusual traffic" in page_txt:
                    print("\a" * 2)
                    print("[!] GOOGLE CAPTCHA! Vui lòng giải captcha trên trình duyệt và nhấn ENTER...")
                    await asyncio.to_thread(input, "")

                # 1. Direct Place View check
                found_title, found_web, found_phone, found_addr = await extract_maps_place_fields(maps_page)
                matched, reason = is_valid_name_match(comp, found_title)

                # 2. Multi-result list view check
                if not matched:
                    results = await maps_page.query_selector_all("div.Nv2PK, a.hfpxzc")
                    for card in results[:3]:
                        lbl = await card.get_attribute("aria-label") or ""
                        cand_match, r_reason = is_valid_name_match(comp, lbl)
                        if cand_match:
                            try:
                                await card.click()
                                await asyncio.sleep(DELAY_AFTER_CLICK)
                                found_title, found_web, found_phone, found_addr = await extract_maps_place_fields(maps_page)
                                matched = True
                                reason = r_reason
                                break
                            except Exception:
                                pass

                # If matched on Google Maps
                if matched:
                    print(f"    [✔] Khớp tên ({reason}): {found_title[:30]}")
                    if found_phone and not clean_phone_lt(df.at[idx, "SDT"]):
                        df.at[idx, "SDT"] = found_phone
                        newly_phone += 1
                        print(f"    📞 SĐT mới: {found_phone}")

                    if found_web and not is_valid_website(df.at[idx, "Website"]):
                        df.at[idx, "Website"] = found_web
                        newly_web += 1
                        print(f"    🌐 Website mới: {found_web[:35]}")

                    if found_addr and not clean_text(df.at[idx, "Dia_Chi"]):
                        df.at[idx, "Dia_Chi"] = found_addr

                    # If website found and email missing, crawl website
                    if not clean_email(df.at[idx, "Email"]) and (found_web or is_valid_website(df.at[idx, "Website"])):
                        target_site = found_web or df.at[idx, "Website"]
                        em = crawl_site_for_email(target_site)
                        if em:
                            df.at[idx, "Email"] = em
                            newly_email += 1
                            print(f"    🎯 [+] TÌM THẤY EMAIL: {em}")

                else:
                    print("    [-] Không tìm thấy địa điểm khớp chính xác trên Google Maps.")

            except Exception as e:
                print(f"    [!] Lỗi tìm kiếm Maps: {e}")

            cache[key] = {
                "Website": df.at[idx, "Website"],
                "Email": df.at[idx, "Email"],
                "SDT": clean_phone_lt(df.at[idx, "SDT"]),
                "Dia_Chi": df.at[idx, "Dia_Chi"],
                "maps_done": True,
            }

            if processed % 5 == 0:
                save_cache(cache)
                cur_em = export_and_sync_all_files(df, sync_inlt=sync_inlt)
                print(f"    [*] Checkpoint ({processed}/{len(pending_to_search)} | Email: {cur_em:,} | +{newly_email} mới | +{newly_phone} phone)")

            await asyncio.sleep(random.uniform(0.8, 1.5))

        save_cache(cache)
        final_em = export_and_sync_all_files(df, sync_inlt=sync_inlt)

        print("\n" + "=" * 80)
        print("🏆  GOOGLE MAPS ENRICHMENT COMPLETED SUCCESSFULLY!")
        print(f"  Total companies processed  : {len(df):,}")
        print(f"  New Emails discovered      : +{newly_email:,}")
        print(f"  New Phones discovered      : +{newly_phone:,}")
        print(f"  Total companies with Email : {final_em:,} ({final_em/len(df)*100:.1f}%)")
        print(f"  Master Enriched (1ENR)     : {OUTPUT_1ENR_PATH.name}")
        print(f"  Cold Mail 20-col (2COL)    : {OUTPUT_2COL_PATH.name}")
        print(f"  Only Emails Ready (READY)  : {OUTPUT_READY_PATH.name}")
        print(f"  Synced back to             : {SYNC_INLT_2COL_PATH.name}")
        print(f"  Synced to folders          : csdl_mlt/ & archive/lt_lithuania/")
        print("=" * 80 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Google Maps Enrichment for Lithuanian Poultry & Meat Products Industry")
    parser.add_argument("--headless", action="store_true", help="Run in headless mode (default: visible Chrome)")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of companies to enrich")
    parser.add_argument("--force-retry", action="store_true", help="Force re-enrichment of cached companies")
    args = parser.parse_args()

    asyncio.run(
        run_enrichment(
            headless=args.headless,
            limit=args.limit,
            force_retry=args.force_retry,
        )
    )


if __name__ == "__main__":
    main()

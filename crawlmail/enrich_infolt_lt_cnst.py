# -*- coding: utf-8 -*-
"""
DATA ENRICHMENT - LITHUANIAN SPECIALISED CONSTRUCTION VIA INFO.LT (NACE 43)
=============================================================================
Input:  LT_CNST_LTOR_0RAW.csv (10,682 construction businesses from litorg.cc catalog 43)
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


PROXY_POOL = PreValidatedProxyPool(enabled=True)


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


def decode_info_lt_ob(encoded_str: str) -> str:
    """Decode info.lt Base64 + XOR email/link obfuscation."""
    if not encoded_str:
        return ""
    try:
        raw = base64.b64decode(encoded_str).decode("utf-8").split(",")
        key = int(raw[0])
        decoded = "".join(chr(int(x) ^ key) for x in raw[1:])
        return clean_email(decoded)
    except Exception:
        return ""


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
    """Score B2B recruitment/business value of an email for construction staffing."""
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


def normalize_company_name(name: str) -> str:
    """Normalize Lithuanian company names per Rule 11 for strict comparison."""
    raw = re.sub(r"\([^\)]*\)|\[[^\]]*\]", " ", str(name or ""))
    norm = unicodedata.normalize("NFKD", raw).lower()
    ascii_name = "".join(c for c in norm if not unicodedata.combining(c))
    legal_forms = ("uab", "mb", "ab", "ii", "vsi", "tub", "kub", "vi", "vį", "filialas", "atstovybe")
    for lf in legal_forms:
        ascii_name = re.sub(rf"\b{lf}\b", " ", ascii_name)
    return " ".join(re.sub(r"[^a-z0-9]", " ", ascii_name).split())


def is_valid_name_match(csv_name: str, candidate_name: str) -> bool:
    """Strict token/substring match between input company name and info.lt search result."""
    q = normalize_company_name(csv_name)
    c = normalize_company_name(candidate_name)
    if not q or not c:
        return False
    if q == c:
        return True
    if len(q) >= 4 and (q in c or c in q):
        return True
    q_tok = set(q.split())
    c_tok = set(c.split())
    return bool(len(q_tok) > 1 and len(q_tok & c_tok) >= len(q_tok) * 0.7)


def is_clean_business_website(url_str: str) -> bool:
    """Reject social media and directory URLs when extracting company website."""
    low = (url_str or "").lower()
    return bool(low and not any(bad in low for bad in SOCIAL_OR_DIRECTORY_DOMAINS))


def get_public_ip() -> str:
    """Fetch current external public IP."""
    try:
        r = requests.get("https://api.ipify.org", timeout=4.0)
        if r.status_code == 200 and r.text:
            return r.text.strip()
    except Exception:
        pass
    return "Unknown"


class RateLimitController:
    """Coordinates global backoff across all worker threads when HTTP 429 occurs."""

    def __init__(self):
        self.lock = threading.Lock()
        self.cool_down_until = 0.0
        self.consecutive_429 = 0
        self.last_warned_time = 0.0

    def wait_if_cooling(self):
        with self.lock:
            remaining = self.cool_down_until - time.time()
        if remaining > 0:
            time.sleep(remaining + 0.5)

    def trigger_cooldown(self, wait_seconds: float = 35.0):
        with self.lock:
            now = time.time()
            self.consecutive_429 += 1
            if now >= self.cool_down_until:
                self.cool_down_until = now + wait_seconds
                cur_ip = get_public_ip()
                print(f"\n[!] info.lt yeu cau gian cach (HTTP 429 trên IP {cur_ip}).", flush=True)
                if self.consecutive_429 >= 2 and (now - self.last_warned_time > 60.0):
                    self.last_warned_time = now
                    print("=" * 80, flush=True)
                    print(f"⚠️  PHÁT HIỆN IP HIỆN TẠI ({cur_ip}) ĐANG BỊ INFO.LT TẠM KHÓA RATE-LIMIT!", flush=True)
                    print("   - Nguyên nhân: info.lt áp dụng cơ chế khóa IP tạm thời (30-60 phút) khi có nhiều request.", flush=True)
                    print("   - GIẢI PHÁP TỨC THÌ: Mở Proton VPN -> Bấm 'Change Server' (hoặc chọn 1 server khác bất kỳ).", flush=True)
                    print("   - Khi đổi server VPN xong, IP mới sẽ truy cập được info.lt ngay 100% không cần chờ đợi!", flush=True)
                    print("=" * 80, flush=True)

    def reset_cooldown(self):
        with self.lock:
            self.consecutive_429 = 0


RATE_LIMITER = RateLimitController()


def fetch_infolt_html(url: str, max_retries: int = 4) -> str | None:
    """Fetch HTML from info.lt using pre-validated proxies with direct fallback and 429 cooling."""
    RATE_LIMITER.wait_if_cooling()

    for _ in range(max_retries):
        RATE_LIMITER.wait_if_cooling()
        p = PROXY_POOL.get_proxy()
        proxies = {"http": f"http://{p}", "https": f"http://{p}"} if p else None
        try:
            r = requests.get(url, proxies=proxies, impersonate="chrome120", timeout=6.0)
            if r.status_code == 200 and len(r.text) > 800:
                RATE_LIMITER.reset_cooldown()
                return r.text
            if r.status_code == 429:
                if p:
                    PROXY_POOL.remove_proxy(p)
                else:
                    RATE_LIMITER.trigger_cooldown(35.0)
                    RATE_LIMITER.wait_if_cooling()
            elif r.status_code == 403 and p:
                PROXY_POOL.remove_proxy(p)
        except Exception:
            if p:
                PROXY_POOL.remove_proxy(p)

    # Direct fallback without proxy
    RATE_LIMITER.wait_if_cooling()
    for direct_attempt in range(3):
        try:
            r = requests.get(url, impersonate="chrome120", timeout=6.5)
            if r.status_code == 200 and len(r.text) > 800:
                RATE_LIMITER.reset_cooldown()
                return r.text
            if r.status_code == 429:
                wait_sec = 35.0 + direct_attempt * 25.0
                RATE_LIMITER.trigger_cooldown(wait_sec)
                RATE_LIMITER.wait_if_cooling()
        except Exception:
            time.sleep(2.0)
    return None


def extract_emails_from_html(html_text: str) -> set[str]:
    """Extract mailto, Cloudflare data-cfemail, obfuscated, and visible-DOM emails from HTML."""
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


def link_priority(label: str) -> int:
    """Assign Priority for <a> menu links."""
    if any(kw in label for kw in CONTACT_PRIMARY_KEYWORDS):
        return 12
    if any(kw in label for kw in CONTACT_HR_KEYWORDS):
        return 10
    if any(kw in label for kw in CONTACT_CNST_KEYWORDS):
        return 9
    if any(kw in label for kw in CONTACT_ABOUT_KEYWORDS):
        return 8
    return 0


def crawl_website_for_email(site_url: str) -> str:
    """Fallback crawler checking homepage plus Baltic contact / career subpaths."""
    if not is_clean_business_website(site_url):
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

    try:
        resp = requests.get(u_str, impersonate="chrome120", timeout=4.5, verify=False)
        if resp.status_code != 200:
            return ""
        home_html = resp.text
    except Exception:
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
        prio = link_priority(label)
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
    for _, sub_url in prioritized[:5]:
        try:
            sub_resp = requests.get(sub_url, impersonate="chrome120", timeout=4.0, verify=False)
            if sub_resp.status_code == 200:
                emails.update(extract_emails_from_html(sub_resp.text))
                best = select_best_email(emails, domain)
                if best and score_email_b2b_lt(best, domain) >= 90:
                    return best
        except Exception:
            pass

    return select_best_email(emails, domain)


def resolve_infolt_detail_url(comp_code: str, comp_name: str) -> tuple[str | None, bool]:
    """Locate exact company detail URL on info.lt by FirmCode, then strict name match."""
    saw_response = False
    clean_code = re.sub(r"\D", "", str(comp_code or "").strip())
    if len(clean_code) in (7, 8, 9):
        search_url = f"https://www.info.lt/en?action=ieskoti&page=imones&view=detali&FirmCode={clean_code}"
        html = fetch_infolt_html(search_url)
        if html:
            saw_response = True
            soup = BeautifulSoup(html, "html.parser")
            a = soup.select_one("h2.pavadinimas_paprastas a[href]")
            if a:
                return a["href"], True

    if comp_name:
        clean_q = re.sub(r"\([^\)]*\)|\[[^\]]*\]", "", comp_name).strip()
        clean_q = re.sub(r"\b(UAB|MB|AB|IĮ|VšĮ|TŪB|KŪB|VĮ|VI)\b", "", clean_q, flags=re.I).strip(" ,-\"'")
        if clean_q:
            search_url = f"https://www.info.lt/en?action=ieskoti&page=imones&view=greita&q={urllib.parse.quote_plus(clean_q)}"
            html = fetch_infolt_html(search_url)
            if html:
                saw_response = True
                soup = BeautifulSoup(html, "html.parser")
                for h2 in soup.find_all("h2", class_="pavadinimas_paprastas"):
                    a = h2.find("a", href=True)
                    if a and is_valid_name_match(comp_name, a.get_text(" ", strip=True)):
                        return a["href"], True
    return None, saw_response


def search_and_enrich_from_infolt(comp_code: str, comp_name: str) -> dict | None:
    """Lookup a company on info.lt, decode emails/contacts, and fallback-crawl website."""
    detail_url, saw_response = resolve_infolt_detail_url(comp_code, comp_name)
    if not detail_url:
        return {"checked": True, "not_found": True} if saw_response else None

    det_html = fetch_infolt_html(detail_url)
    if not det_html:
        return None

    soup = BeautifulSoup(det_html, "html.parser")
    found_emails: list[str] = []
    found_phones: list[str] = []
    found_website = ""
    manager_name = ""
    manager_title = "Vadovas / Statybos Vadovas"
    full_address = ""

    for attr in ("data-text-ob", "data-link-ob"):
        for tag in soup.find_all(attrs={attr: True}):
            dec = decode_info_lt_ob(tag.get(attr, ""))
            if dec and "@" in dec:
                found_emails.append(dec)

    for row in soup.find_all("div", class_="row"):
        c4 = row.find("div", class_="col-xs-4")
        c8 = row.find("div", class_="col-xs-8")
        if not c4 or not c8:
            continue
        label = clean_text(c4.get_text()).lower()
        val = clean_text(" ".join(c8.stripped_strings))

        if any(k in label for k in ("website", "tinklapis", "tinklalapis")):
            a_tag = c8.find("a", href=True)
            cand_web = a_tag["href"].strip() if a_tag and a_tag["href"].startswith("http") else ""
            if not cand_web and val and "." in val:
                cand_web = val if val.startswith("http") else f"https://{val}"
            if cand_web and is_clean_business_website(cand_web):
                found_website = cand_web
        elif "phone" in label or "telefonas" in label:
            m_ph = re.search(r"(\(\+370\)\s*\d+[\d\s]*|\+370\s*\d+[\d\s]*|\(0\s*\d+\)\s*\d+[\d\s]*|8\s*\d+[\d\s]*)", val)
            if m_ph:
                ph = clean_phone_lt(m_ph.group(1))
                if ph:
                    found_phones.append(ph)
        elif any(k in label for k in ("direktor", "vadov", "manager", "pirminink", "prezident", "savinink", "general")):
            manager_title = clean_text(c4.get_text()) or "Vadovas / Statybos Vadovas"
            manager_name = val

    for kt in soup.select('span.kont_tel, [itemprop="telephone"]'):
        ph = clean_phone_lt(kt.get_text(strip=True))
        if ph:
            found_phones.append(ph)

    addr_elem = soup.find(attrs={"itemprop": "address"})
    if addr_elem:
        full_address = clean_text(addr_elem.get_text(" ", strip=True))
    if not full_address:
        h1 = soup.find("h1")
        if h1 and h1.find_next_sibling():
            sib_lines = h1.find_next_sibling().get_text(" ", strip=True).splitlines()
            if sib_lines:
                full_address = clean_text(sib_lines[0])

    best_phone = found_phones[0] if found_phones else ""
    best_email = select_best_email(found_emails, found_website)

    if not best_email and found_website:
        best_email = crawl_website_for_email(found_website)

    return {
        "checked": True,
        "Email": best_email,
        "SDT": best_phone,
        "Website": found_website,
        "Nguoi_Quan_Ly": manager_name,
        "Chuc_Danh": manager_title,
        "Dia_Chi": full_address,
        "InfoLT_URL": detail_url,
    }


def apply_cache_record(df: pd.DataFrame, idx: int, rec: dict) -> None:
    """Populate a DataFrame row safely from a cached enrichment dictionary."""
    em = rec.get("Email", "")
    if em:
        df.at[idx, "Email"] = clean_email(em)

    web = rec.get("Website") or rec.get("Web") or ""
    if web and not clean_text(df.at[idx, "Website"]):
        df.at[idx, "Website"] = clean_text(web)

    sdt = rec.get("SDT") or rec.get("Phone") or ""
    if sdt and not clean_text(df.at[idx, "SDT"]):
        df.at[idx, "SDT"] = clean_phone_lt(sdt)

    manager = rec.get("Nguoi_Quan_Ly") or rec.get("Leader") or ""
    if manager and not clean_text(df.at[idx, "Nguoi_Quan_Ly"]):
        df.at[idx, "Nguoi_Quan_Ly"] = clean_text(manager)

    title = rec.get("Chuc_Danh") or rec.get("Role") or ""
    if title and not clean_text(df.at[idx, "Chuc_Danh"]):
        df.at[idx, "Chuc_Danh"] = clean_text(title)

    addr = rec.get("Dia_Chi") or rec.get("Address") or ""
    if addr and not clean_text(df.at[idx, "Dia_Chi"]):
        df.at[idx, "Dia_Chi"] = clean_text(addr)


def save_cache(cache: dict) -> None:
    """Persist checkpoint JSON atomically."""
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = CACHE_FILE.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, CACHE_FILE)


def export_and_sync_all_files(df: pd.DataFrame) -> int:
    """Export 1ENR, 2COL, and ONLY_EMAILS_READY CSVs (utf-8-sig) and sync folders."""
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
        title = clean_text(r.get("Chuc_Danh", "")) or ("Direktorius" if manager else "Vadovas / Statybos Vadovas")
        web_val = clean_text(r.get("Website", ""))
        email_val = clean_email(r.get("Email", ""))
        phone_val = clean_phone_lt(r.get("SDT", ""))
        city_val = clean_text(r.get("City", ""))
        addr_val = clean_text(r.get("Dia_Chi", "")) or clean_text(r.get("Dia chi", ""))
        if not addr_val and city_val:
            addr_val = f"{city_val}, Lithuania"

        cat_val = clean_text(r.get("Category", "")) or clean_text(r.get("Catalog_Name", ""))
        if not cat_val:
            cat_val = "Specialised Construction (Lithuania)"

        emp_val = clean_text(r.get("So_Nhan_Vien", ""))
        han_tuyen_str = f"Darbuotojai: {emp_val}" if emp_val else ""

        coldmail_rows.append(
            {
                "No.": r.get("No.", ""),
                "Công ty": comp_name,
                "Chức danh": title,
                "Người liên hệ": manager if manager else "Vadovas",
                "SĐT": phone_val,
                "Liên Hệ": web_val if web_val else clean_text(r.get("Detail_URL", "")),
                "Email": email_val,
                "Liên Hệ mail": f"mailto:{email_val}" if email_val else web_val,
                "Địa chỉ": addr_val or "Lithuania",
                "Lương": clean_text(r.get("Doanh_Thu", "")),
                "Ngày đăng": clean_text(r.get("Nam_Thanh_Lap", "")),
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

    for extra_dir in (CSDL_DIR, ARCHIVE_DIR):
        extra_dir.mkdir(parents=True, exist_ok=True)
        for src_path in (OUTPUT_1ENR_PATH, OUTPUT_2COL_PATH, OUTPUT_READY_PATH):
            try:
                shutil.copy2(src_path, extra_dir / src_path.name)
            except Exception:
                pass

    return len(has_em)


def load_clean_dataframe(custom_input: Path | str | None = None) -> pd.DataFrame:
    """Load input CSV, ensure enrichment columns, and drop blacklisted companies."""
    target_path = Path(custom_input) if custom_input else INPUT_CSV_PATH
    if not target_path.exists():
        fallback_paths = [
            ROOT_DIR / "LT_CNST_LTOR_2COL.csv",
            ROOT_DIR / "csdl_mlt" / "LT_CNST_LTOR_0RAW.csv",
            ROOT_DIR / "csdl_mlt" / "LT_CNST_LTOR_2COL.csv",
        ]
        for fb in fallback_paths:
            if fb.exists():
                target_path = fb
                break

    df = pd.read_csv(target_path, encoding="utf-8-sig", dtype=str).fillna("")
    if "Cong ty" in df.columns:
        df = df[~df["Cong ty"].apply(is_blacklisted_company)].reset_index(drop=True)
    elif "Công ty" in df.columns:
        df = df[~df["Công ty"].apply(is_blacklisted_company)].reset_index(drop=True)
        df.rename(columns={"Công ty": "Cong ty"}, inplace=True)

    if "Company_Code" not in df.columns:
        df["Company_Code"] = ""
    for idx in range(len(df)):
        if not clean_text(df.at[idx, "Company_Code"]):
            lien_he = str(df.at[idx, "Liên Hệ"] or df.at[idx, "Detail_URL"] or "")
            m_code = re.search(r"/company/(\d+)/", lien_he)
            if m_code:
                df.at[idx, "Company_Code"] = m_code.group(1)

    if "City" not in df.columns:
        df["City"] = ""
        for idx in range(len(df)):
            addr = str(df.at[idx, "Địa chỉ"] or df.at[idx, "Dia chi"] or "")
            if addr:
                df.at[idx, "City"] = addr.split(",")[0].replace("Lithuania", "").strip()

    for col in ("Website", "Email", "SDT", "Nguoi_Quan_Ly", "Chuc_Danh", "Dia_Chi"):
        if col not in df.columns:
            df[col] = ""
    return df


def run_enrichment(
    limit: int | None = None,
    workers: int = 3,
    retry_empty: bool = False,
    input_file: Path | str | None = None,
) -> None:
    """Execute concurrent info.lt enrichment with proxy rotation and atomic checkpoints."""
    target_in = Path(input_file) if input_file else INPUT_CSV_PATH
    if not target_in.exists() and (ROOT_DIR / "LT_CNST_LTOR_2COL.csv").exists():
        target_in = ROOT_DIR / "LT_CNST_LTOR_2COL.csv"

    print("=" * 80)
    print("🏗️   DATA ENRICHMENT - LITHUANIAN SPECIALISED CONSTRUCTION VIA INFO.LT (NACE 43)")
    print(f"  Input CSV   : {target_in.name}")
    print(f"  Master 1ENR : {OUTPUT_1ENR_PATH.name}")
    print(f"  ColdMail    : {OUTPUT_2COL_PATH.name}")
    print(f"  Ready Only  : {OUTPUT_READY_PATH.name}")
    print(f"  Workers     : {workers} | Proxy pool: {'ON' if PROXY_POOL.enabled else 'OFF'}")
    if limit:
        print(f"  Limit       : {limit} companies")
    print("=" * 80)

    if not target_in.exists():
        print(f"[ERROR] Input file not found: {target_in}")
        return

    df = load_clean_dataframe(target_in)
    cache: dict[str, dict] = {}
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                cache = json.load(f)
            print(f"[*] Loaded {len(cache):,} entries from cache.")
        except Exception as e:
            print(f"[!] Could not load cache: {e}")

    pending_indices: list[int] = []
    cached_emails = 0

    for idx, row in df.iterrows():
        comp = clean_text(row.get("Cong ty", ""))
        code = clean_text(row.get("Company_Code", ""))
        key = code if code else comp

        rec = cache.get(key)
        if not rec and comp.lower() in cache:
            rec = cache.get(comp.lower())

        if rec:
            apply_cache_record(df, idx, rec)
            if clean_email(df.at[idx, "Email"]):
                cached_emails += 1
                continue
            if rec.get("checked") and not retry_empty:
                continue
        if not clean_email(df.at[idx, "Email"]):
            pending_indices.append(idx)

    if limit:
        pending_indices = pending_indices[:limit]

    print(
        f"[*] Total rows: {len(df):,} | Cached with Email: {cached_emails:,} | Pending lookup: {len(pending_indices):,}\n"
    )

    if not pending_indices:
        total_em = export_and_sync_all_files(df)
        print(f"[+] Nothing pending to fetch. Exported total emails: {total_em:,}")
        return

    PROXY_POOL.refresh()

    lock = threading.Lock()
    processed = 0
    newly_found = 0

    tasks = []
    for idx in pending_indices:
        row = df.loc[idx]
        comp = clean_text(row.get("Cong ty", ""))
        code = clean_text(row.get("Company_Code", ""))
        city = clean_text(row.get("City", ""))
        key = code if code else comp
        tasks.append((idx, key, comp, code, city))

    def process_one(task: tuple[int, str, str, str, str]):
        idx, key, comp, code, city = task
        time.sleep(random.uniform(1.8, 3.2))
        res = search_and_enrich_from_infolt(code, comp)
        return idx, key, comp, code, city, res

    with ThreadPoolExecutor(max_workers=max(1, min(workers, 12))) as executor:
        futures = [executor.submit(process_one, t) for t in tasks]
        for fut in as_completed(futures):
            try:
                idx, key, comp, code, city, res = fut.result()
            except Exception as err:
                with lock:
                    processed += 1
                    print(f"[{processed}/{len(pending_indices)}] [ERR] {err}")
                continue

            with lock:
                processed += 1
                if res and not res.get("not_found"):
                    apply_cache_record(df, idx, res)
                    if res.get("Email"):
                        newly_found += 1
                        print(
                            f"[{processed:04d}/{len(pending_indices)}] [+] {comp[:26]:26} ({code:9}) -> {res['Email']:30} | Web: {res.get('Website', '')[:25]}"
                        )
                    elif res.get("Website") or res.get("SDT"):
                        print(
                            f"[{processed:04d}/{len(pending_indices)}] [~] {comp[:26]:26} ({code:9}) -> Web: {res.get('Website', '')[:25]:25} | Phone: {res.get('SDT', '')}"
                        )
                    else:
                        print(f"[{processed:04d}/{len(pending_indices)}] [-] {comp[:26]:26} ({code:9}) -> Found on info.lt, no public contact")
                    cache[key] = {
                        "checked": True,
                        "Email": res.get("Email", ""),
                        "SDT": clean_phone_lt(res.get("SDT", "") or df.at[idx, "SDT"]),
                        "Website": res.get("Website", "") or df.at[idx, "Website"],
                        "Nguoi_Quan_Ly": res.get("Nguoi_Quan_Ly", "") or df.at[idx, "Nguoi_Quan_Ly"],
                        "Chuc_Danh": res.get("Chuc_Danh", "") or df.at[idx, "Chuc_Danh"],
                        "Dia_Chi": res.get("Dia_Chi", "") or df.at[idx, "Dia_Chi"],
                    }
                elif res and res.get("not_found"):
                    print(f"[{processed:04d}/{len(pending_indices)}] [x] {comp[:26]:26} ({code:9} | {city[:12]}) -> Not listed on info.lt")
                    cache[key] = {
                        "checked": True,
                        "Email": "",
                        "SDT": clean_phone_lt(df.at[idx, "SDT"]),
                        "Website": clean_text(df.at[idx, "Website"]),
                        "Nguoi_Quan_Ly": clean_text(df.at[idx, "Nguoi_Quan_Ly"]),
                        "Chuc_Danh": clean_text(df.at[idx, "Chuc_Danh"]),
                        "Dia_Chi": clean_text(df.at[idx, "Dia_Chi"]),
                    }
                else:
                    print(f"[{processed:04d}/{len(pending_indices)}] [!] {comp[:26]:26} ({code:9} | {city[:12]}) -> Temporary network fail (will retry)")

                if processed % 25 == 0:
                    save_cache(cache)
                    cur_em = export_and_sync_all_files(df)
                    print(
                        f"    [*] Checkpoint saved ({processed}/{len(pending_indices)} | Current valid emails: {cur_em:,} | +{newly_found} new)"
                    )

    save_cache(cache)
    final_emails = export_and_sync_all_files(df)

    print("\n" + "=" * 80)
    print("🏆  INFO.LT ENRICHMENT COMPLETED SUCCESSFULLY!")
    print(f"  Total companies processed  : {len(df):,}")
    print(f"  New Emails discovered      : +{newly_found:,}")
    print(f"  Total companies with Email : {final_emails:,} ({final_emails/len(df)*100:.1f}%)")
    print(f"  Master Enriched (1ENR)     : {OUTPUT_1ENR_PATH.name}")
    print(f"  Cold Mail 20-col (2COL)    : {OUTPUT_2COL_PATH.name}")
    print(f"  Only Emails Ready (READY)  : {OUTPUT_READY_PATH.name}")
    print(f"  Synced automatically to    : csdl_mlt/ & archive/lt_lithuania/")
    print("=" * 80 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Enrich Lithuanian Specialised Construction data via info.lt"
    )
    parser.add_argument("--limit", type=int, default=None, help="Limit number of companies to enrich")
    parser.add_argument("--workers", type=int, default=2, help="Number of concurrent worker threads (default: 2)")
    parser.add_argument("--retry-empty", action="store_true", help="Retry companies previously marked as not found")
    parser.add_argument("--input", type=str, default=None, help="Custom input CSV path")
    args = parser.parse_args()

    run_enrichment(
        limit=args.limit,
        workers=args.workers,
        retry_empty=args.retry_empty,
        input_file=args.input,
    )


if __name__ == "__main__":
    main()

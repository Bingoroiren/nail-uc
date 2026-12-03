# -*- coding: utf-8 -*-
"""
PREPROCESS & DEEP B2B EMAIL CRAWLER - LITHUANIA CLEANING SERVICES (LT_CLEN_GMAP)
================================================================================
Input:  data/raw/LT_CLEN_GMAP_0RAW.csv (or archive/lt_lithuania/LT_CLEN_GMAP_0RAW.csv)
Outputs:
  - LT_CLEN_GMAP_2COL.csv in project root (strictly deduplicated, 100% emails on top)
  - LT_CLEN_GMAP_1ENR.csv & LT_CLEN_GMAP_2COL.csv synced to archive/lt_lithuania/, data/formatted/, csdl_mlt/
  - Optional LT_CLEN_GMAP_ONLY_EMAILS_READY.csv ONLY when --export-ready is explicitly passed (Rule 13).
"""

from __future__ import annotations

import argparse
import csv
import html as html_lib
import json
import os
import re
import sys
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
ARCHIVE_DIR = ROOT_DIR / "archive" / "lt_lithuania"
FORMATTED_DIR = ROOT_DIR / "data" / "formatted"
RAW_DIR = ROOT_DIR / "data" / "raw"
CSDL_DIR = ROOT_DIR / "csdl_mlt"

RAW_CANDIDATES = [
    RAW_DIR / "LT_CLEN_GMAP_0RAW.csv",
    ARCHIVE_DIR / "LT_CLEN_GMAP_0RAW.csv",
    ROOT_DIR / "LT_CLEN_GMAP_0RAW.csv",
]

ENR1_NAME = "LT_CLEN_GMAP_1ENR.csv"
COL2_NAME = "LT_CLEN_GMAP_2COL.csv"
READY_NAME = "LT_CLEN_GMAP_ONLY_EMAILS_READY.csv"

CACHE_FILE = ROOT_DIR / "crawlmail" / "cache_clen_lt.json"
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
    "maps.google.com", "rekvizitai.vz.lt", "rekvizitai.lt", "vz.lt",
    "info.lt", "visalietuva.lt", "118.lt", "skelbiu.lt", "paslaugos.lt",
    "autoplius.lt", "aruodas.lt", "cvbankas.lt", "cvonline.lt", "cvmarket.lt",
    "wikipedia.org", "t.me", "whatsapp.com", "viber.com", "linktr.ee", "bit.ly",
}

FREE_BUILDER_DOMAINS = {
    "wixsite.com", "wix.com", "wordpress.com", "blogspot.com", "weebly.com",
    "webnode.page", "webnode.lt", "site123.me", "godaddysites.com",
    "netlify.app", "vercel.app", "business.site", "sites.google.com",
}

JUNK_EMAIL_DOMAINS = {
    "sentry.io", "sentry-next.wixpress.com", "wixpress.com", "wix.com",
    "wordpress.com", "wordpress.org", "squarespace.com", "weebly.com",
    "godaddy.com", "example.com", "example.org", "example.net", "pavyzdys.lt",
    "domain.com", "yourdomain.com", "yourcompany.com", "company.com", "email.com",
    "placeholder.com", "sample.com", "demo.com", "schema.org", "trustpilot.com",
    "bootstrapmade.com", "templatemonster.com", "themeforest.net",
} | SOCIAL_DIRECTORY_DOMAINS

JUNK_USERNAMES = {
    "youremail", "your-email", "your_email", "yourname", "your-name",
    "yourcompany", "someone", "nobody", "john.doe", "johndoe", "jane.doe",
    "vardas", "pavarde", "pavyzdys", "username", "sample", "demo",
    "no-reply", "noreply", "donotreply", "privacy", "gdpr", "cookies",
    "abuse", "security", "mailer-daemon", "sentry", "test",
}

FREE_WEBMAILS = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "live.com",
    "mail.lt", "inbox.lt", "one.lt", "delfi.lt", "zebra.lt", "erdves.lt",
    "takas.lt", "post.lt", "yandex.ru", "mail.ru",
}

GENERIC_WEBMAIL_PLACEHOLDERS = {
    ("info", "mail.lt"), ("info", "inbox.lt"), ("vardas", "gmail.com"),
    ("pavyzdys", "gmail.com"), ("test", "gmail.com"),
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

# Priority 10 Lithuania & English keywords (per crawl-mail SKILL.md)
LT_CONTACT_KEYWORDS = (
    "kontaktai", "kontakt", "susisiekite", "rekvizitai", "parasykite",
    "contact", "contact-us", "contacts", "get-in-touch",
)
LT_HR_KEYWORDS = (
    "karjera", "darbas", "personalas", "atranka", "komanda", "darbuotojai",
    "careers", "career", "jobs", "hr", "team",
)
LT_ABOUT_KEYWORDS = (
    "apie-mus", "apiemus", "apie", "paslaugos", "imone", "about", "about-us", "services",
)
LT_FALLBACK_PATHS = (
    "/kontaktai", "/kontaktai/", "/kontaktai.html", "/apie-mus", "/apie-mus/",
    "/karjera", "/darbas", "/rekvizitai", "/contact", "/contact-us", "/about", "/about-us",
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "lt-LT,lt;q=0.9,en-US;q=0.8,en;q=0.7",
}


def is_blacklisted_company(name: str) -> bool:
    if not name:
        return False
    n = unicodedata.normalize("NFKD", str(name)).lower()
    clean = "".join(c for c in n if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST_COMPANIES)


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


def clean_phone_lt(raw_phone: str) -> str:
    if not raw_phone or str(raw_phone).strip().lower() == "nan":
        return ""
    p = str(raw_phone).strip().lstrip("'")
    p = re.sub(r"^tel:\s*", "", p, flags=re.I)
    digits = re.sub(r"[^\d]", "", p)
    if not digits:
        return ""
    if digits.startswith("00370"):
        digits = digits[2:]
    elif len(digits) == 9 and digits[0] in ("8", "0"):
        digits = "370" + digits[1:]
    elif len(digits) == 8:
        digits = "370" + digits
    if digits.startswith("370") and len(digits) == 11:
        return f"'+370 {digits[3:]}"
    return f"'{p}" if p.startswith("+") else f"'+{digits}"


def normalize_website(url: str) -> tuple[str, str]:
    if not url or str(url).strip().lower() == "nan":
        return "", ""
    u = str(url).strip()
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    try:
        p = urllib.parse.urlparse(u)
        dom = p.netloc.lower().replace("www.", "").split(":")[0]
        if not dom or "." not in dom:
            return "", ""
        if "facebook.com" in dom or "fb.com" in dom:
            if any(x in u.lower() for x in ("sharer", "share.php", "plugins/")):
                return "", ""
            return "", u.split("?")[0].rstrip("/")
        if any(bd == dom or dom.endswith("." + bd) for bd in SOCIAL_DIRECTORY_DOMAINS | FREE_BUILDER_DOMAINS):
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


def score_email_b2b_lt(email: str, website_domain: str = "") -> int:
    e = clean_email(email)
    if not e:
        return -1
    u, d = e.split("@", 1)
    score = 10
    clean_d = website_domain.lower().replace("www.", "").split("/")[0] if website_domain else ""
    is_free = d in FREE_WEBMAILS
    if clean_d and (clean_d in d or d in clean_d):
        score += 60
    elif not is_free and d.endswith(".lt"):
        score += 15

    if is_free:
        score += 5
    elif u in {"hr", "karjera", "darbas", "personalas", "atranka", "cv", "jobs", "job", "career", "careers", "recruitment"}:
        score += 50
    elif u in {"vadovas", "direktorius", "valdyba", "ceo", "director", "manager", "owner", "sales", "pardavimai"}:
        score += 45
    elif u in {"info", "kontaktai", "biuras", "administracija", "office", "contact", "mail", "uzsakymai", "labas"}:
        score += 40
    elif "." in u and score >= 70:
        score += 25
    elif u in {"support", "help", "admin", "saskaitos", "buhalterija"}:
        score += 5
    return score


def select_best_email(emails: set[str] | list[str], domain: str = "") -> str:
    valid = [clean_email(e) for e in emails if e]
    valid = [e for e in set(valid) if e and score_email_b2b_lt(e, domain) > 0]
    if not valid:
        return ""
    return max(valid, key=lambda e: score_email_b2b_lt(e, domain))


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


def fetch_web_html(session: c_requests.Session, url: str, timeout: float = 8.0) -> tuple[str, str]:
    for verify in (True, False):
        try:
            r = session.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True, verify=verify)
            if r.status_code == 200:
                return r.text or "", str(r.url)
            if r.status_code in (403, 404, 410):
                return "", str(r.url)
        except Exception:
            pass
    return "", url


def crawl_website_for_email(web_url: str, existing_fb: str = "") -> tuple[str, str, str]:
    session = c_requests.Session(impersonate="chrome124")
    found_emails: set[str] = set()
    email_src = ""
    fb_url = existing_fb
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
                if any(k in combined for k in LT_CONTACT_KEYWORDS):
                    priority_links[full_norm] = max(priority_links.get(full_norm, 0), 10)
                elif any(k in combined for k in LT_HR_KEYWORDS):
                    priority_links[full_norm] = max(priority_links.get(full_norm, 0), 8)
                elif any(k in combined for k in LT_ABOUT_KEYWORDS):
                    priority_links[full_norm] = max(priority_links.get(full_norm, 0), 5)

        best_home = select_best_email(found_emails, domain)
        if best_home and score_email_b2b_lt(best_home, domain) >= 95:
            return best_home, email_src, fb_url

        ordered = sorted(priority_links.items(), key=lambda x: -x[1])
        queue = [u for u, _ in ordered[:8]]
        if not queue:
            seen = {root.rstrip("/")}
            for gp in LT_FALLBACK_PATHS:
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
                if score_email_b2b_lt(new_best, domain) >= 90:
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


def load_cache() -> dict[str, dict]:
    if CACHE_FILE.exists():
        try:
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_cache(cache: dict[str, dict]) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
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


def _norm_key(val: object) -> str:
    s = clean_address(val).lower()
    n = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in n if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def deduplicate_2col_df(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    stats = {"addr_dups": 0, "email_dups": 0, "phone_dups": 0}
    work = df.copy()
    work["Địa chỉ"] = work["Địa chỉ"].apply(clean_address)

    def _rich(r: pd.Series) -> tuple[int, int, int, int]:
        em = str(r.get("Email", "")).strip()
        web = str(r.get("Liên Hệ", "")).strip().lower()
        has_real_web = int(bool(web and "google.com/maps" not in web))
        return (
            1 if em else 0,
            has_real_web,
            1 if str(r.get("SĐT", "")).strip() else 0,
            len(str(r.get("Địa chỉ", "")).strip()),
        )

    work["_rich"] = work.apply(_rich, axis=1)
    work = work.sort_values(by="_rich", ascending=False).reset_index(drop=True)

    work["_k_ca"] = work.apply(lambda r: f"{_norm_key(r['Công ty'])}||{_norm_key(r['Địa chỉ'])}", axis=1)
    before_ca = len(work)
    work = work.drop_duplicates(subset=["_k_ca"], keep="first").reset_index(drop=True)
    stats["addr_dups"] = before_ca - len(work)

    has_em = work[work["Email"].astype(str).str.strip() != ""].copy()
    no_em = work[work["Email"].astype(str).str.strip() == ""].copy()
    before_em = len(has_em)
    has_em["_k_em"] = has_em["Email"].astype(str).str.strip().str.lower()
    has_em = has_em.drop_duplicates(subset=["_k_em"], keep="first").drop(columns=["_k_em"])
    stats["email_dups"] = before_em - len(has_em)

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


def export_all_outputs(
    rows: list[dict],
    blocked_emails: set[str],
    blocked_domains: set[str],
    export_ready: bool = False,
) -> tuple[int, int]:
    cleaned: list[dict] = []
    for r in rows:
        name = str(r.get("Name", "")).strip()
        if not name or is_blacklisted_company(name):
            continue
        em = clean_email(r.get("Email", ""))
        if em and "@" in em:
            dom = em.split("@", 1)[1]
            if em in blocked_emails or (dom not in FREE_WEBMAILS and dom in blocked_domains):
                em = ""
        rc = dict(r)
        rc["Phone"] = clean_phone_lt(rc.get("Phone", ""))
        rc["Address"] = clean_address(rc.get("Address", "")) or "Lithuania"
        rc["Email"] = em
        if not em:
            rc["Email_Source"] = ""
        cleaned.append(rc)

    df_1enr = pd.DataFrame(cleaned)

    rows_2col = []
    for r in cleaned:
        em = r.get("Email", "")
        web = r.get("Website", "") or r.get("Facebook_URL", "") or r.get("URL", "")
        rows_2col.append({
            "No.": "",
            "Công ty": r.get("Name", ""),
            "Chức danh": "Direktorius / Vadovas",
            "Người liên hệ": "",
            "SĐT": r.get("Phone", ""),
            "Liên Hệ": web,
            "Email": em,
            "Liên Hệ mail": r.get("Email_Source", "") if em else "",
            "Địa chỉ": r.get("Address", "Lithuania"),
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
            "Category": f"{r.get('Category', '')} [{r.get('Search_Query', '')}]".strip(),
        })

    df_2col, _ = deduplicate_2col_df(pd.DataFrame(rows_2col, columns=COLUMNS_20))

    ROOT_DIR.mkdir(parents=True, exist_ok=True)
    df_2col.to_csv(ROOT_DIR / COL2_NAME, index=False, encoding="utf-8-sig")

    for folder in (FORMATTED_DIR, ARCHIVE_DIR, CSDL_DIR):
        folder.mkdir(parents=True, exist_ok=True)
        df_1enr.to_csv(folder / ENR1_NAME, index=False, encoding="utf-8-sig")
        df_2col.to_csv(folder / COL2_NAME, index=False, encoding="utf-8-sig")

    ready_df = df_2col[df_2col["Email"].astype(str).str.strip() != ""].copy()
    ready_df["No."] = range(1, len(ready_df) + 1)
    if export_ready:
        for folder in (ROOT_DIR, FORMATTED_DIR, ARCHIVE_DIR, CSDL_DIR):
            ready_df.to_csv(folder / READY_NAME, index=False, encoding="utf-8-sig")

    return len(df_2col), len(ready_df)


def main() -> None:
    parser = argparse.ArgumentParser(description="Preprocess LT_CLEN_GMAP_0RAW & crawl B2B emails")
    parser.add_argument("--export-ready", action="store_true", help="Explicitly export extra _ONLY_EMAILS_READY.csv file")
    args = parser.parse_args()

    src = next((p for p in RAW_CANDIDATES if p.exists() and p.stat().st_size > 0), None)
    if not src:
        print("[-] Chua tim thay file LT_CLEN_GMAP_0RAW.csv. Hay chay src\\scraper_clen_lt.py truoc.", flush=True)
        return

    print("=" * 80, flush=True)
    print("  PREPROCESS & DEEP EMAIL CRAWLER - LITHUANIA CLEANING SERVICES (LT_CLEN_GMAP)", flush=True)
    print(f"  Input Raw : {src}", flush=True)
    print("=" * 80, flush=True)

    df_raw = pd.read_csv(src, encoding="utf-8-sig", dtype=str).fillna("")
    print(f"[*] Loaded raw rows: {len(df_raw):,}", flush=True)

    seen_keys = set()
    cleaned_rows = []
    for _, r in df_raw.iterrows():
        name = str(r.get("Name", "")).strip()
        if not name or is_blacklisted_company(name):
            continue
        pid = str(r.get("Place_ID", "")).strip().lower()
        phone = clean_phone_lt(r.get("Phone", ""))
        web, fb = normalize_website(r.get("Website", ""))
        key = pid if pid else f"{name.lower()}::{phone}::{web}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        row_d = r.to_dict()
        row_d["Address"] = clean_address(row_d.get("Address", ""))
        row_d["Phone"] = phone
        row_d["Website"] = web
        row_d["Facebook_URL"] = fb
        row_d["Email"] = ""
        row_d["Email_Source"] = ""
        cleaned_rows.append(row_d)

    print(f"[+] Unique valid companies after Place_ID dedup & blacklist: {len(cleaned_rows):,}", flush=True)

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

    print(f"[*] Crawling {len(to_crawl):,} websites/Facebook pages for Lithuania B2B emails...", flush=True)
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
                    print(f"  [{done}/{len(to_crawl)}] + {em:<32} | {cleaned_rows[idx]['Name']}", flush=True)
                if fb_u and not cleaned_rows[idx]["Facebook_URL"]:
                    cleaned_rows[idx]["Facebook_URL"] = fb_u
                if done % 20 == 0:
                    save_cache(cache)

    save_cache(cache)
    total_cnt, email_cnt = export_all_outputs(cleaned_rows, blocked_emails, blocked_domains, export_ready=args.export_ready)
    print("\n" + "=" * 80, flush=True)
    print("  HOAN TAT TIEN XU LY & CAO EMAIL LITVA (LT_CLEN_GMAP)", flush=True)
    print(f"  - Tong dong sach sau loc trung: {total_cnt:,}", flush=True)
    print(f"  - So Email duy nhat san sang  : {email_cnt:,}", flush=True)
    print(f"  - File Cold Mail (root)       : {ROOT_DIR / COL2_NAME}", flush=True)
    if args.export_ready:
        print(f"  - File ONLY EMAILS READY      : {ROOT_DIR / READY_NAME}", flush=True)
    print("=" * 80, flush=True)


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
DATA ENRICHMENT - LITHUANIAN TRANSPORT COMPANIES VIA INFO.LT (NACE 49.4, 49.31, 49.32, 49.39)
CHẾ ĐỘ KẾT NỐI GOOGLE CHROME THẬT (PORT 9222) - VƯỢT CLOUDFLARE 403
=============================================================================================
Input:  csdl_mlt/LT_TRNS_LTOR_0RAW.csv (hoặc archive/lt_lithuania/LT_TRNS_LTOR_0RAW.csv)
Output:
  - LT_TRNS_INLT_1ENR.csv (Master enriched dataset)
  - LT_TRNS_INLT_2COL.csv (Cold Mail 20-column format, email rows sorted first)
  - LT_TRNS_INLT_ONLY_EMAILS_READY.csv (Filtered ready-to-send campaign rows)
  - crawlmail/cache_enrich_infolt_lt_trns.json (Atomic resume checkpoint)
  - Đồng bộ sang csdl_mlt/ & archive/lt_lithuania/
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import csv
import glob
import json
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import unicodedata
import urllib.parse
from pathlib import Path

import curl_cffi.requests as c_requests
import pandas as pd
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
CSDL_DIR = ROOT_DIR / "csdl_mlt"
ARCHIVE_DIR = ROOT_DIR / "archive" / "lt_lithuania"
CRAWLMAIL_DIR = ROOT_DIR / "crawlmail"

INPUT_CSV_CANDIDATES = [
    CSDL_DIR / "LT_TRNS_LTOR_0RAW.csv",
    ARCHIVE_DIR / "LT_TRNS_LTOR_0RAW.csv",
    ROOT_DIR / "LT_TRNS_LTOR_0RAW.csv",
    ROOT_DIR / "LT_TRNS_LTOR_2COL.csv",
]

OUTPUT_1ENR_PATH = ROOT_DIR / "LT_TRNS_INLT_1ENR.csv"
OUTPUT_2COL_PATH = ROOT_DIR / "LT_TRNS_INLT_2COL.csv"
OUTPUT_READY_PATH = ROOT_DIR / "LT_TRNS_INLT_ONLY_EMAILS_READY.csv"
CACHE_FILE = CRAWLMAIL_DIR / "cache_enrich_infolt_lt_trns.json"
TRACKER_FILE = ROOT_DIR / "Mail Tracker - mail.csv"
USER_DATA_DIR = ROOT_DIR / "chrome_user_data" / "native_chrome"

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

PERMANENT_BLACKLIST_COMPANIES = (
    "scandi standard",
    "scandi-standard",
    "scandi standart",
    "biliarta",
    "daigre",
    "daigrė",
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

FREE_WEBMAILS = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "inbox.lt",
    "one.lt", "zebra.lt", "takas.lt", "mail.ru", "yandex.ru",
}

SOCIAL_OR_DIRECTORY_DOMAINS = (
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "youtube.com",
    "twitter.com", "x.com", "tiktok.com", "info.lt", "rekvizitai.vz.lt",
    "litorg.cc", "spec.lt", "verslas.lt", "delfi.lt", "15min.lt",
)

CONTACT_PRIMARY_KEYWORDS = ("kontaktai", "kontakt", "contact", "get-in-touch", "rekvizitai")
CONTACT_HR_KEYWORDS = (
    "karjera", "darbas", "careers", "career", "jobs", "cv", "atranka", "personalo",
    "idarbinimas", "darbuotojai", "siulome-darba", "vairuotoj", "drivers",
)
CONTACT_TRNS_KEYWORDS = (
    "apie-mus", "about", "paslaugos", "logistika", "transportas", "komanda", "team",
)
BALTIC_FALLBACK_PATHS = (
    "/kontaktai", "/kontaktai.html", "/kontaktai.php",
    "/karjera", "/darbas", "/cv", "/atranka",
    "/apie-mus", "/paslaugos", "/contact", "/contact-us",
    "/about-us", "/careers", "/jobs",
)

HR_USERNAMES = {
    "karjera", "cv", "atranka", "personalo", "personalas", "darbas", "hr",
    "jobs", "recruitment", "work", "career", "careers", "talent", "people",
    "idarbinimas", "atrankos", "personaloatranka", "drivers", "vairuotojai",
}
EXEC_USERNAMES = {
    "direktorius", "vadovas", "ceo", "director", "valdymas", "manager",
    "owner", "savininkas", "general", "valdyba", "prezidentas", "pirmininkas",
}
COMMERCIAL_USERNAMES = {
    "logistika", "transport", "transportas", "dispecerine", "ekspedicija",
    "komercija", "pardavimai", "uzsakymai", "sales", "prekyba", "b2b",
}
OFFICIAL_USERNAMES = {
    "info", "kontaktai", "kontakt", "contact", "biuras", "office",
    "administracija", "sekretoriatas", "bendras", "mail", "hello",
}


def clean_text(val) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    text = str(val)
    if text.lower() == "nan":
        return ""
    for bad in ("\u00a0", "\xa0", "&nbsp;", "\u200b", "\ufeff"):
        text = text.replace(bad, " ")
    return re.sub(r"\s+", " ", text).strip()


def is_blacklisted_company(name: str) -> bool:
    if not name:
        return False
    norm = unicodedata.normalize("NFKD", str(name)).lower()
    clean = "".join(c for c in norm if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST_COMPANIES)


def clean_phone_lt(phone_str: str) -> str:
    if not phone_str or str(phone_str).strip().lower() == "nan":
        return ""
    raw = str(phone_str).strip().lstrip("'")
    digits = re.sub(r"[^\d+]", "", raw)
    if not digits:
        return ""
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("+"):
        digits = digits[1:]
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
    return f"'+{digits}"


def clean_email(email_str: str) -> str:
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
    elif d in FREE_WEBMAILS:
        score += 10
    elif u in ("support", "admin", "help", "webmaster", "buhalterija", "saskaitos"):
        score += 5
    return score


def select_best_email(emails: list[str] | set[str], domain: str = "") -> str:
    valid = [clean_email(e) for e in emails if e]
    valid = [e for e in set(valid) if e and score_email_b2b_lt(e, domain) > 0]
    if not valid:
        return ""
    return max(valid, key=lambda e: score_email_b2b_lt(e, domain))


def normalize_company_name(name: str) -> str:
    raw = re.sub(r"\([^\)]*\)|\[[^\]]*\]", " ", str(name or ""))
    norm = unicodedata.normalize("NFKD", raw).lower()
    ascii_name = "".join(c for c in norm if not unicodedata.combining(c))
    legal_forms = ("uab", "mb", "ab", "ii", "vsi", "tub", "kub", "vi", "filialas", "atstovybe", "uzdaroji", "akcine", "bendrove")
    for lf in legal_forms:
        ascii_name = re.sub(rf"\b{lf}\b", " ", ascii_name)
    return " ".join(re.sub(r"[^a-z0-9]", " ", ascii_name).split())


def is_valid_name_match(csv_name: str, candidate_name: str) -> bool:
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
    low = (url_str or "").lower()
    return bool(low and not any(bad in low for bad in SOCIAL_OR_DIRECTORY_DOMAINS))


def is_cloudflare_html(html_text: str, title: str = "") -> bool:
    """Detect active Cloudflare challenge page without false-positives on normal info.lt pages."""
    t_low = (title or "").lower()
    if any(k in t_low for k in ("just a moment", "luktelėkite", "attention required", "one more step", "checking your browser")):
        return True
    if not html_text:
        return False
    low = html_text.lower()
    # If real info.lt page elements already exist, it's NOT a Cloudflare gate
    if any(marker in low for marker in ("pavadinimas_paprastas", "action=ieskoti", 'name="q"', "imones", "įmonės")):
        if "<title>just a moment" not in low:
            return False
    return (
        "<title>just a moment" in low
        or "verify you are human" in low
        or 'id="challenge-running"' in low
        or 'id="challenge-stage"' in low
        or 'id="challenge-form"' in low
    )


def extract_emails_from_html(html_text: str) -> set[str]:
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
    if any(kw in label for kw in CONTACT_PRIMARY_KEYWORDS):
        return 12
    if any(kw in label for kw in CONTACT_HR_KEYWORDS):
        return 10
    if any(kw in label for kw in CONTACT_TRNS_KEYWORDS):
        return 8
    return 0


def crawl_website_for_email(site_url: str) -> str:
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
        resp = c_requests.get(u_str, impersonate="chrome124", timeout=5.0, verify=False)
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
    prioritized: dict[str, tuple[int, str]] = {}
    seen_paths = {u_str.rstrip("/"), base_url.rstrip("/")}

    for a in soup.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        full_u = urllib.parse.urljoin(base_url, href)
        clean_u = full_u.split("#")[0].rstrip("/")
        if not clean_u.startswith(base_url) or clean_u in seen_paths:
            continue
        if any(clean_u.lower().endswith(ext) for ext in INVALID_EXTS):
            continue
        label = (a.get_text(" ", strip=True) + " " + href).lower()
        prio = link_priority(label)
        if prio > 0 and (clean_u not in prioritized or prio > prioritized[clean_u][0]):
            prioritized[clean_u] = (prio, clean_u)

    for sp in BALTIC_FALLBACK_PATHS:
        guess_u = f"{base_url.rstrip('/')}{sp}".rstrip("/")
        if guess_u not in seen_paths and guess_u not in prioritized:
            prioritized[guess_u] = (2, guess_u)

    ordered = sorted(prioritized.values(), key=lambda x: -x[0])
    for _, sub_url in ordered[:8]:
        try:
            sub_resp = c_requests.get(sub_url, impersonate="chrome124", timeout=4.5, verify=False)
            if sub_resp.status_code == 200:
                emails.update(extract_emails_from_html(sub_resp.text))
                best = select_best_email(emails, domain)
                if best and score_email_b2b_lt(best, domain) >= 90:
                    return best
        except Exception:
            pass

    return select_best_email(emails, domain)


def ensure_chrome_connected_page(browser):
    if not browser.contexts:
        raise RuntimeError("Google Chrome connected over CDP has no active contexts!")
    context = browser.contexts[0]
    for pg in context.pages:
        if "info.lt" in (pg.url or "").lower():
            return pg, pg.url
    page = context.pages[0] if context.pages else None
    return page, (page.url if page else "")


async def is_page_cloudflare_gated(page) -> bool:
    """Accurately check live Playwright page DOM & title for Cloudflare challenge."""
    try:
        title = (await page.title() or "").lower()
        if any(k in title for k in ("just a moment", "luktelėkite", "attention required", "one more step", "checking your browser")):
            return True
        # Real info.lt search/catalog DOM means clearance succeeded
        real_dom = await page.query_selector("input[name='q'], form[action*='ieskoti'], h2.pavadinimas_paprastas, .kont_tel, #ieskoti")
        if real_dom is not None:
            return False
        cf_dom = await page.query_selector("#challenge-stage, #challenge-running, #challenge-form, iframe[src*='challenges.cloudflare.com']")
        if cf_dom is not None:
            return True
        html = await page.content()
        return is_cloudflare_html(html, title)
    except Exception:
        return True


async def wait_cloudflare_clearance(page, url: str) -> bool:
    """Open URL visibly in Chrome, ring bell if Cloudflare Turnstile appears, wait until cleared."""
    try:
        cur = (page.url or "").lower()
        if "info.lt" not in cur or url != "https://www.info.lt/en":
            await page.goto(url, wait_until="domcontentloaded", timeout=20000)
    except Exception:
        pass
    await asyncio.sleep(1.5)

    if not await is_page_cloudflare_gated(page):
        return True

    print("\a", flush=True)
    print("\n" + "=" * 75, flush=True)
    print("[CLOUDFLARE TURNSTILE] Cua so Chrome dang yeu cau xac thuc nguoi dung!", flush=True)
    print("-> Vui long CLICK vao o 'Verify you are human' tren Google Chrome.", flush=True)
    print("-> Script se tu dong tiep tuc ngay sau khi vuot xong...", flush=True)
    print("=" * 75 + "\n", flush=True)

    for i in range(120):
        await asyncio.sleep(1.5)
        if not await is_page_cloudflare_gated(page):
            print("[+] Da vuot Cloudflare thanh cong! Tiep tuc lam giau...", flush=True)
            return True
        if i > 0 and i % 10 == 0:
            try:
                t = await page.title()
                print(f"    [...] Van dang cho xac thuc tren Chrome (Tab: {page.url} | Title: {t})", flush=True)
            except Exception:
                pass
    return False


async def fetch_html_in_chrome(page, url: str) -> tuple[str, bool]:
    """Return (html_text, is_cloudflare_blocked)."""
    try:
        res = await page.evaluate(f'''async () => {{
            try {{
                const r = await fetch("{url}", {{ credentials: "include" }});
                const txt = await r.text();
                return r.status + "|||" + txt;
            }} catch (e) {{
                return "ERR|||" + e.toString();
            }}
        }}''')
        if res and "|||" in res:
            st, body = res.split("|||", 1)
            if st == "200" and len(body) > 500 and not is_cloudflare_html(body):
                return body, False
            if st == "403" or is_cloudflare_html(body):
                return "", True
    except Exception:
        pass

    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=15000)
        await asyncio.sleep(0.4)
        if await is_page_cloudflare_gated(page):
            return "", True
        return await page.content(), False
    except Exception:
        return "", False


async def resolve_infolt_detail_url_cdp(page, comp_code: str, comp_name: str) -> tuple[str | None, bool, bool]:
    """Return (detail_url, saw_valid_response, hit_cloudflare)."""
    saw_resp = False
    clean_code = re.sub(r"\D", "", str(comp_code or "").strip())
    if len(clean_code) in (7, 8, 9):
        search_url = f"https://www.info.lt/en?action=ieskoti&page=imones&view=detali&FirmCode={clean_code}"
        html, cf = await fetch_html_in_chrome(page, search_url)
        if cf:
            return None, False, True
        if html:
            saw_resp = True
            soup = BeautifulSoup(html, "html.parser")
            a = soup.select_one("h2.pavadinimas_paprastas a[href]")
            if a:
                return a["href"], True, False

    if comp_name:
        clean_q = re.sub(r"\([^\)]*\)|\[[^\]]*\]", "", comp_name).strip()
        clean_q = re.sub(r"\b(UAB|MB|AB|IĮ|VšĮ|TŪB|KŪB|VĮ|VI)\b", "", clean_q, flags=re.I).strip(" ,-\"'")
        if clean_q:
            search_url = f"https://www.info.lt/en?action=ieskoti&page=imones&view=greita&q={urllib.parse.quote_plus(clean_q)}"
            html, cf = await fetch_html_in_chrome(page, search_url)
            if cf:
                return None, False, True
            if html:
                saw_resp = True
                soup = BeautifulSoup(html, "html.parser")
                for h2 in soup.find_all("h2", class_="pavadinimas_paprastas"):
                    a = h2.find("a", href=True)
                    if a and is_valid_name_match(comp_name, a.get_text(" ", strip=True)):
                        return a["href"], True, False

    return None, saw_resp, False


async def search_and_enrich_cdp(page, comp_code: str, comp_name: str) -> dict | None:
    detail_url, saw_resp, cf = await resolve_infolt_detail_url_cdp(page, comp_code, comp_name)
    if cf:
        return {"cloudflare": True}
    if not detail_url:
        return {"checked": True, "not_found": True} if saw_resp else None

    det_html, cf2 = await fetch_html_in_chrome(page, detail_url)
    if cf2:
        return {"cloudflare": True}
    if not det_html:
        return None

    soup = BeautifulSoup(det_html, "html.parser")
    found_emails: list[str] = []
    found_phones: list[str] = []
    found_website = ""
    manager_name = ""
    manager_title = "Vadovas / Direktorius"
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
            manager_title = clean_text(c4.get_text()) or "Vadovas / Direktorius"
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
        best_email = await asyncio.to_thread(crawl_website_for_email, found_website)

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
    em = rec.get("Email", "")
    if em:
        ce = clean_email(em)
        if ce:
            df.at[idx, "Email"] = ce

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


def seed_cache_from_existing_infolt_caches(cache: dict, valid_codes: set[str]) -> int:
    """Borrow already-enriched Info.lt records from other LT industry caches by Company_Code."""
    seeded = 0
    for p_str in glob.glob(str(CRAWLMAIL_DIR / "cache_enrich_infolt_lt_*.json")):
        p = Path(p_str)
        if p == CACHE_FILE:
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                other = json.load(f)
            if not isinstance(other, dict):
                continue
            for code, rec in other.items():
                if code in valid_codes and code not in cache and isinstance(rec, dict):
                    if rec.get("Email") or rec.get("Website") or rec.get("SDT"):
                        cache[code] = dict(rec)
                        seeded += 1
        except Exception:
            pass
    return seeded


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


def save_cache(cache: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = CACHE_FILE.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, CACHE_FILE)


def export_and_sync_all_files(df: pd.DataFrame, blocked_emails: set[str], blocked_domains: set[str]) -> int:
    df_out = df.copy()
    if "Cong ty" in df_out.columns:
        df_out = df_out[~df_out["Cong ty"].apply(is_blacklisted_company)].reset_index(drop=True)

    df_out["SDT"] = df_out["SDT"].apply(clean_phone_lt)
    df_out["Email"] = df_out["Email"].apply(clean_email)

    # Clear emails matching Mail Tracker bounces/replies
    for idx in range(len(df_out)):
        em = df_out.at[idx, "Email"]
        if em and "@" in em:
            dom = em.split("@", 1)[1]
            if em in blocked_emails or (dom not in FREE_WEBMAILS and dom in blocked_domains):
                df_out.at[idx, "Email"] = ""

    has_em = df_out[df_out["Email"] != ""].copy()
    no_em = df_out[df_out["Email"] == ""].copy()
    df_sorted = pd.concat([has_em, no_em], ignore_index=True)
    df_sorted["No."] = range(1, len(df_sorted) + 1)
    df_sorted.to_csv(OUTPUT_1ENR_PATH, index=False, encoding="utf-8-sig")

    coldmail_rows = []
    for _, r in df_sorted.iterrows():
        comp_name = clean_text(r.get("Cong ty", ""))
        manager = clean_text(r.get("Nguoi_Quan_Ly", ""))
        title = clean_text(r.get("Chuc_Danh", "")) or ("Direktorius" if manager else "Vadovas / Transport Manager")
        web_val = clean_text(r.get("Website", ""))
        email_val = clean_email(r.get("Email", ""))
        phone_val = clean_phone_lt(r.get("SDT", ""))
        city_val = clean_text(r.get("City", ""))
        addr_val = clean_text(r.get("Dia_Chi", "")) or clean_text(r.get("Dia chi", ""))
        if not addr_val and city_val:
            addr_val = f"{city_val}, Lithuania"

        cat_val = clean_text(r.get("Category", "")) or clean_text(r.get("Catalog_Name", "")) or "Road Transport (Lithuania)"
        emp_val = clean_text(r.get("So_Nhan_Vien", ""))
        han_tuyen_str = f"Darbuotojai: {emp_val}" if emp_val and emp_val != "—" else ""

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
                "Check gửi": "Chưa gửi" if email_val else "",
                "Last Subject": "",
                "Last Body HTML": "",
                "Trạng thái Reply": "",
                "Lần Follow-up": "0",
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


def load_clean_dataframe(custom_input: Path | str | None = None) -> tuple[pd.DataFrame, Path]:
    target_path = Path(custom_input) if custom_input else None
    if target_path is None or not target_path.exists():
        for cand in INPUT_CSV_CANDIDATES:
            if cand.exists():
                target_path = cand
                break
    if target_path is None or not target_path.exists():
        raise FileNotFoundError("Could not find LT_TRNS_LTOR_0RAW.csv or LT_TRNS_LTOR_2COL.csv")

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
            lien_he = str(df.at[idx].get("Liên Hệ", "") or df.at[idx].get("Detail_URL", "") or "")
            m_code = re.search(r"/company/(\d+)/", lien_he)
            if m_code:
                df.at[idx, "Company_Code"] = m_code.group(1)

    if "City" not in df.columns:
        df["City"] = ""
        for idx in range(len(df)):
            addr = str(df.at[idx].get("Địa chỉ", "") or df.at[idx].get("Dia chi", "") or "")
            if addr:
                df.at[idx, "City"] = addr.split(",")[0].replace("Lithuania", "").strip()

    for col in ("Website", "Email", "SDT", "Nguoi_Quan_Ly", "Chuc_Danh", "Dia_Chi"):
        if col not in df.columns:
            df[col] = ""
    return df, target_path


async def run_enrichment_async(
    limit: int | None = None,
    retry_empty: bool = False,
    input_file: Path | str | None = None,
    cdp_port: int = 9222,
    reset_cache: bool = False,
    seed_only: bool = False,
) -> None:
    df, used_input = load_clean_dataframe(input_file)
    blocked_emails, blocked_domains = load_tracker_blocks()

    print("=" * 80, flush=True)
    print("  DATA ENRICHMENT - LITHUANIA TRANSPORT VIA INFO.LT (NACE 49.4 + 49.3x)", flush=True)
    print(f"  Mode        : Google Chrome Real CDP (Port {cdp_port})", flush=True)
    print(f"  Input CSV   : {used_input}", flush=True)
    print(f"  Master 1ENR : {OUTPUT_1ENR_PATH.name}", flush=True)
    print(f"  ColdMail    : {OUTPUT_2COL_PATH.name}", flush=True)
    print(f"  Ready Only  : {OUTPUT_READY_PATH.name}", flush=True)
    print("=" * 80, flush=True)

    cache: dict[str, dict] = {}
    if CACHE_FILE.exists() and not reset_cache:
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                cache = json.load(f)
            print(f"[*] Loaded {len(cache):,} entries from {CACHE_FILE.name}.", flush=True)
        except Exception as e:
            print(f"[!] Could not load cache: {e}", flush=True)

    valid_codes = set(df["Company_Code"].astype(str).str.strip()) - {""}
    seeded = seed_cache_from_existing_infolt_caches(cache, valid_codes)
    if seeded:
        print(f"[+] Pre-seeded +{seeded:,} hits from existing Info.lt industry caches!", flush=True)
        save_cache(cache)

    pending_indices: list[int] = []
    cached_emails = 0

    for idx, row in df.iterrows():
        comp = clean_text(row.get("Cong ty", ""))
        code = clean_text(row.get("Company_Code", ""))
        key = code if code else comp

        rec = cache.get(key) or cache.get(comp.lower())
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
        f"[*] Total: {len(df):,} | Pre-cached Email: {cached_emails:,} | Pending Info.lt lookup: {len(pending_indices):,}\n",
        flush=True,
    )

    if seed_only or not pending_indices:
        total_em = export_and_sync_all_files(df, blocked_emails, blocked_domains)
        print(f"[+] Exported files! Current valid emails: {total_em:,}", flush=True)
        return

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(1.0)
    is_open = sock.connect_ex(("127.0.0.1", cdp_port)) == 0
    sock.close()

    if not is_open:
        print(f"[*] Launching Google Chrome (headless=False) on CDP port {cdp_port}...", flush=True)
        chrome_candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ]
        chrome_exe = next((p for p in chrome_candidates if os.path.exists(p)), None)
        if not chrome_exe:
            print("[ERROR] Google Chrome executable not found!", flush=True)
            return
        USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(
            [
                chrome_exe,
                f"--remote-debugging-port={cdp_port}",
                f"--user-data-dir={USER_DATA_DIR}",
                "--no-first-run",
                "--no-default-browser-check",
                "--start-maximized",
                "https://www.info.lt/en",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(20):
            await asyncio.sleep(0.5)
            s_chk = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s_chk.settimeout(0.5)
            ok = s_chk.connect_ex(("127.0.0.1", cdp_port)) == 0
            s_chk.close()
            if ok:
                break

    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
            print(f"[+] Connected to Chrome CDP on port {cdp_port}!", flush=True)
        except Exception as e:
            print(f"[ERROR] Failed connecting CDP port {cdp_port}: {e}", flush=True)
            return

        page, current_url = ensure_chrome_connected_page(browser)
        if not page:
            page = await browser.contexts[0].new_page()

        cleared = await wait_cloudflare_clearance(page, "https://www.info.lt/en")
        if not cleared:
            print("[-] Cloudflare was not cleared in time. Exiting safely.", flush=True)
            return

        processed = 0
        newly_found = 0

        for idx in pending_indices:
            row = df.loc[idx]
            comp = clean_text(row.get("Cong ty", ""))
            code = clean_text(row.get("Company_Code", ""))
            city = clean_text(row.get("City", ""))
            key = code if code else comp

            processed += 1
            await asyncio.sleep(random.uniform(0.25, 0.55))
            res = await search_and_enrich_cdp(page, code, comp)

            if res and res.get("cloudflare"):
                test_u = f"https://www.info.lt/en?action=ieskoti&page=imones&view=detali&FirmCode={code}" if code else "https://www.info.lt/en"
                if await wait_cloudflare_clearance(page, test_u):
                    res = await search_and_enrich_cdp(page, code, comp)
                else:
                    print("[-] Stopping safely due to unresolved Cloudflare.", flush=True)
                    break

            if res and not res.get("not_found") and not res.get("cloudflare"):
                apply_cache_record(df, idx, res)
                if res.get("Email"):
                    newly_found += 1
                    print(
                        f"[{processed:04d}/{len(pending_indices)}] [+] {comp[:28]:28} ({code:9}) -> {res['Email']:30} | Tel: {res.get('SDT', '')}",
                        flush=True,
                    )
                elif res.get("Website") or res.get("SDT"):
                    print(
                        f"[{processed:04d}/{len(pending_indices)}] [~] {comp[:28]:28} ({code:9}) -> Web: {res.get('Website', '')[:25]:25} | Tel: {res.get('SDT', '')}",
                        flush=True,
                    )
                else:
                    print(f"[{processed:04d}/{len(pending_indices)}] [-] {comp[:28]:28} ({code:9}) -> Found on info.lt, no public contact", flush=True)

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
                print(f"[{processed:04d}/{len(pending_indices)}] [x] {comp[:28]:28} ({code:9} | {city[:12]}) -> Not listed on info.lt", flush=True)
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
                print(f"[{processed:04d}/{len(pending_indices)}] [!] {comp[:28]:28} ({code:9}) -> Temporary fetch failure (will retry)", flush=True)

            if processed % 15 == 0:
                save_cache(cache)
                cur_em = export_and_sync_all_files(df, blocked_emails, blocked_domains)
                print(
                    f"    [*] Checkpoint saved ({processed}/{len(pending_indices)} | Valid Emails: {cur_em:,} | +{newly_found} new)",
                    flush=True,
                )

        save_cache(cache)
        final_emails = export_and_sync_all_files(df, blocked_emails, blocked_domains)

        print("\n" + "=" * 80, flush=True)
        print("  HOAN TAT LAM GIAU DU LIEU QUA INFO.LT (LT_TRNS_INLT)", flush=True)
        print(f"  - Tong doanh nghiep        : {len(df):,}", flush=True)
        print(f"  - Email moi tim thay       : +{newly_found:,}", flush=True)
        print(f"  - Tong Email hop le        : {final_emails:,} ({final_emails/len(df)*100:.1f}%)", flush=True)
        print(f"  - Master Enriched (1ENR)   : {OUTPUT_1ENR_PATH.name}", flush=True)
        print(f"  - Cold Mail 20-col (2COL)  : {OUTPUT_2COL_PATH.name}", flush=True)
        print(f"  - Only Emails Ready        : {OUTPUT_READY_PATH.name}", flush=True)
        print("=" * 80, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Enrich Lithuanian Transport companies via info.lt (Native Chrome CDP)"
    )
    parser.add_argument("--limit", type=int, default=None, help="Limit number of pending companies to process")
    parser.add_argument("--retry-empty", action="store_true", help="Retry companies marked as checked without email")
    parser.add_argument("--input", type=str, default=None, help="Custom input CSV path")
    parser.add_argument("--cdp-port", type=int, default=9222, help="Chrome Remote Debugging port (default: 9222)")
    parser.add_argument("--reset-cache", action="store_true", help="Reset cache JSON before running")
    parser.add_argument("--seed-only", action="store_true", help="Only seed from existing Info.lt caches and export")
    args = parser.parse_args()

    asyncio.run(
        run_enrichment_async(
            limit=args.limit,
            retry_empty=args.retry_empty,
            input_file=args.input,
            cdp_port=args.cdp_port,
            reset_cache=args.reset_cache,
            seed_only=args.seed_only,
        )
    )


if __name__ == "__main__":
    main()

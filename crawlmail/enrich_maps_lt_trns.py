# -*- coding: utf-8 -*-
"""
GOOGLE MAPS DATA ENRICHMENT - LITHUANIAN ROAD TRANSPORT COMPANIES (NACE 49.4, 49.3x)
Target dataset: LT_TRNS_INLT_2COL.csv (Lithuania Transport enriched from info.lt)
====================================================================================
Quy trình làm giàu dữ liệu bằng Google Maps theo chuẩn .agents/skills/enrich-maps/:
1. Đầu vào: LT_TRNS_INLT_2COL.csv (8,477 công ty; bảo lưu 100% email từ info.lt).
2. Kế thừa cache Google Maps cũ (cache_enrich_maps_lt_*.json) nếu trùng công ty.
3. Với các công ty chưa có Email:
   - Bước 1: Nếu đã có Website hợp lệ (không phải litorg.cc) -> Quét sâu website + Facebook fallback.
   - Bước 2: Tìm kiếm Google Maps theo "{Công ty} {City}" / "{Core_Name} {City}" (fallback Lithuania).
   - So khớp tên nghiêm ngặt & thông minh (Rule 11: khử dấu NFKD, bỏ UAB/MB/AB..., tách ngoặc, delimiter).
   - Bóc tách SĐT ('+370...) per Rule 2, Website chính thức (loại bỏ mạng xã hội/danh bạ/cờ bạc).
   - Quét sâu Website theo Priority 10 bản địa Lithuania (8 subpages) + giải mã Cloudflare data-cfemail + Facebook fallback.
   - Chấm điểm B2B (score_email_b2b_lt) ưu tiên Tuyển dụng/Tài xế/Điều vận/Giám đốc/Info -> giữ 1 Email tốt nhất.
4. Vận hành trực quan & an toàn:
   - Chrome trực quan (headless=False, viewport 1280x800).
   - Rung chuông '\a' & chờ xử lý nếu Google hiện Captcha.
   - Lưu tăng dần (Incremental Save) mỗi 5 công ty & atomic cache JSON sau mỗi công ty (Resume 100%).
   - Đối chiếu sạch với Mail Tracker - mail.csv & loại trừ Permanent Blacklist (Rule 12).
   - Xuất chuẩn 17 ký tự: LT_TRNS_GMAP_1ENR.csv, LT_TRNS_GMAP_2COL.csv, LT_TRNS_GMAP_ONLY_EMAILS_READY.csv.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import glob
import html as html_lib
import json
import os
import re
import shutil
import sys
import time
import unicodedata
import urllib.parse
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
CRAWLMAIL_DIR = ROOT_DIR / "crawlmail"
CSDL_DIR = ROOT_DIR / "csdl_mlt"
ARCHIVE_DIR = ROOT_DIR / "archive" / "lt_lithuania"

INPUT_CANDIDATES = [
    ROOT_DIR / "LT_TRNS_INLT_2COL.csv",
    CSDL_DIR / "LT_TRNS_INLT_2COL.csv",
    ARCHIVE_DIR / "LT_TRNS_INLT_2COL.csv",
]

OUTPUT_1ENR_NAME = "LT_TRNS_GMAP_1ENR.csv"
OUTPUT_2COL_NAME = "LT_TRNS_GMAP_2COL.csv"
OUTPUT_READY_NAME = "LT_TRNS_GMAP_ONLY_EMAILS_READY.csv"

OUTPUT_1ENR_PATH = ROOT_DIR / OUTPUT_1ENR_NAME
OUTPUT_2COL_PATH = ROOT_DIR / OUTPUT_2COL_NAME
OUTPUT_READY_PATH = ROOT_DIR / OUTPUT_READY_NAME

CACHE_PATH = CRAWLMAIL_DIR / "cache_enrich_maps_lt_trns.json"
PROFILE_DIR = ROOT_DIR / "chrome_user_data" / "lt_trns_maps_profile"
TRACKER_FILE = ROOT_DIR / "Mail Tracker - mail.csv"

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

BLACKLIST_DOMAINS = {
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "youtube.com", "twitter.com", "x.com",
    "google.com", "maps.google.com", "yellowpages", "proff.no", "brreg.no",
    "statyba.lt", "info.lt", "visalietuva.lt", "imones.lt", "rekvizitai.vz.lt", "rekvizitai.lt",
    "b2lithuania.com", "cvbankas.lt", "cvonline.lt", "wikipedia.org", "delfi.lt", "15min.lt", "lrt.lt",
    "okredo.com", "scamvn.com", "sentry.io", "wixpress.com", "scoris.lt", "infoin.lt", "cr.lt",
    "creditinfo.lt", "verslas.lt", "madeinvilnius.lt", "lrytas.lt", "alfa.lt", "tv3.lt",
    "registrucentras.lt", "vmi.lt", "sodra.lt", "1551.lt", "tax.lt", "buhalteredaiva.lt",
    "geltoni.lt", "fsaskaita.lt", "jars.lt", "spec.lt", "saskaitos.lt", "balticlei.lt",
    "infoplius.lt", "business-baltics.com", "imoniukatalogai.lt", "1588.lt",
    "imoniugidas.lt", "imoniubaze.lt", "versloakcija.lt", "expo.lt", "ltkatalogas.lt",
    "cvmarket.lt", "rekv.lt", "proton.me", "lovejob.lt", "tinklalapiai.lt", "litorg.cc",
    "example.com", "example.org", "domain.com", "yourdomain.com", "yourcompany.com",
    "wordpress.com", "wix.com", "squarespace.com", "weebly.com", "godaddy.com",
}

PERMANENT_BLACKLIST_COMPANIES = (
    "scandi standard",
    "scandi-standard",
    "scandi standart",
    "biliarta",
    "daigre",
    "daigrė",
)

GAMBLING_KEYWORDS = (
    "casino", "kazino", "ggbet", "vulkan", "betting", "lažybos", "lazybos",
    "poker", "slots", "jackpot", "roulette", "bukmeker", "gambling", "guarana.lt",
)

JUNK_EMAIL_PARTS = (
    "sentry", "wixpress", "wordpress", "example", "domain", "youremail",
    "your-email", "your_email", "yourname", "yourcompany", "someone", "john.doe",
    "jane.doe", "user@domain", "name@domain", "email@email", "no-reply", "noreply",
    "donotreply", "privacy", "gdpr", "abuse", "postmaster", "hostmaster",
    "mailer-daemon", "test@", "demo@", "placeholder",
)

FREE_WEBMAILS = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "inbox.lt",
    "one.lt", "zebra.lt", "takas.lt", "mail.ru", "yandex.ru",
}

EMAIL_REGEX = re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}\b")
OBFUSCATED_PATTERNS = [
    re.compile(r"([A-Za-z0-9._%+-]{1,64})\s*\[at\]\s*([A-Za-z0-9.-]{1,255})\s*\[dot\]\s*([A-Za-z]{2,10})", re.I),
    re.compile(r"([A-Za-z0-9._%+-]{1,64})\s*\(at\)\s*([A-Za-z0-9.-]{1,255})\s*\(dot\)\s*([A-Za-z]{2,10})", re.I),
    re.compile(r"([A-Za-z0-9._%+-]{1,64})\s+AT\s+([A-Za-z0-9.-]{1,255})\s+DOT\s+([A-Za-z]{2,10})"),
]
INVALID_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js", ".pdf", ".woff", ".woff2", ".ico", ".mp4")

LT_CITIES = (
    "Vilnius", "Kaunas", "Klaipėda", "Šiauliai", "Panevėžys", "Alytus",
    "Marijampolė", "Mažeikiai", "Jonava", "Utena", "Kėdainiai", "Telšiai",
    "Visaginas", "Tauragė", "Ukmergė", "Plungė", "Šilutė", "Kretinga",
    "Radviliškis", "Druskininkai", "Palanga", "Gargždai", "Rokiškis",
    "Biržai", "Elektrėnai", "Garliava", "Jurbarkas", "Vilkaviškis",
    "Raseiniai", "Anykščiai", "Lentvaris", "Grigiškės", "Prienai",
    "Joniškis", "Kelmė", "Varėna", "Kaišiadorys", "Pasvalys", "Kupiškis",
    "Zarasai", "Skuodas", "Kazlų Rūda", "Širvintos", "Molėtai", "Šakiai",
    "Šalčininkai", "Ignalina", "Kybartai", "Pabradė", "Neringa", "Vievis",
)


def is_blacklisted_company(name: str) -> bool:
    if not name:
        return False
    n = unicodedata.normalize("NFKD", str(name)).lower()
    n_clean = "".join(c for c in n if not unicodedata.combining(c))
    return any(b in n_clean for b in PERMANENT_BLACKLIST_COMPANIES)


def clean_phone_lt(phone_str: str) -> str:
    if not phone_str or not isinstance(phone_str, str) or str(phone_str).lower() == "nan":
        return ""
    p = phone_str.strip().lstrip("'")
    digits = re.sub(r"[^\d+]", "", p)
    if not digits:
        return ""
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("+370"):
        digits = digits[1:]
    elif digits.startswith("370"):
        pass
    elif digits.startswith("8") and len(digits) == 9:
        digits = "370" + digits[1:]
    elif digits.startswith("6") and len(digits) == 8:
        digits = "370" + digits
    elif len(digits) == 8:
        digits = "370" + digits

    if digits.startswith("370") and len(digits) == 11:
        return f"'+370 {digits[3:5]} {digits[5:8]} {digits[8:]}"
    if digits.startswith("+"):
        return f"'{digits}"
    return f"'+{digits}"


def extract_city(addr: str) -> str:
    if not addr or not isinstance(addr, str):
        return ""
    m_post = re.search(r"(?:LT-)?\d{5}\s+([A-Za-zÀ-ž]+)", addr)
    if m_post:
        c = m_post.group(1).strip()
        if c and c.lower() != "lithuania":
            return c
    for city in LT_CITIES:
        if re.search(rf"\b{re.escape(city)}\b", addr, re.IGNORECASE):
            return city
    first_part = addr.split(",")[0].strip()
    if first_part and "lithuania" not in first_part.lower() and len(first_part) <= 30 and not any(ch.isdigit() for ch in first_part):
        return first_part
    return ""


def is_valid_website(url: str) -> bool:
    if not url or not isinstance(url, str):
        return False
    u = url.strip().lower()
    if not u.startswith("http"):
        u = "https://" + u
    try:
        parsed = urllib.parse.urlparse(u)
        domain = parsed.netloc.replace("www.", "").lower()
        if not domain or "." not in domain or len(domain) < 4:
            return False
        if any(bad in domain for bad in BLACKLIST_DOMAINS):
            return False
        if any(g in domain for g in GAMBLING_KEYWORDS):
            return False
        return True
    except Exception:
        return False


def normalize_text_core(text: str) -> str:
    if not text:
        return ""
    raw = re.sub(r"\([^\)]*\)|\[[^\]]*\]", " ", str(text))
    norm = unicodedata.normalize("NFKD", raw).lower()
    ascii_name = "".join(c for c in norm if not unicodedata.combining(c))
    legal_forms = (
        "uzdaroji akcine bendrove", "mazoji bendrija", "akcine bendrove",
        "viesoji istaiga", "individuali imone", "zemes ukio bendrove",
        "uab", "mb", "ab", "vsi", "ii", "zub", "kb", "filialas", "atstovybe",
    )
    for lf in legal_forms:
        ascii_name = re.sub(rf"\b{re.escape(lf)}\b", " ", ascii_name)
    return " ".join(re.sub(r"[^a-z0-9]", " ", ascii_name).split())


def is_valid_name_match(query_name: str, candidate_name: str) -> tuple[bool, str]:
    if not query_name or not candidate_name:
        return False, "EMPTY"
    q = normalize_text_core(query_name)
    c = normalize_text_core(candidate_name)
    if not q or not c:
        return False, "EMPTY_AFTER_CLEAN"
    if q == c:
        return True, "EXACT"
    parts = [normalize_text_core(p) for p in re.split(r"[-–—|/:,]", str(candidate_name)) if p.strip()]
    if any(p == q for p in parts if p):
        return True, "DELIMITER_MATCH"
    if len(q) >= 5 and (q in c or c in q):
        return True, "SUBSTRING_MATCH"
    q_tok = set(q.split())
    c_tok = set(c.split())
    if len(q_tok) > 1 and len(q_tok & c_tok) >= len(q_tok) * 0.7:
        return True, "TOKEN_MATCH"
    return False, "NO_MATCH"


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
    em = re.sub(r"(\.[a-z]{2,6})www\..*$", r"\1", em, flags=re.I)
    em = re.sub(r"(\.[a-z]{2,6})(?:tel|mob|phone|\+?\d{6,}).*$", r"\1", em, flags=re.I)
    if "@" not in em or "." not in em.split("@")[-1]:
        return ""
    if any(jp in em for jp in JUNK_EMAIL_PARTS):
        return ""
    domain = em.split("@")[-1]
    if any(bad in domain for bad in BLACKLIST_DOMAINS):
        return ""
    if any(em.endswith(ext) for ext in INVALID_EXTS):
        return ""
    if not re.match(r"^[a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}$", em):
        return ""
    return em.strip(" .,;:\"'<>[](){}\\/")


def score_email_b2b_lt(email: str, website_domain: str = "") -> int:
    e = clean_email(email)
    if not e:
        return 0
    score = 10
    prefix, email_domain = e.split("@", 1)

    clean_dom = website_domain.lower().replace("www.", "").split("/")[0] if website_domain else ""
    if clean_dom and (clean_dom in email_domain or email_domain in clean_dom):
        score += 50
    elif email_domain in FREE_WEBMAILS:
        score += 10

    if email_domain.endswith(".lt"):
        score += 40

    if any(k in prefix for k in ("darbas", "karjera", "cv", "atranka", "personalo", "recruitment", "jobs", "vairuot", "drivers")):
        score += 55
    elif any(k in prefix for k in ("vadov", "direktor", "director", "ceo", "manager", "prezident", "valdymas")):
        score += 48
    elif any(k in prefix for k in ("logist", "transport", "dispec", "ekspedic", "sales", "komerc")):
        score += 43
    elif any(k in prefix for k in ("info", "biuras", "kontakt", "contact", "office", "sekretor", "bendras", "mail")):
        score += 40
    elif "." in prefix or "_" in prefix:
        score += 25
    else:
        score += 15
    return score


def decode_cf(email_code: str) -> str:
    try:
        r = int(email_code[:2], 16)
        email = "".join(chr(int(email_code[i:i + 2], 16) ^ r) for i in range(2, len(email_code), 2))
        return clean_email(email)
    except Exception:
        return ""


def extract_emails_from_html(html: str) -> set[str]:
    found: set[str] = set()
    if not html:
        return found
    for m in re.findall(r'href=["\']mailto:([^"?\'>]+)', html, re.I):
        em = clean_email(m.split("?")[0])
        if em:
            found.add(em)
    for cf in re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', html):
        em = decode_cf(cf)
        if em:
            found.add(em)
    soup = BeautifulSoup(html, "html.parser")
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


async def crawl_site_for_email(page, web_url: str) -> tuple[str, str, str]:
    """Deep crawl website (Priority 10 real links, up to 8 subpages) + Facebook fallback. Returns (email, source_url, fb_url)."""
    if not is_valid_website(web_url):
        return "", "", ""
    u_str = web_url.strip()
    if not u_str.startswith("http"):
        u_str = "https://" + u_str

    try:
        parsed_init = urllib.parse.urlparse(u_str)
        initial_domain = parsed_init.netloc.replace("www.", "").lower()
        if not initial_domain or len(initial_domain) < 4:
            return "", "", ""
    except Exception:
        return "", "", ""

    domain = initial_domain
    root = f"{parsed_init.scheme}://{parsed_init.netloc}"
    found_emails: set[str] = set()
    email_src = u_str
    fb_url = ""

    try:
        await page.goto(u_str, wait_until="domcontentloaded", timeout=14000)
        await asyncio.sleep(0.9)

        actual_url = page.url or u_str
        parsed_actual = urllib.parse.urlparse(actual_url)
        if parsed_actual.netloc:
            domain = parsed_actual.netloc.replace("www.", "").lower()
            root = f"{parsed_actual.scheme}://{parsed_actual.netloc}"

        try:
            p_title = (await page.title() or "").lower()
            if any(g in p_title or g in actual_url.lower() or g in domain for g in GAMBLING_KEYWORDS):
                return "", "", ""
        except Exception:
            pass

        html = await page.content()
        home_ems = extract_emails_from_html(html)
        if home_ems:
            found_emails.update(home_ems)
            email_src = actual_url
            if any(score_email_b2b_lt(e, domain) >= 90 for e in found_emails):
                return max(found_emails, key=lambda e: score_email_b2b_lt(e, domain)), email_src, fb_url

        # Priority 10 real DOM links > Priority 5 secondary > Priority 2 Lithuanian fallback subpaths
        candidates: dict[str, tuple[int, str]] = {}
        seen_urls = {actual_url.rstrip("/"), root.rstrip("/")}

        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            h = a["href"].strip()
            h_low = h.lower()
            if ("facebook.com/" in h_low or "fb.com/" in h_low) and "sharer" not in h_low and not fb_url:
                fb_url = h
                continue
            if not h or h.startswith(("#", "mailto:", "tel:", "javascript:")):
                continue
            full = urllib.parse.urljoin(actual_url, h)
            clean_full = full.split("#")[0].rstrip("/")
            if domain not in clean_full.lower() or clean_full in seen_urls:
                continue
            if any(clean_full.lower().endswith(ext) for ext in INVALID_EXTS):
                continue
            label = (a.get_text(" ", strip=True) + " " + h_low).lower()
            prio = 0
            if any(k in label for k in ("kontakt", "contact", "karjer", "darb", "cv", "atrank", "personalo", "vairuot")):
                prio = 10
            elif any(k in label for k in ("apie", "about", "logist", "transport", "paslaug", "komand")):
                prio = 5
            if prio > 0 and (clean_full not in candidates or prio > candidates[clean_full][0]):
                candidates[clean_full] = (prio, clean_full)

        fallback_paths = (
            "/kontaktai", "/kontaktai.html", "/kontakti",
            "/karjera", "/darbas", "/cv", "/apie-mus",
            "/contact", "/contact-us", "/contacts", "/about", "/careers",
        )
        for sp in fallback_paths:
            gu = f"{root}{sp}".rstrip("/")
            if gu not in seen_urls and gu not in candidates:
                candidates[gu] = (2, gu)

        ordered = sorted(candidates.values(), key=lambda x: -x[0])
        for _, sub_url in ordered[:8]:
            try:
                await page.goto(sub_url, wait_until="domcontentloaded", timeout=9000)
                await asyncio.sleep(0.6)
                sub_ems = extract_emails_from_html(await page.content())
                if sub_ems:
                    found_emails.update(sub_ems)
                    email_src = sub_url
                    if any(score_email_b2b_lt(e, domain) >= 90 for e in found_emails):
                        break
            except Exception:
                pass
    except Exception:
        pass

    # Facebook Fanpage Fallback if Website has no email
    if not found_emails and fb_url:
        try:
            fb_about = fb_url.rstrip("/") + "/about" if "/about" not in fb_url.lower() else fb_url
            await page.goto(fb_about, wait_until="domcontentloaded", timeout=10000)
            await asyncio.sleep(1.0)
            fb_ems = extract_emails_from_html(await page.content())
            if fb_ems:
                found_emails.update(fb_ems)
                email_src = fb_about
        except Exception:
            pass

    valid = [e for e in found_emails if score_email_b2b_lt(e, domain) > 0]
    best = max(valid, key=lambda e: score_email_b2b_lt(e, domain)) if valid else ""
    return best, (email_src if best else ""), fb_url


def locate_input_csv() -> Path:
    for p in INPUT_CANDIDATES:
        if p.exists() and p.stat().st_size > 500:
            return p
    raise FileNotFoundError(f"Could not locate LT_TRNS_INLT_2COL.csv in {[str(p) for p in INPUT_CANDIDATES]}")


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


def seed_cache_from_existing_maps_caches(cache: dict, valid_names_lower: set[str]) -> int:
    seeded = 0
    for p_str in glob.glob(str(CRAWLMAIL_DIR / "cache_enrich_maps_lt_*.json")):
        p = Path(p_str)
        if p == CACHE_PATH:
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                other = json.load(f)
            if not isinstance(other, dict):
                continue
            for k, v in other.items():
                kl = k.lower().strip()
                if kl in valid_names_lower and kl not in cache and isinstance(v, dict):
                    if v.get("Email") or v.get("Phone") or v.get("Web"):
                        cache[kl] = dict(v)
                        seeded += 1
        except Exception:
            pass
    return seeded


def save_cache_atomic(cache: dict) -> None:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_PATH.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CACHE_PATH)


def save_and_reorder_master(df: pd.DataFrame, blocked_emails: set[str], blocked_domains: set[str]) -> int:
    df_out = df.copy()
    if "SĐT" in df_out.columns:
        df_out["SĐT"] = df_out["SĐT"].apply(clean_phone_lt)
    if "Email" in df_out.columns:
        df_out["Email"] = df_out["Email"].apply(clean_email)

    for idx in df_out.index:
        em = df_out.at[idx, "Email"]
        if em and "@" in em:
            dom = em.split("@", 1)[1]
            if em in blocked_emails or (dom not in FREE_WEBMAILS and dom in blocked_domains):
                df_out.at[idx, "Email"] = ""

    if "Công ty" in df_out.columns:
        df_out = df_out[~df_out["Công ty"].astype(str).apply(is_blacklisted_company)].reset_index(drop=True)

    has_em = df_out[df_out["Email"] != ""].copy()
    no_em = df_out[df_out["Email"] == ""].copy()
    df_sorted = pd.concat([has_em, no_em], ignore_index=True)
    df_sorted["No."] = range(1, len(df_sorted) + 1)

    for col in COLDMAIL_COLUMNS:
        if col not in df_sorted.columns:
            df_sorted[col] = ""
    df_col = df_sorted[COLDMAIL_COLUMNS].copy()

    df_sorted.to_csv(OUTPUT_1ENR_PATH, index=False, encoding="utf-8-sig")
    df_col.to_csv(OUTPUT_2COL_PATH, index=False, encoding="utf-8-sig")

    df_ready = df_col[df_col["Email"] != ""].copy()
    df_ready["No."] = range(1, len(df_ready) + 1)
    df_ready.to_csv(OUTPUT_READY_PATH, index=False, encoding="utf-8-sig")

    for folder in (ARCHIVE_DIR, CSDL_DIR):
        folder.mkdir(parents=True, exist_ok=True)
        for src in (OUTPUT_1ENR_PATH, OUTPUT_2COL_PATH, OUTPUT_READY_PATH):
            try:
                shutil.copy2(src, folder / src.name)
            except Exception:
                pass

    return len(has_em)


async def run_enrichment(headless: bool = False, limit: int = 0, seed_only: bool = False) -> None:
    input_csv = locate_input_csv()
    blocked_emails, blocked_domains = load_tracker_blocks()

    print("=" * 85, flush=True)
    print("  GOOGLE MAPS ENRICHMENT - LITHUANIAN ROAD TRANSPORT (LT_TRNS_GMAP)", flush=True)
    print(f"  Input CSV   : {input_csv}", flush=True)
    print(f"  Master 1ENR : {OUTPUT_1ENR_NAME}", flush=True)
    print(f"  ColdMail    : {OUTPUT_2COL_NAME}", flush=True)
    print(f"  Ready Only  : {OUTPUT_READY_NAME}", flush=True)
    print(f"  Browser     : {'Headless' if headless else 'Visual Chrome (headless=False, 1280x800)'}", flush=True)
    if limit > 0:
        print(f"  Limit       : {limit} companies", flush=True)
    print("=" * 85 + "\n", flush=True)

    df = pd.read_csv(input_csv, encoding="utf-8-sig", dtype=str).fillna("")
    if "Công ty" in df.columns:
        df = df[~df["Công ty"].astype(str).apply(is_blacklisted_company)].reset_index(drop=True)
    total_companies = len(df)

    cache: dict[str, dict] = {}
    if CACHE_PATH.exists():
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as f:
                cache = json.load(f)
            print(f"[*] Loaded Cache Checkpoint: {len(cache):,} entries.", flush=True)
        except Exception:
            pass

    valid_names_lower = {str(x).strip().lower() for x in df["Công ty"] if str(x).strip()}
    seeded = seed_cache_from_existing_maps_caches(cache, valid_names_lower)
    if seeded:
        print(f"[+] Pre-seeded +{seeded:,} hits from existing Maps caches!", flush=True)
        save_cache_atomic(cache)

    unprocessed_indices = []
    already_has = 0

    for idx in df.index:
        comp = str(df.at[idx, "Công ty"]).strip()
        if is_blacklisted_company(comp):
            continue

        c_key = comp.lower()
        if c_key in cache:
            cached_item = cache[c_key]
            if cached_item.get("Email") and not clean_email(df.at[idx, "Email"]):
                df.at[idx, "Email"] = clean_email(cached_item["Email"])
                df.at[idx, "Liên Hệ mail"] = cached_item.get("Email_Source") or f"mailto:{df.at[idx, 'Email']}"
            if cached_item.get("Web") and (not str(df.at[idx, "Liên Hệ"]).strip() or "litorg.cc" in str(df.at[idx, "Liên Hệ"]).lower()):
                df.at[idx, "Liên Hệ"] = cached_item["Web"]
            if cached_item.get("Phone") and not clean_phone_lt(df.at[idx, "SĐT"]):
                df.at[idx, "SĐT"] = clean_phone_lt(cached_item["Phone"])

        em = clean_email(df.at[idx, "Email"])
        if em:
            already_has += 1
            continue
        if c_key in cache:
            # Already searched on Google Maps before without email
            continue

        unprocessed_indices.append(idx)

    print(f"[*] Total companies                  : {total_companies:,}", flush=True)
    print(f"[*] Already has Email (preserved)    : {already_has:,} ({already_has / total_companies * 100:.1f}%)", flush=True)
    print(f"[*] PENDING GOOGLE MAPS ENRICHMENT   : {len(unprocessed_indices):,} companies\n", flush=True)

    if seed_only or not unprocessed_indices:
        final_em = save_and_reorder_master(df, blocked_emails, blocked_domains)
        print(f"[+] Export complete! Current valid emails: {final_em:,}", flush=True)
        return

    target_list = unprocessed_indices if limit == 0 else unprocessed_indices[:limit]
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as p:
        browser = await p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=headless,
            viewport={"width": 1280, "height": 800},
            locale="lt-LT",
            args=[
                "--disable-blink-features=AutomationControlled",
                "--start-maximized",
                "--disable-dev-shm-usage",
                "--no-sandbox",
            ],
        )

        await browser.add_init_script("Object.defineProperty(navigator, 'webdriver', { get: () => undefined });")
        await browser.add_cookies([
            {"name": "SOCS", "value": "CAESEwgDEgk2OTQ0NTgyODQaAmVuIAEaBgiA_LyaBg", "domain": ".google.com", "path": "/"}
        ])

        page = browser.pages[0] if browser.pages else await browser.new_page()

        processed = 0
        new_emails_found = 0
        new_webs_found = 0
        new_phones_found = 0

        for idx in target_list:
            if page.is_closed():
                page = await browser.new_page()

            comp = str(df.at[idx, "Công ty"]).strip()
            curr_phone = clean_phone_lt(df.at[idx, "SĐT"])
            curr_web = str(df.at[idx, "Liên Hệ"]).strip()
            if not is_valid_website(curr_web):
                curr_web = ""
            curr_addr = str(df.at[idx, "Địa chỉ"]).strip()
            city = extract_city(curr_addr)
            cache_key = comp.lower()

            found_email = ""
            email_src = ""
            gmap_web = ""
            gmap_phone = ""

            print(f"[{processed + 1:04d}/{len(target_list):04d}] {comp[:30]:<30} | ", end="", flush=True)

            # STEP 1: Crawl pre-existing valid company Website if present
            if curr_web:
                found_email, email_src, _ = await crawl_site_for_email(page, curr_web)
                if found_email:
                    new_emails_found += 1
                    print(f"WEB SAN: {curr_web[:22]:<22} | EMAIL: {found_email}", flush=True)

            # STEP 2: Search Google Maps
            if not found_email:
                clean_comp = re.sub(r'["\'„“”«»]', "", comp).strip()
                core_name = normalize_text_core(comp)
                queries = []
                if city:
                    queries.append(f"{clean_comp} {city}")
                    if core_name and core_name != clean_comp.lower():
                        queries.append(f"{core_name} {city}")
                else:
                    queries.append(f"{clean_comp} Lithuania")
                    if core_name and core_name != clean_comp.lower():
                        queries.append(f"{core_name} Lithuania")

                matched = False
                for q_term in queries[:2]:
                    if matched:
                        break
                    url = f"https://www.google.com/maps/search/{urllib.parse.quote_plus(q_term)}"

                    for attempt in range(2):
                        try:
                            if page.is_closed():
                                page = await browser.new_page()
                            await page.goto(url, wait_until="domcontentloaded", timeout=18000)

                            try:
                                consent_btn = await page.query_selector(
                                    'button:has-text("Accept all"), button:has-text("Priimti viską"), '
                                    'button:has-text("Sutinku"), button[aria-label*="Accept all"], form[action*="consent"] button'
                                )
                                if consent_btn:
                                    await consent_btn.click()
                                    await asyncio.sleep(1.0)
                            except Exception:
                                pass

                            if "google.com/sorry" in page.url or "consent.google.com" in page.url or await page.query_selector("iframe[src*='recaptcha']"):
                                print("\n\a" + "!" * 80, flush=True)
                                print("[CANH BAO CAPTCHA] Phat hien Captcha Google tren Chrome! Vui long giai Captcha...", flush=True)
                                print("!" * 80 + "\n", flush=True)
                                for _ in range(90):
                                    await asyncio.sleep(2.0)
                                    if "google.com/sorry" not in page.url and not await page.query_selector("iframe[src*='recaptcha']"):
                                        print("[+] Da giai Captcha! Tiep tuc...", flush=True)
                                        await page.goto(url, wait_until="domcontentloaded", timeout=20000)
                                        await asyncio.sleep(1.5)
                                        break

                            for _ in range(8):
                                if await page.query_selector('a[href*="/maps/place/"], h1.DUwDvf, div[role="feed"]'):
                                    break
                                body_txt = await page.evaluate("() => document.body ? document.body.innerText : ''")
                                if any(no_k in body_txt for no_k in ("Google Maps can't find", "No results found", "Nerasta jokių rezultatų")):
                                    break
                                await asyncio.sleep(0.9)

                            items = await page.query_selector_all('a[href*="/maps/place/"]')
                            if items:
                                for item in items[:4]:
                                    aria_label = await item.get_attribute("aria-label") or ""
                                    is_ok, _ = is_valid_name_match(comp, aria_label)
                                    if is_ok:
                                        await item.click()
                                        try:
                                            await page.wait_for_selector(
                                                'h1.DUwDvf, a[data-item-id="authority"], button[data-item-id^="phone:"]', timeout=6000
                                            )
                                            await asyncio.sleep(0.9)
                                        except Exception:
                                            await asyncio.sleep(1.2)
                                        matched = True
                                        break
                            else:
                                title_elem = await page.query_selector("h1.DUwDvf")
                                if title_elem:
                                    t_text = await title_elem.inner_text()
                                    is_ok, _ = is_valid_name_match(comp, t_text)
                                    matched = is_ok

                            if matched:
                                web_btn = await page.query_selector('a[data-item-id="authority"]')
                                if web_btn:
                                    cand_web = await web_btn.get_attribute("href")
                                    if cand_web and is_valid_website(cand_web):
                                        gmap_web = cand_web

                                phone_btn = await page.query_selector('button[data-item-id^="phone:"]')
                                if phone_btn:
                                    p_attr = await phone_btn.get_attribute("data-item-id")
                                    if p_attr and p_attr.startswith("phone:tel:"):
                                        gmap_phone = p_attr.replace("phone:tel:", "").strip()
                                    else:
                                        p_txt = await phone_btn.inner_text()
                                        if re.search(r"\d{3,}", p_txt):
                                            gmap_phone = p_txt.strip()
                                break
                        except Exception:
                            if attempt == 0:
                                await asyncio.sleep(1.5)

                if gmap_web and not curr_web:
                    df.at[idx, "Liên Hệ"] = gmap_web
                    curr_web = gmap_web
                    new_webs_found += 1

                if gmap_phone and not curr_phone:
                    df.at[idx, "SĐT"] = clean_phone_lt(gmap_phone)
                    curr_phone = df.at[idx, "SĐT"]
                    new_phones_found += 1

                if curr_web:
                    found_email, email_src, _ = await crawl_site_for_email(page, curr_web)
                    if found_email:
                        new_emails_found += 1
                        print(f"GMAP->WEB: {curr_web[:22]:<22} | EMAIL: {found_email}", flush=True)
                    else:
                        print(f"GMAP->WEB: {curr_web[:22]:<22} | (No email on site)", flush=True)
                elif matched and gmap_phone:
                    print(f"GMAP: {clean_phone_lt(gmap_phone):<20} | (Matched + Phone)", flush=True)
                elif matched:
                    print("GMAP | (Matched - No web/phone)", flush=True)
                else:
                    print("No match", flush=True)

            if found_email:
                df.at[idx, "Email"] = clean_email(found_email)
                df.at[idx, "Liên Hệ mail"] = email_src or f"mailto:{found_email}"
                df.at[idx, "Check gửi"] = "Chưa gửi"

            cache[cache_key] = {
                "Web": curr_web,
                "Email": found_email,
                "Email_Source": email_src,
                "Phone": curr_phone,
                "Timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            }

            processed += 1
            if processed % 5 == 0:
                save_cache_atomic(cache)
                cur_em = save_and_reorder_master(df, blocked_emails, blocked_domains)
                print(f"  --> [CHECKPOINT] Saved {processed}/{len(target_list)} | Total valid Emails: {cur_em:,}", flush=True)

        save_cache_atomic(cache)
        final_emails = save_and_reorder_master(df, blocked_emails, blocked_domains)

        print("\n" + "=" * 85, flush=True)
        print("  HOAN TAT LAM GIAU DU LIEU GOOGLE MAPS - VAN TAI LITVA!", flush=True)
        print(f"  - Tong so doanh nghiep        : {total_companies:,}", flush=True)
        print(f"  - Tong so Email hop le        : {final_emails:,} ({final_emails / total_companies * 100:.1f}%)", flush=True)
        print(f"  - Email moi tim thay          : +{new_emails_found:,}", flush=True)
        print(f"  - Website moi tim thay        : +{new_webs_found:,}", flush=True)
        print(f"  - SDT moi tim thay            : +{new_phones_found:,}", flush=True)
        print(f"  - File dau ra Cold Mail       : {OUTPUT_2COL_PATH}", flush=True)
        print("=" * 85 + "\n", flush=True)

        await browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Google Maps Enrichment for Lithuanian Transport (LT_TRNS_INLT_2COL.csv)")
    parser.add_argument("--headless", action="store_true", help="Run headless (default is visible browser)")
    parser.add_argument("--limit", type=int, default=0, help="Limit number of companies to process (0 = all)")
    parser.add_argument("--seed-only", action="store_true", help="Only apply existing Maps cache seed and export")
    args = parser.parse_args()

    asyncio.run(run_enrichment(headless=args.headless, limit=args.limit, seed_only=args.seed_only))


if __name__ == "__main__":
    main()

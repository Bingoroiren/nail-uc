# -*- coding: utf-8 -*-
"""
GOOGLE MAPS DATA ENRICHMENT - LITHUANIAN EMPLOYMENT ACTIVITIES (NACE 78)
Target dataset: LT_AGCY_INLT_2COL.csv (Lithuania Employment Agencies enriched from info.lt)
========================================================================================
Quy trình làm giàu dữ liệu bằng Google Maps theo chuẩn .agents/skills/enrich-maps/:
1. Đầu vào: LT_AGCY_INLT_2COL.csv (947 công ty; 226 công ty đã có email từ info.lt được bảo lưu 100%).
2. Tìm kiếm Google Maps cho 721 công ty chưa có email:
   - Query: "{Công ty} {City} Lithuania" (fallback "{Công ty} Lithuania").
   - So khớp tên nghiêm ngặt & thông minh (Smart & Strict Name Matching per Rule 11):
     * Khử dấu Unicode NFKD (ė->e, ų->u, š->s, ž->z...).
     * Loại bỏ các loại hình pháp lý (UAB, MB, VšĮ, AB, IĮ...).
     * Tách chú thích/dịch tiếng Anh trong ngoặc (...) hoặc [...].
     * Khớp ký tự phân tách (- / | :).
3. Bóc tách thông tin từ Google Maps:
   - Số điện thoại chuẩn hóa nháy đơn ('+370...) per Rule 2.
   - Website chính thức (loại trừ mạng xã hội, danh bạ, trang cờ bạc).
   - Địa chỉ chi tiết, Rating, Reviews.
4. Quét sâu Email B2B từ Website (tuân thủ .agents/skills/crawl-mail/):
   - Mở duyệt trang chủ và subpages liên hệ/tuyển dụng (/kontaktai, /karjera, /darbas, /cv, /personalo...).
   - Giải mã Cloudflare data-cfemail, regex chuẩn, loại bỏ triệt để %20, \u00a0, zero-width space.
   - Chấm điểm tuyển dụng B2B (score_email_b2b_lt), chỉ giữ lại duy nhất 1 email có giá trị cao nhất.
5. Vận hành an toàn & Trực quan:
   - Chế độ Chrome trực quan (headless=False, viewport 1280x800).
   - Rung chuông cảnh báo '\a' khi gặp Captcha, kiên nhẫn chờ người dùng xử lý.
   - Lưu tăng dần (Incremental Checkpoint) sau mỗi 5 công ty và Cache JSON sau mỗi dòng (Resume 100%).
   - Đẩy 100% doanh nghiệp có Email lên các dòng đầu tiên (dòng 1..N).
6. Đầu ra chuẩn 17 ký tự (Rule 10):
   - Master Enriched : LT_AGCY_GMAP_1ENR.csv
   - Cold Mail 20-col: LT_AGCY_GMAP_2COL.csv
   - Ready Only      : LT_AGCY_GMAP_ONLY_EMAILS_READY.csv
   - Tự động đồng bộ sang archive/lt_lithuania/ và csdl_mlt/
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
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

# ----------------------------------------------------------------------
# ĐƯỜNG DẪN TỆP & CẤU HÌNH
# ----------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent.parent

# Input paths (fallback search)
INPUT_CANDIDATES = [
    ROOT_DIR / "archive" / "lt_lithuania" / "LT_AGCY_INLT_2COL.csv",
    ROOT_DIR / "csdl_mlt" / "LT_AGCY_INLT_2COL.csv",
    ROOT_DIR / "LT_AGCY_INLT_2COL.csv",
]

# Rule 10: Fixed 17-character outputs
OUTPUT_1ENR_NAME = "LT_AGCY_GMAP_1ENR.csv"
OUTPUT_2COL_NAME = "LT_AGCY_GMAP_2COL.csv"
OUTPUT_READY_NAME = "LT_AGCY_GMAP_ONLY_EMAILS_READY.csv"

OUTPUT_1ENR_PATH = ROOT_DIR / OUTPUT_1ENR_NAME
OUTPUT_2COL_PATH = ROOT_DIR / OUTPUT_2COL_NAME
OUTPUT_READY_PATH = ROOT_DIR / OUTPUT_READY_NAME

CACHE_PATH = ROOT_DIR / "crawlmail" / "cache_enrich_maps_lt_agcy.json"
PROFILE_DIR = ROOT_DIR / "chrome_user_data" / "lt_agcy_maps_profile"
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

# Blacklist danh bạ, mạng xã hội, cổng thông tin (không lấy làm web công ty)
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
}

# Rule #12: Danh sách đen doanh nghiệp cố định
PERMANENT_BLACKLIST_COMPANIES = [
    "scandi standard",
    "scandi-standard",
    "scandi standart",
    "biliarta",
    "daigre",
    "daigrė",
]

GAMBLING_KEYWORDS = [
    "casino", "kazino", "ggbet", "vulkan", "betting", "lažybos", "lazybos",
    "poker", "slots", "jackpot", "roulette", "bukmeker", "gambling", "guarana.lt",
]

JUNK_EMAIL_PARTS = [
    "sentry", "wixpress", "wordpress", "example", "domain", "youremail",
    "your-email", "someone", "john.doe", "user@domain", "name@domain",
    "email@email", "no-reply", "donotreply", "privacy", "gdpr", "abuse",
    "postmaster", "hostmaster", "mailer-daemon", "test@", "demo@",
]

LT_CITIES = [
    "Vilnius", "Kaunas", "Klaipėda", "Šiauliai", "Panevėžys", "Alytus",
    "Marijampolė", "Mažeikiai", "Jonava", "Utena", "Kėdainiai", "Telšiai",
    "Visaginas", "Tauragė", "Ukmergė", "Plungė", "Šilutė", "Kretinga",
    "Radviliškis", "Druskininkai", "Palanga", "Gargždai", "Rokiškis",
    "Biržai", "Elektrėnai", "Garliava", "Jurbarkas", "Vilkaviškis",
    "Raseiniai", "Anykščiai", "Lentvaris", "Grigiškės", "Prienai",
    "Joniškis", "Kelmė", "Varėna", "Kaišiadorys", "Pasvalys", "Kupiškis",
    "Zarasai", "Skuodas", "Kazlų Rūda", "Širvintos", "Molėtai", "Šakiai",
    "Šalčininkai", "Ignalina", "Kybartai", "Pabradė", "Neringa", "Nida",
]


def is_blacklisted_company(name: str) -> bool:
    """Rule 12: Permanent company blacklist exclusion with Unicode NFKD accent folding."""
    if not name:
        return False
    n = unicodedata.normalize("NFKD", str(name)).lower()
    n_clean = "".join(c for c in n if not unicodedata.combining(c))
    return any(b in n_clean for b in PERMANENT_BLACKLIST_COMPANIES)


def clean_phone_lt(phone_str: str) -> str:
    """Chuẩn hóa SĐT Lithuania: luôn có nháy đơn (') và đầu số quốc tế +370 per Rule 2."""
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
    elif digits.startswith("+"):
        return f"'{digits}"
    return f"'+{digits}"


def extract_city(addr: str) -> str:
    """Trích xuất thành phố từ địa chỉ."""
    if not addr or not isinstance(addr, str):
        return ""
    m_post = re.search(r"LT-\d{5}\s+([A-Za-zÀ-ž]+)", addr)
    if m_post:
        c = m_post.group(1).strip()
        if c:
            return c
    for city in LT_CITIES:
        if re.search(rf"\b{re.escape(city)}\b", addr, re.IGNORECASE):
            return city
    return ""


def is_valid_website(url: str) -> bool:
    """Kiểm tra website hợp lệ và không nằm trong danh sách đen hoặc cờ bạc."""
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
    """Khử dấu ngoặc, loại hình pháp lý, chuyển về chữ thường chuẩn hóa NFKD per Rule 11."""
    if not text:
        return ""
    raw = re.sub(r"\([^\)]*\)|\[[^\]]*\]", " ", str(text))
    norm = unicodedata.normalize("NFKD", raw).lower()
    ascii_name = "".join(c for c in norm if not unicodedata.combining(c))

    legal_forms = [
        "uzdaroji akcine bendrove", "mazoji bendrija", "akcine bendrove",
        "viesoji istaiga", "individuali imone", "zemes ukio bendrove",
        "uab", "mb", "ab", "vsi", "ii", "zub", "kb", "filialas", "atstovybe"
    ]
    for lf in legal_forms:
        ascii_name = re.sub(rf"\b{re.escape(lf)}\b", " ", ascii_name)

    return " ".join(re.sub(r"[^a-z0-9]", " ", ascii_name).split())


def is_valid_name_match(query_name: str, candidate_name: str) -> tuple[bool, str]:
    """So khớp tên nghiêm ngặt giữa dữ liệu gốc và Google Maps per Rule 11."""
    if not query_name or not candidate_name:
        return False, "EMPTY"

    q = normalize_text_core(query_name)
    c = normalize_text_core(candidate_name)

    if not q or not c:
        return False, "EMPTY_AFTER_CLEAN"

    if q == c:
        return True, "EXACT"

    # Khớp qua ký tự phân tách
    parts = [normalize_text_core(p) for p in re.split(r"[-–—|/:,]", str(candidate_name)) if p.strip()]
    if any(p == q for p in parts if p):
        return True, "DELIMITER_MATCH"

    # Chuỗi con nếu đủ dài (tối thiểu 5 ký tự)
    if len(q) >= 5 and (q in c or c in q):
        return True, "SUBSTRING_MATCH"

    q_tok = set(q.split())
    c_tok = set(c.split())
    if len(q_tok) > 1 and len(q_tok & c_tok) >= len(q_tok) * 0.7:
        return True, "TOKEN_MATCH"

    return False, "NO_MATCH"


def clean_email(email_str: str) -> str:
    """Decode escapes, strip u00XX / %20 / nbsp / stuck tail artifacts, and validate per Rule 3."""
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
    if any(jp in em for jp in JUNK_EMAIL_PARTS):
        return ""
    domain = em.split("@")[-1]
    if any(bad in domain for bad in BLACKLIST_DOMAINS):
        return ""
    if any(em.endswith(ext) for ext in [".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js", ".pdf", ".woff"]):
        return ""
    if not re.match(r"^[a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}$", em):
        return ""
    return em.strip(" .,;:\"'<>[](){}\\/")


def score_email_b2b_lt(email: str, website_domain: str = "") -> int:
    """Chấm điểm email tối ưu cho B2B Manpower / Employment Agency (Lithuania)."""
    e = clean_email(email)
    if not e:
        return 0
    score = 10
    prefix = e.split("@")[0]
    email_domain = e.split("@")[1]

    # 1. Trùng domain website (+50đ)
    clean_dom = website_domain.lower().replace("www.", "").split("/")[0] if website_domain else ""
    if clean_dom and (clean_dom in email_domain or email_domain in clean_dom):
        score += 50
    elif any(email_domain.endswith(free) for free in ["gmail.com", "yahoo.com", "inbox.lt", "one.lt"]):
        score += 10

    # 2. Chi nhánh tại Lithuania có đuôi .lt (+60đ)
    if email_domain.endswith(".lt"):
        score += 60

    # 3. Ưu tiên số 1: Tuyển dụng / Việc làm / Nhân sự (+55đ)
    if any(k in prefix for k in ["darbas", "karjera", "cv", "atranka", "personalo", "recruitment", "jobs", "praca", "work", "idarbinimas"]):
        score += 55
    # 4. Ưu tiên số 2: Lãnh đạo / Ban giám đốc (+48đ)
    elif any(k in prefix for k in ["vadov", "direktor", "director", "ceo", "manager", "prezident", "head", "valdymas"]):
        score += 48
    # 5. Ưu tiên số 3: Cổng liên hệ chính thức (+40đ)
    elif any(k in prefix for k in ["info", "biuras", "kontakt", "contact", "office", "sekretor", "bendras", "mail"]):
        score += 40
    # 6. Email cá nhân theo domain riêng (+25đ)
    elif "." in prefix or "_" in prefix:
        score += 25
    else:
        score += 15

    return score


def decode_cf(email_code: str) -> str:
    """Giải mã Cloudflare Email Protection."""
    try:
        r = int(email_code[:2], 16)
        email = "".join([chr(int(email_code[i:i + 2], 16) ^ r) for i in range(2, len(email_code), 2)])
        return clean_email(email)
    except Exception:
        return ""


async def crawl_site_for_email(page, web_url: str) -> str:
    """Mở website công ty trực quan trên Chrome để quét Email B2B."""
    if not is_valid_website(web_url):
        return ""
    u_str = web_url.strip()
    if not u_str.startswith("http"):
        u_str = "https://" + u_str

    try:
        parsed_init = urllib.parse.urlparse(u_str)
        initial_domain = parsed_init.netloc.replace("www.", "").lower()
        if not initial_domain or len(initial_domain) < 4:
            return ""
    except Exception:
        return ""

    domain = initial_domain
    root = f"{parsed_init.scheme}://{parsed_init.netloc}"
    found_emails: set[str] = set()

    try:
        await page.goto(u_str, wait_until="domcontentloaded", timeout=14000)
        await asyncio.sleep(1.0)

        actual_url = page.url or u_str
        parsed_actual = urllib.parse.urlparse(actual_url)
        if parsed_actual.netloc:
            domain = parsed_actual.netloc.replace("www.", "").lower()
            root = f"{parsed_actual.scheme}://{parsed_actual.netloc}"

        try:
            p_title = (await page.title() or "").lower()
            if any(g in p_title or g in actual_url.lower() or g in domain for g in GAMBLING_KEYWORDS):
                return ""
        except Exception:
            pass

        html = await page.content()

        for m in re.findall(r'href=["\']mailto:([^"?\'>]+)', html, re.I):
            em = clean_email(m.split("?")[0])
            if em:
                found_emails.add(em)

        for cf in re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', html):
            em = decode_cf(cf)
            if em:
                found_emails.add(em)

        for raw_em in re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}", html):
            em = clean_email(raw_em)
            if em:
                found_emails.add(em)

        if found_emails and any(score_email_b2b_lt(e, domain) >= 90 for e in found_emails):
            return max(found_emails, key=lambda e: score_email_b2b_lt(e, domain))

        contact_sublinks = []
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            h = a["href"].strip()
            h_low = h.lower()
            txt = a.get_text().lower()
            if any(k in h_low or k in txt for k in ["kontakt", "contact", "apie", "karjer", "darb", "about", "cv"]):
                full = urllib.parse.urljoin(actual_url, h)
                clean_full = full.split("#")[0].rstrip("/")
                if domain in clean_full.lower() and clean_full not in contact_sublinks:
                    contact_sublinks.append(clean_full)

        contact_sublinks.sort(key=lambda u: 0 if any(k in u.lower() for k in ["karjer", "darb", "contact", "kontakt"]) else 1)

        for cl in contact_sublinks[:4]:
            try:
                await page.goto(cl, wait_until="domcontentloaded", timeout=10000)
                await asyncio.sleep(0.8)
                sub_html = await page.content()
                for m in re.findall(r'href=["\']mailto:([^"?\'>]+)', sub_html, re.I):
                    em = clean_email(m.split("?")[0])
                    if em:
                        found_emails.add(em)
                for cf in re.findall(r'data-cfemail=["\']([a-fA-F0-9]+)["\']', sub_html):
                    em = decode_cf(cf)
                    if em:
                        found_emails.add(em)
                for raw_em in re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}", sub_html):
                    em = clean_email(raw_em)
                    if em:
                        found_emails.add(em)
                if found_emails and any(score_email_b2b_lt(e, domain) >= 90 for e in found_emails):
                    break
            except Exception:
                pass
    except Exception:
        pass

    if not found_emails:
        candidates = [
            f"{root}/kontaktai", f"{root}/kontaktai.html", f"{root}/karjera",
            f"{root}/darbas", f"{root}/cv", f"{root}/contacts", f"{root}/contact",
            f"{root}/apie-mus", f"{root}/about",
        ]
        for cu in candidates:
            try:
                await page.goto(cu, wait_until="domcontentloaded", timeout=8000)
                await asyncio.sleep(0.5)
                c_html = await page.content()
                for raw_em in re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}", c_html):
                    em = clean_email(raw_em)
                    if em:
                        found_emails.add(em)
                if found_emails:
                    break
            except Exception:
                pass

    valid = [e for e in found_emails if score_email_b2b_lt(e, domain) > 0]
    return max(valid, key=lambda e: score_email_b2b_lt(e, domain)) if valid else ""


def locate_input_csv() -> Path:
    """Find input CSV file across root, archive, and csdl_mlt."""
    for p in INPUT_CANDIDATES:
        if p.exists() and p.stat().st_size > 500:
            return p
    raise FileNotFoundError(f"Could not locate LT_AGCY_INLT_2COL.csv in {[str(p) for p in INPUT_CANDIDATES]}")


def save_and_reorder_master(df: pd.DataFrame) -> int:
    """
    Save 1ENR, 2COL, and READY CSVs adhering to Rule 1, 2, 3, 10:
    100% of companies with valid Email are pushed to the top (rows 1..N).
    Sync automatically to archive/lt_lithuania/ and csdl_mlt/.
    """
    df_out = df.copy()
    if "SĐT" in df_out.columns:
        df_out["SĐT"] = df_out["SĐT"].apply(clean_phone_lt)
    if "Email" in df_out.columns:
        df_out["Email"] = df_out["Email"].apply(clean_email)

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

    # Master 1ENR
    df_sorted.to_csv(OUTPUT_1ENR_PATH, index=False, encoding="utf-8-sig")
    # Cold Mail 2COL
    df_col.to_csv(OUTPUT_2COL_PATH, index=False, encoding="utf-8-sig")
    # Only Ready
    df_ready = df_col[df_col["Email"] != ""].copy()
    df_ready["No."] = range(1, len(df_ready) + 1)
    df_ready.to_csv(OUTPUT_READY_PATH, index=False, encoding="utf-8-sig")

    # Sync to archive and csdl_mlt
    for folder in [ARCHIVE_DIR, CSDL_DIR]:
        folder.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(OUTPUT_1ENR_PATH, folder / OUTPUT_1ENR_NAME)
            shutil.copy2(OUTPUT_2COL_PATH, folder / OUTPUT_2COL_NAME)
            shutil.copy2(OUTPUT_READY_PATH, folder / OUTPUT_READY_NAME)
        except Exception:
            pass

    return len(has_em)


async def run_enrichment(headless: bool = False, limit: int = 0) -> None:
    """Main enrichment workflow executing Google Maps queries & deep website crawling."""
    input_csv = locate_input_csv()

    print("=" * 85)
    print("📍  GOOGLE MAPS ENRICHMENT - LITHUANIAN EMPLOYMENT ACTIVITIES (LT_AGCY_GMAP)")
    print(f"  Input CSV   : {input_csv}")
    print(f"  Master 1ENR : {OUTPUT_1ENR_NAME}")
    print(f"  ColdMail    : {OUTPUT_2COL_NAME}")
    print(f"  Ready Only  : {OUTPUT_READY_NAME}")
    print(f"  Trình duyệt : {'Chạy ngầm (Headless)' if headless else 'Trực quan (Headless=False) - Viewport 1280x800'}")
    if limit > 0:
        print(f"  Limit       : {limit} công ty")
    print("=" * 85 + "\n")

    df = pd.read_csv(input_csv, encoding="utf-8-sig", dtype=str).fillna("")
    if "Công ty" in df.columns:
        df = df[~df["Công ty"].astype(str).apply(is_blacklisted_company)].reset_index(drop=True)
    total_companies = len(df)

    cache: dict[str, dict] = {}
    if CACHE_PATH.exists():
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as f:
                cache = json.load(f)
            print(f"[*] Nạp Cache Checkpoint: {len(cache):,} công ty đã lưu từ trước.")
        except Exception:
            pass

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
                df.at[idx, "Liên Hệ mail"] = f"mailto:{df.at[idx, 'Email']}"
            if cached_item.get("Web") and not str(df.at[idx, "Liên Hệ"]).strip():
                df.at[idx, "Liên Hệ"] = cached_item["Web"]
            if cached_item.get("Phone") and not clean_phone_lt(df.at[idx, "SĐT"]):
                df.at[idx, "SĐT"] = clean_phone_lt(cached_item["Phone"])

        em = clean_email(df.at[idx, "Email"])
        if em:
            already_has += 1
            continue

        unprocessed_indices.append(idx)

    print(f"[*] Tổng số doanh nghiệp trong tệp : {total_companies:,}")
    print(f"[*] Đã có Email hợp lệ (Bảo lưu)   : {already_has:,} ({already_has / total_companies * 100:.1f}%)")
    print(f"[*] CẦN LÀM GIÀU THÊM QUA GOOGLE MAPS : {len(unprocessed_indices):,} công ty\n")

    if not unprocessed_indices:
        print("[✔] 100% công ty trong danh sách đã có Email đầy đủ!")
        final_em = save_and_reorder_master(df)
        print(f"[+] Hoàn tất xuất file! Tổng số Email hợp lệ: {final_em:,}")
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

        await browser.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
        """)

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
                try:
                    page = await browser.new_page()
                except Exception:
                    pass

            comp = str(df.at[idx, "Công ty"]).strip()
            curr_phone = clean_phone_lt(df.at[idx, "SĐT"])
            curr_web = str(df.at[idx, "Liên Hệ"]).strip()
            curr_addr = str(df.at[idx, "Địa chỉ"]).strip()
            city = extract_city(curr_addr)
            cache_key = comp.lower()

            found_email = ""
            gmap_web = None
            gmap_phone = None

            print(f"[{processed + 1:04d}/{len(target_list):04d}] {comp[:32]:<32} | ", end="", flush=True)

            # BƯỚC 1: Nếu công ty đã có website nhưng chưa quét được mail ở lần cào thô trước
            if curr_web and is_valid_website(curr_web):
                found_email = await crawl_site_for_email(page, curr_web)
                if found_email:
                    print(f"WEB CÓ SẴN: {curr_web[:22]:<22} | EMAIL: {found_email}")
                    new_emails_found += 1

            # BƯỚC 2: Nếu vẫn chưa có Email -> Tìm kiếm trên Google Maps
            if not found_email:
                clean_comp = re.sub(r'["\'„“”«»]', "", comp).strip()
                core_name = normalize_text_core(comp)
                queries = []
                if city:
                    queries.append(f"{clean_comp} {city}")
                    queries.append(f"{core_name} {city}")
                else:
                    queries.append(f"{clean_comp} Lithuania")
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

                            # Tự động đồng ý Cookie Modal của Google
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

                            # Bắt Captcha Google
                            if "google.com/sorry" in page.url or "consent.google.com" in page.url or await page.query_selector("iframe[src*='recaptcha']"):
                                print("\n\a" + "!" * 80)
                                print("[CẢNH BÁO BOT] PHÁT HIỆN CAPTCHA GOOGLE TRÊN CHROME!")
                                print("Vui lòng giải captcha trên cửa sổ Chrome. Hệ thống kiên nhẫn chờ 120s...")
                                print("!" * 80 + "\n")
                                for _ in range(60):
                                    await asyncio.sleep(2.0)
                                    if "google.com/sorry" not in page.url and not await page.query_selector("iframe[src*='recaptcha']"):
                                        print("[+] Captcha đã được xử lý! Tự động quét tiếp...\n")
                                        await page.goto(url, wait_until="domcontentloaded", timeout=20000)
                                        await asyncio.sleep(1.5)
                                        break

                            # Chờ Google Maps SPA tải kết quả
                            for _ in range(8):
                                if await page.query_selector('a[href*="/maps/place/"], h1.DUwDvf, div[role="feed"]'):
                                    break
                                body_txt = await page.evaluate("() => document.body ? document.body.innerText : ''")
                                if any(no_k in body_txt for no_k in ["Nenašli sa žiadne výsledky", "Google Maps can't find", "No results found"]):
                                    break
                                await asyncio.sleep(1.0)

                            # 1. Kiểm tra danh sách kết quả (Multiple places)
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
                                            await asyncio.sleep(1.0)
                                        except Exception:
                                            await asyncio.sleep(1.5)
                                        matched = True
                                        break
                            else:
                                # 2. Kiểm tra trang chi tiết trực tiếp (Single direct place)
                                title_elem = await page.query_selector("h1.DUwDvf")
                                if title_elem:
                                    t_text = await title_elem.inner_text()
                                    is_ok, _ = is_valid_name_match(comp, t_text)
                                    matched = is_ok

                            if matched:
                                # Lấy Website từ Google Maps
                                web_btn = await page.query_selector('a[data-item-id="authority"]')
                                if web_btn:
                                    cand_web = await web_btn.get_attribute("href")
                                    if cand_web and is_valid_website(cand_web):
                                        gmap_web = cand_web

                                # Lấy SĐT từ Google Maps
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
                                await asyncio.sleep(2.0)
                                if page.is_closed():
                                    try:
                                        page = await browser.new_page()
                                    except Exception:
                                        pass

                # Cập nhật Website / SĐT mới từ Google Maps
                if gmap_web and not curr_web:
                    df.at[idx, "Liên Hệ"] = gmap_web
                    curr_web = gmap_web
                    new_webs_found += 1

                if gmap_phone and not curr_phone:
                    df.at[idx, "SĐT"] = clean_phone_lt(gmap_phone)
                    curr_phone = df.at[idx, "SĐT"]
                    new_phones_found += 1

                # Quét Email từ Website vừa tìm được qua Google Maps
                if curr_web and is_valid_website(curr_web):
                    found_email = await crawl_site_for_email(page, curr_web)
                    if found_email:
                        new_emails_found += 1
                        print(f"GMAP->WEB: {curr_web[:22]:<22} | EMAIL: {found_email}")
                    else:
                        print(f"GMAP->WEB: {curr_web[:22]:<22} | (Chưa thấy mail)")
                elif matched and gmap_phone:
                    print(f"GMAP: {clean_phone_lt(gmap_phone):<20} | (Khớp Maps - Có SĐT)")
                elif matched:
                    print(f"GMAP | (Khớp địa điểm - Không có web)")
                else:
                    print(f"No match | (Không tìm thấy trên Maps)")

            # Cập nhật kết quả vào DataFrame
            if found_email:
                df.at[idx, "Email"] = clean_email(found_email)
                df.at[idx, "Liên Hệ mail"] = f"mailto:{found_email}"

            cache[cache_key] = {
                "Web": curr_web,
                "Email": found_email,
                "Phone": curr_phone,
                "Timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            }

            processed += 1

            # Lưu tăng dần định kỳ mỗi 5 công ty (Rule 5)
            if processed % 5 == 0:
                with open(CACHE_PATH, "w", encoding="utf-8") as f:
                    json.dump(cache, f, ensure_ascii=False, indent=2)
                curr_total_emails = save_and_reorder_master(df)
                print(
                    f"  --> [CHECKPOINT] Đã lưu tăng dần! Hiện có {curr_total_emails:,}/{total_companies:,} công ty có Email được đưa lên đầu file CSV."
                )

        # Lưu lần cuối khi hoàn tất
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)

        final_emails = save_and_reorder_master(df)

        print("\n" + "=" * 85)
        print("🏆  HOÀN TẤT TIẾN TRÌNH LÀM GIÀU DỮ LIỆU GOOGLE MAPS!")
        print(f" [*] Tổng số công ty          : {total_companies:,}")
        print(f" [*] Đã bóc tách được Email   : {final_emails:,} / {total_companies:,} ({(final_emails / total_companies) * 100:.1f}%)")
        print(f" [*] Email mới tìm thấy thêm  : +{new_emails_found:,}")
        print(f" [*] Website mới tìm thấy thêm: +{new_webs_found:,}")
        print(f" [*] SĐT mới tìm thấy thêm    : +{new_phones_found:,}")
        print(f" [*] Đã lưu đồng bộ ra các tệp chuẩn 17 ký tự (Rule 10):")
        print(f"     - {OUTPUT_1ENR_PATH.name} (Thư mục gốc & archive/)")
        print(f"     - {OUTPUT_2COL_PATH.name} (Chuẩn Cold Mail 20 cột)")
        print(f"     - {OUTPUT_READY_PATH.name} (Chỉ các hàng có email)")
        print("=" * 85 + "\n")

        await browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Google Maps Enrichment for Lithuanian Employment Activities (NACE 78)")
    parser.add_argument("--headless", action="store_true", help="Chạy ngầm không mở cửa sổ (mặc định mở trực quan)")
    parser.add_argument("--limit", type=int, default=0, help="Giới hạn số công ty xử lý (0 = toàn bộ)")
    args = parser.parse_args()

    asyncio.run(run_enrichment(headless=args.headless, limit=args.limit))


if __name__ == "__main__":
    main()

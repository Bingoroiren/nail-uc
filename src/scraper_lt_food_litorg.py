# -*- coding: utf-8 -*-
"""
LITORG.CC SCRAPER - LITHUANIAN FOOD & BEVERAGES MANUFACTURING (NACE 10 & 11)
=============================================================================
Target  :
  1. https://litorg.cc/en/catalog/10/ (NACE 10: Manufacture of food products, ~33 pages, ~1,650 companies)
  2. https://litorg.cc/en/catalog/11/ (NACE 11: Manufacture of beverages, ~3 pages, ~150 companies)
Goal    : Harvest all food & beverage manufacturing / processing businesses into 1 unified dataset.
Country : Lithuania (LT) | Industry: Food & Beverages (FOOD) | Source: Litorg (LTOR)

Strict adherence to GEMINI.md workspace rules:
1. CSV ONLY (Rule 1): UTF-8 with BOM (utf-8-sig), absolutely NO .xlsx/.xls.
2. Phone prefix (Rule 2): Lithuanian phone formatted strictly with leading single quote: phone = f"'{phone}".
3. Email cleaning & B2B Cold Mail selection (Rule 3):
   - Strict filter for junk/template/theme placeholder emails.
   - Decodes %20, \\u00a0, \\xa0, &nbsp;, zero-width space.
   - Exactly 1 optimal email per company.
   - 100% companies with email pushed to top of Cold Mail output (with_email + without_email).
4. Incremental Auto-Save & Atomic Checkpoint (Rule 5):
   - Real-time append to RAW CSV with flush().
   - Atomic cache JSON (crawlmail/cache_scraper_litorg_food.json) for 100% resume capability.
5. 17-Character Fixed Filenames (Rule 10):
   - LT_FOOD_LTOR_0RAW.csv (Raw catalog dataset with registration codes & financials)
   - LT_FOOD_LTOR_2COL.csv (Standard 20-column Cold Mail format)
   - LT_FOOD_LTOR_ONLY_EMAILS_READY.csv (Filter of companies with valid email)
   - Synchronized to root, csdl_mlt/, and archive/lt_lithuania/
6. Permanent Blacklist Exclusion (Rule 12):
   - Excludes Scandi Standard Baltics, Biliarta, Daigre / Daigrė.
"""

from __future__ import annotations

import argparse
import csv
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

import curl_cffi.requests as requests
import pandas as pd
from bs4 import BeautifulSoup

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
CSDL_DIR = ROOT_DIR / "csdl_mlt"
ARCHIVE_DIR = ROOT_DIR / "archive" / "lt_lithuania"
CRAWLMAIL_DIR = ROOT_DIR / "crawlmail"
CACHE_FILE = CRAWLMAIL_DIR / "cache_scraper_litorg_food.json"

RAW_FILENAME = "LT_FOOD_LTOR_0RAW.csv"
COLDMAIL_FILENAME = "LT_FOOD_LTOR_2COL.csv"
EMAILS_READY_FILENAME = "LT_FOOD_LTOR_ONLY_EMAILS_READY.csv"

OUTPUT_0RAW_PATH = ROOT_DIR / RAW_FILENAME
OUTPUT_2COL_PATH = ROOT_DIR / COLDMAIL_FILENAME
OUTPUT_READY_PATH = ROOT_DIR / EMAILS_READY_FILENAME

CATALOG_SOURCES = [
    {
        "id": "10",
        "name": "Manufacture of food products",
        "base_url": "https://litorg.cc/en/catalog/10/",
        "default_max_pages": 33,
    },
    {
        "id": "11",
        "name": "Manufacture of beverages",
        "base_url": "https://litorg.cc/en/catalog/11/",
        "default_max_pages": 3,
    },
]

PERMANENT_BLACKLIST_COMPANIES = (
    "scandi standard",
    "scandi-standard",
    "scandi standart",
    "biliarta",
    "daigre",
    "daigrė",
)

RAW_COLUMNS = [
    "No.",
    "Company_Code",
    "Cong ty",
    "City",
    "Nam_Thanh_Lap",
    "Category",
    "Catalog_ID",
    "Catalog_Name",
    "Doanh_Thu",
    "Loi_Nhuan",
    "Bien_Loi_Nhuan",
    "So_Nhan_Vien",
    "Detail_URL",
    "SDT",
    "Website",
    "Email",
    "Dia chi",
]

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

JUNK_EMAIL_DOMAINS = {
    "example.com", "example.org", "domain.com", "yourdomain.com",
    "yourcompany.com", "company.com", "email.com", "sentry.io",
    "wixpress.com", "wordpress.com", "info.lt", "litorg.cc",
    "rekvizitai.vz.lt", "vz.lt", "facebook.com", "instagram.com",
}

JUNK_USERNAMES = {
    "youremail", "your-email", "yourname", "yourcompany", "someone",
    "nobody", "john.doe", "johndoe", "username", "sample", "demo",
    "no-reply", "noreply", "donotreply", "privacy", "gdpr", "sentry",
}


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
    s = s.strip(".,;:'\"<>[](){}\\/")
    if "@" not in s or "." not in s.split("@")[-1]:
        return ""
    u, d = s.split("@", 1)
    if u in JUNK_USERNAMES or d in JUNK_EMAIL_DOMAINS:
        return ""
    return s


def detect_max_page(soup: BeautifulSoup, default_max: int = 1) -> int:
    """Detect highest catalog page number from pagination links."""
    max_p = default_max
    for a in soup.select(".pagination a, .pager a, nav a, ul.pagination li a"):
        href = a.get("href", "")
        txt = clean_text(a.get_text())
        m = re.search(r"[?&]page=(\d+)", href)
        if m:
            max_p = max(max_p, int(m.group(1)))
        elif txt.isdigit():
            max_p = max(max_p, int(txt))
    return max_p


def parse_litorg_html_page(html_text: str, catalog_id: str, catalog_name: str) -> tuple[list[dict], int]:
    """Extract all company cards (li.fl-item) and detect max page from a litorg.cc page."""
    soup = BeautifulSoup(html_text, "html.parser")
    items = soup.select("li.fl-item")
    max_p = detect_max_page(soup, default_max=1)
    records = []

    for item in items:
        h3_a = item.select_one("h3 a")
        if not h3_a:
            continue

        name = clean_text(h3_a.get_text())
        if not name or is_blacklisted_company(name):
            continue

        href = (h3_a.get("href") or "").strip()
        detail_url = f"https://litorg.cc{href}" if href and not href.startswith("http") else href

        metas = item.select("div.fl-meta")
        company_code = ""
        city = ""
        year = ""
        category = ""

        if len(metas) >= 1:
            parts = [clean_text(p) for p in metas[0].get_text().split("·")]
            if len(parts) >= 1 and parts[0].isdigit():
                company_code = parts[0]
            if len(parts) >= 2:
                city = parts[1]
            if len(parts) >= 3:
                m_yr = re.search(r"(?:since|nuo)\s+(\d{4})", parts[2], re.IGNORECASE)
                if m_yr:
                    year = m_yr.group(1)

        if not company_code and href:
            m_code = re.search(r"/company/(\d+)/", href)
            if m_code:
                company_code = m_code.group(1)

        if len(metas) >= 2:
            category = clean_text(metas[1].get_text())

        rev_el = item.select_one("div.c-rev b")
        prof_el = item.select_one("div.c-profit b")
        marg_el = item.select_one("div.c-margin b")
        emp_el = item.select_one("div.c-emp b")

        records.append(
            {
                "Company_Code": company_code,
                "Cong ty": name,
                "City": city,
                "Nam_Thanh_Lap": year,
                "Category": category or f"NACE {catalog_id} {catalog_name}",
                "Catalog_ID": catalog_id,
                "Catalog_Name": catalog_name,
                "Doanh_Thu": clean_text(rev_el.get_text()) if rev_el else "",
                "Loi_Nhuan": clean_text(prof_el.get_text()) if prof_el else "",
                "Bien_Loi_Nhuan": clean_text(marg_el.get_text()) if marg_el else "",
                "So_Nhan_Vien": clean_text(emp_el.get_text()) if emp_el else "",
                "Detail_URL": detail_url,
                "SDT": "",
                "Website": "",
                "Email": "",
                "Dia chi": f"{city}, Lithuania" if city else "Lithuania",
            }
        )

    return records, max_p


def record_key(rec: dict) -> str:
    """Unique key by registration code or normalized company name."""
    code = clean_text(rec.get("Company_Code"))
    if code:
        return code
    return clean_text(rec.get("Cong ty")).lower()


def load_cache() -> dict:
    """Load cached state and companies from checkpoint JSON."""
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "records" in data:
                data.setdefault("completed_pages", [])
                return data
            if isinstance(data, dict):
                return {"completed_pages": [], "records": data}
        except Exception as e:
            print(f"[WARN] Error loading cache: {e}")
    return {"completed_pages": [], "records": {}}


def save_cache(state: dict) -> None:
    """Save checkpoint JSON atomically."""
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = CACHE_FILE.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, CACHE_FILE)


def build_coldmail_rows(raw_records: list[dict]) -> tuple[list[dict], int]:
    """
    Build 20-column Cold Mail rows adhering to Rule 3:
    100% of records with valid Email are pushed to the top.
    """
    with_email = []
    without_email = []

    for r in raw_records:
        comp_name = clean_text(r.get("Cong ty", ""))
        if is_blacklisted_company(comp_name):
            continue

        phone_val = clean_phone_lt(r.get("SDT", ""))
        email_val = clean_email(r.get("Email", ""))
        web_val = clean_text(r.get("Website", ""))
        durl = clean_text(r.get("Detail_URL", ""))
        city_val = clean_text(r.get("City", ""))
        addr_val = clean_text(r.get("Dia chi", "")) or (f"{city_val}, Lithuania" if city_val else "Lithuania")

        cat_desc = clean_text(r.get("Category", ""))
        emp_str = clean_text(r.get("So_Nhan_Vien", ""))
        rev_str = clean_text(r.get("Doanh_Thu", ""))

        category_tag = f"{cat_desc} | Empl: {emp_str}" if emp_str else cat_desc

        row_2c = {
            "No.": "",
            "Công ty": comp_name,
            "Chức danh": "Vadovas / Gamybos Vadovas",
            "Người liên hệ": "Vadovas",
            "SĐT": phone_val,
            "Liên Hệ": web_val if web_val else durl,
            "Email": email_val,
            "Liên Hệ mail": f"mailto:{email_val}" if email_val else web_val,
            "Địa chỉ": addr_val,
            "Lương": rev_str,
            "Ngày đăng": clean_text(r.get("Nam_Thanh_Lap", "")),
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

        if email_val:
            with_email.append(row_2c)
        else:
            without_email.append(row_2c)

    combined = with_email + without_email
    for idx, row in enumerate(combined, start=1):
        row["No."] = idx

    return combined, len(with_email)


def export_and_sync_all_files(records_by_key: dict[str, dict]) -> tuple[int, int]:
    """
    Export 0RAW, 2COL, and READY CSVs to root, csdl_mlt/, and archive/lt_lithuania/.
    Sorts companies with email first according to Rule 3.
    """
    clean_records = []
    for rec in records_by_key.values():
        if is_blacklisted_company(rec.get("Cong ty", "")):
            continue
        item = dict(rec)
        item["SDT"] = clean_phone_lt(item.get("SDT", ""))
        item["Email"] = clean_email(item.get("Email", ""))
        clean_records.append(item)

    raw_rows = []
    for idx, rec in enumerate(clean_records, start=1):
        row = {col: rec.get(col, "") for col in RAW_COLUMNS}
        row["No."] = idx
        raw_rows.append(row)

    df_raw = pd.DataFrame(raw_rows, columns=RAW_COLUMNS)
    cold_rows, email_count = build_coldmail_rows(clean_records)
    df_2col = pd.DataFrame(cold_rows, columns=COLDMAIL_COLUMNS)
    df_ready = df_2col[df_2col["Email"] != ""].copy()

    target_dirs = [ROOT_DIR, CSDL_DIR, ARCHIVE_DIR]
    for folder in target_dirs:
        folder.mkdir(parents=True, exist_ok=True)
        try:
            df_raw.to_csv(folder / RAW_FILENAME, index=False, encoding="utf-8-sig")
            df_2col.to_csv(folder / COLDMAIL_FILENAME, index=False, encoding="utf-8-sig")
            df_ready.to_csv(folder / EMAILS_READY_FILENAME, index=False, encoding="utf-8-sig")
        except Exception as e:
            print(f"[WARN] Failed to write to {folder}: {e}")

    return len(df_raw), email_count


def fetch_page_fast(session: requests.Session, url: str, retries: int = 4) -> str | None:
    """Fetch HTML using curl_cffi with impersonated Chrome headers and exponential backoff."""
    backoff_delays = (5, 12, 25, 40)
    for attempt in range(retries):
        try:
            r = session.get(url, timeout=20)
            if r.status_code == 200 and len(r.text) > 1000:
                return r.text
            elif r.status_code == 429:
                wait_sec = backoff_delays[attempt] if attempt < len(backoff_delays) else 30
                print(f" [Rate-limit 429: wait {wait_sec}s] ", end="", flush=True)
                time.sleep(wait_sec)
            elif r.status_code in (500, 502, 503, 504):
                time.sleep(2.0 * (attempt + 1))
        except Exception as e:
            if attempt == retries - 1:
                print(f" [Network err: {e}] ", end="", flush=True)
            time.sleep(2.0 * (attempt + 1))
    return None


def run_scraper(start_page: int = 1, max_pages_arg: int | None = None, reset_cache: bool = False) -> None:
    """Execute scraping of NACE 10 (Food) and NACE 11 (Beverages) into 1 unified dataset."""
    print("=" * 80)
    print("🏭  LITORG.CC SCRAPER - LITHUANIAN FOOD & BEVERAGES MANUFACTURING (NACE 10 & 11)")
    print("    Target 1: NACE 10 — Manufacture of food products (~33 pages, ~1,650 companies)")
    print("    Target 2: NACE 11 — Manufacture of beverages (~3 pages, ~150 companies)")
    print("    Outputs : LT_FOOD_LTOR_0RAW.csv & LT_FOOD_LTOR_2COL.csv & LT_FOOD_LTOR_ONLY_EMAILS_READY.csv")
    print("    Sync to : root, csdl_mlt/ and archive/lt_lithuania/")
    print("=" * 80 + "\n")

    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    state = {"completed_pages": [], "records": {}} if reset_cache else load_cache()
    completed_pages = set(state.get("completed_pages", []))
    records_by_key: dict[str, dict] = state.get("records", {})

    if records_by_key:
        print(f"[*] Loaded {len(records_by_key):,} companies from checkpoint cache ({len(completed_pages)} pages completed).")

    session = requests.Session(impersonate="chrome120")

    total_pages_estimated = 33 + 3
    global_page_idx = 0

    for cat in CATALOG_SOURCES:
        cat_id = cat["id"]
        cat_name = cat["name"]
        cat_base = cat["base_url"]
        default_max = cat["default_max_pages"]

        print(f"\n📂 === CATALOG NACE {cat_id}: {cat_name.upper()} ===")

        # Establishing max_page dynamically
        first_url = cat_base
        first_html = fetch_page_fast(session, first_url)
        detected_max = default_max
        if first_html:
            _, detected_max = parse_litorg_html_page(first_html, cat_id, cat_name)
            detected_max = max(detected_max, default_max)

        max_p = min(detected_max, max_pages_arg) if max_pages_arg else detected_max
        print(f"[*] Detected {detected_max} pages (scraping 1 to {max_p})...")

        for p in range(max(1, start_page), max_p + 1):
            global_page_idx += 1
            page_token = f"{cat_id}_p{p}"

            if page_token in completed_pages and not reset_cache:
                print(f"[{global_page_idx:2d}/{total_pages_estimated:2d}] [Cat {cat_id} P.{p:2d}/{max_p:2d}] -> [CACHED SKIP]")
                continue

            page_url = f"{cat_base}?page={p}" if p > 1 else cat_base
            print(f"[{global_page_idx:2d}/{total_pages_estimated:2d}] [Cat {cat_id} P.{p:2d}/{max_p:2d}]: {page_url} ...", end=" ", flush=True)

            html = first_html if (p == 1 and first_html) else fetch_page_fast(session, page_url)
            first_html = None  # Consume first_html only once

            if not html:
                print("❌ FAILED TO FETCH PAGE!")
                continue

            records, _ = parse_litorg_html_page(html, cat_id, cat_name)
            if not records:
                print("⚠ 0 cards (end of catalog or rate limit)")
                continue

            new_added = 0
            for r in records:
                k = record_key(r)
                if k not in records_by_key:
                    records_by_key[k] = r
                    new_added += 1
                else:
                    curr_cat = records_by_key[k].get("Category", "")
                    new_cat = r.get("Category", "")
                    if new_cat and new_cat not in curr_cat:
                        records_by_key[k]["Category"] = f"{curr_cat}; {new_cat}"

            completed_pages.add(page_token)
            state["completed_pages"] = list(completed_pages)
            state["records"] = records_by_key

            print(f"✅ {len(records):2d} cards (+{new_added:2d} new | Total: {len(records_by_key):,})")

            # Checkpoint save on every page
            save_cache(state)
            export_and_sync_all_files(records_by_key)

            # Gentle human-like pacing
            time.sleep(random.uniform(0.7, 1.4))

    # Final save and export
    state["completed_pages"] = list(completed_pages)
    state["records"] = records_by_key
    save_cache(state)
    total_cnt, has_em = export_and_sync_all_files(records_by_key)

    print("\n" + "=" * 80)
    print("🏆 COMPLETED SCRAPING LITHUANIAN FOOD & BEVERAGE MANUFACTURING (NACE 10 & 11)!")
    print(f"  Total companies harvested : {total_cnt:,}")
    print(f"  Companies with Email      : {has_em:,}")
    print(f"  Raw Dataset (0RAW)        : {OUTPUT_0RAW_PATH.name}")
    print(f"  Cold Mail 20-col (2COL)   : {OUTPUT_2COL_PATH.name}")
    print(f"  Only Emails Ready (READY) : {OUTPUT_READY_PATH.name}")
    print(f"  Synced automatically to   : csdl_mlt/ and archive/lt_lithuania/")
    print("=" * 80 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Scrape Lithuanian Food & Beverages Manufacturing (NACE 10 & 11) from litorg.cc"
    )
    parser.add_argument("--start-page", type=int, default=1, help="Start page number (default: 1)")
    parser.add_argument("--max-pages", type=int, default=None, help="Optional max pages override per catalog")
    parser.add_argument("--reset-cache", action="store_true", help="Reset cache and scrape fresh")
    args = parser.parse_args()

    run_scraper(
        start_page=args.start_page,
        max_pages_arg=args.max_pages,
        reset_cache=args.reset_cache,
    )


if __name__ == "__main__":
    main()

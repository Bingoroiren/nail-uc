# -*- coding: utf-8 -*-
"""
LITORG.CC SCRAPER - LITHUANIAN LAND & ROAD TRANSPORT (NACE 49.4, 49.31, 49.32, 49.39)
======================================================================================
Targets:
  1. https://litorg.cc/en/catalog/49.4/  (Freight transport by road and removal services)
  2. https://litorg.cc/en/catalog/49.31/ (Scheduled passenger transport by road)
  3. https://litorg.cc/en/catalog/49.32/ (Non-scheduled passenger transport by road)
  4. https://litorg.cc/en/catalog/49.39/ (Other passenger land transport n.e.c.)

Outputs (CSV UTF-8 with BOM - utf-8-sig):
  - archive/lt_lithuania/LT_TRNS_LTOR_0RAW.csv & csdl_mlt/LT_TRNS_LTOR_0RAW.csv
  - LT_TRNS_LTOR_2COL.csv (root, archive/lt_lithuania/, csdl_mlt/)
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import sys
import time
import unicodedata
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup
from curl_cffi import requests

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    except Exception:
        pass

ROOT_DIR = Path(__file__).resolve().parent.parent
CSDL_DIR = ROOT_DIR / "csdl_mlt"
ARCHIVE_DIR = ROOT_DIR / "archive" / "lt_lithuania"
CACHE_FILE = ROOT_DIR / "crawlmail" / "cache_scraper_litorg_trns.json"
USER_DATA_DIR = ROOT_DIR / "chrome_user_data" / "native_chrome"

CATALOGS = [
    ("49.4", "Freight transport by road and removal services", "https://litorg.cc/en/catalog/49.4/"),
    ("49.31", "Scheduled passenger transport by road", "https://litorg.cc/en/catalog/49.31/"),
    ("49.32", "Non-scheduled passenger transport by road", "https://litorg.cc/en/catalog/49.32/"),
    ("49.39", "Other passenger land transport n.e.c.", "https://litorg.cc/en/catalog/49.39/"),
]

RAW_FILENAME = "LT_TRNS_LTOR_0RAW.csv"
COLDMAIL_FILENAME = "LT_TRNS_LTOR_2COL.csv"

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

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,lt;q=0.8",
}


def clean_text(val) -> str:
    if val is None:
        return ""
    text = str(val)
    for bad in ("\u00a0", "\xa0", "\u200b", "\ufeff"):
        text = text.replace(bad, " ")
    return re.sub(r"\s+", " ", text).strip()


def is_blacklisted_company(name: str) -> bool:
    if not name:
        return False
    norm = unicodedata.normalize("NFKD", str(name)).lower()
    clean = "".join(c for c in norm if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST_COMPANIES)


def is_cloudflare_gate(title: str, html_text: str) -> bool:
    t_low = (title or "").lower()
    h_low = (html_text or "").lower()
    return (
        "just a moment" in t_low
        or "verify you are human" in h_low
        or "cf-turnstile" in h_low
    )


def detect_max_page(soup: BeautifulSoup) -> int:
    max_p = 1
    for a in soup.select(".pagination a, .pager a, nav a"):
        href = a.get("href", "")
        txt = clean_text(a.get_text())
        m = re.search(r"[?&]page=(\d+)", href)
        if m:
            max_p = max(max_p, int(m.group(1)))
        elif txt.isdigit():
            max_p = max(max_p, int(txt))
    return max_p


def parse_litorg_html_page(html_text: str, catalog_id: str, catalog_name: str, page_title: str = "") -> tuple[list[dict], int, bool]:
    soup = BeautifulSoup(html_text, "html.parser")
    if not page_title and soup.title:
        page_title = soup.title.get_text(strip=True)

    items = soup.select("li.fl-item")
    if not items and is_cloudflare_gate(page_title, html_text):
        return [], 1, True

    max_p = detect_max_page(soup)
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

    return records, max_p, False


def record_key(rec: dict) -> str:
    code = clean_text(rec.get("Company_Code"))
    if code:
        return code
    return clean_text(rec.get("Cong ty")).lower()


def load_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("completed", {})
                data.setdefault("max_pages", {})
                data.setdefault("records", {})
                return data
        except Exception as e:
            print(f"[WARN] Could not read cache file: {e}")
    return {"completed": {}, "max_pages": {}, "records": {}}


def save_cache(state: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = CACHE_FILE.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, CACHE_FILE)


def merge_records(records_by_key: dict[str, dict], recs: list[dict]) -> int:
    new_cnt = 0
    for rec in recs:
        k = record_key(rec)
        if not k:
            continue
        if k not in records_by_key:
            records_by_key[k] = dict(rec)
            new_cnt += 1
        else:
            existing = records_by_key[k]
            cat_id = rec.get("Catalog_ID", "")
            if cat_id and cat_id not in existing.get("Catalog_ID", "").split(" | "):
                existing["Catalog_ID"] = f"{existing['Catalog_ID']} | {cat_id}"
            cat_txt = rec.get("Category", "")
            if cat_txt and cat_txt not in existing.get("Category", ""):
                existing["Category"] = f"{existing['Category']} | {cat_txt}"
            for fld in ("Doanh_Thu", "Loi_Nhuan", "Bien_Loi_Nhuan", "So_Nhan_Vien", "City", "Nam_Thanh_Lap"):
                if not existing.get(fld) and rec.get(fld):
                    existing[fld] = rec[fld]
    return new_cnt


def fetch_page_http(session, page_url: str, catalog_id: str, catalog_name: str) -> tuple[list[dict], int, bool, int]:
    backoff_delays = (8, 18, 35)
    for attempt in range(4):
        try:
            r = session.get(page_url, headers=HEADERS, timeout=25)
            status = r.status_code
            if status == 403:
                return [], 1, True, status
            if status == 429 or status in (500, 502, 503, 504):
                if attempt < len(backoff_delays):
                    retry_after = r.headers.get("retry-after", "")
                    wait_sec = int(retry_after) + 1 if retry_after.isdigit() else backoff_delays[attempt]
                    wait_sec = min(max(wait_sec, 5), 60)
                    print(f"  [HTTP {status}] Backing off {wait_sec}s (attempt {attempt + 1}/3)...", flush=True)
                    time.sleep(wait_sec)
                    continue
                return [], 1, False, status

            recs, max_p, gated = parse_litorg_html_page(r.text, catalog_id, catalog_name)
            return recs, max_p, gated, status
        except Exception as e:
            if attempt < len(backoff_delays):
                time.sleep(backoff_delays[attempt])
            else:
                print(f"  [HTTP Error] {page_url}: {e}", flush=True)
                return [], 1, False, 0
    return [], 1, False, 0


def build_coldmail_rows(raw_records: list[dict]) -> list[dict]:
    with_email = []
    without_email = []

    for rec in raw_records:
        comp_name = clean_text(rec.get("Cong ty", ""))
        if not comp_name or is_blacklisted_company(comp_name):
            continue

        emp_str = clean_text(rec.get("So_Nhan_Vien", ""))
        rev_str = clean_text(rec.get("Doanh_Thu", ""))
        cat_desc = clean_text(rec.get("Category", ""))
        cat_id = clean_text(rec.get("Catalog_ID", ""))
        cat_tag = f"[{cat_id}] {cat_desc}" if cat_id else cat_desc
        if emp_str and emp_str != "—":
            cat_tag = f"{cat_tag} | Empl: {emp_str}"

        city = clean_text(rec.get("City", ""))
        addr = clean_text(rec.get("Dia chi", "")) or (f"{city}, Lithuania" if city else "Lithuania")
        durl = clean_text(rec.get("Detail_URL", ""))
        email = clean_text(rec.get("Email", ""))

        row = {
            "No.": "",
            "Công ty": comp_name,
            "Chức danh": "Vadovas / Transport Manager",
            "Người liên hệ": "",
            "SĐT": clean_text(rec.get("SDT", "")),
            "Liên Hệ": clean_text(rec.get("Website", "")) or durl,
            "Email": email,
            "Liên Hệ mail": f"mailto:{email}" if email else "",
            "Địa chỉ": addr,
            "Lương": rev_str if rev_str and rev_str != "—" else "",
            "Ngày đăng": clean_text(rec.get("Nam_Thanh_Lap", "")),
            "Hạn tuyển": "",
            "Check gửi": "Chưa gửi" if email else "",
            "Last Subject": "",
            "Last Body HTML": "",
            "Trạng thái Reply": "",
            "Lần Follow-up": "0",
            "Ngày Follow-up gần nhất": "",
            "Mailbox đã dùng": "",
            "Category": cat_tag,
        }
        if email:
            with_email.append(row)
        else:
            without_email.append(row)

    combined = with_email + without_email
    for idx, r in enumerate(combined, start=1):
        r["No."] = idx
    return combined


def export_all_files(records_by_key: dict[str, dict], final: bool = False) -> tuple[int, int]:
    clean_records = [
        dict(r) for r in records_by_key.values()
        if not is_blacklisted_company(r.get("Cong ty", ""))
    ]
    raw_rows = []
    for idx, rec in enumerate(clean_records, start=1):
        row = {col: rec.get(col, "") for col in RAW_COLUMNS}
        row["No."] = idx
        raw_rows.append(row)

    df_raw = pd.DataFrame(raw_rows, columns=RAW_COLUMNS)
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    CSDL_DIR.mkdir(parents=True, exist_ok=True)

    df_raw.to_csv(ARCHIVE_DIR / RAW_FILENAME, index=False, encoding="utf-8-sig")
    df_raw.to_csv(CSDL_DIR / RAW_FILENAME, index=False, encoding="utf-8-sig")

    if final:
        cold_rows = build_coldmail_rows(clean_records)
        df_col = pd.DataFrame(cold_rows, columns=COLDMAIL_COLUMNS)
        df_col.to_csv(ROOT_DIR / COLDMAIL_FILENAME, index=False, encoding="utf-8-sig")
        df_col.to_csv(ARCHIVE_DIR / COLDMAIL_FILENAME, index=False, encoding="utf-8-sig")
        df_col.to_csv(CSDL_DIR / COLDMAIL_FILENAME, index=False, encoding="utf-8-sig")
        return len(df_col), sum(1 for r in cold_rows if r["Email"])

    return len(df_raw), 0


def run_with_cdp_fallback(state: dict) -> bool:
    """Fallback to Playwright visual Chrome (headless=False) if Cloudflare blocks HTTP."""
    from playwright.sync_api import sync_playwright

    completed = state["completed"]
    max_pages = state["max_pages"]
    records_by_key = state["records"]

    print("\n[*] Switching to Visual Chrome (headless=False) for Cloudflare bypass...", flush=True)
    USER_DATA_DIR.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(USER_DATA_DIR.resolve()),
            channel="chrome",
            headless=False,
            viewport={"width": 1280, "height": 800},
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        for cat_id, cat_name, base_url in CATALOGS:
            done_set = set(completed.get(cat_id, []))
            max_p = int(max_pages.get(cat_id) or 1)

            if max_p <= 1 and 1 not in done_set:
                page.goto(base_url, wait_until="load", timeout=35000)
                recs, p_max, gated = parse_litorg_html_page(page.content(), cat_id, cat_name, page.title())
                if gated:
                    print("\a", flush=True)
                    print("[CLOUDFLARE] Please click 'Verify you are human' in the Chrome window...", flush=True)
                    for _ in range(90):
                        time.sleep(2)
                        recs, p_max, gated = parse_litorg_html_page(page.content(), cat_id, cat_name, page.title())
                        if not gated and recs:
                            break
                max_p = max(max_p, p_max)
                max_pages[cat_id] = max_p
                if recs:
                    merge_records(records_by_key, recs)
                    done_set.add(1)
                    completed[cat_id] = sorted(done_set)
                    save_cache(state)

            p_num = 1
            while p_num <= max_p:
                if p_num in done_set:
                    p_num += 1
                    continue
                url = f"{base_url}?page={p_num}" if p_num > 1 else base_url
                page.goto(url, wait_until="load", timeout=35000)
                recs, p_max, gated = parse_litorg_html_page(page.content(), cat_id, cat_name, page.title())
                if gated:
                    print("\a", flush=True)
                    print(f"[CLOUDFLARE] Gate at {cat_id} page {p_num}. Please verify in Chrome...", flush=True)
                    for _ in range(90):
                        time.sleep(2)
                        recs, p_max, gated = parse_litorg_html_page(page.content(), cat_id, cat_name, page.title())
                        if not gated and recs:
                            break
                    if gated:
                        save_cache(state)
                        ctx.close()
                        return False

                max_p = max(max_p, p_max)
                max_pages[cat_id] = max_p
                if not recs:
                    break
                new_cnt = merge_records(records_by_key, recs)
                done_set.add(p_num)
                completed[cat_id] = sorted(done_set)
                save_cache(state)
                print(f"  [CDP {cat_id} p.{p_num}/{max_p}] +{len(recs)} (new: {new_cnt}) | Total unique: {len(records_by_key)}", flush=True)
                p_num += 1
                time.sleep(random.uniform(1.0, 1.8))

        ctx.close()
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape 4 NACE transport catalogs from litorg.cc")
    parser.add_argument("--reset-cache", action="store_true", help="Clear checkpoint before running")
    args = parser.parse_args()

    state = {"completed": {}, "max_pages": {}, "records": {}} if args.reset_cache else load_cache()
    completed = state["completed"]
    max_pages = state["max_pages"]
    records_by_key = state["records"]

    print("=" * 80, flush=True)
    print("  LITORG.CC TRANSPORT SCRAPER (NACE 49.4 + 49.31 + 49.32 + 49.39)", flush=True)
    print(f"  Loaded cache: {len(records_by_key):,} unique companies", flush=True)
    print("=" * 80, flush=True)

    session = requests.Session(impersonate="chrome124")
    need_cdp = False

    for cat_id, cat_name, base_url in CATALOGS:
        done_set = set(completed.get(cat_id, []))
        max_p = int(max_pages.get(cat_id) or 1)

        print(f"\n[*] Catalog {cat_id}: {cat_name} ({base_url})", flush=True)

        if max_p <= 1 and 1 not in done_set:
            recs1, p1_max, gated, st = fetch_page_http(session, base_url, cat_id, cat_name)
            if gated or st == 403:
                print(f"  [!] Cloudflare / HTTP {st} on {cat_id} page 1 -> switching to Chrome CDP.", flush=True)
                need_cdp = True
                break
            max_p = max(max_p, p1_max)
            max_pages[cat_id] = max_p
            if recs1:
                new_cnt = merge_records(records_by_key, recs1)
                done_set.add(1)
                completed[cat_id] = sorted(done_set)
                save_cache(state)
                print(f"  [Page 001/{max_p:03d}] +{len(recs1)} (new: {new_cnt}) | Total unique: {len(records_by_key):,}", flush=True)
                time.sleep(random.uniform(1.8, 2.5))

        for p_num in range(1, max_p + 1):
            if p_num in done_set:
                continue
            url = f"{base_url}?page={p_num}" if p_num > 1 else base_url
            recs, p_max, gated, st = fetch_page_http(session, url, cat_id, cat_name)
            if gated or st == 403:
                print(f"  [!] Cloudflare / HTTP {st} at {cat_id} page {p_num} -> switching to Chrome CDP.", flush=True)
                need_cdp = True
                break
            if p_max > max_p:
                max_p = p_max
                max_pages[cat_id] = max_p
            if not recs:
                print(f"  [Page {p_num:03d}/{max_p:03d}] 0 items (HTTP {st}) -> finished {cat_id}.", flush=True)
                break

            new_cnt = merge_records(records_by_key, recs)
            done_set.add(p_num)
            completed[cat_id] = sorted(done_set)
            save_cache(state)

            if p_num % 5 == 0 or p_num == max_p or cat_id != "49.4":
                print(f"  [Page {p_num:03d}/{max_p:03d}] +{len(recs)} (new: {new_cnt}) | Total unique: {len(records_by_key):,}", flush=True)
            if len(done_set) % 15 == 0:
                export_all_files(records_by_key, final=False)

            time.sleep(random.uniform(1.8, 2.5))

        if need_cdp:
            break

    if need_cdp:
        run_with_cdp_fallback(state)

    total_rows, with_email = export_all_files(records_by_key, final=True)
    print("\n" + "=" * 80, flush=True)
    print(f"  HOAN TAT CAO & HOP NHAT 4 DANH MUC LITORG.CC!", flush=True)
    print(f"  - Tong doanh nghiep duy nhat : {total_rows:,}", flush=True)
    print(f"  - File Cold Mail (root)      : {ROOT_DIR / COLDMAIL_FILENAME}", flush=True)
    print(f"  - File Raw (archive/csdl)    : {ARCHIVE_DIR / RAW_FILENAME}", flush=True)
    print("=" * 80, flush=True)


if __name__ == "__main__":
    main()

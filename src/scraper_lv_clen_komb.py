# -*- coding: utf-8 -*-
"""
KOMBO.LV SCRAPER - LATVIA SERVICES TO BUILDINGS & LANDSCAPE ACTIVITIES (NACE 81)
================================================================================
Target  : https://www.kombo.lv/en/companies/nace/81?page=1
Scope   : NACE Division 81 (81.10 Facilities support, 81.21/81.22/81.23 Cleaning, 81.30 Landscape)
Country : Latvia (LV) | Industry: Cleaning / Building Services (CLEN) | Source: Kombo (KOMB)

Compliance with Workspace Data Standards:
1. CSV ONLY (Rule 1): UTF-8 with BOM (utf-8-sig), NO Excel files.
2. Phone Normalization (Rule 2): Leading single quote (') for any phone field.
3. Text & Email Cleaning (Rule 3): Strip \\u00a0, \\xa0, &nbsp;, %20, zero-width spaces.
4. Visual Browser & Chrome CDP (Rule 4):
   - Connects to native Google Chrome on CDP port 9222 (or launches visual Chrome headless=False, 1280x800).
   - Detects Cloudflare gate, rings '\\a', and waits for human verification in Chrome.
5. Incremental Auto-Save & Atomic Checkpoint (Rule 5):
   - Appends new companies immediately after every page (mode='a' + flush()).
   - Atomic JSON checkpoint (crawlmail/cache_scraper_lv_clen_komb.json) for 100% resume.
6. 17-Character Fixed Filename (Rule 10):
   - LV_CLEN_KOMB_0RAW.csv (synced to root, csdl_mlt/, archive/lv_latvia/).
7. Permanent Company Blacklist (Rule 12):
   - Excludes Scandi Standard Baltics, Biliarta, Daigre / Daigre.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent
CSDL_DIR = ROOT_DIR / "csdl_mlt"
ARCHIVE_DIR = ROOT_DIR / "archive" / "lv_latvia"
CRAWLMAIL_DIR = ROOT_DIR / "crawlmail"

CACHE_FILE = CRAWLMAIL_DIR / "cache_scraper_lv_clen_komb.json"
USER_DATA_DIR = ROOT_DIR / "chrome_user_data" / "native_chrome"

BASE_URL = "https://www.kombo.lv/en/companies/nace/81"
RAW_FILENAME = "LV_CLEN_KOMB_0RAW.csv"
OUTPUT_0RAW_PATH = ROOT_DIR / RAW_FILENAME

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
    "Company_Name",
    "Reg_No",
    "Reg_Date",
    "NACE_Code",
    "Activity",
    "Address",
    "City",
    "Postal_Code",
    "Latitude",
    "Longitude",
    "Country",
    "Status",
    "Legal_Form",
    "Director",
    "Employees",
    "Net_Sales",
    "Net_Profit",
    "Taxpayer_Rating",
    "Detail_URL",
    "Extra_Info",
    "Page",
    "Source",
]


def clean_text(val) -> str:
    """Normalize text, strip non-breaking spaces and collapse whitespace."""
    if val is None:
        return ""
    text = str(val)
    for bad in ("\u00a0", "\xa0", "&nbsp;", "\u200b", "\ufeff", "\u202f"):
        text = text.replace(bad, " ")
    return re.sub(r"\s+", " ", text).strip()


def is_blacklisted_company(name: str) -> bool:
    """Rule 12: Exclude permanently blacklisted companies using NFKD folding."""
    if not name:
        return False
    norm = unicodedata.normalize("NFKD", str(name)).lower()
    clean = "".join(c for c in norm if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST_COMPANIES)


def parse_address_parts(address: str) -> tuple[str, str]:
    """Extract City/Municipality and Latvian Postal Code (LV-XXXX) from address."""
    if not address:
        return "", ""
    postal = ""
    m_post = re.search(r"\b(LV-\d{4})\b", address, re.IGNORECASE)
    if m_post:
        postal = m_post.group(1).upper()

    # Strip postal code and split comma-separated parts to find city/municipality
    addr_no_post = re.sub(r",?\s*\bLV-\d{4}\b", "", address, flags=re.IGNORECASE).strip(" ,")
    parts = [p.strip() for p in addr_no_post.split(",") if p.strip()]
    city = ""
    if len(parts) >= 2:
        # Usually street is parts[0]; city/municipality is the last or second-to-last part
        city = parts[-1]
    elif len(parts) == 1:
        city = parts[0]
    return city, postal


def is_cloudflare_gate(title: str, html_text: str) -> bool:
    """Detect Cloudflare verification or anti-bot gate."""
    t_low = (title or "").lower()
    h_low = (html_text or "").lower()
    if "#cat-companies-grid" in h_low and "cat-record" in h_low:
        return False
    return (
        "just a moment" in t_low
        or "attention required" in t_low
        or "chờ một chút" in t_low
        or "verify you are human" in h_low
        or "enable javascript and cookies to continue" in h_low
        or "cf-turnstile" in h_low
        or "challenges.cloudflare.com" in h_low
    )


def detect_max_page(soup: BeautifulSoup) -> int:
    """Detect maximum page number from Kombo.lv pagination bar."""
    max_p = 1
    for a in soup.select("ul.cat-pagination a.page-link, ul.pagination a.page-link, nav a"):
        href = a.get("href", "")
        txt = clean_text(a.get_text())
        m = re.search(r"[?&]page=(\d+)", href)
        if m:
            max_p = max(max_p, int(m.group(1)))
        elif txt.isdigit():
            max_p = max(max_p, int(txt))
    return max_p


def parse_kombo_html_page(html_text: str, page_title: str = "", page_num: int = 1) -> tuple[list[dict], int, bool]:
    """
    Parse all company records from a Kombo.lv NACE listing HTML page.
    Returns: (records, detected_max_page, is_gated)
    """
    soup = BeautifulSoup(html_text, "html.parser")
    grid = soup.select_one("#cat-companies-grid")
    cards = grid.select("div.cat-record") if grid else soup.select("div.cat-record")

    if not cards and is_cloudflare_gate(page_title, html_text):
        return [], 1, True

    max_p = detect_max_page(soup)
    records: list[dict] = []

    for rec in cards:
        name_el = rec.select_one("h6.font-weight-bolder") or rec.select_one("h6")
        name = clean_text(name_el.get_text() if name_el else "")
        if not name or is_blacklisted_company(name):
            continue

        act_el = rec.select_one(".cat-text-light")
        activity = clean_text(act_el.get_text() if act_el else "")

        addr_el = rec.select_one(".cat-main-address")
        map_span = rec.select_one("span.js-show-map")
        address = ""
        lat = ""
        lon = ""
        if map_span:
            address = clean_text(map_span.get("data-map-address", ""))
            lat = clean_text(map_span.get("data-map-lat", ""))
            lon = clean_text(map_span.get("data-map-lon", ""))
        if not address and addr_el:
            address = clean_text(addr_el.get_text())

        city, postal_code = parse_address_parts(address)

        reg_no = ""
        reg_date = ""
        nace_list: list[str] = []
        detail_url = ""
        extra_parts: list[str] = []

        collapse = rec.find_next_sibling("div", class_="collapse")
        if collapse:
            for tr in collapse.select("tr"):
                tds = tr.find_all("td")
                if len(tds) >= 2:
                    label = clean_text(tds[0].get_text()).rstrip(":").lower()
                    val = clean_text(tds[1].get_text(" ", strip=True))
                    if "reg. no" in label or "reģ. nr" in label:
                        reg_no = val
                    elif "date of registration" in label or "reģistrācijas datums" in label:
                        reg_date = val
                    elif "nace" in label:
                        lis = [clean_text(li.get_text()) for li in tds[1].select("li")]
                        nace_list = [x for x in lis if x] or ([val] if val else [])
                    elif val:
                        extra_parts.append(f"{clean_text(tds[0].get_text())} {val}")

            prof_a = collapse.select_one('a.cat-a[href*="/profile/"], a[href*="/profile/"]')
            if prof_a:
                href = (prof_a.get("href") or "").strip()
                detail_url = f"https://www.kombo.lv{href}" if href and not href.startswith("http") else href

            # Capture any populated data in col-lg-2 / col-lg-4 if present on older companies
            for extra_col in collapse.select("div.col-lg-2, div.col-lg-4"):
                txt = clean_text(extra_col.get_text(" | ", strip=True))
                if txt:
                    extra_parts.append(txt)

        if not reg_no and detail_url:
            m_reg = re.search(r"/profile/(\d+)/", detail_url)
            if m_reg:
                reg_no = m_reg.group(1)

        nace_str = "; ".join(nace_list) if nace_list else activity

        records.append(
            {
                "Company_Name": name,
                "Reg_No": reg_no,
                "Reg_Date": reg_date,
                "NACE_Code": nace_str,
                "Activity": activity,
                "Address": address,
                "City": city,
                "Postal_Code": postal_code,
                "Latitude": lat,
                "Longitude": lon,
                "Country": "Latvia",
                "Status": "",
                "Legal_Form": "",
                "Director": "",
                "Employees": "",
                "Net_Sales": "",
                "Net_Profit": "",
                "Taxpayer_Rating": "",
                "Detail_URL": detail_url,
                "Extra_Info": " | ".join(extra_parts),
                "Page": page_num,
                "Source": "kombo.lv",
            }
        )

    return records, max_p, False


def record_key(rec: dict) -> str:
    """Unique deduplication key by registration number or normalized name + address."""
    reg = clean_text(rec.get("Reg_No", ""))
    if reg:
        return reg
    return f"{clean_text(rec.get('Company_Name', '')).lower()}::{clean_text(rec.get('Address', '')).lower()}"


def load_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("completed_pages", [])
                data.setdefault("max_page", 1)
                data.setdefault("records", {})
                return data
        except Exception as e:
            print(f"[WARN] Could not load cache: {e}", flush=True)
    return {"completed_pages": [], "max_page": 1, "records": {}}


def save_cache(state: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = CACHE_FILE.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, CACHE_FILE)


def append_raw_incremental(rows: list[dict], start_no: int) -> None:
    """Incrementally append newly scraped records to LV_CLEN_KOMB_0RAW.csv and flush immediately."""
    if not rows:
        return
    file_exists = OUTPUT_0RAW_PATH.exists() and OUTPUT_0RAW_PATH.stat().st_size > 0
    mode = "a" if file_exists else "w"
    with open(OUTPUT_0RAW_PATH, mode, encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=RAW_COLUMNS)
        if not file_exists:
            writer.writeheader()
        for idx, rec in enumerate(rows, start=start_no):
            out = {col: rec.get(col, "") for col in RAW_COLUMNS}
            out["No."] = idx
            writer.writerow(out)
        f.flush()


def export_and_sync_all(records_by_key: dict[str, dict]) -> int:
    """Write clean deduplicated LV_CLEN_KOMB_0RAW.csv and sync to root, csdl_mlt/, archive/lv_latvia/."""
    clean_rows = []
    idx = 0
    for rec in records_by_key.values():
        name = clean_text(rec.get("Company_Name", ""))
        if not name or is_blacklisted_company(name):
            continue
        idx += 1
        row = {col: rec.get(col, "") for col in RAW_COLUMNS}
        row["No."] = idx
        clean_rows.append(row)

    for folder in (ROOT_DIR, CSDL_DIR, ARCHIVE_DIR):
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / RAW_FILENAME
        with open(target, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=RAW_COLUMNS)
            writer.writeheader()
            writer.writerows(clean_rows)
            f.flush()

    return len(clean_rows)


def ensure_chrome_running(cdp_port: int = 9222) -> None:
    """Check if Chrome is listening on CDP port; if not, launch genuine Chrome."""
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(1.0)
    is_open = sock.connect_ex(("127.0.0.1", cdp_port)) == 0
    sock.close()
    if is_open:
        return

    chrome_candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    chrome_exe = next((p for p in chrome_candidates if Path(p).exists()), None)
    if chrome_exe:
        print(f"[*] Starting visual Google Chrome on CDP port {cdp_port}...", flush=True)
        USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(
            [
                chrome_exe,
                f"--remote-debugging-port={cdp_port}",
                f"--user-data-dir={USER_DATA_DIR}",
                f"{BASE_URL}?page=1",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(3.0)


def find_or_open_kombo_page(browser):
    ctx = browser.contexts[0] if browser.contexts else browser.new_context(viewport={"width": 1280, "height": 800})
    for pg in ctx.pages:
        if "kombo.lv" in (pg.url or "").lower():
            return pg
    return ctx.new_page()


def fetch_page_with_cdp(page, page_url: str, page_num: int) -> tuple[list[dict], int, bool, int]:
    """Navigate to page_url and extract Kombo.lv companies with retry backoff."""
    backoff_delays = (8, 18, 30)
    for attempt in range(4):
        try:
            resp = page.goto(page_url, wait_until="domcontentloaded", timeout=35000)
            status = resp.status if resp else 200
            time.sleep(1.2)
            html = page.content()
            title = page.title()
            recs, max_p, gated = parse_kombo_html_page(html, title, page_num=page_num)

            if gated or status == 403:
                return [], max_p, True, status
            if recs:
                return recs, max_p, False, status

            if attempt < len(backoff_delays):
                if status in (429, 500, 502, 503, 504):
                    wait_sec = backoff_delays[attempt]
                    print(f"  [HTTP {status}] Waiting {wait_sec}s before retry {attempt + 1}/3...", flush=True)
                    time.sleep(wait_sec)
                    continue
            return [], max_p, False, status
        except Exception as e:
            if attempt == 3:
                print(f"  [Navigation Error] {e}", flush=True)
            time.sleep(2.0)
    return [], 1, False, 200


def fetch_detail_fields(page, detail_url: str) -> dict:
    """
    Fetch Status, Legal_Form, Taxpayer_Rating, Director (section=persons),
    and Employees / Net_Sales / Net_Profit (section=finances) from a Kombo.lv profile page.
    """
    out = {
        "Status": "",
        "Legal_Form": "",
        "Director": "",
        "Employees": "",
        "Net_Sales": "",
        "Net_Profit": "",
        "Taxpayer_Rating": "",
    }
    if not detail_url:
        return out

    resp = page.goto(detail_url, wait_until="domcontentloaded", timeout=30000)
    if resp and resp.status == 403:
        raise PermissionError("Cloudflare gate")
    time.sleep(0.8)
    html = page.content()
    if is_cloudflare_gate(page.title(), html) and "field-table" not in html:
        raise PermissionError("Cloudflare gate")

    soup = BeautifulSoup(html, "html.parser")
    for tr in soup.select("table.field-table tbody > tr"):
        th = tr.find("th")
        td = tr.find("td")
        if not th or not td:
            continue
        k = clean_text(th.get_text()).lower()
        v = clean_text(td.get_text(" ", strip=True))
        if k == "status":
            out["Status"] = v
        elif "legal form" in k:
            out["Legal_Form"] = v
        elif "taxpayer rating" in k:
            out["Taxpayer_Rating"] = v

    # Fetch lazy-loaded AJAX fragments inside same browser session
    base_durl = detail_url.split("?")[0]
    try:
        persons_html = page.evaluate(
            """async (u) => {
                const r = await fetch(u, {credentials: 'include'});
                return r.ok ? await r.text() : '';
            }""",
            f"{base_durl}?section=persons&showHistorical=0",
        )
        if persons_html:
            psoup = BeautifulSoup(persons_html, "html.parser")
            officers = []
            for tr in psoup.select("tbody#cat-show-all-officers tr"):
                name_a = tr.select_one("td a")
                name_val = clean_text(name_a.get_text() if name_a else "")
                if not name_val:
                    first_c = tr.select_one("td span.f-c")
                    name_val = clean_text(first_c.get_text() if first_c else "")
                if name_val:
                    officers.append(name_val)
            if officers:
                out["Director"] = "; ".join(dict.fromkeys(officers))
    except Exception:
        pass

    try:
        fin_html = page.evaluate(
            """async (u) => {
                const r = await fetch(u, {credentials: 'include'});
                return r.ok ? await r.text() : '';
            }""",
            f"{base_durl}?section=finances&showHistorical=0",
        )
        if fin_html:
            fsoup = BeautifulSoup(fin_html, "html.parser")
            for tbl in fsoup.select("table.field-table"):
                headers = [clean_text(th.get_text()).lower() for th in tbl.select("thead th")]
                first_row = tbl.select_one("tbody tr")
                if not first_row:
                    continue
                vals = [clean_text(td.get_text()) for td in first_row.select("td")]
                if not vals:
                    continue
                for idx, h in enumerate(headers):
                    if idx >= len(vals):
                        break
                    if "net sales" in h and not out["Net_Sales"]:
                        out["Net_Sales"] = vals[idx]
                    elif "net profit" in h and not out["Net_Profit"]:
                        out["Net_Profit"] = vals[idx]
                    elif "employees" in h and not out["Employees"]:
                        out["Employees"] = vals[idx]
    except Exception:
        pass

    return out


def run_scraper(
    cdp_port: int = 9222,
    start_page: int = 1,
    max_pages_arg: int | None = None,
    limit: int | None = None,
    reset_cache: bool = False,
    with_details: bool = False,
) -> None:
    print("=" * 80)
    print("  KOMBO.LV SCRAPER - LATVIA NACE 81 (SERVICES TO BUILDINGS & LANDSCAPE)")
    print(f"  Target URL       : {BASE_URL}?page=1")
    print(f"  Output CSV (0RAW): {OUTPUT_0RAW_PATH.name}")
    print(f"  Checkpoint Cache : {CACHE_FILE.name}")
    print(f"  Chrome CDP Port  : {cdp_port}")
    if limit:
        print(f"  Limit            : {limit} companies")
    print("=" * 80 + "\n")

    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    state = {"completed_pages": [], "max_page": 1, "records": {}} if reset_cache else load_cache()
    completed = set(state.get("completed_pages", []))
    records_by_key: dict[str, dict] = state.get("records", {})
    detected_max_page = int(state.get("max_page") or 1)

    if records_by_key:
        print(f"[*] Resuming from checkpoint: {len(records_by_key):,} companies ({len(completed)} pages done).")

    ensure_chrome_running(cdp_port)

    with sync_playwright() as p:
        browser = None
        pw_context = None
        try:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
            print(f"[+] Connected to Chrome CDP on port {cdp_port}!")
            page = find_or_open_kombo_page(browser)
        except Exception as e:
            print(f"[INFO] Chrome CDP not active on port {cdp_port} ({e}). Launching visual Playwright Chrome...")
            USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
            pw_context = p.chromium.launch_persistent_context(
                str(USER_DATA_DIR.resolve()),
                channel="chrome",
                headless=False,
                viewport={"width": 1280, "height": 800},
                args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
            )
            page = pw_context.pages[0] if pw_context.pages else pw_context.new_page()

        try:
            page.set_viewport_size({"width": 1280, "height": 800})
        except Exception:
            pass

        # Establish max page from page 1
        if detected_max_page <= 1 or (1 not in completed and start_page <= 1):
            p1_url = f"{BASE_URL}?page=1"
            curr_url = page.url or ""
            if "kombo.lv/en/companies/nace/81" in curr_url and ("page=1" in curr_url or "page=" not in curr_url):
                recs_p1, p1_max, gated = parse_kombo_html_page(page.content(), page.title(), page_num=1)
                st = 403 if gated else 200
                if not recs_p1 and not gated:
                    recs_p1, p1_max, gated, st = fetch_page_with_cdp(page, p1_url, page_num=1)
            else:
                recs_p1, p1_max, gated, st = fetch_page_with_cdp(page, p1_url, page_num=1)

            if gated:
                print("\a")
                print(f"[CLOUDFLARE] Verification gate detected on Page 1 (HTTP {st}).")
                print(">>> Please complete human verification directly in the open Chrome window! <<<")
                for _ in range(40):
                    time.sleep(3.0)
                    recs_retry, p1_max, gated_retry = parse_kombo_html_page(page.content(), page.title(), page_num=1)
                    if not gated_retry and recs_retry:
                        print("[+] Verification passed! Continuing...")
                        recs_p1 = recs_retry
                        gated = False
                        break
                if gated:
                    print("[!] Gate still active. Re-run script after passing verification in Chrome.")
                    return

            detected_max_page = max(detected_max_page, p1_max)
            state["max_page"] = detected_max_page

            if recs_p1 and 1 not in completed and start_page <= 1:
                new_rows = []
                for r in recs_p1:
                    k = record_key(r)
                    if k not in records_by_key:
                        records_by_key[k] = r
                        new_rows.append(r)
                completed.add(1)
                state["completed_pages"] = sorted(completed)
                state["records"] = records_by_key
                append_raw_incremental(new_rows, len(records_by_key) - len(new_rows) + 1)
                save_cache(state)
                print(f"[Page 001/{detected_max_page:03d}] +{len(new_rows)} new | Total: {len(records_by_key):,}")
            else:
                save_cache(state)
                print(f"[*] Detected total pages: {detected_max_page}")

        end_page = min(detected_max_page, max_pages_arg) if max_pages_arg else detected_max_page

        for page_num in range(max(1, start_page), end_page + 1):
            if page_num in completed:
                continue

            if limit and len(records_by_key) >= limit:
                print(f"\n[*] Reached limit ({limit} companies). Stopping.")
                break

            page_url = f"{BASE_URL}?page={page_num}"
            print(f"[Page {page_num:03d}/{end_page:03d}] Scraping {page_url} ... ", end="", flush=True)

            recs, page_max, gated, status = fetch_page_with_cdp(page, page_url, page_num=page_num)

            if gated:
                print("\a")
                print(f"\n[CLOUDFLARE] Verification required at page {page_num} (HTTP {status}).")
                print(">>> Please complete human verification in the Chrome window! <<<")
                unblocked = False
                for _ in range(40):
                    time.sleep(3.0)
                    recs_r, page_max_r, gated_r = parse_kombo_html_page(page.content(), page.title(), page_num=page_num)
                    if not gated_r and recs_r:
                        recs = recs_r
                        page_max = page_max_r
                        unblocked = True
                        print("[+] Verification cleared! Resuming...")
                        break
                if not unblocked:
                    print("[!] Gate timed out. Checkpoint saved. Re-run to resume.")
                    save_cache(state)
                    export_and_sync_all(records_by_key)
                    return

            if page_max > detected_max_page and not max_pages_arg:
                detected_max_page = page_max
                state["max_page"] = detected_max_page
                end_page = detected_max_page

            if not recs:
                print(f"0 items found (HTTP {status}). Stopping.")
                break

            new_rows = []
            for r in recs:
                k = record_key(r)
                if k not in records_by_key:
                    records_by_key[k] = r
                    new_rows.append(r)

            completed.add(page_num)
            state["completed_pages"] = sorted(completed)
            state["records"] = records_by_key

            append_raw_incremental(new_rows, len(records_by_key) - len(new_rows) + 1)
            save_cache(state)

            print(f"OK {len(recs):2d} items (+{len(new_rows):2d} new | Total: {len(records_by_key):,})")

            if page_num % 10 == 0:
                export_and_sync_all(records_by_key)

            time.sleep(random.uniform(1.0, 2.0))

        if with_details and records_by_key:
            pending_keys = [
                k for k, r in records_by_key.items()
                if r.get("Detail_URL") and not r.get("Status")
            ]
            if limit:
                pending_keys = pending_keys[:limit]
            print(f"\n[*] STAGE 2 (--details): Fetching profile/directors/finances for {len(pending_keys):,} companies...", flush=True)
            for idx_d, key_d in enumerate(pending_keys, start=1):
                rec_d = records_by_key[key_d]
                durl = rec_d["Detail_URL"]
                try:
                    det = fetch_detail_fields(page, durl)
                    rec_d.update(det)
                    print(
                        f"  [{idx_d:04d}/{len(pending_keys):04d}] {rec_d['Company_Name'][:30]:30} | {det['Status']} | Dir: {det['Director'][:22]:22} | Emp: {det['Employees']} | Sales: {det['Net_Sales']}",
                        flush=True,
                    )
                except PermissionError:
                    print("\a\n[CLOUDFLARE] Verification required during detail crawl! Complete verification in Chrome...")
                    for _ in range(40):
                        time.sleep(3.0)
                        if not is_cloudflare_gate(page.title(), page.content()):
                            break
                except Exception as e:
                    print(f"  [{idx_d:04d}/{len(pending_keys):04d}] [!] {rec_d['Company_Name'][:28]}: {e}", flush=True)

                if idx_d % 10 == 0 or idx_d == len(pending_keys):
                    save_cache(state)
                    export_and_sync_all(records_by_key)
                time.sleep(random.uniform(0.8, 1.5))

        save_cache(state)
        total_cnt = export_and_sync_all(records_by_key)

        print("\n" + "=" * 80)
        print("  SCRAPING KOMBO.LV NACE 81 COMPLETED!")
        print(f"  - Total unique companies : {total_cnt:,}")
        print(f"  - Pages completed        : {len(completed):,}/{detected_max_page}")
        print(f"  - Root CSV               : {OUTPUT_0RAW_PATH}")
        print(f"  - Synced folders         : csdl_mlt/ & archive/lv_latvia/")
        print("=" * 80 + "\n")

        if pw_context:
            try:
                pw_context.close()
            except Exception:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape Kombo.lv NACE 81 companies (Latvia)")
    parser.add_argument("--cdp-port", type=int, default=9222, help="Chrome CDP port (default: 9222)")
    parser.add_argument("--start-page", type=int, default=1, help="Start page number (default: 1)")
    parser.add_argument("--max-pages", type=int, default=None, help="Optional max pages override")
    parser.add_argument("--limit", type=int, default=None, help="Optional max companies limit")
    parser.add_argument("--details", action="store_true", help="Also fetch detail profile (Status, Director, Employees, Net Sales)")
    parser.add_argument("--reset-cache", action="store_true", help="Reset checkpoint cache")
    parser.add_argument("--export-only", action="store_true", help="Re-export CSVs from cache only")
    parser.add_argument("--import-html", type=str, default=None, help="Import/test parsing from a saved Kombo HTML file")
    args = parser.parse_args()

    if args.import_html:
        html_path = Path(args.import_html)
        if not html_path.is_absolute():
            html_path = ROOT_DIR / html_path
        html_text = html_path.read_text(encoding="utf-8", errors="ignore")
        recs, max_p, gated = parse_kombo_html_page(html_text, page_num=1)
        print(f"Parsed HTML '{html_path.name}': {len(recs)} companies | max_page={max_p} | gated={gated}")
        for r in recs[:5]:
            print(" ", r)
        return

    if args.export_only:
        state = load_cache()
        records = state.get("records", {})
        if records:
            tot = export_and_sync_all(records)
            print(f"[+] Re-exported {tot:,} companies from checkpoint cache.")
        else:
            print("[!] Cache is empty.")
        return

    run_scraper(
        cdp_port=args.cdp_port,
        start_page=args.start_page,
        max_pages_arg=args.max_pages,
        limit=args.limit,
        reset_cache=args.reset_cache,
        with_details=args.details,
    )


if __name__ == "__main__":
    main()

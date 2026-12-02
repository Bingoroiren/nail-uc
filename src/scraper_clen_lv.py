# -*- coding: utf-8 -*-
"""
ENGINE CÀO GOOGLE MAPS: DỊCH VỤ VỆ SINH LATVIA (LV_CLEN_GMAP)
==============================================================
Thị trường: Latvia (LV)
Từ khóa:
  - Mājokļa uzkopšanas uzņēmums
  - Uzkopšanas pakalpojumi
  - Mīksto mēbeļu tīrīšanas uzņēmums
  - Telpu uzkopšana
  - Paklāju tīrīšanas uzņēmums
  - Logu tīrīšana

Quy chuẩn:
  - Playwright Chromium trực quan (headless=False, 1280x800).
  - Kế thừa tọa độ toàn Latvia từ src/locations_lv.py kèm Geolocation theo điểm quét.
  - Lưu tăng dần từng dòng vào LV_CLEN_GMAP_0RAW.csv (utf-8-sig, flush ngay).
  - Checkpoint JSON tại progress/progress_clen_lv.json (Resume 100%).
  - Chuẩn hóa SĐT Latvia ('+371 ...) có dấu nháy đơn (') ở đầu.
  - Xác thực địa chỉ & bounding box Latvia, loại trừ Blacklist (Rule 12).
"""

import argparse
import asyncio
import csv
import json
import os
import random
import re
import sys
import unicodedata
import urllib.parse
from datetime import datetime
from playwright.async_api import async_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config_clen_lv
import locations_lv

if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    except Exception:
        pass

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROGRESS_FILE = os.path.join(ROOT_DIR, "progress", "progress_clen_lv.json")

PERMANENT_BLACKLIST_COMPANIES = (
    "scandi standard", "scandi-standard", "scandi standart",
    "biliarta", "daigre", "daigrė",
)

FIELDNAMES = [
    "Name", "Category", "Address", "Phone", "Website", "Rating",
    "Reviews_Count", "Place_ID", "URL", "Search_Query",
    "Location_Name", "State", "Scraped_At",
]

LV_CITIES = (
    "rīga", "riga", "liepāja", "liepaja", "daugavpils", "jelgava", "jūrmala", "jurmala",
    "ventspils", "rēzekne", "rezekne", "valmiera", "ogre", "jēkabpils", "jekabpils",
    "salaspils", "tukums", "cēsis", "cesis", "sigulda", "kuldīga", "kuldiga",
    "bauska", "saldus", "olaine", "talsi", "dobele", "ādaži", "adazi", "ludza",
    "krāslava", "kraslava", "līvāni", "livani", "baloži", "gulbene", "aizkraukle",
    "madona", "limbaži", "limbazi", "alūksne", "aluksne", "preiļi", "preili",
    "balvi", "iecava", "smiltene", "ķekava", "kekava", "valka", "mārupe", "marupe",
    "saulkrasti", "latvija", "latvia",
)

NON_LV_COUNTRIES = (
    "lithuania", "lietuva", "estonia", "eesti", "igaunija",
    "russia", "krievija", "belarus", "baltkrievija",
)


def is_blacklisted_company(name: str) -> bool:
    if not name:
        return False
    n = unicodedata.normalize("NFKD", str(name)).lower()
    n_clean = "".join(c for c in n if not unicodedata.combining(c))
    return any(b in n_clean for b in PERMANENT_BLACKLIST_COMPANIES)


def extract_place_id(url: str) -> str:
    if not url:
        return ""
    m = re.search(r"1s(0x[0-9a-fA-F]+:0x[0-9a-fA-F]+)", url)
    if m:
        return m.group(1).lower()
    return url.split("?")[0].lower()


def is_within_latvia_bbox(url: str) -> bool:
    m = re.search(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)", url or "")
    if not m:
        return True
    lat, lng = float(m.group(1)), float(m.group(2))
    return 55.60 <= lat <= 58.15 and 20.90 <= lng <= 28.30


def is_latvia_address(address: str) -> bool:
    if not address:
        return True
    low = address.lower()
    if any(nc in low for nc in NON_LV_COUNTRIES):
        return False
    if any(k in low for k in ("latvia", "latvija", "lv-", ", lv")):
        return True
    if any(c in low for c in LV_CITIES):
        return True
    return False


def clean_phone_lv(raw_phone: str) -> str:
    if not raw_phone:
        return ""
    p = str(raw_phone).strip().lstrip("'")
    p = re.sub(r"^tel:\s*", "", p, flags=re.I)
    digits = re.sub(r"[^\d]", "", p)
    if not digits:
        return ""
    if digits.startswith("00371"):
        digits = digits[2:]
    elif len(digits) == 8 and not digits.startswith("371"):
        digits = "371" + digits
    if digits.startswith("371") and len(digits) == 11:
        return f"'+371 {digits[3:]}"
    return f"'{p}" if p.startswith("+") else f"'+{p}"


def get_scraped_place_ids() -> set[str]:
    scraped: set[str] = set()
    for csv_file in (config_clen_lv.OUTPUT_CSV, config_clen_lv.ARCHIVE_RAW_CSV, config_clen_lv.ROOT_OUTPUT_CSV):
        if os.path.exists(csv_file):
            try:
                with open(csv_file, mode="r", encoding="utf-8-sig") as f:
                    for row in csv.DictReader(f):
                        pid = row.get("Place_ID") or extract_place_id(row.get("URL", ""))
                        if pid:
                            scraped.add(pid.lower())
            except Exception as e:
                print(f"[-] Lỗi đọc CSV ({csv_file}): {e}", flush=True)
    return scraped


def init_csv() -> None:
    for out_path in (config_clen_lv.OUTPUT_CSV, config_clen_lv.ARCHIVE_RAW_CSV, config_clen_lv.ROOT_OUTPUT_CSV):
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
            with open(out_path, mode="w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
                writer.writeheader()


def save_single_row(row_data: dict) -> None:
    for out_path in (config_clen_lv.OUTPUT_CSV, config_clen_lv.ARCHIVE_RAW_CSV, config_clen_lv.ROOT_OUTPUT_CSV):
        try:
            with open(out_path, mode="a", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
                writer.writerow(row_data)
                f.flush()
        except Exception as e:
            print(f"[-] Lỗi ghi CSV ({out_path}): {e}", flush=True)


def load_progress() -> dict:
    if os.path.exists(PROGRESS_FILE):
        try:
            with open(PROGRESS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"completed_queries": [], "total_scraped": 0}


def save_progress(progress_data: dict) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(PROGRESS_FILE)), exist_ok=True)
    tmp = PROGRESS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(progress_data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, PROGRESS_FILE)


async def handle_captcha(page) -> None:
    current_url = (page.url or "").lower()
    page_content = (await page.content() or "").lower()
    if "sorry" in current_url or "captcha" in current_url or "recaptcha" in page_content or "unusual traffic" in page_content:
        print("\a" * 3, flush=True)
        print("\n" + "=" * 70, flush=True)
        print("[!] PHAT HIEN CAPTCHA GOOGLE! Vui long giai Captcha tren trinh duyet Chrome...", flush=True)
        print("=" * 70 + "\n", flush=True)
        while True:
            await asyncio.sleep(3)
            c_url = (page.url or "").lower()
            c_content = (await page.content() or "").lower()
            if "sorry" not in c_url and "captcha" not in c_url and "unusual traffic" not in c_content:
                print("[+] Da giai Captcha! Tiep tuc cao...", flush=True)
                break


async def bypass_consent_screen(page) -> None:
    try:
        consent_buttons = page.locator(
            'button:has-text("Piekrist visam"), button:has-text("Piekrītu visam"), '
            'button:has-text("Accept all"), button:has-text("I agree"), '
            'form[action*="consent"] button'
        )
        if await consent_buttons.count() > 0:
            await consent_buttons.first.click()
            await page.wait_for_timeout(1000)
    except Exception:
        pass


def is_valid_cleaning_category(category: str) -> bool:
    if not category:
        return True
    low = category.lower()
    if any(ex in low for ex in config_clen_lv.EXCLUDED_CATEGORY_TERMS):
        return False
    return True


async def extract_details(page, url: str, search_query: str, loc_info: dict) -> dict | None:
    name = ""
    try:
        h1 = page.locator(config_clen_lv.SELECTORS["business_name"])
        if await h1.count() > 0:
            name = (await h1.first.inner_text()).strip()
    except Exception:
        pass

    if not name or is_blacklisted_company(name):
        return None

    try:
        body_low = (await page.locator("body").inner_text() or "").lower()
        if "permanently closed" in body_low or "slēgts uz visiem laikiem" in body_low:
            return None
    except Exception:
        pass

    category = ""
    try:
        cat_loc = page.locator(config_clen_lv.SELECTORS["category"])
        if await cat_loc.count() > 0:
            category = (await cat_loc.first.inner_text()).strip()
    except Exception:
        pass

    if not is_valid_cleaning_category(category):
        return None

    address = ""
    try:
        addr_loc = page.locator(config_clen_lv.SELECTORS["address"])
        if await addr_loc.count() > 0:
            address = (await addr_loc.first.inner_text()).strip()
    except Exception:
        pass

    if not is_within_latvia_bbox(url) or (address and not is_latvia_address(address)):
        return None

    phone = ""
    try:
        phone_loc = page.locator(config_clen_lv.SELECTORS["phone"])
        if await phone_loc.count() > 0:
            p_attr = await phone_loc.first.get_attribute("data-item-id") or ""
            if p_attr.startswith("phone:tel:"):
                phone = clean_phone_lv(p_attr.replace("phone:tel:", ""))
            else:
                phone = clean_phone_lv((await phone_loc.first.inner_text()).strip())
    except Exception:
        pass

    website = ""
    try:
        web_loc = page.locator(config_clen_lv.SELECTORS["website"])
        if await web_loc.count() > 0:
            website = (await web_loc.first.get_attribute("href") or "").strip()
    except Exception:
        pass

    rating = ""
    reviews_count = ""
    try:
        r_loc = page.locator(config_clen_lv.SELECTORS["rating"])
        if await r_loc.count() > 0:
            rating = (await r_loc.first.inner_text()).strip()
        rev_loc = page.locator(config_clen_lv.SELECTORS["reviews_count"])
        if await rev_loc.count() > 0:
            rev_txt = (await rev_loc.first.inner_text()).strip()
            m = re.search(r"\d[\d\s.,]*", rev_txt)
            if m:
                reviews_count = re.sub(r"\D", "", m.group(0))
    except Exception:
        pass

    return {
        "Name": name,
        "Category": category,
        "Address": address,
        "Phone": phone,
        "Website": website,
        "Rating": rating,
        "Reviews_Count": reviews_count,
        "Place_ID": extract_place_id(url),
        "URL": url,
        "Search_Query": search_query,
        "Location_Name": loc_info.get("name", ""),
        "State": loc_info.get("state", ""),
        "Scraped_At": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


async def scrape_location_keyword(context, page, keyword: str, loc: dict, scraped_pids: set[str], progress_data: dict) -> int:
    query_key = f"{keyword} | {loc['name']}"
    if query_key in progress_data["completed_queries"]:
        return 0

    print(f"\n[+] Quet: [{keyword}] tai {loc['name']} ({loc.get('state', 'Latvia')})", flush=True)

    lat, lng, zoom = loc["lat"], loc["lng"], loc.get("zoom", 11)
    try:
        await context.set_geolocation({"latitude": lat, "longitude": lng})
    except Exception:
        pass

    search_url = f"https://www.google.com/maps/search/{urllib.parse.quote_plus(keyword)}/@{lat},{lng},{zoom}z?hl=lv"

    try:
        await page.goto(search_url, wait_until="domcontentloaded", timeout=config_clen_lv.TIMEOUT)
        await page.wait_for_timeout(1400)
        await bypass_consent_screen(page)
        await handle_captcha(page)

        feed_selector = config_clen_lv.SELECTORS["results_container"]
        try:
            await page.wait_for_selector(feed_selector, timeout=10000)
        except Exception:
            detail_title = page.locator(config_clen_lv.SELECTORS["business_name"])
            if await detail_title.count() > 0:
                row = await extract_details(page, page.url, keyword, loc)
                if row and row["Place_ID"] not in scraped_pids:
                    save_single_row(row)
                    scraped_pids.add(row["Place_ID"])
                    progress_data["total_scraped"] += 1
                    print(f"  [+] 1 Direct: {row['Name']} | {row['Phone']} | {row['Website']}", flush=True)
            progress_data["completed_queries"].append(query_key)
            save_progress(progress_data)
            return 1

        feed = page.locator(feed_selector)
        count_found = 0
        no_new_count = 0

        for scroll_i in range(35):
            await feed.evaluate("el => el.scrollTop += 1200")
            await page.wait_for_timeout(random.uniform(700, 1100))

            items = page.locator(config_clen_lv.SELECTORS["listing_link"])
            item_count = await items.count()

            end_text = page.locator('text="Esat sasniedzis saraksta beigas", text="You\'ve reached the end of the list"')
            if await end_text.count() > 0:
                break

            if scroll_i > 5 and item_count == count_found:
                no_new_count += 1
                if no_new_count >= 3:
                    break
            else:
                no_new_count = 0
            count_found = item_count

        items = page.locator(config_clen_lv.SELECTORS["listing_link"])
        total_items = await items.count()
        print(f"  [*] Tim thay {total_items} dia diem. Dang trich xuat...", flush=True)

        new_scraped = 0
        for i in range(total_items):
            try:
                item = items.nth(i)
                item_url = await item.get_attribute("href") or ""
                place_id = extract_place_id(item_url)

                if place_id and place_id in scraped_pids:
                    continue

                await item.scroll_into_view_if_needed()
                await item.click()
                await page.wait_for_timeout(random.uniform(850, 1250))
                await handle_captcha(page)

                row = await extract_details(page, item_url or page.url, keyword, loc)
                if row and row["Place_ID"] not in scraped_pids:
                    save_single_row(row)
                    scraped_pids.add(row["Place_ID"])
                    new_scraped += 1
                    progress_data["total_scraped"] += 1
                    web_str = row["Website"][:24] + ".." if len(row["Website"]) > 26 else (row["Website"] or "No web")
                    print(
                        f"  [{progress_data['total_scraped']:04d}] {row['Name'][:28]:<28} | {row['Phone']:<16} | {web_str:<26} | {row['Category'][:18]}",
                        flush=True,
                    )
            except Exception:
                continue

        progress_data["completed_queries"].append(query_key)
        save_progress(progress_data)
        return new_scraped

    except Exception as e:
        print(f"[-] Loi khi quet '{query_key}': {e}", flush=True)
        return 0


async def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape Latvian Cleaning Services on Google Maps")
    parser.add_argument("--limit-queries", type=int, default=0, help="Limit number of keyword x location queries (0 = all)")
    parser.add_argument("--limit-locations", type=int, default=0, help="Limit to top N locations in locations_lv.py (0 = all)")
    parser.add_argument("--reset-progress", action="store_true", help="Reset progress checkpoint before scraping")
    args = parser.parse_args()

    if args.reset_progress and os.path.exists(PROGRESS_FILE):
        os.remove(PROGRESS_FILE)

    locs = locations_lv.LOCATIONS[:args.limit_locations] if args.limit_locations > 0 else locations_lv.LOCATIONS

    print("=" * 80, flush=True)
    print("  GOOGLE MAPS SCRAPER - LATVIA CLEANING SERVICES (LV_CLEN_GMAP)", flush=True)
    print(f"  Keywords  : {len(config_clen_lv.KEYWORDS)} ({', '.join(config_clen_lv.KEYWORDS)})", flush=True)
    print(f"  Locations : {len(locs)} cum do thi tai Latvia (locations_lv.py)", flush=True)
    print(f"  Output Raw: {config_clen_lv.ROOT_OUTPUT_CSV}", flush=True)
    print(f"  Browser   : Visual Chrome (headless={config_clen_lv.HEADLESS}, 1280x800)", flush=True)
    print("=" * 80 + "\n", flush=True)

    init_csv()
    progress_data = load_progress()
    scraped_pids = get_scraped_place_ids()
    print(f"[*] Da thu thap truoc do: {len(scraped_pids):,} dia diem duy nhat.", flush=True)

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=config_clen_lv.HEADLESS,
            slow_mo=config_clen_lv.SLOW_MO,
            args=["--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage", "--no-sandbox"],
        )
        context = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            locale="lv-LV",
            timezone_id="Europe/Riga",
            permissions=["geolocation"],
            geolocation={"latitude": 56.9475, "longitude": 24.1069},
        )
        await context.add_cookies([
            {"name": "SOCS", "value": "CAESEwgDEgk2OTQ0NTgyODQaAmVuIAEaBgiA_LyaBg", "domain": ".google.com", "path": "/"},
            {"name": "SOCS", "value": "CAESEwgDEgk2OTQ0NTgyODQaAmVuIAEaBgiA_LyaBg", "domain": ".google.lv", "path": "/"},
        ])
        page = await context.new_page()

        total_new = 0
        q_done = 0
        for kw in config_clen_lv.KEYWORDS:
            for loc in locs:
                if args.limit_queries > 0 and q_done >= args.limit_queries:
                    break
                new_cnt = await scrape_location_keyword(context, page, kw, loc, scraped_pids, progress_data)
                total_new += new_cnt
                q_done += 1
            if args.limit_queries > 0 and q_done >= args.limit_queries:
                break

        await browser.close()

    print("\n" + "=" * 80, flush=True)
    print("  HOAN TAT CAO GOOGLE MAPS DICH VU VE SINH LATVIA!", flush=True)
    print(f"  - Dia diem moi thu thap : {total_new:,}", flush=True)
    print(f"  - Tong dia diem duy nhat: {len(scraped_pids):,}", flush=True)
    print(f"  - File Raw              : {config_clen_lv.ROOT_OUTPUT_CSV}", flush=True)
    print("=" * 80 + "\n", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

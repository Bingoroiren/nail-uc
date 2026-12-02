# -*- coding: utf-8 -*-
"""
GOOGLE MAPS & B2B EMAIL ENRICHMENT - LATVIA NACE 81 CLEANING SERVICES (LV_CLEN_KOMB)
====================================================================================
Input   : LV_CLEN_KOMB_1ENR.csv (3,136 companies, pre-enriched with zl.lv + viss.lv)
Outputs :
  - LV_CLEN_KOMB_1ENR.csv               (Full enriched master)
  - LV_CLEN_KOMB_2COL.csv               (Standard 20-col Cold Mail, 100% emails on top)
  - LV_CLEN_KOMB_ONLY_EMAILS_READY.csv  (Ready cold-mail subset with verified emails)
  Synced to root, csdl_mlt/, and archive/lv_latvia/.

Compliance:
- Skill enrich-maps: Smart & Strict Name Matching (Latvian legal forms SIA/IK/AS, NFKD accents,
  bracket/delimiter handling), Playwright visual Chrome (headless=False, 1280x800), Riga geolocation.
- Skill crawl-mail: Priority 10 Latvian/English contact links + Cloudflare XOR + Facebook fallback.
- Skill data-standards: CSV UTF-8 with BOM, leading apostrophe (') on phones, single best B2B email,
  Mail Tracker safety filter, Permanent Blacklist (Rule 12), incremental save & atomic checkpoint JSON.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import random
import re
import sys
import urllib.parse
from pathlib import Path

from playwright.async_api import async_playwright

CURRENT_DIR = Path(__file__).resolve().parent
ROOT_DIR = CURRENT_DIR.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from crawlmail.crawl_lv_clen_viss import (
    COLUMNS_20,
    HEADERS,
    clean_email,
    crawl_website_for_email,
    is_blacklisted_company,
    load_tracker_blocks,
    normalize_website_url,
    score_email_b2b,
)
from crawlmail.enrich_zl_lv_clen_komb import (
    clean_query_name,
    clean_text,
    fold_name,
    normalize_phone_lv,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ARCHIVE_DIR = ROOT_DIR / "archive" / "lv_latvia"
CSDL_DIR = ROOT_DIR / "csdl_mlt"

INPUT_1ENR_PATH = ROOT_DIR / "LV_CLEN_KOMB_1ENR.csv"
INPUT_0RAW_PATH = ROOT_DIR / "LV_CLEN_KOMB_0RAW.csv"
CACHE_PATH = CURRENT_DIR / "cache_enrich_maps_lv_clen_komb.json"

FILENAME_1ENR = "LV_CLEN_KOMB_1ENR.csv"
FILENAME_2COL = "LV_CLEN_KOMB_2COL.csv"
FILENAME_READY = "LV_CLEN_KOMB_ONLY_EMAILS_READY.csv"

CLOSED_MARKERS = (
    "permanently closed",
    "slēgts uz visiem laikiem",
    "neatgriezeniski slēgts",
    "закрыто навсегда",
)


def is_valid_maps_match(query_name: str, candidate_name: str) -> tuple[bool, str]:
    """
    Smart & Strict Name Matching (Skill enrich-maps Section 2.A):
    - NFKD accent folding & Latvian legal forms stripping.
    - Bracket stripping (...) / [...].
    - Delimiter variant splitting (-, –, —, |, /, :, ,).
    """
    if not query_name or not candidate_name:
        return False, "EMPTY"

    q_norm = fold_name(query_name)
    c_norm = fold_name(candidate_name)
    if not q_norm or not c_norm:
        return False, "EMPTY"

    q_compact = re.sub(r"[^a-z0-9]", "", q_norm)
    c_compact = re.sub(r"[^a-z0-9]", "", c_norm)
    if q_norm == c_norm or (q_compact and q_compact == c_compact):
        return True, "EXACT"

    c_nobrackets = re.sub(r"\(.*?\)|\[.*?\]", "", candidate_name).strip()
    c_nb_norm = fold_name(c_nobrackets)
    c_nb_compact = re.sub(r"[^a-z0-9]", "", c_nb_norm)
    if q_norm == c_nb_norm or (q_compact and q_compact == c_nb_compact):
        return True, "BRACKET_MATCH"

    parts = [p.strip() for p in re.split(r"[-–—|/:,]", candidate_name) if p.strip()]
    for part in parts:
        p_norm = fold_name(part)
        p_compact = re.sub(r"[^a-z0-9]", "", p_norm)
        if p_norm == q_norm or (q_compact and p_compact == q_compact):
            return True, "DELIMITER_MATCH"

    t1 = set(re.findall(r"[a-z0-9]{3,}", q_norm))
    t2 = set(re.findall(r"[a-z0-9]{3,}", c_norm))
    if t1 and t2 and len(t1) >= 2:
        overlap = len(t1 & t2)
        if overlap == len(t1) or overlap / len(t1) >= 0.75:
            return True, "TOKEN_MATCH"

    return False, "NO_MATCH"


def load_cache() -> dict:
    if CACHE_PATH.exists():
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception as e:
            print(f"[WARN] Could not read cache: {e}", flush=True)
    return {}


def save_cache(cache: dict) -> None:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_PATH.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CACHE_PATH)


def clean_maps_redirect_url(raw_href: str) -> str:
    if not raw_href:
        return ""
    m = re.search(r"[?&]q=([^&]+)", raw_href)
    url = urllib.parse.unquote(m.group(1)) if m else raw_href.split("?")[0]
    return normalize_website_url(url)


def save_all_outputs(rows: list[dict], fields: list[str], cache: dict) -> tuple[int, int, int, int]:
    """Merge original/pre-enriched rows with Maps cache and export 1ENR, 2COL, and ONLY_EMAILS_READY."""
    blocked_emails, blocked_domains = load_tracker_blocks()

    for extra_col in (
        "Phone", "Website", "Email", "Email_Source", "Facebook_URL",
        "Maps_Name", "Maps_Address", "Maps_Category", "Permanently_Closed",
    ):
        if extra_col not in fields:
            fields.append(extra_col)

    enr_rows: list[dict] = []
    with_email_2col: list[dict] = []
    without_email_2col: list[dict] = []
    phone_cnt = 0
    web_cnt = 0

    for idx, r in enumerate(rows, start=1):
        comp_name = clean_text(r.get("Company_Name", ""))
        if not comp_name or is_blacklisted_company(comp_name):
            continue

        reg_no = clean_text(r.get("Reg_No", ""))
        city = clean_text(r.get("City", ""))
        key = reg_no or f"{comp_name}::{city}"
        m_item = cache.get(key, {})

        is_closed = m_item.get("Permanently_Closed", "No") == "Yes"

        phone = normalize_phone_lv(r.get("Phone", "")) or normalize_phone_lv(m_item.get("Phone", ""))
        website = normalize_website_url(r.get("Website", "")) or normalize_website_url(m_item.get("Website", ""))
        fb_url = clean_text(r.get("Facebook_URL", "")) or clean_text(m_item.get("Facebook_URL", ""))

        r_email = clean_email(r.get("Email", ""))
        m_email = clean_email(m_item.get("Email", ""))
        wdom = urllib.parse.urlparse(website).netloc.lower().replace("www.", "") if website else ""

        email = r_email
        email_src = clean_text(r.get("Email_Source", "")) if r_email else ""
        if m_email and (not email or score_email_b2b(m_email, wdom) > score_email_b2b(email, wdom)):
            email = m_email
            email_src = clean_text(m_item.get("Email_Source", "")) or website

        if email and "@" in email:
            dom = email.split("@", 1)[1]
            if email in blocked_emails or dom in blocked_domains:
                email = ""
                email_src = ""

        if phone:
            phone_cnt += 1
        if website:
            web_cnt += 1

        enr_r = dict(r)
        enr_r["No."] = idx
        enr_r["Phone"] = phone
        enr_r["Website"] = website
        enr_r["Email"] = email
        enr_r["Email_Source"] = email_src
        enr_r["Facebook_URL"] = fb_url
        enr_r["Maps_Name"] = m_item.get("Maps_Name", "")
        enr_r["Maps_Address"] = m_item.get("Maps_Address", "")
        enr_r["Maps_Category"] = m_item.get("Maps_Category", "")
        enr_r["Permanently_Closed"] = "Yes" if is_closed else "No"
        enr_rows.append(enr_r)

        if is_closed:
            continue

        addr = clean_text(m_item.get("Maps_Address", "")) or clean_text(r.get("Address", "")) or (f"{city}, Latvia" if city else "Latvia")
        nace = clean_text(m_item.get("Maps_Category", "")) or clean_text(r.get("NACE_Code", "")) or clean_text(r.get("Activity", ""))
        director = clean_text(r.get("Director", ""))
        sales = clean_text(r.get("Net_Sales", ""))
        emp = clean_text(r.get("Employees", ""))
        cat_str = f"{nace} | Empl: {emp}" if emp else nace

        row_2col = {
            "No.": "",
            "Công ty": comp_name,
            "Chức danh": "Valdes loceklis / Vadītājs",
            "Người liên hệ": director,
            "SĐT": phone,
            "Liên Hệ": website if website else (clean_text(r.get("ZL_URL", "")) or clean_text(r.get("Detail_URL", ""))),
            "Email": email,
            "Liên Hệ mail": email_src if email_src else (f"mailto:{email}" if email else ""),
            "Địa chỉ": addr,
            "Lương": sales,
            "Ngày đăng": clean_text(r.get("Reg_Date", "")),
            "Hạn tuyển": f"Reg: {reg_no}" if reg_no else "",
            "Check gửi": "Chưa gửi" if email else "",
            "Last Subject": "",
            "Last Body HTML": "",
            "Trạng thái Reply": "",
            "Lần Follow-up": "",
            "Ngày Follow-up gần nhất": "",
            "Mailbox đã dùng": "",
            "Category": cat_str,
        }

        if email:
            with_email_2col.append(row_2col)
        else:
            without_email_2col.append(row_2col)

    sorted_2col = with_email_2col + without_email_2col
    for i, item in enumerate(sorted_2col, start=1):
        item["No."] = i

    ready_rows = [dict(x) for x in with_email_2col]
    for i, item in enumerate(ready_rows, start=1):
        item["No."] = i

    for folder in (ROOT_DIR, CSDL_DIR, ARCHIVE_DIR):
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / FILENAME_1ENR, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(enr_rows)
        with open(folder / FILENAME_2COL, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS_20)
            w.writeheader()
            w.writerows(sorted_2col)
        with open(folder / FILENAME_READY, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS_20)
            w.writeheader()
            w.writerows(ready_rows)

    return len(enr_rows), len(with_email_2col), phone_cnt, web_cnt


async def extract_place_panel(page) -> tuple[str, str, str, str, str, bool]:
    """Extract Business Name, Phone, Website, Address, Category, Closed flag from active Maps panel."""
    title_el = await page.query_selector("h1.DUwDvf")
    cand_name = clean_text(await title_el.inner_text()) if title_el else ""
    if not cand_name:
        return "", "", "", "", "", False

    phone = ""
    phone_el = await page.query_selector('button[data-item-id^="phone:tel:"], button[data-item-id^="phone:"]')
    if phone_el:
        p_attr = await phone_el.get_attribute("data-item-id") or ""
        if p_attr.startswith("phone:tel:"):
            phone = p_attr.replace("phone:tel:", "").strip()
        else:
            phone = clean_text(await phone_el.inner_text())

    website = ""
    web_el = await page.query_selector('a[data-item-id="authority"]')
    if web_el:
        website = clean_maps_redirect_url(await web_el.get_attribute("href") or "")

    address = ""
    addr_el = await page.query_selector('button[data-item-id^="address"]')
    if addr_el:
        address = clean_text(await addr_el.inner_text())

    category = ""
    cat_el = await page.query_selector("button.DkEaL")
    if cat_el:
        category = clean_text(await cat_el.inner_text())

    body_txt = (await page.inner_text("body")).lower()
    is_closed = any(m in body_txt for m in CLOSED_MARKERS)

    return cand_name, phone, website, address, category, is_closed


async def enrich_maps(limit: int | None = None, headless: bool = False) -> None:
    input_path = INPUT_1ENR_PATH if INPUT_1ENR_PATH.exists() else INPUT_0RAW_PATH
    if not input_path.exists():
        print(f"[ERROR] Input CSV not found: {input_path}")
        return

    with open(input_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
        rows = [
            r for r in reader
            if r.get("Company_Name") and not is_blacklisted_company(r["Company_Name"])
        ]

    cache = load_cache()

    pending = []
    for r in rows:
        reg_no = clean_text(r.get("Reg_No", ""))
        comp = clean_text(r.get("Company_Name", ""))
        city = clean_text(r.get("City", ""))
        key = reg_no or f"{comp}::{city}"
        if r.get("Email", "").strip():
            continue
        if key in cache:
            continue
        pending.append((key, r))

    if limit:
        pending = pending[:limit]

    print("=" * 80)
    print("  GOOGLE MAPS & B2B EMAIL ENRICHMENT - LATVIA NACE 81 (LV_CLEN_KOMB)")
    print(f"  Input File  : {input_path.name} ({len(rows):,} total companies)")
    print(f"  Already Done: {len(rows) - len(pending):,} (Email exists or Maps cached)")
    print(f"  Pending Maps: {len(pending):,} companies")
    print(f"  Browser     : {'HEADLESS' if headless else 'VISUAL Chrome (headless=False, 1280x800)'}")
    print(f"  Cache File  : {CACHE_PATH.name}")
    print("=" * 80 + "\n", flush=True)

    if not pending:
        tot, em_c, ph_c, wb_c = save_all_outputs(rows, fields, cache)
        print(f"[+] Nothing pending! Exported {tot:,} rows | Emails: {em_c:,} | Phones: {ph_c:,} | Webs: {wb_c:,}")
        return

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=headless,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--start-maximized",
                "--no-sandbox",
            ],
        )
        ctx_kwargs = {
            "locale": "lv-LV",
            "geolocation": {"latitude": 56.9496, "longitude": 24.1052},
            "permissions": ["geolocation"],
            "user_agent": HEADERS["User-Agent"],
        }
        if not headless:
            ctx_kwargs["no_viewport"] = True
        else:
            ctx_kwargs["viewport"] = {"width": 1280, "height": 800}

        context = await browser.new_context(**ctx_kwargs)
        await context.add_cookies([
            {"name": "SOCS", "value": "CAESEwgDEgk2OTQ0NTgyODQaAmVuIAEaBgiA_LyaBg", "domain": ".google.com", "path": "/"}
        ])
        page = await context.new_page()

        processed = 0
        newly_emails = 0

        for key, item in pending:
            processed += 1
            comp = clean_text(item.get("Company_Name", ""))
            city = clean_text(item.get("City", ""))
            addr = clean_text(item.get("Address", ""))
            q_comp = clean_query_name(comp)
            loc_str = city if city else addr
            query = f"{q_comp} {loc_str} Latvia".strip()
            search_url = f"https://www.google.com/maps/search/{urllib.parse.quote_plus(query)}"

            maps_name = ""
            maps_phone = ""
            maps_web = ""
            maps_addr = ""
            maps_cat = ""
            is_closed = False

            try:
                await page.goto(search_url, wait_until="domcontentloaded", timeout=16000)
                await asyncio.sleep(1.2)

                # Handle Google consent or Captcha if triggered
                if "consent.google.com" in page.url:
                    btn = await page.query_selector('button[aria-label*="Accept"], button[aria-label*="Piekrītu"], form[action*="consent"] button')
                    if btn:
                        await btn.click()
                        await asyncio.sleep(1.0)

                if await page.query_selector("iframe[src*='recaptcha']") or "sorry/index" in page.url:
                    print("\a\n[CAPTCHA] Google Captcha detected! Please solve it in the Chrome window...", flush=True)
                    for _ in range(45):
                        await asyncio.sleep(2.0)
                        if "sorry/index" not in page.url and not await page.query_selector("iframe[src*='recaptcha']"):
                            break

                c_name, c_phone, c_web, c_addr, c_cat, c_closed = await extract_place_panel(page)
                if c_name:
                    ok, _ = is_valid_maps_match(comp, c_name)
                    if ok:
                        maps_name, maps_phone, maps_web, maps_addr, maps_cat, is_closed = (
                            c_name, c_phone, c_web, c_addr, c_cat, c_closed
                        )

                if not maps_name:
                    listings = await page.query_selector_all("a.hfpxzc")
                    for l_el in listings[:4]:
                        aria = clean_text(await l_el.get_attribute("aria-label") or "")
                        ok, _ = is_valid_maps_match(comp, aria)
                        if ok:
                            await l_el.click()
                            await asyncio.sleep(1.4)
                            c_name, c_phone, c_web, c_addr, c_cat, c_closed = await extract_place_panel(page)
                            if c_name:
                                maps_name, maps_phone, maps_web, maps_addr, maps_cat, is_closed = (
                                    c_name, c_phone, c_web, c_addr, c_cat, c_closed
                                )
                            break

            except Exception:
                pass

            # Combine with existing website from zl.lv / viss.lv if Maps didn't return one
            existing_web = normalize_website_url(item.get("Website", ""))
            final_web = maps_web or existing_web
            final_phone = normalize_phone_lv(maps_phone) or normalize_phone_lv(item.get("Phone", ""))

            best_email = ""
            email_src = ""
            fb_url = clean_text(item.get("Facebook_URL", ""))

            if final_web and not is_closed:
                crawled_em, crawled_src, crawled_fb = await asyncio.to_thread(crawl_website_for_email, final_web)
                if crawled_fb and not fb_url:
                    fb_url = crawled_fb
                if crawled_em:
                    best_email = crawled_em
                    email_src = crawled_src
                    newly_emails += 1

            cache[key] = {
                "Company_Name": comp,
                "Maps_Name": maps_name,
                "Maps_Address": maps_addr,
                "Maps_Category": maps_cat,
                "Permanently_Closed": "Yes" if is_closed else "No",
                "Phone": final_phone,
                "Website": final_web,
                "Email": best_email,
                "Email_Source": email_src,
                "Facebook_URL": fb_url,
            }

            if best_email or final_phone or final_web:
                print(
                    f"  [{processed:04d}/{len(pending):04d}] {comp[:28]:28} | Tel: {final_phone:<14} | Web: {final_web[:24]:<24} | Mail: {best_email}",
                    flush=True,
                )
            elif processed % 10 == 0:
                print(
                    f"  -> Progress: {processed:,}/{len(pending):,} ({processed * 100 / len(pending):.1f}%) | New Maps Emails: +{newly_emails}",
                    flush=True,
                )

            if processed % 5 == 0 or processed == len(pending):
                save_cache(cache)
                save_all_outputs(rows, fields, cache)

            await asyncio.sleep(random.uniform(0.4, 0.9))

        await browser.close()

    save_cache(cache)
    tot, em_c, ph_c, wb_c = save_all_outputs(rows, fields, cache)

    print("\n" + "=" * 80)
    print("  HOAN TAT LAM GIAU GOOGLE MAPS - LATVIA NACE 81 (LV_CLEN_KOMB)!")
    print(f"  - Tong doanh nghiep        : {tot:,}")
    print(f"  - Co Email (day len dau)   : {em_c:,} ({em_c * 100 / max(1, tot):.1f}%)")
    print(f"  - Co SDT ('+371...)        : {ph_c:,} ({ph_c * 100 / max(1, tot):.1f}%)")
    print(f"  - Co Website chinh thuc    : {wb_c:,}")
    print(f"  - File 1ENR                : {FILENAME_1ENR}")
    print(f"  - File 2COL (Cold Mail)    : {FILENAME_2COL}")
    print(f"  - File ONLY EMAILS         : {FILENAME_READY}")
    print("  - Dong bo tu dong vao      : root, csdl_mlt/ & archive/lv_latvia/")
    print("=" * 80 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Enrich LV_CLEN_KOMB_1ENR.csv via Google Maps & B2B Website Crawl")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of pending companies")
    parser.add_argument("--headless", action="store_true", help="Run headless (default: False visual Chrome)")
    args = parser.parse_args()

    asyncio.run(enrich_maps(limit=args.limit, headless=args.headless))


if __name__ == "__main__":
    main()

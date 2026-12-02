# -*- coding: utf-8 -*-
"""
ZL.LV ENRICHMENT PIPELINE - LATVIA NACE 81 CLEANING & BUILDING SERVICES (LV_CLEN_KOMB)
=======================================================================================
Enriches LV_CLEN_KOMB_0RAW.csv (3,136 companies from kombo.lv) via https://www.zl.lv/
using exact 11-digit registration number (Reg_No) search + strict name fallback.

Reuses tested Latvia phone, email cleaning, B2B scoring, and deep website crawl logic
from crawlmail/crawl_lv_clen_viss.py.

Outputs (Rule 10: 17-char convention, UTF-8 with BOM):
  - LV_CLEN_KOMB_1ENR.csv               (Full enriched dataset)
  - LV_CLEN_KOMB_2COL.csv               (Standard 20-col Cold Mail, 100% emails on top)
  - LV_CLEN_KOMB_ONLY_EMAILS_READY.csv  (Ready cold-mail subset with verified emails)
  Synced to root, csdl_mlt/, and archive/lv_latvia/.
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
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from bs4 import BeautifulSoup
from curl_cffi import requests

# Ensure crawlmail package/module import works whether run as script or module
CURRENT_DIR = Path(__file__).resolve().parent
ROOT_DIR = CURRENT_DIR.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from crawlmail.crawl_lv_clen_viss import (
    COLUMNS_20,
    HEADERS,
    clean_email,
    clean_phone,
    crawl_website_for_email,
    extract_emails_from_html,
    is_blacklisted_company,
    load_tracker_blocks,
    normalize_website_url,
    score_email_b2b,
    select_best_email,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ARCHIVE_DIR = ROOT_DIR / "archive" / "lv_latvia"
CSDL_DIR = ROOT_DIR / "csdl_mlt"

INPUT_0RAW_PATH = ROOT_DIR / "LV_CLEN_KOMB_0RAW.csv"
VISS_REF_PATH = ARCHIVE_DIR / "LV_CLEN_VISS_1ENR.csv"
CACHE_PATH = CURRENT_DIR / "cache_enrich_zl_lv_clen_komb.json"

FILENAME_1ENR = "LV_CLEN_KOMB_1ENR.csv"
FILENAME_2COL = "LV_CLEN_KOMB_2COL.csv"
FILENAME_READY = "LV_CLEN_KOMB_ONLY_EMAILS_READY.csv"

ZL_SEARCH_URL = "https://www.zl.lv/en/category/"

LEGAL_PREFIXES_RE = re.compile(
    r'\b(sabiedriba ar ierobezotu atbildibu|sia|as|ik|z/s|zs|biedriba|nodibinajums|pasvaldibas)\b',
    re.IGNORECASE,
)


def clean_text(val: str) -> str:
    if not val:
        return ""
    s = str(val)
    for bad in ("\u00a0", "\xa0", "&nbsp;", "\u200b", "\ufeff"):
        s = s.replace(bad, " ")
    return re.sub(r"\s+", " ", s).strip()


def fold_name(name: str) -> str:
    n = unicodedata.normalize("NFKD", str(name or "")).lower()
    n = "".join(c for c in n if not unicodedata.combining(c))
    n = LEGAL_PREFIXES_RE.sub(" ", n)
    n = re.sub(r'["\'„“”«»()\[\],.]', " ", n)
    return re.sub(r"\s+", " ", n).strip()


def clean_query_name(name: str) -> str:
    s = re.sub(r'["\'„“”«»]', " ", str(name or ""))
    s = re.sub(r"\bSabiedr[īi]ba ar ierobe[žz]otu atbild[īi]bu\b", "", s, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", s).strip(" ,.-")


def is_name_match(comp_name: str, candidate_title: str) -> bool:
    q = fold_name(comp_name)
    c = fold_name(candidate_title)
    if not q or not c:
        return False
    if q == c or q in c or c in q:
        return True
    qt = set(re.findall(r"[a-z0-9]{2,}", q))
    ct = set(re.findall(r"[a-z0-9]{2,}", c))
    if qt and ct:
        overlap = len(qt & ct)
        return overlap == len(qt) or (len(qt) >= 2 and overlap / len(qt) >= 0.75)
    return False


def parse_zl_detail_page(html_text: str, page_url: str, expected_reg: str, expected_name: str) -> dict | None:
    """Parse Phone, Email, Website, Facebook, and verify Reg_No / Name match on zl.lv detail page."""
    soup = BeautifulSoup(html_text, "html.parser")
    h1 = soup.select_one("h1")
    page_title = clean_text(h1.get_text() if h1 else "")

    # Verify match via Reg_No in URL, firmas.lv link, page text, or normalized name
    reg_matched = False
    if expected_reg:
        if expected_reg in page_url or expected_reg in html_text:
            reg_matched = True
    if not reg_matched and not is_name_match(expected_name, page_title):
        return None

    phones: list[str] = []
    emails: set[str] = set()
    website = ""
    fb_url = ""

    # 1. Structured ul.contacts-list on zl.lv detail pages
    for a in soup.select('ul.contacts-list a[data-type="Tel"], a[href^="tel:"]'):
        raw_p = a.get("href", "").replace("tel:", "").strip() or a.get_text(" ", strip=True)
        cp = clean_phone(raw_p)
        if cp and cp not in phones:
            phones.append(cp)

    for a in soup.select('ul.contacts-list a[data-type="Email"], a[href^="mailto:"]'):
        ce = clean_email(a.get("href", "") or a.get_text(" ", strip=True))
        if ce and score_email_b2b(ce) > 0:
            emails.add(ce)

    for a in soup.select('ul.contacts-list a[data-type="Www"]'):
        raw_w = (a.get("href") or "").strip().split("?utm_")[0].rstrip("/")
        norm_w = normalize_website_url(raw_w)
        if norm_w and not website:
            website = norm_w

    # Fallback check for social links on detail page
    for a in soup.find_all("a", href=True):
        h = a["href"].strip()
        hl = h.lower()
        if ("facebook.com/" in hl or "fb.com/" in hl) and not any(x in hl for x in ("sharer", "zl.lv", "zllv")):
            if not fb_url:
                fb_url = h.split("?")[0]

    # Also run general email extractor on contact block in case email is plain text
    contact_blk = soup.select_one("ul.contacts-list")
    if contact_blk:
        emails.update(extract_emails_from_html(str(contact_blk), contact_blk))

    wdom = urllib.parse.urlparse(website).netloc.lower().replace("www.", "") if website else ""
    best_email = select_best_email(emails, wdom)

    return {
        "ZL_URL": page_url,
        "ZL_Title": page_title,
        "Phone": phones[0] if phones else "",
        "Email": best_email,
        "Email_Source": page_url if best_email else "",
        "Website": website,
        "Facebook_URL": fb_url,
    }


def enrich_single_company(row: dict) -> tuple[str, dict]:
    """Query zl.lv for one company (by Reg_No first, then fallback by cleaned Name), then deep-crawl website if needed."""
    reg_no = clean_text(row.get("Reg_No", ""))
    comp_name = clean_text(row.get("Company_Name", ""))
    city = clean_text(row.get("City", ""))
    key = reg_no or f"{comp_name}::{city}"

    session = requests.Session(impersonate="chrome124")
    result = {
        "Reg_No": reg_no,
        "Company_Name": comp_name,
        "ZL_URL": "",
        "Phone": "",
        "Website": "",
        "Email": "",
        "Email_Source": "",
        "Facebook_URL": "",
        "Match_Status": "MISS",
    }

    queries = []
    if reg_no:
        queries.append(reg_no)
    q_name = clean_query_name(comp_name)
    if q_name:
        queries.append(q_name)

    candidate_urls: list[str] = []
    search_phones: list[str] = []

    for q in queries:
        try:
            url = f"{ZL_SEARCH_URL}?QProdukts={urllib.parse.quote_plus(q)}"
            resp = session.get(url, headers=HEADERS, timeout=15, allow_redirects=True)
            if resp.status_code == 429:
                time.sleep(3.0)
                resp = session.get(url, headers=HEADERS, timeout=15, allow_redirects=True)
            if resp.status_code != 200 or not resp.text:
                continue

            # Check if redirected straight to /en/company/
            if "/en/company/" in resp.url:
                candidate_urls.append(resp.url)
                break

            soup = BeautifulSoup(resp.text, "html.parser")
            seen_u = set()
            for a in soup.find_all("a", href=True):
                href = a["href"].split("#")[0].strip()
                if "/en/company/" not in href:
                    continue
                full = href if href.startswith("http") else f"https://www.zl.lv{href}"
                if full not in seen_u:
                    seen_u.add(full)
                    candidate_urls.append(full)

            # Fallback phone directly on search card if single unambiguous reg_no search
            if q == reg_no and len(candidate_urls) == 1:
                for ta in soup.select('a[href^="tel:"]'):
                    cp = clean_phone(ta["href"].replace("tel:", ""))
                    if cp and cp not in search_phones:
                        search_phones.append(cp)

            if candidate_urls:
                break
        except Exception:
            continue

    # Prioritize candidate whose URL contains reg_no
    if reg_no and len(candidate_urls) > 1:
        candidate_urls.sort(key=lambda u: 0 if reg_no in u else 1)

    parsed_detail = None
    for cand_url in candidate_urls[:3]:
        try:
            dr = session.get(cand_url, headers=HEADERS, timeout=15, allow_redirects=True)
            if dr.status_code != 200 or not dr.text:
                continue
            parsed_detail = parse_zl_detail_page(dr.text, cand_url, reg_no, comp_name)
            if parsed_detail:
                break
        except Exception:
            continue

    if parsed_detail:
        result["ZL_URL"] = parsed_detail["ZL_URL"]
        result["Phone"] = parsed_detail["Phone"] or (search_phones[0] if search_phones else "")
        result["Website"] = parsed_detail["Website"]
        result["Email"] = parsed_detail["Email"]
        result["Email_Source"] = parsed_detail["Email_Source"]
        result["Facebook_URL"] = parsed_detail["Facebook_URL"]
        result["Match_Status"] = "HIT_ZL"

        # Tier 2: If zl.lv provided an official Website but no direct email (or only webmail), deep-crawl website
        if result["Website"] and (not result["Email"] or score_email_b2b(result["Email"]) < 60):
            crawled_em, crawled_src, crawled_fb = crawl_website_for_email(result["Website"])
            if crawled_fb and not result["Facebook_URL"]:
                result["Facebook_URL"] = crawled_fb
            if crawled_em:
                wdom = urllib.parse.urlparse(result["Website"]).netloc.lower().replace("www.", "")
                if not result["Email"] or score_email_b2b(crawled_em, wdom) > score_email_b2b(result["Email"], wdom):
                    result["Email"] = crawled_em
                    result["Email_Source"] = crawled_src

    time.sleep(random.uniform(0.15, 0.35))
    return key, result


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


def normalize_phone_lv(phone_val: str) -> str:
    """Clean phone value cleanly, stripping any duplicate '+371' prefix and keeping leading apostrophe."""
    s = str(phone_val or "").strip().lstrip("'")
    if not s:
        return ""
    s = re.sub(r"^\+?371\s*\+?371", "+371", s)
    return clean_phone(s)


def detect_legal_form(name: str) -> str:
    low = unicodedata.normalize("NFKD", str(name or "")).lower()
    low = "".join(c for c in low if not unicodedata.combining(c))
    if re.search(r"\b(sia|sabiedriba ar ierobezotu atbildibu)\b", low):
        return "SIA"
    if re.search(r"\bik\b", low):
        return "IK"
    if re.search(r"\bas\b", low):
        return "AS"
    if re.search(r"\bbiedriba\b", low):
        return "BIEDRIBA"
    return ""


def load_viss_lookup() -> dict[str, list[dict]]:
    """
    Load LV_CLEN_VISS_1ENR.csv strictly as a read-only reference dictionary
    to cross-match missing contacts for Kombo NACE-81 companies (never appends off-industry rows).
    """
    lookup: dict[str, list[dict]] = {}
    if not VISS_REF_PATH.exists():
        return lookup
    with open(VISS_REF_PATH, "r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            cname = clean_text(r.get("Công ty", ""))
            if not cname or is_blacklisted_company(cname):
                continue
            compact = fold_name(cname).replace(" ", "")
            if len(compact) >= 4:
                lookup.setdefault(compact, []).append(r)
    return lookup


def find_viss_match(comp_name: str, city: str, viss_lookup: dict[str, list[dict]]) -> dict | None:
    compact = fold_name(comp_name).replace(" ", "")
    candidates = viss_lookup.get(compact)
    if not candidates:
        return None
    k_form = detect_legal_form(comp_name)
    k_city = fold_name(city)
    best = None
    best_score = -1
    for cand in candidates:
        sc = 0
        c_form = detect_legal_form(cand.get("Công ty", ""))
        # Reject conflicting explicit legal forms (e.g., SIA vs IK of same name)
        if k_form and c_form and k_form != c_form:
            continue
        if k_form and c_form and k_form == c_form:
            sc += 5
        c_addr = fold_name(cand.get("Địa chỉ", ""))
        if k_city and k_city in c_addr:
            sc += 4
        if cand.get("Email", "").strip():
            sc += 3
        if cand.get("Liên Hệ", "").strip():
            sc += 2
        if sc > best_score:
            best_score = sc
            best = cand
    return best


def export_all_csvs(raw_rows: list[dict], cache: dict) -> tuple[int, int, int, int]:
    """Merge RAW rows with ZL.lv cache + VISS.lv cross-reference lookup and write 1ENR, 2COL, and ONLY_EMAILS_READY CSVs."""
    blocked_emails, blocked_domains = load_tracker_blocks()
    viss_lookup = load_viss_lookup()

    enr_fields = list(raw_rows[0].keys()) if raw_rows else []
    for extra_col in ("Phone", "Website", "Email", "Email_Source", "Facebook_URL", "ZL_URL", "Match_Status"):
        if extra_col not in enr_fields:
            enr_fields.append(extra_col)

    enr_rows: list[dict] = []
    with_email_2col: list[dict] = []
    without_email_2col: list[dict] = []

    phone_count = 0
    web_count = 0

    for idx, r in enumerate(raw_rows, start=1):
        comp_name = clean_text(r.get("Company_Name", ""))
        if not comp_name or is_blacklisted_company(comp_name):
            continue

        reg_no = clean_text(r.get("Reg_No", ""))
        city = clean_text(r.get("City", ""))
        key = reg_no or f"{comp_name}::{city}"
        c = cache.get(key, {})
        v_match = find_viss_match(comp_name, city, viss_lookup)

        phone = normalize_phone_lv(c.get("Phone", ""))
        website = clean_text(c.get("Website", ""))
        email = clean_email(c.get("Email", ""))
        email_src = clean_text(c.get("Email_Source", "")) if email else ""
        fb_url = clean_text(c.get("Facebook_URL", ""))
        zl_url = clean_text(c.get("ZL_URL", ""))
        match_status = c.get("Match_Status", "")

        # Cross-reference with VISS.lv directory record (strictly matching existing KOMB companies only)
        if v_match:
            v_phone = normalize_phone_lv(v_match.get("SĐT", ""))
            v_web = normalize_website_url(v_match.get("Liên Hệ", ""))
            v_email = clean_email(v_match.get("Email", ""))
            v_fb = clean_text(v_match.get("Facebook_URL", ""))
            v_prof = clean_text(v_match.get("Profile_URL", ""))

            if not phone and v_phone:
                phone = v_phone
            if not website and v_web:
                website = v_web
            if not fb_url and v_fb:
                fb_url = v_fb
            if v_email and score_email_b2b(v_email) > 0:
                wdom = urllib.parse.urlparse(website).netloc.lower().replace("www.", "") if website else ""
                if not email or score_email_b2b(v_email, wdom) > score_email_b2b(email, wdom):
                    email = v_email
                    email_src = clean_text(v_match.get("Liên Hệ mail", "")) or v_prof or "viss.lv"
            match_status = f"{match_status} + VISS" if match_status else "HIT_VISS"

        # Mail Tracker safety filter
        if email and "@" in email:
            dom = email.split("@", 1)[1]
            if email in blocked_emails or dom in blocked_domains:
                email = ""
                email_src = ""

        if phone:
            phone_count += 1
        if website:
            web_count += 1

        enr_r = dict(r)
        enr_r["No."] = idx
        enr_r["Phone"] = phone
        enr_r["Website"] = website
        enr_r["Email"] = email
        enr_r["Email_Source"] = email_src
        enr_r["Facebook_URL"] = fb_url
        enr_r["ZL_URL"] = zl_url
        enr_r["Match_Status"] = match_status
        enr_rows.append(enr_r)

        addr = clean_text(r.get("Address", "")) or (f"{city}, Latvia" if city else "Latvia")
        nace = clean_text(r.get("NACE_Code", "")) or clean_text(r.get("Activity", ""))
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
            "Liên Hệ": website if website else (zl_url or clean_text(r.get("Detail_URL", ""))),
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
    for i, r in enumerate(sorted_2col, start=1):
        r["No."] = i

    ready_rows = [dict(r) for r in with_email_2col]
    for i, r in enumerate(ready_rows, start=1):
        r["No."] = i

    for folder in (ROOT_DIR, CSDL_DIR, ARCHIVE_DIR):
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / FILENAME_1ENR, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=enr_fields)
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

    return len(enr_rows), len(with_email_2col), phone_count, web_count


def main() -> None:
    parser = argparse.ArgumentParser(description="Enrich LV_CLEN_KOMB_0RAW.csv via zl.lv + Website Deep Crawl")
    parser.add_argument("--workers", type=int, default=5, help="Concurrent HTTP workers (default: 5)")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of pending companies to enrich")
    parser.add_argument("--reset-cache", action="store_true", help="Clear checkpoint cache before running")
    parser.add_argument("--export-only", action="store_true", help="Export CSVs from existing cache only")
    args = parser.parse_args()

    if not INPUT_0RAW_PATH.exists():
        print(f"[ERROR] Input file not found: {INPUT_0RAW_PATH}")
        return

    with open(INPUT_0RAW_PATH, "r", encoding="utf-8-sig", newline="") as f:
        raw_rows = list(csv.DictReader(f))

    raw_rows = [r for r in raw_rows if r.get("Company_Name") and not is_blacklisted_company(r["Company_Name"])]

    cache = {} if args.reset_cache else load_cache()

    print("=" * 80)
    print("  ZL.LV DATA ENRICHMENT - LATVIA NACE 81 CLEANING SERVICES (LV_CLEN_KOMB)")
    print(f"  Input File  : {INPUT_0RAW_PATH.name} ({len(raw_rows):,} companies)")
    print(f"  Cache File  : {CACHE_PATH.name} ({len(cache):,} already cached)")
    print(f"  Workers     : {args.workers} threads (HTTP 200, 0% Captcha)")
    print("=" * 80 + "\n")

    if args.export_only:
        tot, em_c, ph_c, wb_c = export_all_csvs(raw_rows, cache)
        print(f"[+] Exported {tot:,} companies | Emails: {em_c:,} | Phones: {ph_c:,} | Websites: {wb_c:,}")
        return

    pending = []
    for r in raw_rows:
        reg_no = clean_text(r.get("Reg_No", ""))
        comp_name = clean_text(r.get("Company_Name", ""))
        city = clean_text(r.get("City", ""))
        key = reg_no or f"{comp_name}::{city}"
        if key not in cache:
            pending.append(r)

    if args.limit:
        pending = pending[: args.limit]

    print(f"[*] Pending companies to query on zl.lv: {len(pending):,}\n", flush=True)

    done = 0
    hits_tel = sum(1 for v in cache.values() if v.get("Phone"))
    hits_mail = sum(1 for v in cache.values() if v.get("Email"))
    hits_web = sum(1 for v in cache.values() if v.get("Website"))

    if pending:
        with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 8))) as executor:
            futures = {executor.submit(enrich_single_company, r): r for r in pending}
            for fut in as_completed(futures):
                done += 1
                try:
                    key, res = fut.result()
                    cache[key] = res
                    if res.get("Phone"):
                        hits_tel += 1
                    if res.get("Email"):
                        hits_mail += 1
                    if res.get("Website"):
                        hits_web += 1

                    if res.get("Email") or res.get("Phone") or res.get("Website"):
                        print(
                            f"  [{done:04d}/{len(pending):04d}] {res['Company_Name'][:30]:30} | Tel: {res['Phone']:<14} | Web: {res['Website'][:25]:<25} | Mail: {res['Email']}",
                            flush=True,
                        )
                    elif done % 25 == 0:
                        print(
                            f"  -> Progress: {done:,}/{len(pending):,} ({done * 100 / len(pending):.1f}%) | Tel: {hits_tel:,} | Web: {hits_web:,} | Mail: {hits_mail:,}",
                            flush=True,
                        )
                except Exception as e:
                    print(f"  [{done:04d}/{len(pending):04d}] [!] Error: {e}", flush=True)

                if done % 20 == 0 or done == len(pending):
                    save_cache(cache)
                if done % 100 == 0:
                    export_all_csvs(raw_rows, cache)

    save_cache(cache)
    tot, em_c, ph_c, wb_c = export_all_csvs(raw_rows, cache)

    print("\n" + "=" * 80)
    print("  HOAN TAT LAM GIAU DU LIEU LV_CLEN_KOMB QUA ZL.LV!")
    print(f"  - Tong doanh nghiep        : {tot:,}")
    print(f"  - Co Email (day len dau)   : {em_c:,} ({em_c * 100 / max(1, tot):.1f}%)")
    print(f"  - Co SDT ('+371...)        : {ph_c:,} ({ph_c * 100 / max(1, tot):.1f}%)")
    print(f"  - Co Website chinh thuc    : {wb_c:,}")
    print(f"  - File 1ENR                : {FILENAME_1ENR}")
    print(f"  - File 2COL (Cold Mail)    : {FILENAME_2COL}")
    print(f"  - File ONLY EMAILS         : {FILENAME_READY}")
    print("  - Dong bo tu dong vao      : root, csdl_mlt/ & archive/lv_latvia/")
    print("=" * 80 + "\n")


if __name__ == "__main__":
    main()

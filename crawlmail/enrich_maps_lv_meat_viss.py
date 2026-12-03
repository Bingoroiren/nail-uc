# -*- coding: utf-8 -*-
"""
GOOGLE MAPS DATA ENRICHMENT MODULE (LV_MEAT_VISS)
=================================================
Target  : Enrich missing Website / Phone / B2B Email in LV_MEAT_VISS_2COL.csv via Google Maps
Country : Latvia (LV) | Industry: Meat / Food (MEAT)

Features:
  - Smart & Strict Latvian Name Matching (diacritics stripping: ā/č/ē/ģ/ī/ķ/ļ/ņ/š/ū/ž,
    Latvian legal forms SIA/AS/ZS/IK/KS, and viss.lv trailing category descriptors).
  - Cross-verification with existing 8-digit Latvia phone numbers (+371 ...) when available.
  - Deep Latvia B2B website crawler reused cleanly from crawl_lv_meat_viss.py (Priority 10:
    kontakti, par-mums, vakances, karjera, darbs; Cloudflare XOR; obfuscated emails; FB fallback).
  - Visible Chrome (headless=False, viewport 1440x900) navigated directly to Google Maps on launch.
  - Atomic JSON cache + incremental CSV append log + periodic full sorted 2COL/READY export.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import re
import sys
import unicodedata
import urllib.parse
from pathlib import Path

import pandas as pd
from playwright.async_api import async_playwright

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

CRAWLMAIL_DIR = Path(__file__).resolve().parent
ROOT_DIR = CRAWLMAIL_DIR.parent
if str(CRAWLMAIL_DIR) not in sys.path:
    sys.path.insert(0, str(CRAWLMAIL_DIR))

from crawl_lv_meat_viss import (  # noqa: E402
    ARCHIVE_DIR,
    COL2_NAME,
    COLUMNS_20,
    CSDL_DIR,
    FREE_WEBMAILS,
    READY_NAME,
    clean_email,
    clean_phone_lv,
    crawl_website_for_email,
    deduplicate_2col_df,
    is_blacklisted_company,
    load_tracker_blocks,
    normalize_website,
)

DEFAULT_INPUT_CSV = ROOT_DIR / COL2_NAME
DEFAULT_CACHE_JSON = CRAWLMAIL_DIR / "cache_enrich_maps_lv_meat_viss.json"
INCREMENTAL_LOG_CSV = ARCHIVE_DIR / "LV_MEAT_VISS_GMAP_INCREMENTAL.csv"

LV_LEGAL_FORMS = (
    "sabiedriba ar ierobezotu atbildibu", "akciju sabiedriba",
    "zemnieku saimnieciba", "individualais komersants",
    "kooperativa sabiedriba", "pilnsabiedriba", "komanditsabiedriba",
    "biedriba", "s.i.a.", "z.s.", "a.s.", "sia", "z/s", "zs",
    "a/s", "as", "ik", "ks", "ps", "uab", "mb", "ou", "ab", "gmbh",
)

VISS_TRAILING_TAGS = (
    "butcher shop", "meat factory", "meat shop", "self-service meat refrigerator",
    "store", "cookery", "cafe", "café", "pastry shop", "café - pastry shop",
    "restaurant", "tavern", "pub", "grill bar", "bistro", "bakery",
    "factory", "wholesale", "wholesaler", "shop", "grocery store",
    "supermarket", "guest house", "guesthouse", "farm", "farmstead",
    "slaughterhouse", "associations", "kafejnica", "veikals", "filiale",
    "kautuve", "cehs", "kulinarija", "restorans", "ednica",
)

CORE_MEAT_KEYWORDS = (
    "meat", "butcher", "poultry", "gala", "gaļa", "kupinaj", "kūpināj",
    "miesniek", "kautuve", "slaughter", "sausage",
)

LV_TRANSLIT = str.maketrans({"ł": "l", "ø": "o", "æ": "ae", "ß": "ss"})


def clean_text(val: object) -> str:
    if val is None:
        return ""
    s = str(val)
    if s.strip().lower() == "nan":
        return ""
    for bad in ("\u00a0", "\xa0", "&nbsp;", "\u200b", "\ufeff"):
        s = s.replace(bad, " ")
    return re.sub(r"\s+", " ", s).strip()


def normalize_lv(text: str) -> str:
    if not text:
        return ""
    s = clean_text(text).lower()
    s = re.sub(r"['’`´\"„“”«»]+", "", s)
    s = re.sub(r"\s*&\s*", " un ", s)
    s = s.translate(LV_TRANSLIT)
    n = unicodedata.normalize("NFKD", s)
    s_clean = "".join(c for c in n if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s_clean).strip()


def strip_lv_legal_and_viss_tags(text: str) -> str:
    norm = normalize_lv(text)
    if not norm:
        return ""

    # Drop trailing viss.lv descriptive comma segments (e.g., ", SIA, butcher shop", ", 32. veikals")
    parts = [p.strip() for p in norm.split(",") if p.strip()]
    kept: list[str] = []
    for i, part in enumerate(parts):
        if i > 0:
            if any(part == tag or part.endswith(" " + tag) for tag in VISS_TRAILING_TAGS):
                continue
            if re.match(r"^(?:\d+\.?\s*)?(?:veikals|filiale|store|shop)\b", part):
                continue
        kept.append(part)
    s = ", ".join(kept) if kept else norm

    for form in sorted(LV_LEGAL_FORMS, key=len, reverse=True):
        pattern = r"(?:^|[\s,])" + re.escape(form) + r"(?=$|[\s,.-])"
        s = re.sub(pattern, " ", s, flags=re.I)

    return re.sub(r"\s+", " ", s).strip(" ,.-–—/|:")


def extract_search_name(comp: str) -> str:
    raw_clean = clean_text(comp)
    parts = [p.strip() for p in raw_clean.split(",") if p.strip()]
    kept: list[str] = []
    for i, p in enumerate(parts):
        p_norm = normalize_lv(p)
        if i > 0:
            if p_norm in LV_LEGAL_FORMS:
                continue
            if any(p_norm == tag or p_norm.endswith(" " + tag) for tag in VISS_TRAILING_TAGS):
                continue
            if re.match(r"^(?:\d+\.?\s*)?(?:veikals|filiale|store|shop)\b", p_norm):
                continue
        kept.append(p)
    return " ".join(kept).strip() or raw_clean


def is_valid_lv_name_match(query_name: str, candidate_name: str) -> tuple[bool, str]:
    if not query_name or not candidate_name:
        return False, "EMPTY"

    q_norm = normalize_lv(query_name)
    c_norm = normalize_lv(candidate_name)
    if not q_norm or not c_norm:
        return False, "EMPTY"

    if q_norm == c_norm:
        return True, "EXACT"

    c_nobr = re.sub(r"\(.*?\)|\[.*?\]", "", c_norm).strip(" ,.-–—/|:")
    if q_norm == c_nobr:
        return True, "BRACKET_MATCH"

    q_core = strip_lv_legal_and_viss_tags(q_norm)
    c_core = strip_lv_legal_and_viss_tags(c_nobr)
    if q_core and c_core and q_core == c_core:
        return True, "CORE_MATCH"

    parts = [strip_lv_legal_and_viss_tags(p) for p in re.split(r"[-–—|/:,]", c_norm) if p.strip()]
    if q_core and any(p == q_core or p == q_norm for p in parts if p):
        return True, "DELIMITER_MATCH"

    return False, "NO_MATCH"


def last8_digits(phone_str: str) -> str:
    digits = re.sub(r"[^\d]", "", str(phone_str or ""))
    return digits[-8:] if len(digits) >= 8 else ""


def extract_city_hint(raw_addr: str) -> str:
    addr = clean_text(raw_addr)
    if not addr or addr.lower() == "latvia":
        return ""
    parts = [p.strip() for p in addr.split(",") if p.strip()]
    filtered = [
        p for p in parts
        if not re.match(r"^lv-\d{4}$", p.lower())
        and p.lower() not in {"latvia", "latvija"}
    ]
    # Pick city/municipality near end (e.g. Rīga, Jelgava, Cēsu novads)
    if len(filtered) >= 2:
        return filtered[-1]
    return filtered[0] if filtered else ""


def build_priority_targets(df: pd.DataFrame, core_only: bool = False) -> list[int]:
    scored: list[tuple[int, int]] = []
    for idx, row in df.iterrows():
        comp = clean_text(row.get("Công ty", ""))
        if not comp or is_blacklisted_company(comp):
            continue
        if clean_email(row.get("Email", "")):
            continue

        cat = clean_text(row.get("Category", "")).lower()
        is_core = any(k in cat or k in comp.lower() for k in CORE_MEAT_KEYWORDS)
        if core_only and not is_core:
            continue

        prio = 0
        if is_core:
            prio += 20
        curr_web = clean_text(row.get("Liên Hệ", ""))
        if not curr_web or "viss.lv" in curr_web.lower():
            prio += 15
        if clean_text(row.get("SĐT", "")):
            prio += 10
        scored.append((prio, idx))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [idx for _, idx in scored]


def load_cache(cache_path: Path) -> dict[str, dict]:
    if cache_path.exists():
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_cache(cache_path: Path, cache: dict[str, dict]) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, cache_path)


def append_incremental_hit(row_dict: dict) -> None:
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    write_header = not INCREMENTAL_LOG_CSV.exists() or INCREMENTAL_LOG_CSV.stat().st_size == 0
    with open(INCREMENTAL_LOG_CSV, mode="a", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS_20)
        if write_header:
            writer.writeheader()
        writer.writerow({k: row_dict.get(k, "") for k in COLUMNS_20})
        f.flush()


def export_sorted_outputs(
    df: pd.DataFrame,
    out_2col_path: Path,
    blocked_emails: set[str],
    blocked_domains: set[str],
    export_ready: bool = False,
) -> tuple[int, int]:
    df_clean = df.copy()
    df_clean = df_clean[~df_clean["Công ty"].apply(is_blacklisted_company)].reset_index(drop=True)

    for col in COLUMNS_20:
        if col not in df_clean.columns:
            df_clean[col] = ""

    df_clean["SĐT"] = df_clean["SĐT"].apply(clean_phone_lv)

    cleaned_emails: list[str] = []
    for em_raw in df_clean["Email"]:
        em = clean_email(em_raw)
        if em and "@" in em:
            dom = em.split("@", 1)[1]
            if em in blocked_emails or (dom not in FREE_WEBMAILS and dom in blocked_domains):
                em = ""
        cleaned_emails.append(em)
    df_clean["Email"] = cleaned_emails

    df_clean["Check gửi"] = df_clean["Email"].apply(lambda e: "Chưa gửi" if e else "")
    df_clean.loc[df_clean["Email"] == "", "Liên Hệ mail"] = ""

    with_em = df_clean[df_clean["Email"] != ""].copy()
    no_em = df_clean[df_clean["Email"] == ""].copy()
    df_sorted_raw = pd.concat([with_em, no_em], ignore_index=True)
    df_sorted, _ = deduplicate_2col_df(df_sorted_raw)

    df_ready = df_sorted[df_sorted["Email"] != ""].drop_duplicates(subset=["Email"], keep="first").copy()
    df_ready["No."] = range(1, len(df_ready) + 1)

    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    CSDL_DIR.mkdir(parents=True, exist_ok=True)

    ready_path = out_2col_path.parent / READY_NAME
    df_sorted.to_csv(out_2col_path, index=False, encoding="utf-8-sig")
    for folder in (ARCHIVE_DIR, CSDL_DIR):
        df_sorted.to_csv(folder / COL2_NAME, index=False, encoding="utf-8-sig")

    if export_ready:
        df_ready.to_csv(ready_path, index=False, encoding="utf-8-sig")
        for folder in (ARCHIVE_DIR, CSDL_DIR):
            df_ready.to_csv(folder / READY_NAME, index=False, encoding="utf-8-sig")

    em_cnt = int((df_sorted["Email"].astype(str).str.strip() != "").sum())
    return em_cnt, len(df_ready)


async def handle_maps_captcha(page) -> None:
    is_blocked = (
        "consent.google.com" in page.url
        or "/sorry/" in page.url
        or await page.query_selector("iframe[src*='recaptcha']") is not None
    )
    if not is_blocked:
        return

    print("\a\a\n" + "=" * 72, flush=True)
    print("[!] PHAT HIEN CAPTCHA HOAC CONSENT TREN GOOGLE MAPS!", flush=True)
    print("    Vui long giai Captcha truc tiep tren cua so Chrome dang mo...", flush=True)
    print("=" * 72 + "\n", flush=True)

    if sys.stdin and sys.stdin.isatty():
        await asyncio.to_thread(input, ">>> Sau khi giai xong tren Chrome, nhan Enter de tiep tuc...")
    else:
        for _ in range(40):
            await page.wait_for_timeout(3000)
            still = (
                "/sorry/" in page.url
                or await page.query_selector("iframe[src*='recaptcha']") is not None
            )
            if not still:
                break


async def search_google_maps(page, comp: str, raw_addr: str, curr_phone: str) -> tuple[str, str]:
    city_hint = extract_city_hint(raw_addr)
    search_name = extract_search_name(comp)
    q_term = f"{search_name} {city_hint} Latvia".strip()
    maps_url = f"https://www.google.com/maps/search/{urllib.parse.quote_plus(q_term)}?hl=en"

    await page.goto(maps_url, wait_until="domcontentloaded", timeout=25000)
    await page.wait_for_timeout(1800)
    await handle_maps_captcha(page)

    matched = False
    target_digits = last8_digits(curr_phone)

    h1 = await page.query_selector("h1.DUwDvf, h1.fontHeadlineLarge")
    if h1:
        title_txt = clean_text(await h1.inner_text())
        ok, _ = is_valid_lv_name_match(comp, title_txt)
        matched = ok
    else:
        items = await page.query_selector_all('a[href*="/maps/place/"]')
        for item in items[:4]:
            aria = clean_text(await item.get_attribute("aria-label") or "")
            ok, _ = is_valid_lv_name_match(comp, aria)
            if ok:
                await item.click()
                await page.wait_for_timeout(1800)
                matched = True
                break

    found_web = ""
    found_phone = ""

    if matched or target_digits:
        phone_el = await page.query_selector('button[data-item-id*="phone:"], button[aria-label*="phone" i]')
        if phone_el:
            p_txt = clean_text(await phone_el.inner_text())
            if p_txt and any(ch.isdigit() for ch in p_txt):
                found_phone = clean_phone_lv(p_txt)

        if not matched:
            if not target_digits or last8_digits(found_phone) != target_digits:
                return "", ""

        web_el = await page.query_selector('a[data-item-id="authority"], a[aria-label*="website" i]')
        if web_el:
            href = clean_text(await web_el.get_attribute("href") or "")
            web_norm, fb_norm = normalize_website(href)
            found_web = web_norm or fb_norm

    return found_web, found_phone


async def run_enrichment_pipeline(
    input_csv: Path,
    headless: bool = False,
    limit: int | None = None,
    core_only: bool = False,
    export_ready: bool = False,
) -> None:
    if not input_csv.exists():
        print(f"[ERROR] Khong tim thay file CSV: {input_csv}")
        return

    df = pd.read_csv(input_csv, encoding="utf-8-sig", dtype=str).fillna("")
    blocked_emails, blocked_domains = load_tracker_blocks()
    target_indices = build_priority_targets(df, core_only=core_only)

    total_rows = len(df)
    with_em_before = sum(1 for _, r in df.iterrows() if clean_email(r.get("Email", "")))

    print("=" * 80)
    print("  GOOGLE MAPS ENRICHMENT - LATVIA MEAT VISS (LV_MEAT_VISS)")
    print(f"  Input CSV      : {input_csv}")
    print(f"  Tong dong      : {total_rows:,} | Da co Email: {with_em_before:,}")
    print(f"  Can lam giau   : {len(target_indices):,} co so (core_only={core_only})")
    print(f"  Trinh duyet    : Chrome headless={headless}")
    print("=" * 80)

    if not target_indices:
        print("[OK] Khong con dong nao can lam giau.")
        return

    if limit and limit > 0:
        target_indices = target_indices[:limit]
        print(f"[*] Gioi han phien chay: {len(target_indices):,} co so uu tien nhat.")

    cache = load_cache(DEFAULT_CACHE_JSON)
    web_crawl_cache: dict[str, tuple[str, str]] = {}
    rescued_emails = 0
    rescued_webs = 0
    rescued_phones = 0
    processed_live = 0

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                channel="chrome",
                headless=headless,
                args=[
                    "--start-maximized",
                    "--disable-blink-features=AutomationControlled",
                    "--disable-dev-shm-usage",
                    "--no-sandbox",
                ],
            )
            context = await browser.new_context(
                viewport={"width": 1440, "height": 900},
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
                locale="lv-LV",
            )
            await context.add_cookies([
                {"name": "SOCS", "value": "CAESEwgDEgk2OTQ0NTgyODQaAmVuIAEaBgiA_LyaBg", "domain": ".google.com", "path": "/"},
                {"name": "CONSENT", "value": "YES+cb.20230531-04-p0.en+FX+999", "domain": ".google.com", "path": "/"},
            ])
            page = await context.new_page()
            try:
                await page.goto("https://www.google.com/maps?hl=en", wait_until="domcontentloaded", timeout=20000)
                await handle_maps_captcha(page)
            except Exception as e:
                print(f"[!] Khoi dong Google Maps cham: {e}", flush=True)

            try:
                for step, idx in enumerate(target_indices, 1):
                    comp = clean_text(df.at[idx, "Công ty"])
                    raw_addr = clean_text(df.at[idx, "Địa chỉ"])
                    curr_web = clean_text(df.at[idx, "Liên Hệ"])
                    curr_phone = clean_text(df.at[idx, "SĐT"])
                    cache_key = f"{comp.lower()}::{raw_addr.lower()}"

                    if cache_key in cache and cache[cache_key].get("done"):
                        c = cache[cache_key]
                        if c.get("email") and not clean_email(df.at[idx, "Email"]):
                            df.at[idx, "Email"] = c["email"]
                            df.at[idx, "Liên Hệ mail"] = c.get("email_source") or c.get("website") or curr_web
                            rescued_emails += 1
                        if c.get("website") and (not curr_web or "viss.lv" in curr_web.lower()):
                            df.at[idx, "Liên Hệ"] = c["website"]
                            rescued_webs += 1
                        if c.get("phone") and not curr_phone:
                            df.at[idx, "SĐT"] = c["phone"]
                            rescued_phones += 1
                        continue

                    found_web = ""
                    found_fb = ""
                    if curr_web and "viss.lv" not in curr_web.lower():
                        w_norm, f_norm = normalize_website(curr_web)
                        found_web, found_fb = w_norm, f_norm

                    found_phone = ""
                    found_email = ""
                    email_src = ""

                    if not found_web and not found_fb:
                        try:
                            g_web, g_phone = await search_google_maps(page, comp, raw_addr, curr_phone)
                            if g_web:
                                w_norm, f_norm = normalize_website(g_web)
                                found_web, found_fb = w_norm, f_norm
                            if g_phone and not curr_phone:
                                found_phone = g_phone
                        except Exception as e:
                            print(f"  [ERR] Maps '{comp[:28]}': {e}")

                    web_key = found_web or found_fb
                    if web_key:
                        if web_key in web_crawl_cache:
                            em, src = web_crawl_cache[web_key]
                        else:
                            em, src, _ = await asyncio.to_thread(crawl_website_for_email, found_web, found_fb)
                            em = clean_email(em)
                            if em and "@" in em:
                                dom = em.split("@", 1)[1]
                                if em in blocked_emails or (dom not in FREE_WEBMAILS and dom in blocked_domains):
                                    em = ""
                            web_crawl_cache[web_key] = (em, src)

                        if em:
                            found_email = em
                            email_src = src or web_key

                    if web_key and (not curr_web or "viss.lv" in curr_web.lower()):
                        df.at[idx, "Liên Hệ"] = web_key
                        rescued_webs += 1
                    if found_phone and not curr_phone:
                        df.at[idx, "SĐT"] = found_phone
                        rescued_phones += 1
                    if found_email:
                        df.at[idx, "Email"] = found_email
                        df.at[idx, "Liên Hệ mail"] = email_src or web_key or curr_web
                        df.at[idx, "Check gửi"] = "Chưa gửi"
                        rescued_emails += 1
                        append_incremental_hit(df.loc[idx].to_dict())

                    cache[cache_key] = {
                        "company": comp,
                        "website": web_key,
                        "phone": found_phone or curr_phone,
                        "email": found_email,
                        "email_source": email_src,
                        "done": True,
                    }
                    processed_live += 1

                    tag = "+MAIL" if found_email else ("+WEB" if web_key else "-")
                    print(
                        f"[{step:3d}/{len(target_indices):3d}] [{tag:5s}] {comp[:30]:30s} | "
                        f"Mail={found_email or '-':28s} | Web={web_key or '-'}"
                    )

                    if processed_live % 5 == 0:
                        save_cache(DEFAULT_CACHE_JSON, cache)
                    if processed_live % 15 == 0:
                        export_sorted_outputs(df, input_csv, blocked_emails, blocked_domains, export_ready=export_ready)
            finally:
                await browser.close()
    finally:
        save_cache(DEFAULT_CACHE_JSON, cache)
        total_with_email, total_unique_ready = export_sorted_outputs(df, input_csv, blocked_emails, blocked_domains, export_ready=export_ready)

    print("\n" + "=" * 80)
    print("  HOAN TAT LAM GIAU GOOGLE MAPS (LV_MEAT_VISS)")
    print(f"  - Xu ly live phien nay   : {processed_live:,}")
    print(f"  - Bo sung Website moi    : +{rescued_webs:,}")
    print(f"  - Bo sung SDT moi        : +{rescued_phones:,}")
    print(f"  - Cuu duoc Email moi     : +{rescued_emails:,}")
    print(f"  - Tong dong co Email     : {total_with_email:,} ({total_unique_ready:,} unique)")
    print(f"  - File 2COL              : {input_csv}")
    if export_ready:
        print(f"  - File ONLY EMAILS READY : {input_csv.parent / READY_NAME}")
    print("=" * 80)


def main() -> None:
    parser = argparse.ArgumentParser(description="Enrich LV_MEAT_VISS_2COL.csv via Google Maps")
    parser.add_argument("--input", type=str, default=str(DEFAULT_INPUT_CSV), help="Input CSV path")
    parser.add_argument("--limit", type=int, default=0, help="Max companies to enrich in this run (0 = all)")
    parser.add_argument("--core-only", action="store_true", help="Only enrich core meat/butcher/slaughter rows")
    parser.add_argument("--headless", action="store_true", help="Run Chrome headless (not recommended)")
    parser.add_argument("--export-ready", action="store_true", help="Explicitly export extra _ONLY_EMAILS_READY.csv file")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.is_absolute():
        in_path = ROOT_DIR / in_path

    asyncio.run(
        run_enrichment_pipeline(
            input_csv=in_path,
            headless=args.headless,
            limit=args.limit or None,
            core_only=args.core_only,
            export_ready=args.export_ready,
        )
    )


if __name__ == "__main__":
    main()

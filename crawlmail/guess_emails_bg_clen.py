# -*- coding: utf-8 -*-
"""
EMAIL PREFIX ANALYZER & DOMAIN GUESSER - BULGARIA CLEANING (BG_CLEN_GMAP)
==========================================================================
1. Analyzes email prefix (local-part) frequency & percentage across real crawled emails
   (both all email rows and unique corporate-domain emails).
2. Cleans existing emails (removes junk placeholders like example@, %20, \u00a0) & checks Mail Tracker.
3. Extracts candidate domains from missing-email rows in BG_CLEN_GMAP_2COL.csv while strictly
   filtering out social media, URL shorteners, free website builders/hosters, booking SaaS,
   directories/classifieds, and permanent blacklist companies.
4. Verifies active DNS MX records via concurrent Windows nslookup (-type=mx) before guessing
   <top_prefix>@<domain> (avoiding hard-bounce domains without mail servers).
5. Sorts 100% email rows to the top, ensures phone apostrophe prefix ('), exports 2COL / 1ENR /
   ONLY_EMAILS_READY + GUESSED_ONLY CSVs (UTF-8-SIG), and syncs across archive/csdl_mlt/data.
"""

from __future__ import annotations

import argparse
import csv
import html as html_lib
import re
import subprocess
import sys
import unicodedata
import urllib.parse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

CRAWLMAIL_DIR = Path(__file__).resolve().parent
ROOT_DIR = CRAWLMAIL_DIR.parent
ARCHIVE_DIR = ROOT_DIR / "archive" / "bg_bulgaria"
CSDL_DIR = ROOT_DIR / "csdl_mlt"
FORMATTED_DIR = ROOT_DIR / "data" / "formatted"
TRACKER_FILE = ROOT_DIR / "Mail Tracker - mail.csv"

COL2_NAME = "BG_CLEN_GMAP_2COL.csv"
ENR1_NAME = "BG_CLEN_GMAP_1ENR.csv"
READY_NAME = "BG_CLEN_GMAP_ONLY_EMAILS_READY.csv"
GUESSED_ONLY_NAME = "BG_CLEN_GMAP_GUESSED_ONLY.csv"

COLUMNS_20 = [
    "No.", "Công ty", "Chức danh", "Người liên hệ", "SĐT", "Liên Hệ",
    "Email", "Liên Hệ mail", "Địa chỉ", "Lương", "Ngày đăng", "Hạn tuyển",
    "Check gửi", "Last Subject", "Last Body HTML", "Trạng thái Reply",
    "Lần Follow-up", "Ngày Follow-up gần nhất", "Mailbox đã dùng", "Category",
]

PERMANENT_BLACKLIST_COMPANIES = (
    "scandi standard", "scandi-standard", "scandi standart",
    "biliarta", "daigre", "daigrė",
)

FREE_WEBMAILS = {
    "gmail.com", "abv.bg", "mail.bg", "yahoo.com", "hotmail.com",
    "outlook.com", "live.com", "dir.bg", "gmx.com", "icloud.com", "mail.ru",
}

# Exact domains or root host suffixes belonging to social networks, shorteners, free builders, directories, SaaS
PLATFORM_ROOT_DOMAINS = {
    # Social & maps & shorteners
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "youtube.com",
    "youtu.be", "tiktok.com", "twitter.com", "x.com", "pinterest.com", "vk.com",
    "google.com", "maps.google.com", "goo.gl", "maps.app.goo.gl", "g.page",
    "bit.ly", "linktr.ee", "cutt.ly", "tinyurl.com", "t.me", "viber.com", "whatsapp.com",
    # Free website builders / PaaS hosting / link pages
    "wixsite.com", "wix.com", "wordpress.com", "blogspot.com", "blogger.com",
    "weebly.com", "webnode.com", "webnode.page", "webnode.bg", "sites.google.com",
    "business.site", "godaddysites.com", "canva.site", "site123.me", "site123.com",
    "jimdo.com", "jimdofree.com", "tilda.ws", "tilda.cc", "ueniweb.com", "carrd.co",
    "strikingly.com", "mozello.com", "netlify.app", "vercel.app", "workers.dev",
    "lovable.app", "base44.app", "alle.bg", "localo.site", "chatgpt.site",
    "shopify.com", "myshopify.com", "cloudcart.com",
    # Booking / Marketplace / Directories / Classifieds / News portals
    "booking.com", "airbnb.com", "simplybook.it", "setmore.com", "hotelonia.com",
    "notino.com", "bgcreator.com", "kapriz.bg", "el-catalog.com", "biznesregister.com",
    "comunicatorbg.com", "plevenski-obiavi.com", "informator.bg", "razgradnews.net",
    "svishtov-info.net", "rousse.info", "prodaisam.bg", "goldenpages.bg",
    "olx.bg", "bazar.bg", "alo.bg", "business.bg", "catalog.bg", "grab.bg",
    "firmite.bg", "bgmaps.com", "wikipedia.org",
}

JUNK_USERNAMES = {
    "youremail", "your-email", "your_email", "yourname", "your-name", "yourcompany",
    "someone", "nobody", "john.doe", "johndoe", "jane.doe", "example", "user",
    "name", "sample", "demo", "no-reply", "noreply", "donotreply", "privacy",
    "gdpr", "sentry", "test", "username",
}

JUNK_EMAIL_DOMAINS = {
    "mysite.com", "example.com", "example.org", "example.net", "domain.com",
    "yourdomain.com", "yourcompany.com", "company.com", "email.com",
    "sentry.io", "wix.com", "wixpress.com", "wordpress.com",
} | PLATFORM_ROOT_DOMAINS

EMAIL_REGEX = re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}\b")


def is_blacklisted_company(name: str) -> bool:
    if not name:
        return False
    n = unicodedata.normalize("NFKD", str(name)).lower()
    clean = "".join(c for c in n if not unicodedata.combining(c))
    return any(b in clean for b in PERMANENT_BLACKLIST_COMPANIES)


def ensure_phone_quote(phone: object) -> str:
    if phone is None or pd.isna(phone):
        return ""
    p = str(phone).strip()
    if not p or p.lower() in {"nan", "none"}:
        return ""
    return p if p.startswith("'") else f"'{p}"


def clean_email(email_str: object) -> str:
    if email_str is None or pd.isna(email_str):
        return ""
    em = urllib.parse.unquote(html_lib.unescape(str(email_str).strip()))
    for bad in ("\u00a0", "\xa0", "&nbsp;", "%20", "\u200b", "\u200e", "\u200f", "\ufeff"):
        em = em.replace(bad, "")
    em = re.sub(r"^(?:mailto:|https?://)\s*", "", em, flags=re.I).split("?")[0]
    em = re.sub(r"\s+", "", em).strip(" .,;:\"'<>[](){}\\/").lower()
    if re.match(r"^20[a-z][a-z0-9._%+-]*@", em):
        em = em[2:]
    if "@" not in em or "." not in em.split("@")[-1]:
        return ""
    u, d = em.split("@", 1)
    if u in JUNK_USERNAMES or any(k in u for k in ("youremail", "your-email", "yourname", "placeholder")):
        return ""
    if d in JUNK_EMAIL_DOMAINS or any(d.endswith("." + jd) for jd in JUNK_EMAIL_DOMAINS):
        return ""
    if not EMAIL_REGEX.match(em):
        return ""
    return em


def extract_clean_business_domain(url: object) -> tuple[str, str]:
    """Return (clean_domain, skip_reason). Returns ('', reason) if Google Maps, platform, or invalid."""
    if url is None or pd.isna(url):
        return "", "EMPTY"
    u = str(url).strip()
    if not u or u.lower() in {"nan", "none"}:
        return "", "EMPTY"
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    try:
        netloc = urllib.parse.urlparse(u).netloc.lower().split(":")[0].strip(".")
    except Exception:
        return "", "INVALID_URL"

    if netloc.startswith("www."):
        netloc = netloc[4:]
    if not netloc or "." not in netloc:
        return "", "INVALID_URL"

    if netloc in FREE_WEBMAILS:
        return "", f"PLATFORM:{netloc}"

    for plat in PLATFORM_ROOT_DOMAINS:
        if netloc == plat or netloc.endswith("." + plat):
            return "", f"PLATFORM:{plat}"

    parts = netloc.split(".")
    if len(parts[-1]) < 2:
        return "", "INVALID_TLD"
    return netloc, ""


def load_tracker_blocks() -> tuple[set[str], set[str]]:
    ems, doms = set(), set()
    if not TRACKER_FILE.exists():
        return ems, doms
    with open(TRACKER_FILE, "r", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            txt = " ".join([r.get("Người gửi", ""), r.get("Subject", ""), r.get("Nội dung", ""), r.get("Note", "")]).lower()
            for em in EMAIL_REGEX.findall(txt):
                em = em.lower()
                if any(own in em for own in ("glcquocte", "workforce.asia", "mobilityworks.asia", "vietnammanpower.asia")):
                    continue
                ems.add(em)
                d = em.split("@", 1)[1]
                if d not in FREE_WEBMAILS:
                    doms.add(d)
    return ems, doms


def check_mx_record(domain: str) -> bool:
    try:
        res = subprocess.run(
            ["nslookup", "-type=mx", domain],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return "mail exchanger" in (res.stdout or "").lower()
    except Exception:
        return False


def clean_address(addr: object) -> str:
    if addr is None or pd.isna(addr):
        return ""
    s = str(addr)
    if s.strip().lower() in {"nan", "none"}:
        return ""
    s = re.sub(r"[\ue000-\uf8ff]+", " ", s)
    s = s.replace("\u00a0", " ").replace("\xa0", " ").replace("&nbsp;", " ")
    s = re.sub(r"[\r\n]+", ", ", s)
    s = re.sub(r"\s*,\s*", ", ", s)
    return re.sub(r"\s+", " ", s).strip(" ,")


def normalize_key(text: object) -> str:
    s = clean_address(text).lower()
    n = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in n if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9\u0400-\u04ff]+", " ", s).strip()


def row_richness_score(row: pd.Series) -> tuple[int, int, int, int, int]:
    em = str(row.get("Email", "")).strip()
    is_guessed = "[guessed-mx]" in str(row.get("Liên Hệ mail", ""))
    web = str(row.get("Liên Hệ", "")).strip().lower()
    has_real_web = int(bool(web and "google.com/maps" not in web))
    return (
        1 if (em and not is_guessed) else (0 if not em else 1),
        0 if (em and is_guessed) else 1,
        has_real_web,
        1 if str(row.get("SĐT", "")).strip() else 0,
        len(str(row.get("Địa chỉ", "")).strip()),
    )


def deduplicate_2col_df(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    stats = {"addr_dups": 0, "email_dups": 0, "phone_dups": 0}
    work = df.copy()
    work["Địa chỉ"] = work["Địa chỉ"].apply(clean_address)
    work["_rich"] = work.apply(row_richness_score, axis=1)
    work = work.sort_values(by="_rich", ascending=False).reset_index(drop=True)

    # 1. Deduplicate identical (Company, Address)
    work["_k_ca"] = work.apply(lambda r: f"{normalize_key(r['Công ty'])}||{normalize_key(r['Địa chỉ'])}", axis=1)
    before_ca = len(work)
    work = work.drop_duplicates(subset=["_k_ca"], keep="first").reset_index(drop=True)
    stats["addr_dups"] = before_ca - len(work)

    # 2. Deduplicate identical Email (for Email != "")
    has_em = work[work["Email"] != ""].copy()
    no_em = work[work["Email"] == ""].copy()
    before_em = len(has_em)
    has_em["_k_em"] = has_em["Email"].str.strip().str.lower()
    has_em = has_em.drop_duplicates(subset=["_k_em"], keep="first").drop(columns=["_k_em"])
    stats["email_dups"] = before_em - len(has_em)

    # 3. Deduplicate identical (Company, Phone) when Phone != ""
    combined = pd.concat([has_em, no_em], ignore_index=True)
    with_ph = combined[combined["SĐT"] != ""].copy()
    no_ph = combined[combined["SĐT"] == ""].copy()
    with_ph["_k_cp"] = with_ph.apply(
        lambda r: f"{normalize_key(r['Công ty'])}||{re.sub(r'[^0-9]', '', str(r['SĐT']))}", axis=1
    )
    before_cp = len(with_ph)
    with_ph = with_ph.drop_duplicates(subset=["_k_cp"], keep="first").drop(columns=["_k_cp"])
    stats["phone_dups"] = before_cp - len(with_ph)

    res = pd.concat([with_ph, no_ph], ignore_index=True)
    res = res.drop(columns=["_rich", "_k_ca"], errors="ignore").reset_index(drop=True)
    return res, stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Deduplicate, analyze prefixes & guess MX-verified emails for BG_CLEN_GMAP_2COL.csv")
    parser.add_argument("--input", type=str, default=str(ROOT_DIR / COL2_NAME), help="Path to BG_CLEN_GMAP_2COL.csv")
    parser.add_argument("--skip-mx", action="store_true", help="Skip DNS MX check (not recommended)")
    parser.add_argument("--export-ready", action="store_true", help="Explicitly export extra _ONLY_EMAILS_READY / _GUESSED_ONLY files")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.is_absolute():
        in_path = ROOT_DIR / in_path
    if not in_path.exists():
        print(f"[ERROR] Khong tim thay file: {in_path}")
        return

    df = pd.read_csv(in_path, encoding="utf-8-sig", dtype=str).fillna("")
    before_total = len(df)
    df = df[~df["Công ty"].apply(is_blacklisted_company)].reset_index(drop=True)
    df["SĐT"] = df["SĐT"].apply(ensure_phone_quote)

    blocked_emails, blocked_domains = load_tracker_blocks()
    cleaned_ems = []
    removed_junk = 0
    for raw_em in df["Email"]:
        ce = clean_email(raw_em)
        if raw_em.strip() and not ce:
            removed_junk += 1
        elif ce and "@" in ce:
            dom = ce.split("@", 1)[1]
            if ce in blocked_emails or (dom not in FREE_WEBMAILS and dom in blocked_domains):
                ce = ""
        cleaned_ems.append(ce)
    df["Email"] = cleaned_ems

    df, dup_stats = deduplicate_2col_df(df)
    print(
        f"[*] Da loc trung tren BG_CLEN_GMAP_2COL: {before_total:,} -> {len(df):,} dong "
        f"(trung Cong ty+Dia chi: -{dup_stats['addr_dups']}, trung Email: -{dup_stats['email_dups']}, trung Cong ty+SDT: -{dup_stats['phone_dups']})"
    )

    # 1. Prefix distribution statistics
    has_em_df = df[df["Email"] != ""].copy()
    no_em_df = df[df["Email"] == ""].copy()

    pref_all = Counter(e.split("@", 1)[0] for e in has_em_df["Email"])
    dom_unique_emails: dict[str, str] = {}
    for e in has_em_df["Email"]:
        u, d = e.split("@", 1)
        if d not in FREE_WEBMAILS:
            dom_unique_emails[e] = u
    pref_corp_uniq = Counter(dom_unique_emails.values())

    print("=" * 80)
    print("  THONG KE TIEN TO EMAIL & DOAN MAIL DOMAIN - BULGARIA (BG_CLEN_GMAP)")
    print(f"  Tong dong hop le: {len(df):,} (loai junk/example email: {removed_junk})")
    print(f"  Da co Email sach : {len(has_em_df):,} dong ({len(dom_unique_emails):,} mail domain rieng duy nhat)")
    print("=" * 80)
    print("\n[A] TOP TIEN TO TREN TOAN BO DONG CO EMAIL:")
    for rank, (p, cnt) in enumerate(pref_all.most_common(10), 1):
        print(f"  #{rank:<2d} {p:<18s} : {cnt:4d} ({cnt * 100 / len(has_em_df):5.1f}%)")

    print("\n[B] TOP TIEN TO TREN EMAIL DOMAIN DOANH NGHIEP DUY NHAT (LOAI WEBMAIL):")
    for rank, (p, cnt) in enumerate(pref_corp_uniq.most_common(10), 1):
        print(f"  #{rank:<2d} {p:<18s} : {cnt:4d} ({cnt * 100 / len(dom_unique_emails):5.1f}%)")

    top_prefix = pref_corp_uniq.most_common(1)[0][0]
    print(f"\n--> TIEN TO PHO BIEN NHAT AP DAO TAI BULGARIA: '{top_prefix}@'\n")

    # 2. Filter candidate business domains (exclude social, builders, directories, existing domains)
    existing_emails = set(has_em_df["Email"].str.lower())
    existing_corp_domains = {e.split("@", 1)[1] for e in existing_emails if e.split("@", 1)[1] not in FREE_WEBMAILS}

    platform_filtered: Counter[str] = Counter()
    already_has_domain_cnt = 0
    candidate_rows_by_domain: dict[str, int] = {}

    for idx, row in no_em_df.iterrows():
        web = row.get("Liên Hệ", "")
        dom, reason = extract_clean_business_domain(web)
        if not dom:
            if reason.startswith("PLATFORM:"):
                platform_filtered[reason.replace("PLATFORM:", "")] += 1
            continue
        if dom in existing_corp_domains or dom in blocked_domains or f"{top_prefix}@{dom}" in blocked_emails:
            already_has_domain_cnt += 1
            continue
        if dom not in candidate_rows_by_domain:
            candidate_rows_by_domain[dom] = idx

    print(f"[*] Da loc bo {sum(platform_filtered.values())} dong chua domain nen tang/MXH/danh ba ({len(platform_filtered)} nen tang):")
    for pdm, c in platform_filtered.most_common():
        print(f"    - {pdm:<25s}: {c} dong")
    print(f"[*] Bo qua {already_has_domain_cnt} dong trung domain da co email/bi chan Tracker.")
    print(f"[*] So domain doanh nghiep rieng can kiem tra MX & doan: {len(candidate_rows_by_domain)}")

    # 3. Verify DNS MX records
    valid_mx_domains: set[str] = set()
    no_mx_domains: list[str] = []
    if args.skip_mx:
        valid_mx_domains = set(candidate_rows_by_domain.keys())
    else:
        print("\n[*] Dang kiem tra ban ghi DNS MX cho cac domain doanh nghiep...", flush=True)
        with ThreadPoolExecutor(max_workers=16) as ex:
            futs = {ex.submit(check_mx_record, dom): dom for dom in candidate_rows_by_domain}
            for fut in as_completed(futs):
                dom = futs[fut]
                if fut.result():
                    valid_mx_domains.add(dom)
                else:
                    no_mx_domains.append(dom)
        print(f"    -> Co MX hop le (gui duoc): {len(valid_mx_domains)} | Khong co MX (loai bo tranh bounce): {len(no_mx_domains)}")

    # 4. Populate guessed emails on verified-MX unique domains
    guessed_records: list[dict] = []
    for dom, orig_idx in candidate_rows_by_domain.items():
        if dom not in valid_mx_domains:
            continue
        guessed_em = f"{top_prefix}@{dom}"
        if guessed_em in existing_emails:
            continue
        df.at[orig_idx, "Email"] = guessed_em
        df.at[orig_idx, "Liên Hệ mail"] = f"mailto:{guessed_em} [guessed-mx]"
        df.at[orig_idx, "Check gửi"] = "Chưa gửi"
        guessed_records.append(df.loc[orig_idx].to_dict())

    # Final dedup pass & sort (orig emails -> guessed emails -> without email)
    df, post_dups = deduplicate_2col_df(df)
    df.loc[df["Email"] == "", "Check gửi"] = ""
    df.loc[df["Email"] == "", "Liên Hệ mail"] = ""

    orig_mask = (df["Email"] != "") & (~df["Liên Hệ mail"].str.contains(r"\[guessed-mx\]", na=False))
    guess_mask = (df["Email"] != "") & (df["Liên Hệ mail"].str.contains(r"\[guessed-mx\]", na=False))
    empty_mask = df["Email"] == ""

    df_sorted = pd.concat([df[orig_mask], df[guess_mask], df[empty_mask]], ignore_index=True)
    df_sorted["No."] = range(1, len(df_sorted) + 1)
    df_sorted = df_sorted[COLUMNS_20]

    # Save & sync primary 2COL (and 1ENR in archive folders)
    for folder in (ROOT_DIR, ARCHIVE_DIR, CSDL_DIR, FORMATTED_DIR):
        folder.mkdir(parents=True, exist_ok=True)
        df_sorted.to_csv(folder / COL2_NAME, index=False, encoding="utf-8-sig")
        if folder != ROOT_DIR:
            df_sorted.to_csv(folder / ENR1_NAME, index=False, encoding="utf-8-sig")
    if (ROOT_DIR / ENR1_NAME).exists():
        df_sorted.to_csv(ROOT_DIR / ENR1_NAME, index=False, encoding="utf-8-sig")

    if args.export_ready:
        df_ready = df_sorted[df_sorted["Email"] != ""].drop_duplicates(subset=["Email"], keep="first").copy()
        df_ready["No."] = range(1, len(df_ready) + 1)
        df_guessed_only = pd.DataFrame(guessed_records, columns=COLUMNS_20)
        if not df_guessed_only.empty:
            df_guessed_only["No."] = range(1, len(df_guessed_only) + 1)
        for folder in (ROOT_DIR, ARCHIVE_DIR, CSDL_DIR, FORMATTED_DIR):
            df_ready.to_csv(folder / READY_NAME, index=False, encoding="utf-8-sig")
        df_guessed_only.to_csv(ARCHIVE_DIR / GUESSED_ONLY_NAME, index=False, encoding="utf-8-sig")
        df_guessed_only.to_csv(ROOT_DIR / GUESSED_ONLY_NAME, index=False, encoding="utf-8-sig")

    total_with_em = int((df_sorted["Email"] != "").sum())
    print("\n" + "=" * 80)
    print("  HOAN TAT LOC TRUNG & DOAN EMAIL DOMAIN (BG_CLEN_GMAP)")
    print(f"  - Tong dong ban dau         : {before_total:,}")
    print(f"  - Tong dong sau loc trung   : {len(df_sorted):,} (khong con trung lap)")
    print(f"  - Email that                : {orig_mask.sum():,} dong")
    print(f"  - Email doan moi (co MX)    : +{guess_mask.sum():,} ({top_prefix}@<domain>)")
    print(f"  - Tong dong co Email        : {total_with_em:,} / {len(df_sorted):,} (100% email duy nhat)")
    print(f"  - File chinh 2COL (root)    : {ROOT_DIR / COL2_NAME}")
    print("=" * 80)


if __name__ == "__main__":
    main()

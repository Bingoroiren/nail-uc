# -*- coding: utf-8 -*-
"""
Compare LT_TRNS_GMAP_2COL.csv against LT_TRNS_INLT_ONLY_EMAILS_READY.csv
to extract ONLY brand-new unique companies/emails not yet uploaded to Google Sheets.
"""

import csv
import re
import shutil
import unicodedata
from pathlib import Path
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
ARCHIVE_DIR = ROOT_DIR / "archive" / "lt_lithuania"
CSDL_DIR = ROOT_DIR / "csdl_mlt"

FILE_GMAP = ROOT_DIR / "LT_TRNS_GMAP_2COL.csv"
FILE_INLT_READY = ROOT_DIR / "LT_TRNS_INLT_ONLY_EMAILS_READY.csv"
FILE_TRACKER = ROOT_DIR / "Mail Tracker - mail.csv"
OUT_FILENAME = "LT_TRNS_GMAP_NEW_APPEND_READY.csv"
OUT_ROOT = ROOT_DIR / OUT_FILENAME

PERMANENT_BLACKLIST = ("scandi standard", "scandi-standard", "scandi standart", "biliarta", "daigre", "daigrė")
FREE_WEBMAILS = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "inbox.lt", "one.lt", "zebra.lt", "takas.lt", "mail.ru", "yandex.ru"}
EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}")


def norm_name(s: str) -> str:
    if not s:
        return ""
    n = unicodedata.normalize("NFKD", str(s)).lower()
    n = "".join(c for c in n if not unicodedata.combining(c))
    n = re.sub(r"\b(uab|mb|ab|vsi|ii|tub|kub)\b", " ", n)
    return " ".join(re.sub(r"[^a-z0-9]", " ", n).split())


def is_blacklisted(name: str) -> bool:
    if not name:
        return False
    n = unicodedata.normalize("NFKD", str(name)).lower()
    n = "".join(c for c in n if not unicodedata.combining(c))
    return any(b in n for b in PERMANENT_BLACKLIST)


def clean_phone(p: str) -> str:
    s = str(p or "").strip()
    if not s or s.lower() == "nan":
        return ""
    return f"'{s}" if not s.startswith("'") else s


def load_tracker_blocks():
    ems, doms = set(), set()
    if not FILE_TRACKER.exists():
        return ems, doms
    with open(FILE_TRACKER, "r", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            txt = " ".join([r.get("Người gửi", ""), r.get("Subject", ""), r.get("Nội dung", ""), r.get("Note", "")]).lower()
            for em in EMAIL_RE.findall(txt):
                em = em.lower()
                if any(own in em for own in ("glcquocte", "workforce.asia", "mobilityworks.asia", "vietnammanpower.asia")):
                    continue
                ems.add(em)
                d = em.split("@", 1)[1]
                if d not in FREE_WEBMAILS:
                    doms.add(d)
    return ems, doms


def main():
    df_gmap = pd.read_csv(FILE_GMAP, encoding="utf-8-sig", dtype=str).fillna("")
    df_inlt = pd.read_csv(FILE_INLT_READY, encoding="utf-8-sig", dtype=str).fillna("")
    tracker_ems, tracker_doms = load_tracker_blocks()

    gmap_em = df_gmap[df_gmap["Email"].str.strip() != ""].copy()
    inlt_em = df_inlt[df_inlt["Email"].str.strip() != ""].copy()

    inlt_emails = set(inlt_em["Email"].str.strip().str.lower())
    inlt_raw_names = set(inlt_em["Công ty"].str.strip().str.lower()) - {""}
    inlt_norm_names = set(inlt_em["Công ty"].apply(norm_name)) - {""}

    new_rows = []
    seen_new_emails = set()
    seen_new_names = set()
    stats = {"by_name": 0, "by_email": 0, "dup_internal": 0, "tracker": 0, "blacklist": 0}

    for _, r in gmap_em.iterrows():
        comp = r["Công ty"].strip()
        em = r["Email"].strip().lower()
        if is_blacklisted(comp):
            stats["blacklist"] += 1
            continue
        dom = em.split("@", 1)[1] if "@" in em else ""
        if em in tracker_ems or (dom and dom not in FREE_WEBMAILS and dom in tracker_doms):
            stats["tracker"] += 1
            continue

        c_raw = comp.lower()
        c_norm = norm_name(comp)
        if c_raw in inlt_raw_names or (c_norm and c_norm in inlt_norm_names):
            stats["by_name"] += 1
            continue
        if em in inlt_emails:
            stats["by_email"] += 1
            continue
        if em in seen_new_emails or (c_norm and c_norm in seen_new_names):
            stats["dup_internal"] += 1
            continue

        seen_new_emails.add(em)
        if c_norm:
            seen_new_names.add(c_norm)
        row_dict = r.to_dict()
        row_dict["SĐT"] = clean_phone(row_dict.get("SĐT", ""))
        row_dict["Email"] = em
        row_dict["Check gửi"] = "Chưa gửi"
        new_rows.append(row_dict)

    cols = df_inlt.columns.tolist()
    df_out = pd.DataFrame(new_rows, columns=cols)
    df_out["No."] = range(1, len(df_out) + 1)

    df_out.to_csv(OUT_ROOT, index=False, encoding="utf-8-sig")
    for folder in (ARCHIVE_DIR, CSDL_DIR):
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(OUT_ROOT, folder / OUT_FILENAME)

    print("=" * 75)
    print(f"  GMAP 2COL tong co Email          : {len(gmap_em):,}")
    print(f"  INLT READY da day len GoogleSheet: {len(inlt_em):,}")
    print(f"  Loai trung ten cong ty voi INLT  : {stats['by_name']:,}")
    print(f"  Loai trung Email voi INLT        : {stats['by_email']:,}")
    print(f"  Loai trung noi bo trong phan moi : {stats['dup_internal']:,}")
    print(f"  Loai trung Mail Tracker / BL     : {stats['tracker'] + stats['blacklist']:,}")
    print(f"  ==> CON LAI DE BO SUNG THEM      : {len(df_out):,} cong ty moi hoan toan")
    print(f"  File xuat ra                     : {OUT_ROOT}")
    print("=" * 75)


if __name__ == "__main__":
    main()

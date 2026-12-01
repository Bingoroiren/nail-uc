# -*- coding: utf-8 -*-
import sys
import re
import unicodedata
import pandas as pd
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

ROOT_DIR = Path(__file__).resolve().parent.parent

# 1. Load Mail Tracker
file_tracker = ROOT_DIR / "Mail Tracker - mail.csv"
df_tr = pd.read_csv(file_tracker, dtype=str).fillna("")

tracker_emails = set()
tracker_senders = set()
for idx, r in df_tr.iterrows():
    sender = str(r.get("Người gửi", "")).strip().lower()
    if sender and "@" in sender:
        tracker_senders.add(sender)
    row_text = " ".join(r.values).lower()
    for em in re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", row_text):
        if not any(k in em for k in ["glcquocte", "workforce.asia", "mobilityworks.asia", "vietnammanpower.asia", "workbridge.asia"]):
            tracker_emails.add(em)

print(f"[*] Total rows in Mail Tracker - mail.csv: {len(df_tr)}")
print(f"[*] Total unique sender emails: {len(tracker_senders)}")
print(f"[*] Total unique client emails found anywhere in Tracker rows: {len(tracker_emails)}")

# 2. Check LT_FOOD files
food_files = [
    "LT_FOOD_INLT_2COL.csv",
    "LT_FOOD_GMAP_2COL.csv",
    "(xong 10_30) LT_FOOD_WEBS.xlsx",
]

for fname in food_files:
    p = ROOT_DIR / fname
    if not p.exists():
        continue
    if fname.endswith(".xlsx"):
        df_food = pd.read_excel(p).fillna("")
    else:
        df_food = pd.read_csv(p, dtype=str).fillna("")

    food_emails = set()
    email_to_row = {}
    for idx, r in df_food.iterrows():
        em = str(r.get("Email", "")).strip().lower()
        if em and "@" in em:
            food_emails.add(em)
            if em not in email_to_row:
                email_to_row[em] = (r.get("No.", str(idx + 1)), r.get("Công ty", ""))

    print(f"\n=======================================================")
    print(f"TỆP: {fname} (Tổng: {len(df_food)} dòng | Có Email: {len(food_emails)})")
    print(f"=======================================================")

    # Exact matches with sender
    sender_matches = food_emails & tracker_senders
    print(f"1. Khớp CHÍNH XÁC với cột 'Người gửi' của Mail Tracker: {len(sender_matches)}")
    for m in sender_matches:
        print(f"   -> [Row {email_to_row[m][0]}] {email_to_row[m][1]} | Email: {m}")

    # Matches with any email anywhere in tracker
    all_tracker_matches = food_emails & tracker_emails
    print(f"2. Khớp với BẤT KỲ Email nào trong Mail Tracker: {len(all_tracker_matches)}")
    for m in all_tracker_matches:
        print(f"   -> [Row {email_to_row[m][0]}] {email_to_row[m][1]} | Email: {m}")

    # Domain matches
    tr_domains = {e.split("@")[-1] for e in tracker_emails if "@" in e and e.split("@")[-1] not in {
        "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "inbox.lt", "inbox.lv", "seznam.cz"
    }}
    dom_matches = []
    for em in food_emails:
        d = em.split("@")[-1]
        if d in tr_domains:
            dom_matches.append((email_to_row[em][0], email_to_row[em][1], em, d))
    print(f"3. Khớp Domain doanh nghiệp trong Mail Tracker: {len(dom_matches)}")
    for dm in dom_matches:
        print(f"   -> [Row {dm[0]}] {dm[1]} | Email: {dm[2]} | Domain: @{dm[3]}")

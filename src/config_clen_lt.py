# -*- coding: utf-8 -*-
"""
CAU HINH CHIEN DICH CAO GOOGLE MAPS: DICH VU VE SINH LITVA (LT_CLEN_GMAP)
=========================================================================
Thi truong: Lithuania (LT)
Nganh nghe: Dich vu ve sinh nha cua, giat tham, giat ghe sofa, lau kinh, ve sinh van phong
Quy chuan dat ten 17 ky tu (Rule 10): LT_CLEN_GMAP_0RAW.csv
"""

import os

# 6 tu khoa tieng Litva do nguoi dung cung cap
KEYWORDS = [
    "Namų valymo paslaugos",
    "Kilimų valymo paslaugos",
    "Valytojai",
    "Valymo paslaugų teikėjas",
    "Apmušalų valymo paslaugos",
    "Langų valymo paslaugų teikėjas",
]

ALLOWED_CATEGORY_TERMS = (
    "valym", "švar", "svar", "kilim", "apmuš", "apmus", "baldų val",
    "baldu val", "langų", "langu", "chemini", "buitin", "namų", "patalp",
    "clean", "cleaner", "janitorial", "maid", "housekeeping",
    "carpet", "upholstery", "window", "pressure wash", "gutter", "chimney",
    "sanitation", "facility", "property maintenance", "dry cleaner", "laundry",
)

EXCLUDED_CATEGORY_TERMS = (
    "restoranas", "restaurant", "kavinė", "kavine", "cafe",
    "viešbutis", "viesbutis", "hotel", "prekybos centras", "supermarket",
    "vaistinė", "vaistine", "pharmacy", "bankas", "bank",
    "ligoninė", "ligonine", "hospital", "mokykla", "school",
    "autoservisas", "auto repair",
)

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_CSV = os.path.join(ROOT_DIR, "data", "raw", "LT_CLEN_GMAP_0RAW.csv")
ARCHIVE_RAW_CSV = os.path.join(ROOT_DIR, "archive", "lt_lithuania", "LT_CLEN_GMAP_0RAW.csv")

# Bat buoc headless=False theo Rule 4
HEADLESS = False
SLOW_MO = 5
TIMEOUT = 60000

SELECTORS = {
    "results_container": 'div[role="feed"]',
    "listing_link": 'a.hfpxzc',
    "business_name": 'h1.DUwDvf',
    "website": 'a[data-item-id="authority"]',
    "phone": 'button[data-item-id^="phone:tel:"]',
    "address": 'button[data-item-id^="address"]',
    "rating": 'div.F7nice span[aria-hidden="true"]',
    "reviews_count": 'div.F7nice span[aria-label*="reviews"], div.F7nice span[aria-label*="atsiliep"]',
    "category": 'button.DkEaCc, button.DkEaL, button[jsaction*="category"], [jsaction*="category"]',
}

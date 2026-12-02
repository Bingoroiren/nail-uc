# -*- coding: utf-8 -*-
"""
CẤU HÌNH CHIẾN DỊCH CÀO GOOGLE MAPS: DỊCH VỤ VỆ SINH LATVIA (LV_CLEN_GMAP)
===========================================================================
Thị trường: Latvia (LV)
Ngành nghề: Dịch vụ vệ sinh, dọn nhà, vệ sinh nội thất/sofa, lau kính, giặt thảm
Quy chuẩn đặt tên 17 ký tự (Rule 10): LV_CLEN_GMAP_0RAW.csv
"""

import os

# 6 từ khóa tiếng Latvia do người dùng cung cấp
KEYWORDS = [
    "Mājokļa uzkopšanas uzņēmums",
    "Uzkopšanas pakalpojumi",
    "Mīksto mēbeļu tīrīšanas uzņēmums",
    "Telpu uzkopšana",
    "Paklāju tīrīšanas uzņēmums",
    "Logu tīrīšana",
]

ALLOWED_CATEGORY_TERMS = (
    "uzkop", "tīrī", "tirisan", "mēbeļ", "paklāj", "logu", "ķīmisk",
    "mazgā", "apkop", "saimniec", "namu", "ēku", "fasāžu",
    "cleaning", "cleaner", "janitorial", "maid", "housekeeping",
    "carpet", "upholstery", "window", "chimney", "gutter", "pressure wash",
    "sanitation", "facility", "property maintenance", "dry cleaner", "laundry",
)

EXCLUDED_CATEGORY_TERMS = (
    "restorāns", "restaurant", "kafejnīca", "cafe", "viesnīca", "hotel",
    "lielveikals", "supermarket", "aptieka", "pharmacy", "banka", "bank",
    "slimnīca", "hospital", "skola", "school", "autoserviss", "auto repair",
)

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_CSV = os.path.join(ROOT_DIR, "data", "raw", "LV_CLEN_GMAP_0RAW.csv")
ARCHIVE_RAW_CSV = os.path.join(ROOT_DIR, "archive", "lv_latvia", "LV_CLEN_GMAP_0RAW.csv")
ROOT_OUTPUT_CSV = os.path.join(ROOT_DIR, "LV_CLEN_GMAP_0RAW.csv")

# Bắt buộc headless=False theo Rule 4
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
    "reviews_count": 'div.F7nice span[aria-label*="reviews"], div.F7nice span[aria-label*="atsauksm"]',
    "category": 'button.DkEaCc, button.DkEaL, button[jsaction*="category"], [jsaction*="category"]',
}

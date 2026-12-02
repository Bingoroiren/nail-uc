# -*- coding: utf-8 -*-
"""
CẤU HÌNH CHIẾN DỊCH CÀO GOOGLE MAPS: DỊCH VỤ VỆ SINH BULGARIA (BG_CLEN_GMAP)
=============================================================================
Thị trường: Bulgaria (BG)
Ngành nghề: Dịch vụ vệ sinh, dọn nhà, giặt thảm, lau kính, thông ống khói
Quy chuẩn đặt tên 17 ký tự (Rule 10): BG_CLEN_GMAP_0RAW.csv
"""

import os

# 6 từ khóa tiếng Bulgaria do người dùng cung cấp
KEYWORDS = [
    "Почистващи услуги",
    "Почистване на дома",
    "Фирма за почистване",
    "Чистене на комини",
    "Фирма за почистване на килими",
    "Почистване на прозорци",
]

# Danh mục hợp lệ (tiếng Bulgaria + tiếng Anh trên Google Maps)
ALLOWED_CATEGORY_TERMS = [
    # Bulgarian
    "почиства", "чистене", "комин", "килим", "прозорц", "домоуправ",
    "хигиен", "пране", "химическо", "сград", "поддръжк", "фасилити",
    # English
    "cleaning", "cleaner", "janitorial", "maid", "housekeeping",
    "carpet", "upholstery", "window", "chimney", "gutter", "pressure wash",
    "sanitation", "facility", "property maintenance", "laundry", "dry cleaner",
    "pest control", "building maintenance",
]

# Loại trừ rõ các ngành không liên quan (siêu thị, nhà hàng, bán thiết bị đơn thuần...)
EXCLUDED_CATEGORY_TERMS = [
    "restaurant", "ресторант", "cafe", "кафене", "hotel", "хотел",
    "supermarket", "супермаркет", "pharmacy", "аптека", "bank", "банка",
    "hospital", "болница", "school", "училище", "auto repair", "автосервиз",
]

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_CSV = os.path.join(ROOT_DIR, "data", "raw", "BG_CLEN_GMAP_0RAW.csv")
ARCHIVE_RAW_CSV = os.path.join(ROOT_DIR, "archive", "bg_bulgaria", "BG_CLEN_GMAP_0RAW.csv")
ROOT_OUTPUT_CSV = os.path.join(ROOT_DIR, "BG_CLEN_GMAP_0RAW.csv")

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
    "reviews_count": 'div.F7nice span[aria-label*="reviews"], div.F7nice span[aria-label*="отзива"]',
    "category": 'button.DkEaCc, button.DkEaL, button[jsaction*="category"], [jsaction*="category"]',
}

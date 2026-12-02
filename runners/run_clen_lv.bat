@echo off
title Google Maps Scraper - Latvia Cleaning Services (LV_CLEN_GMAP)
cd /d "%~dp0\.."

echo ==============================================================================
echo   GOOGLE MAPS SCRAPER - LATVIA CLEANING SERVICES (LV_CLEN_GMAP)
echo   Keywords : 6 Latvian cleaning queries across locations_lv.py
echo   Mode     : Visual Chrome (headless=False, 1280x800) + Incremental Auto-Save
echo ==============================================================================
echo.

set "PYTHON_EXE=.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE=python"
)

echo [1/3] Starting Playwright Google Maps Scraper...
"%PYTHON_EXE%" src\scraper_clen_lv.py %*

echo.
echo [2/3] Crawling official websites for B2B emails (Priority 10 LV/EN)...
"%PYTHON_EXE%" crawlmail\preprocess_csv_clen_lv.py

echo.
echo [3/3] Formatting 20-col Cold Mail CSV and syncing folders...
"%PYTHON_EXE%" formatters\format_clen_lv_emails.py

echo.
echo ==============================================================================
echo   COMPLETED LATVIA CLEANING SERVICES PIPELINE!
echo   Outputs: LV_CLEN_GMAP_0RAW.csv, LV_CLEN_GMAP_1ENR.csv, LV_CLEN_GMAP_2COL.csv
echo            LV_CLEN_GMAP_ONLY_EMAILS_READY.csv
echo ==============================================================================
pause

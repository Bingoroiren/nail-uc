@echo off
title Google Maps Scraper - Bulgaria Cleaning Services (BG_CLEN_GMAP)
cd /d "%~dp0\.."

echo ==============================================================================
echo   GOOGLE MAPS SCRAPER - BULGARIA CLEANING SERVICES (BG_CLEN_GMAP)
echo   Keywords : 6 Bulgarian cleaning queries across 50 BG locations (28 Oblasts)
echo   Mode     : Visual Chrome (headless=False, 1280x800) + Incremental Auto-Save
echo ==============================================================================
echo.

set "PYTHON_EXE=.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE=python"
)

echo [1/3] Starting Playwright Google Maps Scraper...
"%PYTHON_EXE%" src\scraper_clen_bg.py %*

echo.
echo [2/3] Crawling official websites for B2B emails (Priority 10 BG/EN)...
"%PYTHON_EXE%" crawlmail\preprocess_csv_clen_bg.py

echo.
echo [3/3] Formatting 20-col Cold Mail CSV and syncing folders...
"%PYTHON_EXE%" formatters\format_clen_bg_emails.py

echo.
echo ==============================================================================
echo   COMPLETED BULGARIA CLEANING SERVICES PIPELINE!
echo   Outputs: BG_CLEN_GMAP_0RAW.csv, BG_CLEN_GMAP_1ENR.csv, BG_CLEN_GMAP_2COL.csv
echo            BG_CLEN_GMAP_ONLY_EMAILS_READY.csv
echo ==============================================================================
pause

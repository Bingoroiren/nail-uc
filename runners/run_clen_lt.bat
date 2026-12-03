@echo off
title Google Maps Scraper - Lithuania Cleaning Services (LT_CLEN_GMAP)
cd /d "%~dp0\.."

echo ==============================================================================
echo   GOOGLE MAPS SCRAPER - LITHUANIA CLEANING SERVICES (LT_CLEN_GMAP)
echo   Keywords : 6 Lithuanian cleaning queries across locations_lt.py
echo   Mode     : Visual Chrome (headless=False, 1280x800) + Incremental Auto-Save
echo ==============================================================================
echo.

set "PYTHON_EXE=.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE=python"
)

echo [1/3] Starting Playwright Google Maps Scraper...
"%PYTHON_EXE%" src\scraper_clen_lt.py %*

echo.
echo [2/3] Crawling official websites for B2B emails (Priority 10 LT/EN)...
"%PYTHON_EXE%" crawlmail\preprocess_csv_clen_lt.py

echo.
echo [3/3] Formatting 20-col Cold Mail CSV and syncing folders...
"%PYTHON_EXE%" formatters\format_clen_lt_emails.py

echo.
echo ==============================================================================
echo   COMPLETED LITHUANIA CLEANING SERVICES PIPELINE!
echo   Main Output: LT_CLEN_GMAP_2COL.csv (root, archive/lt_lithuania, csdl_mlt)
echo ==============================================================================
pause

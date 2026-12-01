@echo off
title DnB Bulgaria Scraper - Services to Buildings and Dwellings
cd /d "%~dp0\.."

echo ==============================================================================
echo DNB.COM SCRAPER - BULGARIA SERVICES TO BUILDINGS AND DWELLINGS (BG_CLEN_DNBB)
echo Target  : https://www.dnb.com/business-directory/bg/services_to_buildings_and_dwellings/companies
echo Outputs : BG_CLEN_DNBB_2COL.csv (root + archive/bg_bulgaria + csdl_mlt)
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" src\scraper_bg_clen_dnb.py %*
) else (
    python src\scraper_bg_clen_dnb.py %*
)

echo.
pause

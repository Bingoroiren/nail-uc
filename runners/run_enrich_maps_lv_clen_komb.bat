@echo off
title Google Maps Enrichment - Latvia NACE 81 Cleaning Services (LV_CLEN_KOMB)
cd /d "%~dp0\.."

echo ==============================================================================
echo GOOGLE MAPS AND B2B EMAIL ENRICHMENT - LATVIA NACE 81 CLEANING SERVICES
echo Input   : LV_CLEN_KOMB_1ENR.csv (3,136 companies, skips 80 already with email)
echo Browser : Visual Chrome (headless=False, 1280x800, Riga LV geolocation)
echo Outputs : LV_CLEN_KOMB_1ENR.csv, LV_CLEN_KOMB_2COL.csv, ONLY_EMAILS_READY.csv
echo Cache   : crawlmail\cache_enrich_maps_lv_clen_komb.json (100 percent resume)
echo Rules   : UTF-8 BOM, Phone '+371, Single Best B2B Email, Blacklist Excluded
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -u crawlmail\enrich_maps_lv_clen_komb.py %*
) else (
    python -u crawlmail\enrich_maps_lv_clen_komb.py %*
)

echo.
echo ==============================================================================
echo Enrichment finished or paused safely.
echo Files updated in root, csdl_mlt\, and archive\lv_latvia\
echo ==============================================================================
pause

@echo off
title Google Maps Enrichment - Lithuania Road Transport (LT_TRNS_GMAP)
cd /d "%~dp0\.."

echo ==============================================================================
echo GOOGLE MAPS ENRICHMENT - LITHUANIA ROAD TRANSPORT (LT_TRNS_GMAP)
echo Target  : LT_TRNS_INLT_2COL.csv (8,477 companies)
echo Features: Smart and Strict Name Matching, Google Maps Phone and Web Extraction
echo           Priority 10 Website Email Crawler, Incremental Auto-Save and Cache
echo Outputs : LT_TRNS_GMAP_1ENR.csv, LT_TRNS_GMAP_2COL.csv, LT_TRNS_GMAP_ONLY_EMAILS_READY.csv
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" crawlmail\enrich_maps_lt_trns.py %*
) else (
    python crawlmail\enrich_maps_lt_trns.py %*
)

echo.
pause

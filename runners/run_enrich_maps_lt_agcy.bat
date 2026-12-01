@echo off
rem Launcher for Google Maps Data Enrichment - Lithuanian Employment Activities (NACE 78)
rem Target : LT_AGCY_INLT_2COL.csv
rem Outputs: LT_AGCY_GMAP_1ENR.csv, LT_AGCY_GMAP_2COL.csv, LT_AGCY_GMAP_ONLY_EMAILS_READY.csv
cd /d "%~dp0\.."

echo ==============================================================================
echo GOOGLE MAPS ENRICHMENT - LITHUANIAN EMPLOYMENT ACTIVITIES (LT_AGCY_GMAP)
echo Target  : LT_AGCY_INLT_2COL.csv (947 companies)
echo Features: Smart and Strict Name Matching, Google Maps Phone and Web Extraction
echo           B2B Recruitment Email Crawler, Incremental Auto-Save and Checkpoint
echo Outputs : LT_AGCY_GMAP_1ENR.csv, LT_AGCY_GMAP_2COL.csv, LT_AGCY_GMAP_ONLY_EMAILS_READY.csv
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" crawlmail\enrich_maps_lt_agcy.py %*
) else (
    python crawlmail\enrich_maps_lt_agcy.py %*
)

echo.
pause

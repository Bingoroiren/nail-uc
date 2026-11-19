@echo off
rem Launcher for Google Maps Enrichment - Lithuanian Forestry (LT_FORE_GMAP)
rem Target: LT_FORE_INLT_2COL.csv (1,591 companies)
rem Outputs: LT_FORE_GMAP_1ENR.csv, LT_FORE_GMAP_2COL.csv, LT_FORE_GMAP_ONLY_EMAILS_READY.csv
cd /d "%~dp0\.."

echo ==============================================================================
echo GOOGLE MAPS ENRICHMENT - LITHUANIAN FORESTRY (LT_FORE_GMAP)
echo Target  : LT_FORE_INLT_2COL.csv (1,591 companies)
echo Browser : Visual mode (1280x800) with Smart and Strict Name Matching
echo Incremental auto-save and Checkpoint cache JSON
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" crawlmail\enrich_maps_lt_fore.py %*
) else (
    python crawlmail\enrich_maps_lt_fore.py %*
)

echo.
pause

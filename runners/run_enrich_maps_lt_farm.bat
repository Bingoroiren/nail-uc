@echo off
rem Launcher for Google Maps Enrichment - Lithuanian Agriculture (LT_FARM_GMAP)
rem Target: LT_FARM_INLT_2COL.csv (2,458 companies)
rem Outputs: LT_FARM_GMAP_1ENR.csv, LT_FARM_GMAP_2COL.csv, LT_FARM_GMAP_ONLY_EMAILS_READY.csv
cd /d "%~dp0\.."

echo ==============================================================================
echo GOOGLE MAPS ENRICHMENT - LITHUANIAN AGRICULTURE (LT_FARM_GMAP)
echo Target  : LT_FARM_INLT_2COL.csv (2,458 companies)
echo Browser : Visual mode (1280x800) with Smart and Strict Name Matching
echo Incremental auto-save and Checkpoint cache JSON
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" crawlmail\enrich_maps_lt_farm.py %*
) else (
    python crawlmail\enrich_maps_lt_farm.py %*
)

echo.
pause

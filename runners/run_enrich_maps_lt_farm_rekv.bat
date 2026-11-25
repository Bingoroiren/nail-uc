@echo off
rem Launcher for Google Maps Enrichment - Lithuanian Agriculture Rekvizitai (LT_FARM_REKV)
rem Target: LT_FARM_REKV_2COL.csv (1,743 companies)
rem Outputs: LT_FARM_REKV_1ENR.csv, LT_FARM_REKV_2COL.csv, LT_FARM_REKV_ONLY_EMAILS_READY.csv
cd /d "%~dp0\.."

echo ==============================================================================
echo GOOGLE MAPS ENRICHMENT - LITHUANIAN AGRICULTURE REKVIZITAI (LT_FARM_REKV)
echo Target  : LT_FARM_REKV_2COL.csv (1,743 companies)
echo Browser : Visual mode (1280x800) with Smart and Strict Name Matching
echo Incremental auto-save and Checkpoint cache JSON
echo Outputs  : LT_FARM_REKV_1ENR.csv, LT_FARM_REKV_2COL.csv, LT_FARM_REKV_ONLY_EMAILS_READY.csv
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" crawlmail\enrich_maps_lt_farm_rekv.py %*
) else (
    python crawlmail\enrich_maps_lt_farm_rekv.py %*
)

echo.
pause

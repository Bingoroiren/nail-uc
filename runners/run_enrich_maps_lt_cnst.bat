@echo off
rem Launcher for Google Maps Enrichment - Lithuanian Specialised Construction (LT_CNST_GMAP)
rem Target: LT_CNST_INLT_2COL.csv
rem Outputs: LT_CNST_GMAP_1ENR.csv, LT_CNST_GMAP_2COL.csv, LT_CNST_GMAP_ONLY_EMAILS_READY.csv
cd /d "%~dp0\.."

echo ==============================================================================
echo GOOGLE MAPS ENRICHMENT - LITHUANIAN SPECIALISED CONSTRUCTION (LT_CNST_GMAP)
echo Target  : LT_CNST_INLT_2COL.csv (or LT_CNST_LTOR_2COL.csv)
echo Browser : Visual mode (1280x800) with Smart and Strict Name Matching
echo Incremental auto-save and Checkpoint cache JSON
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" crawlmail\enrich_maps_lt_cnst.py %*
) else (
    python crawlmail\enrich_maps_lt_cnst.py %*
)

echo.
pause

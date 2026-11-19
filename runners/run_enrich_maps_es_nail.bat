@echo off
rem Launcher for Google Maps Enrichment - Spanish Nail Salons (ES_NAIL_NFLD)
rem Target: Enrich phone numbers, websites and B2B emails for salons missing email
rem Outputs: ES_NAIL_NFLD_1ENR.csv, ES_NAIL_NFLD_2COL.csv, ES_NAIL_NFLD_ONLY_EMAILS_READY.csv
cd /d "%~dp0\.."

echo ==============================================================================
echo GOOGLE MAPS ENRICHMENT - SPANISH NAIL SALONS (ES_NAIL_NFLD)
echo Target  : ES_NAIL_NFLD_2COL.csv (Over 12,000 salons across Spain)
echo Browser : Visual mode (1280x800) with Smart and Strict Name Matching
echo Incremental auto-save and Checkpoint cache JSON
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" crawlmail\enrich_maps_es_nail.py %*
) else (
    python crawlmail\enrich_maps_es_nail.py %*
)

echo.
pause

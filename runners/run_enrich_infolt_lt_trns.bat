@echo off
title Info.lt Enrichment - Lithuania Transport (LT_TRNS_INLT)
cd /d "%~dp0\.."

echo ==============================================================================
echo INFO.LT ENRICHMENT - LITHUANIA ROAD TRANSPORT (NACE 49.4 + 49.31 + 49.32 + 49.39)
echo Target  : csdl_mlt\LT_TRNS_LTOR_0RAW.csv (8,477 companies)
echo Method  : Native Google Chrome CDP (Port 9222) - Bypasses Cloudflare
echo Outputs : LT_TRNS_INLT_1ENR.csv, LT_TRNS_INLT_2COL.csv, LT_TRNS_INLT_ONLY_EMAILS_READY.csv
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" crawlmail\enrich_infolt_lt_trns.py %*
) else (
    python crawlmail\enrich_infolt_lt_trns.py %*
)

echo.
pause

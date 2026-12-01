@echo off
rem Launcher for Info.lt Data Enrichment - Lithuanian Employment Activities (LT_AGCY_INLT)
rem Uses active Google Chrome session on port 9222 (100% bypass Cloudflare 403)
rem Outputs: LT_AGCY_INLT_1ENR.csv, LT_AGCY_INLT_2COL.csv, LT_AGCY_INLT_ONLY_EMAILS_READY.csv
cd /d "%~dp0\.."

echo ==============================================================================
echo INFO.LT ENRICHMENT - LITHUANIAN EMPLOYMENT ACTIVITIES (LT_AGCY_INLT)
echo Target  : LT_AGCY_LTOR_0RAW.csv (947 companies)
echo Method  : Native Google Chrome CDP (Port 9222) - Bypasses Cloudflare 100%%
echo Outputs : LT_AGCY_INLT_1ENR.csv and LT_AGCY_INLT_2COL.csv
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" crawlmail\enrich_infolt_lt_agcy.py %*
) else (
    python crawlmail\enrich_infolt_lt_agcy.py %*
)

echo.
pause

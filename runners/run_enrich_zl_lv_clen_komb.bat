@echo off
title ZL.lv Enrichment - Latvia NACE 81 Cleaning Services (LV_CLEN_KOMB)
cd /d "%~dp0\.."

echo ==============================================================================
echo ZL.LV ENRICHMENT - LATVIA NACE 81 CLEANING AND BUILDING SERVICES
echo Input   : LV_CLEN_KOMB_0RAW.csv (3,136 companies)
echo Source  : https://www.zl.lv/ (Reg_No search + Website Deep Email Crawl)
echo Outputs : LV_CLEN_KOMB_1ENR.csv, LV_CLEN_KOMB_2COL.csv, ONLY_EMAILS_READY.csv
echo Cache   : crawlmail\cache_enrich_zl_lv_clen_komb.json (100 percent resume)
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -u crawlmail\enrich_zl_lv_clen_komb.py --workers 5 %*
) else (
    python -u crawlmail\enrich_zl_lv_clen_komb.py --workers 5 %*
)

echo.
echo ==============================================================================
echo Enrichment finished or paused safely.
echo Files updated in root, csdl_mlt\, and archive\lv_latvia\
echo ==============================================================================
pause

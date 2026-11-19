@echo off
rem Launcher for NailsFeed Spanish Nail Salons Scraper (12,000+ Salons)
rem Target: https://nailsfeed.com/salones-cerca
rem Output: ES_NAIL_NFLD_0RAW.csv and ES_NAIL_NFLD_2COL.csv
cd /d "%~dp0\.."

echo ==============================================================================
echo NAILSFEED.COM SCRAPER - 12,000+ SPANISH NAIL SALONS (ES_NAIL_NFLD)
echo Target : https://nailsfeed.com/salones-cerca
echo Scope  : Over 12,000 nail and manicure salons across Spain (525+ pages)
echo Features: Multi-threaded JSON-LD + Website Crawler + Facebook Bio Crawler
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -u src\scraper_es_nail_nfld.py %*
) else (
    python -u src\scraper_es_nail_nfld.py %*
)

echo.
echo ==============================================================================
echo Scraping finished or checkpoint saved safely.
echo Output datasets generated:
echo   - ES_NAIL_NFLD_0RAW.csv (Raw catalog dataset)
echo   - ES_NAIL_NFLD_1ENR.csv (Enriched dataset)
echo   - ES_NAIL_NFLD_2COL.csv (Standard 20-col Cold Mail format)
echo   - ES_NAIL_NFLD_ONLY_EMAILS_READY.csv (100 percent email subset)
echo   - Synced to csdl_mlt\ and archive\es_spain\
echo ==============================================================================
pause

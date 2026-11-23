@echo off
rem Launcher for Rekvizitai.vz.lt Lithuanian Agriculture Services Scraper (LT_FARM_REKV)
rem Target: https://rekvizitai.vz.lt/en/companies/agriculture_services/1/?industry=100152491
rem Outputs: LT_FARM_REKV_0RAW.csv, LT_FARM_REKV_2COL.csv, LT_FARM_REKV_ONLY_EMAILS_READY.csv
cd /d "%~dp0\.."

echo ===============================================================================
echo   REKVIZITAI.VZ.LT SCRAPER - LITHUANIAN AGRICULTURE SERVICES (LT_FARM_REKV)
echo   Market   : Lithuania (LT)
echo   Industry : Agriculture Services (FARM)
echo   Source   : Rekvizitai.vz.lt (REKV)
echo   Browser  : Visual Google Chrome (1280x800) with Cloudflare clearance
echo   Outputs  : LT_FARM_REKV_0RAW.csv, LT_FARM_REKV_2COL.csv
echo   Sync to  : csdl_mlt/ and archive/lt_lithuania/
echo ===============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -u src\scraper_lt_farm_rekvizitai.py %*
) else (
    python -u src\scraper_lt_farm_rekvizitai.py %*
)

if errorlevel 1 goto RunFailed

echo.
echo ===============================================================================
echo [SUCCESS] Rekvizitai scraping and email enrichment completed successfully!
echo Files generated:
echo   - LT_FARM_REKV_0RAW.csv
echo   - LT_FARM_REKV_2COL.csv
echo   - LT_FARM_REKV_ONLY_EMAILS_READY.csv
echo   - csdl_mlt/LT_FARM_REKV_*.csv
echo   - archive/lt_lithuania/LT_FARM_REKV_*.csv
echo ===============================================================================
pause
exit /b 0

:RunFailed
echo.
echo [ERROR] Process stopped with errors. Check console output above.
pause
exit /b 1

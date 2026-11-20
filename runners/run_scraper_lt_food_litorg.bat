@echo off
rem Launcher for Litorg.cc Lithuanian Food and Beverages Manufacturing (NACE 10 and 11) Scraper
rem Target: https://litorg.cc/en/catalog/10/ (Food) and https://litorg.cc/en/catalog/11/ (Beverages)
rem Outputs: LT_FOOD_LTOR_0RAW.csv, LT_FOOD_LTOR_2COL.csv, LT_FOOD_LTOR_ONLY_EMAILS_READY.csv
cd /d "%~dp0\.."

echo ===============================================================================
echo   LITORG.CC SCRAPER - LITHUANIAN FOOD AND BEVERAGES MANUFACTURING (NACE 10 AND 11)
echo   Market   : Lithuania (LT)
echo   Industry : Food and Beverages Manufacturing (FOOD)
echo   Source   : Litorg Business Directory (LTOR)
echo   Scope    : NACE 10 Food (33 pages) + NACE 11 Beverages (3 pages)
echo   Outputs  : LT_FOOD_LTOR_0RAW.csv, LT_FOOD_LTOR_2COL.csv
echo   Sync to  : csdl_mlt/ and archive/lt_lithuania/
echo ===============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" src\scraper_lt_food_litorg.py %*
) else (
    python src\scraper_lt_food_litorg.py %*
)

if errorlevel 1 goto RunFailed

echo.
echo ===============================================================================
echo [SUCCESS] Scraping completed successfully!
echo Files generated:
echo   - LT_FOOD_LTOR_0RAW.csv
echo   - LT_FOOD_LTOR_2COL.csv
echo   - LT_FOOD_LTOR_ONLY_EMAILS_READY.csv
echo   - csdl_mlt/LT_FOOD_LTOR_*.csv
echo   - archive/lt_lithuania/LT_FOOD_LTOR_*.csv
echo ===============================================================================
pause
exit /b 0

:RunFailed
echo.
echo [ERROR] Scraper stopped with errors. Check console output above.
pause
exit /b 1

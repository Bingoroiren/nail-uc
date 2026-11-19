@echo off
rem Launcher for Lithuanian Agriculture and Farming Enterprises Enrichment via Info.lt
rem Market   : Lithuania (LT)
rem Industry : Agriculture and Farming (FARM)
rem Source   : Info.lt Business Directory (INLT)
rem Input    : LT_FARM_LTOR_0RAW.csv
rem Outputs  : LT_FARM_INLT_1ENR.csv, LT_FARM_INLT_2COL.csv, LT_FARM_INLT_ONLY_EMAILS_READY.csv
rem Storage  : Incremental Auto-Save and Checkpoint Cache

title Enrich Lithuanian Agriculture and Farming via Info.lt Launcher
cd /d "%~dp0.."

echo ===============================================================================
echo   DATA ENRICHMENT - LITHUANIAN AGRICULTURE AND FARMING VIA INFO.LT (NACE 01)
echo   Market   : Lithuania (LT)
echo   Industry : Agriculture and Farming (FARM)
echo   Source   : Info.lt Business Directory (INLT)
echo   Input    : LT_FARM_LTOR_0RAW.csv
echo   Outputs  : LT_FARM_INLT_1ENR.csv, LT_FARM_INLT_2COL.csv, LT_FARM_INLT_ONLY_EMAILS_READY.csv
echo   Sync to  : csdl_mlt/ and archive/lt_lithuania/
echo ===============================================================================
echo.

python --version >nul 2>&1
if errorlevel 1 goto NoPython

if exist .venv goto ActivateVenv
echo [*] Error: Virtual environment .venv not found.
pause
exit /b 1

:ActivateVenv
echo [*] Activating virtual environment...
call .venv\Scripts\activate.bat

echo.
echo ===============================================================================
echo Launching Info.lt Enrichment for Lithuanian Agriculture and Farms...
echo ===============================================================================
python -u crawlmail\enrich_infolt_lt_farm.py %*
if errorlevel 1 goto RunFailed

echo.
echo ===============================================================================
echo [SUCCESS] Enrichment completed successfully!
echo Files generated:
echo   - LT_FARM_INLT_1ENR.csv
echo   - LT_FARM_INLT_2COL.csv
echo   - LT_FARM_INLT_ONLY_EMAILS_READY.csv
echo   - csdl_mlt/LT_FARM_INLT_*.csv
echo   - archive/lt_lithuania/LT_FARM_INLT_*.csv
echo ===============================================================================
pause
exit /b 0

:RunFailed
echo.
echo [ERROR] Enrichment script stopped with errors. Check console output above.
pause
exit /b 1

:NoPython
echo.
echo [ERROR] Python is not installed or not in system PATH.
pause
exit /b 1

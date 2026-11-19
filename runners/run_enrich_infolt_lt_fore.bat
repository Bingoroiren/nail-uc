@echo off
rem Launcher for Lithuanian Forestry and Logging Enterprises Enrichment via Info.lt
rem Market   : Lithuania (LT)
rem Industry : Forestry and Logging (FORE)
rem Source   : Info.lt Business Directory (INLT)
rem Input    : LT_FORE_LTOR_0RAW.csv
rem Outputs  : LT_FORE_INLT_1ENR.csv, LT_FORE_INLT_2COL.csv, LT_FORE_INLT_ONLY_EMAILS_READY.csv
rem Storage  : Incremental Auto-Save and Checkpoint Cache

title Enrich Lithuanian Forestry and Logging via Info.lt Launcher
cd /d "%~dp0.."

echo ===============================================================================
echo   DATA ENRICHMENT - LITHUANIAN FORESTRY AND LOGGING VIA INFO.LT (NACE 02)
echo   Market   : Lithuania (LT)
echo   Industry : Forestry and Logging (FORE)
echo   Source   : Info.lt Business Directory (INLT)
echo   Input    : LT_FORE_LTOR_0RAW.csv
echo   Outputs  : LT_FORE_INLT_1ENR.csv, LT_FORE_INLT_2COL.csv, LT_FORE_INLT_ONLY_EMAILS_READY.csv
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
echo Launching Info.lt Enrichment for Lithuanian Forestry and Logging...
echo ===============================================================================
python -u crawlmail\enrich_infolt_lt_fore.py %*
if errorlevel 1 goto RunFailed

echo.
echo ===============================================================================
echo [SUCCESS] Enrichment completed successfully!
echo Files generated:
echo   - LT_FORE_INLT_1ENR.csv
echo   - LT_FORE_INLT_2COL.csv
echo   - LT_FORE_INLT_ONLY_EMAILS_READY.csv
echo   - csdl_mlt/LT_FORE_INLT_*.csv
echo   - archive/lt_lithuania/LT_FORE_INLT_*.csv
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

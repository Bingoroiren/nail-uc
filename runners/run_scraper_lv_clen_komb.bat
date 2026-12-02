@echo off
rem Launcher for Kombo.lv Latvia NACE 81 Scraper (Services to buildings and landscape activities)
rem Target : https://www.kombo.lv/en/companies/nace/81?page=1
rem Output : LV_CLEN_KOMB_0RAW.csv (Rule 10: 17 characters)
cd /d "%~dp0\.."

echo ==============================================================================
echo KOMBO.LV SCRAPER - LATVIA NACE 81 CLEANING AND BUILDING SERVICES (LV_CLEN_KOMB)
echo Target  : https://www.kombo.lv/en/companies/nace/81?page=1 (~3,140 companies)
echo Output  : LV_CLEN_KOMB_0RAW.csv (root, csdl_mlt, archive/lv_latvia)
echo Storage : Incremental Auto-Save and JSON Checkpoint Resume
echo ==============================================================================
echo.

set "CHROME_EXE=C:\Program Files\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME_EXE%" (
    set "CHROME_EXE=C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
)
if not exist "%CHROME_EXE%" (
    set "CHROME_EXE=%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"
)

powershell -NoProfile -Command "if ((Test-NetConnection 127.0.0.1 -Port 9222 -WarningAction SilentlyContinue).TcpTestSucceeded) { exit 0 } else { exit 1 }"
if errorlevel 1 (
    echo [1/2] Launching Google Chrome on remote debugging port 9222...
    start "" "%CHROME_EXE%" --remote-debugging-port=9222 --user-data-dir="%~dp0..\chrome_user_data\native_chrome" "https://www.kombo.lv/en/companies/nace/81?page=1"
    echo.
    echo Please check the opened Chrome window. If "Verify you are human" appears,
    echo click it once to pass Cloudflare verification.
    echo.
    echo Press any key once the company list is visible on Chrome...
    pause
)

echo.
echo [2/2] Running Kombo.lv NACE 81 Scraper via Chrome CDP (port 9222)...
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -u src\scraper_lv_clen_komb.py --cdp-port 9222 %*
) else (
    python -u src\scraper_lv_clen_komb.py --cdp-port 9222 %*
)

echo.
echo ==============================================================================
echo Scraping finished or paused safely.
echo Output saved to:
echo   - LV_CLEN_KOMB_0RAW.csv
echo   - csdl_mlt\LV_CLEN_KOMB_0RAW.csv
echo   - archive\lv_latvia\LV_CLEN_KOMB_0RAW.csv
echo ==============================================================================
pause

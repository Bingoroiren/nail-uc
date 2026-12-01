@echo off
chcp 65001 >nul
title ENRICH LITHUANIA AGENCIES VIA REKVIZITAI (NACE 78)

cd /d "%~dp0\.."

echo ===============================================================================
echo   REKVIZITAI.VZ.LT DATA ENRICHMENT - LITHUANIAN AGENCIES (NACE 78)
echo ===============================================================================
echo.
echo  Target    : Lithuania Employment Agencies (NACE 78)
echo  Source    : Rekvizitai.vz.lt (Via Google Chrome Remote Debugging CDP 9222)
echo  Outputs   : LT_AGCY_REKV_2COL.csv (20 columns Cold Mail format)
echo              LT_AGCY_REKV_1ENR.csv (Enriched master dataset)
echo              LT_AGCY_REKV_ONLY_EMAILS_READY.csv (Email rows only)
echo.
echo  Notice:
echo  1. Google Chrome window will open on screen (headless=False).
echo  2. If Cloudflare Turnstile appears, please click "Verify you are human".
echo  3. If 3-character security captcha appears, audio alert will chime.
echo ===============================================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Python virtual environment not found in .venv!
    pause
    exit /b 1
)

.venv\Scripts\python.exe crawlmail\enrich_rekv_lt_agcy.py %*

echo.
echo ===============================================================================
echo   EXECUTION FINISHED!
echo ===============================================================================
pause

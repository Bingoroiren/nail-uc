@echo off
chcp 65001 >nul
title FILTER AND CLEAN LT AGCY REKV 2COL VIA MAIL TRACKER AND CLEANDATA

cd /d "%~dp0\.."

echo ===============================================================================
echo   FILTER AND CLEAN LT_AGCY_REKV_2COL.csv VIA MAIL TRACKER AND CLEANDATA
echo ===============================================================================
echo.
echo  Target    : LT_AGCY_REKV_2COL.csv
echo  Sources   : Mail Tracker - mail.csv and (xong 10_24) LT_AGCY_REKV - CleanData.csv
echo  Outputs   : LT_AGCY_REKV_2COL.csv (Clean master file)
echo              LT_AGCY_REKV_ONLY_EMAILS_READY.csv (All clean emails)
echo              LT_AGCY_REKV_BRAND_NEW_READY.csv (Brand new emails never sent)
echo              archive/lt_lithuania/LT_AGCY_DA_LOAI_BO_REPLY_BOUNCE.csv (Audit log)
echo ===============================================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Python virtual environment not found in .venv!
    pause
    exit /b 1
)

.venv\Scripts\python.exe crawlmail\filter_tracker_lt_agcy_rekv.py %*

echo.
echo ===============================================================================
echo   FILTERING FINISHED!
echo ===============================================================================
pause

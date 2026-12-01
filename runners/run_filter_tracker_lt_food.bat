@echo off
chcp 65001 >nul
title Filter Mail Tracker - LT Food GMAP 2COL

echo ========================================================
echo   FILTER MAIL TRACKER - LT FOOD GMAP 2COL
echo   Target: LT_FOOD_GMAP_2COL.csv
echo   Tracker: Mail Tracker - mail.csv
echo   Output: Synchronized 2COL and ONLY_EMAILS_READY
echo ========================================================
echo.

cd /d "%~dp0\.."

if exist .venv\Scripts\python.exe (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

echo Starting Filter and Deduplication...
%PYTHON_EXE% crawlmail\filter_tracker_lt_food.py

echo.
echo Process completed!
pause



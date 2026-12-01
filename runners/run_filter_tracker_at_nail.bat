@echo off
chcp 65001 >nul
title Filter Mail Tracker - Austria Nail Salons Master
cd /d "%~dp0\.."

echo ======================================================================
echo    FILTER MAIL TRACKER - AUSTRIA NAIL SALONS MASTER
echo    Target: AT_NAIL_ALL_2COL.csv and AT_NAIL_GMAP_2COL.csv
echo    Tracker: Mail Tracker - mail.csv
echo    Standard: UTF-8 with BOM, Phone with single quote, 20 Cold Mail cols
echo ======================================================================
echo.

if exist .venv\Scripts\python.exe (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

echo Starting Filter against Mail Tracker...
%PYTHON_EXE% crawlmail\filter_tracker_at_nail.py

echo.
echo Process completed!
pause

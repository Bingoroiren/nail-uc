@echo off
chcp 65001 >nul
title Reset Austria Nail Salons Scraper
cd /d "%~dp0\.."

echo ======================================================================
echo    RESET TIEN TRINH CAO TIEM NAIL AO (AT_NAIL)
echo    Chuan bi de cao lai moi 100%% tu vi tri so 1
echo ======================================================================
echo.

if exist .venv\Scripts\python.exe (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

%PYTHON_EXE% crawlmail\reset_nail_at.py

pause

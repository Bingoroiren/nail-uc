@echo off
chcp 65001 >nul
title Deduplicate Meat, Poultry, Food against Mail Tracker
cd /d "%~dp0\.."

echo =======================================================================
echo   DEDUPLICATE FOOD SUB-INDUSTRIES AGAINST MAIL TRACKER & BOUNCES
echo   Datasets: LT_MEAT, LT_POUL, LT_FOOD, LT_FISH
echo =======================================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment .venv not found!
    pause
    exit /b 1
)

.venv\Scripts\python.exe crawlmail\dedup_mail_tracker_food_meat_poul.py
if errorlevel 1 (
    echo.
    echo [ERROR] Deduplication encountered an error!
    pause
    exit /b 1
)

echo.
echo =======================================================================
echo [SUCCESS] Deduplication completed successfully!
echo =======================================================================
echo.
pause

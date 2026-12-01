@echo off
chcp 65001 >nul
title Google Maps Enrichment - Lithuanian Poultry and Meat Products (LT_POUL)
cd /d "%~dp0\.."

echo =======================================================================
echo   GOOGLE MAPS ENRICHMENT - LITHUANIAN POULTRY AND MEAT PRODUCTS
echo   Input  : LT_POUL_INLT_2COL.csv / LT_POUL_LTOR_2COL.csv
echo   Output : LT_POUL_GMAP_1ENR.csv, LT_POUL_GMAP_2COL.csv
echo   Method : Strict Name Matching + Visual Chrome + Multi-Tier Email Crawl
echo =======================================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment .venv not found!
    echo Please install Python virtual environment first.
    pause
    exit /b 1
)

if not exist "LT_POUL_INLT_2COL.csv" (
    if not exist "LT_POUL_LTOR_2COL.csv" (
        echo [ERROR] Neither LT_POUL_INLT_2COL.csv nor LT_POUL_LTOR_2COL.csv exists!
        pause
        exit /b 1
    )
)

echo [INFO] Launching Google Maps Enrichment (Visual Mode - Headless=False)...
echo You can observe Chrome searching, matching, and extracting official webs and phones.
echo Auto-saves checkpoints every 5 companies to cache and CSV.
echo.

.venv\Scripts\python.exe crawlmail\enrich_maps_lt_poul.py %*
if errorlevel 1 (
    echo.
    echo [ERROR] Google Maps Enrichment encountered an error!
    pause
    exit /b 1
)

echo.
echo =======================================================================
echo [SUCCESS] Google Maps Enrichment completed successfully!
echo =======================================================================
echo.
pause

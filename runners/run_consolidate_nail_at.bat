@echo off
chcp 65001 >nul
title Consolidate and Deduplicate Austria Nail Salons Master
cd /d "%~dp0\.."

echo ======================================================================
echo    CONSOLIDATE AND DEDUPLICATE AUSTRIA NAIL SALONS MASTER
echo    Market: Austria (AT)
echo    Sources: Google Maps + WKO Portal + Herold.at + FirmenABC
echo    Standard: UTF-8 with BOM, Phone with single quote, 20 Cold Mail cols
echo ======================================================================
echo.

if exist .venv\Scripts\python.exe (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

echo Starting Master Consolidation and Deduplication...
%PYTHON_EXE% formatters\format_nail_austria_master.py

echo.
echo Process completed!
pause

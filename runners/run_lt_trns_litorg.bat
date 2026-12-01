@echo off
title Litorg.cc Lithuania Transport Scraper (49.4, 49.31, 49.32, 49.39)
cd /d "%~dp0\.."
.venv\Scripts\python.exe src\scraper_lt_trns_litorg.py
pause

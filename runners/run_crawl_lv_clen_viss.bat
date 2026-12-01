@echo off
title Latvia Cleaning Services Scraper (viss.lv)
cd /d "%~dp0\.."
.venv\Scripts\python.exe crawlmail\crawl_lv_clen_viss.py
pause

@echo off
title Viss.lv Latvia Meat Scraper (LV_MEAT_VISS)
cd /d "%~dp0\.."
.venv\Scripts\python.exe crawlmail\crawl_lv_meat_viss.py %*
pause

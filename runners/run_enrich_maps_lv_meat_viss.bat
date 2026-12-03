@echo off
title Google Maps Enrichment - LV_MEAT_VISS_2COL
cd /d "%~dp0\.."
.venv\Scripts\python.exe crawlmail\enrich_maps_lv_meat_viss.py %*
pause

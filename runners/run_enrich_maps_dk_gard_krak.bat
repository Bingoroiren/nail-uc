@echo off
title Google Maps Enrichment - DK_GARD_KRAK_2COL
cd /d "%~dp0\.."
.venv\Scripts\python.exe crawlmail\enrich_maps_dk_gard_krak.py %*
pause

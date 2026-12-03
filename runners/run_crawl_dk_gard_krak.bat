@echo off
title Krak.dk Denmark Gartner Scraper (DK_GARD_KRAK)
cd /d "%~dp0\.."
.venv\Scripts\python.exe crawlmail\crawl_dk_gard_krak.py %*
pause

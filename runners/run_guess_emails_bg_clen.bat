@echo off
title Guess Emails by Prefix and Clean Platforms - BG_CLEN_GMAP
cd /d "%~dp0\.."
.venv\Scripts\python.exe crawlmail\guess_emails_bg_clen.py %*
pause

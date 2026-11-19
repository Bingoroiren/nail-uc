@echo off
rem Launcher for Deduplication and Error Cleaning - German Agency Dataset (DE_AGCY_WEBD)
rem Output: DE_AGCY_WEBD_2COL.csv and DE_AGCY_WEBD_ONLY_EMAILS_READY.csv
cd /d "%~dp0\.."

echo ==============================================================================
echo DEDUPLICATION AND CLEANING - GERMAN RECRUITMENT AGENCIES (DE_AGCY_WEBD)
echo Scope: Decode ROT13, fix retina images, remove closed branches, deduplicate
echo Output: DE_AGCY_WEBD_2COL.csv and DE_AGCY_WEBD_ONLY_EMAILS_READY.csv
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" crawlmail\dedup_and_clean_de_agcy.py %*
) else (
    python crawlmail\dedup_and_clean_de_agcy.py %*
)

echo.
pause

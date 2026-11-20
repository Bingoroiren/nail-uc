@echo off
rem Launcher for Info.lt Data Enrichment - Lithuanian Specialised Construction (LT_CNST_INLT)
rem Target: Enrich LT_CNST_LTOR_0RAW.csv via info.lt FirmCode lookup
rem Outputs: LT_CNST_INLT_1ENR.csv, LT_CNST_INLT_2COL.csv, LT_CNST_INLT_ONLY_EMAILS_READY.csv
cd /d "%~dp0\.."

echo ==============================================================================
echo INFO.LT ENRICHMENT - LITHUANIAN SPECIALISED CONSTRUCTION (LT_CNST_INLT)
echo Target  : LT_CNST_LTOR_0RAW.csv
echo Features: FirmCode exact lookup, XOR token decoding, Website crawler
echo Outputs : LT_CNST_INLT_1ENR.csv and LT_CNST_INLT_2COL.csv
echo ==============================================================================
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" crawlmail\enrich_infolt_lt_cnst.py %*
) else (
    python crawlmail\enrich_infolt_lt_cnst.py %*
)

echo.
pause

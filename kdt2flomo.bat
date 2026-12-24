@echo off
setlocal

REM Build the local memory-card page (no flomo push, no log deletion).
REM Words come from D:\Daily\kd_*.txt; sl-brain knowledge cards are pulled
REM by a direct in-process gateway API call (no listening web service).

set "LOG_DIR=D:\Daily"
set "PY=C:\Users\sealongwang\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
set "GEN=%~dp0scripts\build_memory_cards.py"
set "OUT=%~dp0web\memory-cards.html"

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

echo Building local memory cards...
echo Log source: %LOG_DIR%\kd_*.txt
"%PY%" "%GEN%" --daily-dir "%LOG_DIR%" --out "%OUT%"

if errorlevel 1 (
    echo Build failed; logs are kept.
    goto :end
)

echo Memory cards ready: %OUT%
echo Open http://cards.localhost/ or the HTML file directly.

:end
echo Thanks

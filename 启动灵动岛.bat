@echo off
cd /d "%~dp0"
where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw -3 "dynamic_island.py"
) else (
    start "" pythonw "dynamic_island.py"
)

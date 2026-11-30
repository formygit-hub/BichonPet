@echo off
rem BichonPet launcher - starts pet.py with pythonw (no console window)
setlocal
cd /d "%~dp0"

for %%V in (314 313 312 311 310) do (
    if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\pythonw.exe" (
        start "" "%LOCALAPPDATA%\Programs\Python\Python%%V\pythonw.exe" "%~dp0pet.py"
        exit /b
    )
)

if exist "%ProgramFiles%\Python311\pythonw.exe" (
    start "" "%ProgramFiles%\Python311\pythonw.exe" "%~dp0pet.py"
    exit /b
)

where pythonw.exe >nul 2>nul
if not errorlevel 1 (
    start "" pythonw.exe "%~dp0pet.py"
    exit /b
)

echo Python 3.10+ not found. Install from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH", then run this file again.
pause

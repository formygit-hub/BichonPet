@echo off
rem BichonPet launcher - preflight check, then run with pythonw (no console)
setlocal
cd /d "%~dp0"

where python.exe >nul 2>nul
if errorlevel 1 goto NOPY

python.exe -c "import pet" > "%TEMP%\bichonpet_precheck.log" 2>&1
if errorlevel 1 goto PRECHECK_FAIL

where pythonw.exe >nul 2>nul
if errorlevel 1 goto NOPYW
start "" pythonw.exe "%~dp0pet.py" %*
exit /b 0

:PRECHECK_FAIL
echo(
echo([BichonPet] Preflight check failed. Details:
echo(------------------------------------------------------------
if exist "%TEMP%\bichonpet_precheck.log" type "%TEMP%\bichonpet_precheck.log"
echo(------------------------------------------------------------
echo(Common causes:
echo(  1. Missing Pillow or numpy, or an incomplete assets folder.
echo(  2. An internal error -- see the traceback above.
echo(
echo(First try:  pip install -r requirements.txt
echo(If it still fails, please report the text above together with
echo(the log file: %APPDATA%\BichonPet\pet.log
echo(
pause
exit /b 1

:NOPY
echo(
echo([BichonPet] python.exe was not found on PATH.
echo(Install Python 3.10 or newer and tick "Add python.exe to PATH".
echo(Download: https://www.python.org/downloads/
echo(
pause
exit /b 1

:NOPYW
echo(
echo([BichonPet] python.exe found but pythonw.exe is missing.
echo(Please repair your Python installation, then try again.
echo(
pause
exit /b 1

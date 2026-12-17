@echo off
rem Starts Mapa kodu with the installed Python (no virtual environment, no extra packages).
rem Usage: run_editor.bat [project folder]   - a folder can also be dropped on this file.
setlocal
rem The folder of this file. PYTHONPATH makes the start independent of the current folder
rem (cmd cannot use a \\server\share\... path as the current folder).
set "APP=%~dp0"
set "PYTHONPATH=%APP%;%PYTHONPATH%"
cd /d "%APP%" 2>nul

set "CHECK=import sys; print('OK' if sys.version_info >= (3, 9) else 'OLD')"
set "PY="
set "STATE="
for /f %%a in ('py -3 -c "%CHECK%" 2^>nul') do (set "PY=py -3" & set "STATE=%%a")
if not defined PY for /f %%a in ('python -c "%CHECK%" 2^>nul') do (set "PY=python" & set "STATE=%%a")
if not defined PY goto :no_python
if "%STATE%"=="OLD" goto :old_python

title Mapa kodu
rem The application opens in a window of its own; this console only carries it and closes with it.
%PY% -m codemap %*
if errorlevel 1 goto :failed
exit /b 0

:no_python
echo.
echo Python was not found on this computer.
echo Install Python 3.9 or newer from https://www.python.org/downloads/
echo (tick "Add python.exe to PATH" in the installer) and start this file again.
echo.
pause
exit /b 1

:old_python
echo.
echo The installed Python is too old. Mapa kodu needs Python 3.9 or newer.
%PY% -c "import sys; print('Found:', sys.version.split()[0], sys.executable)"
echo.
pause
exit /b 1

:failed
echo.
echo The application ended with an error (see the message above).
echo.
pause
exit /b 1

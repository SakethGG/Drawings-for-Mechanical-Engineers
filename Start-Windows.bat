@echo off
rem Double-click this file to start Mechdraw. The first start installs everything into this folder.
rem It looks for Python 3.11 to 3.14, offers to download one when there is none, and hands over to start.py.
setlocal
title Mechdraw
pushd "%~dp0"
if exist "start.py" goto find
echo.
echo   Please unpack the zip file first: right-click it and choose "Extract All".
echo   Then open Start-Windows in the new folder.
echo.
pause
exit /b 1

:find
set "PY="
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
call :try ".python\tools\python.exe"
for %%V in (3.13 3.12 3.14 3.11) do call :try py -%%V
for %%V in (313 312 314 311) do call :try "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
for %%V in (313 312 314 311) do call :try "%ProgramFiles%\Python%%V\python.exe"
call :try python
if defined PY goto run

echo.
echo   Mechdraw needs Python 3.11, 3.12, 3.13 or 3.14 (64-bit) and did not find it.
echo   It can download Python 3.13 now (15 MB from nuget.org, the official package)
echo   and keep it in this folder. Nothing else on this computer is changed.
echo.
set "ANSWER="
set /p "ANSWER=  Type Y and press Enter to download it: "
if /i not "%ANSWER%"=="Y" goto manual
if not exist ".python" mkdir ".python"
"%SystemRoot%\System32\curl.exe" -fL --retry 3 -o ".python\python.zip" https://api.nuget.org/v3-flatcontainer/python/3.13.17/python.3.13.17.nupkg
"%SystemRoot%\System32\tar.exe" -xf ".python\python.zip" -C ".python"
if exist ".python\python.zip" del ".python\python.zip"
call :try ".python\tools\python.exe"
if defined PY goto run
echo.
echo   The download did not work.

:manual
echo.
echo   Install Python 3.13 yourself, then open Start-Windows again:
echo     1. Open https://www.python.org/downloads/release/python-31317/
echo     2. Download and run "Windows installer (64-bit)".
echo   Do not take Python 3.15 or newer: the geometry library is not available for it yet.
echo.
pause
exit /b 1

:run
%PY% start.py
if errorlevel 1 pause
exit /b

:try
rem Keeps the command in PY if it is a Python that Mechdraw can use.
if defined PY exit /b
cmd /c exit 1
%* -c "import sys; sys.exit(not ((3, 11) <= sys.version_info[:2] <= (3, 14) and 'AMD64' in sys.version))" >nul 2>nul
if "%errorlevel%"=="0" set PY=%*
exit /b

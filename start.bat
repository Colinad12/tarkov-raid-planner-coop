@echo off
setlocal
cd /d "%~dp0"
title Tarkov Raid Planner

rem Find Python. No admin rights, no installer. Looked at in this order, the first one that is version 3.9 or newer wins:
rem the portable copy in your user folder, a copy next to the planner, the py launcher, python on the PATH, and the
rem usual install folders. The portable copy lives outside this folder on purpose: a new planner version is a new
rem folder, and Python must not have to be downloaded again for it.
rem Important: no parenthesis blocks with text in them, a parenthesis inside echo would end the block early.
set "PYHOME=%LOCALAPPDATA%\TarkovRaidPlanner\python"
set "PY="

call :tryfile "%PYHOME%\python.exe"
call :tryfile "%~dp0python\python.exe"
call :trycmd py -3
call :trycmd python
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do call :tryfile "%%~D\python.exe"
for /d %%D in ("%ProgramFiles%\Python3*") do call :tryfile "%%~D\python.exe"
for /d %%D in ("%ProgramFiles(x86)%\Python3*") do call :tryfile "%%~D\python.exe"
if defined PY goto run

echo.
echo Python 3.9 or newer was not found on this PC.
echo The planner can download a portable Python from python.org into
echo %PYHOME%
echo It is about 11 MB, nothing gets installed and no admin rights are needed.
echo It is downloaded once and also used by every later version of the planner.
echo.
choice /c YN /n /m "Download it now? [Y/N] "
if errorlevel 2 goto abort
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\get-python.ps1" -Target "%PYHOME%"
if errorlevel 1 goto downloadfailed
set PY="%PYHOME%\python.exe"
goto run

:tryfile
if defined PY exit /b 0
if not exist %1 exit /b 0
%1 -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
if not errorlevel 1 set PY=%1
exit /b 0

:trycmd
if defined PY exit /b 0
%* -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
if not errorlevel 1 set PY=%*
exit /b 0

:abort
echo.
echo Cancelled. Install Python 3.9 or newer from python.org and start again.
pause
exit /b 1

:downloadfailed
echo.
echo The download failed. Check your internet connection or install Python from python.org.
pause
exit /b 1

:run
%PY% "%~dp0server.py" %*
if errorlevel 1 goto crashed
exit /b 0

:crashed
echo.
echo The planner stopped with an error, the message is shown above.
pause
exit /b 1

@echo off
setlocal
cd /d "%~dp0"
rem Checks every accepted file in the vault against its fingerprint.
if not exist "%~dp0bookcc\find_python.cmd" (
  echo This file was opened from inside the zip, or the program folder is incomplete.
  echo Unzip the whole release first: right-click the zip and choose Extract All.
  pause
  exit /b 1
)
call "%~dp0bookcc\find_python.cmd"
if errorlevel 1 (
  pause
  exit /b 1
)
"%PYEXE%" %PYARGS% -m bookcc verify
if errorlevel 1 (
  echo.
  echo Something went wrong: the message above says what.
)
pause
endlocal

@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0bookcc\install.py" (
  echo This file was opened from inside the zip. Unzip the whole release first: right-click the zip,
  echo choose Extract All, then double-click Install or Update.bat in the folder it makes.
  pause
  exit /b 1
)
rem Installs or updates Book Command Center from this unzipped release folder.
rem It backs up and checks your data first, and never changes data\ or config.json.
call "%~dp0bookcc\find_python.cmd"
if errorlevel 1 (
  pause
  exit /b 1
)
"%PYEXE%" %PYARGS% -B -m bookcc.install %*
pause
endlocal

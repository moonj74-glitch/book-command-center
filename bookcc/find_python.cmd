@echo off
rem Finds the Python that runs Book Command Center and sets PYEXE (and PYARGS). Every launcher calls this, so they
rem all find the same Python. Order: BCC_PYTHON if set; the Python install manager's pythoncore folders; the
rem python.org installers (per user, then all users); the py launcher, then python on the PATH (each only if it
rem really runs Python 3.8 or later). Quotes around BCC_PYTHON (as "Copy as path" gives) are removed.
set "PYEXE="
set "PYARGS="
if not defined BCC_PYTHON goto :installed
set "BCC_PYTHON=%BCC_PYTHON:"=%"
if exist "%BCC_PYTHON%" set "PYEXE=%BCC_PYTHON%"
:installed
for %%V in (3.14 3.13 3.12 3.11 3.10 3.9 3.8) do (
  if not defined PYEXE if exist "%LOCALAPPDATA%\Python\pythoncore-%%V-64\python.exe" set "PYEXE=%LOCALAPPDATA%\Python\pythoncore-%%V-64\python.exe"
)
for %%V in (314 313 312 311 310 39 38) do (
  if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
  if not defined PYEXE if exist "%ProgramFiles%\Python%%V\python.exe" set "PYEXE=%ProgramFiles%\Python%%V\python.exe"
)
if not defined PYEXE (
  py -3 -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>nul
  if not errorlevel 1 (
    set "PYEXE=py"
    set "PYARGS=-3"
  )
)
if not defined PYEXE (
  python -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>nul
  if not errorlevel 1 set "PYEXE=python"
)
if defined PYEXE exit /b 0
echo.
echo Python was not found on this PC, so Book Command Center cannot start.
echo Install Python 3.8 or later from https://www.python.org/downloads/windows/ and run this again.
echo If Python is installed somewhere unusual, set BCC_PYTHON to the full path of its python.exe.
exit /b 1

@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" -m venv .venv || goto erreur
  ) else (
    py -3 -m venv .venv || goto erreur
  )
)
".venv\Scripts\python.exe" -c "from importlib.metadata import version; raise SystemExit(version('xknx') != '3.6.0')" >nul 2>&1
if errorlevel 1 ".venv\Scripts\python.exe" -m pip install "xknx==3.6.0" || goto erreur
".venv\Scripts\python.exe" supervision.py %*
if not errorlevel 1 exit /b 0
:erreur
pause
exit /b 1

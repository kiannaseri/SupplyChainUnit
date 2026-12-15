@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
cd /d "%~dp0"
title Supply Chain Unit

where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo.
  echo  Python is not installed. Install Python 3.12 from https://www.python.org/downloads/
  echo  and tick "Add python.exe to PATH" on the first screen of the installer. Then run START.bat again.
  echo.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [1/4] Creating the program environment - first run only...
  %PY% -m venv .venv || goto :fail
)
echo [2/4] Installing / updating packages...
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt || goto :fail
echo [3/4] Preparing the database...
".venv\Scripts\python.exe" manage.py migrate -v0 || goto :fail
".venv\Scripts\python.exe" manage.py setup_users || goto :fail
".venv\Scripts\python.exe" manage.py collectstatic --noinput -v0 || goto :fail

echo.
echo [4/4] Running. Keep this window open.
echo  On this computer:   http://localhost:8000
echo  From phones / other PCs on the same network:
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do for /f "tokens=*" %%b in ("%%a") do echo     http://%%b:8000
echo  First-run passwords are in data\initial-passwords.txt
echo.
start "" http://localhost:8000
".venv\Scripts\waitress-serve.exe" --listen=0.0.0.0:8000 --threads=8 scu.wsgi:application
goto :eof

:fail
echo.
echo  Something went wrong. Take a photo of this window and send it.
pause
exit /b 1

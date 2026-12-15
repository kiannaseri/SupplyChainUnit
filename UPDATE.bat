@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist ".git" (
  git pull || (echo git pull failed & pause & exit /b 1)
) else (
  echo This folder was downloaded as ZIP. Download the new ZIP from GitHub and copy its files over this folder
  echo ^(keep the "data" folder - it holds your database^).
  pause
  exit /b 0
)
call START.bat

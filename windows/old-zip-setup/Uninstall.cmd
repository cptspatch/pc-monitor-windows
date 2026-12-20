@echo off
rem PC Monitor uninstall: asks for administrator rights this once.
setlocal
cd /d "%~dp0"
if not exist "%~dp0runtime\setup.ps1" (
  echo.
  echo PC Monitor files are missing next to this file.
  echo Right-click PC-Monitor-Windows.zip, choose "Extract All", then run
  echo Uninstall.cmd from inside the extracted PC-Monitor folder.
  echo.
  pause
  exit /b 1
)
fltmc >nul 2>&1 && goto :admin
echo Asking Windows for administrator rights...
set "SELF=%~f0"
powershell -NoProfile -Command "Start-Process -FilePath '%SELF:'=''%' -Verb RunAs"
exit /b
:admin
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0runtime\setup.ps1" -Uninstall
echo.
pause

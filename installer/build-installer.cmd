@echo off
setlocal
cd /d "%~dp0.."
set "ROOT=%CD%"
set "OUT=%ROOT%\dist\ObsidianLocalViewer-Setup.exe"
if not exist "%ROOT%\dist" mkdir "%ROOT%\dist"
copy /Y "%ROOT%\installer\install.cmd" "%ROOT%\installer\install-run.cmd" >nul
iexpress.exe /N "%ROOT%\installer\iexpress.sed"
if exist "%OUT%" (echo BUILD_OK %OUT%) else (echo BUILD_FAILED & exit /b 1)

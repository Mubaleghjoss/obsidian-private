@echo off
setlocal EnableExtensions
set "APP=%~dp0"
set "DEST=%ProgramFiles%\ObsidianLocalViewer"
if not exist "%DEST%" mkdir "%DEST%"
xcopy /E /I /Y "%APP%tools" "%DEST%\tools" >nul
xcopy /E /I /Y "%APP%installer" "%DEST%\installer" >nul
if not exist "%DEST%\Vault" xcopy /E /I "%APP%Vault" "%DEST%\Vault" >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Obsidian Local Viewer.lnk');$s.TargetPath='%DEST%\installer\launch-viewer.cmd';$s.WorkingDirectory='%DEST%';$s.Save()"
echo Viewer terpasang di %DEST%
echo Vault lama tidak ditimpa.
pause

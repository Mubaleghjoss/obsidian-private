@echo off
where python >nul 2>&1 || (echo Python 3.11+ diperlukan. & pause & exit /b 1)
exit /b 0

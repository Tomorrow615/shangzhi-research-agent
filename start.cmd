@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto setup
if not exist "src\frontend-user\dist\index.html" goto setup
if not exist "src\frontend-admin\dist\index.html" goto setup
goto run
:setup
python run.py --setup
if errorlevel 1 goto failed
:run
".venv\Scripts\python.exe" run.py %*
if not errorlevel 1 exit /b 0
:failed
echo See error above. Run python run.py --setup to reinstall dependencies.
pause
exit /b 1

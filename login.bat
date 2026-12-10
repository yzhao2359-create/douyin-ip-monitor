@echo off
cd /d "%~dp0"
echo Installing dependencies...
pip install -r requirements.txt
if errorlevel 1 goto :fail
echo.
echo Opening browser for login...
python local_login.py
if errorlevel 1 goto :fail
exit /b 0
:fail
echo.
echo Failed. Please check the error message above.
pause
exit /b 1

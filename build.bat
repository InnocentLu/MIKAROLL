@echo off
echo Installing requirements...
python -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
set "PLAYWRIGHT_BROWSERS_PATH=%CD%\ms-playwright"
python -m playwright install --only-shell chromium
if errorlevel 1 exit /b 1

echo.
echo Building executable...
REM --noconsole prevents the command prompt from appearing behind the GUI
REM --onefile creates a single executable
set "optional_bin="
if exist bin set "optional_bin=--add-binary bin;bin"
python -m PyInstaller --noconsole --onefile --collect-all tkinterdnd2 --collect-all playwright --collect-data latex2mathml --add-data "ms-playwright;ms-playwright" %optional_bin% --name UniversalConverter main.py
if errorlevel 1 exit /b 1

echo.
echo Build complete! You can find your .exe in the 'dist' folder.
pause

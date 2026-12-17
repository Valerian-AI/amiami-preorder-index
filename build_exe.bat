@echo off
title Build FigurePreOrderIndexer.exe
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3.12 or newer is required. Install it from https://www.python.org/downloads/
    pause
    exit /b 1
)

if not exist ".venv\Scripts\activate.bat" (
    echo Creating the virtual environment...
    python -m venv .venv
    if errorlevel 1 goto :failed
)
call .venv\Scripts\activate.bat

echo Installing build requirements...
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements-dev.txt
if errorlevel 1 goto :failed

echo Running the tests...
python -m pytest -m "not e2e" -q
if errorlevel 1 goto :failed

echo Building the program...
pyinstaller --noconfirm --clean figure-preorder-indexer.spec
if errorlevel 1 goto :failed

echo.
echo Done. The program is here:  dist\FigurePreOrderIndexer.exe
pause
exit /b 0

:failed
echo.
echo [ERROR] The build failed. Scroll up to see why.
pause
exit /b 1

@echo off
title Figure Pre-Order Indexer
cd /d "%~dp0"

if not exist ".venv\Scripts\activate.bat" (
    echo [ERROR] Virtual environment not found in "%CD%\.venv"
    echo.
    echo Run these commands once in this folder, then start again:
    echo   python -m venv .venv
    echo   .venv\Scripts\activate
    echo   pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)

call .venv\Scripts\activate.bat
python launcher.py
pause

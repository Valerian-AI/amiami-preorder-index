@echo off
title AmiAmi Pre-Order Indexer
cd /d C:\Projects\AmiAmiTracker

if not exist ".venv\Scripts\activate.bat" (
    echo [ERROR] Virtual environment not found in C:\Projects\AmiAmiTracker\.venv
    pause
    exit /b 1
)

call .venv\Scripts\activate.bat

echo Starting AmiAmi Pre-Order Indexer on http://127.0.0.1:8000 ...
start "" cmd /c "timeout /t 2 /nobreak >nul && start "" http://127.0.0.1:8000"

uvicorn main:app --host 127.0.0.1 --port 8000
pause
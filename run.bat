@echo off
setlocal enabledelayedexpansion
title RFID Linen Pro - Silaris V2

echo ==================================================
echo         RFID Linen Pro - Silaris V2
echo ==================================================
echo.

:: Pindah ke direktori backend
cd /d "%~dp0backend"

:: Periksa apakah Python terpasang di sistem
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python tidak ditemukan di sistem!
    echo Silakan install Python versi 3.10 ke atas dan pastikan telah ditambahkan ke PATH.
    echo.
    pause
    exit /b 1
)

:: Periksa file .env, salin dari .env.example jika belum ada
if not exist ".env" (
    if exist ".env.example" (
        echo [INFO] File .env belum ditemukan, membuat salinan dari .env.example...
        copy ".env.example" ".env" >nul
        echo [INFO] File .env berhasil dibuat.
    ) else (
        echo [WARNING] File .env dan .env.example tidak ditemukan.
    )
)

:: Periksa virtual environment (venv)
set NEED_INSTALL=0
if not exist "venv\Scripts\activate.bat" (
    echo [INFO] Virtual environment tidak ditemukan. Membuat venv baru...
    python -m venv venv
    if %errorlevel% neq 0 (
        echo [ERROR] Gagal membuat virtual environment venv!
        pause
        exit /b 1
    )
    set NEED_INSTALL=1
)

:: Aktifkan virtual environment
call venv\Scripts\activate.bat

:: Install / update dependensi jika venv baru dibuat atau parameter install/update diberikan
if not exist "venv\Scripts\uvicorn.exe" set NEED_INSTALL=1
if "%1"=="install" set NEED_INSTALL=1
if "%1"=="update" set NEED_INSTALL=1

if "!NEED_INSTALL!"=="1" (
    echo [INFO] Memeriksa dan menginstal dependensi requirements.txt...
    python -m pip install -r requirements.txt
    if %errorlevel% neq 0 (
        echo [ERROR] Gagal menginstal dependensi requirements.txt!
        pause
        exit /b 1
    )
)

:: Port server (port 8000 default arsitektur Single-Process)
set PORT=8000
if not "%~1"=="" (
    if not "%~1"=="install" (
        if not "%~1"=="update" (
            set PORT=%~1
        )
    )
)

echo.
echo ==================================================
echo  Aplikasi siap dijalankan!
echo  URL Web UI  : http://localhost:%PORT%
echo  API Swagger : http://localhost:%PORT%/docs
echo.
echo  Tekan Ctrl+C untuk menghentikan server.
echo ==================================================
echo.

:: Buka browser secara otomatis
start "" "http://localhost:%PORT%"

:: Jalankan FastAPI Uvicorn Server
python -m uvicorn app.main:app --host 0.0.0.0 --port %PORT% --reload

pause

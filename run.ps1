Write-Host "==================================================" -ForegroundColor Cyan
Write-Host "        RFID Linen Pro - Silaris V2               " -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Cyan
Write-Host ""

$backendDir = Join-Path $PSScriptRoot "backend"
Set-Location $backendDir

# Periksa file .env
$envFile = Join-Path $backendDir ".env"
$envExample = Join-Path $backendDir ".env.example"
if (-not (Test-Path $envFile) -and (Test-Path $envExample)) {
    Write-Host "[INFO] Membuat file .env dari .env.example..." -ForegroundColor Yellow
    Copy-Item $envExample $envFile
}

# Periksa virtual environment
$pythonVenv = Join-Path $backendDir "venv\Scripts\python.exe"
if (-not (Test-Path $pythonVenv)) {
    Write-Host "[INFO] Membuat virtual environment baru..." -ForegroundColor Yellow
    python -m venv venv
    & $pythonVenv -m pip install -r requirements.txt
}

$port = 8000
Write-Host ""
Write-Host "==================================================" -ForegroundColor Green
Write-Host " Aplikasi siap dijalankan!" -ForegroundColor Green
Write-Host " URL Web UI  : http://localhost:$port" -ForegroundColor Green
Write-Host " API Swagger : http://localhost:$port/docs" -ForegroundColor Green
Write-Host " Tekan Ctrl+C untuk menghentikan server." -ForegroundColor Yellow
Write-Host "==================================================" -ForegroundColor Green
Write-Host ""

Start-Process "http://localhost:$port"
& $pythonVenv -m uvicorn app.main:app --host 0.0.0.0 --port $port --reload

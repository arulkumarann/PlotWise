# Start backend (8000) and frontend (5173) in two windows:  .\scripts\dev.ps1
$root = Split-Path $PSScriptRoot -Parent
Start-Process powershell -ArgumentList '-NoExit', '-Command', "cd '$root\backend'; python -m uvicorn app.main:app --reload --port 8000 --timeout-graceful-shutdown 3"
Start-Process powershell -ArgumentList '-NoExit', '-Command', "cd '$root\frontend'; npm run dev"
Write-Host 'Backend  http://127.0.0.1:8000/docs'
Write-Host 'Frontend http://127.0.0.1:5173'

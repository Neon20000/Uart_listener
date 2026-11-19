# =============================================================================
# Linux RELEASE build — always Ubuntu 22.04 via Docker
# =============================================================================
# Base image is pinned in Dockerfile.linux:  FROM ubuntu:22.04
# Do NOT rebuild the published binary inside plain WSL Ubuntu (often too new).
# That caused:  GLIBC_2.42 not found  on normal Linux desktops.
#
# Requires: Docker Desktop running
# Usage:    .\build_linux.ps1
# =============================================================================
$ErrorActionPreference = "Stop"

$dockerfile = Join-Path $PSScriptRoot "Dockerfile.linux"
if (-not (Test-Path -LiteralPath $dockerfile)) {
    Write-Error "Missing Dockerfile.linux (must pin ubuntu:22.04)."
    exit 1
}

$fromLine = Get-Content -LiteralPath $dockerfile | Where-Object { $_ -match '^\s*FROM\s+' } | Select-Object -First 1
if ($fromLine -notmatch 'ubuntu:22\.04') {
    Write-Error "Dockerfile.linux must use FROM ubuntu:22.04 (found: $fromLine). Refusing to build."
    exit 1
}

docker version | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Docker недоступний. Запусти Docker Desktop і повтори."
    exit 1
}

Write-Host "Building Linux binary on ubuntu:22.04 (pinned for glibc compatibility)..."
docker build -f Dockerfile.linux -t uartlistener-linux-build .
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

docker rm -f uartlistener-linux-extract 2>$null | Out-Null
docker create --name uartlistener-linux-extract uartlistener-linux-build | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot "downloads") | Out-Null
docker cp uartlistener-linux-extract:/src/dist/UartListener_V2_Linux (Join-Path $PSScriptRoot "downloads\UartListener_V2_Linux")
docker rm uartlistener-linux-extract | Out-Null

Get-Item (Join-Path $PSScriptRoot "downloads\UartListener_V2_Linux") | Format-List Name, Length, LastWriteTime
Write-Host "Готово. Релізний бінарник: downloads/UartListener_V2_Linux (Ubuntu 22.04 / glibc 2.35)."

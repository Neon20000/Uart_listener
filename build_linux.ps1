# Швидка Linux-збірка через WSL (без Docker).
# Запуск з кореня проекту:
#   .\build_linux.ps1
$ErrorActionPreference = "Stop"

function ConvertTo-WslPath([string]$WinPath) {
    $full = (Resolve-Path -LiteralPath $WinPath).Path
    $full = $full -replace '\\', '/'
    if ($full -match '^([A-Za-z]):(.*)$') {
        return "/mnt/$($Matches[1].ToLower())$($Matches[2])"
    }
    throw "Cannot convert path to WSL: $WinPath"
}

$distroCheck = @(wsl -l -q 2>$null | ForEach-Object { $_.Trim() } | Where-Object { $_ })
if (-not $distroCheck) {
    Write-Host "Немає WSL-дистрибутива. Встанови:"
    Write-Host "  wsl --install -d Ubuntu"
    Write-Host "Після встановлення відкрий Ubuntu один раз, потім знову цей скрипт."
    exit 1
}

$wslScript = ConvertTo-WslPath ".\build_linux_wsl.sh"
Write-Host "WSL build (Ubuntu / root)..."
Write-Host "Script: $wslScript"

# CRLF -> LF, потім запуск. Аргументи через -- щоб шляхи не з'їлись.
wsl -d Ubuntu -u root -- bash -lc "sed -i 's/\r$//' '$wslScript' && bash '$wslScript'"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Get-Item .\downloads\UartListener_V2_Linux | Format-List Name, Length, LastWriteTime
Write-Host "Готово."

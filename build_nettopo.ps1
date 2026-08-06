$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path $python)) {
    throw "Python virtuel introuvable: $python"
}

function Invoke-Step {
    param(
        [Parameter(Mandatory = $true)]
        [string] $File,
        [Parameter(ValueFromRemainingArguments = $true)]
        [string[]] $Arguments
    )
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Commande en echec ($LASTEXITCODE): $File $Arguments"
    }
}

Invoke-Step $python -m pip install -r (Join-Path $root "requirements.txt")
Invoke-Step $python (Join-Path $root "tools\make_logo_assets.py")
Invoke-Step $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name NetTopo `
    --icon (Join-Path $root "assets\nettopo_logo.ico") `
    --add-data "$(Join-Path $root "assets");assets" `
    --collect-all pysnmp `
    --distpath (Join-Path $root "dist") `
    --workpath (Join-Path $root "build") `
    --specpath (Join-Path $root "build") `
    (Join-Path $root "nettopo.py")

Write-Host "Build termine: $(Join-Path $root "dist\NetTopo.exe")"

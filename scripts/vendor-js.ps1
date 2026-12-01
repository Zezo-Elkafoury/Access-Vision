# Rebuilds the vendored JavaScript and prints the new checksums.
#
# You only need this when deliberately upgrading axe-core or
# dom-accessibility-api. The runtime never calls npm.
#
#   powershell -ExecutionPolicy Bypass -File scripts\vendor-js.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

$axeVersion = "4.14.1"
$dapiVersion = "0.7.1"
$esbuildVersion = "0.25.0"
$vendor = "src\accessvision\checks\vendor"
$work = Join-Path $env:TEMP "accessvision-vendor"
New-Item -ItemType Directory -Force -Path $work | Out-Null

Write-Host "Downloading axe-core $axeVersion"
$axeUrl = "https://cdn.jsdelivr.net/npm/axe-core@$axeVersion/axe.min.js"
Invoke-WebRequest -UseBasicParsing $axeUrl -OutFile "$vendor\axe.min.js"

Write-Host "Bundling dom-accessibility-api $dapiVersion with esbuild $esbuildVersion"
Push-Location $work
try {
    if (-not (Test-Path package.json)) { npm init -y *> $null }
    npm install --silent --no-audit --no-fund "dom-accessibility-api@$dapiVersion" "esbuild@$esbuildVersion" 2>&1 | Out-Null
    Set-Content -Path entry.js -Value 'export * from "dom-accessibility-api";' -NoNewline
    npx esbuild entry.js --bundle --minify --format=iife --global-name=DomAccessibilityAPI --legal-comments=none --outfile=dom-accessibility-api.iife.js 2>&1 | Out-Null
    Copy-Item dom-accessibility-api.iife.js (Join-Path (Resolve-Path $vendor) "dom-accessibility-api.iife.js") -Force
} finally {
    Pop-Location
}

Write-Host ""
Write-Host "New checksums - paste into $vendor\CHECKSUMS.txt" -ForegroundColor Cyan
Get-ChildItem $vendor -Filter *.js | ForEach-Object {
    $hash = (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower()
    Write-Host ("{0,-30} {1}" -f $_.Name, $hash)
}

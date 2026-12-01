param(
    [switch]$SkipBrowsers
)

# One-command setup. Safe to re-run.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

Write-Host "== uv sync" -ForegroundColor Cyan
uv sync

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "== created .env from .env.example" -ForegroundColor Green
} else {
    Write-Host "== .env already exists, leaving it alone" -ForegroundColor DarkGray
}

if (-not $SkipBrowsers) {
    Write-Host "== playwright chromium (one-time download)" -ForegroundColor Cyan
    uv run playwright install chromium
}

Write-Host "== environment check" -ForegroundColor Cyan
uv run accessvision doctor
exit $LASTEXITCODE

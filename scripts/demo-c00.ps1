# C00 demo: the skeleton boots, the CLI surface is complete, tests pass.
# Run from anywhere:  powershell -ExecutionPolicy Bypass -File scripts\demo-c00.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

function Step($text) {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor DarkGray
    Write-Host " $text" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor DarkGray
}

Step "1/5  version"
uv run accessvision --version

Step "2/5  the pipeline surface (every stage is already named)"
uv run accessvision --help

Step "3/5  an unbuilt stage says which checkpoint will build it"
uv run accessvision page http://localhost:4321/alt/missing
Write-Host "(exit code above is expected to be 3)"

Step "4/5  environment check"
uv run accessvision doctor

Step "5/5  unit tests for this checkpoint"
uv run pytest -m c00

Write-Host ""
Write-Host "C00 demo complete." -ForegroundColor Green
Write-Host "Docker daemon and Chromium are allowed to be WARN here - they matter from C02/C06."

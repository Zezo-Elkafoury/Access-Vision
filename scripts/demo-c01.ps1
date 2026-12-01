# C01 demo: the fixture site and its answer key.
# Run from anywhere:  powershell -ExecutionPolicy Bypass -File scripts\demo-c01.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

function Step($text) {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor DarkGray
    Write-Host " $text" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor DarkGray
}

Step "1/3  verify the answer key against the actual HTML"
uv run accessvision fixtures verify

Step "2/3  tests for this checkpoint"
uv run pytest -m c01

Step "3/3  serving the site"
Write-Host "The site will open at http://localhost:4321" -ForegroundColor Green
Write-Host "Try these in order, with the keyboard:" -ForegroundColor Green
Write-Host "  /keyboard/focus-trap       Tab in and try to escape"
Write-Host "  /keyboard/focus-invisible  Tab to the button, look for a ring"
Write-Host "  /keyboard/unreachable      Tab past the 'Delete account' control"
Write-Host "  /order/visual-reorder      Screen order 1-2-3, document order 3-1-2"
Write-Host "  /contrast/text-low         Grey on white"
Write-Host "  /alt/text-in-image         The sale message is pixels only"
Write-Host ""
Write-Host "Press Ctrl+C to stop the server." -ForegroundColor DarkGray
uv run accessvision fixtures serve --open

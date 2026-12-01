# C02 demo: one page, a real browser, real axe.
# Run from anywhere:  powershell -ExecutionPolicy Bypass -File scripts\demo-c02.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

function Step($text) {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor DarkGray
    Write-Host " $text" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor DarkGray
}

function Wait-ForPort([int]$Port, [int]$Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        $client = [System.Net.Sockets.TcpClient]::new()
        try {
            $client.Connect("127.0.0.1", $Port)
            return $true
        } catch {
            Start-Sleep -Milliseconds 250
        } finally {
            $client.Dispose()
        }
    }
    return $false
}

Step "1/4  environment: Chromium and the pinned axe build"
uv run accessvision doctor

Step "2/4  tests for this checkpoint (~60s: the corpus sweep runs a real browser)"
uv run pytest -m c02

Step "3/4  starting the fixture site on a free port"
# A free port, so a server left running from an earlier demo cannot collide.
$probe = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
$probe.Start()
$port = $probe.LocalEndpoint.Port
$probe.Stop()

$server = Start-Process -FilePath "powershell" -WindowStyle Hidden -PassThru -ArgumentList @(
    "-NoProfile", "-Command",
    "Set-Location '$($PWD.Path)'; uv run accessvision fixtures serve --host 127.0.0.1 --port $port"
)
$base = "http://127.0.0.1:$port"
Write-Host "Fixture site: $base" -ForegroundColor Green

try {
    if (-not (Wait-ForPort -Port $port -Seconds 30)) {
        Write-Host "The fixture server did not start." -ForegroundColor Red
        exit 1
    }

    Step "4/4  audit pages"
    Write-Host "`n--- /alt/missing: the answer key says exactly one critical image-alt ---" -ForegroundColor Green
    uv run accessvision page "$base/alt/missing" --out out/c02-missing.json

    Write-Host "`n--- /contrast/text-low: serious colour-contrast, with the element identified ---" -ForegroundColor Green
    uv run accessvision page "$base/contrast/text-low" --out out/c02-contrast.json

    Write-Host "`n--- /alt/generic: alt='image' passes axe. This is the gap C08 fills. ---" -ForegroundColor Green
    uv run accessvision page "$base/alt/generic" --out out/c02-generic.json

    Write-Host "`n--- /alt/adequate-control: a correct page must stay silent ---" -ForegroundColor Green
    uv run accessvision page "$base/alt/adequate-control" --out out/c02-control.json

    Write-Host "`n--- the artifact written by the first command ---" -ForegroundColor Green
    Get-Content out/c02-missing.json | Select-Object -First 40

    Write-Host ""
    Write-Host "Expected:" -ForegroundColor Cyan
    Write-Host "  /alt/missing          critical image-alt 1.1.1, selector html > body > main > img.hero"
    Write-Host "  /contrast/text-low    serious color-contrast 1.4.3"
    Write-Host "  /alt/generic          No WCAG 2.2 A/AA violations found by axe."
    Write-Host "  /alt/adequate-control No WCAG 2.2 A/AA violations found by axe."
    Write-Host ""
    Write-Host "All artefacts are in out\c02-*.json" -ForegroundColor DarkGray
} finally {
    # /T kills uv and the Python child, not just the wrapper shell.
    taskkill /PID $server.Id /T /F 2>$null | Out-Null
}

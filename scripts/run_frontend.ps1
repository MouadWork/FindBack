# Local demo frontend (Streamlit). Start scripts\run_backend.ps1 first.
#
#   pwsh -NoProfile -File scripts\run_frontend.ps1
#
# Open http://localhost:8501 (use "localhost", not 127.0.0.1, so the sign-in cookie
# set by the backend on localhost reaches the app). The same command serves the emulators and
# a real Firebase project: the app follows the backend that is running.
param(
    [string]$Python = "$env:USERPROFILE\.venvs\findback-python\Scripts\python.exe",
    [string]$ApiUrl = "http://localhost:8000"
)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
if (-not (Test-Path $Python)) { throw "Not found: $Python" }

$env:PYTHONPATH = "$repo\src"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:FINDBACK_API_URL = $ApiUrl
$env:FINDBACK_ENV = "dev"
if (Get-NetTCPConnection -LocalPort 8501 -State Listen -ErrorAction SilentlyContinue) {
    throw "Port 8501 is already in use: the FindBack app is probably already running. Open http://localhost:8501 or close the other window."
}
try {
    Invoke-RestMethod -Uri "$ApiUrl/api/v1/health" -TimeoutSec 5 -NoProxy | Out-Null
    # Only a backend on the emulators has the development sign-in. Without it, leave the
    # development links out here too ("preview": a real project, on this computer only).
    $demo = Invoke-WebRequest -Uri "$ApiUrl/api/v1/auth/dev/login" -TimeoutSec 5 -NoProxy -SkipHttpErrorCheck
    if ($demo.StatusCode -eq 404) {
        $env:FINDBACK_ENV = "preview"
        Write-Host "The backend uses a real Firebase project: accounts and posts are saved."
    }
} catch {
    Write-Warning "The backend does not answer at $ApiUrl. Start scripts\run_backend.ps1 first; until then the app says the server cannot be reached."
}
Write-Host "Open http://localhost:8501 in your browser. Stop with Ctrl+C."
Write-Host "FindBack frontend on http://localhost:8501 (API: $ApiUrl)"
& $Python -m streamlit run "src\findback_frontend\streamlit_app.py"

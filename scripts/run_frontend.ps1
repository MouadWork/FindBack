# Local demo frontend (Streamlit). Start scripts\run_backend.ps1 first.
#
#   pwsh -NoProfile -File scripts\run_frontend.ps1
#
# Open http://localhost:8501 (use "localhost", not 127.0.0.1, so the sign-in cookie
# set by the backend on localhost reaches the app).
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
Write-Host "FindBack frontend on http://localhost:8501 (API: $ApiUrl)"
& $Python -m streamlit run "src\findback_frontend\streamlit_app.py"

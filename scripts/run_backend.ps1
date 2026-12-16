# Local demo backend: Firebase emulators (Firestore + Auth) and the FastAPI API.
#
#   pwsh -NoProfile -File scripts\run_backend.ps1
#
# Local only: a "demo-" project, emulators on 127.0.0.1, development profile, no
# production Firebase, no AI provider. Data lives in the emulator and is gone when
# it stops. Press Ctrl+C to stop both the API and the emulators.
param(
    [string]$Python = "$env:USERPROFILE\.venvs\findback-python\Scripts\python.exe",
    [string]$Node = "D:\nodejs\node.exe",
    [string]$FirebaseCli = "$env:APPDATA\npm\node_modules\firebase-tools\lib\bin\firebase.js",
    # Optional: preload that blocks every non-loopback connection of the Firebase CLI.
    [string]$LoopbackGuard = "D:\dev-tmp\findback-python\loopback-only.js",
    [int]$Port = 8000
)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

foreach ($path in @($Python, $Node, $FirebaseCli)) {
    if (-not (Test-Path $path)) { throw "Not found: $path" }
}
if (Test-Path ".env") { throw ".env found: the demo backend must not read it. Move it away first." }

$project = "demo-findback-dev"
$env:FINDBACK_ENV = "dev"
$env:FINDBACK_FIREBASE_PROJECT_ID = $project
$env:FIRESTORE_EMULATOR_HOST = "127.0.0.1:8080"
$env:FIREBASE_AUTH_EMULATOR_HOST = "127.0.0.1:9099"
$env:FINDBACK_FRONTEND_ORIGIN = "http://localhost:8501"
$env:FINDBACK_BACKEND_PUBLIC_URL = "http://localhost:$Port"
$env:PYTHONPATH = "$repo\src"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:NO_UPDATE_NOTIFIER = "1"
foreach ($name in @("FINDBACK_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS")) {
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue
}
if (Test-Path $LoopbackGuard) {
    $env:LOOPBACK_LOG = Join-Path $env:TEMP "findback-cli-blocked.log"
    $env:NODE_OPTIONS = "--require=$($LoopbackGuard.Replace('\', '/'))"
}

$api = "`"$Python`" -m uvicorn findback_backend.main:create_app --factory --host 127.0.0.1 --port $Port --no-proxy-headers"
Write-Host "Starting emulators ($project) and the API on http://localhost:$Port ..."
& $Node $FirebaseCli emulators:exec --only "firestore,auth" --project $project $api

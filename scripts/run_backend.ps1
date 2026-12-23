# Local demo backend: Firebase emulators (Firestore + Auth) and the FastAPI API.
#
#   pwsh -NoProfile -File scripts\run_backend.ps1
#
# Local only: a "demo-" project, emulators on 127.0.0.1, development profile, no
# production Firebase, and no cloud AI unless you ask for it with -Gemini. Data lives in
# the emulator and is gone when it stops. Press Ctrl+C to stop both the API and the emulators.
#
# Optional, all free and local (docs/local_setup.md):
#   -OllamaTextModel qwen2.5:1.5b   local AI through Ollama on 127.0.0.1:11434
#   -OllamaVisionModel qwen3-vl:2b-instruct  local photo check and "Suggest details from the photo"
#   -DetectorModel D:\models\object_detection_yolox_2022nov.onnx
#                                   object detection with the approved YOLOX-S file
# Optional cloud AI, as on the public site:
#   -Gemini                         asks for a Gemini API key (typing is hidden) and uses it until
#                                   the backend stops. It is never saved. Use a key without billing.
# Without them, AI and detection are off and everything else still works.
#
# Before starting, the script checks Java (needed by the emulators), the ports and, when a
# model is named, whether Ollama answers and has it; with -Gemini, whether Google accepts
# the key. It never downloads anything.
# Stop with Ctrl+C in this window: the API and the emulators stop together.
param(
    [string]$Python = "$env:USERPROFILE\.venvs\findback-python\Scripts\python.exe",
    [string]$Node = "D:\nodejs\node.exe",
    [string]$FirebaseCli = "$env:APPDATA\npm\node_modules\firebase-tools\lib\bin\firebase.js",
    # Optional: preload that blocks every non-loopback connection of the Firebase CLI.
    [string]$LoopbackGuard = "D:\dev-tmp\findback-python\loopback-only.js",
    [int]$Port = 8000,
    [string]$OllamaTextModel = "",
    [string]$OllamaVisionModel = "",
    [string]$DetectorModel = "",
    [switch]$Gemini
)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

foreach ($path in @($Python, $Node, $FirebaseCli)) {
    if (-not (Test-Path $path)) { throw "Not found: $path" }
}
if (Test-Path ".env") { throw ".env found: the demo backend must not read it. Move it away first." }
if (-not (Get-Command java -ErrorAction SilentlyContinue)) {
    throw "Java not found: the Firebase emulators need Java 11 or later on the PATH (see docs/local_setup.md)."
}
foreach ($busy in @($Port, 8080, 9099)) {
    if (Get-NetTCPConnection -LocalPort $busy -State Listen -ErrorAction SilentlyContinue) {
        throw "Port $busy is already in use: another FindBack backend or emulator is probably still running. Close its window (Ctrl+C) and try again."
    }
}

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
# Only the switches below turn AI or detection on; inherited values never do.
foreach ($name in @(
        "FINDBACK_AI_PROVIDERS_ENABLED", "FINDBACK_OLLAMA_BASE_URL", "FINDBACK_OLLAMA_ALLOW_PRIVATE_NETWORK",
        "FINDBACK_OLLAMA_TEXT_MODEL", "FINDBACK_OLLAMA_VISION_MODEL", "FINDBACK_DETECTOR_ENABLED",
        "FINDBACK_DETECTOR_MODEL_PATH", "FINDBACK_DETECTOR_MODEL_SHA256", "FINDBACK_DETECTOR_INPUT_SIZE")) {
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue
}
if ($OllamaTextModel -or $OllamaVisionModel) {
    $env:FINDBACK_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
    # A check only: the backend starts either way, and AI features answer "unavailable"
    # until Ollama runs (no restart needed once it does).
    try {
        $tags = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 3 -NoProxy
        $installed = @($tags.models | ForEach-Object { $_.name })
        foreach ($wanted in @($OllamaTextModel, $OllamaVisionModel)) {
            if ($wanted -and ($installed -notcontains $wanted)) {
                Write-Warning "Ollama does not have $wanted. The approved models are qwen2.5:1.5b (text) and qwen3-vl:2b-instruct (photos); install one once with 'ollama pull <name>' (docs/local_setup.md)."
            }
        }
    } catch {
        Write-Warning "Ollama does not answer on 127.0.0.1:11434. Start it (tray icon, or 'ollama serve'). Until then the AI features say 'unavailable'; everything else works."
    }
    if ($OllamaTextModel) {
        $env:FINDBACK_OLLAMA_TEXT_MODEL = $OllamaTextModel
        Write-Host "Local AI (text): Ollama model $OllamaTextModel on 127.0.0.1 (see Diagnostics)."
    }
    if ($OllamaVisionModel) {
        $env:FINDBACK_OLLAMA_VISION_MODEL = $OllamaVisionModel
        Write-Host "Local AI (photos): Ollama model $OllamaVisionModel on 127.0.0.1."
    }
}
if ($Gemini) {
    # Kept in this process and its children only: never in a file, the history or the output.
    $key = ""
    foreach ($attempt in 1..3) {
        $typed = "$(Read-Host -MaskInput -Prompt 'Gemini API key (hidden): paste it and press Enter')"
        # VS Code's terminal hands Ctrl+V to PowerShell as this one control character, which a
        # hidden prompt does not turn into the pasted text. The user pasted, so read it here.
        if ($typed.Contains([char]0x16)) { $typed = "$(Get-Clipboard -Raw)" }
        $typed = ($typed -replace '\p{Cc}', '').Trim(' ', '"', "'")
        # Checked before anything leaves this computer: the clipboard may hold something else.
        if ($typed -notmatch '^[A-Za-z0-9_.-]{20,200}$') {
            Write-Warning "That is not an API key ($($typed.Length) characters). Copy the key in Google AI Studio, then paste it here."
            continue
        }
        # Lists one model name and uses no AI quota.
        try {
            $null = Invoke-RestMethod -Uri "https://generativelanguage.googleapis.com/v1/models?pageSize=1" -Headers @{ "x-goog-api-key" = $typed } -TimeoutSec 10 -NoProxy
            $key = $typed
            Write-Host "Cloud AI: Google Gemini, key accepted. Used only when someone asks for it on a page."
            break
        } catch {
            $status = $_.Exception.Response.StatusCode.value__
            if (-not $status) {
                $key = $typed
                Write-Warning "Google could not be reached to check the Gemini key. The cloud AI needs an internet connection; everything else works."
                break
            }
            $said = try { "$(($_.ErrorDetails.Message | ConvertFrom-Json).error.message)".Replace($typed, "[key]") } catch { "" }
            Write-Warning "Google refused this key (HTTP $status). $said"
        }
    }
    Remove-Variable typed
    if (-not $key) { throw "No working Gemini key. Start again, or leave -Gemini out: everything except the cloud AI works without it." }
    $env:FINDBACK_GEMINI_API_KEY = $key
    Remove-Variable key
}
if (-not ($OllamaTextModel -or $OllamaVisionModel -or $Gemini)) {
    $env:FINDBACK_AI_PROVIDERS_ENABLED = "false"
}
if ($DetectorModel) {
    if (-not (Test-Path $DetectorModel -PathType Leaf)) { throw "Not found: $DetectorModel (run scripts\fetch_detector_model.py)" }
    # The approved OpenCV Zoo YOLOX-S file (docs/model_card.md). Another file fails the check.
    $env:FINDBACK_DETECTOR_ENABLED = "true"
    $env:FINDBACK_DETECTOR_MODEL_PATH = (Resolve-Path $DetectorModel).Path
    $env:FINDBACK_DETECTOR_MODEL_SHA256 = "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"
    $env:FINDBACK_DETECTOR_INPUT_SIZE = "640"
    Write-Host "Object detection: on (hints only)."
}
if (Test-Path $LoopbackGuard) {
    $env:LOOPBACK_LOG = Join-Path $env:TEMP "findback-cli-blocked.log"
    $env:NODE_OPTIONS = "--require=$($LoopbackGuard.Replace('\', '/'))"
}

$api = "`"$Python`" -m uvicorn findback_backend.main:create_app --factory --host 127.0.0.1 --port $Port --no-proxy-headers"
Write-Host "Starting emulators ($project) and the API on http://localhost:$Port ..."
Write-Host "When 'Uvicorn running' appears, start the app in a second window: pwsh -NoProfile -File scripts\run_frontend.ps1"
Write-Host "Optional demo posts, in a third window: python scripts\seed_demo_data.py. Stop with Ctrl+C."
& $Node $FirebaseCli emulators:exec --only "firestore,auth" --project $project $api

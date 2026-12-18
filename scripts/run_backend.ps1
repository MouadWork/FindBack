# Local demo backend: Firebase emulators (Firestore + Auth) and the FastAPI API.
#
#   pwsh -NoProfile -File scripts\run_backend.ps1
#
# Local only: a "demo-" project, emulators on 127.0.0.1, development profile, no
# production Firebase and no cloud AI. Data lives in the emulator and is gone when
# it stops. Press Ctrl+C to stop both the API and the emulators.
#
# Optional, all free and local (docs/local_setup.md):
#   -OllamaTextModel qwen2.5:1.5b   local AI through Ollama on 127.0.0.1:11434
#   -OllamaVisionModel qwen3-vl:2b-instruct  local photo check and "Suggest details from the photo"
#   -DetectorModel D:\models\object_detection_yolox_2022nov.onnx
#                                   object detection with the approved YOLOX-S file
# Without them, local AI and detection are off and everything else still works.
param(
    [string]$Python = "$env:USERPROFILE\.venvs\findback-python\Scripts\python.exe",
    [string]$Node = "D:\nodejs\node.exe",
    [string]$FirebaseCli = "$env:APPDATA\npm\node_modules\firebase-tools\lib\bin\firebase.js",
    # Optional: preload that blocks every non-loopback connection of the Firebase CLI.
    [string]$LoopbackGuard = "D:\dev-tmp\findback-python\loopback-only.js",
    [int]$Port = 8000,
    [string]$OllamaTextModel = "",
    [string]$OllamaVisionModel = "",
    [string]$DetectorModel = ""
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
# Only the switches below turn local AI or detection on; inherited values never do.
foreach ($name in @(
        "FINDBACK_AI_PROVIDERS_ENABLED", "FINDBACK_OLLAMA_BASE_URL", "FINDBACK_OLLAMA_ALLOW_PRIVATE_NETWORK",
        "FINDBACK_OLLAMA_TEXT_MODEL", "FINDBACK_OLLAMA_VISION_MODEL", "FINDBACK_DETECTOR_ENABLED",
        "FINDBACK_DETECTOR_MODEL_PATH", "FINDBACK_DETECTOR_MODEL_SHA256", "FINDBACK_DETECTOR_INPUT_SIZE")) {
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue
}
if ($OllamaTextModel -or $OllamaVisionModel) {
    $env:FINDBACK_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
    if ($OllamaTextModel) {
        $env:FINDBACK_OLLAMA_TEXT_MODEL = $OllamaTextModel
        Write-Host "Local AI (text): Ollama model $OllamaTextModel on 127.0.0.1 (see Diagnostics)."
    }
    if ($OllamaVisionModel) {
        $env:FINDBACK_OLLAMA_VISION_MODEL = $OllamaVisionModel
        Write-Host "Local AI (photos): Ollama model $OllamaVisionModel on 127.0.0.1."
    }
} else {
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
& $Node $FirebaseCli emulators:exec --only "firestore,auth" --project $project $api

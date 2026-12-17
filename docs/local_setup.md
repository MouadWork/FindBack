# Local setup: optional local AI and object detection

FindBack runs completely without AI: browsing, reporting, claims, chats, notifications and
"Compare details (no AI)" all work. This guide adds two optional extras that also run on
your own computer and cost nothing: **local AI** (Ollama) and **object detection**
(YOLOX-S). The start commands themselves are in `docs/demo.md`.

Nothing here is downloaded or started by the app itself. Each step is a command you run
once, on purpose.

## 1. Free-first overview

| Service | Used for | Free local option | Account needed | Free tier, quotas | Payment details needed | Local alternative |
|---|---|---|---|---|---|---|
| Firebase emulators (Firestore, Auth) | All data and sign-in in local use | Yes: the emulators, with a `demo-` project | No | Not applicable: runs on your computer | No | This is the local option |
| Firebase (real project) | Deployment only | No | Yes (a Google account) | The no-cost Spark plan has usage quotas; check the current Firebase pricing page | Not for the Spark plan; a Blaze upgrade does need billing (never done here) | The emulators |
| Ollama + `qwen2.5:1.5b` | Smart search, ownership questions, AI match ranking, chat safety check | Yes | No | Not applicable: runs on your computer | No | This is the local option |
| OpenCV Zoo YOLOX-S model | Object detection hints on photos | Yes | No (downloaded from Hugging Face without signing in) | Not applicable | No | This is the local option |
| Google Gemini API | Optional cloud AI, public data only | No | Yes (a Google account and an API key) | A free tier exists with lower rate limits that Google changes over time; check `ai.google.dev/gemini-api/docs/pricing`. Google's pricing page says free-tier content is used to improve its products | Not verified here; check before use | Ollama |

A limited free tier is not "free forever": quotas and terms can change. FindBack keeps
Gemini off unless you set a key, and never sends private content to it.

## 2. Local AI with Ollama (optional)

What you get: smart search, suggested ownership questions, AI match ranking and the chat
safety check are answered on your own computer. The answers are labelled "Processed on the
FindBack server (local AI)". The automatic photo check and "Suggest details from the photo"
need a model that reads photos; none is set up by this guide, so they keep saying
*unavailable* and you review photos yourself.

1. Install Ollama from `ollama.com` (MIT licence). The Windows installer is about 2 GB and
   installs to your user folder by default. To use another drive, for example D:, run it as
   `OllamaSetup.exe /DIR=D:\Ollama`.
2. Optional: keep the models on another drive. Set the user variable before Ollama starts:

   ```powershell
   [Environment]::SetEnvironmentVariable("OLLAMA_MODELS", "D:\ollama-models", "User")
   ```

3. Download the text model (about 1 GB, Apache 2.0):

   ```powershell
   ollama pull qwen2.5:1.5b
   ```

4. Check it answers on your computer only (Ollama listens on `127.0.0.1:11434` by default):

   ```powershell
   ollama list
   ```

5. Start the backend with local AI (see `docs/demo.md` for the other windows):

   ```powershell
   pwsh -NoProfile -File scripts\run_backend.ps1 -OllamaTextModel qwen2.5:1.5b
   ```

6. Sign in and open **Diagnostics**: "Local AI" should say *Available*. If it says
   *Unavailable*, Ollama is not running or does not have the model.

**What to expect from a 1.5B model.** It is small and fast (a few seconds per answer on a
laptop CPU) but often wrong. In a check on 2026-12-17 it ranked unrelated posts as weak
matches with incorrect reasons and missed an obvious pair. FindBack therefore shows every AI
answer as a suggestion, drops any item ID the model invents, and offers "Compare details (no
AI)" next to it. A larger model with a clear licence would need its own approval.

**Privacy.** Ollama runs on the same computer as the backend. FindBack only talks to it on a
loopback address (or a private address you allow explicitly), ignores proxy settings,
refuses Ollama's "cloud" models and refuses answers made on a remote host.

## 3. Object detection with YOLOX-S (optional)

What you get: after a photo check, the server lists objects it recognises ("backpack
(41%)") and may offer "Use detected category". These are hints: nothing is approved,
published or changed unless you choose to. People are never listed; their boxes become
blur suggestions.

1. Download and verify the approved model once, into a folder **outside** the project:

   ```powershell
   & "$env:USERPROFILE\.venvs\findback-python\Scripts\python.exe" scripts\fetch_detector_model.py D:\models
   ```

   It downloads `object_detection_yolox_2022nov.onnx` (35,858,002 bytes) from the OpenCV Zoo,
   checks its size and SHA-256, and prints the settings to use. An existing file is never
   overwritten. Licence and limits: `docs/model_card.md`.

2. Start the backend with detection (it can be combined with `-OllamaTextModel`):

   ```powershell
   pwsh -NoProfile -File scripts\run_backend.ps1 -DetectorModel D:\models\object_detection_yolox_2022nov.onnx
   ```

3. Diagnostics should say "A verified model is set up". A missing or changed file is
   refused and detection stays off.

With your own `.env` instead of the script, set:

```
FINDBACK_DETECTOR_ENABLED=true
FINDBACK_DETECTOR_MODEL_PATH=D:\models\object_detection_yolox_2022nov.onnx
FINDBACK_DETECTOR_MODEL_SHA256=c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063
FINDBACK_DETECTOR_INPUT_SIZE=640
FINDBACK_OLLAMA_TEXT_MODEL=qwen2.5:1.5b
```

## 4. Turning things off

- Start the backend without `-OllamaTextModel` or `-DetectorModel`: local AI and
  detection are off, and every feature still works.
- `FINDBACK_AI_PROVIDERS_ENABLED=false` keeps every AI provider off, whatever else is set.
- Stop Ollama from its tray icon. Uninstall it from Windows settings; delete the models
  folder yourself if you moved it.

# Local setup: optional local AI and object detection

For a developer's computer or a private server. **Visitors of a deployed FindBack need none of
this**: detection runs on the server, and AI help comes from Gemini when the owner sets a key
([deployment.md](deployment.md)).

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
| Ollama + `qwen2.5:1.5b` | Smart search, ownership questions, the AI check of matches, chat safety check | Yes | No | Not applicable: runs on your computer | No | This is the local option |
| Ollama + `qwen3-vl:2b-instruct` | Automatic photo check, "Suggest details from the photo" | Yes | No | Not applicable: runs on your computer | No | This is the local option |
| OpenCV Zoo YOLOX-S model | Object detection hints on photos | Yes | No (downloaded from Hugging Face without signing in) | Not applicable | No | This is the local option |
| Google Gemini API | Optional cloud AI for visitors, only with their consent for each request | No | Yes (a Google account and an API key) | A free tier exists with lower rate limits that Google changes over time; check `ai.google.dev/gemini-api/docs/pricing`. Google's pricing page says free-tier content is used to improve its products | Not verified here; check before use | Ollama |

A limited free tier is not "free forever": quotas and terms can change. FindBack keeps
Gemini off unless you set a key, and never sends private content to it.

### What each feature needs (audited 2026-12-18)

All runtime dependencies are open-source Python packages pinned in `uv.lock`; none is a
paid service. Streamlit's usage statistics and FastAPI's telemetry are switched off.

| Needs | Features | Cost |
|---|---|---|
| **Only this computer** (Python environment, Node.js, Java and `firebase-tools`, installed once; the first emulator start downloads the emulator files once) | Everything in local use: dev sign-in, browse, keyword search, reports with photo review and blur, "Compare details (no AI)", claims, chats, hand-over, notifications, My posts, reporting a post or chat, account export and deletion. No internet is needed afterwards | Free |
| **Firebase emulators** (part of the line above) | All data and sign-in in local use; data is lost when they stop | Free |
| **Ollama + `qwen2.5:1.5b`** (optional, local) | Smart search by AI, suggested ownership questions, the AI check of matches, the chat safety check. Without it: keyword search, fixed questions, a 503 that points to "Compare details (no AI)", fixed rules for the safety check | Free; about 1 GB of disk |
| **Ollama + `qwen3-vl:2b-instruct`** (optional, local) | Automatic photo check, "Suggest details from the photo". Without it: both say *unavailable* and you review the photo yourself | Free; about 1.9 GB of disk and a GPU for usable speed |
| **YOLOX-S file** (optional, local) | Object hints and person boxes as blur suggestions. Without it: no hints, the face finder still suggests areas | Free; 36 MB |
| **Gemini API key** (optional, cloud) | Matching, photo suggestions, smart search, ownership questions and the scam check, only when the user agrees to that one use | Free quota with limits. Without billing on the key's project, a used-up quota is refused, not charged; never required |
| **Production Firebase project** | Real email accounts and optional Google sign-in, data that survives restarts, a deployment | Spark plan is free within quotas; backups and scheduled exports need billing (`docs/deployment_readiness.md`) |
| **A host** | Running the app for other people over HTTPS | A free Render web service is prepared (`docs/deployment.md`), with little power and a sleep after 15 minutes; not needed for local use |

The app never downloads a model and never calls Gemini without a key. In local use it calls no
cloud service, unless you start the backend with `-Gemini`: it then asks for a key (typing is
hidden, nothing is saved) and uses Gemini only when you ask for it on a page.

## 2. Local AI with Ollama (optional)

What you get: smart search, suggested ownership questions, the AI check of possible
matches and the chat safety check are answered on your own computer by a text model. A
second, optional model reads photos for the automatic photo check and "Suggest details
from the photo". Answers are labelled "Processed on the FindBack server (local AI)".
Without the photo model those two features say *unavailable* and you review photos
yourself.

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

   Optional, the photo model (1.9 GB, Apache 2.0 according to Qwen and the model's own
   metadata; needs Ollama 0.12.7 or later):

   ```powershell
   ollama pull qwen3-vl:2b-instruct
   ```

   Use the **`-instruct`** tag. The plain `qwen3-vl:2b` tag is the "thinking" variant:
   it spends its whole answer budget thinking and never answers in time (measured
   2026-12-18, `docs/vision_evaluation.md`).

4. Check it answers on your computer only (Ollama listens on `127.0.0.1:11434` by default):

   ```powershell
   ollama list
   ```

5. Start the backend with local AI (see `docs/demo.md` for the other windows):

   ```powershell
   pwsh -NoProfile -File scripts\run_backend.ps1 -OllamaTextModel qwen2.5:1.5b -OllamaVisionModel qwen3-vl:2b-instruct
   ```

   Either switch works alone. Both models loaded together used 5.0 GB of graphics memory
   (3.4 GB and 1.6 GB, both fully on the GPU; 5,846 of 6,144 MiB in use with the desktop,
   measured 2026-12-18 on an RTX 2060 with 6 GB). On a computer with less graphics memory
   or none, answers take longer, and the 25-second limit may be reached on photos.

6. Sign in and open **Diagnostics**: "Local AI" should say *Available*. If it says
   *Unavailable*, Ollama is not running or does not have the model.

**What to expect from these small models.**
- `qwen2.5:1.5b` ranked whole match lists badly, so matching now asks it only to rate one
  pair at a time; that measured far better (`docs/matching_evaluation.md`). Its
  explanations are never shown: a match is explained by the server's comparison.
- `qwen3-vl:2b-instruct` described all 10 test photos with a fitting category, but its
  privacy check called every photo safe, **including the three showing people** and one
  with a clear face (`docs/vision_evaluation.md`). Object detection and the face finder
  marked two of those three for blurring. **Always review every photo yourself.**
- Its suggested title or description is left empty when it mentions a person, and the
  page says so. On a heavily blurred photo it can also suggest something vague (for
  example the title "lost and found" with category "Other"); edit or ignore it.
- Every AI answer is shown as a suggestion. A larger model would need its own approval.

**Privacy.** Ollama runs on the same computer as the backend. FindBack only talks to it on a
loopback address (or a private address you allow explicitly), ignores proxy settings,
refuses Ollama's "cloud" models and refuses answers made on a remote host.

## 3. Object detection with YOLOX-S (optional)

What you get: after a photo check, the server lists objects it recognises ("backpack
(41%)") with a numbered box, and you pick the one your post is about. These are hints: nothing is approved,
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
FINDBACK_OLLAMA_VISION_MODEL=qwen3-vl:2b-instruct
```

## 4. Turning things off

- Start the backend without `-OllamaTextModel`, `-OllamaVisionModel` or `-DetectorModel`:
  local AI and detection are off, and every feature still works.
- `FINDBACK_AI_PROVIDERS_ENABLED=false` keeps every AI provider off, whatever else is set.
- Stop Ollama from its tray icon. Uninstall it from Windows settings; delete the models
  folder yourself if you moved it.
- Remove a model with `ollama rm qwen3-vl:2b-instruct` (or `qwen2.5:1.5b`).

## 5. Troubleshooting

| What you see | Likely cause | What to do |
|---|---|---|
| Diagnostics: "Local AI" *Unavailable* | Ollama is not running, or a named model is not pulled | Start Ollama (tray icon, or `ollama serve`); check `ollama list` shows every model you named |
| "The AI check is unavailable on this server right now" on Matches | No text model, Ollama stopped, or one rating failed | Use "Compare details (no AI)"; start Ollama; the first answer after Ollama starts can take longer than usual |
| "Suggest details" says it is unavailable | No photo model named, or the answer took more than 25 s | Start with `-OllamaVisionModel qwen3-vl:2b-instruct`; never the plain `qwen3-vl:2b` tag (thinking variant) |
| The first AI answer after a restart is slow or fails | Ollama loads the model into memory on first use; a restart of Ollama itself took up to about 90 s on this laptop | Wait and try again; later answers are fast |
| Diagnostics: detection "not set up" | `-DetectorModel` not given, the file is missing, or its SHA-256 differs | Run `scripts\fetch_detector_model.py` again into an empty folder; never rename another model to that file name |
| `Not found: ...node.exe` or `firebase.js` when starting the backend | Node.js or firebase-tools are elsewhere | Pass `-Node` and `-FirebaseCli` to `run_backend.ps1` |
| `.env found: the demo backend must not read it` | A `.env` file is in the project folder | Move it out of the folder; the demo uses emulators only |
| Port 8000, 8080, 9099 or 8501 in use | Another backend, emulator or Streamlit is still running | Close that window, or pass `-Port` to `run_backend.ps1` |
| The backend window shows `WARNING: Ollama does not answer` or `does not have <model>` | Checked before start; nothing is downloaded | Start Ollama, or `ollama pull` the approved model named in the warning; the backend picks it up without a restart |
| `Java not found` or `Port … is already in use` when starting | The emulators need Java; another backend or app is still running | Install Java 11+; close the other window with Ctrl+C |
| Signed out after restarting the backend | Emulator data (accounts, sessions) lives in memory and is gone after a restart | Sign in again; run `scripts\seed_demo_data.py` for demo posts |

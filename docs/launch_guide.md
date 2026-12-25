# Launch FindBack on Windows (local)

This guide is for developers and for a demonstration on one computer. Visitors of a deployed
FindBack install nothing: see [deployment.md](deployment.md).

Everything runs on your computer: the Firebase emulators hold the data, FastAPI serves the
API, Streamlit shows the app. No account, key or payment is needed. Data disappears when
the backend stops. To keep it, use your own Firebase project instead (window 1, last example).

## Once

Already done on this computer; on a new one see `docs/local_setup.md` and `docs/demo.md`:
- the Python environment in `%USERPROFILE%\.venvs\findback-python`;
- Node.js in `D:\nodejs` and `firebase-tools` (`npm install -g firebase-tools`);
- Java 11 or later on the PATH;
- optional: Ollama with `ollama pull qwen2.5:1.5b` and `ollama pull qwen3-vl:2b-instruct`;
- optional: the detector file, fetched once with
  `& "$env:USERPROFILE\.venvs\findback-python\Scripts\python.exe" scripts\fetch_detector_model.py D:\dev-tmp\findback-python\models`.

## Every time

Open three PowerShell windows in the project folder
(`D:\master_data_ia_1y\Master_data_ia\python_prj\FindBack-Python`).

**Window 1, the backend.** Choose one line:

```powershell
# Everything: local text AI, photo AI and object detection
pwsh -NoProfile -File scripts\run_backend.ps1 -OllamaTextModel qwen2.5:1.5b -OllamaVisionModel qwen3-vl:2b-instruct -DetectorModel D:\dev-tmp\findback-python\models\object_detection_yolox_2022nov.onnx

# Cloud AI instead of Ollama, as on the public site: asks for a Gemini key and never saves it
pwsh -NoProfile -File scripts\run_backend.ps1 -Gemini -DetectorModel D:\dev-tmp\findback-python\models\object_detection_yolox_2022nov.onnx

# No AI and no detection (everything else works)
pwsh -NoProfile -File scripts\run_backend.ps1

# Your REAL Firebase project, with cloud AI: accounts and posts are saved and stay
pwsh -NoProfile -File scripts\run_backend.ps1 -FirebaseKeyFile D:\keys\service-account.json -Gemini -DetectorModel D:\dev-tmp\findback-python\models\object_detection_yolox_2022nov.onnx
```

With `-FirebaseKeyFile` there are no emulators (Java and Node.js are not needed), no demo posts and
no sign-in without a password. The file is the project's service account key (put in your own
path): never share it or copy it into the project folder.

Wait for `Uvicorn running on http://127.0.0.1:8000`. The script warns, before starting, if
Ollama does not answer or lacks a model, and stops with a message if Java is missing or a
port is taken. Ollama itself starts from its tray icon (or `ollama serve`); the backend
picks it up when it comes, without a restart.

**Window 2, the app:**

```powershell
pwsh -NoProfile -File scripts\run_frontend.ps1
```

Then open **http://localhost:8501** (use `localhost`, not `127.0.0.1`).

**Window 3, optional demo posts** (12 posts labelled "Demo data"):

```powershell
& "$env:USERPROFILE\.venvs\findback-python\Scripts\python.exe" scripts\seed_demo_data.py
```

**Stop:** Ctrl+C in window 2, then in window 1 (the API and the emulators stop together).

## Try it (about 10 minutes)

Use two browser profiles (or a normal and a private window) for two people.

1. **Guest:** open Browse, search "earbuds", open a post. Private details never show.
2. **Sign in** as person A: "Create an account" with any email address and a password of 8
   characters or more (nothing is sent; the account lives in the emulator), or "Sign in (local
   demo)" without a password.
3. **Report a found item** with a photo: "Check this photo", pick the numbered object the post
   is about or draw a box around it, drag on the photo to blur areas, confirm the review and
   approve. "Suggest details from the photo" needs the photo model or a Gemini key; it leaves
   the title and description empty if the suggestion describes a person. Add an ownership
   question.
4. **Sign in as person B** in the other window. Find the post, answer the question,
   send a claim. Try "Report this post" on someone else's post.
5. **Person A:** Claims, accept the claim, open the chat, write a message.
6. **Person B:** reply in Chats; try "Check for scam signs" (fixed rules without an AI).
7. **Person A:** confirm the hand-over in the chat; the post becomes Returned.
8. **Matching:** open a lost post, press "Compare details (no AI)", then
   "Find possible matches" (needs the text model).
9. **Notifications** and **My posts** (edit, mark returned, delete).
10. **Privacy & AI:** download your data; optionally delete the account (type `DELETE`).
11. **Diagnostics** shows what is switched on.

## When something does not work

| What you see | What to do |
|---|---|
| "The FindBack server cannot be reached" | Window 1 is not running or still starting; wait for `Uvicorn running` |
| AI features say "unavailable" | Start Ollama; check `ollama list`; the backend needs no restart |
| Diagnostics: "Local AI" unavailable although search uses AI | One of the named models is missing (the backend window warned which) |
| Signed out after restarting the backend | Expected with the emulators: accounts live in memory. Sign in again, seed again |
| "Firebase could not be reached with this file" | No internet connection, or the service account key was deleted in the Firebase console |
| More | `docs/local_setup.md`, section 5 |

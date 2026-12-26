# FindBack

**Lost something? Found something?** FindBack is a lost-and-found platform. People post what
they lost or found, the app helps to match the posts, the owner proves that an item is theirs,
and both agree on a safe hand-over in a private chat.

It is written in Python: a **Streamlit** website on top of a **FastAPI** backend, with
**Firebase** for accounts and data, **YOLOX** to detect objects in photos, and optional AI from
**Google Gemini** or a local **Ollama**. Visitors only need a browser.

![FindBack's welcome page](docs/images/landing.png)

| Browse | Chat and hand-over |
|---|---|
| ![Browsing lost and found items](docs/images/browse.png) | ![A chat about an accepted claim](docs/images/chat.png) |
| **Sign-in** | **On a phone** |
| ![The sign-in page](docs/images/sign-in.png) | ![FindBack on a phone](docs/images/mobile.png) |

The posts in the pictures are demo data.

## Try it now

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/MouadWork/FindBack?quickstart=1)

FindBack starts in your browser with demo posts. No key and no registration, only a GitHub account;
the first start takes several minutes. If no new tab opens then, hold Ctrl (Cmd on a Mac) and click the
address in the terminal. With Docker instead:

```shell
docker build -f demo/Dockerfile -t findback-demo .
docker run --rm -p 8600:8600 findback-demo      # then open http://localhost:8600
```

**[demo/README.md](demo/README.md)** has a five-minute tour through both sides of a claim.

## Contents

[Try it now](#try-it-now) ·
[Features](#features) ·
[What needs AI](#what-works-without-ai-and-what-needs-it) ·
[Architecture](#architecture) ·
[Run it on your computer](#run-it-on-your-computer) ·
[Firebase](#firebase) ·
[Cloud AI](#cloud-ai-google-gemini) ·
[Local AI](#local-ai-with-ollama-optional) ·
[Object detection](#object-detection-yolox) ·
[Deployment](#deployment) ·
[Privacy and security](#privacy-and-security) ·
[Limitations](#limitations) ·
[Development](#development) ·
[Authors](#authors)

## Features

1. **Accounts.** Register with an email address, sign in, sign out, recover a password. Google
   sign-in appears when it is configured.
2. **Report** a lost or found item in guided steps, with or without a photo.
3. **Choose the object.** Detected objects get numbered boxes on the photo. The visitor picks the
   one the post is about, or draws around it if it was not detected.
4. **Blur editor.** Draw, move, resize and remove blur areas on the photo with a mouse or a
   finger, with undo, reset and a live preview. Suggested areas start switched off, and nothing is
   published before the visitor approves the result.
5. **Suggested details.** A vision model proposes a title, category, colour, brand and description
   for the chosen object only. Everything stays editable, and what it cannot see stays empty.
6. **Browse and search** by words and filters, or in a sentence with smart search.
7. **Matching.** Compare a post with others by fixed rules, or ask an AI to check the best pairs.
8. **Claims.** The claimant answers the finder's questions; the finder accepts or declines.
9. **Chat, hand-over and safety.** A private chat opens for an accepted claim. It warns about
   common scams, and the finder confirms the hand-over.
10. **Notifications**, **My posts** (edit, mark returned, delete) and **reports** of bad posts.
11. **Your data.** Download everything, or delete the account.

[FEATURES.md](FEATURES.md) says where each feature lives in the code.

## What works without AI, and what needs it

| Feature | Without any AI | With cloud AI (Gemini) | With local AI (Ollama) |
|---|---|---|---|
| Accounts, posts, claims, chats, notifications, your data | Yes | | |
| Object detection and blur editor | Yes: YOLOX runs inside the server | | |
| Search | Words, filters and fixed rules | Smart search in a sentence | Smart search in a sentence |
| Matching | "Compare details" by fixed rules | AI check of the best pairs | AI check of the best pairs |
| Ownership questions | Ready-made questions | Questions about this item | Questions about this item |
| Chat safety check | Fixed rules for known scam patterns | Reads the messages with email addresses, links and long numbers removed | Reads the messages |
| Suggest details from the photo | Not available, the visitor types them | Yes | Yes |
| Automatic check for sensitive photos | Not available, the visitor reviews the photo | Never sent to the cloud | Yes, but unreliable ([measured](docs/vision_evaluation.md)) |

The website asks the server what is available and offers only that. When a feature has no AI,
or the free allowance of the day is used up, the page says so. It never shows an invented result.

![The Privacy & AI page shows what works on this server right now](docs/images/privacy.png)

The picture shows a server without any AI: search, questions and the safety check still work.

## Architecture

```mermaid
flowchart LR
    B[Browser] -->|HTTPS| N[nginx<br/>one public address]
    N -->|"pages"| S[Streamlit<br/>findback_frontend]
    N -->|"/api/v1"| A[FastAPI<br/>findback_backend]
    S -->|HTTP and session| A
    A --> P[Access policies] --> R[(Firestore)]
    A --> F[Firebase Authentication]
    A --> Y[YOLOX-S<br/>on the server's CPU]
    A -->|only with consent| G[Gemini API]
    A -.->|optional, local| O[Ollama]
```

- **Frontend** (`src/findback_frontend`): pages in `views/`, one design system in `ui/theme.py`. It
  holds no business rule and no key. It calls the API with the visitor's session.
- **Backend** (`src/findback_backend`): routers, then services, then access policies, then
  Firestore repositories. AI, imaging, detection and sign-in are separate packages.
- **Contracts** (`src/findback_contracts`): Pydantic models used by both sides.

| Area | Technology |
|---|---|
| Language | Python 3.13, dependencies locked with [uv](https://docs.astral.sh/uv/) |
| Website | Streamlit 1.68, with an own component for the photo editor |
| API | FastAPI, Pydantic 2, uvicorn |
| Accounts and data | Firebase Authentication, Cloud Firestore (Admin SDK on the server) |
| Photos | Pillow, OpenCV |
| Detection | YOLOX-S (ONNX) through OpenCV DNN |
| AI | Google Gemini (`google-genai`), Ollama |
| Quality | pytest, Ruff, mypy in strict mode, Firebase emulators, GitHub Actions |

Details: [docs/architecture.md](docs/architecture.md) and [docs/api.md](docs/api.md).

## Run it on your computer

For development on Windows, without any account or key. Data lives in the Firebase emulators and
disappears when they stop. The full guide is [docs/launch_guide.md](docs/launch_guide.md).

**Once:** install Python 3.13, Node.js, Java 11 or later, then:

```powershell
npm install -g firebase-tools
python -m pip install --user uv
$env:UV_PROJECT_ENVIRONMENT = "$HOME\.venvs\findback-python"   # outside the repository
$env:UV_LINK_MODE = "copy"
python -m uv sync --locked

# Optional, 36 MB: the detection model, checked against its published SHA-256
& "$HOME\.venvs\findback-python\Scripts\python.exe" scripts\fetch_detector_model.py D:\models
```

**Every time,** in two windows:

```powershell
# 1. Emulators and API (leave out -DetectorModel to run without detection)
pwsh -NoProfile -File scripts\run_backend.ps1 -DetectorModel D:\models\object_detection_yolox_2022nov.onnx

# 2. Website
pwsh -NoProfile -File scripts\run_frontend.ps1
```

Open **http://localhost:8501**. For demo posts, run `scripts\seed_demo_data.py` with the same Python.

## Firebase

| `FINDBACK_ENV` | `dev` (and `test`) | `preview` | `prod` |
|---|---|---|---|
| Project | `demo-findback-dev`, on the local emulators | Your own project, free Spark plan | The same |
| Accounts | Auth emulator, plus a sign-in without password | Email and password; Google if configured | The same |
| Data | Firestore emulator, in memory | Cloud Firestore | The same |
| Where the site is | This computer | This computer only | A public HTTPS address |

They never mix. With a real project the server refuses to start with an emulator address, a `demo-`
project or a missing setting, and in development it refuses a real project. There is no fallback to
another database.

**Your own Firebase project** needs **Email/Password** sign-in turned on (Authentication, Sign-in
method), a Firestore database, and the rules and indexes of this repository:

```powershell
firebase deploy --only firestore --project <your project ID>
```

**To use it from your computer,** download a service account key (Project settings, Service accounts),
keep it outside this folder and give it to nobody. Then, in two windows:

```powershell
pwsh -NoProfile -File scripts\run_backend.ps1 -FirebaseKeyFile D:\keys\service-account.json
pwsh -NoProfile -File scripts\run_frontend.ps1
```

Accounts and posts are then saved in your project and are still there after a restart. For a public
address, see [Deployment](#deployment).

The [Firestore rules](firestore.rules) refuse every request from a browser. Only the backend reads
and writes, after checking the session and the access policy.

## Cloud AI: Google Gemini

Set `FINDBACK_GEMINI_API_KEY` on the server, with a key from
[Google AI Studio](https://aistudio.google.com/) in a project **without billing**. It serves smart
search, the match check, ownership questions, the chat safety check and photo suggestions.

- **Consent for each request.** The button or the box says that Gemini is used and what is sent.
- **Never sent:** original photos, private details, claim answers, or who is asking.
- **Limits:** 10 AI requests a minute and 40 in 24 hours per user, 200 Gemini calls a day for
  everybody together (`FINDBACK_GEMINI_DAILY_CAP`), 25 seconds per call, small images only.
- **Free quotas are limited and Google may change them.** On the free plan, Google may use what it
  receives to improve its products. FindBack tells visitors so.

The model is `gemini-3.5-flash-lite` unless `FINDBACK_GEMINI_MODEL` names another.

## Local AI with Ollama (optional)

Only for development or a private server. **Visitors never need it.** On the server's computer:

```powershell
ollama pull qwen2.5:1.5b            # text, about 1 GB
ollama pull qwen3-vl:2b-instruct    # photos, about 1.9 GB
pwsh -NoProfile -File scripts\run_backend.ps1 -OllamaTextModel qwen2.5:1.5b -OllamaVisionModel qwen3-vl:2b-instruct
```

Nothing then leaves the computer. If a cloud key is set too, the local model answers first. More in
[docs/local_setup.md](docs/local_setup.md).

## Object detection: YOLOX

The server runs **YOLOX-S** on its own CPU. Photos are not sent anywhere for this. It looks at the
whole photo and, by default, also at four overlapping parts of it, which finds more small objects.
Duplicates are merged, and each object gets a category, a confidence, a box and its own number.

Measured with the tool of this repository on 70 crowded photos of the public COCO val2017 set with
1,093 labelled objects (a match is an overlap of at least 0.5 with the right label):

| Setting | Precision | Recall | mAP@0.5 |
|---|---|---|---|
| Before: whole photo, confidence 0.35, at most 10 objects | 0.77 | 0.38 | 0.38 |
| **Now: whole photo and 4 parts, confidence 0.30, at most 25** | 0.64 | **0.49** | **0.44** |
| Small server: whole photo, confidence 0.30, at most 25 | 0.66 | 0.46 | 0.41 |

So it finds more of the objects than before and also makes more wrong suggestions, which is why the
visitor chooses. It still misses about half of the labelled objects in these crowded scenes. It
knows only COCO's 80 kinds of object: backpacks, phones, laptops, bottles, umbrellas or books, but
**not keys, wallets, glasses, earbuds or cards**. For those, the visitor draws around the object.

Detection never publishes a post, approves a photo or decides who owns something. People are never
listed as objects; they become suggested blur areas. The method, the licence and the alternatives
are in [docs/model_card.md](docs/model_card.md) and
[docs/detector_evaluation.md](docs/detector_evaluation.md).

## Deployment

The repository contains a [Dockerfile](Dockerfile) (nginx, API and website in one container) that
runs as a free web service on Render. **[docs/deployment.md](docs/deployment.md)** is the
step-by-step guide, with every setting, the health checks and what to expect on a free plan.

GitHub stores the code. It does not run the app, and GitHub Pages cannot.

| | State on 2026-12-25 |
|---|---|
| Offline test suite, on GitHub Actions (Linux) | Passed |
| Main journeys on the Firebase emulators, in Chrome | Checked |
| Production container, started locally with 512 MB of memory | Checked, with throwaway keys |
| A real Firebase project, from the owner's computer | Checked: registration, sign-in, post, claim, chat, hand-over, data kept after a restart, account deletion. Whether the emails arrive is **not checked** |
| Demo container ([demo/](demo/README.md)) | Checked with Docker and the dev container tool, also behind a stand-in for the Codespaces proxy; in GitHub Codespaces itself **not checked** |
| Google sign-in by a real person | **Not checked** |
| Gemini, with a real key | A smart search and photo suggestions worked on the owner's computer (2026-12-23); the other uses are **not checked** |
| Public website | **Not deployed yet**: it needs the owners' Render and Firebase accounts |

## Privacy and security

- The original photo is never stored. Only the thumbnail that the visitor approved is, without
  location or camera data, and with the chosen areas blurred.
- Private details about an item are shown to its owner only, claim answers to the two people
  concerned. Neither ever goes to an AI.
- Passwords go to Firebase Authentication and are never stored or logged by FindBack.
- The session cookie cannot be read by scripts; in production it is bound to one HTTPS address.
- Every request is checked on the server: who is signed in, and whether they may do this.
- Limits apply to sign-in, writing, uploads (10 MB) and AI.
- No secret is in the repository or reaches the browser. `.env` files and models are ignored by Git.

More in [docs/privacy.md](docs/privacy.md) and [docs/security.md](docs/security.md).

## Limitations

- See the table above for what has not been checked against real cloud services.
- A free host sleeps when nobody visits (the next visit waits about a minute), has little memory and
  takes several seconds to detect objects.
- Faces, codes and cards are only suggested for blurring, and some are missed. The visitor's own
  review is the real protection.
- The chat safety check can miss a scam and can mark an innocent message.
- AI suggestions can be wrong. They are never applied without the visitor.
- Limits are counted in memory by one server process and start again when it restarts.
- Nothing is deleted automatically after a time; owners must decide on retention periods.
- The interface is in English.

The complete list is in [docs/known_issues.md](docs/known_issues.md).

## Development

```powershell
python -m uv run --no-sync ruff check .
python -m uv run --no-sync ruff format --check .
python -m uv run --no-sync mypy
python -m uv run --no-sync pytest tests/backend/unit      # or any other part of tests/
```

The offline tests block network access. Tests in `tests/backend/integration` need the emulators:

```powershell
firebase emulators:exec --only firestore,auth --project demo-findback-test "python -m uv run --no-sync pytest -m integration"
```

`tests/architecture/test_live_rehearsal.py` takes about 55 minutes; leave it out with `--ignore`.

| Path | Contents |
|---|---|
| `src/findback_frontend/`, `src/findback_backend/`, `src/findback_contracts/` | Website, API, shared models |
| `deploy/`, `Dockerfile`, `render.yaml` | Production container |
| `demo/`, `.devcontainer/` | Container with demo posts, for Codespaces or Docker |
| `scripts/` | Start scripts, demo data, model download |
| `tests/`, `tests_live/` | Tests; opt-in checks against a real Firebase project |
| `docs/` | Documentation. [Project history and measurements](docs/project_history.md), [progress](docs/implementation_progress.md) |

[.env.example](.env.example) lists every setting. Settings are named there and never filled in.

## Authors

- **Mouad Talibi** ([@MouadWork](https://github.com/MouadWork))
- **MAmine_azaouaghe** ([@MAminezzz](https://github.com/MAminezzz))

See also [AUTHORS.md](AUTHORS.md). Licence: Apache 2.0, as declared in `pyproject.toml`. The YOLOX-S
model comes from the OpenCV Zoo, which publishes it under Apache 2.0
([review](docs/yolox_licence_review.md)).

# FindBack: features and how they are built

FindBack is a campus lost-and-found platform. People report what they lost or found, the
app helps match lost and found posts, and owners prove an item is theirs before a
private hand-over. Everything runs locally and free: no paid service or API key is needed.

## Architecture in one picture

```
Browser ──> Streamlit frontend (src/findback_frontend)
               │  HTTP + session cookie, typed contracts (src/findback_contracts)
               ▼
            FastAPI backend (src/findback_backend)
               ├── Firestore + Firebase Auth (local emulators in development)
               ├── Ollama: qwen2.5:1.5b (text) and qwen3-vl:2b-instruct (photos), optional
               └── YOLOX-S ONNX object detector, optional, checksum-pinned
```

- **Frontend:** Streamlit pages in `views/`, one design system in `ui/theme.py`, shared
  components in `ui/components.py`. The frontend holds no business rules: it calls the API.
- **Backend:** routers (`api/routers/`) → services (`services/`) → policies (`policies/`,
  who may do what) → repositories (`repositories/`, Firestore).
- **Contracts:** Pydantic models shared by both sides, so a request or response that does
  not match is refused on both ends.

## Features

| Feature | What the user sees | How it is built |
|---|---|---|
| Guest browsing | Browse and search posts without an account; private details never show | `GET /items` returns public fields only (`ItemPublic`) |
| Sign-in and sign-out | Google sign-in in production; a branded development sign-in locally | `api/routers/auth.py`, `auth_dev.py`; Firebase session cookie, Origin checks, sign-out tickets |
| Dashboard | Live counts, newest posts, shortcuts (report lost/found, search, my posts, notifications) | `views/dashboard.py` |
| Report lost or found | A guided form in steps: sign in, photo, details, publish | `views/report.py`, `POST /items` |
| Photo check | The server checks the photo before anything is published | `POST /photos/check`, `services/photos.py` |
| Object detection | Numbered boxes around detected objects; the user picks the object being reported | YOLOX-S in `vision/onnx_yolox.py`, loaded once and verified by SHA-256; picker in `ui/photo_tools.py` |
| Privacy blur | Draw, move and resize blur areas; accept or reject suggested areas; preview | `ui/photo_tools.py` (blur editor), `POST /photos/redact` blurs on the server |
| Person protection | People are never listed as objects, only suggested as areas to blur | `vision/labels.py`, `contracts/detections.py` |
| Suggest details | The photo model suggests title, category, colour and description of the chosen object | `POST /photos/describe` with `focus`; the approved thumbnail is cropped to the object; `ai/tasks/describe_photo.py` |
| Search | Keyword search and filters; smart search in plain language with local AI | `services/search.py`, `search/basic_intent.py`, Ollama text model |
| Matching | "Compare details (no AI)" and an AI check that combines rules and the local model | `matching/simple.py`, `services/matches.py`, `ai/tasks/` |
| Ownership questions | The finder asks questions only the owner can answer; AI can suggest some | `POST /ai/ownership-questions` |
| Claims | Claim an item by answering its questions; the finder accepts or declines | `services/claims.py`, `views/claims.py` |
| Chat and hand-over | A private chat opens on acceptance; scam check; the finder confirms the hand-over | `services/chats.py`, `views/chats.py` |
| Reports | Report a post or a chat for review | `POST /reports`, `views/reporting.py` |
| Notifications | Unread count in the sidebar; claims and messages | `services/notifications.py`, `views/notifications.py` |
| My posts | Edit, mark returned or delete your own posts | `views/my_posts.py`, `PUT`/`DELETE /items/{id}` |
| Privacy and AI | Download all your data; delete your account by typing DELETE | `services/account.py`, `views/privacy.py` |

## Local AI and detection

- **Free and local by default.** Ollama runs on the computer; nothing is sent to the cloud.
- **Optional cloud AI (Gemini)** stays off unless a key is configured, and then only with
  the user's explicit consent for each request.
- **Safe fallbacks.** If Ollama is stopped, search falls back to keywords, matching to the
  rule-based comparison, and the app says "unavailable" instead of inventing results.
- **Detection is a hint only.** It never approves a photo or a report; the user reviews
  and approves every photo.

## Security and privacy

- Server-side authorization for every action (`policies/`), user data isolation, rate
  limits, upload validation, strict security headers and CSP.
- Original photos are never stored: only the blurred thumbnail the user approved.
- Private details and claim answers never enter AI prompts.

## Quality

- More than 3,700 offline tests and 260 Firebase emulator tests; Ruff, formatting and
  strict mypy; CI workflow in `.github/workflows/checks.yml`.
- How to run the app: [docs/launch_guide.md](docs/launch_guide.md).

## Authors

- **Mouad Talibi** ([@MouadWork](https://github.com/MouadWork))
- **MAmine_azaouaghe** ([@MAminezzz](https://github.com/MAminezzz))

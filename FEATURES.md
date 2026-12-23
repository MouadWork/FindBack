# FindBack: features and how they are built

FindBack is a lost-and-found platform. People report what they lost or found, the app helps
match lost and found posts, and owners prove an item is theirs before a private hand-over.
Visitors only need a browser. No feature needs a paid service.

## Architecture in one picture

```
Browser ──> Streamlit frontend (src/findback_frontend)
               │  HTTP + session cookie, typed contracts (src/findback_contracts)
               ▼
            FastAPI backend (src/findback_backend)
               ├── Firestore + Firebase Auth (local emulators in development)
               ├── YOLOX-S ONNX object detector on the server's CPU, checksum-pinned
               ├── Google Gemini: optional cloud AI, asked only with consent
               └── Ollama: optional local AI for development or a private server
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
| Accounts | Register, sign in and recover a password by email; Google sign-in when configured; a quick development sign-in locally | `api/routers/auth_email.py`, `api/auth_pages.py`, `auth.py`, `auth_dev.py`; Firebase session cookie, Origin checks, attempt limits, sign-out tickets |
| Dashboard | Live counts, newest posts, shortcuts (report lost/found, search, my posts, notifications) | `views/dashboard.py` |
| Report lost or found | A guided form in steps: sign in, photo, details, publish | `views/report.py`, `POST /items` |
| Photo check | The server checks the photo before anything is published | `POST /photos/check`, `services/photos.py` |
| Object detection | Numbered boxes around detected objects; the user picks the object being reported or draws a box around it | YOLOX-S in `vision/onnx_yolox.py`: the whole photo and overlapping parts of it, repeats merged, one ID per object; picker in `ui/photo_tools.py` |
| Privacy blur | Draw, move, resize and remove blur areas by mouse or touch, with undo, reset and a live preview; suggested areas start switched off | `ui/photo_tools.py` (blur editor), `imaging/detectors.py` (suggestions), `POST /photos/redact` blurs on the server |
| Person protection | People are never listed as objects, only suggested as areas to blur | `vision/labels.py`, `contracts/detections.py` |
| Suggest details | A photo model suggests title, category, colour, brand and description of the chosen object; it leaves empty what it cannot see | `POST /photos/describe` with `focus`; the approved thumbnail is cropped to the object; `ai/tasks/describe_photo.py` |
| Search | Keyword search and filters; smart search in plain language | `services/search.py`, `search/basic_intent.py` (fixed rules), Gemini or Ollama |
| Matching | "Compare details (no AI)" and an AI check that combines rules and a model | `matching/simple.py`, `services/matches.py`, `ai/tasks/` |
| Ownership questions | For a found item, the finder asks questions only the owner can answer; AI can suggest some | `POST /ai/ownership-questions` |
| Claims | Claim an item by answering its questions; the finder accepts or declines | `services/claims.py`, `views/claims.py` |
| Chat and hand-over | A private chat opens on acceptance; the finder confirms the hand-over | `services/chats.py`, `views/chats.py` |
| Scam check | Warns about requests for money, codes, bank details or another app; works without AI | `safety/scam_rules.py`, `services/safety.py`, `ai/tasks/scam_check.py` |
| What works now | Pages offer only the AI features this server can do, and say when one is missing | `GET /ai/features`, `ui/ai_help.py` |
| Reports | Report a post or a chat for review | `POST /reports`, `views/reporting.py` |
| Notifications | Unread count in the sidebar; claims and messages | `services/notifications.py`, `views/notifications.py` |
| My posts | Edit, mark returned or delete your own posts | `views/my_posts.py`, `PUT`/`DELETE /items/{id}` |
| Privacy and AI | Download all your data; delete your account by typing DELETE | `services/account.py`, `views/privacy.py` |

## AI and detection

- **For visitors: cloud AI.** With a Gemini key on the server, visitors need nothing on their
  computer. Each request needs their consent, and a daily cap protects the free quota.
- **For development: local AI.** Ollama answers on the server's own computer and nothing leaves it.
- **Safe fallbacks.** Without an AI, search and the scam check use fixed rules, matching uses
  the rule-based comparison, and the app says "unavailable" instead of inventing results.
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
- How to run the app: [docs/launch_guide.md](docs/launch_guide.md). How to put it on the web:
  [docs/deployment.md](docs/deployment.md).

## Authors

- **Mouad Talibi** ([@MouadWork](https://github.com/MouadWork))
- **MAmine_azaouaghe** ([@MAminezzz](https://github.com/MAminezzz))

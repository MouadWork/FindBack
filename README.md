# FindBack-Python

Python rewrite of the FindBack campus lost-and-found app: a **Streamlit** frontend talking over HTTP to a **FastAPI** backend, with Firestore and Firebase Authentication on the server side.

The approved design is in [docs/architecture.md](docs/architecture.md). Work proceeds phase by phase.

## Status

| Phase | Contents | State |
|---|---|---|
| 1 | Scaffold and tooling | Done |
| 2 | Shared contracts, domain, validation | Done |
| 3 | Authorization policies | Done |
| 4 | Firestore repositories and services | Done |
| 5 | FastAPI endpoints for items, claims, chats and reports | Done |
| 6A | Google sign-in, sessions and logout, tested on the Firebase emulators | Done |
| 6B-1 | Limited checks against real Google and a Firebase verification project | L1 to L8 passed live; L9 offline only |
| 6B-2 | Real Google sign-in in a browser | Not started |
| 7 | Photo privacy pipeline | Done |
| 8.1 to 8.5 | AI infrastructure (no AI provider connected) | Done |
| 8.6 | Gemini provider | Done: `google-genai` 3.9.0 installed, tested against the real SDK offline; off until `FINDBACK_GEMINI_API_KEY` is set. Never called live |
| 8.7 | Local object detection with YOLOX-Tiny (amendment Y1, approved 2026-12-15; see architecture section 8.6) | In progress: V1 foundation only (no model, detection always unavailable; read only by the dev Diagnostics status). V0 (licences, model download) and V2 to V6 not started |
| 8.8 | Final infrastructure check | Done: lock, telemetry, network guard, settings, routes, boundaries, live-suite opt-ins, ignored secrets, versions and full suites (criteria I1 to I10 in architecture section 11). The live rehearsal was not run |
| 9 | Notifications: in-app notices for claims, decisions, messages, blocked chats and returns; unread badge and notifications page | Done |
| 10 (MVP) | Streamlit demo frontend: dashboard, browse, item details, report with photo, matches, privacy | Demo MVP, local emulators only. Parity tasks R3 to R6 done, tested with AppTest and against the real backend on the emulators: smart search with per-search cloud consent, "Suggest details from the photo" (fills only empty fields), own blur areas with a live preview, development links hidden in production. Open: the manual browser check of the blur preview. Not started: the detection display (V4) |
| 11 | Claims, chats, Diagnostics, full workflow | Done: claims and chats pages; dev-only Diagnostics page (sign-in required, status labels only, absent in production); the cross-layer end-to-end test (`tests/backend/integration/test_cross_layer_e2e.py`) passes on the emulators. Open: the manual browser check of the session cookie and sign-in link (U2/U4, see [docs/live_verification.md](docs/live_verification.md)) |
| 12 | Matching | M0 (parity) done: at most 20 active items of the other type, AI ranking, invented IDs dropped, strong → possible → weak, `503 matching_unavailable` without AI; tested with fakes and the Matches page. Never run against a live AI (none is connected). Not started: M5 (detection signal, V5). M1 to M4 and B1 are not approved |
| 13 | Hardening, docs, measurement | In progress: security checklist ([docs/security.md](docs/security.md)), privacy document with wording audit ([docs/privacy.md](docs/privacy.md)) and API reference ([docs/api.md](docs/api.md), route inventory checked by `tests/architecture/test_api_docs.py`); four frontend wording fixes await approval. Not started: coverage, final Python share |

**Production sign-in is not fully verified**: no real user has signed in through Google yet. See [docs/live_verification.md](docs/live_verification.md). Other limits are in [docs/known_issues.md](docs/known_issues.md); the security controls and their evidence are in [docs/security.md](docs/security.md), and what happens to personal data is in [docs/privacy.md](docs/privacy.md).

A local demonstration (Firebase emulators, FastAPI on uvicorn, Streamlit) is described in [docs/demo.md](docs/demo.md). No AI provider is connected.

## Layout

| Path | Contents |
|---|---|
| `src/findback_contracts/` | Shared Pydantic request/response schemas (no logic) |
| `src/findback_backend/` | FastAPI app: settings, sign-in, endpoints, services, policies, repositories |
| `src/findback_frontend/` | Streamlit app: typed API client, pages (`views/`), theme and components |
| `scripts/measure_python_share.py` | Measures the Python share of authored source code |
| `scripts/seed_demo_data.py`, `run_backend.ps1`, `run_frontend.ps1` | Local demo: labelled demo items, backend on the emulators, frontend |
| `tests/` | pytest suites (architecture, backend, scripts); offline or on local emulators |
| `tests_live/` | Opt-in checks against a real Firebase verification project; never part of a normal run |

## Local setup

Requirements: Python 3.13 and [uv](https://docs.astral.sh/uv/) (installed with `python -m pip install --user uv`).

The virtual environment is kept **outside** the repository. Each developer chooses its location; the example below uses a folder in your home directory. Set these in each PowerShell session:

```powershell
$env:UV_PROJECT_ENVIRONMENT = "$HOME\.venvs\findback-python"   # any folder outside the repository
$env:UV_LINK_MODE           = "copy"
$env:UV_PYTHON_DOWNLOADS    = "never"
```

Then:

```powershell
python -m uv sync --locked                      # install the exact locked versions
python -m uv run --no-sync pytest               # tests (network access is blocked)
python -m uv run --no-sync ruff check .         # lint
python -m uv run --no-sync ruff format --check .
python -m uv run --no-sync mypy                 # strict type checking
python -m uv run --no-sync python scripts/measure_python_share.py
```

The `pytest` command above leaves out the integration tests, which need the local Firebase emulators:

```powershell
firebase emulators:exec --only firestore,auth --project demo-findback-test "python -m uv run --no-sync pytest -m integration"
```

## Environment profiles

`FINDBACK_ENV` selects `dev`, `test` or `prod`. The backend refuses to start with an unsafe or mixed configuration, for example emulator variables in production or a real Firebase project in development. See `.env.example` and section 4 of the architecture document.

The Streamlit frontend reads the same `FINDBACK_ENV` (default `dev`) to pick the session cookie's name: `findback_session` in dev and test, `__Host-findback_session` in production, where `FINDBACK_API_URL` must also use `https`. Start both sides with the same value. In production the backend and Streamlit must be served from **one host name** behind one reverse proxy, or Streamlit never receives the `__Host-` cookie (see [docs/known_issues.md](docs/known_issues.md)).

The dev-only **Diagnostics** page (sidebar) shows whether the backend and Firestore are reachable and whether AI providers and object detection are switched on. It needs sign-in, shows status labels only, and never calls an AI provider. A production backend has no diagnostics route.

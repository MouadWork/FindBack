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
| 7 to 13 | Photos, AI, notifications, frontend, matching, hardening | Not started |

**Production sign-in is not fully verified**: no real user has signed in through Google yet. See [docs/live_verification.md](docs/live_verification.md). Other limits are in [docs/known_issues.md](docs/known_issues.md).

There is no user interface yet, and no server runner is installed, so the API currently runs only inside the tests.

## Layout

| Path | Contents |
|---|---|
| `src/findback_contracts/` | Shared Pydantic request/response schemas (no logic) |
| `src/findback_backend/` | FastAPI app: settings, sign-in, endpoints, services, policies, repositories |
| `src/findback_frontend/` | Streamlit app (pages arrive in Phase 10) |
| `scripts/measure_python_share.py` | Measures the Python share of authored source code |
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

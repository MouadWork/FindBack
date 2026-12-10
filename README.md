# FindBack-Python

Python rewrite of the FindBack campus lost-and-found app: a **Streamlit** frontend talking over HTTP to a **FastAPI** backend, with Firestore and Firebase Authentication on the server side.

The approved design is in [docs/architecture.md](docs/architecture.md). Work proceeds phase by phase; this repository currently contains **Phase 1 (scaffold and tooling)** only.

## Layout

| Path | Contents |
|---|---|
| `src/findback_contracts/` | Shared Pydantic request/response schemas (no logic) |
| `src/findback_backend/` | FastAPI app, settings, and later services/policies/repositories |
| `src/findback_frontend/` | Streamlit app (pages arrive in Phase 10) |
| `scripts/measure_python_share.py` | Measures the Python share of authored source code |
| `tests/` | pytest suites (architecture, backend, scripts) |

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

## Environment profiles

`FINDBACK_ENV` selects `dev`, `test` or `prod`. The backend refuses to start with an unsafe or mixed configuration, for example emulator variables in production or a real Firebase project in development. See `.env.example` and section 4 of the architecture document.

# FindBack-Python

Python rewrite of the FindBack campus lost-and-found app: a **Streamlit** frontend talking over HTTP to a **FastAPI** backend, with Firestore and Firebase Authentication on the server side.

The approved design is in [docs/architecture.md](docs/architecture.md). Work proceeds phase by phase.

**To run it on Windows, follow [docs/launch_guide.md](docs/launch_guide.md)**: three PowerShell commands, no account or key, optional local AI and object detection.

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
| 8.1 to 8.5 | AI infrastructure; Ollama connected on 2026-12-17 (off until a local model is named) | Done. Verified live on loopback with `qwen2.5:1.5b` ([docs/local_setup.md](docs/local_setup.md)) |
| 8.6 | Gemini provider | Done: `google-genai` 3.9.0 installed, tested against the real SDK offline; off until `FINDBACK_GEMINI_API_KEY` is set. Never called live |
| 8.7 | Local object detection (amendment Y1, approved 2026-12-15; see architecture section 8.6) | V1 to V5 built and tested offline and on the emulators. **V0 done 2026-12-17:** the owner chose the OpenCV Zoo YOLOX-S export (Apache 2.0 stated by the publisher; [docs/yolox_licence_review.md](docs/yolox_licence_review.md), section 6). `scripts/fetch_detector_model.py` downloads and verifies it outside the repository; `run_backend.ps1 -DetectorModel` switches it on locally. Verified in Chrome with the real model. Off by default. V6: tooling and [model card](docs/model_card.md) built; accuracy is not measured (no labelled photos, B2) |
| 8.8 | Final infrastructure check | Done: lock, telemetry, network guard, settings, routes, boundaries, live-suite opt-ins, ignored secrets, versions and full suites (criteria I1 to I10 in architecture section 11). The live rehearsal was not run |
| 9 | Notifications: in-app notices for claims, decisions, messages, blocked chats and returns; unread badge and notifications page | Done |
| 10 (MVP) | Streamlit demo frontend: dashboard, browse, item details, report with photo, matches, privacy | Demo MVP, local emulators only. Parity tasks R3 to R6 done, tested with AppTest and against the real backend on the emulators: smart search with per-search cloud consent, "Suggest details from the photo" (fills only empty fields), own blur areas with a live preview, development links hidden in production. The blur preview was checked in headless Chrome on 2026-12-17 (`docs/browser_test_plan.md`). Detection display (V4) built: detected objects, preview outlines, an opt-in "Use detected category" button and "Detected in photo" on item details |
| 11 | Claims, chats, Diagnostics, full workflow | Done: claims and chats pages; dev-only Diagnostics page (sign-in required, status labels only, absent in production); the cross-layer end-to-end test (`tests/backend/integration/test_cross_layer_e2e.py`) passes on the emulators. The session cookie and sign-in link (U2/U4) passed locally in headless Chrome on 2026-12-17 ([docs/browser_test_plan.md](docs/browser_test_plan.md)). Production is not verified |
| 12 | Matching | M0 (parity) done, computed since 2026-12-17 as the **hybrid AI check** (architecture H1): the no-AI comparison picks at most 5 related candidates and the model rates each pair; `503 matching_unavailable` without AI. Measured on a synthetic held-out set: listed precision 0.92 against 0.15 for the old list ranking and 0.37 for the comparison alone, Recall@1 1.0 ([docs/matching_evaluation.md](docs/matching_evaluation.md)). Verified live with the local `qwen2.5:1.5b`. Cloud AI only with a consent box for each use (Q7). **B1:** "Compare details (no AI)", a deterministic comparison with its own endpoint and label, never a silent fallback. M5 (detection labels as weak public hints) built. M1 to M4 are not approved |
| 13b | Account data, photo model, CI (2026-12-18) | Account export and deletion (Q2, amendment AD1), tested on the emulators and in Chrome. Optional local photo model `qwen3-vl:2b-instruct` ([docs/vision_evaluation.md](docs/vision_evaluation.md)): good suggestions, but its privacy check misses people. A GitHub Actions workflow for the offline checks (`.github/workflows/checks.yml`, actions pinned to commit SHAs), not run on GitHub yet. Follow-up: Diagnostics no longer reload the detector model (D13), and posts can be reported from their page (parity). A final run with the launch-guide commands is in section 9b. Acceptance: [docs/phase13_acceptance_report.md](docs/phase13_acceptance_report.md) |
| 13 | Hardening, docs, measurement | Done: documentation drift fixes (A2); infrastructure check (A3, row 8.8); security checklist (A4, [docs/security.md](docs/security.md)); privacy document and wording audit (A5, [docs/privacy.md](docs/privacy.md)); API reference with a route-inventory test (A6, [docs/api.md](docs/api.md), `tests/architecture/test_api_docs.py`); coverage (A7) and Python share (A8), see [Measurements](#measurements-2026-12-18-after-the-final-completion-pass). Since then (completion directive, seven local commits on `phase-11`): the privacy-page wording fixes, API security headers, query strings out of the access log, a per-user write rate limit (RL-5) and the Streamlit design-system redesign; progress and blockers are in [docs/implementation_progress.md](docs/implementation_progress.md) |

**Production sign-in is not fully verified**: no real user has signed in through Google yet. See [docs/live_verification.md](docs/live_verification.md). Other limits are in [docs/known_issues.md](docs/known_issues.md); the security controls and their evidence are in [docs/security.md](docs/security.md), and what happens to personal data is in [docs/privacy.md](docs/privacy.md).

A local demonstration (Firebase emulators, FastAPI on uvicorn, Streamlit) is described in [docs/demo.md](docs/demo.md). Local AI (Ollama) and object detection are optional, free and local: [docs/local_setup.md](docs/local_setup.md).

Before a release:
- [docs/deployment_readiness.md](docs/deployment_readiness.md): what production enforces, what a deployment must add, and the production start commands (with `deploy/uvicorn-logging.json`). No deployment exists yet.
- [docs/browser_test_plan.md](docs/browser_test_plan.md): the browser checks and the results of the Chrome run on 2026-12-17.
- [docs/pending_decisions.md](docs/pending_decisions.md): the decisions only the owner can make.
- [docs/yolox_licence_review.md](docs/yolox_licence_review.md): the YOLOX licence findings and the model decision (V0).
- [docs/local_setup.md](docs/local_setup.md): optional local AI and detection, and the free-first service table.
- [docs/phase12_acceptance_report.md](docs/phase12_acceptance_report.md): the local acceptance test of the whole app (Phase 12), with the two defects it found and fixed.
- [docs/phase13_acceptance_report.md](docs/phase13_acceptance_report.md): the final completion pass (Phase 13): account data, the photo model, CI, runs with every component on and off, outages and recovery, and the defects found.
- [docs/matching_evaluation.md](docs/matching_evaluation.md) and [docs/vision_evaluation.md](docs/vision_evaluation.md): the measured comparisons behind the matching design and the photo model.

## Measurements (2026-12-18, after the final completion pass)

These figures were re-measured on 2026-12-18 on branch `phase-11`, on the final tree of the Phase 13
completion pass and its follow-up (D13 applied, "Report this post" added) ([docs/phase13_acceptance_report.md](docs/phase13_acceptance_report.md); progress in
[docs/implementation_progress.md](docs/implementation_progress.md), section 3f). They replace the figures
measured on `a3f6337` (section 3e).

### Test coverage

Coverage uses the configuration in `pyproject.toml`:
- `source = ["src", "scripts"]`, with branch coverage on
- `show_missing` and `skip_empty` (22 empty `__init__.py` files are skipped)
- no `fail-under` threshold, no omit list and no `pragma: no cover` in the source

| Scope | Offline suite only | Offline + emulator suites |
|---|---|---|
| **Total** (9,406 statements, 1,916 branches) | **94.48%** | **99.65%** |
| `src/findback_backend` | — | 99.96% |
| `src/findback_frontend` | — | 99.61% |
| `src/findback_contracts` | — | 100.00% |
| `scripts/` | — | 95.16% |

"—": the offline run was not broken down by package this time.

**Architecture target** (section 9: at least 90% on `policies`, `services`, `api`, `auth`,
`security`, `ai/router`, `ai/privacy_guard` and `imaging`): all eight are above it with both
suites combined. `services` and `repositories` reach it only with the emulator tests, because
their tests run against Firestore on the emulators.

**Files below 100% (combined):**
- `scripts/fetch_detector_model.py` (98.10%: the `if __name__ == "__main__"` line)
- `scripts/seed_demo_data.py` (93.01%)
- `scripts/measure_python_share.py` (95.17%)
- `src/findback_backend/api/access_log.py` (96.30%: a record whose arguments are neither a
  tuple nor a mapping, which `logging` does not produce)
- `src/findback_backend/repositories/notifications.py` (95.00%)
- `src/findback_frontend/streamlit_app.py` (98.94%: a navigation group with no page, which
  cannot happen with the current pages)
- `src/findback_frontend/views/diagnostics.py` (96.49%), `views/browse.py` (98.61%),
  `views/matches.py` (98.90%), `views/report.py` (98.85%)

Commands (PowerShell; keep the data file outside the repository):

```powershell
# 1. Offline suite (3,757 passed)
$env:COVERAGE_FILE = "<folder outside the repo>\coverage.offline"
python -m uv run --no-sync pytest -q --cov --cov-report= tests --ignore=tests/architecture/test_live_rehearsal.py

# 2. Emulator suite (260 passed), written to a second data file
$env:COVERAGE_FILE = "<folder outside the repo>\coverage.integration"
firebase emulators:exec --only firestore,auth --project demo-findback-test "python -m uv run --no-sync pytest -m integration tests/backend/integration --cov --cov-report="

# 3. Combine and report
$env:COVERAGE_FILE = "<folder outside the repo>\coverage.combined"
python -m uv run --no-sync coverage combine --keep "<…>\coverage.offline" "<…>\coverage.integration"
python -m uv run --no-sync coverage report --precision=2
python -m uv run --no-sync coverage report --precision=2 --include="src/findback_backend/*"
```

**Limitations:**
- Only `src/` and `scripts/` are measured; test code is not.
- Two exclusions, both deliberate: the live rehearsal
  (`tests/architecture/test_live_rehearsal.py`, 555 tests, an offline rehearsal of the live
  checks that takes about 55 minutes; the owner's standing instruction is not to run it) and
  the opt-in `tests_live/` suite (real Google and Firebase, owner approval needed). No other
  test is excluded or skipped.
- In the test suites, Gemini, Ollama and Google are exercised only through fakes. Ollama and the detector were also checked live, outside the suites ([docs/browser_test_plan.md](docs/browser_test_plan.md), section 8).
- The frontend is measured through Streamlit's AppTest. The one real-browser run (headless Chrome, `docs/browser_test_plan.md`) is not part of the test suite.
- Coverage shows which lines and branches ran, not whether the tests check the right thing.

### Python share

Measured with `python scripts/measure_python_share.py` on 2026-12-18, on the final tree of the
Phase 13 pass. The methodology is in architecture section 10 and was not changed.

| Figure | Result |
|---|---|
| **Application source** (the figure for the >90% requirement and the 95% target) | **99.30%** (15,550 of 15,660 code lines) |
| **Application + tests** | **99.74%** (41,777 of 41,887 code lines) |

- **Application source:** 192 Python files. The only other code is two PowerShell scripts
  (100 lines) and `firestore.rules` (10 lines).
- **Tests:** 158 Python files (26,227 lines).

**Limitations:**
- **`tests_live/` is counted as application source.** The script treats only `tests/` as test
  code, so the 13 opt-in live-check files (1,484 lines, all Python) fall into the first figure.
  Without them it would be 99.22%.
- **CSS and HTML inside Python strings count as Python.** The largest case is the theme's CSS
  in `src/findback_frontend/ui/theme.py`: 472 non-blank lines inside triple-quoted strings
  (mostly CSS, plus its docstrings). Counted as non-Python, the first figure would be about
  96.28%, or 95.89% with `tests_live/` also removed. Both are still above 95%, but the margin is
  smaller than before the redesign.
- **Only this repository is measured.** It contains no TypeScript or JavaScript. The original
  FindBack app (TypeScript and React) is a separate, read-only repository and is not part of
  either figure. Streamlit's own browser frontend is a third-party package in the virtual
  environment and is excluded.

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

The dev-only **Diagnostics** page (not in the menu: open `/diagnostics` on a dev backend) shows whether the backend and Firestore are reachable and whether AI providers and object detection are switched on. It needs sign-in, shows status labels only, and never runs an AI model (for local AI it only asks Ollama which models it has). A production backend has no diagnostics route.

## Authors

- **Mouad Talibi** ([@MouadWork](https://github.com/MouadWork))
- **MAmine_azaouaghe** ([@MAminezzz](https://github.com/MAminezzz))

See also [AUTHORS.md](AUTHORS.md) and [FEATURES.md](FEATURES.md) (every feature and how it is built).

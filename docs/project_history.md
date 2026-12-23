# Project history and measurements

How the Python version was built, phase by phase, with the figures measured on 2026-12-18.
This text stood in the README until 2026-12-23. It is kept as a record and describes the
project **before** the changes of 2026-12-23 (email accounts, cloud AI for visitors, tiled
detection, the new photo editor and the container), which are in
[implementation_progress.md](implementation_progress.md), section 3g. The figures below were not
measured again after those changes.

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
| 8.1 to 8.5 | AI infrastructure; Ollama connected on 2026-12-17 (off until a local model is named) | Done. Verified live on loopback with `qwen2.5:1.5b` ([docs/local_setup.md](local_setup.md)) |
| 8.6 | Gemini provider | Done: `google-genai` 3.9.0 installed, tested against the real SDK offline; off until `FINDBACK_GEMINI_API_KEY` is set. Never called live |
| 8.7 | Local object detection (amendment Y1, approved 2026-12-15; see architecture section 8.6) | V1 to V5 built and tested offline and on the emulators. **V0 done 2026-12-17:** the owner chose the OpenCV Zoo YOLOX-S export (Apache 2.0 stated by the publisher; [docs/yolox_licence_review.md](yolox_licence_review.md), section 6). `scripts/fetch_detector_model.py` downloads and verifies it outside the repository; `run_backend.ps1 -DetectorModel` switches it on locally. Verified in Chrome with the real model. Off by default. V6: tooling and [model card](model_card.md) built; accuracy is not measured (no labelled photos, B2) |
| 8.8 | Final infrastructure check | Done: lock, telemetry, network guard, settings, routes, boundaries, live-suite opt-ins, ignored secrets, versions and full suites (criteria I1 to I10 in architecture section 11). The live rehearsal was not run |
| 9 | Notifications: in-app notices for claims, decisions, messages, blocked chats and returns; unread badge and notifications page | Done |
| 10 (MVP) | Streamlit demo frontend: dashboard, browse, item details, report with photo, matches, privacy | Demo MVP, local emulators only. Parity tasks R3 to R6 done, tested with AppTest and against the real backend on the emulators: smart search with per-search cloud consent, "Suggest details from the photo" (fills only empty fields), own blur areas with a live preview, development links hidden in production. The blur preview was checked in headless Chrome on 2026-12-17 (`docs/browser_test_plan.md`). Detection display (V4) built: detected objects, preview outlines, an opt-in "Use detected category" button and "Detected in photo" on item details |
| 11 | Claims, chats, Diagnostics, full workflow | Done: claims and chats pages; dev-only Diagnostics page (sign-in required, status labels only, absent in production); the cross-layer end-to-end test (`tests/backend/integration/test_cross_layer_e2e.py`) passes on the emulators. The session cookie and sign-in link (U2/U4) passed locally in headless Chrome on 2026-12-17 ([docs/browser_test_plan.md](browser_test_plan.md)). Production is not verified |
| 12 | Matching | M0 (parity) done, computed since 2026-12-17 as the **hybrid AI check** (architecture H1): the no-AI comparison picks at most 5 related candidates and the model rates each pair; `503 matching_unavailable` without AI. Measured on a synthetic held-out set: listed precision 0.92 against 0.15 for the old list ranking and 0.37 for the comparison alone, Recall@1 1.0 ([docs/matching_evaluation.md](matching_evaluation.md)). Verified live with the local `qwen2.5:1.5b`. Cloud AI only with a consent box for each use (Q7). **B1:** "Compare details (no AI)", a deterministic comparison with its own endpoint and label, never a silent fallback. M5 (detection labels as weak public hints) built. M1 to M4 are not approved |
| 13b | Account data, photo model, CI (2026-12-18) | Account export and deletion (Q2, amendment AD1), tested on the emulators and in Chrome. Optional local photo model `qwen3-vl:2b-instruct` ([docs/vision_evaluation.md](vision_evaluation.md)): good suggestions, but its privacy check misses people. A GitHub Actions workflow for the offline checks (`.github/workflows/checks.yml`, actions pinned to commit SHAs), not run on GitHub yet. Follow-up: Diagnostics no longer reload the detector model (D13), and posts can be reported from their page (parity). A final run with the launch-guide commands is in section 9b. Acceptance: [docs/phase13_acceptance_report.md](phase13_acceptance_report.md) |
| 13 | Hardening, docs, measurement | Done: documentation drift fixes (A2); infrastructure check (A3, row 8.8); security checklist (A4, [docs/security.md](security.md)); privacy document and wording audit (A5, [docs/privacy.md](privacy.md)); API reference with a route-inventory test (A6, [docs/api.md](api.md), `tests/architecture/test_api_docs.py`); coverage (A7) and Python share (A8), see [Measurements](#measurements-2026-12-18-after-the-final-completion-pass). Since then (completion directive, seven local commits on `phase-11`): the privacy-page wording fixes, API security headers, query strings out of the access log, a per-user write rate limit (RL-5) and the Streamlit design-system redesign; progress and blockers are in [docs/implementation_progress.md](implementation_progress.md) |

## Measurements (2026-12-18, after the final completion pass)

These figures were re-measured on 2026-12-18 on branch `phase-11`, on the final tree of the Phase 13
completion pass and its follow-up (D13 applied, "Report this post" added) ([docs/phase13_acceptance_report.md](phase13_acceptance_report.md); progress in
[docs/implementation_progress.md](implementation_progress.md), section 3f). They replace the figures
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
- In the test suites, Gemini, Ollama and Google are exercised only through fakes. Ollama and the detector were also checked live, outside the suites ([docs/browser_test_plan.md](browser_test_plan.md), section 8).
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

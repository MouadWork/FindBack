# Phase 13: final completion and local acceptance report

**Date:** 2026-12-18.
**Branch:** `phase-11`, starting at `a947d29` (the pushed Phase 12 state).
**Machine:** the project's Windows 11 laptop (Ryzen 7 4800HS CPU, RTX 2060 Max-Q GPU with 6 GB, used by Ollama).
**Who ran it:** automated runs driven by scripts. No person repeated any step (section 8).

Everything ran on this computer, on loopback addresses only: the Firebase emulators (`demo-findback-dev`), FastAPI, Streamlit, Ollama and headless Chrome 158. No cloud service, paid API or production Firebase was used, and Gemini was never called. All accounts and posts are synthetic; the photos are the ten CC0 or public-domain Commons images of `evaluation/vision/cc0-photos.json`.

## 1. Verdict

**FindBack is ready for local use**, with or without local AI and object detection, within the limits of section 7. Production (Google sign-in over HTTPS, deployment) is **not** verified.

This pass found and fixed seven defects, each with a regression test (section 4). An eighth is diagnosed and its fix prepared, but applying it changes an approved architecture test, so it waits for the owner (D8, `docs/pending_decisions.md` D13).

Owner decisions taken during the pass (2026-12-18): account export and deletion (Q2, option c), per-use cloud consent (Q7, option b), the local photo model `qwen3-vl:2b-instruct`, and a CI workflow for the offline checks (B7, option a).

## 2. Setup and commands

PowerShell, from the project folder. Logs and results went to `D:\dev-tmp\findback-python\p13\`, outside the repository.

```powershell
# Ollama (installed in D:\Ollama; models in D:\dev-tmp\ollama-models; listening on 127.0.0.1:11434)
ollama list            # qwen2.5:1.5b (986 MB), qwen3-vl:2b-instruct (1.9 GB)

# Backend: emulators + API, with every optional local component on (run A)
pwsh -NoProfile -File scripts\run_backend.ps1 -OllamaTextModel qwen2.5:1.5b `
    -OllamaVisionModel qwen3-vl:2b-instruct `
    -DetectorModel D:\dev-tmp\findback-python\models\object_detection_yolox_2022nov.onnx

# Backend with everything off (run B and run E)
pwsh -NoProfile -File scripts\run_backend.ps1

# Demo posts, then the frontend
$env:PYTHONPATH = "src"; python scripts\seed_demo_data.py
pwsh -NoProfile -File scripts\run_frontend.ps1
```

The YOLOX-S file was checked before use: 35,858,002 bytes, SHA-256 `c5c2d13e…be998063`, the value pinned in `run_backend.ps1`.

## 3. Runs and results

| Run | Configuration | Checks | Result |
|---|---|---|---|
| A | Text model, photo model and detector on; Chrome | 32 | **32 pass** |
| B | AI and detection off; full workflow, layout and keyboard checks in Chrome | 60 | **60 pass** |
| C | Detector pointed at a corrupted copy of the model (API) | 4 | **pass** |
| D | Ollama unreachable, then back without a backend restart (API) | 11 | **pass** |
| E | Backend stopped and restarted while Streamlit and Chrome stay up | 11 | **11 pass** |
| Logs | All backend, frontend and Ollama logs of runs A to E | 10 patterns | **clean** |

### Run A: everything on (32 of 32)

- **Diagnostics:** local AI "available"; detection "a verified model is set up".
- **Photo with a person (hiker):** YOLOX listed the backpack (0.41, category hint Bags) and no person as an object; the person's box became a blur suggestion. The photo model's check answered, and the page warned that the server had marked areas that may show a person even though the model found nothing private. Approve stayed disabled until the review box was ticked.
- **Suggest details:** the consent box started unticked and was reset after use. The local photo model filled the empty title in 13.6 s, with "Hiker with backpack". That led to defect D5 (section 4).
- **Smart search:** answered by the local text model and labelled "Processed on the FindBack server (local AI)".
- **Matching:** "Compare details (no AI)" listed candidates with reasons; the AI check rated the earbuds case "strong" (likelihood 8) and nothing else, labelled "Rated by qwen2.5:1.5b"; its consent box was reset after use.
- **Claims and chat:** claim sent, accepted, two messages.
- **Account data:** a guest is asked to sign in; the export is offered as a JSON download; "Delete my account" stays disabled until exactly `DELETE` is typed; after deletion "Finish signing out" cleared the cookie and returned to guest mode. The other user keeps the chat, read-only, with "deleted their account" and the deleted user's message; claims show "Deleted account"; signing in again gives a new, empty account.

### Run B: everything off (60 of 60)

Four dev-login users. Every step of `docs/browser_test_plan.md` W-1 to W-10, P-6, N-2 and L-1 to L-5:
- sign-in, cookie flags (HttpOnly, SameSite=Lax; not Secure on local http), guest mode;
- keyword and smart search (keyword parser, colour filter named), Arabic without consent refused with an explanation, empty results offer a report;
- report validation, lost and found reports, private details hidden from guests;
- a non-image named `.jpg` refused, the automatic check "unavailable", Approve disabled until reviewed, blur areas, no detection text, "Suggest details" says no AI provider and changes nothing;
- matching: "The AI check is unavailable on this server right now. No result is guessed or invented.";
- claims (own post, guest, empty answers, double click sends one claim, accept, decline, keep pending), chats (live reply, a third user sees nothing, hand-over, block), notifications (open marks read, mark all read);
- the privacy page (now with "Sign in to download a copy of your data");
- My posts: edit, delete with Cancel, mark returned, delete;
- 10 pages at 5 widths without overflow, exception or cut label; the first Tab reaches "Skip to main content"; no animation with reduced motion; no console error.

### Run C: corrupted detector model

A copy of the model with changed bytes (SHA-256 `8741683c…`) was passed to the backend. Diagnostics: detection "unavailable", local AI "available". The photo check still answered (200), with detection `unavailable` and no regions; the backend logged only "detector model checksum does not match the pinned value". Nothing was loaded from the file.

This run also showed the photo model calling the hiker photo safe ("ok") once detection was gone: without the detector's person box, nothing marks the person (known limit, section 7).

### Run D: Ollama unreachable, then back

The tray Ollama belongs to the owner and was not stopped. Instead a backend was started with every local component on but pointed at an unused port (`127.0.0.1:11435`), which looks to the app exactly like a stopped Ollama.
- Diagnostics: local AI "unavailable", detection "available".
- Photo check: `unavailable` (manual review) in 2.9 s, while YOLOX still listed the backpack.
- Suggest details: 503 `temporarily_unavailable` in 2.0 s; nothing invented.
- Smart search: the keyword parser (no AI label) in 2.0 s.
- "Compare details (no AI)": listed the matching earbuds in 0.03 s.
- AI check: 503 `matching_unavailable` in 2.0 s.

Then a separate Ollama was started on that port with the same model folder, **without restarting the backend**. Its GPU discovery took about 90 s, during which requests waited 25 s and answered "unavailable". After that: diagnostics "available", smart search by `qwen2.5:1.5b` (4.0 s), the AI check rated the earbuds "strong" (10) by `qwen2.5:1.5b`, the photo check answered ("ok", 11.5 s) and "Suggest details" answered by `qwen3-vl:2b-instruct` in 6.0 s, though with a vague title ("lost and found", category Other) for the blurred photo.

### Run E: backend lost and restarted (11 of 11)

With a signed-in user and a guest open, the backend was stopped. Browse, My posts and the dashboard each showed "The FindBack server cannot be reached right now. Please try again in a moment." with no traceback; the sidebar said "Server unreachable"; the report page did not crash; no JavaScript exception. The backend was restarted (15 s). Guest Browse recovered without restarting Streamlit. The signed-in user was signed out, as expected, because emulator accounts live in memory.

### Log scan

`D:\dev-tmp\findback-python\p13\*.log` (backends A to E, the frontend and my Ollama instance) was searched for `Bearer`, token-shaped strings (`eyJ…`), Google API keys (`AIza…`), private keys, the test users' emails and names, item text, `data:image`, logout tickets and query strings. None was found. The only tracebacks are Windows asyncio `ConnectionResetError` messages in Streamlit's log when the browser closed a connection; none comes from FindBack code. The Ollama log prints llama.cpp's built-in chat-template example ("How are you?") when a model loads; it holds no FindBack data.

### Measurements

**Matching** (`docs/matching_evaluation.md`, synthetic labelled sets, `qwen2.5:1.5b`). Held-out set, 16 queries:

| Method | Recall@1 | Listed precision | False-positive rate | False alarms | Mean latency |
|---|---|---|---|---|---|
| Rule comparison (no AI) | 1.00 | 0.37 | 0.089 | 100% | 0.3 ms |
| AI list ranking (before) | 0.91 | 0.15 | 0.272 | 100% | 3,717 ms |
| Hybrid AI check (now) | **1.00** | **0.92** | **0.005** | **20%** | 257 ms |

**Photo model** (`docs/vision_evaluation.md`, ten labelled CC0 photos, `qwen3-vl:2b-instruct`): category right on 10 of 10; suggestions naming a person 0 of 10 after the D5 fix; privacy check marked **0 of 3** photos with people and 0 of 1 with a clear face as sensitive; no false alarms.

**Detection:** no labelled set exists (B2), so accuracy is still not measured (`docs/model_card.md`).

## 4. Defects found and fixed

| # | Defect | Root cause | Fix | Regression test | Commit |
|---|---|---|---|---|---|
| D1 | The AI match ranking was worse than no AI: held-out Recall@1 0.91, listed precision 0.15, up to 14 s. | A 1.5B model asked to rank a whole list with free-text reasons. | Hybrid (architecture H1): the rule comparison picks at most 5 candidates and the model rates each pair 0 to 10. Measured: precision 0.92, Recall@1 1.00. | `tests/backend/unit/ai/test_tasks.py`, `tests/backend/api/test_ai_endpoints.py`, `tests/backend/unit/matching/` | `d972d4e` |
| D2 | Consent fields accepted `"yes"`, `"1"`, `1` and `"on"` as consent to cloud AI. | Lax boolean parsing of the request model. | Only a JSON `true` is consent. | `tests/backend/api/test_ai_endpoints.py::test_only_a_json_true_is_consent` | `d972d4e` |
| D3 | With the approved `qwen3-vl:2b`, photo suggestions timed out on 8 of 10 photos. | That tag is the thinking variant; it spent its whole budget thinking. | The provider sends `think: false`; the owner approved `qwen3-vl:2b-instruct` instead, and `qwen3-vl:2b` was removed. | `tests/backend/unit/ai/test_ollama.py` (`think` is sent as `false`) | `c6d911e` |
| D4 | The photo check said "found nothing private" above areas the detector or face finder had marked. | The message ignored the server's own regions. | The page warns that marked areas may show a person or a face. | `tests/frontend/test_photo_review.py::test_a_clear_check_with_marked_areas_never_says_nothing_private` | `c6d911e` |
| D5 | "Suggest details" put the person into public text ("Hiker with backpack"; 3 of 3 photos with people). | The model describes the scene; a prompt rule was measured not to help (still 3 of 3, and category accuracy fell to 8 of 10). | The server leaves a title or description that mentions a person empty and lists it in `withheldFields`; the page says why. | `tests/backend/unit/ai/test_describe_people.py`, `tests/frontend/test_photo_review.py::test_the_caption_says_which_fields_were_left_out_for_naming_a_person` | `397bb27` |
| D6 | The generic error text for `matching_unavailable` still said "AI ranking is unavailable" while the page says "The AI check". | Wording left over from before the hybrid. | Same wording as the Matches page. | `tests/frontend/test_presentation.py::test_the_matching_error_names_the_ai_check_and_its_no_ai_alternative` | this pass |
| D7 | `run_backend.ps1` named the removed `qwen3-vl:2b` in its usage comment. | Not updated with the model decision. | Names `qwen3-vl:2b-instruct`. | Documentation only | this pass |
| D8 | `GET /diagnostics` builds a new detector on every call: about 320 ms, re-reads the 36 MB model, logs the checksum warning again, and could disagree with the running detector. | The diagnostics service calls the detector factory instead of asking the container's detector. | **Prepared, not applied.** It changes the approved architecture test `test_diagnostics_only_ask_which_detector_is_configured`; owner decision D13. | Prepared with the fix | none |

## 5. Mistakes in my own test scripts

Not app defects; each was checked against the app before being corrected:
- The Phase 12 browser script still expected the old wording "AI ranking is unavailable" and "not available in the app yet" (account deletion); both changed with owner decisions Q7 and Q2.
- The disconnect script started `pwsh` by name, which is not on the PATH when run from Git Bash; the first attempt stopped the backend and then could not restart it. It was rerun with the full path.
- An API script read `/items` as a list; it returns `{"items": [...]}`.

## 6. Feature status

| Classification | Features |
|---|---|
| **Fully implemented and tested** (automated suites plus an automated Chrome run, locally) | Dev sign-in, sessions, logout; guest browsing; keyword and smart search with the keyword parser; lost and found reports; photo upload, review and blur; claims, decisions and chats; hand-over and Returned; block; notifications; My posts (edit, return, delete); Privacy page; account export and deletion; "Compare details (no AI)"; behaviour with Ollama or the backend unavailable; layouts, keyboard skip link, reduced motion |
| **Implemented but not fully evaluated** | Hybrid AI check of matches (synthetic sets only, not real posts); smart search and ownership questions with `qwen2.5:1.5b`; YOLOX-S detection (compatibility check, no labelled set: B2); the photo model's suggestions (10 photos) |
| **Partially implemented** | Automatic sensitive-photo check: runs with the photo model but misses people (0 of 3); IDs and bank cards are not detected automatically. Retention: expiry fields exist, no periods (B6) |
| **Blocked by external credentials** | Gemini (no key, B3); production Google sign-in (B4) |
| **Requires my decision** | D13 (diagnostics fix); retention periods and log keeping (B6); hosting (B5, D7); detection and local AI for real users |
| **Requires manual verification** | A person repeating the main flows in a visible browser; screen readers; Firefox, Safari, phones and touch; the CI workflow's first run on GitHub |

## 7. Limitations

- The local photo model's privacy check missed every person in its test photos; the user's own review, the face finder and YOLOX person boxes are the protection, and without the detector nothing marks a person.
- Photo suggestions can be vague on blurred photos, and the person filter is a word list.
- The hybrid AI check measured well on synthetic sets only; it still lists one wrong post on 20% of queries without a match.
- Detection accuracy is unmeasured (B2).
- Starting Ollama can take about 90 s (GPU discovery) on this laptop; requests during that time answer "unavailable".
- A signed-in user is signed out when the local backend restarts (emulator data is in memory).
- Everything was checked on one Windows laptop in headless Chrome; the CI workflow has not run on Linux.

## 8. Final checks on the final HEAD

Run on 2026-12-18 on the final tree of this pass (the commits are listed in `docs/implementation_progress.md`, section 3f):

| Check | Command | Result |
|---|---|---|
| Offline suite | `python -m uv run --no-sync pytest -q --cov --cov-report= tests --ignore=tests/architecture/test_live_rehearsal.py` | **3,748 passed**, 260 deselected (the emulator tests) |
| Emulator suite | `firebase emulators:exec --only firestore,auth --project demo-findback-test "python -m uv run --no-sync pytest -m integration tests/backend/integration --cov --cov-report="` | **260 passed** |
| Coverage | `coverage combine`, then `coverage report` | 94.45% offline, **99.64% combined** (9,356 statements, 1,904 branches) |
| Ruff | `ruff check src scripts tests` | All checks passed |
| Format | `ruff format --check src scripts tests` | 336 files already formatted |
| Strict mypy | `mypy` | No issues in 336 source files |
| Dependency audit | `uv audit --frozen` (network allowed for this command only) | No known vulnerabilities in 90 packages |
| Python share | `python scripts/measure_python_share.py` | 99.29% of application code, 99.74% with tests |
| Lock and original project | `git status` | `uv.lock` and `pyproject.toml` unchanged; the original TypeScript project has no changes |

The live rehearsal (`tests/architecture/test_live_rehearsal.py`) is excluded on purpose, as in every earlier phase: it talks to real Google and Firebase services and needs the owner's approval. No other test was excluded or skipped.

## 9. Evidence

Outside the repository, in `D:\dev-tmp\findback-python\`:
- `p13\run-A-results.json`, `p13\run-B-results.json`, `p13\run-B.out`, `p13\run-disconnect.json`, `p13\run-disconnect.out`;
- `p13\api-C-corrupt-model.json`, `p13\api-D-no-ollama.json`, `p13\ai-D-no-ollama.json`, `p13\api-D-recovered.json`, `p13\ai-D-recovered.json`;
- logs `p13\backend-*.log`, `p13\frontend.*.log`, `p13\ollama-11435.*.log`;
- screenshots `bt\shots\p13-*.png` (photo check, suggestion, AI check, deletion, chat after deletion, diagnostics, server unreachable, recovery);
- `vision-eval\before-people-rule.json`, `vision-eval\after-people-rule.json`; `p13\diagnostics-detector-fix.patch` (D8).

Every process started for these runs was stopped by its process ID. The owner's tray Ollama was not touched.

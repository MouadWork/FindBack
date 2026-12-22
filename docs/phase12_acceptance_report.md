# Phase 12: local acceptance test report

**Date:** 2026-12-17.
**Branch:** `phase-11`, starting at `687c11d`.
**Machine:** the project's Windows 11 laptop. It has a Ryzen 7 4800HS CPU and an RTX 2060 Max-Q GPU, which Ollama used.
**Who ran it:** an automated run driven by scripts. No person repeated any step (section 10).

Everything ran on this computer, on loopback addresses only:
- the Firebase emulators, with the `demo-findback-dev` project;
- FastAPI;
- Streamlit;
- Ollama;
- headless Chrome 158.

No cloud service, paid API or production Firebase was used. No photo or user data left the machine. All test accounts and posts are synthetic. The photos are the ten CC0 or public-domain Commons images listed in `docs/model_card.md`, section 6a.

## 1. Verdict

**FindBack is ready for local use** (emulators, local AI and local detection), with the limits in section 7.

The acceptance run found two real defects. Both are fixed and have regression tests (section 4):

- **D1:** with the approved local model, "Find possible matches" failed whenever the model got stuck repeating itself. The fix bounds the answer format.
- **D2:** on My posts, a Delete confirmation or proof notes opened on the **Returned** tab were hidden, because the page jumped back to **Open**.

Everything else that failed in the first runs was a mistake in a test script (section 5), not in the app.

Some items are **not** ready:
- production (Google sign-in over HTTPS, deployment);
- the photo checks that need a vision model;
- any claim about detection accuracy.

## 2. Setup, following `docs/local_setup.md` and `docs/demo.md`

All commands are PowerShell, run from the project folder. Logs went to `D:\dev-tmp\findback-python\p12\`, outside the repository.

**Ollama** (installed earlier in `D:\Ollama`, models in `D:\dev-tmp\ollama-models`):

```powershell
$env:OLLAMA_MODELS = "D:\dev-tmp\ollama-models"; $env:OLLAMA_HOST = "127.0.0.1:11434"
Start-Process D:\Ollama\ollama.exe -ArgumentList serve
D:\Ollama\ollama.exe list
```

`ollama list` showed `qwen2.5:1.5b` (ID `65ec06548149`, Q4_K_M, 986 MB). Ollama listened on `127.0.0.1:11434` only. A direct request to `/api/generate` with temperature 0 answered `Blue.` in 4.5 s.

**Detector file check.** `Get-FileHash -Algorithm SHA256` on the model gave:
- size: 35,858,002 bytes;
- SHA-256: `c5c2d13e…998063`.

Both equal the values pinned in `scripts/fetch_detector_model.py` and `scripts/run_backend.ps1`. Nothing was downloaded during this phase.

**Run A** (local AI and detection on), then demo data, then the frontend:

```powershell
pwsh -NoProfile -File scripts\run_backend.ps1 -OllamaTextModel qwen2.5:1.5b `
     -DetectorModel D:\dev-tmp\findback-python\models\object_detection_yolox_2022nov.onnx
& "$env:USERPROFILE\.venvs\findback-python\Scripts\python.exe" scripts\seed_demo_data.py
pwsh -NoProfile -File scripts\run_frontend.ps1
```

**Run B** (both off) uses `pwsh -NoProfile -File scripts\run_backend.ps1` without either switch.

**Browser:** headless Chrome, started as follows:

```powershell
chrome.exe --headless=new --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1 `
  --user-data-dir=D:\dev-tmp\findback-python\bt\chrome-p12 --no-first-run about:blank
```

It was driven over the DevTools protocol by scratch scripts in `D:\dev-tmp\findback-python\bt\`. Each user had its own browser context, so its own cookies. The scripts:

| Script | Covers |
|---|---|
| `live_ai.py` | detection, local AI, both matching methods |
| `final.py` | full workflow, two users, guests, layout, keyboard |
| `p12_ollama_down.py`, `p12_diag.py` | Ollama stopped and restarted |
| `p12_disconnect.py` | backend lost and restarted |
| `p12_w7p6.py`, `p12_p6returned.py` | focused replays |

API-level checks used `httpx` scripts in `D:\dev-tmp\findback-python\p12\scripts\`:
- `isolation.py`;
- `repro_match.py` and `repro_bounded.py`;
- `detector_check.py`;
- `scan_logs.py`.

## 3. Results by item

Status words:
- **PASS:** observed working in this run.
- **FAIL → fixed:** a defect was found, fixed, re-tested and given a regression test.
- **Blocked:** it cannot be tested locally.

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Follow `docs/local_setup.md` | PASS | Every documented command worked as written. One difference: the model folder was `D:\dev-tmp\…\models`, not the example `D:\models`. |
| 2 | Start emulators, backend, Streamlit | PASS | Backend ready in 18 to 24 s on 127.0.0.1:8000. Frontend on 127.0.0.1:8501. Demo data: "Created 12 demo items". |
| 3 | Ollama with `qwen2.5:1.5b` | PASS | Direct generate call (section 2). Diagnostics: "Local AI: Set up and ready". |
| 4 | YOLOX-S loads with its pinned checksum | PASS | Section 3a. |
| 5 | Detection on real photographs | PASS | Section 3a and Run A (L-2, L-5). Accuracy is **not** measured. |
| 6 | Photo upload, report, review, approval | PASS | Run A: L-2a to L-2i. Run B: W-3, W-4. |
| 7 | Search, matching with and without AI | PASS after D1 fix | Run A: L-3, L-4a, L-4b. Section 4, D1. |
| 8 | Claims, messages, hand-over, notifications | PASS | Run B3 (section 3c). API checks I-4 to I-15. |
| 9 | Two accounts, data isolation | PASS | Section 3b: 19 of 19 API checks. Run B3: W-8c, W-8g. |
| 10 | Guest access, Google sign-in limits | PASS (local); production **blocked** | Section 3d. |
| 11 | Ollama stopped | PASS | Section 3e. |
| 12 | Detector disabled | PASS | Run B (W-5a to W-5c). Section 3a: "disabled". |
| 13 | Backend lost and restarted | PASS | Section 3f: 11 of 11. |
| 14 | Logs: errors, secrets, personal data | PASS | Section 6. |
| 15 | Responsive layout, accessibility | PASS (automated); human check pending | Run B3: L-1 to L-5. Section 10. |

### 3a. Detector: checksum and real photos (`detector_check.py`)

These checks call the app's own `build_detector(Settings())` with the settings `run_backend.ps1` uses.

| Model file | Result |
|---|---|
| The real file, pinned SHA-256 | `OnnxYoloDetector` (loaded) |
| A copy with one byte changed | `NullDetector`. Logged warning: "detector model checksum does not match the pinned value" |
| A missing path | `NullDetector` |
| `FINDBACK_DETECTOR_ENABLED=false` | `NullDetector` |

Inference ran on all 10 photos. Every result was `ok`, taking 223 to 340 ms per photo, and the results match the model card's table:
- the handbag was detected as "suitcase 92%";
- the foldable phones were detected as "cell phone 79%";
- one headphones photo was detected as "suitcase" (wrong);
- the umbrella painting was detected as "bird" (wrong).

People were counted separately and never listed as objects (hiker photo: 1 person).

In the browser (Run A):
- **L-2a:** "backpack (41%)" on the hiker photo.
- **L-2a2:** the person is not listed as an object.
- **L-2a3:** the person becomes a blur suggestion.
- **L-2d:** Approve stays disabled until the person ticks the review box. Detection never approves a photo.
- **L-2b and L-2e:** "Use detected category: 🎒 Bags" appears only after approval and applies only when clicked.
- **L-5:** the item page lists "cell phone 81%" as a hint, from the published, blurred photo.

### 3b. Two accounts and data isolation (`isolation.py`, API)

Three accounts were created with the emulator's dev sign-in: a finder, a claimant and a stranger. They called the API as the Streamlit server does (`Authorization: Bearer` and `X-FindBack-Client`). All 19 checks passed:

| Check | Result |
|---|---|
| Stranger and claimant editing, deleting, or reading the private notes of someone else's item | 403, 403, 404 |
| Public view shows the private details | Never |
| Finder claiming their own item | 403 |
| Stranger reading the claim | 404 |
| Stranger deciding the claim | 404 |
| Claimant accepting their own claim | 403 |
| Stranger opening, reading or writing in the chat | 404, 404, 404 |
| Stranger marking the finder's notification read | 404 |
| Stranger seeing the finder's notifications | None seen |
| Guest creating an item | 401 |
| Write from another origin, with a valid session | 403 |

Token boundary:
- A session sent only as a cookie gets **401**: the API never reads cookies.
- A malformed token gets **401**.
- A write without `X-FindBack-Client` gets **403 `client_header_required`**.
- A read (GET) with a valid bearer token but without that header gets 200. This is by design: architecture section 5.3 requires the header for state-changing methods only.

### 3c. Full workflow in Chrome (`final.py`, Run B3, fresh emulator data)

The backend ran without AI or detection, after a fresh start and the demo data. There were five accounts:
- Fiona (finder);
- Omar (owner);
- Tess (a second claimant);
- Eve (a third user);
- a guest.

**Result: 59 of 60 PASS.** The one FAIL, W-6a, is a mistake in the script (section 5). The page showed the correct message.

| Area | Checks | Result |
|---|---|---|
| Sign-in and cookies | W-1a to W-1e: dev sign-in for four users; the cookie is HttpOnly and SameSite=Lax; guests have no cookie; sign-out removes it | PASS |
| Search | W-2a to W-2d: keyword search; smart search labelled "keyword parser (no AI)"; Arabic refused without consent; an empty result offers to report | PASS |
| Lost report | W-3a to W-3e: field errors; published; private details hidden on the item page and from guests | PASS |
| Found report with photo, detection off | W-4a to W-4g, W-5a to W-5c: a fake `.jpg` refused; check "unavailable"; Approve disabled until review; a blur area; the approved thumbnail; "Suggest details" honest and changes nothing; no detection hints; Diagnostics says no verified model | PASS |
| Matching without AI | W-6a: "AI ranking is unavailable on this server right now. No result is guessed or invented." is on the page (FAIL is a script mistake, section 5). W-6b: guests asked to sign in | PASS (see section 5) |
| Claims | W-7a to W-7i: own post has no claim form; guests have none; empty answers refused; a double click sends **one** claim ("Omar x1"); decline asks first; accept opens the chat; the claimant sees "Accepted"; the declined user sees "Not accepted" | PASS |
| Chat and hand-over | W-8a to W-8g: messages both ways without reload; a third user cannot read the chat; hand-over closes the compose box; item shows Returned; block asks first; another user's chat shows nothing | PASS |
| Notifications | W-9a to W-9d: 3 new for the owner; Open goes to the chat and marks it read (3 → 2); Mark all as read clears; guests asked to sign in | PASS |
| Privacy page | W-10 | PASS |
| My posts | P-6a to P-6e: edit saved; Cancel keeps the post; mark returned with confirmation; delete a **returned** post after confirmation (D2 fixed); deleted post gone for guests | PASS |
| Layout and accessibility | N-2: the sidebar marks the current page. L-1: 10 pages × 5 widths (1280, 1024, 768, 480, 375 px), with no horizontal overflow, exception or cut label. L-3: the first Tab reaches "Skip to main content". L-4: reduced motion leaves no animated element. L-5: no console or JavaScript error from FindBack in any context | PASS |

Earlier Chrome runs, before or without the fixes:
- **Run B:** 53 of 59.
- **Run B2:** 44 of 51.

Their failures are explained in sections 4 and 5. The results of each run are kept as JSON.

### 3d. Guests and Google sign-in

- Guests can browse and open items, and they see no claim form.
- Matches, My posts, Claims, Chats, Notifications and Diagnostics ask guests to sign in.
- Run B3, W-1a: the guest sidebar says "Browsing as a guest".
- Without a session, `GET /me`, `/notifications` and `/diagnostics` return **401** "Sign-in required."
- `GET /auth/google/start` returns **503 `oauth_unavailable`** "Google sign-in is not available here.", which is honest: no OAuth client is set up locally.
- Run B3, W-1c: the session cookie is HttpOnly and SameSite=Lax, and not Secure on local http.
- **Real Google sign-in was not tested.** It needs HTTPS, an OAuth client and a deployment (B4, B5). Production sign-in remains unverified.

### 3e. Ollama stopped while the backend expects it (`p12_ollama_down.py`, `p12_diag.py`)

With the backend still running Run A's settings, I stopped Ollama. All 6 checks passed:

| Check | Result |
|---|---|
| O-1, Diagnostics | "Local AI: Configured, but not ready… ⚠ Unavailable". Detection stays Available. |
| O-2, Smart search | Still answers in 4.9 s, labelled "Read on the FindBack server by the keyword parser (no AI)". |
| O-3, Compare details (no AI) | Still works. |
| O-4, AI ranking | "AI ranking is unavailable on this server right now. No result is guessed or invented." after 5.9 s. Nothing invented. |
| O-5 | No traceback or JavaScript exception. |

O-1 was first recorded as PASS while the page still showed "Checking…" (section 5). It was re-read with a proper wait, and the result above is that re-read.

**Recovery without a backend restart:**
- I started Ollama again. It took about 94 s to answer, because one of its GPU discovery steps timed out (Ollama's own log).
- After that, Diagnostics showed "Set up and ready" again.
- The first matching call failed honestly: Ollama returned HTTP 500 because its runner crashed once while loading (`0xc0000409` in Ollama's log). The backend showed "unavailable".
- The next call returned results (200, 10.7 s).

### 3f. Backend lost and restarted (`p12_disconnect.py`)

I stopped the backend while the frontend and a signed-in user stayed up. All 11 checks passed:
- **D-2:** guest Browse, signed-in My posts and the Dashboard each showed "The FindBack server cannot be reached right now. Please try again in a moment." There was no traceback, and no `httpx` or `ConnectError` text.
- **D-3:** the sidebar showed "Server unreachable".
- **D-4:** the report page did not crash.
- **D-5:** there were no JavaScript exceptions.
- **D-6:** the replacement backend was up in 18 s.
- **D-7:** Browse recovered without restarting the frontend.
- **D-8:** the signed-in user was **signed out** after the restart. This is expected locally: the emulators keep data in memory, so accounts and posts disappear with the backend (`docs/demo.md`).

## 4. Defects found and fixed

### D1. AI ranking failed whenever the local model looped (`ai/tasks/match_rank.py`, `ai/parsers.py`)

- **Seen:** in Run A, with local AI on, "Find possible matches" said "unavailable". The direct API call returned `503 matching_unavailable` after exactly 25 s, three times in a row.
- **Cause:** shown with `repro_match.py`, using the app's own code and longer deadlines. `qwen2.5:1.5b` repeated one phrase in a `reason` ("both have a description of being left on a table near the library doors, …") until it hit the 4,096-token output cap (`done_reason: length`). That took longer than the 25 s deadline. The answer format sent to the model allowed strings of any length.
- **Fix:**
  - The match schema now bounds `reason` and `differences` with `maxLength` 260 (`MATCH_TEXT_MAX`). This is the length the parser already cut to.
  - The list is bounded with `maxItems` 20 (`MATCH_CANDIDATES_MAX`).
  - Ollama enforces both bounds while generating.
  - Gemini ignores `maxLength` without error and enforces `maxItems`, according to its structured-output page as read on 2026-12-17. The parser still cuts every text to the same 260 characters for every provider.
- **After the fix:**
  - The same request finished in 6 s.
  - In the live app, three of three calls returned 200 in about 8 s, labelled "Ranked by qwen2.5:1.5b … Processed on the FindBack server (local AI)".
  - All IDs were real.
  - Run A2 passed 19 of 19.
- **Regression tests** in `tests/backend/unit/ai/test_tasks.py`:
  - `test_the_match_schema_bounds_every_reason_and_the_list` fails without the fix.
  - `test_a_reason_longer_than_the_schema_allows_is_still_cut`.
- **Not fixed, because it is not a code defect:** the 1.5B model's rankings are poor. It rated all 7 found items "possible" with the same reason, the right earbuds included. This is already in `docs/known_issues.md`. The page labels the answer as local AI and shows "Compare details (no AI)" next to it.

### D2. My posts: the confirmation was hidden on the Returned tab (`views/my_posts.py`)

- **Seen:** in Chrome, Delete on a post in the **Returned** tab seemed to do nothing. Run B, P-6, failed with "no clickable 'Yes, delete it'". The replay showed that the page re-ran with **Open** selected. Clicking **Returned** again revealed the waiting "Yes, delete it" / "Cancel".
- **Cause:** untracked `st.tabs` went back to the first tab on every rerun. The same affected the "Private proof notes" toggle of returned found posts.
- **Fix:**
  - The tabs now have a key and an `on_change` callback that records the chosen tab by name ("open" or "returned").
  - That name is passed as `default`.
  - The name is used, not the label, because the labels carry counts that change after a delete.
- **After the fix:**
  - In Chrome, the Returned tab stays selected and shows the confirmation, and the delete succeeds (R-6).
  - Run B3 passed P-6b to P-6e.
- **Regression tests** in `tests/frontend/test_claims_pages.py`:
  - `test_deleting_a_returned_post_keeps_its_tab_and_confirmation` fails without the fix (selected tab 0 instead of 1).
  - `test_the_chosen_tab_is_remembered_by_name` (3 cases).

## 5. Test-script problems (not app defects)

These failures came from the scratch scripts. Each was checked against the app before it was dismissed.

| Check | Why it failed | How it was settled |
|---|---|---|
| W-4f, W-6a (Run B) | They expected the old wording "AI provider" or "not connected", which `b14db50` replaced on purpose. | The current texts are checked instead. |
| W-7h, W-7i (Run B) | The claimant's status is on the **Sent** tab, but the script read the default **Received** tab. | Replay R-3 found "Accepted… Arrange the hand-over" and "Not accepted" on the Sent tab. |
| P-6a (Run B) | It searched for lowercase "saved". The page says "Saved your changes to …". | The API returned the edited campus area, "Sports hall, east entrance". |
| W-7e and the W-7, W-8, W-9 follow-ups (Run B2) | B2 reused Run B's data, so the same finder account saw two claims from Omar. | The emulator held exactly one claim per user per item (no duplicate). B3 was run on fresh data. |
| W-6a (Run B3) | The check required that "Ranked by" appear nowhere on the page. The button's own caption says "Ranked by an AI on the server, when one is switched on." | The recorded page text holds the full unavailable message and no ranking, and the backend answered 503. The condition now looks for "Processed on the FindBack server" instead. |
| O-1 (first read) | The script read Diagnostics while it still said "Checking…", and the check passed by accident. | Re-read with a wait (section 3e). |
| `isolation.py`, first attempts | The script sent a cookie. The API reads only `Authorization: Bearer`, and `httpx` files `localhost` cookies under `localhost.local`. | It now sends the bearer token as the frontend does. |

## 6. Log review (`scan_logs.py`)

The scan covered every log of this phase:
- backend logs of Runs A, A2, B and B3;
- frontend logs;
- Ollama logs;
- demo-data logs.

**No secrets or personal data:**
- no API keys or private keys;
- no bearer, JWT or session-cookie values;
- no email addresses;
- no test users' names;
- no private item text;
- no photo data;
- no query strings on API paths.

**HTTP 5xx answers.** All of them were expected `503`s:
- `matching_unavailable` (D1 before the fix, and Ollama stopped);
- `photos/describe` (no vision model);
- `auth/google/start` (no OAuth locally).

**Backend stderr** holds only the router's fixed failure labels: `no_model`, `timeout`, `status_500`.

**Ollama** logged one ERROR: its runner terminated (`0xc0000409`) while loading after the restart. That is Ollama's own crash, covered in section 3e.

**Frontend (both processes).** They logged 38 tracebacks (21 and 17), all the same: `ConnectionResetError [WinError 10054]` in `asyncio/proactor_events.py`. This is Python's Windows event loop reporting browser connections that closed abruptly, as the test scripts close tabs. It is not FindBack code, has no user-visible effect and contains no data.

## 7. Remaining limitations

**Model quality**
- **AI ranking quality:** `qwen2.5:1.5b` ranks poorly. Use "Compare details (no AI)" alongside it. A larger model needs its own licence approval.
- **Detection accuracy is unmeasured (B2).** The ten photos are a compatibility check, not an evaluation. Wrong labels (headphones as "suitcase") are common outside COCO's classes.

**Local setup**
- **No vision model:** the automatic photo check and "Suggest details from the photo" honestly say *unavailable*, and people review photos themselves.
- **Ollama start-up:** on this laptop a restart took about 94 s, and the first call after it failed once. FindBack reported both honestly.
- **Emulator data is temporary:** restarting the backend signs everyone out and clears posts. That is by design for the local demo.

**Not verified**
- **Production is not verified:** real Google sign-in, HTTPS, the `__Host-` cookie, HSTS and deployment (B4, B5). Gemini was not called (no key, B3).
- **Browsers:** only headless Chrome 158 was used. Firefox, Safari, phones, touch and screen readers are unchecked.

## 8. Tests and checks after the fixes

All the browser work had finished and every process I started was stopped (section 9) before these ran. Results:

| Check | Result |
|---|---|
| Offline suite (live rehearsal excluded) | **3,531 passed**, 255 deselected. That is the earlier 3,525 plus the 6 new tests |
| Emulator suite (`demo-findback-test`, loopback) | **255 passed** |
| Coverage, offline | **94.91%** |
| Coverage, both suites | **99.63%** (8,544 statements, 1,786 branches) |
| The three changed source files | 100% each |
| Files below 100% | Unchanged from the README list |
| Ruff | All checks passed |
| Formatting | 350 files already formatted |
| Strict mypy | No issues in 320 source files |
| `git diff --check` | Clean |
| `uv audit` | No known vulnerabilities in 90 packages |
| `uv.lock` and `pyproject.toml` | Unchanged |
| Python share | 99.29% of application code (14,262 of 14,364 lines); 99.74% with tests |
| Original TypeScript project | 0 changes |

## 9. Processes

Every process this phase started was recorded by PID and stopped by PID tree at the end:
- Ollama;
- four backends;
- two frontends;
- Chrome.

The user's own Chrome windows were not touched. Ollama stays installed and can be started again as in section 2.

## 10. Automated versus human verification

**Automated (this report):** everything above. A script drove headless Chrome and the API and read text, states and screenshots. A script can confirm that a label exists, not that it reads well.

**Still needs a person:**
- Repeat sections 3c and 3e by hand in a visible browser.
- Judge readability and focus order with a screen reader.
- Check other browsers and a phone.
- Confirm the wording of the AI warnings and the detection hints.

**Evidence** stays outside the repository in `D:\dev-tmp\findback-python\p12\`:
- each run's results as JSON (`runA2-live-ai.json`, `run-*.json`, `runB3-final.json`);
- the logs;
- the screenshots in `shots\`.

The screenshots show only synthetic accounts, test posts and the CC0 photos.

# Implementation progress (completion directive)

Tracks the "full project completion directive" batch by batch: what is done, with evidence,
what remains, what is blocked and the exact next task. Statements follow the project rule:
nothing is called done, tested or verified without a run that shows it.

- **Last updated:** 2026-12-25 (section 3h)
- **Branch:** everything is on `main`. PR #1 was merged on 2026-12-22; section 3g followed from
  `phase-11` on 2026-12-24 as a fast-forward. Base commit `203f593`.
- **State of this work:** section 3g is the final pass and section 3h what followed it. Statements
  in older sections describe the day they were written.

## 1. Batches

| # | Batch | Status |
|---|---|---|
| 1 | Repository audit and architecture preparation | Done |
| 2 | YOLOX licensing, model selection, ONNX detector (V0, V2) | V2 done. V0 done 2026-12-17: OpenCV Zoo YOLOX-S chosen by the owner, downloaded once outside the repo, checksum verified, real inference checked (section 3e). V6 tooling and model card done; evaluation results blocked (B2) |
| 3 | Detection pipeline and backend integration (V3) | Done |
| 4 | Detection review interface (V4) | Done |
| 5 | Matching and AI integration (V5/M5) | M5 done. Matching B1 (simple attribute match, no AI) built 2026-12-17. Ollama connected and verified live with `qwen2.5:1.5b` (section 3e). M1 to M4 stay unapproved; live Gemini is blocked (B3: no key) |
| 6 | Professional Streamlit redesign | Done. AppTest plus one automated headless-Chrome run (section 3c). Other browsers and real devices are unchecked |
| 7 | Claims, chat, notifications, authentication | Audited, with fixes (section 2). Google sign-in over HTTPS is blocked (B4); account deletion and export need a decision (privacy Q2) |
| 8 | Security, privacy, production infrastructure | Done where no approval is needed: headers, access log, privacy wording, write rate limit (RL-5), Q8 answered. Retention (B6), scanner and CI (B7) and deployment (B5) are blocked |
| 9 | Page-to-backend integration review | Done (section 2) |
| 10 | Full regression, documentation, release preparation | Done up to committing: final suites, measurements and the audit (sections 6 and 8); seven commits (section 7), pushed with approval |

## 2. Completed work and evidence

**Batch 1 (audit).**
- OpenCV 4.14.0 is installed and has `cv2.dnn.readNetFromONNX` and `cv2.dnn.NMSBoxesBatched`,
  so V2 needs no new dependency (architecture section 8.6 planned OpenCV DNN).

**Batch 2 (V2): `src/findback_backend/vision/onnx_yolox.py`, `vision/factory.py`.**
- YOLOX reference pre- and post-processing on OpenCV DNN.
- The model is loaded only from the bytes whose SHA-256 matches the pinned value. The file
  is read once and capped at 256 MB.
- New `NullReason` values: `model_unreadable`, `checksum_mismatch` and `load_failed`. They
  replace `runtime_not_built`.
- `ObjectDetector.inspect` returns person boxes separately (`vision/base.py`, `Inspection`).
- Tests: `tests/backend/unit/vision/test_onnx_yolox.py`.
  - Synthetic YOLOX outputs for every stride, the letterbox scale, clipping, the threshold,
    per-class NMS, the object cap, person splitting, failure cases and thread safety.
  - The real loader is shown working with a hand-encoded ONNX graph that OpenCV loads and
    runs.
  - The tests prove the decoding, not detection quality.
- The vision package has 100% line and branch coverage from its unit tests.

**Batch 3 (V3).**
- `POST /photos/check` returns a transient `detection`, and person boxes are added first to
  `suggestedRegions`.
- Items: `POST /items` and `PUT /items/{id}` detect only on a thumbnail whose approval token
  verifies.
  - Only `ok` results are stored, as `detection` in the item document.
  - A replace without a new thumbnail keeps the detection.
- `ItemPublic.detection` was added.
- The service container builds the one detector.
- Tests:
  - `tests/backend/api/test_photo_detection.py`
  - `tests/backend/integration/test_items_detection.py` (emulator)
  - `tests/backend/unit/repositories/test_mappers.py` (detection round trip, unreadable
    stored values)
- `tests/architecture/test_vision_boundaries.py` now pins the four modules that may use the
  vision package.

**Batch 4 (V4).**
- The report step lists the detected objects, outlines them in the live preview, and offers
  "Use detected category" after approval. The category is never applied by itself.
- Item details show "Detected in photo".
- Tests: `tests/frontend/test_detection_review.py`.

**Batch 5 (M5).**
- `ai/tasks/match_rank.py` adds `detectedObjects` to items with a stored detection.
- When the source item has labels, each candidate also gets `sharedDetectedObjects` and
  `detectedObjectOverlap`.
- The AI is told these are weak hints. Without an AI there is still no ranking.
- Tests: `tests/backend/unit/ai/test_match_detection.py`.

**Batch 8 (part).**
- API responses add `X-Frame-Options: DENY` and a restrictive `Content-Security-Policy`.
  - A route that sets its own CSP keeps it, and the dev docs page is exempt.
  - HSTS is sent when the public URL is HTTPS.
  - Tests: `tests/backend/api/test_security_headers.py`.
- uvicorn's access log no longer shows query strings, so the logout ticket and OAuth
  `code`/`state` stay out (`api/access_log.py`, `tests/backend/api/test_access_log.py`).
  This resolves privacy Q6.
- Privacy-page wording corrected as proposed in `docs/privacy.md` section 8, plus one
  sentence on object detection (`tests/frontend/test_privacy_wording.py`). This resolves Q5.

**Batch 6 (redesign).**
- Design system v2 in `src/findback_frontend/ui/theme.py`:
  - colour, spacing, radius and shadow tokens;
  - sidebar, widget, card, pill, chip, timeline and photo-viewer styles;
  - responsive breakpoints at 1024, 768 and 480 px, and `prefers-reduced-motion`.
- `.streamlit/config.toml` matches the tokens.
- New components in `ui/components.py`: breadcrumbs, `pill`, `timeline`, `empty_state` with an action, `photo_viewer` with detection outlines, `detection_chips` and a footer. New icons.
- Navigation is grouped (Discover, My activity, Trust & safety). Every page header has a breadcrumb.
- Pages:
  - **Dashboard:** a "Your activity" panel with real counts (my posts, claims waiting, accepted claims, unread notifications) and working shortcuts. It is hidden for guests and on an API error.
  - **Item details:** a photo viewer with outlines, a status timeline and detection chips.
  - **Claims:** a progress timeline on every card, counts on the tabs, and a confirmation before declining.
  - **Chats:** a status pill and a hand-over timeline.
  - **Notifications:** an icon and tone per type, an unread dot, and New and Earlier groups.
  - **My posts:** summary pills, Open and Returned tabs, and an empty state that leads to the report form.
  - **Browse:** "Clear filters", and an empty result that offers to report.
- No fake data was added. A static scan found no button without an effect: every `st.button` result is used or has `on_click`.
- Tests: `tests/frontend/test_redesign.py` (32), plus updated `test_claims_pages.py` and `test_detection_review.py`.

**Batch 7 (claims, chat, notifications audit).**
- All business rules stay in the backend. Streamlit only calls the API and shows its answers.
- **Claims:**
  - Submit and decide send an `Idempotency-Key`.
  - The backend decides permissions and state; `409 invalid_state` is explained.
  - Declining now needs confirmation, and "Keep it pending" sends nothing (test).
- **Chats:**
  - Messages, block and return send idempotency keys; block and return need confirmation.
  - Report and scam check exist; polling uses a cursor in a fragment.
  - Blocked and closed chats show their state.
- **Notifications:** each type's destination matches the backend (claim received and claim declined go to Claims; the others go to Chats with the claim ID, which is the chat ID). Opening a notification marks it read first.
- **Not done:** account deletion and export (privacy Q2) need a product decision. No business logic was moved into Streamlit.

**Batch 2/V6 (evaluation infrastructure).**
- `src/findback_backend/vision/evaluation.py`:
  - per-label AP (all-point interpolation, IoU 0.5), mAP, precision and recall, category accuracy, latency median and p95;
  - a strict manifest parser (no `person`, no path escape);
  - a runner that refuses any `unavailable` result.
- `src/findback_backend/tools/evaluate_detector.py`: a command-line tool that verifies the model checksum and writes a JSON report with the model and dataset SHA-256. It writes no report on any failure.
- `vision/factory.py`: `detector_from_file`, which `build_detector` now uses.
- Tests:
  - `tests/backend/unit/vision/test_evaluation.py`, with hand-worked numbers;
  - `test_vision_boundaries.py`: the tool is a pinned vision user, and no app module imports `findback_backend.tools`.
- Docs: `docs/model_card.md` (every result "Not measured") and `docs/detector_evaluation.md`.
- **Licensing from local information only.** Neither the venv nor the repository holds the YOLOX sources, weights or licence files. The only local statements are the architecture's: the code is "believed to be Apache-2.0", the weights are unverified, and AGPL/GPL models are excluded.
- **The B1 approval needs:**
  - the YOLOX repository licence file at its source (Megvii-BaseDetection/YOLOX);
  - the licence attached to the released YOLOX-Tiny weights and to any ONNX export;
  - the COCO annotation and image terms;
  - then one download approved by the owner.

**Batch 8 (security, continued).**
- **RL-5:**
  - `limit_writes` gives every signed-in write outside the AI routes 60 requests a minute per user. Over the limit: `429 rate_limited` with `Retry-After`.
  - It covers items, the secret, claims, decisions, messages, block, return, reports and `/photos/redact`.
  - It is counted apart from the AI limit. Logout and notification reads are not limited, on purpose.
  - Tests: `tests/backend/api/test_rate_limit.py`, `tests/architecture/test_routes.py::test_exactly_the_writes_have_the_write_limit`.
  - The API docs inventory has a "Write limit" column, which `tests/architecture/test_api_docs.py` checks.
- **Privacy Q8** is answered from the installed Streamlit 1.68 source: uploads are kept in memory per session, and Starlette spools files over 1 MB to an anonymous temporary file during parsing.
- **Upload memory and session security:** not changed in this batch.
  - The backend body limits (UL-1) and the 2-job image semaphore stay as before.
  - Session cookies and logout tickets stay as in `docs/security.md`.
  - No new review of them was done beyond Q8 above.
- **Retention:** no period was invented (B6).

**Documentation updated:**
- `docs/architecture.md` sections 8.5 and 8.6, and the section 5.4 correction
- `docs/api.md`
- `docs/privacy.md`
- `docs/security.md`: DS-6 is now Partial, IV-6 is still Partial with a new scope, and LG-2
  is now Implemented. Totals: 72 / 10 / 6 / 2.
- `docs/known_issues.md`
- `README.md` (phase rows 8.7, 10, 12 and 13)
- Since Batch 6: `docs/security.md` (RL-5 Partial; totals 72 / 11 / 5 / 2), `docs/api.md`
  (write limit), `docs/privacy.md` (Q8), `docs/known_issues.md`, `docs/model_card.md` and
  `docs/detector_evaluation.md` (new)

**Checks run on 2026-12-17:** see section 6.

## 3. Blockers

Nothing in this section is done. Each blocker is listed under what it needs.

**Requires the owner's approval**
| ID | Blocker | Effect |
|---|---|---|
| B1 | **Resolved 2026-12-17.** The owner chose the OpenCV Zoo YOLOX-S export (`docs/yolox_licence_review.md`, section 6). Whether to switch detection on for real users in a deployment stays open (it is off by default). | — |
| B3 | **Live cloud AI and a vision model.** Gemini needs a key and approval. Ollama is approved with a text model only; a local vision model needs its own approval with a clear licence. | The photo check and "Suggest details" have never run against a real model; Gemini has never answered. |
| B7 | **Regular scanning and CI (DS-4, DS-5).** `uv audit` (built in, no new dependency) found no known vulnerabilities on 2026-12-17. Running it regularly, and a CI workflow, is a GitHub change: see the draft in `docs/pending_decisions.md`. | Checks run only locally. |
| Q2 | **Account deletion and export (privacy Q2).** A product decision. | No such feature exists. |
| Q7 | **AI consent for matching and "Suggest details" when Gemini is on (privacy Q7).** A design decision. | The approved design sends public data to the cloud without a per-use consent. |
| — | **Push and merge.** | PR #1 stays unmerged; `main` is unchanged. The section 3b commits are local only. |

**Requires a person, other browsers or real devices**
| ID | Blocker | Effect |
|---|---|---|
| U2/U4 | Session cookie and sign-in link: checked locally in headless Chrome 158 on 2026-12-17 (section 3c). | Not checked by a person, in another browser, or in production. |
| UI | The Batch 6 redesign: one automated Chrome run at five widths, 200 % zoom, keyboard only and reduced motion (section 3c); detection, local AI and both matching methods in one more Chrome run (section 3e). | Firefox, Safari, real phones, touch and screen readers are unchecked. |

**Requires external credentials or a deployment**
| ID | Blocker | Effect |
|---|---|---|
| B4 | Production Google sign-in (6B-2, L9) over HTTPS. | Production sign-in is not verified. |
| B5 | A real deployment (D7): one host for backend and Streamlit, HTTPS, a shared rate limiter. | HSTS, the proxy and Streamlit's own headers are untested; rate limits stay per process. |
| B3 | A Gemini key (after approval), or an approved local vision model. | See above. |
| B6 | Retention periods (privacy Q1) and Firestore TTL policies, an owner or legal decision applied at deployment. | No retention is configured; none was invented. |

**Requires labelled evaluation data**
| ID | Blocker | Effect |
|---|---|---|
| B2 | A consented, labelled set of campus photos (decision D6), labelled as in `docs/detector_evaluation.md`. | No accuracy, precision, recall or latency may be claimed. |

## 3a. Work after the push (2026-12-17)

- **Push:** `phase-11` was pushed to `origin`, fast-forward `203f593..4481669`, without force. `main` is unchanged, and PR #1 was not merged.
- **V0 licence review:** `docs/yolox_licence_review.md`, read from the primary sources (the YOLOX LICENSE, README and ONNX demo; the GitHub release API; the COCO terms source). `docs/model_card.md` was updated with what was verified.
- **Deployment readiness and production sign-in audit:** `docs/deployment_readiness.md`. It covers the production settings the code enforces, ten deployment requirements, a code review of the OAuth and logout path, and the post-deployment checks.
- **Browser test preparation:** `docs/browser_test_plan.md` covers navigation, every page, layout widths, the keyboard, reduced motion and the post-deployment repeat.
- **Privacy and other decisions:** `docs/pending_decisions.md` (B1, Q1/B6, Q2, Q7, B3, B7), with options and recommendations. Nothing there is decided.
- **Dependency scan:** `uv audit --frozen`, no findings in 90 packages; `uv.lock` unchanged. `docs/security.md` DS-4 is now Partial (totals 72 / 12 / 4 / 2).

## 3b. Release-directive work (2026-12-17)

- **Push:** `bbf2b83` was pushed to `origin/phase-11` as a fast-forward, without force.
- **Weights licence:** upstream issues #1865 and #1915 show the question is open, with no maintainer answer. `docs/yolox_licence_review.md`, `docs/model_card.md` and `docs/pending_decisions.md` now say "unresolved" and give options A to D.
- **Decoder guard:** an export that decodes boxes inside the graph keeps the same output shape. `onnx_yolox.py` now reports `unavailable` when a candidate's centre is more than 8 cells from its grid cell, instead of drawing misplaced boxes. Tested on synthetic outputs only (`tests/backend/unit/vision/test_onnx_yolox.py`).
- **Browser plan:** section 3a adds ten end-to-end workflows (W-1 to W-10) with two accounts: sign-in, smart search, lost and found reports, photo and blur, detection review, matching, claims, chat and hand-over, notifications, privacy. A launch smoke check ran the documented commands: health, ready, seed, Streamlit and the dev login form all answered 200. No browser step has been carried out.
- **Production readiness:** `docs/deployment_readiness.md` section 1 now covers CORS (off by design), the Origin guard, API docs off in production, the probes, startup validation, shutdown, and logging. Logging gap: the app's own warnings have no configured handler, so D-10 now asks for a `--log-config` file.
- **Product audit:** account deletion and export (Q2), consent for cloud AI (Q7), retention (Q1/B6) and live AI (B3) stay owner decisions. Sign-in stays without a rate limit, for the reason given in `docs/security.md`. The notification lifecycle (create, list, mark read, mark all read) is complete except retention, which is B6.

## 3c. Browser validation (2026-12-17)

- **Push:** `bbf2b83..438ca20` was pushed to `origin/phase-11` as a fast-forward, after a fetch showed no divergence.
- **Run:** W-1 to W-10, the page checks and L-1 to L-5 in headless Chrome 158, against the emulators. Five accounts each had their own browser context. Chrome was driven by a scratch script outside the repository; no new dependency.
- **Results:** every workflow passed. W-5 passed with detection off; detection on is blocked by B1. Details are in `docs/browser_test_plan.md`, section 6.
- **Defects fixed (D-1 to D-13 in that section):**
  - The dev form's CSP blocked the sign-in redirect (`9b7ba6b`).
  - Streamlit took about 2.3 s per request to reach `localhost` over IPv6 first (`4aff3b8`).
  - The rest are in `e9938e8`:
    - sign-in and sign-out opened a new tab;
    - button labels were unreadable;
    - the colour filter added by smart search was not explained;
    - labels were cut off on the report and My posts pages;
    - the "Suggest details" notice appeared away from its button;
    - another user's chat said "item" instead of "conversation";
    - the Privacy page did not state the missing account deletion and data export;
    - narrow layouts: the collapsed-sidebar button covered the breadcrumb, stat labels ran out of their cards, and columns did not stack while the sidebar was open.

  Each fix has a regression test.
- **Sidebar (D-14, `7dea1dc`):** the current-page style relied on `aria-current`, which Streamlit never sets. The current link is now marked through a keyed container, and the fix was rechecked in Chrome.
- **Configuration (`89125b0`):** `FINDBACK_AI_PROVIDERS_ENABLED` was missing from `.env.example`. A test now requires every backend setting to be listed there.
- **Documentation reconciled with the code:**
  - `security.md`: SC-5 is now Partial, and the totals are updated.
  - `privacy.md`: the new Privacy page sentence was checked.
  - `model_card.md`: what users see with detection off.
  - `known_issues.md`, `live_verification.md` and `README.md`: the browser results.
  - Notification ownership: a stranger marking a notification read gets 404 (`tests/backend/integration/test_notifications.py`).
  - Every write the frontend sends carries an `Idempotency-Key`. A double click on "Send my claim" created one claim in Chrome.

## 3d. Release-readiness pass (2026-12-17, local commits)

**Dependency audit.** `uv audit --frozen` (network allowed for this command only): "Found no known vulnerabilities and no adverse project statuses in 90 packages". `uv.lock` is unchanged. No upgrade was needed, so direct and transitive dependencies did not have to be told apart.

**Defects found and fixed.** Each has a regression test.
- **Secrets in the startup refusal (`8f43785`):** an unsafe configuration stops the backend with a pydantic error whose text echoed the raw inputs. Its truncated tail printed the Gemini key's value in a test with dummy values. The settings now hide input values (SE-1).
- **TTL could never delete idempotency records (`20529d0`):** Firestore TTL acts only on timestamp fields, and `expiresAt` was a number. It is now a timestamp; older records are still read. Checked on the emulator.
- **Developer wording shown to users (`8938431`, D-15):** "Start the backend and try again" and "Backend offline" are now user-facing. Checked in Chrome with the backend stopped (E-1).
- **No log handler for the app (`399b939`, D-10):** added `deploy/uvicorn-logging.json`, tested through `uvicorn.Config`. The query-string filter still applies.

**Reviewed, no change needed.**
- **YOLOX decoding:** it matches the reference pipeline (letterbox, grids, exp sizes, objectness × class score, class-aware NMS at 0.45, un-scaling). Boxes refer to the decoded, upright image.
- **Uploads:** the format is sniffed from content, the pixel count is checked before decoding, metadata is dropped and the orientation applied.
- **Firestore rules:** deny all.
- **API validation errors:** only error kinds are logged, and the answer is a fixed message.
- **Notifications:** a stranger gets 404.
- **Duplicate writes:** every write carries an idempotency key.
- **Production diagnostics:** the route is not mounted.
- **Profile and registration:** the original app has neither page; an account is created at first Google sign-in, so this is parity.

**Final checks (2026-12-17, at `76358dd`):**
- Offline suite: 3,437 passed.
- Emulator suite: 254 passed.
- Coverage: 94.77% offline, 99.64% combined.
- Python share: 99.49% of application code, 99.81% with tests.
- Ruff, format and strict mypy (315 files) are clean, and so is `git diff --check`.
- The API documentation test passes.
- The original project has 0 changes.

**Status by area.** The column headings mean:
- **Implemented:** the code exists.
- **Tested:** automated tests cover it.
- **Seen in a browser:** the automated Chrome run of section 3c or E-1. A person has not repeated it.
- **Production:** nothing has been deployed, so no row is production-verified.

| Area | Implemented | Tested | Seen in a browser | Blocked by |
|---|---|---|---|---|
| Dev sign-in, sessions, logout | Yes | Yes (unit, emulator) | Yes | — |
| Google sign-in over HTTPS | Yes | Partly (L1 to L8 live, emulator) | No | B4, B5 |
| Browse, keyword smart search | Yes | Yes | Yes | — |
| Smart search with local AI | Yes | Yes (fakes) | Yes, live `qwen2.5:1.5b` | — |
| Smart search with cloud AI | Yes | Fakes only | Consent path only | B3 |
| Lost and found reports, photo review, blur | Yes | Yes | Yes | — |
| Automatic photo check, Suggest details | Yes | Fakes only | "Unavailable" path | B3 |
| Object detection (YOLOX-S) | Yes, off by default | Synthetic outputs; real model in a compatibility check | Yes, with the real model (section 3e) | Accuracy: B2 |
| Matching: compare details (no AI) | Yes | Yes (unit, emulator) | Yes | — |
| Matching: AI ranking | Yes | Fakes | Yes, live local model; "unavailable" path | Quality of the 1.5B model is low (known issues) |
| Claims, chats, hand-over, block | Yes | Yes | Yes | — |
| Notifications | Yes | Yes | Yes | Retention: B6 |
| My posts: edit, return, delete | Yes | Yes | Yes | — |
| Privacy page | Yes | Yes | Yes | — |
| Account deletion and export | No | — | — | Q2 |
| Retention (TTL) | Fields ready | Yes (field type) | — | B6 |
| Logging for production | Config file | Yes | — | Where logs are kept: B6 |
| Proxy, HTTPS, `__Host-` cookie, HSTS | Requirements written | Cookie and headers in tests | No | B5 |
| CI and regular scanning | Draft only | — | — | B7 |

## 3e. Product-completion pass (2026-12-17, local commits, not pushed)

**Owner decisions used.** Detector: OpenCV Zoo YOLOX-S (Apache 2.0 stated by the publisher; [yolox_licence_review.md](yolox_licence_review.md), section 6). Local AI: Ollama with the text model `qwen2.5:1.5b` only (Apache 2.0), on loopback; no vision model.

**Commits:** `5cab2fc` (YOLOX-S support, input size setting, verified download script), `2084853` (Ollama connected through the container, readiness check), `b14db50` (B1 simple attribute match without AI), `39f0722` (optional local AI and detection in `run_backend.ps1`, [local_setup.md](local_setup.md)), `3e5d6bb` (docs), `a3f6337` (tests).

**Live checks (loopback only, outside the test suites):**
- API: Diagnostics showed local AI and detection available, cloud AI off. Smart search and ownership questions were answered by `qwen2.5:1.5b`. Its match rankings were often wrong (it missed an obvious pair and gave false reasons), which is why B1 was built.
- Headless Chrome, 19 of 19 checks passed ([browser_test_plan.md](browser_test_plan.md), section 8): detection on a real photo (backpack found, the person turned into a blur suggestion, approval still needs review), the opt-in "Use detected category" hint, "Detected in photo" on item details, local AI labels, and both matching methods.
- The detector's accuracy is **not measured** (B2). The model card's section 6a is a compatibility check on 10 public-domain photos, not an evaluation.

**Final checks (at `a3f6337`):**
- Offline suite: 3,525 passed (live rehearsal excluded).
- Emulator suite: 255 passed.
- Coverage: 94.90% offline, 99.63% combined (8,536 statements, 1,786 branches).
- Python share: 99.29% of application code, 99.74% with tests.
- `uv audit`: no known vulnerabilities in 90 packages; `uv.lock` and `pyproject.toml` unchanged.
- Ruff, format and strict mypy (320 files) are clean, and so is `git diff --check`.

## 3f. Final completion pass (2026-12-18, local commits, not pushed)

Directive: "Final completion, quality, security and release readiness". Full report:
[phase13_acceptance_report.md](phase13_acceptance_report.md).

**Owner decisions used (2026-12-18):** Q2 option c (account export and deletion,
amendment AD1); Q7 option b (cloud consent for each use); photo model
`qwen3-vl:2b-instruct` (replacing `qwen3-vl:2b`, removed); B7 option a (CI for the offline
checks).

**Commits:** `d972d4e` (hybrid AI check of matches, measured; consent only as JSON `true`),
`c6d911e` (local photo model, `think: false`, describe consent, vision evaluation),
`67a61d8` (account export and deletion), `7276a2d` (CI workflow), `397bb27` (photo
suggestions never name a person), then this pass's last fix, test and documentation commits
(matching error wording, account deletion edge tests, Phase 13 report and documents):
`4b15ab3`, `f66939f`, `98644f7`.

**Follow-up (2026-12-18, after the owner's review):** D13 applied (Diagnostics report the
detector built at startup; about 20 ms instead of 320 ms; architecture test made
stricter); "Report this post" on the item page (D9, parity with the original) and a
pointer to My posts for the poster (D10); a free-first matrix in `local_setup.md`; text
and photo models checked live on their own. Details: acceptance report, section 9.

| Area | Implemented | Tested | Seen in a browser (automated) | Blocked by |
|---|---|---|---|---|
| Dev sign-in, sessions, logout | Yes | Yes (unit, emulator) | Yes (runs A, B) | — |
| Google sign-in over HTTPS | Yes | Partly (L1 to L8 live, emulator) | No | B4, B5 |
| Browse, keyword smart search | Yes | Yes | Yes (run B) | — |
| Smart search with local AI | Yes | Yes (fakes) | Yes, live `qwen2.5:1.5b` (run A) | — |
| Cloud AI (Gemini), with consent for each use | Yes, off | Fakes only | Consent boxes only | B3 |
| Lost and found reports, photo review, blur | Yes | Yes | Yes | — |
| Automatic photo check | Yes, optional photo model | Fakes; 10 labelled photos | Yes (run A) | Misses people (0 of 3) |
| Suggest details from the photo | Yes, optional photo model | Fakes; 10 labelled photos | Yes (run A); person text withheld (run C) | — |
| Object detection (YOLOX-S) | Yes, off by default | Synthetic outputs; real model; corrupted model refused (run C) | Yes (run A) | Accuracy: B2 |
| Matching: compare details (no AI) | Yes | Yes | Yes | — |
| Matching: hybrid AI check | Yes | Fakes; synthetic sets measured | Yes, live local model; "unavailable" path | Real posts not measured |
| Claims, chats, hand-over, block | Yes | Yes | Yes (run B) | — |
| Reporting a post or a chat | Yes | Yes (API, emulator, AppTest) | Yes (run B for chats; Chrome 6 of 6 for posts) | — |
| Notifications | Yes | Yes | Yes (run B) | Retention: B6 |
| My posts: edit, return, delete | Yes | Yes | Yes (run B) | — |
| Privacy page, account export and deletion | Yes | Yes (API, emulator, AppTest) | Yes (run A) | — |
| Ollama unavailable, then back | Yes | Yes (fakes) | API run D (simulated by an unused port) | — |
| Backend lost and restarted | Yes | Yes | Yes (run E) | — |
| Retention (TTL) | Fields ready | Yes (field type) | — | B6 |
| Proxy, HTTPS, `__Host-` cookie, HSTS | Requirements and an example proxy file in `deployment_readiness.md` | Cookie and headers in tests | No | B5 |
| CI | Workflow committed locally | Architecture tests on the workflow | — | Runs once pushed |

**Checks on the final tree:** 3,757 offline and 260 emulator tests passed, none skipped
(the 555-test live rehearsal excluded as always); coverage 94.48% offline, 99.65% combined
(9,406 statements, 1,916 branches); Ruff, format and strict mypy (337 files) clean;
`uv audit` found no known vulnerabilities in 90 packages; Python share 99.30% (99.74% with
tests); `uv.lock`, `pyproject.toml` and the original project unchanged.

## 3g. Final pass for the submission (2026-12-23)

**Built**

- **Accounts:** registration, sign-in and password recovery by email; Google sign-in optional.
- **AI for visitors:** Gemini, with consent, for ownership questions and the scam check too; fixed
  scam rules without AI; `GET /ai/features`; daily limits for each user and address.
- **Detection:** larger working photo, overlapping parts, merged repeats, an ID per object; choosing
  or drawing one object; suggestions for that object only, with brand and a cautious category.
- **Blur editor:** drawing on the photo, with move, resize, remove, undo, reset and live preview by
  mouse and touch. Suggested areas start switched off.
- **Design:** landing page, sign-in pages, dashboard, report, browse, matches, claims, chats,
  notifications, my posts, privacy and diagnostics in one design, on desktop and phone.
- **Deployment:** container, Render Blueprint and guide (`docs/deployment.md`).
- **Documents:** new README; the phase table and the old measurements are in
  [project_history.md](project_history.md).

**Checked, on one Windows laptop**

- Ruff, Ruff format and strict mypy over the whole project.
- The test files of every changed area: frontend, API, AI, imaging, vision, settings, sign-in, rate
  limits, contracts, routes and API document. Emulator tests: the cross-layer journey, AI, item
  detection and development sessions. **The full suites were not run locally**, by the owner's
  instruction; the coverage and Python-share figures were not measured again.
- GitHub Actions ran the offline suite (without the live rehearsal) on Linux for commit `4909916`:
  passed, for the first time on GitHub. The emulator suite is not part of it.
- In Chrome, on the emulators: two people from registration to the confirmed hand-over, one of them
  on a phone-sized screen, and a look at every page.
- The production container with 512 MB of memory and throwaway keys.
- Detection on 70 COCO photos (`docs/detector_evaluation.md`, section 0).

**After the owner's first try:** a post showed every detected object with its score, even one under
a blurred area. A post now stores, shows and compares only the object its owner chose.

A browser whose session had ended still got the signed-in dashboard, without a name, because the
site only looked for a cookie. A session the server refuses now gets the guest pages everywhere,
and the sidebar says that the sign-in has ended.

**First real Gemini calls (2026-12-23, `run_backend.ps1 -Gemini`):** one smart search was answered
correctly in 0.9 s. The first photo suggestion failed with a server error from Google, and the page
wrongly said that no AI was available. FindBack now asks again up to twice after such an error and
says that the AI did not answer. After that, the owner's photo suggestions worked.

**From the owner's second try:** signing out takes one click and ends on the welcome page (it needed
a second link, "Finish signing out"). Ownership questions are offered only for a found item, on the
report, edit and item pages: a lost post cannot be claimed, so nobody would answer them.

**Not checked:** a real Firebase project with email accounts, Google sign-in by a person, matching,
ownership questions and the scam check with the real Gemini, Render, browsers other than Chrome, a physical phone.

**Failing before this pass, repaired in it:** 13 frontend tests (blur editor and object picker) and
2 architecture tests (vision boundaries), left behind by the earlier picker and editor commit.

## 3h. A real Firebase project, and a demo to try (2026-12-25)

**Built**

- **Real Firebase on the owner's computer:** `scripts/run_backend.ps1 -FirebaseKeyFile <file>` starts
  the new `preview` environment. Accounts and posts are kept in the owner's Firebase project. It
  answers only on this computer's own address and has no demo sign-in and no diagnostics.
- **Demo for judges and reviewers:** `demo/` and `.devcontainer/` start the complete application with
  12 demo posts in GitHub Codespaces or Docker. It uses the emulators and needs no key. Two people
  can be played with one click each ([demo/README.md](../demo/README.md)).

**Checked against the real Firebase project (Spark plan)**

- Two made-up accounts: registration, a post, a claim, a chat message and the confirmed hand-over.
- After a restart of the backend: sign-in in Chrome, and the post was still there.
- Both accounts were then deleted through the application, which left four documents without names or
  addresses; these were removed by hand.

**Checked for the demo, on one Windows laptop**

- The guide's tour in Chrome, from the one-click sign-in to the confirmed hand-over.
- Object detection on an uploaded photo; a sign-in posted from another website is refused.
- The official Dev Containers tool starts it; Chrome also reached it through a stand-in for the
  address that Codespaces gives.

**Not checked:** GitHub Codespaces itself (it needs a GitHub sign-in), whether Firebase's emails
arrive, Google sign-in by a person, Gemini inside the demo, and Render, which asked for a payment card.

## 4. Remaining work (not blocked)

None that can be done without one of the items in section 3. Minor known gaps are listed in
`docs/known_issues.md`.

## 5. Exact next task

A person repeating the main flows in a visible browser (`docs/browser_test_plan.md`). After that, collect a consented, labelled photo set (B2) so the V6 measurements can run with the approved YOLOX-S model. The other owner decisions are in `docs/pending_decisions.md`. The browser results, and what a person still has to repeat, are in `docs/browser_test_plan.md`, section 6.

## 6. Finalization audit (2026-12-17)

**Fixed in the audit**
- `api/access_log.py` now also cleans records whose arguments are a mapping
  (`logger.info("%(path)s", {...})`). Before, such a record kept its query string. Test:
  `tests/backend/api/test_access_log.py::test_named_arguments_are_cleaned_too`.
- `docs/architecture.md`: stale "planned, not implemented" notes for Y1 and the item
  `detection` field, the 8.6 status, the 8.7 phase row and the file tree now say what is built.
  The old coverage and Python-share figures are marked as superseded.
- `README.md`: measurements re-done (section 8), the phase-13 row updated, and the anchor fixed.
- One avoidable `type: ignore` removed from a new test.

**Checked, no change needed**
- **Frontend and backend wiring:**
  - Every `st.button` result is used or has an `on_click`.
  - Every page has AppTest coverage against the fake backend.
  - The cross-layer emulator test drives the real API client.
  - `rate_limited` (429) already has a friendly message.
- **Removed or changed test assertions:** only V1-era expectations ("nothing uses detection",
  "a model is never loaded", `runtime_not_built`) that V2 and V3 made false by design. Each was
  replaced by a stricter test: the pinned list of vision users, and a checksum mismatch that
  never reaches the loader.
- **Leftovers and secrets:**
  - No new `TODO`, `breakpoint`, `skip`, `xfail` or `pragma` in the changes.
  - No secrets, model files or e-mail addresses in changed or new files.
  - `.gitignore` is unchanged.

**Security and privacy audit of the new code**
- **Rendering:** detection labels, pills and breadcrumbs are escaped. Thumbnails pass
  `safe_thumbnail`. Icons are constant markup.
- **Write limit:** runs after authentication (the cached actor) and is never keyed on
  client-supplied identity.
- **Evaluation tool:**
  - It is confined to its photo folder and checks the model checksum before loading.
  - It writes no report on any failure, and nothing in the app imports it (architecture test).
- **Detection:**
  - It is never applied by itself.
  - Person boxes are never stored.
  - Clients cannot send detections (architecture test).

## 7. Commits (made 2026-12-17, pushed to `origin/phase-11` with approval)

In this order, each leaving the suite green on its own as far as the files allow.

1. **`feat(vision): YOLOX ONNX detector with checksum-verified loading (V2)`**
   - `vision/onnx_yolox.py`, `vision/factory.py`, `vision/null.py`, `vision/base.py` and
     `vision/__init__.py`.
   - Tests: `tests/backend/unit/vision/test_onnx_yolox.py` and `test_null_detector.py`,
     `tests/backend/unit/services/test_diagnostics.py`, and `tests/fakes/detectors.py`.
2. **`feat(backend): detection in the photo check and on approved item thumbnails (V3)`**
   - Contracts: `findback_contracts/items.py` and `photos.py`.
   - Backend: `domain/models.py`, `repositories/mappers.py`, `services/photos.py`,
     `services/items.py` and `api/container.py`.
   - Tests: `test_photo_detection.py`, `test_items_detection.py`, `test_mappers.py` and
     `test_vision_boundaries.py`.
3. **`feat(matching): detected objects as weak public hints (M5)`**
   - `ai/tasks/match_rank.py`, `tests/backend/unit/ai/test_match_detection.py`.
4. **`feat(security): API security headers, access-log query filtering, per-user write limit`**
   - Backend: `api/middleware.py`, `api/access_log.py`, `api/rate_limit.py`, `main.py` and
     the five routers.
   - Tests: `test_security_headers.py`, `test_access_log.py`, `test_rate_limit.py`,
     `test_routes.py` and `test_api_docs.py`.
5. **`feat(frontend): design system v2 and redesigned pages with detection review (V4)`**
   - `.streamlit/config.toml`, `ui/*`, `presentation.py`, `streamlit_app.py` and
     `views/*`.
   - Tests: `tests/frontend/*`, among them the new `test_redesign.py`,
     `test_detection_review.py` and `test_privacy_wording.py`.
6. **`feat(vision): detector evaluation tool for V6`**
   - `vision/evaluation.py`, `tools/` and `tests/backend/unit/vision/test_evaluation.py`.
7. **`docs: model card, evaluation guide, progress log and updated references`**
   - New: `docs/model_card.md`, `docs/detector_evaluation.md` and
     `docs/implementation_progress.md`.
   - Updated: `README.md`, `architecture.md`, `api.md`, `security.md`, `privacy.md` and
     `known_issues.md`.

**How the dependencies were resolved**
- `test_vision_boundaries.py` was committed in two steps. Commit 2 holds the version without
  the evaluation tool, and commit 6 the final one (the tool as a vision user, plus the check
  that no app module imports `findback_backend.tools`).
- `docs/api.md` went into commit 4 with `test_api_docs.py`, which needs its write-limit column.
- Before each commit, the staged state was applied to a separate worktree at the previous
  commit and checked there: Ruff, format, strict mypy and targeted tests. Commit 2 also ran its
  emulator tests.
- The commits use the owner's identity, with no AI co-author line.

## 8. Checks run for this work

Recorded after each run; a check not listed here was not run.

- Targeted runs per batch:
  - vision: 148 tests
  - photo detection API: 10
  - mappers: 27
  - frontend detection: 11
  - M5: 12
  - headers: 6
  - access log: 4
  - privacy wording plus pages: 51
- Emulator: `test_items_detection.py`, `test_items_persistence.py` and `test_api_items.py`:
  53 passed.
- Ruff check, Ruff format and strict mypy over `src`, `scripts` and `tests` (308 files):
  clean.
- Full offline suite: **3,321 passed** (252 integration tests deselected; the live rehearsal
  excluded as always).
- Full emulator suite (`-m integration tests/backend/integration`, Firestore and Auth
  emulators on loopback, demo project): **252 passed**.
- `git diff --check`: clean. The original TypeScript project: 0 changes.
- Not run in this batch: coverage and Python-share measurements, live checks of any kind,
  and a browser check of the new Streamlit elements.

**Milestone checks after Batches 6 to 9 (2026-12-17):**

- **Offline suite:** **3,400 passed**. The 252 integration tests were deselected and the live rehearsal was excluded.
- **Emulator suite:** **252 passed** (Firestore and Auth emulators on loopback, project `demo-findback-test`).
- **Coverage:**
  - offline alone: 94.74%;
  - offline and emulator combined: **99.65%** (8,193 statements, 1,698 branches).
  - The new modules (`vision/evaluation.py`, `tools/evaluate_detector.py`, `api/rate_limit.py`) are at 100%.
  - Below 100% combined: the two scripts, `api/access_log.py`, `repositories/notifications.py`, `streamlit_app.py`, and the `browse`, `diagnostics` and `report` views.
- **Python share** (`scripts/measure_python_share.py`):
  - application source: 99.49% (13,732 of 13,803 code lines);
  - with tests: 99.81%.
- **Lint and types:** Ruff check, Ruff format (338 files) and strict mypy (314 files) are clean. `git diff --check` is clean.
- **Documentation:**
  - `tests/architecture/test_api_docs.py` passes, including the new write-limit column.
  - The citation checker reports no real problems on the changed docs; the rest are known false positives.
- **Original TypeScript project:** 0 changes.
- **Not run:** live checks of any kind, a browser check of the Streamlit pages, any real model.

**Final checks after the finalization audit (2026-12-17):**

- **Offline suite:** **3,401 passed** (252 integration tests deselected; the live rehearsal excluded).
- **Emulator suite:** **252 passed** (Firestore and Auth emulators on loopback, `demo-findback-test`).
- **Coverage:** 94.75% offline; **99.65%** combined (8,198 statements, 1,700 branches).
  - `findback_backend` 99.95%, `findback_frontend` 99.67%, `findback_contracts` 100%, `scripts/` 94.42%.
- **Python share:** application source 99.49% (13,735 of 13,806 code lines); with tests 99.81%.
- **Static checks:** Ruff check clean; Ruff format clean (338 files); strict mypy clean (314 files).
- **Git:** `git diff --check` clean. The original TypeScript project: 0 changes, HEAD `b310081`.

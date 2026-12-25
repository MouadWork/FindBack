# FindBack-Python: Architecture v4

| | |
|---|---|
| **Status** | **Approved** as the implementation architecture, 2026-12-09 |
| **Amendments** | **Y1**, approved 2026-12-15: local object detection with YOLOX-Tiny becomes an official feature (§0, §8.6, §11). *As built (2026-12-17):* V1–V5 and the V6 tooling are implemented; no model is installed (V0 blocked), so detection is `unavailable` everywhere. |
| **Scope** | Python rewrite of the original FindBack (TypeScript/React/Firebase) campus lost-and-found app |
| **Original project (read-only)** | The original FindBack repository (TypeScript/React/Firebase). It is never modified by this project. |
| **This project** | FindBack-Python (this repository) |
| **Stack** | Streamlit (frontend) · FastAPI (backend) · httpx · shared Pydantic contracts · Firestore + Firebase Auth via Admin SDK · Pillow + OpenCV · Ollama (local AI) · Gemini via `google-genai` (cloud AI) · Sentence Transformers / OpenCLIP / XGBoost / SHAP (optional, progressive) · YOLOX-Tiny on OpenCV DNN (planned, amendment Y1) · pytest |

**Parity rule:** the first release reproduces the original FindBack's features and business rules. Anything that behaves differently from the original is marked **[CHANGE]** and justified. Anything that is not part of the parity release is marked **[FUTURE]** and needs separate approval before it is built.

**Strict boundaries:**

- Streamlit talks to FastAPI only, over HTTP. It never accesses Firestore.
- FastAPI owns authentication checks, authorization and business logic.
- All database access goes through backend repositories.
- All authorization is enforced on the server. The Firebase Admin SDK bypasses Firestore Security Rules, so nothing relies on those rules.
- Streamlit's `session_state` is never used as an authorization input.
- Local-only AI tasks never fall back to cloud AI.

---

## 0. Approval record

| ID | Decision | Status |
|---|---|---|
| D1 | Backend-managed Google sign-in + Firebase session cookies, subject to the mandatory verification spike | Approved |
| D2 | Start with the simplest workable Streamlit photo-redaction editor. Use a third-party component only if necessary. | Approved |
| D3 | Deny-all Firestore client rules; only the backend (Admin SDK) accesses the database | Approved |
| D4 | Keep the original delete behaviour for the parity release. Leftover claims and chats are a documented known issue. | Approved |
| D5 | Stricter validation of questions and answers | Approved |
| D6 | Synthetic data may only test the ML pipeline. No training until meaningful labelled data exists. | Approved |
| D7 | Deployment decisions deferred until local development is complete | Approved |
| D8 | In-app notifications only, with uniqueness enforced inside transactions | Approved |
| D9 | Diagnostics available in development mode only | Approved. *As built (Phase 11):* `GET /diagnostics` is mounted in dev and test only, needs sign-in, and returns status labels only (§7.1) |
| A1 | Logout uses Firebase-native revocation, which signs the user out **on all devices** | Approved |
| A2 | Matching stays **public** (as in the original), with rate limits | Approved |
| A3 | Session revocation is checked **on every request** at first | Approved |
| A4 | Installing dependencies and emulator tooling | **Not approved yet.** Ask separately, listing the exact packages and tools first. |
| A5 | Real Firebase project and Google OAuth client (Phase 6B) | **Partly lifted.** 6B-1 (limited checks on a separate verification project) was approved and run early, step by step. 6B-2 (real Google sign-in in a browser) stays **deferred**; revisit after Phase 11. |
| A6 | Save this document as `docs/architecture.md` | Approved (this file) |
| Y1 | **Roadmap amendment, approved 2026-12-15** (added after the original approval above, which is unchanged). Local object detection becomes an official FindBack-Python feature: model family YOLOX, variant **YOLOX-Tiny**, preferred licence Apache-2.0 subject to verification at V0, runtime OpenCV DNN with ONNX if compatibility is confirmed, local CPU inference, **no new Python dependencies** for the first implementation. **Model download deferred:** no download is authorized yet. B1 is **not** part of Y1 and stays unapproved. Details: §8.6; phases: §11. | Approved as a plan. **Not implemented.** |
| AD1 | **Amendment, owner decision 2026-12-18** (privacy Q2, option c; added after the original approval above, which is unchanged). Account export and deletion. `GET /me/export` returns the caller's own data as JSON (their posts and proof notes, the claims they made with their answers, their chats with only their own messages, their notifications and the reports they filed). `POST /me/delete` with `{"confirmation": "DELETE"}` revokes every session, then deletes what belongs only to the user (posts, proof notes, photos, pending claims and the finder's notice of each, notifications, idempotency records), then anonymises what is shared: the user's ID becomes the reserved `deleted-account` and their name "Deleted account" in decided claims (answers cleared), chats (an open chat becomes `blocked` for good), sent messages (text kept), claims on their posts and reports they filed. Finally the Firebase Auth user is deleted. This changes the data model of claims, chats and messages: a participant or sender may be `deleted-account`, which no session can claim. D4 is unchanged: deleting one item still leaves its claims and chats. | **Built 2026-12-18.** `services/account.py`, `repositories/account.py`, `policies/account.py`, `api/routers/me.py`; Privacy page "Your data". Tests: `tests/backend/api/test_account.py`, `tests/backend/integration/test_account_sessions.py` (Firestore and Auth emulators), `tests/frontend/test_privacy_wording.py`. Details: `docs/api.md` §3.2, `docs/privacy.md` §6. |
| F1 | **Amendment, owner's final brief 2026-12-23** (added after the original approval above, which is unchanged). (1) **Email accounts** next to Google sign-in: script-free pages of the backend under `/auth/login`, `/auth/register` and `/auth/reset`, with passwords handled by Firebase Authentication only; the Google client becomes optional in production. (2) **Cloud AI for visitors, consent for each request:** ownership questions and the scam check gain a consented path (`cloudConsent`, `PREFER_LOCAL`; contact details and numbers are removed from chat messages first); without consent every task stays on the server. `GET /ai/features` tells the pages what works. The sensitive-photo check stays local-only. (3) **Scam rules without AI** (`safety/scam_rules.py`). (4) **Detection:** the photo check detects on up to 1,280 px, on the whole photo and on a 2 × 2 grid of overlapping parts (`FINDBACK_DETECTOR_TILES`), confidence 0.30, at most 25 objects, each with an ID; the user chooses one object or draws a box, and `/photos/describe` sees only that part (`focus`). The post stores that choice (`chosenObject`) and at most the detection of that one object; the item page outlines it without a score, in place of the "Detected in photo" list of V4. (5) **Deployment:** one container with nginx, uvicorn and Streamlit (`docs/deployment.md`). Where the sections below differ from these points, this row applies |

**Working process:** work proceeds one phase at a time. After every phase: test results, a measured Python share, and any issues are reported, and work stops until the next phase is explicitly approved.

---

## 1. Contradictions and uncertainties found in v3, now resolved

| # | Issue | Resolution |
|---|---|---|
| C1 | The original Matches page lets **anyone, even signed out**, rank matches for **any** item via `?itemId=` (`src/pages/MatchesPage.tsx`). v3 had made it owner-only. | The endpoint stays public for parity, rate limited per IP and per user (A2). |
| C2 | v3 added a deterministic baseline fallback that the original doesn't have. | Removed. Parity matching uses AI only and returns `503 matching_unavailable` if no AI is available. The baseline is a separate, clearly labelled **[FUTURE]** feature. |
| C3 | v3 kept photo-check results in one process's memory, which breaks with several workers. | Replaced by **stateless signed tokens** (§8.4). No cache is needed. |
| C4 | v3 moved search into database queries, which would change search behaviour. | Parity: the backend loads the 100 newest items and filters them in Python with the ported `filterItems` logic. Database-side search is **[FUTURE]**. |
| C5 | Idempotency used only a header. | Full transactional design (§7.4). |
| C6 | The `new_message` notification uniqueness wasn't enforced. | Deterministic notification IDs written inside the same transaction (§7.5). |
| C7 | Logout through refresh-token revocation signs the user out on all devices; the original only signed out the current browser. | **[CHANGE]**, accepted (A1). |
| C8 | Checking revocation on every request adds one Auth backend lookup per request. | Accepted for now (A3). Revisit only if measured latency is a problem. |
| C9 | "Local AI" was not defined. | Ollama must be on loopback unless a private network is explicitly allowed (§8.1). |
| C10 | Stricter validation (D5) could reject older data if any is ever imported. | Write models are strict; read models are lenient. |
| C11 | Installing packages contacts PyPI; the emulator needs Java and the Node `firebase-tools` CLI. | Needs separate explicit approval (A4). |
| C12 | Real Google sign-in needs a real Firebase project and OAuth client. | Phase 6 is split into 6A (emulator) and 6B (real, A5). 6B is split again into 6B-1 (limited live checks, §5.6) and 6B-2 (browser sign-in, deferred). |
| C13 | The original enforced the ID/card block and redaction only in the browser. | **[CHANGE, stricter]** The backend enforces them with signed tokens. User-visible behaviour is unchanged. |
| C14 | The original took timestamps from the browser clock. | **[CHANGE, stricter]** The server sets all timestamps. Field names and millisecond-integer format are kept. |

**Uncertainties the Phase 6A spike must settle** (none are assumed to work):

- **U1.** Whether the Auth emulator supports `createSessionCookie`, `verify_session_cookie` and revocation checks.
- **U2.** Whether `st.context.cookies` in the installed Streamlit version shows an HttpOnly cookie to the Streamlit server.
- **U3.** Whether the emulator's `signInWithIdp` accepts a fake Google ID token and fills in `auth_time`.
- **U4.** Whether Streamlit's link button behaves correctly for top-level navigation to the backend OAuth start URL.

---

## 2. Architecture diagram

```mermaid
flowchart LR
    BR[Browser]

    subgraph FE["Process 1: Streamlit (findback_frontend)"]
        P[Pages / components] --> AC[api_client<br/>httpx, typed]
    end

    subgraph BE["Process 2: FastAPI (findback_backend)"]
        MW[Middleware<br/>Origin/Referer + CSRF header<br/>size limits, rate limit, request ID]
        R[Routers /api/v1]
        D[Dependencies<br/>get_actor: verify Firebase<br/>session cookie / ID token]
        S[Services]
        PO[Policies]
        IDEM[Idempotency store]
        RP[Repositories]
        IM[Imaging<br/>Pillow + OpenCV]
        TK[Token signer<br/>photo-check & approval]
        AI[AI router + privacy guard]
        ML["ML [optional]<br/>ST · OpenCLIP · XGBoost · SHAP"]
        N[Notifications]
        MW --> R --> D
        R --> S
        S --> PO
        S --> RP
        S --> IDEM
        S --> IM
        S --> TK
        S --> AI
        S --> ML
        S --> N
    end

    BR -- "HTTPS / WebSocket" --> P
    BR -- "top-level navigation only:<br/>/auth/google/start, /callback,<br/>/auth/logout/complete" --> MW
    AC -- "HTTP/JSON + Authorization header<br/>+ X-FindBack-Client" --> MW

    D -- Admin SDK --> FAU[(Firebase Auth<br/>Emulator in dev/test)]
    RP -- Admin SDK --> FS[(Firestore<br/>Emulator in dev/test)]
    IDEM --> FS
    N --> FS
    AI -- loopback --> OL[Ollama, local]
    AI -. PUBLIC parts only .-> GM[Gemini, cloud]
    MW -- OAuth code exchange --> GO[Google OAuth<br/>prod only]
```

---

## 3. Directory structure

```
FindBack-Python/
├── pyproject.toml              # one project; tools: ruff, mypy, pytest (extra [ml]: planned, not created)
├── uv.lock
├── README.md
├── .env.example                # variable names only
├── .gitignore                  # .env, .streamlit/secrets.toml, models/, .venv
├── .streamlit/config.toml      # enableXsrfProtection=true, maxUploadSize, theme
├── firebase.json               # emulators only (auth 9099, firestore 8080)
├── firestore.rules             # deny-all
├── firestore.indexes.json      # 5 original + notifications
│
├── src/
│   ├── findback_contracts/                 # shared Pydantic schemas + enums, no logic
│   │   ├── enums.py  limits.py  errors.py  common.py
│   │   ├── items.py  secrets.py  search.py  photos.py  ai.py
│   │   ├── matches.py  claims.py  chats.py  reports.py  notifications.py  auth.py
│   │   └── ops.py (diagnostics, D9)  detections.py (§8.6, V1)
│   │
│   ├── findback_backend/
│   │   ├── main.py                         # create_app(settings); routers mounted per env
│   │   ├── settings.py                     # env profiles + startup safety checks
│   │   ├── api/
│   │   │   ├── deps.py                     # services, idempotency key, signed-in actor
│   │   │   ├── actor.py                    # verifier, auth-first route class (Phase 5)
│   │   │   ├── container.py                # services built lazily (Phase 5)
│   │   │   ├── responses.py                # idempotent results → HTTP (Phase 5)
│   │   │   ├── middleware.py               # origin/CSRF, body limits, request ID, security headers
│   │   │   ├── rate_limit.py               # AI limits and the per-user write limit (RL-5)
│   │   │   ├── access_log.py               # no query strings in uvicorn's access log
│   │   │   ├── registry.py                 # routers and the environments they mount in
│   │   │   ├── uploads.py                  # multipart photo uploads, read in memory
│   │   │   ├── errors.py                   # domain error → HTTP + error code
│   │   │   └── routers/
│   │   │       ├── auth.py  auth_dev.py    # auth_dev mounted only in dev/test
│   │   │       ├── me.py  items.py  search.py  photos.py  ai.py  matches.py
│   │   │       └── claims.py  chats.py  reports.py  notifications.py
│   │   │           ops.py  diagnostics.py  # diagnostics mounted only in dev and test
│   │   ├── auth/
│   │   │   ├── google_oauth.py             # state, nonce, PKCE
│   │   │   ├── firebase_identity.py        # signInWithIdp (REST)
│   │   │   ├── sessions.py                 # auth_time check, create/verify/revoke
│   │   │   ├── cookies.py                  # cookie attributes per environment
│   │   │   ├── logout_tickets.py           # signed single-use logout tickets (Phase 6)
│   │   │   └── dev_identity.py             # fake Google token, emulator only
│   │   ├── domain/   models.py  actor.py  clock.py  ids.py
│   │   ├── policies/ decision.py items.py secrets.py claims.py chats.py
│   │   │             messages.py reports.py notifications.py matches.py
│   │   ├── services/ items.py search.py photos.py safety.py matches.py
│   │   │             claims.py chats.py reports.py notifications.py
│   │   │             idempotency.py diagnostics.py auth_tickets.py
│   │   ├── repositories/
│   │   │   ├── firestore_client.py  mappers.py
│   │   │   └── items.py secrets.py claims.py chats.py messages.py reports.py
│   │   │       notifications.py idempotency.py auth_tickets.py
│   │   ├── search/   basic_intent.py  filters.py
│   │   ├── imaging/  decode.py  detectors.py  redact.py  export.py
│   │   ├── vision/   base.py  null.py  factory.py  labels.py  onnx_yolox.py   # §8.6 (no model file)
│   │   │             evaluation.py                                        # V6 metrics
│   │   ├── tools/    evaluate_detector.py   # V6 offline command, never imported by the app
│   │   ├── security/ tokens.py  hashing.py  photo_tokens.py  ollama_url.py
│   │   │             # Origin/Referer check: api/middleware.py
│   │   ├── ai/
│   │   │   ├── modes.py  sensitivity.py  privacy_guard.py  router.py
│   │   │   ├── results.py  untrusted.py  parsers.py  limits.py
│   │   │   ├── providers/  base.py  ollama.py  gemini.py
│   │   │   └── tasks/  sensitive_check.py  describe_photo.py  ownership_questions.py
│   │   │               search_intent.py  match_rank.py  scam_check.py  common.py
│   │   ├── ml/                             # planned (M1 to M4, not approved), not created
│   │   │   ├── features.py  text_embed.py  image_embed.py  ranker.py  explain.py  (planned)
│   │   └── safety/   static_tips.py
│   │
│   └── findback_frontend/                  # as built (Phases 10 and 11, parity R3 to R6)
│       ├── streamlit_app.py                # st.navigation, sidebar, account box
│       ├── routes.py                       # pages per environment (no Diagnostics in prod)
│       ├── config.py                       # FINDBACK_API_URL, FINDBACK_ENV, sign-in link
│       ├── session.py                      # reads the session cookie (never authorization)
│       ├── api_client.py                   # typed httpx client
│       ├── presentation.py                 # error code → friendly message, pure helpers
│       ├── views/   dashboard.py browse.py item_detail.py report.py my_posts.py
│       │            matches.py claims.py chats.py notifications.py privacy.py
│       │            diagnostics.py
│       └── ui/      components.py (cards, sign-in button)  icons.py  theme.py
├── scripts/   measure_python_share.py  seed_demo_data.py
│              run_backend.ps1  run_frontend.ps1      # local demo (docs/demo.md)
├── docs/      architecture.md  known_issues.md  live_verification.md  demo.md
│              security.md  privacy.md  api.md     # Phase 13: security checklist, privacy, API
├── tests_live/                 # opt-in live checks (Phase 6B-1), never in the normal run
└── tests/
    ├── conftest.py                 # network guard, env=test, demo project
    ├── _factories.py  _network_guard.py  _rule_ids.py  test_network_guard.py
    ├── fakes/   actors.py ai.py clock.py firebase.py gemini.py google_cloud.py
    │            google_oauth.py images.py live_rehearsal.py
    ├── architecture/               # import boundaries, route inventory, env mounting
    ├── unit/auth/                  # prod session cookie signature
    ├── backend/unit/
    ├── backend/api/                # TestClient + overrides
    ├── backend/integration/        # TestClient + emulators, including the cross-layer
    │                               # e2e: AppTest → api_client → TestClient(app) → emulators
    │                               # (test_cross_layer_e2e.py)
    ├── frontend/                   # Streamlit AppTest + fake client
    └── scripts/                    # measure_python_share.py, seed_demo_data.py
                                    # (an opt-in tests/ml/ suite is planned, not created)
```

**Dependency boundaries** (checked by automated tests):

- `findback_frontend` may import only `findback_contracts`, `streamlit`, `httpx` and the standard library.
- `findback_backend` must not import `streamlit`.
- `findback_contracts` may import only `pydantic`.
- Heavy ML libraries are in the optional `[ml]` extra and are never needed by the parity app.

---

## 4. Environment profiles: development and production kept strictly apart

| Setting | `dev` | `test` | `prod` |
|---|---|---|---|
| Firebase project ID | must start with `demo-` | `demo-findback-test` | must **not** start with `demo-` |
| Emulator host variables | required | required | **startup fails if present** |
| `auth_dev` router (fake login) | mounted | mounted | **not mounted** (route doesn't exist) |
| `diagnostics` router | mounted | mounted | not mounted (D9) |
| Google OAuth client | not used (`/auth/google/*` → `503 oauth_unavailable`, P6-8) | faked | required |
| Token signing key, `FINDBACK_TOKEN_SIGNING_KEY` (P6-4, D7-1) | optional; random per process if unset | optional; random per process if unset | **required**, at least 32 UTF-8 bytes |
| `FINDBACK_BACKEND_PUBLIC_URL` (OAuth `redirect_uri`) and `FINDBACK_FIREBASE_WEB_API_KEY` (`signInWithIdp`) (P6-6) | loopback / emulator defaults | loopback / emulator defaults | **required** |
| Raw Firebase ID tokens as bearer tokens (§5.2) | refused | accepted (emulator only) | refused |
| Cookie `Secure` | off (http://localhost) | off | **on** |
| Cookie name | `findback_session` | `findback_session` | `__Host-findback_session` |
| Gemini key | optional (diagnostics only) | never (fake provider) | required for cloud tasks |
| Allowed Origins | `http://localhost:8501` | test origin | configured public origin |

Startup checks in `settings.py` refuse any mixed configuration, for example emulator variables together with a production project. Tests prove that each mismatch causes a refusal.

**`preview` (added 2026-12-25, owner's request).** The real Firebase project, with the site on this computer only. It follows the `prod` column, with these differences:
- both public addresses must be **loopback** addresses (`http://localhost` by default), and the frontend refuses a backend that is not;
- the cookie is `findback_session`, not `Secure`, because it never crosses a network;
- the signing key is optional and random per process if unset.

`scripts/run_backend.ps1 -FirebaseKeyFile <file>` starts it. `scripts/run_frontend.ps1` follows the backend that is running.

**`demo/` (added 2026-12-25).** A separate container that runs the `dev` profile with its emulators behind one address, for visitors who want to try FindBack in GitHub Codespaces or Docker. It holds no key and is never deployed as the public site. Codespaces replaces the browser's `Origin` with `localhost`; `demo/origin.conf.template` translates it back to the visitor's address before the Origin check. The `Referer` check still refuses other sites.

---

## 5. Authentication and authorization flows

### 5.1 Sign-in (production)
1. Streamlit renders "Sign in with Google" as a link that sends the browser to `GET /api/v1/auth/google/start`.
2. FastAPI creates `state`, `nonce` and a PKCE verifier. It stores them in a short-lived signed cookie (`findback_oauth`, HttpOnly, SameSite=Lax, 10 min, Path=`/api/v1/auth`) and redirects to Google.
3. `GET /auth/google/callback`:
   - check `state` against the cookie, then delete the cookie
   - exchange the code using PKCE
   - verify the Google ID token's audience, issuer, expiry and `nonce`
   - *As built (D7-2, Phase 6):* the backend fetches Google's certificates itself over httpx (10 s timeout, P6-13; no cache, so every sign-in fetches them) and checks the token with `google.auth.jwt.decode`: signature, audience = the configured client ID, expiry with 60 s clock allowance, then issuer `accounts.google.com`, `nonce` (constant-time comparison) and a non-empty `sub`.
4. Call Identity Toolkit `accounts:signInWithIdp` (`providerId=google.com`), which returns a Firebase ID token.
5. `verify_id_token(id_token, check_revoked=True)`, then **check that `auth_time` is no more than 5 minutes old**. If it is older, the sign-in is refused like any other refusal (D7-3): the browser is redirected (303) to `<frontend>/?signin=failed` and no session cookie is created.

**Failures (P6-8, P6-9; as built in Phase 6).** Every refusal in steps 3 to 5 (bad or missing state cookie, refused code, invalid Google token, Firebase refusal, stale `auth_time`) redirects (303) to the fixed `<frontend>/?signin=failed`, with no detail. An outage of Google or Firebase answers `503 temporarily_unavailable` with `Retry-After`, never a refusal. Without a configured Google client (dev), both routes answer `503 oauth_unavailable`. The state cookie is deleted on every outcome; together with Google's single-use code and PKCE this makes `state` single-use, with no server record (D7-5).
6. `create_session_cookie(id_token, expires_in=SESSION_TTL)`. The default is **5 days**, inside Firebase's allowed 5 minutes to 14 days, and configurable.
7. `Set-Cookie: <name>=<cookie>; HttpOnly; SameSite=Lax; Path=/; Max-Age=SESSION_TTL` (plus `Secure` in prod).
   - *As built (Phase 11):* `<name>` is `findback_session` in dev and test and `__Host-findback_session` in prod, defined once in `findback_contracts.auth`. The frontend reads `FINDBACK_ENV` (dev by default) and reads exactly that one name; with `prod` it also requires an `https` backend URL. Because a `__Host-` cookie is sent back only to the host that set it, **in production the backend and Streamlit must be served from one host name** (one reverse proxy: `/api/v1/...` to FastAPI, the rest to Streamlit). Deployment stays deferred (D7).
8. Redirect (303) to a **fixed, configured** Streamlit URL. There is no `next=` parameter, so the redirect can't be abused to send users elsewhere.

### 5.2 Each request
1. The Streamlit server reads the cookie from the request (`st.context.cookies`, to be confirmed by spike U2).
2. `api_client` sends `Authorization: Bearer <session cookie>` and `X-FindBack-Client: streamlit`.
3. FastAPI's `get_actor` calls `verify_session_cookie(token, check_revoked=True)` on **every request** (A3).
   - In `test` only, it also accepts raw Firebase ID tokens via `verify_id_token`, so that tests can pose as several users.
4. The result is `Actor(uid, display_name)`. The display name is cleaned so it can never contain an email address.
5. A failure returns `401`. Streamlit then forgets its cached view data and shows the sign-in gate.
   - *As built (Phase 6):* after firebase-admin accepts a token, the backend also checks `exp`, `iat`, `auth_time` and `sub` itself, because the Auth emulator checks neither signatures nor expiry. The 5-minute `auth_time` rule applies only when a session is created (§5.1 step 5), never to an existing session.
   - If Firebase cannot answer (outage, certificates unavailable), the answer is `503 temporarily_unavailable` with `Retry-After`, never `401` (P6-9).

**FastAPI never authenticates data endpoints from the `Cookie` header**, only from `Authorization`. A malicious website can't make the browser send an `Authorization` header to another site, which removes the main cookie-CSRF risk.

### 5.3 CSRF protection and Origin/Referer checks
- **State-changing data endpoints** (POST/PUT/PATCH/DELETE) require:
  - an `Authorization` header and `X-FindBack-Client: streamlit`. A custom header can't be sent cross-site without a CORS preflight, and **CORS is disabled**.
  - if `Origin` or `Referer` is present, it must be on the allowlist; otherwise `403 origin_rejected`. Server-to-server calls normally carry neither header and are accepted only together with the two headers above.
  - a cookie arriving on such a request is ignored.
- **Browser-reachable auth endpoints:**
  - `start` changes no server state.
  - `callback` is protected against login-CSRF by `state`, PKCE and `nonce`.
  - `logout/complete` requires a single-use, signed **logout ticket** (§5.4), and `Referer`/`Origin` must be on the allowlist when present. *As built (D8-3):* the check is done by the Origin middleware's "guarded paths" option, for every method on that path; the allowlist is the frontend origin.
  - *Dev login (P6-7, dev/test only):* the login form posts from the backend's own page, so the backend's own origin is also allowed on `POST /auth/dev/login`, and nowhere else.
- **Streamlit itself:** `enableXsrfProtection = true` protects its WebSocket and file uploads.

### 5.4 Logout and revocation (A1)
1. Streamlit calls `POST /api/v1/auth/logout` (authenticated). FastAPI:
   - calls `revoke_refresh_tokens(uid)`, so every session cookie for that user now fails `check_revoked`
   - returns a logout ticket signed with HMAC (uid + expiry of 60 s + random value), usable once
2. Streamlit sends the browser to `GET /api/v1/auth/logout/complete?ticket=…`. FastAPI checks the ticket, clears the cookie (`Max-Age=0`) and redirects to Streamlit.

**[CHANGE]** This signs the user out on **all devices** (approved).

*As built (Phase 6, P6-5 and D8-1 to D8-8):*
- Revocation happens **before** the ticket is issued; if Firebase cannot answer, the answer is `503 temporarily_unavailable` and no ticket is issued. A user deleted in between counts as signed out (D8-4).
- The ticket is a `TokenSigner` token for the logout purpose, valid 60 s, carrying only `{uid}` plus the token's random ID; `complete` does not look at the browser's cookie (D8-8).
- Single use is enforced by a create-only Firestore record `authTickets/{sha256(token ID)}` (`uid`, `expiresAt`, `consumedAt`), written with no retry and a 10 s timeout (D8-7). The application never stores or logs the raw token ID. *Correction (Phase 13, A5):* uvicorn's default access log prints the request line with its query string, so the ticket itself appeared there when `GET /auth/logout/complete?ticket=…` was called; see `docs/privacy.md` section 7. *Fixed (2026-12-17):* `create_app` installs `api/access_log.py` (`QueryStringFilter`) on the `uvicorn.access` logger, which cuts every query string from the access log.
- A refused ticket (missing, invalid, expired or already used) redirects (303) to `<frontend>/?signout=failed` and leaves the cookie alone (D8-2).

### 5.5 Development sign-in (emulator only)
- `GET /api/v1/auth/dev/login` shows a minimal page where you pick a display name and email.
- It builds an **unsigned** fake Google ID token, which only the Auth emulator accepts, and then runs the **same** steps 4 to 8 as production. That way the dev path exercises the production code.
- The router isn't mounted outside `dev`/`test`. A test proves it is absent in production.

### 5.6 Mandatory spike (Phase 6)
- **6A, emulator only.** Must pass before any auth code is finalized:
  - fake Google token → `signInWithIdp` → `auth_time` check → session cookie
  - Set-Cookie → Streamlit reads it → API call succeeds
  - logout → revocation → the next API call gets 401
  - rejection cases: stale `auth_time`, tampered cookie, missing CSRF header, foreign Origin, reused logout ticket
- **6B, real Google + real Firebase** (A5), in two parts. Until both pass, the **production sign-in path counts as unverified**, and the docs say so.
  - **6B-1, limited live checks (L1 to L9)**, against a separate Firebase verification project, never a production one. They live in `tests_live/`, need an explicit opt-in and are never part of the normal test run.
  - **6B-2, real Google sign-in in a browser**, with real cookies and HTTPS. **Deferred** until after Phase 11.
- The **one-time-code fallback** is built only if 6A or 6B shows the preferred design can't work.

*6A result (Phase 6, emulator only; the fallback was not needed):*
- Fake Google token → `signInWithIdp` → `auth_time` check → session cookie: **passed** (`test_dev_login_sessions.py`, `test_auth_6a_checklist.py`).
- Set-Cookie → API call succeeds: the **backend half passed** (the `Set-Cookie` value works as a bearer token). "Streamlit reads it" (U2) and the link button (U4) need the frontend and **move to Phase 10** (D9-3).
- Logout → revocation → next call 401: **passed** (`test_logout_sessions.py`, `test_api_e2e_sessions.py`).
- Rejection cases: stale `auth_time`, missing CSRF header, foreign Origin/Referer and reused logout ticket **passed** on the emulator. **Tampered cookie:** the Auth emulator does not check signatures, so this is proven offline instead, in production mode with a test key (`tests/unit/auth/test_prod_cookie_signature.py`, D9-2).

*6B-1 result (2026-12-13; details in `docs/live_verification.md`):*
- **L1 to L8 passed live:** the real clients connect; a real Firebase ID token and session cookie pass the backend's checks; tampered cookies and revoked, disabled or deleted users are refused; a Google-signed token is verified with Google's live certificates; invalid input is refused; a logout ticket works once in real Firestore, also under concurrent requests.
- **L9 (the whole app in `prod` mode: session, then logout) passed offline only**, against fakes. It has not been run live.
- **6B-2 has not started.** No real user has signed in through Google, so the production sign-in path is **still not fully verified**.

### 5.7 Authorization flow on every request
Authentication (`401`, checked **before** the body is read; Phase 5 decision P5-4) → contract validation (`extra="forbid"`, `422 validation_failed`, no input echoed) → service → **policy** checked against state re-read **inside a Firestore transaction** whenever the rule depends on other documents → write.

- Denials return 403. **Private resources** (secrets, claims, chats, messages, notifications) return **404** to non-members, so their existence isn't revealed.
- Other refusals (Phase 5 decision P5-2): a state that does not allow the action → `409 invalid_state`; a request that does not fit the stored data → `400 invalid_request`; transaction contention or a Firestore timeout → `503 temporarily_unavailable` with `Retry-After: 1`. Policy rule IDs are never sent to clients.
- Streamlit's `session_state` is never consulted for authorization.

---

## 6. Streamlit ↔ FastAPI communication

| Concern | Design |
|---|---|
| Client | `api_client.py`: one method per endpoint, parsing responses into contract models. httpx timeouts: connect 3 s, default read 10 s, AI and photo endpoints 30 s. No automatic retry; a retry is only safe with an idempotency key. |
| Errors | Every error is `{"code", "message", "requestId"}`. The frontend maps `code` to friendly text and never shows internal details. |
| Reruns | Forms (`st.form`) for every multi-field input. Results of expensive calls are stored in `ui_state` under a hash of their inputs, so reruns don't repeat them. |
| Idempotency keys | Generated **once per form submit** and stored in `ui_state` until success or a definitive failure, so a rerun or double-click sends the same key (§7.4). |
| Caching | `st.cache_resource`: the httpx client only. `st.cache_data`: **public** responses only (item list, item detail), with a short TTL. Never cached across users: secrets, claims, chats, messages, notifications, my posts. |
| Photo upload | The original image stays in `ui_state` while the user is editing. It is sent as multipart to `/photos/check` and `/photos/redact` and deleted from `ui_state` after export, on cancel, or on sign-out. |
| Live chat | A section marked `@st.fragment(run_every=3)` calls `GET /chats/{id}/messages?after=<nextCursor>`, sending the `nextCursor` from the previous response (`"<createdAt>:<messageId>"`). It merges messages by ID, dropping duplicates, and reloads the chat from the start when `overlapTruncated` is true (section 7.1 and `docs/known_issues.md`). It runs only when the chat is open and the page is active. |
| Notification badge | A section refreshing every 30 s calls `GET /notifications/unread-count`. |
| Safe rendering | User text goes through `safe_text` (escaped Markdown, or `st.text`). `unsafe_allow_html` is never used with user data. |

---

## 7. Endpoints, database and services

### 7.1 Endpoint structure (`/api/v1`)
Access labels: **P** public · **S** signed in · **O** item owner · **F** finder · **C** claimant · **Pa** chat participant. **Idem** means the `Idempotency-Key` header is required.

| Area | Endpoint | Access | Idem | Notes |
|---|---|---|---|---|
| Auth | `GET /auth/google/start`, `GET /auth/google/callback` | P | – | §5.1 |
| | `POST /auth/logout` | S | – | revocation + ticket |
| | `GET /auth/logout/complete` | P + ticket | – | clears the cookie |
| | `GET /auth/dev/login` (+ form POST) | dev/test only | – | §5.5 |
| | `GET /me` | S | – | |
| Items | `GET /items` | P | – | 100 newest + ported filter semantics |
| | `GET /items/{id}` | P | – | public fields only |
| | `POST /items` | S | ✔ | item + secret batch; checks the thumbnail approval token |
| | `PUT /items/{id}` | O | – | full replace; immutable fields; active→returned only; checks the thumbnail approval token when one is sent |
| | `DELETE /items/{id}` | O | – | item + secret; claims and chats are left behind (D4, known issue) |
| | `GET /me/items` | S | – | |
| | `GET /items/{id}/secret`, `PUT /items/{id}/secret` | O (404 otherwise) | – | |
| Search | `POST /search/intent` | P, rate limited | – | `{query, cloudConsent}`; Arabic script without consent → `409 consent_required` |
| Photos | `POST /photos/check` | S | – | LOCAL_ONLY; returns a check token |
| | `POST /photos/redact` | S | – | requires a check token; returns thumbnail + approval token |
| | `POST /photos/describe` | S | – | approval token required; PREFER_LOCAL |
| AI | `POST /ai/ownership-questions` | S | – | LOCAL_ONLY; static templates on failure |
| Matching | `POST /items/{id}/matches` | **P, as original** (A2), rate limited | – | AI only; `503 matching_unavailable` if no AI is available |
| Claims | `POST /items/{id}/claims` | S | ✔ | transaction; create-only `{itemId}_{uid}`; `409 claim_exists` |
| | `GET /claims?role=finder\|claimant` | S | – | finder view includes the secret for comparison |
| | `GET /claims/{id}` | F/C | – | |
| | `POST /claims/{id}/decision` | F | ✔ | accepting creates the chat in the same transaction |
| Chats | `GET /chats`, `GET /chats/{id}` | S / Pa | – | |
| | `GET /chats/{id}/messages?after&limit≤200` | Pa | – | `after` = cursor `"<createdAt>:<messageId>"`; response `messages`, `nextCursor`, `overlapTruncated` (see below) |
| | `POST /chats/{id}/messages` | Pa | ✔ | transaction + `new_message` notification |
| | `POST /chats/{id}/block` | Pa | ✔ | |
| | `POST /chats/{id}/return` | F | ✔ | chat closed + item returned in one transaction |
| | `POST /chats/{id}/scam-check` | Pa | – | the server loads messages itself; LOCAL_ONLY |
| Reports | `POST /reports` | S | ✔ | create only |
| Notifications | `GET /notifications`, `GET /notifications/unread-count` | S | – | |
| | `POST /notifications/{id}/read`, `POST /notifications/read-all` | S | – | |
| Ops | `GET /health`, `GET /ready` | P | – | |
| | `GET /diagnostics` | S, dev/test only | – | D9; *as built (Phase 11):* `backend` ok; `firestore` reachable/unreachable (one short read, as `/ready`); `localAi` and `cloudAi` off/available/unavailable from configuration only; `detection` available/unavailable. Never calls a provider or runs detection; no key, project ID, host, model name, environment value or error text. Absent (404) in prod |

The four `PUT /items/{id}`, `DELETE /items/{id}`, `PUT …/secret` and notification-read endpoints are naturally idempotent, so they don't need a key.

**Message polling (Phase 4 hardening, approved).** `GET /chats/{id}/messages`:
- **`after`:** a cursor `"<createdAt>:<messageId>"`. `createdAt` is milliseconds with no sign or leading zeros, at most 16 digits; only the first `:` separates the two parts; the message ID must be a valid document ID. Anything else is refused. Without `after`, the server reads from the start of the chat.
- **`limit`:** 1–200 message documents read after the cursor.
- **Response:** `messages` (oldest first), `nextCursor`, `overlapTruncated`.
- **Overlap:** with `after`, `messages` starts with the newest 200 documents (a fixed server cap) from the 30 s before the cursor, so that a message which committed late with an older timestamp is still delivered. If the window holds more, `overlapTruncated` is `true` and the client must reload the chat from the start.
- **`nextCursor`:** the position after the last document the server examined, readable or not, so unreadable documents never stall a client. It equals `after` when nothing new was examined, and is `null` only for an empty chat read from the start.
- **Client:** sends `nextCursor` as the next `after`, merges messages by `id` and drops duplicates.
- Both reads come from one consistent snapshot. Limits and remaining risks are listed in `docs/known_issues.md`.

### 7.2 Database (Firestore through the Admin SDK only; client rules deny everything, D3)

| Collection | Origin | Write-model validation (strict, D5) |
|---|---|---|
| `items` | original | original limits, plus each question 3–200 chars and ≤5 questions. Thumbnail data URL ≤350,000 chars (jpeg/png), produced only by the backend. |
| `itemSecrets/{itemId}` | original | ≤2000 chars |
| `claims/{itemId}_{uid}` | original | original limits, plus each answer 1–500 chars and number of answers = number of the item's questions (≤5) |
| `chats/{claimId}`, `…/messages` | original | original |
| `reports` | original | original |
| `notifications/{deterministicId}` | **new** | §7.5 |
| `idempotencyRecords/{hash}` | **new, server-only** | §7.4 |
| `authTickets/{hash}` | **new, server-only** (Phase 6, P6-5) | create-only; `uid`, `expiresAt`, `consumedAt`; one per used logout ticket (§5.4); needs a TTL policy on `expiresAt` in deployment |

- *Amendment Y1 (as built 2026-12-17: the field is named `detection` and holds one `DetectionResult`):* `items` gains an optional, server-written `detections` field (§8.6). Clients can never send it.
- Field names (camelCase), document IDs, millisecond-integer timestamps and the 5 composite indexes are kept. Two indexes are added for `notifications`.
- Read models are lenient (C10).
- `mappers.py` converts between Firestore field names and Python attribute names.

### 7.3 Service layer
- Pattern: **router → service → policy + repository**. Services are the only place that combines policy checks, transactions, notifications and idempotency.
- Every policy is a pure function (`Allow` / `Deny(code)`) with a complete allow/deny test table that mirrors the original `firestore.rules`.

| Service | Key transactions |
|---|---|
| `ItemService` | create (item + secret + idempotency record) · update (re-read, immutable-field check) · delete (item + secret) |
| `ClaimService` | submit (read item: found, active, owner ≠ caller; create-only claim; `claim_received` notification; idempotency record) · decide (pending only; accepting creates chat + `claim_accepted`/`claim_rejected` notification) |
| `ChatService` | send (chat open, caller is a participant; message; `new_message` uniqueness) · block · return (chat closed + item returned + `item_returned` notification) |
| `SearchService` | 100 newest + ported `filterItems`; natural-language intent with the consent rule; keyword-parser fallback **as in the original** |
| `PhotoService` | decode, detect, check, redact, export, sign tokens |
| `SafetyService` | ownership questions, scam check |
| `MatchService` | ≤20 active opposite-type candidates excluding the source item; AI ranking; no non-AI fallback |
| `NotificationService` | writes done inside the callers' transactions; list and mark read |
| `IdempotencyService` | §7.4 |
| `ReportService` | create only |

**Workers:** the design is safe with several backend workers. Tokens are stateless; idempotency and notifications live in Firestore. **Rate limiting is per process in the parity release**, so the backend runs as **one worker** for local development, and this limitation is documented. A shared rate limiter comes with the deployment decision (D7). *As built (2026-12-17):* besides the AI limits, every signed-in write outside the AI routes has a per-process limit of 60 a minute per user (security checklist RL-5).

*As built (Phase 8):* the six AI endpoints share **10 requests per minute per signed-in user**, or **5 per network address** when signed out (an IPv6 /64 counts as one address). Over the limit → `429 rate_limited` with `Retry-After`. The address is the direct peer only; forwarded headers are never read, so uvicorn must run with `--no-proxy-headers`.

### 7.4 Idempotency
- **Key:** client-generated UUID, 16–128 characters. Missing or invalid on a required endpoint → `400 idempotency_key_required`.
- **Scope:** record ID = `sha256(uid + "\n" + operation + "\n" + key)`. Here `operation` is a fixed name such as `items.create` or `claims.decide`, plus the path parameters. The same key from another user or for another operation can never collide.
- **Request fingerprint:** `sha256` of the canonical JSON (sorted keys, no extra whitespace) of the **validated** request body plus path parameters.
- **Stored record:** `{uid, operation, requestHash, status: "completed", responseStatus, responseBody, resourceId, createdAt, expiresAt (now + 24 h)}`.
- **Atomicity:** inside **the same Firestore transaction** as the business write:
  1. Read the record.
  2. If it exists and `requestHash` matches → return the stored response without writing again. The response carries `Idempotent-Replayed: true`.
  3. If it exists and `requestHash` differs → `422 idempotency_key_reused`.
  4. If it's missing → read business state, run the policy, write business data **and** the record, commit.
- **Concurrency:** if two identical requests race, Firestore makes one transaction retry. The retry sees the committed record and returns the stored response. Exactly one business write happens.
- **Errors:** validation, authorization and conflict errors are **not** stored, so the client can fix the request and retry with the same key. Only successful results are replayed. A conflict like `claim_exists` is itself deterministic, so this is safe.
- **Expiry:** records are ignored after 24 h. Cleanup is lazy in the parity release; a Firestore TTL policy is a deployment task.

### 7.5 Notifications (in-app only, D8)
- **Fields:** `recipientUid, type, refType, refId, itemTitle, createdAt, updatedAt, read`.
- **Never stored or returned:** claim answers, secrets, message text, the other person's name, contact details.
- **Deterministic IDs**, written inside the triggering transaction:

| Type | ID | Recipient |
|---|---|---|
| `claim_received` | `claim_received__{claimId}` | finder |
| `claim_accepted` / `claim_rejected` | `claim_decided__{claimId}` | claimant |
| `new_message` | `new_message__{chatId}__{recipientUid}` | the other participant |
| `chat_blocked` | `chat_blocked__{chatId}__{recipientUid}` | the other participant |
| `item_returned` | `item_returned__{chatId}` | claimant |

- **At most one unread `new_message` per chat per recipient:** the send-message transaction reads that one document. If it is missing or read, it is set to unread with new timestamps. If it is already unread, only `updatedAt` changes. Because the ID is fixed, a second unread copy can't exist.
- Marking a notification as read is allowed only for its recipient (404 otherwise).

---

## 8. AI/ML integration and privacy

### 8.1 Providers
- **`OllamaProvider`:** the base URL must be loopback (`127.0.0.1`, `::1`, `localhost`). A private-network address is allowed only with `FINDBACK_OLLAMA_ALLOW_PRIVATE_NETWORK=true`, and a public address is always refused.
- **`GeminiProvider`:** official `google-genai` SDK. The key is server-side only. The model name comes from configuration and defaults to the original `gemini-3.5-flash-lite`, to be confirmed when implemented.
- **Timeouts:** 25 s per AI call (same as the original), running in a bounded thread pool.

*As built (Phase 8.1 to 8.5):*
- **Ollama is not connected.** `OllamaProvider` exists and is tested with mocked HTTP only; the app never builds it. An architecture test enforces this.

*As built (2026-12-17, owner approval: Ollama on loopback with `qwen2.5:1.5b`, Apache 2.0; no vision model):*
- The container builds `OllamaProvider.from_settings(settings)`, which returns `None` unless AI providers are active and `FINDBACK_OLLAMA_TEXT_MODEL` or `FINDBACK_OLLAMA_VISION_MODEL` is set, and closes it on shutdown. The loopback guard and the other rules above are unchanged. `tests/architecture/test_ai_boundaries.py::test_ollama_is_connected_through_the_container_only` replaces the "not connected" test.
- `LocalProvider.ready()` (Ollama: `GET /api/tags`, 3 s, no model run) tells Diagnostics whether the server answers and lists every configured model.
- Verified live on loopback on 2026-12-17: smart search, ownership questions and the AI match ranking were answered by `qwen2.5:1.5b` and labelled as local. The photo check and photo description stay `unavailable` (no vision model).

*As built (2026-12-18, owner approval: vision model `qwen3-vl:2b-instruct`, Apache 2.0 per Qwen, replacing the approved `qwen3-vl:2b`, which is the thinking variant):*
- Named with `FINDBACK_OLLAMA_VISION_MODEL` (launcher switch `-OllamaVisionModel`); off when unset. It answers the photo check and "Suggest details from the photo" locally on the approved, blurred thumbnail. Measured on 10 CC0 photos (`docs/vision_evaluation.md`): category right on 10 of 10, but no face or person was flagged by its privacy check, so the user's review and OpenCV regions remain the protection, as section 8.4 already requires.
- Its suggestions named the person in the photo; `ai/tasks/describe_photo.py` now leaves a title or description that mentions a person empty and lists it in `withheldFields`. No other rule changes.

*As built (Phase 8.6):*
- `GeminiProvider` (`ai/providers/gemini.py`) is the only `CloudProvider`. The container builds it with `GeminiProvider.from_settings`, which returns `None` (cloud AI off) unless AI providers are active, `FINDBACK_GEMINI_API_KEY` is set, the environment does not steer the SDK (below) and the SDK can be loaded. It is never built in the test profile.
- SDK: `google-genai==3.9.0`, approved and installed 2026-12-15, with 6 more packages on Windows (`httpx2`, `httpcore2`, `truststore`, `tenacity`, `distro`, `sniffio`). Only it may be newer than the lock's resolution date (`exclude-newer-package`). The SDK is loaded with `importlib` (`google.genai.client`) when the provider is built, not imported by any module, so the app still starts without it.
- **Where requests go** (all passed explicitly to `Client`, so the SDK takes none of them from the environment):
  - the key (`api_key`), sent by the SDK in the `x-goog-api-key` header, never in the URL;
  - the Gemini Developer API, never Vertex AI (`vertexai=False`);
  - the endpoint `https://generativelanguage.googleapis.com/` and the API version `v1`;
  - the HTTP client follows no redirect and has `trust_env=False`, so proxy and `.netrc` settings of the environment are ignored;
  - the record/replay test modes are switched off (`DebugConfig` with every field `None`);
  - the SDK's HTTP timeout is the 25 s AI timeout, and it never retries (its default). `ai/router.py` does: after a 500, 502 or 503 it sends the same request up to twice more within 10 s, and each try counts in the daily cap (2026-12-23).
- **Refused environment:** some SDK settings cannot be overridden by arguments. `GOOGLE_GENAI_HTTP_CLIENT` swaps the HTTP library, and `SSL_CERT_FILE`/`SSL_CERT_DIR` replace the trusted certificates, which would allow interception; without them the SDK uses `httpx2` with the operating system's certificate store. If any of `STEERING_ENV` is set to a non-empty value, Gemini is not built: cloud AI stays off and a warning names the variables (never their values). The list: `GOOGLE_GEMINI_BASE_URL`, `GOOGLE_VERTEX_BASE_URL`, `GOOGLE_GENAI_API_VERSION`, `GOOGLE_GENAI_HTTP_CLIENT`, `GOOGLE_GENAI_USE_VERTEXAI`, `GOOGLE_GENAI_USE_ENTERPRISE`, `GOOGLE_GENAI_CLIENT_MODE`, `GOOGLE_GENAI_REPLAYS_DIRECTORY`, `GOOGLE_GENAI_REPLAY_ID`, `SSL_CERT_FILE`, `SSL_CERT_DIR`. The base-URL, API-version, Vertex/Enterprise and record/replay variables are also beaten by the explicit arguments (tested for the base URL, the API version and both backend switches), so for them the refusal is a second layer; for `GOOGLE_GENAI_HTTP_CLIENT`, `SSL_CERT_FILE` and `SSL_CERT_DIR` it is the only one.
- These rules are tested against the real SDK over an in-memory `httpx2.MockTransport`: the URL, the key header, the body, the client's options, no redirect, no retry and the error mapping. The provider's `repr` shows only the model.
- Requests: instructions in `system_instruction`, user data in one user message (text parts, then JPEG images inline), `response_mime_type: application/json`, the task's schema as `response_json_schema`, temperature 0, one candidate, at most 4,096 output tokens.
- Replies: text only from one candidate that finished with `STOP`; thought parts are skipped; a blocked prompt, a cut or blocked answer, an empty or over-256-KB text are `AIUnavailableError`. The tasks still check every field.
- Errors: SDK and transport errors become fixed reasons (`rate_limited`, `unavailable`, `timeout`, `auth`, `no_model`, `bad_request`, `connection`, `error`); the SDK's message is never kept or logged.
- `FINDBACK_GEMINI_MODEL` names the model (a plain name such as `gemini-2.5-flash-lite`); the default stays `gemini-3.5-flash-lite`, still to be confirmed against Google's model list.
- `OllamaProvider` checks its address itself, replaces `localhost` by `127.0.0.1`, ignores proxy settings, follows no redirect, and refuses Ollama's `cloud` models, which a local Ollama forwards to a remote server. Private addresses mean 10/8, 172.16/12, 192.168/16 and fc00::/7 only (not link-local).
- It is the only AI module that may use `httpx`.
- At most **4 AI calls** run at once, and none waits for a place: the next one uses its task's fallback. A call that timed out keeps its place until it ends.
- Gemini calls will be capped per UTC day for all users together (`FINDBACK_GEMINI_DAILY_CAP`, default 200).

### 8.2 Routing and the privacy guard
- **Routing modes:**
  - `LOCAL_ONLY` routers are **built without a cloud provider**.
  - `PREFER_LOCAL` / `PREFER_CLOUD` may fall back to the other provider only if **every prompt part is `PUBLIC`**.
  - `CLOUD_ONLY` is used only after consent.
- **Privacy guard:** `GeminiProvider.generate()` raises `PrivacyViolation` for any `PRIVATE` part. This is checked inside the provider itself, so it holds even if routing were wrong.
- **Never sent to any AI:** item secrets, claim answers.
- **Sent to local AI only:** chat messages (scam check), original photos (sensitive check).
- **Prompt safety:**
  - `wrap_untrusted_text` (ported: removes control characters, truncates, wraps text in `<untrusted_*>` tags)
  - ported defensive parsers (invented IDs dropped, enums whitelisted, lengths capped)
- *As built (Phase 8):* prompts use the stricter `untrusted_json`. Instructions go into the system role and never contain user data. User data is sent as JSON, with every character that could imitate a tag or hide text escaped, so it cannot close its own tag. Long texts are cut before they are encoded, so the JSON is always complete.
- *As built (Phase 8):* a reply must contain every required field with the right type. Anything else counts as no answer, so the fallback applies and a default is never taken for a result.
- **Results** carry `source ∈ {LOCAL_SERVER, CLOUD_GEMINI}`, the model name and latency.
- **Badge wording** (replaces the original "on your device" claims): "Processed on the FindBack server (local AI)" or "Processed in the cloud by Google Gemini".

### 8.3 Task table (parity)

| Task | Mode | When AI is unavailable (as original) |
|---|---|---|
| Photo sensitive check | LOCAL_ONLY | Manual review is allowed (token records `check=unavailable`) |
| Describe approved photo | PREFER_LOCAL → cloud | Error; the user fills fields manually |
| Ownership questions | LOCAL_ONLY | Static templates |
| Search intent | PREFER_LOCAL → cloud; **CLOUD_ONLY when consent is ticked**; Arabic script without consent → blocked | Local keyword parser |
| Match ranking | PREFER_CLOUD → local, public fields only | **Error `503 matching_unavailable`** |
| Scam check | LOCAL_ONLY | Static safety tips |

*Decided for Phase 8 (stricter than the table where they differ):*
- **Search without consent is LOCAL_ONLY, then the keyword parser.** It never goes to the cloud, in any language: Darija is often written in Latin letters, so the script alone proves nothing. Arabic script without consent is still refused with `409 consent_required`. With consent it is CLOUD_ONLY.
- **Photo check:** a missing, malformed or incomplete answer is `unavailable`, which needs a manual review. A contradictory one is read as sensitive.
- **Match ranking:** each text field is cut on its own, so all 20 candidates always reach the model as valid JSON.
- **Scam check:** the latest 10 messages of the **other** person, found among the chat's newest 200. `riskLevel` is `null` when nothing was checked; a client must not show that as safe. The advice shown is always a static tip, and the model's reasons are kept only for a warning, because the scammer's own text reaches the model.

### 8.4 Image privacy pipeline (stateless, works with several workers)

**1. `POST /photos/check` (multipart original):**
- Reject anything over 10 MB (`413 payload_too_large`).
- Decode by content (JPEG, PNG or WebP accepted, as in the original), with a decompression-bomb pixel cap of **50 million pixels**. Anything else → `422 invalid_image`.
- At most **2 image jobs** run at the same time per process.
- Apply EXIF orientation, then resize to fit **640 px**.
- Run the Ollama vision check and the OpenCV detectors (faces, QR codes and barcodes, card-shaped rectangles). OpenCV results are **suggested regions and advisory only**.
- Until a local AI provider is connected (not before its own approval) the result is always `unavailable`: the user must review the photo, and IDs or cards are **not** detected automatically. No release to real users before then.
- Return the result, the resized image's width and height (the regions refer to it) plus a **check token**: an HMAC-SHA256-signed payload `{v, uid, origSha256, result: ok|sensitive|id_or_card|unavailable, exp: now+15min}`.

*As built (Phase 7):* the file field is `photo`. `redact` also takes the text fields `checkToken`, `regions` (a JSON array of `{x, y, width, height}` in pixels of the resized image) and `reviewed`. Uploads are read by `api/uploads.py`, never by the framework's form parser, which would write files over 1 MB to disk. Transparent areas become white.

**2. `POST /photos/redact` (multipart original + check token + regions + `reviewed`):**
- Verify the signature, expiry, `uid` and `sha256(upload) == origSha256`. If any check fails → `422 photo_check_invalid`.
- Refuse with `422 id_or_card_blocked` if `result == id_or_card`.
- Require `reviewed == true`.
- Accept at most **50 regions**. Regions are clamped to the image; one entirely outside it → `422 validation_failed`, because ignoring it could publish what it should hide.
- Apply a Gaussian blur, whose strength grows with the region's size, and a tint to each region, re-encode as a JPEG starting at quality 0.78 and lowering in steps until it fits **220 KB** (floor 0.35; otherwise `422 thumbnail_too_large`). The new image is built from pixels only, so no EXIF is carried over.
- Return the data URL plus an **approval token** `{v, uid, thumbSha256, checkResult, exp: now+30min}`.

**3. `POST /items` or `PUT /items/{id}` with a thumbnail:**
- Verify the approval token: signature, `exp`, `uid == actor`, `thumbSha256 == sha256(decoded thumbnail)`, and `checkResult != id_or_card`.
- If any check fails → `422 thumbnail_not_approved`.
- `POST /items` looks up the idempotency record first, so a retry is answered from it even if the approval has expired since. A `PUT` without a thumbnail keeps the stored one.

**Other properties:**
- Nothing is cached on the server, and no image is ever stored except the approved thumbnail inside the item.
- The signing keys are kept separate (check, approval, logout tickets), each with a key ID for rotation. *As built (D7-1, Phase 6):* one configured master key (`FINDBACK_TOKEN_SIGNING_KEY`, key ID `k1`); `TokenSigner` derives a separate HMAC-SHA256 key from it for each purpose, so a token made for one purpose never verifies for another. Rotation is possible through key IDs; no rotation setting exists yet.
- The token format includes `v` so it can be versioned.

*Amendment Y1 (implemented 2026-12-17, V3):* local object detection joins steps 1 and 3 as described in §8.6. It changes none of the limits, tokens or results above, and it does not close the ID/card gap.

**Privacy wording:** *"Your photo is uploaded to the FindBack server for checking and blurring. The original is held in memory only and never stored. Only the blurred, metadata-free version you approve is published."*

*As built (Phase 13 wording audit, A5):* "blurred" means the areas the user keeps. A photo approved with no areas is published unblurred, though still without metadata. Until a local AI is connected, nothing is detected or blocked automatically. See `docs/privacy.md` section 4.

### 8.5 Matching

| Stage | Scope | Requirement |
|---|---|---|
| **M0 (parity)** | ≤20 active opposite-type candidates excluding the source item; AI ranking (PREFER_CLOUD → local); tiers, reasons and differences; invented IDs dropped; sorted strong → possible → weak; clear error if no AI is available | **Required for the first release** |
| M1 [FUTURE, optional] | Sentence Transformers multilingual text similarity as an extra signal | Feature flag + `[ml]` extra; needs approval |
| M2 [FUTURE, optional] | OpenCLIP similarity on approved thumbnails | Feature flag; needs approval |
| M3 [FUTURE, optional] | XGBoost ranker | **Trained only once meaningful labelled data exists** (D6). Synthetic data may only test that the pipeline runs and must not be used to claim quality. |
| M4 [FUTURE, optional] | SHAP explanations for M3 | Depends on M3 |
| B1 [FUTURE, separate feature] | Deterministic "simple attribute match", shown with its own label and never used silently as an AI fallback | **Built 2026-12-17** (owner directive: "Provide deterministic non-AI fallbacks"). `GET /items/{id}/matches/simple`, `matching/simple.py`; own response type and the label "Compare details (no AI)"; `POST /items/{id}/matches` still answers `503 matching_unavailable` without an AI. |
| M5 [amendment Y1] | Detection signal: labels detected on approved thumbnails (§8.6) added to the public fields given to AI ranking, plus an object-overlap score | **Built (2026-12-17), offline only.** `ai/tasks/match_rank.py` adds `detectedObjects` to items with a stored detection, and `sharedDetectedObjects` plus `detectedObjectOverlap` (Jaccard, 2 decimals) to candidates when the source has labels; the instructions call them weak hints. Items without a detection are sent exactly as before. Without an AI there is still no ranking (`503 matching_unavailable`): never a silent fallback, and not a basis for B1 (which stays unapproved and outside Y1). Tests: `tests/backend/unit/ai/test_match_detection.py`. No real model has produced a label yet (V0). |

| H1 [as-built amendment, 2026-12-17] | **Hybrid M0**: `POST /items/{id}/matches` runs the B1 comparison to pick at most 5 related candidates, then asks the AI to rate each pair from 0 to 10 (`ai/tasks/match_verify.py`, one call per pair); only ratings of 5 or more are listed, 8 or more as "strong". The explanation is the B1 comparison's own details, never AI text (`reason` and `differences` stay empty). Response `method: "hybrid_ai_check"`. | **Built 2026-12-17** under the owner directive "Complete the AI matching system … Compare rule-based, AI-assisted and hybrid matching". Chosen by measurement: on the held-out set listed precision 0.92 against 0.15 for the M0 list ranking and 0.37 for B1, Recall@1 1.0 for both B1 and the hybrid (`docs/matching_evaluation.md`). Without an AI it still answers `503 matching_unavailable`, and B1 stays a separate, labelled method: never a silent fallback. The M0 list ranking (`ai/tasks/match_rank.py`) is kept only as the measured baseline of `tools/evaluate_matching.py`. |
| Q7 [owner decision, 2026-12-17] | Cloud consent for matching, per use | Option (b): `POST /items/{id}/matches` takes an optional body `{"cloudConsent": true}` for one check. Without it the AI is LOCAL_ONLY (the server's Ollama); with it PREFER_CLOUD (public fields only, as before). The Matches page asks with a box that is unticked after each check, as in smart search. Consent fields accept only a JSON `true`. |

M0–M4 and B1 above are unchanged by amendment Y1; M5 is added after them, not in their place. H1 changes how M0 is computed, not its endpoint, its 503 rule or its privacy limits.

### 8.6 Local object detection (YOLOX-Tiny) [amendment Y1, approved 2026-12-15; V1 to V5 built, V6 tooling built, V0 and V6 results blocked]

**Status update (2026-12-17, later):** V0 is resolved with the OpenCV Zoo YOLOX-S export (see "V0" in the as-built list below). Detection stays off by default and is switched on locally only; no deployment exists. V6 results still need labelled photos (B2).

**Status (2026-12-17):** V1 to V5 are built and tested offline and on the emulators; **no model has been downloaded, so no deployment detects anything yet** (every configuration without a verified model file ends in `NullDetector`, status `unavailable`). V0 (licence confirmation and the weight download) is blocked on explicit approval. V6: the evaluation tool (`vision/evaluation.py`, `tools/evaluate_detector.py`) and the model card (`docs/model_card.md`) are built and tested with synthetic outputs; no result can be measured without a model and labelled photos. No new dependency was added: the runtime is OpenCV DNN (`cv2.dnn`, OpenCV 4.14), already installed.

*As built:*
- **V2** `vision/onnx_yolox.py` (`OnnxYoloDetector`): YOLOX reference pre- and post-processing (top-left letterbox to 416 × 416 padded with 114, BGR 0–255; raw grid outputs over strides 8/16/32 decoded as centre = (offset + cell) × stride and size = exp(raw) × stride, score = objectness × class score; threshold; class-aware NMS at IoU 0.45 with `cv2.dnn.NMSBoxesBatched`). People are split off into `Inspection.people` and never become objects. Any failure (wrong output shape, non-finite values, scores above 1, OpenCV errors) gives `unavailable`. One network is guarded by a lock. `vision/factory.py` reads the model file once (at most 256 MB), compares its SHA-256 with the pinned value in constant time and loads those same bytes with `cv2.dnn.readNetFromONNX`; otherwise `NullDetector` with a reason (`disabled`, `model_missing`, `model_unreadable`, `checksum_mismatch`, `load_failed`). Tests use synthetic YOLOX outputs and a hand-encoded ONNX graph that OpenCV really loads; they say nothing about detection quality.
- **V3** `services/photos.py` runs `inspect` in the image job of `/photos/check`; the result is returned as `detection` and never stored, and person boxes are added first to `suggestedRegions`. `services/items.py` detects on the thumbnail of `POST /items` and `PUT /items/{id}` only when its approval token verifies, stores `ok` results as `detection` in the item document, keeps it on a replace without a thumbnail and replaces it with a new one. `api/container.py` builds the one detector. Tests: `tests/backend/api/test_photo_detection.py`, `tests/backend/integration/test_items_detection.py`.
- **V4** Streamlit: the report step lists detected objects with their scores, outlines them in the live preview, and offers "Use detected category" (never applied by itself, only after approval); item details show "Detected in photo". Tests: `tests/frontend/test_detection_review.py`.
- **V5** M5 in §8.5.
- **V0 (2026-12-17):** the owner chose the OpenCV Zoo export of YOLOX-S (`object_detection_yolox_2022nov.onnx`, Apache 2.0 stated by the publisher, 640 × 640). It runs through the unchanged decoder; `FINDBACK_DETECTOR_INPUT_SIZE` selects 640 (default 416). `scripts/fetch_detector_model.py` downloads and verifies it outside the repository; the app never downloads it. Verified in Chrome with the real model: hints listed, people never listed, nothing approved by detection.
- `tests/architecture/test_vision_boundaries.py` now pins exactly four users of the vision package (container, diagnostics, items and photos services).

**Architecture (planned):**
- A backend package `findback_backend/vision/` (*as built:* `base.py`, `null.py`, `factory.py`, `labels.py` (V1) and `onnx_yolox.py` (V2)), separate from the AI providers of §8.1. It does not go through the AI router, but it obeys the same rule as LOCAL_ONLY: it never touches the network.
- `ObjectDetector` interface: `detect(image) -> DetectionResult`.
- `OnnxYoloDetector`: YOLOX-Tiny in ONNX format, run by OpenCV DNN (`cv2.dnn`, already installed) on the local CPU: letterbox, inference, decoding, non-maximum suppression. It imports only OpenCV, NumPy and Pillow (enforced by an architecture test).
- `NullDetector`: the default. Returns status `unavailable` and no objects; used whenever detection is disabled, the model is missing or it fails verification.
- **COCO label mapping:** a fixed table from the 80 COCO classes to FindBack item categories (electronics, keys, bags, clothing, books, accessories, sports, other). Unmapped classes give no category suggestion.
- **`DetectionResult`** (structured): `status` (`ok` or `unavailable`), model name, short model checksum, latency, and up to N objects, each with `label`, `categoryHint`, `confidence` (2 decimals) and a box `{x, y, width, height}` normalized to 0–1; plus `suggestedCategory` or `null`.
- **Local-only inference:** the model is a local file named in settings (planned `FINDBACK_DETECTOR_MODEL_PATH`). Nothing is downloaded at runtime.
- **Model checksum verification:** the file must match a pinned SHA-256 (planned `FINDBACK_DETECTOR_MODEL_SHA256`); otherwise the detector refuses to load and `NullDetector` is used.
- **Confidence threshold and maximum detections:** settings with defaults of 0.35 and 10 objects; detection is off unless enabled (planned `FINDBACK_DETECTOR_ENABLED`).

**Privacy requirements:**
- Originals are never stored; detection on an original happens in memory and its result is returned, not saved.
- Person detections are never stored. On an original they may only become advisory blur suggestions.
- Stored detections come only from the approved, blurred thumbnail, re-detected by the server.
- Client-supplied detections are never trusted: requests carrying them are refused.
- Detection must not silently replace AI matching or the AI photo check.

**Limitations:**
- COCO does not cover many belongings (keys, wallets, ID cards, earbuds, glasses, chargers, jewellery; among clothing only "tie").
- Detection does not establish ownership or identity: it says "a backpack", never "this person's backpack".
- Confidence scores are not calibrated probabilities.
- YOLO is a detection aid, not proof of a match.
- It does not detect IDs or bank cards, so it does not close the gap described in §8.4.

**Integration points (planned):**
| Phase | Integration |
|---|---|
| 7 (image privacy pipeline) | `/photos/check` may add transient detections and person-based blur suggestions; `POST /items` and `PUT /items/{id}` re-detect on the approved thumbnail and store the result. Tokens, limits and the 2-job concurrency stay as in §8.4. |
| 8 (local detection subsystem) | Phase 8.7: the `vision/` package, settings, `NullDetector`, `OnnxYoloDetector`, label mapping and tests. Detected labels may be passed as public hints to the photo-description and matching tasks; they are not counted against AI limits. |
| 10 (Streamlit detection interface) | Detected-object chips and boxes on the report step, a "use suggestion" control for the category, a "Detected in photo" section on item details. |
| 12 (matching integration) | M5 (§8.5). |
| 13 (licensing, security, model evaluation) | Licence audit of code and weights, model card, evaluation on labelled photos, security review of the model file handling. |

**Licensing and technical risks:**
- Licences of the YOLOX code **and** of the pretrained weights (and of any ONNX export) must be verified before V0 is passed; Apache-2.0 is preferred and assumed only until then. AGPL or GPL models (for example the Ultralytics family) are excluded.
- OpenCV DNN may not run every operator of the exported model; compatibility must be confirmed. A different runtime would be a new dependency and needs separate approval.
- CPU latency and memory, domain shift on campus photos, over-trust by users, and the absence of labelled data for evaluation (D6 applies).

**Milestones:** V0 verification and approval gate (licences, variant, model download, checksum pin, OpenCV DNN compatibility) → V1 contracts, settings, interface, `NullDetector`, label mapping, architecture tests (nothing installed or downloaded) → V2 `OnnxYoloDetector` with synthetic-output tests and opt-in `ml/` tests → V3 Phase 7 integration → V4 Streamlit → V5 M5 → V6 evaluation and model card. Each needs approval. *As built (2026-12-17):* V1–V5 done under the completion directive; the opt-in `ml/` tests of V2 need a real model and are not created; V0 is blocked, and V6 has its tooling but no measurement (`docs/implementation_progress.md`).

---

## 9. Testing strategy (pytest)

| Suite | Contents | External access |
|---|---|---|
| `architecture/` | Import boundaries; **route inventory** (every non-allowlisted route returns 401 without credentials; every state-changing route rejects requests missing `X-FindBack-Client` or with a foreign Origin); dev and diagnostics routers absent from the prod app; settings refusals | none |
| `backend/unit` | The 13 original unit tests rewritten; policy allow/deny tables; strict validation; tokens (tampered, expired, wrong uid, wrong hash, wrong version); image pipeline (EXIF/GPS removed, ≤640 px, ≤220 KB, blurred pixels changed, ID/card block); router (`LOCAL_ONLY` with a cloud fake that **fails on any call**); privacy guard; parsers; scam rules; idempotency canonical hashing | none (`pytest-socket`) |
| `backend/api` | Status and error codes, 404 for private resources, consent 409, `matching_unavailable` 503, CSRF/Origin checks, rate limits; fake services | none |
| `backend/integration` | **Emulators:** the 6 original rules tests rewritten as HTTP attacks with three users; the original e2e flow over HTTP; idempotency (replay returns the same body, different body gives 422, parallel duplicates give exactly one write); `new_message` uniqueness under parallel sends; notification privacy (no private fields); auth spike 6A scenarios | localhost emulators only |
| `frontend/` | Streamlit AppTest with a fake client: sign-in gate, navigation, forms, consent, ID/card blocked state, idempotency key reused across reruns, escaped rendering, polling stops when the chat isn't open | none |
| `backend/integration/test_cross_layer_e2e.py` (planned as `e2e/`; *as built*, it lives with the other emulator tests) | AppTest driving the real `api_client`, backed by `TestClient(app)` and the emulators: post → claim → accept → chat → return → logout; every page rendered for three users; Diagnostics; Phase 10 parity (consent refusal, own blur areas through `/photos/redact`, describe without AI) | localhost emulators |
| `ml/` (planned, not created) | Opt-in; models available offline. The `ml` marker is defined in `pyproject.toml`; no test uses it yet | none |
| `tests_live/` (separate suite, Phase 6B-1) | Live checks L1 to L9 (§5.6). Own configuration and explicit opt-ins; a normal run never collects it | real Google, and the Firebase verification project only |

Ollama, Gemini and Google OAuth are **always** fakes or offline in tests (Hugging Face models are planned for M1/M2, not implemented; they would be offline too); the only exception is the opt-in `tests_live/` suite, for Google and Firebase. Coverage target: ≥90% on `policies`, `services`, `api`, `auth`, `security`, `ai/router`, `ai/privacy_guard` and `imaging`.

*Measured (Phase 13, A7, 2026-12-17; superseded by the re-measurement in `docs/project_history.md`, section "Measurements": 94.75% offline, 99.65% combined, 3,401 + 252 tests):*
- **Configuration:** unchanged from `pyproject.toml` (`source = ["src", "scripts"]`, branch coverage, no `fail-under`, no omit list, no `pragma: no cover`).
- **Total:** **94.37%** with the offline suite alone (3,223 tests). **99.65%** with the offline and emulator suites combined (plus 242 tests).
- **Per package (combined):**
  - `findback_backend`: 99.96%
  - `findback_frontend`: 99.75%
  - `findback_contracts`: 100%
  - `scripts/`: 94.42%
- **The eight target packages** all reach **100% combined**.
- **The target counts only with the emulator tests:** `services` reaches it only when the emulator tests are included (65% offline alone), because its tests run against Firestore on the emulators. `repositories` is likewise 76% offline.
- **Not measured:** test code, the live rehearsal and `tests_live/`.

Commands and limitations are in `docs/project_history.md`, section "Measurements".

---

## 10. Python percentage methodology

- **Requirement:** more than 90% (teacher). **Engineering target:** at least 95%.
- **Script:** `scripts/measure_python_share.py`, using only the Python standard library. It prints a per-file table, a per-language summary and the date and time of the run.
- **Counted, as application source:** every file under `src/` and `scripts/`, plus any authored source file anywhere in the repo with a code extension: `.py .js .ts .css .scss .html .sql .sh .ps1 .rules`.
- **Excluded:** `.venv/` and site-packages, `uv.lock`, `__pycache__`, generated files (marked with a `generated` header, if any appear), configuration (`pyproject.toml`, `.streamlit/*.toml`, `firebase.json`, `firestore.indexes.json`, `.env*`), documentation (`*.md`, `docs/`) and model artifacts. An **unknown extension** inside `src/` or `scripts/` makes the script **fail**, so nothing is skipped silently.
- **Python lines:** a physical line counts if it contains at least one code token (found with `tokenize`).
  - Blank lines and comment-only lines are **excluded**.
  - **Docstrings** (module, class and function docstrings, found with `ast`) are **excluded**.
  - Other multi-line strings count, because they are code.
- **Non-Python lines (conservative):** every non-blank line counts, **including comments**. This can only overstate non-Python code and so understate the Python share.
- **`firestore.rules`:** counted as non-Python source, even though it could be called configuration (conservative).
- **Two separate figures:**
  1. **Application-source share:** `src/`, `scripts/` and authored non-Python source (the figure for the >90% / ≥95% target)
  2. **Application-plus-tests share:** the above plus `tests/`
- *Clarifications (Phase 13, A8; the methodology itself is unchanged):*
  - **`tests_live/`:** only `tests/` counts as test code, so the opt-in live suite `tests_live/` (1,484 Python lines) is counted in figure 1.
  - **Embedded CSS and HTML:** CSS and HTML written inside Python strings, such as the theme's CSS in `src/findback_frontend/ui/theme.py`, count as Python, like any other multi-line string.
  - **Scope:** only this repository is measured. The original TypeScript/React FindBack app is a separate, read-only repository and is in neither figure. Streamlit's bundled browser frontend lies in site-packages and is excluded.
- Raw physical line counts are reported alongside for transparency.
- **No percentage will be claimed until the script has actually been run** on the code at that point. Every phase review includes the measured output.

*Measured (Phase 13, A8, 2026-12-17 00:36:32 UTC; `scripts/measure_python_share.py`, exit 0; superseded by the re-measurement in `docs/project_history.md` after the completion directive: 99.49%, 13,735 of 13,806 code lines):*
- **Application-source share: 99.43%** (12,414 of 12,485 code lines). This is 173 Python files plus 2 PowerShell scripts (61 lines) and `firestore.rules` (10 lines).
- **Application-plus-tests share: 99.79%** (34,548 of 34,619 code lines). Tests are 138 Python files (22,134 lines).
- **Sensitivity, for information only:**
  - Without `tests_live/`, figure 1 would be 99.35%.
  - With the theme's ~275 CSS lines counted as CSS, it would be 97.23%.
  - With both changes, 96.85%.
  - All three are above the 90% requirement and the 95% target.

**Frontend language rule:** no React, TypeScript or JavaScript is introduced unless absolutely necessary and explicitly justified and approved.

---

## 11. Implementation phases and acceptance criteria

Every phase ends with: all tests passing, `ruff` and `mypy` clean, measured Python share reported, a short summary of the changes and any issues, and **a review checkpoint where work stops until the next phase is explicitly approved**.

| # | Phase | Acceptance criteria |
|---|---|---|
| 1 | Scaffold and tooling | The 3 packages import; settings profiles with all refusal tests; network-guard fixture; architecture tests running (empty app); measurement script works with its own tests; nothing touches external services. *Needs separate dependency install approval (A4).* |
| 2 | Contracts, domain, validation | All schemas with strict write and lenient read models; ported search, intent parser, parsers, `wrap_untrusted_text`, badge labels; **13 original unit tests ported and passing**; D5 limits tested |
| 3 | Authorization policies | One policy per rule; allow/deny tables covering every condition in the original `firestore.rules` and the found-only, no-self-claim, forged-finder, terminal-state and returned-is-final cases |
| 4 | Repositories and services | Firestore repositories and transactional services, idempotency service; emulator tests for every transaction, idempotency replay/reuse/race, delete behaviour = original (orphans documented in `known_issues.md`). *Needs separate emulator tooling approval (A4).* |
| 5 | FastAPI core and endpoints | All non-auth, non-photo, non-AI endpoints; error format; CSRF/Origin middleware; route inventory passing; **6 rules tests + e2e flow over HTTP** using test-only ID tokens |
| 6 | Auth spike + implementation | **6A**: all §5.6 scenarios pass on the emulator; session cookie attributes checked per environment; dev router absent in prod. **6B**: split into 6B-1 and 6B-2 (A5); until both pass the production path is documented as unverified. *Result:* 6A passed, except "Streamlit reads the cookie", which moves to Phase 10 (D9-3); the tampered-cookie case is proven offline (§5.6). 6B-1: L1 to L8 passed live, L9 offline only. 6B-2: deferred, not started. |
| 7 | Image privacy pipeline | `/photos/check`, `/photos/redact`, approval check in `POST /items` and `PUT /items/{id}`; EXIF, 640 px, 220 KB, blur and ID/card tests; token attack tests |
| 8 | AI providers, routing, privacy guard | Six tasks + endpoints with parity behaviour; LOCAL_ONLY proven never to touch the cloud; PRIVATE parts refused; consent rule; `matching_unavailable`; Ollama loopback rule |
| 9 | Notifications | Deterministic IDs; transactional uniqueness under parallel sends; tests proving no private fields |
| 10 | Streamlit frontend + API client | Typed client; navigation and sign-in bootstrap; Home, Browse (smart search + consent), Item detail, My posts, Post wizard with the simplest working redaction editor (D2: regions suggested by OpenCV plus number inputs and a live preview; a third-party component only if this proves unusable), Privacy (new wording), notification badge; AppTest suites. *As built (parity tasks R3 to R6):* Browse smart search with a per-search cloud-consent box and the `consent_required` explanation; "Suggest details from the photo" (`/photos/describe`) fills only empty fields; own blur areas by number inputs with add/remove and a browser-drawn live preview (no preview image kept); production shows "Sign in with Google" and no Diagnostics page. See `docs/known_issues.md` |
| 11 | Claims, chats, full workflow | Claims page, chats (polling section, block, report, return, scam check), Diagnostics (dev/test only); **cross-layer e2e** post → claim → accept → chat → return → logout passing. *Result:* claims and chats pages done; Diagnostics page and `GET /diagnostics` done (dev/test only, sign-in, labels only); the cross-layer test (`tests/backend/integration/test_cross_layer_e2e.py`, in place of the planned `tests/e2e/`) drives the frontend client through the whole workflow against the real app on the emulators and renders all 11 pages as guest, finder and claimant. The production cookie-name mismatch found in the Phase 11 audit is fixed. Open: the manual browser check for U2/U4 has not been run yet |
| 12 | Matching | **M0 parity** done and tested. M1–M4 and B1 only if each is approved later; never prerequisites. |
| 13 | Hardening, docs, measurement | Security review checklist (OWASP-style); privacy wording audit (no "on your device" claims); `api.md`, `security.md`, `privacy.md`, `known_issues.md`, README; **final measured** Python share, both figures |

The table above is the **original roadmap** and is unchanged. Amendment Y1 (§0, approved 2026-12-15) adds the following **planned** work; none of it is implemented, and no completed phase changes status.

| # | Added by Y1 (planned) | Acceptance criteria |
|---|---|---|
| 7 | Detection in the image pipeline (V3) | Transient detections on `/photos/check`; re-detection on the approved thumbnail in `POST /items` and `PUT /items/{id}`; no person detection stored; client-supplied detections refused; all Phase 7 tests unchanged and passing. Phase 7 itself stays **done**. |
| 8.7 | Local object detection (YOLOX-Tiny) | §8.6: `ObjectDetector`, `OnnxYoloDetector`, `NullDetector`, COCO mapping, `DetectionResult`, settings, checksum refusal, threshold and maximum, architecture test (no network, no extra imports); works with no model present |
| 10 | Streamlit detection interface (V4) | Chips, boxes, "use suggestion" for the category, "Detected in photo" section; AppTest suites |
| 12 | M5 detection signal (V5) | §8.5; never a silent fallback; B1 not involved |
| 13 | Licensing, security and model evaluation (V6) | Licence audit of code and weights, model card, evaluation on labelled photos (D6) |

**Phase 8 sub-phases** (from the approved Phase 8 plan, with the Y1 change):

| Sub-phase | Contents | State |
|---|---|---|
| 8.1 | Privacy core | Done |
| 8.2 | AI tasks | Done |
| 8.3 | Limits | Done |
| 8.4 | Endpoints | Done |
| 8.5 | Ollama provider | Done |
| 8.6 | Gemini provider | Done: `google-genai` 3.9.0 installed; off until a key is set. Never called live. |
| 8.7 | Local object detection (YOLOX-Tiny), amendment Y1 | V1–V5 built and tested (2026-12-17); V6 tooling and model card built. V0 resolved 2026-12-17 with the OpenCV Zoo YOLOX-S export (`docs/yolox_licence_review.md`, section 6); measured results still blocked (B2) |
| 8.8 | Final infrastructure check | Done 2026-12-16 (criteria and evidence below). Was "8.7 Final check" in the Phase 8 plan; renumbered by Y1 because it had not started. |

**Phase 8.8 acceptance criteria and evidence** (scope approved 2026-12-16). Phase 8.8 adds no infrastructure: it checks that what exists does what this document says. Every check runs offline; the emulator suite uses loopback and a `demo-` project only. The live rehearsal (`tests/architecture/test_live_rehearsal.py`) and the live checks were **not** run.

| # | Criterion | Evidence (tests) | Result |
|---|---|---|---|
| I1 | Installed packages match `uv.lock` exactly; the lock agrees with `pyproject.toml`; no dependency changed in Phase 8.8 | `tests/architecture/test_locked_dependencies.py` (3); `uv lock --check --offline` (91 packages, file unchanged); `uv.lock` and `pyproject.toml` last changed in `5a5ceee` | Pass |
| I2 | No telemetry: no OpenTelemetry SDK or exporter, the app switches every signal off, Streamlit sends no usage statistics | `test_no_telemetry.py` (6); `test_infrastructure.py`: `gatherUsageStats = false` | Pass |
| I3 | Network guard: tests reach loopback only, external DNS is blocked, sensitive variables are removed for every test; the emulators, Streamlit and the local backend listen on loopback; the backend ignores forwarded headers | `tests/test_network_guard.py` (7); `tests/conftest.py`; `test_infrastructure.py`: `firebase.json` on 127.0.0.1 with the emulator UI off, Streamlit on `localhost` with XSRF protection, `run_backend.ps1` with `--host 127.0.0.1 --no-proxy-headers` | Pass |
| I4 | Settings refuse unsafe configurations in dev, test and prod; `.env.example` stays loadable | `tests/backend/unit/test_settings.py` (104) | Pass |
| I5 | Route inventory: every route public by declaration or signed-in; writes never public; dev login and Diagnostics absent in prod; AI routes rate limited; auth before body | `test_routes.py` (39), `test_api_boundaries.py` (6) | Pass |
| I6 | Package boundaries: frontend, backend and contracts imports; AI providers only through the router and container; vision local only; repositories and services layered | `test_import_boundaries.py` (15), `test_ai_boundaries.py` (25), `test_vision_boundaries.py` (13), `test_persistence_boundaries.py` (30) | Pass |
| I7 | Live suites are opt-in: a normal run never collects `tests_live/`; its guards refuse unsafe configurations; failed live requests are not repeated | `test_live_suite.py` (37), `test_live_guards.py` (146), `test_live_retries.py` (105) | Pass |
| I8 | No secret, model or log file is tracked; `.gitignore` ignores environment files, Streamlit secrets, keys, service-account files, models, coverage reports and logs | `test_infrastructure.py` (14 `git check-ignore` cases, tracked-file scan); manual secret-pattern scan of the working tree | Pass |
| I9 | One Python version (3.13) everywhere; the Streamlit upload limit equals the backend's photo limit (10 MB); pytest keeps warnings as errors, strict markers and the loopback-only host list | `test_infrastructure.py` | Pass |
| I10 | Quality gates and full suites | `ruff check .`, `ruff format --check .` (315 files), strict `mypy` (297 files): clean. Offline suite without the live rehearsal: 3,217 passed, 0 skipped. Emulator integration suite: 242 passed, including the deny-all rules (6) | Pass |

*Known limits of Phase 8.8:* the live rehearsal (`tests/architecture/test_live_rehearsal.py`, offline, about 55 minutes) is collected by a plain `pytest` run, because `testpaths` is `tests`; every check above excludes it explicitly. Coverage was not part of Phase 8.8. It was measured in Phase 13 (A7, section 9): 94.37% offline and 99.65% with the emulator suite. Nothing here checks real Google or Firebase (6B-2, L9).

---

## 12. Open items

| ID | Item | Status |
|---|---|---|
| A4 | Installing Python packages (PyPI via `uv`), Java 21 and `firebase-tools` | Ask before Phase 1 and Phase 4, listing exact packages and tools |
| A5 | Real Firebase project + Google OAuth client; Phase 6B | 6B-1: L1 to L8 passed live, the live run of L9 is open and needs its own approval. 6B-2 (browser sign-in): deferred; revisit after Phase 11 |
| U1, U3 | Auth spike uncertainties (§1) | Settled in Phase 6A: the emulator supports session cookies and revocation checks (U1), and its `signInWithIdp` accepts a fake Google token and fills in `auth_time` (U3) |
| U2, U4 | Streamlit reading the HttpOnly cookie; the link button's top-level navigation (§1) | Open. No browser automation (Phase 11 decision: no Playwright, no new dependency); settled by the documented manual browser check (`docs/live_verification.md`). The frontend's cookie name per environment is tested (Phase 11) |
| Y1-V0 | Object detection verification gate (§8.6): licences of the YOLOX code and pretrained weights, model download, pinned SHA-256, OpenCV DNN compatibility | Open. No model may be downloaded before this is approved. |

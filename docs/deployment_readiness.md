# Deployment readiness and production sign-in audit

**Status (2026-12-17): no deployment exists.** Hosting is decision D7 and blocker B5. This document says what the code already enforces for production, what a deployment must provide, and which checks remain after deploying.

Nothing here has been run against a real host.

## 1. What the code already enforces

`FINDBACK_ENV=prod` makes the backend refuse to start unless every point below holds (`src/findback_backend/settings.py`, `_production_problems` and `_signing_key_problems`):

**Firebase and emulators**
- The Firebase project ID is real, not `demo-*`.
- No emulator setting is present, neither in `.env` nor in the environment.

**Public addresses**
- `FINDBACK_FRONTEND_ORIGIN` and `FINDBACK_BACKEND_PUBLIC_URL` are set.
- Both use **https**, and neither is a loopback address.

**Credentials**
- The Google OAuth client ID and secret are set, together with `FINDBACK_FIREBASE_WEB_API_KEY`.
- `FINDBACK_TOKEN_SIGNING_KEY` is at least 32 bytes.

**Object detection**
- If it is enabled, a model path and a pinned SHA-256 are required.

**Behaviour in production**
- The dev login router and the Diagnostics route are not mounted. Tests: `tests/architecture/test_routes.py::test_dev_login_does_not_exist_in_production` and `::test_diagnostics_do_not_exist_in_production`.
- The session cookie is `__Host-findback_session`, which is Secure, HttpOnly, `Path=/` and has no domain.
- The frontend refuses a non-https `FINDBACK_API_URL` (`src/findback_frontend/config.py`) and reads only the `__Host-` cookie.
- API responses carry a CSP and `X-Frame-Options`, plus HSTS when the public URL is https (`src/findback_backend/api/middleware.py`).
- Firestore rules deny every client request (`firestore.rules`). Only the backend's Admin SDK reads and writes.

**Request handling and operations** (audited 2026-12-17, code only)
- **CORS** is not configured, on purpose (architecture §5.3; `src/findback_backend/main.py`). Browsers never call the API from another origin: Streamlit calls it server-side. Without CORS, a cross-site page cannot send the `X-FindBack-Client` header.
- **Origin guard** (`OriginGuardMiddleware`, `src/findback_backend/api/middleware.py`): for POST, PUT, PATCH and DELETE, an `Origin` or `Referer` that is present must be on the allowlist, and `Origin: null` is refused. A request with `Authorization` must also carry `X-FindBack-Client: streamlit`. The extra origin for the dev login form exists only in dev and test.
- **API docs**: `/docs` and the OpenAPI schema are off in production (`api_docs_enabled`).
- **Probes**: `GET /api/v1/health` is liveness, with no details. `GET /api/v1/ready` makes one short Firestore read; on failure it answers 503 with `Retry-After` and reveals nothing. Both are public.
- **Startup and shutdown**: settings are validated before the app is built, so a bad production configuration stops the start. On shutdown, the lifespan closes the Firestore and Auth clients that the app created.
- **Logging**: the app does not configure logging itself. With uvicorn's default configuration, the app's own warnings and errors (`findback_backend.*`) reach stderr only through Python's last-resort handler, without a timestamp. `deploy/uvicorn-logging.json` (added 2026-12-17) fixes that when passed as `--log-config`:
  - The app's loggers get a handler at WARNING, with timestamps.
  - Everything goes to stderr or stdout for the host to collect, never to a file.
  - The access-log filter still removes query strings, because the app adds it after uvicorn has applied the file.

  Tests: `tests/backend/unit/test_deploy_logging.py`.

## 2. What a deployment must provide

| # | Requirement | Why | Source |
|---|---|---|---|
| D-1 | **One host** for Streamlit and the backend, behind one HTTPS reverse proxy. `/api/` goes to uvicorn and everything else to Streamlit. | The `__Host-` cookie set by the backend must reach the Streamlit server, so both need the same origin. | Known issue "Production needs the backend and Streamlit on one host" |
| D-2 | uvicorn with `--no-proxy-headers` and **one worker** | Rate limits and the Gemini daily cap are counted per process. Forwarded headers are never trusted (RL-2). | architecture §7.3; `scripts/run_backend.ps1` |
| D-3 | Security headers on the **Streamlit** responses, added by the proxy: HSTS, `X-Frame-Options: DENY` or `frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy` | The project controls the API headers, not Streamlit's (IV-6). | `docs/security.md` IV-6 |
| D-4 | Streamlit `server.address` and port bound to the proxy only. Keep `enableXsrfProtection = true` and `maxUploadSize = 10`. | Streamlit must never be reached directly. | `.streamlit/config.toml` |
| D-5 | Google OAuth client: the authorised redirect URI is exactly `<FINDBACK_BACKEND_PUBLIC_URL>/api/v1/auth/google/callback`, and the JavaScript origin is the public origin. | The OAuth callback route | `src/findback_backend/api/routers/auth.py` |
| D-6 | Secrets come from the host's secret store or environment, never from a committed file. | `.env.example` holds names only | `docs/security.md` section 12 |
| D-7 | Deploy `firestore.rules` and `firestore.indexes.json` to the real project with `firebase deploy --only firestore`. | Deny-all rules and the query indexes | `firebase.json` |
| D-8 | **Retention:** Firestore TTL policies, once the owner decides the periods (B6, privacy Q1). Technically ready: `idempotencyRecords.expiresAt` and `authTickets.expiresAt` are timestamps, the field type a TTL policy needs. | No period may be invented. | `docs/privacy.md` Q1; `docs/pending_decisions.md` Q1 |
| D-9 | A shared rate limiter, before running more than one worker. | RL-4 | `docs/security.md` RL-4 |
| D-10 | Log handling: the access log keeps paths and client addresses (LG-4). Start uvicorn with `--log-config deploy/uvicorn-logging.json` (provided). Where the host keeps the logs, and for how long, is still the owner's decision (B6). | Privacy | `docs/privacy.md` section 7; `deploy/uvicorn-logging.json` |

### Start commands (from the project root, with the production environment set)

Check the configuration without starting a server. It exits with the list of problems if production settings are unsafe:

```
python -c "from findback_backend.settings import load_settings; load_settings()"
```

The backend, with the flags required by D-2 and D-10. The port is an example; only the proxy may reach it:

```
python -m uvicorn findback_backend.main:create_app --factory --host 127.0.0.1 --port 8000 --no-proxy-headers --workers 1 --log-config deploy/uvicorn-logging.json
```

Streamlit, reached only through the proxy (D-4):

```
python -m streamlit run src/findback_frontend/streamlit_app.py
```

Both commands need `PYTHONPATH=src` and the same `FINDBACK_ENV=prod`. These commands are taken from `scripts/run_backend.ps1` and `scripts/run_frontend.ps1`. They have not been run against a real host.

## 3. Production sign-in audit (code review, 2026-12-17)

Reviewed from the code and the existing tests. **Not** verified with a real Google account. That is 6B-2 (B4).

**OAuth start and callback**
- **Start:** `state`, `nonce` and a PKCE verifier are created and sealed in a short-lived cookie.
- **Callback:**
  - `state` is compared in constant time.
  - The state cookie is deleted on every answer, so it is single use.
  - A repeated callback parameter is refused.
  - Any refusal redirects with `303` to `?signin=failed` and creates no session.
- **ID token:** verified with `check_revoked=True`. `auth_time` must be at most 5 minutes old (architecture §5, D7-3).

**Logout**
- Sessions are revoked first.
- A single-use, HMAC-signed logout ticket completes it. The ticket's hash is stored create-only (`authTickets`).
- Query strings, and so the ticket, are cut from the access log.

**Evidence**
- 6A scenarios on the Auth emulator.
- L1 to L8 live (`docs/live_verification.md`).
- The test suites listed in `docs/security.md` sections 1 and 2.

**Gaps that only a deployment can close**
- A real consent screen and token exchange.
- A real client secret.
- The `__Host-` cookie in a browser over HTTPS.
- L9 against real Firebase.

See `docs/live_verification.md`, "Still unverified".

## 4. After deploying (manual)

1. Run the live checks L1 to L9 against the deployed project, with approval (`docs/live_verification.md`).
2. Carry out 6B-2: a real person signs in, signs out and signs in again.
3. Check every response header in the browser developer tools, for both the API and Streamlit.
4. Carry out the browser test plan (`docs/browser_test_plan.md`) on the deployed URL.
5. Record the results in `docs/live_verification.md`.

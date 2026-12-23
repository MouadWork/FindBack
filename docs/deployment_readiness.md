# Deployment readiness and production sign-in audit

**Status (2026-12-23): no deployment exists, and a container for one is ready.** The step-by-step guide, with the free hosting plan that was chosen, is **[deployment.md](deployment.md)**. This document is the audit behind it: what the code already enforces for production, what a deployment must provide, and which checks remain after deploying.

The container was started locally in production mode with throwaway keys. Nothing here has been run against a real host.

## 1. What the code already enforces

`FINDBACK_ENV=prod` makes the backend refuse to start unless every point below holds (`src/findback_backend/settings.py`, `_production_problems` and `_signing_key_problems`):

**Firebase and emulators**
- The Firebase project ID is real, not `demo-*`.
- No emulator setting is present, neither in `.env` nor in the environment.

**Public addresses**
- `FINDBACK_FRONTEND_ORIGIN` and `FINDBACK_BACKEND_PUBLIC_URL` are set.
- Both use **https**, and neither is a loopback address.

**Credentials**
- `FINDBACK_FIREBASE_WEB_API_KEY` is set.
- The Google OAuth client ID and secret are both set or both empty (optional since 2026-12-23, when email accounts were added).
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

The container (`Dockerfile`, `deploy/start.sh`, `deploy/nginx.conf.template`) already provides D-1 to D-4 and the start flags of D-10. D-5 applies only with Google sign-in. D-6 and D-7 are steps of the guide; D-8 and D-9 stay open.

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

## 2a. Production preparation (written 2026-12-18, updated 2026-12-23, nothing run against a host)

The Caddy file below is an alternative for a server of your own and has not been run. The container uses nginx instead.

### Locally verified versus production-verified

| Area | Verified locally (emulators, loopback) | Verified in production |
|---|---|---|
| Items, claims, chats, notifications, account export and deletion | Yes: emulator suites and automated Chrome runs | No |
| Dev sign-in, sessions, logout tickets | Yes | Not applicable (dev only) |
| Email accounts: register, sign in, wrong password, recovery | Yes, on the Auth emulator | No |
| Google sign-in, the `__Host-` cookie over HTTPS | No (code review, live checks L1 to L8 only) | No (B4, B5) |
| The container in production mode: start checks, health, headers (with HSTS), no dev routes, WebSocket from its own origin only | Yes, 2026-12-23, with throwaway keys and without a network | No |
| Local AI (Ollama) and detection (YOLOX-S) | Yes, on one Windows laptop | No |
| Gemini | No (fakes only, no key) | No (B3) |
| Firestore TTL, backups, monitoring | No | No (B6, D7) |

### Reverse proxy (D-1, D-3, D-4)

Any HTTPS proxy works. This [Caddy](https://caddyserver.com/) example is free software and obtains certificates by itself. It sends `/api/` to uvicorn and everything else to Streamlit, including Streamlit's WebSocket (`/_stcore/stream`), which Caddy forwards without extra settings. The Streamlit headers are the ones D-3 requires; the API sets its own.

```
findback.example.edu {
    handle /api/* {
        reverse_proxy 127.0.0.1:8000
    }
    handle {
        reverse_proxy 127.0.0.1:8501
        header {
            Strict-Transport-Security "max-age=31536000"
            X-Frame-Options "DENY"
            X-Content-Type-Options "nosniff"
            Referrer-Policy "strict-origin-when-cross-origin"
        }
    }
}
```

Keep `.streamlit/config.toml` at `address = "localhost"` so that only the proxy reaches Streamlit, and start uvicorn on `127.0.0.1` (D-2). Because forwarded headers are never trusted, every signed-out visitor is counted under the proxy's address by the rate limits (known issue "AI limits are simple, in-memory counts").

### Health checks and monitoring

- **Liveness:** `GET /api/v1/health` answers `{"status":"ok"}` while the process runs.
- **Readiness:** `GET /api/v1/ready` answers 503 with `Retry-After` when Firestore cannot be read. Point the host's health check or an uptime monitor at it.
- **Errors:** with `--log-config deploy/uvicorn-logging.json`, the app's warnings and errors reach stderr with timestamps; alert on `ERROR` lines. The logs never contain tokens, cookies, emails or photo data (checked in Phases 12 and 13 on local logs), but the access log keeps paths and client addresses (D-10).
- `GET /diagnostics` does not exist in production; it is not a monitoring endpoint.

### Backups

- Firestore holds all application data; photos are stored inside item documents as approved thumbnails, so there are no separate files to back up.
- Firestore's managed export and scheduled backups need a project with billing enabled, so they **cannot be guaranteed free** and are not set up (no billing change is approved). On the free plan the only option is a manual export with the Admin SDK by the owner.
- A backup copies personal data. Account deletion (`POST /me/delete`) does not reach existing backups, so their retention must be part of the B6 decision.

### What cannot be guaranteed free

- **Hosting:** Render's free plan fits a demonstration (limits in [deployment.md](deployment.md), section 5) and can change. A host that never sleeps usually costs money.
- **Firebase:** Firestore and Firebase Authentication have free quotas on the Spark plan; heavy use, scheduled backups and TTL policies at scale may need the Blaze plan. Check current Firebase pricing before a launch.
- **Local AI on a server:** Ollama and the photo model need a machine with enough memory (the photo model was run on a 6 GB GPU); on a small server, use Gemini or no AI.
- **Gemini:** optional, off unless a key is set. Use a key from a project without billing: its free quota is limited and can change (B3).
- **An own domain name.** Render's address and certificate are included in its free plan.

### Production checklist (in order, for a server of your own; for Render follow [deployment.md](deployment.md))

1. Owner decisions: hosting (D7, B5), retention and log keeping (B6), whether to enable detection and local AI for real users (B1, B3).
2. Set the environment from section 1 in the host's secret store; run the settings check command below.
3. `firebase deploy --only firestore` (D-7) and the TTL policies once B6 is decided (D-8).
4. Start uvicorn and Streamlit with the commands below, behind the proxy above.
5. Point monitoring at `/api/v1/ready`.
6. Carry out section 4.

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

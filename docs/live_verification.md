# Live verification (Phase 6B)

Which parts of sign-in and logout have been checked against real Google and real Firebase, which have only been checked offline, and what is still open.

**Summary (last live run: 2026-12-13)**

| Part | Result |
|---|---|
| L1 to L8 | **Passed live** |
| L9, the whole app in `prod` mode | **Passed offline only**, never run live |
| Phase 6B-2, real Google sign-in in a browser | **Not started** |

**Production sign-in is therefore not fully verified.** No real user has signed in to FindBack through Google.

## Where the checks ran

- All live checks used a separate Firebase project, `findback-verification`. No production project was contacted.
- The checks are in `tests_live/`. They need an explicit opt-in and are never part of the normal test run.
- Temporary users were created with Firebase **custom tokens**, not through Google sign-in.

## Passed live: L1 to L8

| Check | What it showed | Requests |
|---|---|---|
| L1 | The app's real clients reach Firebase Auth and Firestore. `prod` mode refuses to run with emulator settings. | 4 |
| L2 | A real Firebase ID token passes the backend's checks: signature, project, user, issuer, sign-in age and revocation. | 10 |
| L3 | A real session cookie passes the backend's checks. A raw ID token is refused as a session. | 11 |
| L4 | Four forged versions of a real session cookie are refused: another user, a changed signature, and two unsigned ones. | 14 |
| L5 | A user's cookie and ID token are refused after the user is revoked, disabled or deleted. | 37 |
| L6 | The app's Google client accepts a token signed by Google, using Google's live certificates, and refuses it for another client ID. | 3 |
| L7 | Google refuses a made-up sign-in code and Firebase refuses a made-up Google token. The app reports both as refusals, not outages. | 2 |
| L8 | A logout ticket works once in real Firestore. Of five simultaneous attempts, exactly one succeeded. | 18 |

The request counts are for the passing runs.

Notes on these results:

- **L6 passed on its second run.** The first failed because the test code did not close a connection. The app was not changed.
- **L7's two tests passed in separate runs.** The made-up code test first failed because it sent an unregistered callback address. The test was corrected; the app was not changed.
- **The checks ran one group at a time.** The whole live suite has not been run in one go.
- **Application code (`src/`) has not changed since these runs.** If sign-in, session or logout code changes, the affected checks need to be repeated.

### Cleanup

L2, L3, L4, L5 and L8 created temporary records: six users and two `authTickets` documents. All eight were deleted, and a final read confirmed each was gone. L1, L6 and L7 created nothing.

Each run that writes keeps a ledger file outside the repository, listing what it created. All five ledgers end clean. They are local files and are not published with the project.

## Offline only: L9

L9 starts the whole app in `prod` mode with its default wiring, opens a session, logs out, and checks that the logout ticket works only once.

It has been tested only against fakes that imitate Google, Firebase and Firestore. These tests cover the expected sequence of calls, failures at each step, crashes and cleanup. All 114 passed in the full offline run of 2026-12-13, in which all 2,692 tests passed.

That shows the check itself is ready and safe to run. **It does not show that the app works this way against real Firebase.** A live run needs separate approval.

## Still unverified

- **A real person signing in through Google:** the consent screen, the return to FindBack and the resulting session (6B-2).
- **A real Google token being exchanged for a Firebase one.** L7 showed only that an invalid token is refused.
- **The Google OAuth client secret.** In L7, Google may have rejected the made-up code before checking the secret.
- **Real browser cookies over HTTPS,** including the `__Host-` session cookie.
- **The whole app against real Firebase** (the live run of L9).
- **Streamlit reading the session cookie, and its sign-in link** (U2 and U4) **in production.** Locally the check below passed on 2026-12-17 in headless Chrome 158, driven by a scratch script (`docs/browser_test_plan.md`, section 6, W-1), after two fixes: the dev form's CSP now lets its redirect reach the frontend, and the sign-in and sign-out links open in the same tab. No other browser has been tried, and a person has not repeated the check.
- **The production cookie behind one host.** The frontend now reads `__Host-findback_session` when `FINDBACK_ENV=prod` (Phase 11), but no deployment exists yet to check it in a browser (D7).

## Manual browser check for U2 and U4 (local emulators)

Needs no Google account, no real Firebase and no new tool. Follow `docs/demo.md` to start the emulators, the backend and the frontend, then use one ordinary browser window:

1. Open `http://localhost:8501` (not `127.0.0.1`). The sidebar says "Browsing as a guest".
2. **U4:** select "Sign in (local demo)". The browser must leave Streamlit for `http://localhost:8000/api/v1/auth/dev/login` in the same tab, show the form, and after "Sign in" come back to `http://localhost:8501/`.
3. **U2:** the sidebar must now say "Signed in as" with the chosen name. Open "Diagnostics": all statuses show and Firestore is "Reachable". This proves the Streamlit server received the HttpOnly cookie and sent it on as a bearer token.
4. In the browser's developer tools, Application > Cookies > `http://localhost:8501`: `findback_session` is listed with HttpOnly and SameSite=Lax, and without Secure (local http only).
5. Select "Sign out". The page goes on by itself and the sidebar returns to "Browsing as a guest", and the cookie is gone.
6. Write down the date, browser and version, and the result of each step. Do not copy the cookie's value anywhere.

A pass settles U2 and U4 for local development only. The production `__Host-` cookie over HTTPS behind one host stays unverified until a deployment exists.
- **Heavy simultaneous use of real Firestore.** L8 was one run with five attempts.

## Known limit of cleanup

After a failure, L8 and L9 wait 15 seconds before cleaning up, because a write that timed out may still arrive. A write that arrives even later than the cleanup would be missed. One harmless record could then remain although the ledger calls it clean. Its ID stays in the ledger file.

## Running the checks

Every live run needs explicit approval first. Run one check at a time, stop at the first failure, and do not repeat a run without finding the cause.

Before a run:

- Use a computer you trust, and keep the service-account key and the environment file outside the repository.
- Synchronise the computer's clock. Token checks allow no difference.
- Make sure no emulator or proxy settings are active. The suite refuses to start otherwise.

| Variable | Purpose |
|---|---|
| `FINDBACK_LIVE_6B=1` | Opts in to the live suite |
| `FINDBACK_LIVE_CONFIRM_PROJECT` | Repeats the verification project's ID |
| `FINDBACK_LIVE_ENV_FILE` | Path of the environment file |
| `FINDBACK_LIVE_ALLOW_READS=1` | Also allows L1 |
| `FINDBACK_LIVE_ALLOW_WRITES=1` | Also allows L2 to L5, L8 and L9 |
| `FINDBACK_LIVE_LEDGER_DIR` | An existing folder for the ledgers, outside the repository |

Without the two `ALLOW` variables, only L6 and L7 can run. Name the test you want, with `-x` to stop at the first failure:

```powershell
python -m uv run --no-sync python -m pytest -x "tests_live/<file>.py::<test>"
```

If a run is interrupted, its ledger still lists what may be left. With the same variables set, finish the cleanup with:

```powershell
python -m uv run --no-sync python -m tests_live._cleanup
```

When Phase 6B is finished and every ledger is clean, delete the service-account key.

# Known issues

Limitations that are known and accepted for now, with where they come from. Each
entry says whether it matches the original FindBack (parity) or is new.

## Data

### Deleting an item leaves its claims and chats (parity, D4)
`DELETE /items/{id}` removes the item and its private secret in one transaction.
Claims on the item and chats opened for them stay, exactly as in the original
`deleteItemPost`. Their `itemTitle` copy still shows the title. Marking such a chat
returned closes the chat and skips the missing item.

### Unreadable stored documents (new, decision P4-6)
A stored document with a missing required field, a wrong type or an unknown enum
value cannot be read. Lists skip it and a single read treats it as missing (404).
Business documents are not repaired or deleted automatically. A create-only write
that meets such a document still fails, so for claims this is reported as
`claim_exists`. Idempotency records are the one exception (see below).

### Damaged idempotency records are overwritten (new, Phase 4 hardening L1)
An idempotency record that exists but cannot be read (missing fields, wrong types)
is treated like an expired record: the request runs normally and its result
overwrites the damaged record in the same transaction. A damaged record therefore
cannot block its key forever. A readable record still refuses the same key with a
different body, user or operation (`idempotency_key_reused`).

### Status changes are partial updates; `PUT` is a full replace (Phase 4 hardening L2)
Deciding a claim, blocking or closing a chat and marking an item returned update
only the fields they change (`status`, `updatedAt`, `blockedBy`), so other stored
fields are kept. Replacing an item with `PUT /items/{id}` still writes the whole
document, as the original `updateItemPost` did with `batch.set`; fields the item
contract does not know are dropped by that request.

### Idempotency records keep personal data for a while (Phase 4 hardening L3)
A replay record stores the full response of the request it protects. For sending a
message this includes the message text; for submitting a claim it includes the
claimant's answers. The record stays in Firestore until its key is reused after
expiry, or until a Firestore TTL policy on `expiresAt` deletes it. That TTL policy
is a deployment task and is not configured yet. No retention period or automatic
cleanup is defined. `docs/privacy.md` (section 6, question Q1) lists this as undecided.

### A secret owned by another user is not deleted (parity)
When an item is deleted, its secret is deleted only if it belongs to the same owner.
The app never writes such a secret; the original likewise ignored a failed delete.

### Idempotency records are cleaned up lazily (architecture section 7.4)
Records are ignored after 24 hours and overwritten when their key is used again.
They are not deleted. A Firestore TTL policy on `expiresAt` is a deployment task. Since
2026-12-17, `expiresAt` is stored as a Firestore timestamp. Before that it was a number of
milliseconds, which a TTL policy ignores, so the policy would never have deleted anything.
Records written in the older form are still read, but a TTL policy will not remove them.

### Account deletion: what it does not cover (amendment AD1, 2026-12-18)
- **Not one transaction.** Firestore commits at most 500 writes at once, so the deletion
  is a series of batches. Every step can be repeated: if one fails (`503`), the user is
  already signed out, signs in again and repeats it.
- **A request already running** when the sessions are revoked can still finish its write
  after the sweep (for example a post sent from another tab in the same second). That post
  would keep the old ID. Repeating the deletion removes it.
- **Claims waiting on the deleted user's posts stay `pending`**, now with
  `finderUid: "deleted-account"`, as after deleting a single item (D4). No one can decide
  them any more.
- **Notifications to other people** about the user's activity stay. They hold the item
  title and IDs, never the user's name.
- **Used logout tickets (`authTickets`)** are kept: they hold a hashed ticket ID, the user
  ID and an expiry, and stop working after 60 seconds. A TTL policy removes them (Q1).
- **Backups and logs** outside Firestore (for example a future deployment's backups) are
  not touched. Their retention is a deployment decision (Q1/B6).

## Behaviour

### How signed-in requests are authenticated (decision P5-1, replaced in Phase 6)
The API authenticates every signed-in route with an `ActorVerifier`. Since Phase 6
the default, in every environment, is the Firebase session verifier (P6-3): each
bearer token is checked by firebase-admin with `check_revoked=True`, then by the
backend's own `exp`, `iat`, `auth_time` and `sub` checks. Raw Firebase ID tokens are
also accepted in `test` only, against the emulator. `RejectAllVerifier`, the Phase 5
default, is now used only in tests, as are the test-only verifier in
`tests/fakes/actors.py` and the fakes in `tests/fakes/`; none of them is part of the
application. Sessions come from Google sign-in (prod) or the dev login (dev/test,
emulator only). Public routes (`GET /health`, `GET /ready`, `GET /items`,
`GET /items/{id}`, the sign-in routes and `GET /auth/logout/complete`) work without
sign-in. Limitations of the sign-in are listed under "Authentication" below.

### Authentication is checked before the request body (new, decision P5-4)
FastAPI 0.166 decodes a JSON body before it runs dependencies, so a plain sign-in
dependency would answer malformed JSON with 422 before 401. Every router uses
`ApiRoute`, which authenticates first for routes that need a signed-in user. The
order is therefore 401, then 422 (body or query validation), then the service's own
refusals. Validation errors are sent as `422 validation_failed` without any detail
or echoed input.

### No server runner is installed (decision P5-9)
`uvicorn` is not a dependency yet, so the API runs only inside tests
(`TestClient`). Running it by hand needs a separate dependency approval.

### Requests run in a bounded thread pool (new)
Service calls are synchronous, so FastAPI runs each one in its worker thread pool
(40 threads by default). With one worker process, at most that many requests wait
on Firestore at once; further requests queue. This fits the single-worker setup of
section 7.3.

### A Firestore outage makes requests wait before they fail (new, Phase 5 audit)
Service calls keep the Firestore SDK's default retries. While Firestore is
unreachable, a request is retried (`ServiceUnavailable`, `DeadlineExceeded` and
similar) until the SDK's deadline for that call runs out. In the installed client that is
about 60 s for starting or committing a transaction and about 300 s for document
reads and queries; a request that makes several such calls can wait longer than
one deadline. Only then does it answer
`503 temporarily_unavailable` with `Retry-After: 1` (a `RetryError` whose last
error is one of those transient errors; any other `RetryError` stays `500`).
During an outage each waiting request holds one of the worker threads above, so
the API can stop answering until Firestore is back. `GET /ready` is the exception:
it tries once with a 2 s deadline and answers 503 at once. Shorter deadlines for
service calls would change Phase 4 behaviour and are left for an approved change.

### AI is off by default, and the approved local model is small (Phase 8.1 to 8.6, 2026-12-17)
The AI code is complete and tested offline. Gemini is connected since Phase 8.6 (SDK
`google-genai` 3.9.0 installed) but stays off while `FINDBACK_GEMINI_API_KEY` is empty.
Ollama is connected since 2026-12-17 but stays off until a local model is named
(`docs/local_setup.md`). With the approved `qwen2.5:1.5b`, smart search, ownership
questions, the scam check and AI matching run locally. The model is small: asked to rank a
whole list (the earlier design) it missed true matches and listed many wrong ones.
Matching now uses it only to rate one pair at a time (the hybrid, architecture H1), which
measured far better on synthetic sets (`docs/matching_evaluation.md`), but it can still
rate an unrelated object of the same colour as likely, and real posts were not measured.
"Compare details (no AI)" is offered next to it.

The approved photo model `qwen3-vl:2b-instruct` (optional, `-OllamaVisionModel`) answers
the photo check and "Suggest details from the photo" locally. Its suggestions were good on
ten test photos, but **its privacy check called all three photos with people safe**,
including a clear face (`docs/vision_evaluation.md`). Even with it, the items below still
hold: the user's review is the real protection, and whether it recognises IDs or bank
cards is not measured. Its suggestions named the person in the photo three times out of
three ("Hiker with backpack"); a prompt rule did not stop that, so since 2026-12-18 the
server leaves the title or description empty when it mentions a person and says so
(`withheldFields`). The filter is a word list, so an unusual word for a person can still
pass.

With no AI switched on:
- `POST /photos/check` always answers `unavailable`. IDs and bank cards are not blocked
  automatically: the user's own review is the only protection. The regions suggested by
  OpenCV are advice. They miss faces seen from the side, small or blurred codes and cards
  without clear edges, and they can mark harmless objects. No release to real users before
  a local AI is connected and tested with real photos.
- Search uses the keyword parser, ownership questions are the static ones, and the scam
  check uses fixed word patterns (English and French). They can miss a scam and can mark an
  innocent message, and "nothing found" never means "safe".
- `POST /photos/describe` and `POST /items/{id}/matches` (with candidates) answer 503.
  `GET /items/{id}/matches/simple` always works without AI.

Only `qwen2.5:1.5b` has been asked (live, loopback, 2026-12-17); no other model, and no
cloud model, had answered a FindBack prompt until 2026-12-18 (see `docs/vision_evaluation.md` and below).

When Gemini is active, it answers only requests the user agreed to: matching, photo
descriptions (of the approved, blurred thumbnail), search and, since 2026-12-23, ownership
questions and the scam check. The automatic photo check and everything without consent stay
local-only, so they keep the fallbacks above unless a local model is switched on. The default model name
(`gemini-3.5-flash-lite`, from the original) is in Google's model list (checked 2026-12-23); set
`FINDBACK_GEMINI_MODEL` when Google retires it. The real Gemini answered one smart search
correctly that day, so the `v1` API accepts that request and its schema. The first photo
suggestion got a server error from Google (500, 502 or 503; the log did not say which, it does
now); later ones worked, as the owner reported. Whether the matching, ownership and scam requests
are accepted is still unverified.

Gemini stays off, with a warning, if the environment sets any SDK variable that could
redirect it or change its trust (for example `SSL_CERT_FILE`, `GOOGLE_GEMINI_BASE_URL` or
`GOOGLE_GENAI_HTTP_CLIENT`; the full list is in architecture section 8.1). It also ignores
proxy variables (`HTTPS_PROXY`), so on a network that needs a proxy it cannot reach Google.

Since `httpx2` is installed (a dependency of the SDK), Starlette's `TestClient` uses it
instead of `httpx`; the backend tests type its responses as `httpx2.Response`. The app's
own HTTP code (Ollama, Google sign-in, the Streamlit client) still uses `httpx` 0.28.1.

### Object detection is optional and its model is not in the repository (amendment Y1)
Local object detection (architecture section 8.6) runs the approved YOLOX-S ONNX model
(V0, 2026-12-17) through OpenCV DNN, loaded only when `-DetectorModel` names the file and
its SHA-256 matches the pinned value. The model is never downloaded at startup and never
committed; `scripts/fetch_detector_model.py` fetches it on request. Without the file,
or with a file whose checksum differs (checked live on 2026-12-18 with a corrupted copy),
detection is `unavailable`, the photo check still answers, and the backend logs only that
the checksum does not match. These limits apply when it runs:
- On 70 crowded COCO photos it found 49% of the labelled objects, and 36% of what it reported
  was wrong or repeated (`docs/model_card.md`, section 6c). Real item photos were not measured.
- Its 80 COCO classes miss many belongings: keys, wallets, ID cards, earbuds, glasses,
  chargers and jewellery, and every piece of clothing except ties.
- It does not detect IDs or bank cards, so it does not remove the need for the user's review.
- A detection never shows who owns an object, and it is not proof of a match.
- Confidence scores are not calibrated probabilities.

### AI limits are simple, in-memory counts (Phase 8)
- A restart resets the per-minute limits and the daily Gemini cap. Several workers would
  each count on their own.
- Signed-out users are counted by the address that connects to the backend. All of them
  share 5 requests per minute and 60 in 24 hours when they come through one proxy or the
  Streamlit server, as in the deployed container. Signing in gives each user their own limit.
  Forwarded headers are ignored on purpose, because anyone can send them.
- Uvicorn trusts forwarded headers from local proxies by default. It must be started with
  `--no-proxy-headers`, or the address limit can be bypassed.
- The daily cap is shared. One group of users can use it up, after which consented
  matching falls back to local AI and consented searches to the keyword parser. One
  consented match check can use up to 5 cloud calls (one per candidate).
- A request that uses its second provider can take up to twice 25 s.

### An AI can still be fooled (Phase 8)
Escaping keeps user text from leaving its place in a prompt, but a model can still be
influenced by what it reads. A match shows no AI text: its explanation is the server's
comparison, and the AI only gives a number from 0 to 10 that decides whether a candidate
is shown. A post written to sway that number could still be listed, but only if the
comparison already relates it.
A "safe" scam check is no guarantee, and photo checks can miss things.

### Ollama must not use its own cloud (Phase 8)
A local Ollama can forward some models to a remote server. The provider refuses models
whose name ends in `cloud` and answers marked as remote, but a renamed copy of such a model
would be noticed only after the data was sent. Turn Ollama's cloud features off before it
is connected.

### Photo uploads can use a lot of memory (Phase 7, reduced in Phase 8)
A photo is held in memory (up to 10 MB) while it is read, while it waits for one of the
two image jobs, and during its AI check. `POST /photos/check` is now limited per user;
`POST /photos/redact` is not.

### Colour profiles are dropped (new, Phase 7)
Photos are treated as sRGB and their colour profile is removed with the other metadata, so
wide-gamut phone photos can look slightly less saturated.

### An approval can be used more than once (new, Phase 7)
Approval tokens are stateless (architecture section 8.4): for 30 minutes the same user
can use one for several items, always with exactly the approved thumbnail.

### Heavy contention can fail a request without writing (new)
Firestore retries a transaction that loses a lock conflict at commit. If many
identical or conflicting requests race, a request can run out of retries; it then
fails with `TransactionContentionError` and writes nothing. A conflict reported
while the transaction is still reading is also reported as
`TransactionContentionError`, after the transaction is rolled back. No other error
is ever reported as contention. Retrying with the same idempotency key is safe: it
replays the result of the request that succeeded, or writes once. Phase 5 maps this
error to a retryable HTTP status.

### Message polling: cursor, overlap and their limits (new, Phase 4 hardening M3 and review)
Messages are ordered by `createdAt`, then by message ID.

**Request.** `after` is the cursor `"<createdAt>:<messageId>"`: milliseconds with no
sign or leading zeros (at most 16 digits), then a valid document ID; only the first
`:` separates the two. An invalid cursor is refused (`messages.read.cursor`), as is
a `limit` outside 1-200 (`messages.read.page_bounds`).

**Response.** `messages` (oldest first), `nextCursor` and `overlapTruncated`. The
overlap and the forward page are read in one read-only transaction, so they come
from the same consistent snapshot.

**Client contract.**
- Send the previous response's `nextCursor` as `after`.
- Merge messages by `id` and drop duplicates; responses repeat messages on purpose.
- If `overlapTruncated` is true, reload the chat from the start: page forward from no
  cursor with `nextCursor` until a response returns the same `nextCursor` it was
  sent.

**Why an overlap.** `createdAt` is taken before the transaction commits, so a
message can become visible after a newer one and land behind the client's cursor.
A cursor alone never returns it. Two rules handle this:
- **Send commit window.** A send whose commit would start more than 10 s after its
  `createdAt` is refused as contention and writes nothing; the client retries with
  the same key. Elapsed time is measured on a monotonic clock, so wall-clock
  adjustments cannot stretch or shrink the window. The deadline is fixed before the
  transaction, so SDK retries never extend it.
- **Re-poll overlap.** With `after`, the response starts with the newest 200
  documents (a fixed server cap, whatever `limit` the client asked for) from the
  30 s before the cursor. Newest first matters: late commits land just behind the
  cursor. If the window holds more than 200 documents, `overlapTruncated` is true,
  so a truncated overlap is never presented as complete. Unreadable documents count
  toward the 200, so the flag can be set conservatively.

**`nextCursor`.** It is the position after the last document the server examined,
readable or not; unreadable documents are never returned, but they cannot stall a
client. When nothing new was examined it equals `after`. It is null only when no
cursor was sent and nothing was examined. Documents whose `createdAt` is not a
number from 0 to 9,999,999,999,999,999 (missing, null, text, negative, too large,
NaN) are never examined: they cannot be messages, and messages with a negative or
larger `createdAt` are therefore no longer listed. A whole-number float
`createdAt` such as `3000.0` is unreadable but still moves the cursor. A fractional
one (`1500.5`) has no cursor position: the page then reads up to 200 more documents
to find one that has, so it cannot stall a client unless more than 200 such documents
follow each other. This app never writes either kind.

**Remaining limits.**
- **Commit time is not bounded.** The 20 s between the 30 s overlap and the 10 s
  window must cover the commit call plus the clock difference between the servers
  that stamped two messages. The Firestore SDK (2.34.2) passes no timeout to the
  commit call; the generated client's defaults allow 60 s per attempt and retry
  `ResourceExhausted` and `ServiceUnavailable` for up to 60 s. Changing that would
  mean overriding the private `Transaction._commit`, which was not done. A commit
  that becomes visible more than about 20 s after the window check can be missed for
  good by a client that never reloads.
- **Clock differences.** A server whose clock runs about 20 s or more behind another
  stamps messages that can land behind other clients' cursors, beyond the overlap.
  With one backend process (section "Rate limiting is per process"), there is no
  such difference today; several workers would need synchronised clocks.
- **Wall-clock steps.** `createdAt` stays wall-clock time. If the server's clock is
  stepped backwards by more than the margin, the messages it stamps can land behind
  cursors in the same way.
- **Reload cost.** A truncated overlap means more than 200 messages in 30 s. A
  reload re-reads the whole chat, and while traffic stays that high, every poll is
  truncated again.
- **Response size and cost.** A response can hold up to 200 + `limit` (at most 400)
  messages, most already known to the client, and every poll with a cursor reads
  those overlap documents again.
- Reading from a single snapshot means a message that commits during the request is
  delivered by the next poll, not this one.
### Listing your own data has no limit (parity, Phase 4 hardening L4)
Listing your own items, your claims (as claimant or finder) and your chats returns
every matching document, as in the original. A user with very many documents makes
each such request read all of them, which costs Firestore reads and response time.
No paging or rate limit is added in Phase 4; this is left for an approved later
change.

### The server's access log shows request paths (Phase 13, A5; query strings fixed 2026-12-17)
uvicorn writes an access log line for every request by default, and
`scripts/run_backend.ps1` keeps it on. Until 2026-12-17 the line held the query string,
so it showed the logout ticket of `GET /auth/logout/complete?ticket=...` and Google's
`code` and `state` on the sign-in callback. `create_app` now adds a filter to the
`uvicorn.access` logger that cuts every query string (`src/findback_backend/api/access_log.py`,
`tests/backend/api/test_access_log.py`). The line still holds the client address and the
path, so item, claim and chat IDs appear in it; in the local demo it goes only to the
console. Turning the access log off is still possible with uvicorn's `--no-access-log`.

### Rate limiting is per process (architecture section 7.3)
The backend runs as one worker until a shared rate limiter comes with the
deployment decision (D7). This applies to the AI limits and to the per-user write limit
(60 writes a minute, security RL-5, added 2026-12-17): the counts are lost on restart, and
several workers would each keep their own.

### Sign-in has no rate limit of its own (security RL-5, 2026-12-17)
Writes are limited per signed-in user, but the Google sign-in routes and the dev-only login
are not. Before sign-in there is no user to count by, and the backend sees the Streamlit
server as the address of every visitor, so a per-address limit would put everyone in one
bucket. Logout and marking notifications read are never limited, on purpose.

### Detection quality is unmeasured (architecture section 8.6, V6)
The evaluation tool (`findback_backend.tools.evaluate_detector`) and the model card
(`docs/model_card.md`) exist, and the approved YOLOX-S model runs locally (V0, 2026-12-17),
but no labelled photos exist (B2), so every evaluation result in the card reads "Not
measured". A compatibility check on ten public-domain photos (model card, section 6a)
showed correct hints for phones, a backpack and umbrellas and wrong ones for headphones
and a painting; it is not an evaluation.

### "Use detected category" appears only when it would change something
The report form is a Streamlit form, so choosing a category does not rerun the page. The
button is offered after the photo is approved, when the detected category differs from the
category the form had at that moment. With the default category (Electronics) and a
detected phone, no button appears because nothing would change.

## Authentication (Phase 6)

### Whether the account emails arrive is not checked (2026-12-25)
Registration, sign-in, wrong passwords and password recovery work against the Auth emulator.
Registration and sign-in also worked with a real Firebase project, but with made-up addresses, so
nobody has seen a verification or recovery email from it yet. The address does not have to be
verified before posting. Firebase's own page, in its default design, asks for the new password.

### The production sign-in path is not fully verified (architecture A5)
Phase 6A ran on the Auth emulator, with Google faked. Phase 6B-1 then checked parts of
the path against real Google and a separate Firebase verification project: live checks
L1 to L8 passed on 2026-12-13. L9, the whole app in `prod` mode, has passed offline
only. No real user has ever signed in through Google in a browser; that is Phase 6B-2,
which has not started. Until it passes, the production sign-in counts as unverified.
What each check proves, and what is still open, is in `docs/live_verification.md`.

### The Auth emulator checks neither signatures nor expiry (new)
In emulator mode, firebase-admin accepts a session cookie's claims without checking
its signature or expiry. The backend's own `exp` and `auth_time` checks cover expiry
there, but a forged cookie naming another existing user is accepted on the emulator.
This never applies in production, where firebase-admin checks the RS256 signature;
that check is proven offline, in production mode with a test key
(`tests/unit/auth/test_prod_cookie_signature.py`). That test replaces three private
SDK functions and may need updating after a firebase-admin or google-auth upgrade.
The emulator also accepts any fake Google token in `signInWithIdp`.

### A session created in the same second as a logout survives it (new)
Firebase records a revocation (`validSince`) in whole seconds. A session created in
the same second as `revoke_refresh_tokens` is still accepted afterwards. The tests
wait for the next second before logging out.

### Every signed-in request calls Firebase (architecture A3)
`check_revoked=True` means one Auth API call per signed-in request, which adds
latency and cost.

### Fetching signing certificates (new)
- Session cookies: firebase-admin fetches Google's public certificates itself, with
  google-auth's default timeout of 120 s; the 10 s `httpTimeout` does not apply to
  it. The certificates are cached, and an outage answers 503, not 401, but a cold
  fetch can hold a worker thread.
- Google sign-in: the backend fetches Google's certificates with a 10 s timeout and
  no cache (D7-2), so every sign-in fetches them.

### Production needs Application Default Credentials (deployment)
firebase-admin loads Application Default Credentials on the first request. Without
them, every request with a bearer token answers `503 temporarily_unavailable`.

### Logout tickets (new, Phase 6 step 8)
- A lost write acknowledgement looks like reuse: if Firestore stores the
  `authTickets` record but the reply is lost, the same ticket is then refused with
  `?signout=failed`. The session is already revoked, so only clearing that browser's
  cookie fails.
- A lost ticket leaves a dead cookie: if Streamlit loses the ticket, the revoked
  cookie stays in the browser until the next sign-in replaces it. Every API call
  already refuses it, and a second logout answers 401.
- A ticket stays usable for its 60 s even after the user signs in again; it only
  clears a cookie.
- `authTickets` records are never deleted by the app. A Firestore TTL policy on
  `expiresAt` is a deployment task; the emulator does not apply TTL policies.

### Logout without a `Referer` (architecture section 5.3)
`GET /auth/logout/complete` checks `Origin`/`Referer` only when present. A page that
hides its `Referer` could send a victim's browser there with the attacker's own fresh
ticket. That clears the session cookie in that browser; nothing is exposed and no
other session is revoked.

### The dev signing key changes on restart (P6-4)
In dev and test, without `FINDBACK_TOKEN_SIGNING_KEY`, a random key is made per
process. A restart therefore breaks a sign-in in progress or an unused logout ticket.

### The dev login page allows inline styles (Phase 6 step 6)
Its Content-Security-Policy allows `style-src 'unsafe-inline'` for its small built-in
stylesheet. Scripts are not allowed at all. The page exists only in dev and test.

### Streamlit questions U2 and U4: checked locally in Chrome only (D9-3, 2026-12-17)
On 2026-12-17 the local check in `docs/live_verification.md` was run in headless Chrome
158 against the emulators (`docs/browser_test_plan.md`, section 6, W-1). Streamlit read
the HttpOnly cookie (U2), and sign-in and sign-out navigate in the same tab (U4). The
run found two defects, both now fixed: the dev form's CSP blocked the redirect back to
Streamlit, and `st.link_button` opened a new tab, leaving the first tab stale. No
automated browser test is in the repository (decision, Phase 11: no Playwright, no new
dependency): the frontend tests replace `session.session_token`. Still unchecked: other
browsers, a person repeating the check, and the production `__Host-` cookie over HTTPS
(no deployment, D7).

### The redesigned pages: AppTest plus one automated Chrome run (Batch 6, 2026-12-17)
The design system v2 (`src/findback_frontend/ui/theme.py`,
`src/findback_frontend/ui/components.py`), the grouped navigation, the
breadcrumbs, timelines, status pills and the photo viewer with detection outlines are
covered by Streamlit's AppTest (`tests/frontend/test_redesign.py` and the page tests).
AppTest renders the element tree, not CSS: layout, colours, the responsive breakpoints and
`prefers-reduced-motion`. One run in headless Chrome 158 covered them at five widths,
200 % zoom, keyboard only and reduced motion. It found and fixed seven layout defects
(`docs/browser_test_plan.md`, section 6). Firefox, Safari, real phones and screen
readers have not been tried, and Streamlit's page links do not set `aria-current`.
Streamlit's internal
`data-testid` and `st-key-*` class names, which some rules target, may change between
Streamlit releases.

### Production needs the backend and Streamlit on one host (Phase 11)
The production session cookie is `__Host-findback_session`: the browser keeps it only
if it is `Secure`, has `Path=/` and no `Domain`, and sends it back only to the exact
host that set it. The backend sets it and Streamlit must read it, so in production both
must be served from **one host name over HTTPS**, for example a reverse proxy that sends
`/api/v1/...` to FastAPI and everything else to Streamlit. On two host names (such as
`api.example.edu` and `app.example.edu`) Streamlit never sees the cookie and nobody stays
signed in. The container of `docs/deployment.md` is built this way with nginx. Locally the same rule is why the
demo must be opened on `localhost` and not `127.0.0.1` (`docs/demo.md`).

### The frontend's cookie name follows `FINDBACK_ENV` (fixed in Phase 11)
Until Phase 11 the frontend always read `findback_session`, so a production frontend
would never have found the `__Host-` cookie. Both sides now take the names from
`findback_contracts.auth`, and the frontend reads `FINDBACK_ENV` (dev by default): it
reads exactly one name, never both, because a cookie without the prefix could have been
set by another host. With `FINDBACK_ENV=prod`, `FINDBACK_API_URL` must use `https`. The
frontend and backend must therefore be started with the same `FINDBACK_ENV`.

### Development-only links are hidden in production (fixed in Phase 10 parity, R6)
Until R6 the "Sign in (local demo)" button and the Diagnostics link appeared in every
environment. With `FINDBACK_ENV=prod` the frontend now shows "Sign in" and "Create an account"
(`/auth/login` and `/auth/register`) wherever it offered the local sign-in, and the
Diagnostics page is not registered at all. This only tidies the interface: the backend
still refuses both dev routes on its own (404 in prod). The production Google sign-in
itself is still unverified (6B-2). The Privacy page's "Current limitations" note
describes the local emulator demonstration only outside production.

### The keyword parser adds a colour filter (parity)
A smart search such as "red keys" sets the colour filter to red, as the original app's
`searchFilter.ts` does. Items recorded in another colour are then left out, even when
the word "keys" matches. The page has no colour control, so the search caption names the
filter and says how to remove it: change the search text or clear the filters.

### Cloud consent for smart search covers one search (R3)
"Allow cloud AI help for this search" is unticked again as soon as a smart search has
been sent, whether it succeeded, was refused or failed, so a later search stays on the
server unless the user ticks the box again. With no cloud AI configured, a consented
search is still read by the keyword parser on the server.

### `FINDBACK_API_URL` is not a backend setting
The frontend reads `FINDBACK_API_URL` (default `http://localhost:8000`) from the process
environment only. `.env.example` lists it as a comment: the backend refuses unknown
`FINDBACK_` variables in `.env`, so an active line there would stop the backend starting
(guarded by `tests/backend/unit/test_settings.py`).

### Photo descriptions fill only empty fields, and never the category (R4)
"Suggest details from the photo" sends only the approved, blurred thumbnail and its
approval token to `/photos/describe`. The original replaced every field; FindBack-Python
fills only the title, colour and description boxes that are still empty, and says which
fields it kept. The category control always has a value, so a deliberate choice cannot
be told from the default: the suggested category is shown, never applied. Without an AI
provider the server answers 503 and the page asks the user to fill the fields in.

### The blur-area preview is drawn by the browser (R5, decision D2)
The user draws blur areas on the photo with a mouse or a finger. The live preview is the photo
with the areas blurred by CSS (`backdrop-filter`) in the browser: the frontend may not
import Pillow (import-boundary test), and no preview image is ever made, kept in the
session or saved. Only coordinates are kept in the session. A browser without
`backdrop-filter` shows the areas shaded instead of blurred. The published thumbnail is
always blurred by the server (`/photos/redact`), never by this preview.

### Diagnostics are labels only, and "available" is not a live test (D9, Phase 11)
`GET /diagnostics` exists only in dev and test and needs sign-in. It reports Firestore
reachable or unreachable (one short read, as `/ready`), each AI provider as off,
available or unavailable, and object detection as available or unavailable. It never
calls an AI provider or runs detection, so "available" means configured and built, not
that the provider answered. It returns no key, project ID, host, model name, environment
value or error message, and logs only an exception's type. Each call costs one Firestore
read; it is not rate limited.

Detection is reported from the detector the app built at startup (fixed 2026-12-18,
owner decision D13). Before, each call built a new one, re-reading and re-hashing the
36 MB model (about 320 ms per call; now about 20 ms measured live). The status therefore
describes the running detector: if the model file is replaced while the backend runs,
Diagnostics and the photo check both keep using the startup state until a restart.

## Tooling

### A plain `pytest` run includes the hour-long live rehearsal (Phase 8.8)
`tests/architecture/test_live_rehearsal.py` rehearses the live checks offline against a
local stand-in (no network). It takes about 55 minutes and lives under `tests/`, so a
plain `pytest` collects it. For everyday runs, exclude it:
`pytest --ignore=tests/architecture/test_live_rehearsal.py`. It was not changed or skipped
in Phase 8.8: making it opt-in would change which tests run by default and needs a
decision.

### Java version
The architecture documents Java 21 for the emulators. This computer has Java 23,
which the Firestore emulator v1.19.8 (firebase-tools 14.4.0) runs on without
problems in the Phase 4 tests.

### The emulator can outlive `firebase emulators:exec` on Windows
When `emulators:exec` shuts down, the Firestore emulator's Java process can keep
running and hold port 8080, so the next run fails with "port taken". Stop that
`java.exe` process (its command line contains `cloud-firestore-emulator` and the
`demo-*` project) before the next run.

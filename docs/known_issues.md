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
is a deployment task and is not configured yet. How long such data may be kept must
be decided in a future privacy document; no retention period or automatic cleanup is
defined here.

### A secret owned by another user is not deleted (parity)
When an item is deleted, its secret is deleted only if it belongs to the same owner.
The app never writes such a secret; the original likewise ignored a failed delete.

### Idempotency records are cleaned up lazily (architecture section 7.4)
Records are ignored after 24 hours and overwritten when their key is used again.
They are not deleted. A Firestore TTL policy on `expiresAt` is a deployment task.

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

### No AI provider is connected yet (Phase 8.1 to 8.5)
The AI code is complete and tested with fakes, but the app makes no AI call: connecting
Ollama or Gemini needs separate approval. Until then:
- `POST /photos/check` always answers `unavailable`. IDs and bank cards are not blocked
  automatically: the user's own review is the only protection. The regions suggested by
  OpenCV are advice. They miss faces seen from the side, small or blurred codes and cards
  without clear edges, and they can mark harmless objects. No release to real users before
  a local AI is connected and tested with real photos.
- Search uses the keyword parser, ownership questions are the static ones, and the scam
  check returns a tip with `riskLevel: null`.
- `POST /photos/describe` and `POST /items/{id}/matches` (with candidates) answer 503.

No model was ever asked, so the quality of the prompts is unknown.

### AI limits are simple, in-memory counts (Phase 8)
- A restart resets the per-minute limits and the daily Gemini cap. Several workers would
  each count on their own.
- Signed-out users are counted by the address that connects to the backend. All of them
  share 5 requests per minute when they come through one proxy or the Streamlit server.
  Forwarded headers are ignored on purpose, because anyone can send them.
- Uvicorn trusts forwarded headers from local proxies by default. It must be started with
  `--no-proxy-headers`, or the address limit can be bypassed.
- The daily cap is shared. One group of users can use it up, after which matching falls
  back to local AI and consented searches to the keyword parser.
- A request that uses its second provider can take up to twice 25 s.

### An AI can still be fooled (Phase 8)
Escaping keeps user text from leaving its place in a prompt, but a model can still be
influenced by what it reads. The reasons shown with a match come from a model that read
other people's posts: clients must show them as plain text, never as advice from FindBack.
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

### Rate limiting is per process (architecture section 7.3)
The backend runs as one worker until a shared rate limiter comes with the
deployment decision (D7).

## Authentication (Phase 6)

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

### Streamlit questions U2 and U4 are open until Phase 10 (D9-3)
Whether Streamlit can read the HttpOnly session cookie (U2) and whether its link
button navigates correctly to the sign-in start URL (U4) need the frontend. The
backend half is proven: the `Set-Cookie` value works as a bearer token.

## Tooling

### Java version
The architecture documents Java 21 for the emulators. This computer has Java 23,
which the Firestore emulator v1.19.8 (firebase-tools 14.4.0) runs on without
problems in the Phase 4 tests.

### The emulator can outlive `firebase emulators:exec` on Windows
When `emulators:exec` shuts down, the Firestore emulator's Java process can keep
running and hold port 8080, so the next run fails with "port taken". Stop that
`java.exe` process (its command line contains `cloud-firestore-emulator` and the
`demo-*` project) before the next run.

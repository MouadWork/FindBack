# FindBack-Python: HTTP API reference

Reference for the FastAPI backend as implemented. First written for Phase 13 (item A6); updated
2026-12-23 for the final release. Everything here is read from the code; planned endpoints are
not listed.

`tests/architecture/test_api_docs.py` checks the route inventory in section 2 against the app's
registered routes in every environment. It checks the method, path, environments, sign-in,
rate limit, write limit, `Idempotency-Key` and success status.

Sources:
- the app: `src/findback_backend/main.py` (`create_app`)
- routers and environments: `src/findback_backend/api/registry.py` (`ROUTER_SPECS`)
- the routes: `src/findback_backend/api/routers/`
- the JSON shapes: `src/findback_contracts/`

## 1. Conventions

### 1.1 Base path, environments and format

- Every API route is under **`/api/v1`**.
- The environments are `dev`, `test`, `preview` and `prod` (`FINDBACK_ENV`). `preview` is a real
  Firebase project with the site on one computer only.
  - The Diagnostics router and the development login exist in `dev` and `test` only. In `preview`
    and `prod` they are not mounted, so their paths answer `404`.
  - The interactive documentation, `/api/docs` and `/api/openapi.json`, exists in `dev` and
    `test` only (`Settings.api_docs_enabled`).
- Bodies are JSON with **camelCase** field names, except two kinds of request: photo uploads
  (`multipart/form-data`) and the sign-in forms (`application/x-www-form-urlencoded`).
- A request body may not contain unknown fields (`extra="forbid"`): any unknown field gives
  `422 validation_failed`.
- Field lengths and list sizes are defined once in `src/findback_contracts/limits.py`.
- Times (`createdAt`, `updatedAt`) are milliseconds since the Unix epoch. Item `date` is
  `YYYY-MM-DD`.
- CORS is not configured, so browsers on other sites cannot call the API.

### 1.2 Headers

| Header | Direction | Rule |
|---|---|---|
| `Authorization: Bearer <token>` | Request | The only way to sign in to the API. The token is a Firebase session cookie value, at most 4,096 characters. In `test` only, a raw Firebase ID token is also accepted against the emulator. Cookies are never used for API authentication. |
| `X-FindBack-Client: streamlit` | Request | Required on every POST, PUT, PATCH or DELETE that carries `Authorization`; otherwise `403 client_header_required`. |
| `Origin`, `Referer` | Request | On POST, PUT, PATCH and DELETE, and on `GET /auth/logout/complete`, each one present must be on the allowlist (the frontend origin, and on the sign-in forms the backend's own); otherwise `403 origin_rejected`. `Origin: null` is refused. |
| `Idempotency-Key` | Request | Required on the routes marked "key" in section 2. A missing or invalid key gives `400 idempotency_key_required`. A key reused for a different request gives `422 idempotency_key_reused`. A retry with the same key and body within 24 hours gets the stored response. |
| `X-Request-ID` | Response | A new random ID for every response. Any ID the client sends is ignored. |
| `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, `Referrer-Policy: no-referrer` | Response | On every response. The sign-in pages relax the referrer policy so the browser sends its origin. |
| `Retry-After` | Response | On `429` and on `503 temporarily_unavailable`. |
| `WWW-Authenticate: Bearer` | Response | On `401`. |

### 1.3 Errors

Every error has the same body, with exactly three fields (`src/findback_contracts/errors.py`):

```json
{"code": "not_found", "message": "Not found.", "requestId": "…"}
```

- The message is fixed for each code. Input is never echoed, and internal rule IDs are never
  sent.
- An unexpected error is `500 internal_error`, with its details in the server log only.

| Status | Code | When |
|---|---|---|
| 400 | `invalid_request` | The request does not fit the stored data, or a `Content-Length` is malformed |
| 400 | `idempotency_key_required` | Missing or invalid `Idempotency-Key` on a route that needs one |
| 401 | `unauthenticated` | No valid bearer token on a signed-in route. Checked **before** the body is read. |
| 403 | `forbidden` | Signed in, but not allowed (for example, not the owner) |
| 403 | `origin_rejected` | An `Origin` or `Referer` not on the allowlist |
| 403 | `client_header_required` | A signed-in write without `X-FindBack-Client: streamlit` |
| 404 | `not_found` | Missing, **or private and the caller is not a member** (section 1.5) |
| 405 | `method_not_allowed` | The path exists, but not with this method |
| 409 | `invalid_state` | The resource's state does not allow this, such as deciding a claim twice |
| 409 | `claim_exists` | The caller has already claimed this item |
| 409 | `conflict` | The resource already exists |
| 409 | `consent_required` | A search in Arabic script without cloud consent |
| 413 | `payload_too_large` | The body is over the route's limit (section 1.4) |
| 422 | `validation_failed` | The body or the query does not match the contract |
| 422 | `idempotency_key_reused` | The key was used before for a different request |
| 422 | `invalid_image`, `photo_check_invalid`, `id_or_card_blocked`, `thumbnail_too_large`, `thumbnail_not_approved` | Photo pipeline refusals (section 3.7) |
| 429 | `rate_limited` | Over an AI rate limit or the write limit (section 1.4) |
| 500 | `internal_error` | An unexpected error |
| 503 | `temporarily_unavailable` | Firestore or Firebase Auth cannot answer, or transaction contention. Comes with `Retry-After`. |
| 503 | `oauth_unavailable` | Google sign-in is not configured |
| 503 | `matching_unavailable` | No AI provider could rank matches |
| — | `recent_login_required` | Defined in the contracts but **never sent** by any route. A sign-in older than 5 minutes redirects to `?signin=failed` instead (architecture D7-3). |

Mappings: `src/findback_backend/api/errors.py` (`BY_REASON`, `BY_CODE`, `BY_STATUS`). Tests:
`tests/backend/api/test_errors.py`.

### 1.4 Limits

- **Body size** (`src/findback_backend/api/middleware.py`, `BodyLimitMiddleware`):

  | Route | Limit |
  |---|---|
  | Default | 64 KB |
  | `POST /items`, `PUT /items/{item_id}` | 448 KB |
  | `POST /photos/describe` | 512 KB |
  | `POST /photos/check`, `POST /photos/redact` | 10 MB + 64 KB |

  The photo file itself may be at most 10 MB.
- **AI rate limits** (`src/findback_backend/api/rate_limit.py`): the routes marked "yes" in the
  rate-limit column of section 2 share one limit.
  - A signed-in user gets 10 requests a minute and 40 in any 24 hours, in total.
  - A signed-out caller gets 5 a minute and 60 in any 24 hours per network address. Forwarded
    headers are ignored, so visitors behind one proxy (or using the Streamlit app signed out)
    share this limit.
  - Over the limit: `429 rate_limited` with `Retry-After`.
  - Counts live in one process.
- **Cloud AI allowance:** at most `FINDBACK_GEMINI_DAILY_CAP` Gemini calls (default 200) per UTC
  day for all users together. When it is used up, the cloud answers are unavailable until the
  next day and `GET /ai/features` says so. If Google's server fails (500, 502, 503), the same
  request is sent up to twice more within 10 seconds; each try counts.
- **Sign-in attempts** (`src/findback_backend/api/routers/auth_email.py`, `EmailLimits`): 5 a
  minute per email address and form, and 60 a minute in total. Over it the page answers `429`.
  Firebase Authentication has its own limits on top.
- **Write limit** (same module, `limit_writes`): the routes marked "yes" in the write-limit
  column of section 2 share one limit of 60 requests a minute per signed-in user, counted
  apart from the AI limit. Over it: `429 rate_limited` with `Retry-After`. Logout and marking
  notifications read are never limited.
- **Lists:** `GET /items` returns at most the 100 newest items. `GET /chats/{chat_id}/messages`
  pages with `after` and `limit` (at most 200). Other lists return all of the caller's own
  records.

### 1.5 Privacy rules that shape the API

- Private resources (item secrets, claims, chats, messages, notifications) answer
  **`404 not_found`** to anyone who is not a member, so their existence is not revealed.
- Public item views never include the owner's account ID or private details.
- Display names never contain an email address.
- Photos: only a reviewed, approved thumbnail can be stored. Originals are never stored.
- AI: nothing goes to a cloud provider without `cloudConsent: true` on that one request. Private
  details, claim answers and original photos never go there at all. Chat messages go only for a
  scam check with that consent, with email addresses, links and long numbers removed first.

Details are in `docs/privacy.md` and `docs/security.md`.

## 2. Route inventory

Columns:
- **Env:** `all`, or `dev, test` for routes absent with a real project.
- **Access:** `public` (no sign-in needed) or `sign-in` (`401` without a valid bearer token).
- **Rate limit:** whether the AI rate limit applies.
- **Write limit:** whether the per-user write limit applies (section 1.4).
- **Key:** whether the route takes `Idempotency-Key`.
- **Success:** the status code of a successful answer.

<!-- route-inventory:start -->
| Method | Path | Env | Access | Rate limit | Write limit | Key | Success |
|---|---|---|---|---|---|---|---|
| GET | `/api/v1/health` | all | public | no | no | no | 200 |
| GET | `/api/v1/ready` | all | public | no | no | no | 200 |
| GET | `/api/v1/me` | all | sign-in | no | no | no | 200 |
| GET | `/api/v1/me/items` | all | sign-in | no | no | no | 200 |
| GET | `/api/v1/me/export` | all | sign-in | no | no | no | 200 |
| POST | `/api/v1/me/delete` | all | sign-in | no | yes | no | 200 |
| GET | `/api/v1/items` | all | public | no | no | no | 200 |
| POST | `/api/v1/items` | all | sign-in | no | yes | yes | 201 |
| GET | `/api/v1/items/{item_id}` | all | public | no | no | no | 200 |
| PUT | `/api/v1/items/{item_id}` | all | sign-in | no | yes | no | 200 |
| DELETE | `/api/v1/items/{item_id}` | all | sign-in | no | yes | no | 204 |
| GET | `/api/v1/items/{item_id}/secret` | all | sign-in | no | no | no | 200 |
| PUT | `/api/v1/items/{item_id}/secret` | all | sign-in | no | yes | no | 200 |
| POST | `/api/v1/items/{item_id}/claims` | all | sign-in | no | yes | yes | 201 |
| POST | `/api/v1/items/{item_id}/matches` | all | public | yes | no | no | 200 |
| GET | `/api/v1/items/{item_id}/matches/simple` | all | public | no | no | no | 200 |
| GET | `/api/v1/claims` | all | sign-in | no | no | no | 200 |
| GET | `/api/v1/claims/{claim_id}` | all | sign-in | no | no | no | 200 |
| POST | `/api/v1/claims/{claim_id}/decision` | all | sign-in | no | yes | yes | 200 |
| GET | `/api/v1/chats` | all | sign-in | no | no | no | 200 |
| GET | `/api/v1/chats/{chat_id}` | all | sign-in | no | no | no | 200 |
| GET | `/api/v1/chats/{chat_id}/messages` | all | sign-in | no | no | no | 200 |
| POST | `/api/v1/chats/{chat_id}/messages` | all | sign-in | no | yes | yes | 201 |
| POST | `/api/v1/chats/{chat_id}/scam-check` | all | sign-in | yes | no | no | 200 |
| POST | `/api/v1/chats/{chat_id}/block` | all | sign-in | no | yes | yes | 200 |
| POST | `/api/v1/chats/{chat_id}/return` | all | sign-in | no | yes | yes | 200 |
| GET | `/api/v1/notifications` | all | sign-in | no | no | no | 200 |
| GET | `/api/v1/notifications/unread-count` | all | sign-in | no | no | no | 200 |
| POST | `/api/v1/notifications/read-all` | all | sign-in | no | no | no | 200 |
| POST | `/api/v1/notifications/{notification_id}/read` | all | sign-in | no | no | no | 200 |
| POST | `/api/v1/photos/check` | all | sign-in | yes | no | no | 200 |
| POST | `/api/v1/photos/redact` | all | sign-in | no | yes | no | 200 |
| POST | `/api/v1/photos/describe` | all | sign-in | yes | no | no | 200 |
| POST | `/api/v1/search/intent` | all | public | yes | no | no | 200 |
| GET | `/api/v1/ai/features` | all | public | no | no | no | 200 |
| POST | `/api/v1/ai/ownership-questions` | all | sign-in | yes | no | no | 200 |
| POST | `/api/v1/reports` | all | sign-in | no | yes | yes | 201 |
| GET | `/api/v1/auth/login` | all | public | no | no | no | 200 |
| POST | `/api/v1/auth/login` | all | public | no | no | no | 303 |
| GET | `/api/v1/auth/register` | all | public | no | no | no | 200 |
| POST | `/api/v1/auth/register` | all | public | no | no | no | 303 |
| GET | `/api/v1/auth/reset` | all | public | no | no | no | 200 |
| POST | `/api/v1/auth/reset` | all | public | no | no | no | 200 |
| GET | `/api/v1/auth/google/start` | all | public | no | no | no | 303 |
| GET | `/api/v1/auth/google/callback` | all | public | no | no | no | 303 |
| POST | `/api/v1/auth/logout` | all | sign-in | no | no | no | 200 |
| GET | `/api/v1/auth/logout/complete` | all | public | no | no | no | 303 |
| GET | `/api/v1/auth/dev/login` | dev, test | public | no | no | no | 200 |
| POST | `/api/v1/auth/dev/login` | dev, test | public | no | no | no | 303 |
| GET | `/api/v1/diagnostics` | dev, test | sign-in | no | no | no | 200 |
<!-- route-inventory:end -->

That is 50 routes in `dev` and `test`, and 47 in `prod`.

## 3. Routes in detail

The error lists below name the route-specific errors only. The common errors of section 1.3
apply everywhere:
- `401` on signed-in routes
- `403 origin_rejected` and `403 client_header_required` on writes
- `413`, `422 validation_failed` and `503 temporarily_unavailable`

### 3.1 Operations

| Route | Request | Response | Notes |
|---|---|---|---|
| `GET /health` | — | `{"status": "ok"}` | Liveness. Reveals no configuration. |
| `GET /ready` | — | `{"status": "ok"}` | One short Firestore read. `503 temporarily_unavailable` if it fails. |

### 3.2 The signed-in user

| Route | Response | Notes |
|---|---|---|
| `GET /me` | `{uid, displayName}` | The display name is cleaned so it never contains an email address. |
| `GET /me/items` | `{items: ItemPublic[]}` | The caller's own items |
| `GET /me/export` | `AccountExport` | Everything stored about the caller, as JSON (amendment AD1). See below. |
| `POST /me/delete` | `AccountDeleteResponse` | Deletes the caller's account (amendment AD1). See below. |

Contracts are in `src/findback_contracts/account.py`; the service is
`src/findback_backend/services/account.py`.

**`GET /me/export`** returns `{format: "findback-account-export", version: 1, exportedAt,
profile, items, itemSecrets, claimsMade, chats, notifications, reportsFiled}`:
- `items` and `itemSecrets`: the caller's posts and their private proof notes.
- `claimsMade`: the claims the caller made, with the caller's answers.
- `chats`: every chat the caller takes part in, each with `myMessages`, the messages the
  caller sent. The other person's messages are their data and are not included.
- `notifications`: all of them, not only the newest 100 that the notifications page lists.
- `reportsFiled`: the reports the caller filed. Reports are otherwise never readable.

**`POST /me/delete`** takes `{"confirmation": "DELETE"}`. Any other value, or a missing
field, is `422 invalid_request` and nothing changes. The steps:
1. Every session of the caller is revoked. If Firebase Auth cannot answer, the answer is
   `503` and nothing is deleted.
2. Deleted: the caller's posts with their proof notes and photos, their pending claims and
   the "claim received" notice the finder got for each, their notifications, and the saved
   replies to their requests (`idempotencyRecords`).
3. Kept for the other person, with the caller's ID replaced by `deleted-account` and the name
   by "Deleted account":
   - decided claims (answers cleared);
   - chats (an open chat becomes `blocked` with `blockedBy: "deleted-account"`, for good);
   - the messages the caller sent (the text stays);
   - claims others made on the caller's posts;
   - reports the caller filed.
4. The Firebase sign-in record is deleted.
5. The answer carries a logout `ticket`, used with `GET /auth/logout/complete` exactly as after
   `POST /auth/logout`, plus counts of what was deleted and anonymised.

Every step can be repeated. If step 2 or 4 fails (`503`), the caller is already signed out;
signing in again and repeating the deletion completes it. A session that claims the reserved
ID `deleted-account` is refused.

### 3.3 Items and item secrets

`src/findback_backend/api/routers/items.py`; contracts in `src/findback_contracts/items.py` and
`src/findback_contracts/secrets.py`.

**`GET /items`**
- Public. Returns at most the 100 newest items, filtered.
- Optional query fields: `queryText`, `keywords`, `type` (`lost`, `found`), `category`, `color`,
  `campusArea`, `dateFrom`, `dateTo`, `status` (`active`, `returned`).
- Response: `{items: ItemPublic[]}`.

**`ItemPublic`** fields:
- `id`, `ownerName`, `type`, `title`, `category`, `color`, `description`, `campusArea`, `date`,
  `status`, `questions`, `thumbnailDataUrl`, `chosenObject`, `detection`, `createdAt`,
  `updatedAt`.
- Never `ownerUid`, and never the private details.
- `chosenObject` (`{label, box}` or `null`): the one object on the photo that the owner chose.
  The item page outlines only this. `label` is `null` for a hand-drawn box; `null` as a whole
  means the photo as a whole.
- `detection` (`DetectionResult` or `null`): the server's own detection of that chosen object on
  the approved thumbnail (architecture section 8.6), a hint for matching. It holds at most this
  one object: whatever else is on the photo is never stored. `null` without a chosen detected
  object, without a detector, or when the object was not found again. Never a person.
- Categories: `electronics`, `keys`, `bags`, `clothing`, `books`, `accessories`, `sports`,
  `other`.

**`GET /items/{item_id}`**
- Public. Returns `ItemPublic`.
- `404 not_found` if the item is missing.

**`POST /items`** (key required)
- Body (`ItemCreateRequest`): `type`, `title`, `category`, `color`, `description`, `campusArea`,
  `date`, plus optional `questions` (at most 5), `thumbnailDataUrl` with `approvalToken`,
  `chosenObject` (`{label?, box}`, only with a thumbnail) and `expectedDetails`.
- Response: `201 {id}`.
- A found item, or any item with non-empty `expectedDetails`, also gets a private secret.
- Errors:
  - `422 thumbnail_not_approved`: the thumbnail has no valid approval token from
    `/photos/redact`.
  - `422 validation_failed`: for example, a `chosenObject` label the detector cannot report, or
    `person`.
  - `400 invalid_request`: for example, a new item that is not active.

**`PUT /items/{item_id}`**
- Owner only. Replaces the whole item; the body is `ItemUpdateRequest`, which has `status`
  instead of `type`.
- Response: `ItemPublic`.
- A body without a thumbnail keeps the stored one. A new thumbnail needs its approval token.
- The stored `chosenObject` and `detection` follow the thumbnail: kept without a new thumbnail,
  replaced with one. A request field called `detection` is refused like any unknown field.
- Errors:
  - `404` if the item is missing
  - `403 forbidden` for anyone but the owner, or for a change to a field that cannot change
  - `409 invalid_state` once the item is `returned`
  - `422 thumbnail_not_approved`

**`DELETE /items/{item_id}`**
- Owner only. Returns `204`.
- Deletes the item and its secret together. Claims and chats about the item stay (known issue
  "Deleting an item leaves its claims and chats").
- Errors: `404`; `403 forbidden` for anyone else.

**`GET /items/{item_id}/secret`** and **`PUT /items/{item_id}/secret`**
- Owner only. Body `{expectedDetails}`; response `{itemId, expectedDetails, updatedAt}`.
- **Anyone else gets `404 not_found`, for reading and writing.**

### 3.4 Claims

`src/findback_backend/api/routers/claims.py`; contracts in `src/findback_contracts/claims.py`.

**`POST /items/{item_id}/claims`** (key required)
- Body: `{answers: string[]}`, one answer per verification question. Response: `201 {id}`.
- Errors:
  - `404` if the item is missing
  - `409 claim_exists` if the caller has claimed it already
  - `409 invalid_state` if the item is not a found item, or is no longer active
  - `403 forbidden` for a claim on the caller's own item
  - `400 invalid_request` if the answers do not match the item's questions

**`GET /claims?role=claimant|finder`**
- `role` is required; without it the answer is `422`.
- `claimant` lists the caller's claims as `ClaimView`.
- `finder` lists claims on the caller's items as `FinderClaimView`. This is a `ClaimView` plus
  the item's `expectedDetails`, so the finder can compare.

**`ClaimView`** fields: `id`, `itemId`, `itemTitle`, `claimantName`, `answers`, `status`
(`pending`, `accepted`, `rejected`), `createdAt`, `updatedAt`.

**`GET /claims/{claim_id}`**
- For the claimant and the finder only. **Anyone else gets `404`.**

**`POST /claims/{claim_id}/decision`** (key required)
- Body: `{decision: "accepted" | "rejected"}`. Response: `ClaimView`.
- Errors:
  - `404` for anyone but the claimant and the finder
  - `403 forbidden` for the claimant
  - `409 invalid_state` if the claim is already decided
- Accepting a claim opens the chat between finder and claimant.

### 3.5 Chats and messages

`src/findback_backend/api/routers/chats.py`; contracts in `src/findback_contracts/chats.py`.

All chat routes are for the two participants only. **Anyone else gets `404`.**

| Route | Request | Response | Notes |
|---|---|---|---|
| `GET /chats` | — | `{chats: ChatView[]}` | The caller's chats |
| `GET /chats/{chat_id}` | — | `ChatView` | `id`, `claimId`, `itemId`, `itemTitle`, `participants`, `finderUid`, `claimantUid`, `status` (`open`, `blocked`, `closed`), `blockedBy`, `createdAt`, `updatedAt` |
| `GET /chats/{chat_id}/messages?after=&limit=` | Query: `after` (the previous `nextCursor`), `limit` (at most 200) | `{messages, nextCursor, overlapTruncated}` | Polling contract: known issue "Message polling: cursor, overlap and their limits". A bad cursor or limit is refused. |
| `POST /chats/{chat_id}/messages` (key) | `{text}` | `201 MessageView` (`id`, `senderUid`, `text`, `createdAt`) | `409 invalid_state` if the chat is not open |
| `POST /chats/{chat_id}/scam-check` (rate limited) | Optional `{cloudConsent}` | `ScamCheckResponse` | The server loads the other person's latest 10 messages itself; the client sends none. Fixed rules (`safety/scam_rules.py`) always run and need no AI; a match is a `warning`, with `source` `null`. The server's own AI adds its answer when there is one; Gemini only with `cloudConsent: true`, on masked text. `riskLevel` is `null` when no AI answered and no rule matched: never shown as safe. |
| `POST /chats/{chat_id}/block` (key) | — | `ChatView` | Either participant, while the chat is open (otherwise `409 invalid_state`). Stops further messages. |
| `POST /chats/{chat_id}/return` (key) | — | `ChatView` | The finder only, while the chat is open (otherwise `403 forbidden` or `409 invalid_state`). Marks the item returned and closes the chat. |

### 3.6 Notifications

`src/findback_backend/api/routers/notifications.py`. These are in-app only.

- Notifications never contain claim answers, private details or message text.
- Marking is naturally idempotent, so no key is needed.

| Route | Response | Notes |
|---|---|---|
| `GET /notifications` | `{notifications: NotificationView[]}` | `id`, `type`, `refType` (`claim`, `chat`), `refId`, `itemTitle`, `createdAt`, `updatedAt`, `read` |
| `GET /notifications/unread-count` | `{count}` | |
| `POST /notifications/read-all` | `{count}` | |
| `POST /notifications/{notification_id}/read` | `NotificationView` | For the recipient only; anyone else gets `404` |

### 3.7 Photos

`src/findback_backend/api/routers/photos.py`; architecture section 8.4; contracts in
`src/findback_contracts/photos.py` and `src/findback_contracts/ai.py`.

- At most 2 image jobs run at once.
- The original photo is read in memory and never stored.

**`POST /photos/check`** (rate limited)
- Multipart: one file, `photo` (JPEG, PNG or WebP, at most 10 MB and 50 million pixels).
- Response: `{result, checkToken, width, height, suggestedRegions, detectedItems, advice,
  source, model, latencyMs, detection}`.
- `result` is `unavailable` unless the server has its own vision model (Ollama, optional): the
  original photo never goes to a cloud AI. The user must review the photo either way. The token is
  valid for 15 minutes.
- `suggestedRegions`: each `{x, y, width, height, kind}` in pixels of the `width` x `height`
  picture; `kind` is `person`, `face`, `code` (QR or barcode) or `card`. Advice only: nothing is
  blurred until the user sends areas to `/photos/redact`.
- `detection` (`DetectionResult`): local object detection on this photo (architecture
  section 8.6). It sees the photo at up to 1280 px, whole and, with `FINDBACK_DETECTOR_TILES=2`,
  in four overlapping parts. Transient: never stored. `status` is `unavailable` unless a verified
  model is configured (the container image has one). It never changes `result`. People are never
  listed; a person's area is added first to `suggestedRegions` as a blur suggestion.
- **`DetectionResult`**: `{status, model, modelSha256, latencyMs, objects, suggestedCategory}`.
  `status` is `ok` or `unavailable`; `modelSha256` is the first 12 hex digits of the model
  file's SHA-256; each object is `{id, label, categoryHint, confidence, box}` with an `id` that is
  unique in this result (`d1`, `d2`, …, surest first; `null` in items stored before), a COCO label,
  a confidence rounded to 2 decimals (not a calibrated probability) and a box `{x, y, width,
  height}` as fractions (0 to 1) of the image. At most 25 objects.
- Errors: `422 invalid_image`.

**`POST /photos/redact`** (no AI rate limit; write limit)
- Multipart: `photo` (the same original), plus the text fields `checkToken`, `regions` (a JSON
  array of `{x, y, width, height}`, at most 50) and `reviewed` (must be `true`).
- Response: `{thumbnailDataUrl, approvalToken}`: a JPEG of at most 220 KB without metadata,
  with the chosen areas blurred. The approval is valid for 30 minutes.
- Errors:
  - `422 photo_check_invalid`: the token is wrong, expired, or for another user or photo
  - `422 id_or_card_blocked`
  - `422 thumbnail_too_large`
  - `422 validation_failed`, for example for an area entirely outside the image

**`POST /photos/describe`** (rate limited)
- Body: `{thumbnailDataUrl, approvalToken, cloudConsent?, focus?}`. Only the caller's approved
  thumbnail is accepted. `cloudConsent` accepts only a JSON `true` (owner decision Q7, option b).
- `focus`: `{label?, box}`, the object the user chose: one from `/photos/check`, or a box they
  drew (`label` missing or `null`). The box is in fractions. A label must be one of the detector's
  own labels and never `person`, else `422 validation_failed`. The server crops the approved
  thumbnail to the box (plus a 15% margin) and tells the AI which object it is. The label's mapped
  category is used only when the AI answers `other` or is unsure; otherwise the AI's own category,
  from what it sees, is kept.
- Response: suggested `title`, `category`, `color` and `description`, with `source`, `model`,
  `latencyMs` and `withheldFields`. Also `brand` (only a readable brand on the object, else
  empty; placeholders such as "unknown" are dropped) and `confidence` (`high`, `medium` or
  `low`; on `low` the report page fills nothing in and asks the user to describe the item).
- `withheldFields`: `title` and/or `description` when the AI's text for them named a person.
  That text is dropped and the field is empty (`ai/tasks/describe_photo.py`, `PERSON_WORDS`).
- AI: the server's own (local) AI only. With `cloudConsent: true`, Gemini is tried if the local
  AI cannot answer and Gemini is switched on (`docs/privacy.md` section 5).
- Errors:
  - `422 thumbnail_not_approved`
  - `422 validation_failed` for an unknown or `person` focus label
  - `503 temporarily_unavailable` without an AI answer

### 3.8 Search, matching and writing help (AI)

**`POST /search/intent`** (public, rate limited)
- Body: `{query, cloudConsent?}`.
- Response: `{keywords, type, category, color, campusArea, source, model, latencyMs}`.
- Without `cloudConsent: true` the query never goes to the cloud. A local AI (Ollama) answers
  when one is configured and ready; otherwise the keyword parser does.
- Errors: `409 consent_required` for Arabic script without consent.
- POST keeps the query out of URLs and logs. Nothing is stored.

**`POST /items/{item_id}/matches`** (public, rate limited)
- Body (optional): `{cloudConsent}`. Only a JSON `true` is consent; any other value is `422`. Without consent only the server's own AI (Ollama) is asked; with it the cloud AI is preferred for this one request.
- Response: `{method: "hybrid_ai_check", matches: [{itemId, tier, likelihood, details, reason, differences}], source, model, latencyMs}`.
- The hybrid (architecture H1, `docs/matching_evaluation.md`): the simple attribute match below picks at most 5 related candidates among up to 20 active items of the other type; the AI rates each from 0 to 10, one call per candidate. Only ratings of 5 or more are listed, best first; 8 or more is `strong`, otherwise `possible`.
- `details` is the simple match of that candidate: the explanation. `reason` and `differences` are always empty: no AI text is returned.
- `source` is `CLOUD_GEMINI` if any rating was made in the cloud, otherwise `LOCAL_SERVER`; `null` when nothing needed a rating.
- Uses public fields only. Changes nothing.
- Errors:
  - `404` if the item is missing
  - `422` for a body with an unknown field or a non-boolean `cloudConsent`
  - `503 matching_unavailable` when any rating fails: never a partial list
- With no related candidate, the answer is an empty list and no AI is called.
- Never replaced by the simple attribute match below: an unavailable AI is reported as such.

**`GET /items/{item_id}/matches/simple`** (public)
- Response: `{method: "simple_attribute_match", matches: [{itemId, title, score, sameCategory, sharedWords, sameColor, sameCampusArea, daysAfterLoss, datesFit, sharedObjects}]}`.
- Architecture section 8.5, B1. Deterministic and without AI: compares the same candidates as the ranking (up to 20 open posts of the other type) on public fields only, and says exactly which details agree. `datesFit` is true when the found date is 0 to 30 days after the lost date. `null` means a detail could not be compared. At most 10 results, highest score first.
- Errors: `404` if the item is missing.

**`POST /ai/ownership-questions`** (sign-in, rate limited)
- Body: `{title, description?, cloudConsent?}`. Response: `{questions, source, model, latencyMs}`.
- The server's own AI answers when there is one; Gemini only with `cloudConsent: true`. Otherwise
  static templates are returned, with `source` `null`. Private details cannot be sent at all: an
  unknown field is `422`.

**`GET /ai/features`** (public)
- Response: `{serverTextAi, serverPhotoAi, cloudAi, cloudLimitReached, detection}`, all booleans:
  what can answer now, so that pages offer only what works. Runs no AI and names no setting.

### 3.9 Reports

**`POST /reports`** (key required)
- Body: `{targetType: "item" | "chat", targetId, reason}`. Response: `201 {id}`.
- There is no route to read reports (`GET /reports` gives `405`).

### 3.10 Sign-in and logout

`src/findback_backend/api/routers/auth.py` and `auth_email.py`; architecture sections 5.1 and
5.4. These are browser navigations, not JSON calls, except `POST /auth/logout`.

**`GET` and `POST /auth/login`, `/auth/register`, `/auth/reset`** (email and password accounts)
- GET returns an HTML page without scripts. POST takes that page's form
  (`application/x-www-form-urlencoded`) from the backend's own origin only:
  - `/auth/login`: `email`, `password`
  - `/auth/register`: `display_name`, `email`, `password` (8 to 128 characters), `password_again`
  - `/auth/reset`: `email`
- The password goes to Firebase Authentication and nowhere else; it is never stored or logged.
- A successful sign-in or registration sets the session cookie and redirects (`303`) to the
  frontend. Registration also asks Firebase to send a verification email.
- A refusal shows the page again: `400` with one fixed text for a wrong password, an unknown
  address and a disabled account; `429` over the attempt limit (section 1.4); `503` if Firebase
  cannot answer. A missing, repeated or unknown field is `400 invalid_request`.
- `/auth/reset` answers the same text whether or not the address has an account.
- "Continue with Google" is on the page only when a Google client is configured.

**`GET /auth/google/start`**
- Sets the signed `findback_oauth` cookie (state, nonce and PKCE verifier, valid 10 minutes)
  and redirects (`303`) to Google.

**`GET /auth/google/callback?code=&state=`**
- Verifies everything, sets the session cookie and redirects (`303`) to the frontend.
- Any refusal redirects to `<frontend>/?signin=failed`.
- An outage gives `503 temporarily_unavailable`.
- Without a configured Google client, both Google routes answer `503 oauth_unavailable`.

**`POST /auth/logout`** (sign-in)
- First revokes every session of the user on every device.
- Response: `{ticket}`, a single-use ticket valid for 60 seconds.
- Errors: `503` if Firebase cannot answer; no ticket is issued then.

**`GET /auth/logout/complete?ticket=`**
- The `Origin` and `Referer` checks apply.
- A valid, unused ticket clears the session cookie and redirects (`303`) to the frontend.
- Any refused ticket redirects to `?signout=failed`.
- The ticket never reaches uvicorn's access log: the app removes query strings from it
  (known issue "The server's access log shows request paths").

**`GET /auth/dev/login`** and **`POST /auth/dev/login`** (`dev` and `test` only)
- GET returns a minimal HTML form. POST takes a form with `display_name` and `email`, signs in
  through the Auth emulator and redirects (`303`).
- The backend's own origin is also allowed on this one path.
- If the emulator variable is missing at request time, the routes answer `404`.

### 3.11 Diagnostics (`dev` and `test` only)

**`GET /diagnostics`** (sign-in)
- Response: `{backend, firestore, localAi, cloudAi, detection}`.
- Status labels only (`reachable` or `unreachable`; `off`, `available` or `unavailable`).
- No keys, addresses or model output, and "available" is not a live test (known issue
  "Diagnostics are labels only, and "available" is not a live test").

## 4. Not in the API

These do not exist; the route inventory test would fail if one were documented in section 2
without being implemented:
- deleting single claims, chats, messages, notifications or reports
- changing a password while signed in (use `/auth/reset`)
- reading reports
- a separate object-detection route: detections appear only inside `POST /photos/check`
  and `ItemPublic`, and no request may carry one (architecture section 8.6)
- an admin or moderation API
- WebSockets or push notifications (messages are polled)

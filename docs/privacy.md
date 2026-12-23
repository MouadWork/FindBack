# FindBack-Python: privacy

What FindBack-Python collects, stores, processes and sends, where it goes and how long it stays.
Written for Phase 13 (item A5), 2026-12-17; updated on 2026-12-23 for email accounts, cloud AI with
consent for each request, and larger working photos.

This document describes the code as it is. It makes no new promises. Where something has not
been checked, it says so.

## How to read this document

Each statement has one of four labels:

| Label | Meaning |
|---|---|
| **Never stored** | The code has no path that writes it to Firestore or to a file, and a test or the cited source shows this. |
| **Stored** | Written to Firestore. The collection and fields are named. |
| **Not verified** | Plausible, but no test or code inspection in this project proves it, usually because a third party (Google, Firebase, Streamlit, uvicorn) handles it. |
| **Undecided** | A question the project has not answered yet, such as a retention period. |

**Evidence format**
- A source is cited as a path from the repository root, sometimes with the function.
- A test is cited as `file::test_name`.
- Tests in `tests/backend/integration/` run on the Firebase emulators; all other tests run
  offline.

**Scope**
- No production deployment exists (decision D7). Everything here describes the code and the
  local demo on the emulators.
- Gemini has never been called live. Ollama has, on one computer.

## 1. Who handles the data

| Party | What it receives | When |
|---|---|---|
| The user's browser | Pages, the session cookie (HttpOnly) and the user's own data | Always |
| The Streamlit server (frontend) | Everything the user types or uploads, and the session cookie, which it forwards as a bearer token | Always |
| The FastAPI backend | Everything the frontend sends | Always |
| Cloud Firestore (Google), or the emulator locally | The stored data listed in section 3 | Always |
| Firebase Authentication (Google) | Email address, password and display name of an email account, or the Google account sign-in | Production only. The local demo uses the Auth emulator. |
| Google Gemini (cloud AI) | What section 5.1 lists, for one request at a time | Only if an administrator sets a Gemini key **and** the user agrees to that request. **Off by default.** |
| Ollama (local AI) | Private data such as chat messages and search text; original photos only with a vision model, which none is set up | Only if an administrator names a local model (`FINDBACK_OLLAMA_TEXT_MODEL`). **Off by default.** Runs on the same machine (loopback), or on a private-network address the administrator allows explicitly |

## 2. Data a user provides

| Data | Where it comes from | Who can see it |
|---|---|---|
| Account: email address, password, display name; or a Google account | Sign-in pages of the backend | The email address and the password go to Firebase Authentication only: never to Firestore, the logs, the frontend or another user. The user ID is internal. A cleaned display name is shown (see 3.2). |
| Item post: type, title, category, colour, description, campus area, date, status, verification questions | Report form | **Public**, including to signed-out visitors (`GET /items`) |
| Item photo (an approved thumbnail only) | Report form, after the photo pipeline | **Public**, as part of the item |
| Private details ("what only the owner knows") | Report form, found items | Only the item's owner |
| Claim answers | Claim form | The claimant and the finder |
| Chat messages | Chat page | The two participants |
| Abuse reports: target and reason | Report button | Stored for moderation. No page shows them. |
| Search text | Browse page | Not stored (section 5.2) |

## 3. What is stored

### 3.1 Firestore collections

All storage goes through the backend's Admin SDK. Client access is denied completely
(`firestore.rules`; `tests/backend/integration/test_rules_deny_all.py::test_client_reads_and_writes_are_denied`).
The fields come from `src/findback_backend/repositories/mappers.py` and the repository modules.

| Collection | Personal fields stored | Visible to |
|---|---|---|
| `items` | `ownerUid`, `ownerName`, the post's text fields, `questions`, optional `thumbnailDataUrl` | Everyone, except `ownerUid` (see 3.2) |
| `itemSecrets` | `ownerUid`, `expectedDetails` | The owner only. Shown next to claims so the owner can compare them. |
| `claims` | `claimantUid`, `claimantName`, `finderUid`, `answers`, `itemTitle` | The claimant and the finder |
| `chats` | `participants`, `finderUid`, `claimantUid`, `itemTitle` | The two participants |
| `chats/{id}/messages` | `senderUid`, `text` | The two participants |
| `notifications` | `recipientUid`, `itemTitle`, references | The recipient |
| `reports` | `reporterUid`, `targetType`, `targetId`, `reason` | No one through the app |
| `idempotencyRecords` | `uid`, a request hash, and the **full response** of the request it protects | No one through the app (section 6) |
| `authTickets` | `uid`, `expiresAt`, `consumedAt`; the document ID is `sha256(token ID)` | No one through the app |

Evidence for the main rows:
- `tests/backend/integration/test_items_persistence.py::test_create_found_item_stores_item_and_secret`
- `tests/backend/integration/test_items_persistence.py::test_secret_is_owner_only`
- `tests/backend/integration/test_api_items.py::test_secret_is_visible_to_the_owner_only`
- `tests/backend/integration/test_logout_sessions.py` checks that the ticket's document ID is the hash.
- Private resources answer `404` to others; see `docs/security.md`, section 5.

### 3.2 Data minimisation in what is stored

| Statement | Label | Evidence |
|---|---|---|
| Display names never contain an email address: everything from the first `@` is removed. The part before `@` is kept, so a name made from an email can still identify a person. | Stored (cleaned) | `src/findback_backend/domain/actor.py` (`sanitize_display_name`); `tests/backend/unit/test_domain.py::test_sanitized_names_never_contain_an_email_address`; `tests/backend/unit/auth/test_sessions.py::test_display_name_never_contains_an_email` |
| The public view of an item shows neither the owner's account ID nor the private details. | Stored, not shown | `src/findback_contracts/items.py` (`ItemPublic`); `tests/backend/integration/test_items_persistence.py::test_public_view_has_no_owner_uid_or_secret`; `tests/architecture/test_contract_models.py::test_private_fields_appear_only_where_allowed` |
| Notifications hold no claim answers, private details, message text, claimant name or email. | Never stored in notifications | `src/findback_backend/domain/models.py`; `tests/backend/unit/services/test_notifications_unit.py::test_the_domain_record_has_no_private_field` |
| Email addresses are not stored in Firestore. The dev login asks for an email only to build an emulator token. | Never stored by this code | `src/findback_backend/auth/dev_identity.py`; `src/findback_backend/repositories/mappers.py` has no email field. Not verified for Firebase Authentication itself (section 7). |

## 4. Photos

Architecture section 8.4. The pipeline runs in three requests: check, then redact, then
publish with the item.

| Step | What happens | Label | Evidence |
|---|---|---|---|
| Upload | The original goes browser → Streamlit server → backend, at most 10 MB, as JPEG, PNG or WebP. | Transmitted | `src/findback_backend/api/uploads.py`; `tests/backend/api/test_photos.py::test_file_limit_is_ten_megabytes` |
| Original on the backend | Held in memory and never written to disk or Firestore. The upload parser never moves files to disk. | Never stored. The no-disk part is proven by the source only (`docs/security.md` MH-1). | `src/findback_backend/api/uploads.py` (`_InMemoryParser.spool_max_size = 0`); `docs/architecture.md` section 8.4 |
| Original on the Streamlit server | The frontend's own session state never keeps the photo or its preview. Streamlit's upload widget holds the file while the page uses it. | Never stored in session state. Streamlit's internal handling is not verified. | `tests/frontend/test_photo_review.py::test_no_photo_is_ever_kept_in_the_session`, `::test_areas_from_the_browser_are_clipped_and_bad_ones_skipped` |
| Metadata | The image is rebuilt from pixels, so EXIF, GPS, comments and colour profiles are dropped. | Never stored | `src/findback_backend/imaging/decode.py`; `src/findback_backend/imaging/export.py`; `tests/backend/unit/imaging/test_decode.py::test_no_metadata_survives_decoding`; `tests/backend/unit/imaging/test_redact_export.py::test_export_is_a_clean_jpeg` |
| Automatic sensitive-photo check | Needs a local AI that reads photos (`FINDBACK_OLLAMA_VISION_MODEL`). Off by default: the check then answers `unavailable` and nothing is detected or blocked automatically, even with the local text model on. The approved optional model `qwen3-vl:2b-instruct` (2026-12-18) runs on the user's computer, but on test photos **it flagged none of the photos with people or a face** (`docs/vision_evaluation.md`). Either way the user must review the photo. | Current behaviour | `src/findback_backend/services/photos.py`; `tests/backend/api/test_photos.py::test_check_asks_for_a_manual_review`; `tests/backend/unit/ai/test_ollama.py::test_a_missing_model_is_unavailable_without_any_request` |
| ID and bank-card blocking | Enforced only when a check returns `id_or_card`, which cannot happen until a local AI is connected. | Built, not active | `tests/backend/api/test_photos.py::test_ids_and_cards_are_blocked` (with a fake AI) |
| Suggested areas | OpenCV suggests faces, QR codes, barcodes and card shapes. Advisory only: suggestions are never stored and never approve or block anything. | Never stored | `src/findback_backend/imaging/detectors.py`; `tests/backend/api/test_photos.py::test_check_returns_suggested_regions_inside_the_image` |
| Working copy for detection | Up to 1,280 px, in memory during the photo check only; everything else uses at most 640 px. | Never stored | `src/findback_backend/imaging/decode.py` (`DETAIL_DIMENSION`) |
| Object detection on the upload | Only when a checksum-verified model is configured (off by default; the approved OpenCV Zoo YOLOX-S file can be set up locally, `docs/local_setup.md`). Runs on the backend's CPU, never over the network. Objects are returned with the check; person boxes only become advisory blur suggestions and are never listed or kept. | Never stored | `src/findback_backend/services/photos.py`; `tests/backend/api/test_photo_detection.py::test_people_become_blur_suggestions_and_are_never_listed`, `::test_detections_are_returned_with_the_check_but_do_not_decide_it` |
| Review and blur | The user must confirm the review. Only the areas the user keeps are blurred; **a photo with no areas is published unblurred** (still without metadata). | Current behaviour | `tests/backend/api/test_photos.py::test_no_region_is_fine_after_a_review`, `::test_check_then_redact_gives_an_approved_clean_thumbnail` |
| Blur preview | Drawn by the browser from area coordinates. No preview image is made or stored. | Never stored | Known issue "The blur-area preview is drawn by the browser"; `tests/frontend/test_photo_review.py::test_areas_from_the_browser_are_clipped_and_bad_ones_skipped` |
| Published thumbnail | A JPEG of at most 640 px and 220 KB, stored as a data URL inside the item. It is **public**, also to signed-out visitors. Only a thumbnail with a valid approval token is accepted. | Stored | `src/findback_backend/services/items.py` (`verify_approval`); `tests/backend/integration/test_items_persistence.py::test_create_stores_an_approved_thumbnail`, `::test_create_refuses_a_thumbnail_without_a_valid_approval` |
| The chosen object | The item stores which part of the photo the owner chose (a box and, for a detected object, its label), and the server's own detection of that one object on the approved thumbnail: label, confidence, box, model name, the first 12 hex digits of the model checksum and the latency. Both are **public** like the thumbnail. **Other objects on the photo are never stored or shown** (since 2026-12-23; before, all were, even one under a blurred area). People are never part of it. Nothing the client sends is used as a detection. | Stored | `src/findback_backend/services/items.py` (`_detect_approved`); `src/findback_backend/vision/chosen.py`; `tests/backend/integration/test_items_detection.py::test_only_the_chosen_object_is_stored`, `::test_a_post_about_the_whole_photo_names_no_object` |
| Check and approval tokens | Hold the user ID and image hashes, never image data. They are not stored on the server. | Never stored | `src/findback_backend/security/photo_tokens.py`; `tests/backend/unit/test_photo_tokens.py::test_tokens_and_messages_hold_no_image_data` |

## 5. AI providers and data flows

Architecture sections 8.1 to 8.3. Every part of an AI request is labelled `PUBLIC` or `PRIVATE`.
`PRIVATE` parts can never reach a cloud provider, and the Gemini provider checks this again
itself (`src/findback_backend/ai/privacy_guard.py`;
`tests/backend/unit/ai/test_gemini.py::test_private_content_never_reaches_the_sdk`).

**Current state:**
- **Gemini** is used only if the server has a key. Without one, it is never built
  (`tests/backend/unit/ai/test_gemini.py::test_off_without_a_key_or_when_providers_are_disabled`).
- **Ollama** is used only if the server names a local model. The container builds it from
  the settings only (`tests/architecture/test_ai_boundaries.py::test_ollama_is_connected_through_the_container_only`),
  and it accepts loopback addresses, or private ones explicitly allowed, only
  (`tests/backend/unit/ai/test_ollama.py`). Its requests stay on the FindBack server's
  machine in the default loopback setup.
- **So by default no data goes to any AI service.** The simple attribute match
  ("Compare details (no AI)") never uses an AI.

### 5.1 What each task may send

`src/findback_backend/ai/tasks/`; `tests/backend/unit/ai/test_tasks.py::test_what_each_task_may_send_to_the_cloud`, `::test_task_modes`.

| Task | Data sent | Label | May go to Gemini? | User consent asked? |
|---|---|---|---|---|
| Sensitive-photo check | The resized, metadata-free original | PRIVATE | Never (local only) | n/a |
| Ownership questions, without consent | The title and description being written | PRIVATE | Never | n/a |
| Ownership questions, with consent | The same text, which the post will show publicly | PUBLIC | **Yes**, when no local AI answers | **Yes, for one request** |
| Scam check, without consent | The other person's latest 10 messages | PRIVATE | Never | n/a |
| Scam check, with consent | The same messages with email addresses, links and numbers of four or more digits removed | PUBLIC | **Yes**, when no local AI answers | **Yes, for one check** |
| Smart search, without consent | The search text | PRIVATE | Never | n/a |
| Smart search, with consent | The search text | PUBLIC | **Yes, cloud only** | **Yes, for one search** |
| Suggest details from the photo | The approved thumbnail, cut to the chosen object, and that object's label | PUBLIC | **Yes**, when no local AI answers | **Yes, for one request** |
| Matching | Public fields of the item and up to 20 candidates: ID, type, title, category, colour, description, campus area, date; plus, for items with a stored detection (M5), the detected labels and their overlap with the source item (never confidences, boxes, model details or people) | PUBLIC | **Yes** | **Yes, for one check** |

Evidence for the main rows:
- Matching: `tests/backend/unit/ai/test_tasks.py::test_only_public_item_fields_are_sent`;
  `tests/backend/unit/ai/test_match_detection.py::test_the_suggested_category_of_a_detection_is_never_sent`;
  `tests/backend/api/test_ai_endpoints.py::test_matches_are_public_and_stay_on_the_server_without_consent`.
- Describe: `tests/backend/unit/ai/test_tasks.py::test_describe_sends_only_the_approved_photo`;
  `tests/backend/api/test_ai_endpoints.py::test_describe_accepts_only_the_callers_approved_thumbnail`.
- Nothing without consent: `tests/backend/api/test_ai_endpoints.py::test_a_chat_never_reaches_a_configured_gemini_without_consent`,
  `::test_the_cloud_reads_a_chat_only_with_consent_and_without_contact_details`,
  `::test_ownership_questions_go_to_the_cloud_only_with_consent`.

**What never reaches an AI:** item private details and claim answers. AI code cannot load stored
documents.
- `tests/architecture/test_ai_boundaries.py::test_ai_code_never_reaches_stored_documents`
- `tests/backend/api/test_ai_endpoints.py::test_a_secret_cannot_even_be_sent_to_ownership_questions`

### 5.2 One-search cloud consent (smart search)

| Statement | Evidence |
|---|---|
| Without the box ticked, the search text is never sent to Gemini; the keyword parser answers. | `tests/backend/api/test_ai_endpoints.py::test_search_without_consent_stays_local`, `::test_search_without_consent_falls_back_to_keywords_never_to_the_cloud`; `tests/frontend/test_smart_search.py::test_smart_search_without_consent_stays_on_the_server` |
| The frontend sends consent only when the box is ticked. | `tests/frontend/test_smart_search.py::test_consent_is_sent_only_when_given` |
| The box is unticked after every search, whether it succeeded, failed or the server was down. | `src/findback_frontend/views/browse.py` (`run_smart_search`); `tests/frontend/test_smart_search.py::test_consent_is_withdrawn_after_a_successful_search`, `::test_consent_is_withdrawn_after_a_failed_search`, `::test_consent_is_withdrawn_when_the_server_is_down` |
| Arabic text needs consent each time, because the local parser cannot read it. | `tests/backend/api/test_ai_endpoints.py::test_arabic_script_needs_consent`; `tests/frontend/test_smart_search.py::test_an_arabic_search_needs_a_fresh_tick_every_time` |
| Typing alone never calls smart search. | `tests/frontend/test_smart_search.py::test_typing_alone_never_calls_smart_search` |
| Search text is not stored: the search route writes nothing. | `src/findback_backend/services/search.py`; `tests/backend/api/test_ai_endpoints.py::test_logs_hold_no_user_content` |

Matching and "Suggest details" ask in the same way since 2026-12-18 (owner decision Q7), and
ownership questions and the scam check since 2026-12-23. Where the server has no AI of its own, the
button itself says that Google Gemini is used and what is sent, and pressing it is the consent for
that one request. Where it has one, a box that is unticked after each use allows the cloud to help.
The chat messages in a scam check were written by the other person, who is not asked; this is why
contact details and numbers are removed first. The rules that run without AI send nothing.

### 5.3 What Google does with data sent to Gemini

It depends on the terms of the key in use. When read in December 2026, the terms of the **free** plan
allowed Google to use what it receives to improve its products and let people read it; the pages
tell users so before they agree. How long Google keeps requests was **not verified** (Q3).

## 6. Retention and deletion

| Data | How long it stays | How it can be deleted | Evidence |
|---|---|---|---|
| Item and its private details | Until the owner deletes the item | `DELETE /items/{id}` removes both in one transaction | `tests/backend/integration/test_items_persistence.py::test_delete_removes_item_and_secret_but_leaves_claims_and_chats` |
| Published thumbnail | As long as the item | With the item | As above |
| Claims, chats, messages, notifications | **Indefinitely** while the account exists | Deleting one item leaves them, with a copy of its title (D4). Deleting the account (`POST /me/delete`, AD1) deletes the user's notifications and pending claims, and anonymises their decided claims (answers cleared), chats (an open chat is closed for good) and sent messages (text kept for the other person) | `tests/backend/integration/test_account_sessions.py::test_deletion_removes_her_data_and_keeps_the_others_side`; known issue "Deleting an item leaves its claims and chats" |
| Abuse reports | Indefinitely | No route deletes them. Account deletion replaces the reporter's ID with `deleted-account` | `tests/backend/integration/test_idempotency_and_reports.py::test_report_is_stored_with_original_fields` |
| Idempotency records (including message text and claim answers in the stored response) | Ignored after 24 hours, but **kept** until the key is reused or a Firestore TTL policy deletes them. **No TTL policy is configured.** | Account deletion deletes the user's records | `src/findback_backend/services/idempotency.py` (`RECORD_TTL_MS`); `tests/backend/integration/test_idempotency_and_reports.py::test_expired_record_is_ignored`; known issue "Idempotency records keep personal data for a while" |
| Used logout tickets (`authTickets`) | Indefinitely; no TTL is configured | Not by users | `src/findback_backend/services/auth_tickets.py` |
| The user's account | Until the user deletes it | `POST /me/delete` (Privacy page, "Your data", typed confirmation): sessions revoked first, then the data steps above, then the Firebase Auth user. `GET /me/export` downloads a JSON copy first. Other people's messages are not in the export | `tests/backend/integration/test_account_sessions.py`; `tests/backend/api/test_account.py` |
| Local demo data | Lost when the emulators stop: `firebase.json` configures no import or export | n/a | `firebase.json`; `docs/demo.md` |

Retention periods for everything marked "Indefinitely" are **Undecided** (Q1).

## 7. Sessions, sign-in and logs

| Statement | Label | Evidence |
|---|---|---|
| The session cookie is HttpOnly and SameSite=Lax, and `Secure` with the `__Host-` prefix in production. It holds a Firebase session cookie, valid 5 days by default. | Stored in the browser | `src/findback_backend/auth/cookies.py`; `tests/backend/unit/auth/test_cookies.py::test_session_cookie_in_production` |
| Sign-in data held by Google and Firebase (account, email, profile) | Not verified: handled by Google, outside this code | Architecture section 5.1 |
| The application's own logs hold no tokens, images, prompts or user content. | Never logged by the application | `tests/backend/api/test_photos.py::test_logs_hold_no_token_or_image_data`; `tests/backend/api/test_ai_endpoints.py::test_logs_hold_no_user_content`; `tests/backend/unit/ai/test_router.py::test_nothing_private_is_logged_or_shown` |
| **uvicorn's access log**, on by default and used by `scripts/run_backend.ps1`, prints each request line and the client address. Since 2026-12-17 the app cuts the query string from it, so the logout ticket and Google's `code` and `state` no longer appear. | Logged to the console by the server runner, without query strings | `src/findback_backend/api/access_log.py`; `tests/backend/api/test_access_log.py::test_the_app_installs_the_filter_and_query_strings_are_dropped`; known issue "The server's access log shows request paths" |
| Request paths with item, claim and chat IDs appear in that access log too. | Logged to the console | As above |
| Telemetry: FastAPI telemetry and Streamlit usage statistics are off. | Never sent | `tests/architecture/test_no_telemetry.py`; `tests/architecture/test_infrastructure.py::test_streamlit_sends_no_usage_statistics` |

## 8. Wording audit (Phase 13)

Checked on 2026-12-17: `README.md`, every file in `docs/`, the frontend's user-facing text in
`src/findback_frontend/` and the backend's user-facing messages.

**No "on your device" claims remain.** A search of `src/`, `README.md` and `docs/` finds the
phrase only where it describes its own replacement (`src/findback_contracts/ai.py` and
`docs/architecture.md` section 8.2).

**Corrected in the documentation (this change):**
- `docs/architecture.md` section 5.4 said the raw logout token ID "is never stored or logged". It
  now says that the application never logs it, and that uvicorn's access log does show the ticket
  (section 7).
- `docs/architecture.md` section 8.4: a note under the approved privacy wording says that
  "blurred" means only the areas the user keeps.
- `docs/security.md` LG-2 claimed logs hold no tokens. It is now **Partial** for the same reason.
- `docs/known_issues.md`: the idempotency entry now points here, and a new entry describes the
  access log.

**Misleading or incomplete wording left in application code.** These strings were in the
frontend, and the A5 rules forbade changing application code (Q5). *Applied on 2026-12-17*
under the completion directive, with the suggested wording below (the privacy page also
gained one sentence on object detection):

| Where | Current text | Problem | Suggested wording |
|---|---|---|---|
| `src/findback_frontend/views/privacy.py` (`SAFEGUARDS`, first tile) | "IDs and cards blocked: Photos of ID documents and bank cards are refused." | Unconditional, but in this version nothing is detected automatically (section 4). Step 2 on the same page says "when the check runs", which is accurate. | "ID and card photos: blocked when the automatic check runs. It is not connected yet, so please review your photo." |
| `src/findback_frontend/views/privacy.py` (`PHOTO_FLOW`, step 4) | "Only a small blurred thumbnail, signed by the server, is published." | A photo with no areas is published unblurred. The server signs an approval for the thumbnail, not the image itself. | "Only a small thumbnail without metadata, with the areas you chose blurred and approved by the server, is published." |
| `src/findback_frontend/views/privacy.py` (`AI_FEATURES`) | Says matching "needs an AI provider" and that describe "needs an AI provider". | Does not say that, once Gemini is on, matching sends public item fields and describe sends the approved thumbnail to Google without asking (section 5.1). | Add: "When Gemini is switched on, matching sends public item details, and photo suggestions send the published thumbnail, to Google Gemini." |
| `src/findback_frontend/views/report.py` (module docstring, line 4) | "(ID or bank card photos are blocked)" | A code comment, not shown to users, but it states the same unconditional claim. | "(ID or bank card photos are blocked when a check runs)" |

**Checked and accurate:**
- Privacy page: "It is sent to the FindBack server only"; "Originals never stored"; "No account
  IDs in public"; "Private content … is never sent to a cloud AI"; the consent sentence; the demo
  limits.
- Privacy page, `ACCOUNT_LIMITS` (updated 2026-12-18, AD1): own posts can be edited or deleted,
  claims and chats about a deleted post stay, and "Your data" offers the export and the account
  deletion. The deletion warning (`DELETE_TEXT`) states what is deleted, what stays for the other
  person without the user's name, and that it cannot be undone. This matches section 6.
- Browse page and API client: "Without this box the text never leaves the FindBack server". This
  is true with no local AI or with Ollama on loopback (the default, and what
  `scripts/run_backend.ps1 -OllamaTextModel` sets). If Ollama is allowed on another machine in a
  private network (architecture section 8.1), the text would leave the server for that machine.
- Report page: "The original photo is never stored."
- `docs/architecture.md` section 8.4, privacy wording, with the note above.

## 9. Known limits

Each limit is described in `docs/known_issues.md`:
- "Idempotency records keep personal data for a while" and "Idempotency records are cleaned up
  lazily"
- "Deleting an item leaves its claims and chats"
- "AI is off by default": without a local photo model, the photo check is always `unavailable`
- "An approval can be used more than once"
- "Cloud consent for smart search covers one search"
- "The blur-area preview is drawn by the browser"
- "The production sign-in path is not fully verified"
- "The server's access log shows request paths"

## 10. Unresolved privacy questions

| ID | Question | Why it is open |
|---|---|---|
| Q1 | How long may claims, chats, messages, notifications, reports, idempotency records and used logout tickets be kept? | No retention period is defined, and no Firestore TTL policy is configured (a deployment task). |
| Q2 | Should users be able to delete their account and data, or export them? | **Decided 2026-12-18: option (c).** Built as AD1 (export and deletion). |
| Q3 | What do Google's terms allow for Gemini requests: logging, retention, use for training? | Partly answered (section 5.3). The owner of the key must accept the current terms. |
| Q4 | What does Firebase Authentication keep about each user, and for how long? | Handled by Google and not reviewed here. |
| Q5 | May the frontend wording in section 8 be corrected? | *Resolved 2026-12-17:* corrected as suggested in section 8. |
| Q6 | Should the access log be switched off, or should query strings be filtered out of it? | *Resolved 2026-12-17 (completion directive):* query strings are filtered out; the log itself stays on. Switching it off remains possible. |
| Q7 | Should matching and "Suggest details" ask for consent like smart search when Gemini is on? | **Decided 2026-12-18: yes.** Every cloud request now needs consent (section 5.2). |
| Q8 | Does Streamlit keep uploaded files anywhere other than memory, and for how long? | *Answered from the installed source, 2026-12-17 (Streamlit 1.68, read locally; not observed at runtime):* the server stores an upload in memory (`runtime/memory_uploaded_file_manager.py`), per browser session, until the file is removed from the widget or the session ends (`AppSession.shutdown` calls `remove_session_files`). While the upload request is parsed, Starlette spools a file over 1 MB to an anonymous temporary file (`SpooledTemporaryFile`, `starlette/formparsers.py`), which the upload route closes right after reading it into memory (`web/server/starlette/starlette_routes.py`); an aborted oversized upload leaves that clean-up to garbage collection. `server.maxUploadSize` is 10 MB (`.streamlit/config.toml`). This may change with a Streamlit upgrade. |

## Verification

On 2026-12-17:
- A script checked every path and every `file::test` cited here; each one exists.
- The privacy-related offline tests were run (see the A5 report).
- No application code, test, dependency or setting was changed to write this document.

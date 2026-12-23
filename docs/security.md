# FindBack-Python: security checklist

An OWASP-style checklist of the security controls in FindBack-Python, with evidence for each.
Written for Phase 13 (item A4), 2026-12-17, against branch `phase-11` at commit `203dc2f` plus
the uncommitted A2 and A3 documentation changes. Updated 2026-12-18 for account export and
deletion (AZ-7, AZ-8), reporting a post (AZ-9), Diagnostics that no longer load the model (DS-6), per-use cloud consent in matching and photo suggestions (AI-6), the
person filter on photo suggestions (AI-9) and the CI workflow (DS-4, DS-5).

## How to read this checklist

**Status values**

| Status | Meaning |
|---|---|
| **Implemented** | The control exists in the code and an automated test proves it. |
| **Partial** | The control exists, but with a documented gap, or it is proven offline only. |
| **Open** | The control does not exist yet. |
| **N/A** | The control does not apply to this application as it stands. |

**Evidence format**
- Source is given as a path from the repository root, sometimes with the function or class.
- A test is given as `file::test_name`. Every cited file and test exists; a check run on
  2026-12-17 confirmed this (see "Verification" at the end).
- Tests in `tests/backend/integration/` run against the local Firebase emulators
  (`-m integration`). All other tests run offline in the default suite.

**What "proven" means here**
- Nothing in this list was tested against a deployed production system, because none exists
  (deployment is deferred, decision D7).
- Live Firebase and Google checks L1 to L8 passed on 2026-12-13 against a separate
  verification project (`docs/live_verification.md`). L9 and 6B-2 have not been run live.
- Gemini has never been called live. Ollama (`qwen2.5:1.5b`, `qwen3-vl:2b-instruct`) was called
  live on loopback outside the suites (`docs/phase12_acceptance_report.md`,
  `docs/phase13_acceptance_report.md`); the automated AI evidence is from fakes.

## Summary

| Area | Implemented | Partial | Open | N/A |
|---|---|---|---|---|
| 1. Authentication | 8 | 2 | 0 | 1 |
| 2. Session cookies | 4 | 1 | 1 | 0 |
| 3. CSRF and Origin checks | 6 | 1 | 0 | 0 |
| 4. Authorization | 9 | 0 | 0 | 0 |
| 5. Private resources answer 404 | 5 | 0 | 0 | 0 |
| 6. Input validation and output encoding | 5 | 1 | 0 | 0 |
| 7. Upload limits | 5 | 0 | 0 | 0 |
| 8. Memory handling | 3 | 2 | 0 | 0 |
| 9. EXIF and photo privacy | 4 | 0 | 0 | 0 |
| 10. Photo tokens | 4 | 1 | 0 | 0 |
| 11. Rate limits | 3 | 2 | 0 | 0 |
| 12. Secrets and configuration | 6 | 0 | 0 | 1 |
| 13. Logging and telemetry | 3 | 0 | 1 | 0 |
| 14. AI prompt injection and AI privacy | 7 | 2 | 0 | 0 |
| 15. Dependency security | 3 | 3 | 0 | 0 |
| **Total** | **75** | **15** | **2** | **2** |

## 1. Authentication

Architecture sections 5.1, 5.2 and 5.5 (OWASP A07, Identification and Authentication Failures).

| ID | Control | Status | Evidence |
|---|---|---|---|
| AU-1 | Every route is either declared public or requires a verified sign-in. Writes are never public, except the three email sign-in forms, which must work before sign-in. | Implemented | `src/findback_backend/api/actor.py` (`require_actor`, `ApiRoute`); `tests/architecture/test_routes.py::test_every_route_is_public_or_requires_authentication`, `::test_writes_are_never_public`, `::test_no_other_public_write_exists_in_production` |
| AU-2 | Data endpoints authenticate from `Authorization: Bearer` only, never from the `Cookie` header. Tokens over 4,096 characters are refused. | Implemented | `src/findback_backend/api/actor.py` (`bearer_token`, `MAX_TOKEN_LENGTH`); `tests/backend/api/test_actor.py::test_cookies_are_never_used_for_authentication`, `::test_bearer_token_parsing` |
| AU-3 | Authentication is checked before the request body is read, so a signed-out caller learns nothing about what an endpoint accepts. | Implemented | `src/findback_backend/api/actor.py` (`ApiRoute.get_route_handler`); `tests/architecture/test_routes.py::test_authentication_is_checked_before_the_body_is_parsed`; `tests/backend/api/test_actor.py::test_api_route_refuses_unauthenticated_requests_before_reading_the_body` |
| AU-4 | Every request checks the session with Firebase, including revocation (`check_revoked=True`). | Implemented | `src/findback_backend/auth/sessions.py` (`FirebaseAdminAuth.verify_session_cookie`); `tests/backend/unit/auth/test_sessions.py::test_adapter_checks_revocation_on_every_cookie`; `tests/backend/integration/test_logout_sessions.py` |
| AU-5 | The backend re-checks `exp`, `iat`, `auth_time` and `sub` itself after Firebase accepts a token, because the Auth emulator checks neither signatures nor expiry. | Implemented | `src/findback_backend/auth/sessions.py` (`claims_problem`); `tests/backend/unit/auth/test_sessions.py::test_expired_session_accepted_by_firebase_is_still_refused`, `::test_invalid_claims_are_refused` |
| AU-6 | A session cookie with a wrong or missing signature is refused in production mode. | Partial: proven offline with a test key, and live by L1 to L8; the emulator cannot check signatures | `tests/unit/auth/test_prod_cookie_signature.py::test_cookie_signed_with_another_key_is_refused`, `::test_cookie_altered_after_signing_is_refused`, `::test_unsigned_cookie_is_refused`; `docs/live_verification.md` |
| AU-7 | Raw Firebase ID tokens are accepted as bearer tokens only in `test`, and only against the Auth emulator. | Implemented | `src/findback_backend/auth/sessions.py` (`SessionVerifier.__init__`); `tests/backend/unit/auth/test_sessions.py::test_raw_id_tokens_are_never_accepted_without_the_emulator`, `::test_raw_id_tokens_are_accepted_in_test_only` |
| AU-8 | Google sign-in checks `state`, `nonce` and PKCE, verifies the Google ID token and refuses a sign-in older than 5 minutes. Every refusal redirects to one fixed URL. There is no `next=` parameter. | Partial: tested offline and with fakes; 6B-2 (a real Google sign-in in a browser) has not been done | `src/findback_backend/auth/google_oauth.py`; `src/findback_backend/auth/sessions.py` (`SIGN_IN_MAX_AGE_SECONDS`); `tests/backend/api/test_google_sign_in.py::test_callback_replay_is_refused`, `::test_wrong_or_missing_nonce_is_refused`, `::test_forged_state_cookie_is_refused`; `tests/backend/unit/auth/test_sessions.py::test_stale_sign_in_requires_a_recent_login_and_creates_nothing`; known issue "The production sign-in path is not fully verified" |
| AU-9 | The development login and its unsigned tokens do not exist in production. | Implemented | `src/findback_backend/api/registry.py`; `tests/architecture/test_routes.py::test_dev_login_does_not_exist_in_production`, `::test_dev_only_routers_are_not_mounted_in_production`; `tests/frontend/test_production_links.py::test_sign_in_gates_offer_both_and_never_mention_the_emulator` |
| AU-10 | An Auth outage answers `503` with `Retry-After`, never `401`. | Implemented | `src/findback_backend/auth/sessions.py` (`AuthUnavailableError`); `tests/backend/api/test_session_errors.py::test_auth_outage_gets_503_with_retry_after`; `tests/backend/unit/auth/test_sessions.py::test_outage_on_the_cookie_is_not_a_refusal` |
| AU-11 | Email accounts (2026-12-23): Firebase Authentication stores and checks the passwords. FindBack never stores, logs or shows one, and Streamlit never receives it. The forms are script-free pages of the backend, accept posts from the backend's own origin only, ask for at least 8 characters, and allow 5 attempts a minute per address and form and 60 in total. Sign-in and recovery answer the same text whether or not an account exists; registration cannot hide it completely. | Implemented on the emulator. Partial: never run against a real Firebase project; the email address is not required to be verified before posting | `src/findback_backend/api/routers/auth_email.py`; `tests/backend/api/test_email_accounts.py` |

## 2. Session cookies

Architecture sections 4 and 5.1 (OWASP A07; Session Management cheat sheet).

| ID | Control | Status | Evidence |
|---|---|---|---|
| SC-1 | Both cookies are `HttpOnly` and `SameSite=Lax`, never carry a `Domain`, and are `Secure` in production. The production session cookie uses the `__Host-` prefix, and a `__Host-` cookie without `Secure` is refused at startup. | Implemented | `src/findback_backend/auth/cookies.py` (`session_cookie_spec`, `set_cookie`); `tests/backend/unit/auth/test_cookies.py::test_session_cookie_in_production`, `::test_no_cookie_ever_has_a_domain_or_expires_when_set`, `::test_host_prefix_without_secure_is_refused` |
| SC-2 | Cookie values are checked (characters and length) before `Set-Cookie`, never escaped. Clearing a cookie repeats its attributes so the browser really replaces it. | Implemented | `src/findback_backend/auth/cookies.py` (`MAX_COOKIE_VALUE_CHARS`, `clear_cookie`); `tests/backend/unit/auth/test_cookies.py::test_unsafe_cookie_values_are_refused`, `::test_clearing_the_session_cookie_repeats_its_attributes` |
| SC-3 | The session lifetime (5 days by default) must stay within Firebase's limits of 5 minutes to 14 days. The OAuth cookie lives 10 minutes on the auth path only. | Implemented | `src/findback_backend/settings.py`; `tests/backend/unit/test_settings.py::test_session_ttl_must_be_within_firebase_limits`; `tests/backend/unit/auth/test_cookies.py::test_oauth_cookie_attributes` |
| SC-4 | The frontend reads exactly one cookie name per environment and, in production, refuses a plain `http` backend. | Implemented | `src/findback_frontend/session.py`; `tests/frontend/test_session_cookie.py::test_production_ignores_a_plain_cookie`, `::test_production_refuses_a_plain_http_backend` |
| SC-5 | Streamlit reads the cookie in a real browser (U2) and the sign-in link button works (U4). | Partial: passed locally in headless Chrome 158 on 2026-12-17 after two fixes (the dev form's CSP `form-action` now allows the frontend origin; same-tab sign-in links). Production over HTTPS is not verified | Known issue "Streamlit questions U2 and U4: checked locally in Chrome only"; `docs/browser_test_plan.md` W-1; `tests/backend/api/test_dev_login.py::test_the_page_lets_the_sign_in_redirect_reach_the_frontend_and_nothing_else` |
| SC-6 | HTTPS, HSTS and the single-host reverse proxy that the `__Host-` cookie needs in production. | Open: deployment is deferred (D7) | Known issue "Production needs the backend and Streamlit on one host" |

## 3. CSRF and Origin checks

Architecture section 5.3 (OWASP A01; CSRF cheat sheet).

| ID | Control | Status | Evidence |
|---|---|---|---|
| CS-1 | A signed-in write (POST, PUT, PATCH or DELETE) must also carry `X-FindBack-Client: streamlit`. A custom header cannot be sent cross-site without a CORS preflight. | Implemented | `src/findback_backend/api/middleware.py` (`OriginGuardMiddleware`); `tests/backend/api/test_middleware.py::test_authorized_write_without_the_client_header_is_refused`; `tests/backend/api/test_logout.py::test_logout_requires_the_client_header` |
| CS-2 | On writes, an `Origin` or `Referer` that is present must be on the allowlist. `Origin: null` is refused. | Implemented | `src/findback_backend/api/middleware.py` (`OriginGuardMiddleware._refusal`, `origin_of`); `tests/backend/api/test_middleware.py::test_foreign_origin_or_referer_is_refused_on_writes`, `::test_origin_of` |
| CS-3 | CORS is not configured, so no other site can read API answers or send the custom header. | Implemented | `src/findback_backend/main.py` (`create_app`); `tests/architecture/test_api_boundaries.py::test_cors_is_not_configured_and_the_session_verifier_is_the_default` |
| CS-4 | Login CSRF: Google sign-in is bound to its own `state` cookie. The email forms and the dev login accept the backend's own origin on their paths only, and refuse a cross-site post before signing in. | Implemented | `tests/backend/api/test_google_sign_in.py::test_state_from_another_sign_in_is_refused`, `::test_callback_without_the_state_cookie_is_refused`; `tests/backend/api/test_dev_login.py::test_cross_site_login_is_refused_before_signing_in`, `::test_backend_origin_is_allowed_on_the_dev_login_path_only`, `::test_the_production_origin_guard_adds_the_backend_for_the_email_forms_only` |
| CS-5 | `GET /auth/logout/complete` checks `Origin` and `Referer` like a write and needs a signed, single-use ticket valid for 60 seconds. | Implemented | `src/findback_backend/main.py` (`guarded_paths`); `src/findback_backend/auth/logout_tickets.py`; `tests/backend/api/test_logout.py::test_complete_from_a_foreign_origin_is_refused`, `::test_a_ticket_works_once`, `::test_forged_tickets_are_refused` |
| CS-6 | Streamlit's own XSRF protection is on. | Implemented | `.streamlit/config.toml`; `tests/architecture/test_infrastructure.py::test_streamlit_listens_on_loopback_only_with_xsrf_protection` |
| CS-7 | Requests without `Origin` and `Referer` are accepted when they carry the bearer token and the client header (server-to-server). The logout completion accepts a missing `Referer`. | Partial: by design, documented | `tests/backend/api/test_middleware.py::test_allowed_or_absent_origin_passes`; `tests/backend/api/test_logout.py::test_complete_with_no_or_an_allowed_origin_works`; known issue "Logout without a `Referer`" |

## 4. Authorization

Architecture sections 5.7 and 7.2 (OWASP A01, Broken Access Control).

| ID | Control | Status | Evidence |
|---|---|---|---|
| AZ-1 | Every rule is a pure policy function, with no I/O, and each rule ported from the original Firestore rules has a test. | Implemented | `src/findback_backend/policies/`; `tests/architecture/test_policies_pure.py`; `tests/architecture/test_policy_rules_coverage.py`; `tests/backend/unit/policies/` |
| AZ-2 | Rules that depend on other documents are checked against state re-read inside a Firestore transaction. | Implemented | `src/findback_backend/services/`; `tests/backend/integration/test_api_rules_scenarios.py`; `tests/backend/integration/test_concurrency.py` |
| AZ-3 | Routers reach data only through the services, so no route can skip a policy. | Implemented | `tests/architecture/test_api_boundaries.py::test_routers_never_reach_past_the_services`; `tests/architecture/test_persistence_boundaries.py` |
| AZ-4 | Firestore client access is denied completely. Only the backend, through the Admin SDK, reads or writes. | Implemented | `firestore.rules`; `tests/backend/integration/test_rules_deny_all.py::test_client_reads_and_writes_are_denied` |
| AZ-5 | Policy rule IDs never reach clients. | Implemented | `src/findback_backend/api/errors.py`; `tests/architecture/test_api_boundaries.py::test_rule_ids_are_found_by_the_leak_check`; `tests/backend/api/test_errors.py::test_every_deny_reason_is_mapped` |
| AZ-6 | Development-only routes (dev login, Diagnostics) do not exist in production, and Diagnostics require sign-in. The frontend hides their links in production. | Implemented | `tests/architecture/test_routes.py::test_diagnostics_do_not_exist_in_production`, `::test_diagnostics_require_sign_in`; `tests/frontend/test_production_links.py::test_production_has_no_diagnostics_page` |

| AZ-7 | Account export returns only the caller's own data: their posts and proof notes, the claims they made, their chats with only their own messages, their notifications and their reports. | Implemented (2026-12-18) | `src/findback_backend/services/account.py`; `tests/backend/api/test_account.py::test_export_returns_the_callers_own_data_only`, `::test_export_and_delete_need_sign_in`; `tests/backend/integration/test_account_sessions.py::test_export_holds_the_users_own_data_and_nobody_elses` |
| AZ-8 | Account deletion needs sign-in, the client header and the exact word `DELETE`; it revokes every session before it changes data, keeps the other side of shared claims and chats (anonymised), and the reserved `deleted-account` ID can never be a session's user. | Implemented (2026-12-18) | `src/findback_backend/api/routers/me.py`; `tests/backend/api/test_account.py::test_only_the_exact_confirmation_word_deletes`, `::test_delete_needs_the_client_header`, `::test_delete_revokes_then_deletes_data_then_the_sign_in_record`, `::test_an_auth_outage_before_revocation_deletes_nothing`; `tests/backend/integration/test_account_sessions.py::test_deletion_removes_her_data_and_keeps_the_others_side`, `::test_the_sign_in_record_is_gone_and_a_new_sign_in_is_a_new_account` |
| AZ-9 | Reports of a post or a chat are write-only: only a signed-in caller can file one, in their own name and once per idempotency key, and nobody can read reports through the API. The item page offers "Report this post" only to signed-in users who did not post it (2026-12-18, parity with the original). | Implemented | `src/findback_backend/policies/reports.py`; `tests/backend/unit/policies/test_rules_scenarios.py::test_rules_original_reports_are_create_only`; `tests/backend/integration/test_api_reports.py::test_signed_in_user_creates_a_report_once_per_key`, `::test_reports_need_sign_in_a_key_and_a_valid_body`, `::test_reports_cannot_be_read_back`; `tests/frontend/test_claims_pages.py::test_another_users_post_can_be_reported`, `::test_own_post_has_no_report_form_but_points_to_my_posts`, `::test_a_guest_is_not_offered_a_report_form` |

Streamlit's `session_state` is never used for authorization: the frontend may import only
`streamlit`, `httpx`, `findback_contracts` and the standard library
(`tests/architecture/test_import_boundaries.py`). Every decision is made again by the backend
on each request (AU-1 to AU-4).

## 5. Private resources answer 404

Architecture section 5.7: a non-member gets `404`, so the existence of a private resource is not
revealed. The tests in `tests/backend/integration/` run on the emulators (`-m integration`);
the others run offline.

| ID | Resource | Status | Evidence |
|---|---|---|---|
| PR-1 | Item secrets (read and write) | Implemented | `tests/backend/integration/test_api_items.py::test_secret_is_visible_to_the_owner_only`; `tests/backend/integration/test_api_rules_scenarios.py::test_rules_original_protects_item_secrets_for_the_owner_only`; `tests/backend/unit/policies/test_policy_secrets.py::test_a_secret_is_never_revealed_to_non_owners` |
| PR-2 | Claims | Implemented | `tests/backend/integration/test_api_claims.py::test_strangers_get_404_for_a_claim` |
| PR-3 | Chats and their messages | Implemented | `tests/backend/integration/test_api_chats.py::test_participants_see_the_chat_strangers_get_404` |
| PR-4 | Notifications | Implemented | `tests/backend/integration/test_notifications.py::test_only_the_recipient_can_mark_read` |
| PR-5 | AI scam check on a chat | Implemented | `tests/backend/api/test_ai_endpoints.py::test_scam_check_is_for_participants_only` |

## 6. Input validation and output encoding

OWASP A03 (Injection) and A04 (Insecure Design).

| ID | Control | Status | Evidence |
|---|---|---|---|
| IV-1 | Every request model refuses unknown fields (`extra="forbid"`) and has length limits taken from one shared module. | Implemented | `src/findback_contracts/common.py` (`WriteModel`); `src/findback_contracts/limits.py`; `tests/architecture/test_contract_models.py::test_model_configuration`; `tests/backend/unit/test_contracts_limits.py` |
| IV-2 | Validation errors never echo the input. Every error body has exactly `code`, `message` and `requestId`. | Implemented | `src/findback_backend/api/errors.py`; `tests/backend/api/test_errors.py::test_validation_errors_never_echo_the_input`, `::test_error_body_has_exactly_the_three_fields` |
| IV-3 | An unhandled error answers `500 internal_error` with no details; the details go to the server log only. | Implemented | `src/findback_backend/api/middleware.py` (`RequestContextMiddleware`); `tests/backend/api/test_middleware.py::test_unhandled_errors_are_500_without_details` |
| IV-4 | The frontend escapes user text before rendering HTML, and escapes IDs before putting them in API paths. | Implemented | `src/findback_frontend/ui/components.py` (`escape`); `tests/frontend/test_pages.py::test_user_text_is_escaped_in_cards`; `tests/frontend/test_chats.py::test_message_text_is_never_rendered_as_html`; `tests/frontend/test_claims_pages.py::test_claims_page_lists_both_sides_without_html_injection`; `tests/frontend/test_api_client.py::test_item_ids_are_escaped_in_the_path` |
| IV-5 | No query language is built from user text: Firestore is reached through the Admin SDK with typed values. | Implemented | `src/findback_backend/repositories/`; `tests/architecture/test_persistence_boundaries.py` |
| IV-6 | Response security headers. The API sends `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, `Referrer-Policy: no-referrer` and `X-Frame-Options: DENY` on every response, a restrictive `Content-Security-Policy` unless the route sets its own (sign-in pages) or it is the dev-only docs page, and `Strict-Transport-Security` when the public URL is HTTPS. | Partial: in the container nginx adds headers to Streamlit's pages (`deploy/nginx.conf.template`, checked locally 2026-12-23); no public host has been checked | `src/findback_backend/api/middleware.py` (`SECURITY_HEADERS`, `DEFAULT_CSP`); `tests/backend/api/test_middleware.py::test_every_response_has_security_headers_and_a_fresh_request_id`; `tests/backend/api/test_security_headers.py::test_every_response_refuses_framing_and_gets_the_default_csp`, `::test_production_settings_send_hsts` |

## 7. Upload limits

Architecture section 8.4 and decision P5-7 (OWASP: File Upload cheat sheet).

| ID | Control | Status | Evidence |
|---|---|---|---|
| UL-1 | Each route has its own body limit: 64 KB by default, 448 KB for items, 512 KB for describe, and 10 MB plus 64 KB for photo uploads. `Content-Length` is checked before reading, and bodies without it are counted while they are read. | Implemented | `src/findback_backend/api/middleware.py` (`BodyLimitMiddleware`); `tests/backend/api/test_middleware.py::test_bodies_over_the_default_limit_are_413`, `::test_streamed_bodies_without_length_are_counted`, `::test_non_ascii_or_signed_content_length_is_400_not_500` |
| UL-2 | A photo upload is `multipart/form-data` with exactly one file named `photo` of at most 10 MB. Each text field is at most 32 KB and may be sent only once. | Implemented | `src/findback_backend/api/uploads.py` (`read_photo_upload`); `tests/backend/api/test_photos.py::test_file_limit_is_ten_megabytes`, `::test_malformed_uploads_fail_validation`, `::test_a_field_sent_twice_is_refused` |
| UL-3 | The image format is detected from the content (JPEG, PNG or WebP only), never from the name or declared type. The pixel count (at most 50 million) is checked before any pixel is decoded. | Implemented | `src/findback_backend/imaging/decode.py`; `tests/backend/unit/imaging/test_decode.py::test_other_formats_are_refused_whatever_they_claim`, `::test_pixel_cap_is_checked_before_decoding`, `::test_garbage_is_refused`, `::test_truncated_images_are_refused` |
| UL-4 | At most 50 blur areas per photo, checked by both the server and the frontend. | Implemented | `src/findback_contracts/limits.py` (`PHOTO_REGIONS_MAX`); `tests/backend/api/test_photos.py::test_at_most_fifty_regions`; `tests/frontend/test_photo_review.py::test_more_than_the_maximum_of_areas_is_refused_on_approval` |
| UL-5 | Streamlit's upload limit equals the backend's photo limit. | Implemented | `.streamlit/config.toml`; `tests/architecture/test_infrastructure.py::test_streamlit_upload_limit_matches_the_backend_photo_limit` |

## 8. Memory handling

| ID | Control | Status | Evidence |
|---|---|---|---|
| MH-1 | A photo upload is held in memory only and never written to a temporary file. | Partial: proven by source only, with no test. Starlette's parser uses `SpooledTemporaryFile(max_size=spool_max_size)`, and a size of 0 never rolls over to disk | `src/findback_backend/api/uploads.py` (`_InMemoryParser.spool_max_size = 0`) |
| MH-2 | At most 2 image jobs run at once per app. Further requests wait without holding a thread. | Implemented | `src/findback_backend/api/routers/photos.py` (`MAX_IMAGE_JOBS`); `tests/backend/api/test_photos.py::test_at_most_two_image_jobs_run_at_once`; `tests/backend/api/test_ai_endpoints.py::test_a_waiting_ai_call_does_not_hold_an_image_job` |
| MH-3 | JPEGs are decoded at reduced scale. Running out of memory is reported as an error, not as "bad image". | Implemented | `src/findback_backend/imaging/decode.py` (`image.draft`, `decode_photo`); `tests/backend/unit/imaging/test_decode.py::test_running_out_of_memory_is_not_called_a_bad_image` |
| MH-4 | The frontend never keeps a photo or its blur preview in the session. | Implemented | `src/findback_frontend/views/report.py`; `tests/frontend/test_photo_review.py::test_no_photo_is_ever_kept_in_the_session`, `::test_areas_from_the_browser_are_clipped_and_bad_ones_skipped` |
| MH-5 | Peak memory per upload. | Partial: a 10 MB upload can still use far more memory while it is decoded; documented | Known issue "Photo uploads can use a lot of memory" |

## 9. EXIF and photo privacy

Architecture section 8.4.

| ID | Control | Status | Evidence |
|---|---|---|---|
| PP-1 | The decoded image is rebuilt from its pixels, so EXIF, GPS, comments and colour profiles are dropped. The exported JPEG is written from pixels only. | Implemented | `src/findback_backend/imaging/decode.py`; `src/findback_backend/imaging/export.py`; `tests/backend/unit/imaging/test_decode.py::test_no_metadata_survives_decoding`; `tests/backend/unit/imaging/test_redact_export.py::test_export_is_a_clean_jpeg` |
| PP-2 | Only a reviewed, redacted thumbnail can be stored with an item. The original is never stored. | Implemented | `src/findback_backend/services/items.py` (`verify_approval`); `tests/backend/integration/test_items_persistence.py::test_create_refuses_a_thumbnail_without_a_valid_approval`; `tests/backend/integration/test_api_items.py::test_thumbnail_approval_over_http_for_create_and_replace` |
| PP-3 | A photo classified as an ID or card is never approved. | Implemented | `src/findback_backend/security/photo_tokens.py` (`issue_approval_token`); `tests/backend/api/test_photos.py::test_ids_and_cards_are_blocked`; `tests/backend/unit/test_photo_tokens.py::test_id_or_card_is_never_approved` |
| PP-4 | The AI gets the small, clean image, never the upload. Describe accepts only the caller's approved thumbnail. | Implemented | `tests/backend/api/test_ai_endpoints.py::test_the_ai_gets_the_small_clean_image_not_the_upload`, `::test_describe_accepts_only_the_callers_approved_thumbnail` |

## 10. Photo tokens and signed tokens

Architecture sections 5.4 and 8.4.

| ID | Control | Status | Evidence |
|---|---|---|---|
| PT-1 | All server tokens use HMAC-SHA256 with a separate key per purpose and a key ID for rotation. The signature is compared in constant time before the payload is read. | Implemented | `src/findback_backend/security/tokens.py` (`TokenSigner`); `tests/backend/unit/test_tokens.py::test_signature_is_compared_in_constant_time`, `::test_no_purpose_verifies_as_another`, `::test_key_rotation_keeps_old_tokens_until_the_old_key_is_removed`, `::test_expired_check_runs_only_after_the_signature` |
| PT-2 | A check token (15 minutes) is bound to the user and the original's SHA-256. An approval token (30 minutes) is bound to the user and the exact thumbnail. | Implemented | `src/findback_backend/security/photo_tokens.py`; `tests/backend/unit/test_photo_tokens.py::test_check_token_is_bound_to_user_and_photo`, `::test_approval_is_bound_to_user_and_thumbnail`, `::test_approval_expires_after_thirty_minutes`; `tests/backend/api/test_photos.py::test_check_token_attacks_are_refused` |
| PT-3 | Tokens hold hashes only, never image data. Error messages never contain the token. | Implemented | `tests/backend/unit/test_photo_tokens.py::test_tokens_and_messages_hold_no_image_data`; `tests/backend/unit/test_tokens.py::test_error_message_never_contains_the_token` |
| PT-4 | Logout tickets are used once. Firestore stores only `sha256(token ID)`, never the ID. | Implemented | `src/findback_backend/services/auth_tickets.py`; `tests/backend/integration/test_logout_sessions.py` (checks the document ID is the hash); `tests/backend/api/test_logout.py::test_a_ticket_works_once` |
| PT-5 | An approval token can be used more than once within its 30 minutes, by the same user and for the same thumbnail. The tokens are stateless. | Partial: by design, documented | Known issue "An approval can be used more than once" |

The signing key is covered under SE-2.

## 11. Rate limits

Architecture section 7.3, decision A2 (OWASP API4, Unrestricted Resource Consumption).

| ID | Control | Status | Evidence |
|---|---|---|---|
| RL-1 | AI endpoints allow 10 requests a minute per signed-in user (all AI endpoints together) and 5 per network address when signed out. Excess requests get `429` with `Retry-After`. | Implemented | `src/findback_backend/api/rate_limit.py`; `tests/backend/api/test_rate_limit.py::test_a_user_has_ten_requests_a_minute_over_all_ai_endpoints`, `::test_signed_out_callers_have_five_requests_a_minute_per_address`, `::test_parallel_requests_never_exceed_the_limit`; `tests/architecture/test_routes.py::test_exactly_the_ai_routes_are_rate_limited` |
| RL-2 | Forwarded headers are never trusted. The local backend runs with `--no-proxy-headers` and binds to loopback only. | Implemented | `src/findback_backend/api/rate_limit.py` (`address_key`); `tests/backend/api/test_rate_limit.py::test_forwarded_headers_are_never_trusted`; `tests/architecture/test_infrastructure.py::test_the_local_backend_binds_to_loopback_and_ignores_forwarded_headers` |
| RL-3 | At most 4 AI calls run at once, and a daily cap applies to Gemini calls. | Implemented | `src/findback_backend/ai/limits.py`; `tests/backend/unit/ai/test_limits.py::test_at_most_four_calls_run_and_the_next_is_refused_at_once`, `::test_the_daily_cap_is_exact_under_parallel_use` |
| RL-4 | Limits live in one process and are lost on restart. All signed-out users behind one proxy share one limit. | Partial: documented | Known issues "Rate limiting is per process" and "AI limits are simple, in-memory counts" |
| RL-5 | Rate limits on non-AI endpoints: item, claim and message writes, sign-in and logout. | Partial (2026-12-17): every signed-in write outside the AI routes has a limit of 60 a minute per user (`WRITE_LIMIT`, `429 rate_limited` with `Retry-After`). It covers items (create, replace, delete, secret), claims (submit, decide), chat messages, block, return, reports and `/photos/redact`. The limit is in-process (RL-4), checked after authentication, and separate from the AI limit. Not limited, on purpose: logout and marking notifications read, so a limit can never stop someone signing out. Email sign-in is limited per address and in total (AU-11, 2026-12-23). The Google flow and the dev-only login are not: they have no per-user key before sign-in, and a per-network-address limit would put every user behind the proxy in one bucket (RL-4) | `src/findback_backend/api/rate_limit.py` (`limit_writes`); `tests/backend/api/test_rate_limit.py::test_a_user_has_sixty_writes_a_minute_over_all_write_endpoints`, `::test_a_signed_out_write_is_refused_before_it_is_counted`, `::test_write_and_ai_limits_are_counted_apart`; `tests/architecture/test_routes.py::test_exactly_the_writes_have_the_write_limit` |

## 12. Secrets and configuration

Architecture section 4 (OWASP A02, Cryptographic Failures, and A05, Security Misconfiguration).

| ID | Control | Status | Evidence |
|---|---|---|---|
| SE-1 | Keys and secrets in settings are `SecretStr` and never appear in `repr` or dumps. A refused configuration names its problems but never the values given (`hide_input_in_errors`, added 2026-12-17). Before that, the refusal printed at startup could end with a secret's value, such as the Gemini key. | Implemented | `src/findback_backend/settings.py`; `tests/backend/unit/test_settings.py::test_secrets_are_not_shown_in_repr`, `::test_a_refused_configuration_never_shows_secret_values` |
| SE-2 | Production requires a token signing key of at least 32 UTF-8 bytes, an OAuth client, `https` URLs, a non-`demo-` project and no emulator variables. Mixed configurations fail at startup. | Implemented | `src/findback_backend/settings.py`; `tests/backend/unit/test_settings.py::test_prod_requires_token_signing_key`, `::test_signing_key_shorter_than_32_utf8_bytes_is_refused`, `::test_prod_refuses_any_emulator_variable_in_environment`, `::test_prod_requires_https_origin`; `tests/architecture/test_routes.py::test_create_app_refuses_unsafe_environment` |
| SE-3 | Unknown settings are refused. Emulator settings must not come from a `.env` file alone. The test profile refuses real AI keys. | Implemented | `tests/backend/unit/test_settings.py::test_unknown_settings_are_refused`, `::test_emulator_values_from_env_file_alone_are_refused`, `::test_test_profile_refuses_gemini_key` |
| SE-4 | Secret, credential, key, model and log files are ignored by Git. Only `.env.example` is tracked. | Implemented | `.gitignore`; `tests/architecture/test_infrastructure.py::test_sensitive_files_are_ignored_by_git`, `::test_only_the_example_environment_file_is_not_ignored`, `::test_no_secret_model_or_log_file_is_tracked` |
| SE-5 | The API documentation (`/api/docs`, OpenAPI) is switched off in production. | Implemented | `src/findback_backend/main.py`; `tests/architecture/test_routes.py::test_api_documentation_is_disabled_in_production` |
| SE-6 | `/health` is public and reveals nothing. | Implemented | `tests/architecture/test_routes.py::test_health_is_public_and_reveals_nothing` |
| SE-7 | Production secret storage and key rotation (a secret manager). | N/A: no production deployment exists (D7). Rotation is supported by key IDs (PT-1) | Architecture section 4 |

## 13. Logging and telemetry

OWASP A09, Security Logging and Monitoring Failures.

| ID | Control | Status | Evidence |
|---|---|---|---|
| LG-1 | The server makes every request ID itself; an ID sent by the client is never trusted. | Implemented | `src/findback_backend/api/middleware.py` (`RequestContextMiddleware`); `tests/backend/api/test_middleware.py::test_every_response_has_security_headers_and_a_fresh_request_id` |
| LG-2 | The application's own logs hold no tokens, image data, prompts or user content. | Implemented: since 2026-12-17 uvicorn's access log is filtered too, so the logout ticket and Google's `code` and `state` no longer appear in it (it still shows paths, known issue "The server's access log shows request paths") | `tests/backend/api/test_access_log.py::test_the_app_installs_the_filter_and_query_strings_are_dropped`; `tests/backend/api/test_photos.py::test_logs_hold_no_token_or_image_data`; `tests/backend/api/test_ai_endpoints.py::test_logs_hold_no_user_content`; `tests/backend/unit/ai/test_router.py::test_nothing_private_is_logged_or_shown`; `tests/backend/unit/auth/test_logout_tickets.py::test_ticket_messages_never_hold_the_ticket`; `tests/backend/unit/ai/test_gemini.py::test_an_error_quoting_the_key_or_prompt_reveals_neither` |
| LG-3 | FastAPI and Streamlit telemetry is off. | Implemented | `src/findback_backend/main.py` (`TELEMETRY_DISABLED`); `tests/architecture/test_no_telemetry.py`; `tests/architecture/test_infrastructure.py::test_streamlit_sends_no_usage_statistics` |
| LG-4 | A security audit trail, monitoring and alerting. | Open: refusals are logged at info level, but there is no audit log, log shipping or alerting | `src/findback_backend/auth/sessions.py` (`logger.info` on refusal) |

## 14. AI prompt injection and AI privacy

Architecture sections 8.1 to 8.3 (OWASP Top 10 for LLM Applications: LLM01 Prompt Injection,
LLM02 Sensitive Information Disclosure and LLM05 Improper Output Handling).

AI is off by default. These controls are proven against fakes in the suites; the local models
were also run live on loopback (acceptance reports), and Gemini never was.

| ID | Control | Status | Evidence |
|---|---|---|---|
| AI-1 | Instructions are fixed text in the system role. User data goes into the user message as JSON inside `<untrusted_…>` tags, with every character that could imitate a tag escaped. | Implemented | `src/findback_backend/ai/untrusted.py` (`untrusted_json`); `tests/backend/unit/test_untrusted_text.py::test_untrusted_json_cannot_hold_a_tag`; `tests/backend/unit/ai/test_tasks.py::test_hostile_text_stays_inside_its_json_string`, `::test_instructions_are_the_same_whatever_the_data`; `tests/backend/unit/ai/test_gemini.py::test_instructions_go_to_the_system_role_and_data_to_the_user_message` |
| AI-2 | Model replies must be structured JSON that follows each task's schema. Anything else counts as "unavailable" and a fallback is used. | Implemented | `src/findback_backend/ai/parsers.py`; `tests/backend/unit/ai/test_tasks.py::test_malformed_replies_are_unavailable`, `::test_every_required_field_must_be_there_with_its_type` |
| AI-3 | Model output is limited: invented IDs are dropped, the model's free advice is never shown, and keywords are shown as plain text. | Implemented | `tests/backend/unit/ai/test_tasks.py::test_invented_and_repeated_ids_are_dropped`, `::test_a_warning_keeps_its_reasons_but_never_the_models_advice`; `tests/frontend/test_smart_search.py::test_keywords_from_a_model_are_shown_as_plain_text` |
| AI-4 | Content marked `PRIVATE` never reaches a cloud provider. The router checks first and the Gemini provider checks again. A violation is never turned into a fallback. | Implemented | `src/findback_backend/ai/privacy_guard.py`; `src/findback_backend/ai/router.py`; `tests/backend/unit/ai/test_router.py::test_cloud_modes_refuse_a_private_part_before_any_call`, `::test_a_privacy_violation_is_never_turned_into_a_fallback`; `tests/backend/unit/ai/test_gemini.py::test_private_content_never_reaches_the_sdk` |
| AI-5 | Item secrets and claim answers can never enter a prompt: AI code cannot load stored documents, and only public item fields are sent. | Implemented | `tests/architecture/test_ai_boundaries.py::test_ai_code_never_reaches_stored_documents`; `tests/backend/unit/ai/test_tasks.py::test_only_public_item_fields_are_sent`; `tests/backend/api/test_ai_endpoints.py::test_a_secret_cannot_even_be_sent_to_ownership_questions` |
| AI-6 | Cloud AI needs explicit consent for each use: each smart search, AI match check and photo suggestion (owner decision Q7, 2026-12-18), and each request for ownership questions or a scam check (2026-12-23; contact details and numbers are removed from the messages first). Without it these stay on the server's own AI. Consent is withdrawn after every use, whether it succeeded or failed. | Implemented | `tests/backend/api/test_ai_endpoints.py::test_matches_are_public_and_stay_on_the_server_without_consent`, `::test_consent_lets_one_check_prefer_the_cloud`, `::test_only_a_json_true_is_consent`, `::test_m0_matching_never_reaches_gemini_without_consent`; `tests/backend/unit/ai/test_tasks.py::test_task_modes`; `tests/frontend/test_pages.py::test_consent_covers_one_ai_check_only`; `tests/frontend/test_photo_review.py::test_cloud_consent_covers_one_suggestion_only`; `tests/backend/api/test_ai_endpoints.py::test_search_without_consent_stays_local`, `::test_search_without_consent_falls_back_to_keywords_never_to_the_cloud`; `tests/frontend/test_smart_search.py::test_consent_is_withdrawn_after_a_successful_search`, `::test_consent_is_withdrawn_after_a_failed_search` |
| AI-7 | Ollama may run only on loopback, or on a private network when a flag allows it. Public, link-local and metadata addresses are always refused, and the Gemini SDK refuses environment variables that redirect it. | Implemented | `src/findback_backend/security/ollama_url.py`; `tests/backend/unit/test_settings.py::test_ollama_public_address_is_always_refused`, `::test_ollama_special_addresses_are_always_refused`; `tests/backend/unit/ai/test_gemini.py::test_sdk_client_refuses_an_environment_that_steers_the_sdk` |
| AI-8 | A model can still be misled within its own answer, for example by ranking a match wrongly or missing a scam. | Partial: residual risk; outputs are advisory and checked by the rules above | Known issues "An AI can still be fooled" and "Ollama must not use its own cloud" |
| AI-9 | A photo suggestion never names a person: a title or description that mentions one is left empty and listed in `withheldFields` (found live 2026-12-18: the local photo model named the hiker in 3 of 3 photos with people). | Partial: a whole-word list, so an unusual word can pass; measured 0 of 10 suggestions mentioning a person after the fix (`docs/vision_evaluation.md`) | `src/findback_backend/ai/tasks/describe_photo.py`; `tests/backend/unit/ai/test_describe_people.py::test_the_task_reader_applies_the_rule_to_the_models_answer`, `::test_person_words_count_only_as_whole_words`; `tests/frontend/test_photo_review.py::test_the_caption_says_which_fields_were_left_out_for_naming_a_person` |

## 15. Dependency security

OWASP A06 (Vulnerable and Outdated Components) and A08 (Software and Data Integrity Failures).

| ID | Control | Status | Evidence |
|---|---|---|---|
| DS-1 | Dependencies are pinned in `uv.lock`, which holds a SHA-256 hash for each package. Tests check that the lock matches `pyproject.toml`. | Implemented | `uv.lock`; `tests/architecture/test_locked_dependencies.py`; `uv lock --check --offline` (resolved 91 packages, lock unchanged, Phase 8.8 criterion I1) |
| DS-2 | The test run cannot reach the network except loopback (`--allow-hosts`). Live suites need an explicit opt-in. | Implemented | `pyproject.toml`; `tests/test_network_guard.py`; `tests/architecture/test_infrastructure.py::test_the_test_run_keeps_its_guards`; `tests/architecture/test_live_suite.py` |
| DS-3 | Optional SDKs (Gemini) are loaded only by their provider, and the app starts with cloud AI off without them. | Implemented | `tests/architecture/test_ai_boundaries.py::test_the_gemini_sdk_is_loaded_only_by_the_gemini_provider`; `tests/backend/api/test_ai_endpoints.py::test_without_the_sdk_the_app_starts_with_cloud_ai_off` |
| DS-4 | A known-vulnerability scan (for example `pip-audit`). | Partial: `uv audit --frozen` (built into uv 0.13, no new dependency; experimental) checks `uv.lock` against OSV; run by hand before each release and in the CI workflow (DS-5). On 2026-12-23 it reported one finding, GHSA-rr9w-vmjp-9cg9 (a crash in Pillow's `ImageMath`, no fixed version): not reachable, because neither FindBack nor its dependencies use that module. It is ignored only until a fix exists | `docs/pending_decisions.md` section B7; `.github/workflows/checks.yml` |
| DS-5 | Continuous integration that runs these checks on every push. | Partial (2026-12-18, owner decision B7 option a): `.github/workflows/checks.yml` runs Ruff, the format check, strict mypy, the offline suite and `uv audit` with read-only permissions and every action pinned to a commit SHA. It runs on every push to `main` and `phase-*` branches. The emulator suite stays local | `tests/architecture/test_infrastructure.py::test_every_action_is_pinned_to_a_commit_sha`, `::test_ci_runs_the_offline_checks_only_with_read_access` |
| DS-6 | Integrity of downloaded model weights (YOLOX). | Built and tested (V2); exercised with the real OpenCV Zoo YOLOX-S file on 2026-12-17, whose SHA-256 matched the published value. `scripts/fetch_detector_model.py` checks size and SHA-256 before the file is put in place. The model file is read once (at most 256 MB), its SHA-256 is compared in constant time with the pinned `FINDBACK_DETECTOR_MODEL_SHA256`, and only those same bytes are loaded; a missing, oversized, mismatching or unloadable file gives no detector. The app never downloads a model. The file is loaded once, at startup; Diagnostics cannot reach the loader (D13, 2026-12-18), and a corrupted copy was refused live (Phase 13 run C) | `src/findback_backend/vision/factory.py`; `tests/backend/unit/vision/test_onnx_yolox.py::test_a_verified_model_is_loaded_from_the_hashed_bytes`, `::test_an_oversized_model_is_never_hashed_or_loaded`; `tests/backend/unit/vision/test_null_detector.py::test_a_model_whose_checksum_does_not_match_is_never_loaded`; `tests/architecture/test_vision_boundaries.py::test_diagnostics_only_look_at_the_detector_the_app_built`; `tests/backend/unit/services/test_diagnostics.py::test_a_report_never_reads_the_model_file_again` |

## Remaining risks, in priority order

1. **Production sign-in is not fully verified (AU-8, SC-5, SC-6).** 6B-2, a real Google sign-in
   in a browser over HTTPS, and the U2/U4 browser checks are still open. There is no
   deployment, so there is no HSTS and no single-host reverse proxy yet.
2. **Rate limits are in-process (RL-4).** The counts are lost on restart, and many addresses
   together can still use up the shared daily AI allowance.
3. **Browser hardening headers on Streamlit's pages come from nginx (IV-6).** They were checked in
   the local production container on 2026-12-23, not on a public host.
4. **Email addresses are not verified before use (AU-11).** Registration sends a verification
   email, but an unverified account can post.
5. **No audit trail or alerting (LG-4).** uvicorn's access log no longer prints query strings
   (LG-2, 2026-12-17), but it still shows paths and client addresses.
6. **Documented design limits:**
   - An approval token can be reused within 30 minutes (PT-5).
   - A session created in the same second as a logout survives it (known issue "A session
     created in the same second as a logout survives it").
   - Requests without `Origin` or `Referer` are accepted (CS-7).
   - Peak memory per upload is high (MH-5).
7. **AI behaviour is proven against fakes in the suites (section 14).** The local models were
   run live but prompt-injection resistance against a real model has not been measured, and
   the local photo model's privacy check missed every person in its test photos (AI-9 and
   `docs/vision_evaluation.md`), so the user's own photo review stays the protection.
8. **MH-1 has no test.** That uploads stay in memory rests on the source and on Starlette's
   behaviour. A Starlette upgrade could change it unnoticed.

## Verification

On 2026-12-17:
- A script checked every path and every `file::test` cited above; each one exists.
- The security tests cited in this document were run (see the Phase 13 A4 report).
- No application code, test, dependency or setting was changed to write this checklist.

# Decisions waiting for the owner

Each entry is a decision that the code cannot make by itself. For each one, this document gives the facts, the options and a recommendation. Nothing here has been decided, except B1, which is marked as decided.

**Date:** 2026-12-17.

## B1: YOLOX weights (V0) — decided 2026-12-17

See `docs/yolox_licence_review.md`.

- **Decided:** the owner chose the OpenCV Zoo export of YOLOX-S (option E, section 6 of the review), whose publisher states Apache 2.0 for the file. The official YOLOX-Tiny weights (options A to D) were not downloaded.
- **Still open for a deployment:** whether to switch detection on for real users. It stays off by default; Megvii itself has not stated a weights licence (issues #1865 and #1915), and FindBack relies on the OpenCV Zoo's statement.

## Q1 and B6: retention periods (privacy Q1)

No retention period is configured, and none may be invented.

**What a decision needs**
- A period, or "until the user deletes it", for each of:
  - items;
  - claims;
  - chats and messages;
  - notifications;
  - reports;
  - idempotency records;
  - used logout tickets.
- Who may change those periods.

**How it would be applied**
- Firestore TTL policies on a timestamp field, configured at deployment (`docs/deployment_readiness.md`, D-8).
- Idempotency records and logout tickets already hold an expiry time as a Firestore timestamp (`expiresAt`; for idempotency records since 2026-12-17, see known issue "Idempotency records are cleaned up lazily"). A TTL policy on that field is therefore purely technical.
- **Recommended first step:** a TTL policy on `idempotencyRecords.expiresAt` and `authTickets.expiresAt`. Each record is useless after its own expiry (24 hours, and 60 seconds for logout tickets), so this sets no new period. The periods for items, claims, chats, notifications and reports remain the owner's choice.

## Q2: account deletion and export (privacy Q2)

**Decided 2026-12-18: option (c).** Built as amendment AD1 (`docs/architecture.md`): `GET /me/export`
and `POST /me/delete`, on the Privacy page under "Your data", with a typed confirmation. Tested
against the Firestore and Auth emulators. What it does not cover is in `docs/known_issues.md`
("Account deletion: what it does not cover"). The options as they were presented:

**Options**
- **(a)** Nothing. Document a manual request process through the course staff.
- **(b)** "Delete my account": removes the user's items, secrets and notifications, anonymises their messages and claims, and revokes their sessions.
- **(c)** Option (b) plus a JSON export of the user's own data.

**Recommendation:** (a) for the course submission, (b) before any real campus use. Option (b) changes the data model of claims and chats (anonymisation), so it needs an architecture amendment.

## Q7: consent for cloud AI in matching and "Suggest details" (privacy Q7)

- **Today:** the approved design (A2) sends public item data to Gemini without asking each time, once Gemini is switched on. Smart search asks for consent for each search.
- **Options**
  - **(a)** Keep it as it is, and state it on the Privacy page.
  - **(b)** Add a consent checkbox like smart search's.
- **Recommendation:** (b), if Gemini is ever enabled. While Gemini is off (it is off now, B3), the question has no effect.

## B3: live AI

Enabling Gemini needs an API key and approval of the provider terms (privacy Q3). Enabling Ollama needs a local installation. Both are off today.

- **Today, without any change:** with no Gemini key and no Ollama model set, nothing is ever sent to an AI. Photo check, describe and matching answer "unavailable", and smart search uses the keyword parser.
- **Recommendation for the release:** keep both off, and set `FINDBACK_AI_PROVIDERS_ENABLED=false` explicitly in production. A key added to the host later by mistake then still sends nothing.
- **If Gemini is enabled later**, in this order:
  1. decide Q7 (recommended: option b, consent per use);
  2. approve the provider terms (privacy Q3);
  3. set a daily cap (`FINDBACK_GEMINI_DAILY_CAP`);
  4. run the live check with approval (`docs/live_verification.md`).
- **Ollama:** the app does not call it yet: no models are chosen, and that choice needs its own approval. Nothing to decide for the release.

## B7: dependency scanning and CI

**Dependency scanning (DS-4)**
- `uv` 0.13 has a built-in `uv audit` command (experimental), which checks `uv.lock` against the OSV database. **No new dependency is needed.**
- **Run on 2026-12-17:**
  - Command: `uv audit --frozen`.
  - Result: "Found no known vulnerabilities and no adverse project statuses in 90 packages".
  - The lockfile was unchanged.
  - The run sent only package names and versions to osv.dev.
- **Decided 2026-12-18:** in CI on every push (below), and locally before a release.

**Continuous integration (DS-5)**
- **Decided 2026-12-18: option (a), offline checks.** `.github/workflows/checks.yml` runs on
  every push to `main` and `phase-*` and on pull requests: `uv sync --frozen`, Ruff, the format
  check, strict mypy, the offline suite (live rehearsal excluded) and `uv audit --frozen`.
- Read-only token (`permissions: contents: read`, `persist-credentials: false`), no secrets.
- Actions pinned to commit SHAs, each fetched and checked to be a commit (`git cat-file -t`) on
  2026-12-18: `actions/checkout` v7.0.1, `actions/setup-python` v7.1.0, `astral-sh/setup-uv`
  v10.4.2 (uv 0.13.13). `tests/architecture/test_infrastructure.py` fails if a step is unpinned.
- Ubuntu runner: GitHub's standard free minutes for the repository's plan apply.
- **Not yet run.** The workflow runs only once it is pushed, and nothing has been pushed. The
  suite has only been run on Windows; a first run on Linux may show platform differences.
- The emulator suite (option b) stays local.

## Commits and pushes

- **Pushes:** each push to `origin` needs the owner's approval. The seven completion-directive commits were pushed on 2026-12-17 with approval.
- **PR #1:** stays open and unmerged.

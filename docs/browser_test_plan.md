# Browser test plan (manual)

No automated browser test exists. Playwright is not installed, a Phase 11 decision, and adding it would be a new dependency. These checks need a person and an ordinary browser.

**Nothing in this plan has been carried out yet.**

Record for each run:
- the date;
- the browser and its version;
- the window width;
- the result of every step (pass, fail, or a note).

Never copy cookie values or tokens into the record.

## 0. Setup (local)

Start the Firebase emulators, the backend and Streamlit as in `docs/demo.md`. Optionally seed demo data with `scripts/seed_demo_data.py`. Open `http://localhost:8501`.

**Launch smoke check (2026-12-17, no browser):** these commands were run unchanged. `run_backend.ps1` started the emulators and uvicorn. `GET /api/v1/health` and `GET /api/v1/ready` answered 200. The seed script created 12 demo items. `run_frontend.ps1` started Streamlit: `/` and `/_stcore/health` answered 200, and the dev login form answered 200. This shows only that the servers start and answer. It is not a browser test, and no step below has been carried out.

## 1. Session and sign-in (U2, U4)

Follow `docs/live_verification.md`, section "Manual browser check for U2 and U4".

## 2. Shell and navigation (Batch 6)

| # | Step | Expected |
|---|---|---|
| N-1 | Look at the sidebar | Three labelled groups: Discover, My activity, Trust & safety. In development, Diagnostics appears under Trust & safety. |
| N-2 | Open each page from the sidebar | The current page is highlighted, a breadcrumb appears above the title, and the footer appears at the bottom. |
| N-3 | Signed in, with unread notifications | The account box shows "Notifications · N new". The link opens the Notifications page. |

## 3. Pages

| # | Page | Steps | Expected |
|---|---|---|---|
| P-1 | Dashboard (guest) | Open it | Hero, quick actions, "Campus at a glance" counts and recent items. No "Your activity" panel. |
| P-2 | Dashboard (signed in) | Open it | "Your activity" shows four counts. Each button opens My posts, Claims, Chats or Notifications. |
| P-3 | Browse | Search a word, then pick a category and a status | The count caption updates. "Clear filters" restores every filter. An empty result offers "Report a lost or found item". |
| P-4 | Item details | Open an item with a photo | The photo shows. A timeline shows Reported, Open for claims, Returned. With detection on (after V0) outlines and chips appear with "hints only". |
| P-5 | Report | Upload a photo, review it, add a blur area, approve, fill the form, publish | The preview updates live. "Use detected category" appears only after approval and only when detection found something. Publishing once creates one item. |
| P-6 | My posts | With one open and one returned post | The pills show the counts. The Open and Returned tabs list the right posts. Edit, Mark returned (with confirmation) and Delete (with confirmation) work. |
| P-7 | Claims | As the finder: Accept one claim; Decline another, then press "Keep it pending" | The tabs show the counts. Each card has a timeline. Decline asks for confirmation, and "Keep it pending" changes nothing. |
| P-8 | Chats | Send a message from two browsers (two accounts) | Messages appear within the polling interval. The status pill and the hand-over timeline update after Block or Mark returned. |
| P-9 | Notifications | With new and read notifications | "New" and "Earlier" groups, a type label with a colour, a dot on unread items. Open and "Mark all as read" work. |
| P-10 | Privacy and Diagnostics | Open them | The text matches what the app does. Diagnostics shows status labels only. |

## 3a. End-to-end workflows (two accounts)

Use two browser profiles (or one normal and one private window), each signed in through "Sign in (local demo)" with a different name: **Finder** and **Owner**.

| # | Workflow | Steps | Expected |
|---|---|---|---|
| W-1 | Sign-in and logout | Follow section 1, steps 1 to 5 | The sidebar changes between "Browsing as a guest" and "Signed in as", and back. |
| W-2 | Browse and smart search | As a guest, search "earbuds", then type "red keys" and press "Smart search" | Keyword results appear. Smart search says the server's keyword parser read the search, not an AI. Arabic text without the consent box is refused with an explanation. |
| W-3 | Lost report | Owner: report a **lost** item without a photo | The item appears in Browse and in Owner's My posts. |
| W-4 | Found report with photo | Finder: report a **found** item with a photo. "Check this photo", add a blur area, approve, then "Suggest details from the photo". Add ownership questions | The automatic check and "Suggest details" both say no AI provider is connected. Only the blurred thumbnail is published. Nothing in the form is filled in automatically. |
| W-5 | Detection review | On the report page after approval, and on the item page | With detection off (the default), no outlines or chips and no "Use detected category" button appear, and nothing says detection ran. With detection on (only after decision B1), outlines are labelled "hints only" and the category changes only when the user presses the button. |
| W-6 | Matching | Open Owner's lost item, press "Find possible matches" | The page says matching needs an AI provider that is not connected. No match is shown or invented. |
| W-7 | Claim | Owner: open Finder's item, answer the questions, send the claim. Finder: Claims, Accept | Owner sees "Your claim was sent". Finder sees the claim with Owner's answers. After Accept, both sides see a chat. |
| W-8 | Chat and hand-over | Exchange messages in both windows. Finder: "Mark returned" | Messages arrive within the polling interval. After Mark returned, the item shows Returned and the chat timeline shows the hand-over. "Block chat" (on another chat) asks for confirmation and stops sending on both sides. |
| W-9 | Notifications | Owner, after W-7 and W-8 | New notifications for the accepted claim and the messages. Opening one marks it read; "Mark all as read" clears the count. |
| W-10 | Privacy and settings | Open the Privacy page | It states what is protected and that no AI provider is connected. FindBack has no separate settings page. Account deletion and export are not available (decision Q2). |

## 4. Layout and accessibility

| # | Step | Expected |
|---|---|---|
| L-1 | Window widths 1280, 1024, 768, 480 and 375 px | No horizontal scrolling. Cards and columns stack, and buttons stay usable. |
| L-2 | Zoom to 200 % | Text stays readable and nothing overlaps. |
| L-3 | Keyboard only (Tab, Enter, Space) | Every control can be reached and has a visible focus ring. |
| L-4 | Turn on the system "reduce motion" setting | No animations. |
| L-5 | Browser developer tools, Console | No errors coming from FindBack's own markup. |

## 5. After a deployment

Repeat sections 1 to 4 on the HTTPS URL. Also:
- check that the session cookie is `__Host-findback_session` with Secure and HttpOnly;
- check the response headers (`docs/deployment_readiness.md`, D-3).

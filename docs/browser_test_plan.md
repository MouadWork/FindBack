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

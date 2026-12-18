# Browser test plan and results

The plan below lists the checks. Section 6 records the one run so far, on 2026-12-17, in a real Chrome browser driven by automation. A person has not yet repeated the checks by hand. Other browsers, real phones and screen readers are not covered (section 6.5).

No automated browser test is part of the repository. Playwright is not installed: that was a Phase 11 decision, and adding it would be a new dependency. The run in section 6 used a scratch script kept outside the repository (section 6.1).

Record for each run:
- the date;
- the browser and its version;
- the window width;
- the result of every step (pass, fail, or a note).

Never copy cookie values or tokens into the record.

## 0. Setup (local)

Start the Firebase emulators, the backend and Streamlit as in `docs/demo.md`. Optionally seed demo data with `scripts/seed_demo_data.py`. Open `http://localhost:8501`.

**Launch smoke check (2026-12-17):** these commands were run unchanged. `run_backend.ps1` started the emulators and uvicorn. `GET /api/v1/health` and `GET /api/v1/ready` answered 200. The seed script created 12 demo items. `run_frontend.ps1` started Streamlit: `/` and `/_stcore/health` answered 200, and the dev login form answered 200.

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
| P-8 | Chats | Send a message from two browsers (two accounts) | Messages appear within the polling interval. The status pill and the hand-over timeline update after "Block chat" or "Item handed over". |
| P-9 | Notifications | With new and read notifications | "New" and "Earlier" groups, a type label with a colour, a dot on unread items. Open and "Mark all as read" work. |
| P-10 | Privacy and Diagnostics | Open them | The text matches what the app does. Diagnostics shows status labels only. |

## 3a. End-to-end workflows (two accounts)

Use two browser profiles (or one normal and one private window), each signed in through "Sign in (local demo)" with a different name: **Finder** and **Owner**.

| # | Workflow | Steps | Expected |
|---|---|---|---|
| W-1 | Sign-in and logout | Follow section 1, steps 1 to 5 | The sidebar changes between "Browsing as a guest" and "Signed in as", and back. |
| W-2 | Browse and smart search | As a guest, search "earbuds", then type "red keys" and press "Smart search" | Keyword results appear. Smart search says the server's keyword parser read the search, not an AI, and names any colour filter it applied. Arabic text without the consent box is refused with an explanation. |
| W-3 | Lost report | Owner: report a **lost** item without a photo | The item appears in Browse and in Owner's My posts. |
| W-4 | Found report with photo | Finder: report a **found** item with a photo. "Check this photo", add a blur area, approve, then "Suggest details from the photo". Add ownership questions | The automatic check and "Suggest details" both say they are unavailable (they need an AI that reads photos). Only the blurred thumbnail is published. Nothing in the form is filled in automatically. |
| W-5 | Detection review | On the report page after approval, and on the item page | With detection off (the default), no outlines or chips and no "Use detected category" button appear, and nothing says detection ran. With detection on (`run_backend.ps1 -DetectorModel`, section 8), outlines are labelled "hints only" and the category changes only when the user presses the button. |
| W-6 | Matching | Open Owner's lost item, press "Compare details (no AI)", then "Find possible matches" | The simple match lists candidates with the details that agree and differ, under its own label. Without an AI, the AI check says "The AI check is unavailable on this server right now. No result is guessed or invented." and nothing is shown in its place. With local AI on (section 8), results name the model that rated them. |
| W-7 | Claim | Owner: open Finder's item, answer the questions, send the claim. Finder: Claims, Accept | Owner sees "Your claim was sent". Finder sees the claim with Owner's answers. After Accept, both sides see a chat. |
| W-8 | Chat and hand-over | Exchange messages in both windows. Finder: "Item handed over" | Messages arrive within the polling interval. After the hand-over, the item shows Returned and the chat timeline shows it. "Block chat" (on another chat) asks for confirmation and stops sending on both sides. |
| W-9 | Notifications | Owner, after W-7 and W-8 | New notifications for the accepted claim and the messages. Opening one marks it read; "Mark all as read" clears the count. |
| W-10 | Privacy and settings | Open the Privacy page | It states what is protected and that no AI provider is connected. FindBack has no separate settings page. The page says that account deletion and data export are not available (decision Q2). |

## 4. Layout and accessibility

| # | Step | Expected |
|---|---|---|
| L-1 | Window widths 1280, 1024, 768, 480 and 375 px, with the sidebar open and closed | No horizontal scrolling. Cards and columns stack, and buttons stay usable. |
| L-2 | Zoom to 200 % | Text stays readable and nothing overlaps. |
| L-3 | Keyboard only (Tab, Enter, Space) | Every control can be reached and has a visible focus ring. |
| L-4 | Turn on the system "reduce motion" setting | No animations. |
| L-5 | Browser developer tools, Console | No errors coming from FindBack's own markup. |

## 5. After a deployment

Repeat sections 1 to 4 on the HTTPS URL. Also:
- check that the session cookie is `__Host-findback_session` with Secure and HttpOnly;
- check the response headers (`docs/deployment_readiness.md`, D-3).

## 6. Results of the run on 2026-12-17

### 6.1 Environment and method

- **Browser:** Google Chrome 158.0.8127.109, headless, with a new empty profile. Windows 11 Pro.
- **Driver:** a scratch Python script outside the repository, using the Chrome DevTools protocol over `127.0.0.1:9222` and the `websockets` package already in the virtual environment. No new dependency. The script clicks with real mouse events, types with keyboard events and uploads through the file input.
- **Accounts:** five isolated browser contexts, each with its own cookies: Guest, Finder ("Fiona Finder"), Owner ("Omar Owner"), Tess and Eve. All are development sign-ins on the Auth emulator.
- **Servers:** `scripts/run_backend.ps1` (emulators, project `demo-findback-dev`, loopback only) and `scripts/run_frontend.ps1`, with the demo data seeded. No production service, AI provider or external network was used.
- **Width:** 1280 × 900 px unless a step says otherwise.
- **Evidence:** screenshots are kept locally in `D:\dev-tmp\findback-python\bt\shots\`. They contain only test data, and they are not committed.

### 6.2 Defects found and fixed

Each fix has a regression test, and each was confirmed in Chrome afterwards.

| # | Defect (where found) | Fix | Commit |
|---|---|---|---|
| D-1 | After the dev sign-in, Chrome blocked the redirect back to Streamlit. The CSP was `form-action 'self'`, and that directive also governs the redirect after a form post. The session was set, but the tab stayed on the sign-in page (W-1). | The form page allows `'self'` and the frontend origin. | `9b7ba6b` |
| D-2 | "Sign in" and "Finish signing out" opened a **new tab** (`st.link_button`), so the first tab stayed stale: still a guest after signing in, still "Signed in as" after signing out (W-1, architecture U4). | Same-tab links (`components.auth_link`). | `e9938e8` |
| D-3 | Every new connection from Streamlit to `localhost` waited about 2.3 s for IPv6 before falling back to IPv4. Browse results appeared about 2 s late, with nothing shown meanwhile (W-2). | IPv4 loopback transport for a `localhost` backend. One request measured 2,363 ms before the fix and 3 ms after it. | `4aff3b8` |
| D-4 | Button labels were painted with the text colour: dark text on blue primary buttons, and an unreadable "Sign out" in the sidebar (W-1). | Labels take their button's colour. | `e9938e8` |
| D-5 | "red keys" found nothing, without saying why. The keyword parser had added a colour filter, and the page shows no colour control (W-2). | The smart-search caption names the colour filter and how to remove it. The filter itself matches the original app. | `e9938e8` |
| D-6 | The photo review checkbox read "…shows no face, do…", and "Remove" showed as "R…". Long labels inside columns were cut off (W-4). | Labels wrap, and the column is wider. | `e9938e8` |
| D-7 | The "Suggest details" notice appeared below "Publish report", away from its button (W-4). | Shown once, next to the button. | `e9938e8` |
| D-8 | Opening another user's chat by URL said "This item does not exist" (W-8). | "This conversation does not exist or is not one of yours." It reveals nothing either way. | `e9938e8` |
| D-9 | The Privacy page did not say that account deletion and data export are missing (W-10). | It now states this as a current limitation, without promising anything. | `e9938e8` |
| D-10 | "Mark returned" was cut off on My posts at 1024 and 768 px (L-1). | Action labels wrap. | `e9938e8` |
| D-11 | At 768 px and below, the collapsed-sidebar button covered the breadcrumb, and it was nearly invisible on the dashboard hero (L-1). | The page starts below the button. | `e9938e8` |
| D-12 | With the sidebar open at 768–1000 px, columns stayed side by side in a main area under 640 px wide. Filters read "Lo" and "All c", and text spilled out of the Privacy panels (L-1). | Columns stack by the main area's own width. | `e9938e8` |
| D-13 | The "UNREAD NOTIFICATIONS" stat label ran past its card at 768 px (L-1). | Stat cards stack their icon on narrow screens, and labels wrap. | `e9938e8` |
| D-15 | With the backend stopped, the pages said "Start the backend and try again" and the sidebar said "Backend offline". That is developer wording, and production users would see it too (found in an extra check, section 6.4). | "The FindBack server cannot be reached right now. Please try again in a moment." and "Server unreachable". | `8938431` |
| D-14 | The designed current-page style (blue bar, white label) never applied. Its CSS waited for `aria-current="page"`, which Streamlit 1.68 does not set: the current link differs only by a generated class. The current page had only Streamlit's faint background (N-2). | The app wraps the current page's link in a container keyed `fb-nav-current`, and the theme styles that. Rechecked on Dashboard, Browse, Claims and Privacy. | `7dea1dc` |

### 6.3 Workflow results

| # | Result | What was observed |
|---|---|---|
| W-1 | **PASS** (after D-1, D-2, D-4) | "Sign in (local demo)" opened the form in the same tab and came back to `http://localhost:8501/` with "Signed in as Tess Temp". The cookie `findback_session` was HttpOnly and SameSite=Lax, without Secure (local http). "Sign out" then "Finish signing out" returned the same tab to "Browsing as a guest" and removed the cookie. The Guest context stayed a guest throughout. No console errors. |
| W-2 | **PASS** (after D-3, D-5) | "earbuds" found 2 items. "red keys" with Smart search set Category to Keys and showed "Read on the FindBack server by the keyword parser (no AI). Matched keywords: red, keys. Colour filter: red …". The result was 0 items, because the one keys item is recorded as Silver. Arabic text without consent showed the explanation. With consent it fell back to the keyword parser, and the box was unticked again. "Clear filters" restored every filter, Status "Returned" showed 2, and a nonsense search showed "No matching items" with the report button. More than 5 smart searches a minute from guests gave "Too many requests" (RL-4: all guests share one limit behind Streamlit). |
| W-3 | **PASS** | An empty submit showed field messages (title, colour, description). The lost report was published, and "View my report" showed it without the private detail. My posts listed it. A guest found it in Browse and did not see the private detail. |
| W-4 | **PASS** (after D-6, D-7) | "Check this photo" said the automatic check is unavailable. "Approve photo" stayed disabled until the review box was ticked. A blur area (20, 20, 200 × 70) appeared in the live preview over the label. The approved thumbnail was shown. "Suggest details" said an AI provider is needed and changed no field. The report was published, and the item page showed one image. |
| W-5 | **PASS** for detection off; **BLOCKED** for detection on | With detection off, no outlines, no "Detected" text and no "Use detected category" button appeared, on the report page or on the item page. Diagnostics: "No verified detection model can run on this server." Detection on needs YOLOX weights (decision B1). |
| W-6 | **PASS** | "Find possible matches" showed "Matching is unavailable: it needs an AI provider, and none is connected on this server yet. No result is guessed or invented." No match card appeared. A guest on Matches saw the sign-in prompt. |
| W-7 | **PASS** | The finder sees "This is your own post." on their item. A guest sees a sign-in prompt instead of the form. Empty and missing answers were refused per question. A double click on "Send my claim" created **one** claim (finder's list: Omar once). A second claim, by Tess, was declined after "Keep it pending" (which changed nothing) and a confirmation. Omar's claim was accepted. On the Sent tab, Omar saw "Accepted … Arrange the hand-over in the chat" and Tess saw "Not accepted". Answers were visible only to the finder. |
| W-8 | **PASS** (after D-8) | Messages went both ways. A message reached the other account 2.1 s after "Send", without a reload (polling every 5 s). A third user without chats who opened the chat URL saw "No chats yet". A user with chats saw the not-found text and none of the messages. "Item handed over" asked for confirmation, then showed "Marked as returned. Thank you!". Both sides lost the message box, the chat read "Closed: item returned", and the item showed Returned. On a second chat, "Block chat" asked for confirmation, then both sides showed "Blocked" without a message box. |
| W-9 | **PASS** | The Owner had 3 new notifications: claim accepted, new message, returned. "Open" on the accepted claim went to that chat (`/chats?id=…`), and the count fell to 2. "Mark all as read" set it to 0 and hid itself. A guest saw the sign-in prompt. |
| W-10 | **PASS** (after D-9) | The Privacy page text matches the behaviour seen in W-1 to W-9: HttpOnly sessions, server-side permissions, private details not shown, no account IDs, the photo steps, no AI provider. It now also states that account deletion and data export are missing. There is no settings page. |

Pages and navigation, from the same run:
- **PASS:** N-1, N-3, P-1 to P-3, P-5, P-7 to P-10.
- **P-4:** pass for the photo and the timeline (Reported, Open for claims, Returned). Detection on is blocked (B1).
- **P-6:** pass. The pills and tabs were right. Edit saved a new campus area. "Mark returned" moved the post to Returned. "Delete" asked first, "Cancel" kept the post, and "Yes, delete it" removed it.
- **N-2:** pass for the breadcrumb and the footer, and for the highlight after D-14. Streamlit's page links still do not set `aria-current`, so screen readers are not told which page is current (section 6.5).

### 6.4 Layout and accessibility results

| # | Result | What was observed |
|---|---|---|
| L-1 | **PASS** (after D-10 to D-13) | 11 pages at 1280, 1024, 900 and 768 px, with the sidebar open and closed: no horizontal scroll, no cut-off labels, no text outside its box and no app exception. The same held at 480 and 375 px (mobile emulation). One label is still cut short: a long item title on the chat-list button, where hovering shows the full title and the panel beside it shows it in full. |
| L-2 | **PASS** | 200 % zoom, emulated as a 640 px viewport at scale 2, on Dashboard, Browse, Report and Claims: no overflow and no exception. |
| L-3 | **PASS** | On Browse, Tab reached "Skip to main content", every sidebar link, Sign out, the search box, the consent box and its help, the type control, Category, Status, Campus area, "Clear filters" and every "View details", in that order. Every focused element showed a visible focus ring. Only "All" of the Lost/Found/All control took a Tab stop; the others are reached with the arrow keys (Streamlit's widget). |
| L-4 | **PASS** | With `prefers-reduced-motion: reduce`, 0 elements had a transition or animation. Without it, 19 did. |
| E-1 | **PASS** (after D-15) | Backend stopped, Streamlit running, as a guest: all 11 pages rendered with no exception, no horizontal scroll and no console error. Browse, the dashboard and the item page showed the unreachable message. The dashboard showed no counts at all, rather than zeros. The pages that need sign-in showed the sign-in prompt. With a signed-in session and then the backend stopped, 9 pages (including Report, Claims, Chats and Notifications) showed the same message, and the sidebar read "Server unreachable": no exception, no overflow, no console error. |
| L-5 | **PASS** | No console error came from FindBack's markup. Seen and not counted: 404s for `/<page>/_stcore/health` and `/_stcore/host-config` (Streamlit's own client checking base paths on a deep link), and "connection refused" while the frontend was being restarted. |

### 6.5 Not covered by this run

- Firefox, Safari and Edge; real phones and touch; screen readers. Streamlit page links lack `aria-current`.
- The production path over HTTPS: the `__Host-` cookie, HSTS, Google sign-in and the proxy headers (section 5). This needs a deployment.
- Detection on (B1), and every AI provider path (B3).
- A person repeating the checks by hand.

## 7. Final release verification (2026-12-17, at `d4327f8` plus fix `6c9c388`)

The whole journey was run again, in one script, against freshly started emulators with the 12 seeded demo items. Setup:
- **Browser:** headless Chrome 158, driven by a scratch script outside the repository. As in section 6, this is automated: **no person has carried out these checks by hand.**
- **Accounts:** five, each in its own browser context.
- **Width:** 1280 × 900 px unless a check says otherwise.

### 7.1 Results

59 checks were recorded. 54 passed on the first run. Of the 5 failures:
- **Script errors (3):**
  - The script did not open the claimant's "Sent" tab (W-7h, W-7i).
  - It looked for the delete confirmation in a hidden card (P-6).
  - Rerun with the script fixed, all three passed. P-6 used a new post.
- **Re-check (1):** the edit check (P-6a) was rerun on a new post with a fixed card lookup and passed.
- **Real defect (1):** L-1, fixed as D-16 and rechecked at every width.

| Area | Checks | Result |
|---|---|---|
| W-1 sign-in and sign-out | Guest sidebar. Same-tab dev sign-in for 4 accounts. The cookie `findback_session` is HttpOnly, SameSite=Lax and not Secure on local http. The guest has no session cookie. Same-tab sign-out removes the cookie | PASS |
| W-2 browse and search | "earbuds" finds 2 items. Smart search names the keyword parser and the colour filter. Arabic without consent is refused. An empty result offers to report | PASS |
| W-3 lost report | Field errors on an empty submit. Published. The item page and Browse hide the private details. My posts lists it | PASS |
| W-4 found report and uploads | A text file named `.jpg` is refused ("not a supported image"). The automatic check says unavailable. Approve stays disabled until the review box is ticked. Blur area added. The approved thumbnail is shown. "Suggest details" says no AI provider and changes nothing. Published | PASS |
| W-5 detection (off) | No "Detected" text and no "Use detected category", on the report page or the item page. Diagnostics: "No verified detection model can run on this server" | PASS; detection on is BLOCKED (B1) |
| W-6 matching | "Unavailable", no match invented. A guest is asked to sign in | PASS |
| W-7 claims | Own post: "This is your own post." Guest: no form. Per-question errors. A double click creates one claim. Keep it pending, decline, accept. Sent tab: "Accepted" and "Not accepted" | PASS |
| W-8 chat | Messages go both ways, and the reply arrived without a reload. A third user, and a user with other chats, cannot read the chat ("not one of yours"). Hand-over closes compose, and the item shows Returned. Block asks first and closes compose on both sides | PASS |
| W-9 notifications | 3 new. Open goes to the chat and the count drops by one. Mark all as read sets it to 0. A guest is asked to sign in | PASS |
| W-10 privacy | Protections and current limits stated | PASS |
| P-6 My posts | Edit saved. Cancel keeps the post. Mark returned asks first. Delete asks first; the post is gone, and a deleted item is gone for guests | PASS |
| N-2 | The sidebar marks the current page | PASS |
| L-1 | 10 pages at 1280, 1024, 768, 480 and 375 px: no overflow, no exception. The only cut labels were on the chat list (D-16); after the fix, none at any width | PASS after D-16 |
| L-2 | 200 % zoom on 8 pages: no overflow, no exception | PASS |
| L-3, L-4 | The first Tab reaches "Skip to main content". Reduced motion leaves 0 animated elements | PASS |
| L-5 | No console or JavaScript error from FindBack in any of the 5 contexts | PASS |
| E-1 | Backend stopped, as a guest and signed in (section 6.4) | PASS |

| # | Defect | Fix | Commit |
|---|---|---|---|
| D-16 | At 1024 and 768 px with the sidebar open, the chat list's single-line buttons cut the item title and hid the chat's status. | The buttons wrap. Test: `tests/frontend/test_chats.py::test_long_conversation_titles_wrap_instead_of_being_cut` | `6c9c388` |

### 7.2 Not verified

- **Not checked:**
  - a person repeating the checks by hand;
  - Firefox, Safari and Edge;
  - real phones and touch;
  - screen readers (Streamlit page links set no `aria-current`).
- **Blocked:**
  - detection on (B1; done later in section 8);
  - every real AI provider path (B3);
  - production Google sign-in, the `__Host-` cookie, HSTS and proxy headers over HTTPS (B4, B5).

## 8. Local AI and object detection in Chrome (2026-12-17)

**Setup.** `run_backend.ps1 -OllamaTextModel qwen2.5:1.5b -DetectorModel <file>` (Ollama
0.40.23 on 127.0.0.1:11434, the OpenCV Zoo YOLOX-S file), `run_frontend.ps1`, seeded demo
data, headless Chrome 158 at 1280 × 900. Photos: two public-domain Wikimedia Commons images
(a hiker with a backpack; two folding phones), kept outside the repository. One automated
run, 19 checks, all PASS; no person repeated them.

| # | Check | Result |
|---|---|---|
| L-1 | Diagnostics: "Local AI: Set up and ready", "A verified model is set up" | PASS |
| L-2 | Hiker photo: "backpack (41%)" listed; the person is not listed and becomes a blur suggestion; the automatic privacy check says it is unavailable; "Approve photo" stays disabled until the review box is ticked; no "not connected" wording | PASS |
| L-2 | After approval, "Use detected category: Bags" is offered and not applied; pressed, the report is published as Bags. "Suggest details" says no AI that reads photos is available | PASS |
| L-2 | The stored detection comes from the approved, blurred thumbnail: the backpack was blurred together with the person, so the item page lists nothing (API: `status ok`, no objects) | PASS |
| L-5 | Phones photo published without the suggested blur: the item page shows "Detected in photo" with "cell phone" as hints | PASS |
| L-3 | Smart search "black earbuds lost in the library": "Processed on the FindBack server (local AI)", keywords and the colour filter shown | PASS |
| L-4 | Lost "Black wireless earbuds": "Compare details (no AI)" lists "Wireless earbuds in a black case" with 5 matching details. "Find possible matches": "Ranked by qwen2.5:1.5b", labelled local AI with the warning that AI suggestions can be wrong | PASS |

**Observed quality, not a pass criterion.** The 1.5B model's ranking for the earbuds item
was a "weak match" for an unrelated post; over the loopback API it also missed the earbuds
pair once and gave wrong reasons for a water bottle. See `docs/known_issues.md`.

**Not covered:** a person repeating the run, other browsers, a local vision model (none is
approved), Gemini (no key).

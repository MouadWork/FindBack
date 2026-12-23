# FindBack local demo

Everything runs on this computer: the Firebase emulators (a `demo-` project), the
FastAPI backend and the Streamlit frontend. No production Firebase, no cloud AI and no
external service are used. Emulator data disappears when the backend stops.

By default local AI and object detection are off, and this guide describes that demo. Both
are optional, free and local: `docs/local_setup.md` explains how to add them with
`-OllamaTextModel` and `-DetectorModel`.

## Start

Open three PowerShell windows in the project folder.

1. **Backend** (emulators and API on http://localhost:8000). Wait for
   `Uvicorn running on http://127.0.0.1:8000`:

   ```powershell
   pwsh -NoProfile -File scripts\run_backend.ps1
   ```

2. **Demo data** (12 items labelled `[Demo]`, two of them returned). Run once after each
   backend start:

   ```powershell
   & "$env:USERPROFILE\.venvs\findback-python\Scripts\python.exe" scripts\seed_demo_data.py
   ```

3. **Frontend**, then open **http://localhost:8501** (use `localhost`, not `127.0.0.1`):

   ```powershell
   pwsh -NoProfile -File scripts\run_frontend.ps1
   ```

Stop with Ctrl+C in each window.

## What is real and what is not

| Feature | State |
|---|---|
| Dashboard counts, recent items | Real API data (`GET /items`) from the emulator |
| Browse, search, filters, item details | Real API (`GET /items`, `GET /items/{id}`) |
| Smart search (Browse) | Real endpoint (`POST /search/intent`). With no AI provider the server's keyword parser reads the search, and the page says so. Arabic script needs the "Allow cloud AI help for this search" box (otherwise the server refuses it and the page explains why); with no cloud AI connected, a consented search is still read by the keyword parser. The box is unticked again after every search |
| Sign-in | Email accounts in the Auth emulator (register, sign in, reset), and a development sign-in without a password |
| Report lost/found item | Real API (`POST /items`), validated by the shared contracts and the backend |
| Photo | Real privacy pipeline: `/photos/check`, user review, `/photos/redact`, signed thumbnail |
| Own blur areas | The user draws areas on the photo, moves, resizes and removes them, with undo and reset, and sees a live preview drawn by the browser (nothing stored). The server blurs them into the published thumbnail |
| Suggest details from the photo | Real endpoint (`POST /photos/describe`, approved thumbnail only). With no AI provider it answers "unavailable" and the page asks the user to fill in the details; it would only ever fill empty fields |
| Automatic sensitive-photo check | Answers "unavailable": it needs a local AI that reads photos, and none is set up |
| Matching | "Compare details (no AI)": real deterministic comparison (`GET /items/{id}/matches/simple`) listing the details that agree. "Find possible matches": real AI endpoint; says "unavailable" when no AI is switched on, and nothing is shown in its place |
| Demo items | Created by `scripts/seed_demo_data.py` through the API; badge "Demo data" |
| Ownership questions | Real endpoint (`POST /ai/ownership-questions`); example questions when no local AI is switched on |
| Diagnostics (sidebar, signed in) | Real endpoint (`GET /diagnostics`, dev/test only): backend and Firestore reachable, AI off, detection unavailable. Labels only |

## Three-minute demonstration

1. **Dashboard (30 s).** Live counts of open lost and found reports and returned items,
   from the API. Recent posts with "Demo data" badges.
2. **Browse (40 s).** Search "earbuds": the lost and the found earbuds appear. Type
   "red keys" and press "Smart search": the keyword parser on the server picks the
   category and keywords and says it was not an AI. Filter by category "Keys". Set
   status to "Returned". Open an item's details: the public view has no owner account
   ID and no private details.
3. **Matching (30 s).** Open the lost "Black wireless earbuds" and press "Compare details
   (no AI)": the found earbuds are listed with the details that agree (category, words,
   colour, area, date). Then "Find possible matches": without an AI the app says plainly
   that the AI check is unavailable. Nothing is invented.
4. **Report (60 s).** "Sign in (local demo)", enter a name and any email, come back.
   Report a found item. Optional photo: "Check this photo" (automatic check unavailable,
   so the user must review). Drag on the photo to blur an area and watch the preview, then
   remove it or keep it. Tick the review box, "Approve photo": only the blurred, server-signed thumbnail is published. "Suggest
   details from the photo" explains that no AI that reads photos is available. Submit an empty
   form once to show validation. Publish, then "View my report".
5. **Privacy & AI (30 s).** What is protected, where each kind of AI runs (local AI on
   the server; Gemini only with a key, never with private content), and that smart search
   reaches the cloud only with the consent box ticked.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Server unreachable" in the sidebar | Start `run_backend.ps1` and wait for "Uvicorn running". |
| Port 8080, 9099, 8000 or 8501 in use | Stop the old window, or find it: `Get-NetTCPConnection -LocalPort 8000 -State Listen`. |
| Signed in but the app still shows "guest" | Open the app at `http://localhost:8501`, not `127.0.0.1`. Then refresh. |
| "Sign-in failed" | The sign-in took too long or the emulator restarted; sign in again. |
| No items after a restart | Emulator data is not kept: run the seed script again. |
| Seed script "Refused" | It only runs against a local backend with development sign-in. |
| Java error when starting emulators | The Firestore emulator needs Java (installed: Java 23). |

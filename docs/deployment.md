# Deploying FindBack for free

This guide puts FindBack on a public HTTPS address, so that visitors only need a browser.
Nobody who uses the site installs Ollama, a model, Python or an emulator.

**State on 2026-12-23: prepared, not deployed.** The container was built and run locally in
production mode under the memory and CPU limits given below. It has never run on Render, never
talked to a real Firebase project in this form, and never called Gemini, because that needs
accounts and keys that belong to the owners. Section 6 lists what to check after the first
deployment. The same code did work with the real Firebase project from the owner's computer on
2026-12-25 (`FINDBACK_ENV=preview`, see the [README](../README.md#firebase)).

To let people try FindBack without deploying it, see [demo/README.md](../demo/README.md).

## 1. The chosen setup

```
Browser ── https ──> Render (free web service, one container)
                       nginx ──> /api/*      FastAPI (uvicorn, 1 worker)
                             └─> the rest    Streamlit
                                   │
                                   ├──> Firebase Authentication and Firestore (Spark plan)
                                   ├──> Gemini API (optional, free quota)
                                   └──  YOLOX-S, inside the container, on its CPU
```

| Option | Verdict |
|---|---|
| **Render, free web service, Docker** | Chosen. One host name for the API and the pages (the session cookie requires it), WebSockets, secret files, no payment for this plan. |
| Streamlit Community Cloud | Not suitable: it runs a Streamlit script only, so the API cannot be on the same address and the session cookie would not reach it. |
| Hugging Face Spaces | Docker Spaces needed a paid plan when checked in December 2026. |
| Koyeb | Has a small free service, but asks for a payment card first (December 2026). |
| Back4App Containers | Free without a card, but with 256 MB of memory. FindBack needs up to 477 MB. |
| GitHub Pages, Firebase Hosting | Static files only. They cannot run Python. |
| Firebase Cloud Functions, Cloud Run | Need the Blaze plan, which has billing enabled. |
| Any own server with Docker | Works with the same image. Set `FINDBACK_PUBLIC_URL` and put HTTPS in front. |

**Photos need no file storage.** The original is never kept. The approved thumbnail (at most
640 px and 220 KB) is stored inside its Firestore document, so nothing is lost when the
container restarts, and no storage bucket (which would need billing) is used.

## 2. Prepare Firebase (about 10 minutes, free Spark plan)

In the [Firebase console](https://console.firebase.google.com/):

1. Create a project. Stay on the **Spark** plan. Do not add a billing account.
2. **Build > Authentication > Sign-in method:** enable **Email/Password**.
3. **Build > Firestore Database:** create the database in production mode and choose a region.
4. **Project settings > General:** note the *Project ID* and the *Web API key*. The key
   appears once Authentication is on. If you restrict it in Google Cloud, allow the *Identity
   Toolkit API* and do not restrict it by website: the server uses it, not the browser.
5. **Project settings > Service accounts > Generate new private key.** This file gives full
   access to the project. Keep it out of the repository, chats and screenshots.
6. Publish the rules and indexes, from this folder:

   ```powershell
   firebase login
   firebase deploy --only firestore --project <your project ID>
   ```

   The rules refuse every browser access; only the server reads and writes. Without the
   indexes, filtered lists fail. They take a few minutes to build.

**Google sign-in is optional.** Without it, visitors use an email address and a password. To add it:

1. Enable **Google** under Authentication > Sign-in method.
2. In Google Cloud > APIs & Services > Credentials, open the OAuth client (type "Web
   application") and add the redirect URI `<public address>/api/v1/auth/google/callback`.
3. Set `FINDBACK_GOOGLE_OAUTH_CLIENT_ID` and `FINDBACK_GOOGLE_OAUTH_CLIENT_SECRET` on the host.
   Set both or neither: one alone stops the start.

## 3. Prepare Gemini (optional)

1. Create an API key in [Google AI Studio](https://aistudio.google.com/), in a project
   **without billing**. Without billing, a used-up quota is refused, never charged.
2. AI Studio shows the free limits of your key. Set `FINDBACK_GEMINI_DAILY_CAP` below the daily one.

Free quotas are limited, and Google can change them at any time. On the free plan Google may
use what it receives to improve its products, and people may read it. FindBack therefore asks
the visitor before each cloud request and never sends private details, claim answers or
original photos ([privacy.md](privacy.md)).

Without a key everything else works. Features that need an AI say that it is not available, and
search, the chat safety check and "Compare details" use fixed rules instead.

## 4. Deploy on Render

Create the service by hand. Render's [tutorial](https://render.com/docs/your-first-deploy) says
that this needs no payment.

1. In the [Render dashboard](https://dashboard.render.com/): **New > Web Service > Public Git
   Repository**. Enter the address of the repository and choose **Connect**.
2. **Language:** Docker. **Branch:** `main`. **Compute:** **Free**.
3. **Environment variables > Import from .env:** paste this block and replace the first three values.

   ```dotenv
   FINDBACK_FIREBASE_PROJECT_ID=your-project-id
   FINDBACK_FIREBASE_WEB_API_KEY=your-web-api-key
   FINDBACK_TOKEN_SIGNING_KEY=a-random-key
   GOOGLE_APPLICATION_CREDENTIALS=/etc/secrets/firebase-service-account.json
   FINDBACK_GEMINI_DAILY_CAP=200
   FINDBACK_DETECTOR_TILES=1
   ```

   This prints a random key: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
   For cloud AI, also add `FINDBACK_GEMINI_API_KEY`.
4. **Advanced > Secret Files:** add a file named exactly `firebase-service-account.json` and paste
   the content of the service account key. Without it the start fails.
5. **Advanced > Health Check Path:** `/api/v1/health`.
6. Deploy. The address is `https://<name>.onrender.com`. For a later version of the code, choose
   **Manual Deploy > Deploy latest commit**.

[render.yaml](../render.yaml) holds the same settings as a Render Blueprint. That way is shorter,
but it asked for a payment card when it was tried on 2026-12-24, although its only service is on
the free plan. FindBack needs no paid option: if Render asks for a card, cancel.

### Settings

| Variable | Needed | Where it comes from |
|---|---|---|
| `FINDBACK_FIREBASE_PROJECT_ID` | Yes | Firebase, project settings. A `demo-` project is refused |
| `FINDBACK_FIREBASE_WEB_API_KEY` | Yes | Firebase, project settings |
| `GOOGLE_APPLICATION_CREDENTIALS` | Yes | Path of the secret file: `/etc/secrets/firebase-service-account.json` on Render (preset) |
| `FINDBACK_TOKEN_SIGNING_KEY` | Yes | Generated by Render. Elsewhere: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `FINDBACK_PUBLIC_URL` | Own domain or another host | The public `https://` address. Render's own address is found automatically |
| `FINDBACK_GEMINI_API_KEY` | No | Google AI Studio. Without it, cloud AI is off |
| `FINDBACK_GEMINI_DAILY_CAP` | No | 200 in the Blueprint |
| `FINDBACK_GOOGLE_OAUTH_CLIENT_ID`, `..._SECRET` | No | Google Cloud, both or neither |
| `FINDBACK_DETECTOR_TILES` | No | 1 in the Blueprint; 2 finds more small objects and needs about five times the CPU |

`FINDBACK_ENV=prod` and the detector settings are part of the image. Emulator variables make the
start fail, so a development setup cannot be deployed by mistake. The start log names a missing
or unsafe setting and never prints its value.

### Another Docker host

```bash
docker build -t findback .
docker run -p 10000:10000 \
  -e FINDBACK_PUBLIC_URL=https://findback.example.org \
  -e FINDBACK_FIREBASE_PROJECT_ID=... -e FINDBACK_FIREBASE_WEB_API_KEY=... \
  -e FINDBACK_TOKEN_SIGNING_KEY=... \
  -e GOOGLE_APPLICATION_CREDENTIALS=/etc/secrets/firebase-service-account.json \
  -v /secure/firebase-service-account.json:/etc/secrets/firebase-service-account.json:ro findback
```

The user in the container has the ID 1000 and must be able to read the key file. HTTPS must end
in front of the container: the session cookie is refused over plain HTTP.

## 5. What to expect on the free plan

Measured locally with the same image (512 MB of memory, throwaway keys), not on Render:

| | Result |
|---|---|
| Memory when idle | 169 MB |
| Highest memory while detecting | 477 MB of 512 MB |
| Start until the API answers | 42 s with half a CPU |
| Object detection, one look | 1.4 CPU-seconds, so about 14 s with Render's 0.1 CPU (calculated) |
| Object detection, 2 x 2 parts | 16 to 17 s with half a CPU, so about 80 s with 0.1 (calculated); off in the Blueprint |

- **The service sleeps** after 15 minutes without visitors. Render needs about a minute to wake it,
  and FindBack's own start comes on top: up to about 3.5 minutes with 0.1 CPU (calculated from the
  table). Open the site well before a demonstration.
- **It is small.** It suits a demonstration and a handful of visitors at a time. Memory is
  close to the limit when two people check photos at once.
- **Quotas.** Render: 750 hours a month. Firestore on Spark: 50,000 reads and 20,000 writes a
  day. Past a quota, requests fail until it resets; nothing is billed on these plans. All
  figures were read in December 2026 and may change.
- **Limits against abuse** are built in: 10 AI requests a minute and 40 in 24 hours per user,
  5 and 60 per address when signed out, 60 writes a minute, 10 MB per photo, a daily Gemini cap
  for everybody together ([api.md](api.md)). They are counted in memory and restart with the service.

## 6. After the first deployment

Health checks: `GET /api/v1/health` (the process runs; Render uses it) and `GET /api/v1/ready`
(Firestore answers).

Go through this list once. None of it has been verified against real services yet:

1. `/api/v1/ready` answers 200.
2. Register with an email address, receive the verification email, sign out, sign in, reset the password.
3. Publish a post with a photo; choose one detected object; add a blur area; approve.
4. With a second account: find the post, claim it, accept, exchange messages, confirm the hand-over.
5. With a Gemini key: smart search, "Suggest details from the photo" and the match check, each
   with its consent box. Watch the usage in AI Studio.
6. Restart the service: accounts and posts must still be there.
7. If Google sign-in is configured: sign in with a real Google account.

## 7. If it does not start

| Log or symptom | Cause |
|---|---|
| `set FINDBACK_PUBLIC_URL` | Not on Render, and the public address is missing |
| `GOOGLE_APPLICATION_CREDENTIALS must name a readable...` | The secret file is missing or not named `firebase-service-account.json` |
| A list of setting names | Those settings are missing or unsafe |
| "Sign-in is not available right now" | Email/Password is not enabled, or the web API key is wrong or restricted by website |
| Browse shows an error, `/ready` is 200 | The Firestore indexes are not deployed or still being built |
| Nobody stays signed in | The site is opened on another address than the configured one, or without HTTPS |

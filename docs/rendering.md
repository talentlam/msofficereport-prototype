# High-fidelity slide previews (free, open source)

The UI shows slides two ways:

| Renderer | Fidelity | Where it runs | Cost |
|---|---|---|---|
| LibreOffice → PDF → pdf.js | close to PowerPoint (real text layout, fonts, charts) | a local `soffice`, or a [Gotenberg](https://github.com/gotenberg/gotenberg) service | free (MIT / MPL / Apache-2.0) |
| PptxViewJS (browser) | approximate | the browser | free (MIT) |

`otpl/preview.py` picks the first available: `OTPL_GOTENBERG_URL` → local `soffice` → none (browser fallback).
`/api/health` reports `"renderer": "gotenberg" | "libreoffice" | null`.

Vercel functions can't run LibreOffice (too large), so the hosted app needs a Gotenberg service somewhere else.

## Set it up on Google Cloud Run (free tier, ~10 minutes)

Cloud Run runs the public `gotenberg/gotenberg:8` image, scales to zero when idle and has a monthly free allowance
that covers prototype use. It needs a Google Cloud project with billing enabled (a card on file; you're only charged
beyond the free tier, and `--max-instances=1` keeps it small).

1. Open [Google Cloud Shell](https://shell.cloud.google.com) (a terminal in the browser; nothing to install) and pick
   or create a project:

   ```bash
   gcloud config set project YOUR_PROJECT_ID
   gcloud services enable run.googleapis.com
   ```

2. Make a password and deploy (Gotenberg checks it itself with `--api-enable-basic-auth`):

   ```bash
   PW=$(openssl rand -hex 16); echo "password: $PW"
   gcloud run deploy gotenberg --image=docker.io/gotenberg/gotenberg:8 --region=us-central1 \
     --port=3000 --memory=2Gi --cpu=1 --cpu-boost --min-instances=0 --max-instances=1 --concurrency=4 --timeout=60 \
     --allow-unauthenticated \
     --set-env-vars=GOTENBERG_API_BASIC_AUTH_USERNAME=otpl,GOTENBERG_API_BASIC_AUTH_PASSWORD=$PW \
     --command=gotenberg --args=--api-enable-basic-auth
   ```

   It prints a `Service URL` like `https://gotenberg-abc123-uc.a.run.app`. (`--allow-unauthenticated` only lets
   requests reach the service; Gotenberg still refuses any without the password.)

3. Check the password from Cloud Shell (an empty conversion request: `400` = password accepted, it just has no file;
   `401` = the password didn't match):

   ```bash
   URL=$(gcloud run services describe gotenberg --region=us-central1 --format='value(status.url)'); echo $URL
   curl -s -o /dev/null -w "%{http_code}\n" -u otpl:$PW -X POST $URL/forms/libreoffice/convert
   ```

4. In Vercel: Project `msofficereport-prototype` → Settings → Environment Variables (Production and Preview):

   | Name | Value |
   |---|---|
   | `OTPL_GOTENBERG_URL` | the Service URL |
   | `OTPL_GOTENBERG_USER` | `otpl` |
   | `OTPL_GOTENBERG_PASSWORD` | the password (mark it Sensitive) |

   Then redeploy (Deployments → ⋯ → Redeploy). Environment variables only apply to new deployments.

5. Check the live site: open `/api/preview/check`. It lays out a one-slide deck through Gotenberg and answers
   `{"ok": true, "seconds": …}`, or the error (`HTTP 401` = wrong password). `/api/health` shows
   `"renderer": "gotenberg"`, and in the app the caption under a slide says "Laid out by LibreOffice".

The first preview after an idle spell waits for a cold start (a few seconds); later ones are quick.

## Other hosts

Any Docker host works: run `gotenberg/gotenberg:8` with the same two `GOTENBERG_API_BASIC_AUTH_*` variables and
the command `gotenberg --api-enable-basic-auth`, and give it at least 1 GB of memory (LibreOffice). Locally:

```bash
docker run --rm -p 3000:3000 gotenberg/gotenberg:8
OTPL_GOTENBERG_URL=http://localhost:3000 uvicorn app:app --reload
```

A service behind a token-checking proxy instead of basic auth: set `OTPL_GOTENBERG_TOKEN` (sent as
`Authorization: Bearer …`).

## Fonts

The sample deck uses **Calibri**: PowerPoint has it, and every renderer here has its open twin **Carlito** (same
character widths) out of the box: LibreOffice and Gotenberg map Calibri to Carlito, the overflow estimator measures
with Carlito, and the browser preview loads Carlito as a web font. Same widths, same line breaks. Arial ↔ Liberation
Sans and Cambria ↔ Caladea work the same way. Aptos (Office's newer default) has no open twin: LibreOffice uses Noto
Sans instead and line breaks drift.

**Your own fonts: Setup → Fonts in the app.** Upload the .ttf/.otf files (one per weight and style). They're stored in
the Blob store (`fonts/`, or `.otpl/fonts` locally) and used:

- by the overflow estimator (synced to the function's /tmp; `fonts.add_font_dir`)
- by a local LibreOffice (`FONTCONFIG_FILE` in `qa.to_pdf`)
- in the browser preview (`@font-face` from `GET /api/fonts/{id}/file`)
- by Gotenberg, which downloads them when it starts. The Setup page shows the command, with your app's URL filled in:

  ```bash
  gcloud run services update gotenberg --region=us-central1 \
    --update-env-vars=OTPL_APP_URL=https://msofficereport-prototype.vercel.app \
    --command=sh --args='-c,D=$HOME/.local/share/fonts/otpl; A="$GOTENBERG_API_BASIC_AUTH_USERNAME:$GOTENBERG_API_BASIC_AUTH_PASSWORD"; mkdir -p $D; curl -fsS -u "$A" "$OTPL_APP_URL/api/fonts/list.txt" | while read n p; do curl -fsS -u "$A" "$OTPL_APP_URL$p" -o "$D/$n"; done; fc-cache -f $D; exec gotenberg --api-enable-basic-auth'
  ```

  It signs in to `/api/fonts/list.txt` with the Gotenberg user and password, which the app checks against
  `OTPL_GOTENBERG_USER` / `OTPL_GOTENBERG_PASSWORD`. If the app can't be reached, Gotenberg still starts, without them.
  After adding fonts, restart it (`--update-env-vars=OTPL_FONTS_REV=<anything new>`); it also refetches after idling.

**Check:** Setup → *Check the renderer and fonts* (`GET /api/preview/check?fonts=A,B`) lays out a line in each font
and reads the PDF's embedded fonts: *installed*, *same-width twin* (e.g. Calibri → Carlito) or *substituted*.

Check your font licence allows installing the fonts on a server (most brand licences cover this; some desktop
licences don't).

## Heavier alternatives (not used)

- **ONLYOFFICE Docs** (AGPL-3.0): a full browser editor with very good PPTX fidelity, but a ~4 GB server and the
  AGPL obligations. Worth it only if people should edit decks in the browser.
- **Collabora Online / CODE** (MPL-2.0): LibreOffice in the browser; the free CODE build limits connections.
- **Microsoft Graph** `?format=pdf` conversion: the real PowerPoint engine, but needs Microsoft 365.

# AI settings assistant

Set `ANTHROPIC_API_KEY` in the Vercel project's environment variables and redeploy; `/api/health` then reports
`"assistant": true` and the **AI** box in the component settings becomes active. Each request sends the template
settings (not the deck) and up to 4 sample rows of the focused table. Each request is billed to that Anthropic account.

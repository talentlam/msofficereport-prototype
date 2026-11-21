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

LibreOffice substitutes fonts it doesn't have. Gotenberg ships common open fonts (Liberation, Noto, …), which match
Arial, Calibri-sized and Times layouts closely. Microsoft's newer fonts (Aptos, used by the sample) aren't
redistributable, so they're replaced by a similar sans-serif and line breaks can differ slightly. For exact line breaks
with your own fonts, build `FROM gotenberg/gotenberg:8`, copy the licensed `.ttf` files to `/usr/local/share/fonts`,
and deploy that image instead.

## Heavier alternatives (not used)

- **ONLYOFFICE Docs** (AGPL-3.0): a full browser editor with very good PPTX fidelity, but a ~4 GB server and the
  AGPL obligations. Worth it only if people should edit decks in the browser.
- **Collabora Online / CODE** (MPL-2.0): LibreOffice in the browser; the free CODE build limits connections.
- **Microsoft Graph** `?format=pdf` conversion: the real PowerPoint engine, but needs Microsoft 365.

# AI settings assistant

Set `ANTHROPIC_API_KEY` in the Vercel project's environment variables and redeploy; `/api/health` then reports
`"assistant": true` and the **AI** box in the component settings becomes active. Each request sends the template
settings (not the deck) and up to 4 sample rows of the focused table. Each request is billed to that Anthropic account.

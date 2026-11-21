# High-fidelity slide previews (free, open source)

The UI shows slides two ways:

| Renderer | Fidelity | Where it runs | Cost |
|---|---|---|---|
| LibreOffice → PDF → pdf.js | close to PowerPoint (real text layout, fonts, charts) | a local `soffice`, or a [Gotenberg](https://github.com/gotenberg/gotenberg) service | free (MIT / MPL / Apache-2.0) |
| PptxViewJS (browser) | approximate | the browser | free (MIT) |

`otpl/preview.py` picks the first available: `OTPL_GOTENBERG_URL` → local `soffice` → none (browser fallback).
`/api/health` reports `"renderer": "gotenberg" | "libreoffice" | null`.

Vercel functions can't run LibreOffice (too large), so the hosted app needs a Gotenberg service somewhere else.

## Option 1: Google Cloud Run (free tier, scales to zero)

```bash
gcloud run deploy gotenberg --image=gotenberg/gotenberg:8 --port=3000 --memory=2Gi --cpu=1 \
  --allow-unauthenticated --max-instances=1 --region=us-central1
```

Then set the URL it prints in Vercel (Project → Settings → Environment Variables) and redeploy:

```
OTPL_GOTENBERG_URL=https://gotenberg-xxxx.a.run.app
```

Cold starts take a few seconds; the free tier covers prototype traffic. To keep it private, put it behind a proxy
that checks a bearer token and set `OTPL_GOTENBERG_TOKEN` (sent as `Authorization: Bearer …`).

## Option 2: Render, Fly.io or any Docker host

Run the image `gotenberg/gotenberg:8` (port 3000) and set `OTPL_GOTENBERG_URL` to it. Locally:

```bash
docker run --rm -p 3000:3000 gotenberg/gotenberg:8
OTPL_GOTENBERG_URL=http://localhost:3000 uvicorn app:app --reload
```

## Fonts

LibreOffice substitutes fonts it doesn't have. The sample uses Aptos; for exact line breaks install the deck's fonts
in the renderer image (build `FROM gotenberg/gotenberg:8` and copy `.ttf` files to `/usr/local/share/fonts`).

## Heavier alternatives (not used)

- **ONLYOFFICE Docs** (AGPL-3.0): a full browser editor with very good PPTX fidelity, but a ~4 GB server and the
  AGPL obligations. Worth it only if people should edit decks in the browser.
- **Collabora Online / CODE** (MPL-2.0): LibreOffice in the browser; the free CODE build limits connections.
- **Microsoft Graph** `?format=pdf` conversion: the real PowerPoint engine, but needs Microsoft 365.

# AI settings assistant

Set `ANTHROPIC_API_KEY` in the Vercel project's environment variables and redeploy; `/api/health` then reports
`"assistant": true` and the **AI** box in the component settings becomes active. Each request sends the template
settings (not the deck) and up to 4 sample rows of the focused table. Each request is billed to that Anthropic account.

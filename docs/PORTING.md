# Porting guide: moving off the prototype platform

The prototype runs on Vercel with Vercel Blob, a Postgres from the Vercel Marketplace, and a Gotenberg service for
previews. The preferred targets for the next stage are **Azure** (hosted) and **a local Linux dev machine**. These are
preferences, not requirements: everything platform-specific sits behind a few modules and environment variables, so
another platform means swapping those, not touching the engine.

**Rule of thumb:** change the modules in the right-hand column below; never the engine (`engine.py`, `render.py`,
`layout.py`, `text.py`, `flat.py`, `contract.py`, `ooxml.py`, `chartdata.py`). If a port seems to need an engine
change, stop and ask: it usually means a platform concern is leaking in.

## What stays and what can change

| Must not change (the product) | Can change (the platform) |
|---|---|
| `render()` is pure: template + manifest + payload in, deck + report out | Hosting: Vercel → Azure App Service / Container Apps, or a Linux VM |
| The flat data contract: single values or rows & columns | File store: Vercel Blob → Azure Blob Storage, or a local folder |
| Templates are logic-less `{{path\|formatter}}` | Database: Vercel Postgres → Azure Database for PostgreSQL, or SQLite locally |
| OOXML edited through python-pptx + lxml; slide changes through `ooxml.py` | Preview renderer: Gotenberg service → the same container on Azure, or local `soffice` |
| Lengths in EMU; structural check on every render | AI assistant: Anthropic API → the corporate AI gateway (optional feature) |
| No business calculations in the presentation layer | Auth: one shared API key → corporate single sign-on |
| The delivered .pptx is never altered for previews | Scheduled clean-up: Vercel cron → Azure scheduled job, or cron |
| The UI calls only public `/api/*` endpoints | Data source: an uploaded workbook in DuckDB → Snowflake (SQLAlchemy) |

## Platform seams

| Concern | Module | Prototype | Azure (preferred) | Local Linux |
|---|---|---|---|---|
| Platform behaviour | `otpl/hosting.py` | detects `VERCEL` | `OTPL_HOSTED=1`, `OTPL_DURABLE_DISK=0` | nothing to set |
| Large files (uploads, outputs) | `otpl/blobstore.py` | Vercel Blob (token or OIDC, browser uploads directly) | Azure Blob Storage: implement the same functions (see below) | not needed (no body limit) |
| Template files (content-addressed) | `otpl/objects.py` | `BlobObjects` | an Azure Blob implementation of the same interface | `LocalObjects` (`OTPL_OBJECTS_DIR`) |
| Template library metadata | `otpl/store.py` | Postgres (`DATABASE_URL`/`POSTGRES_URL`) | Azure Database for PostgreSQL (`OTPL_DATABASE_URL`) | SQLite (`OTPL_SQLITE_PATH`) or local Postgres |
| Fonts library | `otpl/fontlib.py` | Blob | Azure Blob (same pattern as objects) | local folder (`OTPL_FONT_DIR`) |
| Previews and PDFs | `otpl/preview.py` | Gotenberg (`OTPL_GOTENBERG_URL`) | Gotenberg as a container (Container Apps), same variable | `apt install libreoffice-impress` (detected automatically) |
| AI assistant (optional) | `otpl/assist.py` | `ANTHROPIC_API_KEY` | corporate gateway: `ANTHROPIC_BASE_URL` + key (the SDK reads both); leave unset to hide the feature | same, or unset |
| API key | `otpl/api.py` `require_key` | `OTPL_API_KEY` | replace with Entra ID (Azure AD) auth in front of, or inside, the app | unset (open) |
| Clean-up job | `/api/blob/cleanup` + `CRON_SECRET` | Vercel cron (`vercel.json`) | Azure Functions timer or Container Apps job calling the endpoint | not needed |
| Static UI | `public/` | Vercel CDN | served by the app (`OTPL_SERVE_UI`, on by default off Vercel) | served by the app |
| Build stamp | `hosting.build()` | Vercel git variables | `OTPL_BUILD_COMMIT`, `OTPL_BUILD_BRANCH`, `OTPL_BUILD_ENV` from the pipeline | local git checkout |
| Data store both workspaces read | `otpl/datastore.py` `source()`, `file()` | made-up tables in DuckDB | the firm's own data lake: anything with `run(sql, params)`, e.g. the SQLAlchemy source in `otpl/data.py` on Snowflake; `estate._tables()` lists its tables | the same made-up tables |
| Data warehouse (pull mode) | `otpl/data.py` | DuckDB over an uploaded workbook | Snowflake via `snowflake-sqlalchemy` (extra `[warehouse]`) | DuckDB |

### Replacing Vercel Blob with Azure Blob Storage
`blobstore.py` is the only module that knows about Vercel Blob. Its callers use: `enabled()`, `mode()`,
`read_upload(ref)`, `store_output(name, data, ext)`, `stream_output(pathname)`, `cleanup(max_age_hours)`, and the
upload hand-off (`issue_signed_token` / `client_token` / `handle_upload_event`) that lets the browser upload large
files straight to storage. On Azure:
- If the app runs where there is **no request-size limit** (App Service and Container Apps allow far more than 4 MB),
  the simplest port needs no browser hand-off at all: leave `OTPL_REQUEST_LIMIT_MB` unset and uploads go straight
  to the API. Only the library, fonts and outputs need a store.
- Otherwise, implement the same functions with `azure-storage-blob`, using a **user-delegation SAS** (managed
  identity) where the code now issues a Vercel client token, and teach `web/src/api.ts` (`toBlobRef`) to PUT to the
  SAS URL. Keep `uploads/` and `outputs/` short-lived (lifecycle rule) and `templates/` permanent.
- `tests/test_blob.py` pins the Vercel token format byte for byte; keep it while Vercel is in use, and add the
  equivalent tests for the Azure implementation.

### Database
SQLAlchemy Core, schema created on first use (`create_all`). For Azure Database for PostgreSQL set
`OTPL_DATABASE_URL=postgresql+psycopg://…?sslmode=require`. Before production, move to Alembic migrations (noted in
`store.py`). Run `tests/test_library.py` against it with `OTPL_TEST_POSTGRES`.

### Previews (LibreOffice)
LibreOffice can't run inside a serverless function, which is why the prototype calls a Gotenberg service
(`gotenberg/gotenberg:8`, MIT). On Azure, run it as a second container in the same Container Apps environment and
point `OTPL_GOTENBERG_URL` at its internal address; use `OTPL_GOTENBERG_USER/PASSWORD` or `OTPL_GOTENBERG_TOKEN` if it
is exposed. Or install `libreoffice-impress` in the app's own image and leave the variable unset. Upload the
corporate fonts through the Setup page (or bake them into the image) so previews match PowerPoint.

## A suggested Azure shape (one option, not a requirement)
- **Azure Container Apps:** one app container (`uvicorn app:app --host 0.0.0.0 --port 8000`, serves the UI) plus one
  Gotenberg container, internal ingress between them.
- **Azure Database for PostgreSQL – Flexible Server** for the library; **Azure Blob Storage** for files; **Key
  Vault** for secrets, reached with a **managed identity**.
- **Entra ID** authentication on the app (Container Apps built-in auth) instead of `OTPL_API_KEY`.
- A CI pipeline (GitHub Actions or Azure DevOps) that runs `pytest -q` with LibreOffice and Postgres, as
  `.github/workflows/ci.yml` does now, then builds and pushes the image.

A Dockerfile is not included yet; it is the first porting task (Python 3.12 slim + `pip install .` + `public/`;
add `libreoffice-impress` only if not using a Gotenberg container).

## Environment variables (all of them)

| Variable | Used by | Notes |
|---|---|---|
| `OTPL_HOSTED`, `OTPL_REQUEST_LIMIT_MB`, `OTPL_DURABLE_DISK`, `OTPL_SERVE_UI` | hosting.py | see `otpl/hosting.py` |
| `OTPL_BUILD_COMMIT`, `OTPL_BUILD_BRANCH`, `OTPL_BUILD_ENV` | build stamp | set by the pipeline |
| `OTPL_DATABASE_URL` (or `DATABASE_URL`, `POSTGRES_URL`) | store.py | default SQLite at `OTPL_SQLITE_PATH` (`.otpl/library.db`) |
| `OTPL_OBJECTS_DIR`, `OTPL_FONT_DIR`, `OTPL_FONT_STORE`, `OTPL_FONT_CACHE` | objects.py, fontlib.py, fonts.py | local folders |
| `OTPL_MAX_UPLOAD_MB` | blobstore.py | largest file through the store (default 30) |
| `OTPL_GOTENBERG_URL`, `OTPL_GOTENBERG_USER`, `OTPL_GOTENBERG_PASSWORD`, `OTPL_GOTENBERG_TOKEN` | preview.py | previews |
| `OTPL_API_KEY` | api.py | shared key; replace with SSO |
| `CRON_SECRET` | api.py | protects the clean-up endpoint |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` | assist.py | optional AI assistant; base URL for a gateway |
| `BLOB_READ_WRITE_TOKEN`, `BLOB_STORE_ID`, `VERCEL_BLOB_API_URL` | blobstore.py | Vercel only |
| `VERCEL`, `VERCEL_ENV`, `VERCEL_GIT_COMMIT_SHA`, `VERCEL_GIT_COMMIT_REF` | hosting.py | set by Vercel |

## Order of work for a port
1. Run `docs/ACCEPTANCE.md` on a local Linux machine first; everything must pass before touching the platform.
2. Write the Dockerfile; run the image locally with SQLite and local folders; re-run the acceptance checks.
3. Add Postgres (`OTPL_DATABASE_URL`) and Gotenberg (`OTPL_GOTENBERG_URL`); re-run.
4. Add Azure Blob behind `blobstore.py` / `objects.py` / `fontlib.py`, with tests.
5. Put Entra ID in front; retire `OTPL_API_KEY`.
6. Deploy; run the acceptance checks against the deployed URL; record decisions in `docs/HANDOFF.md`.

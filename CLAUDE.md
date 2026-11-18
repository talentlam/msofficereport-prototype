# msofficereport-prototype

Read docs/HANDOFF.md (decisions, state, gotchas, next steps), docs/PLAN.md (architecture) and README.md before changing anything.

## Rules
- `otpl.engine.render()` stays pure: (template bytes, manifest, payload) -> (bytes, report). No I/O, network or DB inside it.
- Templates are logic-less. Tokens are `{{path|formatter:arg}}`; never eval template text. New formatters go in `otpl/text.py` (`apply_filters` + `KNOWN_FILTERS`).
- Lengths are EMU internally; convert at the edges (`EMU_PER_PT`, `EMU_PER_INCH` in models.py).
- OOXML changes: use python-pptx first, then lxml on the part; never string-edit XML. Anything that adds/removes slides goes through `otpl/ooxml.py` (it keeps part names and relationships consistent).
- Every render runs `qa.structural_check`; a change in render/ooxml must keep `tests/test_engine.py` structural assertions green.
- Pagination logic lives in `otpl/layout.py` as pure functions; extend the property test in `tests/test_layout.py` when changing it.
- The API runs on Vercel. Authoring/render/diff endpoints are stateless; the template library keeps state only through `otpl/store.py` (SQLAlchemy Core: SQLite locally, Postgres hosted) and `otpl/objects.py` (content-addressed files), orchestrated by `otpl/library.py`. Never let engine code touch them. Manifest edits go through `otpl/manifest_ops.py` (validated, slot-id addressed). Keep request/response bodies under ~4 MB; larger files go through `otpl/blobstore.py` (`<field>_blob` form fields). `blobstore.client_token` (read-write-token stores) and `blobstore.presign` (token-less OIDC stores) must stay byte-identical to @vercel/blob's (tests/test_blob.py).
- The web UI may only call public `/api/*` endpoints.

## Commands
- `pip install -e ".[dev]"` then `pytest -q` (library tests on Postgres: `OTPL_TEST_POSTGRES=postgresql://user@host:port/postgres pytest -q tests/test_library.py`)
- `uvicorn app:app --reload` (UI at /, API docs at /api/docs)
- `cd web && npm install && npm run build` (writes public/; commit the result)
- `otpl render --qa ...` / `otpl diff ...` need LibreOffice (`soffice`) for QA and visual diffs.

## Deploy
Vercel project `msofficereport-prototype`, FastAPI preset, entrypoint `app.py`, static UI from `public/`. Pushing to `main` deploys.

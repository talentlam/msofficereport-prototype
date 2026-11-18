# Persistence and template versions (next milestone)

Nov 18, 2026. Design for the stateful half of M4: where files and metadata live, how a template version is put together, and how a template changes in small steps without rewiring the payloads, bindings, UI and client configurations that depend on it.

## Storage: what to connect

| What | Store | Why |
| --- | --- | --- |
| Files: template `.pptx`, rendered outputs, payload snapshots | **Vercel Blob, private store** | Already wired: `otpl/blobstore.py` does the client-upload handshake (byte-identical to `@vercel/blob`), reads by pathname and streams outputs. Connecting the store is a settings change: Storage → Create → Blob → private → connect to `msofficereport-prototype`. That adds `BLOB_READ_WRITE_TOKEN`. |
| Metadata: templates, versions, manifests, channels, bindings, renders | **Postgres** (Supabase or Neon, both on the Vercel Marketplace) | Manifests and reports are JSON, so `jsonb` fits. Use the **pooled** connection string (Supabase transaction pooler on port 6543, or Neon's `-pooler` host) with SQLAlchemy `NullPool`, because every Vercel invocation is a fresh process. SQLite with the same schema is used locally and in tests. |

Blob layout. The new prefixes are deliberately outside `uploads/` and `outputs/`, so the existing 24-hour cleanup cron never touches them:

```text
uploads/…                     transient (browser → API), deleted after 24h   (exists today)
outputs/…                     transient large render results, deleted after 24h (exists today)
templates/<sha256>.pptx       immutable, content-addressed: re-uploading the same file is free
payloads/<sha256>.json        payload snapshot per render (reproducibility, golden sets)
renders/<render_id>.pptx      kept outputs (retention policy per tenant later)
```

`blobstore.read_upload` only reads `uploads/`. It gains a `read_object(prefix, sha)` for `templates/` and `payloads/`, and a `promote(upload_path) -> sha` that copies a finished upload into `templates/<sha>.pptx`.

## Schema

```sql
templates          (id, slug UNIQUE, name, created_at)
template_versions  (id, template_id, version INT, parent_version INT NULL,
                    status TEXT CHECK (status IN ('draft','published','retired')),
                    template_sha TEXT,            -- blob templates/<sha>.pptx; shared by versions that only changed the manifest
                    manifest JSONB, contract JSONB, contract_hash TEXT,
                    compat TEXT,                  -- none | additive | breaking, vs parent_version
                    migrations JSONB,             -- {"rev_chart": "revenue_chart"} for breaking renames
                    regress JSONB,                -- last regression report (gate for publish)
                    created_by, created_at, published_at,
                    UNIQUE (template_id, version))
manifest_ops       (version_id, seq INT, op JSONB, author, at)       -- edit log of a draft (see below)
channels           (template_id, name, version_id, updated_at, PRIMARY KEY (template_id, name))   -- 'published', 'canary'
binding_sets       (id, template_id, version INT, spec JSONB, created_at)
report_configs     (id, template_id, client_key, channel TEXT NULL, pinned_version INT NULL, binding_set_id, params JSONB)
renders            (id, template_version_id, binding_set_id NULL, params JSONB, payload_sha, output_path,
                    report JSONB, status, created_at)
golden_payloads    (template_id, name, payload_sha, source TEXT, approved_layout JSONB)
```

## Changing a template without rewiring everything

The rule that makes this work: **a slot id is the only public name.** Payloads, bindings, golden payloads, the contract and the UI refer to slot ids, column names, row types and style keys, never to `slide_id`/`shape_id`. Locators are private to a version. Three kinds of change follow from that, and each touches one layer only.

| Change | Who | What actually changes | Who has to do anything |
| --- | --- | --- | --- |
| Look-only edit in PowerPoint (colours, fonts, moved chart) | Designer | New `template_sha`; `analyze(base=…)` + `carry_over` re-point locators by fingerprint. The manifest keeps every setting. | Nobody: compat `none`, regression shows the layout/visual diff |
| Manifest tweak (a rule, a merge, an overflow option, a formatter) | PM | One **op** on the draft manifest; the template blob is reused | Nobody: compat `none` (or `additive` for a new optional slot or row type) |
| Rename / remove / retype a slot or column | PM | Op plus a migration entry | Bindings and old payloads keep working through `migrations`, applied before validation; the contract diff shows the shim |
| Query or column-mapping change | Data engineer | New `binding_sets` row | Nobody else: the template version is unchanged |

**Manifest ops instead of whole-manifest PUTs.** A draft is edited with small, validated operations addressed by slot id (not by array index, which breaks when the analyzer adds a slot):

```json
{"op": "set",        "slot": "sales_table", "path": "options.min_rows_last_page", "value": 4}
{"op": "add_rule",   "slot": "sales_table", "rule": {"top": 1, "by": "revenue", "scope": "group", "group_by": "region", "style": "best"}}
{"op": "set_merge",  "slot": "sales_table", "merge": {"columns": ["region"], "mode": "merge"}}
{"op": "set_style",  "key": "best", "spec": {"bold": true, "fill": "#DDEBF7"}}
{"op": "rename_slot","from": "rev_chart", "to": "revenue_chart"}    // also writes migrations
{"op": "replace_template", "upload": "uploads/deck-v4.pptx"}         // promote + analyze(base) + carry_over
```

Each op is applied with Pydantic validation (a bad rule is rejected at once, not at render time). The server then recomputes the contract and the compat class against the parent version and returns both, so the UI can say "this change is breaking" before anyone publishes. `manifest_ops` is the draft's history, which gives undo and a readable changelog. `PUT …/manifest` stays for agents that prefer to send the whole document.

**Lifecycle.** draft (ops) → `:regress` (existing `otpl.diff` against the golden payloads) → `:publish` (freeze; blocked by an unapproved layout diff or an unmigrated breaking change) → move a channel (`canary` first, then `published`). Report configs follow a channel or pin a version, so rollback is a single channel update. A version is never edited after publishing; the next draft starts as a copy of it.

**Engine boundary.** Nothing here touches `otpl.engine.render()`. New code goes in `otpl/store.py` (a `Repository` protocol with SQLite and Postgres implementations, SQLAlchemy Core + Alembic), `otpl/manifest_ops.py` (pure: `apply(manifest, op) -> manifest`, with property tests) and new routes under `/api/templates/...`. The stateless endpoints keep working as they are.

**Refreshing a deck someone has already edited by hand** is out of scope. Outputs are re-rendered from the pinned version with new data, and hand edits belong in the template. If this is needed later, it is feasible: continuation slides keep the template's shape ids, so a refresh could re-fill slots in an output file. That is a separate feature with its own risks.

## Status (Nov 18, 2026)

Built: `objects.py` (content-addressed files: Vercel Blob or a local folder), `store.py` (SQLAlchemy Core, SQLite or Postgres; `create_all` instead of Alembic for now), `manifest_ops.py`, `library.py` and `api_library.py` (`/api/templates/...`), and the UI's Library step. Tests run on SQLite, and on Postgres in CI. Golden payloads are stored as JSON in the database (size-capped at 2 MB) instead of `payloads/` objects. Render history records the payload hash, not the payload. Still to do: connect Postgres on Vercel and smoke-test the hosted path; Alembic; payload snapshots per render if full reproducibility is needed.

## Build order (original plan)

1. `store.py` + Alembic migration + SQLite tests; `blobstore.promote/read_object`.
2. `POST /api/templates` (upload → analyze → draft v1), `GET` versions, `PUT` manifest, `POST …/ops`.
3. `manifest_ops.py` with compat recomputation; migrations applied in `validate`/`render` callers (not in the engine).
4. `:regress` / `:publish` / channels; renders pin a version and snapshot the payload to `payloads/`.
5. UI: template list + version history; the existing mapper sends ops.
6. Connect Postgres on Vercel; smoke-test the hosted path.

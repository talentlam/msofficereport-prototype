# Dependencies and licences

All open source. Read from the installed packages' metadata (December 2026); re-check on upgrade.
For corporate approval, the two that need a note are marked **(note)**.

## Python (`pyproject.toml`)
| Package | Licence | Used for |
|---|---|---|
| fastapi | MIT | HTTP API |
| python-multipart | Apache-2.0 | file uploads |
| python-pptx | MIT | reading and writing PowerPoint |
| lxml | BSD-3-Clause | OOXML edits |
| pydantic | MIT | manifest models |
| jsonschema | MIT | data contract validation |
| openpyxl | MIT | Excel payloads and chart workbooks |
| duckdb | MIT | SQL over uploaded workbooks |
| pyyaml | MIT | bindings files |
| pillow | MIT-CMU (HPND) | images, pixel comparisons |
| sqlalchemy | MIT | template library metadata |
| psycopg[binary] | **LGPL-3.0-only (note)** | Postgres driver; used unmodified as a library, which LGPL allows |
| openxml-audit | MIT | Open XML validation |
| sqlglot | MIT | data catalog (which columns a rule reads) |
| anthropic | Apache-2.0 | optional AI assistant |
| vercel | MIT | prototype host only (Blob, OIDC); drop when leaving Vercel |
| *dev:* pytest (MIT), httpx2 (BSD-3), uvicorn (BSD-3), pdfplumber (MIT), pypdfium2 (Apache-2.0 / BSD-3) | | tests, local server, PDF checks |
| *optional:* snowflake-sqlalchemy | Apache-2.0 | warehouse pull mode |

## Web UI (`web/package.json`)
| Package | Licence | Used for |
|---|---|---|
| react, react-dom | MIT | UI |
| pdfjs-dist | Apache-2.0 | drawing preview PDFs |
| pptxviewjs | MIT | in-browser fallback preview |
| chart.js | MIT | in-browser chart drawing |
| jszip | **MIT or GPL-3.0 (note)** | dual-licensed; use it under MIT |
| @vercel/blob | Apache-2.0 | prototype host only (browser uploads) |
| @fontsource/inter, @fontsource/carlito | OFL-1.1 | UI font; metric-compatible Calibri stand-in |

## Services and tools
| Component | Licence | Used for |
|---|---|---|
| LibreOffice | MPL-2.0 | previews, PDF, render QA (run as a separate program) |
| Gotenberg | MIT | LibreOffice as an HTTP service |
| Bundled fonts in `otpl/fonts` (Carlito, Caladea, Liberation) | OFL-1.1 | text measurement |

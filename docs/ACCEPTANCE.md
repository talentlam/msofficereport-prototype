# Acceptance checks

Run these before and after any change of platform, dependency upgrade, or large refactor. Each one names what it
proves. All must pass; a skipped check must be written down with the reason.

## 1. On a clean Linux machine (Ubuntu 22.04+ or similar, Python 3.12, Node 20+)
```bash
sudo apt-get install -y libreoffice-impress poppler-utils      # previews, QA, visual diffs
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest -q                                                      # whole suite; nothing skipped with LibreOffice present
```
- [ ] **Unit and integration tests pass** (`pytest -q`): about 197 tests. With LibreOffice installed, the pixel
      tests run too.
- [ ] **Chart gallery** (`tests/test_chart_fidelity.py`): every chart family decomposes, takes new data, and renders
      back pixel for pixel (bar: 99.5% of the chart area).
- [ ] **Library on Postgres**: `OTPL_TEST_POSTGRES=postgresql://… pytest -q tests/test_library.py`.
- [ ] **Open XML validity**: rendered decks pass `openxml-audit` (part of the suite); optional .NET Open XML SDK
      check: `tools/ooxml-validate` (see `.github/workflows/ci.yml`).

## 2. The sample, end to end (CLI)
```bash
otpl sample -o sample
otpl render -t sample/template_v1.pptx -m sample/manifest.json -p sample/payload.json -o out.pptx --qa
otpl diff --base-template sample/template_v1.pptx --base-manifest sample/manifest.json \
          --cand-template sample/template_v2.pptx -p sample/payload.json -o regression.html
```
- [ ] The render report has no errors; the QA step reports no overflow; `out.pptx` opens in PowerPoint without a
      repair prompt.
- [ ] The diff reports REVIEW (the sample's v2 renames a chart): change management works.

## 3. The app (`uvicorn app:app`, or the deployed URL)
- [ ] `GET /api/health` shows the expected `renderer`, `library`, `blob` and `build` values for this platform.
- [ ] Load the sample; walk Template → Data → Render; download the deck; it opens in PowerPoint.
- [ ] Upload a deck with charts and tables (generate one: `python -c "from tests.chart_gallery import build; open('g.pptx','wb').write(build()[0])"`);
      the slides preview, components are found, the contract shows rows & columns.
- [ ] A file over the platform's request limit (if it has one) uploads through the file store.
- [ ] Library: save a template, add a payload, run the regression, publish, re-open in the editor.

## 4. Preview fidelity against PowerPoint (needs a PowerPoint export)
```bash
otpl fidelity deck.pptx deck_exported_from_powerpoint.pdf
```
- [ ] Every slide at or above 95%, or the shortfall explained in `docs/HANDOFF.md` (the UI's
      "Compare with PowerPoint PDF…" gives the same scores).

"""Shared pages over HTTP: the set itself, who a change reaches, and trying it before it starts (otpl/shared.py).

The set is kept in the library's database when there is one. Without one the caller keeps it (the web app uses the
browser) and sends it along as `doc`; every endpoint also works on a document it is given.
"""
from __future__ import annotations

import base64
import datetime as dt
import difflib
import hashlib
import io
import json
from typing import Any, Optional

from lxml import etree
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from . import estate as E, workspace
from . import shared as S
from .inserts import inserts_of, manifest_with
from .models import Manifest
from .portfolios import as_report, shown_name

router = APIRouter(prefix="/api", tags=["shared pages"])


def today() -> str:
    return dt.date.today().isoformat()


def _day(v: str | None) -> str:
    try:
        return dt.date.fromisoformat(v).isoformat() if v else today()
    except ValueError as exc:
        raise HTTPException(400, f"'{v}' is not a date (use 2027-03-01)") from exc


# ------------------------------------------------------------------ where the set is kept
def _engine():
    from . import store

    if workspace.mine():
        return None  # kept by the caller: the database holds the demo firm's
    return store.engine() if store.database_url() else None


def stored() -> tuple[dict | None, int]:
    """(the saved set, its revision), or (None, 0)."""
    import sqlalchemy as sa

    from .store import shared_docs as t

    eng = _engine()
    if eng is None:
        return None, 0
    with eng.connect() as c:
        row = c.execute(sa.select(t.c.rev, t.c.doc).order_by(t.c.rev.desc()).limit(1)).first()
    return (row.doc, row.rev) if row else (None, 0)


def current() -> dict:
    return stored()[0] or E.start_doc(today())


def pages_for(m: Manifest, spec: dict | None) -> S.Pages | None:
    """What a render needs from {client: id | {...}, on, trial, doc, report, details}; None when there is nothing to put in or
    leave out. `report` is which report this is (for the pages switched off per client); `details` are client details
    that aren't saved on the server, {client id: {...}}."""
    spec = spec or {}
    details = spec.get("details") or {}

    def find(cid: str) -> dict | None:
        return E.find(cid, details)

    c = spec.get("client")
    if isinstance(c, str) and c:
        c = find(c) or {"id": c, "name": c}
    if m.shared is None and not spec.get("report"):
        return None
    return S.Pages(doc=spec.get("doc") or current(), on=_day(spec.get("on")), client=c or None, trial=spec.get("trial"), find=find, report=spec.get("report"), params=E.run_params, data=E.insert_data)


@router.get("/shared")
def get_shared():
    """The shared covers and disclosures with all their versions, and what rules can look at."""
    doc, rev = stored()
    return {"doc": doc or E.start_doc(today()), "rev": rev, "saved": _engine() is not None, "today": today(), "fields": S.FIELDS, "designs": S.DESIGNS}


class SaveBody(BaseModel):
    op: dict[str, Any] = Field(description="One change; see otpl.shared.apply_op")
    doc: Optional[dict[str, Any]] = Field(None, description="The set to change, when it isn't kept in a database here")
    rev: Optional[int] = Field(None, description="The revision the change was made on; refused if someone saved since")
    on: Optional[str] = Field(None, description="Today where the caller is (ISO date)")


def _key():
    from .api import require_key

    return Depends(require_key)


@router.post("/shared/change", dependencies=[_key()])
def change_shared(body: SaveBody):
    """Make one change (draft, tested, approve, unapprove, discard, new_page). Returns the new set."""
    eng = _engine()
    cur, rev = stored()
    if eng is not None and body.rev is not None and body.rev != rev:
        raise HTTPException(409, "someone else changed the shared pages meanwhile: reload, then make your change again")
    base = (cur or E.start_doc(today())) if eng is not None else (body.doc or E.start_doc(today()))
    try:
        doc = S.apply_op(base, body.op, _day(body.on))
    except (S.Refused, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc.args[0] if exc.args else exc)) from exc
    if eng is not None:
        import sqlalchemy as sa

        from . import store
        try:
            with eng.begin() as c:
                c.execute(sa.insert(store.shared_docs).values(rev=rev + 1, doc=doc, created_at=store.now(),
                                                              change=f"{body.op.get('op')} {body.op.get('page') or body.op.get('name') or ''}"[:400]))
        except sa.exc.IntegrityError as exc:
            raise HTTPException(409, "someone else changed the shared pages meanwhile: reload, then make your change again") from exc
        rev += 1
    return {"doc": doc, "rev": rev, "saved": eng is not None}


# ------------------------------------------------------------------ clients (demo estate)
@router.get("/clients")
def clients(q: str = "", report: str = "", limit: int = Query(20, ge=1, le=200)):
    """Find clients by name or id, optionally those who receive one report."""
    ql = q.strip().lower()
    hits = [c for c in E.clients() if (not ql or ql in c["name"].lower() or ql == c["id"].lower()) and (not report or report in c["reports"])]
    return {"total": len(hits), "items": hits[:limit]}


@router.get("/clients/examples")
def examples_ep():
    """A few clients worth a look, with how many standard and custom reports each gets."""
    return {"items": E.examples()}


@router.get("/shared/starter")
def starter_ep():
    """A starting set of covers and disclosures, for a workspace that has none."""
    return {"doc": E.demo_doc(today())}


@router.get("/clients/{client_id}")
def client_ep(client_id: str):
    """One client. By the id of one of their portfolios: the same client, with `portfolio` saying which one."""
    return _find(client_id, whole=True)


def _find(cid: str, whole: bool = False) -> dict:
    c = E.find(cid, whole=whole)
    if c is None:
        raise HTTPException(404, f"no client '{cid}'")
    return c


@router.get("/clients/{client_id}/data")
def client_data(client_id: str, report: str = "quarterly-investment-report", settings: str = Query("", description="What was chosen for them, as JSON: {parameter: value}")):
    """The sample report's data for one client (made-up clients without numbers of their own use a sample
    portfolio's). `missing` lists the fields nothing fills yet, for a client still being set up."""
    c = {**_find(client_id), "settings": _settings(settings)}
    if report not in {r["slug"] for r in E.REPORTS}:
        report = "quarterly-investment-report"  # a report of the reader's own: compare with the sample's data
    try:
        return {"client": c, "data": E.data_for(c, slug=report), "missing": []}
    except ValueError:
        data, missing = E.data_so_far(c, report)
        return {"client": c, "data": data, "missing": missing}


def _settings(text: str) -> dict[str, str]:
    try:
        d = json.loads(text or "{}")
    except ValueError as exc:
        raise HTTPException(400, f"settings is not JSON: {exc}") from exc
    if not isinstance(d, dict):
        raise HTTPException(400, "settings is {parameter: value}")
    return {str(k): str(v) for k, v in d.items() if v not in (None, "")}


class SettingsBody(BaseModel):
    reports: list[str] = Field(description="The reports to look at")
    settings: dict[str, Optional[str]] = Field({}, description='What was chosen for this client instead of what is on record: {"benchmark_id": "BM-GROWTH"}, or {"activity-statement:frequency": "quarterly"} for one report')
    before: dict[str, Optional[str]] = Field({}, description="The settings to compare with (left out: what is on record)")


@router.post("/clients/{client_id}/settings", dependencies=[_key()])
def client_settings_ep(client_id: str, body: SettingsBody):
    """A client's settings (portfolio, benchmark, how often), the pages of these reports each one decides, and what the
    chosen ones change on each page compared with `before`. Nothing is saved."""
    from .client_settings import board

    for slug in body.reports:
        _report(slug)
    return board({**_find(client_id), "settings": body.settings}, body.reports, body.before)


class PortfoliosBody(BaseModel):
    client: dict[str, Any] = Field({}, description="What was filled in for the client here: {region, type, settings, off, inserts, each: {portfolio id: {reports, settings, holds, off, without, fine}}}")
    reports: list[str] = Field(description="The reports to look at")
    on: Optional[str] = None
    doc: Optional[dict[str, Any]] = None


def _with_portfolios(client_id: str, filled: dict) -> dict:
    from .portfolios import portfolios

    c = E.client(client_id)
    if c is None:
        raise HTTPException(404, f"no client '{client_id}'")
    if not portfolios(c):
        raise HTTPException(400, f"{c['name']} has one portfolio")
    return {**c, **{k: v for k, v in filled.items() if k in ("region", "type", "settings", "off", "inserts", "each")}}


@router.post("/clients/{client_id}/portfolios", dependencies=[_key()])
def portfolios_ep(client_id: str, body: PortfoliosBody):
    """Each of a client's portfolios beside these reports: which are usual for it, and for every pair whether its deck is
    ready, what is missing on which page, and which disclosures it carries. Nothing is saved."""
    from .client_decks import grid

    for slug in body.reports:
        _report(slug)
    return grid(_with_portfolios(client_id, body.client), body.reports, body.doc or current(), _day(body.on))


@router.post("/clients/{client_id}/decks", dependencies=[_key()])
def decks_ep(client_id: str, body: PortfoliosBody):
    """Make the decks of a client's portfolios (`each[id].reports` says who gets what): a zip, and per deck whether it is right or why it is held back."""
    from .client_decks import MAX_DECKS, make

    for slug in body.reports:
        _report(slug)
    c = _with_portfolios(client_id, body.client)
    try:
        zipped, decks = make(c, body.reports, body.doc or current(), _day(body.on))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"decks": decks, "most": MAX_DECKS, "filename": f"{c['name']} {_day(body.on)}.zip", "zip_b64": base64.b64encode(zipped).decode()}


@router.get("/estate")
def estate():
    """The reports and how many clients receive each."""
    return {"clients": len(E.clients()), "reports": [{k: r[k] for k in ("slug", "name", "kind", "clients")} | {"shared": r["manifest"].shared.model_dump() if r["manifest"].shared else None,
                                                      "shows": S.topics(r["manifest"])} for r in E.reports()]}


class UsageBody(BaseModel):
    details: Optional[dict[str, dict[str, Any]]] = Field(None, description="Client details filled in or reports assigned since: {client id: {region, type, holds, reports, off}}")


@router.post("/reports/usage")
def usage_ep(body: UsageBody):
    """Every report with how many clients get it, the most used first."""
    return {"reports": E.usage(body.details)}


class ReceiversBody(UsageBody):
    report: Optional[str] = Field(None, description="An inventory report")
    audience: Optional[dict[str, Any]] = Field(None, description="Or, for a report started by a user, who was chosen: {rules: [...]} or {clients: [ids]}")
    without: list[dict[str, Any]] = Field([], description="Audiences that have moved to a version of their own")
    q: str = ""
    type: str = ""
    region: str = ""
    offset: int = Field(0, ge=0)
    limit: int = Field(25, ge=1, le=200)
    off: bool = Field(False, description="Only the clients with pages of this report switched off or inserted")
    check: list[str] = Field([], description="Client ids: the answer's `among` says which of them get it")


@router.post("/reports/clients")
def receivers_ep(body: ReceiversBody):
    """Who gets a report: the count, a breakdown by client type and region, and the clients (searchable, in pages)."""
    if (body.report is None) == (body.audience is None):
        raise HTTPException(400, "name a report, or say who receives it")
    if body.report is not None:
        _report(body.report)
    return E.receivers(body.report, body.details, body.audience, body.without, body.q, body.type, body.region, body.offset, body.limit, body.check, body.off)


# ------------------------------------------------------------------ what applies, and who a change reaches
class ResolveBody(BaseModel):
    manifest: Optional[dict[str, Any]] = None
    report: Optional[str] = Field(None, description="An inventory report, instead of a manifest; or with one, which report it is a version of")
    client: Any = Field(None, description="A client id, or their details {id, name, region, type, holds}")
    on: Optional[str] = None
    trial: Optional[dict[str, int]] = None
    doc: Optional[dict[str, Any]] = None


def _report(slug: str | None) -> dict:
    r = next((r for r in E.reports() if r["slug"] == slug), None)
    if r is None:
        raise HTTPException(404, f"no report '{slug}'")
    return r


@router.post("/shared/resolve", dependencies=[_key()])
def resolve_ep(body: ResolveBody):
    """The cover and disclosures one deck gets on a day, with the reason for each (and what was left out, and why)."""
    m = Manifest.model_validate(body.manifest) if body.manifest else _report(body.report)["manifest"]
    c = E.find(body.client) if isinstance(body.client, str) else body.client
    m = manifest_with(S.without(m, S.pages_off(c or None, body.report, m)), inserts_of(c or None, body.report))
    return S.resolve(body.doc or current(), m, c or None, _day(body.on), body.trial)


class ImpactBody(BaseModel):
    trial: Optional[dict[str, int]] = Field(None, description="{page id: version} being changed")
    on: Optional[str] = Field(None, description="The day to look at; default: the day the change starts")
    doc: Optional[dict[str, Any]] = None
    details: Optional[dict[str, dict[str, Any]]] = Field(None, description="Client details filled in but not saved: {client id: {...}}")
    report: Optional[str] = Field(None, description="Look at everyone who receives this report instead (for a change to the report itself)")
    manifest: Optional[dict[str, Any]] = Field(None, description="The edited report, or a new one nobody receives yet")
    base: Optional[str] = Field(None, description="For a report started from one of the inventory's: which. Pages switched off there stay off")
    audience: Optional[dict[str, Any]] = Field(None, description="Who will receive a new report, or which of a report's clients: {rules: [...]} or {clients: [ids]}")


@router.post("/shared/impact", dependencies=[_key()])
def impact_ep(body: ImpactBody):
    """Which clients would see a difference, grouped by what they would see; one test per group covers them all."""
    doc = body.doc or current()
    on = _day(body.on) if body.on else None
    if on is None and body.trial:
        pid, v = next(iter(body.trial.items()))
        on = max(S.version(S.page(doc, pid), v)["effective"], today())
    reports, clients = E.reports(), E.with_details(body.details)
    edited = Manifest.model_validate(body.manifest) if body.manifest else None
    if body.report:
        reports = [r for r in reports if r["slug"] == body.report]
        if edited is not None:
            reports = [{**r, "manifest": edited, "before_manifest": r["manifest"]} for r in reports]
        if body.audience:  # only some of the clients who get it: they branch off with a report of their own
            clients = [c for c in clients if S.applies(body.audience, c, [])[0] == "yes"]
    elif edited is not None:  # a new report: whoever was chosen
        reports = [{"slug": "new", "name": edited.template, "kind": "new", "manifest": edited}]
        chosen = (body.audience or {}).get("portfolios") or {}
        clients = [as_report(c, "new", body.base, chosen.get(c["id"])) for c in clients if body.audience is not None and S.applies(body.audience, c, [])[0] == "yes"]
    before = _without(doc, body.trial) if body.trial else None
    return S.impact(doc, reports, clients, on or today(), body.trial, base=before, same_words=bool(body.report or edited))


class ReachBody(BaseModel):
    on: Optional[str] = None
    doc: Optional[dict[str, Any]] = None
    details: Optional[dict[str, dict[str, Any]]] = None


@router.post("/shared/reach")
def reach_ep(body: ReachBody):
    """How many clients get each shared page on a day."""
    return {"pages": S.reach(body.doc or current(), E.reports(), E.with_details(body.details), _day(body.on))}


def _without(doc: dict, trial: dict[str, int]) -> dict:
    """The set as if the versions on trial didn't exist (so an approved, scheduled one can be compared too)."""
    d = json.loads(json.dumps(doc))
    for p in d["pages"]:
        if p["id"] in trial:
            p["versions"] = [v for v in p["versions"] if v["v"] != trial[p["id"]]]
    return d


class CountBody(BaseModel):
    audience: dict[str, Any] = {}
    shows: list[str] = []
    details: Optional[dict[str, dict[str, Any]]] = None


@router.post("/shared/count")
def count_ep(body: CountBody):
    """How many clients an audience matches, while it is being chosen (rules about the report are left to impact)."""
    a = {**body.audience, "rules": [r for r in body.audience.get("rules") or [] if S.FIELDS.get(r.get("field"), {}).get("about") == "client"]}
    got = [(S.applies(a, c, body.shows)[0], c) for c in E.with_details(body.details)]
    return {"clients": sum(v == "yes" for v, _ in got), "unknown": sum(v == "unknown" for v, _ in got),
            "sample": [{"id": c["id"], "name": c["name"]} for v, c in got if v == "yes"][:4], "words": S.audience_text(body.audience)}


# ------------------------------------------------------------------ trying it
@router.post("/shared/try", dependencies=[_key()])
async def try_ep(client: str = Form(..., description="A client id, or their details as JSON"), report: str = Form(""),
                 on: str = Form(""), trial: str = Form(""), doc: str = Form(""),
                 template: UploadFile | None = File(None), manifest: str = Form(""), bindings: str = Form(""), payload: str = Form(""),
                 data: UploadFile | None = File(None), template_blob: str = Form(""), data_blob: str = Form(""),
                 before_template: UploadFile | None = File(None, description="The report as clients get it today, when it isn't one of the inventory's"),
                 before_template_blob: str = Form(""), before_manifest: str = Form(""), before_bindings: str = Form(""),
                 before_client: str = Form("", description="Their details as JSON as they were, to see what a change of the client's settings does"),
                 base: str = Form("", description="Which of the inventory's reports this is a version of, when `report` isn't given: pages switched off there stay off"),
                 files: bool = Query(False, description="Also return both decks and their slides")):
    """One client's deck on a future day, without and with a change, and which slides differ. The change is a version
    of a shared page (`trial`), an edited report (`template` + `manifest`), or both. Nothing is saved or sent."""
    from .analyze import analyze
    from .api import _json, _manifest, _read

    base_doc = _json(doc, "doc", None) or current()
    tr = _json(trial, "trial", None)
    c = E.find(client) if not client.startswith("{") else json.loads(client)
    if c is None:
        raise HTTPException(404, f"no client '{client}'")
    day = _day(on)
    r = _report(report) if report else None
    from .inventory import report as inventory_report

    base_t = inventory_report(report)["template"] if r else None
    base_m = r["manifest"] if r else None
    if before_manifest:
        base_t, base_m = await _read(before_template, "today's version", blob_ref=before_template_blob), _manifest(before_manifest)
    edited = manifest != ""
    cand_t = await _read(template, "template", blob_ref=template_blob) if edited else base_t
    cand_m = _manifest(manifest) if edited else r["manifest"] if r else None
    if cand_m is None:
        raise HTTPException(400, "name a report, or send the edited report (template and manifest)")
    wb = await _read(data, "data workbook", required=False, blob_ref=data_blob) if (data is not None or data_blob) else None
    try:
        values = E.data_for(c, slug=report or base)
        sent = _json(payload, "payload", {}) if edited else {}
        cand_values = _merge(sent, E.data_for(c, bindings, wb, report or base) if bindings and wb else values) if edited else values
        base_values = _merge(sent, E.data_for(c, before_bindings, wb, report or base) if before_bindings and wb else values) if before_manifest else values
        after_deck, after_rep, after_used = _render(cand_t, cand_m, cand_values, base_doc, c, day, tr, report or base)
        c0 = json.loads(before_client) if before_client else c
        if before_client:
            base_values = E.data_for(c0, slug=report or base)
        before = _render(base_t, base_m, base_values, _without(base_doc, tr) if tr else base_doc, c0, day, None, report or base) if base_m else None
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - bad data for this client is the answer, not a crash
        return {"client": {"id": c.get("id"), "name": shown_name(c)}, "on": day, "ok": False, "problems": [f"{exc}"], "slides": 0, "changed": []}
    a_after = analyze(after_deck, "after")
    a_before = analyze(before[0], "before") if before else None
    out: dict[str, Any] = {
        "client": {"id": c.get("id"), "name": shown_name(c)}, "on": day, "ok": after_rep.ok, "slides": after_rep.slides_out,
        "slides_before": before[1].slides_out if before else None,
        "problems": _problems(after_rep.findings),
        "warnings": list(dict.fromkeys(f.message for f in after_rep.findings if f.level == "warning"))[:8],
        "used": after_used, "changed": _changed(a_before["slides"], a_after["slides"], _signatures(before[0]), _signatures(after_deck)) if before else [],
    }
    if files:
        label = f"TRIAL for {dt.date.fromisoformat(day):%d %b %Y} · do not send"
        out["after"] = {"slides": a_after["slides"], "slide_size": a_after["slide_size"], "file_b64": base64.b64encode(S.stamp(after_deck, label)).decode()}
        if before:
            out["before"] = {"slides": a_before["slides"], "slide_size": a_before["slide_size"], "file_b64": base64.b64encode(before[0]).decode()}
    return out


def _problems(findings: list) -> list[str]:
    """What is wrong with a deck, each thing once and in words: a part without data is reported by the contract and by the page."""
    empty = [f.slot for f in findings if f.level == "error" and f.code == "slot_missing" and f.slot]
    out = [f"There is no data for {s.replace('_', ' ')}" for s in empty]
    out += [f.message for f in findings if f.level == "error" and f.slot not in empty and not any(f.message == f"(root): '{s}' is a required property" for s in empty)]
    return list(dict.fromkeys(out))[:8]


def _merge(a: dict, b: dict) -> dict:
    out = dict(a or {})
    for k, v in b.items():
        out[k] = {**out[k], **v} if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _render(tpl: bytes, m: Manifest, values: dict, doc: dict, c: dict, day: str, trial: dict | None, report: str = ""):
    pages = S.Pages(doc=doc, on=day, client=c, trial=trial, report=report, data=E.insert_data) if m.shared or report else None
    deck, rep = S.render_with(pages, tpl, m, values, validate_ooxml=False)
    return deck, rep, pages.used if pages else None


def _signatures(deck: bytes) -> list[str]:
    """One fingerprint per slide of everything that shows (text, colours, positions, pictures, chart contents), so a
    change of colour counts as a change. Shape ids and names don't show, and are left out."""
    from pptx import Presentation

    out = []
    for sl in Presentation(io.BytesIO(deck)).slides:
        root = etree.fromstring(etree.tostring(sl._element))
        parts = {r.rId: hashlib.sha1(r.target_part.blob).hexdigest() for r in sl.part.rels.values()
                 if not r.is_external and not r.reltype.endswith(("/slideLayout", "/notesSlide", "/slide"))}
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            if el.tag.endswith("}cNvPr"):
                for a in ("id", "name", "descr"):
                    el.attrib.pop(a, None)
            for a, v in el.attrib.items():
                if a.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"):
                    el.set(a, parts.get(v, ""))
        for el in root.xpath("//*[local-name()='creationId' or local-name()='modId']"):
            el.getparent().remove(el)
        out.append(hashlib.sha1(etree.tostring(root, method="c14n")).hexdigest())
    return out


def _title(slide: dict) -> str:
    for sh in slide["shapes"]:
        t = " ".join(p.get("text", "") for p in sh.get("paragraphs") or []).strip()
        if t:
            return t[:80]
    return "slide"


def _changed(before: list[dict], after: list[dict], a: list[str], b: list[str]) -> list[dict]:
    """Slides that differ, matched in order: [{how: changed|added|removed, before: index, after: index, title}]."""
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        for k in range(max(i2 - i1, j2 - j1)):
            i, j = i1 + k if i1 + k < i2 else None, j1 + k if j1 + k < j2 else None
            out.append({"how": "changed" if i is not None and j is not None else "added" if j is not None else "removed",
                        "before": i, "after": j, "title": _title(after[j] if j is not None else before[i])})
    return out


# ------------------------------------------------------------------ one page on its own, and reading an uploaded deck
class PageBody(BaseModel):
    kind: str = "cover"
    version: dict[str, Any] = Field(description="The version to draw: design, color, footer")
    fields: Optional[dict[str, str]] = None


@router.post("/shared/page", dependencies=[_key()])
def page_ep(body: PageBody):
    """A cover on its own, with example lines, as a one-slide deck."""
    from pptx import Presentation
    from pptx.util import Inches

    from .analyze import analyze

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    s = prs.slides.add_slide(prs.slide_layouts[6])
    S.draw_cover(prs, s, body.version, body.fields or {"report": "QUARTERLY INVESTMENT REPORT", "title": "Global Balanced Portfolio",
                                                       "client": "Prepared for Northwind Family Office", "date": "Period ending December 31, 2026"})
    buf = io.BytesIO()
    prs.save(buf)
    a = analyze(buf.getvalue(), "cover")
    return {"slides": a["slides"], "slide_size": a["slide_size"], "file_b64": base64.b64encode(buf.getvalue()).decode()}


@router.post("/shared/cover/read", dependencies=[_key()])
async def read_cover_ep(cover: UploadFile | None = File(None), cover_blob: str = Form(""), slide: int = Form(1),
                        size: str = Form("", description="The report's page size in EMU, 'width,height'"),
                        values: str = Form("", description="Data to show in its {{placeholders}}, JSON: for a picture of it, not for using it")):
    """One slide of an uploaded PowerPoint as a report's own cover: the slide with everything it needs (`file_b64`, one
    slide), and for each line of text what it could show instead of what is typed. Changes nothing; send the file as
    `cover` to /api/template/edit with an "own_cover" op to use it."""
    from .api import _json, _read
    from .cover import read
    from .template_edit import display_copy

    data = await _read(cover, "cover", blob_ref=cover_blob)
    try:
        wh = tuple(int(x) for x in size.split(",")) if size else None
        r = read(data, slide - 1, wh if wh and len(wh) == 2 and min(wh) > 0 else None)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if values:
        r["deck"] = display_copy(r["deck"], _json(values, "values"))
    return {"file_b64": base64.b64encode(r.pop("deck")).decode(), "slide_size": r.pop("size"), **r}


@router.post("/shared/detect", dependencies=[_key()])
async def detect_ep(template: UploadFile | None = File(None), manifest: str = Form(...), doc: str = Form(""), on: str = Form(""),
                    template_blob: str = Form("")):
    """What in an uploaded deck looks like a cover, a contents page and disclosures, with what each would become."""
    from .api import _json, _manifest, _read

    return S.detect(await _read(template, "template", blob_ref=template_blob), _manifest(manifest), _json(doc, "doc", None) or current(), _day(on))

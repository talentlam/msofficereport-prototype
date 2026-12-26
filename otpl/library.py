"""The template library: versions, golden payloads, the regression gate, channels and pinned renders.

Lifecycle (docs/persistence.md):  draft --edit--> draft --regress--> (pass | review | fail) --publish--> published
- A version = one template file (by SHA-256, in the object store) + one manifest. Published versions are frozen.
- A new draft starts from a base version. With a new template file the analyzer re-matches slots by
  fingerprint and carries every setting over (renames become migrations); without one only the manifest changes.
- Golden payloads are saved test data per template. `regress` renders the draft and its parent against all of
  them (contract, validation, layout, Open XML validity). `publish` only accepts a regression run on exactly the
  current state (template file, manifest and golden set): any later edit means running it again.
- Channels ("published", "canary", ...) point at versions; clients follow a channel or pin a version.
  Rollback = point the channel back. Every render records the version it used and the payload's hash.

Engine calls stay pure; this module owns all I/O (database via store.py, files via objects.py).
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

import sqlalchemy as sa

from . import store as S
from .contract import diff_contracts, migrate_payload, validate_payload
from .manifest_ops import apply_ops
from .models import Manifest
from .objects import sha256, template_key

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,119}$")
MAX_GOLDEN_BYTES = 2_000_000


class NotFound(LookupError):
    pass


class Conflict(ValueError):
    pass


def _json_sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:80] or "template"


def infer_renames(parent: dict, manifest: dict) -> dict[str, str]:
    """Slots that point at the same shape but changed id (e.g. renamed in the UI's data dictionary)."""
    def by_loc(m):
        return {(s["locator"]["slide_id"], s["locator"]["shape_id"]): s["id"] for s in m.get("slots", [])}
    old, new = by_loc(parent), by_loc(manifest)
    return {old[k]: new[k] for k in old.keys() & new.keys() if old[k] != new[k]}


def _merge_migrations(existing: dict[str, str], found: dict[str, str]) -> dict[str, str]:
    out = dict(existing)
    for old, new in found.items():
        origin = next((k for k, v in out.items() if v == old), old)
        out[origin] = new
        if origin == new:
            out.pop(origin)
    return out


class Library:
    def __init__(self, engine: sa.Engine, objects):
        self.eng = engine
        self.objects = objects

    # ------------------------------------------------------------------ lookups
    def _template(self, c, slug: str) -> dict:
        r = S.row(c.execute(sa.select(S.templates).where(S.templates.c.slug == slug)).first())
        if r is None:
            raise NotFound(f"no template '{slug}'")
        return r

    def _version(self, c, tid: int, v: int) -> dict:
        r = S.row(c.execute(sa.select(S.versions).where(S.versions.c.template_id == tid, S.versions.c.version == v)).first())
        if r is None:
            raise NotFound(f"no version {v}")
        return r

    def _channels(self, c, tid: int) -> dict[str, int]:
        return {r.name: r.version for r in c.execute(sa.select(S.channels).where(S.channels.c.template_id == tid))}

    def _golden_rows(self, c, tid: int) -> list[dict]:
        return [S.row(r) for r in c.execute(sa.select(S.golden).where(S.golden.c.template_id == tid).order_by(S.golden.c.name))]

    @staticmethod
    def _summary(v: dict, channels: dict[str, int]) -> dict:
        reg = v.get("regress") or {}
        return {"version": v["version"], "parent_version": v["parent_version"], "status": v["status"],
                "template_sha": v["template_sha"], "compat": (v.get("compat") or {}).get("level"),
                "regression": reg.get("verdict"), "channels": sorted(n for n, ver in channels.items() if ver == v["version"]),
                "note": v["note"], "created_at": v["created_at"], "updated_at": v["updated_at"], "published_at": v["published_at"]}

    def _state(self, c, tid: int, v: dict) -> str:
        """What a regression run vouches for: template file + manifest + golden payload set."""
        return _json_sha([v["template_sha"], v["manifest"], sorted(g["payload_sha"] for g in self._golden_rows(c, tid))])

    def _compat(self, c, tid: int, manifest: dict, parent: int | None, migrations: dict) -> dict:
        if parent is None:
            return {"level": "initial", "changes": []}
        base = Manifest.model_validate(self._version(c, tid, parent)["manifest"])
        d = diff_contracts(base, Manifest.model_validate(manifest), migrations)
        return {"level": d["level"], "changes": d["changes"]}

    # ------------------------------------------------------------------ templates
    def list_templates(self) -> list[dict]:
        with self.eng.connect() as c:
            out = []
            for t in c.execute(sa.select(S.templates).order_by(S.templates.c.slug)):
                vs = [S.row(r) for r in c.execute(sa.select(S.versions.c.version, S.versions.c.status)
                                                  .where(S.versions.c.template_id == t.id).order_by(S.versions.c.version))]
                out.append({"slug": t.slug, "name": t.name, "created_at": t.created_at, "versions": len(vs),
                            "latest": vs[-1]["version"] if vs else None, "channels": self._channels(c, t.id)})
            return out

    def get_template(self, slug: str) -> dict:
        with self.eng.connect() as c:
            t = self._template(c, slug)
            ch = self._channels(c, t["id"])
            vs = [self._summary(S.row(r), ch) for r in c.execute(
                sa.select(S.versions).where(S.versions.c.template_id == t["id"]).order_by(S.versions.c.version.desc()))]
            pins = [{"client_key": r.client_key, "channel": r.channel, "version": r.version} for r in
                    c.execute(sa.select(S.clients).where(S.clients.c.template_id == t["id"]).order_by(S.clients.c.client_key))]
            gold = [{"name": g["name"], "payload_sha": g["payload_sha"], "source": g["source"], "created_at": g["created_at"]}
                    for g in self._golden_rows(c, t["id"])]
            return {"slug": t["slug"], "name": t["name"], "created_at": t["created_at"], "channels": ch,
                    "versions": vs, "clients": pins, "golden": gold}

    async def create_template(self, name: str, template: bytes, manifest: dict | None = None, slug: str | None = None,
                              note: str = "") -> dict:
        from .analyze import analyze

        slug = slug or slugify(name)
        if not _SLUG.match(slug):
            raise ValueError("slug must be 2-80 characters: a-z, 0-9 and '-'")
        manifest = manifest or analyze(template, slug)["manifest"]
        manifest = {**Manifest.model_validate(manifest).model_dump(mode="json"), "template": slug, "version": 1}
        sha = sha256(template)
        await self._store_template(sha, template)
        now = S.now()
        with self.eng.begin() as c:
            if c.execute(sa.select(S.templates.c.id).where(S.templates.c.slug == slug)).first():
                raise Conflict(f"template '{slug}' already exists")
            tid = c.execute(sa.insert(S.templates).values(slug=slug, name=name.strip() or slug, created_at=now)).inserted_primary_key[0]
            c.execute(sa.insert(S.versions).values(
                template_id=tid, version=1, parent_version=None, status="draft", template_sha=sha, manifest=manifest,
                migrations={}, compat={"level": "initial", "changes": []}, regress=None, note=note,
                created_at=now, updated_at=now))
        return self.get_version(slug, 1)

    async def _store_template(self, sha: str, template: bytes) -> None:
        """Files are content-addressed: when a version already uses this file, skip the write (a billed Blob put)."""
        with self.eng.connect() as c:
            if c.execute(sa.select(S.versions.c.id).where(S.versions.c.template_sha == sha).limit(1)).first():
                return
        await self.objects.put(template_key(sha), template, "application/vnd.openxmlformats-officedocument.presentationml.presentation")

    # ------------------------------------------------------------------ versions
    def get_version(self, slug: str, version: int) -> dict:
        with self.eng.connect() as c:
            t = self._template(c, slug)
            v = self._version(c, t["id"], version)
            ch = self._channels(c, t["id"])
            reg = v["regress"]
            stale = bool(reg) and reg.get("state") != self._state(c, t["id"], v)
            ops = [r.op for r in c.execute(sa.select(S.manifest_ops.c.op).where(S.manifest_ops.c.version_id == v["id"])
                                           .order_by(S.manifest_ops.c.id))]
            return {**self._summary(v, ch), "template": slug, "manifest": v["manifest"], "migrations": v["migrations"],
                    "compat": v["compat"], "regress": reg, "regress_stale": stale, "ops": ops}

    async def template_bytes(self, slug: str, version: int) -> bytes:
        with self.eng.connect() as c:
            v = self._version(c, self._template(c, slug)["id"], version)
        return await self.objects.get(template_key(v["template_sha"]))

    async def new_draft(self, slug: str, base_version: int | None = None, template: bytes | None = None,
                        manifest: dict | None = None, note: str = "") -> dict:
        """Start a draft from `base_version` (default: the latest version). A new template file is re-analyzed
        against the base manifest, so slot settings carry over and renamed shapes become migrations."""
        from .analyze import analyze

        with self.eng.connect() as c:
            t = self._template(c, slug)
            if base_version is None:
                base_version = c.execute(sa.select(sa.func.max(S.versions.c.version)).where(S.versions.c.template_id == t["id"])).scalar()
            base = self._version(c, t["id"], base_version)
        sha, mapping, migrations = base["template_sha"], None, {}
        new_manifest = manifest or base["manifest"]
        if template is not None:
            res = analyze(template, slug, Manifest.model_validate(base["manifest"]))
            mapping = res["mapping"]
            migrations = dict(mapping.get("renamed") or {})
            if manifest is None:
                new_manifest = res["manifest"]
            sha = sha256(template)
            await self._store_template(sha, template)
        if manifest is not None and template is None:
            # renamed in the editor (same shapes, new ids): record migrations so old payloads keep working
            migrations = _merge_migrations(migrations, infer_renames(base["manifest"], manifest))
        now = S.now()
        with self.eng.begin() as c:
            nxt = (c.execute(sa.select(sa.func.max(S.versions.c.version)).where(S.versions.c.template_id == t["id"])).scalar() or 0) + 1
            m = {**Manifest.model_validate(new_manifest).model_dump(mode="json"), "template": slug, "version": nxt}
            c.execute(sa.insert(S.versions).values(
                template_id=t["id"], version=nxt, parent_version=base_version, status="draft", template_sha=sha, manifest=m,
                migrations=migrations, compat=self._compat(c, t["id"], m, base_version, migrations), regress=None,
                note=note, created_at=now, updated_at=now))
        out = self.get_version(slug, nxt)
        out["mapping"] = mapping
        return out

    def _edit_draft(self, slug: str, version: int, fn) -> dict:
        with self.eng.begin() as c:
            t = self._template(c, slug)
            v = self._version(c, t["id"], version)
            if v["status"] != "draft":
                raise Conflict(f"version {version} is {v['status']}; published versions are frozen. Start a new draft from it.")
            manifest, migrations, ops = fn(v)
            manifest = {**manifest, "template": slug, "version": version}
            c.execute(sa.update(S.versions).where(S.versions.c.id == v["id"]).values(
                manifest=manifest, migrations=migrations, updated_at=S.now(),
                compat=self._compat(c, t["id"], manifest, v["parent_version"], migrations)))
            for op in ops:
                c.execute(sa.insert(S.manifest_ops).values(version_id=v["id"], op=op, at=S.now()))
        return self.get_version(slug, version)

    def apply_ops(self, slug: str, version: int, ops: list[dict]) -> dict:
        if not isinstance(ops, list) or not ops:
            raise ValueError("send a non-empty list of ops")
        return self._edit_draft(slug, version, lambda v: (*apply_ops(v["manifest"], ops, v["migrations"]), ops))

    def put_manifest(self, slug: str, version: int, manifest: dict) -> dict:
        def fn(v):
            m = Manifest.model_validate(manifest).model_dump(mode="json")
            return m, _merge_migrations(v["migrations"], infer_renames(v["manifest"], m)), [{"op": "replace_manifest"}]
        return self._edit_draft(slug, version, fn)

    def delete_draft(self, slug: str, version: int) -> None:
        with self.eng.begin() as c:
            t = self._template(c, slug)
            v = self._version(c, t["id"], version)
            if v["status"] != "draft":
                raise Conflict("only drafts can be deleted")
            if c.execute(sa.select(S.versions.c.id).where(S.versions.c.template_id == t["id"])).all() == [(v["id"],)]:
                raise Conflict("a template's only version can't be deleted")
            c.execute(sa.delete(S.manifest_ops).where(S.manifest_ops.c.version_id == v["id"]))
            c.execute(sa.delete(S.versions).where(S.versions.c.id == v["id"]))

    # ------------------------------------------------------------------ golden payloads
    def put_golden(self, slug: str, name: str, payload: dict, source: str = "manual") -> dict:
        if not _NAME.match(name or ""):
            raise ValueError("golden payload names: 1-120 characters, letters, digits, space . _ -")
        if not isinstance(payload, dict):
            raise ValueError("payload must be a JSON object")
        if len(json.dumps(payload, default=str)) > MAX_GOLDEN_BYTES:
            raise ValueError(f"golden payloads are limited to {MAX_GOLDEN_BYTES // 1_000_000} MB")
        with self.eng.begin() as c:
            t = self._template(c, slug)
            values = dict(payload=payload, payload_sha=_json_sha(payload), source=source, created_at=S.now())
            key = (S.golden.c.template_id == t["id"]) & (S.golden.c.name == name)
            if c.execute(sa.select(S.golden.c.name).where(key)).first():
                c.execute(sa.update(S.golden).where(key).values(**values))
            else:
                c.execute(sa.insert(S.golden).values(template_id=t["id"], name=name, **values))
        return {"name": name, "payload_sha": values["payload_sha"], "source": source}

    def get_golden(self, slug: str, name: str) -> dict:
        with self.eng.connect() as c:
            t = self._template(c, slug)
            g = next((g for g in self._golden_rows(c, t["id"]) if g["name"] == name), None)
            if g is None:
                raise NotFound(f"no golden payload '{name}'")
            return {k: g[k] for k in ("name", "payload", "payload_sha", "source", "created_at")}

    def delete_golden(self, slug: str, name: str) -> None:
        with self.eng.begin() as c:
            t = self._template(c, slug)
            res = c.execute(sa.delete(S.golden).where(S.golden.c.template_id == t["id"], S.golden.c.name == name))
            if not res.rowcount:
                raise NotFound(f"no golden payload '{name}'")

    # ------------------------------------------------------------------ regression gate
    async def regress(self, slug: str, version: int, acknowledged: list[dict] | None = None) -> dict:
        """Render the draft and its parent against every golden payload and store the verdict."""
        from .diff import regress as run_regress
        from .engine import render

        with self.eng.connect() as c:
            t = self._template(c, slug)
            v = self._version(c, t["id"], version)
            gold = self._golden_rows(c, t["id"])
            parent = self._version(c, t["id"], v["parent_version"]) if v["parent_version"] else None
            state = self._state(c, t["id"], v)
        if not gold:
            raise ValueError("add at least one golden payload before running the regression (e.g. this month's real data)")
        cand_t = await self.objects.get(template_key(v["template_sha"]))
        cand_m = Manifest.model_validate(v["manifest"])
        payloads = [g["payload"] for g in gold]
        if parent is not None:
            base_t = cand_t if parent["template_sha"] == v["template_sha"] else await self.objects.get(template_key(parent["template_sha"]))
            result = run_regress(base_t, Manifest.model_validate(parent["manifest"]), cand_t, cand_m, payloads,
                                 v["migrations"], visual=False, acknowledged=acknowledged)
        else:
            # First version: nothing to compare with, so check it renders every golden payload cleanly.
            runs, reasons = [], []
            for i, p in enumerate(payloads):
                errs = validate_payload(cand_m, p)
                _, rep = render(cand_t, cand_m, p, validate=False, validate_ooxml=True)
                runs.append({"payload": i, "validation_errors": errs, "changes": [], "candidate": {"slides": rep.slides_out, "ok": rep.ok},
                             "ooxml": rep.ooxml_validation})
            if any(r["validation_errors"] for r in runs):
                reasons.append("golden payloads don't validate against this version's contract")
            if any(not r["candidate"]["ok"] for r in runs):
                reasons.append("render errors")
            if any(r.get("ooxml") and not r["ooxml"]["valid"] for r in runs):
                reasons.append("output fails Open XML validation (PowerPoint may offer to repair it)")
            result = {"verdict": "fail" if reasons else "pass", "reasons": reasons, "runs": runs,
                      "contract": {"level": "initial", "changes": []}}
        for run, g in zip(result["runs"], gold):
            run["golden"] = g["name"]
        stored = {"verdict": result["verdict"], "reasons": result["reasons"], "baseline": v["parent_version"],
                  "contract": result.get("contract"), "runs": result["runs"], "acknowledged": acknowledged or [],
                  "golden": [g["name"] for g in gold], "state": state, "ran_at": S.now().isoformat()}
        with self.eng.begin() as c:
            c.execute(sa.update(S.versions).where(S.versions.c.id == v["id"]).values(regress=stored))
        return stored

    def publish(self, slug: str, version: int, approve_review: bool = False, channel: str = "published") -> dict:
        with self.eng.begin() as c:
            t = self._template(c, slug)
            v = self._version(c, t["id"], version)
            if v["status"] != "draft":
                raise Conflict(f"version {version} is already {v['status']}")
            reg = v["regress"]
            if not reg:
                raise Conflict("run the regression first: publishing is gated on the golden payloads")
            if reg.get("state") != self._state(c, t["id"], v):
                raise Conflict("the draft or the golden payloads changed since the last regression run: run it again")
            if reg["verdict"] == "fail":
                raise Conflict("the regression failed: " + "; ".join(reg["reasons"]))
            if reg["verdict"] == "review" and not approve_review:
                raise Conflict("the regression needs review (" + "; ".join(reg["reasons"]) + "): publish with approve_review=true to accept it")
            now = S.now()
            c.execute(sa.update(S.versions).where(S.versions.c.id == v["id"]).values(
                status="published", published_at=now, updated_at=now,
                regress={**reg, "approved_review": reg["verdict"] == "review"}))
            self._set_channel(c, t["id"], channel, version)
        return self.get_version(slug, version)

    # ------------------------------------------------------------------ channels, client pins
    def _set_channel(self, c, tid: int, name: str, version: int) -> None:
        if not re.match(r"^[a-z][a-z0-9_-]{0,39}$", name):
            raise ValueError("channel names: a-z, 0-9, '-' and '_'")
        v = self._version(c, tid, version)
        if v["status"] != "published":
            raise Conflict(f"version {version} is a {v['status']}; only published versions can be on a channel")
        key = (S.channels.c.template_id == tid) & (S.channels.c.name == name)
        if c.execute(sa.select(S.channels.c.name).where(key)).first():
            c.execute(sa.update(S.channels).where(key).values(version=version, updated_at=S.now()))
        else:
            c.execute(sa.insert(S.channels).values(template_id=tid, name=name, version=version, updated_at=S.now()))

    def set_channel(self, slug: str, name: str, version: int) -> dict:
        with self.eng.begin() as c:
            t = self._template(c, slug)
            self._set_channel(c, t["id"], name, version)
            return self._channels(c, t["id"])

    def set_client(self, slug: str, client_key: str, channel: str | None = None, version: int | None = None) -> dict:
        if (channel is None) == (version is None):
            raise ValueError("pin a client to exactly one of `channel` or `version`")
        if not _NAME.match(client_key or ""):
            raise ValueError("client keys: 1-120 characters, letters, digits, space . _ -")
        with self.eng.begin() as c:
            t = self._template(c, slug)
            if version is not None and self._version(c, t["id"], version)["status"] != "published":
                raise Conflict("clients can only be pinned to published versions")
            key = (S.clients.c.template_id == t["id"]) & (S.clients.c.client_key == client_key)
            values = dict(channel=channel, version=version, updated_at=S.now())
            if c.execute(sa.select(S.clients.c.client_key).where(key)).first():
                c.execute(sa.update(S.clients).where(key).values(**values))
            else:
                c.execute(sa.insert(S.clients).values(template_id=t["id"], client_key=client_key, **values))
        return {"client_key": client_key, "channel": channel, "version": version}

    def delete_client(self, slug: str, client_key: str) -> None:
        with self.eng.begin() as c:
            t = self._template(c, slug)
            c.execute(sa.delete(S.clients).where(S.clients.c.template_id == t["id"], S.clients.c.client_key == client_key))

    def resolve(self, slug: str, version: int | None = None, channel: str | None = None, client: str | None = None) -> tuple[dict, str]:
        """Which version a render uses: explicit version > client pin > channel (default 'published')."""
        with self.eng.connect() as c:
            t = self._template(c, slug)
            if version is not None:
                return self._version(c, t["id"], version), f"version:{version}"
            if client:
                pin = S.row(c.execute(sa.select(S.clients).where(S.clients.c.template_id == t["id"], S.clients.c.client_key == client)).first())
                if pin and pin["version"] is not None:
                    return self._version(c, t["id"], pin["version"]), f"client:{client}"
                if pin:
                    channel = pin["channel"]
            channel = channel or "published"
            ch = self._channels(c, t["id"])
            if channel not in ch:
                raise NotFound(f"nothing is on channel '{channel}' yet: publish a version first")
            return self._version(c, t["id"], ch[channel]), (f"client:{client}" if client else f"channel:{channel}")

    # ------------------------------------------------------------------ renders
    async def render(self, slug: str, payload: dict, *, version: int | None = None, channel: str | None = None,
                     client: str | None = None, save_golden: str | None = None, qa: bool = False, on: str | None = None):
        from .api_shared import pages_for
        from .shared import render_with

        v, how = self.resolve(slug, version, channel, client)
        tpl = await self.objects.get(template_key(v["template_sha"]))
        # payloads written for an older version may still use renamed slot ids
        p = migrate_payload(payload, v["migrations"]) if v["migrations"] else payload
        m = Manifest.model_validate(v["manifest"])
        pages = pages_for(m, {"client": client, "on": on})
        data, rep = render_with(pages, tpl, m, p, qa=qa, validate_ooxml=True)
        with self.eng.begin() as c:
            t = self._template(c, slug)
            c.execute(sa.insert(S.renders).values(
                template_id=t["id"], version=v["version"], resolved_by=how, payload_sha=_json_sha(p), ok=rep.ok,
                slides_out=rep.slides_out, findings=[f.model_dump(mode="json") for f in rep.findings if f.level != "info"],
                created_at=S.now()))
        if save_golden:
            self.put_golden(slug, save_golden, payload, source="render")
        return data, rep, v["version"], how

    def list_renders(self, slug: str, limit: int = 50) -> list[dict]:
        with self.eng.connect() as c:
            t = self._template(c, slug)
            q = sa.select(S.renders).where(S.renders.c.template_id == t["id"]).order_by(S.renders.c.id.desc()).limit(min(limit, 500))
            return [{k: v for k, v in S.row(r).items() if k != "template_id"} for r in c.execute(q)]


_default: Library | None = None


def default_library() -> Library | None:
    """The configured library, or None when this deployment has no database or no durable file store."""
    global _default
    from .objects import default_objects

    if _default is None:
        url = S.database_url()
        objects = default_objects()
        if not url or objects is None:
            return None
        _default = Library(S.engine(url), objects)
    return _default

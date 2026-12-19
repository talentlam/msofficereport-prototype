"""Small, validated edits to a draft manifest, addressed by slot id (never by array position).

    {"op": "set", "slot": "sales_table", "path": "options.min_rows_last_page", "value": 4}
    {"op": "set", "path": "locale", "value": "en-GB"}                     # manifest-level field
    {"op": "unset", "slot": "sales_table", "path": "merge"}
    {"op": "add_rule", "slot": "sales_table", "rule": {"when": "revenue < 0", "cell": "revenue", "style": "negative"}}
    {"op": "remove_rule", "slot": "sales_table", "index": 0}
    {"op": "set_merge", "slot": "sales_table", "merge": {"columns": ["region"]}}   # null removes it
    {"op": "set_style", "key": "best", "spec": {"bold": true}}            # add "slot" for a table's own style map
    {"op": "remove_style", "key": "best"}
    {"op": "set_slide", "slide_id": 258, "repeat": "regions", "include_if": null, "section": "Regions"}
    {"op": "rename_slot", "from": "rev_chart", "to": "revenue_chart"}    # also records a migration
    {"op": "set_token_default", "path": "client.name", "text": "n/a"}     # shown when the data has no value; null removes it
    {"op": "set_field", "path": "client.name", "info": {"description": "...", "type": "text", "notes": "..."}}  # null clears

Pure: (manifest dict, op) -> (new manifest dict, migrations dict). The result is validated as a Manifest,
so a bad edit is rejected immediately instead of failing at render time. Locators (which shape a slot is)
can't be edited here: they change only through a new template file, which re-matches slots by fingerprint.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from pydantic import ValidationError

from .models import Manifest

_SLOT_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_PROTECTED = {"id", "locator", "type"}


def _slot(m: dict, slot_id: str) -> dict:
    for s in m.get("slots", []):
        if s["id"] == slot_id:
            return s
    raise ValueError(f"no slot '{slot_id}'")


def _walk(obj: Any, parts: list[str], create: bool) -> tuple[Any, str | int]:
    for p in parts[:-1]:
        if isinstance(obj, list):
            obj = obj[int(p)]
        else:
            if p not in obj or obj[p] is None:
                if not create:
                    raise ValueError(f"path segment '{p}' not found")
                obj[p] = {}
            obj = obj[p]
    last = parts[-1]
    return obj, (int(last) if isinstance(obj, list) else last)


def _target(m: dict, op: dict) -> dict:
    return _slot(m, op["slot"]) if op.get("slot") else m


def apply_op(manifest: dict, op: dict, migrations: dict[str, str] | None = None) -> tuple[dict, dict[str, str]]:
    m = copy.deepcopy(manifest)
    mig = dict(migrations or {})
    kind = op.get("op")
    if kind in ("set", "unset"):
        path = str(op.get("path") or "")
        parts = [p for p in path.split(".") if p]
        if not parts:
            raise ValueError("'path' is required")
        if op.get("slot") and parts[0] in _PROTECTED:
            raise ValueError(f"a slot's '{parts[0]}' can't be edited directly (use rename_slot, or upload a new template file)")
        if not op.get("slot") and parts[0] in {"slots", "version", "template", "tokens", "optional_tokens"}:
            raise ValueError(f"'{parts[0]}' is managed by the library; use the slot-level ops instead")
        parent, key = _walk(_target(m, op), parts, create=kind == "set")
        if kind == "set":
            if "value" not in op:
                raise ValueError("'value' is required")
            parent[key] = op["value"]
        elif isinstance(parent, list):
            parent.pop(key)
        else:
            parent.pop(key, None)
    elif kind == "add_rule":
        _slot_of_type(m, op["slot"], "table").setdefault("rules", []).append(op["rule"])
    elif kind == "remove_rule":
        rules = _slot_of_type(m, op["slot"], "table").get("rules", [])
        i = int(op["index"])
        if not 0 <= i < len(rules):
            raise ValueError(f"rule index {i} out of range ({len(rules)} rules)")
        rules.pop(i)
    elif kind == "set_merge":
        _slot_of_type(m, op["slot"], "table")["merge"] = op.get("merge")
    elif kind in ("set_style", "remove_style"):
        target = _slot_of_type(m, op["slot"], "table") if op.get("slot") else m
        styles = target.setdefault("style_map", {})
        if kind == "set_style":
            styles[op["key"]] = op["spec"]
        else:
            styles.pop(op["key"], None)
    elif kind == "set_slide":
        sid = int(op["slide_id"])
        spec = next((s for s in m.get("slides", []) if s["slide_id"] == sid), None)
        if spec is None:
            raise ValueError(f"no slide {sid}")
        for k in ("repeat", "include_if", "section"):
            if k in op:
                spec[k] = op[k] or None
    elif kind == "rename_slot":
        old, new = op.get("from"), op.get("to")
        if not new or not _SLOT_ID.match(new):
            raise ValueError("new slot id must be lower_snake_case (a-z, 0-9, _), starting with a letter")
        if any(s["id"] == new for s in m.get("slots", [])):
            raise ValueError(f"slot '{new}' already exists")
        _slot(m, old)["id"] = new
        from .fieldinfo import rename

        m["fields"] = rename(m.get("fields") or {}, old, new)
        # payloads written for the parent version use the *original* name: keep the chain pointing at the newest
        origin = next((k for k, v in mig.items() if v == old), old)
        mig[origin] = new
        if origin == new:
            mig.pop(origin)
    elif kind == "set_token_default":
        path = str(op.get("path") or "").strip()
        if path not in m.get("tokens", []):
            raise ValueError(f"'{path}' isn't a placeholder in this template")
        defaults = m.setdefault("token_defaults", {})
        opt = m.setdefault("optional_tokens", [])
        if op.get("text") is None:  # back to "required" or "blank": optional says which
            defaults.pop(path, None)
            if op.get("optional") is False and path in opt:
                opt.remove(path)
        else:
            defaults[path] = str(op["text"])
    elif kind == "set_field":
        path = str(op.get("path") or "").strip()
        if not path:
            raise ValueError("set_field needs a path")
        fields = m.setdefault("fields", {})
        if op.get("info") is None:
            fields.pop(path, None)
        else:
            fields[path] = {**(fields.get(path) or {}), **op["info"]}
    else:
        raise ValueError(f"unknown op '{kind}'")
    try:
        validated = Manifest.model_validate(m)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(x) for x in first.get("loc", ()))
        raise ValueError(f"edit makes the manifest invalid at {where}: {first.get('msg')}") from exc
    return validated.model_dump(mode="json"), mig


def apply_ops(manifest: dict, ops: list[dict], migrations: dict[str, str] | None = None) -> tuple[dict, dict[str, str]]:
    """All or nothing: the first failing op raises ValueError naming its position."""
    mig = dict(migrations or {})
    for i, op in enumerate(ops):
        try:
            manifest, mig = apply_op(manifest, op, mig)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ValueError(f"op {i + 1} ({op.get('op')}): {exc}") from exc
    return manifest, mig


def _slot_of_type(m: dict, slot_id: str, kind: str) -> dict:
    s = _slot(m, slot_id)
    if s.get("type") != kind:
        raise ValueError(f"slot '{slot_id}' is a {s.get('type')}, not a {kind}")
    return s

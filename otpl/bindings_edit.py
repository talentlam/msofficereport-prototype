"""Edit one field of the SQL bindings (YAML) from the app: point a placeholder at a query, or back to typed data.

    set_field(text, "report.kind", {"query": "SELECT kind FROM reports WHERE id = :portfolio_id", "shape": "value"})
    set_field(text, "report.kind", {"value": "Quarterly"})   # a fixed value
    set_field(text, "report.kind", None)                     # remove: the value is typed in the data form again
    set_field(text, "report.kind", None, rename_to="report.type")

A new field is appended under `fields:` as text when `fields` is the last top-level key, so comments elsewhere
survive; any other change re-writes the YAML (comments are lost, the order is kept).
"""
from __future__ import annotations

from typing import Any

import yaml


def _load(text: str) -> dict:
    spec = yaml.safe_load(text or "") or {}
    if not isinstance(spec, dict):
        raise ValueError("the bindings must be a YAML mapping (params, fields, ...)")
    return spec


def binding_index(text: str) -> dict:
    """Every field the bindings supply, in brief: {path: {query?, shape?, value?, source?}}. The app fetches this once
    and looks fields up in the browser with the same rule as `lookup` (web/src/fieldLookup.ts), so the placeholder
    popover knows where a value comes from without a round trip per keystroke. A bare value (`x: 5`, not a mapping)
    is marked `plain`: it supplies only itself, never the fields under it."""
    fields = _load(text).get("fields") or {}
    if not isinstance(fields, dict):
        return {}
    return {str(k): {**_brief(b), **({} if isinstance(b, dict) else {"plain": True})} for k, b in fields.items()}


def lookup(index: dict, path: str) -> dict | None:
    """The binding that supplies `path`: the field itself, or a group above it (e.g. `client` with shape row)."""
    def out(field: str, b: dict, exact: bool) -> dict:
        return {"field": field, "exact": exact, **{k: v for k, v in b.items() if k != "plain"}}

    if path in index:
        return out(path, index[path], True)
    parts = path.split(".")
    for k in range(len(parts) - 1, 0, -1):
        head = ".".join(parts[:k])
        b = index.get(head)
        if b and not b.get("plain") and (b.get("shape") in ("row", None) and "query" in b or "value" in b):
            return out(head, b, False)
    return None


def binding_for(text: str, path: str) -> dict | None:
    """The binding that supplies `path` (see `lookup`)."""
    return lookup(binding_index(text), path)


def _brief(b: Any) -> dict:
    if not isinstance(b, dict):
        return {"value": b}
    return {k: b[k] for k in ("query", "shape", "value", "source", "param") if k in b}


def _dump(spec: dict) -> str:
    class _Literal(yaml.SafeDumper):
        pass

    def _str(d, s):  # multi-line SQL stays readable
        return d.represent_scalar("tag:yaml.org,2002:str", s, style="|" if "\n" in s else None)

    _Literal.add_representer(str, _str)
    return yaml.dump(spec, Dumper=_Literal, sort_keys=False, allow_unicode=True, width=120)


def set_field(text: str, path: str, binding: dict | None, rename_to: str | None = None) -> str:
    spec = _load(text)
    fields = spec.get("fields")
    if fields is None:
        fields = spec["fields"] = {}
    if not isinstance(fields, dict):
        raise ValueError("`fields` must be a mapping")
    if binding is not None and "value" in binding:  # a fixed value: the same in every deck
        binding = {"value": binding["value"]}
    elif binding is not None:
        query = str(binding.get("query") or "").strip()
        if not query:
            raise ValueError("the query is empty")
        keep = {k: binding[k] for k in ("source", "map", "pivot", "series_styles") if binding.get(k)}
        binding = {"query": query, "shape": binding.get("shape") or "value", **keep}
    if rename_to:
        if path not in fields:
            return text
        binding = binding or fields[path]
        fields.pop(path)
        path = rename_to
    # fast path: append a new field as text, keeping the author's comments
    if binding is not None and path not in fields and not rename_to and list(spec)[-1] == "fields" and fields and text.strip():
        block = _dump({path: binding})
        return text.rstrip("\n") + "\n" + "".join(f"  {line}\n" for line in block.splitlines())
    if binding is None:
        if path not in fields and not rename_to:
            return text
        fields.pop(path, None)
    else:
        fields[path] = binding
    return _dump(spec)

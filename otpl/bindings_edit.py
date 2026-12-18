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


def set_mapping(text: str, path: str, *, column: str | None = None, param: str | None = None,
                table_column: str | None = None, columns: list[str] | None = None) -> str:
    """Point one contract field at the data that fills it, when the names don't match (a configuration issue).

    - `param`: the field shows a parameter (`path: {param: name}`).
    - `column` for a value under a group query (`summary.income` from the `summary` query): the group's
      `map: {income: column}`; mapping a field to the column of its own name removes the entry (same name again).
    - `column` + `table_column` for a table: the table binding's `map.cells` (or each row type's
      `cells_by_type`) gets `table_column: column`. A table without a cells map passes columns through by name;
      it gets one, listing `columns` (the contract's columns) by name, so the others keep working.
    Only columns of the query that already supplies the field can be picked: to use another query, change its rule.
    """
    spec = _load(text)
    fields = spec.get("fields")
    if not isinstance(fields, dict):
        raise ValueError("the bindings have no `fields:`")
    if param:
        fields[path] = {"param": param}
        return _dump(spec)
    if not column:
        raise ValueError("say which column (or parameter) fills the field")
    if table_column:
        b = fields.get(path)
        if not isinstance(b, dict) or "query" not in b:
            raise ValueError(f"{path} isn't filled by a query")
        m = b.setdefault("map", {})
        by_type = m.get("cells_by_type")
        if isinstance(by_type, dict) and by_type:
            for cells in by_type.values():
                if isinstance(cells, dict):
                    cells[table_column] = column
        else:
            cells = m.get("cells")
            if not isinstance(cells, dict):
                cells = m["cells"] = {c: c for c in (columns or [])}
            cells[table_column] = column
        return _dump(spec)
    parts = path.split(".")
    for k in range(len(parts) - 1, 0, -1):
        key = ".".join(parts[:k])
        b = fields.get(key)
        if isinstance(b, dict) and "query" in b:
            leaf = ".".join(parts[k:])
            m = b.get("map") if isinstance(b.get("map"), dict) else {}
            if column == leaf:
                m.pop(leaf, None)
            else:
                m[leaf] = column
            if m:
                b["map"] = m
            else:
                b.pop("map", None)
            if path in fields and k < len(parts):
                fields.pop(path, None)  # the group now fills it; drop a field-level rule
            return _dump(spec)
    raise ValueError(f"{path} isn't filled by a group query; change its rule instead")


STEP_KINDS = ("input", "query", "formula")


def set_param(text: str, name: str, step: dict | None, *, rename_to: str | None = None) -> str:
    """Add, change or remove one step before the queries: a value the run is given, looked up, or worked out.

    - `{"kind": "input", "input": "date"|"text"|"number"|"bool"|[choices], "example": ...}`: the run gives it.
    - `{"kind": "query", "query": "SELECT benchmark_id FROM ... WHERE portfolio_id = :portfolio_id"}`: looked up
      with SQL (one value: the first column of the one row it finds). A table lookup (`{"kind": "query",
      "lookup": {table, match, in_force_on, column}}`) is kept as it is.
    - `{"kind": "formula", "formula": "PRIOR_PERIOD_END(as_of, frequency)"}`: computed.
    `description` is kept with any kind. `None` removes it. A step doesn't have to reach the report: it can exist
    only to feed other steps (the benchmark the second lookup reads). The result is checked: a step that can't
    be read (a formula with a typo, a loop) is refused with the reason.
    """
    from .params import NAME, ParamError, define, order

    spec = _load(text)
    params = spec.get("params")
    if params is None:
        params = {}
        spec = {"params": params, **spec}  # params first: they are worked out before anything else
    if not isinstance(params, dict):
        raise ValueError("`params` must be a mapping")
    if step is None:
        if name not in params:
            return text
        params.pop(name)
        return _dump(spec)
    new = rename_to or name
    if not NAME.match(new):
        raise ValueError(f"'{new}' can't be a step name: use letters, digits and _ (SQL reads it as :{new})")
    kind = step.get("kind")
    if kind not in STEP_KINDS:
        raise ValueError(f"a step is one of {', '.join(STEP_KINDS)}")
    if kind == "input":
        d: dict[str, Any] = {"input": step.get("input") or "text"}
        if step.get("example") not in (None, ""):
            d["example"] = step["example"]
    elif kind == "query":
        if isinstance(step.get("lookup"), dict):
            d = {"lookup": step["lookup"]}
        else:
            q = str(step.get("query") or "").strip()
            if not q:
                raise ValueError("the query is empty")
            d = {"lookup": {"query": q}}
        for k in ("on_missing", "default"):
            if k in step:
                d[k] = step[k]
    else:
        f = str(step.get("formula") or "").strip()
        if not f:
            raise ValueError("the formula is empty")
        d = {"formula": f}
    if step.get("description"):
        d["description"] = str(step["description"])
    if rename_to and rename_to != name:
        if rename_to in params:
            raise ValueError(f"there is already a step called {rename_to}")
        params = {(rename_to if k == name else k): v for k, v in params.items()}
        spec["params"] = params
    params[new] = d
    p = define(spec)[new]
    if p.error and "which isn't a parameter" not in p.error:  # a name not defined yet is fine: it is the next step
        raise ValueError(f"{new}: {p.error}")
    try:
        order({k: v for k, v in define(spec).items() if not v.error})
    except ParamError as exc:
        raise ValueError(str(exc)) from exc
    return _dump(spec)

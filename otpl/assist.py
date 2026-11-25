"""Natural-language settings with an AI model (option A): "show negative amounts in red and bold the totals" ->
proposed, validated manifest edits the user reviews before anything changes.

Claude (via the Anthropic SDK) turns the request into manifest_ops operations; every proposed op is checked
with manifest_ops (and template formats against the known formatters) before it is shown, and invalid ones go back to
the model once with the error. Nothing is applied here: the UI shows the proposal and applies what the user ticks.
Authoring only; the engine never calls this. Needs ANTHROPIC_API_KEY (or another Anthropic credential).
"""
from __future__ import annotations

import json
import os
from typing import Any

from .manifest_ops import apply_ops
from .text import KNOWN_FILTERS, parse_filters

MODEL = "claude-opus-5-5"

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "One or two sentences, in plain language, on what will change"},
        "changes": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "explain": {"type": "string", "description": "What this change does, for a business user (no JSON, no ids in brackets)"},
                "op": {"type": "string", "description": "The operation as a JSON object string (see the operation list)"},
            },
            "required": ["explain", "op"], "additionalProperties": False}},
        "questions": {"type": "array", "items": {"type": "string"}, "description": "Only if the request is ambiguous: what to ask the user"},
    },
    "required": ["summary", "changes", "questions"],
    "additionalProperties": False,
}

SYSTEM = """You configure a PowerPoint report template from a business user's plain-language request.
The template's settings are a JSON "manifest" (shown below). You never edit it directly: you propose operations,
which are validated and shown to the user to approve. Use only slot ids, column names, row types and style names that
exist in the context, unless an operation creates them (e.g. set_style creates a style).

Operations (each is one JSON object, given as a string in `op`):
- {"op":"set","slot":S,"path":P,"value":V}        set a slot setting; P is a dotted path, e.g. "options.min_rows_last_page",
                                                    "options.overflow" (paginate|shrink|truncate|error|none), "options.keep_with_next" (list of row types),
                                                    "options.continuation_title" (suffix text with {page}/{pages}), "options.min_font_pt",
                                                    "optional" (bool), "description", "number_format" (charts: Excel code like "0.0%"),
                                                    "repeat_columns.max_per_slide"
- {"op":"set","path":"locale","value":"en-GB"}      manifest-level setting
- {"op":"add_rule","slot":S,"rule":R}               conditional formatting on a table. R is one of:
     {"when":"amount < 0","cell":"amount","style":"negative"}        (ops < <= > >= == !=; values may be @avg @min @max @median @sum;
     {"when":"type == 'Dividend'","cells":["type","amount"],"style":"income"}   join conditions with and/or; omit cell(s) to style the row)
     {"top":3,"by":"weight","cells":["security"],"style":"emphasis"}  (or "bottom"; "scope":"group" ranks within groups)
     {"cell":"qtd_return","scale":{"stops":[[-0.05,"#F4B6BE"],[0,"#FFFFFF"],[0.1,"#A9DCC6"]]}}   colour scale
  optional "row_types": ["detail"] limits the rows.
- {"op":"remove_rule","slot":S,"index":I}
- {"op":"set_style","key":K,"spec":{"fill":C,"font_color":C,"bold":true,"italic":true,"underline":true}}   shared style;
     add "slot":S to make it a table's own style. Colours: "#RRGGBB" or theme names accent1..accent6, tx1, tx2, bg1, bg2.
- {"op":"remove_style","key":K}
- {"op":"set_merge","slot":S,"merge":{"columns":[...],"within":[...],"mode":"merge"|"blank","row_types":["detail"]}}  (null removes)
- {"op":"set_slide","slide_id":N,"section":"...","include_if":"path.to.list","repeat":"path.to.list"}
- {"target":"template","op":"set_format","path":".column_or_value_path","format":F,"slot":S}
     changes how a value is shown, in the template itself. Table columns use a leading dot (".market_value"); text
     placeholders use their full path ("summary.income"). F is a formatter chain: number[:decimals], currency[:CODE],
     pct[:decimals], signed_pct[:decimals], date[:strftime], upper, lower, title, arrow[:band]; "" shows the raw value.

Prefer the smallest set of operations. Reuse existing styles when they fit (e.g. "negative" for red text).
If the request can't be expressed with these operations, return no changes and explain why in `summary`.
Write `summary` and each `explain` for a business user: plain words, no JSON, no jargon."""


def available() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def _context(manifest: dict, slot_id: str | None, payload: dict | None) -> str:
    slots = manifest.get("slots", [])
    focus = [s for s in slots if s["id"] == slot_id] if slot_id else slots
    brief = {
        "locale": manifest.get("locale"),
        "shared_styles": manifest.get("style_map", {}),
        "slides": [{k: v for k, v in s.items() if v} for s in manifest.get("slides", [])],
        "placeholders": {t: manifest.get("token_formats", {}).get(t) for t in manifest.get("tokens", [])},
        "slots": [{k: s.get(k) for k in ("id", "type", "columns", "fields", "column_formats", "row_types", "style_map", "rules",
                                          "merge", "repeat_columns", "options", "number_format", "series_styles", "optional")
                   if s.get(k) not in (None, [], {})} for s in focus],
        "other_slots": [{"id": s["id"], "type": s["type"]} for s in slots if s not in focus],
    }
    sample = {}
    for s in focus:
        v = (payload or {}).get(s["id"])
        if isinstance(v, list):  # the flat contract: rows
            sample[s["id"]] = {"rows": v[:4], "row_count": len(v)}
        elif isinstance(v, dict) and isinstance(v.get("rows"), list):
            sample[s["id"]] = {"rows": v["rows"][:4], "row_count": len(v["rows"])}
    out = "Template settings:\n" + json.dumps(brief, indent=1, default=str)
    if sample:
        out += "\n\nA few rows of this month's data (for wording conditions):\n" + json.dumps(sample, default=str)
    if slot_id:
        out += f"\n\nThe user is looking at the component `{slot_id}`; the request most likely concerns it."
    return out


def check(manifest: dict, changes: list[dict]) -> list[dict]:
    """Parse and validate each proposed op on its own (against the manifest with the earlier valid ops applied)."""
    current = manifest
    out = []
    for c in changes:
        item: dict[str, Any] = {"explain": c.get("explain", ""), "ok": False}
        try:
            op = json.loads(c["op"]) if isinstance(c.get("op"), str) else c.get("op")
            if not isinstance(op, dict):
                raise ValueError("not a JSON object")
            item["op"] = op
            if op.get("target") == "template":
                if op.get("op") != "set_format" or not str(op.get("path") or ""):
                    raise ValueError("template changes support only set_format with a path")
                for name, _ in parse_filters(str(op.get("format") or "")):
                    if name not in KNOWN_FILTERS:
                        raise ValueError(f"unknown format '{name}'")
                item["kind"] = "template"
            else:
                current, _ = apply_ops(current, [op])
                item["kind"] = "manifest"
            item["ok"] = True
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            item["error"] = str(exc)
        out.append(item)
    return out


def _ask(client, messages: list[dict]) -> dict:
    resp = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM,
        messages=messages,
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("the model declined this request")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("the answer was cut off; try a shorter request")
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:  # pragma: no cover - output_config.format guarantees JSON
        raise RuntimeError(f"unreadable answer: {exc}") from exc


def suggest(manifest: dict, request: str, slot_id: str | None = None, payload: dict | None = None, client=None) -> dict:
    """Propose changes for `request`. Returns {summary, changes: [{explain, op, kind, ok, error?}], questions}."""
    if not request.strip():
        raise ValueError("describe the change you want")
    if client is None:
        import anthropic

        client = anthropic.Anthropic()
    messages = [{"role": "user", "content": f"{_context(manifest, slot_id, payload)}\n\nRequest: {request.strip()}"}]
    answer = _ask(client, messages)
    checked = check(manifest, answer.get("changes", []))
    bad = [c for c in checked if not c["ok"]]
    if bad:  # one round of repair: tell the model what failed
        messages += [{"role": "assistant", "content": json.dumps(answer)},
                     {"role": "user", "content": "These operations were rejected; return the full corrected answer:\n"
                      + "\n".join(f"- {c.get('op') or c['explain']}: {c['error']}" for c in bad)}]
        answer = _ask(client, messages)
        checked = check(manifest, answer.get("changes", []))
    return {"summary": answer.get("summary", ""), "changes": checked, "questions": answer.get("questions", [])}

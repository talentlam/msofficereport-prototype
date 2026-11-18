"""Semantic style keys -> formatting, plus safe rule evaluation.

Precedence (later wins): prototype row -> style_map[row_type] -> rules -> data style keys -> inline raw overrides.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass
from typing import Any

from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_THEME_COLOR

from .models import ColorScale, Rule, StyleSpec

THEME = {
    "accent1": MSO_THEME_COLOR.ACCENT_1, "accent2": MSO_THEME_COLOR.ACCENT_2, "accent3": MSO_THEME_COLOR.ACCENT_3,
    "accent4": MSO_THEME_COLOR.ACCENT_4, "accent5": MSO_THEME_COLOR.ACCENT_5, "accent6": MSO_THEME_COLOR.ACCENT_6,
    "tx1": MSO_THEME_COLOR.TEXT_1, "tx2": MSO_THEME_COLOR.TEXT_2, "bg1": MSO_THEME_COLOR.BACKGROUND_1,
    "bg2": MSO_THEME_COLOR.BACKGROUND_2, "dk1": MSO_THEME_COLOR.DARK_1, "lt1": MSO_THEME_COLOR.LIGHT_1,
    "hlink": MSO_THEME_COLOR.HYPERLINK,
}
_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")


def set_color(color_format, value: str) -> None:
    m = _HEX.match(value.strip())
    if m:
        color_format.rgb = RGBColor.from_string(m.group(1).upper())
    elif value.strip().lower() in THEME:
        color_format.theme_color = THEME[value.strip().lower()]
    else:
        raise ValueError(f"unknown colour '{value}' (use #RRGGBB or a theme name like accent1)")


def apply_font(font, spec: StyleSpec) -> None:
    if spec.bold is not None:
        font.bold = spec.bold
    if spec.italic is not None:
        font.italic = spec.italic
    if spec.underline is not None:
        font.underline = spec.underline
    if spec.font_color:
        set_color(font.color, spec.font_color)


def apply_cell_style(cell, spec: StyleSpec) -> None:
    if spec.fill:
        cell.fill.solid()
        set_color(cell.fill.fore_color, spec.fill)
    for p in cell.text_frame.paragraphs:
        for r in p.runs:
            apply_font(r.font, spec)


def raw_style(d: dict[str, Any]) -> StyleSpec:
    return StyleSpec(**{k: v for k, v in d.items() if k in StyleSpec.model_fields})


# ------------------------------------------------------------------ rules
_RULE = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*(<=|>=|==|!=|<|>|in|not in)\s*(.+?)\s*$")


AGGREGATES = ("avg", "min", "max", "median", "sum")


@dataclass(frozen=True)
class Agg:
    """An aggregate reference (@avg, ...) on the right-hand side of a rule; resolved per field and scope."""

    name: str


def _literal(s: str) -> Any:
    s = s.strip()
    if s.startswith("@"):
        if s[1:] not in AGGREGATES:
            raise ValueError(f"unknown aggregate '{s}' (use {', '.join('@' + a for a in AGGREGATES)})")
        return Agg(s[1:])
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
        return s[1:-1]
    if s.startswith("[") and s.endswith("]"):
        return [_literal(x) for x in s[1:-1].split(",") if x.strip()]
    if s.lower() in {"null", "none"}:
        return None
    if s.lower() in {"true", "false"}:
        return s.lower() == "true"
    return float(s)


def parse_rule(expr: str):
    """Parse 'field op literal' (joined by 'and'/'or'). Raises ValueError on anything else."""
    ors = []
    for or_part in re.split(r"\s+or\s+", expr):
        ands = []
        for part in re.split(r"\s+and\s+", or_part):
            m = _RULE.match(part)
            if not m:
                raise ValueError(f"cannot parse rule condition '{part}' (expected: field op value)")
            ands.append((m.group(1), m.group(2), _literal(m.group(3))))
        ors.append(ands)
    return ors


def eval_rule(parsed, row: dict[str, Any], aggs: dict[tuple[str, str], float | None] | None = None) -> bool:
    def one(field, op, lit):
        if isinstance(lit, Agg):
            lit = (aggs or {}).get((field, lit.name))
            if lit is None:
                return False
        v = row.get(field)
        try:
            if op == "==":
                return v == lit or (isinstance(lit, float) and isinstance(v, (int, float)) and float(v) == lit)
            if op == "!=":
                return not one(field, "==", lit)
            if op == "in":
                return v in lit
            if op == "not in":
                return v not in lit
            if v is None:
                return False
            a, b = float(v), float(lit)
            return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]
        except (TypeError, ValueError):
            return False

    return any(all(one(*c) for c in ands) for ands in parsed)


# ------------------------------------------------------------------ rule evaluation over a whole table
def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def _aggregate(name: str, vals: list[float]) -> float | None:
    if not vals:
        return None
    return {"avg": lambda: sum(vals) / len(vals), "min": lambda: min(vals), "max": lambda: max(vals),
            "median": lambda: statistics.median(vals), "sum": lambda: sum(vals)}[name]()


def _needed_aggs(parsed) -> set[tuple[str, str]]:
    return {(f, lit.name) for ands in parsed for f, _op, lit in ands if isinstance(lit, Agg)}


def scale_color(scale: ColorScale, value: float) -> str:
    """Linear RGB interpolation between the two stops around value; clamped outside the range."""
    stops = [(v, c.lstrip("#")) for v, c in scale.stops]
    if value <= stops[0][0]:
        return "#" + stops[0][1].upper()
    for (v0, c0), (v1, c1) in zip(stops, stops[1:]):
        if value <= v1:
            t = 0.0 if v1 == v0 else (value - v0) / (v1 - v0)
            rgb = [round(int(c0[k:k + 2], 16) + (int(c1[k:k + 2], 16) - int(c0[k:k + 2], 16)) * t) for k in (0, 2, 4)]
            return "#" + "".join(f"{x:02X}" for x in rgb)
    return "#" + stops[-1][1].upper()


def _runs(indexes: list[int]) -> list[list[int]]:
    out: list[list[int]] = []
    for i in indexes:
        if out and out[-1][-1] == i - 1:
            out[-1].append(i)
        else:
            out.append([i])
    return out


Action = tuple[list[str] | None, "str | StyleSpec"]


def evaluate_rules(rules: list[Rule], rows: list[tuple[str, dict[str, Any]]],
                   declared_types: set[str] | None = None) -> tuple[list[list[Action]], list[str]]:
    """Pure: which formatting each data row gets from the manifest rules.

    rows: (row_type, cells) per data row. Returns per row a list of (columns or None for the whole row,
    style key or a computed StyleSpec), in rule order, plus error messages for rules that could not be parsed.
    """
    out: list[list[Action]] = [[] for _ in rows]
    errors: list[str] = []
    declared = declared_types or {rt for rt, _ in rows}
    for k, rule in enumerate(rules):
        try:
            parsed = parse_rule(rule.when) if rule.when else None
        except ValueError as exc:
            errors.append(f"rule {k + 1}: {exc}")
            continue
        needed = _needed_aggs(parsed) if parsed else set()
        stats = bool(needed or rule.top or rule.bottom or rule.scale)
        types = set(rule.row_types) or ({"detail"} if stats and "detail" in declared else None)
        match = [i for i, (rt, _) in enumerate(rows) if types is None or rt in types]
        groups = _runs(match) if rule.scope == "group" else [match]
        if rule.scope == "group" and rule.group_by:
            split: list[list[int]] = []
            for g in groups:
                for i in g:
                    if split and split[-1][-1] == i - 1 and rows[i][1].get(rule.group_by) == rows[split[-1][-1]][1].get(rule.group_by):
                        split[-1].append(i)
                    else:
                        split.append([i])
            groups = split
        cols = rule.target_cells()
        for g in groups:
            scope = {i: {**rows[i][1], "row_type": rows[i][0]} for i in g}
            aggs = {(f, name): _aggregate(name, [x for x in (_num(scope[i].get(f)) for i in g) if x is not None])
                    for f, name in needed}
            ranked: set[int] | None = None
            if rule.top or rule.bottom:
                field = rule.by or rule.cell
                vals = {i: _num(scope[i].get(field)) for i in g}
                nums = sorted(v for v in vals.values() if v is not None)
                ranked = set()
                if nums:
                    if rule.top:
                        thr = nums[-min(rule.top, len(nums))]
                        ranked |= {i for i, v in vals.items() if v is not None and v >= thr}
                    if rule.bottom:
                        thr = nums[min(rule.bottom, len(nums)) - 1]
                        ranked |= {i for i, v in vals.items() if v is not None and v <= thr}
            for i in g:
                if parsed is not None and not eval_rule(parsed, scope[i], aggs):
                    continue
                if ranked is not None and i not in ranked:
                    continue
                if rule.scale is not None:
                    v = _num(scope[i].get(cols[0]))
                    if v is None:
                        continue
                    out[i].append((cols, StyleSpec(**{rule.scale.target: scale_color(rule.scale, v)})))
                else:
                    out[i].append((cols, rule.style))
    return out, errors

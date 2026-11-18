"""Semantic style keys -> formatting, plus safe rule evaluation.

Precedence (later wins): prototype row -> style_map[row_type] -> rules -> data style keys -> inline raw overrides.
"""
from __future__ import annotations

import re
from typing import Any

from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_THEME_COLOR

from .models import StyleSpec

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


def _literal(s: str) -> Any:
    s = s.strip()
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


def eval_rule(parsed, row: dict[str, Any]) -> bool:
    def one(field, op, lit):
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

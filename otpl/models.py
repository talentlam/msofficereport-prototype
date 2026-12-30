"""Core data models: manifest (the template contract), payload IR helpers and the render report.

The manifest is format-specific (locators point into PPTX XML); the payload/contract are not.
"""
from __future__ import annotations

import re
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

EMU_PER_INCH = 914400
EMU_PER_PT = 12700


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Locator(_Model):
    slide_id: int = Field(description="PowerPoint sldId; stable when slides are reordered")
    shape_id: int = Field(description="cNvPr id of the shape on that slide")
    shape_name: str = ""


class StyleSpec(_Model):
    """Formatting a semantic style key resolves to. Colours: '#RRGGBB' or a theme name (accent1, tx1, ...)."""

    fill: Optional[str] = None
    font_color: Optional[str] = None
    bold: Optional[bool] = None
    italic: Optional[bool] = None
    underline: Optional[bool] = None


class ColorScale(_Model):
    """Colour scale over a numeric column: values are interpolated between sorted stops (clamped at the ends)."""

    stops: list[tuple[float, str]] = Field(min_length=2, description="[[value, '#RRGGBB'], ...] in ascending value order")
    target: Literal["fill", "font_color"] = "fill"

    @model_validator(mode="after")
    def _check(self):
        vals = [v for v, _ in self.stops]
        if vals != sorted(vals):
            raise ValueError("colour scale stops must be in ascending value order")
        for _, c in self.stops:
            if not re.fullmatch(r"#?[0-9a-fA-F]{6}", c):
                raise ValueError(f"colour scale stop '{c}' must be #RRGGBB (theme colours cannot be interpolated)")
        return self


class Rule(_Model):
    """Engine-side conditional format, re-evaluated against the data on every render.

    Examples:
      {"when": "revenue < 0", "cell": "revenue", "style": "negative"}
      {"when": "revenue >= @avg", "cells": ["product", "revenue"], "style": "highlight", "row_types": ["detail"]}
      {"top": 1, "by": "revenue", "scope": "group", "group_by": "region", "style": "best"}
      {"cell": "margin", "scale": {"stops": [[0, "#F8696B"], [0.2, "#FFEB84"], [0.4, "#63BE7B"]]}}
    `@avg/@min/@max/@median/@sum` on the right of a comparison are computed over the rows the rule applies to
    (its row_types, within the table or within each group).
    """

    when: Optional[str] = Field(default=None, description="'field op value' joined by and/or; value may be @avg, @min, @max, @median, @sum")
    style: Optional[str] = Field(default=None, description="Style key to apply (from the style map)")
    cell: Optional[str] = Field(default=None, description="Column to style; omit (and omit cells) to style the whole row")
    cells: list[str] = Field(default_factory=list, description="Several columns to style")
    row_types: list[str] = Field(default_factory=list, description="Only rows of these types; default: all rows, or 'detail' for aggregates/ranks/scales")
    scope: Literal["table", "group"] = Field(default="table", description="'group': aggregates and ranks are computed per group instead of over the whole table")
    group_by: Optional[str] = Field(default=None, description="With scope 'group': a new group starts when this field changes (flat tables). Without it, groups are runs of matching rows between other row types (e.g. between group0 headers)")
    top: Optional[int] = Field(default=None, ge=1, description="Match the N rows with the highest `by` value (ties included)")
    bottom: Optional[int] = Field(default=None, ge=1, description="Match the N rows with the lowest `by` value (ties included)")
    by: Optional[str] = Field(default=None, description="Field ranked by top/bottom; default: cell")
    scale: Optional[ColorScale] = None

    @model_validator(mode="after")
    def _check(self):
        if (self.style is None) == (self.scale is None):
            raise ValueError("a rule needs exactly one of 'style' or 'scale'")
        if self.scale is not None and not (self.cell or len(self.cells) == 1):
            raise ValueError("a colour-scale rule needs a single 'cell'")
        if (self.top or self.bottom) and not (self.by or self.cell):
            raise ValueError("top/bottom rules need 'by' (or 'cell')")
        return self

    def target_cells(self) -> list[str] | None:
        """Columns to style, or None for the whole row."""
        cols = ([self.cell] if self.cell else []) + [c for c in self.cells if c != self.cell]
        return cols or None


class MergeSpec(_Model):
    """Vertical merging of repeated values, recomputed after pagination on every render.

    Columns are hierarchical in list order: a run in a later column also breaks when an earlier one changes.
    Runs never cross a slide, so a continuation slide shows the value again at its top.
    """

    columns: list[str] = Field(default_factory=list)
    within: list[str] = Field(default_factory=list, description="Columns that bound the runs without merging themselves: a run breaks where any of them changes (e.g. merge Sector within Region)")
    row_types: list[str] = Field(default_factory=lambda: ["detail"], description="Only rows of these types merge; any other row breaks the run")
    mode: Literal["merge", "blank"] = Field(default="merge", description="'merge' spans the cells (rowSpan); 'blank' keeps the cells and hides the repeats")


class RowTypeSpec(_Model):
    proto_row: int = Field(description="0-based index of the prototype row in the template table")


class TableOptions(_Model):
    overflow: Literal["paginate", "shrink", "truncate", "error", "none"] = "paginate"
    max_bottom_in: Optional[float] = Field(default=None, description="Lowest edge the table may reach (inches from slide top). Default: slide height - 0.5in")
    repeat_header: bool = True
    keep_with_next: list[str] = Field(default_factory=lambda: ["group0", "group1"])
    min_rows_last_page: int = 3
    continuation_top_in: Optional[float] = Field(default=None, description="Move the table up to this top edge on continuation slides")
    continuation_keep: list[str] = Field(default_factory=list, description="Other slot ids to keep on continuation slides (all other slots are removed)")
    continuation_title: Optional[str] = Field(default=" (cont. {page}/{pages})", description="Suffix appended to the title shape on continuation slides")
    title_shape: Optional[str] = Field(default=None, description="Shape name of the title; default: slide title placeholder or a shape named 'title'")
    min_font_pt: float = 8.0
    safety_margin: float = 0.04


class TextOptions(_Model):
    overflow: Literal["shrink", "truncate", "none"] = "shrink"
    min_font_pt: float = 9.0
    autolink: bool = True
    markup: Literal["auto", "html", "markdown", "plain"] = Field(
        "auto", description="How styling in the data's text is read: auto (HTML when it has HTML tags, else Markdown-lite), html, markdown, or plain (shown as typed)")


class _SlotBase(_Model):
    id: str
    locator: Locator
    optional: bool = False
    description: str = ""


class TextSlot(_SlotBase):
    type: Literal["text", "rich_text"] = "rich_text"
    options: TextOptions = Field(default_factory=TextOptions)
    sample: Optional[str] = Field(None, description="the template text box's own text: the example and preview data, so a preview looks like the design")
    missing_text: Optional[str] = Field(None, description="Optional text box with no value in the data (key absent, null or empty): show this text instead of leaving it empty")


class RepeatColumns(_Model):
    """A transposed table: one template column (the example column) is repeated for each entry of the data's
    `columns` list, e.g. one column per fund with statistics as rows.

    Header cells of the example column read the column's own fields ({{.fund}}); body cells read the row's
    fields, where a list-valued field holds one value per column ({"statistic": "Return", "value": [0.12, 0.08]}).
    The example column's width is shared by the columns on a slide; more than `max_per_slide` columns continue
    on extra slides, with the other columns repeated.
    """

    proto_col: int = Field(ge=0, description="Index of the example column in the template table")
    fields: list[str] = Field(default_factory=list, description="Fields each entry of `columns` has (from the header's dot tokens)")
    max_per_slide: int = Field(default=6, ge=1)
    continuation_title: Optional[str] = Field(default=" ({first}–{last} of {total})", description="Title suffix when the columns need more than one slide")


class TableSlot(_SlotBase):
    type: Literal["table"] = "table"
    columns: list[str]
    fields: list[str] = Field(default_factory=list, description="Other fields the example rows read (e.g. a group header row's {{.asset_class}}), besides the columns")
    column_formats: dict[str, str] = Field(default_factory=dict, description="column -> formatter chain, e.g. {'revenue': 'currency'}")
    sample: Optional[dict] = Field(None, description="the template table's own example rows (payload shape), when they hold no placeholders: the example and preview data, so a preview looks like the design")
    header_rows: int = 1
    row_types: dict[str, RowTypeSpec]
    style_map: dict[str, StyleSpec] = Field(default_factory=dict)
    rules: list[Rule] = Field(default_factory=list)
    allow_inline_style: bool = False
    merge: Optional[MergeSpec] = None
    repeat_columns: Optional[RepeatColumns] = None
    options: TableOptions = Field(default_factory=TableOptions)


class ChartAxis(_Model):
    """The value axis: fixed range / step / number format; None leaves the template's (automatic) setting."""
    min: Optional[float] = None
    max: Optional[float] = None
    major_unit: Optional[float] = None
    number_format: Optional[str] = None


class ChartRule(_Model):
    """Colour the points of a chart that meet a condition, e.g. negative values red, the largest bar highlighted."""
    when: Literal["negative", "positive", "max", "min", "top", "bottom", "above", "below"]
    n: int = 1
    value: Optional[float] = None
    series: Optional[str] = None
    color: str


class ChartSlot(_SlotBase):
    type: Literal["chart"] = "chart"
    chart_kind: Literal["category", "xy", "bubble", "waterfall"] = "category"
    series_styles: dict[str, int] = Field(default_factory=dict, description="style key -> template series index whose formatting to reuse")
    number_format: Optional[str] = None
    sample: Optional[dict] = Field(None, description="the template chart's own data (payload shape): the example and preview data, so a preview looks like the design")
    axis: Optional[ChartAxis] = None
    label_format: Optional[str] = Field(None, description="number format of the data labels (Excel code, e.g. 0.0%)")
    rules: list[ChartRule] = Field(default_factory=list)


class TocSlot(_SlotBase):
    """A table of contents, filled by the engine after pagination (not from the payload).

    One row per section (SlideSpec.section) in output order, cloned from `proto_row`. Cells can use
    {{.title}}, {{.page}} (first slide), {{.pages}} ("4" or "4–6") and {{.last_page}}; plain cells follow `columns`.
    """

    type: Literal["toc"] = "toc"
    columns: list[str] = Field(default_factory=lambda: ["title", "page"])
    header_rows: int = 1
    proto_row: int = Field(default=1, description="0-based row of the template table to copy for each entry")


class ImageSlot(_SlotBase):
    type: Literal["image"] = "image"
    fit: Literal["contain", "cover", "stretch"] = "contain"


Slot = Annotated[Union[TextSlot, TableSlot, ChartSlot, ImageSlot, TocSlot], Field(discriminator="type")]


class SlideSpec(_Model):
    slide_id: int
    include_if: Optional[str] = Field(default=None, description="Payload path; slide dropped when falsy/empty")
    repeat: Optional[str] = Field(default=None, description="Payload path to a list; one slide per item, item available as {{item.*}}")
    section: Optional[str] = Field(default=None, description="Section title for the table of contents; its page numbers are worked out after pagination")
    header_footer: bool = Field(default=True, description="Shows the deck's header & footer (when one is defined); False opts this slide out")
    legal: bool = Field(default=False, description="A page of legal wording, wherever it is in the deck (found by the analyzer): it can't be switched off for a client")


class HeaderFooterSpec(_Model):
    """The deck's header & footer: defined once, on every slide that doesn't opt out (SlideSpec.header_footer).
    Written into the template as PowerPoint's own footer / date / slide-number placeholders (and a header box), all
    in the same position and style. Text may hold {{placeholders}}."""
    footer: Optional[str] = Field(None, description="Footer text, e.g. '{{client.name}} · Confidential'")
    date: Optional[str] = Field(None, description="Date text, e.g. '{{report.date|date:%B %Y}}'")
    page_numbers: Literal["off", "n", "n_slash_m", "n_of_m", "page_n", "page_n_of_m"] = "off"
    header: Optional[str] = Field(None, description="Header text along the top edge (PowerPoint slides have no header placeholder)")


class CoverPlace(_Model):
    """A slide whose content is a shared cover design: redrawn on every run from the version in force."""
    page: str = Field(description="Which shared cover (its id)")
    slide_id: int
    fields: dict[str, str] = Field(default_factory=dict, description="The cover's lines: report, title, client, date. Text with {{placeholders}}")


class DisclosurePlace(_Model):
    """A text box filled with the shared disclosures that apply to the client and the report, not from the data."""
    slot: str


class SharedPages(_Model):
    """Pages this report takes from the shared set (otpl/shared.py) instead of holding itself."""
    cover: Optional[CoverPlace] = None
    disclosures: Optional[DisclosurePlace] = None


FIELD_TYPES = ("text", "number", "currency", "percent", "date", "boolean", "rich_text", "table", "chart", "image", "list")


class FieldInfo(_Model):
    """What a data field is for, written for the data engineer and the report designer. Unset values are suggested
    from the template (otpl/fieldinfo.py); what's stored here is what a person wrote or confirmed."""
    description: Optional[str] = Field(None, description="What the value means and where it comes from in business terms")
    type: Optional[Literal["text", "number", "currency", "percent", "date", "boolean", "rich_text", "table", "chart", "image", "list"]] = None
    example: Any = None
    notes: Optional[str] = Field(None, description="Owner, source system, downstream use: what to check before changing it")
    source: Optional[list[str]] = Field(None, description="Data model columns that feed it (table.column); suggested from the SQL rules")
    reviewed: bool = Field(False, description="A person has checked the suggested description and type")


class Manifest(_Model):
    template: str = "untitled"
    version: int = 1
    locale: str = "en-US"
    tokens: list[str] = Field(default_factory=list, description="Inline token paths found in the template (derived)")
    optional_tokens: list[str] = Field(default_factory=list)
    token_defaults: dict[str, str] = Field(default_factory=dict, description="Placeholder path -> text shown when the data has no value for it (absent, null or empty); a placeholder with a set text is optional")
    token_formats: dict[str, str] = Field(default_factory=dict, description="token path -> first formatter used (type hint for samples)")
    slides: list[SlideSpec] = Field(default_factory=list)
    slots: list[Slot] = Field(default_factory=list)
    style_map: dict[str, StyleSpec] = Field(default_factory=dict, description="Global style keys, merged under each table's style_map")
    name_colors: dict[str, str] = Field(default_factory=dict, description="Colours by name for every chart in the deck: a slice, bar or series called e.g. 'Equity' takes this colour wherever it appears (theme name like 'accent4', or '#RRGGBB'); names match ignoring case")
    static_shapes: list[Locator] = Field(default_factory=list, description="Shapes the author marked fixed: the analyzer makes no slot of them (kept across re-uploads by slide position and shape id)")
    header_footer: Optional[HeaderFooterSpec] = Field(None, description="The deck's header & footer, applied to every slide that doesn't opt out")
    shared: Optional[SharedPages] = Field(None, description="Cover and disclosures that come from the shared pages; the data doesn't send them")
    fields: dict[str, FieldInfo] = Field(default_factory=dict, description="Per data field (contract path; table columns as `slot[].column`): description, type, example, notes. Missing entries are suggested")

    @model_validator(mode="after")
    def _defaults_are_optional(self):
        """A placeholder with a set text for missing data is optional: the data may leave it out."""
        extra = [k for k in self.token_defaults if k not in self.optional_tokens]
        if extra:
            self.optional_tokens = [*self.optional_tokens, *extra]
        return self

    @property
    def shared_slot(self) -> str | None:
        """The text box the shared disclosures fill (not part of what the data sends)."""
        return self.shared.disclosures.slot if self.shared and self.shared.disclosures else None

    def slot(self, slot_id: str):
        for s in self.slots:
            if s.id == slot_id:
                return s
        return None


# ---------------------------------------------------------------- render report
class Finding(_Model):
    level: Literal["info", "warning", "error"]
    code: str
    message: str
    slot: Optional[str] = None
    slide: Optional[int] = None


class SlotReport(_Model):
    slot: str
    type: str
    status: Literal["filled", "skipped", "error"] = "filled"
    rows: Optional[int] = None
    pages: Optional[list[list[int]]] = None
    font_scale: Optional[float] = None
    details: dict[str, Any] = Field(default_factory=dict)


class RenderReport(_Model):
    ok: bool = True
    template_sha256: str = ""
    payload_sha256: str = ""
    manifest_version: int = 1
    slides_in: int = 0
    slides_out: int = 0
    slide_sources: list[Optional[int]] = Field(default_factory=list, description="For each output slide, the template slide id it came from")
    slots: list[SlotReport] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    inline_overrides: int = 0
    qa: Optional[dict[str, Any]] = None
    ooxml_validation: Optional[dict[str, Any]] = Field(default=None, description="Open XML schema/semantic validation (openxml-audit), when requested")

    def add(self, level: str, code: str, message: str, slot: str | None = None, slide: int | None = None) -> None:
        self.findings.append(Finding(level=level, code=code, message=message, slot=slot, slide=slide))
        if level == "error":
            self.ok = False

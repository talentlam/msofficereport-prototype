"""Core data models: manifest (the template contract), payload IR helpers and the render report.

The manifest is format-specific (locators point into PPTX XML); the payload/contract are not.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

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


class Rule(_Model):
    """Engine-side conditional style, e.g. {"when": "revenue < 0", "cell": "revenue", "style": "negative"}."""

    when: str
    style: str
    cell: Optional[str] = Field(default=None, description="Column to style; omit to style the whole row")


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


class _SlotBase(_Model):
    id: str
    locator: Locator
    optional: bool = False
    description: str = ""


class TextSlot(_SlotBase):
    type: Literal["text", "rich_text"] = "rich_text"
    options: TextOptions = Field(default_factory=TextOptions)


class TableSlot(_SlotBase):
    type: Literal["table"] = "table"
    columns: list[str]
    column_formats: dict[str, str] = Field(default_factory=dict, description="column -> formatter chain, e.g. {'revenue': 'currency'}")
    header_rows: int = 1
    row_types: dict[str, RowTypeSpec]
    style_map: dict[str, StyleSpec] = Field(default_factory=dict)
    rules: list[Rule] = Field(default_factory=list)
    allow_inline_style: bool = False
    options: TableOptions = Field(default_factory=TableOptions)


class ChartSlot(_SlotBase):
    type: Literal["chart"] = "chart"
    chart_kind: Literal["category", "xy"] = "category"
    series_styles: dict[str, int] = Field(default_factory=dict, description="style key -> template series index whose formatting to reuse")
    number_format: Optional[str] = None


class ImageSlot(_SlotBase):
    type: Literal["image"] = "image"
    fit: Literal["contain", "cover", "stretch"] = "contain"


Slot = Annotated[Union[TextSlot, TableSlot, ChartSlot, ImageSlot], Field(discriminator="type")]


class SlideSpec(_Model):
    slide_id: int
    include_if: Optional[str] = Field(default=None, description="Payload path; slide dropped when falsy/empty")
    repeat: Optional[str] = Field(default=None, description="Payload path to a list; one slide per item, item available as {{item.*}}")


class Manifest(_Model):
    template: str = "untitled"
    version: int = 1
    locale: str = "en-US"
    tokens: list[str] = Field(default_factory=list, description="Inline token paths found in the template (derived)")
    optional_tokens: list[str] = Field(default_factory=list)
    token_formats: dict[str, str] = Field(default_factory=dict, description="token path -> first formatter used (type hint for samples)")
    slides: list[SlideSpec] = Field(default_factory=list)
    slots: list[Slot] = Field(default_factory=list)
    style_map: dict[str, StyleSpec] = Field(default_factory=dict, description="Global style keys, merged under each table's style_map")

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
    slots: list[SlotReport] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    inline_overrides: int = 0
    qa: Optional[dict[str, Any]] = None

    def add(self, level: str, code: str, message: str, slot: str | None = None, slide: int | None = None) -> None:
        self.findings.append(Finding(level=level, code=code, message=message, slot=slot, slide=slide))
        if level == "error":
            self.ok = False

from pptx import Presentation
from pptx.util import Inches

from otpl import text as T


def _para(chunks):
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    p = s.shapes.add_textbox(0, 0, Inches(5), Inches(1)).text_frame.paragraphs[0]
    for txt, bold in chunks:
        r = p.add_run()
        r.text = txt
        r.font.bold = bold
    return p


def test_token_split_across_runs_keeps_start_run_style():
    p = _para([("Revenue: {{", False), ("kpi.rev", True), ("enue|currency}} up ", False), ("{{kpi.delta|pct:1}}", True)])
    ctx = T.FillContext({"kpi": {"revenue": 1234567, "delta": 0.123}})
    assert T.replace_tokens_in_paragraph(p, ctx.resolve) == 2
    assert [(r.text, r.font.bold) for r in p.runs] == [("Revenue: $1,234,567", False), (" up ", False), ("12.3%", True)]
    assert not ctx.missing


def test_formatters_and_locales():
    f = lambda v, spec, loc="en-US": T.apply_filters(v, T.parse_filters(spec), loc)  # noqa: E731
    assert f(1234.5, "currency") == "$1,234.50"
    assert f(-1200, "currency") == "-$1,200"
    assert f(1234.5, "currency:EUR", "de-DE") == "1.234,50 €"
    assert f(0.124, "signed_pct:1") == "+12.4%"
    assert f("2026-10-31", "date:%B %Y") == "October 2026"
    assert f(None, "default:'n/a'") == "n/a"
    assert f(18250, "number") == "18,250"


def test_missing_token_is_reported():
    p = _para([("Hi {{client.name}}", False)])
    ctx = T.FillContext({})
    T.replace_tokens_in_paragraph(p, ctx.resolve)
    assert ctx.missing == ["client.name"]


def test_markdown_lite_and_autolink():
    paras = T.to_paragraphs("Grew **12%**, see [docs](https://x.example) or mail ops@acme.com\n- bullet _one_")
    runs = paras[0].runs
    assert any(r.text == "12%" and r.bold for r in runs)
    assert any(r.text == "docs" and r.link == "https://x.example" for r in runs)
    assert any(r.text == "ops@acme.com" and r.link == "mailto:ops@acme.com" for r in runs)
    assert paras[1].bullet and any(r.text == "one" and r.italic for r in paras[1].runs)


def test_unsafe_link_scheme_is_dropped():
    paras = T.to_paragraphs("[click](javascript:alert(1))")
    assert paras[0].runs[0].link is None


def test_run_list_input():
    paras = T.to_paragraphs([{"text": "a"}, {"text": "b", "bold": True, "link": "mailto:x@y.z"}])
    assert [(r.text, r.bold, r.link) for r in paras[0].runs] == [("a", False, None), ("b", True, "mailto:x@y.z")]


def test_html_subset_is_read_safely():
    paras = T.to_paragraphs('<div>A <a href="javascript:alert(1)">x</a> <a href="https://e.com">e</a><script>bad()</script></div>'
                            '<ul><li>one<ul><li>nested</li></ul></li></ul>')
    assert [r.link for r in paras[0].runs if r.text in ("x", "e")] == [None, "https://e.com"]
    assert "bad" not in T.plain_text(paras)
    assert [(p.bullet, p.level, T.plain_text([p])) for p in paras[1:]] == [(True, 0, "one"), (True, 1, "nested")]
    # a string that only mentions < and > stays text; markup="plain" shows tags as typed
    assert T.plain_text(T.to_paragraphs("Return < 5% and > 2%")) == "Return < 5% and > 2%"
    assert T.plain_text(T.to_paragraphs("<b>x</b>", markup="plain")) == "<b>x</b>"
    assert T.plain_text(T.to_paragraphs("**b**", markup="html")) == "**b**"
    assert T.css_color("#abc") == "#AABBCC" and T.css_color("rgb(255, 0, 16)") == "#FF0010" and T.css_color("accent1") == "accent1"
    assert T.css_color("nope") is None

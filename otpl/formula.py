"""Formulas for computed parameters: a small, spreadsheet-like language that is parsed, never executed as code.

    PRIOR_PERIOD_END(as_of, frequency)        -> 2026-08-31 for as_of 2026-09-30, frequency "monthly"
    EOMONTH(as_of, -12)                       -> 2025-09-30
    IF(frequency = "monthly", 1, 3)

What a formula can contain:
- parameter names (`as_of`), numbers (`12`, `-0.5`), text in quotes (`"monthly"`), TRUE / FALSE;
- operators `+ - * /`, `&` (joins text), comparisons `= <> < > <= >=` (text compares ignoring case);
- calls to the functions in FUNCTIONS (names ignore case). `date ± number` moves by days; `date - date` is days.

Dates are calendar dates: month-ends are calendar month-ends (no business-day or holiday shifting). Frequencies:
monthly, quarterly, semiannual, annual (also month/quarter/half/year, M/Q/H/A/Y). There is deliberately no TODAY():
a report re-run for a past period must give the same values, so every date comes from a parameter.

Adding a function: write it below with the @fn decorator (name, signature, one-line doc, an example and its
result); tests/test_params.py checks every example, and GET /api/params/functions lists them for people and agents.
"""
from __future__ import annotations

import calendar
import datetime as dt
import difflib
import re
from dataclasses import dataclass
from typing import Any, Callable


class FormulaError(ValueError):
    """A formula that can't be read or worked out; the message says where and why, in plain words."""


# ------------------------------------------------------------------ values
def to_date(v: Any, what: str = "value") -> dt.date:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, str):
        try:
            return dt.date.fromisoformat(v.strip()[:10])
        except ValueError:
            pass
    raise FormulaError(f"{what} must be a date (YYYY-MM-DD), got {v!r}")


def to_number(v: Any, what: str = "value") -> float | int:
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        try:
            n = float(v.replace(",", ""))
            return int(n) if n.is_integer() else n
        except ValueError:
            pass
    raise FormulaError(f"{what} must be a number, got {v!r}")


def to_text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def truthy(v: Any) -> bool:
    if isinstance(v, str):
        if v.strip().upper() in ("TRUE", "FALSE"):
            return v.strip().upper() == "TRUE"
        raise FormulaError(f"expected TRUE or FALSE, got {v!r}")
    return bool(v)


_FREQ = {
    "monthly": 1, "month": 1, "m": 1, "1m": 1,
    "quarterly": 3, "quarter": 3, "q": 3, "3m": 3,
    "semiannual": 6, "semi-annual": 6, "semiannually": 6, "half": 6, "halfyearly": 6, "half-yearly": 6, "h": 6, "6m": 6,
    "annual": 12, "annually": 12, "yearly": 12, "year": 12, "a": 12, "y": 12, "12m": 12,
}


def months_in(freq: Any) -> int:
    """How many months one period of `freq` spans: monthly 1, quarterly 3, semiannual 6, annual 12."""
    k = to_text(freq).strip().lower().replace("_", "").replace(" ", "")
    if k in _FREQ:
        return _FREQ[k]
    raise FormulaError(f"frequency must be monthly, quarterly, semiannual or annual, got {freq!r}")


def add_months(d: dt.date, n: int) -> dt.date:
    """Same day n months later (or earlier), kept within the month: Jan 31 + 1 month = Feb 28/29."""
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return dt.date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def month_end(d: dt.date, n: int = 0) -> dt.date:
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return dt.date(y, m + 1, calendar.monthrange(y, m + 1)[1])


def period_start(d: dt.date, months: int) -> dt.date:
    first = (d.month - 1) // months * months + 1
    return dt.date(d.year, first, 1)


def period_end(d: dt.date, months: int) -> dt.date:
    return month_end(period_start(d, months), months - 1)


# ------------------------------------------------------------------ the function library
@dataclass
class Fn:
    name: str
    signature: str
    doc: str
    example: str
    result: str
    impl: Callable[..., Any]
    nargs: tuple[int, int | None]
    lazy: bool = False  # gets its arguments unevaluated (IF, COALESCE, SWITCH)
    group: str = "Dates"


FUNCTIONS: dict[str, Fn] = {}


def fn(signature: str, doc: str, example: str, result: str, *, nargs: tuple[int, int | None], lazy: bool = False,
       group: str = "Dates"):
    def deco(f: Callable[..., Any]) -> Callable[..., Any]:
        name = signature.split("(")[0]
        FUNCTIONS[name] = Fn(name, signature, doc, example, result, f, nargs, lazy, group)
        return f
    return deco


@fn("PRIOR_PERIOD_END(date, frequency)", "The calendar end of the period before the one `date` is in: where a "
    "period's performance starts from.", 'PRIOR_PERIOD_END(DATE(2026, 9, 30), "monthly")', "2026-08-31", nargs=(2, 2))
def _prior_period_end(d, f):
    return period_start(to_date(d, "PRIOR_PERIOD_END's date"), months_in(f)) - dt.timedelta(days=1)


@fn("PRIOR_PERIOD_START(date, frequency)", "The first day of the period before the one `date` is in.",
    'PRIOR_PERIOD_START(DATE(2026, 9, 30), "quarterly")', "2026-04-01", nargs=(2, 2))
def _prior_period_start(d, f):
    m = months_in(f)
    return period_start(period_start(to_date(d, "PRIOR_PERIOD_START's date"), m) - dt.timedelta(days=1), m)


@fn("PERIOD_START(date, frequency)", "The first day of the period `date` is in (calendar months, quarters, halves, "
    "years).", 'PERIOD_START(DATE(2026, 9, 30), "quarterly")', "2026-07-01", nargs=(2, 2))
def _period_start(d, f):
    return period_start(to_date(d, "PERIOD_START's date"), months_in(f))


@fn("PERIOD_END(date, frequency)", "The last day of the period `date` is in.",
    'PERIOD_END(DATE(2026, 8, 15), "quarterly")', "2026-09-30", nargs=(2, 2))
def _period_end(d, f):
    return period_end(to_date(d, "PERIOD_END's date"), months_in(f))


@fn("PERIODS_BACK_END(date, frequency, n)", "The end of the period n periods before the one `date` is in "
    "(1 = PRIOR_PERIOD_END).", 'PERIODS_BACK_END(DATE(2026, 9, 30), "quarterly", 4)', "2025-09-30", nargs=(3, 3))
def _periods_back_end(d, f, n):
    m = months_in(f)
    return month_end(period_start(to_date(d, "PERIODS_BACK_END's date"), m), -1 - m * (int(to_number(n)) - 1))


@fn("EOMONTH(date, months)", "The last day of the month, `months` months away (spreadsheet EOMONTH).",
    "EOMONTH(DATE(2026, 9, 30), -1)", "2026-08-31", nargs=(2, 2))
def _eomonth(d, n):
    return month_end(to_date(d, "EOMONTH's date"), int(to_number(n, "EOMONTH's months")))


@fn("EDATE(date, months)", "The same day `months` months away, kept inside the month (spreadsheet EDATE).",
    "EDATE(DATE(2026, 3, 31), -1)", "2026-02-28", nargs=(2, 2))
def _edate(d, n):
    return add_months(to_date(d, "EDATE's date"), int(to_number(n, "EDATE's months")))


@fn("YEAR_START(date)", "January 1 of `date`'s year.", "YEAR_START(DATE(2026, 9, 30))", "2026-01-01", nargs=(1, 1))
def _year_start(d):
    return dt.date(to_date(d, "YEAR_START's date").year, 1, 1)


@fn("YEAR_END(date)", "December 31 of `date`'s year.", "YEAR_END(DATE(2026, 9, 30))", "2026-12-31", nargs=(1, 1))
def _year_end(d):
    return dt.date(to_date(d, "YEAR_END's date").year, 12, 31)


@fn("PRIOR_YEAR_END(date)", "December 31 of the year before: where year-to-date starts from.",
    "PRIOR_YEAR_END(DATE(2026, 9, 30))", "2025-12-31", nargs=(1, 1))
def _prior_year_end(d):
    return dt.date(to_date(d, "PRIOR_YEAR_END's date").year - 1, 12, 31)


@fn("QUARTER_START(date)", "The first day of `date`'s calendar quarter.", "QUARTER_START(DATE(2026, 9, 30))",
    "2026-07-01", nargs=(1, 1))
def _quarter_start(d):
    return period_start(to_date(d, "QUARTER_START's date"), 3)


@fn("QUARTER_END(date)", "The last day of `date`'s calendar quarter.", "QUARTER_END(DATE(2026, 8, 15))",
    "2026-09-30", nargs=(1, 1))
def _quarter_end(d):
    return period_end(to_date(d, "QUARTER_END's date"), 3)


@fn("DATE(year, month, day)", "A date from its parts, or from text: DATE(\"2026-09-30\").", "DATE(2026, 9, 30)",
    "2026-09-30", nargs=(1, 3))
def _date(*a):
    if len(a) == 1:
        return to_date(a[0], "DATE's text")
    if len(a) != 3:
        raise FormulaError("DATE takes (year, month, day) or one text date")
    try:
        return dt.date(*(int(to_number(x)) for x in a))
    except ValueError as exc:
        raise FormulaError(f"DATE{tuple(a)} is not a real date") from exc


@fn("YEAR(date)", "The year of a date.", "YEAR(DATE(2026, 9, 30))", "2026", nargs=(1, 1))
def _year(d):
    return to_date(d, "YEAR's date").year


@fn("MONTH(date)", "The month of a date, 1-12.", "MONTH(DATE(2026, 9, 30))", "9", nargs=(1, 1))
def _month(d):
    return to_date(d, "MONTH's date").month


@fn("DAY(date)", "The day of the month of a date.", "DAY(DATE(2026, 9, 30))", "30", nargs=(1, 1))
def _day(d):
    return to_date(d, "DAY's date").day


@fn("DAYS(end, start)", "Days from `start` to `end`.", "DAYS(DATE(2026, 9, 30), DATE(2026, 8, 31))", "30", nargs=(2, 2))
def _days(e, s):
    return (to_date(e, "DAYS's end") - to_date(s, "DAYS's start")).days


@fn("MONTHS_IN(frequency)", "How many months one period spans: monthly 1, quarterly 3, semiannual 6, annual 12.",
    'MONTHS_IN("quarterly")', "3", nargs=(1, 1))
def _months_in(f):
    return months_in(f)


@fn("IF(condition, then, otherwise)", "`then` when the condition holds, else `otherwise`.",
    'IF(1 > 2, "yes", "no")', "no", nargs=(2, 3), lazy=True, group="Logic")
def _if(ev, c, a, b=None):
    return ev(a) if truthy(ev(c)) else (ev(b) if b is not None else False)


@fn("COALESCE(value, ...)", "The first value that isn't blank.", 'COALESCE("", "fallback")', "fallback",
    nargs=(1, None), lazy=True, group="Logic")
def _coalesce(ev, *args):
    for a in args:
        v = ev(a)
        if v not in (None, ""):
            return v
    return None


@fn("SWITCH(value, match1, result1, ..., [otherwise])", "The result next to the first match (text ignores case); "
    "the last argument, if unpaired, is used when nothing matches.", 'SWITCH("quarterly", "monthly", 1, "quarterly", 3, 12)',
    "3", nargs=(3, None), lazy=True, group="Logic")
def _switch(ev, v, *rest):
    x = ev(v)
    for k in range(0, len(rest) - 1, 2):
        if _eq(x, ev(rest[k])):
            return ev(rest[k + 1])
    if len(rest) % 2:
        return ev(rest[-1])
    raise FormulaError(f"SWITCH: no match for {to_text(x)!r} and no 'otherwise' value")


@fn("AND(a, b, ...)", "TRUE when all are true.", "AND(TRUE, 1 < 2)", "TRUE", nargs=(1, None), group="Logic")
def _and(*a):
    return all(truthy(x) for x in a)


@fn("OR(a, b, ...)", "TRUE when any is true.", "OR(FALSE, 1 < 2)", "TRUE", nargs=(1, None), group="Logic")
def _or(*a):
    return any(truthy(x) for x in a)


@fn("NOT(a)", "TRUE when `a` is false.", "NOT(FALSE)", "TRUE", nargs=(1, 1), group="Logic")
def _not(a):
    return not truthy(a)


@fn("CONCAT(a, b, ...)", "Joins values into one text (dates as YYYY-MM-DD; format them in the report instead).",
    'CONCAT("P-", 42)', "P-42", nargs=(1, None), group="Text and numbers")
def _concat(*a):
    return "".join(to_text(x) for x in a)


@fn("UPPER(text)", "Text in capitals.", 'UPPER("gbp")', "GBP", nargs=(1, 1), group="Text and numbers")
def _upper(t):
    return to_text(t).upper()


@fn("LOWER(text)", "Text in small letters.", 'LOWER("GBP")', "gbp", nargs=(1, 1), group="Text and numbers")
def _lower(t):
    return to_text(t).lower()


@fn("ROUND(number, digits)", "A number rounded to `digits` decimals.", "ROUND(2.345, 2)", "2.35", nargs=(1, 2),
    group="Text and numbers")
def _round(x, n=0):
    from decimal import ROUND_HALF_UP, Decimal

    q = Decimal(1).scaleb(-int(to_number(n)))
    r = float(Decimal(str(to_number(x))).quantize(q, rounding=ROUND_HALF_UP))
    return int(r) if r.is_integer() else r


@fn("MIN(a, b, ...)", "The smallest (numbers or dates).", "MIN(3, 1, 2)", "1", nargs=(1, None), group="Text and numbers")
def _min(*a):
    return min(a, key=_order)


@fn("MAX(a, b, ...)", "The largest (numbers or dates).", "MAX(3, 1, 2)", "3", nargs=(1, None), group="Text and numbers")
def _max(*a):
    return max(a, key=_order)


@fn("ABS(number)", "A number without its sign.", "ABS(-4)", "4", nargs=(1, 1), group="Text and numbers")
def _abs(x):
    return abs(to_number(x))


def _order(v: Any):
    if isinstance(v, dt.date) or (isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v.strip())):
        return (0, to_date(v).toordinal())
    return (0, to_number(v))


# ------------------------------------------------------------------ reading a formula
_TOKEN = re.compile(r"""\s*(?:
    (?P<num>\d+(?:\.\d+)?) |
    (?P<str>"(?:[^"]|"")*"|'(?:[^']|'')*') |
    (?P<name>[A-Za-z_]\w*) |
    (?P<op><>|<=|>=|[-+*/&=<>(),])
)""", re.X)


def _tokens(src: str) -> list[tuple[str, Any, int]]:
    out, k = [], 0
    while k < len(src):
        if src[k:].strip() == "":
            break
        m = _TOKEN.match(src, k)
        if not m or m.end() == k:
            raise FormulaError(f"can't read {src[k:].strip()[:12]!r} at character {k + 1}")
        kind = m.lastgroup
        val = m.group(kind)
        if kind == "num":
            n = float(val)
            out.append(("num", int(n) if n.is_integer() else n, m.start(kind)))
        elif kind == "str":
            out.append(("str", val[1:-1].replace(val[0] * 2, val[0]), m.start(kind)))
        else:
            out.append((kind, val, m.start(kind)))
        k = m.end()
    out.append(("end", None, len(src)))
    return out


class _Parser:
    def __init__(self, src: str):
        self.src = src
        self.toks = _tokens(src)
        self.i = 0

    def peek(self):
        return self.toks[self.i]

    def take(self, op: str | None = None):
        t = self.toks[self.i]
        if op is not None and not (t[0] == "op" and t[1] == op):
            got = "the end" if t[0] == "end" else repr(t[1])
            raise FormulaError(f"expected {op!r} at character {t[2] + 1}, found {got}")
        self.i += 1
        return t

    def is_op(self, *ops: str) -> bool:
        t = self.peek()
        return t[0] == "op" and t[1] in ops

    def parse(self):
        if self.peek()[0] == "end":
            raise FormulaError("the formula is empty")
        node = self.compare()
        t = self.peek()
        if t[0] != "end":
            raise FormulaError(f"unexpected {t[1]!r} at character {t[2] + 1}")
        return node

    def compare(self):
        node = self.concat()
        while self.is_op("=", "<>", "<", ">", "<=", ">="):
            op = self.take()[1]
            node = ("bin", op, node, self.concat())
        return node

    def concat(self):
        node = self.add()
        while self.is_op("&"):
            self.take()
            node = ("bin", "&", node, self.add())
        return node

    def add(self):
        node = self.mul()
        while self.is_op("+", "-"):
            op = self.take()[1]
            node = ("bin", op, node, self.mul())
        return node

    def mul(self):
        node = self.unary()
        while self.is_op("*", "/"):
            op = self.take()[1]
            node = ("bin", op, node, self.unary())
        return node

    def unary(self):
        if self.is_op("-"):
            self.take()
            return ("neg", self.unary())
        if self.is_op("+"):
            self.take()
            return self.unary()
        return self.primary()

    def primary(self):
        kind, val, pos = self.take()
        if kind == "num":
            return ("lit", val)
        if kind == "str":
            return ("lit", val)
        if kind == "op" and val == "(":
            node = self.compare()
            self.take(")")
            return node
        if kind == "name":
            if self.is_op("("):
                name = val.upper()
                if name not in FUNCTIONS:
                    near = difflib.get_close_matches(name, FUNCTIONS, n=1)
                    raise FormulaError(f"there is no function {val}" + (f" (did you mean {near[0]}?)" if near else ""))
                self.take("(")
                args = []
                if not self.is_op(")"):
                    args.append(self.compare())
                    while self.is_op(","):
                        self.take()
                        args.append(self.compare())
                self.take(")")
                f = FUNCTIONS[name]
                lo, hi = f.nargs
                if len(args) < lo or (hi is not None and len(args) > hi):
                    want = str(lo) if lo == hi else f"{lo} or more" if hi is None else f"{lo} to {hi}"
                    raise FormulaError(f"{f.signature} takes {want} argument{'s' if want != '1' else ''}; {len(args)} given")
                return ("call", name, args)
            if val.upper() in ("TRUE", "FALSE"):
                return ("lit", val.upper() == "TRUE")
            return ("name", val, pos)
        got = "the end" if kind == "end" else repr(val)
        raise FormulaError(f"expected a value at character {pos + 1}, found {got}")


@dataclass
class Formula:
    text: str
    tree: Any

    @property
    def names(self) -> list[str]:
        """The parameters this formula reads, in order of first use."""
        out: list[str] = []

        def walk(n):
            if n[0] == "name" and n[1] not in out:
                out.append(n[1])
            elif n[0] == "call":
                for a in n[2]:
                    walk(a)
            elif n[0] == "bin":
                walk(n[2])
                walk(n[3])
            elif n[0] == "neg":
                walk(n[1])

        walk(self.tree)
        return out

    def evaluate(self, values: dict[str, Any]) -> Any:
        def ev(n):
            kind = n[0]
            if kind == "lit":
                return n[1]
            if kind == "name":
                if n[1] not in values:
                    near = difflib.get_close_matches(n[1], values, n=1)
                    raise FormulaError(f"{n[1]} isn't a parameter" + (f" (did you mean {near[0]}?)" if near else ""))
                return values[n[1]]
            if kind == "neg":
                v = ev(n[1])
                return -to_number(v)
            if kind == "bin":
                return _binary(n[1], ev(n[2]), ev(n[3]))
            f = FUNCTIONS[n[1]]
            if f.lazy:
                return f.impl(ev, *n[2])
            return f.impl(*(ev(a) for a in n[2]))

        try:
            return ev(self.tree)
        except FormulaError:
            raise
        except (ValueError, OverflowError, ZeroDivisionError, TypeError) as exc:
            raise FormulaError(str(exc) or type(exc).__name__) from exc


def parse(text: str) -> Formula:
    return Formula(text, _Parser(str(text)).parse())


def _is_date(v: Any) -> bool:
    return isinstance(v, dt.date) or (isinstance(v, str) and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", v.strip())))


def _eq(a: Any, b: Any) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return a.strip().lower() == b.strip().lower()
    if _is_date(a) and _is_date(b):
        return to_date(a) == to_date(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return to_text(a).lower() == to_text(b).lower()


def _binary(op: str, a: Any, b: Any) -> Any:
    if op == "&":
        return to_text(a) + to_text(b)
    if op in ("=", "<>"):
        return _eq(a, b) == (op == "=")
    if op in ("<", ">", "<=", ">="):
        x, y = (to_date(a), to_date(b)) if _is_date(a) and _is_date(b) else (to_number(a), to_number(b))
        return {"<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op]
    if op in ("+", "-") and isinstance(a, dt.date):
        if op == "-" and _is_date(b) and not isinstance(b, (int, float)):
            return (a - to_date(b)).days
        return a + dt.timedelta(days=int(to_number(b)) * (1 if op == "+" else -1))
    if op == "+" and isinstance(b, dt.date):
        return b + dt.timedelta(days=int(to_number(a)))
    x, y = to_number(a), to_number(b)
    if op == "/" and y == 0:
        raise FormulaError("division by zero")
    r = {"+": x + y, "-": x - y, "*": x * y, "/": x / y}[op]
    return int(r) if isinstance(r, float) and r.is_integer() else r


def catalog() -> list[dict]:
    """Every function, for people and agents writing formulas (GET /api/params/functions)."""
    return [{"name": f.name, "signature": f.signature, "doc": f.doc, "example": f.example, "result": f.result,
             "group": f.group} for f in FUNCTIONS.values()]

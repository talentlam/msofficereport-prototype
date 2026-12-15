# Parameters: configured, looked up, computed

Before any query runs, a report run's **configured** values (from the configuration screen or the scheduler) are
turned into every parameter the report needs. Some are **looked up** (the benchmark in force for the portfolio on
the report date), some **computed** (where the period starts). Each parameter then goes **into the SQL** (as
`:name`), **into the report** (as a field), or both.

Who writes the rules: for now, developers and coding agents, in the SQL bindings (`params:`), reviewed like code.
People see the result on **Data → Parameters** (read-only: values, where each came from, where each goes, and
"Try with" another configuration). A point-and-click editor can be added later on top of the same rules.

Code: `otpl/params.py` (definitions, order, lookups, trace, flow), `otpl/formula.py` (the formula language).
Tests: `tests/test_params.py`.

## The run

```
config {portfolio_id, as_of, frequency}
  1. parameters   configured -> looked up -> computed, in dependency order, with a trace     otpl/params.py
  2. data         every `fields:` query runs with the parameters as :name -> flat payload    otpl/data.py
  3. render       template + manifest + payload -> deck (pure)                               otpl/engine.py
```

`resolve_bindings(spec, workbook, config, trace=[])` does 1 and 2 (the trace is filled in). The dry run
`POST /api/params/resolve` does only 1, reports problems per parameter and carries on with the rest.

## Writing rules (SQL bindings, YAML)

```yaml
params:
  # configured: the run supplies these; `example` is used when it doesn't (and in the UI)
  portfolio_id: {input: text, example: GBP, description: The portfolio the report is for}
  as_of:        {input: date, example: 2026-09-30}
  frequency:    {input: [monthly, quarterly, semiannual, annual], example: quarterly}

  # looked up: a row of a table, in force on a date (effective-dated)
  benchmark_id:
    lookup:
      table: portfolio_benchmarks
      match: {portfolio_id: portfolio_id}     # table column: parameter
      in_force_on: as_of                      # valid_from <= as_of and (valid_to is blank or as_of <= valid_to)
      valid: [valid_from, valid_to]           # optional; these are the defaults
      column: benchmark_id
    on_missing: error                         # error (default) | blank | default (with `default: ...`)

  # computed: a formula over other parameters
  start_date: {formula: "PRIOR_PERIOD_END(as_of, frequency)"}   # 2026-09-30 monthly -> 2026-08-31
  ytd_start:  {formula: "PRIOR_YEAR_END(as_of)"}

fields:
  period.end: {param: as_of}                  # a parameter shown in the report ({{period.end|date:%B %Y}})
  transactions:
    query: SELECT ... FROM transactions WHERE portfolio_id = :portfolio_id AND date > :start_date AND date <= :as_of
```

Rules of the road:
- **Names** are letters, digits and `_` (SQL reads them as `:name`; no dots).
- **Input types:** `text`, `date` (YYYY-MM-DD), `number`, `bool`, or a list of choices (matched ignoring case).
  A bare value (`portfolio_id: GBP`) is a configured text parameter with that example: older bindings still work.
- **The run sets configured parameters only.** Setting a looked-up or computed one is an error: the rule owns it.
  Names the run sends that the bindings don't declare are kept as given (configured).
- **Order** comes from the dependencies, not the order in the file: a lookup may use a computed value and the other
  way round. A loop is refused with its path (`a → b → c → a`).
- **Parameters carry run context** (dates, IDs, choices, labels). Business figures (returns, totals) still come from
  SQL: the project's "no business calculations in the presentation layer" rule.
- **Dates stay dates.** How they look is the placeholder's format (`{{period.end|date:%B %d, %Y}}`), not a
  formula: there is no TEXT() function.
- **Lookups must find one row.** Two rows means the validity dates overlap: an error naming the values used.
- **Any other lookup query:** `lookup: {query: "SELECT x FROM t WHERE id = :portfolio_id"}` (first column of the
  one row it returns; `source:` picks a data source as in `fields:`).

## Formulas

Spreadsheet-like, parsed and checked, never run as code. Names ignore case for functions; parameters by name.

- Values: parameter names, numbers, text in `"double"` or `'single'` quotes, `TRUE` / `FALSE`.
- Operators: `+ - * /`, `&` joins text, `= <> < > <= >=` (text compares ignoring case). `date ± number` moves by
  days; `date - date` is a number of days.
- **Calendar dates only:** month-ends are calendar month-ends, with no business-day or holiday shifting.
- **No TODAY():** every date comes from a parameter, so re-running a past period gives the same values.
- Frequencies: `monthly`, `quarterly`, `semiannual`, `annual` (also month/quarter/half/year, M/Q/H/A/Y).

The function list with examples is `GET /api/params/functions` (always current). The period functions:

| Function | 2026-09-30, monthly | quarterly | annual |
|---|---|---|---|
| `PRIOR_PERIOD_END(d, f)` | 2026-08-31 | 2026-06-30 | 2025-12-31 |
| `PERIOD_START(d, f)` | 2026-09-01 | 2026-07-01 | 2026-01-01 |
| `PERIOD_END(d, f)` | 2026-09-30 | 2026-09-30 | 2026-12-31 |
| `PRIOR_PERIOD_START(d, f)` | 2026-08-01 | 2026-04-01 | 2025-01-01 |
| `PERIODS_BACK_END(d, f, 4)` | 2026-05-31 | 2025-09-30 | 2022-12-31 |

Also `EOMONTH(d, n)`, `EDATE(d, n)`, `YEAR_START`, `YEAR_END`, `PRIOR_YEAR_END`, `QUARTER_START`, `QUARTER_END`,
`DATE(y, m, d)`, `YEAR`, `MONTH`, `DAY`, `DAYS(end, start)`, `MONTHS_IN(f)`, `IF`, `COALESCE`, `SWITCH`, `AND`, `OR`,
`NOT`, `CONCAT`, `UPPER`, `LOWER`, `ROUND`, `MIN`, `MAX`, `ABS`.

## For agents adding rules

1. Add the parameter under `params:`; reference it in SQL as `:name` or show it with `field: {param: name}`.
2. Check it: `POST /api/params/resolve` (form fields `bindings`, `params` = the config as JSON, `data` = the
   workbook) returns each parameter's value, kind, origin, dependencies, where it is used and any problem; the
   top-level `problems` list says what doesn't add up (SQL reading a parameter nobody defines, unused parameters).
3. Add a test in `tests/test_params.py` with the expected value for a few configurations (month-ends, leap years,
   the day either side of a validity change).

**A new formula function:** write it in `otpl/formula.py` with the `@fn(...)` decorator: signature, one-line doc, an
example and its exact result. `test_every_documented_example_holds` runs every example, and the function appears in
`/api/params/functions`. Keep functions pure (no clock, no I/O).

**An API lookup:** `lookup: {api: benchmarks, with: {portfolio: portfolio_id}}`. The platform provides the
connection: a callable `(lookup spec, {argument: value}) -> value` passed to `resolve_params(..., apis={...})`
(and through `resolve_bindings(..., apis=...)`). The address and credentials stay in the platform's configuration
(environment, Key Vault), never in the bindings. Until a connection is set up, the parameter says so by name.

## What the UI shows (Data → Parameters)

Four columns: **Configured**, **Looked up**, **Computed**, **Goes to** (into the SQL, into the report, not used).
Each parameter shows its value, where it came from (from the run, example value, lookup, formula), its rule and
what it is worked out from. Hovering a parameter lights up what it comes from and what it feeds. **Try with**
re-works everything for another configuration (a dry run: no data queries, no render).

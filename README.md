# BreakLab

Catch API pagination regressions that a schema diff can't see. BreakLab compares two
complete cursor chains, not just the first page. It can flag a missing record even when
both API versions return HTTP 200 and the same response shape.

## Quick start

Requires Python 3.11 or newer. From the source checkout:

```sh
python -m pip install .
breaklab demo
```

The demo checks two synthetic cases: repagination with all four records intact
(passes) and a silent drop from four records to three (flags one missing record).
The demo exits successfully only if both controls behave as expected.

## Compare saved workflows

```sh
breaklab workflow-diff examples/workflow_scenarios.json --output report.json
```

The example deliberately shows a regression. Use its JSON as a template. Provide
one or more scenarios, each with a unique label and `old.pages` and `new.pages`.
Each page records `request_cursor`, integer HTTP `status`, and a JSON `body`.
The first request cursor is null; the last response's next cursor is null.
Settings can override `items_path`, `cursor_path`, and `item_id_path` using
dotted object keys; set `order_sensitive` to true to make overall ordering a requirement.

BreakLab detects missing records, repeated IDs, cursor mismatches or cycles,
incomplete chains, invalid response shapes and optional ordering changes. It
uses complete, valid chains for membership comparison. Extra records are a
warning, since dataset drift can cause them. Repartitioning identical records
across pages is not itself a regression.

The versioned JSON report includes old/new page counts, valid ID occurrence counts,
whether membership was compared, and findings. It doesn't include response bodies,
raw item identities, or cursor tokens. Use nonsensitive scenario names and field
paths: these can appear in diagnostics. Exit codes: **0** no breaking findings,
**2** breaking finding, **1** command/input error.

## Run against local test servers

In one terminal, start the synthetic servers:

```sh
python scripts/demo_servers.py
```

In another:

```sh
breaklab local-workflow-run http://127.0.0.1:8101 http://127.0.0.1:8102 \
  examples/local_workflow_config.json --output report.json
```

The runner sends GET requests only, to literal loopback addresses with explicit
ports. It doesn't follow redirects or use proxy settings. It is not meant to test
production traffic. Seed both local services from the same stable dataset; otherwise
membership differences cannot be attributed to a code change.

`breaklab spec-diff` and `breaklab recording-diff` are supplemental checks; see
`breaklab <command> --help`. The OpenAPI check covers selected compatibility
changes, not the full spec. BreakLab is a regression check, not proof of compatibility.

## Develop

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
```

All included examples use synthetic data. MIT licensed.

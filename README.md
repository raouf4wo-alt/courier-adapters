# Courier Adapters

Convert differently named, localized courier CSV exports into a documented
standard order format using versioned JSON profiles or a Python adapter
registry. Processing is local, streaming and strict: unknown statuses and
invalid amounts fail instead of becoming misleading analytics.

The included localized profile is **synthetic**. No official courier API or
export compatibility is claimed. Add verified, anonymized fixtures before
claiming support for any named real courier.

## Install and run

From this repository checkout (Python 3.10+):

```sh
python -m pip install .
courier-adapters examples/localized.csv -o standard.csv --profile examples/synthetic-fr.json
python -m courier_adapters --help
```

For files already using standard headings, use `--adapter generic --currency DZD`
instead of `--profile`. `--currency` supplies a fallback for missing currency
values; explicit input currencies still take precedence and are validated.
Use exactly one of `--profile` and `--adapter`.

Standard output fields, in order:

| Field | Meaning |
| --- | --- |
| order_id | Non-empty string, trimmed, leading zeros preserved |
| expected_amount | Non-negative dot-decimal COD amount |
| received_amount | Non-negative dot decimal, blank if not supplied |
| status | pending, in_transit, delivered, returned, cancelled or failed |
| currency | Required three-letter uppercase code |
| courier | Source courier label, profile default or adapter name |
| region | Optional trimmed export region, blank if absent |

Only these mapped fields are retained. Customer names, phone numbers, addresses
and unmapped columns are omitted. Retained IDs and regions can still identify
customers; use a reviewed anonymization policy before sharing outputs.

## JSON profiles

```json
{
  "schema_version": 1,
  "name": "synthetic-fr",
  "delimiter": ";",
  "decimal_separator": ",",
  "columns": {
    "order_id": "Référence",
    "expected_amount": "Montant",
    "received_amount": "Versé",
    "status": "État"
  },
  "status_map": {"Livré": "delivered", "Retour": "returned", "En route": "in_transit"},
  "defaults": {"currency": "DZD", "courier": "synthetic-fr"}
}
```

`encoding` defaults to `utf-8-sig`. Headings and status-map keys are exact and
case-sensitive; surrounding cell whitespace is stripped. A profile must map ID,
expected amount and status. Every explicitly mapped column must exist, even on
header-only exports. Currency needs a mapping or a default. Optional fields not
mapped are filled from `defaults`, then blank (courier defaults to profile name).
Defaults are permitted only for `received_amount,currency,courier,region`.
Blank mapped optional values fall back to defaults. Required fields never do.

Use `optional_columns` for optional source headings, mapping standard optional
fields to source names just like `columns`. These mappings are used when the
heading exists and fall back to defaults when absent. A field cannot be in both
mapping objects, and source columns cannot be reused. The generic adapter maps
all optional canonical headings this way.

Unknown JSON properties, duplicate JSON keys, unsupported schema versions,
reused source columns and invalid status-map targets are errors. Amounts accept
up to 28 integer/six fractional digits, without grouping or exponent notation.
Mixed currencies are preserved per record; split by currency before financial
aggregation, because cod-analytics rejects mixed-currency snapshots.

Duplicate IDs are rejected by default. `--allow-duplicate-ids` is available for
transaction exports with partial payments; these are **not** valid analytics
snapshots. Feed only the `order_id,received_amount` mapping to cod-reconcile
with aggregation and deduplicate transactions in the source ledger first.

Exit codes: **0** success; **2** invalid profile/input, arguments or I/O error.
Malformed CSV, duplicate/blank headings and ragged rows produce explicit errors.
Output is UTF-8 comma CSV, atomically replaced after a successful run and cannot
overwrite its input or profile. Errors never include raw cell values.

## Python API and extension

```python
from courier_adapters import AdapterRegistry, CsvAdapter, Profile, load_profile

adapter = CsvAdapter(load_profile("examples/synthetic-fr.json"))
count = adapter.convert_csv("examples/localized.csv", "standard.csv")

registry = AdapterRegistry()
registry.register("my-courier", adapter)
same_adapter = registry.get("my-courier")
```

`CsvAdapter.convert_rows` transforms an iterable of string dictionaries.
`AdapterRegistry` accepts objects implementing the `Adapter` protocol
(`convert_rows` and `convert_csv`). Duplicate registrations and unknown names
raise ValueError. Construct `Profile` directly for Python mappings or use strict
JSON loading. CSV processing streams records; duplicate detection stores IDs.
Adapters must return only the canonical fields and document their conventions.

## Development

Python 3.10 or newer. No runtime dependencies; all data stays local.

```sh
python -m pip install -e . build ruff
python -m unittest discover -v
ruff check .
ruff format --check .
python -m build
```

CI tests Python 3.10, 3.12 and 3.15 on Windows/Linux, runs lint and format
checks, builds wheel and source distributions and checks the installed wheel
outside the checkout. See [CONTRIBUTING.md](CONTRIBUTING.md),
[ROADMAP.md](ROADMAP.md) and [LICENSE](LICENSE). All examples are synthetic.
This early release has no claimed adoption or registry publication.

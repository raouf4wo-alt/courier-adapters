# Courier Adapters

Convert differently named, localized courier CSV exports into a documented
standard order or settlement format using versioned JSON profiles or a Python adapter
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
values; mapped non-blank currency values take precedence and are validated.
Use exactly one of `--profile` and `--adapter`.

Order-snapshot output fields, in order (version 1 profiles):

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
legacy version 1 exports with partial payments; these are **not** valid analytics
snapshots and do not preserve payment identities. Use the version 2 settlement
format below when transaction IDs are available.

## Settlement exports (version 2)

A settlement record represents **one credited payment**, with separate order and
transaction identities. Repeated order IDs are normal partial payments. This
format is not an order snapshot and must not be passed directly to cod-analytics.

```sh
courier-adapters examples/settlements-fr.csv -o payments.csv --profile examples/synthetic-settlements-fr.json
cod-reconcile examples/settlements-orders.csv payments.csv -o reconciled.csv --summary totals.json --settlement-transaction-column transaction_id
```

The second command uses [cod-reconcile](https://github.com/raouf4wo-alt/cod-reconcile)
0.3.0 or later, installed separately. The fictional fixture has two orders and
three payments totaling `175.00`, with both orders matched.

```json
{
  "schema_version": 2,
  "record_type": "settlement",
  "name": "synthetic-payments",
  "delimiter": ";",
  "decimal_separator": ",",
  "columns": {
    "order_id": "Commande",
    "received_amount": "Versement",
    "transaction_id": "Paiement"
  },
  "optional_columns": {"settlement_date": "Date"},
  "defaults": {"currency": "DZD"}
}
```

Version 2 requires `record_type: settlement` and mappings for all three required
fields. It has no `status_map`. Output fields, in order:

| Field | Meaning |
| --- | --- |
| order_id | Required trimmed order reference; leading zeros preserved |
| received_amount | Required non-negative plain decimal credited payment |
| transaction_id | Required trimmed payment identity; leading zeros preserved |
| currency | Required uppercase three-letter currency, mapped or defaulted |
| courier | Optional source label, default or profile name |
| settlement_date | Optional actual calendar date in exactly YYYY-MM-DD |

`optional_columns` and `defaults` may supply only currency, courier and
settlement_date. Required fields cannot have defaults. The same strict source
mapping, amount precision, encoding and atomic-output rules apply. Zero amounts
are accepted; negative reversals/refunds, fees and gross-to-net calculations are
not represented or inferred. Map the actual credited payment column explicitly.

The adapter preserves one record per input row and never aggregates or silently
deduplicates it. By default, duplicate **transaction IDs** are errors, including
reuse for a different order. `--allow-duplicate-ids` explicitly retains repeated
transaction IDs so cod-reconcile can reject conflicts or, with its separate
`--duplicate-transactions ignore-identical` option, ignore financially identical
replays. A missing identity is always an error. Transaction IDs must be unique
across the dataset being reconciled: namespace source-local identities before
combining ledgers from different couriers/accounts. Neither tool invents missing
identities or establishes whether a payment reached a bank account.

For already canonical payment headings, use
`--adapter generic-settlements --currency DZD`. In Python:

```python
from courier_adapters import CsvAdapter, SettlementProfile, generic_settlement_profile

adapter = CsvAdapter(generic_settlement_profile("DZD"))
payments = list(
    adapter.convert_rows(
        [
            {"order_id": "001", "received_amount": "60", "transaction_id": "P1"},
            {"order_id": "001", "received_amount": "40", "transaction_id": "P2"},
        ]
    )
)
assert [row["transaction_id"] for row in payments] == ["P1", "P2"]
```

After installing cod-reconcile separately, reproduce the complete valid/replayed/
conflicting-payment CLI workflow with a dedicated empty output directory:

```sh
python examples/settlement_pipeline.py --output-dir scratch-payments
```

It uses only the bundled fictional fixtures, checks the `175.00` total, verifies
the explicit replay policy and confirms that late errors preserve prior reports.
CI runs this workflow against a pinned cod-reconcile source commit.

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
JSON loading. `SettlementProfile` and `generic_settlement_profile` configure
version 2 payments. `CsvAdapter.fields` reports the selected canonical field
tuple. CSV processing streams records; duplicate detection stores order IDs
for version 1 or transaction IDs for version 2. Adapters must document their
record grain and return only the corresponding canonical fields.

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

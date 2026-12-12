"""Check the two-package CLI workflow using only bundled fictional payment data.

Install courier-adapters >=0.2 and cod-reconcile >=0.3 separately, then run with
an empty --output-dir. This example is not evidence of real courier support.
"""

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error("--output-dir must be empty")
    fixture = Path(__file__).resolve().parent
    profile = fixture / "synthetic-settlements-fr.json"
    canonical, detail, summary = (
        output / name for name in ("payments.csv", "detail.csv", "summary.json")
    )

    def command(module, arguments, expected=0):
        result = subprocess.run(
            [sys.executable, "-m", module, *(str(a) for a in arguments)],
            cwd=output,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        require(
            result.returncode == expected,
            f"{module}: unexpected exit {result.returncode}: {result.stderr}",
        )
        return result

    def convert(source, *, repeated=False, expected=0):
        options = [source, "--profile", profile, "-o", canonical]
        if repeated:
            options.append("--allow-duplicate-ids")
        return command("courier_adapters", options, expected)

    def reconcile(*, ignore=False, expected=0):
        options = [
            fixture / "settlements-orders.csv",
            canonical,
            "-o",
            detail,
            "--summary",
            summary,
            "--settlement-transaction-column",
            "transaction_id",
        ]
        if ignore:
            options += ["--duplicate-transactions", "ignore-identical"]
        return command("cod_reconcile", options, expected)

    def check_money(ignored, inputs):
        report = json.loads(summary.read_text(encoding="utf-8"))
        require(
            report["expected_total"] == report["received_total"] == "175.00",
            "Unexpected financial total",
        )
        require(
            report["status_counts"]["matched"] == 2 and report["discrepancy_count"] == 0,
            "Expected two exact matches",
        )
        require(report["settlement_records"]["input"] == inputs, "Unexpected input count")
        require(report["settlement_records"]["included"] == 3, "Expected three distinct payments")
        require(
            report["settlement_records"]["ignored_duplicates"] == ignored, "Unexpected replay count"
        )

    convert(fixture / "settlements-fr.csv")
    require(
        "Fictional customer" not in canonical.read_text(encoding="utf-8"),
        "Unmapped customer field retained",
    )
    reconcile()
    check_money(0, 3)
    canonical_before = canonical.read_bytes()
    reports_before = detail.read_bytes(), summary.read_bytes()
    with (fixture / "settlements-fr.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream, delimiter=";"))

    def ledger(name, extra):
        path = output / name
        with path.open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream, delimiter=";").writerows([*rows, extra])
        return path

    replayed = ledger("synthetic-replay.csv", rows[1])
    convert(replayed, expected=2)
    require(canonical.read_bytes() == canonical_before, "Adapter error replaced a previous output")
    convert(replayed, repeated=True)
    reconcile(expected=2)
    require(
        (detail.read_bytes(), summary.read_bytes()) == reports_before,
        "Strict replay error replaced reports",
    )
    reconcile(ignore=True)
    check_money(1, 4)
    reports_before = detail.read_bytes(), summary.read_bytes()
    conflict = list(rows[1])
    conflict[1] = "61,00"
    convert(ledger("synthetic-conflict.csv", conflict), repeated=True)
    result = reconcile(ignore=True, expected=2)
    require("conflicting transaction ID" in result.stderr, "Conflicting payment was not diagnosed")
    require(
        (detail.read_bytes(), summary.read_bytes()) == reports_before,
        "Conflicting payment replaced reports",
    )
    # Leave the example's final canonical CSV and reports describing the same valid ledger.
    convert(fixture / "settlements-fr.csv")
    reconcile()
    check_money(0, 3)
    result = {
        "synthetic_only": True,
        "orders": 2,
        "distinct_payments": 3,
        "total": "175.00",
        "valid_export": "passed",
        "strict_replay_rejection": "passed",
        "explicit_identical_replay_policy": "passed",
        "conflict_rejection": "passed",
        "existing_output_preservation": "passed",
        "unmapped_customer_field_omitted": "passed",
        "limitations": "Fictional positive credited payments only; no real courier, bank or production-use claim.",
    }
    (output / "settlement-integration.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

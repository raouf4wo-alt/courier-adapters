import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

from courier_adapters import CsvAdapter, SettlementProfile, generic_settlement_profile, load_profile
from courier_adapters.cli import main
from courier_adapters.profiles import SETTLEMENT_FIELDS


class SettlementTests(unittest.TestCase):
    def profile(self, **changes):
        settings = dict(
            name="synthetic-payments",
            columns={"order_id": "Order", "received_amount": "Paid", "transaction_id": "Payment"},
            optional_columns={"settlement_date": "Date"},
            defaults={"currency": "DZD"},
        )
        settings.update(changes)
        return SettlementProfile(**settings)

    def test_partial_payments_keep_transaction_identity_and_drop_unmapped_pii(self):
        adapter = CsvAdapter(self.profile())
        rows = list(
            adapter.convert_rows(
                [
                    {
                        "Order": " 001 ",
                        "Paid": "60.00",
                        "Payment": " 0001 ",
                        "Date": "2024-02-29",
                        "Customer": "PRIVATE",
                    },
                    {"Order": "001", "Paid": "40", "Payment": "0002"},
                ]
            )
        )
        self.assertEqual(
            rows,
            [
                {
                    "order_id": "001",
                    "received_amount": "60.00",
                    "transaction_id": "0001",
                    "currency": "DZD",
                    "courier": "synthetic-payments",
                    "settlement_date": "2024-02-29",
                },
                {
                    "order_id": "001",
                    "received_amount": "40",
                    "transaction_id": "0002",
                    "currency": "DZD",
                    "courier": "synthetic-payments",
                    "settlement_date": "",
                },
            ],
        )
        self.assertEqual(tuple(rows[0]), SETTLEMENT_FIELDS)
        self.assertNotIn("PRIVATE", json.dumps(rows))
        self.assertNotIn("expected_amount", rows[0])
        self.assertNotIn("status", rows[0])

    def test_duplicate_policy_uses_payment_id_instead_of_order_id(self):
        adapter = CsvAdapter(self.profile())
        first = {"Order": "001", "Paid": "50", "Payment": "P1"}
        second = {"Order": "001", "Paid": "50", "Payment": "P2"}
        self.assertEqual(len(list(adapter.convert_rows([first, second]))), 2)
        for repeat in [first, {**first, "Payment": " P1 "}, {**first, "Order": "002"}]:
            with self.subTest(repeat=repeat):
                with self.assertRaisesRegex(ValueError, "duplicate transaction ID"):
                    list(adapter.convert_rows([first, repeat]))
                # Opt-in preserves the complete ledger for downstream conflict/dedup checks.
                self.assertEqual(
                    len(list(adapter.convert_rows([first, repeat], allow_duplicate_ids=True))), 2
                )

    def test_invalid_payment_fields_are_rejected_without_raw_values(self):
        valid = {"Order": "001", "Paid": "50", "Payment": "P1"}
        for change in [
            {"Order": ""},
            {"Payment": " "},
            {"Paid": ""},
            {"Paid": "-1"},
            {"Paid": "PRIVATE_NaN"},
            {"Paid": "1e2"},
            {"Paid": 50},
            {"Date": "2025-02-29"},
            {"Date": "2026-1-01"},
            {"Date": "PRIVATE_DATE"},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError) as caught:
                list(CsvAdapter(self.profile()).convert_rows([{**valid, **change}]))
            self.assertNotIn("PRIVATE", str(caught.exception))
        for profile in [generic_settlement_profile(), generic_settlement_profile("DZD")]:
            row = {
                "order_id": "001",
                "received_amount": "0",
                "transaction_id": "P1",
                "currency": "bad",
            }
            with self.assertRaises(ValueError):
                list(CsvAdapter(profile).convert_rows([row]))
        zero = next(
            CsvAdapter(generic_settlement_profile("DZD")).convert_rows(
                [{"order_id": "001", "received_amount": "0.000000", "transaction_id": "P0"}]
            )
        )
        self.assertEqual(zero["received_amount"], "0.000000")
        plain = {"order_id": "001", "received_amount": "10", "transaction_id": "P1"}
        with self.assertRaises(ValueError):
            list(CsvAdapter(generic_settlement_profile()).convert_rows([plain]))
        explicit = next(
            CsvAdapter(generic_settlement_profile("DZD")).convert_rows(
                [{**plain, "currency": "EUR"}]
            )
        )
        self.assertEqual(explicit["currency"], "EUR")
        for missing in [{"Order": "", "Payment": "P1"}, {"Order": "001", "Payment": ""}]:
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                list(
                    CsvAdapter(self.profile()).convert_rows(
                        [{**valid, **missing}], allow_duplicate_ids=True
                    )
                )

    def test_profile_types_are_explicit_strict_and_immutable(self):
        for changes in [
            {"schema_version": 1},
            {"schema_version": True},
            {"record_type": "order"},
            {"columns": {"order_id": "Order", "received_amount": "Paid"}},
            {"defaults": {"transaction_id": "P1", "currency": "DZD"}},
            {"optional_columns": {"status": "State"}},
            {"optional_columns": {"courier": "Payment"}},
            {"defaults": {"currency": "dzd"}},
            {"defaults": {}},
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.profile(**changes)
        columns = {"order_id": "Order", "received_amount": "Paid", "transaction_id": "Payment"}
        profile = self.profile(columns=columns)
        columns["transaction_id"] = "Changed"
        self.assertEqual(profile.columns["transaction_id"], "Payment")
        with self.assertRaises(TypeError):
            profile.columns["transaction_id"] = "Changed"
        fixture = Path(__file__).parent / "examples/synthetic-settlements-fr.json"
        self.assertIsInstance(load_profile(fixture), SettlementProfile)
        data = json.loads(fixture.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.json"
            for change in [
                {"record_type": "order"},
                {"schema_version": True},
                {"status_map": {}},
                {"unknown": 1},
            ]:
                path.write_text(json.dumps({**data, **change}), encoding="utf-8")
                with self.subTest(change=change), self.assertRaises(ValueError):
                    load_profile(path)
            del data["record_type"]
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_profile(path)

    def test_fixture_cli_and_canonical_generic_adapter_roundtrip(self):
        root = Path(__file__).parent / "examples"
        with tempfile.TemporaryDirectory() as tmp:
            output, repeated = Path(tmp) / "out.csv", Path(tmp) / "again.csv"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    main(
                        [
                            str(root / "settlements-fr.csv"),
                            "--profile",
                            str(root / "synthetic-settlements-fr.json"),
                            "-o",
                            str(output),
                        ]
                    ),
                    0,
                )
                self.assertEqual(
                    main([str(output), "--adapter", "generic-settlements", "-o", str(repeated)]), 0
                )
            with output.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([r["transaction_id"] for r in rows], ["P001", "P002", "P003"])
            self.assertEqual([r["order_id"] for r in rows], ["001", "001", "002"])
            self.assertNotIn("Fictional customer", output.read_text())
            self.assertEqual(output.read_bytes(), repeated.read_bytes())

    def test_late_error_and_required_headers_preserve_previous_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, output = Path(tmp) / "in.csv", Path(tmp) / "out.csv"
            output.write_bytes(b"previous report\n")
            adapter = CsvAdapter(generic_settlement_profile("DZD"))
            for content in [
                "order_id,received_amount\n",
                "order_id,received_amount,transaction_id\n001,60,P1\n001,40,P1\n",
                "order_id,received_amount,transaction_id\n001,60,P1\n001,-40,P2\n",
                'order_id,received_amount,transaction_id\n001,60,P1\n"broken,40,P2\n',
            ]:
                source.write_text(content, encoding="utf-8")
                with self.subTest(content=content), self.assertRaises(ValueError):
                    adapter.convert_csv(source, output)
                self.assertEqual(output.read_bytes(), b"previous report\n")
            source.write_text("order_id,received_amount,transaction_id\n", encoding="utf-8")
            self.assertEqual(adapter.convert_csv(source, output), 0)
            with output.open(encoding="utf-8", newline="") as stream:
                self.assertEqual(next(csv.reader(stream)), list(SETTLEMENT_FIELDS))


if __name__ == "__main__":
    unittest.main()

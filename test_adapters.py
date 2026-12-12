import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

from courier_adapters import AdapterRegistry, CsvAdapter, Profile, generic_profile, load_profile
from courier_adapters.cli import main


class AdapterTests(unittest.TestCase):
    def profile(self, **kwargs):
        settings = dict(
            name="synthetic",
            columns={"order_id": "Ref", "expected_amount": "Total", "status": "State"},
            status_map={"Livré": "delivered"},
            defaults={"currency": "DZD"},
            decimal_separator=",",
            delimiter=";",
        )
        settings.update(kwargs)
        return Profile(**settings)

    def test_conversion_and_unmapped_pii_omitted(self):
        row = {"Ref": " 001 ", "Total": "2,50", "State": "Livré", "Customer": "PRIVATE"}
        result = next(CsvAdapter(self.profile()).convert_rows([row]))
        self.assertEqual(
            result,
            {
                "order_id": "001",
                "expected_amount": "2.50",
                "received_amount": "",
                "status": "delivered",
                "currency": "DZD",
                "courier": "synthetic",
                "region": "",
            },
        )
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_generic_optional_fields(self):
        adapter = CsvAdapter(generic_profile("DZD"))
        row = {
            "order_id": "001",
            "expected_amount": "10",
            "status": "delivered",
            "received_amount": "8",
            "region": "north",
        }
        result = next(adapter.convert_rows([row]))
        self.assertEqual(result["received_amount"], "8")
        self.assertEqual(result["region"], "north")
        self.assertEqual(result["currency"], "DZD")
        row["currency"] = "EUR"
        self.assertEqual(next(adapter.convert_rows([row]))["currency"], "EUR")

    def test_currency_required_and_default_validated(self):
        row = {"order_id": "a", "expected_amount": "1", "status": "pending"}
        with self.assertRaises(ValueError):
            next(CsvAdapter(generic_profile()).convert_rows([row]))
        with self.assertRaises(ValueError):
            self.profile(defaults={"currency": "dzd"})

    def test_duplicates_opt_in_and_whitespace(self):
        rows = [
            {"Ref": "001", "Total": "2,50", "State": "Livré"},
            {"Ref": " 001 ", "Total": "1,50", "State": "Livré"},
        ]
        adapter = CsvAdapter(self.profile())
        with self.assertRaises(ValueError):
            list(adapter.convert_rows(rows))
        self.assertEqual(len(list(adapter.convert_rows(rows, allow_duplicate_ids=True))), 2)

    def test_invalid_values_and_no_raw_data_in_errors(self):
        for change in [
            {"Ref": ""},
            {"Total": "PRIVATE_NaN"},
            {"State": "PRIVATE_STATUS"},
            {"Total": "-1"},
            {"Total": "1e2"},
            {"Total": 1.5},
        ]:
            row = {"Ref": "a", "Total": "1", "State": "Livré", **change}
            with self.subTest(change=change), self.assertRaises(ValueError) as caught:
                list(CsvAdapter(self.profile()).convert_rows([row]))
            self.assertNotIn("PRIVATE", str(caught.exception))

    def test_profile_validation(self):
        for settings in [
            {"schema_version": 2},
            {"schema_version": True},
            {"name": ""},
            {"status_map": {"x": "mystery"}},
            {"columns": {"order_id": "Ref"}},
            {"columns": {"order_id": "Ref", "expected_amount": "Ref", "status": "State"}},
            {"defaults": {"order_id": "x"}},
            {"delimiter": "||"},
            {"optional_columns": {"order_id": "X"}},
            {"decimal_separator": ":"},
            {"optional_columns": {"courier": "Ref"}},
            {"defaults": {}},
        ]:
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                self.profile(**settings)

    def test_profile_copies_mappings(self):
        columns = {"order_id": "Ref", "expected_amount": "Total", "status": "State"}
        profile = self.profile(columns=columns)
        columns["order_id"] = "changed"
        self.assertEqual(profile.columns["order_id"], "Ref")
        with self.assertRaises(TypeError):
            profile.columns["order_id"] = "changed"

    def test_registry_contract(self):
        registry, adapter = AdapterRegistry(), CsvAdapter(self.profile())
        registry.register("synthetic", adapter)
        self.assertIs(registry.get("synthetic"), adapter)
        for name, value in [("synthetic", adapter), ("", adapter), ("other", object())]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                registry.register(name, value)
        with self.assertRaises(ValueError):
            registry.get("missing")

    def test_json_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.json"
            for content in [
                "[]",
                '{"schema_version":1,"schema_version":2}',
                '{"schema_version":1,"unknown":true}',
                "{}",
                "{bad json}",
            ]:
                path.write_text(content)
                with self.subTest(content=content), self.assertRaises(ValueError):
                    load_profile(path)

    def test_synthetic_profile_file_and_cli(self):
        root = Path(__file__).parent
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "out.csv"
            profile = root / "examples/synthetic-fr.json"
            source = root / "examples/localized.csv"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    main([str(source), "--profile", str(profile), "-o", str(output)]), 0
                )
            with output.open(newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 4)
            self.assertEqual(rows[0]["expected_amount"], "100.00")
            self.assertEqual(rows[0]["status"], "delivered")
            self.assertNotIn("Client", output.read_text())
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(
                    main([str(source), "--profile", str(profile), "-o", str(profile)]), 2
                )

    def test_malformed_or_missing_mapped_headers_preserves_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, output = Path(tmp) / "in.csv", Path(tmp) / "out.csv"
            output.write_text("previous")
            for text in [
                "Ref;Total;State\na;1;Livré;extra\n",
                'Ref;Total;State\n"a;1\n',
                "Ref;State\n",
                "Ref;Ref;Total;State\n",
            ]:
                source.write_text(text, encoding="utf-8")
                with self.subTest(text=text), self.assertRaises(ValueError):
                    CsvAdapter(self.profile()).convert_csv(source, output)
                self.assertEqual(output.read_text(), "previous")
            source.write_text("Ref;Total;State\n", encoding="utf-8")
            self.assertEqual(CsvAdapter(self.profile()).convert_csv(source, output), 0)


if __name__ == "__main__":
    unittest.main()

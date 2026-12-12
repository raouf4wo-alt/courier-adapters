"""Streaming canonical conversion and an explicit adapter registry."""

import csv
import re
from typing import Protocol, runtime_checkable

from ._io import atomic_text, protect_outputs, read_rows
from ._money import amount
from .profiles import FIELDS, Profile


@runtime_checkable
class Adapter(Protocol):
    def convert_rows(self, rows, *, allow_duplicate_ids=False): ...

    def convert_csv(self, source, output, *, allow_duplicate_ids=False): ...


class CsvAdapter:
    def __init__(self, profile):
        if not isinstance(profile, Profile):
            raise ValueError("profile must be a Profile instance")
        self.profile = profile

    def _convert(self, numbered_rows, allow_duplicate_ids):
        seen = set()
        profile = self.profile
        mappings = {**profile.columns, **profile.optional_columns}
        for line, row in numbered_rows:
            if not set(profile.columns.values()).issubset(row):
                raise ValueError(f"record {line}: missing mapped columns")
            result = {}
            for target in FIELDS:
                source = mappings.get(target)
                value = row.get(source, "") if source else ""
                if not isinstance(value, str):
                    raise ValueError(f"record {line}: mapped fields must contain strings")
                value = value.strip()
                result[target] = value or profile.defaults.get(target, "")
            order_id = result["order_id"]
            if not order_id or (order_id in seen and not allow_duplicate_ids):
                raise ValueError(f"record {line}: missing or duplicate order ID")
            if not allow_duplicate_ids:
                seen.add(order_id)
            try:
                result["expected_amount"] = format(
                    amount(result["expected_amount"], decimal_separator=profile.decimal_separator),
                    "f",
                )
                if result["received_amount"]:
                    result["received_amount"] = format(
                        amount(
                            result["received_amount"], decimal_separator=profile.decimal_separator
                        ),
                        "f",
                    )
            except ValueError as exc:
                raise ValueError(f"record {line}: invalid mapped amount") from exc
            status = profile.status_map.get(result["status"])
            if status is None:
                raise ValueError(f"record {line}: unknown source status")
            result["status"] = status
            if not re.fullmatch(r"[A-Z]{3}", result["currency"]):
                raise ValueError(f"record {line}: invalid or missing currency")
            result["courier"] = result["courier"] or profile.name
            yield result

    def convert_rows(self, rows, *, allow_duplicate_ids=False):
        """Convert string dictionaries without retaining unmapped source fields."""
        return self._convert(enumerate(rows, 2), allow_duplicate_ids)

    def convert_csv(self, source, output, *, allow_duplicate_ids=False):
        protect_outputs([source], [output])
        profile = self.profile
        source_rows = read_rows(
            source,
            set(profile.columns.values()),
            delimiter=profile.delimiter,
            encoding=profile.encoding,
        )
        count = 0
        with atomic_text(output) as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            for row in self._convert(source_rows, allow_duplicate_ids):
                writer.writerow(row)
                count += 1
        return count


class AdapterRegistry:
    """Register trusted adapter objects; no implicit plugin imports."""

    def __init__(self):
        self._adapters = {}

    def register(self, name, adapter):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("adapter name is required")
        if name in self._adapters:
            raise ValueError("adapter name is already registered")
        if not isinstance(adapter, Adapter):
            raise ValueError("adapter must implement convert_rows and convert_csv")
        self._adapters[name] = adapter

    def get(self, name):
        try:
            return self._adapters[name]
        except KeyError as exc:
            raise ValueError("unknown adapter name") from exc

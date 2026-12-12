"""Streaming canonical conversion and an explicit adapter registry."""

import csv
import re
from datetime import date
from typing import Protocol, runtime_checkable

from ._io import atomic_text, protect_outputs, read_rows
from ._money import amount
from .profiles import FIELDS, SETTLEMENT_FIELDS, Profile, SettlementProfile


@runtime_checkable
class Adapter(Protocol):
    def convert_rows(self, rows, *, allow_duplicate_ids=False): ...

    def convert_csv(self, source, output, *, allow_duplicate_ids=False): ...


class CsvAdapter:
    def __init__(self, profile):
        if not isinstance(profile, (Profile, SettlementProfile)):
            raise ValueError("profile must be a Profile or SettlementProfile instance")
        self.profile = profile

    @property
    def fields(self):
        return SETTLEMENT_FIELDS if isinstance(self.profile, SettlementProfile) else FIELDS

    def _convert(self, numbered_rows, allow_duplicate_ids):
        seen = set()
        profile = self.profile
        settlement = isinstance(profile, SettlementProfile)
        mappings = {**profile.columns, **profile.optional_columns}
        for line, row in numbered_rows:
            if not set(profile.columns.values()).issubset(row):
                raise ValueError(f"record {line}: missing mapped columns")
            result = {}
            for target in self.fields:
                source = mappings.get(target)
                value = row.get(source, "") if source else ""
                if not isinstance(value, str):
                    raise ValueError(f"record {line}: mapped fields must contain strings")
                value = value.strip()
                result[target] = value or profile.defaults.get(target, "")
            order_id = result["order_id"]
            if not order_id:
                raise ValueError(f"record {line}: missing order ID")
            identity = result["transaction_id"] if settlement else order_id
            identity_name = "transaction ID" if settlement else "order ID"
            if not identity or (identity in seen and not allow_duplicate_ids):
                raise ValueError(f"record {line}: missing or duplicate {identity_name}")
            if not allow_duplicate_ids:
                seen.add(identity)
            try:
                money_fields = (
                    ("received_amount",) if settlement else ("expected_amount", "received_amount")
                )
                for column in money_fields:
                    if column == "received_amount" and not settlement and not result[column]:
                        continue
                    result[column] = format(
                        amount(result[column], decimal_separator=profile.decimal_separator),
                        "f",
                    )
            except ValueError as exc:
                raise ValueError(f"record {line}: invalid mapped amount") from exc
            if settlement:
                if result["settlement_date"]:
                    try:
                        if not re.fullmatch(
                            r"[0-9]{4}-[0-9]{2}-[0-9]{2}", result["settlement_date"]
                        ):
                            raise ValueError
                        date.fromisoformat(result["settlement_date"])
                    except ValueError as exc:
                        raise ValueError(f"record {line}: invalid settlement date") from exc
            else:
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
            writer = csv.DictWriter(stream, fieldnames=self.fields)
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

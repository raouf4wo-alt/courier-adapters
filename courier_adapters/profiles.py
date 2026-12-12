"""Strict, versioned export profiles."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

FIELDS = (
    "order_id",
    "expected_amount",
    "received_amount",
    "status",
    "currency",
    "courier",
    "region",
)
REQUIRED = frozenset({"order_id", "expected_amount", "status"})
OPTIONAL = frozenset(FIELDS) - REQUIRED
STATUSES = frozenset({"pending", "in_transit", "delivered", "returned", "cancelled", "failed"})


@dataclass(frozen=True)
class Profile:
    name: str
    columns: Mapping
    status_map: Mapping
    defaults: Mapping = field(default_factory=dict)
    optional_columns: Mapping = field(default_factory=dict)
    delimiter: str = ","
    decimal_separator: str = "."
    encoding: str = "utf-8-sig"
    schema_version: int = 1

    def __post_init__(self):
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise ValueError("only profile schema_version 1 is supported")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("profile name is required")
        for name in ("columns", "status_map", "defaults", "optional_columns"):
            value = getattr(self, name)
            if not isinstance(value, Mapping) or any(
                not isinstance(k, str) or not k.strip() or not isinstance(v, str) or not v.strip()
                for k, v in value.items()
            ):
                raise ValueError(f"{name} must map non-empty strings to non-empty strings")
            object.__setattr__(self, name, MappingProxyType(dict(value)))
        if not REQUIRED.issubset(self.columns) or not set(self.columns).issubset(FIELDS):
            raise ValueError("columns must map order_id, expected_amount, status and known fields")
        if not set(self.optional_columns).issubset(OPTIONAL):
            raise ValueError("optional_columns may map only optional standard fields")
        if set(self.columns) & set(self.optional_columns):
            raise ValueError("required and optional column mappings must not overlap")
        sources = list(self.columns.values()) + list(self.optional_columns.values())
        if len(sources) != len(set(sources)):
            raise ValueError("source columns must be distinct")
        if not set(self.defaults).issubset(OPTIONAL):
            raise ValueError("defaults may supply only optional standard fields")
        if (
            "currency" not in self.columns
            and "currency" not in self.optional_columns
            and "currency" not in self.defaults
        ):
            raise ValueError("currency needs a mapping or default")
        if "currency" in self.defaults and not re.fullmatch(r"[A-Z]{3}", self.defaults["currency"]):
            raise ValueError("default currency must be a three-letter uppercase code")
        if not self.status_map or not set(self.status_map.values()).issubset(STATUSES):
            raise ValueError("status_map targets must be standard statuses")
        if (
            not isinstance(self.delimiter, str)
            or len(self.delimiter) != 1
            or self.delimiter in "\r\n\0"
        ):
            raise ValueError("delimiter must be one non-newline character")
        if self.decimal_separator not in (".", ","):
            raise ValueError("decimal separator must be a dot or comma")
        if not isinstance(self.encoding, str) or not self.encoding:
            raise ValueError("encoding must be a non-empty string")


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key in profile JSON")
        result[key] = value
    return result


def load_profile(path):
    try:
        with open(path, encoding="utf-8-sig") as stream:
            data = json.load(stream, object_pairs_hook=_unique_pairs)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError("Cannot decode profile JSON") from exc
    if not isinstance(data, dict) or "schema_version" not in data:
        raise ValueError("profile must be an object with schema_version")
    allowed = set(Profile.__dataclass_fields__)
    if set(data) - allowed or not {"name", "columns", "status_map"}.issubset(data):
        raise ValueError("unknown or missing profile properties")
    return Profile(**data)


def generic_profile(currency=None):
    defaults = {"currency": currency} if currency is not None else {}
    return Profile(
        name="generic",
        columns={key: key for key in REQUIRED},
        optional_columns={key: key for key in OPTIONAL},
        status_map={status: status for status in STATUSES},
        defaults=defaults,
    )

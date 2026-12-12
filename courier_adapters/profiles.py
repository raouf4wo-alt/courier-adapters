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
SETTLEMENT_FIELDS = (
    "order_id",
    "received_amount",
    "transaction_id",
    "currency",
    "courier",
    "settlement_date",
)
SETTLEMENT_REQUIRED = frozenset({"order_id", "received_amount", "transaction_id"})


def _freeze_mappings(profile, names):
    for name in names:
        value = getattr(profile, name)
        if not isinstance(value, Mapping) or any(
            not isinstance(k, str) or not k.strip() or not isinstance(v, str) or not v.strip()
            for k, v in value.items()
        ):
            raise ValueError(f"{name} must map non-empty strings to non-empty strings")
        object.__setattr__(profile, name, MappingProxyType(dict(value)))


def _validate_layout(profile, fields, required):
    optional = frozenset(fields) - required
    if not required.issubset(profile.columns) or not set(profile.columns).issubset(fields):
        raise ValueError("columns must map all required fields and only known fields")
    if not set(profile.optional_columns).issubset(optional):
        raise ValueError("optional_columns may map only optional standard fields")
    if set(profile.columns) & set(profile.optional_columns):
        raise ValueError("required and optional column mappings must not overlap")
    sources = list(profile.columns.values()) + list(profile.optional_columns.values())
    if len(sources) != len(set(sources)):
        raise ValueError("source columns must be distinct")
    if not set(profile.defaults).issubset(optional):
        raise ValueError("defaults may supply only optional standard fields")
    if (
        "currency" not in profile.columns
        and "currency" not in profile.optional_columns
        and "currency" not in profile.defaults
    ):
        raise ValueError("currency needs a mapping or default")
    if "currency" in profile.defaults and not re.fullmatch(
        r"[A-Z]{3}", profile.defaults["currency"]
    ):
        raise ValueError("default currency must be a three-letter uppercase code")


def _validate_dialect(profile):
    if not isinstance(profile.name, str) or not profile.name.strip():
        raise ValueError("profile name is required")
    if (
        not isinstance(profile.delimiter, str)
        or len(profile.delimiter) != 1
        or profile.delimiter in "\r\n\0"
    ):
        raise ValueError("delimiter must be one non-newline character")
    if profile.decimal_separator not in (".", ","):
        raise ValueError("decimal separator must be a dot or comma")
    if not isinstance(profile.encoding, str) or not profile.encoding:
        raise ValueError("encoding must be a non-empty string")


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
        _freeze_mappings(self, ("columns", "status_map", "defaults", "optional_columns"))
        _validate_layout(self, FIELDS, REQUIRED)
        if not self.status_map or not set(self.status_map.values()).issubset(STATUSES):
            raise ValueError("status_map targets must be standard statuses")
        _validate_dialect(self)


@dataclass(frozen=True)
class SettlementProfile:
    """Version 2 payment exports, distinct from version 1 order snapshots."""

    name: str
    columns: Mapping
    defaults: Mapping = field(default_factory=dict)
    optional_columns: Mapping = field(default_factory=dict)
    delimiter: str = ","
    decimal_separator: str = "."
    encoding: str = "utf-8-sig"
    schema_version: int = 2
    record_type: str = "settlement"

    def __post_init__(self):
        if type(self.schema_version) is not int or self.schema_version != 2:
            raise ValueError("settlement profiles require schema_version 2")
        if self.record_type != "settlement":
            raise ValueError("record_type must be settlement")
        _freeze_mappings(self, ("columns", "defaults", "optional_columns"))
        _validate_layout(self, SETTLEMENT_FIELDS, SETTLEMENT_REQUIRED)
        _validate_dialect(self)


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
    version = data["schema_version"]
    if type(version) is not int or version not in (1, 2):
        raise ValueError("unsupported profile schema_version")
    profile_type = Profile if version == 1 else SettlementProfile
    required = (
        {"name", "columns", "status_map"} if version == 1 else {"name", "columns", "record_type"}
    )
    allowed = set(profile_type.__dataclass_fields__)
    if set(data) - allowed or not required.issubset(data):
        raise ValueError("unknown or missing profile properties")
    return profile_type(**data)


def generic_profile(currency=None):
    defaults = {"currency": currency} if currency is not None else {}
    return Profile(
        name="generic",
        columns={key: key for key in REQUIRED},
        optional_columns={key: key for key in OPTIONAL},
        status_map={status: status for status in STATUSES},
        defaults=defaults,
    )


def generic_settlement_profile(currency=None):
    """Canonical payment headings, requiring a source transaction identity."""
    return SettlementProfile(
        name="generic-settlements",
        columns={key: key for key in SETTLEMENT_REQUIRED},
        optional_columns={key: key for key in set(SETTLEMENT_FIELDS) - SETTLEMENT_REQUIRED},
        defaults={"currency": currency} if currency is not None else {},
    )

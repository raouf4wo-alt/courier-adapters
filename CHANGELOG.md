# Changelog

## 0.2.0 preview

- Add separate version 2 settlement profiles and a generic-settlements adapter,
  preserving payment identities while allowing partial payments per order.
- Validate transaction identity, credited amounts, currency and optional calendar
  dates; reject duplicate transaction IDs unless explicitly retained for a
  downstream reconciliation policy. Keep version 1 order profiles compatible.
- Include fictional localized payment exports and a cod-reconcile integration example.

## 0.1.0 preview

- Convert order CSV exports through strict versioned profiles to canonical fields.
- Provide a Python adapter protocol/registry, generic mapping and explicitly synthetic localized fixtures.
- Include synthetic examples, MIT licensing, contribution guidance, unit tests and build/CI checks.

This is an initial preview; no production deployment or adoption is claimed.

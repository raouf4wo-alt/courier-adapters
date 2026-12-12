"""Convert courier CSV exports with explicit, versioned profiles."""

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from ._io import protect_outputs
from .core import AdapterRegistry, CsvAdapter
from .profiles import generic_profile, generic_settlement_profile, load_profile


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    choose = parser.add_mutually_exclusive_group(required=True)
    choose.add_argument("--profile", type=Path)
    choose.add_argument("--adapter", choices=["generic", "generic-settlements"])
    parser.add_argument("--currency", help="Fallback three-letter currency code")
    parser.add_argument(
        "--allow-duplicate-ids",
        action="store_true",
        help="Allow repeated order IDs (orders) or transaction IDs (settlements)",
    )
    args = parser.parse_args(argv)
    try:
        protect_outputs([args.input] + ([args.profile] if args.profile else []), [args.output])
        if args.profile:
            profile = load_profile(args.profile)
            if args.currency is not None:
                profile = replace(profile, defaults={**profile.defaults, "currency": args.currency})
            adapter = CsvAdapter(profile)
        else:
            registry = AdapterRegistry()
            registry.register("generic", CsvAdapter(generic_profile(args.currency)))
            registry.register(
                "generic-settlements", CsvAdapter(generic_settlement_profile(args.currency))
            )
            adapter = registry.get(args.adapter)
        count = adapter.convert_csv(
            args.input, args.output, allow_duplicate_ids=args.allow_duplicate_ids
        )
        print(f"Converted {count} records")
        return 0
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

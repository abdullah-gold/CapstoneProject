"""Pipeline entrypoint used by Makefile targets.

Stages are implemented phase by phase. In Phase 0 the scaffold only validates
that the CLI arguments parse and reports the stage as not implemented.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

STAGES = ("ingest", "filter", "sentiment", "features", "train", "eval", "report")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cryptoverse", description="CryptoVerse research pipeline")
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("--config", default="config/config.yaml")
    parser.add_argument("--coin", action="append", help="optional coin filter; may be repeated")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    print(
        f"stage '{args.stage}' is not implemented yet (Phase 0 scaffold, config={args.config})",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

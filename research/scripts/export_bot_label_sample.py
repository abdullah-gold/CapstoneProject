#!/usr/bin/env python
"""Export a deterministic raw-post sample for bot hand-labelling.

Thin wrapper around the ``export-labels`` CLI stage:

    python scripts/export_bot_label_sample.py --samples 1000

The output CSV has blank ``annotator_1`` and ``annotator_2`` columns for two
human annotators; labels are never generated automatically.
"""

from __future__ import annotations

import sys

from cryptoverse.cli import main

if __name__ == "__main__":
    try:
        raise SystemExit(main(["export-labels", *sys.argv[1:]]))
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

"""Command-line entry point for the Brasswork pipeline.

Usage:
    python -m brasswork --input <data folder> --output <output folder> [--offline]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m brasswork",
        description=(
            "Read makerspace applications, validate them, check them against the "
            "area rules and draft a reviewer note for each one. "
            "The tool never decides anything about an applicant."
        ),
    )
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        help="folder containing applications.jsonl and areas.json",
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="folder to write the result files to (created if missing)",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="draft without a language model: no network calls, no API key needed",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if not args.input.is_dir():
        print(f"error: input folder not found: {args.input}", file=sys.stderr)
        return 2

    # Pipeline stages are added phase by phase (see tasks.md):
    # load/validate -> dedupe -> rule checks -> drafting -> write outputs.
    print("Pipeline stages are not implemented yet (Phase 1 scaffold).", file=sys.stderr)
    return 1

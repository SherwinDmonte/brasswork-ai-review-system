"""Command-line entry point for the Brasswork pipeline.

Usage:
    python -m brasswork --input <data folder> --output <output folder> [--offline]
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from brasswork.pipeline import InputError, run_pipeline


def _iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {value!r}") from None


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
    parser.add_argument(
        "--as-of",
        type=_iso_date,
        default=None,
        help="judge ages and inductions on this date (default: as_of in areas.json)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if not args.input.is_dir():
        print(f"error: input folder not found: {args.input}", file=sys.stderr)
        return 2

    try:
        summary = run_pipeline(args.input, args.output, offline=args.offline, as_of=args.as_of)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    for warning in summary.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    print(
        f"Read {summary.total_lines} lines: {summary.current} current applications, "
        f"{summary.rejected} rejected, {summary.superseded} superseded."
    )
    counts = summary.rule_counts
    if counts:
        print(
            f"Rule checks: {counts.get('pass', 0)} pass, {counts.get('fail', 0)} fail, "
            f"{counts.get('unclear', 0)} unclear."
        )
    print(f"Drafts: {summary.drafted} written, {summary.needs_review} flagged for a person to read.")
    for path in summary.files_written:
        print(f"  wrote {path}")
    return 0

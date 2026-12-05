"""Command-line entry point for the Brasswork pipeline.

Usage:
    python -m brasswork --input <data folder> --output <output folder> [--offline]
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from brasswork.envfile import load_env_file
from brasswork.pipeline import InputError, run_pipeline


def _iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {value!r}") from None


def _model_client():
    """A ChatClient from LLM_* settings (environment, then ./.env), or None with a message."""
    load_env_file(Path.cwd())  # only ./.env; real environment variables win
    from brasswork.drafting.llm_client import ChatClient, LLMSettings

    settings = LLMSettings.from_env()
    problems = settings.problems()
    if problems:
        print("error: cannot draft with a language model: " + "; ".join(problems) + ".", file=sys.stderr)
        print("Set LLM_BASE_URL, LLM_MODEL and LLM_API_KEY (see .env.example), "
              "or add --offline to draft without a model.", file=sys.stderr)
        return None
    return ChatClient(settings)


def _progress(done: int, total: int, outcome) -> None:
    if outcome.error:
        print(f"  [{done}/{total}] {outcome.draft['application_id']}: fell back to offline ({outcome.error[:120]})",
              file=sys.stderr)
    elif done % 10 == 0 or done == total:
        print(f"  [{done}/{total}] drafted", file=sys.stderr)


MAX_BATCH_SIZE = 20


def _batch_size(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {value!r}") from None
    if not 1 <= number <= MAX_BATCH_SIZE:
        raise argparse.ArgumentTypeError(f"must be between 1 and {MAX_BATCH_SIZE}")
    return number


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
    parser.add_argument(
        "--batch-size",
        type=_batch_size,
        default=1,
        help=f"with a model: up to N applications per request (1-{MAX_BATCH_SIZE}, default 1). "
             "Applications whose text the code flags are always sent alone",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if not args.input.is_dir():
        print(f"error: input folder not found: {args.input}", file=sys.stderr)
        return 2

    client, model_name = None, ""
    if not args.offline:
        client = _model_client()
        if client is None:
            return 2
        model_name = client.settings.model
        print(f"Drafting with model {model_name} at {client.settings.base_url}", file=sys.stderr)

    try:
        summary = run_pipeline(
            args.input, args.output, offline=args.offline, as_of=args.as_of,
            client=client, model_name=model_name, progress=None if args.offline else _progress,
            batch_size=args.batch_size,
        )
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
    if summary.fallbacks:
        print(f"warning: {summary.fallbacks} draft(s) fell back to offline drafting; see run_log.json",
              file=sys.stderr)
    for path in summary.files_written:
        print(f"  wrote {path}")
    return 0

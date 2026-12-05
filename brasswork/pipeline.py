"""Runs the pipeline stages in order and writes the output files.

Stages (see tasks.md):  load + validate -> dedupe -> rule checks -> drafting.
Only the stages built so far are wired in.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from brasswork import config
from brasswork.areas import AreasConfig, AreasError, load_areas
from brasswork.dedupe import dedupe
from brasswork.io_utils import write_csv
from brasswork.loader import LoadResult, load_applications


class InputError(Exception):
    """The input folder can't be used (missing files, unreadable areas.json)."""


@dataclass
class PipelineSummary:
    total_lines: int = 0
    rejected: int = 0
    superseded: int = 0
    current: int = 0
    warnings: list[str] = field(default_factory=list)
    files_written: list[Path] = field(default_factory=list)


def run_pipeline(
    input_dir: Path,
    output_dir: Path,
    offline: bool = False,
    as_of: date | None = None,
) -> PipelineSummary:
    """Run every stage. Raises InputError only for problems with the input folder."""
    applications_path = input_dir / config.APPLICATIONS_FILE
    if not applications_path.is_file():
        raise InputError(f"{config.APPLICATIONS_FILE} not found in {input_dir}")

    try:
        areas: AreasConfig = load_areas(input_dir / config.AREAS_FILE)
    except AreasError as exc:
        raise InputError(str(exc)) from None
    if as_of is not None:
        areas.as_of = as_of

    try:
        loaded: LoadResult = load_applications(applications_path)
    except OSError as exc:
        raise InputError(f"cannot read {applications_path}: {exc}") from None

    deduped = dedupe(loaded.applications, areas.slot_timezone)
    rejections = sorted(loaded.rejections + deduped.duplicates, key=lambda r: r.line_number)

    summary = PipelineSummary(
        total_lines=loaded.total_lines,
        rejected=len(rejections),
        superseded=len(deduped.superseded),
        current=len(deduped.current),
        warnings=list(areas.warnings),
    )

    output_dir.mkdir(parents=True, exist_ok=True)

    rejected_path = output_dir / config.REJECTED_FILE
    write_csv(rejected_path, config.REJECTED_COLUMNS, (r.as_row() for r in rejections))
    summary.files_written.append(rejected_path)

    superseded_path = output_dir / config.SUPERSEDED_FILE
    write_csv(superseded_path, config.SUPERSEDED_COLUMNS, deduped.superseded_rows())
    summary.files_written.append(superseded_path)

    return summary

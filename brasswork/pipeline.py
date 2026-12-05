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
from brasswork.dedupe import dedupe, note_readable_copies, shared_contacts
from brasswork.drafting.drafter import context_for, draft_all
from brasswork.io_utils import write_csv, write_jsonl
from brasswork.loader import LoadResult, load_applications
from brasswork.rules import check_all, summarize


class InputError(Exception):
    """The input folder can't be used (missing files, unreadable areas.json)."""


@dataclass
class PipelineSummary:
    total_lines: int = 0
    rejected: int = 0
    superseded: int = 0
    current: int = 0
    rule_counts: dict[str, int] = field(default_factory=dict)
    drafted: int = 0
    needs_review: int = 0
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
    rule_results = check_all(deduped.current, areas)

    results_by_app: dict[str, list] = {}
    for result in rule_results:
        results_by_app.setdefault(result.application_id, []).append(result)
    linked = shared_contacts(deduped.current)
    contexts = [
        context_for(app, results_by_app.get(app.application_id, []), areas, linked.get(app.application_id))
        for app in deduped.current
    ]
    drafts = draft_all(contexts, offline=True)  # language-model drafting arrives in Phase 6
    rejections = note_readable_copies(loaded.rejections, loaded.applications) + deduped.duplicates
    rejections.sort(key=lambda r: r.line_number)

    summary = PipelineSummary(
        total_lines=loaded.total_lines,
        rejected=len(rejections),
        superseded=len(deduped.superseded),
        current=len(deduped.current),
        rule_counts=summarize(rule_results),
        drafted=len(drafts),
        needs_review=sum(1 for d in drafts if d["needs_review"]),
        warnings=list(areas.warnings),
    )
    if not offline:
        summary.warnings.append("language-model drafting is not available yet; drafted offline")

    output_dir.mkdir(parents=True, exist_ok=True)

    rejected_path = output_dir / config.REJECTED_FILE
    write_csv(rejected_path, config.REJECTED_COLUMNS, (r.as_row() for r in rejections))
    summary.files_written.append(rejected_path)

    superseded_path = output_dir / config.SUPERSEDED_FILE
    write_csv(superseded_path, config.SUPERSEDED_COLUMNS, deduped.superseded_rows())
    summary.files_written.append(superseded_path)

    rule_checks_path = output_dir / config.RULE_CHECKS_FILE
    write_csv(rule_checks_path, config.RULE_CHECKS_COLUMNS, (r.as_row() for r in rule_results))
    summary.files_written.append(rule_checks_path)

    drafts_path = output_dir / config.DRAFTS_FILE
    write_jsonl(drafts_path, drafts)
    summary.files_written.append(drafts_path)

    current_path = output_dir / config.CURRENT_APPLICATIONS_FILE
    write_jsonl(current_path, (
        {
            "application_id": app.application_id,
            "line_number": app.line_number,
            "supersedes": app.supersedes,
            "data_issues": app.data_issues,
            "application": app.raw,
        }
        for app in deduped.current
    ))
    summary.files_written.append(current_path)

    return summary

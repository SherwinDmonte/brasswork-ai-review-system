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
from brasswork.io_utils import write_csv, write_json, write_jsonl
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
    fallbacks: int = 0
    needs_review: int = 0
    warnings: list[str] = field(default_factory=list)
    files_written: list[Path] = field(default_factory=list)


def run_pipeline(
    input_dir: Path,
    output_dir: Path,
    offline: bool = False,
    as_of: date | None = None,
    client=None,
    model_name: str = "",
    progress=None,
    batch_size: int = 1,
) -> PipelineSummary:
    """Run every stage. Raises InputError only for problems with the input folder.

    Without `offline`, `client` (a ChatClient) drafts with the model; with
    `offline` no model code is used and no network call is made.
    """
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
    use_model = not offline and client is not None
    outcomes = draft_all(contexts, offline=not use_model, client=client, model_name=model_name,
                         progress=progress, batch_size=batch_size)
    drafts = [outcome.draft for outcome in outcomes]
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
    summary.fallbacks = sum(1 for d in drafts if d["drafted_by"] == "offline_fallback")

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

    log_path = output_dir / config.RUN_LOG_FILE
    write_json(log_path, build_run_log(outcomes, use_model, model_name, client, batch_size))
    summary.files_written.append(log_path)

    return summary


def build_run_log(outcomes, use_model: bool, model_name: str, client, batch_size: int = 1) -> dict:
    """Counts, fallbacks and timings for this run. No applicant data, no API key."""
    import statistics

    model_times = [o.seconds for o in outcomes if o.draft["drafted_by"] == "llm"]
    by_source: dict[str, int] = {}
    for outcome in outcomes:
        source = outcome.draft["drafted_by"]
        by_source[source] = by_source.get(source, 0) + 1
    notes: dict[str, int] = {}
    for outcome in outcomes:
        for note in outcome.notes:
            notes[note] = notes.get(note, 0) + 1
    return {
        "mode": "llm" if use_model else "offline",
        "model": model_name if use_model else "",
        "base_url": client.settings.base_url if use_model else "",
        "drafts": len(outcomes),
        "batch_size": batch_size if use_model else None,
        "requests": _request_counts(outcomes) if use_model else {},
        "drafted_by": by_source,
        "fallbacks": [
            {"application_id": o.draft["application_id"], "error": o.error}
            for o in outcomes if o.error
        ],
        "guardrail_changes": notes,
        "seconds_per_model_draft": {
            "count": len(model_times),
            "mean": round(statistics.mean(model_times), 3) if model_times else None,
            "median": round(statistics.median(model_times), 3) if model_times else None,
            "max": round(max(model_times), 3) if model_times else None,
        },
    }


def _request_counts(outcomes) -> dict:
    """How the model was asked: single requests, batched requests, retries alone."""
    batches = {o.request for o in outcomes if o.request.startswith("batch-")}
    return {
        "single": sum(1 for o in outcomes if o.request == "single"),
        "batched": len(batches),
        "drafts_from_batches": sum(1 for o in outcomes if o.request.startswith("batch-")),
        "retried_alone": sum(1 for o in outcomes if o.request == "retry-alone"),
    }

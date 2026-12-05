"""Read-only view of one pipeline run (the --output folder) for the review app.

The app never changes these files. Missing or damaged files are reported on the
page instead of crashing the app, and every value from an application is
treated as untrusted text (it is only ever shown escaped).
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from brasswork.config import (
    CURRENT_APPLICATIONS_FILE,
    DRAFTS_FILE,
    REJECTED_FILE,
    RULE_CHECKS_FILE,
    SUPERSEDED_FILE,
)


@dataclass
class ReviewItem:
    """Everything the app shows for one current application."""

    application_id: str
    application: dict
    data_issues: list[str]
    supersedes: list[str]
    rule_rows: list[dict]
    draft: dict | None

    # ---- convenience values for the list page and filters

    @property
    def applicant(self) -> dict:
        value = self.application.get("applicant")
        return value if isinstance(value, dict) else {}

    @property
    def name(self) -> str:
        return text(self.applicant.get("name")) or "(no name)"

    @property
    def submitted_at(self) -> str:
        return text(self.application.get("submitted_at"))

    @property
    def channel(self) -> str:
        return text(self.application.get("channel"))

    @property
    def requested_areas(self) -> list[str]:
        areas = self.application.get("requested_areas")
        if isinstance(areas, list):
            return [text(a) for a in areas if text(a)]
        return [text(areas)] if text(areas) else []

    @property
    def rule_counts(self) -> dict[str, int]:
        counts = {"pass": 0, "fail": 0, "unclear": 0}
        for row in self.rule_rows:
            if row.get("result") in counts:
                counts[row["result"]] += 1
        return counts

    @property
    def needs_review(self) -> bool:
        return bool(self.draft and self.draft.get("needs_review"))

    def search_text(self) -> str:
        parts = [self.application_id, self.name, text(self.applicant.get("email")),
                 text(self.application.get("experience")), text(self.application.get("project_idea"))]
        return " ".join(parts).lower()

    def submitted_sort_key(self) -> tuple[int, str]:
        """Readable timestamps in time order; unreadable ones last."""
        try:
            return (0, datetime.fromisoformat(self.submitted_at.replace("Z", "+00:00")).isoformat())
        except ValueError:
            return (1, self.submitted_at)

    def field_rows(self) -> list[tuple[str, str]]:
        """Every field of the application as (label, text), nested objects one level deep."""
        rows = []
        for key, value in self.application.items():
            if isinstance(value, dict):
                if not value:
                    rows.append((key, "(empty)"))
                for sub, subvalue in value.items():
                    rows.append((f"{key} · {sub}", fmt(subvalue)))
            else:
                rows.append((key, fmt(value)))
        return rows


@dataclass
class ReviewData:
    output_dir: Path
    items: list[ReviewItem] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    superseded: list[dict] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.by_id = {item.application_id: item for item in self.items}

    @property
    def ready(self) -> bool:
        return bool(self.items)

    def get(self, application_id: str) -> ReviewItem | None:
        return self.by_id.get(application_id)

    def all_areas(self) -> list[str]:
        return sorted({a for item in self.items for a in item.requested_areas})

    def all_channels(self) -> list[str]:
        return sorted({item.channel for item in self.items if item.channel})


def text(value: object) -> str:
    """A value as one line of plain text ('' for None)."""
    if value is None:
        return ""
    return " ".join(str(value).split())


def fmt(value: object) -> str:
    """Compact plain-text form of any JSON value."""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, dict):
        return ", ".join(f"{k}: {fmt(v)}" for k, v in value.items()) or "(empty)"
    if isinstance(value, list):
        return "; ".join(fmt(v) for v in value) or "(none)"
    return str(value) if str(value) != "" else "(blank)"


def _read_jsonl(path: Path, problems: list[str]) -> list[dict]:
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            problems.append(f"{path.name} line {number} is not valid JSON and was skipped.")
            continue
        if isinstance(row, dict) and row.get("application_id"):
            rows.append(row)
        else:
            problems.append(f"{path.name} line {number} has no application_id and was skipped.")
    return rows


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def load_review_data(output_dir: Path) -> ReviewData:
    """Load one pipeline run. Never raises for missing or damaged files."""
    problems: list[str] = []
    paths = {name: output_dir / name for name in
             (CURRENT_APPLICATIONS_FILE, DRAFTS_FILE, RULE_CHECKS_FILE, REJECTED_FILE, SUPERSEDED_FILE)}

    def read(name: str, reader):
        path = paths[name]
        if not path.is_file():
            problems.append(f"{name} was not found in {output_dir}.")
            return []
        try:
            return reader(path)
        except (OSError, UnicodeDecodeError, csv.Error) as exc:
            problems.append(f"{name} could not be read: {exc}")
            return []

    current = read(CURRENT_APPLICATIONS_FILE, lambda p: _read_jsonl(p, problems))
    drafts = {d["application_id"]: d for d in read(DRAFTS_FILE, lambda p: _read_jsonl(p, problems))}
    rule_rows: dict[str, list[dict]] = {}
    for row in read(RULE_CHECKS_FILE, _read_csv):
        rule_rows.setdefault(row.get("application_id", ""), []).append(row)

    items = []
    for row in current:
        app_id = str(row["application_id"])
        application = row.get("application") if isinstance(row.get("application"), dict) else {}
        items.append(ReviewItem(
            application_id=app_id,
            application=application,
            data_issues=[text(i) for i in row.get("data_issues") or []],
            supersedes=[text(i) for i in row.get("supersedes") or []],
            rule_rows=rule_rows.get(app_id, []),
            draft=drafts.get(app_id),
        ))
        if app_id not in drafts and drafts:
            problems.append(f"No draft found for {app_id}.")

    return ReviewData(
        output_dir=output_dir,
        items=items,
        rejected=read(REJECTED_FILE, _read_csv),
        superseded=read(SUPERSEDED_FILE, _read_csv),
        problems=problems,
    )

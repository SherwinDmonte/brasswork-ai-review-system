"""Read and validate applications.jsonl line by line.

Every physical line is either accepted as an Application or recorded as a
Rejection with a reason. Nothing in here raises on bad input: one bad line can
never stop the run.

Two kinds of problems are distinguished:

* Hard problems make a line unusable and send it to rejected.csv. The data
  dictionary defines a usable application as one with an application_id, an
  applicant name, at least one contact (email or phone) and at least one
  requested area.
* Soft problems (bad email format, unreadable date of birth, ...) do not stop the
  application from being reviewed. They are kept in `data_issues` so the rule
  checks and the draft can point a person at them.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from brasswork.config import CHANNELS, WEEKDAYS
from brasswork.normalize import clean_text, is_plausible_phone, is_valid_email

_ID_IN_BROKEN_LINE = re.compile(r'"application_id"\s*:\s*"([^"\\]{1,100})"')
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_PLAIN_ID = re.compile(r"^[A-Za-z0-9._-]+$")
# HTML/script markup in a name or contact field: never part of a real name, so worth a person's look.
_MARKUP = re.compile(r"<\s*/?\s*[a-z!]|javascript\s*:|\bon[a-z]+\s*=", re.IGNORECASE)


@dataclass
class Application:
    """One usable submission, kept exactly as read plus a list of soft issues."""

    line_number: int
    application_id: str
    raw: dict[str, Any]
    data_issues: list[str] = field(default_factory=list)
    # IDs of this person's earlier submissions that this one replaces (filled by dedupe).
    supersedes: list[str] = field(default_factory=list)

    @property
    def applicant(self) -> dict[str, Any]:
        value = self.raw.get("applicant")
        return value if isinstance(value, dict) else {}


@dataclass(frozen=True)
class Rejection:
    line_number: int
    application_id: str
    reason: str

    def as_row(self) -> dict[str, object]:
        return {
            "line_number": self.line_number,
            "application_id": self.application_id,
            "reason": self.reason,
        }


@dataclass
class LoadResult:
    applications: list[Application] = field(default_factory=list)
    rejections: list[Rejection] = field(default_factory=list)
    total_lines: int = 0


# --------------------------------------------------------------------------- reading


def _physical_lines(path: Path) -> list[tuple[int, bytes]]:
    """Split the file into (line_number, bytes) pairs, counting from 1.

    A final newline does not create an extra empty line. CR before LF and a
    UTF-8 byte order mark at the start of the file are removed.
    """
    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    parts = data.split(b"\n")
    if parts and parts[-1] == b"":
        parts.pop()
    return [(number, part.rstrip(b"\r")) for number, part in enumerate(parts, start=1)]


def _id_from_broken_line(text: str) -> str:
    """Best-effort recovery of the application_id from a line that isn't valid JSON."""
    match = _ID_IN_BROKEN_LINE.search(text)
    return match.group(1).strip() if match else ""


# --------------------------------------------------------------------------- hard checks


def _required_problems(record: dict[str, Any]) -> list[str]:
    """Reasons this record is unusable (empty list = usable)."""
    problems: list[str] = []

    app_id = record.get("application_id")
    if not isinstance(app_id, str) or not clean_text(app_id):
        problems.append("missing application_id")

    applicant = record.get("applicant")
    if not isinstance(applicant, dict):
        problems.append("missing applicant details")
    else:
        if not clean_text(applicant.get("name")):
            problems.append("missing applicant name")
        if not clean_text(applicant.get("email")) and not clean_text(applicant.get("phone")):
            problems.append("no contact method (email and phone both empty)")

    areas = record.get("requested_areas")
    if not isinstance(areas, list):
        problems.append("requested_areas is missing or not a list")
    elif not any(clean_text(area) for area in areas):
        problems.append("no requested areas")

    return problems


# --------------------------------------------------------------------------- soft checks


def _parse_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _check_window(window: object, index: int) -> str | None:
    if not isinstance(window, dict):
        return f"availability window {index} is not an object"
    day, start, end = window.get("day"), window.get("from"), window.get("to")
    if day not in WEEKDAYS:
        return f"availability window {index} has an unknown day: {day!r}"
    for label, value in (("from", start), ("to", end)):
        if not isinstance(value, str) or not _TIME.match(value.strip()):
            return f"availability window {index} has an unreadable '{label}' time: {value!r}"
    return None


def _soft_issues(record: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    applicant = record.get("applicant") if isinstance(record.get("applicant"), dict) else {}

    app_id = record.get("application_id")
    if isinstance(app_id, str) and not _PLAIN_ID.match(app_id):
        issues.append("application_id has unusual characters (expected letters, digits, - _ .)")

    email = applicant.get("email")
    if clean_text(email) and not is_valid_email(email):
        issues.append("email address does not look valid")
    phone = applicant.get("phone")
    if clean_text(phone) and not is_plausible_phone(phone):
        issues.append("phone number does not look valid")

    if _parse_date(applicant.get("date_of_birth")) is None:
        issues.append("date of birth missing or not YYYY-MM-DD")
    stated_age = applicant.get("stated_age")
    if stated_age is not None and (isinstance(stated_age, bool) or not isinstance(stated_age, int)):
        issues.append(f"stated_age is not a whole number: {stated_age!r}")

    submitted = record.get("submitted_at")
    try:
        parsed = datetime.fromisoformat(submitted) if isinstance(submitted, str) else None
    except ValueError:
        parsed = None
    if parsed is None:
        issues.append("submitted_at missing or unreadable")
    elif parsed.tzinfo is None:
        issues.append("submitted_at has no time zone offset")

    if record.get("channel") not in CHANNELS:
        issues.append(f"unknown channel: {record.get('channel')!r}")

    guardian = record.get("guardian")
    if guardian is not None and not isinstance(guardian, dict):
        issues.append("guardian is not an object")

    areas = record.get("requested_areas")
    if isinstance(areas, list) and any(not isinstance(area, str) for area in areas):
        issues.append("some requested areas are not text and were ignored")

    availability = record.get("availability")
    if not isinstance(availability, dict):
        issues.append("availability missing or not an object")
    else:
        windows = availability.get("windows")
        if windows is not None and not isinstance(windows, list):
            issues.append("availability windows is not a list")
        elif isinstance(windows, list):
            for index, window in enumerate(windows, start=1):
                problem = _check_window(window, index)
                if problem:
                    issues.append(problem)

    inductions = record.get("inductions")
    if inductions is not None and not isinstance(inductions, list):
        issues.append("inductions is not a list")
    elif isinstance(inductions, list):
        for item in inductions:
            if not isinstance(item, dict) or _parse_date(item.get("completed_on")) is None:
                issues.append(f"induction record unreadable: {item!r:.80}")

    for text_field in ("experience", "project_idea"):
        value = record.get(text_field)
        if value is not None and not isinstance(value, str):
            issues.append(f"{text_field} is not text")

    contact = record.get("emergency_contact")
    if not isinstance(contact, dict) or not clean_text(contact.get("name")):
        issues.append("no emergency contact name")

    guardian_fields = guardian if isinstance(guardian, dict) else {}
    contact_fields = contact if isinstance(contact, dict) else {}
    for label, value in (("applicant name", applicant.get("name")), ("email", email),
                         ("guardian name", guardian_fields.get("name")),
                         ("emergency contact name", contact_fields.get("name")),
                         ("emergency contact relationship", contact_fields.get("relationship"))):
        if isinstance(value, str) and _MARKUP.search(value):
            issues.append(f"{label} contains HTML or script markup")

    return issues


# --------------------------------------------------------------------------- entry point


def validate_line(line_number: int, raw_bytes: bytes) -> Application | Rejection:
    """Turn one physical line into an Application or a Rejection."""
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return Rejection(line_number, "", "line is not valid UTF-8 text")

    if not text.strip():
        return Rejection(line_number, "", "empty line")

    try:
        record = json.loads(text)
    except json.JSONDecodeError as exc:
        return Rejection(
            line_number,
            _id_from_broken_line(text),
            f"invalid JSON: {exc.msg} (column {exc.colno})",
        )

    if not isinstance(record, dict):
        return Rejection(line_number, "", f"not a JSON object (got {type(record).__name__})")

    raw_id = record.get("application_id")
    app_id = clean_text(raw_id) if isinstance(raw_id, str) else ""

    problems = _required_problems(record)
    if problems:
        return Rejection(line_number, app_id, "; ".join(problems))

    return Application(
        line_number=line_number,
        application_id=app_id,
        raw=record,
        data_issues=_soft_issues(record),
    )


def load_applications(path: Path) -> LoadResult:
    """Read every line of `path`. Raises OSError only if the file itself can't be read."""
    result = LoadResult()
    for line_number, raw_bytes in _physical_lines(path):
        result.total_lines += 1
        outcome = validate_line(line_number, raw_bytes)
        if isinstance(outcome, Rejection):
            result.rejections.append(outcome)
        else:
            result.applications.append(outcome)
    return result

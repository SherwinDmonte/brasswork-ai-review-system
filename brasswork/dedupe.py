"""Duplicate application IDs and repeat applicants.

Two separate problems are handled here:

1. **The same application_id on more than one line.** The data dictionary says the
   ID is unique per submission, so a repeated ID is a data-entry duplicate, not a
   new submission. The first line is kept; later lines go to rejected.csv.
   (They can't go to superseded.csv: a row there needs a *different* replaced_by.)

2. **The same person applying more than once.** "Their latest submission replaces
   the earlier ones." Submissions are grouped into people, and within a group the
   one with the latest submitted_at is current; the rest go to superseded.csv.

Who counts as the same person
-----------------------------
Two submissions belong to the same person if ANY of these match (after
normalisation: case, spacing, zero-width characters, phone formatting):

* name + date of birth
* name + email
* name + phone

The name is part of every key on purpose: in the data, two siblings share one
family email address, and they are different applicants. Matches are chained
(A~B and B~C puts A, B, C together) with a small union-find.

"Latest" means the latest submitted_at, not the position in the file. Ties are
broken by the later line. A submission whose submitted_at can't be read is
treated as the oldest in its group; one without a time zone offset is read in
the makerspace's time zone. Either way the order is a guess, so the current
submission of that person gets a data issue saying so: the broken submission
itself may be superseded and never shown to a reviewer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from brasswork.loader import Application, Rejection
from brasswork.normalize import normalize_email, normalize_name, normalize_phone

_OLDEST = datetime.min.replace(tzinfo=timezone.utc)


@dataclass
class DedupeResult:
    current: list[Application] = field(default_factory=list)
    superseded: list[tuple[str, str]] = field(default_factory=list)  # (application_id, replaced_by)
    duplicates: list[Rejection] = field(default_factory=list)

    def superseded_rows(self) -> list[dict[str, str]]:
        return [{"application_id": old, "replaced_by": new} for old, new in self.superseded]


# --------------------------------------------------------------------------- step 1


def drop_duplicate_ids(applications: list[Application]) -> tuple[list[Application], list[Rejection]]:
    """Keep the first line for each application_id; reject later repeats."""
    first_seen: dict[str, Application] = {}
    kept: list[Application] = []
    rejected: list[Rejection] = []
    for app in applications:
        earlier = first_seen.get(app.application_id)
        if earlier is None:
            first_seen[app.application_id] = app
            kept.append(app)
            continue
        same = "exact copy" if app.raw == earlier.raw else "different content"
        rejected.append(
            Rejection(
                app.line_number,
                app.application_id,
                f"duplicate application_id ({same} of line {earlier.line_number})",
            )
        )
    return kept, rejected


def note_readable_copies(rejections: list[Rejection], applications: list[Application]) -> list[Rejection]:
    """Point rejected lines at a readable line with the same application_id, if any.

    In the provided data, line 156 is a truncated copy of line 132. Rejecting it is
    right, but without this note a reader of rejected.csv would think the
    application was lost.
    """
    first_line = {}
    for app in applications:
        first_line.setdefault(app.application_id, app.line_number)
    noted: list[Rejection] = []
    for rejection in rejections:
        line = first_line.get(rejection.application_id)
        if line is not None and line != rejection.line_number and "duplicate application_id" not in rejection.reason:
            rejection = Rejection(
                rejection.line_number,
                rejection.application_id,
                f"{rejection.reason}; a readable line with this application_id is kept (line {line})",
            )
        noted.append(rejection)
    return noted


# --------------------------------------------------------------------------- step 2


def identity_keys(app: Application) -> list[tuple[str, ...]]:
    """The keys under which two submissions are considered the same person."""
    applicant = app.applicant
    name = normalize_name(applicant.get("name"))
    if not name:
        return []
    keys: list[tuple[str, ...]] = []

    dob = applicant.get("date_of_birth")
    if isinstance(dob, str):
        try:
            keys.append(("name+dob", name, date.fromisoformat(dob.strip()).isoformat()))
        except ValueError:
            pass

    email = normalize_email(applicant.get("email"))
    if email:
        keys.append(("name+email", name, email))

    phone = normalize_phone(applicant.get("phone"))
    if phone:
        keys.append(("name+phone", name, phone))
    return keys


def _parse_submitted(app: Application) -> datetime | None:
    value = app.raw.get("submitted_at")
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.strip())
    except ValueError:
        return None


def submitted_time(app: Application, default_tz: ZoneInfo) -> datetime:
    """submitted_at as an aware datetime; unreadable -> oldest possible.

    A time without an offset is read in `default_tz` (the makerspace's zone).
    """
    parsed = _parse_submitted(app)
    if parsed is None:
        return _OLDEST
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=default_tz)
    return parsed


def order_warning(app: Application, default_tz: str) -> str | None:
    """Why this submission's place in the order is a guess, or None if it isn't."""
    parsed = _parse_submitted(app)
    if parsed is None:
        return (
            f"which submission is latest is uncertain: {app.application_id} has a missing "
            f"or unreadable submitted_at and was treated as the oldest"
        )
    if parsed.tzinfo is None:
        return (
            f"which submission is latest is uncertain: {app.application_id} has a "
            f"submitted_at without a time zone offset (read as {default_tz} time)"
        )
    return None


class _UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))

    def find(self, item: int) -> int:
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def union(self, a: int, b: int) -> None:
        root_a, root_b = self.find(a), self.find(b)
        if root_a != root_b:
            self.parent[max(root_a, root_b)] = min(root_a, root_b)


def group_people(applications: list[Application]) -> list[list[Application]]:
    """Group submissions by person. Groups and their members keep file order."""
    groups = _UnionFind(len(applications))
    owner_of_key: dict[tuple[str, ...], int] = {}
    for index, app in enumerate(applications):
        for key in identity_keys(app):
            if key in owner_of_key:
                groups.union(owner_of_key[key], index)
            else:
                owner_of_key[key] = index

    by_root: dict[int, list[Application]] = {}
    for index, app in enumerate(applications):
        by_root.setdefault(groups.find(index), []).append(app)
    return list(by_root.values())


def dedupe(applications: list[Application], default_tz: str) -> DedupeResult:
    """Remove duplicate IDs, then keep only each person's latest submission."""
    zone = ZoneInfo(default_tz)
    unique, duplicates = drop_duplicate_ids(applications)

    result = DedupeResult(duplicates=duplicates)
    for group in group_people(unique):
        latest = max(group, key=lambda app: (submitted_time(app, zone), app.line_number))
        older = sorted(
            (app for app in group if app is not latest),
            key=lambda app: (submitted_time(app, zone), app.line_number),
        )
        latest.supersedes = [app.application_id for app in older]
        if len(group) > 1:
            for member in group:
                warning = order_warning(member, default_tz)
                if warning and warning not in latest.data_issues:
                    latest.data_issues.append(warning)
        result.current.append(latest)
        result.superseded.extend((app.application_id, latest.application_id) for app in older)

    result.current.sort(key=lambda app: app.line_number)
    order = {app.application_id: app.line_number for app in unique}
    result.superseded.sort(key=lambda pair: order[pair[0]])
    return result


# --------------------------------------------------------------------------- linked applicants


def shared_contacts(current: list[Application]) -> dict[str, list[str]]:
    """Notes for current applications that share an email or phone with another person.

    After dedupe these are different people (e.g. siblings using a parent's email).
    That is legitimate, but a reviewer should see the applications together.
    """
    owners: dict[tuple[str, str], list[str]] = {}
    for app in current:
        for kind, key in (("email", normalize_email(app.applicant.get("email"))),
                          ("phone", normalize_phone(app.applicant.get("phone")))):
            if key:
                owners.setdefault((kind, key), []).append(app.application_id)

    notes: dict[str, list[str]] = {}
    for (kind, _), ids in owners.items():
        if len(ids) < 2:
            continue
        for app_id in ids:
            others = [other for other in ids if other != app_id]
            notes.setdefault(app_id, []).append(
                f"Shares an {kind} address with {', '.join(others)} (a different applicant). Related applications?"
                if kind == "email" else
                f"Shares a phone number with {', '.join(others)} (a different applicant). Related applications?"
            )
    return notes

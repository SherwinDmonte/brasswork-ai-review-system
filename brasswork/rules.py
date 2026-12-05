"""Rule checks, done in code (never by the model): area_open, age, induction, availability.

For each area a person asked for, the checks are run in that order. An area that
is closed or unknown gets only its area_open row (problem statement, "Output
formats"). Every result is "pass", "fail" or "unclear":

* pass    - the rule is met.
* fail    - the data clearly shows the rule is not met.
* unclear - the data is missing, unreadable or contradictory, so a person must
            look. The tool never guesses in the applicant's favour or against it.

Everything is judged on the reference date (as_of in areas.json), not today.
The `detail` column explains each result in words a reviewer can check.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from brasswork.areas import Area, AreasConfig
from brasswork.loader import Application
from brasswork.normalize import clean_text
from brasswork.timeutil import WeeklyRange, best_overlap, load_zone, make_range

MIN_OVERLAP_MINUTES = 60
INDUCTION_VALID_MONTHS = 12


@dataclass(frozen=True)
class RuleResult:
    application_id: str
    area_id: str
    check: str
    result: str  # pass | fail | unclear
    detail: str

    def as_row(self) -> dict[str, str]:
        return {
            "application_id": self.application_id,
            "area_id": self.area_id,
            "check": self.check,
            "result": self.result,
            "detail": self.detail,
        }


# --------------------------------------------------------------------------- helpers


def _parse_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def age_on(birth: date, day: date) -> int:
    """Whole years between `birth` and `day`."""
    return day.year - birth.year - ((day.month, day.day) < (birth.month, birth.day))


def add_months(start: date, months: int) -> date:
    """Same day `months` later; a day that doesn't exist (29 Feb) becomes the month's last day."""
    month_index = start.month - 1 + months
    year, month = start.year + month_index // 12, month_index % 12 + 1
    for day in (start.day, 30, 29, 28):
        try:
            return date(year, month, min(start.day, day))
        except ValueError:
            continue
    raise ValueError(f"cannot add {months} months to {start}")  # unreachable


def requested_area_ids(app: Application) -> list[str]:
    """Requested area IDs as text, trimmed, without repeats, in the order given."""
    seen: list[str] = []
    for value in app.raw.get("requested_areas") or []:
        text = clean_text(value)
        if text and text not in seen:
            seen.append(text)
    return seen


def resolve_area(requested: str, areas: dict[str, Area]) -> Area | None:
    """Exact area_id match first, then a case-insensitive one ('wood' -> WOOD)."""
    if requested in areas:
        return areas[requested]
    folded = {area_id.casefold(): area for area_id, area in areas.items()}
    return folded.get(requested.casefold())


# --------------------------------------------------------------------------- checks


def check_area_open(requested: str, area: Area | None) -> tuple[str, str]:
    if area is None:
        return "fail", f"unknown area '{requested}': not listed in areas.json"
    case_note = f" (requested as '{requested}')" if requested != area.area_id else ""
    if area.status is None:
        return "unclear", f"{area.name} has no status in areas.json{case_note}"
    if not area.is_open:
        parts = [f"{area.name} is {area.status}"]
        if area.closed_until:
            parts.append(f"until {area.closed_until}")
        detail = " ".join(parts) + "; only open areas take new people"
        if area.note:
            detail += f". Note: {area.note}"
        return "fail", detail + case_note
    return "pass", f"{area.name} is open{case_note}"


def check_age(app: Application, area: Area, as_of: date) -> tuple[str, str]:
    applicant = app.applicant
    birth = _parse_date(applicant.get("date_of_birth"))
    stated = applicant.get("stated_age")
    stated = stated if isinstance(stated, int) and not isinstance(stated, bool) else None

    if birth is None:
        extra = f"; stated age {stated} cannot be verified" if stated is not None else ""
        return "unclear", f"date of birth missing or unreadable{extra}"
    if birth > as_of:
        return "unclear", f"date of birth {birth.isoformat()} is after {as_of.isoformat()}"

    age = age_on(birth, as_of)
    if age > 120:
        return "unclear", f"date of birth {birth.isoformat()} gives an implausible age of {age}"

    if stated is not None and stated != age:
        # A birthday between submitting and as_of is not a contradiction.
        submitted = app.raw.get("submitted_at")
        try:
            at_submission = age_on(birth, datetime.fromisoformat(submitted).date())
        except (TypeError, ValueError):
            at_submission = None
        if stated != at_submission:
            return (
                "unclear",
                f"stated age {stated} does not match date of birth {birth.isoformat()} "
                f"(age {age} on {as_of.isoformat()})",
            )

    if area.min_age is None:
        return "unclear", f"age {age}, but {area.name} has no min_age in areas.json"
    if age < area.min_age:
        return "fail", f"age {age} is under the minimum age of {area.min_age} for {area.name}"

    if area.guardian_below is not None and age < area.guardian_below:
        guardian = app.raw.get("guardian")
        if isinstance(guardian, dict) and clean_text(guardian.get("name")):
            return (
                "pass",
                f"age {age} (minimum {area.min_age}); under {area.guardian_below} "
                f"and a guardian is named",
            )
        return (
            "fail",
            f"age {age} is under {area.guardian_below}, so a named guardian is needed, "
            f"but none is given",
        )
    return "pass", f"age {age} (minimum {area.min_age})"


def check_induction(app: Application, area: Area, as_of: date) -> tuple[str, str]:
    """pass = a valid induction for this area is already on record."""
    if area.induction is None:
        return "unclear", f"{area.name} has no induction listed in areas.json"
    needed = area.induction

    records = app.raw.get("inductions")
    records = records if isinstance(records, list) else []
    matching = [
        r for r in records
        if isinstance(r, dict) and clean_text(r.get("induction")).casefold() == needed.casefold()
    ]
    if not matching:
        return "fail", f"no {needed} induction on record"

    valid, expired, future, unreadable = [], [], [], 0
    for record in matching:
        done = _parse_date(record.get("completed_on"))
        if done is None:
            unreadable += 1
            continue
        expires = add_months(done, INDUCTION_VALID_MONTHS)
        if done > as_of:
            future.append(done)
        elif as_of < expires:
            valid.append((done, expires))
        else:
            expired.append((done, expires))

    if valid:
        done, expires = max(valid)
        return "pass", f"{needed} completed {done.isoformat()}, valid until {expires.isoformat()}"
    if unreadable or future:
        reasons = []
        if unreadable:
            reasons.append(f"{unreadable} {needed} record(s) with an unreadable completed_on date")
        if future:
            reasons.append(
                f"{needed} dated {max(future).isoformat()}, after {as_of.isoformat()}"
            )
        return "unclear", "; ".join(reasons)
    done, expires = max(expired)
    return (
        "fail",
        f"{needed} completed {done.isoformat()} expired on {expires.isoformat()} "
        f"({INDUCTION_VALID_MONTHS}-month validity)",
    )


def check_availability(app: Application, area: Area, cfg: AreasConfig) -> tuple[str, str]:
    availability = app.raw.get("availability")
    availability = availability if isinstance(availability, dict) else {}
    notes = clean_text(availability.get("notes"))
    notes_part = f"; notes say: \"{notes}\"" if notes else ""

    raw_windows = availability.get("windows")
    raw_windows = raw_windows if isinstance(raw_windows, list) else []
    windows: list[WeeklyRange] = []
    unreadable = 0
    for item in raw_windows:
        built = make_range(item.get("day"), item.get("from"), item.get("to")) if isinstance(item, dict) else None
        if built is None:
            unreadable += 1
        else:
            windows.append(built)

    if not windows:
        what = "no readable availability windows" if raw_windows else "no availability windows given"
        return "unclear", what + notes_part

    zone_name = availability.get("timezone")
    zone = load_zone(zone_name)
    if zone is None:
        what = "no time zone given" if not clean_text(zone_name) else f"unknown time zone '{zone_name}'"
        return "unclear", f"{what} for the availability windows, so they can't be compared{notes_part}"

    slot_zone = load_zone(cfg.slot_timezone)
    slots = [s for s in (make_range(x.day, x.start, x.end) for x in area.open_slots) if s]
    if not slots or slot_zone is None:
        return "unclear", f"{area.name} has no readable open slots in areas.json"

    best = best_overlap(windows, zone, slots, slot_zone, cfg.as_of)
    if best.minutes >= MIN_OVERLAP_MINUTES:
        return (
            "pass",
            f"{best.window.label()} ({zone.key}) overlaps open slot {best.slot.label()} "
            f"({slot_zone.key}) by {best.minutes} min",
        )

    slot_list = ", ".join(s.label() for s in slots)
    if best.minutes > 0:
        detail = (
            f"best overlap is {best.minutes} min ({best.window.label()} {zone.key} with "
            f"{best.slot.label()} {slot_zone.key}); at least {MIN_OVERLAP_MINUTES} min needed"
        )
    else:
        detail = f"no window overlaps an open slot ({slot_list}, {slot_zone.key})"
    if unreadable:
        # An unreadable window might have matched, so this can't be a clear fail.
        return "unclear", f"{detail}; {unreadable} window(s) could not be read{notes_part}"
    return "fail", detail + notes_part


# --------------------------------------------------------------------------- entry point


def check_application(app: Application, cfg: AreasConfig) -> list[RuleResult]:
    """All rule results for one application, area by area, in the fixed check order."""
    results: list[RuleResult] = []

    def add(area_id: str, check: str, outcome: tuple[str, str]) -> None:
        results.append(RuleResult(app.application_id, area_id, check, outcome[0], outcome[1]))

    checked: set[str] = set()
    for requested in requested_area_ids(app):
        area = resolve_area(requested, cfg.areas)
        area_id = area.area_id if area else requested
        if area_id in checked:
            continue  # "wood" and "WOOD" are the same area: one set of rows
        checked.add(area_id)
        open_result = check_area_open(requested, area)
        add(area_id, "area_open", open_result)
        if area is None or not area.is_open:
            continue  # closed or unknown: only the area_open row
        add(area_id, "age", check_age(app, area, cfg.as_of))
        add(area_id, "induction", check_induction(app, area, cfg.as_of))
        add(area_id, "availability", check_availability(app, area, cfg))
    return results


def check_all(applications: list[Application], cfg: AreasConfig) -> list[RuleResult]:
    results: list[RuleResult] = []
    for app in applications:
        results.extend(check_application(app, cfg))
    return results


def summarize(results: list[RuleResult]) -> dict[str, Any]:
    """Counts by result, for the run summary."""
    counts = {"pass": 0, "fail": 0, "unclear": 0}
    for result in results:
        counts[result.result] = counts.get(result.result, 0) + 1
    return counts

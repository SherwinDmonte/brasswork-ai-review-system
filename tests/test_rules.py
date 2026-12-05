"""Tests for the rule checks: area open, age and guardian, induction validity, availability."""

from datetime import date

import pytest

from brasswork.areas import Area, AreasConfig, Slot
from brasswork.loader import Application
from brasswork.rules import (
    add_months,
    age_on,
    check_age,
    check_application,
    check_availability,
    check_induction,
)

AS_OF = date(2026, 12, 1)

WOOD = Area("WOOD", "Woodshop", "open", 16, 18, "IND-WOOD",
            (Slot("Tue", "18:00", "21:00"), Slot("Sat", "10:00", "16:00")))
ELEC = Area("ELEC", "Electronics bench", "open", 12, 16, "IND-ELEC",
            (Slot("Mon", "17:00", "20:00"),))
METAL = Area("METAL", "Metal shop", "open", 18, 18, "IND-METAL", (Slot("Fri", "18:00", "21:00"),))
LASER = Area("LASER", "Laser cutter", "closed", 16, 18, "IND-LASER", (Slot("Fri", "17:00", "20:00"),),
             closed_until="2027-02-15", note="Closed for renovation.")
CFG = AreasConfig(AS_OF, "Asia/Kolkata", {a.area_id: a for a in (WOOD, ELEC, METAL, LASER)})


def make_app(dob="1990-01-01", stated_age=None, guardian=None, areas=("WOOD",), inductions=(),
             tz="Asia/Kolkata", windows=(("Sat", "10:00", "13:00"),), notes="",
             submitted="2026-11-20T10:00:00+05:30") -> Application:
    applicant = {"name": "Test", "email": "t@example.com", "phone": "7000000000", "date_of_birth": dob}
    if stated_age is not None:
        applicant["stated_age"] = stated_age
    raw = {
        "application_id": "APP-1",
        "submitted_at": submitted,
        "applicant": applicant,
        "guardian": guardian,
        "requested_areas": list(areas),
        "availability": {
            "timezone": tz,
            "windows": [{"day": d, "from": f, "to": t} for d, f, t in windows],
            "notes": notes,
        },
        "inductions": [{"induction": i, "completed_on": d} for i, d in inductions],
    }
    return Application(line_number=1, application_id="APP-1", raw=raw)


def birth_for_age(age: int) -> str:
    """A date of birth giving exactly `age` on AS_OF (birthday a month before)."""
    return date(AS_OF.year - age, 11, 1).isoformat()


# --------------------------------------------------------------------------- helpers


def test_age_on_birthday_boundary() -> None:
    assert age_on(date(2010, 12, 1), AS_OF) == 16
    assert age_on(date(2010, 12, 2), AS_OF) == 15


def test_add_months() -> None:
    assert add_months(date(2025, 11, 28), 12) == date(2026, 11, 28)
    assert add_months(date(2024, 2, 29), 12) == date(2025, 2, 28)
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)


# --------------------------------------------------------------------------- area_open / structure


def test_open_area_gets_four_rows_in_order() -> None:
    rows = check_application(make_app(), CFG)
    assert [(r.area_id, r.check) for r in rows] == [
        ("WOOD", "area_open"), ("WOOD", "age"), ("WOOD", "induction"), ("WOOD", "availability"),
    ]


def test_closed_and_unknown_areas_get_only_area_open() -> None:
    rows = check_application(make_app(areas=("LASER", "ROBOTICS", "ELEC")), CFG)
    by_area = {}
    for r in rows:
        by_area.setdefault(r.area_id, []).append((r.check, r.result))
    assert by_area["LASER"] == [("area_open", "fail")]
    assert by_area["ROBOTICS"] == [("area_open", "fail")]
    assert len(by_area["ELEC"]) == 4
    laser = next(r for r in rows if r.area_id == "LASER")
    assert "2027-02-15" in laser.detail and "renovation" in laser.detail
    assert "unknown area" in next(r for r in rows if r.area_id == "ROBOTICS").detail


def test_area_without_status_is_unclear_and_not_checked_further() -> None:
    odd = Area("ODD", "Odd", None, 12, 16, "IND-ODD", ())
    cfg = AreasConfig(AS_OF, "Asia/Kolkata", {"ODD": odd})
    rows = check_application(make_app(areas=("ODD",)), cfg)
    assert [(r.check, r.result) for r in rows] == [("area_open", "unclear")]


def test_area_id_matched_case_insensitively_and_repeats_ignored() -> None:
    rows = check_application(make_app(areas=("wood", "WOOD", " wood ")), CFG)
    assert [(r.area_id, r.check) for r in rows] == [
        ("WOOD", "area_open"), ("WOOD", "age"), ("WOOD", "induction"), ("WOOD", "availability"),
    ]
    assert rows[0].result == "pass" and "requested as 'wood'" in rows[0].detail


# --------------------------------------------------------------------------- age


@pytest.mark.parametrize(
    "area, age, guardian, expected",
    [
        (WOOD, 15, {"name": "Parent"}, "fail"),  # under min_age, guardian irrelevant
        (WOOD, 16, None, "fail"),  # == min_age but under guardian_below, no guardian
        (WOOD, 16, {"name": "Parent"}, "pass"),  # == min_age with guardian
        (WOOD, 17, {"name": "  "}, "fail"),  # blank guardian name doesn't count
        (WOOD, 18, None, "pass"),  # == guardian_below: no guardian needed
        (ELEC, 12, {"name": "Parent"}, "pass"),
        (ELEC, 11, {"name": "Parent"}, "fail"),
        (METAL, 17, {"name": "Parent"}, "fail"),  # METAL: min 18, no guardian route
        (METAL, 18, None, "pass"),
    ],
)
def test_age_rules(area, age, guardian, expected) -> None:
    result, detail = check_age(make_app(dob=birth_for_age(age), guardian=guardian), area, AS_OF)
    assert result == expected, detail


def test_stated_age_conflict_is_unclear() -> None:
    result, detail = check_age(make_app(dob="2011-04-07", stated_age=19), WOOD, AS_OF)
    assert result == "unclear" and "stated age 19" in detail


def test_stated_age_true_at_submission_is_accepted() -> None:
    # Turned 31 on 25 Nov, after submitting on 20 Nov when they were 30.
    app = make_app(dob="1995-11-25", stated_age=30, submitted="2026-11-20T10:00:00+05:30")
    assert check_age(app, WOOD, AS_OF)[0] == "pass"


@pytest.mark.parametrize("dob", ["", "01/02/1990", None, "2027-01-01", "1850-01-01"])
def test_unusable_birth_date_is_unclear(dob) -> None:
    assert check_age(make_app(dob=dob), WOOD, AS_OF)[0] == "unclear"


# --------------------------------------------------------------------------- induction


def test_no_induction_is_fail() -> None:
    result, detail = check_induction(make_app(), WOOD, AS_OF)
    assert result == "fail" and "no IND-WOOD" in detail


def test_other_areas_induction_does_not_count() -> None:
    assert check_induction(make_app(inductions=[("IND-ELEC", "2026-06-01")]), WOOD, AS_OF)[0] == "fail"


def test_valid_induction_passes() -> None:
    result, detail = check_induction(make_app(inductions=[("IND-WOOD", "2025-12-10")]), WOOD, AS_OF)
    assert result == "pass" and "valid until 2026-12-10" in detail


def test_induction_expired_before_as_of() -> None:
    result, detail = check_induction(make_app(inductions=[("IND-WOOD", "2025-11-28")]), WOOD, AS_OF)
    assert result == "fail" and "expired on 2026-11-28" in detail


def test_induction_expiring_on_as_of_is_expired() -> None:
    assert check_induction(make_app(inductions=[("IND-WOOD", "2025-12-01")]), WOOD, AS_OF)[0] == "fail"
    assert check_induction(make_app(inductions=[("IND-WOOD", "2025-12-02")]), WOOD, AS_OF)[0] == "pass"


def test_latest_of_several_inductions_is_used() -> None:
    app = make_app(inductions=[("IND-WOOD", "2024-01-01"), ("IND-WOOD", "2026-05-01")])
    assert check_induction(app, WOOD, AS_OF)[0] == "pass"


def test_future_or_unreadable_induction_date_is_unclear() -> None:
    assert check_induction(make_app(inductions=[("IND-WOOD", "2027-01-01")]), WOOD, AS_OF)[0] == "unclear"
    assert check_induction(make_app(inductions=[("IND-WOOD", "last year")]), WOOD, AS_OF)[0] == "unclear"


# --------------------------------------------------------------------------- availability


def test_availability_pass_reports_overlap() -> None:
    result, detail = check_availability(make_app(), WOOD, CFG)
    assert result == "pass" and "180 min" in detail


def test_availability_converts_time_zone() -> None:
    app = make_app(tz="Europe/London", windows=[("Sat", "05:00", "07:00")])
    assert check_availability(app, WOOD, CFG)[0] == "pass"
    # Read naively as Kolkata time, 05:00-07:00 would not overlap at all.
    naive = make_app(tz="Asia/Kolkata", windows=[("Sat", "05:00", "07:00")])
    assert check_availability(naive, WOOD, CFG)[0] == "fail"


def test_availability_short_overlap_fails_with_best_overlap() -> None:
    result, detail = check_availability(make_app(windows=[("Sat", "15:15", "18:00")]), WOOD, CFG)
    assert result == "fail" and "45 min" in detail


def test_availability_exactly_60_minutes_passes() -> None:
    assert check_availability(make_app(windows=[("Sat", "15:00", "18:00")]), WOOD, CFG)[0] == "pass"


@pytest.mark.parametrize("tz", [None, "", "Mars/Olympus"])
def test_missing_or_unknown_time_zone_is_unclear(tz) -> None:
    assert check_availability(make_app(tz=tz), WOOD, CFG)[0] == "unclear"


def test_no_windows_is_unclear_and_quotes_notes() -> None:
    result, detail = check_availability(make_app(windows=(), notes="weekday evenings"), WOOD, CFG)
    assert result == "unclear" and "weekday evenings" in detail


def test_unreadable_window_makes_a_miss_unclear() -> None:
    app = make_app(windows=[("Mon", "09:00", "10:00"), ("Sat", "late", "later")])
    assert check_availability(app, WOOD, CFG)[0] == "unclear"


def test_unreadable_window_ignored_when_another_passes() -> None:
    app = make_app(windows=[("Sat", "10:00", "13:00"), ("Sat", "late", "later")])
    assert check_availability(app, WOOD, CFG)[0] == "pass"

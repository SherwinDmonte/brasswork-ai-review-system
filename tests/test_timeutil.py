"""Tests for time zones, windows crossing midnight and availability overlap."""

from datetime import date

import pytest

from brasswork.timeutil import (
    WeeklyRange,
    best_overlap,
    load_zone,
    make_range,
    parse_hhmm,
    week_start,
)

KOLKATA = load_zone("Asia/Kolkata")
LONDON = load_zone("Europe/London")
AS_OF = date(2026, 12, 1)  # a Tuesday; London is on GMT (UTC+0)
SUMMER = date(2026, 7, 1)  # London on BST (UTC+1)


def overlap(window: tuple, window_zone, slot: tuple, reference=AS_OF) -> int:
    return best_overlap([make_range(*window)], window_zone, [make_range(*slot)], KOLKATA, reference).minutes


@pytest.mark.parametrize("text, minutes", [("00:00", 0), ("09:30", 570), ("23:59", 1439), ("24:00", 1440), ("7:05", 425)])
def test_parse_hhmm_valid(text, minutes) -> None:
    assert parse_hhmm(text) == minutes


@pytest.mark.parametrize("text", ["24:30", "12:60", "noon", "", None, 900, "12-00"])
def test_parse_hhmm_invalid(text) -> None:
    assert parse_hhmm(text) is None


def test_make_range_rejects_bad_parts() -> None:
    assert make_range("Funday", "10:00", "12:00") is None
    assert make_range("Mon", "10:00", "10:00") is None  # zero length
    assert make_range("Mon", "xx", "12:00") is None


def test_midnight_end_crosses_into_next_day() -> None:
    window = make_range("Wed", "21:00", "00:00")
    assert window.duration == 180
    assert window.label() == "Wed 21:00-00:00"


def test_load_zone() -> None:
    assert load_zone("Asia/Dubai") is not None
    assert load_zone("Not/AZone") is None
    assert load_zone(None) is None
    assert load_zone("") is None


def test_week_start_is_monday() -> None:
    assert week_start(AS_OF) == date(2026, 11, 30)


def test_same_zone_overlap() -> None:
    assert overlap(("Sat", "10:00", "13:00"), KOLKATA, ("Sat", "10:00", "14:00")) == 180


def test_exactly_60_and_59_minutes() -> None:
    assert overlap(("Sat", "09:00", "11:00"), KOLKATA, ("Sat", "10:00", "14:00")) == 60
    assert overlap(("Sat", "09:00", "10:59"), KOLKATA, ("Sat", "10:00", "14:00")) == 59


def test_touching_ranges_do_not_overlap() -> None:
    assert overlap(("Sat", "08:00", "10:00"), KOLKATA, ("Sat", "10:00", "14:00")) == 0


def test_london_in_winter_is_five_and_a_half_hours_behind() -> None:
    # Sat 05:00-07:00 London = Sat 10:30-12:30 Kolkata
    assert overlap(("Sat", "05:00", "07:00"), LONDON, ("Sat", "10:00", "14:00")) == 120


def test_london_in_summer_uses_bst() -> None:
    # In July, Sat 05:00-07:00 London = Sat 09:30-11:30 Kolkata -> 90 min with 10:00-14:00
    assert overlap(("Sat", "05:00", "07:00"), LONDON, ("Sat", "10:00", "14:00"), SUMMER) == 90


def test_dubai_and_singapore() -> None:
    dubai, singapore = load_zone("Asia/Dubai"), load_zone("Asia/Singapore")
    # Mon 16:00-18:00 Dubai = 17:30-19:30 Kolkata
    assert overlap(("Mon", "16:00", "18:00"), dubai, ("Mon", "17:00", "20:00")) == 120
    # Wed 21:00-00:00 Singapore = 18:30-21:30 Kolkata
    assert overlap(("Wed", "21:00", "00:00"), singapore, ("Wed", "18:00", "21:00")) == 150


def test_day_changes_during_conversion() -> None:
    # Sun 23:00 London -> Mon 04:30 Kolkata (crosses the week boundary)
    assert overlap(("Sun", "23:00", "23:59"), LONDON, ("Mon", "04:00", "06:00")) == 59
    assert overlap(("Sun", "22:30", "23:59"), LONDON, ("Mon", "04:00", "06:00")) == 89
    # Sun 19:00-21:00 London = Mon 00:30-02:30 Kolkata: fully inside a Mon 00:00-03:00 slot.
    assert overlap(("Sun", "19:00", "21:00"), LONDON, ("Mon", "00:00", "03:00")) == 120
    # Sun 18:00-20:00 London = Sun 23:30-Mon 01:30 Kolkata: only the Monday part overlaps.
    assert overlap(("Sun", "18:00", "20:00"), LONDON, ("Mon", "00:00", "03:00")) == 90


def test_overnight_slot_and_window() -> None:
    assert overlap(("Fri", "23:00", "02:00"), KOLKATA, ("Sat", "00:00", "01:30")) == 90


def test_best_overlap_picks_largest_pair() -> None:
    windows = [make_range("Mon", "17:00", "18:00"), make_range("Sat", "10:00", "13:00")]
    slots = [make_range("Mon", "17:00", "20:00"), make_range("Sat", "10:00", "16:00")]
    best = best_overlap(windows, KOLKATA, slots, KOLKATA, AS_OF)
    assert best.minutes == 180
    assert best.window == WeeklyRange("Sat", 600, 780)

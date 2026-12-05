"""Availability window / open slot conversion and overlap in minutes.

Windows and open slots are weekly ("Sat 10:00-13:00") and each is written in its
own time zone. To compare them they are placed on real calendar dates in the
week of the reference date (as_of) and converted to UTC. Using real dates makes
daylight-saving time correct (London is UTC+0 in December, UTC+1 in summer).

A time range whose end is not after its start crosses midnight: "21:00-00:00"
runs until midnight, "22:00-02:00" runs into the next morning.

Because both sides repeat every week, an applicant's window near the start or
end of the week may meet a slot in the neighbouring week (Sunday night in London
is Monday morning in Kolkata). The slots are therefore laid out over three
consecutive weeks and the applicant's windows over the middle one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from brasswork.config import WEEKDAYS

_HHMM = re.compile(r"^(\d{1,2}):(\d{2})$")


def parse_hhmm(value: object) -> int | None:
    """'HH:MM' -> minutes after midnight (00:00-24:00), or None if unreadable."""
    if not isinstance(value, str):
        return None
    match = _HHMM.match(value.strip())
    if not match:
        return None
    hours, minutes = int(match.group(1)), int(match.group(2))
    if minutes > 59 or hours > 24 or (hours == 24 and minutes != 0):
        return None
    return hours * 60 + minutes


def load_zone(name: object) -> ZoneInfo | None:
    """IANA zone name -> ZoneInfo, or None if missing or unknown."""
    if not isinstance(name, str) or not name.strip():
        return None
    try:
        return ZoneInfo(name.strip())
    except (ZoneInfoNotFoundError, ValueError):
        return None


def week_start(day: date) -> date:
    """The Monday of the week containing `day`."""
    return day - timedelta(days=day.weekday())


@dataclass(frozen=True)
class WeeklyRange:
    """One weekly time range, e.g. Sat 10:00-13:00, in a given zone."""

    day: str
    start: int  # minutes after midnight
    end: int  # minutes after midnight; <= start means "crosses midnight"

    @property
    def duration(self) -> int:
        return self.end - self.start if self.end > self.start else self.end + 1440 - self.start

    def label(self) -> str:
        def fmt(minutes: int) -> str:
            return f"{minutes // 60 % 24:02d}:{minutes % 60:02d}"

        return f"{self.day} {fmt(self.start)}-{fmt(self.end)}"

    def to_utc(self, zone: ZoneInfo, monday: date) -> tuple[datetime, datetime]:
        """The concrete UTC interval of this range in the week starting `monday`."""
        day = monday + timedelta(days=WEEKDAYS.index(self.day))
        # Work in wall-clock time first, then attach the zone, so each end gets
        # the UTC offset that applies at that moment (correct across DST).
        start = datetime(day.year, day.month, day.day) + timedelta(minutes=self.start)
        end = start + timedelta(minutes=self.duration)
        return (
            start.replace(tzinfo=zone).astimezone(timezone.utc),
            end.replace(tzinfo=zone).astimezone(timezone.utc),
        )


def make_range(day: object, start: object, end: object) -> WeeklyRange | None:
    """Build a WeeklyRange from raw values, or None if any part is unreadable."""
    start_min, end_min = parse_hhmm(start), parse_hhmm(end)
    if day not in WEEKDAYS or start_min is None or end_min is None or start_min == end_min:
        return None
    return WeeklyRange(day=day, start=start_min, end=end_min)


def overlap_minutes(a: tuple[datetime, datetime], b: tuple[datetime, datetime]) -> int:
    """Length of the overlap of two intervals, in whole minutes (0 if none)."""
    start, end = max(a[0], b[0]), min(a[1], b[1])
    return max(0, int((end - start).total_seconds() // 60))


@dataclass(frozen=True)
class BestOverlap:
    minutes: int
    window: WeeklyRange | None
    slot: WeeklyRange | None


def best_overlap(
    windows: list[WeeklyRange],
    window_zone: ZoneInfo,
    slots: list[WeeklyRange],
    slot_zone: ZoneInfo,
    reference: date,
) -> BestOverlap:
    """The largest overlap between any applicant window and any open slot."""
    monday = week_start(reference)
    best = BestOverlap(0, None, None)
    for window in windows:
        window_utc = window.to_utc(window_zone, monday)
        for slot in slots:
            for week in (-1, 0, 1):
                slot_utc = slot.to_utc(slot_zone, monday + timedelta(weeks=week))
                minutes = overlap_minutes(window_utc, slot_utc)
                if minutes > best.minutes:
                    best = BestOverlap(minutes, window, slot)
    return best

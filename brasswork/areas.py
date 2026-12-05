"""Load and validate areas.json.

A broken areas file stops the run with a clear message (every rule check depends
on it). A single malformed area entry does not: it is skipped or its bad fields
are left as None, with a warning, and the rule checks report "unclear".
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from brasswork.config import DEFAULT_AS_OF, DEFAULT_SLOT_TIMEZONE, WEEKDAYS


class AreasError(Exception):
    """areas.json cannot be used at all."""


@dataclass(frozen=True)
class Slot:
    day: str  # "Mon" .. "Sun"
    start: str  # "HH:MM"
    end: str  # "HH:MM"


@dataclass(frozen=True)
class Area:
    area_id: str
    name: str
    status: str | None
    min_age: int | None
    guardian_below: int | None
    induction: str | None
    open_slots: tuple[Slot, ...]
    capacity: int | None = None
    closed_until: str | None = None
    note: str | None = None

    @property
    def is_open(self) -> bool:
        return self.status == "open"


@dataclass
class AreasConfig:
    as_of: date
    slot_timezone: str
    areas: dict[str, Area]
    warnings: list[str] = field(default_factory=list)


def _optional_int(entry: dict, key: str, area_id: str, warnings: list[str]) -> int | None:
    value = entry.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        warnings.append(f"area {area_id}: {key} is not a whole number ({value!r}); ignored")
        return None
    return value


def _parse_slots(raw: object, area_id: str, warnings: list[str]) -> tuple[Slot, ...]:
    if not isinstance(raw, list):
        warnings.append(f"area {area_id}: open_slots is not a list; no slots used")
        return ()
    slots = []
    for item in raw:
        if (
            isinstance(item, (list, tuple))
            and len(item) == 3
            and all(isinstance(part, str) for part in item)
            and item[0] in WEEKDAYS
        ):
            slots.append(Slot(day=item[0], start=item[1], end=item[2]))
        else:
            warnings.append(f"area {area_id}: open slot {item!r} is not [day, from, to]; skipped")
    return tuple(slots)


def _parse_area(entry: dict, warnings: list[str]) -> Area | None:
    area_id = entry.get("area_id")
    if not isinstance(area_id, str) or not area_id.strip():
        warnings.append(f"area entry without a usable area_id skipped: {entry!r:.80}")
        return None
    area_id = area_id.strip()
    status = entry.get("status")
    induction = entry.get("induction")
    return Area(
        area_id=area_id,
        name=entry.get("name") if isinstance(entry.get("name"), str) else area_id,
        status=status if isinstance(status, str) else None,
        min_age=_optional_int(entry, "min_age", area_id, warnings),
        guardian_below=_optional_int(entry, "guardian_below", area_id, warnings),
        induction=induction if isinstance(induction, str) and induction.strip() else None,
        open_slots=_parse_slots(entry.get("open_slots", []), area_id, warnings),
        capacity=_optional_int(entry, "capacity", area_id, warnings),
        closed_until=entry.get("closed_until") if isinstance(entry.get("closed_until"), str) else None,
        note=entry.get("note") if isinstance(entry.get("note"), str) else None,
    )


def load_areas(path: Path) -> AreasConfig:
    """Read areas.json. Raises AreasError if the file cannot be used at all."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise AreasError(f"areas file not found: {path}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise AreasError(f"cannot read {path}: {exc}") from None

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AreasError(f"{path} is not valid JSON: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("areas"), list):
        raise AreasError(f"{path} must be an object with an 'areas' list")

    warnings: list[str] = []

    as_of = DEFAULT_AS_OF
    if "as_of" in data:
        try:
            as_of = date.fromisoformat(str(data["as_of"]))
        except ValueError:
            raise AreasError(f"{path}: as_of is not a YYYY-MM-DD date: {data['as_of']!r}") from None
    else:
        warnings.append(f"areas file has no as_of date; using {DEFAULT_AS_OF.isoformat()}")

    slot_timezone = data.get("slot_timezone")
    if not slot_timezone:
        slot_timezone = DEFAULT_SLOT_TIMEZONE
        warnings.append(f"areas file has no slot_timezone; using {DEFAULT_SLOT_TIMEZONE}")
    try:
        ZoneInfo(str(slot_timezone))
    except (ZoneInfoNotFoundError, ValueError):
        raise AreasError(f"{path}: unknown slot_timezone {slot_timezone!r}") from None

    areas: dict[str, Area] = {}
    for entry in data["areas"]:
        if not isinstance(entry, dict):
            warnings.append(f"area entry is not an object; skipped: {entry!r:.80}")
            continue
        area = _parse_area(entry, warnings)
        if area is None:
            continue
        if area.area_id in areas:
            warnings.append(f"area {area.area_id} listed twice; the first entry is used")
            continue
        areas[area.area_id] = area

    return AreasConfig(as_of=as_of, slot_timezone=str(slot_timezone), areas=areas, warnings=warnings)

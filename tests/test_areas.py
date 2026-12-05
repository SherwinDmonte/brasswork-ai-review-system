"""Tests for reading areas.json: valid areas, damaged entries and their warnings."""

import json
from datetime import date
from pathlib import Path

import pytest

from brasswork.areas import AreasError, load_areas

DATA_AREAS = Path(__file__).resolve().parent.parent / "data" / "areas.json"


def write(tmp_path: Path, payload: object) -> Path:
    path = tmp_path / "areas.json"
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
    return path


def test_provided_areas_file_loads() -> None:
    cfg = load_areas(DATA_AREAS)
    assert cfg.as_of == date(2026, 12, 1)
    assert cfg.slot_timezone == "Asia/Kolkata"
    assert set(cfg.areas) == {"WOOD", "ELEC", "PRINT3D", "LASER", "TEXT", "METAL"}
    assert cfg.areas["WOOD"].is_open
    assert not cfg.areas["LASER"].is_open
    assert cfg.areas["LASER"].closed_until == "2027-02-15"
    assert cfg.areas["METAL"].min_age == 18
    assert cfg.areas["ELEC"].open_slots[0].day == "Mon"
    assert cfg.warnings == []


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(AreasError, match="not found"):
        load_areas(tmp_path / "areas.json")


def test_invalid_json_raises(tmp_path: Path) -> None:
    with pytest.raises(AreasError, match="not valid JSON"):
        load_areas(write(tmp_path, "{nope"))


def test_missing_areas_list_raises(tmp_path: Path) -> None:
    with pytest.raises(AreasError):
        load_areas(write(tmp_path, {"as_of": "2026-12-01"}))


def test_unknown_timezone_raises(tmp_path: Path) -> None:
    with pytest.raises(AreasError, match="slot_timezone"):
        load_areas(write(tmp_path, {"slot_timezone": "Mars/Base", "areas": []}))


def test_defaults_used_with_warning(tmp_path: Path) -> None:
    cfg = load_areas(write(tmp_path, {"areas": []}))
    assert cfg.as_of == date(2026, 12, 1)
    assert cfg.slot_timezone == "Asia/Kolkata"
    assert len(cfg.warnings) == 2


def test_bad_entries_are_skipped_or_softened(tmp_path: Path) -> None:
    payload = {
        "as_of": "2027-01-01",
        "slot_timezone": "Europe/London",
        "areas": [
            "not an object",
            {"name": "no id"},
            {"area_id": "A", "min_age": "ten", "open_slots": [["Mon", "10:00", "12:00"], ["Xyz", "1", "2"]]},
            {"area_id": "A", "status": "open"},
        ],
    }
    cfg = load_areas(write(tmp_path, payload))
    assert cfg.as_of == date(2027, 1, 1)
    assert list(cfg.areas) == ["A"]
    area = cfg.areas["A"]
    assert area.min_age is None
    assert len(area.open_slots) == 1
    assert not area.is_open  # status missing -> not open
    assert len(cfg.warnings) == 5

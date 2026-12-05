"""Tests for reading applications.jsonl: rejected lines, data issues and tolerant parsing."""

import json
from pathlib import Path

import pytest

from brasswork.loader import Application, Rejection, load_applications, validate_line


def make_record(**overrides) -> dict:
    record = {
        "application_id": "APP-1",
        "submitted_at": "2026-11-06T10:00:00+05:30",
        "channel": "web",
        "applicant": {
            "name": "Test Person",
            "email": "test@example.com",
            "phone": "+917000000001",
            "date_of_birth": "2000-01-01",
        },
        "guardian": None,
        "requested_areas": ["WOOD"],
        "availability": {
            "timezone": "Asia/Kolkata",
            "windows": [{"day": "Sat", "from": "10:00", "to": "12:00"}],
            "notes": "",
        },
        "experience": "I build shelves.",
        "project_idea": "A bookshelf.",
        "inductions": [],
        "emergency_contact": {"name": "Someone", "phone": "+917000000002", "relationship": "friend"},
    }
    record.update(overrides)
    return record


def line(record: object) -> bytes:
    return json.dumps(record).encode("utf-8")


def test_valid_record_is_accepted_without_issues() -> None:
    result = validate_line(1, line(make_record()))
    assert isinstance(result, Application)
    assert result.application_id == "APP-1"
    assert result.data_issues == []


def test_invalid_json_keeps_recovered_id() -> None:
    result = validate_line(7, b'{"application_id": "APP-9", "applicant": {name: "x"}}')
    assert isinstance(result, Rejection)
    assert result.line_number == 7
    assert result.application_id == "APP-9"
    assert result.reason.startswith("invalid JSON")


def test_invalid_json_without_id() -> None:
    result = validate_line(1, b"{oops")
    assert isinstance(result, Rejection) and result.application_id == ""


@pytest.mark.parametrize("payload", [b"[1, 2]", b'"text"', b"42", b"null"])
def test_non_object_json_rejected(payload: bytes) -> None:
    result = validate_line(1, payload)
    assert isinstance(result, Rejection)
    assert "not a JSON object" in result.reason


def test_empty_and_whitespace_lines_rejected() -> None:
    assert validate_line(3, b"").reason == "empty line"
    assert validate_line(3, b"   \t").reason == "empty line"


def test_invalid_utf8_rejected() -> None:
    result = validate_line(1, b'{"application_id": "\xff"}')
    assert isinstance(result, Rejection) and "UTF-8" in result.reason


def test_missing_contact_rejected() -> None:
    record = make_record()
    record["applicant"]["email"] = ""
    record["applicant"]["phone"] = "  "
    result = validate_line(1, line(record))
    assert isinstance(result, Rejection)
    assert "no contact method" in result.reason


def test_one_contact_is_enough() -> None:
    record = make_record()
    record["applicant"]["email"] = ""
    assert isinstance(validate_line(1, line(record)), Application)


def test_zero_width_only_email_counts_as_empty() -> None:
    record = make_record()
    record["applicant"]["email"] = "​"
    record["applicant"]["phone"] = ""
    assert isinstance(validate_line(1, line(record)), Rejection)


@pytest.mark.parametrize("areas", [[], [""], None, "WOOD"])
def test_bad_requested_areas_rejected(areas) -> None:
    result = validate_line(1, line(make_record(requested_areas=areas)))
    assert isinstance(result, Rejection)


def test_multiple_problems_listed_together() -> None:
    record = make_record(application_id="", requested_areas=[])
    record["applicant"]["name"] = ""
    result = validate_line(1, line(record))
    assert isinstance(result, Rejection)
    for part in ("missing application_id", "missing applicant name", "no requested areas"):
        assert part in result.reason


def test_non_string_id_rejected() -> None:
    result = validate_line(1, line(make_record(application_id=123)))
    assert isinstance(result, Rejection) and "application_id" in result.reason


def test_missing_applicant_object_rejected() -> None:
    result = validate_line(1, line(make_record(applicant="Jane")))
    assert isinstance(result, Rejection) and "applicant" in result.reason


def test_non_latin_name_is_accepted() -> None:
    record = make_record()
    record["applicant"]["name"] = "ليلى حداد"
    assert isinstance(validate_line(1, line(record)), Application)


def test_soft_issues_do_not_reject() -> None:
    record = make_record(channel="fax", submitted_at="yesterday", inductions="none")
    record["applicant"].update(email="not an email", date_of_birth="01/02/2000", stated_age="20")
    record["availability"]["windows"] = [{"day": "Funday", "from": "25:00", "to": "26:00"}]
    result = validate_line(1, line(record))
    assert isinstance(result, Application)
    issues = " | ".join(result.data_issues)
    for expected in (
        "email address",
        "date of birth",
        "stated_age",
        "submitted_at",
        "channel",
        "unknown day",
        "inductions is not a list",
    ):
        assert expected in issues


def test_markup_in_name_and_contacts_is_a_data_issue() -> None:
    record = make_record()
    record["applicant"]["name"] = "Hema <script>alert('name')</script>"
    record["emergency_contact"] = {"name": "<img src=x onerror=alert(1)>", "phone": "+917000000000",
                                   "relationship": "parent"}
    result = validate_line(1, line(record))
    assert isinstance(result, Application)  # shown to a person, not rejected
    assert "applicant name contains HTML or script markup" in result.data_issues
    assert "emergency contact name contains HTML or script markup" in result.data_issues
    clean = validate_line(1, line(make_record()))
    assert not any("markup" in issue for issue in clean.data_issues)


def test_load_counts_lines_from_one_and_survives_bad_lines(tmp_path: Path) -> None:
    good = line(make_record()).decode()
    content = "﻿" + good + "\r\n" + "{broken\n" + "\n" + good.replace("APP-1", "APP-2") + "\n"
    path = tmp_path / "applications.jsonl"
    path.write_text(content, encoding="utf-8")

    result = load_applications(path)

    assert result.total_lines == 4  # final newline does not add a line
    assert [a.line_number for a in result.applications] == [1, 4]
    assert [(r.line_number, r.reason.split(":")[0]) for r in result.rejections] == [
        (2, "invalid JSON"),
        (3, "empty line"),
    ]


def test_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "applications.jsonl"
    path.write_bytes(b"")
    result = load_applications(path)
    assert result.total_lines == 0 and not result.applications and not result.rejections


# --------------------------------------------------------------------------- robustness

WEIRD_VALUES = [None, 0, -1, 3.5, True, "", "x" * 5000, [], [None], {}, {"a": [1, {"b": None}]}]


def test_every_truncation_of_a_real_line_is_handled() -> None:
    data_file = Path(__file__).resolve().parent.parent / "data" / "applications.jsonl"
    first_line = data_file.read_bytes().split(b"\n")[0]
    for cut in range(len(first_line) + 1):
        assert isinstance(validate_line(1, first_line[:cut]), (Application, Rejection))


def test_wrong_types_in_every_field_never_raise() -> None:
    base = make_record()
    for key in list(base):
        for value in WEIRD_VALUES:
            assert isinstance(validate_line(1, line({**base, key: value})), (Application, Rejection))
    for nested in ("applicant", "availability", "emergency_contact"):
        for sub_key in list(base[nested]):
            for value in WEIRD_VALUES:
                record = make_record()
                record[nested][sub_key] = value
                assert isinstance(validate_line(1, line(record)), (Application, Rejection))


def test_unusual_application_id_is_a_data_issue() -> None:
    record = make_record()
    record["application_id"] = "APP/1 <b>x</b>"
    result = validate_line(1, line(record))
    assert isinstance(result, Application)
    assert any("unusual characters" in issue for issue in result.data_issues)
    plain = validate_line(1, line(make_record()))
    assert not any("unusual" in issue for issue in plain.data_issues)

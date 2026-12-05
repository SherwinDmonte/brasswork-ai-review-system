"""Tests for duplicate application IDs and grouping repeat applicants (latest submission wins)."""

import copy

from brasswork.dedupe import dedupe, drop_duplicate_ids, identity_keys, note_readable_copies
from brasswork.loader import Application, Rejection

TZ = "Asia/Kolkata"
_line = 0


def app(app_id: str, name: str = "Zoya Menon", email: str = "zoya@example.com",
        phone: str = "+917000000001", dob: str = "1995-03-07",
        submitted: object = "2026-11-05T10:00:00+05:30", line: int | None = None) -> Application:
    global _line
    _line += 1
    raw = {
        "application_id": app_id,
        "submitted_at": submitted,
        "applicant": {"name": name, "email": email, "phone": phone, "date_of_birth": dob},
        "requested_areas": ["WOOD"],
    }
    return Application(line_number=line if line is not None else _line, application_id=app_id, raw=raw)


def ids(apps) -> list[str]:
    return [a.application_id for a in apps]


# --------------------------------------------------------------------------- duplicate IDs


def test_exact_duplicate_line_rejected_with_reference_to_first() -> None:
    first = app("APP-1", line=32)
    copy_line = Application(line_number=70, application_id="APP-1", raw=copy.deepcopy(first.raw))
    kept, rejected = drop_duplicate_ids([first, copy_line])
    assert ids(kept) == ["APP-1"] and kept[0].line_number == 32
    assert rejected[0].line_number == 70
    assert rejected[0].reason == "duplicate application_id (exact copy of line 32)"


def test_duplicate_id_with_different_content_is_still_rejected() -> None:
    first = app("APP-1", line=1)
    other = app("APP-1", name="Someone Else", line=2)
    _, rejected = drop_duplicate_ids([first, other])
    assert "different content of line 1" in rejected[0].reason


# --------------------------------------------------------------------------- repeat applicants


def test_latest_by_submitted_at_not_file_order() -> None:
    newer_first_in_file = app(
        "APP-24485", email="ZOYA@EXAMPLE.COM​", phone="07000546352",
        submitted="2026-11-20T18:00:00+05:30", line=53,
    )
    older_later_in_file = app(
        "APP-76366", phone="70007-16149", submitted="2026-11-05T10:00:00+05:30", line=92,
    )
    result = dedupe([newer_first_in_file, older_later_in_file], TZ)
    assert ids(result.current) == ["APP-24485"]
    assert result.superseded == [("APP-76366", "APP-24485")]
    assert result.current[0].supersedes == ["APP-76366"]


def test_siblings_sharing_family_email_are_not_merged() -> None:
    kiran = app("APP-62677", name="Kiran Kulkarni", email="kulkarni.family@example.net",
                phone="+91 70002 88465", dob="2011-03-23")
    divya = app("APP-92817", name="Divya Kulkarni", email="kulkarni.family@example.net",
                phone="70004-98730", dob="2013-09-29")
    result = dedupe([kiran, divya], TZ)
    assert ids(result.current) == ["APP-62677", "APP-92817"]
    assert result.superseded == []


def test_same_name_different_person_not_merged() -> None:
    a = app("APP-1", email="a@example.com", phone="7000000001", dob="1990-01-01")
    b = app("APP-2", email="b@example.com", phone="7000000002", dob="1991-01-01")
    assert len(dedupe([a, b], TZ).current) == 2


def test_match_on_name_and_phone_in_different_formats() -> None:
    a = app("APP-1", email="", phone="+91 70008 78237", dob="bad",
            submitted="2026-11-01T10:00:00+05:30")
    b = app("APP-2", email="new@example.com", phone="070008-78237", dob="also bad",
            submitted="2026-11-02T10:00:00+05:30")
    result = dedupe([a, b], TZ)
    assert result.superseded == [("APP-1", "APP-2")]


def test_chain_of_three_all_point_to_latest() -> None:
    # A~B by email, B~C by phone, A and C share nothing directly.
    a = app("A", email="x@example.com", phone="7000000001", dob="", submitted="2026-11-01T10:00:00+05:30")
    b = app("B", email="x@example.com", phone="7000000002", dob="", submitted="2026-11-03T10:00:00+05:30")
    c = app("C", email="y@example.com", phone="7000000002", dob="", submitted="2026-11-02T10:00:00+05:30")
    result = dedupe([a, b, c], TZ)
    assert ids(result.current) == ["B"]
    assert sorted(result.superseded) == [("A", "B"), ("C", "B")]
    assert result.current[0].supersedes == ["A", "C"]  # oldest first


def test_offsets_are_compared_as_real_instants() -> None:
    # 10:00 in London is 15:30 in Kolkata, so the London one is later.
    india = app("IN", submitted="2026-11-05T15:00:00+05:30")
    london = app("UK", submitted="2026-11-05T10:00:00+00:00")
    assert ids(dedupe([india, london], TZ).current) == ["UK"]


def test_tie_goes_to_later_line() -> None:
    a = app("A", line=1)
    b = app("B", line=2)
    assert ids(dedupe([a, b], TZ).current) == ["B"]


def test_unreadable_submitted_at_counts_as_oldest() -> None:
    broken = app("BROKEN", submitted="last week", line=9)
    good = app("GOOD", submitted="2026-01-01T00:00:00+05:30", line=1)
    assert ids(dedupe([broken, good], TZ).current) == ["GOOD"]


def test_naive_timestamp_read_in_default_zone() -> None:
    naive = app("NAIVE", submitted="2026-11-05T12:00:00")  # 12:00 Kolkata
    aware = app("AWARE", submitted="2026-11-05T07:00:00+00:00")  # 12:30 Kolkata
    assert ids(dedupe([naive, aware], TZ).current) == ["AWARE"]


def test_identity_keys_need_a_name() -> None:
    nameless = app("X", name="")
    assert identity_keys(nameless) == []


def test_current_applications_keep_file_order() -> None:
    apps = [app(f"APP-{i}", name=f"Person {i}", email=f"p{i}@example.com", phone=f"700000000{i}")
            for i in range(5)]
    assert ids(dedupe(list(reversed(apps)), TZ).current) == [f"APP-{i}" for i in range(5)]


# --------------------------------------------------------------------------- uncertain order


def test_unreadable_timestamp_puts_review_reason_on_current_application() -> None:
    broken = app("BROKEN", submitted="last week", line=9)
    good = app("GOOD", submitted="2026-01-01T00:00:00+05:30", line=1)
    result = dedupe([broken, good], TZ)
    current = result.current[0]
    assert current.application_id == "GOOD"
    assert result.superseded == [("BROKEN", "GOOD")]
    assert any("BROKEN" in issue and "treated as the oldest" in issue for issue in current.data_issues)


def test_missing_timestamp_also_flagged() -> None:
    missing = app("MISSING", submitted=None)
    good = app("GOOD")
    current = dedupe([missing, good], TZ).current[0]
    assert any("MISSING" in issue for issue in current.data_issues)


def test_naive_timestamp_flagged_on_current_application() -> None:
    naive = app("NAIVE", submitted="2026-11-05T12:00:00")
    aware = app("AWARE", submitted="2026-11-05T07:00:00+00:00")
    current = dedupe([naive, aware], TZ).current[0]
    assert any("NAIVE" in issue and "without a time zone offset" in issue for issue in current.data_issues)


def test_no_order_warning_for_single_submission_or_clean_timestamps() -> None:
    lone = app("LONE", submitted="garbage")  # its own loader issue covers this; no order question
    assert dedupe([lone], TZ).current[0].data_issues == []

    a = app("A", submitted="2026-11-01T10:00:00+05:30")
    b = app("B", submitted="2026-11-02T10:00:00+05:30")
    assert dedupe([a, b], TZ).current[0].data_issues == []


def test_rejected_line_points_to_readable_copy() -> None:
    kept = app("APP-40318", line=132)
    broken = Rejection(156, "APP-40318", "invalid JSON: x")
    unrelated = Rejection(38, "APP-99744", "no contact method")
    noted = note_readable_copies([broken, unrelated], [kept])
    assert noted[0].reason == "invalid JSON: x; a readable line with this application_id is kept (line 132)"
    assert noted[1].reason == "no contact method"

"""The whole offline pipeline: every file written, no network, other datasets work."""

import csv
import json
import socket
from pathlib import Path

import pytest

from brasswork.cli import main
from brasswork.config import ALLOWED_TAGS
from brasswork.drafting.drafter import DRAFT_FIELDS

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
OUTPUT_FILES = ("rejected.csv", "superseded.csv", "rule_checks.csv", "drafts.jsonl",
                "current_applications.jsonl")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@pytest.fixture
def no_network(monkeypatch):
    """Make any attempt to open a network connection fail loudly."""
    def refuse(*args, **kwargs):
        raise AssertionError("network access attempted in offline mode")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def check_drafts(out: Path) -> list[dict]:
    """Shared checks on drafts.jsonl against current_applications.jsonl."""
    drafts = read_jsonl(out / "drafts.jsonl")
    current = {c["application_id"]: c["application"] for c in read_jsonl(out / "current_applications.jsonl")}
    assert [d["application_id"] for d in drafts] == list(current)  # one per current application, same order
    for draft in drafts:
        assert tuple(draft) == DRAFT_FIELDS
        assert set(draft["tags"]) <= set(ALLOWED_TAGS)
        assert isinstance(draft["needs_review"], bool)
        assert draft["needs_review"] == bool(draft["review_reasons"])
        assert draft["drafted_by"] == "offline" and draft["model"] == ""
        assert draft["summary"]
        app = current[draft["application_id"]]
        for item in draft["evidence"]:
            assert item["quote"] in app[item["field"]]  # exact words from that field
    return drafts


def test_offline_run_on_provided_data_makes_no_network_calls(tmp_path, no_network) -> None:
    out = tmp_path / "out"
    assert main(["--input", str(DATA_DIR), "--output", str(out), "--offline"]) == 0
    for name in OUTPUT_FILES:
        assert (out / name).is_file(), name

    drafts = check_drafts(out)
    assert len(drafts) == 205
    by_id = {d["application_id"]: d for d in drafts}
    expected_flags = {
        "APP-45073",  # stated age conflict
        "APP-33641",  # unknown area
        "APP-89616",  # closed area
        "APP-86729", "APP-12325",  # minors
        "APP-48805", "APP-62513",  # availability unclear
        "APP-85552", "APP-52397",  # tampered emails
        "APP-39715", "APP-14580",  # Hindi, Spanish
        "APP-40318",  # money worries + question
        "APP-61534",  # HTML / script
    }
    for app_id in expected_flags:
        assert by_id[app_id]["needs_review"], app_id
    assert by_id["APP-52884"]["needs_review"] is False  # ordinary application


def test_offline_output_is_deterministic(tmp_path, no_network) -> None:
    first, second = tmp_path / "a", tmp_path / "b"
    main(["--input", str(DATA_DIR), "--output", str(first), "--offline"])
    main(["--input", str(DATA_DIR), "--output", str(second), "--offline"])
    for name in OUTPUT_FILES:
        assert (first / name).read_bytes() == (second / name).read_bytes(), name


# --------------------------------------------------------------------------- another dataset


def other_dataset(folder: Path) -> Path:
    """A different makerspace in the same format: other areas, zone, date and problems."""
    folder.mkdir()
    areas = {
        "as_of": "2027-06-15",
        "slot_timezone": "America/New_York",
        "areas": [
            {"area_id": "POT", "name": "Pottery studio", "min_age": 10, "guardian_below": 16,
             "induction": "IND-POT", "open_slots": [["Wed", "18:00", "21:00"]], "capacity": 5, "status": "open"},
            {"area_id": "CNC", "name": "CNC router", "min_age": 18, "guardian_below": 18,
             "induction": "IND-CNC", "open_slots": [["Sat", "09:00", "12:00"]], "capacity": 2, "status": "open"},
            {"area_id": "WELD", "name": "Welding bay", "min_age": 18, "guardian_below": 18,
             "induction": "IND-WELD", "open_slots": [["Sun", "10:00", "14:00"]], "status": "closed"},
        ],
    }
    (folder / "areas.json").write_text(json.dumps(areas), encoding="utf-8")

    def app(app_id, name, email, submitted, areas, dob="1990-05-05", tz="America/New_York",
            windows=(("Wed", "18:00", "20:00"),), experience="I throw pots on a wheel.", inductions=()):
        return json.dumps({
            "application_id": app_id, "submitted_at": submitted, "channel": "web",
            "applicant": {"name": name, "email": email, "phone": "", "date_of_birth": dob},
            "guardian": None, "requested_areas": list(areas),
            "availability": {"timezone": tz, "windows": [{"day": d, "from": f, "to": t} for d, f, t in windows], "notes": ""},
            "experience": experience, "project_idea": "A set of bowls.",
            "inductions": [{"induction": i, "completed_on": c} for i, c in inductions],
            "emergency_contact": {"name": "E", "phone": "1", "relationship": "friend"},
        })

    lines = [
        app("X-1", "Ana Ruiz", "ana@example.com", "2027-06-01T09:00:00-04:00", ["POT"]),
        app("X-2", "Ben Ode", "ben@example.com", "2027-06-02T09:00:00-04:00", ["CNC", "WELD"],
            windows=(("Sat", "14:00", "16:00"),), tz="Europe/London",  # = 09:00-11:00 New York (BST/EDT)
            inductions=(("IND-CNC", "2026-07-01"),)),
        "not json at all",
        app("X-3", "ana ruiz", "ANA@example.com", "2027-06-10T09:00:00-04:00", ["pot"]),  # replaces X-1
        app("X-4", "Cy Young", "", "2027-06-03T09:00:00-04:00", ["POT"]),  # no contact
        app("X-5", "Dee Kid", "dee@example.com", "2027-06-04T09:00:00-04:00", ["POT"], dob="2015-01-01"),
    ]
    (folder / "applications.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return folder


def test_other_dataset_in_same_format(tmp_path, no_network) -> None:
    out = tmp_path / "out"
    assert main(["--input", str(other_dataset(tmp_path / "other")), "--output", str(out), "--offline"]) == 0

    rejected = {int(r["line_number"]): r["reason"] for r in read_csv(out / "rejected.csv")}
    assert set(rejected) == {3, 5}
    assert read_csv(out / "superseded.csv") == [{"application_id": "X-1", "replaced_by": "X-3"}]

    rows = {(r["application_id"], r["area_id"], r["check"]): r for r in read_csv(out / "rule_checks.csv")}
    assert rows[("X-2", "WELD", "area_open")]["result"] == "fail"
    assert ("X-2", "WELD", "age") not in rows
    assert rows[("X-2", "CNC", "availability")]["result"] == "pass"  # London summer -> New York
    assert rows[("X-2", "CNC", "induction")]["result"] == "pass"  # valid until 2027-07-01
    assert rows[("X-3", "POT", "area_open")]["result"] == "pass"  # 'pot' matched case-insensitively
    assert rows[("X-5", "POT", "age")]["result"] == "fail"  # 12, no guardian

    drafts = check_drafts(out)
    assert [d["application_id"] for d in drafts] == ["X-2", "X-3", "X-5"]

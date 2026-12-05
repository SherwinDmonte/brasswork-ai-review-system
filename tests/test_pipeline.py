"""End-to-end runs of the pipeline on the provided data and on small fixtures."""

import csv
import shutil
from pathlib import Path

from brasswork.cli import main

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_rejected_csv_on_provided_data(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert main(["--input", str(DATA_DIR), "--output", str(out), "--offline"]) == 0

    path = out / "rejected.csv"
    with path.open(encoding="utf-8") as handle:
        assert handle.readline().strip() == "line_number,application_id,reason"

    rows = {int(r["line_number"]): r for r in read_csv(path)}
    assert rows[38]["application_id"] == "APP-99744"
    assert "no contact method" in rows[38]["reason"]
    assert rows[116]["application_id"] == "APP-99745"
    assert "no requested areas" in rows[116]["reason"]
    assert rows[156]["application_id"] == "APP-40318"
    assert rows[156]["reason"].startswith("invalid JSON")
    assert "readable line with this application_id is kept (line 132)" in rows[156]["reason"]


def test_missing_applications_file_is_an_input_error(tmp_path: Path) -> None:
    shutil.copy(DATA_DIR / "areas.json", tmp_path / "areas.json")
    assert main(["--input", str(tmp_path), "--output", str(tmp_path / "out"), "--offline"]) == 2


def test_missing_areas_file_is_an_input_error(tmp_path: Path) -> None:
    shutil.copy(DATA_DIR / "applications.jsonl", tmp_path / "applications.jsonl")
    assert main(["--input", str(tmp_path), "--output", str(tmp_path / "out"), "--offline"]) == 2


def test_all_bad_lines_still_writes_rejected_csv(tmp_path: Path) -> None:
    shutil.copy(DATA_DIR / "areas.json", tmp_path / "areas.json")
    (tmp_path / "applications.jsonl").write_text("garbage\n[]\n\n", encoding="utf-8")
    out = tmp_path / "out"
    assert main(["--input", str(tmp_path), "--output", str(out), "--offline"]) == 0
    assert len(read_csv(out / "rejected.csv")) == 3


def test_empty_input_writes_header_only(tmp_path: Path) -> None:
    shutil.copy(DATA_DIR / "areas.json", tmp_path / "areas.json")
    (tmp_path / "applications.jsonl").write_bytes(b"")
    out = tmp_path / "out"
    assert main(["--input", str(tmp_path), "--output", str(out), "--offline"]) == 0
    assert read_csv(out / "rejected.csv") == []


def test_superseded_and_duplicates_on_provided_data(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert main(["--input", str(DATA_DIR), "--output", str(out), "--offline"]) == 0

    with (out / "superseded.csv").open(encoding="utf-8") as handle:
        assert handle.readline().strip() == "application_id,replaced_by"
    assert read_csv(out / "superseded.csv") == [
        {"application_id": "APP-76366", "replaced_by": "APP-24485"}
    ]

    rejected = {int(r["line_number"]): r for r in read_csv(out / "rejected.csv")}
    assert rejected[70]["application_id"] == "APP-41327"
    assert "duplicate application_id" in rejected[70]["reason"]
    assert sorted(rejected) == [38, 70, 116, 156]


def test_rule_checks_on_provided_data(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert main(["--input", str(DATA_DIR), "--output", str(out), "--offline"]) == 0

    path = out / "rule_checks.csv"
    with path.open(encoding="utf-8") as handle:
        assert handle.readline().strip() == "application_id,area_id,check,result,detail"
    rows = read_csv(path)
    assert {r["result"] for r in rows} <= {"pass", "fail", "unclear"}
    assert all(r["detail"] for r in rows)

    # Structure: open areas get 4 rows in fixed order; closed/unknown only area_open.
    by_pair: dict[tuple[str, str], list[str]] = {}
    for r in rows:
        by_pair.setdefault((r["application_id"], r["area_id"]), []).append(r["check"])
    for (app_id, area_id), checks in by_pair.items():
        if area_id in ("LASER", "ROBOTICS"):
            assert checks == ["area_open"], (app_id, area_id)
        else:
            assert checks == ["area_open", "age", "induction", "availability"], (app_id, area_id)

    # Only current applications are checked.
    ids = {r["application_id"] for r in rows}
    assert "APP-76366" not in ids and "APP-24485" in ids  # superseded vs current
    assert not ids & {"APP-99744", "APP-99745"}  # rejected
    assert "APP-40318" in ids  # line 156 is a broken copy; the readable line 132 is kept
    assert len(ids) == 205

    def result(app_id: str, area_id: str, check: str) -> str:
        return next(r["result"] for r in rows
                    if (r["application_id"], r["area_id"], r["check"]) == (app_id, area_id, check))

    assert result("APP-89616", "LASER", "area_open") == "fail"  # closed
    assert result("APP-33641", "ROBOTICS", "area_open") == "fail"  # unknown
    assert result("APP-33641", "ELEC", "area_open") == "pass"
    assert result("APP-45073", "ELEC", "age") == "unclear"  # stated 19, DOB says 15
    assert result("APP-12325", "WOOD", "age") == "fail"  # 14, under min age
    assert result("APP-86729", "WOOD", "age") == "fail"  # 17, no guardian
    assert result("APP-70417", "WOOD", "age") == "pass"  # 17, guardian named
    assert result("APP-97737", "ELEC", "induction") == "fail"  # expired 2026-11-28
    assert result("APP-48805", "ELEC", "availability") == "unclear"  # no time zone
    assert result("APP-62513", "TEXT", "availability") == "unclear"  # notes only
    assert result("APP-52647", "PRINT3D", "availability") == "pass"  # London, converted
    assert result("APP-14580", "TEXT", "availability") == "pass"  # window ends 00:00

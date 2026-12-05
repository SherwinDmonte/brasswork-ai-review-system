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

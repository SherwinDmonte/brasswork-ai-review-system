"""Whole-system robustness: corrupted input goes through every stage (loading,
de-duplication, rules, offline drafting, file writing, the review app) without
crashing. Seeded, so a failure can be reproduced exactly."""

from __future__ import annotations

import copy
import csv
import json
import random
from pathlib import Path

import pytest

from brasswork import config
from brasswork.cli import main
from brasswork.drafting.drafter import DRAFT_FIELDS
from brasswork.pipeline import InputError, run_pipeline
from webapp import create_app

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SEED = 20261207

WEIRD_VALUES = [
    None, True, 0, -1, 10**30, 3.5, "", " ", "x" * 100_000, "​​", "🔨" * 50,
    "<script>alert(1)</script>", "'; DROP TABLE x;--", [], [None], {}, {"a": {"b": [1, {"c": None}]}},
    "2026-02-30", "25:61", "Funday", "+91-" + "9" * 40, "\x00\x01\x02", "ﬁ" * 10,
]


def _paths(record: dict, prefix=()) -> list[tuple]:
    """Every key path in a nested record (dicts and list items)."""
    paths = []
    if isinstance(record, dict):
        for key, value in record.items():
            paths.append(prefix + (key,))
            paths += _paths(value, prefix + (key,))
    elif isinstance(record, list):
        for index, value in enumerate(record):
            paths.append(prefix + (index,))
            paths += _paths(value, prefix + (index,))
    return paths


def _set(record, path, value) -> None:
    target = record
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value


def _delete(record, path) -> None:
    target = record
    for step in path[:-1]:
        target = target[step]
    del target[path[-1]]


def mutate(line: str, rng: random.Random) -> str:
    """One corrupted version of a real input line."""
    kind = rng.randrange(6)
    if kind == 0:  # truncate anywhere
        return line[: rng.randrange(len(line))]
    if kind == 1:  # flip random characters
        chars = list(line)
        for _ in range(rng.randint(1, 5)):
            chars[rng.randrange(len(chars))] = rng.choice('{}[]",:\\x0')
        return "".join(chars)
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return line  # already broken in the data (line 156)
    for _ in range(rng.randint(1, 4)):
        paths = _paths(record)
        if not paths:
            break
        path = rng.choice(paths)
        try:
            if kind == 2:
                _delete(record, path)
            else:
                _set(record, path, copy.deepcopy(rng.choice(WEIRD_VALUES)))
        except (KeyError, IndexError, TypeError):
            pass  # an earlier change removed or replaced the parent; keep going
    return json.dumps(record, ensure_ascii=rng.random() < 0.5)


@pytest.fixture(scope="module")
def fuzzed_run(tmp_path_factory):
    rng = random.Random(SEED)
    lines = (DATA_DIR / config.APPLICATIONS_FILE).read_text(encoding="utf-8").splitlines()
    corrupted = [mutate(rng.choice(lines), rng) for _ in range(400)]
    mixed = lines + corrupted
    rng.shuffle(mixed)
    folder = tmp_path_factory.mktemp("fuzz")
    data = folder / "data"
    data.mkdir()
    (data / config.APPLICATIONS_FILE).write_text("\n".join(mixed) + "\n", encoding="utf-8")
    (data / config.AREAS_FILE).write_bytes((DATA_DIR / config.AREAS_FILE).read_bytes())
    out = folder / "out"
    summary = run_pipeline(data, out, offline=True)
    return summary, out, len(mixed)


def test_pipeline_survives_corrupted_lines(fuzzed_run) -> None:
    summary, out, total = fuzzed_run
    assert summary.total_lines == total
    # every line is either current, superseded, or rejected - none silently lost
    assert summary.current + summary.superseded + summary.rejected == total
    drafts = [json.loads(l) for l in (out / config.DRAFTS_FILE).read_text(encoding="utf-8").splitlines()]
    assert len(drafts) == summary.current
    assert all(set(d) == set(config.DRAFT_FIELDS) for d in drafts) if hasattr(config, "DRAFT_FIELDS") \
        else all(len(d) == 10 for d in drafts)
    with (out / config.RULE_CHECKS_FILE).open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert {r["result"] for r in rows} <= {"pass", "fail", "unclear"}
    assert {r["check"] for r in rows} <= set(config.CHECKS)


def test_review_app_opens_every_fuzzed_application(fuzzed_run, tmp_path) -> None:
    _, out, _ = fuzzed_run
    client = create_app(out, tmp_path / "d.db").test_client()
    assert client.get("/").status_code == 200
    assert client.get("/other").status_code == 200
    ids = [json.loads(l)["application_id"] for l in
           (out / config.CURRENT_APPLICATIONS_FILE).read_text(encoding="utf-8").splitlines()]
    for app_id in ids:
        response = client.get(f"/applications/{app_id}")
        assert response.status_code == 200, app_id
        assert b"<script>alert(1)" not in response.data


def _areas_variants() -> list:
    base = json.loads((DATA_DIR / config.AREAS_FILE).read_text(encoding="utf-8"))
    rng = random.Random(SEED)
    variants = [b"", b"not json", b"[]", b"null", json.dumps({"areas": None}).encode()]
    for _ in range(60):
        doc = copy.deepcopy(base)
        for _ in range(rng.randint(1, 3)):
            paths = _paths(doc)
            path = rng.choice(paths)
            try:
                if rng.random() < 0.4:
                    _delete(doc, path)
                else:
                    _set(doc, path, copy.deepcopy(rng.choice(WEIRD_VALUES[:20])))
            except (KeyError, IndexError, TypeError):
                pass
        variants.append(json.dumps(doc).encode())
    return variants


@pytest.mark.parametrize("index", range(65))
def test_damaged_areas_file_is_handled(tmp_path, index) -> None:
    content = _areas_variants()[index]
    data = tmp_path / "data"
    data.mkdir()
    (data / config.AREAS_FILE).write_bytes(content)
    (data / config.APPLICATIONS_FILE).write_bytes((DATA_DIR / config.APPLICATIONS_FILE).read_bytes())
    try:
        summary = run_pipeline(data, tmp_path / "out", offline=True)
    except InputError:
        return  # refused with a readable message: fine
    assert summary.drafted == summary.current
    # the CLI turns the same input into an exit code, never a traceback
    assert main(["--input", str(data), "--output", str(tmp_path / "out2"), "--offline"]) in (0, 2)

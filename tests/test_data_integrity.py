"""The provided data files must never be modified (by hand, in place, or by git)."""

import hashlib
from pathlib import Path

import pytest

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# SHA-256 of the files exactly as they were provided.
EXPECTED_SHA256 = {
    "applications.jsonl": "7830b33350cf7c3a68c168ac8d4a7bfe7896c541fd6d01af6523925c518bddf7",
    "areas.json": "c4648ffdd669257ad3f059db5cc2a8e1b6f49a10bdf85aff7ce623e5e2919e4b",
    "labelled_sample.jsonl": "7046441003546342e54cd489aca59542ab29eea8b09535b8c3e257bda02966fe",
    "DATA_DICTIONARY.pdf": "7595e5c4b2941a9974f40a86744a153aa5618f87d7943226894302cf020e087c",
}


@pytest.mark.parametrize("name, expected", sorted(EXPECTED_SHA256.items()))
def test_provided_file_unchanged(name: str, expected: str) -> None:
    digest = hashlib.sha256((DATA_DIR / name).read_bytes()).hexdigest()
    assert digest == expected, f"data/{name} has been modified"

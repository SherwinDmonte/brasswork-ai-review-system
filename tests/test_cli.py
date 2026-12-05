"""Smoke tests for the command-line interface."""

import pytest

from brasswork.cli import build_parser, main


def test_parser_accepts_required_arguments() -> None:
    args = build_parser().parse_args(["--input", "data", "--output", "out", "--offline"])
    assert str(args.input) == "data"
    assert str(args.output) == "out"
    assert args.offline is True


def test_offline_defaults_to_false() -> None:
    args = build_parser().parse_args(["--input", "data", "--output", "out"])
    assert args.offline is False


def test_missing_required_argument_exits() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--input", "data"])


def test_missing_input_folder_returns_error(tmp_path) -> None:
    assert main(["--input", str(tmp_path / "nope"), "--output", str(tmp_path / "out")]) == 2

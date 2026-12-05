"""Tests for the evaluation script: metrics, report and command line."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from brasswork import evaluation
from brasswork.evaluation import Sample, jaccard, percentile, prf, run_metrics, summarise, tag_counts

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import evaluate as evaluate_script  # noqa: E402


def fs(*tags: str) -> frozenset:
    return frozenset(tags)


# --------------------------------------------------------------------------- metrics


def test_prf_basic_and_undefined():
    assert prf(2, 2, 0) == pytest.approx((0.5, 1.0, 2 / 3))
    assert prf(0, 0, 0) == (0.0, 0.0, 0.0)
    assert prf(0, 3, 0) == (0.0, 0.0, 0.0)


def test_jaccard():
    assert jaccard(set(), set()) == 1.0
    assert jaccard({"woodworking"}, set()) == 0.0
    assert jaccard({"woodworking", "metalwork"}, {"woodworking"}) == 0.5


def test_tag_counts():
    counts = tag_counts([(fs("woodworking"), fs("woodworking", "metalwork")), (fs("electronics"), fs())])
    assert counts["woodworking"] == {"tp": 1, "fp": 0, "fn": 0}
    assert counts["metalwork"] == {"tp": 0, "fp": 1, "fn": 0}
    assert counts["electronics"] == {"tp": 0, "fp": 0, "fn": 1}


def test_percentile_nearest_rank():
    values = [float(v) for v in range(1, 21)]  # 1..20
    assert percentile(values, 95) == 19.0
    assert percentile(values, 50) == 10.0
    assert percentile([3.0], 95) == 3.0


def _samples():
    return [
        Sample("S1", "a", "b", fs("woodworking"), False),
        Sample("S2", "c", "d", fs("metalwork", "electronics"), True),
        Sample("S3", "e", "f", fs(), True),
    ]


def test_run_metrics_hand_computed():
    samples = _samples()
    tags = {"S1": fs("woodworking"), "S2": fs("metalwork"), "S3": fs("textiles")}
    flags = {"S1": True, "S2": True, "S3": False}
    m = run_metrics(samples, tags, flags)
    # tags: tp=2 (woodworking, metalwork), fp=1 (textiles), fn=1 (electronics)
    assert m["tag_micro_precision"] == pytest.approx(2 / 3)
    assert m["tag_micro_recall"] == pytest.approx(2 / 3)
    assert m["tag_exact_match"] == pytest.approx(1 / 3)
    assert m["tag_mean_jaccard"] == pytest.approx((1 + 0.5 + 0) / 3)
    # macro over tags that occur: woodworking 1, metalwork 1, electronics 0, textiles 0
    assert m["tag_macro_f1"] == pytest.approx(0.5)
    assert m["review_confusion"] == {"tp": 1, "fp": 1, "fn": 1, "tn": 0}
    assert m["review_accuracy"] == pytest.approx(1 / 3)
    assert m["review_recall"] == pytest.approx(0.5)


def _result(records: dict, runs: int, mode: str = "llm", model: str = "m") -> dict:
    return {
        "label": "test",
        "mode": mode,
        "model": model,
        "runs": runs,
        "created_at": "2026-12-05 00:00 UTC",
        "expected": {
            "S1": {"tags": ["woodworking"], "needs_review": False, "experience": "x", "project_idea": "y"},
            "S2": {"tags": ["metalwork"], "needs_review": True, "experience": "x | y", "project_idea": "z"},
        },
        "records": records,
    }


def _rec(tags, flag, seconds=1.0, by="llm"):
    return {"tags": tags, "needs_review": flag, "drafted_by": by, "seconds": seconds, "error": None}


def test_summarise_variance_wrong_cases_and_latency():
    records = {
        "S1": [_rec(["woodworking"], False, 1.0), _rec(["woodworking"], False, 2.0)],
        "S2": [_rec(["metalwork"], True, 3.0), _rec([], False, 4.0, by="offline_fallback")],
    }
    s = summarise(_result(records, runs=2))
    assert s["identical_tag_sets"] == 1
    assert s["flag_flips"] == 1
    assert s["mean_pairwise_jaccard"] == pytest.approx((1.0 + 0.0) / 2)
    assert s["fallbacks"] == 1
    assert s["latency"]["median"] == pytest.approx(2.5)
    assert s["latency"]["p95"] == 4.0
    assert s["spread"]["tag_exact_match"]["min"] == 0.5
    assert s["spread"]["tag_exact_match"]["max"] == 1.0
    assert s["pooled_confusion"] == {"tp": 1, "fp": 0, "fn": 1, "tn": 2}
    assert [w["sample_id"] for w in s["wrong"]] == ["S2"]
    assert s["wrong"][0]["tag_errors"] == 1 and s["wrong"][0]["flag_errors"] == 1


def test_render_report_numbers_and_escaping():
    records = {
        "S1": [_rec(["woodworking"], False)],
        "S2": [_rec([], False)],
    }
    text = evaluation.render_report([_result(records, runs=1)], "sample.jsonl")
    assert "## Comparison" in text
    assert "| test | m | 2 × 1 |" in text
    assert "S2" in text and "x \\| y" in text  # pipe in sample text is escaped
    assert "| Draft: does not | 1 | 1 |" in text
    assert "Read this score with care" not in text  # only for offline results


def test_render_report_offline_note_and_empty():
    records = {"S1": [_rec(["woodworking"], False, 0.0002, "offline")], "S2": [_rec(["metalwork"], True, 0.0003, "offline")]}
    text = evaluation.render_report([_result(records, runs=1, mode="offline", model="")], "s")
    assert "Read this score with care" in text
    assert "None: every sample matched in all 1 runs." in text
    assert " ms" in text
    assert "No results yet" in evaluation.render_report([], "s")


def test_default_label():
    assert evaluation.default_label(True, "x") == "offline"
    assert evaluation.default_label(False, "models/Gemini 2.5:Flash") == "llm-models-gemini-2.5-flash"
    assert evaluation.default_label(False, "qwen2.5:3b-instruct", "http://localhost:11434/v1")         == "local-qwen2.5-3b-instruct"
    assert evaluation.default_label(False, "gemini-2.5-flash",
                                    "https://generativelanguage.googleapis.com/v1beta/openai")         == "hosted-gemini-2.5-flash"


# --------------------------------------------------------------------------- command line


def test_script_offline_end_to_end(tmp_path):
    sample = PROJECT_ROOT / "data" / "labelled_sample.jsonl"
    assert evaluate_script.main(["--offline", "--sample", str(sample), "--output", str(tmp_path),
                                 "--runs", "2"]) == 0
    saved = json.loads((tmp_path / "eval_results" / "offline.json").read_text(encoding="utf-8"))
    assert saved["runs"] == 2
    assert all(len(rs) == 2 for rs in saved["records"].values())
    report = (tmp_path / "eval.md").read_text(encoding="utf-8")
    assert "## offline" in report

    # render-only rebuilds the same report from the saved records
    (tmp_path / "eval.md").unlink()
    assert evaluate_script.main(["--render-only", "--output", str(tmp_path)]) == 0
    assert "## offline" in (tmp_path / "eval.md").read_text(encoding="utf-8")


def test_script_errors(tmp_path, capsys):
    assert evaluate_script.main(["--offline", "--sample", str(tmp_path / "missing.jsonl"),
                                 "--output", str(tmp_path)]) == 2
    assert evaluate_script.main(["--offline", "--runs", "0", "--output", str(tmp_path)]) == 2
    # no LLM settings (conftest removes LLM_* variables and .env loading)
    sample = PROJECT_ROOT / "data" / "labelled_sample.jsonl"
    assert evaluate_script.main(["--sample", str(sample), "--output", str(tmp_path)]) == 2
    assert "--offline" in capsys.readouterr().err


def test_load_samples_skips_bad_lines(tmp_path):
    path = tmp_path / "s.jsonl"
    path.write_text('{"sample_id": "A", "expected_tags": ["woodworking"], "expected_needs_review": true}\n'
                    "not json\n\n"
                    '{"no_id": 1}\n', encoding="utf-8")
    samples = evaluation.load_samples(path)
    assert [s.sample_id for s in samples] == ["A"]
    assert samples[0].expected_tags == fs("woodworking") and samples[0].expected_review is True


def test_unknown_expected_tag_does_not_crash():
    result = _result({"S1": [_rec(["woodworking"], False)], "S2": [_rec([], True)]}, runs=1)
    result["expected"]["S2"]["tags"] = ["basket_weaving"]
    s = summarise(result)
    assert s["wrong"][0]["expected_tags"] == ["basket_weaving"]

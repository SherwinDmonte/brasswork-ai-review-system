"""Evaluation of the drafting step against labelled_sample.jsonl.

Runs the same drafting code as the pipeline (drafter.draft_all) on each
labelled sample, several times, and records for every sample and run the tags,
the needs_review flag, who drafted it and how long it took. Those raw records
are saved to output/eval_results/<label>.json, and output/eval.md is rendered
from all saved results. Every number in eval.md is computed here from the
records; none is typed in.

Reported:
* tag agreement with the staff member: micro/macro precision, recall, F1,
  exact tag-set match, Jaccard; per-tag scores;
* needs_review agreement: accuracy, precision, recall, confusion matrix;
* which samples go wrong, and in how many runs;
* variation between runs: identical tag sets, flag flips, pairwise Jaccard,
  spread of each metric;
* time per draft: mean, median, 95th percentile, min, max; fallbacks.
"""

from __future__ import annotations

import json
import math
import re
import statistics
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
from urllib.parse import urlsplit

from brasswork.config import ALLOWED_TAGS

RESULTS_DIR = "eval_results"
REPORT_FILE = "eval.md"


# --------------------------------------------------------------------------- data


@dataclass(frozen=True)
class Sample:
    sample_id: str
    experience: str
    project_idea: str
    expected_tags: frozenset[str]
    expected_review: bool


def load_samples(path: Path) -> list[Sample]:
    """Read labelled_sample.jsonl; malformed lines are skipped with a message."""
    samples = []
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            samples.append(Sample(
                sample_id=str(row["sample_id"]),
                experience=row.get("experience") or "",
                project_idea=row.get("project_idea") or "",
                expected_tags=frozenset(row.get("expected_tags") or []),
                expected_review=bool(row.get("expected_needs_review")),
            ))
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            print(f"warning: skipping line {number} of {path}: {exc}")
    return samples


# --------------------------------------------------------------------------- metrics


def prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    """Precision, recall, F1 (0.0 where undefined)."""
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, f1


def jaccard(a: set | frozenset, b: set | frozenset) -> float:
    """Overlap of two tag sets; two empty sets agree completely."""
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def tag_counts(pairs: list[tuple[frozenset, frozenset]]) -> dict[str, dict[str, int]]:
    """Per-tag tp/fp/fn over (expected, got) pairs."""
    counts = {tag: {"tp": 0, "fp": 0, "fn": 0} for tag in ALLOWED_TAGS}
    for expected, got in pairs:
        for tag in ALLOWED_TAGS:
            if tag in expected and tag in got:
                counts[tag]["tp"] += 1
            elif tag in got:
                counts[tag]["fp"] += 1
            elif tag in expected:
                counts[tag]["fn"] += 1
    return counts


def run_metrics(samples: list[Sample], tags: dict[str, frozenset], flags: dict[str, bool]) -> dict:
    """All agreement metrics for one run."""
    pairs = [(s.expected_tags, tags[s.sample_id]) for s in samples]
    per_tag = tag_counts(pairs)
    tp = sum(c["tp"] for c in per_tag.values())
    fp = sum(c["fp"] for c in per_tag.values())
    fn = sum(c["fn"] for c in per_tag.values())
    micro_p, micro_r, micro_f1 = prf(tp, fp, fn)
    used = [c for c in per_tag.values() if c["tp"] + c["fp"] + c["fn"] > 0]
    macro_f1 = statistics.mean(prf(c["tp"], c["fp"], c["fn"])[2] for c in used) if used else 0.0

    confusion = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    for s in samples:
        got = flags[s.sample_id]
        key = ("tp" if got else "fn") if s.expected_review else ("fp" if got else "tn")
        confusion[key] += 1
    review_p, review_r, review_f1 = prf(confusion["tp"], confusion["fp"], confusion["fn"])
    n = len(samples) or 1
    return {
        "tag_micro_precision": micro_p,
        "tag_micro_recall": micro_r,
        "tag_micro_f1": micro_f1,
        "tag_macro_f1": macro_f1,
        "tag_exact_match": sum(1 for e, g in pairs if e == g) / n,
        "tag_mean_jaccard": statistics.mean(jaccard(e, g) for e, g in pairs) if pairs else 0.0,
        "review_accuracy": (confusion["tp"] + confusion["tn"]) / n,
        "review_precision": review_p,
        "review_recall": review_r,
        "review_f1": review_f1,
        "review_confusion": confusion,
    }


def _tag_order(tag: str) -> tuple[int, str]:
    """Allowed tags in their usual order; anything unexpected sorts last instead of crashing."""
    return (ALLOWED_TAGS.index(tag), "") if tag in ALLOWED_TAGS else (len(ALLOWED_TAGS), tag)


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile (q in 0..100)."""
    ordered = sorted(values)
    index = max(0, math.ceil(q / 100 * len(ordered)) - 1)
    return ordered[index]


def summarise(result: dict) -> dict:
    """Everything eval.md shows for one saved result, computed from its records."""
    samples = [
        Sample(sid, e["experience"], e["project_idea"], frozenset(e["tags"]), e["needs_review"])
        for sid, e in result["expected"].items()
    ]
    records = result["records"]
    runs = result["runs"]

    per_run = []
    for run in range(runs):
        tags = {s.sample_id: frozenset(records[s.sample_id][run]["tags"]) for s in samples}
        flags = {s.sample_id: records[s.sample_id][run]["needs_review"] for s in samples}
        per_run.append(run_metrics(samples, tags, flags))

    metric_names = [k for k in per_run[0] if k != "review_confusion"] if per_run else []
    spread = {
        name: {
            "mean": statistics.mean(m[name] for m in per_run),
            "min": min(m[name] for m in per_run),
            "max": max(m[name] for m in per_run),
            "stdev": statistics.pstdev(m[name] for m in per_run),
        }
        for name in metric_names
    }
    pooled_confusion = {k: sum(m["review_confusion"][k] for m in per_run) for k in ("tp", "fp", "fn", "tn")}
    pooled_pairs = [
        (s.expected_tags, frozenset(records[s.sample_id][run]["tags"]))
        for s in samples for run in range(runs)
    ]
    per_tag = {}
    for tag, c in tag_counts(pooled_pairs).items():
        p, r, f1 = prf(c["tp"], c["fp"], c["fn"])
        per_tag[tag] = {**c, "precision": p, "recall": r, "f1": f1}

    wrong, identical_tags, flag_flips, pairwise = [], 0, 0, []
    for s in samples:
        got_tags = [frozenset(r["tags"]) for r in records[s.sample_id]]
        got_flags = [r["needs_review"] for r in records[s.sample_id]]
        identical_tags += len(set(got_tags)) == 1
        flag_flips += len(set(got_flags)) > 1
        pairwise += [jaccard(a, b) for a, b in combinations(got_tags, 2)]
        tag_errors = sum(1 for g in got_tags if g != s.expected_tags)
        flag_errors = sum(1 for g in got_flags if g != s.expected_review)
        if tag_errors or flag_errors:
            wrong.append({
                "sample_id": s.sample_id,
                "expected_tags": sorted(s.expected_tags, key=_tag_order),
                "got_tags": sorted({tuple(sorted(g, key=_tag_order)) for g in got_tags}),
                "expected_review": s.expected_review,
                "got_review": sorted(set(got_flags)),
                "tag_errors": tag_errors,
                "flag_errors": flag_errors,
                "text": f"{s.experience} / {s.project_idea}",
            })

    seconds = [r["seconds"] for rs in records.values() for r in rs]
    fallbacks = sum(1 for rs in records.values() for r in rs if r["drafted_by"] == "offline_fallback")
    latency = {
        "count": len(seconds),
        "mean": statistics.mean(seconds) if seconds else 0.0,
        "median": statistics.median(seconds) if seconds else 0.0,
        "p95": percentile(seconds, 95) if seconds else 0.0,
        "min": min(seconds) if seconds else 0.0,
        "max": max(seconds) if seconds else 0.0,
    }
    return {
        "samples": len(samples),
        "runs": runs,
        "per_run": per_run,
        "spread": spread,
        "pooled_confusion": pooled_confusion,
        "per_tag": per_tag,
        "wrong": wrong,
        "identical_tag_sets": identical_tags,
        "flag_flips": flag_flips,
        "mean_pairwise_jaccard": statistics.mean(pairwise) if pairwise else 1.0,
        "latency": latency,
        "fallbacks": fallbacks,
    }


# --------------------------------------------------------------------------- running


def evaluate(samples: list[Sample], runs: int, offline: bool, client=None, model_name: str = "",
             progress=None, batch_size: int = 1) -> dict:
    """Draft every sample `runs` times with the pipeline's drafting code; return raw records."""
    from brasswork.drafting.drafter import DraftContext, draft_all

    contexts = [DraftContext(s.sample_id, s.experience, s.project_idea) for s in samples]
    records: dict[str, list[dict]] = {s.sample_id: [] for s in samples}
    for run in range(runs):
        outcomes = draft_all(contexts, offline=offline, client=client, model_name=model_name,
                             progress=(lambda done, total, o, run=run: progress(run, done, total, o))
                             if progress else None, batch_size=batch_size)
        for outcome in outcomes:
            draft = outcome.draft
            records[draft["application_id"]].append({
                "tags": draft["tags"],
                "needs_review": draft["needs_review"],
                "drafted_by": draft["drafted_by"],
                "seconds": round(outcome.seconds, 6),
                "error": outcome.error,
                "request": outcome.request,
            })
    return {
        "mode": "offline" if offline else "llm",
        "model": "" if offline else model_name,
        "runs": runs,
        "batch_size": 1 if offline else batch_size,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "expected": {
            s.sample_id: {"tags": sorted(s.expected_tags), "needs_review": s.expected_review,
                          "experience": s.experience, "project_idea": s.project_idea}
            for s in samples
        },
        "records": records,
    }


LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1", "0.0.0.0")


def default_label(offline: bool, model_name: str, base_url: str = "") -> str:
    """offline, local-<model> (endpoint on this computer), hosted-<model>, or llm-<model> if unknown."""
    if offline:
        return "offline"
    slug = re.sub(r"[^a-z0-9.\-]+", "-", model_name.lower()).strip("-")
    if not base_url:
        return "llm-" + slug
    host = (urlsplit(base_url).hostname or "").lower()
    return ("local-" if host in LOCAL_HOSTS else "hosted-") + slug


def save_result(output_dir: Path, label: str, result: dict) -> Path:
    folder = output_dir / RESULTS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{label}.json"
    path.write_text(json.dumps({"label": label, **result}, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8")
    return path


def load_results(output_dir: Path) -> list[dict]:
    folder = output_dir / RESULTS_DIR
    if not folder.is_dir():
        return []
    results = []
    for path in sorted(folder.glob("*.json")):
        try:
            results.append(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError) as exc:
            print(f"warning: skipping {path}: {exc}")
    return results


# --------------------------------------------------------------------------- report


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _secs(value: float) -> str:
    """Seconds, shown in milliseconds when below 0.1 s (offline drafts take well under 1 ms)."""
    return f"{value * 1000:.2f} ms" if value < 0.1 else f"{value:.2f} s"


def _cell(text: object) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def _short(text: str, limit: int = 90) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _range(spread: dict, name: str, percent: bool = True) -> str:
    s = spread[name]
    fmt = _pct if percent else (lambda v: f"{v:.3f}")
    if s["min"] == s["max"]:
        return fmt(s["mean"])
    return f"{fmt(s['mean'])} ({fmt(s['min'])}–{fmt(s['max'])})"


OFFLINE_NOTE = (
    "**Read this score with care.** The offline drafter's keyword lists were written with this "
    "labelled sample in view, so its agreement here is optimistic: it measures how well the rules "
    "fit these 30 examples, not how well they would do on new wording."
)


def render_report(results: list[dict], sample_path: str) -> str:
    """eval.md text for all saved results."""
    lines = [
        "# Evaluation of the drafting step",
        "",
        f"Generated by `scripts/evaluate.py` from `{sample_path}`. Every number on this page is "
        "computed by the script from the saved per-sample records in `output/eval_results/`; "
        "none is typed by hand. Each configuration drafts every sample several times with the "
        "same code the pipeline uses.",
        "",
    ]
    if not results:
        return "\n".join(lines + ["No results yet. Run `python scripts/evaluate.py`.", ""])

    summaries = [(r, summarise(r)) for r in results]
    lines += [
        "## Comparison",
        "",
        "| Configuration | Model | Samples × runs | Tag micro F1 | Exact tag match | needs_review accuracy "
        "| needs_review recall | Identical tags across runs | Flag flips | Median time/draft | Fallbacks |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r, s in summaries:
        lines.append(
            f"| {_cell(r['label'])} | {_cell(r['model'] or '—')} | {s['samples']} × {s['runs']} "
            f"| {_range(s['spread'], 'tag_micro_f1')} | {_range(s['spread'], 'tag_exact_match')} "
            f"| {_range(s['spread'], 'review_accuracy')} | {_range(s['spread'], 'review_recall')} "
            f"| {s['identical_tag_sets']}/{s['samples']} | {s['flag_flips']} "
            f"| {_secs(s['latency']['median'])} | {s['fallbacks']} |"
        )
    lines.append("")
    lines.append("Ranges in brackets are the lowest and highest value over the runs.")
    lines.append("")

    for r, s in summaries:
        lines += [f"## {r['label']}", ""]
        lines.append(f"- Mode: `{r['mode']}`" + (f", model `{r['model']}`" if r["model"] else "")
                     + (f", up to {r['batch_size']} applications per request (flagged ones alone)"
                        if r.get("batch_size", 1) > 1 else ""))
        lines.append(f"- Run: {r['created_at']}, {s['samples']} samples × {s['runs']} runs")
        lines.append("")
        if r["mode"] == "offline":
            lines += [OFFLINE_NOTE, ""]

        lines += ["### Tags compared with the staff member's", "",
                  "| Metric | Mean over runs (min–max) |", "|---|---|"]
        for name, label in (("tag_micro_precision", "Micro precision"), ("tag_micro_recall", "Micro recall"),
                            ("tag_micro_f1", "Micro F1"), ("tag_macro_f1", "Macro F1 (tags that occur)"),
                            ("tag_exact_match", "Exact tag-set match"), ("tag_mean_jaccard", "Mean Jaccard")):
            lines.append(f"| {label} | {_range(s['spread'], name)} |")
        lines += ["", "Per tag, pooled over all runs:", "",
                  "| Tag | TP | FP | FN | Precision | Recall | F1 |", "|---|---|---|---|---|---|---|"]
        for tag, t in s["per_tag"].items():
            if t["tp"] + t["fp"] + t["fn"]:
                lines.append(f"| {tag} | {t['tp']} | {t['fp']} | {t['fn']} | {_pct(t['precision'])} "
                             f"| {_pct(t['recall'])} | {_pct(t['f1'])} |")

        c = s["pooled_confusion"]
        lines += ["", "### \"Needs a person\" flag compared with the staff member's", "",
                  "| Metric | Mean over runs (min–max) |", "|---|---|"]
        for name, label in (("review_accuracy", "Accuracy"), ("review_precision", "Precision"),
                            ("review_recall", "Recall"), ("review_f1", "F1")):
            lines.append(f"| {label} | {_range(s['spread'], name)} |")
        lines += ["", "Confusion matrix, pooled over all runs:", "",
                  "| | Staff: needs a person | Staff: does not |", "|---|---|---|",
                  f"| Draft: needs a person | {c['tp']} | {c['fp']} |",
                  f"| Draft: does not | {c['fn']} | {c['tn']} |", ""]

        lines += ["### Cases that go wrong", ""]
        if not s["wrong"]:
            lines += [f"None: every sample matched in all {s['runs']} runs.", ""]
        else:
            lines += ["| Sample | Expected tags | Draft tags (all distinct answers) | Expected flag | Draft flag "
                      "| Wrong runs (tags / flag) | Text |", "|---|---|---|---|---|---|---|"]
            for w in s["wrong"]:
                got = "; ".join(", ".join(g) or "(none)" for g in w["got_tags"])
                lines.append(
                    f"| {w['sample_id']} | {_cell(', '.join(w['expected_tags']) or '(none)')} | {_cell(got)} "
                    f"| {w['expected_review']} | {_cell(', '.join(str(x) for x in w['got_review']))} "
                    f"| {w['tag_errors']}/{s['runs']} / {w['flag_errors']}/{s['runs']} | {_cell(_short(w['text']))} |"
                )
            lines.append("")

        lines += ["### Variation between runs", "",
                  f"- Samples with the same tags in every run: {s['identical_tag_sets']}/{s['samples']}",
                  f"- Samples whose flag changed between runs: {s['flag_flips']}/{s['samples']}",
                  f"- Mean pairwise Jaccard between runs of the same sample: {s['mean_pairwise_jaccard']:.3f}",
                  f"- Standard deviation over runs: tag micro F1 {s['spread']['tag_micro_f1']['stdev']:.3f}, "
                  f"flag accuracy {s['spread']['review_accuracy']['stdev']:.3f}", ""]

        requests = _request_summary(r)
        if requests:
            lines += [f"Requests per run: {requests}.", ""]
        lat = s["latency"]
        lines += ["### Time per draft", "",
                  f"{lat['count']} drafts: mean {_secs(lat['mean'])}, median {_secs(lat['median'])}, "
                  f"95th percentile {_secs(lat['p95'])}, min {_secs(lat['min'])}, max {_secs(lat['max'])}. "
                  f"Fallbacks to offline drafting: {s['fallbacks']}.", ""]
    return "\n".join(lines)


def _request_summary(result: dict) -> str:
    """For batched runs: how many requests one run made (from the saved records)."""
    if result.get("batch_size", 1) <= 1:
        return ""
    per_run = []
    for run in range(result["runs"]):
        kinds = [rs[run].get("request", "") for rs in result["records"].values()]
        batches = {k for k in kinds if k.startswith("batch-")}
        singles = sum(1 for k in kinds if k in ("single", "retry-alone"))
        per_run.append((len(batches), singles, sum(1 for k in kinds if k == "retry-alone")))
    parts = [f"{b} batched + {s} single ({r} of them retries alone)" for b, s, r in per_run]
    return "; ".join(f"run {i + 1}: {p}" for i, p in enumerate(parts))


def write_report(output_dir: Path, sample_path: str) -> Path:
    path = output_dir / REPORT_FILE
    path.write_text(render_report(load_results(output_dir), sample_path), encoding="utf-8")
    return path

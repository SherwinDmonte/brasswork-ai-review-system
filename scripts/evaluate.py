"""Evaluate the drafting step on labelled_sample.jsonl and write output/eval.md.

Usage (from the project folder):
    python scripts/evaluate.py --offline                 # offline drafter
    python scripts/evaluate.py                           # model from LLM_* settings / ./.env
    python scripts/evaluate.py --runs 5 --label my-run   # more runs, custom label
    python scripts/evaluate.py --render-only             # rebuild eval.md from saved results

Each run's raw records are saved to output/eval_results/<label>.json and eval.md
is rebuilt from every saved result, so several configurations (offline, a hosted
model, a local model) appear side by side.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from brasswork import evaluation  # noqa: E402
from brasswork.envfile import load_env_file  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python scripts/evaluate.py", description=__doc__.splitlines()[0])
    parser.add_argument("--sample", type=Path, default=Path("data/labelled_sample.jsonl"),
                        help="labelled sample file (default: data/labelled_sample.jsonl)")
    parser.add_argument("--output", type=Path, default=Path("output"),
                        help="output folder for eval.md and eval_results/ (default: output)")
    parser.add_argument("--runs", type=int, default=3, help="times to draft each sample (default: 3)")
    parser.add_argument("--offline", action="store_true", help="evaluate the offline drafter (no network)")
    parser.add_argument("--label", help="name for this configuration (default: offline or llm-<model>)")
    parser.add_argument("--batch-size", type=int, default=1,
                        help="with a model: up to N samples per request, flagged ones alone (default: 1)")
    parser.add_argument("--render-only", action="store_true",
                        help="only rebuild eval.md from saved results")
    return parser


def _progress(run: int, done: int, total: int, outcome) -> None:
    if outcome.error:
        print(f"  run {run + 1} [{done}/{total}] fell back to offline: {outcome.error[:100]}", file=sys.stderr)
    elif done == total or done % 10 == 0:
        print(f"  run {run + 1} [{done}/{total}]", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    sample_label = args.sample.as_posix()

    if not args.render_only:
        if args.runs < 1:
            print("error: --runs must be at least 1", file=sys.stderr)
            return 2
        if not args.sample.is_file():
            print(f"error: sample file not found: {args.sample}", file=sys.stderr)
            return 2
        samples = evaluation.load_samples(args.sample)
        if not samples:
            print("error: no usable samples", file=sys.stderr)
            return 2

        client, model_name, base_url = None, "", ""
        if not args.offline:
            load_env_file(Path.cwd())
            from brasswork.drafting.llm_client import ChatClient, LLMSettings

            settings = LLMSettings.from_env()
            if settings.problems():
                print("error: " + "; ".join(settings.problems())
                      + ". Set the LLM_* variables or use --offline.", file=sys.stderr)
                return 2
            client, model_name, base_url = ChatClient(settings), settings.model, settings.base_url

        if not 1 <= args.batch_size <= 20:
            print("error: --batch-size must be between 1 and 20", file=sys.stderr)
            return 2
        label = args.label or evaluation.default_label(args.offline, model_name, base_url)
        if args.batch_size > 1 and not args.offline and not args.label:
            label += f"-batch{args.batch_size}"
        print(f"Evaluating '{label}': {len(samples)} samples x {args.runs} runs", file=sys.stderr)
        result = evaluation.evaluate(samples, args.runs, args.offline, client, model_name,
                                     progress=None if args.offline else _progress,
                                     batch_size=args.batch_size)
        saved = evaluation.save_result(args.output, label, result)
        print(f"  saved {saved}")

    report = evaluation.write_report(args.output, sample_label)
    print(f"  wrote {report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

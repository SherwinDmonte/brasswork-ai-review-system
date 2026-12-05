"""Start the review app: python -m webapp --output output"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from webapp.app import DEFAULT_DB, create_app


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m webapp", description="Local review app for Brasswork applications.")
    parser.add_argument("--output", type=Path, default=Path("output"),
                        help="folder written by the pipeline (default: output)")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB,
                        help="SQLite file for decisions (default: instance/decisions.db)")
    parser.add_argument("--port", type=int, default=5000, help="port (default: 5000)")
    parser.add_argument("--host", default="127.0.0.1",
                        help="address to listen on (default: 127.0.0.1, this computer only)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.output.is_dir():
        print(f"note: {args.output} does not exist yet; the app will explain how to run the pipeline.",
              file=sys.stderr)
    app = create_app(args.output, args.db)
    print(f"Review app: http://{args.host}:{args.port}/  (reading {args.output}, decisions in {args.db})")
    print("Press Ctrl+C to stop.")
    try:
        app.run(host=args.host, port=args.port, debug=False, use_reloader=False)
    except OSError as exc:
        print(f"error: could not start on port {args.port}: {exc}. Try --port 5050.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

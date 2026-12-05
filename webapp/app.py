"""Flask routes of the review app.

Staff list and filter the current applications, open one to read the
application, the rule results and the AI draft (shown as a draft, never as a
decision), and record their own decision. Decisions go to the SQLite store in
webapp/db.py; the pipeline output is only read.
"""

from __future__ import annotations

import hmac
import secrets
from pathlib import Path

from flask import Flask, Response, abort, flash, redirect, render_template, request, session, url_for

from brasswork.config import RULE_CHECKS_FILE
from webapp.data import ReviewData, ReviewItem, load_review_data
from webapp.db import DECISIONS, DecisionError, DecisionStore

EXPORT_FILE = "decisions.csv"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = PROJECT_ROOT / "instance" / "decisions.db"

SORTS = {
    "id": ("Application ID", lambda item: item.application_id, False),
    "submitted": ("Submitted (oldest first)", lambda item: item.submitted_sort_key(), False),
    "-submitted": ("Submitted (newest first)", lambda item: item.submitted_sort_key(), True),
    "name": ("Name", lambda item: item.name.lower(), False),
}
CHECK_FILTERS = {
    "fail": "Has a failing check",
    "unclear": "Has an unclear check",
    "clean": "All checks pass",
}


class _DataCache:
    """Reload the pipeline output when its files change, so a new run shows without a restart."""

    def __init__(self, output_dir: Path):
        self.output_dir = output_dir
        self._stamp: tuple | None = None
        self._data: ReviewData | None = None

    def _current_stamp(self) -> tuple:
        stamp = []
        for path in sorted(self.output_dir.glob("*")):
            if path.suffix in (".jsonl", ".csv") and path.name != EXPORT_FILE:
                stat = path.stat()
                stamp.append((path.name, stat.st_mtime_ns, stat.st_size))
        return tuple(stamp)

    def get(self) -> ReviewData:
        stamp = self._current_stamp() if self.output_dir.is_dir() else ()
        if self._data is None or stamp != self._stamp:
            self._data = load_review_data(self.output_dir)
            self._stamp = stamp
        return self._data


def filter_items(items: list[ReviewItem], args, current: dict) -> list[ReviewItem]:
    """Apply the list page's filters (all optional) and sort."""
    query = (args.get("q") or "").strip().lower()
    area = args.get("area") or ""
    channel = args.get("channel") or ""
    review = args.get("review") or ""
    checks = args.get("checks") or ""
    decision = args.get("decision") or ""

    result = []
    for item in items:
        counts = item.rule_counts
        if query and query not in item.search_text():
            continue
        if area and area not in item.requested_areas:
            continue
        if channel and item.channel != channel:
            continue
        if review == "yes" and not item.needs_review or review == "no" and item.needs_review:
            continue
        if checks == "fail" and not counts["fail"] or checks == "unclear" and not counts["unclear"]:
            continue
        if checks == "clean" and (counts["fail"] or counts["unclear"] or not item.rule_rows):
            continue
        event = current.get(item.application_id)
        if decision == "undecided" and event or decision in DECISIONS and (not event or event.decision != decision):
            continue
        result.append(item)

    _, key, reverse = SORTS.get(args.get("sort") or "", SORTS["submitted"])
    return sorted(result, key=key, reverse=reverse)


def _percent(part: int, whole: int) -> float | int:
    """Share as a percentage; one decimal below 10% so a first decision doesn't show as 0."""
    if not whole:
        return 0
    value = 100 * part / whole
    return round(value, 1) if 0 < value < 10 else round(value)


def overview(data: ReviewData, current: dict) -> dict:
    """Numbers for the landing page, all computed from the pipeline output and the decisions."""
    items = data.items
    total = len(items)
    decided = sum(1 for i in items if i.application_id in current)
    by_decision = {key: 0 for key in DECISIONS}
    for event in current.values():
        if event.decision in by_decision and data.get(event.application_id):
            by_decision[event.decision] += 1
    areas: dict[str, int] = {}
    for item in items:
        for area in item.requested_areas:
            areas[area] = areas.get(area, 0) + 1
    drafted_by: dict[str, int] = {}
    models: dict[str, int] = {}
    for item in items:
        if item.draft:
            source = str(item.draft.get("drafted_by") or "unknown")
            drafted_by[source] = drafted_by.get(source, 0) + 1
            if item.draft.get("model"):
                models[str(item.draft["model"])] = models.get(str(item.draft["model"]), 0) + 1
    return {
        "total": total,
        "flagged": sum(1 for i in items if i.needs_review),
        "failing": sum(1 for i in items if i.rule_counts["fail"]),
        "unclear": sum(1 for i in items if i.rule_counts["unclear"]),
        "decided": decided,
        "undecided": total - decided,
        "percent": _percent(decided, total),
        "by_decision": by_decision,
        "areas": sorted(areas.items(), key=lambda kv: (-kv[1], kv[0])),
        "area_max": max(areas.values()) if areas else 1,
        "drafted_by": drafted_by,
        "models": models,
        "rejected": len(data.rejected),
        "superseded": len(data.superseded),
    }


def create_app(output_dir: Path, db_path: Path | None = None, secret_key: str | None = None) -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = secret_key or secrets.token_hex(32)
    app.config["OUTPUT_DIR"] = Path(output_dir)
    cache = _DataCache(Path(output_dir))
    store = DecisionStore(Path(db_path) if db_path else DEFAULT_DB)
    app.extensions["decision_store"] = store

    def csrf_token() -> str:
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]

    @app.context_processor
    def globals_for_templates():
        return {"csrf_token": csrf_token, "DECISIONS": DECISIONS, "output_dir": str(output_dir)}

    @app.route("/")
    def landing():
        data = cache.get()
        return render_template("landing.html", data=data, stats=overview(data, store.current()))

    @app.route("/applications")
    def index():
        data = cache.get()
        current = store.current()
        items = filter_items(data.items, request.args, current)
        return render_template(
            "list.html", data=data, items=items, current=current, args=request.args,
            sorts={k: v[0] for k, v in SORTS.items()}, check_filters=CHECK_FILTERS,
            decided=sum(1 for i in data.items if i.application_id in current),
        )

    def _detail(application_id: str, error: str | None = None, form=None, status: int = 200):
        data = cache.get()
        item = data.get(application_id)
        if item is None:
            abort(404)
        current = store.current()
        ordered = sorted(data.items, key=lambda i: i.submitted_sort_key())
        position = next(n for n, i in enumerate(ordered) if i.application_id == application_id)
        later = ordered[position + 1:] + ordered[:position]
        next_undecided = next((i for i in later if i.application_id not in current), None)
        return render_template("detail.html", item=item, history=store.history(application_id),
                               error=error, form=form or {}, rule_file=RULE_CHECKS_FILE,
                               next_undecided=next_undecided,
                               remaining=sum(1 for i in data.items if i.application_id not in current)), status

    @app.route("/applications/<path:application_id>")
    def detail(application_id: str):
        return _detail(application_id)

    @app.route("/applications/<path:application_id>/decisions", methods=["POST"])
    def decide(application_id: str):
        if cache.get().get(application_id) is None:
            abort(404)
        sent = request.form.get("csrf_token", "")
        if not sent or not hmac.compare_digest(sent, session.get("csrf", "")):
            return _detail(application_id, "This form had expired. Please submit it again.", request.form, 400)
        try:
            event = store.record(application_id, request.form.get("decision", ""),
                                 request.form.get("reason"), request.form.get("reviewer"))
        except DecisionError as exc:
            return _detail(application_id, str(exc), request.form, 400)
        session["reviewer"] = event.reviewer
        flash(f"Recorded: {event.label}.")
        return redirect(url_for("detail", application_id=application_id))

    @app.route("/other")
    def other():
        return render_template("other.html", data=cache.get())

    @app.route("/export/decisions.csv")
    def export():
        content = store.export_csv()
        out_dir = app.config["OUTPUT_DIR"]
        saved = None
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / EXPORT_FILE).write_text(content, encoding="utf-8", newline="")
            saved = str(out_dir / EXPORT_FILE)
        except OSError:
            pass  # the download still works if the folder is read-only
        headers = {"Content-Disposition": f"attachment; filename={EXPORT_FILE}"}
        if saved:
            headers["X-Saved-To"] = saved
        return Response(content, mimetype="text/csv", headers=headers)

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("message.html", title="Not found",
                               message="There is no current application with that ID."), 404

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("Content-Security-Policy",
                                    "default-src 'self'; script-src 'self'; style-src 'self'; "
                                    "img-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    return app

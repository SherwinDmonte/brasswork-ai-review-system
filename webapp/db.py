"""SQLite store for staff decisions: an append-only history of decision events.

Decisions are kept here, apart from the pipeline output and the drafts: a draft
is never changed by a decision, and a decision is never derived from a draft.
Every change of mind is a new row; the current decision for an application is
its latest row. UPDATE and DELETE are refused by triggers, so history cannot be
rewritten even by mistake. All queries are parameterised.
"""

from __future__ import annotations

import csv
import io
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

DECISIONS = {
    "book_induction": "Book an induction",
    "ask_more_info": "Ask for more information",
    "decline": "Decline",
}
MAX_REASON_CHARS = 2000
MAX_REVIEWER_CHARS = 100
EXPORT_COLUMNS = ("application_id", "decision", "reason", "reviewer", "decided_at", "is_current")

SCHEMA = """
CREATE TABLE IF NOT EXISTS decision_events (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id TEXT NOT NULL,
    decision       TEXT NOT NULL CHECK (decision IN ('book_induction', 'ask_more_info', 'decline')),
    reason         TEXT NOT NULL DEFAULT '',
    reviewer       TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    CHECK (decision <> 'decline' OR length(trim(reason)) > 0)
);
CREATE INDEX IF NOT EXISTS idx_decision_events_app ON decision_events (application_id, id);
CREATE TRIGGER IF NOT EXISTS decision_events_no_update BEFORE UPDATE ON decision_events
BEGIN SELECT RAISE(ABORT, 'decision history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS decision_events_no_delete BEFORE DELETE ON decision_events
BEGIN SELECT RAISE(ABORT, 'decision history is append-only'); END;
"""


class DecisionError(ValueError):
    """A decision that cannot be recorded; the message is shown to the reviewer."""


@dataclass(frozen=True)
class DecisionEvent:
    id: int
    application_id: str
    decision: str
    reason: str
    reviewer: str
    created_at: str

    @property
    def label(self) -> str:
        return DECISIONS.get(self.decision, self.decision)


def _clean(value: str | None) -> str:
    return " ".join((value or "").split()) if value is not None else ""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DecisionStore:
    def __init__(self, path: Path, clock=_now):
        self.path = path
        self.clock = clock
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _query(self, sql: str, params: tuple = ()) -> list[DecisionEvent]:
        conn = self._connect()
        try:
            return [DecisionEvent(**dict(row)) for row in conn.execute(sql, params)]
        finally:
            conn.close()

    # ---------------------------------------------------------------- writing

    def record(self, application_id: str, decision: str, reason: str | None, reviewer: str | None) -> DecisionEvent:
        """Validate and append one decision. Raises DecisionError with a readable message."""
        decision = (decision or "").strip()
        reason_text = (reason or "").strip()
        reviewer_text = _clean(reviewer)
        if decision not in DECISIONS:
            raise DecisionError("Choose one of the three decisions.")
        if not reviewer_text:
            raise DecisionError("Enter your name, so the history shows who decided.")
        if decision == "decline" and not reason_text:
            raise DecisionError("A decline needs a reason.")
        if len(reason_text) > MAX_REASON_CHARS:
            raise DecisionError(f"The reason is too long (at most {MAX_REASON_CHARS} characters).")
        if len(reviewer_text) > MAX_REVIEWER_CHARS:
            raise DecisionError(f"The name is too long (at most {MAX_REVIEWER_CHARS} characters).")

        conn = self._connect()
        try:
            with conn:
                cursor = conn.execute(
                    "INSERT INTO decision_events (application_id, decision, reason, reviewer, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (application_id, decision, reason_text, reviewer_text, self.clock()),
                )
            event_id = cursor.lastrowid
        finally:
            conn.close()
        return self._query("SELECT * FROM decision_events WHERE id = ?", (event_id,))[0]

    # ---------------------------------------------------------------- reading

    def history(self, application_id: str) -> list[DecisionEvent]:
        """All events for one application, newest first."""
        return self._query("SELECT * FROM decision_events WHERE application_id = ? ORDER BY id DESC",
                           (application_id,))

    def current(self) -> dict[str, DecisionEvent]:
        """The latest event per application."""
        events = self._query(
            "SELECT * FROM decision_events WHERE id IN "
            "(SELECT MAX(id) FROM decision_events GROUP BY application_id)"
        )
        return {e.application_id: e for e in events}

    def all_events(self) -> list[DecisionEvent]:
        return self._query("SELECT * FROM decision_events ORDER BY application_id, id")

    # ---------------------------------------------------------------- export

    def export_csv(self) -> str:
        """decisions.csv: every event (the whole history), with is_current marking the latest."""
        current_ids = {e.id for e in self.current().values()}
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(EXPORT_COLUMNS)
        for e in self.all_events():
            writer.writerow([_safe_cell(e.application_id), e.decision, _safe_cell(e.reason),
                             _safe_cell(e.reviewer), e.created_at, "true" if e.id in current_ids else "false"])
        return buffer.getvalue()


def _safe_cell(value: str) -> str:
    """Stop spreadsheet programs from running text that starts like a formula."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value

"""Tests for the review web app (Flask test client, offline pipeline output)."""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from pathlib import Path

import pytest

from brasswork.pipeline import run_pipeline
from webapp import create_app
from webapp.__main__ import build_parser
from webapp.data import load_review_data
from webapp.db import DecisionError, DecisionStore

PROJECT_ROOT = Path(__file__).resolve().parent.parent
XSS_IDS = ("APP-43224", "APP-61534")


@pytest.fixture(scope="module")
def output_dir(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("output")
    run_pipeline(PROJECT_ROOT / "data", folder, offline=True)
    return folder


@pytest.fixture
def app(output_dir, tmp_path):
    app = create_app(output_dir, tmp_path / "decisions.db", secret_key="test")
    app.config["TESTING"] = True
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def _ids(html: str) -> list[str]:
    return re.findall(r'href="/applications/(APP-[^"]+)"', html)


def _token(client, app_id: str) -> str:
    html = client.get(f"/applications/{app_id}").get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def _decide(client, app_id, decision, reason="", reviewer="Asha", token=None, follow=True):
    data = {"decision": decision, "reason": reason, "reviewer": reviewer,
            "csrf_token": token if token is not None else _token(client, app_id)}
    return client.post(f"/applications/{app_id}/decisions", data=data, follow_redirects=follow)


def _first_id(output_dir: Path) -> str:
    line = (output_dir / "current_applications.jsonl").read_text(encoding="utf-8").splitlines()[0]
    return json.loads(line)["application_id"]


# --------------------------------------------------------------------------- list and filters


def test_list_shows_every_current_application(client, output_dir):
    data = load_review_data(output_dir)
    html = client.get("/").get_data(as_text=True)
    assert len(_ids(html)) == len(data.items) == 205
    assert "205 current applications" in html


def test_filters(client, output_dir):
    data = load_review_data(output_dir)
    flagged = {i.application_id for i in data.items if i.needs_review}
    assert set(_ids(client.get("/?review=yes").get_data(as_text=True))) == flagged

    failing = {i.application_id for i in data.items if i.rule_counts["fail"]}
    assert set(_ids(client.get("/?checks=fail").get_data(as_text=True))) == failing

    metal = {i.application_id for i in data.items if "METAL" in i.requested_areas}
    assert set(_ids(client.get("/?area=METAL").get_data(as_text=True))) == metal

    one = data.items[0]
    assert _ids(client.get(f"/?q={one.application_id.lower()}").get_data(as_text=True)) == [one.application_id]
    assert "No applications match" in client.get("/?q=zzzz-no-such-text").get_data(as_text=True)


def test_decision_filter_and_sort(client, output_dir):
    app_id = _first_id(output_dir)
    _decide(client, app_id, "ask_more_info", "Which weekend suits you?")
    assert _ids(client.get("/?decision=ask_more_info").get_data(as_text=True)) == [app_id]
    assert app_id not in _ids(client.get("/?decision=undecided").get_data(as_text=True))
    assert _ids(client.get("/?decision=decline").get_data(as_text=True)) == []

    ids = _ids(client.get("/?sort=id").get_data(as_text=True))
    assert ids == sorted(ids)


def test_missing_output_folder_shows_instructions(tmp_path):
    client = create_app(tmp_path / "nothing", tmp_path / "d.db").test_client()
    response = client.get("/")
    assert response.status_code == 200
    assert "Run the pipeline first" in response.get_data(as_text=True)


# --------------------------------------------------------------------------- detail


def test_detail_labels_the_draft_and_shows_rules(client, output_dir):
    app_id = _first_id(output_dir)
    html = client.get(f"/applications/{app_id}").get_data(as_text=True)
    assert "AI DRAFT — not a decision" in html
    assert "Drafted by: <strong>offline</strong>" in html
    assert "Rule results" in html and "area_open" in html
    assert "Your decision" in html and "Decision history" in html
    # no decision is pre-selected
    assert "checked" not in html.split('id="decision-form"')[1].split("</form>")[0]


def test_unknown_application_is_404(client):
    assert client.get("/applications/APP-00000").status_code == 404
    assert client.post("/applications/APP-00000/decisions", data={}).status_code == 404


@pytest.mark.parametrize("app_id", XSS_IDS)
def test_applicant_html_is_escaped(client, app_id):
    html = client.get(f"/applications/{app_id}").get_data(as_text=True)
    assert "<img" not in html and "<script" not in html.replace('<script src="/static/app.js"></script>', "")
    assert 'href="javascript' not in html.lower()
    assert "&lt;" in html


def test_security_headers(client):
    response = client.get("/")
    assert "script-src 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"


# --------------------------------------------------------------------------- decisions


def test_decline_needs_a_reason(client, output_dir, app):
    app_id = _first_id(output_dir)
    response = _decide(client, app_id, "decline", reason="   ")
    assert response.status_code == 400
    assert "A decline needs a reason." in response.get_data(as_text=True)
    assert app.extensions["decision_store"].history(app_id) == []


def test_invalid_decisions_are_refused(client, output_dir, app):
    app_id = _first_id(output_dir)
    assert _decide(client, app_id, "approve").status_code == 400
    assert _decide(client, app_id, "book_induction", reviewer=" ").status_code == 400
    assert _decide(client, app_id, "book_induction", token="wrong").status_code == 400
    assert app.extensions["decision_store"].history(app_id) == []


def test_decisions_are_kept_as_history(client, output_dir):
    app_id = _first_id(output_dir)
    _decide(client, app_id, "ask_more_info", "Please confirm your Saturday times.")
    _decide(client, app_id, "decline", "Applies for an area that is closed this term.", reviewer="Ben")
    html = _decide(client, app_id, "book_induction", "Times confirmed.").get_data(as_text=True)
    history = html.split("Decision history")[1]
    order = [history.index(label) for label in ("Book an induction", "Decline", "Ask for more information")]
    assert order == sorted(order)  # newest first, nothing lost
    assert "Recorded: Book an induction." in html


def test_decision_does_not_change_the_draft(client, output_dir):
    app_id = _first_id(output_dir)
    before = (output_dir / "drafts.jsonl").read_bytes()
    _decide(client, app_id, "decline", "No guardian details.")
    assert (output_dir / "drafts.jsonl").read_bytes() == before


def test_store_is_append_only(tmp_path):
    store = DecisionStore(tmp_path / "d.db")
    store.record("APP-1", "book_induction", "", "Asha")
    conn = sqlite3.connect(tmp_path / "d.db")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE decision_events SET decision = 'decline'")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM decision_events")
    with pytest.raises(sqlite3.DatabaseError):  # database-level check, not only the form
        conn.execute("INSERT INTO decision_events (application_id, decision, reason, reviewer, created_at) "
                     "VALUES ('APP-1', 'decline', '  ', 'x', 'now')")
    conn.close()
    with pytest.raises(DecisionError):
        store.record("APP-1", "decline", "", "Asha")


# --------------------------------------------------------------------------- export


def test_export_has_full_history_and_is_saved(client, output_dir, app):
    app_id = _first_id(output_dir)
    _decide(client, app_id, "ask_more_info", "Which day?")
    _decide(client, app_id, "decline", '=HYPERLINK("http://x") and, "quotes"\nline two')
    response = client.get("/export/decisions.csv")
    assert response.mimetype == "text/csv"
    rows = list(csv.DictReader(io.StringIO(response.get_data(as_text=True))))
    assert list(rows[0]) == ["application_id", "decision", "reason", "reviewer", "decided_at", "is_current"]
    assert [(r["decision"], r["is_current"]) for r in rows] == [("ask_more_info", "false"), ("decline", "true")]
    assert rows[1]["reason"].startswith("'=HYPERLINK")  # not run as a formula by spreadsheets
    assert "line two" in rows[1]["reason"]
    saved = (output_dir / "decisions.csv").read_text(encoding="utf-8")
    assert saved == response.get_data(as_text=True)
    (output_dir / "decisions.csv").unlink()


def test_export_with_no_decisions_has_header(client, output_dir):
    text = client.get("/export/decisions.csv").get_data(as_text=True)
    assert text == "application_id,decision,reason,reviewer,decided_at,is_current\n"
    (output_dir / "decisions.csv").unlink()


# --------------------------------------------------------------------------- other pages and start-up


def test_rejected_and_superseded_page(client, output_dir):
    html = client.get("/other").get_data(as_text=True)
    rejected = list(csv.DictReader((output_dir / "rejected.csv").open(encoding="utf-8")))
    assert f"Rejected ({len(rejected)})" in html


def test_damaged_files_are_reported_not_fatal(tmp_path, output_dir):
    folder = tmp_path / "out"
    folder.mkdir()
    for name in ("current_applications.jsonl", "rule_checks.csv", "rejected.csv", "superseded.csv"):
        (folder / name).write_bytes((output_dir / name).read_bytes())
    (folder / "drafts.jsonl").write_text("not json\n", encoding="utf-8")
    client = create_app(folder, tmp_path / "d.db").test_client()
    html = client.get("/").get_data(as_text=True)
    assert "drafts.jsonl line 1 is not valid JSON" in html
    app_id = _first_id(output_dir)
    assert "No draft was found" in client.get(f"/applications/{app_id}").get_data(as_text=True)


def test_command_line_defaults():
    args = build_parser().parse_args([])
    assert args.host == "127.0.0.1"
    assert args.output == Path("output")
    assert build_parser().parse_args(["--output", "x", "--port", "5050"]).port == 5050

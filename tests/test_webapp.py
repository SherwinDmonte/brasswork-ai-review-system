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
    return re.findall(r'(?<!data-)href="/applications/(APP-[^"]+)"', html)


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
    html = client.get("/applications").get_data(as_text=True)
    assert len(_ids(html)) == len(data.items) == 205
    assert "205 current applications" in html


def test_filters(client, output_dir):
    data = load_review_data(output_dir)
    flagged = {i.application_id for i in data.items if i.needs_review}
    assert set(_ids(client.get("/applications?review=yes").get_data(as_text=True))) == flagged

    failing = {i.application_id for i in data.items if i.rule_counts["fail"]}
    assert set(_ids(client.get("/applications?checks=fail").get_data(as_text=True))) == failing

    metal = {i.application_id for i in data.items if "METAL" in i.requested_areas}
    assert set(_ids(client.get("/applications?area=METAL").get_data(as_text=True))) == metal

    one = data.items[0]
    assert _ids(client.get(f"/applications?q={one.application_id.lower()}").get_data(as_text=True)) == [one.application_id]
    assert "No applications match" in client.get("/applications?q=zzzz-no-such-text").get_data(as_text=True)


def test_decision_filter_and_sort(client, output_dir):
    app_id = _first_id(output_dir)
    _decide(client, app_id, "ask_more_info", "Which weekend suits you?")
    assert _ids(client.get("/applications?decision=ask_more_info").get_data(as_text=True)) == [app_id]
    assert app_id not in _ids(client.get("/applications?decision=undecided").get_data(as_text=True))
    assert _ids(client.get("/applications?decision=decline").get_data(as_text=True)) == []

    ids = _ids(client.get("/applications?sort=id").get_data(as_text=True))
    assert ids == sorted(ids)


def test_landing_page_shows_overview(client, output_dir):
    html = client.get("/").get_data(as_text=True)
    assert "A person decides." in html
    assert 'data-count="205"' in html            # current applications
    assert "0 of 205 decided" in html
    app_id = _first_id(output_dir)
    _decide(client, app_id, "ask_more_info", reason="more")
    assert "1 of 205 decided" in client.get("/").get_data(as_text=True)


def test_detail_links_to_next_undecided(client, output_dir):
    app_id = _first_id(output_dir)
    html = client.get(f"/applications/{app_id}").get_data(as_text=True)
    nxt = re.search(r'id="next-undecided" href="/applications/([^"]+)"', html).group(1)
    assert nxt != app_id
    assert "205 left to decide" in html


def test_missing_output_folder_shows_instructions(tmp_path):
    client = create_app(tmp_path / "nothing", tmp_path / "d.db").test_client()
    for page in ("/", "/applications"):
        response = client.get(page)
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


def test_unusual_application_id_can_be_opened_and_decided(tmp_path) -> None:
    """IDs come from the input file; one with '/' or markup must still work (and be escaped)."""
    data = tmp_path / "data"
    data.mkdir()
    lines = (PROJECT_ROOT / "data" / "applications.jsonl").read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    record["application_id"] = "APP/1 <b>x</b>"
    (data / "applications.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    (data / "areas.json").write_bytes((PROJECT_ROOT / "data" / "areas.json").read_bytes())
    out = tmp_path / "out"
    run_pipeline(data, out, offline=True)

    app = create_app(out, tmp_path / "d.db", secret_key="test")
    client = app.test_client()
    html = client.get("/applications").get_data(as_text=True)
    link = re.search(r'(?<!data-)href="(/applications/[^"]+)"', html).group(1)
    page = client.get(link)
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "<b>x</b>" not in text and "&lt;b&gt;x&lt;/b&gt;" in text
    assert "application_id has unusual characters" in text
    token = re.search(r'name="csrf_token" value="([^"]+)"', text).group(1)
    action = re.search(r'action="([^"]+/decisions)"', text).group(1)
    response = client.post(action, data={"decision": "ask_more_info", "reason": "check ID",
                                         "reviewer": "Asha", "csrf_token": token}, follow_redirects=True)
    assert response.status_code == 200 and "Recorded: Ask for more information." in response.get_data(as_text=True)
    assert app.extensions["decision_store"].history("APP/1 <b>x</b>")[0].decision == "ask_more_info"


def test_progress_percent_shows_a_first_decision():
    from webapp.app import _percent
    assert _percent(0, 205) == 0 and _percent(0, 0) == 0
    assert _percent(1, 205) == 0.5          # not rounded down to 0
    assert _percent(103, 205) == 50 and _percent(205, 205) == 100

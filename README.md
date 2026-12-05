# Brasswork AI Review System

A tool for Brasswork Makerspace staff. It reads applications to use the workshop's work areas,
checks each one against the makerspace's rules, drafts a short note for the reviewer, and (from
v1.0) gives staff a small local web app where they read the draft and make the decision themselves.

> **The model drafts. A person decides.** Nothing in this tool decides anything about an applicant.

**Status:** the pipeline works end to end offline (`v0.1`) and with a language model. The review
web app and the evaluation script follow. See [`tasks.md`](tasks.md) for the plan and
progress and [`CHANGELOG.md`](CHANGELOG.md) for what has changed.

## Requirements

- Python 3.11 or newer (`python --version`)
- Git

No API key, account or internet connection is needed for offline mode.

## Setup

```bash
git clone https://github.com/SherwinDmonte/brasswork-ai-review-system.git
cd brasswork-ai-review-system
python -m venv .venv
```

Activate the virtual environment:

| System | Command |
|---|---|
| Windows (PowerShell) | `.venv\Scripts\Activate.ps1` |
| Windows (cmd) | `.venv\Scripts\activate.bat` |
| macOS / Linux | `source .venv/bin/activate` |

Then install the dependencies:

```bash
pip install -r requirements-dev.txt
```

(`requirements.txt` alone is enough to run the tool; `-dev` adds `pytest`.)

## Run the pipeline (offline)

```bash
python -m brasswork --input data --output output --offline
```

Expected summary for the provided data:

```
Read 210 lines: 205 current applications, 4 rejected, 1 superseded.
Rule checks: 775 pass, 184 fail, 3 unclear.
Drafts: 205 written, 26 flagged for a person to read.
```

Any folder with an `applications.jsonl` and an `areas.json` in the same format can be used as
`--input`.

| Option | Meaning |
|---|---|
| `--input` | Folder containing `applications.jsonl` and `areas.json` |
| `--output` | Folder for the result files (created if missing) |
| `--offline` | Draft without a language model: no network calls, no API key |
| `--as-of` | Judge ages and inductions on this date (default: `as_of` in `areas.json`) |

Exit codes: `0` success (bad lines are reported, never fatal), `2` the input folder can't be used
(missing `applications.jsonl` / `areas.json`, or an unreadable `areas.json`).

## Run the pipeline with a language model

Drafting uses any **OpenAI-compatible chat completions API**, configured with three environment
variables (names in [`.env.example`](.env.example)):

| Variable | Meaning |
|---|---|
| `LLM_BASE_URL` | API base URL; the tool calls `{LLM_BASE_URL}/chat/completions` |
| `LLM_MODEL` | Model name |
| `LLM_API_KEY` | API key (leave empty for a local runtime such as Ollama) |

Set them in your shell, or copy `.env.example` to `.env` in the folder you run the command from
(the project folder) and fill it in. `.env` is git-ignored, only `./.env` is read, and real
environment variables take precedence over it. Then run without `--offline`:

```bash
python -m brasswork --input data --output output
```

Examples (all have free options):

| Provider | `LLM_BASE_URL` | `LLM_MODEL` (example) |
|---|---|---|
| Google Gemini (free tier, key from aistudio.google.com) | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-2.5-flash` |
| Groq (free tier) | `https://api.groq.com/openai/v1` | `llama-3.1-8b-instant` |
| Ollama (local, no key) | `http://localhost:11434/v1` | `qwen2.5:3b-instruct` |

Optional: `LLM_REQUESTS_PER_MINUTE` paces requests to stay under a free-tier rate limit (e.g. `8`);
`LLM_TIMEOUT` (seconds, default 60) and `LLM_MAX_RETRIES` (default 4).

How model drafting behaves:

- Only the applicant's `experience` and `project_idea`, the requested areas and the pass/fail/unclear
  outcome of each rule check are sent. No name, contact details, date of birth, guardian or
  emergency contact is ever sent.
- The model's answer is checked in code: tags outside the allowed list are dropped, evidence
  quotes that are not exact copies are dropped, decision language ("approved", "decline") is
  removed, and the model can add review reasons but never remove the ones found by code.
- If the model fails for an application (network error, bad JSON), that draft falls back to the
  offline drafter with `drafted_by: "offline_fallback"`. After 5 failures in a row the model is not
  called again in that run. The run never stops.
- If the three variables are missing, the command stops with exit code 2 and a message, so an
  offline run is never mistaken for a model run.

## Output files

| File | Contents |
|---|---|
| `rejected.csv` | `line_number, application_id, reason` — lines that can't be used (line numbers count from 1) |
| `superseded.csv` | `application_id, replaced_by` — earlier submissions from someone who applied again |
| `rule_checks.csv` | `application_id, area_id, check, result, detail` — for every requested area, one row each for `area_open`, `age`, `induction`, `availability` (closed or unknown areas: `area_open` only). `result` is `pass`, `fail` or `unclear`; for `induction`, `pass` means a valid induction is already on record |
| `drafts.jsonl` | One reviewer note per current application: `application_id, tags, summary, suggested_areas, evidence, questions_for_staff, needs_review, review_reasons, drafted_by, model` |
| `current_applications.jsonl` | Extra: the current applications with their data issues, for the review app |
| `eval.md`, `eval_results/` | Written by `scripts/evaluate.py`, not by the pipeline (see below) |
| `decisions.csv` | Written by the review app's export (see below), not by the pipeline |
| `run_log.json` | Extra: mode, model, drafts per source, fallbacks with errors, guardrail changes, seconds per model draft (no applicant data, no key) |

`needs_review` means "a person should read the original application closely". It is never a
decision. Rule checks are always done in Python code, never by a model.

## Review applications in the web app

After running the pipeline, start the local review app with one command:

```bash
python -m webapp --output output
```

Then open <http://127.0.0.1:5000/>. Options: `--port 5050` if 5000 is taken, `--db FILE` for
the decision database (default `instance/decisions.db`). The app listens on this computer only.

- **List:** every current application, with rule-check counts, the "read closely" flag and the
  staff decision. You can search (ID, name, email, text) and filter by area, channel, flag, rule
  results and decision, and sort.
- **Detail:** the full application (with any data issues the pipeline found), the rule results
  from `rule_checks.csv`, and the draft in a separate box marked **AI DRAFT — not a decision**.
- **Decision:** *Book an induction*, *Ask for more information* or *Decline* (a decline needs a
  reason), plus your name. Nothing is pre-selected and nothing is filled in from the draft.
- **History:** every decision is a new row in SQLite; earlier ones are never changed or deleted.
  The current decision is the latest one. Decisions are stored apart from the pipeline output, and
  the drafts are never changed.
- **Export:** *Export decisions.csv* downloads every decision (the whole history, with
  `is_current` marking the latest) and also saves it as `decisions.csv` in the output folder.
  Columns: `application_id, decision, reason, reviewer, decided_at` (UTC), `is_current`.

If the pipeline is run again while the app is open, reload the page to see the new output.
Applicant text is always shown as plain text, so HTML or scripts in an application cannot run.

## Evaluate the drafting step

`scripts/evaluate.py` drafts every application in `data/labelled_sample.jsonl` several times with
the same drafting code as the pipeline and compares the tags and the `needs_review` flag with the
staff member's labels.

```bash
python scripts/evaluate.py --offline     # offline drafter, no network
python scripts/evaluate.py               # the model from the LLM_* settings (90 requests with --runs 3)
python scripts/evaluate.py --render-only # rebuild eval.md from the saved results
```

Options: `--runs N` (default 3), `--label NAME` (default `offline` or `llm-<model>`),
`--sample FILE`, `--output DIR` (default `output`).

Each run saves its raw per-sample records to `output/eval_results/<label>.json`, and
`output/eval.md` is rebuilt from all saved results. That way offline, hosted and local models
appear side by side. The report shows tag precision/recall/F1 and exact matches, `needs_review`
accuracy with a confusion matrix, the samples that go wrong, how much the answers change between
runs, and time per draft. Every number is computed by the script.

The offline drafter's keyword rules were written with this sample in view, so its score here is
optimistic; `eval.md` says so next to the numbers.

## Run the tests

```bash
python -m pytest
```

The tests include a full offline run with all network access blocked, a run on a second,
different dataset in the same format, and a checksum check that the provided `data/` files are
unchanged.

# Brasswork AI Review System

A tool for Brasswork Makerspace staff. It reads applications to use the workshop's work areas,
checks each one against the makerspace's rules, drafts a short note for the reviewer, and (from
v1.0) gives staff a small local web app where they read the draft and make the decision themselves.

> **The model drafts. A person decides.** Nothing in this tool decides anything about an applicant.

**Status:** `v0.1` — the pipeline works end to end in offline mode. Language-model drafting, the
review web app and the evaluation script follow. See [`tasks.md`](tasks.md) for the plan and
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

In `v0.1`, running without `--offline` prints a warning and drafts offline; language-model drafting
arrives in a later version.

## Output files

| File | Contents |
|---|---|
| `rejected.csv` | `line_number, application_id, reason` — lines that can't be used (line numbers count from 1) |
| `superseded.csv` | `application_id, replaced_by` — earlier submissions from someone who applied again |
| `rule_checks.csv` | `application_id, area_id, check, result, detail` — for every requested area, one row each for `area_open`, `age`, `induction`, `availability` (closed or unknown areas: `area_open` only). `result` is `pass`, `fail` or `unclear`; for `induction`, `pass` means a valid induction is already on record |
| `drafts.jsonl` | One reviewer note per current application: `application_id, tags, summary, suggested_areas, evidence, questions_for_staff, needs_review, review_reasons, drafted_by, model` |
| `current_applications.jsonl` | Extra: the current applications with their data issues, for the review app |

`needs_review` means "a person should read the original application closely". It is never a
decision. Rule checks are always done in Python code, never by a model.

## Run the tests

```bash
python -m pytest
```

The tests include a full offline run with all network access blocked, a run on a second,
different dataset in the same format, and a checksum check that the provided `data/` files are
unchanged.

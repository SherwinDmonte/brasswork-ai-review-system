# Brasswork AI Review System

A tool for Brasswork Makerspace staff. It reads applications to use the workshop's work areas,
checks each one against the makerspace's rules, drafts a short note for the reviewer with a
language model, and gives staff a small local web app where they read the draft and make the
decision themselves.

> **The model drafts. A person decides.** Nothing in this tool decides anything about an applicant.

**Status:** under development. See [`tasks.md`](tasks.md) for the plan and progress, and
[`CHANGELOG.md`](CHANGELOG.md) for what has changed.

## Requirements

- Python 3.11 or newer
- Git

## Setup

```bash
git clone https://github.com/SherwinDmonte/brasswork-ai-review-system.git
cd brasswork-ai-review-system
python -m venv .venv
# Windows:          .venv\Scripts\activate
# macOS / Linux:    source .venv/bin/activate
pip install -r requirements-dev.txt
```

## Running the tests

```bash
python -m pytest
```

## Usage

*Review app and evaluation instructions will be added as each part is built.*

### Pipeline

```bash
python -m brasswork --input data --output output [--offline] [--as-of YYYY-MM-DD]
```

| Option | Meaning |
|---|---|
| `--input` | Folder containing `applications.jsonl` and `areas.json` |
| `--output` | Folder for the result files (created if missing) |
| `--offline` | Draft without a language model: no network calls, no API key |
| `--as-of` | Judge ages and inductions on this date (default: `as_of` in `areas.json`) |

Exit codes: `0` success (bad lines are reported, not fatal), `2` the input folder can't be used.

Files written so far:

| File | Contents |
|---|---|
| `rejected.csv` | `line_number, application_id, reason` — lines that can't be used (line numbers count from 1) |
| `superseded.csv` | `application_id, replaced_by` — earlier submissions from someone who applied again |
| `rule_checks.csv` | `application_id, area_id, check, result, detail` — one row per requested area for each of `area_open`, `age`, `induction`, `availability` (closed or unknown areas: `area_open` only); `result` is `pass`, `fail` or `unclear` |

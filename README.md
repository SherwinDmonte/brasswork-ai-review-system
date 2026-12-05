# Brasswork AI Review System

A tool for Brasswork Makerspace staff. It reads applications to use the workshop's work areas,
checks each one against the makerspace's rules, drafts a short note for the reviewer, and (from
v1.0) gives staff a small local web app where they read the draft and make the decision themselves.

> **The model drafts. A person decides.** Nothing in this tool decides anything about an applicant.

**Status:** the pipeline works end to end offline (`v0.1`) and with a hosted or local language
model; the review web app and the evaluation script are done. See [`tasks.md`](tasks.md) for the plan and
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
python -m brasswork --input data --output my_output --offline
```

Use a new folder such as `my_output`: the repository's `output/` folder holds the committed model
run, and writing to it would replace those drafts with offline ones.

Expected summary for the provided data:

```
Read 210 lines: 205 current applications, 4 rejected, 1 superseded.
Rule checks: 775 pass, 184 fail, 3 unclear.
Drafts: 205 written, 27 flagged for a person to read.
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
python -m brasswork --input data --output my_output
```

Examples (all have free options):

| Provider | `LLM_BASE_URL` | `LLM_MODEL` (example) |
|---|---|---|
| Google Gemini (free tier, key from aistudio.google.com) | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-2.5-flash` |
| Groq (free tier) | `https://api.groq.com/openai/v1` | `llama-3.1-8b-instant` |
| Ollama (local, no key) | `http://localhost:11434/v1` | `qwen2.5:3b-instruct` |

Optional: `LLM_REQUESTS_PER_MINUTE` paces requests to stay under a free-tier rate limit (e.g. `8`);
`LLM_TIMEOUT` (seconds, default 60) and `LLM_MAX_RETRIES` (default 4).

Optional batching: `--batch-size 10` puts up to 10 applications in one request, so a free-tier
daily request limit lasts about four times longer (the 205 applications take about 45 requests
instead of 205). Applications whose text the code flags (instructions to the model or reviewer,
HTML/script, no readable words, another language, sensitive topics, questions) are always sent
alone, so they can never influence another applicant's draft. Each batched answer is matched back
by a short ref (`A1`…`A10`; application IDs are not sent) and checked against that applicant's own
text; an applicant missing from the answer, or in a failed batch, is retried alone before falling
back. The default `--batch-size 1` sends one application per request.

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

## Model used

The committed `output/` was drafted with **`qwen/qwen3.8-27b` on Groq's free tier**
(OpenAI-compatible endpoint `https://api.groq.com/openai/v1`, temperature 0, JSON mode) with
`--batch-size 5`: 190 applications in 38 requests of five, and the 15 applications whose text the
code flags sent alone. All 205 drafts came from the model (no fallbacks, no retries); see
`output/run_log.json`. To reproduce, set the three `LLM_*` variables for Groq, then:

```bash
LLM_MODEL=qwen/qwen3.8-27b LLM_REQUESTS_PER_MINUTE=1.2 python -m brasswork --input data --output output --batch-size 5
```

Why this setup: Gemini's free daily quotas ran out (`gemini-2.5-flash` during the second full run;
`gemini-3.5-flash` allows only 20 requests per day, fewer than even a batched run needs), and Groq's free tier for this model allows 8,000
tokens and only 1,000 *output* tokens per minute and about 200,000 tokens per day. Batches of five
keep each request under the output limit and the whole run (about 87,000 tokens) within the daily
limit. The output limit, not the model, sets the pace: the run took about 50 minutes.

Results on the labelled sample, copied from [`output/eval.md`](output/eval.md) (30 samples × 3 runs
each):

| Configuration | Tag micro F1 | Exact tag match | needs_review accuracy | needs_review recall | Median time/draft |
|---|---|---|---|---|---|
| **`qwen/qwen3.8-27b`, Groq, batches of 5 (used for `output/`)** | 97.7% | 93.3% | 100.0% | 100.0% | 10.08 s* |
| `gemini-3.5-flash`, batches of 10 | 98.4% | 95.6% | 100.0% | 100.0% | 2.46 s |
| `gemini-2.5-flash`, one per request | 92.0% | 75.6% | 100.0% | 100.0% | 7.59 s |
| `qwen2.5:3b-instruct`, local, one per request | 82.2% | 71.1% | 70.0% | 100.0% | 14.87 s |
| offline drafter | 100.0% | 100.0% | 100.0% | 100.0% | 0.25 ms |

\* Mostly waiting for Groq's per-minute output limit; a single request takes about half a second.

The offline drafter's score is optimistic: its keyword rules were written with this sample in
view. The two models used in batches score higher than `gemini-2.5-flash` used one at a time, but
they are also newer and larger models, so this does not show that batching itself helps. Every
model's typical mistake is adding a plausible extra tag (`repair` for someone who repairs radios,
`electronics` for "pair my code with hardware"); none missed an application the staff member
flagged.

## Bonus: local model

The same pipeline runs against a local model through [Ollama](https://ollama.com), with no key and
no internet:

```bash
ollama pull qwen2.5:3b-instruct
# PowerShell: $env:LLM_BASE_URL="http://localhost:11434/v1"; $env:LLM_MODEL="qwen2.5:3b-instruct"; $env:LLM_API_KEY=""
export LLM_BASE_URL=http://localhost:11434/v1 LLM_MODEL=qwen2.5:3b-instruct LLM_API_KEY= LLM_TIMEOUT=180
python -m brasswork --input data --output output_local
python scripts/evaluate.py   # saved as local-qwen2.5-3b-instruct
```

| | |
|---|---|
| Model | `qwen2.5:3b-instruct` (Ollama ID `357c53fb659c`): Qwen2.5 3B Instruct, 3.1B parameters, context 32,768 |
| Quantisation | Q4_K_M (1.9 GB on disk) |
| Settings | temperature 0, JSON mode, same prompt and guardrails as the hosted model |
| Runtime | Ollama 0.40.21 (OpenAI-compatible endpoint `/v1/chat/completions`) |
| Hardware | Laptop: Intel Core i5-1235U (10 cores / 12 threads), 7.7 GB RAM, Intel Iris Xe integrated graphics (no CUDA GPU, so inference runs on the CPU), Windows 11 |
| Time per draft | median 14.87 s, mean 15.56 s, 95th percentile 21.96 s, max 33.45 s (90 drafts; a hosted-model pipeline run was in progress on the same laptop, mostly waiting on the network) |
| Fallbacks | 0 of 90 |

Compared with the hosted `gemini-2.5-flash`, also one application per request (same 30 samples × 3
runs, numbers from `output/eval.md`):

- **Tags:** micro F1 82.2% vs 92.0%. The local model misses tags more often (e.g. one of two areas
  in "I've done some MIG welding … I fix friends' broken gadgets"), and adds `software` where the
  staff member did not.
- **"Needs a person" flag:** both catch every application the staff member flagged (recall 100%),
  but the local model also flags 27 of the 78 that did not need it (accuracy 70.0% vs 100.0%).
  That costs staff time but never hides an application.
- **Stability:** the local model gave the same tags in every run for 28/30 samples (Gemini
  27/30), but its flag changed between runs for 3 samples (Gemini 0).
- **Speed and cost:** about twice as slow per draft on this laptop, but free, private (nothing
  leaves the computer) and not limited by a daily quota.

For this data the hosted models are better drafters; the local model is a usable fallback when
the network or the quota is not available.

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

(`output` opens the committed model run; use `--output my_output` to review your own run.)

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

These add to the committed `output/eval.md`; to try the script without changing it, add
`--output my_output`.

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

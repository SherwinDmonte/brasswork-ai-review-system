<div align="center">

# ⚙️ Brasswork AI Review System

### The model drafts. A person decides.

A review tool for Brasswork Makerspace staff: it reads applications to use the workshop's work areas,
checks every one against the makerspace rules **in code**, writes a short **AI draft** for the
reviewer, and gives staff a local web app where **they** make the decision.

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1-000000?logo=flask&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-append--only-003B57?logo=sqlite&logoColor=white)
![Tests](https://img.shields.io/badge/tests-pytest-0A9EDC?logo=pytest&logoColor=white)
![Offline](https://img.shields.io/badge/offline_mode-no_key_needed-2ea44f)
![LLM](https://img.shields.io/badge/LLM-any_OpenAI--compatible_API-8b5cf6)

[**▶ Demo video**](https://drive.google.com/file/d/1nV5qaEwtinGbKQ-YeSFEbeu7JcijYtM7/view?usp=sharing) · [**Quick start**](#-quick-start) · [**Architecture**](#-architecture) · [**Screenshots**](#-screenshots) ·
[**Web app**](#-review-applications-in-the-web-app) · [**Model used**](#-model-used) · [**Evaluation**](#-evaluate-the-drafting-step) · [**Design**](DESIGN.md)

</div>

---

> 🎥 **Demo recording (under 3 minutes):** [watch the review app in use](https://drive.google.com/file/d/1nV5qaEwtinGbKQ-YeSFEbeu7JcijYtM7/view?usp=sharing)

<img src="docs/screenshots/landing.png" alt="Overview page of the review app: progress ring, summary cards, queue and requests per work area" width="100%">

## ✨ Highlights

| | |
|---|---|
| 🛡️ **The AI never decides** | Drafts are notes, shown in a box labelled *AI DRAFT — not a decision*. Only a staff member records *Book an induction*, *Ask for more information* or *Decline*. |
| 📏 **Rules in code, not in a model** | Area open, age, induction and availability are checked by Python and written to `rule_checks.csv` as `pass` / `fail` / `unclear`. |
| 🔒 **Private by design** | The model only sees the applicant's free text and the rule outcomes, never names, contacts, dates of birth or guardians. |
| 🧱 **Guardrails on every answer** | Tags outside the allowed list are dropped, quotes must be exact copies, decision words are removed, and the model can never clear a flag found by code. |
| 📴 **Works offline** | `--offline` drafts with keyword rules: no key, no network, same output files. |
| 📦 **Safe batching** | `--batch-size N` sends several applications per request; any application whose text looks risky is always sent alone. |
| 🧾 **Decisions are history** | Every decision is a new row in SQLite (triggers block edits and deletes) and can be exported to `decisions.csv`. |
| 🎨 **Modern review UI** | Landing overview, filters and search, dark/light theme, animations that respect *reduced motion*, keyboard shortcuts. Runs with a strict Content-Security-Policy and no inline scripts. |

## 📚 Contents

- [Quick start](#-quick-start)
- [Architecture](#-architecture)
- [Screenshots](#-screenshots)
- [Setup](#-setup)
- [Run the pipeline (offline)](#-run-the-pipeline-offline)
- [Run the pipeline with a language model](#-run-the-pipeline-with-a-language-model)
- [Model used](#-model-used)
- [Bonus: local model](#-bonus-local-model)
- [Output files](#-output-files)
- [Review applications in the web app](#-review-applications-in-the-web-app)
- [Evaluate the drafting step](#-evaluate-the-drafting-step)
- [Run the tests](#-run-the-tests)
- [Project layout](#-project-layout)

## 🚀 Quick start

```bash
git clone https://github.com/SherwinDmonte/brasswork-ai-review-system.git
cd brasswork-ai-review-system
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

python -m webapp --output output                       # review the committed model run
# open http://127.0.0.1:5000/
```

To produce your own run without any key: `python -m brasswork --input data --output my_output --offline`.

## 🏗️ Architecture

```mermaid
flowchart LR
    subgraph IN["📥 Input (data/, never modified)"]
        A[applications.jsonl]
        R[areas.json]
    end

    subgraph PIPE["⚙️ Pipeline · python -m brasswork"]
        L["Loader & validation<br/>loader.py · normalize.py"]
        D["De-duplication<br/>dedupe.py"]
        C["Rule checks in code<br/>rules.py · timeutil.py"]
        T["Risk triggers<br/>triggers.py"]
        DR{"Drafter<br/>drafter.py"}
        OFF["Offline drafter<br/>keyword rules"]
        LLM["LLM client<br/>any OpenAI-compatible API"]
        G["Guardrails<br/>guardrails.py"]
    end

    subgraph OUT["📤 Output folder"]
        REJ[rejected.csv]
        SUP[superseded.csv]
        RC[rule_checks.csv]
        DRF[drafts.jsonl]
        CUR[current_applications.jsonl]
        LOG[run_log.json]
    end

    subgraph APP["🖥️ Review app · python -m webapp"]
        W["Flask app<br/>landing · list · detail"]
        DB[("decisions.db<br/>append-only SQLite")]
        EX[decisions.csv]
    end

    STAFF(["👤 Staff reviewer"])

    A --> L
    R --> L
    L -- unusable lines --> REJ
    L --> D
    D -- earlier submissions --> SUP
    D --> C --> RC
    C --> T --> DR
    DR -- "--offline" --> OFF
    DR -- "free text + rule outcomes only" --> LLM
    LLM --> G
    OFF --> G
    G --> DRF
    D --> CUR
    DR --> LOG

    CUR --> W
    RC --> W
    DRF --> W
    REJ --> W
    SUP --> W
    STAFF <--> W
    W -- "every decision = new row" --> DB
    DB -- export --> EX
```

<details>
<summary><b>How one application is drafted (sequence)</b></summary>

```mermaid
sequenceDiagram
    autonumber
    participant P as Pipeline
    participant T as Triggers (code)
    participant M as Language model
    participant G as Guardrails (code)
    participant F as drafts.jsonl

    P->>T: experience + project idea + rule outcomes
    T-->>P: review reasons (instructions, HTML, other language, sensitive topics, …)
    alt text was flagged
        P->>M: sent alone (never batched)
    else not flagged
        P->>M: batched with up to N others, as refs A1…An (no IDs, no names)
    end
    M-->>G: JSON draft (tags, summary, evidence, questions)
    G->>G: drop unknown tags, inexact quotes, decision words
    G->>G: keep every review reason found by code
    alt answer missing or invalid
        G->>M: retry that application alone
        M-->>G: JSON draft, or failure → offline fallback
    end
    G->>F: draft labelled with drafted_by and model
    Note over F: A draft is a note. A staff member decides in the web app.
```

</details>

<details>
<summary><b>Evaluation flow</b></summary>

```mermaid
flowchart LR
    S[labelled_sample.jsonl] --> E["scripts/evaluate.py<br/>same drafting code"]
    E -- "N runs per sample" --> J["eval_results/LABEL.json"]
    J --> M["eval.md<br/>F1 · exact match · needs_review · stability · speed"]
```

</details>

## 📸 Screenshots

| Overview | Applications |
|---|---|
| <img src="docs/screenshots/landing.png" alt="Overview page" width="100%"> | <img src="docs/screenshots/applications.png" alt="Application list with filters" width="100%"> |
| **Application detail, AI draft and decision** | **Light theme** |
| <img src="docs/screenshots/detail.png" alt="Detail page with rule results, AI draft, decision form and history" width="100%"> | <img src="docs/screenshots/light-theme.png" alt="Application list in the light theme" width="100%"> |

<details>
<summary><b>What you are looking at</b></summary>

- **Overview:** progress ring, counts that link to filtered lists, the reviewer's queue, requests per work area, how the system works, and which model wrote the drafts.
- **Applications:** quick-filter chips, search (press <kbd>/</kbd>), filters for area, channel, flag, rule result and decision, and clickable rows.
- **Detail:** the full application with any data issues, rule results grouped by area, the AI draft in its own labelled box, the decision form (<kbd>1</kbd> <kbd>2</kbd> <kbd>3</kbd>), the decision history, and *Next undecided* (<kbd>n</kbd>).
- **Light theme:** the sun/moon button in the header; the choice is remembered.

</details>

## 🧰 Setup

**Requirements:** Python 3.11 or newer (`python --version`) and Git. No API key, account or internet connection is needed for offline mode.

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

## 📴 Run the pipeline (offline)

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
| `--batch-size` | Applications per model request, 1–20 (default 1; see below) |

Exit codes: `0` success (bad lines are reported, never fatal), `2` the input folder can't be used
(missing `applications.jsonl` / `areas.json`, or an unreadable `areas.json`), or the model settings
are missing.

## 🤖 Run the pipeline with a language model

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
| Groq (free tier) | `https://api.groq.com/openai/v1` | `qwen/qwen3.8-27b` |
| Ollama (local, no key) | `http://localhost:11434/v1` | `qwen2.5:3b-instruct` |

Optional: `LLM_REQUESTS_PER_MINUTE` paces requests to stay under a free-tier rate limit (e.g. `8`);
`LLM_TIMEOUT` (seconds, default 60) and `LLM_MAX_RETRIES` (default 4).

<details>
<summary><b>📦 Batching (<code>--batch-size</code>)</b></summary>

`--batch-size 10` puts up to 10 applications in one request, so a free-tier daily request limit
lasts about four times longer (the 205 applications take about 45 requests instead of 205).
Applications whose text the code flags (instructions to the model or reviewer, HTML/script, no
readable words, another language, sensitive topics, questions) are always sent alone, so they can
never influence another applicant's draft. Each batched answer is matched back by a short ref
(`A1`…`A10`; application IDs are not sent) and checked against that applicant's own text; an
applicant missing from the answer, or in a failed batch, is retried alone before falling back.
The default `--batch-size 1` sends one application per request. `run_log.json` records how many
requests were single, batched or retried alone.

</details>

<details open>
<summary><b>🛡️ How model drafting behaves</b></summary>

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

</details>

## 🧠 Model used

The committed `output/` was drafted with **`qwen/qwen3.8-27b` on Groq's free tier**
(OpenAI-compatible endpoint `https://api.groq.com/openai/v1`, temperature 0, JSON mode) with
`--batch-size 5`: 190 applications in 38 requests of five, and the 15 applications whose text the
code flags sent alone. All 205 drafts came from the model (no fallbacks, no retries); see
`output/run_log.json`. To reproduce, set the three `LLM_*` variables for Groq, then:

```bash
LLM_MODEL=qwen/qwen3.8-27b LLM_REQUESTS_PER_MINUTE=1.2 python -m brasswork --input data --output my_output --batch-size 5
```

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

<details>
<summary><b>Why this setup, and how to read the numbers</b></summary>

Gemini's free daily quotas ran out (`gemini-2.5-flash` during the second full run;
`gemini-3.5-flash` allows only 20 requests per day, fewer than even a batched run needs), and
Groq's free tier for this model allows 8,000 tokens and only 1,000 *output* tokens per minute and
about 200,000 tokens per day. Batches of five keep each request under the output limit and the
whole run (about 87,000 tokens) within the daily limit. The output limit, not the model, sets the
pace: the run took about 50 minutes.

The offline drafter's score is optimistic: its keyword rules were written with this sample in
view. The two models used in batches score higher than `gemini-2.5-flash` used one at a time, but
they are also newer and larger models, so this does not show that batching itself helps. Every
model's typical mistake is adding a plausible extra tag (`repair` for someone who repairs radios,
`electronics` for "pair my code with hardware"); none missed an application the staff member
flagged.

</details>

## 💻 Bonus: local model

The same pipeline runs against a local model through [Ollama](https://ollama.com), with no key and
no internet:

```bash
ollama pull qwen2.5:3b-instruct
# PowerShell: $env:LLM_BASE_URL="http://localhost:11434/v1"; $env:LLM_MODEL="qwen2.5:3b-instruct"; $env:LLM_API_KEY=""
export LLM_BASE_URL=http://localhost:11434/v1 LLM_MODEL=qwen2.5:3b-instruct LLM_API_KEY= LLM_TIMEOUT=180
python -m brasswork --input data --output output_local
python scripts/evaluate.py --output my_output   # saved as local-qwen2.5-3b-instruct
```

<details>
<summary><b>Model, hardware and comparison with a hosted model</b></summary>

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

</details>

## 📤 Output files

| File | Contents |
|---|---|
| `rejected.csv` | `line_number, application_id, reason` — lines that can't be used (line numbers count from 1) |
| `superseded.csv` | `application_id, replaced_by` — earlier submissions from someone who applied again |
| `rule_checks.csv` | `application_id, area_id, check, result, detail` — for every requested area, one row each for `area_open`, `age`, `induction`, `availability` (closed or unknown areas: `area_open` only). `result` is `pass`, `fail` or `unclear`; for `induction`, `pass` means a valid induction is already on record |
| `drafts.jsonl` | One reviewer note per current application: `application_id, tags, summary, suggested_areas, evidence, questions_for_staff, needs_review, review_reasons, drafted_by, model` |
| `current_applications.jsonl` | Extra: the current applications with their data issues, for the review app |
| `eval.md`, `eval_results/` | Written by `scripts/evaluate.py`, not by the pipeline (see below) |
| `decisions.csv` | Written by the review app's export (see below), not by the pipeline |
| `run_log.json` | Extra: mode, model, batch size, requests, drafts per source, fallbacks with errors, guardrail changes, seconds per model draft (no applicant data, no key) |

`needs_review` means "a person should read the original application closely". It is never a
decision. Rule checks are always done in Python code, never by a model.

## 🖥️ Review applications in the web app

After running the pipeline, start the local review app with one command:

```bash
python -m webapp --output output
```

(`output` opens the committed model run; use `--output my_output` to review your own run.)

Then open <http://127.0.0.1:5000/>. Options: `--port 5050` if 5000 is taken, `--db FILE` for
the decision database (default `instance/decisions.db`). The app listens on this computer only.

| Page | Route | What it shows |
|---|---|---|
| **Overview** | `/` | Progress ring, counts, the reviewer's queue, requests per work area, how it works, which model drafted |
| **Applications** | `/applications` | Every current application with rule-check counts, the "read closely" flag and the staff decision; search (ID, name, email, text), quick filters, filters by area, channel, flag, rule results and decision, and sorting |
| **Detail** | `/applications/<id>` | The full application (with any data issues), rule results grouped by area, the draft in a separate box marked **AI DRAFT — not a decision**, the decision form and the history |
| **Rejected & superseded** | `/other` | Lines that could not be used, and earlier submissions that were replaced |
| **Export** | `/export/decisions.csv` | Downloads every decision and saves `decisions.csv` in the output folder |

- **Decision:** *Book an induction*, *Ask for more information* or *Decline* (a decline needs a
  reason), plus your name. Nothing is pre-selected and nothing is filled in from the draft.
- **History:** every decision is a new row in SQLite; earlier ones are never changed or deleted.
  The current decision is the latest one. Decisions are stored apart from the pipeline output, and
  the drafts are never changed.
- **Export columns:** `application_id, decision, reason, reviewer, decided_at` (UTC), `is_current`
  (the whole history, with `is_current` marking the latest).

**Keyboard shortcuts:** <kbd>/</kbd> search · <kbd>1</kbd> <kbd>2</kbd> <kbd>3</kbd> choose a decision · <kbd>n</kbd> next undecided application.
The theme button switches between dark and light; animations are turned off when the system asks for
reduced motion, and every page works without JavaScript.

If the pipeline is run again while the app is open, reload the page to see the new output.
Applicant text is always shown as plain text, so HTML or scripts in an application cannot run; the
app also sends a strict Content-Security-Policy and checks a CSRF token on every decision.

## 📊 Evaluate the drafting step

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

Options: `--runs N` (default 3), `--batch-size N` (default 1), `--label NAME` (default `offline`,
`hosted-<model>` or `local-<model>`, with `-batchN` when batching), `--sample FILE`, `--output DIR`
(default `output`).

Each run saves its raw per-sample records to `output/eval_results/<label>.json`, and
`output/eval.md` is rebuilt from all saved results. That way offline, hosted and local models
appear side by side. The report shows tag precision/recall/F1 and exact matches, `needs_review`
accuracy with a confusion matrix, the samples that go wrong, how much the answers change between
runs, requests per run, and time per draft. Every number is computed by the script.

The offline drafter's keyword rules were written with this sample in view, so its score here is
optimistic; `eval.md` says so next to the numbers.

## ✅ Run the tests

```bash
python -m pytest
```

The tests include a full offline run with all network access blocked, a run on a second,
different dataset in the same format, fuzzing with hundreds of corrupted input lines (the web app
must open every one), batching against a fake model server, web app security checks (escaping,
CSRF, CSP, append-only history), and a checksum check that the provided `data/` files are unchanged.

## 🗂️ Project layout

<details>
<summary><b>Show the tree</b></summary>

```
brasswork/              the pipeline (python -m brasswork)
├── cli.py              command line, exit codes
├── loader.py           read and validate applications.jsonl
├── normalize.py        clean names, emails, phones, areas
├── dedupe.py           newest submission per person wins
├── rules.py            rule checks in code (area, age, induction, availability)
├── timeutil.py         time zones and availability overlap
├── pipeline.py         runs the steps, writes the output files and run_log.json
├── evaluation.py       metrics for scripts/evaluate.py
└── drafting/
    ├── triggers.py     risky text found by code (always sent alone)
    ├── prompt.py       system prompts, single and batched
    ├── llm_client.py   stdlib OpenAI-compatible client with retries and pacing
    ├── drafter.py      single and batched drafting, fallbacks, circuit breaker
    ├── guardrails.py   checks on every model answer
    └── offline.py      keyword drafter, no network
webapp/                 the review app (python -m webapp)
├── app.py              routes, CSRF, security headers, overview stats
├── data.py             reads the pipeline output
├── db.py               append-only SQLite decision store
├── templates/          landing, list, detail, other, message
└── static/             style.css (dark/light design), app.js (progressive enhancement)
scripts/evaluate.py     evaluation on the labelled sample
tests/                  pytest suite
data/                   provided input (unchanged)
output/                 committed model run and evaluation
docs/screenshots/       images used in this README
```

</details>

---

<div align="center">

[`DESIGN.md`](DESIGN.md) explains the design and its limits · [`CHANGELOG.md`](CHANGELOG.md) lists what has changed · [`AI_LOG.md`](AI_LOG.md) records how AI tools were used.

**The model drafts. A person decides.**

</div>

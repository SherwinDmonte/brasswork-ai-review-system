# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-12-05

Final version: pipeline with model and offline drafting, review web app, evaluation, documentation.

### Added
- `DESIGN.md`: how the system works, what is sent to the model and why, what is left to a person,
  and what it does not handle.
- `AI_LOG.md` finalised: AI tools used (development and inside the product) and 11 places where
  the AI was wrong or its output changed, with how each was noticed.
- Review app landing page at `/`: progress ring, summary counts that link to filtered lists, the
  reviewer's queue, requests per work area, how the system works and which model drafted.
- Review app redesign: dark and light themes (remembered), icons, animated counts, bars and
  reveals (off when the system asks for reduced motion), toasts, quick-filter chips, clickable
  rows, rule results grouped by area, a decision history timeline, a "Next undecided" link, and
  keyboard shortcuts (`/` search, `1`–`3` choose a decision, `n` next undecided). Still no inline
  scripts or styles, so the strict Content-Security-Policy is unchanged.
- README: badges, contents, Mermaid architecture diagrams, screenshot gallery
  (`docs/screenshots/`) and a slot for the demo recording link.
- Whole-pipeline fuzz tests: 400 corrupted lines through every stage and the review app, and 65
  damaged `areas.json` files (each loads or is refused with a message).
- Local model (bonus): evaluated `qwen2.5:3b-instruct` (Q4_K_M) through Ollama next to
  `gemini-2.5-flash` and the offline drafter; the evaluation label is now `local-<model>` or
  `hosted-<model>`, taken from the endpoint address.
- `output/` now holds a full pipeline run with `qwen/qwen3.8-27b` on Groq (batches of 5; all 205
  drafts from the model).
- Optional batched drafting, `--batch-size N` (pipeline and evaluation): up to N applications per
  request; applications whose text the code flags are always sent alone; each answer is matched
  by ref and checked against that applicant's own text; missing, duplicated or failed items are
  retried alone. `run_log.json` records the requests made.
- Evaluation results for `gemini-3.5-flash` (batches of 10) and `qwen/qwen3.8-27b` (batches of 5).
- Review web app (`python -m webapp --output output`): list with search, filters and sorting;
  detail page with the application, rule results and the draft marked "AI DRAFT — not a decision";
  staff decisions (book an induction / ask for more information / decline with a reason) with
  reviewer name; full decision history; `decisions.csv` export with `is_current`.
- Append-only SQLite decision store (`instance/decisions.db`): UPDATE and DELETE are blocked by
  triggers, and a decline without a reason is refused by the form, the server and the database.
- Web app hardening: auto-escaped output, CSRF token on the decision form, Content-Security-Policy,
  local-only by default, formula-safe CSV cells, friendly pages for missing or damaged output.
- `scripts/evaluate.py`: evaluates drafting on `data/labelled_sample.jsonl` over several runs and
  writes `output/eval.md` (tag and `needs_review` agreement, wrong cases, run-to-run variation, time
  per draft). Raw records are kept in `output/eval_results/<label>.json` so several
  configurations are compared in one report.
- Language-model drafting through any OpenAI-compatible chat completions API, configured with
  `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` (optionally from a local `.env`). Standard-library HTTP
  client with timeouts, retries, `Retry-After` handling, optional pacing, and a fallback for
  providers without JSON mode.
- Prompt that sends only the free text, requested areas and rule outcomes; applicant text is passed
  as JSON data and treated as untrusted.
- Guardrails on the model's answer: allowed tags only (with recovery of forms like
  `electronics:soldering`), exact-quote evidence only, no decision language, code review reasons
  always kept, no model claims about text with no readable words, `<think>` blocks stripped.
- Per-application fallback to the offline drafter (`drafted_by: "offline_fallback"`) and a stop
  after 5 consecutive model failures.
- `run_log.json` with counts, fallbacks, guardrail changes and draft timings.

### Fixed
- The review app can open and record decisions for an application whose ID contains `/` (it gave
  404); an ID with unusual characters is reported as a data issue.
- README examples no longer write to `output/`, which holds the committed model run: following
  the offline example on a fresh clone replaced the model drafts with offline ones. Local runs go
  to `my_output/` (git-ignored). The expected summary now says 27 flagged.
- Model requests send a plain `User-Agent`; Groq (behind Cloudflare) refused Python's default one
  with HTTP 403.
- HTML or script markup in the applicant's name, email, guardian or emergency contact is now
  reported as a data issue (so the draft asks a person to look), and an email containing
  `< > ( ) [ ] , ; : " \` is no longer accepted as valid. Before, `<script>` in a name and email
  was only made harmless by the web app's escaping, without telling staff.
- Test isolation now switches off python-dotenv itself, not only the CLI's import of the `.env`
  loader, so the evaluation script (and any later caller) cannot read a real `.env` in tests.
- `.env` is read only from the current folder. python-dotenv's default upward search from the code's
  location picked up the project `.env` during tests, slowing a fake-server test to ~25 minutes via
  the real `LLM_REQUESTS_PER_MINUTE` and putting a real-API run within reach of the test suite.
  Every test now starts with `LLM_*` variables removed and `.env` loading disabled.

### Changed
- The application list moved from `/` to `/applications`; `/` is now the overview.
- Running without `--offline` now requires the `LLM_*` settings and exits with code 2 if they are
  missing, instead of drafting offline with a warning.

## [0.1.0] - 2026-12-05

The pipeline works end to end in offline mode.

### Added
- Offline drafting of a reviewer note for every current application, written to `drafts.jsonl`
  with the required fields; `drafted_by` is `offline` and `model` is empty.
- Keyword tagger with clause-level negation ("I don't want to do woodwork") and "only want"
  handling, restricted to the allowed tags, with evidence quoted exactly from the source field.
- Deterministic "needs a person" detectors: empty or placeholder text, non-English text, prompt
  injection, health / criminal-record / money disclosures, someone writing for the applicant,
  questions for staff, HTML or script markup, long or repetitive text.
- Review reasons and questions for staff from rule results (except a missing induction, which is
  the normal route) and data issues; suggested areas; a one-to-two sentence summary.
- Questions for staff when two different current applicants share an email or phone.
- `current_applications.jsonl` (extra output) for the review app.
- Tests: no network access in offline mode, deterministic output, and a second dataset in the same
  format with different areas, time zone and reference date.
- Project plan in `tasks.md`.
- Repository scaffolding: package skeleton (`brasswork/`, `webapp/`, `scripts/`, `tests/`),
  `requirements.txt`, `requirements-dev.txt`, `.gitignore`, `.gitattributes`, `.env.example`.
- Provided `data/` folder, committed unmodified, with a checksum test that fails if any file changes.
- Command-line argument parsing for `python -m brasswork --input … --output … [--offline]`.
- Line-by-line reading and validation of `applications.jsonl`: unusable lines (invalid JSON,
  invalid UTF-8, empty lines, non-objects, missing ID / name / contact / requested areas) are
  written to `rejected.csv` with a reason; the run never stops on a bad line.
- Recovery of `application_id` from lines that are not valid JSON.
- Soft data-quality issues (bad email format, unreadable date of birth, unknown channel, malformed
  availability windows or inductions, …) recorded per application without rejecting it.
- `areas.json` loader with clear errors for an unusable file and warnings for bad entries.
- Normalisation helpers for names, emails (incl. zero-width characters) and phone numbers.
- `--as-of` option to override the reference date from `areas.json`.
- Duplicate `application_id` lines are rejected with a reference to the first line (exact copy or
  different content).
- Repeat applicants are grouped by name + date of birth, name + email or name + phone (normalised);
  the latest `submitted_at` is kept and earlier submissions go to `superseded.csv`. A shared family
  email alone does not merge two people.
- When a repeat applicant's submissions include an unreadable `submitted_at` or one without a time
  zone offset, the current application gets a data issue saying which submission is latest is
  uncertain.
- Rule checks in code, written to `rule_checks.csv` for every requested area: `area_open`, `age`
  (minimum age, named guardian, stated-age conflicts), `induction` (12-month validity) and
  `availability` (at least 60 minutes of overlap after time-zone conversion, DST-correct, windows
  crossing midnight). Closed or unknown areas get only their `area_open` row. Results are `pass`,
  `fail` or `unclear`, each with a plain-language detail.
- Rejected lines whose `application_id` also belongs to a readable line now say so (line 156 in
  the provided data is a truncated copy of line 132).

[Unreleased]: https://github.com/SherwinDmonte/brasswork-ai-review-system/compare/v1.0...HEAD
[1.0.0]: https://github.com/SherwinDmonte/brasswork-ai-review-system/compare/v0.1...v1.0
[0.1.0]: https://github.com/SherwinDmonte/brasswork-ai-review-system/releases/tag/v0.1

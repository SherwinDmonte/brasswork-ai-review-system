# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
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

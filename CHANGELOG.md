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

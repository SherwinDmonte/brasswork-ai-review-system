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

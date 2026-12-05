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

*Pipeline, review app and evaluation instructions will be added as each part is built.*

```bash
python -m brasswork --input data --output output [--offline]
```

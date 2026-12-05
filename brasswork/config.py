"""Constants shared across the pipeline: allowed tags, check names, file names, defaults."""

from __future__ import annotations

from datetime import date

# Tags a draft may use (data dictionary, "labelled_sample.jsonl").
ALLOWED_TAGS: tuple[str, ...] = (
    "woodworking",
    "electronics",
    "3d_printing",
    "laser_cutting",
    "textiles",
    "metalwork",
    "software",
    "repair",
)

# Rule checks, in the order they are written to rule_checks.csv.
CHECKS: tuple[str, ...] = ("area_open", "age", "induction", "availability")
RESULTS: tuple[str, ...] = ("pass", "fail", "unclear")

# Used only if areas.json does not say. The data was exported on this date.
DEFAULT_AS_OF = date(2026, 12, 1)
DEFAULT_SLOT_TIMEZONE = "Asia/Kolkata"

CHANNELS: tuple[str, ...] = ("web", "paper")
WEEKDAYS: tuple[str, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# Input file names inside the --input folder.
APPLICATIONS_FILE = "applications.jsonl"
AREAS_FILE = "areas.json"

# Output files and their exact columns (problem statement, "Output formats").
REJECTED_FILE = "rejected.csv"
REJECTED_COLUMNS = ("line_number", "application_id", "reason")

SUPERSEDED_FILE = "superseded.csv"
SUPERSEDED_COLUMNS = ("application_id", "replaced_by")

RULE_CHECKS_FILE = "rule_checks.csv"
RULE_CHECKS_COLUMNS = ("application_id", "area_id", "check", "result", "detail")

DRAFTS_FILE = "drafts.jsonl"

# Extra file (not required by the brief): the current applications, for the review app.
CURRENT_APPLICATIONS_FILE = "current_applications.jsonl"
# Extra file: counts, fallbacks and timings of the run (no applicant data, no key).
RUN_LOG_FILE = "run_log.json"

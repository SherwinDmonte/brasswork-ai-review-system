"""Validation and clean-up of model output before it is written.

The model's answer is treated as untrusted input, like the applications. These
rules are enforced in code, whatever the model says:

* the answer must be a JSON object, or the draft falls back to offline;
* tags are kept only if they are on the allowed list (light spelling fixes:
  "3D printing" -> 3d_printing);
* an evidence quote is kept only if it appears exactly in the field it names;
* text containing decision language ("approved", "decline", ...) is not used:
  the summary is replaced with the code-written one, other items are dropped;
* needs_review can be raised by the model but never lowered: the code's review
  reasons (rule results, data issues, text detectors) are always included;
* lengths and list sizes are capped.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from brasswork.config import ALLOWED_TAGS

MAX_SUMMARY = 500
MAX_ITEM = 300
MAX_ITEMS = 8

DECISION_LANGUAGE = re.compile(
    r"\b(?:approved?|approves|approval|pre-?approved|reject(?:s|ed|ion)?|declined?|declines|"
    r"accept(?:s|ed)?|book(?:ed)? (?:an |the |their |them )?induction"
    r"(?: (?:today|now|immediately))?)\b",
    re.IGNORECASE,
)


class ModelOutputError(ValueError):
    """The model's answer can't be used at all."""


@dataclass
class CleanedOutput:
    tags: list[str] = field(default_factory=list)
    summary: str = ""
    evidence: list[dict[str, str]] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    needs_review: bool = False
    review_reasons: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # what the guardrails changed (for the run log)


def parse_json_object(text: str) -> dict:
    """The first JSON object in `text`, tolerating code fences, chatter around it, and the
    <think>...</think> reasoning block some local models (e.g. Qwen3) put first."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        if start < 0:
            raise ModelOutputError("no JSON object in the model's answer") from None
        try:
            value, _ = json.JSONDecoder().raw_decode(cleaned[start:])
        except json.JSONDecodeError as exc:
            raise ModelOutputError(f"model's answer is not valid JSON: {exc.msg}") from None
    if not isinstance(value, dict):
        raise ModelOutputError("model's answer is not a JSON object")
    return value


def normalise_tag(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    # Small models sometimes copy the tag guide: "electronics:soldering", "woodworking.carpentry".
    value = re.split(r"[:./(]", value, maxsplit=1)[0]
    tag = re.sub(r"[\s\-]+", "_", value.strip().lower())
    aliases = {"3d": "3d_printing", "3dprinting": "3d_printing", "laser": "laser_cutting",
               "woodwork": "woodworking", "metal": "metalwork", "textile": "textiles",
               "programming": "software"}
    tag = aliases.get(tag.replace("_", ""), aliases.get(tag, tag))
    return tag if tag in ALLOWED_TAGS else None


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if isinstance(item, str) and item.strip():
            out.append(" ".join(item.split())[:MAX_ITEM])
    return out[:MAX_ITEMS]


def clean_model_output(data: dict, experience: str, project_idea: str) -> CleanedOutput:
    """Apply every rule above to the parsed answer."""
    out = CleanedOutput()
    sources = {"experience": experience, "project_idea": project_idea}

    raw_tags = data.get("tags") if isinstance(data.get("tags"), list) else []
    for raw in raw_tags:
        tag = normalise_tag(raw)
        if tag and tag not in out.tags:
            out.tags.append(tag)
        elif tag is None:
            out.notes.append(f"dropped tag not on the allowed list: {str(raw)[:40]!r}")
    out.tags.sort(key=ALLOWED_TAGS.index)

    raw_evidence = data.get("evidence") if isinstance(data.get("evidence"), list) else []
    for item in raw_evidence[:MAX_ITEMS]:
        if not isinstance(item, dict):
            continue
        field_name = item.get("field")
        quote = item.get("quote")
        if field_name == "project idea":
            field_name = "project_idea"
        if field_name not in sources or not isinstance(quote, str) or not quote.strip():
            out.notes.append("dropped evidence without a valid field and quote")
            continue
        quote = quote.strip()
        if quote in sources[field_name]:
            if {"field": field_name, "quote": quote} not in out.evidence:
                out.evidence.append({"field": field_name, "quote": quote})
        else:
            out.notes.append(f"dropped evidence quote not found in {field_name}")

    summary = data.get("summary")
    if isinstance(summary, str) and summary.strip():
        summary = " ".join(summary.split())[:MAX_SUMMARY]
        if DECISION_LANGUAGE.search(summary):
            out.notes.append("model summary contained decision language and was replaced")
        else:
            out.summary = summary

    for key, target in (("questions_for_staff", out.questions), ("review_reasons", out.review_reasons)):
        for text in _strings(data.get(key)):
            if DECISION_LANGUAGE.search(text):
                out.notes.append(f"dropped a {key} item containing decision language")
            else:
                target.append(text)

    needs = data.get("needs_review")
    out.needs_review = needs is True or (isinstance(needs, str) and needs.strip().lower() == "true")
    if out.needs_review and not out.review_reasons:
        out.review_reasons.append("the model flagged this application for a person to read")
    return out

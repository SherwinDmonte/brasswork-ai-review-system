"""Assembles drafts.jsonl rows.

A draft is a note for the reviewer. It never contains a decision: no "approve",
"decline" or "book". `needs_review` means "a person should read the original
application closely", not a verdict.

The parts that must be reliable are always computed in code here, whichever way
the free text is read:

* review reasons from the rule checks and data issues;
* review reasons from the deterministic text detectors (triggers.py);
* questions for staff that follow from those.

Phase 5 drafts everything offline. Phase 6 adds the language model for the
free-text parts (tags, summary, evidence), behind guardrails.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from brasswork.areas import Area, AreasConfig
from brasswork.drafting.offline import TextAnalysis, analyse_text, sentences_with_spans
from brasswork.drafting.triggers import text_review_reasons
from brasswork.loader import Application
from brasswork.rules import RuleResult, requested_area_ids, resolve_area

DRAFT_FIELDS = (
    "application_id", "tags", "summary", "suggested_areas", "evidence",
    "questions_for_staff", "needs_review", "review_reasons", "drafted_by", "model",
)

# Which tags make an area relevant, matched against the area's name or ID.
_AREA_HINTS = {
    "woodworking": ("wood",),
    "electronics": ("electronic", "elec"),
    "3d_printing": ("3d", "print"),
    "laser_cutting": ("laser",),
    "textiles": ("textile", "sew"),
    "metalwork": ("metal", "weld"),
}


def area_tags(area: Area) -> set[str]:
    label = f"{area.name} {area.area_id}".lower()
    return {tag for tag, hints in _AREA_HINTS.items() if any(h in label for h in hints)}


@dataclass
class DraftContext:
    """Everything the drafter may use for one application."""

    application_id: str
    experience: str = ""
    project_idea: str = ""
    notes: str = ""
    requested: list[tuple[str, Area | None]] = field(default_factory=list)
    rule_results: list[RuleResult] = field(default_factory=list)
    data_issues: list[str] = field(default_factory=list)
    supersedes: list[str] = field(default_factory=list)
    linked: list[str] = field(default_factory=list)  # notes about other applicants sharing contacts
    areas: dict[str, Area] = field(default_factory=dict)


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def context_for(
    app: Application, results: list[RuleResult], cfg: AreasConfig, linked: list[str] | None = None
) -> DraftContext:
    availability = app.raw.get("availability")
    notes = availability.get("notes") if isinstance(availability, dict) else ""
    return DraftContext(
        application_id=app.application_id,
        experience=_text(app.raw.get("experience")),
        project_idea=_text(app.raw.get("project_idea")),
        notes=_text(notes),
        requested=[(rid, resolve_area(rid, cfg.areas)) for rid in requested_area_ids(app)],
        rule_results=results,
        data_issues=list(app.data_issues),
        supersedes=list(app.supersedes),
        linked=list(linked or []),
        areas=cfg.areas,
    )


# --------------------------------------------------------------------------- reasons and questions


def rule_review_reasons(results: list[RuleResult]) -> list[str]:
    """Rule results a person must look at.

    A failed induction check is not one of them: it only means "no valid
    induction yet", which is the normal route (staff book an induction).
    """
    reasons = []
    for r in results:
        if r.result == "pass" or (r.check == "induction" and r.result == "fail"):
            continue
        reasons.append(f"{r.area_id} {r.check} is {r.result}: {r.detail}")
    return reasons


def _rule_question(r: RuleResult, area: Area | None) -> str | None:
    name = area.name if area else r.area_id
    detail = r.detail
    if r.check == "area_open":
        if "unknown area" in detail:
            return f"'{r.area_id}' is not a known area. Which area did the applicant mean?"
        if r.result == "fail":
            return f"{name} is not taking new people ({detail.split(';')[0]}). Offer another area or a later date?"
        return f"Is {name} currently taking new people?"
    if r.check == "age":
        if "stated age" in detail:
            return "Stated age and date of birth disagree. Confirm the applicant's date of birth?"
        if "guardian" in detail and r.result == "fail":
            return f"No guardian is named for an applicant who needs one for {name}. Ask for guardian details?"
        if "minimum age" in detail:
            return f"The applicant appears to be under the minimum age for {name}. Confirm their age?"
        return "Date of birth is missing or unclear. Confirm the applicant's age?"
    if r.check == "induction" and r.result == "unclear":
        return f"An induction record for {name} has an unclear date. Confirm when it was completed?"
    if r.check == "availability":
        if "time zone" in detail:
            return "No usable time zone is given for the availability. Which time zone did they mean?"
        if "no availability windows" in detail or "no readable availability" in detail:
            return "No specific availability windows are given. Ask for days and times?"
        if r.result == "fail":
            return f"Availability does not overlap {name}'s opening hours by an hour. Could other times work?"
        return f"Some availability could not be read. Confirm when they can attend {name}?"
    return None


def _text_questions(ctx: DraftContext, reasons: list[str], analysis: TextAnalysis) -> list[str]:
    questions = []
    for field_value in (ctx.experience, ctx.project_idea, ctx.notes):
        for sentence in sentences_with_spans(field_value):
            if "?" in sentence:
                questions.append(f'Applicant asks: "{sentence}"')
    if any("health" in r for r in reasons):
        questions.append("The applicant mentions a health condition. Anything to discuss before an induction?")
    if any("not in English" in r for r in reasons):
        questions.append("The text is not in English. Can someone read it in the original language?")
    if any("no readable words" in r for r in reasons):
        questions.append("No experience or project is described. Ask the applicant for more detail?")

    requested_ids = {area.area_id for _, area in ctx.requested if area}
    for area in ctx.areas.values():
        if area.area_id in requested_ids or not (area_tags(area) & set(analysis.tags)):
            continue
        if not area.is_open:
            questions.append(f"The text mentions work done in the {area.name}, which is closed and was not requested. Clarify?")
    return questions


# --------------------------------------------------------------------------- summary and areas


def _area_label(requested_id: str, area: Area | None) -> str:
    if area is None:
        return f"'{requested_id}' (unknown area)"
    return area.name if area.is_open else f"{area.name} ({area.status or 'status unknown'})"


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def build_summary(ctx: DraftContext, tags: list[str], attention: int) -> str:
    tag_text = (
        f"describes experience or interest in {_join([t.replace('_', ' ') for t in tags])}"
        if tags else "describes no experience that matches the tag list"
    )
    if ctx.requested:
        first = f"Requests {_join([_area_label(rid, area) for rid, area in ctx.requested])}; {tag_text}."
    else:
        first = tag_text[0].upper() + tag_text[1:] + "."
    if attention:
        verb = "point needs" if attention == 1 else "points need"
        return f"{first} {attention} {verb} a person's attention."
    return first


def build_suggested_areas(ctx: DraftContext, tags: list[str]) -> list[dict[str, str]]:
    """Requested open areas whose age and availability checks did not fail."""
    suggested = []
    for _, area in ctx.requested:
        if area is None or not area.is_open:
            continue
        mine = {r.check: r for r in ctx.rule_results if r.area_id == area.area_id}
        if any(mine.get(c) and mine[c].result == "fail" for c in ("age", "availability")):
            continue
        parts = ["requested"]
        relevant = [t.replace("_", " ") for t in tags if t in area_tags(area)]
        if relevant:
            parts.append(f"text mentions {_join(relevant)}")
        induction = mine.get("induction")
        if induction is not None:
            parts.append("valid induction on record" if induction.result == "pass" else "needs an induction")
        unclear = [c for c, r in mine.items() if r.result == "unclear"]
        if unclear:
            parts.append(f"{_join(unclear)} to confirm")
        suggested.append({"area_id": area.area_id, "reason": "; ".join(parts)})
    return suggested


def _dedupe(items: list[str]) -> list[str]:
    seen, out = set(), []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


# --------------------------------------------------------------------------- entry points


def offline_draft(ctx: DraftContext) -> dict:
    """A complete draft made without any model or network access."""
    analysis = analyse_text(ctx.experience, ctx.project_idea)
    text_reasons = text_review_reasons(ctx.experience, ctx.project_idea, ctx.notes)
    rule_reasons = rule_review_reasons(ctx.rule_results)
    data_reasons = [f"data issue: {issue}" for issue in ctx.data_issues]
    review_reasons = _dedupe(text_reasons + rule_reasons + data_reasons)

    questions = []
    for r in ctx.rule_results:
        if r.result != "pass" and not (r.check == "induction" and r.result == "fail"):
            question = _rule_question(r, ctx.areas.get(r.area_id))
            if question:
                questions.append(question)
    questions += _text_questions(ctx, text_reasons, analysis)
    questions += ctx.linked
    if any("email" in issue for issue in ctx.data_issues):
        questions.append("The email address looks invalid or tampered with. Confirm contact details?")

    summary = build_summary(ctx, analysis.tags, len(rule_reasons) + len(data_reasons) + len(text_reasons))
    if ctx.supersedes:
        summary += f" Replaces earlier submission{'s' if len(ctx.supersedes) > 1 else ''} {_join(ctx.supersedes)}."

    return {
        "application_id": ctx.application_id,
        "tags": analysis.tags,
        "summary": summary,
        "suggested_areas": build_suggested_areas(ctx, analysis.tags),
        "evidence": analysis.evidence,
        "questions_for_staff": _dedupe(questions),
        "needs_review": bool(review_reasons),
        "review_reasons": review_reasons,
        "drafted_by": "offline",
        "model": "",
    }


def draft_all(contexts: list[DraftContext], offline: bool = True) -> list[dict]:
    """Draft every context. Language-model drafting is added in Phase 6."""
    return [offline_draft(ctx) for ctx in contexts]

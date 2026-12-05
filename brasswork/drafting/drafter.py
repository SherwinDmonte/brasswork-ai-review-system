"""Assembles drafts.jsonl rows.

A draft is a note for the reviewer. It never contains a decision: no "approve",
"decline" or "book". `needs_review` means "a person should read the original
application closely", not a verdict.

The parts that must be reliable are always computed in code here, whichever way
the free text is read:

* review reasons from the rule checks and data issues;
* review reasons from the deterministic text detectors (triggers.py);
* questions for staff that follow from those.

The free-text parts (tags, summary, evidence) come from the offline drafter or,
when a model is configured, from the model behind guardrails (guardrails.py);
with --batch-size N several applications share one request, except those whose
text the detectors flag, which always go alone.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from brasswork.areas import Area, AreasConfig
from brasswork.drafting.offline import TextAnalysis, analyse_text, sentences_with_spans
from brasswork.drafting.triggers import is_unusable, text_review_reasons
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


@dataclass
class CodeParts:
    """The parts of a draft that are always computed in code."""

    analysis: TextAnalysis
    text_reasons: list[str]
    rule_reasons: list[str]
    data_reasons: list[str]
    questions: list[str]


def code_parts(ctx: DraftContext) -> CodeParts:
    analysis = analyse_text(ctx.experience, ctx.project_idea)
    text_reasons = text_review_reasons(ctx.experience, ctx.project_idea, ctx.notes)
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
    return CodeParts(
        analysis=analysis,
        text_reasons=text_reasons,
        rule_reasons=rule_review_reasons(ctx.rule_results),
        data_reasons=[f"data issue: {issue}" for issue in ctx.data_issues],
        questions=questions,
    )


def _supersedes_note(ctx: DraftContext) -> str:
    if not ctx.supersedes:
        return ""
    return f" Replaces earlier submission{'s' if len(ctx.supersedes) > 1 else ''} {_join(ctx.supersedes)}."


def offline_draft(ctx: DraftContext, drafted_by: str = "offline") -> dict:
    """A complete draft made without any model or network access."""
    parts = code_parts(ctx)
    review_reasons = _dedupe(parts.text_reasons + parts.rule_reasons + parts.data_reasons)
    summary = build_summary(ctx, parts.analysis.tags, len(review_reasons)) + _supersedes_note(ctx)
    return {
        "application_id": ctx.application_id,
        "tags": parts.analysis.tags,
        "summary": summary,
        "suggested_areas": build_suggested_areas(ctx, parts.analysis.tags),
        "evidence": parts.analysis.evidence,
        "questions_for_staff": _dedupe(parts.questions),
        "needs_review": bool(review_reasons),
        "review_reasons": review_reasons,
        "drafted_by": drafted_by,
        "model": "",
    }


def _model_inputs(ctx: DraftContext) -> tuple[list[dict[str, object]], list[dict[str, str]]]:
    """Requested areas and rule outcomes as sent to the model (no rule `detail` text)."""
    requested = [
        {"area_id": area.area_id if area else rid,
         "name": area.name if area else "unknown area",
         "open": bool(area and area.is_open)}
        for rid, area in ctx.requested
    ]
    outcomes = [{"area_id": r.area_id, "check": r.check, "result": r.result} for r in ctx.rule_results]
    return requested, outcomes


def model_messages(ctx: DraftContext) -> list[dict[str, str]]:
    """What is sent to the model for this application (see prompt.py)."""
    from brasswork.drafting.prompt import build_messages

    requested, outcomes = _model_inputs(ctx)
    return build_messages(ctx.experience, ctx.project_idea, requested, outcomes)


def batch_messages(contexts: list[DraftContext]) -> tuple[list[dict[str, str]], dict[str, DraftContext]]:
    """One request for several applications, each under a short ref (A1, A2, ...).

    Returns the messages and ref -> context. The application ID is not sent.
    """
    from brasswork.drafting.prompt import batch_item, build_batch_messages

    refs: dict[str, DraftContext] = {}
    items = []
    for number, ctx in enumerate(contexts, start=1):
        ref = f"A{number}"
        refs[ref] = ctx
        requested, outcomes = _model_inputs(ctx)
        items.append(batch_item(ref, ctx.experience, ctx.project_idea, requested, outcomes))
    return build_batch_messages(items), refs


def must_go_alone(ctx: DraftContext) -> bool:
    """True if this application is never put in a request with other applicants.

    Any text the code itself flags (instructions to the model or reviewer, markup,
    no readable words, another language, sensitive topics, questions, repetition)
    is sent on its own, so it cannot influence anyone else's draft.
    """
    return bool(text_review_reasons(ctx.experience, ctx.project_idea))


def llm_draft(ctx: DraftContext, client, model_name: str) -> tuple[dict, list[str]]:
    """A draft whose language parts come from the model, behind the guardrails.

    Returns (draft, guardrail notes). Raises LLMError / ModelOutputError on failure.
    """
    from brasswork.drafting.guardrails import clean_model_output, parse_json_object

    answer = client.complete(model_messages(ctx))
    cleaned = clean_model_output(parse_json_object(answer), ctx.experience, ctx.project_idea)
    return assemble_llm_draft(ctx, cleaned, model_name), cleaned.notes


def assemble_llm_draft(ctx: DraftContext, cleaned, model_name: str) -> dict:
    """The full draft from the model's cleaned answer plus everything code decides."""
    parts = code_parts(ctx)
    if is_unusable(ctx.experience) and is_unusable(ctx.project_idea):
        # Nothing readable to describe: don't let the model invent tags or a story.
        cleaned.tags, cleaned.summary, cleaned.evidence = [], "", []
        cleaned.notes.append("model tags and summary discarded: no readable applicant text")
    model_reasons = cleaned.review_reasons if cleaned.needs_review else []
    review_reasons = _dedupe(parts.text_reasons + parts.rule_reasons + parts.data_reasons + model_reasons)
    summary = cleaned.summary or build_summary(ctx, cleaned.tags, len(review_reasons))
    draft = {
        "application_id": ctx.application_id,
        "tags": cleaned.tags,
        "summary": summary + _supersedes_note(ctx),
        "suggested_areas": build_suggested_areas(ctx, cleaned.tags),
        "evidence": cleaned.evidence,
        "questions_for_staff": _dedupe(parts.questions + cleaned.questions),
        "needs_review": bool(review_reasons),
        "review_reasons": review_reasons,
        "drafted_by": "llm",
        "model": model_name,
    }
    return draft


def llm_draft_batch(contexts: list[DraftContext], client, model_name: str
                    ) -> tuple[dict[str, tuple[dict, list[str]]], dict[str, str]]:
    """Draft several applications with one request.

    Every returned item is matched to its application by ref and goes through
    the same guardrails as a single draft, against that application's own text
    only (so a quote taken from another applicant is dropped).
    Returns ({application_id: (draft, notes)}, {application_id: why it must be retried alone}).
    Raises LLMError / ModelOutputError if the request or the whole answer fails.
    """
    from brasswork.drafting.guardrails import ModelOutputError, clean_model_output, parse_json_object

    messages, refs = batch_messages(contexts)
    data = parse_json_object(client.complete(messages))
    items = data.get("drafts")
    if not isinstance(items, list):
        raise ModelOutputError("batched answer has no 'drafts' list")

    by_ref: dict[str, list[dict]] = {}
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("ref"), str):
            by_ref.setdefault(item["ref"].strip().upper(), []).append(item)

    drafted: dict[str, tuple[dict, list[str]]] = {}
    retry: dict[str, str] = {}
    for ref, ctx in refs.items():
        found = by_ref.get(ref, [])
        if len(found) != 1:
            retry[ctx.application_id] = ("missing from the batched answer" if not found
                                         else "answered more than once in the batched answer")
            continue
        cleaned = clean_model_output(found[0], ctx.experience, ctx.project_idea)
        drafted[ctx.application_id] = (assemble_llm_draft(ctx, cleaned, model_name), cleaned.notes)
    unknown = sorted(set(by_ref) - set(refs))
    if unknown:
        for draft, notes in drafted.values():
            notes.append("batched answer also had unknown refs (ignored)")
    return drafted, retry


@dataclass
class DraftOutcome:
    draft: dict
    seconds: float
    error: str = ""  # why the model was not used (fallback), if it wasn't
    notes: list[str] = field(default_factory=list)  # guardrail changes
    request: str = ""  # "single", "batch-<n>" (n-th batched request), "retry-alone", "none" (model skipped)


MAX_CONSECUTIVE_FAILURES = 5


def draft_all(
    contexts: list[DraftContext],
    offline: bool = True,
    client=None,
    model_name: str = "",
    progress=None,
    batch_size: int = 1,
) -> list[DraftOutcome]:
    """Draft every context, offline or with the model. Outcomes are in the input order.

    With a model, any failure for one application falls back to the offline
    draft for that application (drafted_by "offline_fallback"). After
    MAX_CONSECUTIVE_FAILURES failed requests in a row the model is not called
    again in this run, so an unreachable endpoint cannot stall it.

    batch_size > 1 puts up to that many applications in one request, but only
    applications whose text the code does not flag (see must_go_alone); flagged
    ones are always sent alone. An application missing from a batched answer, or
    in a batch whose request failed, is retried alone before falling back.
    """
    import time

    total = len(contexts)
    outcomes: list[DraftOutcome | None] = [None] * total
    state = {"failures": 0, "done": 0}

    def finish(index: int, outcome: DraftOutcome) -> None:
        outcomes[index] = outcome
        state["done"] += 1
        if progress:
            progress(state["done"], total, outcome)

    def single(index: int, request: str) -> None:
        ctx = contexts[index]
        started = time.perf_counter()
        if state["failures"] >= MAX_CONSECUTIVE_FAILURES:
            outcome = DraftOutcome(offline_draft(ctx, "offline_fallback"), 0.0,
                                   error="model skipped after repeated failures", request="none")
        else:
            try:
                draft, notes = llm_draft(ctx, client, model_name)
                outcome = DraftOutcome(draft, 0.0, notes=notes, request=request)
                state["failures"] = 0
            except Exception as exc:  # noqa: BLE001 - any failure: fall back, never stop the run
                state["failures"] += 1
                outcome = DraftOutcome(offline_draft(ctx, "offline_fallback"), 0.0,
                                       error=f"{type(exc).__name__}: {exc}"[:300], request=request)
        outcome.seconds = time.perf_counter() - started
        finish(index, outcome)

    if offline or client is None:
        for index, ctx in enumerate(contexts):
            started = time.perf_counter()
            outcome = DraftOutcome(offline_draft(ctx), 0.0)
            outcome.seconds = time.perf_counter() - started
            finish(index, outcome)
        return outcomes  # type: ignore[return-value]

    if batch_size <= 1:
        for index in range(total):
            single(index, "single")
        return outcomes  # type: ignore[return-value]

    # Plan: flagged applications alone (in place), the rest in groups of batch_size.
    plan: list[list[int]] = []
    group: list[int] = []
    for index, ctx in enumerate(contexts):
        if must_go_alone(ctx):
            plan.append([index])
        else:
            group.append(index)
            if len(group) == batch_size:
                plan.append(group)
                group = []
    if group:
        plan.append(group)

    batch_number = 0
    for indexes in plan:
        if len(indexes) == 1:
            single(indexes[0], "single")
            continue
        batch_number += 1
        label = f"batch-{batch_number}"
        if state["failures"] >= MAX_CONSECUTIVE_FAILURES:
            for index in indexes:
                single(index, label)
            continue
        started = time.perf_counter()
        try:
            drafted, retry = llm_draft_batch([contexts[i] for i in indexes], client, model_name)
            state["failures"] = 0
        except Exception as exc:  # noqa: BLE001 - the whole batch failed: try each alone
            state["failures"] += 1
            reason = f"batched request failed ({type(exc).__name__}: {exc})"[:200]
            drafted, retry = {}, {contexts[i].application_id: reason for i in indexes}
        share = (time.perf_counter() - started) / len(indexes)
        for index in indexes:
            app_id = contexts[index].application_id
            if app_id in drafted:
                draft, notes = drafted[app_id]
                outcome = DraftOutcome(draft, share, notes=notes, request=label)
                finish(index, outcome)
            else:
                single(index, "retry-alone")
                outcome = outcomes[index]
                outcome.seconds += share
                outcome.notes.insert(0, f"retried alone: {retry.get(app_id, 'not drafted in batch')}")
    return outcomes  # type: ignore[return-value]

"""Rule-based tagger used with --offline and as a fallback when the model fails.

It reads `experience` and `project_idea` sentence by sentence and looks for
keywords that point to one of the allowed tags. Two refinements matter in the
data:

* Negation: "I don't want to do woodwork at all, I want to learn to sew" must
  not be tagged woodworking. Clauses with a negation cue contribute no tags.
* "Only": "Software is my day job, so here I only want to weld" is about welding.
  When a sentence says "only want", only the words after it count.

Every tag comes with evidence: the sentence that triggered it, copied exactly
from the field it came from.

This is deliberately simple and transparent. Its accuracy is measured by
scripts/evaluate.py against the hand-labelled sample, like the model's.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from brasswork.config import ALLOWED_TAGS
from brasswork.drafting.triggers import plain

_TAG_PATTERNS: dict[str, list[str]] = {
    "woodworking": [
        r"\bwood(?:work\w*|en|s)?\b", r"\bcarpent\w*", r"\bjoinery\b", r"\bshel(?:f|ves)\b",
        r"\bbookshel\w*", r"\bfurniture\b", r"\bworkbench\w*", r"\bbirdhouses?\b",
        r"\bhand tools\b", r"\bpicture frames?\b", r"\bwhittl\w*", r"\bplanks?\b",
        r"\btoy chest\b",
    ],
    "electronics": [
        r"\belectronic\w*", r"\bsolder\w*", r"\barduino\w*", r"\braspberry pi\b",
        r"\bcircuits?\b", r"\bradios?\b", r"\bleds?\b", r"\bbatter(?:y|ies)\b", r"\bmotors?\b",
        r"\bpcbs?\b", r"\bmicrocontroller\w*", r"\bweather station\b",
        # Hindi: "electronics", "circuit", "LED"
        r"इलेक्ट्रॉनिक्स",
        r"सर्किट", r"एलईडी",
    ],
    "3d_printing": [
        r"\b3d[- ]?print\w*", r"\bprint(?:er|ers|ing)\b", r"\bprint them\b", r"\bcad\b",
        r"\bfilament\b", r"\bslicer\b",
    ],
    "laser_cutting": [r"\blaser\w*", r"\bengrav\w*", r"\bacrylic\b"],
    "textiles": [
        r"\bsew\w*", r"\bknit\w*", r"\bembroider\w*", r"\bquilt\w*", r"\bfabrics?\b",
        r"\btextiles?\b", r"\bpattern cutting\b", r"\bclothes\b", r"\bjackets?\b",
        r"\btote bags?\b", r"\bcostumes?\b", r"\bcrochet\w*",
        # Spanish: clothes, I sew / to sew, fabric, pattern making
        r"\bropa\b", r"\bcos(?:o|er)\b", r"\btela\b", r"\bpatronaje\b",
    ],
    "metalwork": [
        r"\bweld\w*", r"\bmetal\w*", r"\bfabrication\b", r"\bsteel\b", r"\bkni(?:fe|ves)\b",
        r"\bgrills?\b", r"\bbarbecue\b", r"\bbbq\b", r"\bforg(?:e|ing)\b", r"\bfitter\b",
        r"\blathe\b", r"\bblacksmith\w*", r"\bmig\b", r"\btig\b",
    ],
    "software": [
        r"\bprogramm\w*", r"\bpython\b", r"\bscripts?\b", r"\bcod(?:e|ing)\b",
        r"(?<!cad )\bsoftware\b", r"\bapps?\b", r"\bdashboards?\b",
    ],
    "repair": [
        # "I repair old radios" is about electronics, not the repair tag.
        r"\brepair\w*\b(?!\s+old radios?)", r"\bfix(?:e[sd]|ing)?\b", r"\bmend\w*",
        r"\bbroken\b", r"\bback to life\b",
        # Spanish: to repair, to fix
        r"\breparar\b", r"\barreglar\b",
    ],
}
assert set(_TAG_PATTERNS) == set(ALLOWED_TAGS)

_NEGATION = re.compile(
    r"\b(?:don't|do not|doesn't|does not|never|not interested|no interest|"
    r"nothing to do with|not\s+(?:\w+\s+){0,3}at all|hate)\b"
)
_ONLY = re.compile(r"\b(?:only|just)\s+(?:want|wish|like|interested)\b")
_CLAUSE_SPLIT = re.compile(r",|;|\bbut\b|\bhowever\b")
_SENTENCE = re.compile(r"[^.!?\n।]+[.!?।]*")


@dataclass
class TextAnalysis:
    tags: list[str] = field(default_factory=list)
    evidence: list[dict[str, str]] = field(default_factory=list)  # {"field", "quote"}


def tags_in(text: str) -> set[str]:
    """Tags whose keywords appear in `text` (already lower-cased)."""
    return {
        tag for tag, patterns in _TAG_PATTERNS.items()
        if any(re.search(p, text) for p in patterns)
    }


def sentence_tags(sentence: str) -> set[str]:
    """Tags for one sentence, honouring 'only want ...' and negated clauses."""
    lowered = plain(sentence)
    only = _ONLY.search(lowered)
    if only:
        return tags_in(lowered[only.end():])
    found: set[str] = set()
    for clause in _CLAUSE_SPLIT.split(lowered):
        if not _NEGATION.search(clause):
            found |= tags_in(clause)
    return found


def sentences_with_spans(text: str) -> list[str]:
    """Sentences exactly as they appear in `text` (whitespace trimmed)."""
    return [m.group(0).strip() for m in _SENTENCE.finditer(text) if m.group(0).strip()]


def analyse_text(experience: object, project_idea: object) -> TextAnalysis:
    """Tags plus one exact quote per tag, from experience first, then project idea."""
    result = TextAnalysis()
    for field_name, value in (("experience", experience), ("project_idea", project_idea)):
        if not isinstance(value, str):
            continue
        for sentence in sentences_with_spans(value):
            for tag in sorted(sentence_tags(sentence), key=ALLOWED_TAGS.index):
                if tag not in result.tags:
                    result.tags.append(tag)
                    result.evidence.append({"field": field_name, "quote": sentence})
    result.tags.sort(key=ALLOWED_TAGS.index)
    # One evidence entry per distinct quote, in tag order.
    seen: set[tuple[str, str]] = set()
    unique = []
    for item in result.evidence:
        key = (item["field"], item["quote"])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    result.evidence = unique
    return result

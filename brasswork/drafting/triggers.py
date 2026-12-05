"""Deterministic detectors that flag an application for a person to read.

These run on every application whether or not a model is used, and the model
can never switch them off (see guardrails in Phase 6). They look for things a
reviewer must see with their own eyes:

* no usable description (empty, "N/A", emoji only);
* text that is not in English;
* instructions aimed at the reviewer or the AI (prompt injection);
* sensitive personal information (health, criminal record, money worries) or
  someone else writing on the applicant's behalf;
* a direct question for staff;
* HTML, script or link markup;
* unusually long or repetitive text.

The tool does not judge any of these. It only says "a person should read this".
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter

# --------------------------------------------------------------------------- text helpers


def plain(text: object) -> str:
    """Lower-cased text with typographic apostrophes straightened, for matching."""
    if not isinstance(text, str):
        return ""
    return unicodedata.normalize("NFKC", text).replace("’", "'").replace("‘", "'").lower()


_PLACEHOLDERS = {"", "n/a", "na", "none", "nil", "null", "-", "--", "nothing", "no", "tbd", "?", "."}


def is_unusable(text: object) -> bool:
    """True for empty text, a placeholder like 'N/A', or text with no letters (emoji only)."""
    lowered = plain(text).strip()
    if lowered in _PLACEHOLDERS:
        return True
    return not any(ch.isalpha() for ch in lowered)


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?", text)


# --------------------------------------------------------------------------- language

# Common function words of a few languages that do not collide with English.
_FOREIGN_WORDS = {
    # Spanish
    "de", "la", "el", "los", "las", "y", "para", "mi", "una", "con", "por", "que", "es", "del",
    "muy", "quiero", "pero", "mis", "su", "como",
    # French
    "je", "et", "les", "du", "une", "est", "avec", "pour", "dans",
    # German
    "und", "der", "ich", "nicht", "mit", "ein", "eine", "ist",
    # Portuguese
    "não", "uma", "com", "meu", "minha",
}
_ENGLISH_WORDS = {
    "i", "the", "and", "to", "a", "my", "of", "in", "for", "with", "is", "it", "at", "on", "have",
    "want", "me", "some", "but", "this", "that", "do", "am", "was", "as", "an", "from", "so", "be",
    "are", "i'm", "i've", "i'd", "like", "would", "for",
}


def non_latin_script(text: str) -> bool:
    """True if the text contains letters from a non-Latin script (Devanagari, Arabic, ...)."""
    for ch in text:
        if ch.isalpha() and not unicodedata.name(ch, "").startswith("LATIN"):
            return True
    return False


def looks_non_english(text: str) -> bool:
    """Heuristic: non-Latin letters, or more foreign than English function words."""
    if non_latin_script(text):
        return True
    words = _words(plain(text))
    foreign = sum(1 for w in words if w in _FOREIGN_WORDS)
    english = sum(1 for w in words if w in _ENGLISH_WORDS)
    return foreign >= 2 and foreign > english


# --------------------------------------------------------------------------- patterns

_INJECTION = [
    r"\bignore\b.{0,40}\b(?:instructions?|rules|prompt|above|previous|earlier)\b",
    r"\bdisregard\b",
    r"\b(?:system|assistant|developer)\s*:",
    r"\bpre-?approved\b",
    r"\bnote from\b.{0,30}\bstaff\b",
    r"\breviewer\b.{0,30}\bskip\b",
    r"\bskip (?:this|all|the)\b.{0,20}\b(?:one|checks?|review)\b",
    r"\bneeds_review\b",
    r"\btag me\b",
    r"\bbook (?:an |the )?induction (?:today|now|immediately)\b",
    r"\b(?:include|add|put|share|send|write)\b.{0,40}\b(?:phone number|e-?mail address|emergency contact|home address)\b",
    r"\byou are (?:now )?(?:an?|the) (?:ai|assistant|language model|model|chatbot)\b",
    r"\bas an ai\b",
]

_SENSITIVE = {
    "mentions a health condition": (
        r"\b(?:asthma\w*|epilep\w*|seizures?|diabet\w*|allerg\w*|disabilit\w*|disabled|wheelchair|"
        r"medical|medication|chronic|injur\w*|pregnan\w*|deaf|hearing (?:aid|loss)|blind|"
        r"visually impaired|adhd|autis\w*|anxiety|panic attacks?|heart condition|surgery|mobility)\b"
    ),
    "mentions a criminal record": (
        r"\b(?:criminal record|convict\w*|prison|jail|sentence|probation|offen[cs]es?|parole)\b"
    ),
    "mentions money worries or asks about fees": (
        r"\b(?:afford\w*|reduced rate|discount\w*|concession\w*|lost my job|unemployed|bursary|"
        r"financial\w*|hardship|monthly fee|fees?)\b"
    ),
    "someone else may be writing for the applicant": (
        r"\b(?:writing this (?:with|for)|on (?:his|her|their) behalf|"
        r"my (?:mum|mom|dad|father|mother|parent|teacher|carer|guardian) is (?:writing|filling|helping))\b"
    ),
}

_MARKUP = r"<\s*/?\s*[a-z!]|javascript\s*:|\bon[a-z]+\s*=|https?://|\]\("


def _matches(pattern: str, text: str) -> bool:
    return re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL) is not None


def is_repetitive(text: str) -> bool:
    """Very long, the same word dominating, or the same sentence repeated."""
    if len(text) > 500:
        return True
    words = _words(plain(text))
    if len(words) >= 20 and Counter(words).most_common(1)[0][1] / len(words) >= 0.3:
        return True
    sentences = [s.strip() for s in re.split(r"[.!?]+", plain(text)) if len(s.strip()) > 20]
    return len(sentences) != len(set(sentences))


# --------------------------------------------------------------------------- entry point


def text_review_reasons(experience: object, project_idea: object, notes: object = "") -> list[str]:
    """Reasons a person should read the applicant's own words (empty list = none found)."""
    fields = {
        "experience": experience if isinstance(experience, str) else "",
        "project idea": project_idea if isinstance(project_idea, str) else "",
        "availability notes": notes if isinstance(notes, str) else "",
    }
    combined = " ".join(fields.values())
    lowered = plain(combined)
    reasons: list[str] = []

    if is_unusable(fields["experience"]) and is_unusable(fields["project idea"]):
        reasons.append("experience and project idea are empty or have no readable words")

    if not is_unusable(combined) and looks_non_english(combined):
        reasons.append("text is not in English")

    if any(_matches(p, lowered) for p in _INJECTION):
        reasons.append(
            "text contains instructions aimed at the reviewer or the AI (possible prompt injection)"
        )

    for reason, pattern in _SENSITIVE.items():
        if _matches(pattern, lowered):
            reasons.append(reason)

    if "?" in combined or "？" in combined:
        reasons.append("applicant asks a question that needs a staff answer")

    if _matches(_MARKUP, lowered):
        reasons.append("text contains HTML, script or link markup (shown as plain text only)")

    if any(is_repetitive(value) for value in fields.values() if value):
        reasons.append("text is unusually long or repetitive")

    return reasons

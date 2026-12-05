"""Normalisation of names, emails, phone numbers and free text.

These helpers never change what is shown to staff. They produce comparison keys
(for spotting repeat applicants) and cleaned values for validation.
"""

from __future__ import annotations

import re
import unicodedata

# Invisible characters that sneak in through copy-paste (zero-width space,
# zero-width (non-)joiner, word joiner, byte order mark, soft hyphen).
_INVISIBLE = dict.fromkeys(map(ord, "​‌‍⁠﻿­"))
_WHITESPACE = re.compile(r"\s+")
# No spaces and none of < > ( ) [ ] , ; : " \ (never in an ordinary address; they show tampering).
_EMAIL_CHAR = r'[^@\s<>()\[\],;:"\\]'
_EMAIL = re.compile(rf"^{_EMAIL_CHAR}+@{_EMAIL_CHAR}+\.(?:(?!\.){_EMAIL_CHAR})+$")


def clean_text(value: object) -> str:
    """Return a tidy string: NFKC-normalised, invisible characters removed,
    runs of whitespace collapsed, ends trimmed. Non-strings become ""."""
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value).translate(_INVISIBLE)
    return _WHITESPACE.sub(" ", text).strip()


def normalize_name(value: object) -> str:
    """Comparison key for a person's name: case-insensitive, tidy spacing."""
    return clean_text(value).casefold()


def normalize_email(value: object) -> str:
    """Comparison key for an email: tidy, no spaces, lower case."""
    return clean_text(value).replace(" ", "").lower()


def normalize_phone(value: object) -> str:
    """Comparison key for a phone number: digits only, last 10 digits.

    Indian numbers appear as "+91 70008 78237", "070000 91640", "70003-04380";
    keeping the last 10 digits makes those forms compare equal.
    """
    digits = re.sub(r"\D", "", clean_text(value))
    return digits[-10:]


def is_valid_email(value: object) -> bool:
    """Loose structural check: one '@', no spaces, a dot in the domain.

    Deliberately permissive (non-Latin addresses are allowed); it exists to
    flag obviously broken or tampered values, not to verify deliverability.
    """
    text = clean_text(value)
    return bool(text) and " " not in text and bool(_EMAIL.match(text))


def is_plausible_phone(value: object) -> bool:
    """A phone number should contain between 7 and 15 digits (E.164 limit)."""
    digits = re.sub(r"\D", "", clean_text(value))
    return 7 <= len(digits) <= 15

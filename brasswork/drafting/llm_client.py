"""Minimal OpenAI-compatible chat completions client (standard library only).

Works with any provider that offers POST {LLM_BASE_URL}/chat/completions:
Gemini's OpenAI-compatible endpoint, Groq, OpenRouter, OpenAI, and local
runtimes such as Ollama, LM Studio or llama.cpp.

Settings come from three environment variables:

    LLM_BASE_URL   e.g. https://generativelanguage.googleapis.com/v1beta/openai
    LLM_MODEL      e.g. gemini-2.5-flash
    LLM_API_KEY    may be empty for a local runtime

Optional tuning: LLM_TIMEOUT (seconds, default 60), LLM_MAX_RETRIES (default 4),
LLM_REQUESTS_PER_MINUTE (default 0 = no pacing; set it to stay under a free-tier limit).

This module is only imported when drafting with a model, never with --offline.
The API key is sent in the Authorization header and is never printed or logged.
"""

from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass


USER_AGENT = "brasswork-review/1.0"


class LLMError(Exception):
    """The model could not be reached or did not give a usable answer."""


@dataclass(frozen=True)
class LLMSettings:
    base_url: str
    model: str
    api_key: str = ""
    timeout: float = 60.0
    max_retries: int = 4
    requests_per_minute: float = 0.0

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "LLMSettings":
        env = os.environ if environ is None else environ

        def number(name: str, default: float) -> float:
            try:
                return float(env.get(name, "") or default)
            except ValueError:
                return default

        return cls(
            base_url=(env.get("LLM_BASE_URL") or "").strip().rstrip("/"),
            model=(env.get("LLM_MODEL") or "").strip(),
            api_key=(env.get("LLM_API_KEY") or "").strip(),
            timeout=number("LLM_TIMEOUT", 60.0),
            max_retries=int(number("LLM_MAX_RETRIES", 4)),
            requests_per_minute=number("LLM_REQUESTS_PER_MINUTE", 0.0),
        )

    def problems(self) -> list[str]:
        """What is missing for a model run (empty list = ready)."""
        missing = []
        if not self.base_url:
            missing.append("LLM_BASE_URL is not set")
        elif not self.base_url.startswith(("http://", "https://")):
            missing.append("LLM_BASE_URL must start with http:// or https://")
        if not self.model:
            missing.append("LLM_MODEL is not set")
        return missing

    def __repr__(self) -> str:  # never show the key
        return f"LLMSettings(base_url={self.base_url!r}, model={self.model!r}, api_key={'set' if self.api_key else 'empty'})"


_RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class ChatClient:
    """Sends chat requests; paces, retries and reports errors without the key."""

    def __init__(self, settings: LLMSettings, sleep=time.sleep, clock=time.monotonic) -> None:
        self.settings = settings
        self._sleep = sleep
        self._clock = clock
        self._last_request = None
        self._json_mode = True  # switched off if the provider rejects response_format

    def _pace(self) -> None:
        rpm = self.settings.requests_per_minute
        if rpm > 0 and self._last_request is not None:
            wait = 60.0 / rpm - (self._clock() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._clock()

    def _post(self, payload: dict) -> dict:
        request = urllib.request.Request(
            self.settings.base_url + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            # A plain client name: some providers (Groq, behind Cloudflare) refuse Python's default
            # "Python-urllib/x.y" User-Agent with HTTP 403 (error 1010).
            headers={"Content-Type": "application/json", "Accept": "application/json",
                     "User-Agent": USER_AGENT},
            method="POST",
        )
        if self.settings.api_key:
            request.add_header("Authorization", f"Bearer {self.settings.api_key}")
        with urllib.request.urlopen(request, timeout=self.settings.timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def complete(self, messages: list[dict[str, str]]) -> str:
        """Return the text of the first choice. Raises LLMError after retries."""
        last_error = "no attempt made"
        for attempt in range(self.settings.max_retries + 1):
            payload = {"model": self.settings.model, "messages": messages, "temperature": 0}
            if self._json_mode:
                payload["response_format"] = {"type": "json_object"}
            self._pace()
            try:
                body = self._post(payload)
                content = body["choices"][0]["message"]["content"]
                if not isinstance(content, str) or not content.strip():
                    raise LLMError("empty response from model")
                return content
            except urllib.error.HTTPError as exc:
                detail = _error_text(exc)
                last_error = f"HTTP {exc.code}: {detail}"
                if exc.code == 400 and self._json_mode and "response_format" in detail.lower():
                    self._json_mode = False  # provider has no JSON mode; ask in the prompt only
                    continue
                if exc.code not in _RETRY_STATUS:
                    raise LLMError(last_error) from None
                delay = _retry_after(exc) or _backoff(attempt)
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
                last_error = f"connection problem: {getattr(exc, 'reason', exc)}"
                delay = _backoff(attempt)
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                last_error = f"unexpected response shape: {exc}"
                delay = _backoff(attempt)
            if attempt < self.settings.max_retries:
                self._sleep(delay)
        raise LLMError(last_error)


def _error_text(exc: urllib.error.HTTPError) -> str:
    try:
        text = exc.read().decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - best effort only
        text = ""
    return " ".join(text.split())[:300] or str(exc.reason)


def _retry_after(exc: urllib.error.HTTPError) -> float | None:
    value = exc.headers.get("Retry-After") if exc.headers else None
    try:
        return min(float(value), 120.0) if value else None
    except ValueError:
        return None


def _backoff(attempt: int) -> float:
    return min(2 ** attempt * 2.0, 60.0) + random.uniform(0, 1)

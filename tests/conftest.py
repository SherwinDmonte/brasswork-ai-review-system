"""Test isolation: no test may see the developer's real model settings.

Every test starts with the LLM_* environment variables removed and with .env
loading switched off, so a test can never reach a real API or pick up local
pacing settings. Tests that need settings set them explicitly.
"""

import pytest

LLM_VARIABLES = ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY",
                 "LLM_TIMEOUT", "LLM_MAX_RETRIES", "LLM_REQUESTS_PER_MINUTE")


@pytest.fixture(autouse=True)
def isolate_model_settings(monkeypatch):
    for name in LLM_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("brasswork.cli.load_env_file", lambda folder: False)

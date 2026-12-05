"""Loading LLM_* settings from a local .env file.

Only `.env` in the given folder (the folder the command is run from) is read.
python-dotenv's default search walks up from the *code's* location instead,
which would silently pick up a project .env from anywhere, including during
tests. Real environment variables always win over the file.
"""

from __future__ import annotations

from pathlib import Path


def load_env_file(folder: Path) -> bool:
    """Load `folder/.env` if it exists. Returns True if a file was loaded."""
    path = folder / ".env"
    if not path.is_file():
        return False
    try:
        from dotenv import load_dotenv
    except ImportError:  # python-dotenv is optional
        return False
    return load_dotenv(dotenv_path=path, override=False)

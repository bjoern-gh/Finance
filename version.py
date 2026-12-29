"""Single source of truth for the application version read from pyproject.toml."""

from __future__ import annotations

import tomllib
from pathlib import Path

_PYPROJECT_PATH = Path(__file__).resolve().parent / "pyproject.toml"


def get_app_version() -> str:
    """Return the version string defined in pyproject.toml (fallback '0.0.0')."""
    try:
        with open(_PYPROJECT_PATH, "rb") as f:
            data = tomllib.load(f)
        return str(data.get("project", {}).get("version") or "0.0.0")
    except (OSError, tomllib.TOMLDecodeError):
        return "0.0.0"


APP_VERSION = get_app_version()

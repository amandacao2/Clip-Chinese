"""Model/provider loading for worker processes (once per process)."""

from typing import Any

from app.core.config import Settings


def load_providers(settings: Settings) -> dict[str, Any]:
    return {}

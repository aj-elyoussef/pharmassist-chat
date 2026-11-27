"""Factory for the Anthropic client (kept separate so the SDK is only imported when needed)."""

from __future__ import annotations

import logging

from app.config import Settings

log = logging.getLogger(__name__)


def make_llm(settings: Settings):
    """Return an ``anthropic.Anthropic`` client, or ``None`` (demo mode) if no key is set."""
    if not settings.anthropic_api_key:
        log.warning("ANTHROPIC_API_KEY not set: running in demo mode (safety layer still active).")
        return None
    import anthropic

    return anthropic.Anthropic(api_key=settings.anthropic_api_key)

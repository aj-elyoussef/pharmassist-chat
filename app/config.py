"""Application settings, loaded from environment variables (and an optional .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

try:  # python-dotenv is optional at runtime
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass


# Region-specific emergency contacts used by the deterministic escalation templates.
LOCALES: dict[str, dict[str, str]] = {
    "AU": {
        "emergency": "000",
        "poisons": "the Poisons Information Centre on 13 11 26",
        "crisis": "Lifeline on 13 11 14",
        "urgent_care": "your GP, a pharmacist, or healthdirect on 1800 022 222",
    },
    "US": {
        "emergency": "911",
        "poisons": "Poison Control on 1-800-222-1222",
        "crisis": "the 988 Suicide & Crisis Lifeline (call or text 988)",
        "urgent_care": "your doctor, a pharmacist, or an urgent care clinic",
    },
    "UK": {
        "emergency": "999",
        "poisons": "NHS 111",
        "crisis": "Samaritans on 116 123",
        "urgent_care": "your GP, a pharmacist, or NHS 111",
    },
}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


@dataclass
class Settings:
    anthropic_api_key: str | None = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY") or None)
    claude_model: str = field(default_factory=lambda: os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5"))
    max_tokens: int = field(default_factory=lambda: _env_int("CLAUDE_MAX_TOKENS", 1024))
    max_tool_rounds: int = field(default_factory=lambda: _env_int("MAX_TOOL_ROUNDS", 5))
    history_turns: int = field(default_factory=lambda: _env_int("HISTORY_TURNS", 20))

    database_path: str = field(default_factory=lambda: os.getenv("DATABASE_PATH", "pharmassist.db"))

    openfda_api_key: str | None = field(default_factory=lambda: os.getenv("OPENFDA_API_KEY") or None)
    openfda_base_url: str = field(
        default_factory=lambda: os.getenv("OPENFDA_BASE_URL", "https://api.fda.gov/drug/label.json")
    )
    openfda_timeout: int = field(default_factory=lambda: _env_int("OPENFDA_TIMEOUT", 10))
    openfda_cache_ttl_hours: int = field(default_factory=lambda: _env_int("OPENFDA_CACHE_TTL_HOURS", 24))

    default_locale: str = field(default_factory=lambda: os.getenv("DEFAULT_LOCALE", "AU").upper())

    def contacts(self, locale: str | None = None) -> dict[str, str]:
        key = (locale or self.default_locale).upper()
        return LOCALES.get(key, LOCALES["AU"])

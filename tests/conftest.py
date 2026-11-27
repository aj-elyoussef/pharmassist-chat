"""Shared fixtures. All tests run offline: openFDA and Claude are replaced by fakes."""

from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATABASE_PATH", ":memory:")
os.environ.pop("ANTHROPIC_API_KEY", None)

from app.config import Settings  # noqa: E402
from app.services.memory import MemoryStore  # noqa: E402
from app.services.openfda import OpenFDAClient  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


@pytest.fixture
def label_payload() -> dict:
    return json.loads((FIXTURES / "lisinopril_label.json").read_text())


@pytest.fixture
def store(tmp_path) -> MemoryStore:
    s = MemoryStore(str(tmp_path / "test.db"))
    yield s
    s.close()


@pytest.fixture
def settings() -> Settings:
    return Settings(anthropic_api_key=None, database_path=":memory:", default_locale="AU")


class FakeFetcher:
    """Returns the lisinopril fixture for 'lisinopril'/'zestril', 404 (None) otherwise."""

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.urls: list[str] = []

    def __call__(self, url: str, timeout: int):
        self.urls.append(url)
        if "lisinopril" in url.lower() or "zestril" in url.lower():
            return json.loads(json.dumps(self.payload))
        return None


@pytest.fixture
def fetcher(label_payload) -> FakeFetcher:
    return FakeFetcher(label_payload)


@pytest.fixture
def fda(store, fetcher) -> OpenFDAClient:
    return OpenFDAClient(store=store, fetcher=fetcher)


# ---- Fake Claude client ------------------------------------------------------
def text_block(text: str):
    return SimpleNamespace(type="text", text=text)


def tool_block(name: str, args: dict, tool_id: str = "toolu_1"):
    return SimpleNamespace(type="tool_use", id=tool_id, name=name, input=args)


def response(*blocks, stop_reason: str = "end_turn"):
    return SimpleNamespace(content=list(blocks), stop_reason=stop_reason)


class FakeLLM:
    """Mimics ``anthropic.Anthropic().messages.create`` with a scripted list of responses."""

    def __init__(self, scripted: list) -> None:
        self.scripted = list(scripted)
        self.calls: list[dict] = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        if not self.scripted:
            raise AssertionError("FakeLLM ran out of scripted responses")
        return self.scripted.pop(0)

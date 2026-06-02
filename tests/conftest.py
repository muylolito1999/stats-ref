"""Shared pytest fixtures."""
from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def patch_extract_text(monkeypatch):
    """Return a helper that makes parse_bulletin read text from a fixture file."""

    def _apply(text: str):
        monkeypatch.setattr(
            "src.parse.extract_text",
            lambda _pdf: text,
        )

    return _apply

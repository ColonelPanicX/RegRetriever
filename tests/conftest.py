"""Shared pytest fixtures for RegRetriever tests."""

import pytest


@pytest.fixture(autouse=True)
def _offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never fetch the catalog from GitHub; a test that needs to sets its own env."""
    monkeypatch.setenv("REGRETRIEVER_OFFLINE", "1")

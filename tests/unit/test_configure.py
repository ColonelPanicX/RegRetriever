"""Unit tests for regretriever.configure."""

from pathlib import Path

import pytest

from regretriever.configure import DEFAULT_CONFIG, load_config, save_config


@pytest.mark.unit
def test_missing_config_returns_defaults(tmp_path: Path) -> None:
    assert load_config(tmp_path) == DEFAULT_CONFIG


@pytest.mark.unit
def test_config_round_trips(tmp_path: Path) -> None:
    save_config({"auto_check_on_launch": True}, tmp_path)

    cfg = load_config(tmp_path)
    assert cfg["auto_check_on_launch"] is True
    assert (tmp_path / ".regretriever-config.json").exists()

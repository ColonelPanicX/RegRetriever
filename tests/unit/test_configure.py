"""Unit tests for regretriever.configure."""

import json
from pathlib import Path

import pytest

from regretriever.configure import load_config


@pytest.mark.unit
def test_legacy_config_file_is_migrated(tmp_path: Path) -> None:
    (tmp_path / ".compligator-config.json").write_text(
        json.dumps({"auto_check_on_launch": True}), encoding="utf-8"
    )

    cfg = load_config(tmp_path)
    assert cfg["auto_check_on_launch"] is True
    assert (tmp_path / ".regretriever-config.json").exists()
    assert not (tmp_path / ".compligator-config.json").exists()

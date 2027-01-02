"""The command line: no network; downloads are replaced by a stand-in."""

from __future__ import annotations

import dataclasses
import json
import os
import signal
import subprocess
import sys
import time

import pytest

from regretriever import cli, engine, progress
from regretriever.downloaders import SERVICES_BY_KEY
from regretriever.downloaders.base import DownloadResult

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _own_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("REGRETRIEVER_SETTINGS", str(tmp_path / "settings.json"))


@pytest.fixture
def fake_cmmc(monkeypatch):
    """Stand in for the CMMC download; the test fills in what it returns."""
    result = DownloadResult(framework="cmmc")
    asked = []

    def run(folder, dry_run, force, state):
        names = [d.filename for d in _framework("cmmc").documents if progress.wanted(d.filename)]
        asked.extend(names)
        progress.set_total(len(names))
        for name in names:
            progress.file_done(name, "downloaded")
        result.downloaded = names
        return result

    stand_in = dataclasses.replace(SERVICES_BY_KEY["cmmc"], runner=run)
    monkeypatch.setitem(SERVICES_BY_KEY, "cmmc", stand_in)
    return result, asked


def _framework(key):
    return next(f for f in engine.frameworks() if f.key == key)


def test_no_command_prints_help(capsys):
    assert cli.run([]) == 0
    assert "regretriever get cmmc hipaa" in capsys.readouterr().out


def test_list_counts_files_in_the_folder(tmp_path, capsys):
    fw = _framework("gdpr")
    (tmp_path / fw.subdir).mkdir()
    (tmp_path / fw.subdir / fw.documents[0].filename).write_bytes(b"%PDF")
    assert cli.run(["list", "--json", "--folder", str(tmp_path)]) == 0
    rows = {r["framework"]: r for r in json.loads(capsys.readouterr().out)}
    assert len(rows) == len(engine.CORE)
    assert (rows["gdpr"]["here"], rows["gdpr"]["documents"]) == (1, 3)

    cli.run(["list", "gdpr", "--folder", str(tmp_path)])
    out = capsys.readouterr().out
    assert "1 of 3 here" in out and out.count("[x]") == 1 and out.count("[ ]") == 2


def test_search_needs_every_word(tmp_path, capsys):
    cli.run(["search", "zero trust", "strategy", "--json", "--folder", str(tmp_path)])
    found = json.loads(capsys.readouterr().out)
    assert found
    for row in found:
        text = f"{row['title']} {row['file']} {row['section']}".lower()
        assert all(w in text for w in ("zero", "trust", "strategy"))
    cli.run(["search", "no-such-document", "--folder", str(tmp_path)])
    assert "Nothing found" in capsys.readouterr().out


def test_get_downloads_and_sums_up(tmp_path, capsys, fake_cmmc):
    assert cli.run(["get", "CMMC", "--folder", str(tmp_path)]) == cli.OK
    out = capsys.readouterr().out
    total = len(_framework("cmmc").documents)
    assert f"[{total}/{total}] saved:" in out and f"{total} new" in out


def test_get_only_matching_documents(tmp_path, fake_cmmc):
    _, asked = fake_cmmc
    name = _framework("cmmc").documents[0].filename
    assert cli.run(["get", "cmmc", "--only", name.upper(), "--folder", str(tmp_path)]) == cli.OK
    assert asked == [name]


def test_get_reports_problems_in_the_exit_code(tmp_path, capsys, fake_cmmc):
    result, _ = fake_cmmc
    result.errors.append(("x.pdf", "HTTP 404", "https://example.org/x.pdf"))
    assert cli.run(["get", "cmmc", "--quiet", "--folder", str(tmp_path)]) == cli.PROBLEMS
    out = capsys.readouterr().out
    assert "failed: x.pdf: HTTP 404 (https://example.org/x.pdf)" in out and "saved:" not in out


def test_add_files_your_own_copy_under_its_standard_name(tmp_path, capsys):
    mine = tmp_path / "bought last year.pdf"
    mine.write_bytes(b"%PDF-1.7 mine")
    docs = ["--folder", str(tmp_path / "docs")]
    assert cli.run(["add", "iso27k", str(mine), "--as", "iso-iec-27001", *docs]) == cli.OK
    assert (tmp_path / "docs/iso27k/ISO-IEC-27001.pdf").read_bytes() == mine.read_bytes()
    assert cli.run(["add", "iso27k", str(mine), "--as", "ISO-IEC-27001", *docs]) == cli.USAGE
    assert "--replace" in capsys.readouterr().err
    assert cli.run(["add", "iso27k", str(mine), "--as", "ISO-99", *docs]) == cli.USAGE
    assert cli.run(["get", "iso27k", *docs]) == cli.USAGE
    assert "regretriever add iso27k" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv", [["get"], ["get", "cmmc", "--all"], ["get", "nope"], ["get", "cmmc", "--only", "zz"]]
)
def test_wrong_use_is_explained(argv, tmp_path, capsys):
    assert cli.run([*argv, "--folder", str(tmp_path)]) == cli.USAGE
    assert capsys.readouterr().err.startswith("regretriever: ")


def test_folder_is_remembered(tmp_path, capsys):
    assert cli.run(["folder", str(tmp_path / "docs")]) == cli.OK
    capsys.readouterr()
    cli.run(["folder"])
    assert capsys.readouterr().out.strip() == str(tmp_path / "docs")


def test_command_line_does_not_need_the_desktop_libraries():
    code = (
        "import sys; from regretriever import cli; cli.run(['folder']);"
        "print('PySide6' in sys.modules)"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.splitlines()[-1] == "False"


def test_ctrl_c_stops_cleanly_and_keeps_what_is_done(tmp_path, capsys, monkeypatch):
    def run(folder, dry_run, force, state):
        progress.file_done("first.pdf", "downloaded")
        os.kill(os.getpid(), signal.SIGINT)
        for _ in range(500):
            time.sleep(0.01)
            progress.check_cancel()
        raise AssertionError("never told to stop")

    stand_in = dataclasses.replace(SERVICES_BY_KEY["cmmc"], runner=run)
    monkeypatch.setitem(SERVICES_BY_KEY, "cmmc", stand_in)
    assert cli.run(["get", "cmmc", "--folder", str(tmp_path)]) == cli.STOPPED
    assert "1 new, 0 already here, stopped early" in capsys.readouterr().out

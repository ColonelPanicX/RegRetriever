"""Engine, progress hooks and settings: no network, no GUI."""

from __future__ import annotations

import threading

import pytest

from regretriever import engine, progress, settings
from regretriever.downloaders import SERVICES_BY_KEY
from regretriever.downloaders.base import DownloadResult

# --- progress hooks ---------------------------------------------------------------


@pytest.mark.unit
def test_progress_helpers_do_nothing_outside_a_job():
    progress.set_total(3)
    progress.file_done("a.pdf", "downloaded")
    progress.check_cancel()
    assert progress.wanted("anything.pdf")


@pytest.mark.unit
def test_progress_job_relays_events_filters_and_cancels():
    seen = []
    with progress.job(lambda kind, args: seen.append((kind, args)), wanted={"A.pdf"}) as cancel:
        progress.set_total(1)
        progress.file_done("A.pdf", "downloaded")
        assert progress.wanted("a.PDF") and not progress.wanted("b.pdf")
        cancel.set()
        with pytest.raises(progress.Cancelled):
            progress.check_cancel()
    assert seen == [("total", (1,)), ("file", ("A.pdf", "downloaded"))]
    assert progress.wanted("b.pdf")  # job over: no filter


# --- settings ----------------------------------------------------------------------


@pytest.mark.unit
def test_settings_default_and_round_trip(monkeypatch, tmp_path):
    path = tmp_path / "cfg" / "settings.json"
    monkeypatch.setenv("REGRETRIEVER_SETTINGS", str(path))
    first = settings.load_settings()
    assert first.browser_fallback and first.folder.name == "RegRetriever"
    first.data_folder = str(tmp_path / "docs")
    first.appearance = "light"
    settings.save_settings(first)
    again = settings.load_settings()
    assert again.folder == tmp_path / "docs" and again.appearance == "light"


@pytest.mark.unit
def test_settings_ignore_unknown_and_broken_files(monkeypatch, tmp_path):
    path = tmp_path / "settings.json"
    monkeypatch.setenv("REGRETRIEVER_SETTINGS", str(path))
    path.write_text('{"appearance": "light", "from_the_future": 1}')
    assert settings.load_settings().appearance == "light"
    path.write_text("not json")
    assert settings.load_settings().appearance == "dark"


# --- frameworks and files ------------------------------------------------------------


@pytest.mark.unit
def test_core_frameworks_come_from_registry_and_catalog():
    fws = {fw.key: fw for fw in engine.frameworks()}
    assert list(fws) == [key for _g, key, _l in engine.CORE]
    finals = fws["nist-finals"]
    assert finals.expected == len(finals.documents) > 500
    assert {"SP 800", "SP 1800", "FIPS", "NIST IR"} <= {d.section for d in finals.documents}
    assert len(fws["dfars-far"].documents) == fws["dfars-far"].expected == 32
    assert all(SERVICES_BY_KEY[k].subdir == fw.subdir for k, fw in fws.items())


@pytest.mark.unit
def test_files_on_disk_skip_partial_and_hidden(tmp_path):
    fw = next(f for f in engine.frameworks() if f.key == "cmmc")
    root = tmp_path / fw.subdir
    root.mkdir()
    for name in ("FAQsv6.pdf", "x.pdf.part", ".hidden", "Other.pdf"):
        (root / name).write_bytes(b"x")
    assert [p.name for p in engine.files_on_disk(tmp_path, fw)] == ["FAQsv6.pdf", "Other.pdf"]
    names = [d.filename for d in engine.documents_for(tmp_path, fw)]
    assert names.count("FAQsv6.pdf") == 1 and names[-1] == "Other.pdf"


# --- jobs -------------------------------------------------------------------------


def _fake_runner(names, fail_at=None):
    def run(output_dir, dry_run, force, state):
        result = DownloadResult(framework="x")
        wanted = [n for n in names if progress.wanted(n)]
        progress.set_total(len(wanted))
        for i, name in enumerate(wanted):
            progress.check_cancel()
            if i == fail_at:
                raise RuntimeError("boom")
            result.downloaded.append(name)
            progress.file_done(name, "downloaded")
        result.watched.append("gone.pdf: listed in a rule")
        return result

    return run


def _run_job(monkeypatch, tmp_path, runners, wanted=None, cancel_after=None):
    for key, runner in runners.items():
        monkeypatch.setattr(SERVICES_BY_KEY[key], "runner", runner, raising=False)
    events = []
    chosen = [fw for fw in engine.frameworks() if fw.key in runners]
    job = engine.Job(tmp_path, chosen, lambda *e: events.append(e), wanted=wanted)

    def listener(*e):
        events.append(e)
        if (
            cancel_after
            and e[0] == "file"
            and len([x for x in events if x[0] == "file"]) == (cancel_after)
        ):
            job.cancel()

    job.listener = listener
    job.run()  # in this thread: deterministic
    return events


@pytest.fixture
def frozen_services(monkeypatch):
    # ServiceDef is frozen; swap in plain copies the test can change.
    import dataclasses

    for key in list(SERVICES_BY_KEY):
        svc = SERVICES_BY_KEY[key]
        monkeypatch.setitem(SERVICES_BY_KEY, key, _Mutable(**dataclasses.asdict(svc)))


class _Mutable:
    def __init__(self, **kw):
        self.__dict__.update(kw)


@pytest.mark.unit
def test_job_runs_frameworks_and_saves_results(monkeypatch, tmp_path, frozen_services):
    events = _run_job(
        monkeypatch,
        tmp_path,
        {"cmmc": _fake_runner(["a.pdf", "b.pdf"]), "dfars-far": _fake_runner(["c.html"])},
        wanted={"cmmc": {"b.pdf"}},
    )
    kinds = [e[0] for e in events]
    assert kinds[0] == "start" and kinds[-1] == "finished"
    assert ("file", "cmmc", "b.pdf", "downloaded") in events
    assert ("file", "cmmc", "a.pdf", "downloaded") not in events  # unticked
    results = engine.load_results(tmp_path)
    assert results is not None and not results.cancelled
    assert [f.downloaded for f in results.frameworks] == [["b.pdf"], ["c.html"]]
    assert results.frameworks[0].watched == ["gone.pdf: listed in a rule"]
    report = engine.write_report(tmp_path, results)
    assert report.parent.name == "Reports" and "| CMMC program documents | 1 |" in (
        report.read_text()
    )


@pytest.mark.unit
def test_cancel_keeps_finished_files_and_stops(monkeypatch, tmp_path, frozen_services):
    events = _run_job(
        monkeypatch,
        tmp_path,
        {"cmmc": _fake_runner(["a.pdf", "b.pdf", "c.pdf"]), "dfars-far": _fake_runner(["d"])},
        cancel_after=1,
    )
    results = events[-1][2]
    assert results.cancelled and len(results.frameworks) == 1
    assert results.frameworks[0].stopped and results.frameworks[0].downloaded == ["a.pdf"]


@pytest.mark.unit
def test_one_crash_does_not_end_the_job(monkeypatch, tmp_path, frozen_services):
    events = _run_job(
        monkeypatch,
        tmp_path,
        {"cmmc": _fake_runner(["a.pdf", "b.pdf"], fail_at=1), "dfars-far": _fake_runner(["d"])},
    )
    results = events[-1][2]
    crashed, fine = results.frameworks
    assert crashed.stopped and "unexpected problem: boom" in crashed.notices[0]
    assert fine.downloaded == ["d"] and not results.cancelled


@pytest.mark.unit
def test_job_is_a_background_thread(tmp_path):
    job = engine.Job(tmp_path, [], lambda *e: None)
    assert isinstance(job, threading.Thread) and job.daemon


# --- signs of life during a download -----------------------------------------------


@pytest.mark.unit
def test_transfer_events_are_limited_but_the_last_one_always_arrives():
    seen = []
    with progress.job(lambda kind, args: seen.append((kind, *args))):
        for done in range(100, 1000, 100):
            progress.transfer("a.pdf", done, 1000)
        progress.transfer("a.pdf", 1000, 1000, final=True)
    assert seen[0] == ("transfer", "a.pdf", 100, 1000)
    assert seen[-1] == ("transfer", "a.pdf", 1000, 1000)
    assert len(seen) == 2


@pytest.mark.unit
def test_fetch_says_what_it_is_waiting_for(monkeypatch):
    from regretriever.downloaders import base

    class Reply:
        headers: dict = {}

        def __init__(self, status):
            self.status_code = status

        def close(self):
            pass

    class Site:
        replies = [Reply(503), Reply(200)]

        def request(self, *_args, **_kwargs):
            return self.replies.pop(0)

    monkeypatch.setattr(base.time, "sleep", lambda _s: None)
    seen = []
    with progress.job(lambda kind, args: seen.append((kind, *args))):
        base.fetch(Site(), "https://example.gov/a.pdf")
    assert [e[2] for e in seen] == [False, True, False]
    assert seen[0][1] == "Connecting to example.gov"
    assert "is busy (HTTP 503)" in seen[1][1] and "(try 2 of 4)" in seen[1][1]

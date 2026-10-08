import itertools

import pytest

import blip


class FakeSession:
    """Stands in for etw.Session: the ETW half cannot run on a test machine
    (no Windows, no administrator rights), so the wiring around it is what
    these tests cover."""

    def __init__(self, batches=(), fail=None):
        self._batches = itertools.chain(batches, itertools.repeat({}))
        self.fail = fail
        self.started = self.stopped = False

    def start(self):
        if self.fail:
            raise self.fail
        self.started = True
        return True

    def stop(self):
        self.stopped = True

    def drain(self):
        return next(self._batches)


class Clock:
    def __init__(self): self.t = 0.0
    def __call__(self): return self.t
    def advance(self, n): self.t += n


# ------------------------------------------------------------------ startup

def test_disabled_by_default_before_start_is_called(store):
    # TC-036 / FR-501
    pm = blip.ProcMonitor(store)
    assert pm.enabled is False


def test_start_degrades_gracefully_when_etw_is_unavailable(store):
    # TC-037, TC-038 / FR-504: no administrator rights on this machine, which
    # is the common case Blip must survive without crashing.
    pm = blip.ProcMonitor(store)
    assert pm.start() is False
    assert pm.enabled is False
    pm.stop()  # safe even though nothing started


def test_failure_reason_is_recorded_for_the_dashboard(store):
    # TC-039 / FR-507
    pm = blip.ProcMonitor(store, session=FakeSession(fail=PermissionError("needs admin")))
    assert pm.start() is False
    assert "needs admin" in pm.reason


def test_start_succeeds_once_a_session_is_available(store):
    # TC-064 / FR-503
    session = FakeSession()
    pm = blip.ProcMonitor(store, session=session)
    assert pm.start() is True
    assert pm.enabled is True and session.started is True


# --------------------------------------------------------------- collection

def test_polling_attributes_bytes_to_process_names(store, monkeypatch):
    # TC-064 / FR-505
    session = FakeSession([{111: (900, 100)}])
    pm = blip.ProcMonitor(store, session=session)
    monkeypatch.setattr(pm, "name_for", lambda pid: "chrome.exe")
    pm.start()
    pm.poll()
    pm.flush()
    assert store.top_processes("0000-00-00") == [("chrome.exe", 900, 100)]


def test_bytes_are_summed_across_polls_before_one_disk_write(store, monkeypatch):
    # TC-065 / NFR-01: per-process rows must not add a disk write per sample
    clock = Clock()
    session = FakeSession([{1: (10, 1)}, {1: (20, 2)}, {1: (30, 3)}])
    pm = blip.ProcMonitor(store, session=session, now=clock)
    monkeypatch.setattr(pm, "name_for", lambda pid: "app.exe")
    pm.start()
    for _ in range(3):
        clock.advance(5)
        pm.poll()
    assert store.top_processes("0000-00-00") == []   # nothing written yet
    clock.advance(60)
    pm.poll()
    assert store.top_processes("0000-00-00") == [("app.exe", 60, 6)]


def test_several_pids_of_one_program_collapse_into_one_row(store, monkeypatch):
    # TC-066 / FR-506: a browser has many processes but one name
    session = FakeSession([{1: (100, 0), 2: (50, 0), 3: (5, 0)}])
    pm = blip.ProcMonitor(store, session=session)
    monkeypatch.setattr(pm, "name_for", lambda pid: "chrome.exe" if pid < 3 else "code.exe")
    pm.start()
    pm.poll()
    pm.flush()
    assert store.top_processes("0000-00-00") == [("chrome.exe", 150, 0), ("code.exe", 5, 0)]


def test_polling_is_a_no_op_while_disabled(store):
    # TC-036 / FR-501: registered as a sampler listener either way
    pm = blip.ProcMonitor(store)
    pm.poll(1234.0, 56.0)          # called with the sampler's rate arguments
    pm.flush()
    assert store.top_processes("0000-00-00") == []


def test_stop_flushes_what_is_still_in_memory(store, monkeypatch):
    # TC-067 / FR-506: quitting must not throw away the last minute
    session = FakeSession([{1: (42, 7)}])
    pm = blip.ProcMonitor(store, session=session)
    monkeypatch.setattr(pm, "name_for", lambda pid: "app.exe")
    pm.start()
    pm.poll()
    pm.stop()
    assert store.top_processes("0000-00-00") == [("app.exe", 42, 7)]
    assert session.stopped is True


# --------------------------------------------------------------- pid naming

def test_unknown_pid_falls_back_to_a_label_instead_of_raising(store):
    # TC-068 / NFR-05: short-lived processes are gone by the time we look
    pm = blip.ProcMonitor(store)
    assert pm.name_for(0x7FFFFFFF) == "pid 2147483647"


def test_names_are_resolved_once_per_pid(store, monkeypatch):
    # TC-068 / NFR-01: psutil lookups are far more expensive than the counter
    calls = []

    class FakeProc:
        def __init__(self, pid): calls.append(pid)
        def name(self): return "app.exe"

    monkeypatch.setattr(blip.psutil, "Process", FakeProc)
    pm = blip.ProcMonitor(store)
    for _ in range(5):
        assert pm.name_for(99) == "app.exe"
    assert calls == [99]


def test_name_cache_cannot_grow_without_bound(store):
    # TC-068 / NFR-04
    pm = blip.ProcMonitor(store)
    for pid in range(blip.ProcMonitor.NAME_CACHE_MAX + 10):
        pm.name_for(pid)
    assert len(pm._names) <= blip.ProcMonitor.NAME_CACHE_MAX


# ---------------------------------------------------------------- dashboard

def test_dashboard_process_table_explains_itself_when_disabled(tmp_path, store, tk_root):
    # TC-037 / FR-507
    cfg = blip.Config(tmp_path / "config.json")
    dash = blip.Dashboard(tk_root, cfg, store, blip.Meter(cfg, store))
    try:
        dash._update_procs()
        assert "process_monitor" in dash.proc_label.cget("text")
    finally:
        dash.hide()
        dash.frame.destroy()


def test_dashboard_shows_why_the_monitor_could_not_start(tmp_path, store, tk_root):
    # TC-039 / FR-507
    cfg = blip.Config(tmp_path / "config.json")
    cfg.data["process_monitor"] = True
    dash = blip.Dashboard(tk_root, cfg, store, blip.Meter(cfg, store))
    pm = blip.ProcMonitor(store, session=FakeSession(fail=PermissionError("needs admin")))
    pm.start()
    dash.proc_monitor = pm
    try:
        dash._update_procs()
        assert "needs admin" in dash.proc_label.cget("text")
    finally:
        dash.hide()
        dash.frame.destroy()

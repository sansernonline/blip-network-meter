import struct

import pytest

import etw


def ev(pid, size):
    return struct.pack("<II", pid, size)


# ------------------------------------------------------------------ layout

def test_win32_struct_layout_matches_documented_x64_sizes():
    # TC-076 / FR-503: the EventRecordCallback field sits at a fixed offset in
    # EVENT_TRACE_LOGFILEW. If any struct above it is mistyped the callback
    # pointer lands in the wrong place and ETW corrupts memory instead of
    # failing, so the sizes are asserted before a session is ever opened.
    sizes = etw.check_layout()
    assert sizes == etw.SIZES


def test_session_refuses_to_start_when_layout_is_wrong(monkeypatch):
    # TC-077 / FR-504
    monkeypatch.setitem(etw.SIZES, "EVENT_RECORD", 999)
    with pytest.raises(RuntimeError, match="layout mismatch"):
        etw.check_layout()


# ------------------------------------------------------------------- parse

@pytest.mark.parametrize("event_id", sorted(etw.RECV_IDS))
def test_every_receive_event_counts_as_download(event_id):
    # TC-078 / FR-505 -- TCPv4, TCPv6, UDPv4, UDPv6
    assert etw.parse(event_id, ev(4321, 1500), 8) == (4321, 1500, 0)


@pytest.mark.parametrize("event_id", sorted(etw.SENT_IDS))
def test_every_send_event_counts_as_upload(event_id):
    # TC-078 / FR-505
    assert etw.parse(event_id, ev(4321, 1500), 8) == (4321, 0, 1500)


def test_non_transfer_events_are_ignored():
    # TC-079: connect/disconnect/retransmit carry no byte count we want
    for event_id in (12, 13, 14, 15, 16, 17):
        assert etw.parse(event_id, ev(1, 1), 8) is None


def test_truncated_event_payload_is_ignored_not_misread():
    # TC-079 / NFR-05
    assert etw.parse(11, b"\x01\x02\x03", 3) is None


# -------------------------------------------------------------- aggregator

def test_totals_accumulate_per_pid_and_direction():
    # TC-080 / FR-505
    agg = etw.Aggregator()
    agg.add(11, ev(100, 500), 8)     # pid 100 down 500
    agg.add(10, ev(100, 300), 8)     # pid 100 up 300
    agg.add(43, ev(200, 50), 8)      # pid 200 down 50  (UDP)
    agg.add(42, ev(100, 7), 8)       # pid 100 up 7     (UDP)
    assert agg.drain() == {100: (500, 307), 200: (50, 0)}


def test_drain_resets_so_totals_are_never_double_counted():
    # TC-081 / FR-506
    agg = etw.Aggregator()
    agg.add(11, ev(1, 10), 8)
    assert agg.drain() == {1: (10, 0)}
    assert agg.drain() == {}


def test_ignored_events_do_not_increment_the_event_counter():
    # TC-079
    agg = etw.Aggregator()
    assert agg.add(12, ev(1, 1), 8) is False
    assert agg.add(11, ev(1, 1), 8) is True
    assert agg.events == 1


def test_aggregator_is_safe_under_concurrent_writers():
    # TC-082 / NFR-05: the ETW callback thread writes while the sampler drains
    import threading
    agg = etw.Aggregator()
    stop = threading.Event()
    drained = []

    def writer():
        for _ in range(2000):
            agg.add(11, ev(7, 1), 8)
        stop.set()

    def reader():
        while not stop.is_set():
            drained.append(agg.drain())
        drained.append(agg.drain())

    t1, t2 = threading.Thread(target=writer), threading.Thread(target=reader)
    t1.start(); t2.start(); t1.join(); t2.join()
    assert sum(v[0] for d in drained for v in d.values()) == 2000


def test_session_constructs_without_touching_win32():
    # TC-083: importing etw.py on a non-Windows CI runner must not fail
    session = etw.Session()
    assert session.running is False
    assert session.drain() == {}


# ------------------------------------------------- session lifecycle (mocked)
# The real session cannot run here: ETW needs Windows and administrator
# rights. What is testable is that Blip calls the Win32 sequence in the right
# order and tears it down again, which is where this kind of code usually
# breaks.

class FakeAdvapi:
    def __init__(self, start_rc=0):
        self.calls = []
        self.start_rc = start_rc
        for name in ("StartTraceW", "ControlTraceW", "EnableTraceEx2",
                     "CloseTrace", "ProcessTrace", "OpenTraceW"):
            setattr(self, name, self._stub(name))

    def _stub(self, name):
        def call(*args):
            self.calls.append(name)
            if name == "StartTraceW":
                args[0]._obj.value = 7777
                return self.start_rc
            if name == "OpenTraceW":
                return 4242
            return 0
        call.argtypes = call.restype = None
        return call

    def names(self):
        return [c for c in self.calls]


@pytest.fixture
def fake_win32(monkeypatch):
    import ctypes
    advapi = FakeAdvapi()
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: advapi, raising=False)
    return advapi


def test_start_calls_the_win32_sequence_in_order(fake_win32):
    # TC-084 / FR-503
    session = etw.Session()
    assert session.start() is True
    try:
        # a stale session from an earlier crash is stopped first
        assert fake_win32.calls[:4] == ["ControlTraceW", "StartTraceW",
                                        "EnableTraceEx2", "OpenTraceW"]
        assert "ProcessTrace" in fake_win32.calls or session.running
    finally:
        session.stop()


def test_stop_closes_the_session_and_the_trace(fake_win32):
    # TC-085 / FR-504: leaving an ETW session registered would keep costing
    # CPU after Blip exits
    session = etw.Session()
    session.start()
    session.stop()
    assert fake_win32.calls[-2:] == ["ControlTraceW", "CloseTrace"] or \
           set(fake_win32.calls[-3:]) >= {"ControlTraceW", "CloseTrace"}
    assert session.running is False


def test_access_denied_is_reported_as_a_permission_error(monkeypatch):
    # TC-038 / FR-504
    import ctypes
    advapi = FakeAdvapi(start_rc=etw.ERROR_ACCESS_DENIED)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: advapi, raising=False)
    with pytest.raises(PermissionError, match="administrator"):
        etw.Session().start()


def test_callback_counts_only_transfer_events(fake_win32):
    # TC-086 / FR-505: exercises the hot path itself with a synthetic record
    import ctypes
    session = etw.Session()
    session.start()
    try:
        payload = ctypes.create_string_buffer(ev(555, 1234), 8)
        rec = etw.EVENT_RECORD()
        rec.UserDataLength = 8
        rec.UserData = ctypes.cast(payload, ctypes.c_void_p)
        rec.EventHeader.EventDescriptor.Id = 11        # TCPv4 recv
        session._on_event(ctypes.pointer(rec))
        rec.EventHeader.EventDescriptor.Id = 13        # disconnect - ignored
        session._on_event(ctypes.pointer(rec))
        assert session.drain() == {555: (1234, 0)}
    finally:
        session.stop()


def test_callback_never_raises_into_the_etw_thread(fake_win32):
    # TC-087 / NFR-05: an exception crossing back into ETW would tear down the
    # session, so the callback swallows and counts instead
    session = etw.Session()
    session.start()
    try:
        session._on_event(None)
        assert session.totals.dropped == 1
    finally:
        session.stop()

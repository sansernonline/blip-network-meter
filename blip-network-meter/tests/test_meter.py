import blip


class Counter:
    def __init__(self, bytes_recv, bytes_sent):
        self.bytes_recv = bytes_recv
        self.bytes_sent = bytes_sent


class FakeClock:
    """A controllable clock: holds whatever time was last set, no matter how
    many times it's read within one sample() call."""

    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def make_meter(config, store, counters, clock):
    it = iter(counters)
    return blip.Meter(config, store, counters_fn=lambda: next(it), now=clock)


def fresh_config():
    cfg = blip.Config.__new__(blip.Config)
    cfg.data = dict(blip.DEFAULT_CONFIG)
    return cfg


def test_skips_interfaces_in_skip_list(store):
    # TC-002 / FR-102
    cfg = fresh_config()
    counters = [{"Loopback Pseudo-Interface": Counter(0, 0), "Ethernet": Counter(0, 0)}]
    m = make_meter(cfg, store, counters, FakeClock(0.0))
    m.sample()
    assert m.interfaces == ["Ethernet"]


def test_rate_is_bytes_delta_over_time_delta(store):
    # TC-003 / FR-103
    cfg = fresh_config()
    counters = [{"Ethernet": Counter(0, 0)}, {"Ethernet": Counter(1000, 200)}]
    clock = FakeClock(0.0)
    m = make_meter(cfg, store, counters, clock)
    m.sample()
    clock.t = 1.0
    m.sample()
    assert m.rate_rx == 1000
    assert m.rate_tx == 200
    assert m.session_rx == 1000
    assert m.session_tx == 200


def test_counter_reset_is_skipped_not_recorded_as_spike(store):
    # TC-041, TC-042 / FR-104
    cfg = fresh_config()
    counters = [{"Ethernet": Counter(5000, 500)}, {"Ethernet": Counter(10, 5)}]
    clock = FakeClock(0.0)
    m = make_meter(cfg, store, counters, clock)
    m.sample()
    clock.t = 1.0
    m.sample()
    assert m.rate_rx == 0
    assert m.rate_tx == 0
    assert m.session_rx == 0


def test_sample_after_long_gap_is_skipped_not_counted_as_spike(store):
    # TC-043 / FR-105: machine slept for a while, gap > 60s must be dropped.
    cfg = fresh_config()
    counters = [{"Ethernet": Counter(0, 0)}, {"Ethernet": Counter(10_000_000, 0)}]
    clock = FakeClock(0.0)
    m = make_meter(cfg, store, counters, clock)
    m.sample()
    clock.t = 900.0
    m.sample()
    assert m.rate_rx == 0
    assert m.session_rx == 0
    # the baseline still moves forward so the next real sample is correct
    assert m._prev[1] == 10_000_000


def test_becomes_quiet_only_after_30_continuous_seconds_below_threshold(store):
    # FR-107
    cfg = fresh_config()
    cfg.data["idle_bytes"] = 100
    counters = [{"Ethernet": Counter(0, 0)}, {"Ethernet": Counter(0, 0)}]
    clock = FakeClock(0.0)
    m = make_meter(cfg, store, counters, clock)
    m.sample()  # baseline sample, nothing to compare yet
    clock.t = 5.0
    m.sample()  # delta below idle_bytes -> quiet timer starts at t=5.0
    assert m.is_quiet(20.0) is False  # only 15s quiet so far
    assert m.is_quiet(34.0) is False  # 29s, still short of the 30s rule
    assert m.is_quiet(36.0) is True  # 31s of continuous quiet


def test_traffic_returns_mode_to_busy_immediately(store):
    # FR-107: any sample above idle_bytes clears the quiet timer right away.
    cfg = fresh_config()
    cfg.data["idle_bytes"] = 100
    counters = [{"Ethernet": Counter(0, 0)}, {"Ethernet": Counter(0, 0)}, {"Ethernet": Counter(1_000_000, 0)}]
    clock = FakeClock(0.0)
    m = make_meter(cfg, store, counters, clock)
    m.sample()
    clock.t = 5.0
    m.sample()
    assert m.is_quiet(40.0) is True
    clock.t = 40.0
    m.sample()  # a burst of traffic arrives
    assert m.is_quiet(40.0) is False


def test_mode_prefers_window_open_over_quiet_or_busy(store):
    # FR-106
    cfg = fresh_config()
    m = blip.Meter(cfg, store)
    assert m.mode() == ("busy", cfg["poll_busy"])
    m.window_open = True
    assert m.mode() == ("open", cfg["poll_open"])


def test_flush_writes_pending_bytes_after_60_seconds(store):
    # TC-008 / FR-108: 60s must pass since the *last flush*, not since the
    # previous sample (samples keep polling every 2-5s in between).
    cfg = fresh_config()
    counters = [{"Ethernet": Counter(0, 0)}, {"Ethernet": Counter(500, 50)}, {"Ethernet": Counter(500, 50)}]
    clock = FakeClock(0.0)
    wall = FakeClock(1_700_000_000)  # fixed wall time -> stays within one hour
    it = iter(counters)
    m = blip.Meter(cfg, store, counters_fn=lambda: next(it), now=clock, wall=wall)
    m.sample()
    clock.t = 2.0
    m.sample()  # accumulates 500 rx / 50 tx into the pending buffer
    m._last_flush = -1000.0  # pretend the last disk write was long ago
    clock.t = 4.0
    m.sample()  # no new bytes, but the 60s flush interval has now elapsed
    hour = m._hour_key()
    rx, tx = store.hourly(hour, hour)[hour]
    assert (rx, tx) == (500, 50)
    assert m._pending_rx == 0


def test_flush_on_hour_boundary_attributes_bytes_to_the_old_hour(store):
    # FR-108: bytes measured before midnight-of-the-hour must land in that
    # hour's row, not the new hour's, even though the flush happens after.
    cfg = fresh_config()
    counters = [{"Ethernet": Counter(0, 0)}, {"Ethernet": Counter(500, 50)}]
    clock = FakeClock(0.0)
    wall = FakeClock(1_700_000_000)
    it = iter(counters)
    m = blip.Meter(cfg, store, counters_fn=lambda: next(it), now=clock, wall=wall)
    old_hour = m._hour_key()
    m.sample()
    wall.t += 3600  # the wall clock ticks into the next hour
    clock.t = 1.0
    m.sample()
    rx, tx = store.hourly(old_hour, old_hour)[old_hour]
    assert (rx, tx) == (500, 50)


def test_stop_flushes_remaining_pending_bytes(store):
    # TC-010 / FR-110
    cfg = fresh_config()
    m = blip.Meter(cfg, store)
    m._pending_rx, m._pending_tx = 321, 12
    m.stop()
    hour = m._hour_key()
    rx, tx = store.hourly(hour, hour)[hour]
    assert (rx, tx) == (321, 12)


def test_reset_session_clears_peak_and_session_only(store):
    # TC-017 / FR-207 companion behaviour
    cfg = fresh_config()
    m = blip.Meter(cfg, store)
    m.session_rx, m.peak_rx = 5000, 999
    m.reset_session()
    assert m.session_rx == 0
    assert m.peak_rx == 0

from datetime import datetime

import blip


def test_fmt_size_rounds_through_units():
    assert blip.fmt_size(0) == "0 B"
    assert blip.fmt_size(512) == "512 B"
    assert blip.fmt_size(1024) == "1.00 KB"
    assert blip.fmt_size(1024 * 1024) == "1.00 MB"
    assert blip.fmt_size(1024 ** 3) == "1.00 GB"


def test_fmt_size_never_negative():
    assert blip.fmt_size(-500) == "0 B"


def test_fmt_rate_bytes_default_unit():
    assert blip.fmt_rate(0) == "0 B/s"
    assert blip.fmt_rate(1024) == "1.0 KB/s"
    assert blip.fmt_rate(1024 * 1024) == "1.0 MB/s"


def test_fmt_rate_bits_unit_uses_base_1000():
    # FR-604: when unit is "bits", rates show as bits/second (base 1000).
    assert blip.fmt_rate(125, unit="bits") == "1.0 Kbps"
    assert blip.fmt_rate(125_000, unit="bits") == "1.0 Mbps"


def test_fmt_short_used_for_tray_digits():
    assert blip.fmt_short(0) == "0"
    assert blip.fmt_short(999) == "999"
    assert blip.fmt_short(1_400_000) == "1.3M"
    assert blip.fmt_short(320_000) == "312K"


def test_nice_max_rounds_up_to_round_numbers():
    # FR-312: axis max must round up to 1/2/2.5/5/10 * 10^n, never a raw value.
    assert blip.nice_max(0) == 1
    assert blip.nice_max(7) == 10
    assert blip.nice_max(23) == 25
    assert blip.nice_max(120) == 200
    assert blip.nice_max(1_100_000) == 2_000_000


def test_hours_back_returns_24_hours_ending_now():
    now = datetime(2026, 1, 5, 14, 30)
    hours = blip.hours_back(24, now=now)
    assert len(hours) == 24
    assert hours[-1] == "2026-01-05 14"
    assert hours[0] == "2026-01-04 15"


def test_days_back_includes_today_and_is_ordered():
    now = datetime(2026, 1, 5, 9, 0)
    days = blip.days_back(7, now=now)
    assert len(days) == 7
    assert days[-1] == "2026-01-05"
    assert days[0] == "2025-12-30"
    assert days == sorted(days)

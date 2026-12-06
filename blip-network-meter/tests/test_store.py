import sqlite3

import blip


def test_creates_usage_and_proc_tables_with_correct_primary_keys(store):
    # TC-032 / FR-402, FR-404
    tables = {row[0]: row[1] for row in
              store.conn.execute("SELECT name, sql FROM sqlite_master WHERE type='table'")}
    assert "hour TEXT PRIMARY KEY" in tables["usage"]
    assert "PRIMARY KEY (day, name)" in tables["proc"]


def test_wal_mode_enabled(store):
    # TC-036 / FR-405
    mode = store.conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"


def test_add_usage_upserts_one_row_per_hour(store):
    # TC-033 / FR-402, FR-403
    store.add_usage("2026-01-01 10", 100, 10)
    store.add_usage("2026-01-01 10", 50, 5)
    store.add_usage("2026-01-01 11", 1, 1)
    rows = store.hourly("2026-01-01 00", "2026-01-01 23")
    assert rows["2026-01-01 10"] == (150, 15)
    assert rows["2026-01-01 11"] == (1, 1)
    assert len(rows) == 2


def test_add_usage_accumulates_never_overwrites(store):
    # TC-034 / FR-403
    for _ in range(5):
        store.add_usage("2026-02-02 08", 1000, 200)
    rx, tx = store.hourly("2026-02-02 08", "2026-02-02 08")["2026-02-02 08"]
    assert rx == 5000
    assert tx == 1000


def test_total_since_matches_manual_sum(store):
    # TC-035 / FR-408
    store.add_usage("2026-03-01 00", 10, 1)
    store.add_usage("2026-03-01 12", 20, 2)
    store.add_usage("2026-03-02 00", 30, 3)
    store.add_usage("2026-02-27 00", 999, 999)  # before the window, must be excluded
    rx, tx = store.total_since("2026-03-01")
    assert (rx, tx) == (60, 6)


def test_has_any_usage_reflects_table_contents(store):
    assert store.has_any_usage() is False
    store.add_usage("2026-01-01 00", 1, 1)
    assert store.has_any_usage() is True


def test_top_processes_orders_by_total_descending(store):
    store.add_proc("2026-01-01", "small.exe", 10, 0)
    store.add_proc("2026-01-01", "big.exe", 500, 500)
    store.add_proc("2026-01-01", "medium.exe", 100, 50)
    rows = store.top_processes("2026-01-01")
    names = [r[0] for r in rows]
    assert names == ["big.exe", "medium.exe", "small.exe"]


def test_usage_series_fills_zero_for_missing_hours(store):
    # TC-025 / FR-407
    hours = blip.hours_back(5, now=__import__("datetime").datetime(2026, 1, 1, 12))
    store.add_usage(hours[0], 7, 3)
    series = blip.usage_series(store, hours)
    assert len(series) == 5
    assert series[0] == (7, 3)
    assert series[1:] == [(0, 0)] * 4


def test_daily_series_fills_zero_for_missing_days(store):
    days = blip.days_back(3, now=__import__("datetime").datetime(2026, 1, 10))
    store.add_usage(days[-1] + " 05", 42, 8)
    series = blip.daily_series(store, days)
    assert series[-1] == (42, 8)
    assert series[0] == (0, 0)


def test_store_persists_across_reopen(tmp_path):
    path = tmp_path / "usage.db"
    s1 = blip.Store(path)
    s1.add_usage("2026-01-01 00", 5, 5)
    s1.close()
    s2 = blip.Store(path)
    assert s2.total_since("2026-01-01") == (5, 5)
    s2.close()

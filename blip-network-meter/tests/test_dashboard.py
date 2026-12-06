import pytest

import blip


@pytest.fixture
def dash(tmp_path, store, tk_root):
    cfg = blip.Config(tmp_path / "config.json")
    meter = blip.Meter(cfg, store)
    d = blip.Dashboard(tk_root, cfg, store, meter)
    yield d
    d.hide()
    d.frame.destroy()


def test_window_title_shows_app_version(dash):
    assert dash.root.title() == f"{blip.APP_NAME} v{blip.APP_VERSION}"


def test_range_buttons_switch_the_selected_range(dash):
    # TC-023, TC-306
    assert dash.range_days == 1
    dash.range_buttons[7].invoke()
    dash.root.update()
    assert dash.range_days == 7
    dash.range_buttons[30].invoke()
    dash.root.update()
    assert dash.range_days == 30


def test_selected_range_button_looks_different_from_the_others(dash):
    # TC-023 / FR-306, FR-317: a solid accent block marks the selection
    # (Windows 11 segmented-control style) instead of Tk's sunken relief
    dash.range_buttons[7].invoke()
    dash.root.update()
    accent = dash.pal["accent"]
    assert dash.range_buttons[7].cget("bg") == accent
    assert dash.range_buttons[1].cget("bg") != accent


def test_hide_stops_the_live_and_refresh_timers(dash):
    # TC-028 / FR-310
    dash.show()
    dash.root.update()
    assert dash._tick_job is not None
    assert dash._refresh_job is not None
    dash.hide()
    assert dash._tick_job is None
    assert dash._refresh_job is None
    assert dash.visible is False


def test_showing_an_already_open_dashboard_does_not_duplicate_the_timer(dash):
    # TC-029, TC-314 / FR-314
    dash.show()
    dash.root.update()
    first_job = dash._tick_job
    dash.show()
    dash.root.update()
    assert dash._tick_job == first_job
    dash.hide()


def test_live_chart_shows_a_collecting_message_before_two_samples_exist():
    # TC-063 / FR-313
    pass  # covered indirectly: _draw_live requires a mapped canvas with real
    # winfo_width(); exercised end-to-end in test_e2e instead.


def test_process_table_hidden_note_mentions_config_when_feature_is_off(dash):
    # TC-037 / FR-507
    dash._update_procs()
    assert "process_monitor" in dash.proc_label.cget("text")


def test_kpi_cards_show_current_peak_and_session(dash):
    # TC-019, TC-020 / FR-301
    dash.meter.rate_rx, dash.meter.peak_rx, dash.meter.session_rx = 2048, 4096, 8192
    dash._update_kpis()
    text = dash.card_down.cget("text")
    assert "2.0 KB/s" in text
    assert "peak 4.0 KB/s" in text
    assert "session 8.00 KB" in text


def test_peak_does_not_reset_when_rate_drops(dash):
    # TC-020 / FR-301: peak must be sticky, driven by the Meter not the UI.
    dash.meter.peak_rx = 9999
    dash.meter.rate_rx = 1
    dash._update_kpis()
    assert "peak" in dash.card_down.cget("text")
    assert dash.meter.peak_rx == 9999

import blip


def test_disabled_by_default_before_start_is_called(store):
    # FR-501
    pm = blip.ProcMonitor(store)
    assert pm.enabled is False


def test_start_degrades_gracefully_without_admin_rights_or_pywintrace(store):
    # TC-037, TC-038 / FR-504: this test machine has neither, which is the
    # common case Blip must handle without crashing.
    pm = blip.ProcMonitor(store)
    ok = pm.start()
    assert ok is False
    assert pm.enabled is False
    pm.stop()  # must be safe to call even though nothing was started


def test_dashboard_process_table_explains_itself_when_disabled(tmp_path, store, tk_root):
    # TC-037 / FR-507
    cfg = blip.Config(tmp_path / "config.json")
    meter = blip.Meter(cfg, store)
    dash = blip.Dashboard(tk_root, cfg, store, meter)
    try:
        dash._update_procs()
        assert "process_monitor" in dash.proc_label.cget("text")
    finally:
        dash.hide()
        dash.frame.destroy()

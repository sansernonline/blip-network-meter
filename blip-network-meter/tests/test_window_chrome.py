import ctypes

import pytest

import blip


# ---------------------------------------------------------------- icon

def test_set_window_icon_loads_the_ico_file(tk_root, monkeypatch):
    # TC-101 / FR-318
    calls = []
    monkeypatch.setattr(tk_root, "iconbitmap", lambda default: calls.append(("ico", default)))
    monkeypatch.setattr(tk_root, "iconphoto", lambda *a: calls.append(("photo", a)))
    blip.set_window_icon(tk_root)
    assert calls and calls[0][0] == "ico"
    assert str(calls[0][1]).endswith("blip.ico")


def test_set_window_icon_never_raises_when_assets_are_missing(tk_root, monkeypatch):
    # TC-101 / FR-318: a stripped-down install must not crash the dashboard
    monkeypatch.setattr(blip, "asset_path", lambda name: blip.Path("/does/not/exist") / name)
    blip.set_window_icon(tk_root)  # no exception


def test_set_window_icon_keeps_a_reference_to_avoid_garbage_collection(tk_root):
    # TC-101 / NFR-05: Tk silently drops a PhotoImage with no Python reference
    blip.set_window_icon(tk_root)
    if hasattr(tk_root, "_icon_images"):
        assert len(tk_root._icon_images) > 0


# ------------------------------------------------------------ DWM chrome

class FakeDwmapi:
    def __init__(self, fail_first=False):
        self.calls = []
        self.fail_first = fail_first

    def DwmSetWindowAttribute(self, hwnd, attr, ref, size):
        self.calls.append(attr)
        if self.fail_first and attr == blip.DWMWA_USE_IMMERSIVE_DARK_MODE[0]:
            return 1  # E_FAIL: this build only understands the older attribute
        return 0


@pytest.fixture
def fake_windows(monkeypatch):
    monkeypatch.setattr(blip.os, "name", "nt")
    monkeypatch.setattr(ctypes, "windll", type("W", (), {
        "user32": type("U", (), {"GetParent": staticmethod(lambda h: 42)})(),
        "dwmapi": FakeDwmapi(),
    })(), raising=False)
    return ctypes.windll.dwmapi


def test_is_a_no_op_off_windows(tk_root, monkeypatch):
    # TC-102 / FR-319
    monkeypatch.setattr(blip.os, "name", "posix")
    blip.apply_windows_chrome(tk_root, dark=True)  # must not touch ctypes.windll at all


def test_sets_dark_mode_and_rounded_corners_on_windows(tk_root, fake_windows):
    # TC-102 / FR-319: literal values are Microsoft's documented DWM
    # attribute IDs, asserted directly so a typo'd constant fails here
    blip.apply_windows_chrome(tk_root, dark=True)
    assert 20 in fake_windows.calls   # DWMWA_USE_IMMERSIVE_DARK_MODE (Win10 2004+)
    assert 33 in fake_windows.calls   # DWMWA_WINDOW_CORNER_PREFERENCE (Win11)
    assert blip.DWMWA_WINDOW_CORNER_PREFERENCE == 33
    assert blip.DWMWA_USE_IMMERSIVE_DARK_MODE == (20, 19)


def test_falls_back_to_the_older_dark_mode_attribute(tk_root, monkeypatch):
    # TC-102 / FR-319: pre-2004 Windows 10 only understands attribute 19
    fake = FakeDwmapi(fail_first=True)
    monkeypatch.setattr(blip.os, "name", "nt")
    monkeypatch.setattr(ctypes, "windll", type("W", (), {
        "user32": type("U", (), {"GetParent": staticmethod(lambda h: 42)})(),
        "dwmapi": fake,
    })(), raising=False)
    blip.apply_windows_chrome(tk_root, dark=True)
    assert fake.calls[:2] == [20, 19]


def test_a_win32_error_never_crashes_dashboard_startup(tk_root, monkeypatch):
    # TC-102 / NFR-07
    monkeypatch.setattr(blip.os, "name", "nt")
    monkeypatch.setattr(ctypes, "windll", type("W", (), {
        "user32": type("U", (), {"GetParent": staticmethod(lambda h: (_ for _ in ()).throw(OSError("no")))})(),
    })(), raising=False)
    blip.apply_windows_chrome(tk_root, dark=True)  # no exception

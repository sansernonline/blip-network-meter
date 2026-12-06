import sys
import types

import pytest

import blip


class FakeWinreg:
    """A tiny in-memory stand-in for the one registry key Blip touches."""

    HKEY_CURRENT_USER = "HKCU"
    KEY_SET_VALUE = 1
    REG_SZ = 1

    def __init__(self, deny=False):
        self.values = {}
        self.deny = deny

    def OpenKey(self, hive, path, *a, **k):
        if self.deny:
            raise PermissionError("access denied")
        return _FakeKey(self)

    def QueryValueEx(self, key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], self.REG_SZ

    def SetValueEx(self, key, name, reserved, type_, value):
        self.values[name] = value

    def DeleteValue(self, key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


class _FakeKey:
    def __init__(self, reg):
        self.reg = reg
    def __enter__(self): return self
    def __exit__(self, *a): return False


@pytest.fixture
def fake_registry(monkeypatch):
    fake = FakeWinreg()
    module = types.SimpleNamespace(
        HKEY_CURRENT_USER=fake.HKEY_CURRENT_USER, KEY_SET_VALUE=fake.KEY_SET_VALUE,
        REG_SZ=fake.REG_SZ, OpenKey=fake.OpenKey, QueryValueEx=fake.QueryValueEx,
        SetValueEx=fake.SetValueEx, DeleteValue=fake.DeleteValue,
    )
    monkeypatch.setitem(sys.modules, "winreg", module)
    return fake


# --------------------------------------------------------------- the command

def test_frozen_command_is_just_the_exe(monkeypatch, tmp_path):
    # TC-103 / FR-210: Blip.exe is a standalone entry point
    exe = tmp_path / "Blip.exe"
    monkeypatch.setattr(blip.sys, "frozen", True, raising=False)
    monkeypatch.setattr(blip.sys, "executable", str(exe))
    assert blip.autostart_command() == f'"{exe}"'


def test_source_command_prefers_pythonw_to_avoid_a_console_flash(monkeypatch, tmp_path):
    # TC-103 / FR-210
    monkeypatch.delattr(blip.sys, "frozen", raising=False)
    python = tmp_path / "python.exe"
    pythonw = tmp_path / "pythonw.exe"
    pythonw.write_bytes(b"")
    monkeypatch.setattr(blip.sys, "executable", str(python))
    cmd = blip.autostart_command()
    assert str(pythonw) in cmd
    assert str(blip.Path(blip.__file__).resolve()) in cmd


def test_source_command_falls_back_to_python_exe_when_no_pythonw(monkeypatch, tmp_path):
    # TC-103 / FR-210
    monkeypatch.delattr(blip.sys, "frozen", raising=False)
    python = tmp_path / "python.exe"
    monkeypatch.setattr(blip.sys, "executable", str(python))
    assert str(python) in blip.autostart_command()


# --------------------------------------------------------------- enable/disable

def test_enabling_writes_the_exact_launch_command(fake_registry):
    # TC-104 / FR-210
    assert blip.set_autostart(True) is True
    assert fake_registry.values[blip.APP_NAME] == blip.autostart_command()


def test_disabling_removes_the_value(fake_registry):
    # TC-105 / FR-210
    blip.set_autostart(True)
    assert blip.set_autostart(False) is True
    assert blip.APP_NAME not in fake_registry.values


def test_disabling_when_nothing_was_ever_set_does_not_raise(fake_registry):
    # TC-105 / FR-211: no stale menu state possible, so this must be a no-op
    assert blip.set_autostart(False) is True


def test_toggle_flips_from_the_real_current_state(fake_registry):
    # TC-106 / FR-211
    assert blip.is_autostart_enabled() is False
    blip.toggle_autostart()
    assert blip.is_autostart_enabled() is True
    blip.toggle_autostart()
    assert blip.is_autostart_enabled() is False


# --------------------------------------------------------------- truthfulness

def test_reports_disabled_when_registry_has_a_different_command(fake_registry):
    # TC-106 / FR-211: someone else's shortcut, or a stale path after a move
    fake_registry.values[blip.APP_NAME] = "not the current launch command"
    assert blip.is_autostart_enabled() is False


def test_never_raises_when_the_registry_is_unreachable(monkeypatch):
    # TC-107 / NFR-07: locked-down machines, missing winreg (non-Windows)
    denied = FakeWinreg(deny=True)
    module = types.SimpleNamespace(
        HKEY_CURRENT_USER=denied.HKEY_CURRENT_USER, KEY_SET_VALUE=denied.KEY_SET_VALUE,
        REG_SZ=denied.REG_SZ, OpenKey=denied.OpenKey, QueryValueEx=denied.QueryValueEx,
        SetValueEx=denied.SetValueEx, DeleteValue=denied.DeleteValue,
    )
    monkeypatch.setitem(sys.modules, "winreg", module)
    assert blip.is_autostart_enabled() is False
    assert blip.set_autostart(True) is False


def test_does_not_require_administrator_rights(fake_registry):
    # TC-107 / FR-212, NFR-09: HKEY_CURRENT_USER only, never HKEY_LOCAL_MACHINE
    blip.set_autostart(True)
    assert blip.AUTOSTART_KEY.startswith("Software\\")  # relative to HKCU, not HKLM

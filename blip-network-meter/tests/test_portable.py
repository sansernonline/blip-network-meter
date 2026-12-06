import os
from pathlib import Path

import pytest

import blip


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    monkeypatch.delenv("BLIP_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "profile"))
    return tmp_path


def install_at(monkeypatch, folder):
    """Pretend the program is installed in `folder`."""
    folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(blip, "app_dir", lambda: folder)
    return folder


# ------------------------------------------------------------------ default

def test_without_a_marker_data_stays_in_the_user_profile(clean_env, monkeypatch):
    # TC-095 / FR-401
    install_at(monkeypatch, clean_env / "install")
    path, note = blip.resolve_data_dir()
    assert path == clean_env / "profile" / blip.APP_NAME
    assert note is None


def test_marker_file_switches_to_portable(clean_env, monkeypatch):
    # TC-096 / FR-409
    install = install_at(monkeypatch, clean_env / "usb")
    (install / blip.PORTABLE_MARKER).write_text("")
    path, note = blip.resolve_data_dir()
    assert path == install / blip.PORTABLE_FOLDER
    assert note is None


def test_command_line_flag_switches_to_portable_without_a_marker(clean_env, monkeypatch):
    # TC-096 / FR-409
    install = install_at(monkeypatch, clean_env / "usb")
    path, _ = blip.resolve_data_dir(portable=True)
    assert path == install / blip.PORTABLE_FOLDER


def test_explicit_env_var_still_wins_over_portable(clean_env, monkeypatch):
    # TC-097 / FR-409: the tests themselves rely on this override
    install = install_at(monkeypatch, clean_env / "usb")
    (install / blip.PORTABLE_MARKER).write_text("")
    monkeypatch.setenv("BLIP_DATA_DIR", str(clean_env / "elsewhere"))
    path, _ = blip.resolve_data_dir(portable=True)
    assert path == clean_env / "elsewhere"


# ----------------------------------------------------------------- fallback

def test_read_only_media_falls_back_instead_of_refusing_to_start(clean_env, monkeypatch):
    # TC-098 / FR-410: a write-protected stick, or Program Files
    install = install_at(monkeypatch, clean_env / "usb")
    monkeypatch.setattr(blip, "is_writable", lambda p: False)
    path, note = blip.resolve_data_dir(portable=True)
    assert path == clean_env / "profile" / blip.APP_NAME
    assert "not writable" in note


def test_is_writable_reports_the_truth_and_leaves_nothing_behind(tmp_path):
    # TC-098 / FR-410
    target = tmp_path / "probe-me"
    assert blip.is_writable(target) is True
    assert list(target.iterdir()) == []          # the probe file is cleaned up
    assert blip.is_writable(Path("/proc/nope/nope")) is False


# -------------------------------------------------------------- app_dir

def test_app_dir_follows_the_exe_when_frozen(monkeypatch, tmp_path):
    # TC-099 / FR-409: in onefile mode __file__ is a temp folder, not the stick
    exe = tmp_path / "stick" / "Blip.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(blip.sys, "frozen", True, raising=False)
    monkeypatch.setattr(blip.sys, "executable", str(exe))
    assert blip.app_dir() == exe.parent


def test_app_dir_follows_the_script_when_not_frozen(monkeypatch):
    # TC-099 / FR-409
    monkeypatch.delattr(blip.sys, "frozen", raising=False)
    assert blip.app_dir() == Path(blip.__file__).resolve().parent


# ------------------------------------------------------------- end to end

def test_portable_run_writes_everything_beside_the_program(clean_env, monkeypatch):
    # TC-100 / FR-409: db, config and log all land on the stick
    install = install_at(monkeypatch, clean_env / "usb")
    monkeypatch.setattr(blip, "run_app", lambda *a, **k: None)
    blip.main(["--portable"])
    data = install / blip.PORTABLE_FOLDER
    assert {p.name for p in data.iterdir()} >= {"usage.db", "config.json", "blip.log"}
    assert not (clean_env / "profile").exists()


def test_portable_choice_is_pinned_for_later_lookups(clean_env, monkeypatch):
    # TC-100 / FR-409: the tray's "open data folder" must agree with the run
    install = install_at(monkeypatch, clean_env / "usb")
    monkeypatch.setattr(blip, "run_app", lambda *a, **k: None)
    blip.main(["--portable"])
    assert os.environ["BLIP_DATA_DIR"] == str(install / blip.PORTABLE_FOLDER)
    assert blip.data_dir() == install / blip.PORTABLE_FOLDER

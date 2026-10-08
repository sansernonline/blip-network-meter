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


# ---------------------------------------------------------------- default

def test_default_is_the_folder_the_program_itself_sits_in(clean_env, monkeypatch):
    # TC-095 / FR-401: no subfolder -- usage.db etc. sit right beside the exe
    install = install_at(monkeypatch, clean_env / "install")
    path, note = blip.resolve_data_dir()
    assert path == install
    assert note is None


def test_env_var_override_still_wins(clean_env, monkeypatch):
    # TC-096 / FR-401: the test suite itself relies on this
    install_at(monkeypatch, clean_env / "install")
    monkeypatch.setenv("BLIP_DATA_DIR", str(clean_env / "elsewhere"))
    path, note = blip.resolve_data_dir()
    assert path == clean_env / "elsewhere"
    assert note is None


# --------------------------------------------------------------- fallback

def test_read_only_location_falls_back_to_the_user_profile(clean_env, monkeypatch):
    # TC-097 / FR-409: Program Files, a locked-down folder, read-only media
    install_at(monkeypatch, clean_env / "install")
    monkeypatch.setattr(blip, "is_writable", lambda p: False)
    path, note = blip.resolve_data_dir()
    assert path == clean_env / "profile" / blip.APP_NAME
    assert "not writable" in note


def test_fallback_never_touches_the_unwritable_program_folder(clean_env, monkeypatch):
    # TC-097 / FR-409: writing usage.db beside a read-only Blip.exe must not
    # be attempted at all once the writability probe has already failed
    writes = []
    install = install_at(monkeypatch, clean_env / "install")
    monkeypatch.setattr(blip, "is_writable", lambda p: writes.append(p) or False)
    blip.resolve_data_dir()
    assert writes == [install]


def test_is_writable_reports_the_truth_and_cleans_up_after_itself(tmp_path):
    # TC-097 / FR-409
    target = tmp_path / "probe-me"
    assert blip.is_writable(target) is True
    assert list(target.iterdir()) == []
    assert blip.is_writable(Path("/proc/nope/nope")) is False


# ---------------------------------------------------------------- app_dir

def test_app_dir_follows_the_exe_when_frozen(monkeypatch, tmp_path):
    # TC-098 / FR-401: in onefile mode __file__ is a temp extraction folder
    exe = tmp_path / "stick" / "Blip.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(blip.sys, "frozen", True, raising=False)
    monkeypatch.setattr(blip.sys, "executable", str(exe))
    assert blip.app_dir() == exe.parent


def test_app_dir_follows_the_script_when_not_frozen(monkeypatch):
    # TC-098 / FR-401
    monkeypatch.delattr(blip.sys, "frozen", raising=False)
    assert blip.app_dir() == Path(blip.__file__).resolve().parent


# ------------------------------------------------------------- asset_path

def test_asset_path_reads_beside_the_script_when_not_frozen():
    # TC-099 / FR-318
    assert blip.asset_path("Blip.ico") == Path(blip.__file__).resolve().parent / "assets" / "Blip.ico"


def test_asset_path_reads_from_the_pyinstaller_extraction_folder_when_frozen(monkeypatch, tmp_path):
    # TC-099 / FR-318: onefile extracts --add-data assets into sys._MEIPASS
    monkeypatch.setattr(blip.sys, "frozen", True, raising=False)
    monkeypatch.setattr(blip.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert blip.asset_path("Blip.ico") == tmp_path / "assets" / "Blip.ico"


# ------------------------------------------------------------- end to end

def test_run_writes_everything_beside_the_program(clean_env, monkeypatch):
    # TC-100 / FR-401
    install = install_at(monkeypatch, clean_env / "install")
    monkeypatch.setattr(blip, "run_app", lambda *a, **k: None)
    blip.main([])
    assert {p.name for p in install.iterdir()} >= {"usage.db", "config.json", "blip.log"}
    assert not (clean_env / "profile").exists()


def test_resolved_location_is_pinned_for_later_lookups(clean_env, monkeypatch):
    # TC-100 / FR-401: the tray's "open data folder" must agree with the run
    install = install_at(monkeypatch, clean_env / "install")
    monkeypatch.setattr(blip, "run_app", lambda *a, **k: None)
    blip.main([])
    assert os.environ["BLIP_DATA_DIR"] == str(install)
    assert blip.data_dir() == install

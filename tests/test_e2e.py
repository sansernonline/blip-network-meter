import os
import subprocess
import sys
import time
from pathlib import Path

BLIP_PY = str(Path(__file__).resolve().parent.parent / "blip.py")


def run(args, env, timeout=15):
    return subprocess.run([sys.executable, BLIP_PY, *args], env=env, capture_output=True,
                           text=True, timeout=timeout)


def make_env(tmp_path):
    env = dict(os.environ)
    env["BLIP_DATA_DIR"] = str(tmp_path)
    return env


def test_report_command_prints_four_ranges_and_exits(tmp_path):
    # TC-050 / FR-701
    result = run(["--report"], make_env(tmp_path))
    assert result.returncode == 0
    lines = [ln for ln in result.stdout.splitlines() if ln.strip()]
    assert len(lines) == 4
    for label in ("Today", "7 days", "30 days", "365 days"):
        assert any(label in ln for ln in lines)


def test_headless_command_prints_rate_lines_and_exits(tmp_path):
    # TC-051 / FR-702
    result = run(["--headless", "3"], make_env(tmp_path), timeout=15)
    assert result.returncode == 0
    lines = [ln for ln in result.stdout.splitlines() if ln.strip()]
    assert 2 <= len(lines) <= 5
    assert all("down" in ln and "up" in ln for ln in lines)


def test_normal_launch_creates_data_files_and_keeps_running(tmp_path):
    # SRS 1.6.2 end-to-end scope: spawn as a child process, wait, confirm it
    # is still running and usage.db was actually created, then quit it.
    proc = subprocess.Popen([sys.executable, BLIP_PY], env=make_env(tmp_path))
    try:
        time.sleep(3)
        assert proc.poll() is None  # still running, no crash on startup
        assert (tmp_path / "config.json").exists()
        assert (tmp_path / "usage.db").exists()
    finally:
        proc.terminate()
        proc.wait(timeout=10)

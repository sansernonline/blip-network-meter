import sys
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import blip


@pytest.fixture
def store(tmp_path):
    s = blip.Store(tmp_path / "usage.db")
    yield s
    s.close()


@pytest.fixture
def config(tmp_path):
    return blip.Config(tmp_path / "config.json")


@pytest.fixture(scope="session")
def tk_root():
    # Tcl/Tk only supports one interpreter per process, so every Dashboard
    # test reuses this single root instead of creating and destroying its own.
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()

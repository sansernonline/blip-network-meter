from pathlib import Path

BLIP_PY = Path(__file__).resolve().parent.parent / "blip.py"


def test_core_file_is_600_lines_or_fewer_excluding_blanks_and_comments():
    # TC-069 / NFR-11
    lines = BLIP_PY.read_text(encoding="utf-8").splitlines()
    code_lines = [ln for ln in lines if ln.strip() and not ln.strip().startswith("#")]
    assert len(code_lines) <= 600

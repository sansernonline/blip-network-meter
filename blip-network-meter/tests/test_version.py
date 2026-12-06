import re

import pytest

import blip


def test_app_version_is_a_dotted_number():
    assert re.fullmatch(r"\d+\.\d+\.\d+", blip.APP_VERSION)


def test_version_flag_prints_name_and_version_then_exits_cleanly(capsys):
    with pytest.raises(SystemExit) as exc:
        blip.parse_args(["--version"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert blip.APP_NAME in out
    assert blip.APP_VERSION in out


def test_report_and_headless_flags_still_parse_without_version():
    # guards against --version accidentally swallowing the other flags
    args = blip.parse_args(["--report"])
    assert args.report is True
    args = blip.parse_args(["--headless", "5"])
    assert args.headless == 5

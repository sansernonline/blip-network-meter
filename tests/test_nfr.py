from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# NFR-11: the app stays readable as a small set of plain files. blip.py holds
# everything that runs in the default low-power mode; optional machinery lives
# in its own module so nobody pays to read it (or ship it) unless they turn the
# feature on.
BUDGET = {"blip.py": 800, "etw.py": 400}


def code_lines(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    return [ln for ln in lines if ln.strip() and not ln.strip().startswith("#")]


def test_each_module_stays_within_its_line_budget():
    # TC-069 / NFR-11
    over = {}
    for name, cap in BUDGET.items():
        n = len(code_lines(ROOT / name))
        if n > cap:
            over[name] = (n, cap)
    assert not over, f"over budget (actual, cap): {over}"


def test_no_module_outside_the_budget_sneaks_in():
    # TC-070 / NFR-11: a new top-level module must be given a budget, not
    # used as a place to hide code the cap was meant to catch.
    found = {p.name for p in ROOT.glob("*.py")}
    assert found == set(BUDGET), f"undeclared module(s): {found - set(BUDGET)}"

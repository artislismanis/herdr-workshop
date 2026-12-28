import sys
import unittest

try:
    from pytest import hookimpl
except ImportError:  # `test_load_tests.py` imports this file where pytest is not installed.
    def hookimpl(**_):
        return lambda hook: hook


def cases(suite):
    return [case for test in suite for case in (cases(test) if isinstance(test, unittest.TestSuite) else [test])]


def pytest_runtest_teardown(item):
    """Clears the meter and the base branches a command read, so one test never counts for the next."""
    if shell := sys.modules.get("workshop.shell"):
        shell.METER, shell.CALLER = None, "command"
    if tools := sys.modules.get("workshop.tools"):
        tools.BASES.clear()


@hookimpl(trylast=True)  # Run after `-k` and `--deselect`, or a test they take out of its own file is lost.
def pytest_collection_modifyitems(config, items):
    """Keeps what `load_tests` picks. Drops an imported test where its own file runs it."""
    picked = {}
    for module in {item.module for item in items if hasattr(item.module, "load_tests")}:
        suite = module.load_tests(unittest.defaultTestLoader, None, None)
        picked[module] = {(type(case), case._testMethodName) for case in cases(suite)}

    def picks(item):
        return item.module not in picked or (item.cls, item.name) in picked[item.module]

    def at_home(item):
        return item.cls is not None and item.cls.__module__ == item.module.__name__

    home = {(item.cls, item.name) for item in items if at_home(item) and picks(item)}
    kept, dropped = [], []
    for item in items:
        (kept if picks(item) and (at_home(item) or (item.cls, item.name) not in home) else dropped).append(item)
    items[:] = kept
    config.hook.pytest_deselected(items=dropped)

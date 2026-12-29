"""A pytest plugin that a test run of workshop loads: docs/reference/commands.md, "Sharing the cores"."""

import os

import pytest


@pytest.hookimpl(hookwrapper=True)  # ahead of xdist, which starts its workers in this hook
def pytest_cmdline_main(config):
    cap = int(os.environ.get("WORKSHOP_CORES") or 0)
    asked = getattr(config.option, "numprocesses", None)
    if cap and isinstance(asked, int) and asked > cap:
        config.option.numprocesses = cap
    yield

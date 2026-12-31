"""Loaded by the test runs of `breaking.py`, to tell which test ran which line: features/breaks.md.

It runs under the Python of the repo's tests, so it needs the standard library alone.
PYTEST_DONT_REWRITE, as `sitecustomize.py` has it imported before pytest loads it.
"""

import json
import os
import sys
import threading
import time

TEST = "WORKSHOP_LINES_TEST"  # the test at work, which a child process inherits
INNER = "WORKSHOP_LINES_INNER"  # set once a pytest runs, so one that a test starts keeps the name of that test
_written = []


def _writer(folder):
    if not _written:
        _written.append(open(os.path.join(folder, f"{os.getpid()}-{os.urandom(4).hex()}.jsonl"), "a", encoding="utf-8", buffering=1))
    return _written[0]


def _write(row):
    if folder := os.environ.get("WORKSHOP_LINES"):
        _writer(folder).write(json.dumps(row) + "\n")  # line by line, as a test can kill a process


def record():
    """Notes each line run and each data file opened among the files that `WORKSHOP_LINES_FILES` names."""
    folder, listed = os.environ.get("WORKSHOP_LINES"), os.environ.get("WORKSHOP_LINES_FILES")
    if not (folder and listed):
        return
    wanted, names, seen = set(json.loads(listed)), {}, set()
    out = _writer(folder)

    def file_of(path):
        if path not in names:
            found = os.path.realpath(path)
            names[path] = found if found in wanted else ""
        return names[path]

    def note(path, line):
        row = (os.environ.get(TEST, ""), path, line)
        if row not in seen:
            seen.add(row)
            out.write(json.dumps(row) + "\n")

    def opened(event, args):
        if event == "open" and isinstance(args[0], str) and (path := file_of(args[0])) and not path.endswith(".py"):
            note(path, 0)

    sys.addaudithook(opened)
    if monitoring := getattr(sys, "monitoring", None):

        def line_run(code, line):
            if path := file_of(code.co_filename):
                note(path, line)
            return monitoring.DISABLE  # until the next test starts, so a line in a loop costs one call

        monitoring.use_tool_id(4, "workshop")
        monitoring.register_callback(4, monitoring.events.LINE, line_run)
        monitoring.set_events(4, monitoring.events.LINE)
        return

    def trace(frame, event, arg):
        if path := file_of(frame.f_code.co_filename):
            if event == "line":
                note(path, frame.f_lineno)
            return trace
        return None

    sys.settrace(trace)
    threading.settrace(trace)


def pytest_configure(config):
    import pytest

    first = INNER not in os.environ
    os.environ[INNER] = "1"
    if not (first or hasattr(config, "workerinput")):  # the workers of xdist inherit the mark, and run the tests
        return
    root, failed = os.environ.get("WORKSHOP_LINES_ROOT", ""), []

    class Tests:
        """Names each test as it runs, and writes how it went."""

        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_protocol(self, item, nextitem):
            path = os.path.realpath(str(getattr(item, "path", None) or item.fspath))
            name = f"{os.path.relpath(path, root)}::{item.nodeid.partition('::')[2]}"
            os.environ[TEST], began = name, time.monotonic()
            failed.clear()
            if hasattr(sys, "monitoring"):
                sys.monitoring.restart_events()
            try:
                yield
            finally:
                os.environ.pop(TEST, None)
                _write(["=", name, not failed, time.monotonic() - began])

        def pytest_runtest_logreport(self, report):
            if report.failed:
                failed.append(True)

    config.pluginmanager.register(Tests(), "workshop-lines-tests")

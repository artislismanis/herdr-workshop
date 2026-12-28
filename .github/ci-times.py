#!/usr/bin/env python3
"""The measured seconds of each CI test file.

ci-times.py report <junit.xml> <folder>: print one `ci-time <file> <seconds>` line for each file of a run.
ci-times.py <log> ...: write ci-times.txt from the saved logs of five or more green CI runs.
It holds the median seconds of each file.
"""
import re
import statistics
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

TIMES = Path(__file__).with_name("ci-times.txt")
LINE = re.compile(r"\bci-time (\S+) (\d+\.\d+)\s*$", re.M)
RUNS = 5


def file_of(suite, case, folder):
    """A bats suite is named by its file. A pytest case gives its module and classes with dots."""
    name = suite.get("name")
    if name.endswith(".bats"):
        return f"{folder}/{name}"
    dotted = case.get("classname") or case.get("name")  # a file skipped as a whole has its dots in the name
    parts = dotted.split(".")
    for end in range(len(parts), 0, -1):
        path = Path(folder, *parts[:end]).with_suffix(".py")
        if path.is_file():
            return path.as_posix()
    sys.exit(f"ci-times: no file for {dotted}")


def report(xml, folder):
    took = {}
    for suite in ET.parse(xml).iter("testsuite"):
        for case in suite.iter("testcase"):
            path = file_of(suite, case, folder)
            took[path] = took.get(path, 0) + float(case.get("time"))
    for path, seconds in sorted(took.items()):
        print(f"ci-time {path} {seconds:.3f}")


def write(logs):
    if len(logs) < RUNS:
        sys.exit(f"ci-times: {len(logs)} logs, and it takes {RUNS} green runs")
    took = {}
    for log in logs:
        found = dict(LINE.findall(Path(log).read_text(encoding="utf-8", errors="replace")))
        if not found:
            sys.exit(f"ci-times: no `ci-time` line in {log}")
        for path, seconds in found.items():
            took.setdefault(path, []).append(float(seconds))
    lines = [f"{path} {statistics.median(seconds):.3f}\n" for path, seconds in sorted(took.items())]
    TIMES.write_text("".join(lines), encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:2] == ["report"]:
        report(*sys.argv[2:])
    else:
        write(sys.argv[1:])

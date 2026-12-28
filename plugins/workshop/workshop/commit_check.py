"""The check for secrets at `pre-commit` in the worktree of a run, and the reader of a git diff it shares with tools.py. docs/reference/safety.md has what it can't see.

Imports only leaks and shell, as every commit there loads it.
"""

import functools
import os
import re
import subprocess
import sys
from pathlib import Path

from . import leaks
from .shell import ToolError, run

FOUND = 3  # the one exit code that refuses a commit, as a crash of Python exits 1
PLACEHOLDER = "not-a-real-secret"


def unquoted(path: str) -> str:
    """The path itself, where git put an odd name in its C quoting."""
    return os.fsdecode(os.fsencode(path[1:-1]).decode("unicode_escape").encode("latin-1")) if path.startswith('"') else path


def added_lines(work: Path, *args: str) -> list[tuple[str, dict[int, str], dict[int, str] | None]]:
    """The lines a git diff or log adds, by number, and all it gives of the new side, with an entry for each file of each commit. In a merge's combined diff a line counts only where no parent has it. A file git calls binary has None for all."""
    # Not -U0: in a merge, git then leaves out lines that the hunk header counts.
    command = ["git", "-c", "core.quotePath=true", "-c", "diff.suppressBlankEmpty=false", args[0], "-p", "-U1", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--src-prefix=a/", "--dst-prefix=b/", *args[1:]]
    done = subprocess.run(command, cwd=work, capture_output=True)
    if done.returncode != 0:
        raise ToolError(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    found: list[tuple[str, dict[int, str], dict[int, str] | None]] = []
    parents, number, name = 0, 0, ""
    for line in done.stdout.decode(errors="replace").split("\n"):
        if line.startswith("diff "):
            parents, name = 0, line.split(" ", 2)[2]  # in a file's header, up to its first hunk
        elif hunk := re.match(r"(@{2,}) [^@]*\+(\d+)", line):
            parents, number = len(hunk[1]) - 1, int(hunk[2])
        elif not parents:
            if line.startswith("+++ "):
                found.append((unquoted(line[4:].rstrip("\t")).removeprefix("b/"), {}, {}))
            elif line.startswith("Binary files "):
                found.append((unquoted(name), {}, None))
        elif line.startswith(("+", " ")) and "-" not in line[:parents]:
            found[-1][2][number] = line[parents:]
            if line[:parents] == "+" * parents:
                found[-1][1][number] = line[parents:]
            number += 1
    return found


def leaked_lines(work: Path, *args: str) -> list[tuple[str, int, str]]:
    """The path, line number and text of each added line that looks like a secret, from a git diff or log."""
    return [(path, number, text) for path, lines, _ in added_lines(work, *args) for number, text in lines.items() if leaks.kind_of(text)]


def lines_at(work: Path, commit: str, path: str) -> set[str] | None:
    """The lines a file has in a commit, or None where the commit lacks it."""
    done = subprocess.run(["git", "cat-file", "blob", f"{commit}:{path}"], cwd=work, capture_output=True)
    return set(done.stdout.decode(errors="replace").split("\n")) if done.returncode == 0 else None


def refused_lines(work: Path, amending: bool) -> list[str]:
    """Each staged line that looks like a secret, as path:line. A line of a commit being merged in, or of a parent of the one being amended, isn't new."""
    found = leaked_lines(work, "diff", "--cached", "--diff-filter=AMT", "--")
    if not found:
        return []
    if amending:
        others = run("git", "rev-parse", "HEAD^@", cwd=work).split()
    else:
        heads = work / run("git", "rev-parse", "--git-path", "MERGE_HEAD", cwd=work).strip()
        others = heads.read_text().split() if heads.is_file() else []
    brought = functools.cache(lambda path: set().union(*(lines_at(work, commit, path) or () for commit in others)))
    return [f"{path}:{number}" for path, number, text in found if text not in brought(path)]


def main() -> int:
    """Run by the hook with the process id of the git that's committing. It prints no text of a line."""
    command = Path(f"/proc/{sys.argv[1]}/cmdline")
    amending = command.is_file() and b"--amend" in command.read_bytes().split(b"\0")
    if not (found := refused_lines(Path.cwd(), amending)):
        return 0
    told = [
        "workshop: refused this commit. These added lines look like they hold a secret:",
        *(f"  {line}" for line in found),
        f"Take a real secret out. In a test, use a plain placeholder, such as `{PLACEHOLDER}`. Then stage the fix and commit again.",
    ]
    sys.stdout.buffer.write(os.fsencode("\n".join(told) + "\n"))
    return FOUND

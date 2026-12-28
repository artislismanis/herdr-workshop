"""The git hook of a run's worktree. It refuses a push to a base branch, and a commit that looks like it holds a secret, however either was typed. docs/reference/safety.md has what it can't stop."""

import hashlib
import os
import re
import shlex
import subprocess
import sys
import time
from collections.abc import Iterable
from pathlib import Path

from .commit_check import FOUND
from .livecheck import OUTER_STATE
from .pipeline import state_root
from .shell import ToolError, write_private

# Git runs no other hook once core.hooksPath names our folder, so each one it calls on this side has to be passed on. A server-side one would change what git does by being there.
HOOKS = ("applypatch-msg", "pre-applypatch", "post-applypatch", "pre-commit", "pre-merge-commit", "prepare-commit-msg", "commit-msg", "post-commit", "pre-rebase", "post-checkout", "post-merge", "pre-push", "pre-auto-gc", "post-rewrite", "sendemail-validate")
BUSY_HOOKS = ("reference-transaction", "post-index-change")  # git calls these often, so they are passed on only where the repo has one
LOCK_WAIT = 5  # seconds to wait for another git command to let go of a config
CHECK_SECONDS = 10  # past this, a commit goes through unchecked
# The module by its full path, as a commit can come from a shell without workshop on its PATH.
CHECK = (sys.executable, "-E", "-B", "-P", "-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); from workshop.commit_check import main; sys.exit(main())", str(Path(__file__).resolve().parents[1]))

SCRIPT = """#!/bin/sh
# Written by workshop, over again at each agent start: docs/reference/safety.md
name=${0##*/}
ours=${0%/*}
if [ "$name" = pre-push ]; then
    pushed=$(cat; echo .)
    pushed=${pushed%.}
    printf %s "$pushed" | while read -r line; do
        target=${line% *}  # from the right, as a source can hold spaces and the last three fields can't
        target=${target##* }
        case $target in
            REFUSED)
                echo "workshop: refused a push to ${target#refs/heads/}, a base branch, from the worktree of a run." >&2
                exit 1 ;;
        esac
    done || exit 1
fi
if [ "$name" = pre-commit ]; then
    # Its errors are dropped, as one can quote a line of the diff. $PPID is git, whose arguments say if it amends.
    { timeout -k 1 CHECK_SECONDS CHECK_COMMAND "$PPID"; found=$?; } 2>/dev/null
    case $found in
        0) ;;
        CHECK_FOUND) exit 1 ;;
        *) echo "workshop: the check for secrets did not run on this commit. The step still checks it as it ends." >&2 ;;
    esac
fi
theirs=$(git config --type=path --get-all core.hooksPath | grep -vxF -- "$ours" | tail -n 1)
[ -n "$theirs" ] || theirs=$(git rev-parse --git-common-dir)/hooks
[ -x "$theirs/$name" ] || exit 0
[ "$name" = pre-push ] || exec "$theirs/$name" "$@"
printf %s "$pushed" | "$theirs/$name" "$@"
"""


def guard_pushes(work: Path, bases: Iterable[str]) -> None:
    """Has git call our hooks in this worktree, and in no other. Raises where it can't."""
    dot_git = work / ".git"
    if not dot_git.exists():
        return  # no checkout, so nothing to push from
    gitdir = Path(_git(work, "rev-parse", "--absolute-git-dir"))
    common = Path(_git(work, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    if gitdir == common:  # a hook here would be on your own pushes from this checkout
        print(f"workshop: no push hook in {work}, as it isn't a linked worktree.")
        return
    folder = Path(os.environ.get(OUTER_STATE) or state_root()) / "agent-settings" / "hooks" / f"{gitdir.name}-{hashlib.sha256(str(gitdir).encode()).hexdigest()[:8]}"
    run = folder / "run"  # under agent-settings, which no agent's file tools may edit
    refused = "|".join(shlex.quote(f"refs/heads/{base}") for base in dict.fromkeys(filter(None, bases))) or "''"
    filled = {"REFUSED": refused, "CHECK_SECONDS": str(CHECK_SECONDS), "CHECK_COMMAND": shlex.join(CHECK), "CHECK_FOUND": str(FOUND)}
    try:
        run.mkdir(parents=True, exist_ok=True)
        script = folder / "hook"
        write_private(made := folder / "hook.new", re.sub("|".join(filled), lambda found: filled[found[0]], SCRIPT))  # in one pass, as a path or a branch can hold another's name
        made.chmod(0o700)
        made.replace(script)  # in one step, as git skips a hook that isn't there to a push made meanwhile
        theirs = [path for path in _git(work, "config", "--type=path", "--get-all", "core.hooksPath", missing_ok=True).splitlines() if path != str(run)]
        passed = work / theirs[-1] if theirs else common / "hooks"
        for name in (*HOOKS, *(name for name in BUSY_HOOKS if (passed / name).exists())):
            link = run / name
            if not link.is_symlink() or link.readlink() != script:
                link.unlink(missing_ok=True)
                link.symlink_to(script)
        _git(work, "config", "--file", str(folder / "config"), "core.hooksPath", str(run))
        # Included for this worktree alone, and after the repo's own settings, so it wins over a core.hooksPath there.
        pattern = re.sub(r"([*?\[\\])", r"\\\1", str(gitdir))  # the folder itself, where git would read a glob
        entry, ours = f"includeIf.gitdir:{pattern}.path", str(folder / "config")
        if _git(work, "config", "--file", str(common / "config"), "--get-all", entry, missing_ok=True) != ours:  # a write takes the lock on the repo's config
            _git(work, "config", "--file", str(common / "config"), "--replace-all", entry, ours)
    except OSError as failed:
        raise ToolError(f"The push hook isn't in {work}: {failed}") from failed
    if (used := _git(work, "config", "--type=path", "--get", "core.hooksPath", missing_ok=True)) != str(run):
        raise ToolError(f"The push hook isn't in {work}: something sets core.hooksPath to {used or 'nothing'} over it. See `git config --show-origin --get-all core.hooksPath` there.")


def _git(work: Path, *args: str, missing_ok: bool = False) -> str:
    """`missing_ok` takes exit 1, which `git config` gives for a key that isn't set."""
    give_up = time.monotonic() + LOCK_WAIT
    while True:
        done = subprocess.run(["git", "-C", str(work), *args], capture_output=True, text=True)
        if "could not lock config file" not in done.stderr or time.monotonic() > give_up:  # every worktree writes the one config
            break
        time.sleep(0.1)
    if done.returncode and not (missing_ok and done.returncode == 1):
        raise ToolError(f"The push hook isn't in {work}: git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()

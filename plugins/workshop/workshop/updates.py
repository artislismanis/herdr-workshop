"""Whether the installed workshop is behind its repo's `main`, and the move to its tip."""

import os
import re
import shlex
import subprocess
import sys
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path

from . import proven
from .backlog import github_repo
from .engine_base import FAILED_CHECKS, PASSED_CHECKS, STOPS, ci_state, unproven_by
from .shell import ToolError, Unanswered, _run_bounded, run
from .store import Store
from .tools import BASE_RED, Tools, tracking_ref, tracking_refspec

STATE = "workshop-update.json"
INSTALLED_STATE = "workshop-installed.json"
EVERY = 86400
CHECKOUT = Path(__file__).resolve().parents[3]
LINK = Path.home() / ".local/bin/workshop"
PLUGIN_UPDATE = "herdr plugin update workshop"
REQUIRED_CHECK = "test"  # named here, not read from GitHub: features/install.md, "What waits"
INSTALLED = "Installed"
HOW = {proven.PROVEN: "Proven on its PR, so it didn't wait for the checks on main.", proven.WAITED: "It waited for its checks on main."}
FETCH_SECONDS, INSTALL_SECONDS, DOCTOR_SECONDS = 60, 900, 300
UNDO_TRIES = 4
ORIGIN_MAIN = tracking_ref("main")  # by its full name, as a tag can be named `origin/main`
LOCKED = re.compile(r"\.lock': File exists")


class Waiting(ToolError):
    """A refusal the tick tries again, with no notice."""


class DoctorFailed(ToolError):
    """The doctor failed on the new commit, and the clone went back to the one before and installed it."""

    def __init__(self, said: str, lines: list[str]) -> None:
        super().__init__(said)
        self.lines = lines


def managed(checkout: Path) -> bool:
    """Whether herdr installed this copy from GitHub. It then owns the folder, and each update gets a new one."""
    return "/plugins/github-installations/" in str(checkout)


def command(checkout: Path) -> str:
    """What updates this copy."""
    return PLUGIN_UPDATE if managed(checkout) else "workshop update"


def ancestor(checkout: Path, old: str, new: str) -> bool:
    return not subprocess.run(["git", "-C", str(checkout), "merge-base", "--is-ancestor", old, new], capture_output=True).returncode


def since(store: Store, checkout: Path) -> str:
    """Where the commits not installed start: the commit last installed in full where the clone is past it, else the clone's own commit. A clone updated by hand and installed then counts as behind until the next `workshop update` records it."""
    head = run("git", "-C", str(checkout), "rev-parse", "HEAD").strip()
    recorded = store.read(INSTALLED_STATE).get("commit", "")
    if recorded and recorded != head and ancestor(checkout, recorded, head):
        return recorded
    return head


def fetch(checkout: Path) -> None:
    run("git", "-C", str(checkout), "fetch", "--quiet", "origin", tracking_refspec("main"), timeout=FETCH_SECONDS)


def behind(checkout: Path) -> str:
    """The tip of `origin/main` as last fetched, where `HEAD` lacks it, else nothing."""
    tip = git(checkout, "rev-parse", ORIGIN_MAIN)
    return "" if ancestor(checkout, tip, "HEAD") else tip


def missing(checkout: Path, base: str = "HEAD") -> list[str]:
    """The title of each commit on `main` after `base` that isn't installed, newest first."""
    fetch(checkout)
    return run("git", "-C", str(checkout), "log", "--format=%s", f"{base}..{ORIGIN_MAIN}").splitlines()


def look(store: Store, checkout: Path = CHECKOUT, clock: Callable[[], float] = time.time) -> None:
    """Once a day, and again after an install. A failed look keeps the last answer and waits a day too, as the timer comes every few minutes."""
    last = store.read(STATE)
    try:
        head, clone = since(store, checkout), run("git", "-C", str(checkout), "rev-parse", "HEAD").strip()
        same = (head, clone) == (last.get("head"), last.get("clone", clone))
        if same and clock() - last["looked"] < EVERY:
            return
        found = last.get("missing", []) if same else []
        try:
            found = missing(checkout, head)
        finally:
            store.write(STATE, {"looked": clock(), "head": head, "clone": clone, "missing": found})
    except STOPS as failed:
        print(f"Couldn't look for a newer workshop: {failed}")


def attempt(argv: list[str], cwd: Path, timeout: float) -> str | None:
    """What a command that failed said, or None where its exit code was 0. A failure that said nothing gives its exit code."""
    try:
        done = _run_bounded(tuple(argv), cwd, None, None, timeout)
    except (OSError, subprocess.TimeoutExpired) as failed:
        return f"{argv[0]}: {failed}"
    return None if done.returncode == 0 else (done.stdout + done.stderr).strip() or f"{Path(argv[0]).name} exited {done.returncode}"


def doctor_faults(checkout: Path) -> list[str]:
    """The `FAIL` lines of the doctor of the clone, or all it said where it has none. Empty where it passed."""
    bad = attempt([str(checkout / "plugins/workshop/bin/workshop"), "doctor", "--no-launch"], checkout, DOCTOR_SECONDS)
    return [] if bad is None else [line for line in bad.splitlines() if line.startswith("FAIL")] or [bad]


def git(checkout: Path, *argv: str) -> str:
    return run("git", "-C", str(checkout), *argv).strip()


def installed_copy(checkout: Path, link: Path) -> bool:
    return link.resolve() == (checkout / "plugins/workshop/bin/workshop").resolve()


def guard_clone(checkout: Path, link: Path) -> None:
    """Refuses unless the checkout is the installed copy, on `main` with nothing of its own."""
    if managed(checkout):
        raise ToolError(f"herdr manages {checkout}, so nothing was updated. Update it with: {PLUGIN_UPDATE}")
    if not installed_copy(checkout, link):
        raise ToolError(f"{checkout} isn't the installed workshop, which is {link.resolve()}. Run workshop update from the installed copy.")
    branch = git(checkout, "branch", "--show-current")
    if not branch:
        raise ToolError(f"{checkout} is on a detached HEAD, so nothing was updated. Go back to main with: git -C {checkout} checkout main")
    if branch != "main":
        raise ToolError(f"{checkout} is on branch {branch}, not main, so nothing was updated.")
    if git(checkout, "status", "--porcelain"):
        raise ToolError(f"{checkout} has local changes or untracked files, so nothing was updated.")


def guard_agents(store: Store, tools: Tools) -> None:
    """Refuses while any agent of any run is working, whatever the run's own status."""
    for found in store.readable():
        if found.stands == "finished":
            continue
        for agent in dict.fromkeys(name for name in (found.agent, found.step_agent) if name):
            try:
                said = tools.agent_status(agent)
            except Unanswered as unsure:
                raise ToolError(f"Not updating: {unsure}") from unsure
            if said in ("working", "blocked"):
                raise ToolError(f"Not updating: {found.repo}/{found.key} has an agent at work ({agent}).")


def guard_checks(tools: Tools, checkout: Path, sha: str) -> str:
    """Refuses unless the commit's checks all passed, `test` among them, or it is proven with none red. Says which, as `proven.PROVEN` or `proven.WAITED`."""
    if not (repo := github_repo(checkout)):
        raise ToolError(f"Not updating: can't tell the GitHub repo of {checkout} from its origin.")
    try:
        checks = tools.commit_checks(repo, sha)
    except ToolError as unread:  # even a 502 says nothing about the commit
        raise Waiting(str(unread)) from unread
    state, unpassed = ci_state(checks), unproven_by(checks, {REQUIRED_CHECK})
    if state == "passed" and not unpassed:
        return proven.WAITED
    if not any(c["state"] in BASE_RED for c in checks) and proven.of_tip(tools, repo, "main", sha) == proven.PROVEN:
        return proven.PROVEN
    named = [c["name"] for c in checks if c["state"] in FAILED_CHECKS] if state == "failed" else [c["name"] for c in checks if c["state"] not in (*FAILED_CHECKS, *PASSED_CHECKS)]
    faults = [f"{'a red' if state == 'failed' else 'a running'} check: {', '.join(named)}"] if named else []
    if unpassed and REQUIRED_CHECK not in named:
        faults.append(f"no passed {REQUIRED_CHECK} check")
    raise Waiting(f"Not updating: main at {sha[:7]} has {' and '.join(faults)}.")


def go_back(checkout: Path, old: str, new: str, why: str) -> str:
    """Puts the clone back on `main` at the commit it came from, and installs that. Returns what to say, and raises where either step fails or `HEAD` holds a commit that `new` lacks. Nothing here loads code from the new commit."""
    if not ancestor(checkout, "HEAD", new):
        top = git(checkout, "rev-parse", "HEAD")[:7]
        by_hand = f"cd {shlex.quote(str(checkout))} && git branch kept-{top} && git reset --keep {old[:7]} && ./install.sh"
        # id and command come first, as `workshop focus` cuts the end: features/install.md
        raise ToolError(f"{top} is on top of {new[:7]}, so the copy stays as it is and workshop runs that code. To go back by hand, run `{by_hand}`. {why}")
    try:
        git(checkout, "reset", "--keep", old)
    except ToolError as stuck:
        raise ToolError(f"{why} Going back to {old[:7]} failed too: {stuck}. The clone is at {new[:7]}.") from stuck
    if (again := attempt([str(checkout / "install.sh")], checkout, INSTALL_SECONDS)) is not None:
        raise ToolError(f"{why} Going back to {old[:7]} installed nothing either: {again}. The clone is at {old[:7]}, from {new[:7]}.")
    return f"{why} Went back to {old[:7]} and installed it."


def reads_format(checkout: Path, commit: str, number: int) -> bool:
    """Whether the workshop at `commit` reads run files of format `number`, by the `FORMAT` line of its `store.py`."""
    shown = subprocess.run(["git", "-C", str(checkout), "show", f"{commit}:plugins/workshop/workshop/store.py"], capture_output=True, text=True, errors="replace").stdout
    return bool(re.search(rf"^FORMAT = {number}\b", shown, re.MULTILINE))


def cut_off(root: Path, checkout: Path) -> tuple[str, str] | None:
    """The commit from before an install that was cut off, or that still runs, and the one it was at. It writes nothing."""
    record = Store(root, make=False).read(INSTALLED_STATE)
    old, new = record.get("commit"), record.get("trying")
    return (old, new) if old and new and old != new and git(checkout, "rev-parse", "HEAD") == new else None


def out_of_cut_off(root: Path, checkout: Path, link: Path) -> str:
    """Goes back from a commit whose install was cut off, for the tick, where that commit can't read the saved files. Returns what to say, and nothing where no install was cut off. Needs the lock held, as an install that still runs has the same record."""
    if not (found := cut_off(root, checkout)):
        return ""
    old, new = found
    guard_clone(checkout, link)
    return go_back(checkout, old, new, f"The install of {new[:7]} was cut off, and it can't read the saved files yet.")


def fast_forward(checkout: Path, head: str, new: str) -> None:
    """Moves the clone from `head` to `new`. A git lock raises Waiting, with the clone as it was."""
    english = {**os.environ, "LC_ALL": "C"}  # LOCKED matches the English words
    index = git(checkout, "ls-files", "-s")
    try:
        run("git", "-C", str(checkout), "merge", "--ff-only", new, env=english)
    except ToolError as failed:
        if not LOCKED.search(str(failed)):
            raise
        why = f"Not updating: git met a lock in {checkout}. {failed}"
        if git(checkout, "ls-files", "-s") != index:  # the same index means git moved no file
            undo_merge(checkout, head, new, why, english)
        raise Waiting(why) from failed


def undo_merge(checkout: Path, head: str, new: str, why: str, env: dict[str, str]) -> None:
    """Puts the files back where git moved them but not the branch. Where `HEAD` has moved, someone else's merge came in, and its files stay."""
    for tried in range(1, UNDO_TRIES + 1):
        if git(checkout, "rev-parse", "HEAD") != head:
            return
        try:
            run("git", "-C", str(checkout), "read-tree", "-m", "-u", new, head, env=env)  # unlike a reset, this keeps a person's edits
            break
        except ToolError as stuck:
            if tried == UNDO_TRIES or not LOCKED.search(str(stuck)):
                raise ToolError(f"{why} Putting the files back failed too: {stuck}. The files are at {new[:7]} and HEAD is at {head[:7]}.") from stuck
            time.sleep(tried / 2)
    if git(checkout, "rev-parse", "HEAD") != head:
        raise ToolError(f"{why} HEAD moved while the files went back to {head[:7]}, so they may be old. Check with: git -C {checkout} status")


def installed_commit(store: Store, checkout: Path, head: str) -> str:
    """The commit last installed in full. Without a record, `head` counts only where `install.sh --check` finds nothing different."""
    if recorded := store.read(INSTALLED_STATE).get("commit", ""):
        return recorded
    return head if attempt([str(checkout / "install.sh"), "--check"], checkout, INSTALL_SECONDS) is None else ""


def update(store: Store, tools: Tools, checkout: Path = CHECKOUT, link: Path = LINK, clock: Callable[[], float] = time.time, by_tick: Callable[[], None] | None = None, tip: str = "") -> str:
    """Moves the installed clone to the tip of `main`, and installs it. Needs the lock held: no tick may start an agent meanwhile. Before the merge the record keeps the commit to go back to and the one being tried, so a cut-off install leaves both.

    `by_tick` is set for the tick's own install, which skips the fetch and lets agents work on. `update` calls it before the clone moves. `tip` holds the commit to try, as another fetch can move `origin/main`.
    """
    guard_clone(checkout, link)
    if not by_tick:
        fetch(checkout)
    head, new = git(checkout, "rev-parse", "HEAD"), tip or git(checkout, "rev-parse", ORIGIN_MAIN)
    installed = installed_commit(store, checkout, head)
    if installed == new and head == new:
        return f"Nothing to update: the installed workshop is at main, {new[:7]}."
    if not ancestor(checkout, head, new):
        if tip and ancestor(checkout, new, head) and ancestor(checkout, head, ORIGIN_MAIN):
            raise Waiting(f"{checkout} is already past {new[:7]}, so nothing was updated.")
        raise ToolError(f"{checkout} has commits of its own on main, so nothing was updated.")
    record = store.read(INSTALLED_STATE)
    cut_off = head == new or head == record.get("trying")
    old = installed if installed and cut_off and ancestor(checkout, installed, head) else head
    if not by_tick:
        guard_agents(store, tools)
    how = guard_checks(tools, checkout, new)
    if by_tick:
        by_tick()
    store.write(INSTALLED_STATE, record | {"commit": installed or head, "trying": new})
    try:
        fast_forward(checkout, head, new)
    except Waiting:
        store.write(INSTALLED_STATE, record)  # or an install cut off before this is forgotten
        raise

    def fail(why: str, error: Callable[[str], ToolError] = ToolError) -> None:
        if old == new:
            raise ToolError(f"{why} There is no older commit to go back to.")
        raise error(go_back(checkout, old, new, why))

    if (bad := attempt([str(checkout / "install.sh")], checkout, INSTALL_SECONDS)) is not None:
        fail(f"The install of {new[:7]} failed: {bad}.")
    if lines := doctor_faults(checkout):
        fail(f"The doctor failed on {new[:7]}: {'; '.join(lines)}.", partial(DoctorFailed, lines=lines))
    store.write(INSTALLED_STATE, {"commit": new} | ({"was": old} if by_tick else {}))  # `was` marks an install by the tick: features/install.md
    try:
        store.note("workshop", "install", "installed", was=old, now=new, by="tick" if by_tick else "person")
    except Exception as failed:  # any error, or a good install counts as failed: features/install.md
        print(f"workshop: {new[:7]} is installed, but the log didn't take it: {failed}", file=sys.stderr)
    store.write(STATE,{"looked": clock(), "head": new, "clone": new, "missing": []})
    titles = git(checkout, "log", "--format=%s", f"{old}..{new}").splitlines()
    return f"{INSTALLED} {new[:7]}: {'; '.join(titles) or 'installed again'}. {HOW[how]}"

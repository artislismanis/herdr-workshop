"""The list `workshop help` prints and the line on a name that is no command: docs/reference/commands.md."""

import difflib

HEADINGS = {
    "Every day": ("needs-you", "status", "board", "open-board", "explain", "catch-up", "start", "decide", "approve", "answer", "send-to", "retry", "merge"),
    "Steer a run": ("resume", "override", "rethink", "drop", "tidy", "hold", "note", "keep", "cause", "talk", "claim", "ask", "answers", "apply-edit", "published", "prove", "figure", "test-copy", "check-layout"),
    "Plan work": ("list", "up-next", "focus", "queue", "prepare", "size", "rate", "sweep", "follow-up", "follow-ups", "workstream", "reconcile", "decisions", "digest", "page"),
    "Pull requests": ("pr", "review", "finish", "pr-context", "reply", "rerequest", "fix-ci", "fix-conflict", "ci", "pairs", "merge-listed", "merge-cancel", "merge-after"),
    "This machine": ("lead", "wait", "doctor", "update", "schedule", "stats", "audit", "events", "suite", "refresh", "tick", "advance", "sample", "fill-spend", "send-past", "upload-dashboards", "reset-auto", "merge-soon", "merge-wait", "outcome-look", "help"),
}
HOOKS = frozenset({"session-token", "label-check", "acting-guard", "hide-tokens", "question-guard", "typed-go"})
OLD_NAMES = frozenset({"land-soon"})  # each still runs and has its own help: features/merge_soon.md


def listed(forms: list[str]) -> str:
    """The list `workshop help` prints."""
    own: dict[str, list[str]] = {}
    for form in forms:
        own.setdefault(form.split()[0], []).append(form)
    placed = {name for names in HEADINGS.values() for name in names}
    more = tuple(name for name in own if name not in placed | HOOKS | OLD_NAMES)
    lines = ["Usage: workshop <command>"]
    for heading, names in (HEADINGS | {"More": more}).items():
        if under := [f"  {form}" for name in names for form in own.get(name, [])]:
            lines += ["", heading, *under]
    return "\n".join([*lines, "", "For more on one command: workshop <command> --help"])


def unknown(name: str, forms: list[str]) -> str:
    """The line on a name that is no command."""
    near = difflib.get_close_matches(name.lower(), {form.split()[0] for form in forms} - HOOKS - OLD_NAMES, n=1)
    meant = f" Did you mean `workshop {near[0]}`?" if near else ""
    return f"workshop: {name!r} is no command.{meant} `workshop help` lists the commands."

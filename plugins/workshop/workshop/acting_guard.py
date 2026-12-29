"""The two forms of `workshop acting-guard`, and the label check of the Principal: features/without_me.md. `bin/workshop` loads this with no `__main__`, before each shell command, so keep its imports few."""

import itertools
import json
import os
import re
import shlex
import sys
from collections.abc import Mapping
from typing import Any

from . import short_paths, slow_calls
from .label_check import API_WRITES, REFUSED, labels_in, proven
from .pipeline import PRINCIPAL_TAB, config, role_settings, state_root

QUOTES = re.compile(r"""["'\\]""")
FLAGS = r"(?:\s+-\S+(?:\s+[^-\s]\S*)?)*\s+"  # those between two words of a command
WRITES = re.compile(r"\b(?:issue|pr)\b(?:.*\b(?:create|new|edit)\b|\s+\S*[$`{])", re.S)
LABELS = re.compile(r"(?:--(?:add-)?label(?![\w-])|(?<!\S)-[a-z]*l)[=\s]*(.*?)(?=\s-|[;|&\n()<>]|$)", re.S)
PLAIN = re.compile(r"[\w\s,.:/#+-]*[^\W_][\w\s,.:/#+-]*")
TEXTS = re.compile(r"""(?<!\S)(?:--(?:title|body)|-[tb])[\s=]*(?:"(?:\\.|[^"\\])*"|'[^']*')""")
RENAMES = re.compile(rf"\bgh{FLAGS}label{FLAGS}(?:edit\b|clone\b|\S*[$`{{])")
BY_PATH = re.compile(r"/gh(?![\w.-])|\bgh\.exe\b")  # the stand-in never sees such a call


def adds_label(command: str, labels: set[str], final: bool = False) -> bool:
    """Whether a Bash command puts a delivery label on a work item through `gh`. One that can't be read plainly counts, such as one with a variable outside its title and body. With `final`, the check on the words `gh` gets judges those."""
    text = QUOTES.sub("", command.lower())
    if not re.search(r"\bgh\b", text):
        return False
    if RENAMES.search(text) or API_WRITES.search(text) and "label" in text:
        return True
    if not WRITES.search(text):
        return False
    final = final and not BY_PATH.search(text)
    bare = WRITES.search(QUOTES.sub("", TEXTS.sub(" ", command.lower())))
    if not final and bare and re.search(r"[$`{]", bare.string[bare.start():]):  # what the shell puts there could be a flag
        return True
    return any(not (final or PLAIN.fullmatch(value)) or labels & set(re.split(r"[,\s]+", value)) for value in LABELS.findall(text))


TYPES = {"agent": ("send-keys", "prompt"), "pane": ("run", "send")}  # each herdr command that types into a pane


def drives_itself(command: str, environ: Mapping[str, str], name: str) -> bool:
    """Whether a command types into the pane it runs in, where a key could answer the person's box."""
    mine = {environ.get("HERDR_PANE_ID", ""), "$HERDR_PANE_ID", "${HERDR_PANE_ID}", name} - {""}
    lexer = shlex.shlex(command.replace("\\\n", " "), posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    try:
        words = list(lexer)
    except ValueError:  # an open quote, such as in a here-document
        words = QUOTES.sub("", command).split()
    for at, word in enumerate(words):
        if " " in word and "herdr" in word and word != command and drives_itself(word, environ, name):  # behind a shell
            return True
        if word.rpartition("/")[2] != "herdr":
            continue
        rest = list(itertools.takewhile(lambda one: not set(one) <= set(";&|()\n"), words[at + 1:]))
        verbs = [n for noun, kinds in TYPES.items() if noun in rest for n, one in enumerate(rest) if n > rest.index(noun) and one.startswith(kinds)]
        if verbs and any(one.rpartition("=")[2] in mine for one in rest):
            return True
    return False


class Added(str):
    """A text that goes with a call which runs, so it is no refusal."""


def label_guard(stdin: str, cfg: Mapping[str, Any]) -> str:
    """The PreToolUse hook of the Principal. A deny rule can't do this, as GitHub reads a label in any case and `gh` takes it in many forms."""
    event = json.loads(stdin or "{}")
    command = (event.get("tool_input") or {}).get("command", "")
    if drives_itself(command, os.environ, str(role_settings(cfg, "principal").get("name", PRINCIPAL_TAB))):
        return "Refused: this types into your own pane, where a key could answer a box that only the person answers."
    final = proven(str(event.get("session_id", "")))
    if not adds_label(command, labels_in(cfg), final):
        if said := slow_calls.message(event) or short_paths.message(event):
            return said
        if "workshop" not in command:  # `first_use` passes such a call, and its import loads `tools.py`
            return ""
        from .features import first_use  # here, as `workshop update` loads no feature file

        return first_use.message(event, cfg)
    return REFUSED if final else f"{REFUSED} Write any other `gh issue` or `gh pr` command with no variable outside its title and body."


def lead() -> int:
    """The exit code of the hook of the Principal."""
    try:
        refusal = label_guard(sys.stdin.read(), config())
    except Exception as failed:  # only exit 2 stops a command
        refusal = f"Refused: the guard can't read this call or the config ({failed})."
    if isinstance(refusal, Added):  # with no `permissionDecision`, so the permission checks still run: features/first_use_trial.md
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": refusal}}))
        return 0
    print(refusal, end="\n" if refusal else "", file=sys.stderr)
    return 2 if refusal else 0


def bare() -> int:
    """The exit code of the hook that a resumed agent still has."""
    from . import session_token, tools  # here, as the hook of the Principal needs neither

    try:
        allow = config().get("agents", {}).get("allow", [])
    except (OSError, ValueError, AttributeError):
        allow = []  # a broken config must not lift the guard
    tools.AGENT_ALLOW[:] = allow if isinstance(allow, list) else []
    return session_token.guard_main(state_root())


def main(words: list[str]) -> int:
    """`words` are those after `acting-guard`: none, or `lead`."""
    return lead() if words else bare()

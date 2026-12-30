"""Stops a command that prints every variable of the environment: docs/reference/safety.md, "A command that prints the environment"."""

import json
import re
import shlex

from . import spacing

NAMED = re.compile(r"\b(?:env|printenv|export|declare|typeset|set|environ)\b")  # a command with none of these is not taken apart
NAMED_UNREAD = re.compile(r"(?<![\w.$-])(?:env|printenv|export|declare|typeset|set)(?![\w.=-])|/proc/\S+/environ\b")
ENVIRON = re.compile(r"(?:[^\s=]*=)?/proc/(?:\$\(.*\)|[^/\s]+)(?:/task/[^/\s]+)?/environ", re.DOTALL)
PLAIN_END = re.compile(r"""(?:\\.|'[^']*'|"(?:\\.|[^"\\])*"|\$\([^()]*\)|[^<>&'"\\])*""", re.DOTALL)  # as far as the first redirect of a word
REDIRECT = re.compile(r"&?[<>]+[&|]?")
ASSIGNED = re.compile(r"\w+(?:\[[^\]]*\])?\+?=")
KEYWORDS = {"!", "{", "}", "if", "then", "elif", "else", "while", "until", "do", "coproc"}
# A command that runs the words after it, with the letters of its options that take a word of their own.
RUNNERS = {"sudo": "ugChprtUDRT", "doas": "uC", "timeout": "sk", "nice": "n", "stdbuf": "ioe", "xargs": "InPdaELs", "exec": "a", "time": "of", "command": "", "builtin": "", "nohup": "", "setsid": ""}
LONG_TAKING = {"--user", "--group", "--signal", "--kill-after", "--chdir", "--host", "--prompt", "--arg-file"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
GREPS = {"grep", "egrep", "fgrep", "rg"}
TEXT_ONLY = {"echo", "printf", "ls", "stat", "test", "[", "[[", "git", "gh", "find"}  # a path is a text to these, or they read nothing in it
MESSAGE = "Not run yet, and this is no denial. It prints every variable of the environment, and one can hold a secret. Name the one variable you need, as in `printenv NAME`."
UNREAD = "Not run yet, and this is no denial. This command can't be read, and it holds a word that can print every variable. Write it in plainer parts, and name the one variable you need, as in `printenv NAME`."


def _plain(word: str) -> str:
    """The word with no quotes or escapes, enough to tell a name or a path."""
    return re.sub(r"""\\(.)|['"]""", lambda found: found[1] or "", word, flags=re.DOTALL)


def _redirects(words: list[str]) -> tuple[list[str], list[str]]:
    """The words of a command without its redirects, and the files it reads through one."""
    args: list[str] = []
    inputs: list[str] = []
    waiting = ""
    for word in words:
        if waiting:
            inputs += [word] * (waiting == "<")
            waiting = ""
            continue
        head = PLAIN_END.match(word)[0]  # type: ignore[index]  # it matches the empty text
        rest = word[len(head):]
        if head and not (rest and head.isdecimal()):
            args.append(head)
        while found := REDIRECT.match(rest):
            target = PLAIN_END.match(rest, found.end())[0]  # type: ignore[index]
            inputs += [target] * (found[0] == "<" and bool(target))
            waiting = "" if target else found[0]
            rest = rest[found.end() + len(target):]
    return args, inputs


def _after_options(letters: str, args: list[str]) -> list[str]:
    """The words after the options of a runner."""
    at = 0
    while at < len(args) and args[at].startswith("-"):
        word = args[at]
        at += 2 if word in LONG_TAKING or len(word) == 2 and word[1] in letters else 1
    return args[at:]


def _env(args: list[str]) -> tuple[bool, list[str]]:
    """Whether `env` prints none of what it was given, and the command it runs."""
    cleared, at = False, 0
    while at < len(args):
        word = _plain(args[at])
        at += 1
        if word == "--":
            break
        if word in ("--help", "--version"):
            return True, []
        if word in ("-", "--ignore-environment"):
            cleared = True
        elif word.startswith("--split-string="):
            return cleared, [*word.partition("=")[2].split(), *args[at:]]
        elif word.startswith("--"):
            at += word in ("--unset", "--chdir")
        elif word.startswith("-"):
            for place, flag in enumerate(word[1:], 1):
                if flag == "i":
                    cleared = True
                elif flag in "uCaS":
                    value = word[place + 1:]
                    if not value and at < len(args):
                        value, at = _plain(args[at]), at + 1
                    if flag == "S":
                        return cleared, [*value.split(), *args[at:]]
                    break
        elif "=" not in word:
            return cleared, args[at - 1:]
    while at < len(args) and "=" in _plain(args[at]):
        at += 1
    return cleared, args[at:]


def _prints(words: list[str]) -> bool:
    """Whether this one command prints every variable."""
    args, inputs = _redirects(words)
    if any(ENVIRON.fullmatch(_plain(word)) for word in inputs):
        return True
    rest = args
    while rest:
        first = _plain(rest[0])
        if first in KEYWORDS or ASSIGNED.match(rest[0]):
            rest = rest[1:]
            continue
        runner = first.rpartition("/")[2]
        if runner not in RUNNERS:
            break
        if runner == "command" and rest[1:2] in (["-v"], ["-V"]):
            return False  # it says where the program is, and runs none
        rest = _after_options(RUNNERS[runner], rest[1:])
        if runner == "timeout":
            rest = rest[1:]  # how long
    program = _plain(rest[0]).rpartition("/")[2] if rest else ""
    said = [_plain(word) for word in rest[1:]]
    named = [_plain(word) for word in args]
    if program in GREPS and not any(re.match(r"-[a-zA-Z]*[ef]|--(regexp|file)", word) for word in said):
        if (pattern := next((at for at, word in enumerate(said) if not word.startswith("-")), None)) is not None:
            del named[len(args) - len(said) + pattern]
    if program not in TEXT_ONLY and any(ENVIRON.fullmatch(word) for word in named):
        return True
    if program == "env":
        cleared, command = _env(rest[1:])
        return not cleared and (_prints(command) if command else True)
    if program == "printenv":
        return all(word in ("-0", "--null") for word in said)
    if program == "export":
        return all(word in ("-p", "--") for word in said)
    if program in ("declare", "typeset"):
        return all(re.fullmatch(r"-[pxg]*|--", word) for word in said)
    if program == "set":
        return not said
    if program == "eval":
        return _dumps(" ".join(" ".join(shlex.split(word)) for word in rest[1:]))
    if program in SHELLS:
        if (flag := next((at for at, word in enumerate(said) if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", word)), None)) is not None:
            script = next((word for word in rest[flag + 2:] if not word.startswith(("-", "+"))), "")
            return _dumps(" ".join(shlex.split(script)))
    return False


def _dumps(command: str) -> bool:
    return any(_prints(words) for words in spacing.split(command))


def message(command: str) -> str:
    """What to say instead of running this command, or nothing. It starts no program and reads no file."""
    if not NAMED.search(command):
        return ""
    try:
        found = _dumps(command)
    except ValueError:
        return UNREAD if NAMED_UNREAD.search(command) else ""
    return MESSAGE if found else ""


def refusal(stdin: str) -> str:
    """The same for the call a hook got."""
    event = json.loads(stdin or "{}")
    command = (event.get("tool_input") or {}).get("command", "")
    return message(command) if event.get("tool_name") == "Bash" and isinstance(command, str) else ""

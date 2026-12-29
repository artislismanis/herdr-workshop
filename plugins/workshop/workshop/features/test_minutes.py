"""Minutes on test calls, by step: test_minutes.md."""

import json
import re
import shlex
from collections import defaultdict
from collections.abc import Callable, Iterator
from pathlib import Path, PurePosixPath
from typing import Any

from ..events import ID, NUMBER, Event, Field

RUNNERS = {"pytest", "bats", "unittest", "npm test"}
RUNNERS_ENV = "WORKSHOP_RUNNERS"  # what `guarded` gives for a repo, in the settings of its agents, as a JSON list
SHELLS = {"bash", "sh", "zsh"}
NO_RUNNERS = {"", *SHELLS, "case", "cd", "declare", "echo", "eval", "export", "for", "local", "printf", "read", "set"}  # a repo's test command can hold these, and each does much else
MARKS = ("$TEST", "{files}")  # where the tests go in a repo's command
TEST_WORD = re.compile(r"(?<![a-z])tests?(?![a-z])")
TEST_FILE = re.compile(r"test_.*\.py|.*_test\.py")
# Programs that run another one, named later in the same command.
LAUNCHERS = {"env", "exec", "nice", "nohup", "npx", "pipx", "poetry", "stdbuf", "sudo", "timeout", "uv", "uvx", "workshop", "xargs"}
TAKES_VALUE = {"--with", "--from", "--project", "--directory", "--extra", "--group", "-u", "-s"}
SUBCOMMANDS = {"bun", "cargo", "dotnet", "go", "gradle", "gradlew", "make", "mvn", "npm", "pnpm", "yarn"}
KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "time"}
SEPARATORS = ";&|()\n"
HUGE = 64 * 1024  # a longer command counts as no test run: test_minutes.md
# An escape or a quoted string, kept as written, or else a comment: a `#` that starts a word.
COMMENT = re.compile(r""" \\. | '[^']*' | "(?:\\.|[^"\\])*" | (?<![^\s;&|()])\#[^\n]* """, re.DOTALL | re.VERBOSE)


def picker(commands: dict[str, Any]) -> Callable[[str], bool]:
    """Whether a shell command runs tests. The repo's own commands add their runners."""
    runners = RUNNERS | {_program(words) for words in _own(commands)} - {"", *SHELLS}  # a shell would make each script a test
    return lambda command: any(_tests(_program(words), runners) for words in _calls(command))


def guarded(commands: dict[str, Any]) -> list[str]:
    """What the guard takes for a test run in this repo beyond RUNNERS: each a program, and the words a call to it must have too. So with `dbt test`, a `dbt compile` is none."""
    found = set()
    for words in _own(commands):
        string = _shell_string(words)
        for call in [inner for inner in _calls(string) if any(mark in " ".join(inner) for mark in MARKS)] if string else [words]:
            name, rest = _start(call)
            if name not in NO_RUNNERS and _program(call) not in RUNNERS:
                found.add(" ".join([name, *_needs(name, rest)]))
    return sorted(found)


def _own(commands: dict[str, Any]) -> Iterator[list[str]]:
    """The words of each call in the repo's own commands that runs tests."""
    for command in (commands.get("touched") or {}).values():
        yield from _named(command, lambda words: "{files}" in " ".join(words))
    yield from _named(commands.get("test"), lambda words: "$TEST" in " ".join(words))
    yield from _named(commands.get("qa"), lambda words: "test" in _program(words))  # qa runs lint too


def _needs(name: str, rest: list[str]) -> list[str]:
    """The words after a program that make its call a test run: those up to the one that names the tests. A word after an option can be its value, so it counts only where it names tests itself."""
    if "test" in name:
        return []
    found, after_option = [], False
    for word in rest:
        names_tests = word in RUNNERS or bool(TEST_WORD.search(word))
        if word.startswith("-"):
            after_option = word != "--" and "=" not in word
            continue
        skipped = after_option and not names_tests or re.search(r"[\s${]", word) or name in SUBCOMMANDS and word == "run"
        if not skipped:
            found.append(word)
            if names_tests and not after_option:
                break
        after_option = False
    return found


def _tests(program: str, runners: set[str]) -> bool:
    return program in runners or bool(TEST_FILE.fullmatch(program))


def unpooled(command: str, runners: set[str]) -> str:
    """The program of the first call in a shell line that runs tests outside `workshop suite`, or nothing. What `bash -c` gets is read as a line of its own."""
    for words in _calls(command):
        names = [word.rsplit("/", 1)[-1] for word in words]
        if "workshop" in names and "suite" in names[names.index("workshop"):]:
            continue
        if found := unpooled(_shell_string(words), runners):
            return found
        if _tests(program := _program(words), RUNNERS):
            return program
        name, rest = _start(words)
        if found := next((runner for runner in sorted(runners - RUNNERS) if runner.split()[0] == name and set(runner.split()[1:]) <= set(rest)), ""):
            return found
    return ""


def _shell_string(words: list[str]) -> str:
    """What `bash -c` is given in this call, or nothing."""
    at = next((at for at, word in enumerate(words) if re.fullmatch(r"-[a-z]*c[a-z]*", word)), len(words))
    return words[at + 1] if at + 1 < len(words) and SHELLS & {word.rsplit("/", 1)[-1] for word in words[:at]} else ""


def unpooled_refusal(stdin: str, settings: Path) -> str:
    """Why an agent can't make this Bash call, as it runs tests outside the pool of cores: docs/reference/safety.md, "An agent's test commands". Nothing where it can."""
    event = json.loads(stdin or "{}")
    command = (event.get("tool_input") or {}).get("command", "")
    if event.get("tool_name") != "Bash" or not isinstance(command, str):
        return ""
    found = json.loads(settings.read_text(encoding="utf-8")).get("env", {}).get(RUNNERS_ENV, "[]") if settings.exists() else "[]"
    runners = RUNNERS | set(json.loads(found))
    # Most calls name no runner, so they are not taken apart, which needs more of workshop.
    if "test" not in command and not any(name.split()[0] in command for name in runners):
        return ""
    if not (program := unpooled(command, runners)):
        return ""
    return f"Refused: `{program}` runs tests, and every test run takes its cores from one pool. Run named test files as `workshop suite --files -- <command>` and a full suite as `workshop suite -- <command>`. Put `cd`, variables and `timeout` before `workshop`. Where the wrapper refuses the command, put it in a script and run that with `bash`."


def _named(command: str | list[str] | None, counts: Callable[[list[str]], bool]) -> list[list[str]]:
    parts = [command] if isinstance(command, str) else command or []
    return [words for part in parts for words in _calls(part) if counts(words)]


def _calls(command: str) -> Iterator[list[str]]:
    """The words of each simple command in a shell line. Text in quotes or a heredoc starts none."""
    from ..engine_base import unbodied  # here, as `workshop update` loads no feature file

    if len(command) > HUGE:  # the reads below would hold up the tick
        return
    text = unbodied(command.replace("\\\n", " "))
    text = COMMENT.sub(lambda found: "" if found[0].startswith("#") else found[0], text)
    lexer = shlex.shlex(text, posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    try:
        tokens = list(lexer)
    except ValueError:  # an unclosed quote: the shell wouldn't run it either
        return
    words: list[str] = []
    for token in [*tokens, "\n"]:
        if token.strip(SEPARATORS):
            words.append(token)
        elif words:
            yield words
            words = []


def _program(words: list[str]) -> str:
    """What a simple command runs: `pytest`, a module after `python -m`, a script of Python, or a program with its subcommand."""
    name, rest = _start(words)
    return f"{name} {next((arg for arg in rest if not arg.startswith('-') and arg != 'run'), '')}" if name in SUBCOMMANDS else name


def _start(words: list[str]) -> tuple[str, list[str]]:
    """The program, module or script of Python that a simple command runs, and the words after it."""
    launched, value = False, False
    for at, word in enumerate(words):
        name = word.rsplit("/", 1)[-1].split("@")[0]
        if value or word in KEYWORDS or re.match(r"\w+=", word):
            value = False
        elif name in LAUNCHERS:
            launched = True
        elif launched and (word.startswith("-") or word in ("run", "suite", "tool") or word[:1].isdigit()):
            value = word in TAKES_VALUE
        elif name.startswith("python"):
            rest = words[at + 1 :]
            if "-m" in rest[:-1]:
                module = rest.index("-m") + 1
                return rest[module], rest[module + 1 :]
            script = next((at for at, arg in enumerate(rest) if arg.endswith(".py")), None)
            return ("", []) if "-c" in rest or script is None else (PurePosixPath(rest[script]).name, rest[script + 1 :])
        else:
            return "" if word in ("test", "[") else name, words[at + 1 :]  # the shell's own, not a script at a path
    return "", []


def record(engine: Any, run: Any, step: str, spans: list[tuple[float, float]]) -> None:
    """Logs a round's test time. Calls that overlap count the shared time once."""
    seconds, reached = 0.0, 0.0
    for start, end in sorted(spans):
        seconds += max(0.0, end - max(start, reached))
        reached = max(reached, end)
    if minutes := round(seconds / 60, 2):
        engine.store.event(run, "tested", step=step, minutes=minutes, calls=len(spans))


def figures(events: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    found: dict[str, dict[str, float]] = defaultdict(lambda: {"minutes": 0.0, "calls": 0})
    for e in events:
        if e["type"] == "tested":
            found[e["step"]]["minutes"] += e["minutes"]
            found[e["step"]]["calls"] += e["calls"]
    return {step: {"minutes": round(n["minutes"], 2), "calls": n["calls"]} for step, n in sorted(found.items())}


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"test_minutes_by_step": figures(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = [f"  {step}: {n['minutes']:.1f} min, {n['calls']} calls" for step, n in figures(events).items()]
    return ["Test time by step:", *found] if found else []


EVENTS = {
    "tested": Event(
        "2026-12-23",
        "A round of a step spent time on test calls. Nothing of any command is recorded.",
        {
            "step": Field("the step that ran the tests", mark=ID),
            "minutes": Field("the minutes the calls ran, overlaps counted once", mark=NUMBER),
            "calls": Field("how many calls, `1` for the run of `qa`", mark=NUMBER),
        },
    )
}

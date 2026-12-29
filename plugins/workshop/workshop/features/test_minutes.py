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
MARK = re.compile(r"\$TEST\b|\$\{TEST\}|\{files\}")  # where the tests go in a repo's command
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
    runners = set(RUNNERS)
    for command in (commands.get("touched") or {}).values():
        runners |= _named(command, lambda words, program: "{files}" in " ".join(words))
    runners |= _named(commands.get("test"), lambda words, program: "$TEST" in " ".join(words))
    runners |= _named(commands.get("qa"), lambda words, program: "test" in program)  # qa runs lint too
    runners -= {"", *SHELLS}  # a shell would make each script a test
    return lambda command: any(_tests(_program(words), runners) for words in _calls(command))


def guarded(commands: dict[str, Any]) -> list[str]:
    """How each test command of this repo starts, up to the test: docs/reference/safety.md, "An agent's test commands"."""

    def calls(command: str | list[str] | None) -> Iterator[list[str]]:
        for part in [command] if isinstance(command, str) else command or []:
            for words in _calls(part):
                yield from _whole(words)

    marked = [*(commands.get("touched") or {}).values(), commands.get("test")]
    found = [_to_mark(call) for command in marked for call in calls(command)] + [_to_subcommand(call) for call in calls(commands.get("qa"))]
    return sorted({shlex.join(words) for words in found if words and words[0] not in NO_RUNNERS})


def _whole(words: list[str]) -> Iterator[list[str]]:
    """A call as its program and the words after it. What `sh -c` gets counts as words of the call, once for each command in it."""
    if not (found := _shell_string(words)):
        name, rest = _start(words)
        yield [name, *rest]
        return
    shell, at = found
    for inner in _calls(words[at]):
        yield from _whole([*words[:shell], *inner, *words[at + 1 :]])


def _to_mark(words: list[str]) -> list[str]:
    """The words up to the test, or none where no word holds it. A `*` at the end stands for a test inside a word, as in `--only=$TEST`."""
    at = next((at for at, word in enumerate(words) if MARK.search(word)), 0)
    if not at or "test" in words[0]:
        return words[: min(at, 1)]
    stem = MARK.split(words[at])[0]
    found = words[:at] + ([f"{stem}*"] if stem else [])
    if found[-1] == "--":
        found.pop()
    # Options right before the test go with it, as in `dbt test --select`. They stay where they can be what makes it a test run, as in `node --test`.
    short = list(found)
    while short[-1].startswith("-"):
        short.pop()
    value = len(short) > 2 and short[-2].startswith("-") and "=" not in short[-2]
    return short if len(short) > 1 and not value else found


def _to_subcommand(words: list[str]) -> list[str]:
    """The words of a `qa` call up to the one that names tests, which is its program or subcommand. None where neither does, as `qa` runs lint too."""
    if "test" in words[0]:
        return words[:1]
    plain = [at for at, word in enumerate(words) if at and not word.startswith("-") and word != "run"] if words[0] in SUBCOMMANDS else []
    # A word after an option can be its value, as in `npm --prefix web test`.
    at = next((at for at in plain if not words[at - 1].startswith("-")), plain[0] if plain else 0)
    return words[: at + 1] if "test" in words[at] else []


def _starts_like(call: list[str], runner: list[str]) -> bool:
    """Whether a call has the words of a runner first, in order. A path at the end matches the paths below it."""
    if len(call) < len(runner) or call[: len(runner) - 1] != runner[:-1]:
        return False
    word, last = call[len(runner) - 1], runner[-1]
    return word.startswith(last[:-1]) if last.endswith("*") else PurePosixPath(word).is_relative_to(last.removesuffix("..."))


def _tests(program: str, runners: set[str]) -> bool:
    return program in runners or bool(TEST_FILE.fullmatch(program))


def unpooled(command: str, runners: set[str]) -> str:
    """The first call in a shell line that runs tests outside `workshop suite`, as its program or the words of its runner, or nothing. What `bash -c` gets is read as a line of its own too."""
    for words in _calls(command):
        names = [word.rsplit("/", 1)[-1] for word in words]
        if "workshop" in names and "suite" in names[names.index("workshop"):]:
            continue
        if (string := _shell_string(words)) and (found := unpooled(words[string[1]], runners)):
            return found
        if _tests(program := _program(words), RUNNERS):
            return program
        calls = list(_whole(words))
        if found := next((runner for runner in sorted(runners) if any(_starts_like(call, shlex.split(runner)) for call in calls)), ""):
            return found
    return ""


def _shell_string(words: list[str]) -> tuple[int, int] | None:
    """Where a call has its shell and the text of `sh -c`, or nothing."""
    shell = next((at for at, word in enumerate(words) if word.rsplit("/", 1)[-1] in SHELLS), len(words))
    at = next((at for at in range(shell + 1, len(words) - 1) if re.fullmatch(r"-[a-z]*c[a-z]*", words[at])), None)
    return None if at is None else (shell, at + 1)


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


def _named(command: str | list[str] | None, counts: Callable[[list[str], str], bool]) -> set[str]:
    parts = [command] if isinstance(command, str) else command or []
    return {program for part in parts for words in _calls(part) if counts(words, program := _program(words))}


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

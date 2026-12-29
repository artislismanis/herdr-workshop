"""Minutes on test calls, by step: test_minutes.md."""

import contextlib
import json
import re
import shlex
import sys
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from ..events import ID, NUMBER, Event, Field
from ..pipeline import config, config_path
from ..shell import ToolError, git_folder

RUNNERS = {"pytest", "bats", "unittest", "npm test"}
SHELLS = {"bash", "sh", "zsh"}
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


def _tests(program: str, runners: set[str]) -> bool:
    return program in runners or bool(TEST_FILE.fullmatch(program))


def check_config(cfg: Mapping[str, Any]) -> str:
    for name, repo in cfg.get("repos", {}).items():
        listed = repo.get("test_runners", [])
        if not isinstance(listed, list) or not all(isinstance(one, str) and _opening(one) for one in listed):
            return f'repos.{name}.test_runners must be a list of single commands, each with the program that runs the tests, such as "npx jest" or "go test"'
    return ""


def _opening(runner: str) -> list[str]:
    """The words that a call of this runner starts with, or none where it is no single command that names a program."""
    try:
        return [] if set(SEPARATORS) & set(runner) else _start(shlex.split(runner))
    except ValueError:  # an unclosed quote
        return []


def _listed(command: str, folder: str) -> list[str]:
    """The `test_runners` of the repo this folder is in, or of every repo where it is in none. It asks git only where the command has the name of one, as this runs before each Bash call."""
    try:
        cfg = config()
        if bad := check_config(cfg):
            raise ValueError(bad)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as failed:
        print(f"workshop: can't read test_runners in {config_path()} ({failed}), so the guard on test commands goes without them.", file=sys.stderr)
        return []
    repos = [repo for repo in cfg.get("repos", {}).values() if any(_opening(one)[0] in command for one in repo.get("test_runners", []))]
    with contextlib.suppress(OSError, ToolError):  # the folder is in no repo
        here = git_folder(Path(folder)) if repos else None
        repos = [repo for repo in repos if git_folder(Path(repo["path"]).expanduser()) == here]
    return [one for repo in repos for one in repo["test_runners"]]


def unpooled(command: str, listed: Iterable[str] = ()) -> str:
    """The first program in a shell line that runs tests outside `workshop suite`, or the runner in `listed` that a call starts with, or nothing. What `sh -c` gets is read as a line of its own."""
    for words in _calls(command):
        names = [word.rsplit("/", 1)[-1] for word in words]
        if "workshop" in names and "suite" in names[names.index("workshop"):]:
            continue
        program = _program(words)
        if text := _shell_text(words):
            program = unpooled(text, listed)
        if _tests(program, RUNNERS) or program in listed:
            return program
        start = _start(words)
        if found := next((one for one in listed if start[: len(opening := _opening(one))] == opening), ""):
            return found
    return ""


def _shell_text(words: list[str]) -> str:
    """What a call gives to `sh -c`, a line for each, or nothing."""
    texts = (text for option, text in zip(words, words[1:]) if re.fullmatch(r"-[a-z]*c[a-z]*", option))
    return "\n".join(texts) if _program(words) in SHELLS else ""


def opened(words: list[str]) -> Iterator[list[str]]:
    """This call, or in its place each one in what it gives to `sh -c`."""
    if text := _shell_text(words):
        for inner in _calls(text):
            yield from opened(inner)
    else:
        yield words


def unpooled_refusal(stdin: str) -> str:
    """Why an agent can't make this Bash call, as it runs tests outside the pool of cores: docs/reference/safety.md, "An agent's test commands". Nothing where it can."""
    event = json.loads(stdin or "{}")
    command = (event.get("tool_input") or {}).get("command", "")
    if event.get("tool_name") != "Bash" or not isinstance(command, str):
        return ""
    listed = _listed(command, str(event.get("cwd") or "/"))
    # Most calls name no runner, so they are not taken apart, which needs more of workshop.
    if not listed and not any(part in command for part in ("test", "bats")):
        return ""
    if not (program := unpooled(command, listed)):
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
    name, *rest = _start(words) or [""]
    return f"{name} {next((arg for arg in rest if not arg.startswith('-') and arg != 'run'), '')}" if name in SUBCOMMANDS else name


def _start(words: list[str]) -> list[str]:
    """The program, module or script of Python that a simple command runs, and the words after it. Empty where it runs none."""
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
                return rest[rest.index("-m") + 1 :]
            script = next((at for at, arg in enumerate(rest) if arg.endswith(".py")), len(rest))
            return [] if "-c" in rest or script == len(rest) else [PurePosixPath(rest[script]).name, *rest[script + 1 :]]
        else:
            return [] if word in ("test", "[") else [name, *words[at + 1 :]]  # the shell's own, not a script at a path
    return []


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

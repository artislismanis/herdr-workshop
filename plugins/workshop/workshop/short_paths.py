"""Stops a call with a short path after a `cd`: docs/reference/operator.md, "Talk to the Principal"."""

import os
import posixpath
import re
import shlex
import traceback
from collections.abc import Iterator, Mapping
from typing import Any

# Simple substitutions only. Any other stops the check.
_SUB = r"""\$\((?!\()(?:[^()'"`\\#<]|<(?!<)|'[^']*'|"[^"`$\\]*")*\)"""
TOKEN = re.compile(rf"""(?P<join>\\\n) | (?P<comment>(?<![^\s;&|()<>])\#[^\n]*) | (?P<odd>[<>]\( | \(\()
    | (?P<redirect>(?:(?<![^\s;&|()<>])\d+)?(?:&>>?|<<<|<<-?|<>|<&|>&|>>|>\||<|>)) | (?P<sep>&&|\|\||\|&|;;|[;|&\n]) | (?P<bracket>[()]) | (?P<blank>[ \t]+)
    | (?P<part>'[^']*' | "(?:\\.|{_SUB}|\$(?!\()|[^"\\`$])*" | \$'(?:\\.|[^'\\])*' | {_SUB} | \$\{{[^{{}}'"`$()\s]*\}} | \$(?![({{'])
        | \\. | [^\s'"\\$`;&|()<>]+)""", re.VERBOSE | re.DOTALL)
PIECE = re.compile(r"""'([^']*)' | "((?:\\.|[^"\\])*)" | \\(.) | \$\{(\w+)\} | \$(\w+) | ([^'"\\$*?\[{]+)""", re.VERBOSE | re.DOTALL)
INSIDE = re.compile(r'\\([$`"\\]) | \$\{(\w+)\} | \$(\w+) | (\$[({])', re.VERBOSE)  # what counts inside double quotes
SUBSTITUTION = re.compile(rf"'[^']*' | \\. | ({_SUB})", re.VERBOSE | re.DOTALL)
# A call with one of these goes on to the deny rules, as this file doesn't follow what it does.
UNKNOWN = {"if", "then", "elif", "else", "fi", "for", "while", "until", "do", "done", "case", "esac", "select", "function", "coproc", "time", "!", "[[", "command", "builtin", "exec", "eval", "source", ".", "pushd", "popd", "trap"}
AFTER = ("&&", "||", "|", "|&")  # what follows one of these may not run, or runs in a shell of its own
OWN = {"PWD", "OLDPWD", "REPLY", "reply", "MAPFILE", "OPTARG", "_"}  # the shell sets these by itself
JOINED = {"sed": r"(-[nErsuz]*f|--fi[a-z]*=)(.+)"} | dict.fromkeys(("cp", "mv"), r"(-[a-su-zA-RT-Z]*t|--t[a-z-]*=)(.+)")  # an option with its path in one word
MESSAGE = "Not run yet, and this is no denial. A deny rule reads a short path after `cd` from the folder this chat started in. Send the same call again with each short path below in full."


def _tokens(command: str) -> Iterator[tuple[str, str]]:
    at, word, delimiter, heredocs = 0, "", "", []
    while at < len(command):
        if not (found := TOKEN.match(command, at)) or found.lastgroup == "odd":
            raise ValueError("it can't be read")
        kind, said, at = found.lastgroup, found[0], found.end()
        if kind == "join":
            continue
        if kind == "part":
            word += said
            continue
        if word:
            if delimiter:
                heredocs.append((delimiter, re.sub(r"""['"\\]""", "", word)))
                delimiter = ""
            yield "word", word
            word = ""
        if kind == "redirect" and said.lstrip("0123456789") in ("<<", "<<-"):
            delimiter = said.lstrip("0123456789")
        if said == "\n":
            for opener, end in heredocs:
                tabs = r"\t*" if opener == "<<-" else ""
                if not (last := re.compile(rf"^{tabs}{re.escape(end)}$", re.MULTILINE).search(command, at)):
                    raise ValueError("a heredoc never ends")
                at = last.end()
            heredocs = []
        if kind in ("redirect", "sep", "bracket"):
            yield kind, said
    if word:
        yield "word", word


def _named(name: str, call: str) -> int:
    """How often the call names this variable other than to read it, as each time can set it."""
    return len(re.findall(rf"(?:(?<![\w$/.-])(?<!\$\{{)|(?<!\S)-[a-zA-Z]+){re.escape(name)}(?!\w)", call))


def _read(raw: str, variables: Mapping[str, str]) -> str | None:
    """The text the shell makes of this word, or None where it can't be told."""
    at, text = 0, ""
    if re.match(r"~[^/]", raw) or ":~" in raw:
        return None
    if raw.startswith("~"):
        at, text = 1, os.path.expanduser("~")
    while at < len(raw):
        if not (piece := PIECE.match(raw, at)):
            return None
        at = piece.end()
        single, double, escaped, braced, named, plain = piece.groups()
        if name := braced or named:
            value = variables.get(name)
            if value is None or re.search(r"[\s*?\[]", value):  # with no quotes, the shell splits it
                return None
            text += value
        elif double is not None:
            if any(found[4] or (name := found[2] or found[3]) and name not in variables for found in INSIDE.finditer(double)):
                return None
            text += INSIDE.sub(lambda found: found[1] or variables[found[2] or found[3]], double)
        else:
            text += next(one for one in (single, escaped, plain) if one is not None)
    return text


def _paths(program: str, args: list[str]) -> list[tuple[str, str, str]]:
    """The words of `sed`, `cp`, `mv` or `rm` that name a file, each with the option joined to it and the path itself."""
    if program == "sed" and any(raw.startswith("$") for raw in args):  # such a word can hold options
        return []
    operands, files, takes, options, script = [], [], "", True, program != "sed"
    for raw in args:
        value = _read(raw, {})
        text = raw if value is None else value
        if takes:
            files += [(raw, "", raw)] if takes == "f" and text != "-" else []
            takes = ""
        elif options and text == "--":
            options = False
        elif options and value is None and re.match(r"""["'\\]+-""", raw):
            raise ValueError("an option that can't be read")
        elif options and text.startswith("-") and text != "-":
            if joined := re.fullmatch(JOINED.get(program, "(?!)"), text, re.DOTALL):
                files += [(raw, joined[1], joined[2] if value is None else _quoted(joined[2]))] if joined[2] != "-" else []
            if program == "sed":
                if found := re.fullmatch(r"-[nErsuz]*([efl])|--(e|f|l)(?:xpression|ile|ine-length)", text):
                    takes = found[1] or found[2]
                script = script or bool(re.match(r"-[nErsuz]*[ef]|--(e|fi)", text))
            elif not joined and program != "rm" and re.fullmatch(r"-[a-zA-Z]*S|--suffix", text):
                takes = "S"
        elif text not in ("-", ""):
            operands.append((raw, "", raw))
    return files + operands[0 if script else 1:]


def _quoted(path: str) -> str:
    """As `shlex.quote`, but a letter of any alphabet needs no quotes."""
    return path if re.fullmatch(r"[\w@%+=:,./-]+", path) else shlex.quote(path)


def _full(folder: str, raw: str) -> str:
    """The word as a full path, fit to paste. A `..` stays, as it goes up from where a link points."""
    if (value := _read(raw, {})) is None:
        return f"{_quoted(folder).rstrip('/')}/{raw}"  # its variable or * must still work
    return _quoted(f"{folder.rstrip('/')}/{re.sub(r'^([.]/+)+', '', value)}")


def _walk(command: str, call: str, folder: str | None, moved: bool, variables: dict[str, str], found: list[tuple[str, str]], ran: list[tuple[list[str], str]]) -> None:
    """Adds to `found` each short path after a `cd`, beside its full path, and to `ran` the words of each command, beside its folder. `call` is the whole text the hook got."""
    words: list[str] = []
    targets: list[tuple[str, str]] = []
    outer: list[tuple[str, str | None, bool, dict[str, str], bool, bool, bool]] = []
    redirect, before, cd_in_chain, unsure, failed = "", "", False, False, False
    for kind, said in [*_tokens(command), ("sep", "\n")]:
        if kind == "word" and not words and not redirect and said in ("{", "}"):
            kind = "bracket"
        if kind == "redirect":
            redirect = said.lstrip("0123456789")
        elif kind == "word":
            if redirect:
                targets.append((redirect, said))
                redirect = ""
            else:
                words.append(said)
        elif redirect or said == "(" and words:
            raise ValueError("a redirect with no target, a function or a list")
        elif kind == "bracket" and said in "({":
            outer.append((said, folder, moved, dict(variables), cd_in_chain, unsure, failed))
            folder = None if failed else folder
            before, cd_in_chain, unsure, failed = "", False, False, False
        elif said != "\n" or words or targets or before not in AFTER:
            here = None if failed else folder  # after || the `cd` of this chain has failed or never ran
            start = next((at for at, word in enumerate(words) if not re.match(r"\w+(\[\w*\])?\+?=", word)), len(words))
            program = (_read(words[start], {}) or words[start]) if start < len(words) else ""
            args = words[start + 1:]
            for raw in [*words, *(target for _, target in targets)]:
                for inside in SUBSTITUTION.finditer(raw):
                    if inside[1]:
                        _walk(inside[1][2:-1], call, here, moved, dict(variables), found, ran)
            if program and here:
                ran.append(([_read(word, {}) or word for word in words[start:]], here))
            if moved and here:
                named = [(raw, "", raw) for opener, raw in targets if opener not in ("<<", "<<-", "<<<") and not (opener in (">&", "<&") and re.fullmatch(r"\d+-?|-", raw))]
                named += _paths(program, args) if program in ("sed", "cp", "mv", "rm") else []
                found += [(word, option + _full(here, raw)) for word, option, raw in named if _read(raw, {}) != "" and not re.match(r"""["']?/|"?\$|[~{]""", raw)]
            if program == "cd":
                if before in ("||", "|", "|&") or any(group[0] == "{" for group in outer):
                    raise ValueError("a `cd` that may not run")
                unsure = unsure or before == "&&"
                operands = [arg for arg in args if arg not in ("-L", "--")]
                to = _read(operands[0], variables) if len(operands) == 1 else None
                if not to or to[0] in "+-" or to[0] != "/" and (not here or "CDPATH" in os.environ or _named("CDPATH", call) or _named("cdpath", call)):
                    folder = None
                else:
                    folder = posixpath.normpath(posixpath.join(here or "/", to))
                moved, cd_in_chain, failed = True, True, False
            elif program in UNKNOWN:
                raise ValueError("a loop, a branch or another way to change folder")
            elif (not words[start:] or program == "export") and before not in AFTER and said not in ("|", "|&", "&"):
                for word in words if program != "export" else args:
                    name, _, raw = word.partition("=")
                    value = _read(raw, {})
                    if value and value.startswith("/") and name not in OWN and _named(name, call) == 1 and not _named("IFS", call):
                        variables[name] = value
            if said in ("|", "|&") and program == "cd" or said == "&" and cd_in_chain:
                raise ValueError("a `cd` that runs apart")
            if kind == "bracket":
                if not outer or outer[-1][0] + said not in ("()", "{}"):
                    raise ValueError("a bracket with no start")
                _, folder, moved, variables, cd_in_chain, unsure, failed = outer.pop()
                before = ""
            elif said in AFTER:
                before, failed = said, failed or said == "||" and cd_in_chain
            else:  # the end of a chain, where a `cd` after && may not have run
                folder, before, cd_in_chain, unsure, failed = None if unsure else folder, "", False, False, False
            words, targets = [], []
    if outer:
        raise ValueError("a bracket never closes")


def _walked(command: str, cwd: object) -> tuple[list[tuple[str, str]], list[tuple[list[str], str]]]:
    found: list[tuple[str, str]] = []
    ran: list[tuple[list[str], str]] = []
    if not ("~" in command and _named("HOME", command)):
        _walk(command, command, cwd if isinstance(cwd, str) and cwd.startswith("/") else None, False, {}, found, ran)
    return found, ran


def commands(command: str, cwd: object) -> list[tuple[list[str], str]]:
    """The words of each command in this call, beside the folder it runs in. One whose folder is in doubt is left out."""
    try:
        return _walked(command, cwd)[1]
    except ValueError:
        return []


def message(event: Mapping[str, Any]) -> str:
    """What to say instead of running this Bash call, or nothing. It starts no program. At any doubt it says nothing."""
    try:
        found, _ = _walked(event["tool_input"]["command"], event.get("cwd"))
        return "\n".join([MESSAGE, *(f"  {raw} -> {full}" for raw, full in dict.fromkeys(found))]) if found else ""
    except ValueError:  # the check is in doubt
        return ""
    except Exception:  # a fault here must not stop every call of the Principal
        traceback.print_exc()
        return ""

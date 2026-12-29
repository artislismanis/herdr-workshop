"""What a secret looks like, for the commits, the standing decisions and the hook that hides tokens. Every token shape lives here. It never hands back the text it matched, so nothing that uses it can print one.

Imports only shell and the standard library, as learn imports this and the hook must load fast.
"""

import math
import re
from collections import Counter

from .shell import COMMAND, ToolError

HIDDEN = "<hidden secret>"  # what the hook writes in place of a token
START = r"(?:(?<![A-Za-z0-9+])|(?<=\\[nrt])|(?<=\dm)|(?m:(?<=^\+))|(?<=\\n\+))"  # so that no picture in base64 loses a piece
# A `\b` is for the commit check alone: features/hide_tokens.py takes it off, to be looser.
KEY_HEADER = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")
# The JSON web token and the value after Bearer match more than a token, and DECIDES has the rest: a pattern that retries from each start takes minutes.
JWT = re.compile(r"\beyJ[\w-]{15,}+(\.[\w-]{10,}+\.[\w-]++)?")
BEARER = re.compile(r"(?i)\b(bearer\s+)([\w.~+/=-]{16,}+)")
URL_PASSWORD = re.compile(r"(://[^\s:/@\"'<>]{0,64}:)(?!\d{1,5}[?#,;])(?!(?i:password|passwd|pass|changeme|x{3,64}|\*{3,64}|%s)@)[^\s/@\"'<>${}]{1,256}(?=@(?!sha\d+:))")
WHOLE = (  # the hook takes the word characters behind one of these too. Behind another, that can eat the start of a second token
    ("a GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36}|\bgithub_pat_[A-Za-z0-9_]{60,}")),
    ("an Anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("an AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}|\bxapp-\d-[A-Za-z0-9-]{10,}")),
    ("a Jira token", re.compile(r"\bATATT3[A-Za-z0-9_=+/-]{20,}")),
)
SHAPES = (
    *WHOLE,
    ("a private key", KEY_HEADER),
    ("a GitLab or Grafana token", re.compile(r"\bgl(?:pat-|sa_)[\w-]{20,}")),
    ("a Slack token", re.compile(r"\b(?:xox[cde]|xwfp)-[\w%-]{10,}")),
    ("a Slack webhook", re.compile(r"(?<=hooks\.slack\.com/)(?:services|workflows|triggers)/[\w/+]{20,}")),
    ("a Bitbucket token", re.compile(r"\bATCTT3[\w=+/-]{20,}")),
    ("a Google key", re.compile(rf"{START}AIza[\w-]{{35}}")),
    ("an OpenAI key", re.compile(rf"{START}sk-(?:(?:proj|svcacct|admin)-(?=[a-z_-]{{0,99}}[A-Z0-9])[\w-]{{20,}}|[A-Za-z0-9]{{20}}T3BlbkFJ[A-Za-z0-9]{{20}})")),
    ("a Stripe key", re.compile(rf"{START}(?:[rs]k_(?:live|test)|whsec)_(?=[A-Za-z]{{0,99}}\d)[A-Za-z0-9+/=]{{16,}}")),
    ("an npm token", re.compile(r"\bnpm_[A-Za-z0-9]{36}")),
    ("a PyPI token", re.compile(r"\bpypi-[\w-]{85,}")),
    ("a JSON web token", JWT),
    ("a bearer token", BEARER),
    ("a password in a URL", URL_PASSWORD),
)
DECIDES = {JWT: lambda found: bool(found[1]), BEARER: lambda found: is_value("", found[2])}
NAME = r"(?:token|secret|passw(?:or)?d|api[_-]?key)"
# A name like token, secret or password, an optional type, then the whole of what's assigned to it: a call or an index after it means code, not a value.
# The last group is what makes it code. The match takes it in, as a pattern that refuses it retries from each name in a long line, which takes minutes.
# What follows the value stops at the next name, so that its own value is still read.
ASSIGNED = re.compile(
    rf"(?i){NAME}[\w-]{{0,64}}[\"'\]]*\s*(?::\s*\w+\s*)?(?::=|=>|[:=])\s*([\"']?)"
    rf"([\w+/=.!@#%^&*-]{{16,}}+(?:(?!{NAME}[\w-]{{0,64}}+[\s\"'\]:=]|{HIDDEN})[^\s\"',;)}}\]\[(])*+)([(\[]?)"
)
NAME_START = re.compile(r"[A-Za-z_]\w{0,15}")
NAME_PART = re.compile(r"[._](?=(\w{1,15}))")
MARK = re.compile(r"[^\w+/=.~!@#%^&*-]")  # ~ is no mark, as a bearer value holds it
HIDE_HOOK = f"{COMMAND} hide-tokens"  # here, as features/hide_tokens.py must load without tools.py
ENTROPY = 3.0  # bits a character: words and placeholders sit below, generated values above


class SecretRefused(ToolError):
    """Text that looks like it holds a secret was about to be written."""

    reason_code = "rule"


def _random(value: str) -> bool:
    if value.startswith((".", "/")) or not (re.search(r"[A-Za-z]", value) and re.search(r"\d", value)):  # a path, a word or a number
        return False
    return -sum(n / len(value) * math.log2(n / len(value)) for n in Counter(value).values()) >= ENTROPY


def is_code_name(value: str) -> bool:
    """Whether an unquoted value is a name in code, such as `self.tools.agent_token`."""
    start = NAME_START.match(value)
    ends = set(range(1, start.end() + 1)) if start else set()  # one pattern for the whole name takes minutes on many short parts, as `_` can split or be part of one
    for part in NAME_PART.finditer(value):
        if part.start() in ends:
            if part.end(1) == len(value):
                return True
            ends.update(range(part.end() + 1, part.end(1) + 1))
    return False


def bare(value: str) -> str:
    """An unquoted value up to its first mark, or all of it where a random value follows one."""
    mark = MARK.search(value)  # a pattern that takes in the punctuation retries from each start, which takes minutes
    if not mark or any(len(part) >= 16 and _random(part) and not is_code_name(part) for part in MARK.split(value[mark.start() :])):
        return value
    return value[: mark.start()].rstrip("+/=.~!@#%^&*-")


def is_value(quote: str, value: str, after: str = "") -> bool:
    """Whether what ASSIGNED found is a secret, and not code or a placeholder."""
    return not after and _random(value) and (bool(quote) or not is_code_name(bare(value)))


def kind_of(line: str) -> str:
    """The kind of secret a line looks to hold, or nothing."""
    for kind, shape in SHAPES:
        if any(DECIDES.get(shape, bool)(found) for found in shape.finditer(line)):
            return kind
    for found in ASSIGNED.findall(line):
        if is_value(*found):
            return "a password or token"
    return ""


def refusal(kind: str) -> str:
    return f"the decision holds what looks like {kind}, so it isn't written"

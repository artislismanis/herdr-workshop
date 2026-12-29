"""The code and the finer word that say why a run is stopped or held, for code to read: docs/reference/run-files.md, The reason code of a stop."""

import re
from typing import Any, NamedTuple

UNKNOWN = "unknown"
ON_HOLD = "on-hold"
FRESH_READ = "fresh-read"
CODES = {
    "gate": "A planned step waits for your yes, or you said no at one",
    "question": "An agent or workshop asks you something",
    "rule": "A rule or guard on the diff, the files, the commands or the work item stopped it",
    "denied": "An agent was refused a command, and asks",
    "failed": "A test, a check or a command failed, or a step had nothing to deliver",
    "rounds": "It was sent back as often as it may be",
    "budget": "It has spent at least twice its budget",
    "files": "Another run changes the same files",
    "base": "Its CI fails only where the base fails too",
    "clash": "Its plan clashes with another plan",
    "conflict": "Its branch clashes with the base, or with the PR below it",
    "usage": "The Claude limit holds it",
    "github": "The hourly limit of GitHub holds it",
    ON_HOLD: "`workshop hold` or a note set it aside",
    "broken": "A tool, an agent or the setup died, hung, ran out of time or can't start",
    "changed": "The branch, the PR or the checkout isn't as workshop left it",
    "report": "What an agent wrote is missing or can't be used",
    FRESH_READ: "A new agent read the run after three send-backs, and the Principal picks what follows",
    UNKNOWN: "Nothing gave a code",
}


def listed(code: object) -> bool:
    """Any value a saved run can hold may be asked about."""
    return isinstance(code, str) and code in CODES


def checked(code: str) -> str:
    if not listed(code):
        raise ValueError(f"{code!r} isn't a reason code: see CODES in workshop/reason_codes.py")
    return code


def code_of(stop: BaseException) -> str:
    """The code of a stop that comes up as an error."""
    return getattr(stop, "reason_code", UNKNOWN)


ASKED = r"[a-z][a-z0-9-]* asks:"  # a waiting run that asked something, not one at a gate
BUDGET = r"It has spent \$"  # a waiting run that stopped for its budget
CARD = "Ask:"  # starts a card workshop writes itself, such as an offer to merge again
CAPPED = re.compile(r"\S+ still says \S+ after \d+ rounds\.")  # how _follow words the stop at a round cap
REFUSED = "The settings refused the agent"
# Words the engine puts in a stop and looks for again.
RULED = "the diff rules"
CHANGED = "changed files, which would land in the PR"
WAITING = "is waiting for an answer in its pane"  # a permission prompt, which the run goes on from once the agent has finished
REVIEW_CALL = "The AI review needs your call"  # how steps.toml words that stop
CONFLICT_CALLS = ("A conflict needs your call", "The branch couldn't move onto the PR below it")  # the stops of code `conflict` that leave a choice to you
COMMITTED_SECRET = "committed what looks like a secret"
MOVED = "someone else has pushed"  # the PR has a head workshop didn't put there, so only a person goes on
PUSHED_OVER = "Someone else pushed to"  # the same for a branch, found before a push
READ_ONLY = "is read-only but changed files"  # a step that was to change nothing left a change: docs/reference/operator.md
UNMERGED = "it has commits that aren't merged"  # also on a branch that kept them once its worktree went: features/leftovers.md
SHADOWS = "which git reads in place of the branch on origin"
# Stops only a person can clear, and loops that ran out of rounds: a retry would hand those a fresh set.
PERSON = ("Rejected at", "trust prompt", WAITING, MOVED, UNMERGED, "is checked out in", "changed tracked files", "still says", "bad diffs for protected files", "failed twice on one premise", "CI still fails", "Copilot left", "Copilot threads still open", "couldn't move onto the PR below", "hit a conflict again", "nothing to sit on", "A conflict needs your call", REVIEW_CALL, "isn't merged into this branch", "watch: three pushes", "which run outside the deny list", "looks like a secret", RULED, "preflight failed", "preflight didn't finish", CHANGED, READ_ONLY, SHADOWS, "an aim was missed")
# By the name of a rule in rules.py, the code of the stop it clears and the words that stop starts with.
RETRIES = {
    "agent gone": ("broken", r"Agent \S+ has gone, so "),
    "time limit": ("broken", r"\S+ ran past its time limit\. "),  # the full stop keeps it off a qa that changed files
    "Copilot": ("broken", r"Copilot hasn't reviewed the draft after "),
    "CI pending": ("broken", r"CI hasn't finished after "),
    "GitHub": ("broken", r"(?si)\S+ failed: gh \S+ failed: .*(HTTP 50[234]\b|connection (timed out|reset)|i/o timeout|TLS handshake timeout)"),
    "quiet": ("broken", r"Agent \S+ showed nothing new for "),
    "API error": ("report", r"\S+ (finished without writing \S+, as its last turn ended on a passing API error: |was cut off by a passing API error with its report begun, so )"),
    # Each ends where a clean death does, which keeps it off one that changed files or lost edits.
    "process died": ("broken", r"qa process died without an exit code\. |preflight process died without an exit code, so qa never ran\. |The proof's (base|head|hidden-[0-9]+) run ended without a readable exit code, as after a restart of the machine, so it says nothing about the test\. Retry to run it again\.(\Z|\n\nEach of these done lines )"),
    "no report": ("report", r"\S+ finished without writing \S+\.\Z"),  # nothing after it, as an API error that won't pass needs you
}
# The group of a stop, read from the words it starts with, as the rest can quote an agent, a person, a screen or a tool.
# The first that matches wins.
KINDS = (
    ("login", r"login:"),
    ("budget", BUDGET),
    ("watch", r"watch:"),
    ("conflict", r"A conflict needs your call|A merge is still in progress|fix-conflict failed:"),
    ("round cap", r"\S+ still says \S+ after \d+ (rounds|tries)|CI still fails|\S+ sent \d+ bad diffs for"),
    ("time limit", r"\S+ ran past its time limit"),
    ("command died", r"\S+ process died"),
    ("agent gone", r"Agent \S+ has gone, so"),
    ("quiet", r"Agent \S+ showed nothing new for"),
    ("deadline", r"\S+ passed its deadline of"),
    ("question", ASKED + r"|Agent \S+ is waiting for an answer in its pane|The \S+( item)? needs clarifying|The AI review needs your call"),
    ("Copilot", r"Copilot |GitHub didn't request a Copilot review|copilot failed:"),
    ("CI", r"CI hasn't finished|No checks ran|GitHub still has the old head|CI needs|ci failed:"),
    ("setup", r"Set git user|no prompt called|\S+ has gone, and \S+ with it|\S+ is checked out in|The worktree (may|still) hold|Putting the change's files back|The diff you said yes to may be only partly applied|\S+ is blocked at Claude Code's trust prompt|\S+ has changed since the last review|\S+ holds no work, and workshop can't"),
    ("stack", r"The PR for \S+ below it|\S+ has commits of its own on|Moving onto"),
    ("safety", r"\S+ (went against|ended, but) the diff rules|(\S+|The branch) committed what looks like a secret|\S+ adds or changes hooks|The hooks in|\S+ changed (lockfiles|tracked files)|\S+ left processes running|\S+ is read-only but changed|The agreed glossary and ADRs look like|The clone at .+ has a (tag|local branch) named|\S+: (opened by|last changed by|.+ changed its title or description at) "),
    ("commit refused", r"origin/\S+ isn't merged into|Merging the PR's head|Couldn't move|The agreed glossary and ADRs weren't written|The \S+( item)?'s design has a glossary"),
    ("push refused", r"Someone else pushed|The PR's head is|The PR is \S+, so workshop won't (push|put|go on)|Its checkout is at|The worktree is on|The fixes in|GitHub has"),
    ("report", r"\S+ finished without writing|\S+ was cut off by|\S+ gave no valid verdict|\S+ left (hidden tests|a report)|\S+ showed nothing:|\S+ has nothing to check|\S+ needs (branch|a title)|The line `OWNS:|PR \d+ and PR \d+ both own|A HANDOFF line|PR \d+'s size wasn't set|The report's glossary|\S+ is missing, so there is nothing to post|You approved proposal|\S+ has no readable|\S+ says .* with no blocking finding|This TOPIC line in|\S+ lists no sub-topics"),
    ("proof", r"The proof's|A hidden test's run|The hidden tests go where|A finding's test run would write|The check says a hidden test"),
    ("step failed", r"\S+ failed\. |The fix after qa failed changed no files|\S+'s fixes failed twice|Follow-up after release"),
    ("tool error", r"\S+( \S+){0,2} +failed: |GitHub didn't merge |Attaching \S+ to \S+ failed|Publishing to .* failed|The failed checks couldn't be rerun"),
    ("blocked", r"No tests could be written|The app couldn't be run"),
    ("rejected", r"Rejected at "),
    ("your note", r"You stopped it at \S+ with a note|Done line \d+ is saved, but"),
    ("fresh read", r"The fresh read of this run "),
    ("nothing to do", r"The agents changed nothing|\S+ has no new commits|This run works on a PR that exists|\S+ hasn't stopped"),
    ("other", r"The branch couldn't move onto the PR below it\."),
)
# The codes that give a group by themselves, each with the groups its text can still pick. Any other code leaves it to the text.
BY_CODE: dict[str, tuple[str, tuple[str, ...]]] = {
    "budget": ("budget", ()),
    "report": ("report", ()),
    "gate": ("rejected", ()),
    "denied": ("question", ()),
    "rule": ("safety", ()),
    "rounds": ("round cap", ("watch", "step failed")),
    "conflict": ("conflict", ("stack", "commit refused", "other")),
    "question": ("question", ("setup", "blocked", "CI")),
    FRESH_READ: ("fresh read", ()),
}
RAW_ERROR = r"\S+( \S+){0,2} +failed: "  # `<step> failed: <error>`, whose code is that of the error
# For a stop with no code. Only the codes the figures ask about, each where no other code words a stop that way.
OLD_TEXT = (
    ("budget", BUDGET),
    ("rounds", r"\S+ still says \S+ after \d+ (rounds|tries)\.|\S+ sent \d+ bad diffs for"),
    ("gate", r"Rejected at |\S+ needs your approval\.\Z|The report needs your go: "),
    ("denied", ASKED + rf"(?s:.*)\n\n{REFUSED} before it asked"),
    ("question", ASKED + rf"(?!(?s:.*)\n\n{REFUSED} before it asked)"),
)
NOT_A_CAP = r"watch:|\S+'s fixes failed twice|\S+ still says \S+ after \d+ tries|\S+ sent \d+ bad diffs for"  # `rounds`, but no round cap of a send-back


class Word(NamedTuple):
    """What the finer word of a stop says of it: docs/reference/run-files.md, The word of a stop."""

    code: str
    group: str  # in the figures
    rule: str = ""  # the retry rule in rules.py that clears it
    person: bool = False  # neither a rule nor the Operator retries it, as for `PERSON`
    cap: bool = False  # a round cap of a send-back
    card: bool = False  # a wait whose text is a card of workshop's


ERROR_CODES = ("broken", "failed", "changed", "conflict", "rule", "github", UNKNOWN)
ERROR_GROUPS = ("tool error", "CI", "Copilot", "conflict", "setup", "safety", "proof", "step failed", "round cap", "commit refused", "push refused", "report", "other")
PASSING_GROUPS = ("tool error", "CI", "Copilot", "conflict")  # where a passing fault of GitHub gets its retry


def _raw(code: str, group: str, end: str = "") -> str:
    return f"raw-{code}-{group.lower().replace(' ', '-')}{end}"


WORDS: dict[str, Word] = {
    "gate": Word("gate", "rejected"),
    "merge-offer": Word("gate", "rejected", card=True),
    "rejected": Word("gate", "rejected", person=True),
    "question": Word("question", "question"),
    "denied": Word("denied", "question"),
    "waiting": Word("question", "question", person=True),
    "merge-ask": Word("question", "question", card=True),
    "clash-ask": Word("clash", "other", card=True),
    "trust-prompt": Word("question", "setup", person=True),
    "needs-clarifying": Word("question", "question"),
    "no-tests": Word("question", "blocked"),
    "review-call": Word("question", "question", person=True),
    "ci-call": Word("question", "CI"),
    "budget": Word("budget", "budget"),
    "fresh-read": Word("fresh-read", "fresh read"),
    "rules-gate": Word("rule", "safety", person=True),
    "rules-broken": Word("rule", "safety", person=True),
    "rules-unchecked": Word("rule", "safety", person=True),
    "protected-edit": Word("rule", "safety"),
    "read-only-changed": Word("rule", "safety", person=True),
    "left-behind": Word("rule", "safety"),
    "review-edits": Word("rule", "safety", person=True),
    "secret": Word("rule", "safety", person=True),
    "adr-secret": Word("rule", "safety"),
    "hooks-changed": Word("rule", "safety", person=True),
    "hooks-unchecked": Word("rule", "safety"),
    "work-item-changed": Word("rule", "safety"),
    "no-checks": Word("failed", "CI"),
    "ci-still-fails": Word("failed", "round cap", person=True),
    "copilot-threads": Word("failed", "Copilot", person=True),
    "step-failed": Word("failed", "step failed"),
    "step-failed-changed": Word("failed", "step failed", person=True),
    "aim-missed": Word("failed", "step failed", person=True),
    "after-merge-failed": Word("failed", "step failed"),
    "preflight": Word("failed", "login", person=True),
    "nothing-changed": Word("failed", "nothing to do"),
    "app-not-run": Word("failed", "blocked"),
    "hidden-test-twice": Word("failed", "proof"),
    "round-cap": Word("rounds", "round cap", person=True, cap=True),
    "tries-spent": Word("rounds", "round cap", person=True),
    "bad-diffs": Word("rounds", "round cap", person=True),
    "fixes-failed": Word("rounds", "step failed", person=True),
    "three-pushes": Word("rounds", "watch", person=True),
    "conflict-call": Word("conflict", "conflict", person=True),
    "conflict-again": Word("conflict", "stack", person=True),
    "merge-open": Word("conflict", "conflict"),
    "base-unmerged": Word("conflict", "commit refused", person=True),
    "restack-failed": Word("conflict", "other", person=True),
    "agent-gone": Word("broken", "agent gone", "agent gone"),
    "time-limit": Word("broken", "time limit", "time limit"),
    "time-limit-changed": Word("broken", "time limit", person=True),
    "qa-died": Word("broken", "command died", "process died"),
    "command-died": Word("broken", "command died"),
    "command-died-changed": Word("broken", "command died", person=True),
    "preflight-died": Word("broken", "command died", "process died"),
    "quiet": Word("broken", "quiet", "quiet"),
    "deadline": Word("broken", "deadline"),
    "ci-pending": Word("broken", "CI", "CI pending"),
    "head-stale": Word("broken", "CI"),
    "copilot-late": Word("broken", "Copilot", "Copilot"),
    "copilot-off": Word("broken", "Copilot"),
    "scan-failed": Word("broken", "tool error"),
    "publish-failed": Word("broken", "tool error"),
    "rerun-failed": Word("broken", "tool error"),
    "move-failed": Word("broken", "commit refused"),
    "adrs-uncommitted": Word("broken", "commit refused"),
    "proof-files-held": Word("broken", "setup"),
    "files-not-restored": Word("broken", "setup"),
    "edit-stuck": Word("broken", "setup"),
    "proof-lost": Word("broken", "proof"),
    "proof-died": Word("broken", "proof", "process died"),
    "never-opens": Word("broken", "nothing to do"),
    "records-uncopied": Word("broken", "other"),
    "check-lost": Word("broken", "other"),
    "worktree-gone": Word("changed", "setup"),
    "checked-out": Word("changed", "setup", person=True),
    "below-gone": Word("changed", "stack", person=True),
    "someone-pushed": Word("changed", "push refused", person=True),
    "pushed-over": Word("changed", "push refused"),
    "pr-not-open": Word("changed", "push refused"),
    "off-branch": Word("changed", "push refused"),
    "checkout-behind": Word("changed", "push refused"),
    "push-unsure": Word("changed", "push refused"),
    "merge-half": Word("changed", "conflict"),
    "unmerged": Word("conflict", "commit refused", person=True),
    "proof-blocked": Word("changed", "proof"),
    "proof-changed-files": Word("changed", "proof", person=True),
    "rework-unbacked": Word("changed", "report"),
    "no-report": Word("report", "report", "no report"),
    "api-error": Word("report", "report", "API error"),
    "bad-report": Word("report", "report"),
    "note": Word(ON_HOLD, "your note"),
    "note-principal": Word(ON_HOLD, "other"),
    "note-spend": Word(ON_HOLD, "budget"),
    "note-cut": Word(ON_HOLD, "other"),
    **{_raw(code, group, end): Word(code, group, person=bool(end)) for code in ERROR_CODES for group in ERROR_GROUPS for end in ("", "-yours")},
    **{_raw("broken", group, "-github"): Word("broken", group, "GitHub") for group in PASSING_GROUPS},
}


def listed_word(word: object) -> bool:
    """Any value a saved run or an old event can hold may be asked about."""
    return isinstance(word, str) and word in WORDS


def checked_word(word: str, code: str) -> str:
    """Raises on a word that isn't in `WORDS`, or one for another code. A note keeps the word of the stop before it."""
    if word and (not listed_word(word) or code not in (ON_HOLD, WORDS[word].code)):
        raise ValueError(f"{word!r} isn't the word of a stop with the code {code!r}: see WORDS in workshop/reason_codes.py")
    return word


def error_word(reason: str, code: str) -> str:
    """The word of a stop that no place in the code gave one, such as an error from a tool. Its text is read here, once."""
    group = kind_of(reason, code, is_cap(reason, code))
    group = group if group in ERROR_GROUPS else "other"
    if any(phrase in reason for phrase in PERSON):
        return _raw(code, group, "-yours")
    if code == "broken" and group in PASSING_GROUPS and re.match(RETRIES["GitHub"][1], reason):
        return _raw(code, group, "-github")
    return _raw(code, group)


def word_of(stop: BaseException, reason: str = "") -> str:
    """The word of a stop that comes up as an error, which can be none for a `Stop`. `reason` is the text the run stops with, where that says more than the error does."""
    word = getattr(stop, "reason_word", None)
    return word if word is not None and reason in ("", str(stop)) else error_word(reason or str(stop), code_of(stop))


def only_a_person(reason: str, word: object) -> bool:
    """Whether neither a rule nor the Operator may retry a stop."""
    return WORDS[word].person if listed_word(word) else any(phrase in reason for phrase in PERSON)


def waiting(run: Any) -> bool:
    """Whether a run stopped as its agent waits for an answer in its pane."""
    return run.reason_word == "waiting" if listed_word(run.reason_word) else WAITING in run.reason


def is_cap(reason: str, code: object, word: object = "") -> bool:
    """Whether a stop is a real round cap: work was sent back as often as it may be."""
    if code != "rounds":
        return False
    return WORDS[word].cap if listed_word(word) else not re.match(NOT_A_CAP, reason)


def own_code(run: Any) -> str:
    """The code of the stop itself, which a hold sets aside, or nothing where only the text is left to go by."""
    code = run.code_before_hold or run.reason_code
    return code if listed(code) and code not in (UNKNOWN, ON_HOLD) else ""


def stopped_as(run: Any, code: str) -> bool:
    """Whether the stop has this code, or none to go by. Its text settles the rest."""
    return own_code(run) in (code, "")


def read_waits(run: Any) -> bool:
    """Whether the run is stopped for the Principal to pick, after a fresh read."""
    return run.stands == "stop" and own_code(run) == FRESH_READ


def with_principal(run: Any) -> bool:
    """Whether a stop for a fresh read is the Principal's to settle, so each list of what waits on the person leaves it out. `owner_of` said so at the stop or the last tick."""
    return read_waits(run) and run.fresh_read.get("owner") == "principal"


def refused(run: Any) -> bool:
    """Whether a wait is on a denied command."""
    code = own_code(run)
    return code == "denied" if code else REFUSED in run.reason


def at_round_cap(run: Any) -> bool:
    """Whether the run's step stopped at its round cap."""
    if code := own_code(run):
        return is_cap(run.reason, code, run.reason_word)
    if listed_word(run.reason_word):  # a note keeps the word, and can move the run to another step
        return WORDS[run.reason_word].cap and run.capped_by == run.current["id"]
    return bool(CAPPED.match(run.reason)) and run.reason.startswith(run.current["id"])


def moved(run: Any) -> bool:
    return stopped_as(run, "changed") and MOVED in run.reason


def pushed_over(run: Any) -> bool:
    return moved(run) or stopped_as(run, "changed") and PUSHED_OVER in run.reason


def leaked(run: Any) -> bool:
    return stopped_as(run, "rule") and COMMITTED_SECRET in run.reason


def read_only_changed(run: Any) -> bool:
    """Whether a read-only step changed files. By how the stop starts, as the rest can quote an agent or a tool, and a list of lockfiles can come first."""
    return stopped_as(run, "rule") and bool(re.match(rf"(\S+) (changed lockfiles: (?s:.*)\. \1 )?{READ_ONLY}", run.reason))


def kind_of(reason: str, code: object = "", cap: object = None, word: object = "") -> str:
    """The group of a stop in the figures. `cap` is `round_cap` of its event, as the text can be hidden. A stop with a `word` isn't read."""
    if listed_word(word):
        return WORDS[word].group
    said = next((kind for kind, words in KINDS if re.match(words, reason)), None)
    if not listed(code) or code not in BY_CODE or re.match(RAW_ERROR, reason) or said is None and code == "rounds" and cap is False:
        return said or "other"
    group, finer = BY_CODE[code]
    return said if said in finer else group


def old_code(reason: str) -> str:
    """The code of a stop from before the codes, or `unknown` where its text doesn't settle one."""
    found = [code for code, words in OLD_TEXT if re.match(words, reason)]
    return found[0] if len(found) == 1 else UNKNOWN


def _read(reason: str, code: object) -> str:
    return code if listed(code) and code != UNKNOWN else old_code(reason)


def _wait_read(reason: str, code: object, word: object) -> tuple[object, bool]:
    """The code of a wait, and whether it shows a card."""
    return (code, WORDS[word].card) if listed_word(word) else (_read(reason, code), reason.startswith(CARD))


def wait_in_stops(reason: str, code: object, word: object = "") -> bool:
    """Whether a wait is one of the stops in the figures."""
    found, card = _wait_read(reason, code, word)
    return found in ("question", "denied", "budget") and not card


def wait_in_trial(reason: str, code: object, word: object = "") -> bool:
    """Whether a wait counts as a stop of a trial arm. Waits for the budget or at a gate don't, though a card at a gate does."""
    found, card = _wait_read(reason, code, word)
    return found != "budget" and (found != "gate" or card)


def _capped(event: dict[str, Any]) -> bool:
    if listed_word(word := event.get("reason_word")):
        return is_cap(event["reason"], event.get("reason_code"), word)
    code, cap = _read(event["reason"], event.get("reason_code")), event.get("round_cap")
    return (code == "rounds" and cap) if isinstance(cap, bool) else is_cap(event["reason"], code)


def caps(events: list[dict[str, Any]]) -> dict[int, str]:
    """By its place among one run's events, each stop at a round cap and the step that hit it."""
    found: dict[int, str] = {}
    logged: set[str] = set()
    last = ""
    for at, e in enumerate(events):
        if e["type"] == "step":
            last = e["step"]
            logged.add(last)
        elif e.get("held_as") == "stop" and _capped(e):
            if listed_word(e.get("reason_word")):
                found[at] = e.get("cap_step") or last
            else:
                first = e["reason"].partition(" ")[0]
                found[at] = first if first in logged or CAPPED.match(e["reason"]) else last
    return found

"""Everything a run knows lives in one JSON file, so any process can pick it up."""

import contextlib
import json
import os
import pickle
import sys
import tempfile
import threading
from dataclasses import InitVar, asdict, dataclass, field, fields
from datetime import UTC, datetime
from pathlib import Path
from types import UnionType
from typing import Any, Callable, Iterator, get_args, get_origin

from . import old_names, record_files
from .events import STOPS, check, logged_as
from .pipeline import moves_branch, read_together, reviewed_at
from .reason_codes import ON_HOLD, UNKNOWN, checked, checked_word, listed, listed_word
from .review import read_agent_file
from .shell import ToolError

FORMAT = 3  # when to raise it: docs/reference/run-files.md
ACTIVE = ("working", "stop")
SNAPSHOT = "board.json"  # what was last seen on the backlog and PRs
SIZING = "sizes.json"  # the size suggested for each work item you asked to prepare, until it's used
FOCUS = "focus.json"  # what the last notification was about, so the board opens on it
HERDR = "herdr.json"  # why herdr gave no answer in the last tick that asked, empty when it did
TICK_HEALTH = "tick-health.json"  # when a tick last got through, and when and why one last failed
LABELS = "priority.json"  # what each work item last answered, and when it was asked, until its run lands
ENDINGS = {  # by the word a run ends with, the outcome and what it says in plain words
    "merged": ("merged", "Its PR merged."),
    "closed": ("dropped", "Its PR closed without a merge."),
    "reviewed": ("reviewed", "Its reviewer gave a verdict."),
    "swept": ("swept", "The sweep ended."),
    "done": ("analysed", "Its report is on the work item."),
}
SAID = {"merged": "merged", "released": "merged", "dropped": "dropped", "reviewed": "reviewed", "swept": "swept"}  # by outcome, what `how` gives with no `left_as`


@dataclass
class Run:
    repo: str
    key: str
    repo_path: str
    base: str
    pipeline: dict[str, Any]  # copied in, so editing the file can't change a run in flight
    commands: dict[str, Any] = field(default_factory=dict)  # the repo's, by step id, and preflight and touched
    step: int = 0
    phase: str = ""  # "" before a step starts, "prompted" while an agent or command works on it, "unsent" where a read-only step's prompt failed to go, or where a look-alike name stopped any step at work
    state: str = "working"  # working, held or finished
    stands: InitVar[str] = ""  # `state` and `held_as` in one word, as the property of this name has them
    held_as: str = ""  # what stopped it: `wait` for a person, as planned, or `stop`
    reason: str = ""
    held: str = ""  # why the throttle is keeping the next step back
    hold_reason: str = ""  # why `workshop hold` keeps the tick off this run
    hold_since: float = 0.0  # when that hold began, 0 where none or unknown
    reason_code: str = ""  # one word for why it's stopped or held, else empty: docs/reference/run-files.md
    code_before_hold: str = ""  # the code `workshop hold` set aside, which `hold off` gives back
    reason_word: str = ""  # the finer word of a stop or a wait, which stays under a hold, else empty
    capped_by: str = ""  # the step that was last sent back as often as it may be
    cleared: bool = False  # `workshop drop` took this finished talk off `status`, and its files stay
    merge_after: str = ""  # an order you set: its PR merges only once this is true
    worktree: str = ""
    branch: str = ""
    pane: str = ""
    agent: str = ""
    agent_kind: str = ""  # the token the run's agent started with, "read" or "build", or "stale" once the local settings hold another's. "" with no read-only key
    talk_pane: str = ""  # a talk in the worktree, which a resume would give the local settings' token
    step_pane: str = ""
    step_agent: str = ""
    review_panes: list[str] = field(default_factory=list)  # each pane workshop split for a review: features/leftovers.md
    saves_panes: bool = False  # it saves each of those. False for a run begun before that, also once it starts again
    command_pid: int = 0
    command_started: str = ""  # when command_pid began, as /proc says, which tells it from a later process with its number
    preflighting: bool = False  # the command running is preflight, which goes before qa
    qa_tree: str = ""  # the worktree as it was before qa, which has to leave it that way
    qa_failed_tree: str = ""  # the files qa last failed on, as a fix that changes none would fail the same way
    started_at: float = 0.0
    launched_at: float = 0.0  # when an agent started that no spent line has counted yet, so its first turn is told from a resumed one's
    baseline: list[str] = field(default_factory=list)
    read_head: str = ""  # the commit a read-only step started on, as a commit of its own leaves the status as it was
    unchecked: str = ""  # the commit an agent started on, until what it committed since is checked for secrets
    unvetted: str = ""  # the step whose agent started, until the looks for secrets and the diff rules let it go on, so its branch stays put
    hooks_pending: list[str] = field(default_factory=list)  # fingerprints of the untrusted hooks the run last held on
    hooks_changed: bool = False  # they differ from what an earlier stop had, which each stop says until you accept them or they go
    edit_shown: dict[str, Any] = field(default_factory=dict)  # all that a yes to a diff to a protected file covers, as `_record` in features/protected_edit.py gives it
    edit_digest: str = ""  # the SHA-256 of `edit_shown`, while it waits for your yes
    edit_told: str = ""  # what became of the last such diff, which each prompt says until the step's agent is done
    edit_write: bool = False  # you said yes to that diff, and the write may have been cut off
    edit_text: str = ""  # the agent's file that held that diff, from your yes until its copy is kept
    edit_left: list[Any] = field(default_factory=list)  # the hash and the write time of an applied diff that workshop couldn't move, so its file is never read as a new one
    edit_rounds: int = 2  # how often a step's bad diff goes back to its agent, from the rounds of its profile cell
    rules_from: list[Any] = field(default_factory=list)  # the worktree, the time, the step and the commit as it began, for the diff rules
    rules_hit: dict[str, bool] = field(default_factory=dict)  # what a diff rule matched, and whether you accepted it
    hooks_accepted: list[str] = field(default_factory=list)  # those you retried as they were, so they no longer stop it
    next_prompt: str = ""
    work_item_changed: bool = False  # `work-item.md` changed, by a sibling's merge or a move onto its base, which the next prompt says
    sender: str = ""  # the step that sent the work back, so the next prompt can point at its findings
    together: bool = False  # `security` reads before `ai-review` sends anything back. False for a run begun before that
    reads: dict[str, list[str]] = field(default_factory=dict)  # by reviewer's step id, the [tree, verdict] of its last read, until the findings go back
    senders: list[str] = field(default_factory=list)  # the steps the last send-back came from, the one in `sender` first
    heed_note: bool = False  # you sent the work back to a step you chose, so prompts point at your note until an agent's step passes
    sender_who: str = ""  # who sent the work back last, set in `_take_back` alone: features/note.md
    loops: dict[str, int] = field(default_factory=dict)
    arms: dict[str, dict[str, Any]] = field(default_factory=dict)  # by step id, the arm, model and share of its trial
    model_refused: dict[str, str] = field(default_factory=dict)  # by step id, Claude Code's words where it can't use the trial model
    panel: dict[str, Any] = field(default_factory=dict)  # the extra reviewers of a high-risk change: features/panel.md
    off_trial: dict[str, int] = field(default_factory=dict)  # by step id, the rounds on the trial prompt before the run left for good
    last: list[str] = field(default_factory=list)  # the [step, verdict] that last finished, for where.md, so a save needn't read the log
    ran: list[str] = field(default_factory=list)  # the steps that have ended at least once, for where.md
    reworking: list[str] = field(default_factory=list)  # the [sender, step, round] of a send-back, until that step ends, for where.md
    denied_step: dict[str, list[str]] = field(default_factory=dict)  # by step id, the program and rule of each call denied it. Never the command
    tidied_from: str = ""  # the worktree it had, as its transcripts are still found by that path
    set_aside: list[dict[str, str]] = field(default_factory=list)  # checkouts that stayed while the checks after a merge got a new one
    unremoved: bool = False  # a merged run's checkout that workshop couldn't remove
    said_outside: str = ""  # what the last stop sent in place of the reason, after a denial
    denied_seen: list[str] = field(default_factory=list)  # ids of the denied calls already logged, so none is logged twice
    pr: str = ""
    blocked_at: float = 0.0  # set while a comment on the work item can unblock it
    stopped_at: float = 0.0  # when it last stopped for the person
    left_out: list[dict[str, str]] = field(default_factory=list)  # each shared path that held nothing: the other run, and why
    end_word: InitVar[str] = ""  # only as a file is read, for how the run ended. `how` and `over` have the live answer: docs/reference/run-files.md
    outcome: str = ""  # how the run ended, or empty until it has. Set by `conclude`, or `fill_outcome` for an older file: docs/reference/run-files.md
    outcome_text: str = ""  # the same in plain words
    moved: str = ""  # where the work item last moved to
    opened: bool = False  # the PR has left draft
    reviewing: bool = False  # someone's PR under review, not a delivery, so workshop only reads it
    replying: bool = False  # comments on your own PR: replies wait for your go, and so do fixes unless it's a draft
    replied: bool = False  # those went out
    posted: str = ""  # the commit whose review went out
    left_as: str = ""  # where it left its PR or work item, where `outcome` doesn't say: docs/reference/run-files.md
    unqueued: str = ""  # the notice where its `QUEUE:` line was refused
    until: int = 0  # the step to stop before, for a run that does one stage of its pipeline
    sent: int = 0  # how many replies have, should a send stop halfway
    reviewed: str = ""  # what the last review looked at, a commit on a PR, otherwise a snapshot
    checking: str = ""  # the snapshot this review is looking at
    packs: dict[str, str] = field(default_factory=dict)  # each review pack's hash by file name, as an agent can write to the run's folder
    seen_by: dict[str, str] = field(default_factory=dict)  # by step id, the snapshot that step last looked at, so a reviewer's next round starts from its own
    passed: dict[str, list[str]] = field(default_factory=dict)  # by step id, the [tree, head] it last returned PASS on, or READY for a step that can only say READY
    seen: str = ""  # the snapshot the running read-only step was prompted on
    begun: float = 0.0
    claimed: bool = False  # others can see this review is yours
    noticed: list[str] = field(default_factory=list)  # what others did on the PR, once told
    preparing: bool = False  # a talk about a work item, so it delivers nothing and writes only on your go
    your_turn: bool = False  # an interactive step's agent is waiting for you, as planned
    turn_at: float = 0.0  # when that turn began, or a restack handed a draft back
    on_data: bool = False  # its release steps or after-merge checks wait on data, so it waits with people until you answer
    told: str = ""  # the interactive step you've been told about
    environments: dict[str, str] = field(default_factory=dict)  # the repo's, branch to environment, if it names its own
    deployed: str = ""  # the furthest environment its PR has reached
    merged_by: str = ""  # who merged its PR, logged once
    prod_checked: float = 0.0  # when workshop last looked for its merge in prod
    wake_at: float = 0.0  # a step that said LATER runs again from then
    queued_at: float = 0.0  # when you answered with every slot full: the run takes no slot until a tick resumes it
    queued_prompt: str = ""  # what its agent is told when it resumes
    queued_question: str = ""  # what that answer settles, as new words sent before then settle it too
    stalled: bool = False  # a working agent with no new commit for stall_minutes
    stall_head: str = ""  # the commit the stall clock last saw
    stall_since: float = 0.0  # when that commit was first seen
    open_checked: int = -1  # the step the work item was last asked about, so a step held back asks its source once
    sweeping: str = ""  # which scheduled look at the repo this is
    fixing: bool = False  # your PR's failing CI, which it fixes and watches until it passes
    began_level: bool = False  # the checkout of a reply or fix was clean and at GitHub's head when it began, so `start` was on GitHub and the fixes of a reply may go out early
    push_waits: str = ""  # why a reply's fixes weren't pushed when it ended
    left_drafts: bool = False  # a reply run ended with an answer or PR text for your go, held here as an agent can write in the run folder
    drafted: str = ""  # `draft` as a reply run ended with no reply for you: features/late_findings.md
    body_begun: str | None = None  # the PR description as a reply run began
    left_unpushed: int = 0  # commits a reply or conflict run ended with that weren't on origin, or -1 where git couldn't count them
    kept_branch: str = ""  # why a drop left the branch
    resolving: bool = False  # a fix for your PR's conflict with its base, rather than for its CI
    base_tip: str = ""  # the base's commit when a conflict fix started, which has to be merged in before anything is pushed
    clashes: int = 0  # conflicts with the base that `ci` started a fix for, and conflicts in a restack that an agent was given
    restack_clashes: int = 0  # the restacks among `clashes`, which the limit on fixes at `ci` leaves out
    clash_head: str = ""  # the branch's head when the last of those started
    fix_read: bool = False  # both reviewers have read this conflict fix, so the run skips its steps
    below: str = ""  # the work item whose open PR this branch sits on, until that PR merges
    below_head: str = ""  # the commit of that PR this branch last moved onto
    checks_at: float = 0.0  # when the push for an early PR went out, which its reviews' wait for the checks counts from
    checks_started: str = ""  # the commit whose checks the repo's `ci` command started, on an early PR
    text_up: str = ""  # on an early PR, its URL and a digest of the final text that went up once the reviews were over, with what it was checked against
    leaks_told: list[str] = field(default_factory=list)  # the secrets that the last stop before an early push named
    leaks_accepted: list[str] = field(default_factory=list)  # those a retry went ahead with after that stop, which each push passes
    leaks_noticed: bool = False  # the last scan that worked found a secret in a tick's move, which no stop has named
    counted_pr: str = ""  # the PR whose files outside the plan were counted, so a stop between finding a PR and counting it can't skip it
    pushed: str = ""  # the head workshop last pushed, so it only ever replaces its own push
    base_merges: list[list[str]] = field(default_factory=list)  # each [head before, base commit, merge commit] of the base that workshop merged in itself, the last blank while it does: features/early_update.md
    their_pr: str = ""  # the PR a person had opened when workshop first pushed, as it gets no early update
    origin_held: str = ""  # the last commit on origin it saw the checkout hold, which a push may replace too
    held_theirs: bool = False  # a check before a force push saw a commit made elsewhere on its branch. Each run on that branch goes by it. Never cleared, as git's log forgets: docs/reference/safety.md
    start: str = ""  # the commit its checkout held when it began, which a go on its PR must have seen
    your_reviewed: bool = False  # your look at this handover is counted
    handed_at: float = 0.0  # when a draft came to you: your talk with its agent runs outside any step, so it's costed when the draft leaves you
    reworked: bool = False  # a rework round is building, and the your-review agent hasn't heard how it ended
    decided: dict[str, str] = field(default_factory=dict)  # your answer to each proposal: do, skip or guide
    revised: bool = False  # the agent has acted on your guidance
    applied: list[int] = field(default_factory=list)  # proposals done, should a failure stop it halfway
    cell: str = ""  # the profile cell it was sized into, for telemetry tags
    tag_cell: str = ""  # on a run from a PR, the size and risk of its work item. Only its telemetry tags read it
    rounds: int = 0  # times the work went back, which a person stepping in does not clear
    ladder: list[str] = field(default_factory=list)  # the rungs a build climbs as it comes back: features/ladder.md
    rungs: dict[str, dict[str, Any]] = field(default_factory=dict)  # by build step id, where it is on that ladder: features/ladder.py
    cell_usd: float = 0.0  # the budget its profile cell gives it, where the repo and config set none
    wants_review: bool = False  # a delivery whose cell asks for a second AI review
    reviewed_by: str = ""  # the key of that review run, once it has started
    review_head: str = ""  # the PR's head when that review started, so each head gets one
    of_reply: bool = False  # that review is for a head a reply run pushed, past the one the cell asks for
    independent: bool = False  # a second AI review of a delivery's draft PR, which reads the work item and the diff alone
    risk: str = ""  # a delivery's risk as it started, where the repo sets `second_check`, or that of the delivery an analysis took over from
    check_of: str = ""  # a second check: the key of the run whose commit it reads
    judged_at: int = 0  # the change time, in ns, of a second AI review's report as its verdict was taken
    folder_ino: int = 0  # the inode of the run folder, as an agent was last given a step
    noted_report: str = ""  # the hash of a reviewer's report once workshop added its wait for cores: features/second_check.md
    check_due: bool = False  # a merge found its PR needs a second check, which its start didn't show
    check_tried: str = ""  # the commit its last second check started on, so each gets one
    check_refused: str = ""  # the commit GitHub's limit last refused a check of, so it's said once
    offered: bool = False  # its clean verdict was put to you as a merge offer
    found_late: bool = False  # a second AI review whose findings are on a card, as its PR merged before anything could act on them
    handed: bool = False  # its blocking finding went to a reply run
    own_rework: str = ""  # why a reply run built its rework with no yes, which `explain` says
    review_findings: str = ""  # on a reply run, the whole text of each finding of the review it answers, as that review's own report is written over
    findings_told: str = ""  # whether the PR has the comment on those: `owed` once the run ends, then `up` or `gave up`, and `settled` once they hold no merge: features/late_findings.md
    findings_open: str = ""  # the text of those that still hold the run, as that comment was written
    pushed_commits: list[str] = field(default_factory=list)  # each commit a reply run pushed
    over_budget: bool = False  # stopped for what it has spent, until you answer
    spend_stopped: bool = False  # it has had its one stop for spend, at twice the budget, so your go holds for good
    spent_to: float = 0.0  # when its spend was last logged, so no minute counts twice
    budget_told: bool = False  # you've had the 80% notice
    budget_spent_told: bool = False  # you've had the notice at the budget
    resumes_at: float = 0.0  # set while a step the usage limit cut off waits for the reset
    limit_cut: dict[str, Any] = field(default_factory=dict)  # that cut-off: its window and figure, to tell an early reset by. `wake` and `replace` mark a restart it owes
    signed: str = ""  # the sign-off last commented on the work item, so it isn't commented twice
    github_until: float = 0.0  # set while a step waits for GitHub's hourly limit: features/github_limit.md
    data_wait: str = ""  # the `WAITS:` line of a check after the merge that said `LATER`: what it waits for, then `|` and how far it is
    measure_ready: bool = False  # the data of each measure step is in, so no look is due: features/release_steps.md
    gate_read: dict[str, Any] = field(default_factory=dict)  # the strictest reading of the steps and the risk of a gate after the merge, for `gate_no`: features/release_steps.md
    unlinked: str = ""  # a part of a split whose issue exists and whose links aren't made yet
    head_owed: str = ""  # the PR's head at a retry the limit held, until it's carried out
    ci_owed: bool = False  # a push is out and its ci command waits for that limit
    cut_step: str = ""  # the step that has had its one retry after a cut-off
    cut_report: str = ""  # the step whose last turn was cut off with its report begun, until it starts again
    adr_note: str = ""  # what the builder is told once workshop has committed the agreed glossary and ADRs, which it does once
    pane_mark: str = ""  # a fingerprint of the agent's pane and branch head, last read while herdr said it was working
    moved_at: float = 0.0  # when that fingerprint last changed, or the agent was last told to carry on
    agent_seen: str = ""  # the status herdr last gave the step's agent
    seen_since: float = 0.0  # when it first gave it, or a blocked pane last moved
    deadline_from: float = 0.0  # when the step was first prompted, less any usage limit's wait and any wait in line. Twice its time limit after, it stops
    line_seen: float = 0.0  # the time up to which its waits in line for a full suite are taken off that deadline
    step_began: list[Any] = field(default_factory=list)  # the step last prompted and when it first was, kept over a stop, as its report says how long it waited for cores since
    soft_spent: float = 0.0  # seconds its agent has worked on the step, which the soft limit counts
    soft_seen: float = 0.0  # when the last look found its agent working on the step, or 0
    soft_told: bool = False  # its agent has been told it passed the soft limit
    send_backs: dict[str, int] = field(default_factory=dict)  # by sending step, its send-backs in this attempt, which a retry keeps
    note: dict[str, Any] = field(default_factory=dict)  # the design note the builder owes: features/design_note.md
    noted: dict[str, Any] = field(default_factory=dict)  # the latest design note written, for `explain`
    big_diff: dict[str, Any] = field(default_factory=dict)  # what the last build counted over the size target: features/big_diff.md
    guidance: list[dict[str, Any]] = field(default_factory=list)  # each note you left while it ran, and who has read it: features/note.md
    old_reports: list[int] = field(default_factory=list)  # the write times of files set aside at a restart
    premises: dict[str, list[dict[str, str]]] = field(default_factory=dict)  # by fixing step, each finished fix not yet passed: the step that sent it and what it believed was wrong
    diagnosis: dict[str, str] = field(default_factory=dict)  # by fixing step, its one forced diagnostic: asked, then passed
    premise_base: list[str] = field(default_factory=list)  # the [head, tree] a diagnostic started on, which it mustn't change
    premise_round: list[str] = field(default_factory=list)  # the [prompt, sender] of the fix that diagnostic holds back, so it's asked again however the step restarts
    ruled: dict[str, int] = field(default_factory=dict)  # tries each retry rule has had, by step id and rule
    restarted: list[str] = field(default_factory=list)  # the [step, rule, stop] of a rule's restart, until its step has started again
    prompted_with: list[str] = field(default_factory=list)  # the last agent prompt's own prompt name, sender and earlier report, for a rule's restart
    watch_until: float = 0.0  # CI is watched at least until then, once a rule gave it longer
    stale_head: str = ""  # the commit pushed, while GitHub still gives an older head of the PR
    scanned: str = ""  # what the scanners found this round, held here as an agent can write in the run folder
    rerun_red: str = ""  # the head whose failed Actions checks the ci step is to rerun, as an agent asked
    reran: dict[str, list[str]] = field(default_factory=dict)  # by head, the checks workshop's rules have rerun on it
    refused: dict[str, dict[str, str]] = field(default_factory=dict)  # by head, each check whose rerun was refused, and why
    reran_runs: dict[str, dict[str, str]] = field(default_factory=dict)  # by head, each run or build a rule asked to rerun, as its link up to the number. Holds why one was refused, else nothing
    left_red: dict[str, list[str]] = field(default_factory=dict)  # by the head `ci` passed on with failed checks, a line for each
    red_base: dict[str, Any] = field(default_factory=dict)  # the logs `ci` has read and, with a `head`, its wait for the base: features/red_base.md
    left_alone: list[str] = field(default_factory=list)  # proposals you approved that weren't done, and why. A later failure overwrites reason
    agreed: list[str] = field(default_factory=list)  # the standing decisions you've said yes to, added or removed, which are all a sweep may write
    bug: bool = False  # the tracker or the task list says so, and it stays so, so the builder can't call its bug a task
    files_planned: list[str] = field(default_factory=list)  # the `FILES:` line of the last tasks report, which replaces a design talk's list once the plan stands
    plan_clash: dict[str, Any] = field(default_factory=dict)  # the plans its planner was shown, and each clash with one, open or settled: features/plan_clash.md
    fresh_read: dict[str, Any] = field(default_factory=dict)  # its send-backs over its whole life and its one read: features/fresh_read.md
    files_at: float = 0.0  # when its first tasks step ended, which orders two runs that wait on a file they share
    files_due: bool = False  # its tasks step ended with no talk list, and it has yet to pass its check of shared files
    replan: bool = False  # restarted or rethought, and its tasks step has yet to end
    waits_on: str = ""  # the run a file hold waits for, read through `on_hold`
    held_since: float = 0.0  # when this file hold began, kept while the run it waits on changes
    files_passed: list[str] = field(default_factory=list)  # the runs a `override` let this plan go ahead of
    waived: list[str] = field(default_factory=list)  # the runs a `override` let this one go ahead of
    underway: int = -1  # the step that has started, which a priority run never stops
    no_visible_part: bool = False  # the task list says `Visible in the app: no`, so the evidence step may show nothing
    proof_tree: str = ""  # the worktree's files as the proof found them
    proof_base: str = ""  # the base's files with the regression test laid over them
    proof_test: str = ""  # the test both runs are of, so a report rewritten between them can't swap it
    proof_laid: bool = False  # the worktree may hold proof_base, so nothing else may read or commit it until it's put back
    hidden_entries: list[dict[str, Any]] = field(default_factory=list)  # the hidden tests' manifest as the proof began, so a change between its runs can't swap one
    hidden_laid: list[str] = field(default_factory=list)  # every file a proof has copied a hidden test to, so it never writes over anyone else's
    breaks: dict[str, Any] = field(default_factory=dict)  # of the script that breaks the changed lines: features/breaks.md
    hidden_notes: list[str] = field(default_factory=list)  # what about the hidden tests you're told under Needs you
    folder: str = field(default="", compare=False)  # where its files are, which the store sets on each load and save
    flagged_tests: list[str] = field(default_factory=list)  # the last proof's weakened test lines, as `path: line`
    waved_tests: list[str] = field(default_factory=list)  # those you passed, so a later proof lets them by
    hidden_red: list[dict[str, str]] = field(default_factory=list)  # the done lines, not passed yet, whose hidden test failed in the last proof
    passed_lines: list[dict[str, str]] = field(default_factory=list)  # those passed by hand, with the note and who `by`, so their hidden test's failure sends nothing back
    hidden_failed_before: list[str] = field(default_factory=list)  # the done lines red in the last proof that ran hidden tests: features/hidden_check.md
    hidden_passed_before: list[dict[str, str]] = field(default_factory=list)  # those whose hidden test passed in an earlier proof, each with its test's `key`
    hidden_rewrites: list[str] = field(default_factory=list)  # the done lines whose test workshop has had written again, once each
    hidden_rewriting: list[str] = field(default_factory=list)  # those the writer has yet to hand back
    hidden_owed: bool = False  # the proof that sent them back had other faults too, which still go to the builder

    def __post_init__(self, stands: str, end_word: str) -> None:
        if stands:
            self._stand(stands)
        if end_word:  # over a saved `left_as`
            self._leave(end_word)
        self.fill_outcome(end_word)
        self.settle_code()

    def fill_outcome(self, word: str = "") -> None:
        """An ended run with no outcome gets it from the older fields, as it loads and as it's saved."""
        if not self.outcome:
            ending = self._ending(word or self._said())
            if ending[0]:
                self.outcome, self.outcome_text = ending
        if self.outcome and self.left_as:
            self._leave(self.left_as)  # drops a `left_as` that the outcome says on its own

    def _ending(self, word: str) -> tuple[str, str]:
        """The outcome and its text, worked out from the word it ends with and the older fields. Both are empty for a run that hasn't ended."""
        if word == "dropped":
            return "dropped", self.reason or "No reason was given."
        if self.stands == "finished" and (self.replied or self.posted and self.posted == self.reviewed):  # it stays so once the PR lands
            return "reviewed", "Its replies went out." if self.replied else "Its review went out."
        if self.preparing and word:
            return "analysed", f"The talk ended, with its work item {word}."
        if word == "merged" and self.deployed == "prod":
            return "released", "Its PR merged and reached prod."
        return ENDINGS.get(word, ("", "")) if word != "done" or self.analysing else ("", "")

    def conclude(self, word: str = "", text: str = "") -> dict[str, str]:
        """The one way a run ends. Without `word`, it ends only if what went out ended it. The first outcome stands. Returns what the event that ends the run carries."""
        if word:
            self.stands = "finished"
            self._leave(word)
        if self.outcome:
            return {}
        self.outcome, said = self._ending(self._said())
        if word and not self.outcome:
            raise ValueError(f"{word} ends no run like {self.repo}/{self.key}")
        self.outcome_text = self.outcome and (text or said)
        self.fill_outcome()
        return {"outcome": self.outcome} if self.outcome else {}

    def settle_code(self) -> None:
        """As it loads and as it's saved, a stopped run has a code from the list, and one that goes on with no hold has none."""
        code = self.reason_code if listed(self.reason_code) else ""
        if self.stands in ("stop", "wait"):
            code = code or UNKNOWN
        elif not (self.held if self.stands == "working" else self.hold_reason) and not self.on_hold:
            code = ""
        self.reason_code = code
        if self.stands not in ("stop", "wait") or not listed_word(self.reason_word):
            self.reason_word = ""
        if code != ON_HOLD:
            self.code_before_hold = ""
        if self.state != "finished":
            self.state = "held" if self.is_held else "working"

    def _stands(self) -> str:
        """`stop` or `wait` where the run is stopped, `finished`, or else `working`. A run held by a limit or a talk is `working` here, and `is_held` tells it apart."""
        return self.held_as or ("finished" if self.state == "finished" else "working")

    def _stand(self, word: str) -> None:
        self.held_as = word if word in STOPS else ""
        self.state = "held" if self.held_as else word

    @property
    def is_held(self) -> bool:
        """Whether anything keeps it from moving: a stop, a limit, a wait on shared files or your turn in a talk."""
        return self.state != "finished" and bool(self.held_as or self.reason_code or self.your_turn)

    def stopped_by(self, code: str, word: str = "") -> None:
        """The code and word of a new stop. Under `workshop hold` the code is kept for when the hold ends."""
        self.reason_word = checked_word(word, checked(code))
        if self.hold_reason:
            self.reason_code, self.code_before_hold = ON_HOLD, checked(code)
        else:
            self.reason_code, self.code_before_hold = checked(code), ""

    def hold_back(self, held: str, code: str = "") -> None:
        """The one way a limit or a plan clash holds a run that goes on by itself. Empty ends the hold."""
        if held:
            self.reason_code, self.reason_word = checked(code), ""
        elif self.stands == "working":  # a stop's own code outlasts the end of a wait
            self.reason_code, self.reason_word = "", ""
        self.held = held

    def reopen(self) -> None:
        """An ended run is set going again."""
        self.left_as, self.outcome, self.outcome_text = "", "", ""

    @property
    def how(self) -> str:
        """The word for how it ended or where it was left, with `released` read as `merged`. `over` says whether it counts yet."""
        return self.left_as or SAID.get(self.outcome, "")

    @property
    def over(self) -> bool:
        """Nothing is left to follow, as with a green fix. A sent review or reply waits for its PR, and an open talk for its end."""
        if not self.left_as and self.outcome == "reviewed" and self.on_a_pr and not self.independent:
            return False
        if self.preparing and not self.outcome and self.stands != "finished":
            return False
        return bool(self.how)

    def _said(self) -> str:
        return self.how if self.over else ""

    def _leave(self, word: str) -> None:
        self.left_as = ""
        if word != self._said():  # the outcome doesn't say it on its own
            self.left_as = word

    def saved(self) -> dict[str, Any]:
        """What its file holds: each field, and `end_word` where the file has it."""
        found = asdict(self) | {"end_word": self._said()}
        return {name: found[name] for name in self.__dataclass_fields__ if name in found}

    @property
    def current(self) -> dict[str, Any] | None:
        steps = self.pipeline["steps"]
        return steps[self.step] if self.step < (self.until or len(steps)) else None

    @property
    def label(self) -> str:
        """A finished run is still with people until its PR lands."""
        if self.deployed == "prod" and self.how == "merged":
            return "in prod"
        finished = "replied" if self.replied else "drafted" if self.with_you else "done" if self.replying else "posted" if self.on_a_pr else "in review"
        return self._said() or self.deployed or (finished if self.stands == "finished" else "held" if self.is_held else "working")

    @property
    def on_a_pr(self) -> bool:
        """Started from a PR, so its source is that PR and it delivers nothing."""
        return self.reviewing or self.replying or self.fixing

    @property
    def with_you(self) -> bool:
        """Done, and waiting in hunk: a review or reply until you send it, a delivery until your review lets it go."""
        if self.stands != "finished" or self.over:
            return False
        if self.on_a_pr:
            return self.findings_told == "gave up" or not self.replied and not (self.posted and self.posted == self.reviewed) and not self._nothing_to_send()
        return bool(self.pr) and not self.opened and not self.deployed

    @property
    def owes_replies(self) -> bool:
        """A reply still being made, or waiting on your go or its comment on the PR."""
        return self.replying and (self.owes_comment or not self.replied and (self.stands != "finished" or self.with_you))

    @property
    def owes_comment(self) -> bool:
        """What a second AI review found isn't on the PR yet: features/late_findings.md."""
        return self.findings_told in ("owed", "gave up")

    def _nothing_to_send(self) -> bool:
        """Whether a finished reply run has nothing for your go to settle."""
        if not self.replying or self.review_findings and self.findings_told != "settled" or self.left_drafts or self.left_unpushed or self.push_waits or not self.folder:
            return False
        return not self.holds_drafts

    @property
    def draft(self) -> str:
        """The PR text in its folder, or blank where there's none that can be sent."""
        from .engine_base import PR_BODY  # here, as engine_base imports this module

        try:
            text = read_agent_file(Path(self.folder) / PR_BODY) or ""
        except (OSError, ValueError):
            return ""
        return text if text.strip() else ""

    @property
    def no_replies(self) -> bool:
        """Whether its list of replies is there and empty."""
        try:
            return json.loads(read_agent_file(Path(self.folder) / "replies.json") or "null") == []
        except (OSError, ValueError, RecursionError):
            return False

    @property
    def holds_drafts(self) -> bool:
        """Whether its folder holds an answer or PR text, or can't say."""
        from .engine_base import PR_BODY  # here, as engine_base imports this module

        try:
            return not self.no_replies or read_agent_file(Path(self.folder) / PR_BODY) is not None
        except Exception:  # whatever stops the read, as one run must not stop the board or the tick
            return True

    @property
    def ends_on_merge(self) -> bool:
        """A second AI review that is still live, which a merge of its PR ends."""
        return self.independent and not self.check_of and self.stands != "finished" and not self.found_late

    @property
    def analysing(self) -> bool:
        """A work item labelled analysis, which ends in a report on the work item, not a PR."""
        return self.pipeline.get("name") == "analysis"

    @property
    def work_item(self) -> str:
        """The key of the work item the run is about. A planning run holds it behind `prep-`, which a work item's own key can start with too."""
        return self.key.removeprefix("prep-") if self.preparing else self.key

    @property
    def solo(self) -> bool:
        """Only its step agents do anything here, so one of them has the workspace to itself."""
        return self.reviewing or self.preparing or bool(self.sweeping)

    @property
    def operating(self) -> bool:
        """Past the merge, or looking after what's live. What comes of it starts as new work items."""
        return bool(self.sweeping or self.deployed or self.merged_by or self.how == "merged")

    @property
    def unread_note(self) -> bool:
        """Whether a note still waits for a build step."""
        return any(not one["read"] for one in self.guidance)

    @property
    def on_hold(self) -> bool:
        """Whether a file hold has this run waiting at this moment."""
        return bool(self.stands == "working" and self.waits_on and self.wake_at)

    @property
    def takes_word(self) -> bool:
        """Whether a comment on the work item can still act on it: stopped, in a timed wait, or with a queued answer."""
        return self.stands in ("stop", "wait") or self.stands == "working" and bool(self.wake_at or self.queued_at)

    @property
    def waits_for_data(self) -> bool:
        """A merged run between two looks at its checks: docs/reference/board.md, What waits but not for you."""
        step = self.current
        looked = bool(step) and (step["id"] == "measure" or step["id"] == "after-merge" and self.last == [step["id"], "LATER"])
        return looked and self.stands == "working" and not (self.phase or self.queued_at or self.on_hold)

    @property
    def gate_no(self) -> str:
        """Why the Principal can't settle the gate this run is at, or nothing where it can. Worked out here alone, from the run as it stands: features/release_steps.md."""
        step, read = self.current or {}, self.gate_read
        if self.stands != "wait":
            return "it waits at no gate"
        if self.hold_reason:
            return f"it is on hold: {self.hold_reason}"
        if self.on_data:
            return "the person said it waits on data"
        if step and self.last == [step["id"], "REJECTED"]:
            return "the person said no at this gate"
        if step.get("trouble"):
            return step["trouble"]
        if not read or read["step"] != step.get("id"):
            return "it opened as a gate for the person"
        if read["unread"]:
            return read["unread"]
        if read["by_you"]:
            return "a step of it starts `By you:`"
        if read["high"]:
            return f"its risk is high: {read['high']}"
        if read["risk"] not in ("low", "medium"):
            return "workshop read it with no risk label"
        return "its risk has risen to medium" if (read["opened"], read["risk"]) == ("low", "medium") else ""

    @property
    def for_principal(self) -> bool:
        """At a gate the Principal can settle, so it waits on nothing of yours."""
        return not self.gate_no

    @property
    def waits_for_prod(self) -> bool:
        """Its tries in preprod are used, so no agent starts until the merge is in prod."""
        return self.waits_for_data and self.deployed == "preprod" and self.loops.get("after-merge", 0) >= self.current["then"]["LATER"]["max"]

    def data_facts(self) -> dict[str, Any]:
        """What a run that waits for data waits for, how far it is and when workshop looks next. Empty for any other run."""
        if not self.waits_for_data:
            return {"waiting_for": "", "progress": "", "next_look": 0.0}
        if self.measure_ready:
            return {"waiting_for": "the figure", "progress": "", "next_look": 0.0}
        what, _, far = ("prod", "", "") if self.waits_for_prod else self.data_wait.partition("|")
        return {"waiting_for": what.strip() or "its check after the merge", "progress": far.strip(), "next_look": self.wake_at}

    def end_hold(self) -> None:
        self.waits_on, self.held_since = "", 0.0

    @property
    def waits_for_base(self) -> bool:
        """Its failed tests fail on the base too, so `ci` waits for that to be green."""
        return self.stands == "working" and "head" in self.red_base

    def end_base_wait(self) -> None:
        if "head" in self.red_base:
            self.hold_back("")
            self.held_since = 0.0
        self.red_base = {}

    def set_command(self, pid: int = 0, started: str = "") -> None:
        """Saves the command now running, or none. Both are set as one, so no start time outlives its number."""
        self.command_pid, self.command_started = pid, started

    def index_of(self, step_id: str) -> int:
        return [s["id"] for s in self.pipeline["steps"]].index(step_id)

    @property
    def opens_early(self) -> bool:
        """Its PR opens before its reviews."""
        return not self.on_a_pr and reviewed_at(self.pipeline.get("steps", [])) >= 0

    @property
    def pr_settled(self) -> bool:
        """It has a PR whose reviews have been over once, so other runs no longer wait for it."""
        return bool(self.pr) and bool(self.text_up or not self.opens_early)

    def ci_beside(self, step: dict[str, Any]) -> dict[str, Any] | None:
        """The `ci` step whose checks run beside this review, where both send work back to one step."""
        steps = self.pipeline["steps"]
        if not (self.pr and self.opens_early) or step["id"] not in ("ai-review", "security") or moves_branch(step):
            return None
        ci = next((one for one in steps if one["kind"] == "ci" and not moves_branch(one)), None)
        backs = [one.get("then", {}).get(verdict, {}).get("goto") for one, verdict in ((step, "CHANGES_NEEDED"), (ci or {}, "FAILED"))]
        return ci if backs[0] and backs[0] == backs[1] else None

    def reviewers(self) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """The two reviewers this run sends back as one, where it does."""
        return read_together(self.pipeline["steps"]) if self.together and not self.on_a_pr else None

    def paired(self, step: dict[str, Any]) -> bool:
        """A step workshop adds is never one of the two, though it may share an `id`."""
        return not moves_branch(step) and any(step["id"] == one["id"] for one in self.reviewers() or ())

    def on_conflict(self, step_id: str) -> bool:
        """Whether this step is an agent that writes while the run is on a conflict, however it got into the pipeline."""
        return (step_id == "restack" or bool(self.base_tip)) and any(s["id"] == step_id and s["kind"] == "agent" and not s.get("read_only") for s in self.pipeline["steps"])

    def read_state(self, step: dict[str, Any], said: str = "") -> str:
        """`due`, `pending` or `current`, from the record alone. `said` is a verdict `step` hasn't given yet."""
        tree, verdict = ("", said) if said else self.reads.get(step["id"], ["", ""])
        if not verdict or not (tree or said):  # never read, and git takes no empty tree
            return "due"
        return "pending" if verdict in step.get("then", {}) else "current"

    def after_reviews(self, states: list[tuple[dict[str, Any], str]], said: tuple[str, str] = ("", "")) -> tuple[str, list[dict[str, Any]]]:
        """`read`, `stop`, `back` or `on`, and the reviewers it's for. `said` is a step and a verdict to ask about. Changes nothing."""
        due, pending, behind = ([one for one, state in states if state == wanted] for wanted in ("due", "pending", "behind"))
        stops = []
        for one in pending:
            rule = one["then"][said[1] if one["id"] == said[0] else self.reads[one["id"]][1]]
            if "stop" in rule or self.loops.get(one["id"], 0) >= rule.get("max", 0):
                stops.append(one)
        # A reviewer left out of a round reads before a stop, or once nothing is left to send back.
        if reads := due or (behind if stops or not pending else []):
            return "read", [one for one in reads if one == self.current] or reads  # as after `send-to security`
        if stops:
            return "stop", stops[:1]
        return ("back", pending) if pending else ("on", [])

    def leaves_out(self, step: dict[str, Any]) -> bool:
        """Whether the run skips this step before a conflict fix is pushed. `ci` checks the fix first."""
        return bool(self.base_tip and self.reviewers()) and (step["id"] == "pr-text" or step["kind"] == "draft_pr" or self.fix_read and bool(step.get("clash")))

    def sent_to(self, at: int) -> None:
        """Stops skipping the steps of a conflict fix, where the run is sent to one."""
        if self.pipeline["steps"][at].get("clash"):
            self.fix_read = False

    def sent_by(self, step_id: str) -> list[str]:
        """Every step that sent work back with `step_id`, which is first."""
        return self.senders if step_id and self.senders[:1] == [step_id] else [step_id] if step_id else []

    def kept(self) -> list[str]:
        """The steps that have run: `ran`, or for a run saved before it was kept, the steps before this one and up to the furthest that sent one back."""
        if self.ran:
            return self.ran
        ids = [s["id"] for s in self.pipeline["steps"]]
        return ids[: max([self.step, *(ids.index(k) + 1 for k, n in self.loops.items() if k in ids and n > 0)])]

    def ended(self, step: str, result: str) -> None:
        """A step's end, wherever the engine takes it: a verdict, a pass by hand, a rejection or a settled decision. For where.md."""
        self.last = [step, result]
        self.ran = self.kept()
        if step not in self.ran:
            self.ran.append(step)
        if self.reworking and self.reworking[1] == step:
            self.reworking = []


Run.stands = property(Run._stands, Run._stand)  # here, or the dataclass takes the property for the default
RUN_FIELDS = ("repo", "key", "label", "state", "held_as", "reason", "held", "pr", "left_as", "branch", "worktree", "begun", "hold_reason", "unread_note", "outcome", "outcome_text", "your_turn")


def run_fields(run: Run) -> dict[str, Any]:
    """The one shape of a run that status, needs-you and explain print as JSON, so a session reads each the same way. A field that goes or gets a new name is in docs/reference/commands.md, JSON output."""
    return {f: getattr(run, f) for f in RUN_FIELDS[:-1]} | {"step": run.current["id"] if run.current else "", "your_turn": run.your_turn, "waits_on": run.waits_on if run.on_hold else "", "held_since": run.held_since if run.on_hold or run.waits_for_base else 0.0} | run.data_facts()


TOP = "top.json"  # {"item": "repo/key"}, the top item


def item_runs(runs: list[Run], name: str, key: str) -> tuple[Run | None, list[Run]]:
    """The own run of the work item `name/key`, and the live ones that help it: a check of it, or one on its PR. `workshop focus` and the pool of cores both count these."""
    from .engine_base import same_pr  # here, as engine_base imports this file

    own =next((run for k in (key, f"prep-{key}") for run in runs if (run.repo, run.key) == (name, k)), None)
    if not own:
        return None, []
    return own, [r for r in runs if r.repo == name and r is not own and not r.over and (r.check_of == key or r.on_a_pr and same_pr(r.pr, own.pr))]


def copies() -> Path:
    """Where `workshop test-copy` makes the test copies of agents."""
    return Path("~/.herdr/worktrees/test-copies").expanduser()


def note_of(copy: Path) -> Path:
    """The file beside a test copy that says whose it is."""
    return copy.with_name(f"{copy.name}.json")


class UnknownFormat(ToolError):
    """A run file whose format number isn't one this version knows."""


def check_format(saved: Any, path: Path) -> None:
    found = saved.get("format", 1 if "key" in saved else FORMAT) if isinstance(saved, dict) else FORMAT  # any other file is of the wrong shape, not old
    if type(found) is int and 0 < found < FORMAT:
        raise UnknownFormat(old_names.way_out([f"{path}: it has the old format {found}"]))
    if type(found) is not int or found != FORMAT:
        raise UnknownFormat(f"{path} has run format {found!r}, which this workshop doesn't know. Run `workshop update`.")


def report_name(step: dict[str, Any]) -> str:
    return step.get("output", f"{step['id']}.md")


def _under_way(run: Run) -> str:
    """The name of the exit code file of the command now running, or nothing."""
    if not run.command_pid or not run.current:
        return ""
    if run.phase.startswith("proof-"):
        return f"{run.phase}.exit"
    if run.phase != "prompted" or run.current["kind"] != "command":
        return ""
    return f"{Path(report_name(run.current)).stem}.{'preflight' if run.preflighting else 'exit'}"


class Unreadable(ToolError, ValueError):
    """A run file that can't be read, so nothing is known of its run: docs/reference/run-files.md, "A run file that can't be read"."""

    def __init__(self, path: Path, why: object) -> None:
        self.path, self.why = path, str(why)
        super().__init__(f"{path} can't be read: {self.why}. Run `workshop doctor`.")


class Waits(ToolError):
    """An act across runs, refused for the reason `Store.across_held` gives."""


OLDER = {"end_word": str | None, "reason_code": Any, "reason_word": Any, "your_reviewed": Any, "edit_write": Any, "passed": dict[str, Any]}  # fields an older file can hold with another type, which `Run` copes with
KINDS: dict[str, Any] = {f.name: f.type for f in fields(Run)} | OLDER  # what a run file may hold, by field


def fits(value: Any, kind: Any) -> bool:
    """Whether a value read from JSON fits the type of a field of `Run`. A whole number fits a float."""
    if kind is Any:
        return True
    origin, args = get_origin(kind) or kind, get_args(kind)
    if origin is UnionType:
        return any(fits(value, one) for one in args)
    if type(value) is int and origin is float:
        return True
    if type(value) is not origin:
        return False
    inner = value.values() if origin is dict else value if origin is list else ()
    return not args or all(fits(one, args[-1]) for one in inner)


def run_from(text: str, path: Path) -> Run:
    """Run files outlive the code that wrote them, so a field that's gone is ignored rather than a board that won't open."""
    try:
        saved = json.loads(text)
        if not isinstance(saved, dict):
            raise ValueError("it holds no JSON object")
        check_format(saved, path)
        known = {name: value for name, value in saved.items() if name in KINDS}
        if wrong := [f"`{name}`" for name, value in known.items() if not fits(value, KINDS[name])]:
            raise ValueError(f"the wrong type in {', '.join(wrong)}")
        pickle.dumps(known)  # JSON reads deeper than a run can be copied
        return Run(**known)
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as failed:
        raise Unreadable(path, failed) from failed


def read_run(path: Path) -> Run:
    """The one rule on which run files can't be read, for `Store` and the doctor. A file that has gone raises FileNotFoundError."""
    try:
        run = run_from(path.read_text(encoding="utf-8"), path)
    except (Unreadable, FileNotFoundError):
        raise
    except (OSError, UnicodeDecodeError) as failed:
        raise Unreadable(path, failed) from failed
    run.folder = str(path.with_suffix(""))
    return run


def utc(at: float | None = None) -> str:
    """A time as every log writes it, of now where no seconds since the epoch are given."""
    return (datetime.now(UTC) if at is None else datetime.fromtimestamp(at, UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")


def now() -> str:
    """The time, as every log writes it."""
    return utc()


def stamp(at: str) -> float:
    """Seconds since the epoch, from a time as logs and GitHub and Jira write it."""
    return datetime.fromisoformat(at).timestamp()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    found = []
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        try:
            found.append(json.loads(line))
        except json.JSONDecodeError:
            continue  # a reader can catch a line still being written
    return found


def by_run(events: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Each run's events, in the order given."""
    found: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for event in events:
        if isinstance(event, dict) and "repo" in event and "key" in event:
            found.setdefault((event["repo"], event["key"]), []).append(event)
    return found


class Log:
    """A jsonl log read once, then only what was appended. A shorter, replaced or rewritten file is read again whole. A line still being written waits for its end. A list or index once given out never changes: docs/reference/board.md."""

    HEAD = 64  # bytes of the start kept to tell a rewrite that kept its size

    def __init__(self, path: Path) -> None:
        self.path = path
        self.reading = threading.RLock()  # the board reads in a thread beside its keys
        self.restarts = 0  # how often it has started over, so a caller can tell that from a log that grew
        self.reset()

    def reset(self) -> None:
        self.offset, self.file, self.head = 0, None, b""
        self.restarts += 1
        self.events: list[dict[str, Any]] = []
        self.by_run: dict[tuple[str, str], list[dict[str, Any]]] = {}

    def read(self) -> list[dict[str, Any]]:
        with self.reading:
            return self._read()

    def _read(self) -> list[dict[str, Any]]:
        try:
            with self.path.open("rb") as log:
                info = os.fstat(log.fileno())
                head = log.read(self.HEAD)
                if (info.st_ino, info.st_dev) != self.file or info.st_size < self.offset or not head.startswith(self.head):
                    self.reset()
                    self.file = (info.st_ino, info.st_dev)
                log.seek(self.offset)
                data = log.read()
        except FileNotFoundError:
            self.reset()
            return self.events
        base, start = self.offset, 0
        added = []
        while start < len(data):
            end = data.find(b"\n", start)
            line = data[start : end if end >= 0 else len(data)]
            try:
                event = json.loads(line) if line.strip() else None
            except ValueError:
                if end < 0:
                    break  # a line still being written is read again once it ends
                event = None  # a complete line that isn't JSON is skipped, as read_jsonl does
            if event is not None:
                added.append(event)
            start = end + 1 if end >= 0 else len(data)
        if added:
            self.events = self.events + added
            self.by_run = self.by_run | {run: self.by_run.get(run, []) + more for run, more in by_run(added).items()}
        self.offset = base + start
        if base < self.HEAD:
            self.head = (self.head + data[:start])[: self.HEAD]
        return self.events


def write_whole(path: Path, text: str) -> int:
    """Gives the time of the file it wrote, as a look at the path can find a later write."""
    # Renamed into place, so a crash or a reader never sees half a file.
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(text)
        out.flush()
        written = os.fstat(fd).st_mtime_ns
    os.replace(tmp, path)
    return written


def write_json(path: Path, data: dict[str, Any]) -> int:
    return write_whole(path, json.dumps(data, indent=2))


Mark = tuple[int, int, int]  # the change time, size and file number of a run file


def _current(kept: dict[str, tuple[Mark, Any]], path: str, info: os.stat_result, read: Callable[[Path], Any]) -> tuple[Mark, Any]:
    """What `kept` has for a run file, read again once the file has changed. `info` is from before the read, so a save in between is read next time."""
    mark = (info.st_mtime_ns, info.st_size, info.st_ino)
    found = kept.get(path)
    return found if found and found[0] == mark else (mark, read(Path(path)))


class Store:
    def __init__(self, root: Path, make: bool = True) -> None:
        """With `make` off it leaves a missing folder missing, for the doctor, which writes nothing."""
        self.root, self.moved, self.make = root, False, make
        self.kept: dict[str, tuple[Mark, bytes]] = {}  # each run as last parsed
        self.uncopied: dict[str, str] = {}  # why, for each run whose records didn't copy
        self.reading = threading.RLock()  # for `kept`, as two threads can read one store
        self.left_out: list[Path] = []  # the run files the last `all` couldn't read
        self.log = Log(root / "events.jsonl")
        self.clean: Callable[[str, dict[str, Any]], dict[str, Any]] = lambda worktree, fields: fields  # the engine sets it
        if make and not next(old_names.unmoved(root, FORMAT), ""):
            (root / "runs").mkdir(parents=True, exist_ok=True)

    def check_moved(self) -> None:
        """Raises where the saved files are in an older format, so nothing is written among them. It looks until they are not: docs/reference/run-files.md."""
        if not self.moved and (old := list(old_names.unmoved(self.root, FORMAT))):
            raise UnknownFormat(old_names.way_out(old))
        self.moved = True

    def path(self, repo: str, key: str) -> Path:
        return self.root / "runs" / f"{repo}--{key}.json"

    def folder(self, run: Run) -> Path:
        """Where `files` are, made or not."""
        return self.root / "runs" / f"{run.repo}--{run.key}"

    def files(self, run: Run) -> Path:
        """The work item, reports and notes: the plugin's, so they outlive the worktree."""
        path = self.folder(run)
        path.mkdir(exist_ok=True)
        return path

    def records(self, run: Run) -> Path:
        """The folder of the files workshop decides from, which agents only read."""
        return self.root / record_files.FOLDER / f"{run.repo}--{run.key}"

    def record(self, run: Run, name: str) -> Path:
        """Where one of those files is."""
        return self.records(run) / name

    def file(self, run: Run, name: str) -> Path:
        """A file of the run by its name, a record or not."""
        return self.record(run, name) if record_files.is_record(name) else self.files(run) / name

    def parts(self, repo: str, key: str) -> list[str]:
        """The work items split off from this one at its sign-off, from the log, as agents can write the run's folder."""
        logged = [e for e in self.history() if e["type"] in ("part_filed", "split") and e["repo"] == repo and e["key"] == f"prep-{key}"]
        return list(dict.fromkeys(part for e in logged for part in (e["parts"] if e["type"] == "split" else [e["part"]])))

    def dropped(self, repo: str, key: str) -> list[str]:
        """The filed parts left out of the design at the last sign-off, from the log as `parts` is."""
        return next((e["dropped"] for e in reversed(self.history()) if e["type"] == "signed_off" and "dropped" in e and e["repo"] == repo and e["key"] == f"prep-{key}"), [])

    def exists(self, repo: str, key: str) -> bool:
        return self.path(repo, key).exists()

    def save(self, run: Run) -> None:
        self.check_moved()
        path = self.path(run.repo, run.key)
        with contextlib.suppress(FileNotFoundError):  # a file this can't read, or in a format it doesn't know, is never replaced
            _current(self.kept, str(path), path.stat(), read_run)  # parsed only where it changed since this store read it
        run.folder = str(path.with_suffix(""))
        run.fill_outcome()
        run.settle_code()
        if (why := self.uncopied.get(str(path))) and run.stands != "stop" and not run.over:
            raise ToolError(why)  # it can't go on without its records; a drop still can
        if self.make and not path.exists():  # a new run, before its first agent, so nothing its folder gets is copied
            record_files.begin(self.records(run))
        with self.reading:  # or a read under way could keep the old file again
            write_json(path, {"format": FORMAT} | run.saved())
            self.kept.pop(str(path), None)  # the new file can have the mark of the old one
        if (run.over or run.merged_by) and (known := self.read(LABELS)).pop(f"{run.repo}/{run.key}", None):
            self.write(LABELS, known)

    def state_path(self, name: str) -> Path:
        return self.root / name

    def write(self, name: str, data: dict[str, Any]) -> int:
        self.check_moved()
        return write_json(self.state_path(name), data)

    def read(self, name: str) -> dict[str, Any]:
        path = self.state_path(name)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def load(self, repo: str, key: str) -> Run:
        path = self.path(repo, key)
        with self.reading:
            self.kept[str(path)] = found = _current(self.kept, str(path), path.stat(), self._packed)
            if str(path) in self.uncopied:
                del self.kept[str(path)]
        return pickle.loads(found[1])

    def peek(self, repo: str, key: str) -> Run | None:
        """The run, or None where it has no file or one that can't be read. Only for a look where None ends, drops and frees nothing."""
        with contextlib.suppress(FileNotFoundError, Unreadable):
            return self.load(repo, key)
        return None

    def every(self) -> list[Run]:
        """As `all`, for a guard on an agent, which can't go by only some runs: a file left out raises."""
        found = self.all()
        if self.left_out:  # also where it has been mended since, as `found` lacks its run
            raise Unreadable(self.left_out[0], "its run was left out")
        return found

    def missing(self) -> list[Path]:
        """The run files left out, looked at afresh."""
        self._packs()
        return self.left_out

    def across_held(self) -> str:
        """Why nothing across runs goes on, or nothing. Each act that starts, pushes, merges, restacks, replies or removes asks this, before it saves a mark."""
        left = self.missing()
        return f"{left[0]} can't be read, so nothing starts, merges, restacks or is removed for any run. Mend that file or put back a copy, then run `workshop doctor`" if left else ""

    def all(self, kept: dict[str, tuple[Mark, Run]] | None = None) -> list[Run]:
        """Each run is the caller's own copy. With `kept`, unchanged runs are the same objects as last time, which costs a caller that only reads them no copy."""
        if kept is not None:
            return self._changed(kept, self._run)
        return [pickle.loads(packed) for packed in self._packs()]

    def _packs(self) -> list[bytes]:
        if not (self.root / "runs").is_dir():  # the doctor's store makes no folder
            self.left_out = []
            return []
        with self.reading:
            return self._changed(self.kept, self._packed)

    def _changed(self, kept: dict[str, tuple[Mark, Any]], read: Callable[[Path], Any]) -> list[Any]:
        """What `read` gives for each run file, by name. `kept` holds it, so only a changed file is read again. One that can't be read goes in `left_out`, and is tried again each time."""
        found, left = {}, []
        with os.scandir(self.root / "runs") as files:
            for file in sorted((file for file in files if file.name.endswith(".json")), key=lambda file: file.name):
                try:
                    found[file.path] = _current(kept, file.path, file.stat(), read)
                except FileNotFoundError:
                    continue  # gone since the listing
                except (OSError, Unreadable):
                    left.append(Path(file.path))
        self.left_out = left
        kept.clear()
        kept.update((path, one) for path, one in found.items() if path not in self.uncopied)
        return [value for _, value in found.values()]

    def _packed(self, path: Path) -> bytes:
        return pickle.dumps(self._run(path))  # a copy from these costs less than a parse: docs/reference/run-files.md, What Store keeps

    def readable(self) -> list[Run]:
        """As `all`, but a run in a format this version doesn't know is left out too. Only for `workshop update`, which is the way out."""
        found = []
        for path in sorted((self.root / "runs").glob("*.json")):
            with contextlib.suppress(UnknownFormat, Unreadable, FileNotFoundError):
                found.append(self._run(path))
        return found

    def _run(self, path: Path) -> Run:
        run = read_run(path)
        self._copy_records(run)
        return run

    def _copy_records(self, run: Run) -> None:
        """At the first load of a run from before the records folder. A copy that fails stops this run alone, in memory, so a later load tries again."""
        folder, state = self.records(run), str(self.path(run.repo, run.key))
        if not self.make:
            return
        if record_files.ready(folder):
            self.uncopied.pop(state, None)  # another process can have copied them since
            return
        try:
            self.check_moved()
        except UnknownFormat:
            return  # move_state.py goes first
        try:
            record_files.copy(self.folder(run), folder, _under_way(run))
            self.uncopied.pop(state, None)
        except OSError as failed:
            why = f"Workshop can't copy the records of this run to {folder}: {failed}. The files in its run folder stay as they are. Fix that. Retry the run if it stays stopped."
            self.uncopied[state] = why
            if run.over:
                print(f"workshop: {run.repo}/{run.key}: {why}", file=sys.stderr)
            else:
                run.stands, run.reason, run.reason_code, run.reason_word = "stop", why, "broken", "records-uncopied"

    def uncopied_why(self, run: Run) -> str:
        """Why the old records of a run can't be copied, or nothing. A failed copy is tried again at the next load, so `run` stays as it was loaded."""
        state = str(self.path(run.repo, run.key))
        if state not in self.uncopied:
            self._copy_records(run)
        return self.uncopied.get(state, "")

    def goes_on(self, run: Run) -> bool:
        """Whether its file has it working, as a loaded run reads as stopped where its records didn't copy."""
        path = self.path(run.repo, run.key)
        return run_from(path.read_text(encoding="utf-8"), path).stands == "working"

    def stacked_on(self, run: Run) -> Iterator[Run]:
        """The runs below a stacked one, the nearest first, as far as their run files can be read."""
        seen: set[str] = set()
        while run.below and run.below not in seen and (below := self.peek(run.repo, run.below)):
            seen.add(run.below)
            run = below
            yield run

    def find(self, key: str) -> Run:
        """By key, or by repo/key, as the board names runs, when two repos share a key."""
        repo, _, bare = key.rpartition("/")
        found = [r for r in self.all() if r.key == bare and repo in ("", r.repo)]
        left = {f"{one}/{bare}": path for path in self.left_out for one, _, named in [path.stem.partition("--")] if named == bare and repo in ("", one)}
        refs = [*(f"{r.repo}/{r.key}" for r in found), *left]
        if not refs:
            raise KeyError(f"no run matches {key}")
        if len(refs) > 1:
            raise KeyError(f"{key} has a run in more than one repo, so say which: {', '.join(refs)}")
        return found[0] if found else self._run(left[refs[0]])

    def event(self, run: Run, kind: str, /, **fields: Any) -> None:
        if kind == "step" and fields.get("state") == "done":  # saved with the run, which every step end does next
            run.ended(fields["step"], fields.get("verdict") or "done")
        if kind == "step":
            fields |= run.arms.get(fields["step"], {})
            if run.on_conflict(fields["step"]):  # logged, as `_drop_clash_fix` takes the step out of the run
                fields["conflict"] = True
        elif kind in ("stop", "wait") and run.current and run.current["id"] in run.arms:
            fields["step"] = run.current["id"]  # so a stop counts against its arm
        self._log(run.worktree or run.tidied_from, run.repo, run.key, kind, fields)

    def note(self, repo: str, key: str, kind: str, /, **fields: Any) -> None:
        try:
            run = self.load(repo, key) if self.exists(repo, key) else None
            worktree = run.worktree or run.tidied_from if run else ""
        except (OSError, ValueError, TypeError, KeyError, UnknownFormat):
            worktree = ""  # a broken state file is itself what some notes report
        self._log(worktree, repo, key, kind, fields)

    def decided(self, worktree: str, repo: str, key: str, kind: str, /, **fields: Any) -> None:
        """A yes, no or pass, for the decision log alone. It goes in before the answer acts, and raises where it can't: features/audit.md."""
        from .features import audit  # here, as it imports this file

        self.check_moved()
        audit.append(self.root, {"at": now(), **logged_as(kind), "repo": repo, "key": key, **self._hidden(worktree, fields)})

    def _hidden(self, worktree: str, fields: dict[str, Any]) -> dict[str, Any]:
        from .features.hide_tokens import clean  # here, as in `scrubbed`

        return clean(self.clean(worktree, fields))  # a token of a known shape goes for every run, denial or not

    def _log(self, worktree: str, repo: str, key: str, kind: str, fields: dict[str, Any]) -> None:
        from .features import audit  # here, as it imports this file

        self.check_moved()
        fields = self._hidden(worktree, fields)
        check((made := logged_as(kind))["type"], made | fields)  # before the file is opened, so a refused event writes nothing
        line = {"at": now(), **made, "repo": repo, "key": key, **fields}
        if entry := audit.entry_of(line):
            audit.append(self.root, entry)
        with (self.root / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(line) + "\n")

    def sized(self, repo: str, key: str) -> str:
        """The size chosen at prepare, from the log, as a work item's label can be changed by others."""
        return self._chosen(repo, key, "sized", "size")

    def rated(self, repo: str, key: str, events: list[dict[str, Any]] | None = None) -> str:
        """The risk chosen at prepare, from the log, as the size is. `events` is the log, for a caller that holds it."""
        return self._chosen(repo, key, "rated", "risk", events)

    def judged(self, repo: str, key: str) -> bool:
        """Whether you chose both the size and the risk at prepare. A label or a default is no one's judgement."""
        return self._chosen(repo, key, "sized", "by") == self._chosen(repo, key, "rated", "by") == "you"

    def _chosen(self, repo: str, key: str, kind: str, field: str, events: list[dict[str, Any]] | None = None) -> str:
        return next((e[field] for e in reversed(self.history() if events is None else events) if e["type"] == kind and e["repo"] == repo and e["key"] == f"prep-{key}"), "")

    def history(self) -> list[dict[str, Any]]:
        """A new list each time, of events that every call shares, so never change one."""
        return list(self.log.read())

    def events(self, run: Run) -> list[dict[str, Any]]:
        with self.log.reading:  # so no other read starts the log over between these two lines
            self.log.read()
            return list(self.log.by_run.get((run.repo, run.key), ()))


def read_state(store: Store, file: str) -> dict[str, Any]:
    """A state file that's broken or of the wrong shape reads as empty."""
    try:
        found = store.read(file)
    except (OSError, ValueError) as failed:
        found = failed
    if isinstance(found, dict):
        return found
    print(f"workshop: {file} can't be read, so it counts as empty: {found}", file=sys.stderr)
    return {}

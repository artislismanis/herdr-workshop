# The check of pre-existing findings

`ai-review` and `security` can call a fault `pre-existing`. It was there before the change. It sends nothing back unless workshop turns it into `blocking`. Workshop checks that label as the review ends. It leaves every other kind alone. It never runs on a review of someone's PR.

## The first rule that fits decides

| Rule | What happens |
|---|---|
| Its `Breaks:` line names something, or is missing | It becomes `blocking`. No test runs |
| It has a work item from an earlier check | It keeps its label and that work item |
| Its test passes where the branch began and fails on the branch | It becomes `blocking` |
| Its test fails on both sides for the reason in the finding | It keeps its label and gets [a work item](#the-work-item-for-an-old-fault). A [security fault in a public repo](#an-old-security-fault-in-a-public-repo-gets-a-draft) gets a draft instead. So does any fault in [a run on an old fault](#a-run-on-an-old-fault-files-no-new-work-item) |
| None of these | [`git blame`](#three-answers-old-touched-or-unchecked) decides |

A prompt of your own may not ask for the `Breaks:` line. Its findings then get `git blame` alone.

## The Breaks line of a finding

The reviewer gives each `pre-existing` finding one line. It names the requirement of the work item or the part of the plan that the fault keeps from working. `Breaks: none` says there is none.

Case, bold, a list mark and a last full stop don't matter. A finding with two such lines blocks. So does one with an empty line or none. A line in a code block doesn't count.

## Two runs of the test, one a side

A repo with a `test` command and a `qa` step gets this. The reviewer writes a new test file for the finding, as [for a `blocking` one](../../../../docs/reference/pipelines.md#tests-for-blocking-findings). A test from `security` goes under `finding-tests/security/` in the folder of the run.

Workshop puts the files from where the branch left its base into the worktree. It adds the test and runs it. Then it does the same with the files of the branch. Each run has the time limit of a `proof` run. The files of the branch go back after each run and at any stop. No agent works in between.

`git blame` decides where the test shows nothing:

- The file of the test is missing, leads out of the repo or is there already
- The test can't run where the branch began. It ran out of time, or the code it calls isn't there
- The test passes on the branch
- A judge doesn't say both runs failed for the reason in the finding

A test that runs out of time on the branch counts as a failure there. The report says why a test did not decide.

## What stops a run of the test

A commit by the reviewer keeps the test from starting. In a checkout workshop did not make, an edit to a file already there does too. A file that appears during the review does not. In such a checkout, that file still stops the review at its end. In a checkout workshop made, it removes such a file first. It starts no test where that fails. If the run stops during the test, the reason also says whether the reviewer changed files. It can't say so while files of the base are still in place.

Workshop removes and logs a file the test wrote, unless git ignores it. In a checkout workshop did not make, that file stops the run. A commit by the test stops it too.

If workshop can't put the files of the branch back, the run stops. When you retry, workshop tries again. It leaves new files alone, as one can be yours. Before you retry, remove any file the test wrote.

A note while a test runs stops the test. The review then starts again with your note.

## A damaged `checked.json` stops the run

Workshop checks the findings of a review and keeps the results in the folder of the run. The file is `checked.json`, or `security-checked.json` for `security`. Each holds the tests of `pre-existing` findings too.

The run stops where workshop can't read the file, or where it isn't in the form workshop writes. It stops too if a test ends and the file lacks it. The reason gives the path of the file.

If the reviewer made a commit, or an edit workshop can't put back, the reason starts with that. Undo it before you retry, or the next review takes it as part of the branch.

Retry the run to start the review with a new file. Workshop keeps the damaged one beside it, as in `checked-1.json`.

You can also pass or drop the run. Workshop then logs `check_failed`, and doesn't record how the findings of that review ended.

## The work item for an old fault

Workshop files the work item before the run goes on. A model writes the title, the fix, the size and the risk. The work item also holds the finding, its place and the whole test. Its done line is that the test passes. On GitHub it gets the `bug` label. It never gets the label that queues it.

Where an open work item holds the same fault, workshop links that one instead. Each work item has a mark in its text. If workshop is cut off after filing, it finds the work item by that mark.

These make the finding `blocking`, and `check_failed` says why:

- The repo is public, and the finding or its test holds a secret, a home folder path or an email address
- Workshop can't file with the tracker or read its open work items
- The text the model wrote for the work item can't be used
- The run is on a PR, and workshop can't trace it to a single delivery run
- Workshop can't read the work item of the run

Workshop tries once a round. The PR text lists each work item under `## Old faults`, in a fold. The title says how many there are. The handover gives it beside the finding. After the merge, that finding gets no follow-up work item.

In a public repo, the PR text leaves out the title of a linked work item. The tracker can be private. A GitHub issue keeps its title.

Workshop looks for the fault in all open work items, claimed ones too. A `command` source stops listing a work item once a run claims it. Workshop keeps its own copy, and finds the work item there until it closes it.

## A run on an old fault files no new work item

A run can work on a work item that workshop filed for an old fault. If its reviews find another one, workshop files and links no work item for that. Each fix would otherwise file more work items without end.

The finding keeps its label, and a line under it says so. After the merge, workshop drafts [a follow-up](../../../../docs/reference/operator.md#follow-up-work-items). You choose whether to file it.

Workshop knows such a work item by the mark in its description. The mark is a line of its own: `Workshop's mark for this fault:` and a code of 12 characters. Never change those words, as open work items already hold them. A mark in a comment or within a sentence doesn't count.

A run on a PR goes by the work item of that PR. The follow-up for a fault it finds is listed under that work item.

## Old faults that wait for a follow-up

A [run on an old fault](#a-run-on-an-old-fault-files-no-new-work-item) saves each whole fault it holds back in `waiting-faults.json`. The file is with [the records](../../../../docs/reference/run-files.md#records) of the run that opened the PR. A run on that PR adds to the same file.

Once the PR merges, the follow-up for each fault comes from that file alone. If you drop the run that opened the PR before then, no follow-up comes.

A restart, a send-back or a later round takes no fault out of it. Nor does stopping or dropping a run on the PR.

You can get a follow-up you don't need, and you can skip it. That happens in three cases:

- A later round fixed the fault
- A reviewer words the same fault another way or gives it a new place
- `ai-review` and `security` both find it

If workshop can't save the fault or read that file, the finding becomes `blocking`. After the merge, workshop drafts nothing for that run until it can read the file. `check_failed` says why.

## An old security fault in a public repo gets a draft

The rules above decide if such a fault blocks. Workshop files no work item for it. A fault that keeps its label gets a line under its heading. The line says that workshop drafts [a follow-up](../../../../docs/reference/operator.md#follow-up-work-items) after the merge. You choose whether to file it. The PR text and the reports can describe the fault.

Each finding of `security` is a security fault. A finding of `ai-review` is one if its summary starts with `Security:`. A repo that won't say if it is public counts as public. A finding can have a work item from when the repo was private. It keeps that one and gets no draft.

A run on an open PR gets no draft for such a fault, and the line says that.

## What the Draft PR ready comment leaves out

Anyone can read this comment in a public repo. A review can leave an old security fault open there. The comment then has no `## Handover` of `ai-review`, and no line on a `security` or `pre-existing` finding. You can read them on the board.

A fault counts as open until `findings.json` says `fixed`, `disputed` or `dropped`. A fault you accept is still in the code, so it counts too.

Workshop can fail to read `findings.json`, or the findings in a report of `ai-review` or `security`. The comment then leaves out the same words, as a fault can be open there. A slip in the layout is enough, but a report that isn't there changes nothing.

## Which lines git blame checks

Workshop reads the lines from the heading of the finding, as in `### F1 (a.py:3-9) pre-existing: one line`. Where the heading gives none, it takes them from the text of the finding. A path with a space needs backticks there.

A finding can give the end of a path, such as `a.py` for `pkg/a.py`. Workshop takes it where one file in the worktree matches.

It compares those lines with the commit where the branch left its base. A fix on an open PR uses the PR branch on `origin`. There, a fault the PR added reads as `old`. A security fault in a public repo is different. Workshop compares it with the commit where the branch left its base. One the PR added then blocks. Edits with no commit count too.

## A number workshop did not read makes the finding unchecked

Where the heading gives a place, workshop skips the text. Without one, it reads these forms alone in the text:

- `a.py:7`, `:7`, `line 7` or `lines 7-8`
- A list in one pair of backticks, as in `a.py:3, 7`
- A list after `a.py:3` or `:3` in plain text. A `.`, `;` or `)` must end it, or "and" with a place such as `b.py:4`
- A range, as in `:7` to `:9` or "lines 7 to 9"

Any other number there makes the finding `unchecked`, never `old`. In "a.py:7 to 9" the `9` can be a line. In "lines 7-8, 2 callers" the `2` is a count, and it never blocks.

`9th` and `L9` are numbers too. A decimal such as `2.5` is not. Nor are digits joined to other letters, as in `F1` or `30ms`.

Workshop leaves the `4` unread in "line 4 of 9" and "line 4 in `b.py`".

## Which file a line with no file belongs to

A line with no file belongs to the last file given with a line. If the same sentence names another file after that, it belongs to that one. After `a.py:3`, workshop reads `:7` as a line of `a.py`.

## Three answers: old, touched or unchecked

| Lines | What happens |
|---|---|
| all unchanged since that commit, `old` | The finding keeps its label. After the merge it gets [a follow-up work item](../../../../docs/reference/operator.md#follow-up-work-items) |
| one or more changed since, `touched` | The finding becomes `blocking`. Its text names the first changed line of each place |
| not checked, `unchecked` | The finding keeps its label, and gets a follow-up work item as an `old` finding does. The handover says workshop could not check it |

One changed line is enough to block, even where workshop can't check another. Lines in a new file are `touched`. Moved lines can be too. Renaming a whole file leaves its lines `old`.

Workshop can't check these:

- A finding that gives no line
- A file or line that isn't there, or a link that loops
- The end of a path that fits more than one file
- A path that leads out of the worktree
- A place in the heading in a form it can't read
- A text with [a number it did not read](#a-number-workshop-did-not-read-makes-the-finding-unchecked)
- A `git blame` that fails or takes over 10 seconds, which also logs `check_failed`

## A finding that becomes blocking

It sends work back as any new `blocking` finding does. A [light review](trial.md) keeps it `blocking` without [the three lines](blocking_lines.md).

A verdict of `PASS` is then wrong. Workshop asks the reviewer once to correct it and the notes file. If the verdict stays `PASS`, workshop writes `CHANGES_NEEDED` itself.

At `ai-review` it writes `NEEDS_YOU` instead where another finding is `needs you`. `security` has no such verdict. The finding stays `blocking` for the round, even where the reviewer writes `pre-existing` again.

The test of the finding goes to the builder. `qa` then holds the rework to it, for `security` as for `ai-review`.

Each round checks again. The `blamed` event has each finding id in one list. `old`, `touched` and `unchecked` are the answers of `git blame`. `by_test` and `by_line` name the rule that decided first.

## Why it reads git blame as bytes

`git blame` prints the word `boundary` on its own line for a commit older than the branch. It also prints the subject and author of each commit, and those can hold a carriage return.

Python turns a carriage return into a new line when it reads text. The author of a commit could then fake a `boundary` line. Their changed lines would read as `old` and never block.

## What it can't see

- A deleted line leaves nothing to blame. A fault from a deletion can keep the label.
- An old fault can sit on a line the branch changed for another reason. With no test that shows it on both sides, it blocks. The builder can dispute it.

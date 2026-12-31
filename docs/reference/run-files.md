---
type: Reference
title: "Run files"
description: "The `work-item.md`, reports and notes of each run live in `~/.local/state/workshop/runs/<repo>--<key>/`, not in the repo, so they outlive the worktree."
tags: ["runs", "files"]
status: draft
---
## Run files

The `work-item.md`, reports and line notes of each run live in `~/.local/state/workshop/runs/<repo>--<key>/`, not in the repo, so they outlive the worktree. Your answers and notes, the findings and the exit codes are [records](#records), in a folder of their own. Each round's report, notes and replies are kept as `<name>-<n>`. On the board a file sits under the step that wrote it, the latest round shows, and `+n older` opens the earlier rounds in place. Only what the run started from and what people added sit with the work item. Agents reach the run folder through `--add-dir`, and read the records through a `Read` allow rule. Each agent step is typed one line pointing at `prompt-<step>-<n>.md`, the full prompt for that round, a new file each round so an agent that keeps its session never mistakes it for one it has done. They stay off the board.

A review can stop with half a report. That is a report with none of the verdicts of its step. An API error or the usage limit makes it half done, verdict or not.

Workshop renames it and its line notes `stale-<n>.<name>` when the review runs again. A restart does the same. So does a message to the reviewer of a second AI review or second check.

A half report gets no round number. The next reviewer takes the highest round for the last review. That way it checks the faults in the last whole report.

An agent can leave a report that workshop can't open, such as a broken symlink. Workshop still counts it as a round.

`work-item.json` is the copy of the work item that steps work from. It also holds what the work items before it agreed. An edit to the work item reaches the steps once workshop replaces the copy. A plain retry keeps it. A [second AI review](workflow.md) reads the copy of the run it reviews. So does a second check. Where there is no sound copy, workshop asks the source once and saves the answer. If someone who doesn't steer has edited the work item since the run began, a new copy needs [a new yes](safety.md#safety). The copy stays off the board. [Deny rules](safety.md) keep agents from writing to it, but a script can get past them.

These replace the copy with the live work item:

- A restart or a `rethink`
- A stopped run sent to an earlier step
- A `workshop note` that sends the run back to write its hidden tests again
- A note from `workshop reconcile apply`

Workshop also reads these live, and leaves the copy as it is:

- The release steps, as they can hold a merge
- The state, labels and new comments of the work item
- The title, as your sign-off splits the work item into parts

A review pack is `pack-<before>-<after>.txt`, named for the two git trees it compares. Steps that judge the same diff share it. It holds 40,000 characters at most, so one `Read` takes it whole, and it lists what that cap cut. It is read from git, so an ignored file such as `.env` stays out and no code runs. Hidden tests stay out too. Building it has a limit of 10 seconds. Where time runs out after the diff is read, the file holds the parts built by then and names the ones not whole. Where it runs out sooner, there is no file. Python's garbage collector is off while the parts are gathered, as parsing is far slower with it on. Workshop builds the pack again where the file is partial or differs from what it wrote. It stays off the board.

Sometimes a stop or a question holds the path or id of a hidden test. The builder reads the work item and `answers.md`. There, workshop writes a fixed short line in place of the whole stop or question.

The prompt that carries an answer gets that line too. The full text goes into `hidden-tests/stop-reason.md`, which the deny rules keep from the builder. An answer or a retry note stays as typed.

A [second check](../../plugins/workshop/workshop/features/second_check.md) writes `second-check.md` in the folder of the run that built the change. The check has its own run folder, `<repo>--check-<key>`, with its checkout inside until it ends.

On a high-risk work item, `panel.json` lists what the [reviewer panel](../../plugins/workshop/workshop/features/panel.md) found, merged into one list. `reviewers` and `reviewer_models` in the cell set the panel up. Nothing acts on it. The panel costs about $2.25 a work item, and the budget leaves that out.

A step can set `output`, the file it writes, and `publish`: `pr` makes it the PR description and `work_item` posts it as a work item comment.

`pr-sent.json` holds the PR description as workshop last sent it, with the link of the PR. A later round needs it to [keep your edits](pipelines.md#your-edits-to-a-pr-description). Workshop also saves there what it adds to the open PR. The board does not list this file.

An analysis run can hold `page/`, with an `index.html` and its files. It is the [page the Principal publishes](../../plugins/workshop/workshop/features/published.md) as an artifact, for a publisher with `lead = true`. A restart sets it aside as `page-<n>/`. `places.md` holds the places you confirmed. `links.json` holds the link each one has. For an artifact, the run waits until `workshop published` adds its link.

`late-findings.json` holds what a reply agent says became of [each finding of a second AI review](../../plugins/workshop/workshop/features/late_findings.md). Each entry has the `id` of a finding, and a `commit` or a `reason`.

`looks.json` sits in the state folder, not in the folder of a run. It holds [the saved looks](operator.md#saved-looks) of the Operator until a tick applies them. `looks.lock` beside it stops two ticks writing it at once.

`dashboards.json` sits in the state folder too. It holds what [the upload of dashboards](../../plugins/workshop/workshop/features/dashboards.md) last sent, and which files wait. `dashboards/` beside it holds the copies saved before each upload. Workshop keeps them all. `dashboards.lock` stops two uploads at once.

`protected-edit.md` is a [diff to a protected file](../../plugins/workshop/workshop/features/protected_edit.md) that waits for you. The last one not applied is `refused-edit.md`. An applied one stays as `protected-edit-<n>.md`. That copy has the text you said yes to, even if a stop made you say it twice. The SHA-256 of the copy is the `digest` in the `protected_edit_applied` event. A folder can't replace a file, nor a file a folder. In that case workshop renames the old `refused-edit.md` to `stale-<n>.refused-edit.md`.

## Records

The records of a run are the files workshop decides from. They are in `~/.local/state/workshop/records/<repo>--<key>/`. Agents read this folder, and [deny rules](safety.md#what-an-agent-is-kept-from) refuse their writes to it. An agent can't `cp` a record out of it either. A script can get past those rules. The folder holds:

- `answers.md`, your answers, and `feedback.md`, your notes
- `findings.json`, what became of each finding
- The files of the script that [breaks the changed code](../../plugins/workshop/workshop/features/breaks.md): `breaks.json` with its results and `breaks.log` with its output. Its report, `breaks.md`, is in the folder of the run
- The `.exit` and `.preflight` files, with the exit code of each test or check command that workshop ran
- Each numbered `-<n>` and `stale-<n>.` copy of these
- `waiting-faults.json`, each fault that a run on an old fault [holds back for a follow-up](../../plugins/workshop/workshop/features/pre_existing.md#old-faults-that-wait-for-a-follow-up). It gets no numbered or `stale-<n>.` copy

Workshop never copies `waiting-faults.json` from the folder of a run, as agents can write there.

A run from before this folder gets its records copied at its first load. The old files stay in the run folder, and workshop reads none of them. A record that is a link is not copied. For a command still running, workshop puts a link at the old path of its exit code. The code then reaches the records folder.

Where the copy fails for a working run, that run alone stops. The next tick saves the stop and tells you once. The reason names the records folder and the error.

Until the copy works, the run takes no action but a drop. Fix what the reason names, then retry the run.

A run that waits for you or has finished shows the same reason, with no notice. It gets its own state back once the copy works, with no retry.

The reviewers of the [panel](../../plugins/workshop/workshop/features/panel.md) and the [fresh read](../../plugins/workshop/workshop/features/fresh_read.md) can't read this folder. They get copies of the answers and notes.

## The decision log

`audit.jsonl` in the state folder has an entry for each verdict and each yes or no. `audit.json` beside it holds the count and the last hash. [The decision log](../../plugins/workshop/workshop/features/audit.md) says what `workshop audit verify` checks.

## What Store keeps

`Store` in `plugins/workshop/workshop/store.py` holds in memory what it has read. That covers run files and `events.jsonl`. Each call checks the files first.

It reads a run file again once the write time, size or file number changes. It also reads one again after it saves that run itself.

Of the log, it reads the new lines. It reads the whole log where the file is new or shorter. It does so too where the first 64 bytes differ.

Each call gives a copy of a run, as the caller can change it. A copy costs less than a fresh read. The board is the exception: it gets the same object until the file changes.

Each call also gives a new list of events. All calls share the events inside, so never change an event.

Two rare edits stay unseen:

- Another process saves a run file with the same write time, size and file number
- Someone edits the log in place past byte 64, and it gets no shorter

## The format number of a run

The state of each run is in `~/.local/state/workshop/runs/<repo>--<key>.json`, beside its folder. `format` in that file says which shape it has. Workshop reads format 3. A file with no `format` has format 1.

While one saved file is in an older format, workshop writes nothing in the state folder. Each command but `doctor`, `help` and `events` stops and prints the command that lists the move. A hook still guards its agent, but it saves nothing. [Move the saved files](../how-to/move-saved-files.md) has the steps.

The tick has one way out more. An install that is cut off before its check can leave the new version on old files. The tick then puts the version from before back.

Workshop also refuses a file whose `format` it does not know. The error gives the path and says to run `workshop update`. `workshop board` stays open and gives that error on [one line](board.md#reading-the-files). A narrow board cuts the line short, and [`board-errors.json`](../../plugins/workshop/workshop/features/board_errors.md) keeps the whole error.

One such file stops each command that reads, starts, merges or changes a run. Some things still run:

- `workshop update`, which skips such a file when it looks for agents at work
- The install at the end of a tick, where `[operator] act` lists `install`
- `workshop doctor`, `workshop help` and `workshop events`

Raise `FORMAT` in `plugins/workshop/workshop/store.py` where an older workshop would misread the file. That means a field you rename or remove, or a value with a new meaning.

A new field with a default needs no raise. An older workshop ignores the field, and its next save drops it.

## A run file that can't be read

Workshop leaves out a run file it can't open or parse. It leaves out one with a missing field or a wrong type too. The tick, `workshop focus`, `workshop status` and `workshop doctor` give its path. A command on that run stops with the path. Workshop never writes over the file.

To repair it, mend the file or put back a copy. Then run `workshop doctor`. Move the file away and workshop counts the run as gone. The doctor fails on such a file, so an install goes back unless the new version can read it.

Workshop can't tell which PR or worktree that run has. Until you mend the file, these wait in every repo:

- No work item, review, fix, reply, sweep or restack starts. Workshop refuses your own `start`, `prepare`, `pr`, `reply`, `fix-ci`, `fix-conflict` and `sweep` too.
- Workshop merges no PR, even on your go. It keeps each merge that waits.
- A run whose PR merged doesn't end yet.
- Workshop keeps each worktree, branch and shared pane. `workshop status` gives the reason. Once you mend the file, run `workshop tidy <key>` for each run.

Each other run goes through its own steps and pushes its own branch. Two acts wait too, and neither stops a run:

- A [second check](../../plugins/workshop/workshop/features/second_check.md#a-check-that-waits) waits while the run it checks has the bad file.
- A force push waits where it would drop a change. The bad file can hold [the mark of someone else's work](safety.md#work-of-others-on-a-branch).

The bad file counts towards `max_active`, like a run at work. An answer that waits for a free slot goes in as usual. On any other run or PR, `drop`, `merge-cancel` and `rerequest` work. Once you mend the file, each act that waited goes on. A run hears then if you cancelled a merge it listed.

A [live check](../how-to/deploy.md#deploy) has run files of its own. While workshop can't read one, that check gives no verdict and starts no agent. Once the check is over budget, workshop ends its agent.

## Old names in the saved files

The files hold the names of the code, on every layer. `scripts/rename/` has each old name with its new one, and code that reads a saved file knows the new one alone. `[saved.format_3]` in `843-format-3.toml` lists the names in each file:

- `"events.jsonl type=landed"` is a value of a key.
- `"workstreams/*/record.json tickets.*.ticket"` is a key deep in a file. `*` stands for each item.

`workshop doctor` reads those tables too, through `old_names.py`. It fails on an old format, on a file or folder with an old name and on an old name in the config or a pipeline of yours. A plugin installed alone has no tables. The doctor then checks the format alone, and says so.

It also fails on a run or state file that is empty, cut off or can't be read, and gives the path.

## Moving saved runs to the new names

`scripts/move_state.py` moves the saved files to format 3 in one run, from format 1 or 2. The names come from `scripts/rename/`. With no flag it prints each change and writes nothing. [Move the saved files](../how-to/move-saved-files.md) has the steps.

`--apply` refuses until `FORMAT` is 3 in the `store.py` beside it and in `origin/main`, as last fetched. Where git gives no answer it refuses too. A copy of the script outside a git repo asks the one at `--checkout`.

An older workshop refuses the moved files. `otel.json` says how far into `events.jsonl` the sends to your telemetry store have got. The move changes the size of lines in that log. It corrects `otel.json` to match, so each event goes out once.

## The chat of the Principal in a move

The move renames the folder `lead/` to `principal/`. The home of each Lead is in it, so that moves too. Claude Code keeps each chat by the path of its folder, so no old chat of theirs opens after the move.

The Principal keeps its handover in `~/.local/state/lead-handover/lead.md`. The move leaves that folder alone. After the move:

- The next `workshop lead` starts a fresh chat, which reads the handover. Claude Code can ask you to trust the folder.
- [The cost log](../../plugins/workshop/workshop/features/principal_cost.md) reads those chats once an hour. It misses the turns since its last read.
- `workshop catch-up` finds no message from you until you write in the new chat.

The old chats stay on disk under the old path. An undo gives the folder its old name, and they open again.

## What stops a move

The script names each of these and writes nothing:

- A link, half a line in `events.jsonl`, or a run or state file that is empty or cut off. The script skips a missing file. It leaves a damaged `otel.json` or `wait-*.json` as it is.
- A new name that another file or folder has, such as `work-item.json` beside `ticket.json`. A `principal/` that is there already stops it too.
- Two keys in one place that would become one.
- A format it doesn't know. Run files in both format 1 and 2 stop it too, where there is no `moved.json`.
- Half a move to format 2. Run the `--undo` command that the script prints, then start again.
- An unfinished `before-move-*` folder that is a link, or has one where a copy goes. A path in its `list.json` that no move writes stops it too. Find out who made the folder before you remove it.

## The format of the log in a move

`events.jsonl` has no format number. With `moved.json` there, the log is format 2. With no `moved.json`, the run files decide. With no run file, a line from format 1 decides, such as `parked`. Any other log is format 2.

## Undoing a move

`scripts/move_state.py --undo <backup>` puts the backup of the last move back. `<backup>` is the path that the move printed. With no `--apply` it prints each file and changes nothing. An undo is never locked. [Undo the move](../how-to/move-saved-files.md#undo-the-move) has the steps.

An undo also puts back the `moved.json` from before that move. After it you can undo an earlier move to format 2.

## What you lose in an undo

The undo takes out what came after the move. It first saves these in `after-move-<time>` in the state folder:

- Each line that `events.jsonl` gained, in `new-events.jsonl`. If someone edited the lines from before, the undo saves the whole log.
- Each moved file that has changed since.
- Each file made since at the old path of a moved file.
- Each run file made since, apart from those in the format from before the move. The old workshop can read those, so they stay.
- Each `work-item.json` or other state file made since a move to format 3, such as `sizes.json`.
- `otel.json`, `merging.json` and each `wait-*.json` made or changed since. These stay, corrected to match the old log and names.

A click goes back only while it still counts. One that was used after the move stays gone, and so does one past its 24 hours.

Any other report made since stays. A deleted `otel.json` stays gone, as an old copy sends events twice. A moved `wait-principal.json` gets the name `wait-lead.json` back, changed or not.

The folder `principal/` goes back to `lead/` whole, with what came into it since. Where both are there, the undo stops and writes nothing.

## Names, paths and events in a move

The step to format 3 takes the names of fields, values, files and folders from `scripts/rename/`. It also merges [the two lines of a no](#two-lines-for-one-no-in-a-move). It moves these:

- Each run file, `events.jsonl`, `otel.json` and each `wait-*.json`
- `ticket.json` in the folder of a run, which becomes `work-item.json`. Each path to it in a report changes too
- `sizes.json`, `follow-ups.json`, `leftovers.json`, `rate.json`, `protected-files.json`, `merging.json` and `landed.json`, which becomes `merged-prs.json`
- `old-faults.json` and `findings.json` in the folder of a run
- `record.json` and `reconcile.json` of the workstreams

- `lead.json` in the folder of a run, which becomes `operator.json`. Its key `park` becomes `stop_count`
- `lead-proposals.json`, `lead-cost.json` and `wait-lead.json`, which take the names of the Operator and the Principal
- The clicks of a question box, in `agent-settings/goes/`. A click keeps its 24 hours. A click from a version that saved no place in a transcript doesn't count, so click again
- The note beside each test copy, in `~/.herdr/worktrees/test-copies/`

The folder `lead/` moves whole and becomes `principal/`, and [no old chat opens](#the-chat-of-the-principal-in-a-move) after that.

An agent can resume with settings from before the move. The script gives those a rule for each new name, so the agent still can't read or write `work-item.json`. Settings made since the move have rules for the new names alone. An undo gives them a rule for each old name, such as `ticket.json` and `lead/`. It takes no rule out.

The old agent steps `requirements`, `design`, `grill-plan` and `draft-plan` get [their new names](../how-to/change-a-pipeline.md#old-names) in runs and events. A gate or a command under such a name is yours, and stays. An agent step keeps its old id where the run has the new step too.

A log in format 2 can hold a step name from format 1. The event gets the new name too. Where a run in format 2 has a step of yours under such a name, its events keep it.

After a move, `workshop stats` gives the same figures, with three exceptions. On the line `without a design note`, both counts can drop. The older version counted a send-back to `requirements`, `design`, `grill-plan` or `draft-plan` there. Under the new name, it doesn't count.

The older version counted each wait on the line `Median wait on you`. That line leaves out waits with no working time. [Cost and trust](cost-and-trust.md#cost) defines it. In `stats --json`, the `time` rows of `week_figures` leave out `your-review`.

`audit.jsonl` and `audit.json` stay as they are. Each entry holds the hash of the one before. A change would look like tampering.

Files in format 1 first go through the step to format 2. The rest of this section is about that step. It renames reports and prompts in the folder of each run, and each path to them. A stop with no reason code gets `unknown`. Its event does too. The reason of a drop is what a person typed, so only the paths in it change. This step drops no line of `events.jsonl`.

The events `parked` and `waiting` become `held`. A new field on each moved line, `held_as`, says what it was. The figures need it to count each kind apart.

| `held_as` | The old event |
|---|---|
| `stop` | `parked`, where something went wrong |
| `wait` | `waiting`, where it stopped for you as planned |
| `limit` | `held`, where a usage limit began or ended |

The field `brief_changed` of a run becomes `work_item_changed`. In an event, `ticket` becomes `work_item` and `tickets` becomes `work_items`. The step to format 3 changes the old pipeline names `ticket` and `ticket-solo` to `delivery` and `delivery-solo`.

The script lists the other state files that hold an old name, and leaves them alone.

## Two lines for one no in a move

A no at a gate is one `sent_to` line in `events.jsonl`. No other `sent_to` has a `note`, which can be empty. Its `step` is empty where no step follows.

An older log can hold two lines for one no: a `rejected` and then a `sent_to`. Workshop reads the `rejected` as a `sent_to` with a `note`. It counts a no by its `note`, so the two count once. The line read from a `rejected` has no `step`, and its sender is in `by`.

The move makes such a pair one `sent_to` line. In a pair, the `sent_to` is the next line of the same run. Its verdict is `REJECTED`.

The merged line goes in the place of the first. It has each field of the `sent_to`. It takes the `note` of the `rejected` where the `sent_to` has none. The `by` of the `rejected` becomes `who`, where `who` is empty. A `rejected` with no pair stays a line of its own, as a `sent_to`.

A place in `otel.json` says how far the sends have got. One between the two lines goes ahead of the merged line. That line then goes out. Lines of other runs can lie between the two as well. Where those have gone out, the merged line takes the place of the second. They would go out twice otherwise.

The count `rejected` in `otel.json` is something else, and stays.

`read` in each `wait-*.json` is the count of events that `workshop wait` has read. A merged pair makes one event of two. The move takes one off for each pair that the wait has read past. An undo puts it back. Without that, the Principal or a Lead would miss new events or hear old ones again.

## Send-backs in a move

A `sent_back` event becomes `sent_to`. Its old `by` goes to `sender`. That is a step, a gate, `your-review` under its new name or `note`. The new `by` says how it was sent:

| `by` | The old line |
|---|---|
| `check` | The verdict of a step sent the work back |
| `note` | Its old `by` is `note` |
| `unknown` | Any other line with the verdict `REJECTED` |

An `unknown` line is your own no or a note that asked for new hidden tests. The old line doesn't say which of the two it was. It doesn't say where you typed your no either.

## The backup of the move

The old files go in `before-move-<time>` in the state folder, at the paths they had. `list.json` in that folder gives the old and new path of each file. It also has the hash of the old content and of the new. `events_size` in it is the size of `events.jsonl` right after the move. `kept` lists the reports that the move left alone, and each `work-item.json` from before it. `format` is the one it moves to, and `from` the one before. `merged` lists each pair by its line numbers. `others` lists the new names of files in the folder of a run, such as `work-item.json`. An undo looks for those names, as it reads no table. `folders` gives the old and new name of each folder. The backup holds no copy of a folder, as the move only renames it.

`moved.json` in the state folder says when the move ended and which `format` it reached. With format 3 there, `--apply` changes nothing. One with no format is from a move to format 2. A move to format 3 keeps a copy of it in its own backup, and an undo puts that back.

`undo.json` marks an undo that has begun. The script makes no move until that undo has ended. The backup stays after an undo, with `undone.json` in it. A later move then makes its own backup.

## The outcome of a run

`outcome` in the file of a run says how the run ended. `outcome_text` says more in plain words, such as why you dropped it. Both are empty until the run ends.

| `outcome` | The run ended when |
|---|---|
| `merged` | Its PR merged to a branch that is no environment. A fix takes this too. A review or reply does where it sent nothing |
| `released` | Its PR merged and reached prod |
| `dropped` | You or workshop dropped it before a merge, or its PR closed without one |
| `reviewed` | Its review or replies went out. A second check ends with its verdict. A second AI review ends when it asks for changes, or once you settle its merge offer |
| `swept` | A sweep ended |
| `analysed` | A report went on the work item, or a talk about the work item ended |

The first outcome stands. A posted review stays `reviewed` once its PR merges. Workshop clears it only where a PR merged with a fault its second AI review found. That review then waits for you.

These have not ended, so the field is empty:

- A delivery with an open PR, or one that has got no further than `preprod`
- A run at its checks after the merge, its live check or its release steps
- A fix whose checks passed, while its PR is open
- A review or reply with nothing sent, until its PR closes or merges
- A review with a new draft for you, where you posted the round before it while this one worked
- A second AI review that waits for you
- A run whose checks you dropped after the merge, until workshop next follows its PR

`Run.conclude` in `plugins/workshop/workshop/store.py` is the one place that ends a run. The event that ends a run holds the same `outcome`.

`workshop stats` and the dashboards count a merge from its `merged` event, never from `outcome`. Workshop logs that event when it first finds the PR merged. A delivery bound for prod has no `outcome` until it gets there.

Workshop fills an empty or missing `outcome` of an ended run from its older fields. It does so as it loads or saves the run.

The file of a run also holds `end_word`, one word for how it ended. A run in the code has no such field. `left_as` says where the run left its PR or work item, where `outcome` does not say enough.

| `left_as` | Where the run left it |
|---|---|
| `closed` | Its PR closed without a merge, even where a review or reply had gone out |
| `green` | A fix whose checks passed, with its PR open |
| `queued` | A talk put its work item in the queue |
| `designed` | A talk designed its work item and left it out of the queue |
| `prepared` | A talk ended and did not move its work item |
| `done` | A report went on the work item |
| `merged` or `dropped` | A sent review or reply, whose PR then merged or which you then dropped |

A step with a `label` gives its talk that word in place of `prepared`. A file can hold an `end_word` that your workshop does not know. `left_as` then keeps that word.

On each save, workshop works out `end_word` from `outcome` and `left_as`. It takes the first of these that fits:

- An open talk gets an empty `end_word`, even where `left_as` has a word
- `end_word` takes the word in `left_as`, where there is one
- `merged` and `released` give `merged`
- `dropped` and `swept` give the same word
- `reviewed` gives `reviewed` for a second review or check. A sent review or reply gets nothing

On a load, workshop takes a word in `end_word` over `left_as`. An empty `end_word` leaves `left_as` as it is. `Run` takes `end_word` only as it loads. Code asks `run.over` whether nothing is left to follow. It asks `run.how` for the word.

## The reason code of a stop

`reason_code` in the file of a run says why the run is stopped or held. It is one word from this list, for code to read. The text for you is in `reason`, `held` or `hold_reason`.

| `reason_code` | Meaning |
|---|---|
| `gate` | A planned step waits for your yes, or you said no at one |
| `question` | An agent or workshop asks you something |
| `rule` | A rule or guard on the diff, the files, the commands or the work item stopped it |
| `denied` | An agent was refused a command, and asks |
| `failed` | A test, a check or a command failed, or a step had nothing to deliver |
| `rounds` | It was sent back as often as it may be |
| `budget` | It has spent at least twice its budget |
| `files` | Another run changes the same files |
| `clash` | Its plan clashes with another plan |
| `conflict` | Its branch clashes with the base, or with the PR below it |
| `usage` | The Claude limit holds it |
| `github` | The hourly limit of GitHub holds it |
| `base` | Its CI fails only where the base fails too |
| `on-hold` | `workshop hold` or a note set it aside |
| `broken` | A tool, an agent or the setup died, hung, ran out of time or can't start |
| `changed` | The branch, the PR or the checkout isn't as workshop left it |
| `report` | What an agent wrote is missing or can't be used |
| `fresh-read` | A new agent read the run after three send-backs, and the Principal picks what follows |
| `unknown` | Nothing gave a code |

A stopped run always has a code. A run that goes on with no hold has none. The events `held` and `files_held` hold the code of the stop or hold they log. The `held` event has an empty code once a limit lifts. `workshop hold` logs no event.

## What reads the reason code

The figures of `workshop stats` read the code of a stop first. They read its text where the code covers more than one group, as `broken` and `failed` do. They do the same for a raw error, worded `<step> failed: <error>`. An older event has no code or `unknown`, so they go by its text. The patterns for that text are in `reason_codes.py`.

Not every `rounds` stop means work went back as often as it may. Three pushes that settle nothing are one such stop. Too many bad diffs for protected files are another.

`round_cap` in the event of a stop is true for a real round cap. Workshop sets it from the full text. A denied command hides that text in the event. An event with no `round_cap` goes by its code and text.

The figures, the retry rules and the Operator go by the [word](#the-word-of-a-stop) of a stop. A stop with a word skips the phrases in `PERSON`. `owners.py`, `gate_pick.py` and some cards read the code and text of every stop. The other text rules on this page are for a stop with no word.

The retry rules, [the Operator](operator.md) and the cards read the code first:

- With no word, a retry rule clears a stop only where the code and the text both match.
- The Operator leaves you `rounds` and `gate` stops, and `denied` questions. The one exception is in [The review cap](operator.md#the-review-cap).
- With no word, it also leaves you any stop that holds a phrase in `PERSON`, whatever its code.
- The card of a review at a real round cap offers the rethink.
- A `fresh-read` stop is for the Principal. The Operator, the retry rules and quarantine pass it by. You get one notice of it, unless [the Principal is at work](../../plugins/workshop/workshop/features/principal_wait.md#who-is-told-of-a-wait). With no chat, [the stop is yours](../../plugins/workshop/workshop/features/fresh_read.md#the-stop).
- For a held run, the card goes by `code_before_hold`.

The code also helps set the [kind of a stop](commands.md#answering-a-stop), and so the commands it takes. A run that waits with the code `budget` or `broken` counts as a failure. A stopped agent step with the code `question` takes `answer` too, unless its agent is at a prompt in its pane.

`on-hold` and `unknown` say nothing of the stop itself. Where a run has no other code, its card goes by the text. The Operator then reads a denied question and a round cap from the text too.

A stop with the code `unknown` waits for you. The Operator takes no look at it, and no retry rule clears it. An answer you give in the pane of its agent still sets it going. Workshop reads a stopped run as `unknown` where its file has no code from the list. A file saved by an older workshop is one such case.

`workshop hold` gives a run the code `on-hold`. `code_before_hold` keeps the code of the stop, or of a newer stop during the hold. `workshop hold off` puts that code back. A run that a note stopped has no other code, so it stays `on-hold` until it goes on.

A command workshop refuses before a run starts has no code. A step that waits for a set time or a free slot has none either.

`CODES` in `plugins/workshop/workshop/reason_codes.py` is the list. A new stop passes its code and word to `Stop`, `_stop_run` or `_wait`. A test fails where either is missing. The code also says [who settles a stop](../../plugins/workshop/workshop/features/asks.md#who-settles-each-one), so a new code needs an owner in `owners.py`.

## The word of a stop

`reason_word` says more than the code does, such as `agent-gone` beside `broken`. It is in the file of the run and in the `held` event. Code reads the word, so you can reword a stop. Its group in the figures and its retry rule stay the same.

A run that goes on has no word. A hold that ends by itself has none either. A stop saved by an older workshop has none, and code reads its code and text. A value that isn't in the table below counts as no word.

An error from a tool gets a `raw-` word where the run stops. Workshop picks it from the code and the text of the error, once. The word holds the code and the group, as in `raw-broken-ci`. It ends in `-yours` where the text holds a phrase in `PERSON`. A `broken` word can end in `-github` instead, for a passing fault of GitHub.

A route under `then` can stop a run. Each `stop` route that workshop ships holds its own `word`, and a test checks it. A `build` sent back for red CI borrows the route of `fix-ci`, and its word `ci-call`.

A route [you wrote](../how-to/change-a-pipeline.md#changing-a-pipeline) or an older workshop saved has no `word`. A borrowed route gives none where the stop has another `reason_code` than the table gives that word. A stop with no word goes by its `reason_code` and text.

A `workshop note` can keep the text of a stop. The file of the run then keeps the word too. The `held` event leaves that word out. The figures go by the text of that event. The event also has no word where a denied command hides the text. At a round cap, an event with a word names the step in `cap_step`.

`WORDS` in `reason_codes.py` is the list. `yes` under `Only you` means no retry rule may retry that stop. The Operator may not either, with two exceptions. One is [the review cap](operator.md#the-review-cap). The other is an agent at the menu of the usage limit.

| `reason_word` | `reason_code` | Group | Retry rule | Only you |
|---|---|---|---|---|
| `gate` | `gate` | rejected | none | no |
| `merge-offer` | `gate` | rejected | none | no |
| `rejected` | `gate` | rejected | none | yes |
| `question` | `question` | question | none | no |
| `denied` | `denied` | question | none | no |
| `waiting` | `question` | question | none | yes |
| `merge-ask` | `question` | question | none | no |
| `clash-ask` | `clash` | other | none | no |
| `trust-prompt` | `question` | setup | none | yes |
| `needs-clarifying` | `question` | question | none | no |
| `no-tests` | `question` | blocked | none | no |
| `review-call` | `question` | question | none | yes |
| `ci-call` | `question` | CI | none | no |
| `budget` | `budget` | budget | none | no |
| `fresh-read` | `fresh-read` | fresh read | none | no |
| `rules-gate` | `rule` | safety | none | yes |
| `rules-broken` | `rule` | safety | none | yes |
| `rules-unchecked` | `rule` | safety | none | yes |
| `protected-edit` | `rule` | safety | none | no |
| `read-only-changed` | `rule` | safety | none | yes |
| `left-behind` | `rule` | safety | none | no |
| `review-edits` | `rule` | safety | none | yes |
| `secret` | `rule` | safety | none | yes |
| `adr-secret` | `rule` | safety | none | no |
| `hooks-changed` | `rule` | safety | none | yes |
| `hooks-unchecked` | `rule` | safety | none | no |
| `work-item-changed` | `rule` | safety | none | no |
| `no-checks` | `failed` | CI | none | no |
| `ci-still-fails` | `failed` | round cap | none | yes |
| `copilot-threads` | `failed` | Copilot | none | yes |
| `step-failed` | `failed` | step failed | none | no |
| `step-failed-changed` | `failed` | step failed | none | yes |
| `aim-missed` | `failed` | step failed | none | yes |
| `after-merge-failed` | `failed` | step failed | none | no |
| `preflight` | `failed` | login | none | yes |
| `nothing-changed` | `failed` | nothing to do | none | no |
| `app-not-run` | `failed` | blocked | none | no |
| `hidden-test-twice` | `failed` | proof | none | no |
| `round-cap` | `rounds` | round cap | none | yes |
| `tries-spent` | `rounds` | round cap | none | yes |
| `bad-diffs` | `rounds` | round cap | none | yes |
| `fixes-failed` | `rounds` | step failed | none | yes |
| `three-pushes` | `rounds` | watch | none | yes |
| `conflict-call` | `conflict` | conflict | none | yes |
| `conflict-again` | `conflict` | stack | none | yes |
| `merge-open` | `conflict` | conflict | none | no |
| `base-unmerged` | `conflict` | commit refused | none | yes |
| `restack-failed` | `conflict` | other | none | yes |
| `agent-gone` | `broken` | agent gone | `agent gone` | no |
| `time-limit` | `broken` | time limit | `time limit` | no |
| `time-limit-changed` | `broken` | time limit | none | yes |
| `qa-died` | `broken` | command died | `process died` | no |
| `command-died` | `broken` | command died | none | no |
| `command-died-changed` | `broken` | command died | none | yes |
| `preflight-died` | `broken` | command died | `process died` | no |
| `quiet` | `broken` | quiet | `quiet` | no |
| `deadline` | `broken` | deadline | none | no |
| `ci-pending` | `broken` | CI | `CI pending` | no |
| `head-stale` | `broken` | CI | none | no |
| `copilot-late` | `broken` | Copilot | `Copilot` | no |
| `copilot-off` | `broken` | Copilot | none | no |
| `scan-failed` | `broken` | tool error | none | no |
| `publish-failed` | `broken` | tool error | none | no |
| `rerun-failed` | `broken` | tool error | none | no |
| `move-failed` | `broken` | commit refused | none | no |
| `adrs-uncommitted` | `broken` | commit refused | none | no |
| `proof-files-held` | `broken` | setup | none | no |
| `files-not-restored` | `broken` | setup | none | no |
| `edit-stuck` | `broken` | setup | none | no |
| `proof-lost` | `broken` | proof | none | no |
| `proof-died` | `broken` | proof | `process died` | no |
| `never-opens` | `broken` | nothing to do | none | no |
| `records-uncopied` | `broken` | other | none | no |
| `check-lost` | `broken` | other | none | no |
| `worktree-gone` | `changed` | setup | none | no |
| `checked-out` | `changed` | setup | none | yes |
| `below-gone` | `changed` | stack | none | yes |
| `someone-pushed` | `changed` | push refused | none | yes |
| `pushed-over` | `changed` | push refused | none | no |
| `pr-not-open` | `changed` | push refused | none | no |
| `off-branch` | `changed` | push refused | none | no |
| `checkout-behind` | `changed` | push refused | none | no |
| `push-unsure` | `changed` | push refused | none | no |
| `merge-half` | `changed` | conflict | none | no |
| `unmerged` | `conflict` | commit refused | none | yes |
| `proof-blocked` | `changed` | proof | none | no |
| `proof-changed-files` | `changed` | proof | none | yes |
| `rework-unbacked` | `changed` | report | none | no |
| `no-report` | `report` | report | `no report` | no |
| `api-error` | `report` | report | `API error` | no |
| `bad-report` | `report` | report | none | no |
| `note` | `on-hold` | your note | none | no |
| `note-principal` | `on-hold` | other | none | no |
| `note-spend` | `on-hold` | budget | none | no |
| `note-cut` | `on-hold` | other | none | no |
| `raw-broken-tool-error` | `broken` | tool error | none | no |
| `raw-broken-tool-error-yours` | `broken` | tool error | none | yes |
| `raw-broken-tool-error-github` | `broken` | tool error | `GitHub` | no |
| `raw-broken-ci` | `broken` | CI | none | no |
| `raw-broken-ci-yours` | `broken` | CI | none | yes |
| `raw-broken-ci-github` | `broken` | CI | `GitHub` | no |
| `raw-broken-copilot` | `broken` | Copilot | none | no |
| `raw-broken-copilot-yours` | `broken` | Copilot | none | yes |
| `raw-broken-copilot-github` | `broken` | Copilot | `GitHub` | no |
| `raw-broken-conflict` | `broken` | conflict | none | no |
| `raw-broken-conflict-yours` | `broken` | conflict | none | yes |
| `raw-broken-conflict-github` | `broken` | conflict | `GitHub` | no |
| `raw-broken-setup` | `broken` | setup | none | no |
| `raw-broken-setup-yours` | `broken` | setup | none | yes |
| `raw-broken-safety` | `broken` | safety | none | no |
| `raw-broken-safety-yours` | `broken` | safety | none | yes |
| `raw-broken-proof` | `broken` | proof | none | no |
| `raw-broken-proof-yours` | `broken` | proof | none | yes |
| `raw-broken-step-failed` | `broken` | step failed | none | no |
| `raw-broken-step-failed-yours` | `broken` | step failed | none | yes |
| `raw-broken-round-cap` | `broken` | round cap | none | no |
| `raw-broken-round-cap-yours` | `broken` | round cap | none | yes |
| `raw-broken-commit-refused` | `broken` | commit refused | none | no |
| `raw-broken-commit-refused-yours` | `broken` | commit refused | none | yes |
| `raw-broken-push-refused` | `broken` | push refused | none | no |
| `raw-broken-push-refused-yours` | `broken` | push refused | none | yes |
| `raw-broken-report` | `broken` | report | none | no |
| `raw-broken-report-yours` | `broken` | report | none | yes |
| `raw-broken-other` | `broken` | other | none | no |
| `raw-broken-other-yours` | `broken` | other | none | yes |
| `raw-failed-tool-error` | `failed` | tool error | none | no |
| `raw-failed-tool-error-yours` | `failed` | tool error | none | yes |
| `raw-failed-ci` | `failed` | CI | none | no |
| `raw-failed-ci-yours` | `failed` | CI | none | yes |
| `raw-failed-copilot` | `failed` | Copilot | none | no |
| `raw-failed-copilot-yours` | `failed` | Copilot | none | yes |
| `raw-failed-conflict` | `failed` | conflict | none | no |
| `raw-failed-conflict-yours` | `failed` | conflict | none | yes |
| `raw-failed-setup` | `failed` | setup | none | no |
| `raw-failed-setup-yours` | `failed` | setup | none | yes |
| `raw-failed-safety` | `failed` | safety | none | no |
| `raw-failed-safety-yours` | `failed` | safety | none | yes |
| `raw-failed-proof` | `failed` | proof | none | no |
| `raw-failed-proof-yours` | `failed` | proof | none | yes |
| `raw-failed-step-failed` | `failed` | step failed | none | no |
| `raw-failed-step-failed-yours` | `failed` | step failed | none | yes |
| `raw-failed-round-cap` | `failed` | round cap | none | no |
| `raw-failed-round-cap-yours` | `failed` | round cap | none | yes |
| `raw-failed-commit-refused` | `failed` | commit refused | none | no |
| `raw-failed-commit-refused-yours` | `failed` | commit refused | none | yes |
| `raw-failed-push-refused` | `failed` | push refused | none | no |
| `raw-failed-push-refused-yours` | `failed` | push refused | none | yes |
| `raw-failed-report` | `failed` | report | none | no |
| `raw-failed-report-yours` | `failed` | report | none | yes |
| `raw-failed-other` | `failed` | other | none | no |
| `raw-failed-other-yours` | `failed` | other | none | yes |
| `raw-changed-tool-error` | `changed` | tool error | none | no |
| `raw-changed-tool-error-yours` | `changed` | tool error | none | yes |
| `raw-changed-ci` | `changed` | CI | none | no |
| `raw-changed-ci-yours` | `changed` | CI | none | yes |
| `raw-changed-copilot` | `changed` | Copilot | none | no |
| `raw-changed-copilot-yours` | `changed` | Copilot | none | yes |
| `raw-changed-conflict` | `changed` | conflict | none | no |
| `raw-changed-conflict-yours` | `changed` | conflict | none | yes |
| `raw-changed-setup` | `changed` | setup | none | no |
| `raw-changed-setup-yours` | `changed` | setup | none | yes |
| `raw-changed-safety` | `changed` | safety | none | no |
| `raw-changed-safety-yours` | `changed` | safety | none | yes |
| `raw-changed-proof` | `changed` | proof | none | no |
| `raw-changed-proof-yours` | `changed` | proof | none | yes |
| `raw-changed-step-failed` | `changed` | step failed | none | no |
| `raw-changed-step-failed-yours` | `changed` | step failed | none | yes |
| `raw-changed-round-cap` | `changed` | round cap | none | no |
| `raw-changed-round-cap-yours` | `changed` | round cap | none | yes |
| `raw-changed-commit-refused` | `changed` | commit refused | none | no |
| `raw-changed-commit-refused-yours` | `changed` | commit refused | none | yes |
| `raw-changed-push-refused` | `changed` | push refused | none | no |
| `raw-changed-push-refused-yours` | `changed` | push refused | none | yes |
| `raw-changed-report` | `changed` | report | none | no |
| `raw-changed-report-yours` | `changed` | report | none | yes |
| `raw-changed-other` | `changed` | other | none | no |
| `raw-changed-other-yours` | `changed` | other | none | yes |
| `raw-conflict-tool-error` | `conflict` | tool error | none | no |
| `raw-conflict-tool-error-yours` | `conflict` | tool error | none | yes |
| `raw-conflict-ci` | `conflict` | CI | none | no |
| `raw-conflict-ci-yours` | `conflict` | CI | none | yes |
| `raw-conflict-copilot` | `conflict` | Copilot | none | no |
| `raw-conflict-copilot-yours` | `conflict` | Copilot | none | yes |
| `raw-conflict-conflict` | `conflict` | conflict | none | no |
| `raw-conflict-conflict-yours` | `conflict` | conflict | none | yes |
| `raw-conflict-setup` | `conflict` | setup | none | no |
| `raw-conflict-setup-yours` | `conflict` | setup | none | yes |
| `raw-conflict-safety` | `conflict` | safety | none | no |
| `raw-conflict-safety-yours` | `conflict` | safety | none | yes |
| `raw-conflict-proof` | `conflict` | proof | none | no |
| `raw-conflict-proof-yours` | `conflict` | proof | none | yes |
| `raw-conflict-step-failed` | `conflict` | step failed | none | no |
| `raw-conflict-step-failed-yours` | `conflict` | step failed | none | yes |
| `raw-conflict-round-cap` | `conflict` | round cap | none | no |
| `raw-conflict-round-cap-yours` | `conflict` | round cap | none | yes |
| `raw-conflict-commit-refused` | `conflict` | commit refused | none | no |
| `raw-conflict-commit-refused-yours` | `conflict` | commit refused | none | yes |
| `raw-conflict-push-refused` | `conflict` | push refused | none | no |
| `raw-conflict-push-refused-yours` | `conflict` | push refused | none | yes |
| `raw-conflict-report` | `conflict` | report | none | no |
| `raw-conflict-report-yours` | `conflict` | report | none | yes |
| `raw-conflict-other` | `conflict` | other | none | no |
| `raw-conflict-other-yours` | `conflict` | other | none | yes |
| `raw-rule-tool-error` | `rule` | tool error | none | no |
| `raw-rule-tool-error-yours` | `rule` | tool error | none | yes |
| `raw-rule-ci` | `rule` | CI | none | no |
| `raw-rule-ci-yours` | `rule` | CI | none | yes |
| `raw-rule-copilot` | `rule` | Copilot | none | no |
| `raw-rule-copilot-yours` | `rule` | Copilot | none | yes |
| `raw-rule-conflict` | `rule` | conflict | none | no |
| `raw-rule-conflict-yours` | `rule` | conflict | none | yes |
| `raw-rule-setup` | `rule` | setup | none | no |
| `raw-rule-setup-yours` | `rule` | setup | none | yes |
| `raw-rule-safety` | `rule` | safety | none | no |
| `raw-rule-safety-yours` | `rule` | safety | none | yes |
| `raw-rule-proof` | `rule` | proof | none | no |
| `raw-rule-proof-yours` | `rule` | proof | none | yes |
| `raw-rule-step-failed` | `rule` | step failed | none | no |
| `raw-rule-step-failed-yours` | `rule` | step failed | none | yes |
| `raw-rule-round-cap` | `rule` | round cap | none | no |
| `raw-rule-round-cap-yours` | `rule` | round cap | none | yes |
| `raw-rule-commit-refused` | `rule` | commit refused | none | no |
| `raw-rule-commit-refused-yours` | `rule` | commit refused | none | yes |
| `raw-rule-push-refused` | `rule` | push refused | none | no |
| `raw-rule-push-refused-yours` | `rule` | push refused | none | yes |
| `raw-rule-report` | `rule` | report | none | no |
| `raw-rule-report-yours` | `rule` | report | none | yes |
| `raw-rule-other` | `rule` | other | none | no |
| `raw-rule-other-yours` | `rule` | other | none | yes |
| `raw-github-tool-error` | `github` | tool error | none | no |
| `raw-github-tool-error-yours` | `github` | tool error | none | yes |
| `raw-github-ci` | `github` | CI | none | no |
| `raw-github-ci-yours` | `github` | CI | none | yes |
| `raw-github-copilot` | `github` | Copilot | none | no |
| `raw-github-copilot-yours` | `github` | Copilot | none | yes |
| `raw-github-conflict` | `github` | conflict | none | no |
| `raw-github-conflict-yours` | `github` | conflict | none | yes |
| `raw-github-setup` | `github` | setup | none | no |
| `raw-github-setup-yours` | `github` | setup | none | yes |
| `raw-github-safety` | `github` | safety | none | no |
| `raw-github-safety-yours` | `github` | safety | none | yes |
| `raw-github-proof` | `github` | proof | none | no |
| `raw-github-proof-yours` | `github` | proof | none | yes |
| `raw-github-step-failed` | `github` | step failed | none | no |
| `raw-github-step-failed-yours` | `github` | step failed | none | yes |
| `raw-github-round-cap` | `github` | round cap | none | no |
| `raw-github-round-cap-yours` | `github` | round cap | none | yes |
| `raw-github-commit-refused` | `github` | commit refused | none | no |
| `raw-github-commit-refused-yours` | `github` | commit refused | none | yes |
| `raw-github-push-refused` | `github` | push refused | none | no |
| `raw-github-push-refused-yours` | `github` | push refused | none | yes |
| `raw-github-report` | `github` | report | none | no |
| `raw-github-report-yours` | `github` | report | none | yes |
| `raw-github-other` | `github` | other | none | no |
| `raw-github-other-yours` | `github` | other | none | yes |
| `raw-unknown-tool-error` | `unknown` | tool error | none | no |
| `raw-unknown-tool-error-yours` | `unknown` | tool error | none | yes |
| `raw-unknown-ci` | `unknown` | CI | none | no |
| `raw-unknown-ci-yours` | `unknown` | CI | none | yes |
| `raw-unknown-copilot` | `unknown` | Copilot | none | no |
| `raw-unknown-copilot-yours` | `unknown` | Copilot | none | yes |
| `raw-unknown-conflict` | `unknown` | conflict | none | no |
| `raw-unknown-conflict-yours` | `unknown` | conflict | none | yes |
| `raw-unknown-setup` | `unknown` | setup | none | no |
| `raw-unknown-setup-yours` | `unknown` | setup | none | yes |
| `raw-unknown-safety` | `unknown` | safety | none | no |
| `raw-unknown-safety-yours` | `unknown` | safety | none | yes |
| `raw-unknown-proof` | `unknown` | proof | none | no |
| `raw-unknown-proof-yours` | `unknown` | proof | none | yes |
| `raw-unknown-step-failed` | `unknown` | step failed | none | no |
| `raw-unknown-step-failed-yours` | `unknown` | step failed | none | yes |
| `raw-unknown-round-cap` | `unknown` | round cap | none | no |
| `raw-unknown-round-cap-yours` | `unknown` | round cap | none | yes |
| `raw-unknown-commit-refused` | `unknown` | commit refused | none | no |
| `raw-unknown-commit-refused-yours` | `unknown` | commit refused | none | yes |
| `raw-unknown-push-refused` | `unknown` | push refused | none | no |
| `raw-unknown-push-refused-yours` | `unknown` | push refused | none | yes |
| `raw-unknown-report` | `unknown` | report | none | no |
| `raw-unknown-report-yours` | `unknown` | report | none | yes |
| `raw-unknown-other` | `unknown` | other | none | no |
| `raw-unknown-other-yours` | `unknown` | other | none | yes |

## Test copies

Agents make test copies in `~/.herdr/worktrees/test-copies`, each with a file beside it that says whose it is. [Test copies](../../plugins/workshop/workshop/features/leftovers.md#test-copies) says when the tick removes them. `leftovers.json` in the state folder has the time of the last look and why each copy stayed.

## Temp files

An agent's scratchpad, `<temp>/claude-<uid>/s/<id>/scratchpad`, can hold a build, a `node_modules` copy and downloaded browser libraries: up to 300,000 files, which on a `/tmp` held in memory run it out of inodes. When a run ends, whether it merged, closed or was dropped, workshop removes the scratchpads of its own agents, including those of its talks and of the agents that ran in its after-merge checkout. It finds them from the transcripts: a session counts when any of its environment notes lists the run's folder (from `--add-dir`, compared by where each really is, so a link to it counts), so a session you started yourself in the worktree, and the sessions of another run on the same checkout, keep theirs. A transcript is only a claim, so a scratchpad that a session running now holds, one not given the run's folder, stays even if a transcript here names it, with a `check_failed` event. A session is running now when its record in Claude Code's `sessions` folder names a process that is alive with the same start time, which rules out a pid since reused. The run's own agents may still be open: they count as finished. Where the records can't be read, nothing is removed and a `check_failed` event says why. Doctor's launch check fails when a record lacks a field this reads. It removes only a folder under a `claude-<uid>/s/<id>` of your own in the temp folder, once symlinks are resolved. The folder is moved aside at once and deleted in the background, so a tick isn't held up. A failure shows as a `check_failed` event and never stops the run ending. A dropped run still keeps its worktree, branch and workspace. Runs that ended before this are not cleaned: remove their scratchpads by hand. Set `CLAUDE_CODE_TMPDIR` in the `env` of `~/.claude/settings.json` to put them on disk. The tests clear `workshop-tests-*` folders more than a day old from their temp folder when they start, as a killed run leaves them, including one that holds a folder with no permissions. A root it can't remove is named on stderr, and the tests still start.

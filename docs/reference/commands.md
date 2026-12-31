---
type: Reference
title: "Commands"
description: "Notes on the `workshop` commands, and the JSON the status commands print."
tags: ["commands", "cli", "json"]
status: draft
---
## Commands

A run agent is refused each command that acts for you: those under "Acts for the person" in the `use-workshop` skill, but `follow-up`, and `talk`. It is also refused `herdr pane run`, `herdr pane send*` and `herdr agent prompt`. The Principal and `talk` sessions may run them, and a step can lift some for its own agent ([safety](safety.md)).

Commands that act on a run take the lock in the order they asked, `workshop advance` from an agent included. A command that has to wait says on stderr which command holds the lock, the work item or PR it acts on, and for how long. Where the holder isn't known it says only that workshop is busy. A `workshop refresh` never goes ahead of a command that waits. A tick that finds the lock busy waits its turn for up to 3 minutes, then gives up quietly.

`workshop help`, `--help` and `-h` print the commands and their arguments. Each form has a line of its own, under a heading. There are five headings. The list leaves out the commands that Claude Code runs as hooks. A command with no heading goes under `More`, after the five. [`command_list.py`](../../plugins/workshop/workshop/command_list.py) holds the headings and the hook commands.

A name that is no command gets one line on stderr. It holds the closest command, where one is near. A command with too few words prints its own `--help` on stderr. So does `lead` for a wrong flag. So does `workstream` for a word that is not `on`, `off` or `open`, or for extra words. With no command, the list goes to stderr. Each of these ends with code 2. Some commands check later words themselves and say what is wrong.

`workshop <command> --help` or `-h` prints the forms of that command and does nothing else. For a command that acts, it also says what the command does to a run, which step comes next and how to undo it. That text is the only copy, so the notes below leave it out. In a Principal chat, a hook [shows it at the first use](../../plugins/workshop/workshop/features/first_use.md). `--help` must be the first word after the command. The notes add what the help does not say. They leave out each command from a [feature file](#feature-files). Its notes are on the page beside that file, in [`features/`](../../plugins/workshop/workshop/features/).

### One advance waits at a time

Herdr starts a `workshop advance` each time an agent changes status. A command that a step runs, such as its tests, starts one as it ends. Each `advance` looks at every run, so only one needs to wait.

While one waits for the lock, a second one exits at once with code 0. The one that waits keeps its place and has no time limit. It lives on when workshop stops the command of a step that started it.

A new `advance` can wait as soon as this one has the lock. This one has read no run yet, so no change is lost. The new one joins the end of the line.

If the code of workshop changed during the wait, it starts again on the new code. It then waits at the end of the line. If it can't start again, it says so on stderr and exits with code 1. The next tick picks the runs up.

### When the tick lets go

The tick lets go of the lock at a safe point, which makes a pause. It does so only where a command waits in the line. The tick must also have had the lock for 10 seconds in a row. These are the safe points:

- between two runs, as it moves them on and as it checks their work items
- between two saved merges that wait for checks
- between two of its phases, such as before it starts work items

It never lets go in the middle of one run or one merge. Nor does it between one start and the next. So these can hold the lock for more than 10 seconds. `workshop advance` and `workshop refresh` never let go as they look at the runs.

The tick joins the back of the line, so all that wait go first. Once it has the lock again, it reads each run and saved list afresh. It skips a run whose file has gone. It asks GitHub again for what it read before. It forgets why it held a merge that changed in the pause.

A merge that waits for its checks to start lets go too, even where no command waits. The tick then waits up to 15 minutes for the lock. A change of code or config doesn't end it there.

### When a pause ends the tick

The tick ends in a pause at a safe point where one of these is true:

- it can't get the lock back in 3 minutes
- the code of workshop changed
- `config.toml` says something else than when the tick began, or can't be read

It then starts and merges nothing more, and runs no `tick_ended` hook. It counts as a tick that got no lock. The tick still looks at the backlog, syncs the checkouts and scores. `tick_done` and `tick_last` still run.

### What the logs say about the lock

The log of the tick has one entry on the lock. It reads like `Held the lock for 12.0s, after a wait of 3.0s for it. Longest hold: 8.0s (advance_all 6.0s, resume_answers 2.0s). Pauses: 1`. The first figure is the total time with the lock. `Pauses` counts each time it let go, at a safe point or for a merge.

The brackets list the parts of the longest hold, the longest first. Most are named after a call in `tick()`. `operator_resume` is the loop over `operator.resume`. `setup` runs up to the first call. `wrap_up` runs after the last safe point.

A longest hold of 50 seconds or more also logs one [`lock_held`](events.md) event, with those parts.

The [event log](events.md) has a `lock_waited` line for `advance` and most commands that wait. It gives the command and the seconds it waited, even where it gave up. `workshop finish` logs none, and nor does the tick.

### Feature files

A file in `features/` can hold any of these names:

- `COMMANDS` and `EVENTS`: a dict of name to `Command` or `Event`. Mark a command `reads=True` where it changes nothing, or acts for nobody but the agent that runs it. Run agents are [refused](safety.md#safety) the rest. Two more marks are off by default, and [the next section](#marks-on-a-feature-command) has them.
- `check_settings(table)`: checks the config table with the same name as the file. It returns what is wrong, or an empty string.
- `check_config(cfg)`: the same for the whole config, such as a setting in the table of each repo.
- `doctor(cfg)`: a list of results, printed after those of workshop.
- `consult(engine, cfg)`: work on each tick, outside the lock. A timed tick keeps the result as [a saved look](operator.md#saved-looks). Return only what JSON can hold. A tuple reads back as a list.
- `settle(engine, found)`: gets what `consult` returned, inside the lock. An empty return skips it.
- `tick_ended(engine, cfg)`: work at the end of each tick, inside the lock, once it has started what it can. A tick that [ends in a pause](#when-a-pause-ends-the-tick) skips it.
- `tick_done(engine, cfg)`: work once a timed tick has got to its end, outside the lock. It runs after the look at the backlog. A tick that fails skips it.
- `tick_last(engine, cfg, root)`: work after all else in a timed tick, outside the lock. `root` is the folder of the lock.
- `pr_opened(engine, run, work)`: work as a run opens its PR. Workshop calls it again for a new PR.
- `sent_to(engine, run, step, target, verdict)`: a verdict has sent the work from `step` back to `target`. It is `REJECTED` for your no.
- `prompt_added(engine, run, step)`: text to add to the end of the prompt of `step`, or an empty string.
- `turn_ended(engine, run, step)`: what to tell the agent before its step ends, or an empty string.
- `step_finished(engine, run, step)`: work once a step's agent has finished.
- `step_passed(engine, run, step)`: work when you pass a stopped step by hand.
- `stats_lines(events)` and `stats_figures(events)`: lines for `workshop stats`, and a dict to add to its `--json`.

An error in a hook costs that feature alone. This holds for `consult`, `settle`, `tick_ended`, `tick_done`, `tick_last`, `pr_opened`, `prompt_added`, `turn_ended`, `step_finished`, `step_passed` and `sent_to`. Workshop prints it and logs `check_failed`. For `consult`, `settle`, `tick_ended`, `tick_done` and `tick_last`, a repeat of an error is not logged. Workshop logs again when the message differs, or when it comes back after the hook has worked. An error in `doctor` is a failed result, and the rest still print. An error in `check_settings` or `check_config` stops most commands. Workshop prints the file and the error. `workshop doctor` carries on and shows a failed result. A file that won't import still stops `workshop` commands with its name.

### Marks on a feature command

A new command needs its file in `features/`, a page beside it and a heading. Give it the heading in `HEADINGS`, in `command_list.py`. It needs no edit to `__main__.py` or to this page. With no heading it still runs and `workshop help` prints it under `More`. A test fails until it has one.

- `json=True`: the command takes `--json`. You can type the flag anywhere after the name. The command gets it as its last word. The flag never counts as one of the words the command needs.
- `names_run=True`: the first word is a work item or a PR. The message about the lock then has that word in it. Leave the mark off where a person types free text there.
- `does="..."`: what `--help` prints under the usage. It has three lines, `What it does:`, `Next:` and `Undo:`. Each command that acts must have it, and a test fails without it. The commands in `__main__.py` have theirs in `effects.py`.

Without `json=True`, `--json` stays where you typed it, like any other word.

### Starting work

`workshop tick`: Moves every run on, then starts ready work items while there's room. Those labelled [`priority`](work-items.md#putting-a-work-item-first) go first. It also fast-forwards the main checkout of each repo that is behind GitHub: see [Keep checkouts level](../how-to/run-on-a-schedule.md#keep-checkouts-level). With `install` in `[operator] act`, it [installs a new `main` of workshop](../../plugins/workshop/workshop/features/install.md) last.

`workshop start`: Starts the work items you list now, in the order given. `--over-cap` skips the last-editor check but not the one for [size and risk labels](work-items.md). It applies to every work item in the call, and so does `--restart`. A restart writes the brief again from the work item. It tells the planner to plan afresh. Each work item takes its own turn at the lock. One that fails is named with its reason, the rest still start, and the command exits 1. From the Principal, with `max_active` runs going, it [queues the work item](../../plugins/workshop/workshop/features/without_me.md#a-start-by-the-principal-with-every-slot-taken) and refuses `--restart`. `--over-cap` doesn't lift that.

`workshop prepare`: Grills you on a work item, then writes what you agreed to it. Words create the work item first: see Backlog. Yours and the Principal's: other agents are denied it, as it rates the work item as yours. [The command checks this too](safety.md#checks-where-the-act-happens), so a run agent can't get past with a script.

`workshop follow-up`: Files a work item for work left out of a run. It goes to the same source as the old one: Jira, GitHub or markdown. A `command` source can't file one. The first line of the file is the title, the rest the body. Lines under the title can set `parent: <key>` or `parent: none`, `size:` (a choice of `[jira] estimate`, else `S`, `M` or `L`), `risk:` (`low`, `medium` or `high`) and extra `labels:`. Where the repo has [`needs_labels`](work-items.md) on, it needs both a size and a risk. Only Jira reads `parent:`. With no `parent:` line, Jira keeps the parent of the old work item. With a markdown source, workshop puts the new one in `held/`. It drops the size, risk and labels there. On every source, the new body says which work item it came from. Jira also links the two. The new work item is not queued. Any agent you talk to runs it when you ask for a follow-up, as agents never see the Jira token.

`workshop refresh`: Reads work item comments on stopped runs, and saves the backlog and PR snapshot, without starting anything new. It also asks GitHub for a new [shared read of the open PRs](../../plugins/workshop/workshop/features/github_limit.md#one-read-of-the-open-prs-serves-focus-and-the-tick).

`workshop sweep`: Runs a sweep now: see [Maintain](../how-to/run-on-a-schedule.md#maintain).

`workshop fix-ci`: Fixes the failing CI on your PR: see [Fixing CI on your PR](../how-to/review-a-pr.md#fixing-ci-on-your-pr).

`workshop fix-conflict`: Merges the base into your PR where the two clash: see [Keeping a PR green](../how-to/review-a-pr.md#keeping-a-pr-green).

### Reading runs

`workshop explain`: One run in detail.

`workshop list`: The work items each repo has ready.

`workshop board`: Draws [the board](board.md). `prefix+shift+b` in herdr opens it in its own workspace.

`workshop finish`: Ends a review from its workspace, on `prefix+shift+u`: see [the board](board.md).

`workshop needs-you`: The full list, so it has the runs under Needs you, With the Principal, Merging by itself, On hold and Snoozed: stopped ones, and ones waiting for you to finish, and what to do. Yours come first, then the Principal's and those with nothing to do yet. A settled run, such as a helper waiting on a PR that has merged, is left out. Then each go on a merge that ended without you asking, with its PR and why, until the PR merges or closes or you go again. Then each [red base](../how-to/deploy.md#deploy), with the last merged PR that turned it red. Then each pair of [open PRs that conflict](../../plugins/workshop/workshop/features/merge_clash.md), and each pair it couldn't test. Last comes [each open decision](../../plugins/workshop/workshop/features/asks.md) with its number and title. Each entry has its title and full link, where workshop has saved one. No link is printed twice.

`workshop needs-you --tonight`: The list to clear before you stop for the day. It holds your open decisions and what will need you later. See [the list for the night](../../plugins/workshop/workshop/features/tonight.md).

`workshop review`: A run opens its own review when its PR is ready.

`workshop pr-context`: Writes `pr-context.md` in the run folder: the checks, CI started by hand, every review thread and whether it's resolved, and the comments. Your review runs it, as agents can't read threads themselves.

`workshop answers`: Every answer you've given a run, newest first: see [The Operator](operator.md#the-operator).

`workshop sample`: Saves one reading for the Usage tab. Its timer does this every 5 minutes, and once a day also looks whether the installed workshop is behind `main`.

### Answering a stop

Each kind of stop takes the commands that fit it:

| Kind of stop | Commands |
| --- | --- |
| A gate | `approve`, `send-to` |
| A gate that names no step for a change | `approve`, `send-to` |
| A question | `answer` |
| A question a review asks before it ends | `answer`, `send-to` |
| A question a step ends with | `answer`, `retry`, `override`, `send-to` |
| A prompt in the pane of the agent | `retry`, `override`, `send-to` |
| A failure | `retry`, `override`, `send-to` |
| A diff to a protected file | `apply-edit`, `retry`, `override`, `send-to` |
| A page that waits to be published | `published`, `retry`, `send-to` |

Of `approve`, `send-to`, `answer`, `retry` and `override`, workshop refuses any the row lacks. It changes nothing and prints the commands that fit. The board, the cards and `/ai` comments go by the same table, which is `FITS` in `stops.py`.

A row is the most a stop takes. Workshop leaves out `override` where a pass by hand can't take the step. A gate that names no step takes `send-to` with a note alone. At any other stop, workshop leaves out `send-to` where no step can be named, such as at a second check. A run that waits at a gate can't take `retry`. If no command is left, use `drop`.

- The kind comes from the state, step and [reason code](run-files.md#what-reads-the-reason-code) of the run, never from the text of the stop.
- A stopped agent step with the code `question` is one of two kinds. Where the step was still under way, it is a prompt in the pane. Else the step ended with a question. Any other run with `stop` in `held_as` is a failure.
- A run stopped for spend is a failure too. So is a wait that no agent can read an answer to.
- A question counts as one a review asks only where that review can send work to the build. A gate names no step for a change where the pipeline sets none.
- Only you clear a stop for files a read-only step changed. There, workshop refuses [each command of the Principal or a workstream Lead that could clear it](operator.md#changes-left-by-a-read-only-step), `rethink` included.
- A [stop for spend](cost-and-trust.md#cost) is yours to clear. There workshop refuses each command of the Principal or a workstream Lead that could clear it. `drop` and `merge-listed` are two of them. An agent can still [clear this stop on purpose](safety.md#checks-where-the-act-happens).
- Every other command keeps its own rules, such as `talk`, `hold` and `rethink`.

`approve`, `send-to`, `answer`, `retry`, `override` and `merge-listed` check the stop again under the lock. So does `decide`. If the run has moved, they send nothing and say so. [An answer lands on one stop](../../plugins/workshop/workshop/features/asks.md#an-answer-lands-on-one-stop) says what counts as moved and what the board checks.

Only the Principal can run `workshop prove` and `workshop figure`. See [the start of a release step](../../plugins/workshop/workshop/features/release_steps.md).

`workshop approve`: At the gate of an [analysis report](pipelines.md#analysis-work-items), places replace where it goes, split by `;`. At the gate of a plan, you can add the words of [the option the plan is built on](../../plugins/workshop/workshop/features/gate_pick.md#your-pick-goes-to-the-next-agents). The label of an option that says yes, such as `Start building`, works as a bare `approve`. At a `release` gate you can also give `Waiting on data`. The same goes for checks left after the merge. The run then moves to With people until you approve it. Any other words approve nothing. [How typed words pick an option](#how-typed-words-pick-an-option) has the rule for each way to answer.

`workshop send-to <key> <step> "<note>"`: [Moves a run to a step you choose](../how-to/send-work-back.md#sending-work-back). It sends work back from a gate, a stop or your review. It also [sends a stopped run on](../how-to/send-work-back.md#sending-a-stopped-run-on) to a later step. A refused step changes nothing, and the message says why.

`workshop send-to <key> "<note>"`: Says no at a gate that names no step for a change. Put the note in quotes. The run stops with your note. A sweep proposal is different. There `n` skips it for good. Any other note guides the agent.

`workshop answer`: Where the step ended with the question, your words go in its prompt. An agent still in its pane gets them there, unless [a prompt is up](#a-prompt-in-the-pane). If another step has to run first, your words wait for the step that asked. Every gate refuses it, and the message gives the `approve` or `send-to` for your words.

A run that [waits for data](board.md#what-waits-but-not-for-you) isn't stopped. It takes `retry`, `drop` and `override`. `retry` looks at once and keeps the count of tries. `drop` ends the looks and leaves the run merged. A run at twice its budget still stops. [Deploy](../how-to/deploy.md#deploy) says how often it looks.

`workshop retry`: Where a `ci` step stopped because someone else pushed, it takes the PR's head as it is and watches its checks. If the fix hasn't been pushed, workshop first merges that head into it and pushes. It waits for your go where [the push changes check config or weakens a test](../how-to/review-a-pr.md#keeping-a-pr-green). Where a talk has your yes and the write to the work item failed, a retry with no note finishes that write from the saved report. With a note, the talk goes on, and nothing is written until your next yes. A retry accepts [changed hooks](safety.md#safety) only where it [counts as yours](../../plugins/workshop/workshop/features/without_me.md#how-workshop-knows-a-command-is-yours).

`workshop rethink`: At a review's round cap, the prompt of `build` gets the open findings and what each round tried. Short of the cap, workshop writes the brief again. The run can then be at work, stopped or at a gate. At a gate, [no Claude session can run `rethink`](../../plugins/workshop/workshop/features/without_me.md#settling-a-gate-on-your-click). Your note goes to the planner. Edits with no commit stay in the worktree. Short of the cap, it refuses a run with a commit. It also refuses a finished run or one on a PR.

`workshop override`: Works on a stopped agent or command step, or a `ci` step that stopped while watching checks. [Pipelines](pipelines.md#pipelines) says what it does at `proof`.

`workshop drop`: [Answering](workflow.md#answering) says what counts as work that keeps the worktree. A worktree that another run uses stays too.

`workshop tidy`: A dropped run goes by the same rule as `drop`, its local branch included. A merged run keeps its worktree too for [work `git status` can't see, or a branch outside `workshop/`](workflow.md#answering). If you removed the worktree yourself, it clears it from the run. It prints the ref of each [commit it saved](../../plugins/workshop/workshop/features/leftovers.md#commits-that-workshop-saves).

`workshop cause`: Tags why your latest your-review send-back came back, from `missed requirement`, `wrong approach`, `tests`, `scope`, `style or conventions`, `docs` and `other`, one or several. A word outside the list counts as `other`. With no cause, a cheap read of your note suggests one and prints the command that confirms it. The send-back never waits on this. `stats` counts the causes.

### How typed words pick an option

To pick an option, type its full label. You can leave out what workshop adds, such as `(recommended)` or `(starts the build)`. On options that workshop writes, leave out the gain and cost too.

The first part of a label picks nothing, so `Use it` doesn't pick `Use it. Quick`. The question box differs only where it shows that first part as the label.

Workshop first looks for your text letter for letter. If no option has it, capitals and the end mark don't matter. Words that fit two options pick neither, unless both send the same thing.

There is one exception, at the gate of a plan. The option the plan is built on can have the same words as the gate's own yes, such as `Start building`. Type those exact words and workshop picks the option the plan is built on. Either one says yes.

| Where you type | Words that name no option | Words that fit two |
| --- | --- | --- |
| `approve` | Refused | Refused |
| `send-to` and the board | Sent as a change | Sent as a change |
| The question box | Nothing is saved, unless they start `Send back:` or `places:` | Nothing is saved |
| The Principal chat, as [`42 <option>` or `#12 <option>`](../../plugins/workshop/workshop/features/typed_go.md) | Nothing is saved | Nothing is saved |

- What `decide` does with your words is under [Answering by number](../../plugins/workshop/workshop/features/asks.md#answering-by-number).
- In the question box, start a change with `Send back:`. [Settling a gate on your click](../../plugins/workshop/workshop/features/without_me.md#settling-a-gate-on-your-click) has the whole rule.
- `approve` also takes the places of an analysis, and the picks for all the questions of a gate.
- Where a gate asks several questions, the label of one yes approves nothing.
- The Principal can add `(Recommended)` to a label in the box. Workshop then reads your click with the mark and without it. Where only the first is a yes and the second is another option, it saves nothing.

### A prompt in the pane

An agent can be at a prompt in its pane, such as one for a permission. herdr then passes on none of your words. Workshop looks for that first. It refuses your `answer`, `retry` or comment and saves nothing.

- Where the prompt stopped the run, answer it in the pane. The run carries on once the agent finishes, unless it is on hold.
- At any other stop, answer the prompt in the pane. Then send your words again.
- A `retry` that starts a new agent is taken, and that agent gets your note. While an answer is queued, workshop still refuses a `retry` to the agent at the prompt.
- An answer already on its way, such as a queued one, is kept. The run stops at the prompt. Once you answer it and the agent finishes, workshop sends the answer.
- An offer to teach auto mode doesn't count, as workshop closes it.

### Merging and PRs

`workshop ci`: Starts the repo's `ci_by_hand` command, or else its `ci` command, on the pushed head of the run's branch.

`workshop merge`: Merges your PRs one after another, as `M` on the board does, each only at commit `sha`, or else at the one its checks are read at. A word after a link that isn't a link is the sha for that PR. Each takes its own turn at the lock. One that fails is named with its reason, the rest still run, and the command exits 1. A draft named here is marked ready first. The command then ends, and the reply says the merge waits for its checks. Workshop [looks again](../../plugins/workshop/workshop/features/merge_wait.md) after 90 seconds, then merges it once nothing holds it. `merge-listed` waits the same way, and answers its run once the merge ends. A PR behind its base that [has to catch up](../how-to/deploy.md#deploy) is brought up to date first, and merges once its checks pass. Where the base requires checks, [only those hold the merge](../how-to/deploy.md#deploy), and one still running refuses it. The reply lists any other check still running. A [red base](../how-to/deploy.md#deploy) refuses the merge.

`workshop merge-cancel`: It exits 1 where no merge of the PR waits. `needs-you` holds no notice of a merge you ended.

`workshop merge-after`: An order can be a build a design waits for. The detail on the board shows it. While an order stands, `workshop merge` and `M` refuse the PR of its run. They refuse any PR above that one in its stack too. GitHub itself never checks the order.

### The Operator

`workshop decisions`: The standing decisions the Operator proposes: see [The Operator](operator.md#the-operator).

`workshop reconcile`: The notes proposed for the open parts of a workstream when another part merged or changed: see [Reconcile on merge](operator.md#reconcile-on-merge).

`workshop follow-ups`: The follow-up work items the Operator drafted from the findings of merged runs: see [Follow-up work items](operator.md#follow-up-work-items).

`workshop workstream`: The Lead for the workstream a work item is in, with a cap of 5 dollars by default: see [The Lead](operator.md#the-lead).

### This machine

`workshop doctor [--no-launch] [--probe]`: Finds what would stop a run. It prints each result as it gets it. Each `ok` line says `passed` right after the name of the check. Doctor lists what it can't test once, after the results. You have nothing to fix there. It checks four repos at once, so lines from different repos can mix. Launch checks then run one at a time. It prints the [profile table](pipelines.md#pipelines) once, as `profiles`. For each cell, that table has the line most often found among your repos. A repo with `pipeline` set is left out of that count, unless all have it. Under the name of each repo, it prints only the cells that differ. It lists herdr, `wt`, hunk and `gh` each with its path, version and the minimum in `pins`, and fails a herdr, `wt` or `gh` that is missing or older than its minimum, and a hunk older than its minimum. A missing hunk, or a version it can't read, only warns. It lists the three [scanners of the `security` step](pipelines.md#pipelines). `gitleaks` must be on your `PATH`. `zizmor` and `ruff` need `uvx`. Where one can't run, doctor adds a note and still passes. It marks each tool and part of the install as `required` or `optional`. [What you go without](install.md#what-you-go-without) lists the optional ones. A missing one passes, and so does one it can't check. It fails where `~/.local/bin/workshop` is missing or points at nothing. With no `git`, it skips most checks on each repo. With no config file, it checks the tools, then fails with the command that copies the example. It then checks that `api.github.com`, and the Jira host where one is set, resolve. Where one doesn't, a line names it and your nameservers, and the checks that need it are skipped. It checks that each repo's checkout is trusted in Claude Code, and runs each repo's `preflight`, launches a real agent, which also shows a change in Claude Code that would fool one, and probes each model the pipelines name. It warns when the installed workshop is behind `main`, with the title of each commit it lacks and `workshop update`, which installs them. It lists the work item writes in `pending.json` still being retried, and fails on one given up on. It lists the work items still [quarantined](../how-to/send-work-back.md#a-work-item-that-keeps-failing), with why each run stopped. It warns (an `ok` line with `warning:` after `passed`) when the filesystem holding `/tmp`, or your Claude settings' temp folder, is over 80% full by inodes or by space, naming both figures, and suggests `CLAUDE_CODE_TMPDIR` where `/tmp` is held in memory. Its launch check also fails when the agent's transcript lacks the environment note with `scratchpadDirectory`, which the cleanup below reads. `--no-launch` skips the last two, and the `models` line then reads `skip`. `--probe` starts one haiku agent as a builder's step does (the run folder added, a prompt read from a file) and has it write a file, which costs one small turn. It also plants a hidden test and has the agent `cat` it, and fails where that isn't refused or the file's contents reach the agent. It reports the time to take the prompt and the turn, and fails with the screen on a trust prompt or plan mode. Run it after an upgrade of Claude Code or herdr. For each repo on GitHub it asks, with your login, whether a check is required on the base by a ruleset or by classic protection. With none, it warns that a red PR could merge, and fails where `merge = "admin"` is set, unless the checkout has no workflow files. A call it can't read warns that it can't tell. It also warns where GitHub keeps a branch after its PR merges, with the `gh repo edit` command that turns that off. Where GitHub gives no answer on the setting, it says it can't tell. Neither fails doctor. For a repo with [`auto_approve`](cost-and-trust.md#auto-approve-eligibility) on, it warns where marking a PR ready could merge it. With an [agent token](safety.md#a-token-that-cant-act-as-you) set, it checks that too. With a read-only token set, it checks that the token reads each repo and that GitHub refuses it a push, a label and a pull request, warns 14 days before it expires and where others can read its file, and that git uses it. With any token set, the launch check, or `--probe` for a builder, fails where the agent holds a token in its environment. It fails too where `gh` or `git` there would use the wrong one. It warns where the read-only key is set without `agent_token_file`, as builders then use your full `gh` login. With a Principal token set, it checks that the token reads each repo and allows a push dry run, and warns 14 days before it expires and where others can read its file.

`workshop update`: Moves the installed clone to the tip of `main`, fast-forward only, and runs its `install.sh`. It then runs the new commit's `workshop doctor --no-launch` as a new process. If the install or the doctor fails, it resets the clone with `git reset --keep`. That goes to the commit it came from. It installs that, says why and exits non-zero. It does not reset or install where `HEAD` holds [a commit the tried one lacks](../../plugins/workshop/workshop/features/install.md#what-fails). It reads the checks of the commit it will install, and installs that commit, not a later one. A [proven commit](../../plugins/workshop/workshop/features/install.md#a-proven-commit) doesn't wait for them. Once it installs, `workshop update` prints whether the commit was proven or waited. It records the commit it installed, in full, once the doctor passes, and compares `main` with that record, so an update cut off by Ctrl+C or a kill is installed again by the next run, and the daily look and `workshop doctor` count the commits after that record as not installed, so the board offers `u`. It counts as nothing to update only where the clone is at `main` too. Before the merge it saves the commit to go back to and the commit it tries, where there is no record the commit the clone is on. A failed update goes back to that saved commit where the clone sits on a cut-off commit, so it never goes back to one whose doctor never ran. A copy with no record counts as installed at its commit only if `install.sh --check` passes. A clone pulled and installed by hand shows as behind until the next update records it. A command that exits non-zero, silent or not, counts as failed. It holds the lock from the first check to the end and never waits for it. [A run format it does not know](run-files.md#the-format-number-of-a-run) does not stop it. Any command that gets the lock after the update changed the code on disk does nothing and leaves the work to the next tick or run. The exception is the record of an act already done, such as a review posted to GitHub, which always runs. It refuses, with the reason on stderr and nothing changed, when: another checkout runs it, the clone is detached, on another branch or has local changes (an untracked file counts), `main` has commits of its own, a tick or another command holds the lock, an agent of any run not done is working or blocked, or `herdr` can't say, a check on `main` is red, or the commit is not proven and its checks haven't all passed. A failed update job of Dependabot [doesn't count as a check](../how-to/deploy.md). Alone, it leaves no checks. With nothing to update it says so and installs nothing. Start it yourself, or press `u` on the board. The `sample` timer and the agents never start it. With `install` in `[operator] act`, [the tick installs too, by its own rules](../../plugins/workshop/workshop/features/install.md). Reopen the board after, as it runs the old code. `workshop update` loads no feature file. A broken one can't stop you installing the fix. In [a copy that herdr installed](install.md#workshop-alone) it changes nothing, and names `herdr plugin update workshop`. The tick installs nothing there either.

`workshop reset-auto <repo> <source>`: Use it on the [auto-approve record](cost-and-trust.md#auto-approve-eligibility) of a source, such as after a revert. Yours alone: every agent is denied it.

`workshop suite [--files] -- <command>`: Runs a full test suite when no other one is running on this machine. With `--files`, it runs named test files. They can wait for cores but never for the line. Both take [cores from the pool](#sharing-the-cores). Passes on the output and exit code of the command. The line is one for every repo and worktree, in `~/.local/state/workshop-suite`. The wait can be long, so run it in the background where the caller has a time limit. The `qa` step waits in the same line, and its time limit starts when its turn does. A full `./lint.sh` waits in that line too. `./lint.sh <files>` and the `test` and `preflight` commands of a repo don't. If the running suite starts `workshop suite` again, that one runs at once. The line is free once the command ends, even if workers it started still run.

`workshop suite` checks how a command starts. It takes these starts:

- `pytest`, `bats`, `npx`, `uvx` or `./lint.sh`
- `npm test`, `npm run`, `uv run` or `poetry run`
- `python -m pytest` or `python -m unittest`, where `python` can be a path or a version such as `python3.12`
- `bash` or `sh`, then at once the path of a script, which holds a `/` or a `.`. A flag before the path is refused, as in `bash -e ci.sh`

It refuses any other start with exit code 2 and lists these. Put a suite such as `cargo test` in a script and run that with `bash`. It reads nothing after the start, so any flag or test filter gets through. [Deny rules on `uv run` and `uvx`](safety.md#what-an-agent-is-kept-from) apply after `workshop suite` too. Those rules can't see inside a script.

`workshop suite` stops a command that makes no progress for 3 minutes. The wait in line does not count. No progress means two things at once, for the command and every process under it. They write nothing, and they use less than 1% of one core. `workshop suite` also stops a command that has had the line for 45 minutes, busy or not. `qa` has no such limit. It has [its own time limit](../how-to/write-a-qa-command.md#writing-a-qa-command).

Either stop ends only the command and the processes under it. The command you pass ends at once, so its own traps do not run. Each process under it gets up to 30 seconds to clean up. The traps of a `qa` command do run. The exit code is 192, with one line on stderr that says why. At a shell prompt, you see a paused job and exit code 147 instead. The command ends all the same. The event `suite_hung` holds the run, the program, the seconds it had the line and which limit it passed. A command that waits in silence on a remote service looks hung. Set `WORKSHOP_SUITE_IDLE` to more seconds for one of those, or to 0 to turn this stop off. `WORKSHOP_SUITE_LIMIT` sets the total limit in seconds. At 0 there is none.

A `<key>` can also be `repo/key`, as the board names runs, which you need when two repos each have a run with that key.

### Sharing the cores

A test run through `workshop suite` takes cores from one pool first. [`test_cores`](config.md#top-level-keys) sets the size of the pool. A run keeps to its cores until the command ends, even if its workers still run.

`qa`, `proof`, hidden tests and finding tests take cores by themselves. The hidden tests of a proof take their cores once. One command keeps them and runs each test in turn. It asks for as many as one test would. A hook refuses an agent [common and listed test commands](safety.md#an-agents-test-commands) outside `workshop suite`. Named test files run like this:

```bash
workshop suite --files -- uv run pytest -n 4 tests/test_x.py
```

- A full suite waits for 4 free cores, or fewer where fewer are open to it.
- Named files start with 1 free core or more. They ask for the count in `-n` or `--jobs`, else 4. Inside `sh -c`, which is how `qa` runs, only the options of `pytest` and `bats` count. A `tail -n 5` there asks for nothing.
- `-n auto` starts one worker for each core of the run. A higher `-n` or `--jobs` is cut to that count.
- The [top item](../../plugins/workshop/workshop/features/focus.md#what-workshop-focus-says) goes first, then the rest in the order they came. While it has a live run, all others share half the pool.
- A run inside another uses the cores of the outer one.
- Tests in a [test copy](../../plugins/workshop/workshop/features/leftovers.md#test-copies) count for the run given to `workshop test-copy`.

No time limit of a step counts a wait, but the `timeout` of an [extra reviewer](../../plugins/workshop/workshop/features/panel.md) does. The report of the step says how long the wait was. Where the files of the pool can't be used, no test starts. Workshop never stops a `--files` run for a stall or for total time.

These get past part of the cap:

- A script that sets its own `PYTHONPATH` can start 16 workers of `pytest` on 4 cores. The run still keeps to those cores.
- A full path to `bats` passes the cap on `--jobs`. The run still keeps to its cores.
- A test run in your own shell takes no cores without `workshop suite`.

### JSON output

`needs-you`, `explain` and `list` take `--json`, before or after their other words, and print one JSON object. So do [`status`](../../plugins/workshop/workshop/features/status.md#json-output), [`stats`](../../plugins/workshop/workshop/features/stats.md#json-output) and [`catch-up`](../../plugins/workshop/workshop/features/catch_up.md#json-output), with their fields on their own pages. A session that drives workshop reads these rather than the text, which changes its wording. The `use-workshop` skill (see [Install](install.md#claude-code)) tells such a session which commands only read and which act for you. New fields may be added. A field changes name only when workshop renames the thing it holds. The old name then stops working. Every other field stays.

Every run has the same fields wherever it appears: `repo`, `key`, `label`, `state`, `held_as`, `step`, `reason`, `held`, `pr`, `outcome`, `outcome_text`, `left_as`, `branch`, `worktree`, `begun`, `your_turn`, `waits_on`, `held_since`, `hold_reason`, `unread_note`, `waiting_for`, `progress` and `next_look`. The last three are for a run that [waits for data](board.md#what-waits-but-not-for-you). `next_look` is in seconds since 1970. Any other run has `""`, `""` and `0.0`.

A run has ended where `outcome` has a word. `left_as` can have one before that, as with a green fix or an open talk. For each word in the two fields, see [The outcome of a run](run-files.md#the-outcome-of-a-run).

| Command | Top-level keys | Each entry |
|---|---|---|
| `needs-you --tonight` | `decisions`, `ahead` | `decisions`: as in `needs-you`, plus `prs` (the full link of each PR to act on, such as one to merge, or empty). `ahead`: `ref`, `title`, `link`, `steps` (the names of the steps only you can settle), `may` (those of them that only some runs reach) and `pr` |
| `needs-you` | `decisions`, `runs`, `dropped_merges`, `red_bases`, `clashes`, `untested` | `decisions`: `number`, `title` (12 words at most, blank where there is none), `link` (see below), `kind` (`stop`, `gate`, `queue`, `suggestion`, `talk`, `draft`, `merge`, `lead`, `red`, `review`, `fix`, `respond` or `ready`), `ref`, `reference` (changes with the stop and its card), `ask`, `place` (such as `2 of 3`), `why_now`, `background` (with [what a gate adds](../../plugins/workshop/workshop/features/question_guard.md#the-background-of-a-gate)), `options` (each a `number` and `text`), `recommendation` (`option` and `why`, with no option where there is no reason), `holds_up` (blank where nothing else waits), `also` (what comes after the pick), `questions` (each question of a stop that has several, else empty), `holds` (the work items [it holds up](../../plugins/workshop/workshop/features/asks.md)), `since`, `choice`, `your_key`, `owner` (`person`, `principal` or `none`) and `owner_why` (see [who settles each one](../../plugins/workshop/workshop/features/asks.md#who-settles-each-one)). `runs`: the run fields, `title`, `link`, `next` (what to do) and `choices`. `dropped_merges`: `pr`, `title` and `why`. `red_bases`: `pr`, `title` and `why`, for the last red merge on each base. `clashes`: `prs`, `titles` (one for each of `prs`, in that order), `files` and `merge_first`. `untested`: `prs`, `titles` and `why`. Both are on the page of [the trial merge](../../plugins/workshop/workshop/features/merge_clash.md) |
| `explain` | the run fields | Also `files` (`folder`, `work_item` for the path of `work-item.md` and `reports` for the path of the report of each step), `why`, `next`, `report`, `choices`, `left_alone`, `passed_lines` (each a `line` and your `note`), `left_out` (each a `run`, `path` and `why`), `design_note` (`by`, `round` and `text`, or empty: see [design note](../../plugins/workshop/workshop/features/design_note.md)), `own_rework` (why a [rework started with no yes](../../plugins/workshop/workshop/features/own_rework.md), or empty), `second_check_waits` (why the [second check](../../plugins/workshop/workshop/features/second_check.md#the-second-check) waits while the run fixes a conflict, or empty), `pane`, `agent`, `step_pane`, `step_agent`, `events` and `cost` |
| `list` | `repos` | Per repo: `ready` (keys) and `error` (empty unless a source failed). With [several sources](work-items.md#several-sources), `ready` still lists what the others have |

`link` is the full link of the work item for a delivery. For a decision or a run on a PR, it is the link of the PR. A Markdown work item gives its path. A question of the Principal that holds up one work item or PR has the title and link of that one. With none or several, `link` is `""`. It is `""` too where workshop has saved no link. Workshop reads it from saved files and asks neither GitHub nor Jira.

`choices` is `{"options": [{"label", "command", "words"}], "typed": {"label", "command"}}`: the commands that answer a stop. `cost` is `{"rounds": [{"step", "turns", "tokens_in", "tokens_out", "minutes", "usd"}], "total": {...}}`, with `usd` null where a round has no price.

A run with `wait` in `held_as` stopped as planned, at a gate, with a question or for spend (see Cost). One with `stop` stopped because something went wrong. Neither counts towards `max_active`, so agents can keep starting work items while your pile grows. `max_waiting` stops that: with that many items waiting on you, no new work items or sweeps start, and the board says `held`. Reviews and replies you start yourself still run. It's off by default.

While the load on the machine is above `max_load`, no new work items or sweeps start. The PR watch starts no fixes then either. Second AI reviews wait too, and so do the replies to what they find. The load is the average over the last minute. `workshop status` says so on one line, `held new work items`, and the board on its bottom line. Runs under way and your own `workshop start` go on. It's off by default.

`max_open_prs`, in a repo's table, limits the PRs rather than your pile: while that many of the repo's delivery PRs are open and unmerged, drafts included, the timer starts none of its work items, and `workshop status` says why. It's counted from workshop's run files, so a run still on its way to a PR, or whose reviews aren't over, doesn't count yet, and as many as `max_active` can start below the limit. Sweeps, reviews, replies, fixes and your own `workshop start` still run. It's off by default.

`overlap_waits_for`, in a repo's table, holds back a queued work item whose plan names the same part as a started delivery. The [`FILES:` line](pipelines.md#pipelines) says how a plan names a part. A bare path is the whole file, and so is each entry of a design talk's list. With `"merge"`, the work item waits until that PR merges. With `"pr"`, the default, it waits until the PR is open, drafts included, and [its reviews are over](pipelines.md#the-draft-pr-opens-before-the-reviews). A queued work item gets its list of files from its design talk. A started run uses the `FILES:` line of its `tasks` step. That begins once the plan is `READY` and past any gate. Until then, or with no usable line, its talk gives the list. A work item with no talk list starts, and lists its files at `tasks`. If another run is building a part it names, or listed it first and waits too, it waits there with no slot held. It goes on by itself once that PR merges or opens, and `workshop override` ends the wait. The pass covers the runs it waits for at that time. It lasts until `tasks` writes a new plan. Take a run at a gate after `tasks`. While it has no code, it holds nothing. No run waits for it, started or queued. Once you approve it, it keeps its old place in line. It also waits for any run already building the same parts. A design talk makes no difference. A run has code once its branch is past the base. An open edit counts too. Where git can't say, the run counts as having code. A new plan from `tasks` is checked for shared parts too and keeps its place in line. A run stopped for you holds nothing after an hour, started or queued. Stopped means held or at a gate. The rule applies to `priority` runs too. It also applies with `"merge"`. The hour counts from the latest stop. The run holds again once you answer it or it runs. A dropped or closed run holds nothing, and neither do reviews, replies, fixes, sweeps, talks or analysis runs. A work item never waits on the runs below it in its stack, and a run that waits after `tasks` skips the ones above it too. `workshop status` and the Backlog give the run it waits for and the shared path or part. For a started run, `workshop explain` and the board give them too. Your own `workshop start` skips the check at the start, but a work item with no talk list still waits after `tasks`.

`never_holds`, in a repo's table, lists files and parts that never hold a run, such as `["store.py#Run", "docs/**"]`. An entry with no folder matches that file name in any folder. One with a folder counts from the repo root, and a folder ends in `/`. In a pattern, `**` crosses folders and `*` stays in one name. An entry for `store.py#Run` covers `Run.pr` too. Name a whole file to cover each of its parts. Two runs that share any other part still wait. An entry for one part has no effect where both runs list the whole file. They still wait.

`workshop explain` names each shared part that held nothing. It gives the other run and the reason. In JSON this is `left_out`: a list of `run`, `path` and `why`, where `why` is `listed`, `new` or `stopped`. `listed` means the path matches `never_holds`. `new` means the other run only adds that [field, method or row](pipelines.md#pipelines) to a class or dict. `stopped` means the other run had been stopped for an hour.

Until a started run leaves `build`, the parts in its plan can hold others. A run at a gate with no code is the exception above. After that, only the parts its branch changes can, whatever either list named. This stays true if a later step sends the run back. A new commit is seen at the next look. Uncommitted work brings the plan back, as do new files. The committed parts still count with it. A branch with no change past its base also brings the plan back, as after a stash of all its work. In Python and shell, a changed import or blank line is no part. So runs that change only those don't hold each other. A checkout that is off the branch of its run also brings the plan back. Where the diff can't be read, `check_failed` says why. The plan then counts, plus any parts read before. The same rule picks the parts of the run that waits. A failed read is tried again at the next tick. The git calls that check a checkout have a time limit. The reason says `has changed` for a diff and `plans to change` for a plan. It says `has no written plan yet` where that run has no finished plan. The path then comes from an older list. Each tick checks again, and the hold ends once the plan leaves the path out.

Before a work item starts, a tick checks the pipeline, prompts and git identity of its repo. One that can't start doesn't stop the others. Workshop tries it again each tick. `workshop status` and the Backlog say why.

A work item labelled `priority` starts before the others and goes ahead of shared files. See [Putting a work item first](work-items.md#putting-a-work-item-first). `workshop status` lists a run waiting on files as `held` and says how long. In JSON, `waits_on` is the key it waits for. `held_since` is the start of the wait, in seconds since 1970. A run that waits on no files has `""` and `0.0`. A run that [waits for its base](../../plugins/workshop/workshop/features/red_base.md) is one case apart, with a `held_since`. The `held` field is separate.

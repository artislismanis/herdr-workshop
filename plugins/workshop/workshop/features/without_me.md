## Queueing and merging without a person

Each repo says which work items the Principal or a talk may queue. It also says which pull requests workshop merges without asking you. The table goes in `config.toml`. Without it, both wait for you in that repo.

```toml
[operator]
act = ["merge-finished", "merge"]

[repos.my-app.without_me]
queue = ["S-low", "S-medium", "M-low", "M-medium"]   # what the Principal or a talk may queue
merge = ["S-low", "S-medium", "M-low"]   # what workshop merges by itself
admin = ["S-low", "M-low"]               # of those, what skips a missing review
```

Each word is a size and a risk, from `S-low` to `L-high`. No word stands for every high risk, so list `S-high`, `M-high` and `L-high` one by one. Workshop won't start on an unknown word, or on one in `admin` that `merge` leaves out. Where `[operator] act` leaves out `merge`, these merges are off in every repo. A [merge by the tick](merge_by_tick.md) needs `merge-finished` there too. `workshop doctor` prints what each repo allows.

### Queueing by the Principal

`workshop queue <repo>/<key>` adds the delivery label. In Jira it then moves the work item too. It refuses the Principal a work item that `queue` leaves out, unless [you clicked for it](#queueing-on-your-click-in-the-principal-chat) or [typed the go](typed_go.md). It also refuses one that lacks a size or a risk. Two more commands start work, and the same list holds the Principal there:

- `workshop start` on a work item that isn't queued. The Principal can always start one that is in the queue or ran already.
- `workshop prepare` on a work item that needs no talk, as it goes straight to the queue.

### A start by the Principal with every slot taken

Once `max_active` runs are going, `workshop start` from the Principal queues the work item and starts nothing. It says which runs hold the slots. The work item starts by itself when a slot is free. The rules of the queue apply. Your own start on the board or in your terminal ignores `max_active`.

- Workshop still refuses a work item the list leaves out, or a closed or blocked one. None of them gets a label.
- It refuses `--restart`, as the queue can't take a restart. A run that holds a slot can still restart, as it keeps that slot.
- `--over-cap` doesn't lift `max_active`. The queue drops the flag, so the check on who edited the work item last applies.
- The command queues only the work items it names. Work items split off from them stay out.
- A start made inside a [live check](../../../../docs/how-to/deploy.md) ignores `max_active`.

### Queueing on your click in the Principal chat

Ask the Principal to queue any work item. It opens a question box with the title, the size and the risk. The box also says what the work item waits on and what it clashes with. Your click on `Queue <repo>/<key>` lets the Principal queue that work item, whatever the list holds. `queue <repo>#<number>`, [typed in that chat](typed_go.md), does the same with no box.

- The Principal can use a click once, within 24 hours. The click ends early if the title, size or risk changes.
- It queues only the work items the box names. A split work item needs its own question or a place on the list.
- It doesn't count for a merge or for changed hooks. For a merge, [type the go](typed_go.md#a-merge-you-type).
- `Not now` queues nothing and takes back an unused click. [A no you type later](typed_go.md#taking-a-go-back) in that chat ends it too.
- `workshop events` lists each such work item as `queued_by_go`, with the question and your choice. These events stay on this machine.

### Settling a gate on your click

In any Claude session, `approve`, `send-to` and `decide` settle a gate only after your go. That is a click, or [a go you type](typed_go.md) in the Principal chat. A CI or conflict fix that waits to push is a gate too. The command must send what your click saved. The box offers no merge, but [a go you type](typed_go.md#a-merge-you-type) in the Principal chat allows one. The board and your own terminal need no click. A comment on the work item settles no gate. There is one exception. At low or medium risk, the Principal can [settle a gate after the merge](release_steps.md#the-principal-settles-a-gate) with proof.

Words typed in the box save a click in three forms alone:

- They name an option. `Waiting on data` counts too, at a gate that takes it.
- At an analysis, they start `places:`.
- They start `Send back:`, and the rest is your change. Nothing is saved where no change follows, or where it says yes.

Any other words save nothing and take back an unused click. That takes in a typed number or yes. The session gets them as your remark, with tokens hidden. Where the box got no answer, nothing is saved either.

- A click counts once, within 24 hours, in the chat you made it in. A Claude process that chat started can use it too. Of two clicks on one gate the last one holds. `Not now` takes it back.
- [A no you type later](typed_go.md#taking-a-go-back) in that chat ends the click too.
- A change to the question, a reason, an option or [the background](question_guard.md#the-background-of-a-gate) ends the click. Workshop checks those when you click, and again when the command runs. It checks the title and the risk when the command runs.
- An update of workshop can drop a command. A click saved with that command settles nothing, so click again.
- No box offers `rethink`, so workshop refuses it at a gate in any Claude session. Workshop also refuses [a note that takes a run off its gate](note.md#refused-notes).

A session saves a click only where it has [the hook](question_guard.md#in-your-other-sessions). Start a new session after `install.sh`. The workshop plugin alone adds no hook outside the Principal. A session in the worktree of a live run counts as its agent, which can't settle a gate.

### What proves the click

One hook runs before the box opens. It checks the text against what workshop reads and notes the id of the call. It refuses a call that already holds `answers`. A second hook runs after your click and saves it only for a noted id.

The noted id and the saved click are files in `agent-settings/goes/` in the state folder. The saved click has the path of the transcript of its chat. It also has the place in that transcript where the click came. Where the transcript is gone or can't be read, the click doesn't count. A click from an older version has no such place, so click again. A go you type is saved there too, and [the transcript proves it](typed_go.md#what-proves-you-typed-it). The Principal is refused writes there, but [your other sessions aren't](#limits-of-the-guard). A box saves nothing while `askUserQuestionTimeout` lets Claude Code end it by itself.

### Queueing from a talk or the board

The `queue` list also limits the `QUEUE:` line of a talk, whoever moves the run on. The agent writes that line, and nothing proves you said yes. A work item the list leaves out stays `designed`, and a notice says why. Press `Q` on its Backlog row to queue it. A folder of Markdown work items has no `designed` column, so `Q` does nothing there. Run `workshop queue <repo>/<key>` instead. The list doesn't limit `QUEUE: hold`, `QUEUE: out` or moving a queued work item.

A talk, `workshop queue` and `Q` also take the work items split off at sign-off. They skip split work items that are closed or already in delivery. `workshop queue` on a queued work item takes the split work items left out of the queue.

A talk rates no work item you labelled yourself. For the Principal, `workshop queue` rates every work item it adds, labelled or not.

Each rated work item must pass the list, or none of them gets the delivery label. The list does not rate your own `workshop queue` or `Q`. In a talk, a queued work item moves even so, and a notice names those refused.

### The guard on the delivery label

Two checks in the Principal stop `gh` from adding the delivery label. One reads the text of a command before it runs. The other is a `gh` from workshop, first on `PATH` in that tab.

That `gh` reads the words after the shell fills in each variable. It refuses:

- The delivery label on a create or an edit, for a work item or a PR.
- Any label there, where workshop can't read its config.
- `gh label edit` and `gh label clone`, as a new name can turn another label into this one.
- A write through `gh api` that mentions a label.

Each other call goes to your own `gh` as it is. `workshop` steps past this check, so `workshop queue` still adds the label.

The check on the text refuses those four uses too, where it can read them. It reads the text alone, so it can refuse a harmless command. One such command lists work items by that label and says `edit`.

Each shell command waits for this check, so `bin/workshop` starts `workshop acting-guard lead` without `__main__.py`. The bare form for run agents starts likewise, and a failed start stops the command.

### The check on the words ignores word order

`gh` lets a flag before `create` take a word from after it. So the check reads no order. It looks anywhere for `issue` or `pr` plus `create`, `new` or `edit`.

Any word there can then count as the label. The one after `--remove-label` is spared, as is `--remove-label=ai`. With the default label `ai`, that refuses harmless commands such as these:

- `--title ai`, `--title -lai` or `--title --add-label=ai`.
- A body with a line or a comma part that is only `ai`.
- A body such as `x=ai`, where `ai` is all that follows the `=`.
- A body such as `- email ai`, which starts with `-` and has `l` before `ai`.
- A list by that label, as in `gh issue list -l ai --search edit`.

Give such a body with `--body-file`. The check also refuses `--remove-label=x,ai`, for the comma. Write it as `--remove-label x,ai`.

### The check on the text starts stricter

At first it also refuses a label it can't read. It refuses a variable in a create or edit, outside the title and body. That counts even for the number.

When a session starts, a hook writes lines for the shell. The shell runs them before each command. They put the `gh` of workshop first on `PATH` and record that it worked.

The check eases from then on. So the first command after a start, resume or compaction meets the stricter check. If it is refused, run a plain command and try again.

A command that names `gh` by its path or as `gh.exe` always meets the stricter check. So does a tab where setup failed. Close it and open the Principal again.

### The rules for a merge without you

[A merge you type](typed_go.md#a-merge-you-type) in the Principal chat needs no size, risk or place in `merge`. A key file doesn't stop it. The other rules hold.

- The work item has a size and a risk, from its labels or from `prepare`. The highest of each counts. The rating at the start of the run can raise them. It never fills in a missing one.
- That size and risk are in `merge`.
- The run has finished, where its PR [opened before the reviews](../../../../docs/reference/pipelines.md#the-draft-pr-opens-before-the-reviews). A run dropped in its reviews leaves the PR to you.
- Nobody is still waiting for changes they requested. `admin` never skips that.
- Someone approved the PR, if the branch rules need a review. `admin` skips this for what it lists. Where workshop can't read the branch rules, the merge waits for you.
- Each check the base needs has passed. Where workshop can't read which ones those are, the merge waits for you too.
- The PR changes no [key file](key_files.md), and nor does any layer of its GitHub stack. A PR with one waits for you or [your typed go](typed_go.md#a-merge-you-type).

The tick holds its own merges to [a few rules more](merge_by_tick.md). A failed check stops every merge, needed by the base or not. A merge that waited for checks goes through these rules again at the end. A run on a pipeline of the repo keeps no rating from its start. The labels and `prepare` alone count there.

### Shared holds

These five holds stop the tick and the Principal alike:

- An open gate names the work item or the PR.
- An open question from the Principal names the work item or the PR.
- You cancelled the merge of the PR with `workshop merge-cancel`. A new commit doesn't lift this. A new go from you does.
- A `security` step on the PR was passed by hand, or went past with `send-to`. No later pass or restart lifts this. It holds a new PR from the same branch too.
- Workshop can't read a run file, in any repo. This one stops your own merges too.

The page on [merges by the tick](merge_by_tick.md#shared-holds) says how each one behaves.

### A PR with no run

Some PRs come from no run of a work item. Workshop rates such a PR by the work items GitHub says it closes. With more than one, the highest size and the highest risk count. The merge waits for you where the PR:

- Closes no work item.
- Closes a work item that lacks a size or a risk.
- Closes a work item in another repo, or more than 50 work items.
- Has an author who isn't an owner, member or collaborator of the repo.

### A PR in a stack

A merge in a stack on GitHub also merges each open PR below it. Each of those has to pass the rules above. None can be a draft or have an open thread. The branch under the whole stack sets which checks and reviews the merge needs. `admin` skips a missing review only where it lists the size and risk of each of those PRs.

Workshop merges a stack it built itself from the bottom, one PR at a time. The tick merges a stack on GitHub whole, or [leaves it to the Principal](merge_by_tick.md#a-stack-on-github).

### How workshop knows a command is yours

A merge or a start is yours where you press a key on the board. It is yours too where you type the command in a terminal. Workshop looks for `CLAUDECODE`, which Claude Code sets in each shell it runs. A command with that mark counts as from the Principal. At a gate it needs [your click](#settling-a-gate-on-your-click) or your typed go, `! workshop approve` too. So does a command with a Claude session above it. The same goes for one the timer runs. It also goes for one from a script with no terminal, such as a cron job.

The same rule says whose `workshop retry` accepts [changed hooks](../../../../docs/reference/safety.md#safety). A retry that counts as from the Principal accepts none, even after your yes. That takes in `! workshop retry` in a Claude session.

Your own merge needs no table, unless workshop fixes a conflict in it first. A separate setting, `merge = "admin"` under `[repos.my-app]`, lets your own merges skip a missing review. It isn't part of the `without_me` table. The Principal merges past the table only on [your typed go](typed_go.md#a-merge-you-type). You can also press `M` on the board, or run the command in your own terminal. To queue a work item the list leaves out, [your click](#queueing-on-your-click-in-the-principal-chat) or [your typed go](typed_go.md) in the chat is enough.

### Limits of the guard

The settings of the Principal refuse the merge commands of `gh`. They refuse the usual ways to pass for a person too. Those rules match the text of a command, which guards against mistakes. They don't hold against a script. Nor do they hold against a command sent to another pane or to the board.

- `[principal] allow` lifts a rule where you ask it to, such as the one on merges by `gh`.
- The Principal can rate work items. A wrong label can let a work item or a merge through.
- It can write in the folder of a run, and so fake the report of a talk. A faked `QUEUE:` line queues only what the list holds.
- A connector in `[principal] mcp` that writes to Jira can add the label there.
- An agent you start outside workshop has none of these rules.
- A script of the Principal can fake a click, as it runs as you. It can write the saved click or hide that it runs in the Principal.
- Your other sessions have none of those rules, so one can write a saved click.
- A second session you start in the folder of the Principal has the same transcripts folder. A script can edit the transcript there.
- A typed go from a phone, through `remote_control`, is untested. Where the mark of a person is missing there, the go doesn't count.
- A script with no `CLAUDECODE` and no session above it needs no click. [The log](audit.md#who-gave-the-answer) has its answer as `session`.
- A Lead can press keys in the pane of the Principal. So can an agent you start outside workshop. Their words can pass as your typed go. The Principal itself is refused `herdr` commands that type into its own pane.

The check on the words `gh` gets stops mistakes, not someone who goes round it. These get past it:

- `gh` by its path, `gh.exe` or a changed `PATH`. `sudo` or a login file can replace it. The check on the text still refuses a label it can read.
- An alias or an extension, as `gh` expands or runs it after the check.
- A file that `gh api` reads, such as through `--input`. The check reads no file.
- A command sent to another pane, or to another program that has its own `PATH`.

The check on the text doesn't see a `!` command you type in the tab. The check on the words can refuse one.

It also refuses some harmless commands, [as it ignores word order](#the-check-on-the-words-ignores-word-order). A title that is the label alone is one.

### A conflict fix cancels your `M` unless the table allows the merge

This applies where `[operator] act` has `merge`. You press `M`, then workshop fixes a conflict in the PR. You haven't seen that code, so your `M` doesn't cover it. Workshop merges it only where `merge` in the table lists its size and risk. The PR must also change no [key file](key_files.md). Otherwise it tells you, and you press `M` again on the new commit. That second press needs no table. With `fix` in `act` too, `M` on a conflict starts the fix where the table allows the merge.

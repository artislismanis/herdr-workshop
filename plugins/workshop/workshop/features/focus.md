## What workshop focus says

`workshop focus` prints only what needs action, worst first, and `Nothing neglected` otherwise. [The wait of the Principal and the Leads](principal_wait.md) runs the same checks every 5 minutes. The command reads runs, logs, the last poll and GitHub. It changes no run and nothing on GitHub. It does save the first time it sees a [taken work item with no run](#a-work-item-taken-with-no-run). It saves that first time for a hold with none too, in `on_hold.json`.

`workshop focus --top <repo>/<key>` sets the top item. The top item is the work item that matters most. A run agent or a Lead can't set it. `--json` prints `top` (`item`, `step` and `minutes`) and `lines` (`check`, `text` and `unread`).

The state, checks and clashes of PRs come from [the shared read](github_limit.md#one-read-of-the-open-prs-serves-focus-and-the-tick).

A line that starts `Can't tell` means a read failed. Treat it as unchecked, never as a pass.

These count as failed:

- an empty or wrongly shaped source
- a missing `board.json` or `events.jsonl`
- a missing `known_marketplaces.json`, with plugins installed

These are fine: a torn line and having no Claude plugins. A missing `top.json`, `snoozed.json` or `settled.json` counts as empty. So does a missing or empty `events.jsonl` with no saved run.

### The lines, worst first

| Check | It prints when | What to do |
| --- | --- | --- |
| `left_out` | Workshop can't read a run file. The run takes a slot, and [no new run starts and no PR merges](../../../../docs/reference/run-files.md#a-run-file-that-cant-be-read) in any repo | Mend the file or put back a copy, then run `workshop doctor` |
| `stale_tick` | No [tick has got through](#when-no-tick-gets-through) for over 30 minutes | Read `journalctl --user -u workshop-tick` to find why |
| `top` | The top item has merged or has no live run. A run at work on it has not moved for longer than `top_item`. An [open PR built outside a run](#a-pull-request-built-outside-a-run) stops `has no live run`. It stays quiet while [the item waits on you](#when-the-top-item-waits-on-you). With none set, a run is going or waiting, or a work item is queued | Unblock it, start it or set the next |
| `red_base` | A base branch has a failed check. A failed update job of Dependabot [doesn't count](../../../../docs/how-to/deploy.md) | Fix it before any merge |
| `stopped` | A run has been stopped for longer than `stopped`, and isn't snoozed, settled or waiting on data. A run [on hold or named by an open question](hold.md) is left out | `workshop retry` with a note |
| `on_hold` | A run has been [on hold](hold.md#how-long-a-run-has-been-on-hold) for longer than `on_hold`. A fresh read left with the Principal gets the line too. Its time counts from its stop. There is no line for a snoozed run or a wait on data. Nor for a run an open question names | Look again, then end the hold or keep it |
| `lost` | An open GitHub work item [is taken with no run](#a-work-item-taken-with-no-run), and was first seen so over `lost` ago | Check no other machine works on it, then `workshop start` |
| `quiet` | An agent and its helpers have logged nothing for longer than `quiet`. Its run isn't waiting for a usage limit | Read its pane |
| `double` | Two running runs are on one pull request | Stop one |
| `clash` | A pull request clashes with its base. No unsent reply, live fix or live build holds it. No run on it is stopped and it isn't snoozed | `workshop fix-conflict` |
| `held` | A run has been held for a file for longer than `held` | `workshop override`, if they share little |
| `not_asked` | A plan waits on the files of another run, so `workshop needs-you` leaves it out | Lift the hold or tell the person |
| `send_backs` | A running run was sent back `send_backs` times or more. Its PR has not merged | Ship it, change the design or drop it |
| `growing` | A review sent a run back with `growing` blocking faults or more. You have not answered, retried, passed, rejected, overridden or talked to it since. Your own `send-to` counts too. A run with a merged PR is left out | Change the design |
| `rework` | More than `rework` send-backs in the last hour | Find what they share |
| `slow_step` | A step that writes code has run for longer than `slow_step`. Its run isn't waiting for a usage limit | Read its pane |
| `cap` | More runs are going than `max_active` | Start nothing |
| `load_high` | Load is over the number of cores | Start nothing |
| `early` | A pull request has a pass while another review or fix of it runs | Wait |
| `ready` | The pull request has no clash, and a second AI review or a second check passed its head commit. Checks have been green for longer than `ready` | `workshop merge` at that commit |
| `unreviewed` | The last tick left a PR to you because no AI review counts at its head. A snoozed PR is left out | Read it, then `workshop merge` |
| `not_installed` | Merged commits of workshop aren't installed. The line gives the reason where [the install from the tick](install.md#a-fault-on-the-machine) failed, or a fault on the machine holds it while `[operator] act` has `install` | `workshop update`, or `herdr plugin update workshop` in a copy that herdr installed |
| `not_uploaded` | [A dashboard didn't upload](dashboards.md#a-failed-upload): a 4xx, a fault or a change in Grafana. Or uploads fail for an hour. Needs `[dashboards]` | Run the command in the line |
| `old_plugins` | A plugin from a repo in your config has a newer version | `claude plugin update` |
| `unlabelled` | A queued work item lacks a size or risk label | Add them |
| `queue` | Queued work items would take the runs past `max_active` | Check you want them all |
| `free_slot` | Fewer [agents are at work](#agents-at-work-and-free-slots) than `max_active` and the load is low. Nothing queued can start by itself, and an open work item outside the queue has no run | Start the next work item |

### A work item taken with no run

Workshop takes a work item off the queue before it saves the run. A process killed in between leaves it with no run. `lost` looks for open GitHub issues with the label `<label>-claimed` and no saved run.

Any saved run stops the line, an ended or dropped one too. Each machine saves its own runs. A work item taken elsewhere, or labelled by hand, gets a line here.

The limit counts from the first look, saved in `lost.json` in the state folder. A read with no such work item drops its time. A failed read keeps it.

### When no tick gets through

A good tick takes the lock and ends with no error. A tick with no lock does not count. Nor does one that [ends in a pause](../../../../docs/reference/commands.md#when-a-pause-ends-the-tick), and such a tick saves no error. A tick also stops early when a host name won't resolve, and that does not count.

A hung tick of the timer ends by itself. Many calls end at [a limit](call_limits.md), and the tick ends at 90 minutes.

`tick-health.json` in the state folder holds the last good tick and the last error. `stale_tick` gives the time of that tick, in UTC. It adds any later error, [in quotes](principal_wait.md#quotes-mark-text-from-an-agent) and cut short, with tokens hidden.

There is no line:

- while `workshop schedule` is off
- with no good tick saved yet
- in the first 30 minutes after a boot

The 30 minutes are fixed. After a sleep, the line can print until a tick ends. An error before the tick starts is not saved. A config that can't be read is one.

### Agents at work and free slots

`free_slot` gives the number of agents at work and the number of free slots. The two add up to `max_active`.

These runs don't count as agents at work:

- a run at `after-merge`, though a tick still counts it against `max_active` before it starts a work item
- a run held for a file or waiting for a set time
- a run that is stopped, waits on you or prepares a work item

A queued work item can't start by itself while the tick counts `max_active` runs or more. Below that, it can't start where `skipped.json` has a reason for it, such as `blocked by #3.`. One queued item with no reason stops the line. A tick writes those reasons only when it has room for a run, so one can be old.

### When the top item waits on you

The runs of the top item are its work item or planning run, the reply and fix and review runs on its PR and its second check. A run at work counts first, then a stopped one. One that waits on you comes after those.

`top` prints nothing where that run is at a gate or a question, has its turn open or holds a draft for you. Nor does it where the work item is finished and its PR is open, green, free of clashes and yours to merge. That means a draft waiting on your look, or a PR GitHub has approved or needs no review for.

It still prints `has no live run` where:

- a run is stopped or dropped
- workshop will merge the PR itself
- the PR waits on another person

`ready` and `early` count only the second AI reviews and [second checks](second_check.md) workshop ran. A check by another agent is not seen. `unreviewed` reads what [the tick saved](merge_by_tick.md#where-the-board-lists-it), and counts a missing `landing-verdicts.json` as empty.

### A pull request built outside a run

`top` drops `has no live run` where a pull request meets all of these:

- It is open in the repo of the item.
- Its title holds the key as a whole word. The title can drop a prefix such as `gh:`. `12660` does not count for `1266`, nor `0.17.6` for `17`.
- No run that builds a work item has it as its own.

`top` reads the last poll, which holds pull requests you wrote, reviewed or were asked to review. Any other one is not seen, so the line still prints. A failed poll prints `Can't tell`.

### Limits

Set any of them in a `[focus]` table. Most limits are in minutes. `send_backs`, `rework` and `growing` are counts.

| Setting | Default |
| --- | --- |
| `send_backs` | 2 |
| `quiet` | 15 |
| `held` | 10 |
| `stopped` | 10 |
| `on_hold` | 240 |
| `lost` | 10 |
| `top_item` | 10 |
| `slow_step` | 30 |
| `ready` | 5 |
| `rework` | 6 |
| `growing` | 6 |

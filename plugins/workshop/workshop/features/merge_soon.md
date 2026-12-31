# A merge that starts within a minute

`workshop merge-soon` makes a [merge of the tick](merge_by_tick.md#merges-by-the-tick) without waiting for the next tick. It picks a PR as its run ends, and it starts a merge that waits. Workshop starts it as a process of its own. You never need to type it.

`workshop land-soon` is the old name of this command, kept for one release. Both names do the same thing under the same rules.

## As a run ends

Workshop saves a request for one pick and starts `merge-soon` at once, when:

- A delivery run finishes with a PR.
- A second check says `safe`, or a second AI review passes.
- A run that fixes CI or a conflict on the PR goes green.

The last two need a finished run that delivered the PR. Nothing starts where the tick can't merge in that repo. Both `merge-finished` and `merge` have to be in `[operator] act`. [`without_me.merge`](without_me.md) has to list a size and risk there.

The PR has to pass [the rules for a merge by the tick](merge_by_tick.md#merges-by-the-tick). Where a rule holds the PR, it doesn't merge. The next tick looks at it again.

One pick clears all requests made before it. A tick at work makes the pick itself, between two runs. The process then finds nothing left to pick.

Only one process at a time works on the merges of the tick. It holds `landing.lock` meanwhile. While another process has it, the tick makes no pick between two runs. The request and the waiting merges stay saved for later.

Another process can also take the lock between that check and a pick. The request then stays saved. The tick waits 20 seconds to try it again. It tries a new request at once. A waiting merge that comes due can try the old one sooner. So can the end of the tick.

The request is in `landing-look.json`. A file that is missing, empty or broken counts as no request.

Where the process can't start, the event log says why. The run still ends as it would, and the next tick picks the PR.

## The look

Every 20 seconds it looks at each merge the tick waits on. It takes the lock once each check on the PR has passed. The checks on the base must have passed too. A [proven](install.md#a-proven-commit) tip with no red check also counts. First it [looks for a clash in each pair of green PRs](merge_clash.md). Then it finishes the merge and picks the next PR in line.

It looks at [a trial of PRs together](merge_together.md) too. It merges a green one within a minute and then starts the next. While PRs wait for a trial, it looks for the base to pass.

A tip whose files differ from those of its PR is never proven. `merge-soon` asks GitHub about such a tip once. It asks again about any other tip at the next look.

The tick [saves what GitHub said](merge_by_tick.md#what-a-held-pr-costs) of a PR it holds. Those answers can be from before the tip was proven. On a proven tip, `merge-soon` drops them and reads the PR afresh. Right before the merge, workshop checks the proof again. If that check fails for any reason, `merge-soon` repeats it at the next look.

Each merge that `merge-soon` didn't try keeps its reason in `workshop status`.

A draft is marked ready at that point. It can still wait for checks that this starts. A long tick does the same looks between two runs.

A read of GitHub can time out or hit another fault that passes. `merge-soon` then tries that merge again at the next look. Any other fault is left to the tick.

A merge by `M`, `workshop merge` or `merge-listed` starts it too, to pick the next PR. It doesn't watch your own waiting merges. The tick finishes those, or [the 90-second look](merge_wait.md) does.

## When it stops

- No merge waits, and no request for a pick is left
- `merge-finished` or `merge` leaves `[operator] act`
- The schedule is off
- The config has a mistake that other commands refuse. The event log says which

It reads the config and the schedule at each look. It reads both again once it has the lock. It does so once more after the look for clashes. The lock and the look for clashes can each take minutes.

It makes no GitHub call during the hourly limit. A later tick makes the pick. Only one runs on a machine at a time. After an install it starts again on the new code. A run agent can't start it.

If the process dies, the next tick takes over. A saved merge is in `merging.json`. A PR that waits for the base alone is in `landing-next.json`.

## The wait in the event log

- `merge_updated`: workshop brought the branch up to date at the merge. An [update before a push](early_update.md) is `updated_early`, and costs no second CI run
- `merge_ready`: workshop found that each check had passed. `passed` is when GitHub says the last one ended, on the PR or the base. Where the merge didn't wait for the tip, it counts those of the PR alone
- `merged_by_tick`: the PR merged. `tip` says `waited` where the checks on the base had passed. It says `proven` where the merge didn't wait for them

The wait runs from `passed` in the first `merge_ready` for a commit to `merged_by_tick`. That time includes any wait for the lock. Where GitHub gives no time, `passed` is blank.

## The time from the end of a run to its merge

`workshop stats` prints the middle and the slowest time, and how many merges they rest on. `--json` has the same as [`run_end_to_merge`](stats.md#figures-from-other-features).

The time starts when the delivery run last ended before the merge. That is its `finished` event, or `restack_ended` after a `restack` step. It ends at `merged_by_tick`. A PR that a rule held counts too. These merges don't count:

- One with no such event before it
- One where the clock moved back
- One you make yourself

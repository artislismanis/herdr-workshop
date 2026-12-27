# A merge that starts within a minute

`workshop land-soon` starts a waiting [merge of the tick](land.md#landing-from-the-tick) without waiting for the next tick. The tick starts it as a process of its own. You never need to type it.

## The look

Every 20 seconds it looks at each merge the tick waits on. Once each check on the PR and the base has passed, it takes the lock. First it [looks for a clash in each pair of green PRs](merge_clash.md). Then it finishes the merge and picks the next PR in line.

Any other merge that waits keeps its reason in `workshop status`.

A draft is marked ready at that point. It can still wait for checks that this starts. A long tick does the same looks between two runs.

A read of GitHub can time out or hit another fault that passes. `land-soon` then tries that merge again at the next look. Any other fault is left to the tick.

A merge by `M`, `workshop merge` or `merge-listed` starts it too, to pick the next PR. It doesn't watch your own waiting merges. The tick finishes those, or [the 90-second look](merge_wait.md) does.

## When it stops

- No merge waits
- `merge-finished` or `merge` leaves `[operator] act`
- The schedule is off
- The config has a mistake that other commands refuse. The event log says which

It reads the config and the schedule at each look. It reads both again once it has the lock. It does so once more after the look for clashes. The lock and the look for clashes can each take minutes.

It makes no GitHub call during the hourly limit. Only one runs on a machine at a time. After an install it starts again on the new code. A run agent can't start it.

If the process dies, the next tick takes over. A saved merge is in `merging.json`. A PR that waits for the base alone is in `landing-next.json`.

## The wait in the event log

- `merge_updated`: workshop brought the branch up to date
- `merge_ready`: workshop found that each check had passed. `passed` is when GitHub says the last one ended, on the PR or the base
- `merged_by_tick`: the PR merged

The wait runs from `passed` in the first `merge_ready` for a commit to `merged_by_tick`. That time includes any wait for the lock. Where GitHub gives no time, `passed` is blank.

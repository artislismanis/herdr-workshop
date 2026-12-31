## A trial merge of open PRs

Two PRs can pass their checks and still conflict, which is called a clash here. Each tick looks for one with `git merge-tree` on each pair. It changes no branch, index or worktree.

A PR is tried where all of these hold:

- A run of workshop delivers it, and that run is at work or done.
- It is open, and its checks have passed. A draft counts.
- It has no conflict with its base.

The tick tries the pairs before it starts a merge of its own. [`merge-soon`](merge_soon.md) does the same. Where two trials overlap, the first to save wins. The other saves nothing.

A pair gets one try until one of its heads moves. Where `git` lacks a head, the tick fetches it. It never stops to ask for a login.

The tick takes the PRs from [one search of your repos](github_limit.md#one-read-of-the-open-prs-serves-focus-and-the-tick). The search can fail or leave a PR out. The tick then reads each missing PR on its own.

If that fails too, the tick uses the last green head it saved. A PR with none waits for the next tick. The other pairs still get their try.

## What you see

`workshop needs-you` lists each clash: the two PRs, the files and which to merge first. `--json` has them under `clashes`. Under each clash are the titles of its PRs, where workshop has saved them. A pair shows while both runs are done and both PRs pass the list above. It also goes once workshop knows that one has merged or closed.

The card of `M` on the board has a line for each clash of its PR. The line gives the other PR, the PR to merge first, and the files. It names three files at most, then how many more there are. The board wraps the whole line. Only a short window drops rows of it. The card also has a line for each untested pair, with the reason. The board cuts a long reason at two rows. `Merge it` still merges.

The card reads what the last tick saved. After a push, the line is gone until a tick tries the new head. So a PR with no line on its card can still clash.

A pair never counts in two cases:

- Both are layers of one stack.
- The two merge into different branches. A whole stack counts as merging into the base of its bottom PR.

A PR can change its base or stack with no new commit. For each pair that conflicts, every tick reads both bases and stacks again. If a read fails, the tick uses what it read last.

### A PR that left the list

A clash also goes once a PR leaves [the list of PRs](../../../../docs/reference/work-items.md#prs). Closed PRs drop off it. An untested pair goes too once one of its PRs leaves. Workshop keeps the saved result. Once the list has the PR again, its clash is back with no new trial.

A missing PR drops no clash in three cases:

- No read of the list has worked yet.
- The last read failed.
- The last search gave 25 of your open PRs, the most it can give. A [trial PR](merge_together.md) counts, though the list leaves it out.

A `[prs] search` setting can leave an open PR out. You then see none of its clashes. The same is true of a new PR until the next read.

## Which PR to merge first

The rules go in order. The first one that favours a PR decides.

1. Its merge is under way.
2. It is free to merge. No lower layer and no `merge-after` order holds it.
3. It holds up more [work items](asks.md#the-list-of-open-decisions).
4. It has the lower number.

The tick works this out, so a merge you start counts from the next tick. It picks what to merge by [its own rules](merge_by_tick.md#merges-by-the-tick). That can be the second PR of a pair.

## A clash holds no merge

The list also adds the clash to `why_now` of each entry for either PR, such as a merge or a draft. A run that lists one of them to merge gets it too.

The Principal reads the clashes before it asks you for a merge. It then asks for the PR to merge first and leaves out the other.

The tick [holds a merge](merge_by_tick.md#merges-by-the-tick) where a gate, a stop or a question from the Principal names the PR. It never counts the line on the clash.

Workshop keeps the clash off the cards of a run. So your click in a question box for a gate still counts. Each decision also keeps its number. [The card of `M`](#what-you-see) does have the clash.

## After a merge by the tick

Your own merges send no notice. Where the tick merges one of the two, `merged_by_tick` lists the other under `needs_fix`. You get one notice with its number.

A tick that reads a new head drops the old results. The list in `needs_fix` then leaves that PR out until a new trial finds a clash. Failed checks at the same head don't take a PR out.

## Untested pairs

Where `git` can't read a head, `needs-you` lists the pair as untested. It does the same where GitHub won't list the stacks. `--json` has these under `untested`, with the reason. The next tick tries them again. The event log gets each failure once, as `check_failed`.

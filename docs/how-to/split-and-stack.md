---
type: How-to
title: "Split and stack work"
description: "Give each PR a work item, or stack PRs."
tags: ["splits", "stacks", "prs"]
status: draft
generated: { by: claude-code/sonnet-5.6, at: "2026-12-27T02:13:32Z" }
---
A split turns one design into a work item for each PR. With a stack, a work item starts on top of an unmerged PR.

## What they are for

- With a split, each PR is small enough to review.
- A stack lets the next PR start while you review the one below.

## When to do it

Split where a design needs more than one PR. GitHub and Jira can file a work item for each.

A folder of Markdown files can't, and nor can a `command` source. In a talk on a folder, agree one PR. A split there stops the run.

Stack where a PR needs the code of the one below, and reviews are slow.

## How to split

Agree the split in the design talk. With one talk, agree it there. The agent writes it in its report like this:

```text
PR: Add the table | S
PR: Read the table | M
PR: Update the guide | S | alone
OWNS: 1 schema/
OWNS: 2 src/report.py
OWNS: 3 docs/report.md
```

Mark a PR `alone` where it needs none of the earlier code. PR 1 and each `alone` PR wait for no other. Each other PR waits for the nearest earlier one not marked `alone`.

If each earlier one is `alone`, it waits for PR 1. Above, PR 2 waits for PR 1 and PR 3 starts at once.

Your yes keeps PR 1 on this work item. It files a work item for each of the rest. When you queue the first, the rest go with it.

A talk queues a new split whole or not at all. [Your queue setting](prepare-a-work-item.md#how-to-do-it) must allow the size and risk of each part.

A later design can have fewer PRs and so drop filed parts. Your yes then lists each dropped part in a sign-off comment. Workshop doesn't queue a dropped part with the first work item.

A queued part comes out of the queue when a design first drops it. Workshop leaves alone a closed part or one in delivery. You can still queue a dropped part with `workshop queue my-app/<key>`.

Close its work item if you don't want it. A later design with more PRs can take it back. Parts match PRs in the order workshop filed them.

## Fix a refused split

Two PRs that can run at once can't own the same file. Workshop then refuses your yes and writes nothing to the work item.

1. Run `workshop explain my-app/prep-<key>`. It names both PRs and the path.
2. Fix the `OWNS:` lines in the report, or drop `| alone` from one PR.
3. Run `workshop retry my-app/prep-<key>`. Add no note, as a note goes to the agent.

An `OWNS:` line takes a PR number, then files or folders ending in `/`. It takes no globs. Workshop refuses a bad line the same way.

The report is in `~/.local/state/workshop/runs/my-app--prep-<key>/`. Its name depends on how you prepared the work item:

- One talk: `interview-work-item.md`.
- Two talks: `design.md`.
- [A draft you mark up](../reference/work-items.md#a-draft-instead-of-the-talk): `write-work-item.md`.
- [One sub-topic at a time](../reference/work-items.md#a-large-work-item-in-parts): `join.md`.

## How to stack

```toml
[repos.my-app]
stack = true
```

A blocked work item waits for its blocker to merge. A merged blocker holds nothing back, though it may stay open. With `stack = true`, it starts on the open PR of the blocker.

The work item must have one blocker left to merge. A workshop run must have built that blocker. A stack holds five layers at most.

## What happens when the PR below moves

A layer is one work item in a stack.

- On new commits, the branch moves onto them.
- After a merge, the branch and its PR move to the base.
- If you drop the run below or close its PR, the layer stops.

A tick moves the layer, once no agent works in it. With no [schedule](run-on-a-schedule.md), run `workshop tick`.

A fresh agent fixes each conflict, three at most for a run. At the next one, the run waits for you.

The command `workshop drop <key>` ends a stopped layer and does not close its PR. If you want to keep the work, move its branch onto the base by hand.

Merge from the bottom up. You can't merge a PR before the one below. That holds for `M` on the board and `workshop merge <url>`.

## What it costs

- Each part is a run of its own, and takes a `max_active` slot.
- Each part has its own size, so its own cell and budget.
- Nothing caps the total for a split.
- Each part gets its own reviews and checks.
- You have a PR to read for each part.

In a stack, a conflict costs one more agent step. A `max_usd` you set replaces the budget of the cell, for each run.

To see spend on splits, run `workshop stats --share`. Read `splits.spend_usd` in the file it writes.

```toml
max_active = 2

[repos.my-app]
max_usd = 30
```

## Where to go next

- [Work items](../reference/work-items.md#backlog): the rules of a split.
- [Keeping a split aligned](../explanation/workstreams.md): how one design holds as its parts merge.
- [Prepare a work item](prepare-a-work-item.md): the talk where you agree a split.

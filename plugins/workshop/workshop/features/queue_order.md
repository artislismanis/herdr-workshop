# The order of the queue

A queued work item with a "blocked by" link waits for its blocker.

## How to add a link

On GitHub, run `gh issue edit <number> --add-blocked-by <number>`. The first number is the work item that waits. The second is its blocker.

On Jira, link the two as "is blocked by".

After the run of the blocker merges, the next tick can start the work item. The blocker can still be open. It can be in any repo in your config. The merge leaves the link on GitHub or Jira.

## Which starts first

Work items free to start come before those that wait. Within each group, those labelled `priority` lead.

Next, the one that unblocks more goes first, with the label or without. The count takes in every unmerged work item down its whole chain. Ties go repo by repo, each in the order of its queue.

`workshop up-next` lists the queue in this order. Under each work item that waits, it gives the reason. It reads saved files alone, so it changes nothing. With `--json` it prints a `queue` list. Each entry has `work_item`, `title` and `waits`.

## What holds a work item

A blocker holds while it is open and its run has not merged. Release steps and waits for data come after the merge, so neither holds. On Jira, a status in [`[jira] unblocked`](../../../../docs/reference/config.md) holds nothing either.

A blocker with no merged run holds until GitHub or Jira closes it:

- A blocker with no run.
- A blocker whose runs all ended with no merge, such as one you dropped.
- A blocker in a repo that your config lacks.

Workshop finds a GitHub blocker by its repo and number. It reads the repo of each checkout from `origin`. A Jira blocker can have a run in more than one repo. The blocker holds while any unmerged run has yet to end. A run that ended with no merge holds nothing if another run merged.

A blocker you started again holds until its new run merges or it closes. With `stack = true`, a work item with one blocker left can [start on its PR](../../../../docs/how-to/split-and-stack.md#how-to-stack).

## The text of a wait

The board and `workshop status` give the number, title and step of each blocker. An example is `waits for #5 Add the filter (at build)`. For a blocker with no run, the step reads `has not started`.

Work items that block each other never start. The row of each one lists every number in the ring.

## Reading the links

A tick asks GitHub or Jira for the links before each start. The order and the text of a wait use saved links. Workshop saves them at each look at the backlog.

One call reads a hundred open work items. A look reads the newest 200 at most. Where the read fails, the last links stay.

On Jira, workshop reads and saves the blockers with the backlog. The count of [free slots](slots.md) alone uses them. The board shows a Jira wait once a tick skips the work item. Jira links leave the order of the queue as it was.

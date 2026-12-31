# Leftovers

Once an hour, the tick clears what agents left behind. It looks for runs whose work item is closed, and for merged worktrees that stayed. It also checks each test copy that agents made. The event log has a line for each folder that goes, with its path. Where a check keeps one, `workshop status` has a `kept` line with the reason.

## Runs with a closed work item

Where nothing keeps the worktree, the tick removes it. A run that is stopped or waits for you also ends, as a drop does. The log gives `The work item was closed.` as the reason. A finished run that kept its worktree can lose it too.

For such a run the branch stays, and so do the scratchpads of the agents. While the branch has commits that aren't merged, `workshop status` has a line for it. The panes of the run close. The workspace stays where another pane is in it.

## Merged worktrees that stayed

Workshop tries to remove a worktree at a merge and at each wait after it. Where that fails, the tick tries to remove it each hour. The work item can be open or closed, and [each check](#what-keeps-a-worktree) must pass.

The run keeps its step, state and next data check. A finished run with a closed work item keeps its branch. For any other run the merged branch goes with the worktree. The branch stays if it has [the last copy of a commit](#which-commits-are-safe).

- An open talk keeps the worktree, even with its agent idle.
- A dropped run waits for its work item to close.
- The tick tries a finished run that waits for prod every 30 minutes instead.
- Each hour the tick removes one checkout of a run, newest first.

## Starting again

`workshop retry` on a run that ended this way changes nothing. Open the work item again and run `workshop start <repo> <key> --restart`. A review, reply, fix or prepare run starts again with its own command.

The new run carries on from the commits on the branch. With no commits of its own, the branch is made afresh from the base. Workshop first [saves each commit](#commits-that-workshop-saves) that only the log of the old branch holds. A branch made on top of another PR holds the commits of that PR too.

A restart stops where the PR below changes and the branch has its own commits. That means adding a PR below, swapping it or taking it away. Rename the branch to keep those commits or delete it, then start again.

## What keeps a worktree

The tick leaves alone a step at work and a worktree that two runs share. A finished run keeps its worktree until its PR merges or closes.

A run stopped after its merge does not end. It can have release steps to do. Its [worktree can go](#merged-worktrees-that-stayed).

A stopped, finished or merged run keeps its worktree for one of these:

- The worktree has edits, or files from the base that the `proof` step left.
- It has another branch checked out, or none.
- The PR is still open. Or it has merged, and the run has yet to follow it through.
- It holds [work `git status` can't see](../../../../docs/reference/workflow.md#answering), or a commit found nowhere else.
- It has commits that aren't on the merged PR. This holds until the run has finished and its work item is closed. A branch made after the merge is left out of this.
- A process of yours runs in it. One of yours that hides its folder counts wherever it runs. `ssh-agent` does that, and keeps every worktree while it runs.

A check that can't run keeps the worktree, as does a refusal from `wt`. Workshop reads the work item again right before it ends a run. If you have opened it again, the run stays.

Markdown work items and those of a `command` source always read as open. Their worktrees can go when the PR merges or closes, or at a drop.

## Processes in a worktree

The tick is one way a worktree goes. A merge, a close, a drop and `workshop tidy` look for processes too. They give the same reason as the tick.

After a drop or a closed PR, run `workshop tidy <key>` once the process ends. The tick also removes that worktree once the work item closes. A [second check](second_check.md) throws its checkout away without looking.

A process can hold the worktree at a merge. The [steps after the merge](../../../../docs/how-to/deploy.md#deploy) then run in a new checkout. A process can hold that one too, and the next step makes another. Once all processes end, `workshop tidy <key>` removes each checkout of a finished run.

These don't count:

- The shell of each pane of the run.
- The idle agent in that pane, though what it started does. A working or waiting agent counts.
- In a [review pane](#review-panes): its shell, `hunk` in front and `hunk daemon serve` started there.
- The `workshop` command that removes the worktree, and what launched it.
- The `systemd` manager of your login, which hides its folder on every machine.

## Review panes

Workshop opens a review pane and types `hunk diff` in it. It saves the id of that pane on the run. The pane closes with the worktree, and stays where another run uses it. Runs on one pull request share a worktree. Workshop reads the ids that each of them saved.

The run file has `saves_panes` as `true` where the run saves each id. Workshop then goes by the saved ids alone. A restart copies the value.

With `saves_panes` missing or `false`, a review pane can have no saved id. Workshop looks for one where neither the run nor another on its pull request saved an id. It reads each pane in the workspace of the run. It takes one for a review pane where both of these hold:

- The folder of its shell is in the worktree.
- It runs `hunk diff` with a full commit id or the branch of the run on origin. Both `refs/remotes/origin/<branch>` and `origin/<branch>` count.

That takes in a pane where you typed such a command yourself.

These keep the worktree:

- Any other program in a review pane, whatever its folder. One that starts its own session, as `setsid` does, has left the pane. It counts only where its folder is in the worktree.
- A `hunk` you opened with a key, even where workshop found it open and used it.
- A `hunk diff` you typed in your own pane, where `saves_panes` is `true` or one of those runs saved an id.
- A shell in a pane with no saved id, once you quit `hunk`.

## Which commits are safe

The worktree can go if each commit is kept somewhere else. A local branch, a tag or a branch on `origin` will do. So will the PR of the run, or [a ref where workshop saved it](#commits-that-workshop-saves). Git also logs each commit of the branch checked out, in its reflog. A commit you amended away stays in that log until git clears it out.

That log outlasts the worktree, but not the branch. Before the tick lets a merged branch go, it checks both. Where a commit is safe only there, the worktree goes and the branch stays. On a branch made after the merge, such a commit keeps the worktree too. Otherwise the next step uses that branch again, at its old commit.

Each line of a log has the commit you left and the one you moved to. Git drops old lines one by one, so one can go while the next stays. Workshop reads both commits of each line.

## Logs kept in `reftable`

In a `reftable` repo, git lists the commits you left without the log of each. Workshop checks each one that no log has as a commit you moved to. It is safe on a branch, a tag, `origin`, the PR or a saved ref. Otherwise:

- Workshop [saves the commit](#commits-that-workshop-saves) before it removes a worktree or a branch. The log of another branch can still have that commit.
- The hourly look saves nothing, so it keeps the worktree. It does so for a commit from the branch of the run too.

## Commits that workshop saves

A merge, a closed PR or a drop can remove the last copy of a commit. So can a restart or `workshop tidy`. That can be a commit you amended or reset away, or made on no branch.

Workshop saves each one first, under `refs/workshop/kept/<branch>/<short id>`. If the save fails, the worktree and the branch stay. `workshop tidy` prints each ref it saves, and the event log has a `kept_commit` line for each.

These refs stay until you remove them. A plain `git push` leaves them out. If you amended a secret out, a saved commit can still hold it, so remove that ref.

Run these in the main checkout:

```bash
git for-each-ref refs/workshop/kept       # list them
git branch <new name> <ref>               # get one back, on a new branch
git update-ref -d <ref>                   # remove one
```

## Test copies

An agent makes a test copy to try a merge or another commit:

```bash
workshop test-copy <repo>/<key> <commit> <your name>
```

The command makes a worktree at that commit and prints the folder. The worktree is on no branch. Only a Claude session can run the command. The copy goes in `~/.herdr/worktrees/test-copies`. A JSON file beside it has the name of the agent, its session, the repo and the work item.

The tick removes the copy and its file once the agent has ended. The work item must be closed too, or its work merged. For a run on a pull request, that means the pull request. A test merge with no commit goes with the copy. Save what you want to keep outside the copy.

The tick clears no copy you add by hand, such as one in a scratchpad.

## What keeps a test copy

The `kept` line comes after the next hourly look, and drops once the folder has gone. Any of these keeps a folder:

- The agent is at work, or workshop can't tell whether it has ended.
- The work hasn't merged, and the work item is open or workshop can't read it.
- The file beside it is missing, can't be read, lacks a field or names another repo. With no file, workshop takes it that a person made the folder.
- It has a commit found nowhere else, another repo inside, or edits or new files with no test merge.
- A process runs in it, something is mounted there or a check fails.

A commit counts even if `HEAD` has moved off it. Commits in the pull request of the work item are safe. If a branch is rebased after you make a copy of it, the old commits count as found nowhere else. Remove such a copy yourself with `git worktree remove --force <folder>`.

These two keep a copy even with a test merge:

- An edit to a file marked `assume-unchanged` or `skip-worktree`. The mark alone keeps nothing.
- A file in a submodule folder that was never checked out. Empty folders keep nothing.

A test merge needs an index that differs from `HEAD`. After `git reset -- .` the two match, though `MERGE_HEAD` stays. Your edits and the files from the merge then keep the copy.

Workshop looks at the files last, right before it removes the copy.

## Losses that no check stops

These go with a test copy:

- Files that git ignores, such as an `.env` you changed.
- Most edits and new files in a copy with a test merge, even from before it.
- Edits after you reset only part of a merge. Staging a file after `git reset -- .` has the same effect.
- A bare repo, which has no `.git` folder. It goes where git ignores it, or with a test merge.
- A file or a commit made while the last checks run.

## How workshop knows an agent has ended

A session has ended once its process has gone. A helper shares the session of the agent that started it, so workshop looks for the transcript where `test-copy` said it made the folder. The helper has ended once its answer, or a notice of its end or stop, comes after the last line there.

Where a script keeps both output streams of `test-copy` to itself, workshop can't find the helper. That copy stays while the session runs.

With no transcript of the session at all, the copy stays. Claude Code deletes old transcripts, and the work item can outlast them. Remove such a copy yourself.

The name an agent gives goes into the `kept` line with its control characters, such as escape codes.

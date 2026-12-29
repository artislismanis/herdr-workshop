## Installing from the tick

The tick can install a new `main` of workshop, which saves pulling by hand. Add `install` to `[operator] act` to turn it on. It is off by default, and works without `merge-finished` and `merge`.

```toml
[operator]
act = ["install"]
```

Each `workshop tick` from the installed copy does this last. It fetches `main` and looks for commits the installed clone lacks. Git alone decides that, so the tick does nothing for commits you pulled by hand.

It then runs the same steps as [`workshop update`](../../../../docs/reference/commands.md#this-machine). Unlike that command, it goes ahead while agents work.

A step of the tick that fails does not stop the install. A bad config stops it, and so do Python files of workshop that do not load.

Reopen the board after an install, as it runs the old code.

### The log of installs

An install by the tick or `workshop update` adds one `installed` event to `events.jsonl`. It does so once the doctor passes. The event holds the old commit, the new commit and `tick` or `person`. `workshop events` lists its fields.

No event comes from `herdr plugin update`, `install.sh` run by hand or a pull by hand. Where workshop can't write the event, the install still stands. Workshop prints why.

This counts the installs on each day, in UTC:

```bash
jq -r 'select(.type == "installed") | .at[:10]' ~/.local/state/workshop/events.jsonl | uniq -c
```

### A proven commit

A commit on a base branch is proven where its files already passed on its PR. Workshop then installs a new `main` with no wait for its checks. The tick starts the next merge on such a commit too.

A commit is proven where all of these hold:

- GitHub lists a merged PR for it, and names it as the merge commit.
- It has the same tree as the last commit of the PR.
- Each check on that last commit passed or still runs. Failed, cancelled and unknown states are neither.
- The rules of the base name at least one check.
- The checks they name are each `SUCCESS` there, in an Actions run of the `pull_request` event.

GitHub can list more than one merged PR for a commit, as after [a trial](merge_together.md#after-the-merge). Workshop then takes the PR whose last commit has the same tree as this one.

Only a check the rules don't name can still be running. A named check can have more than one result, and each must be `SUCCESS`.

A red check on a proven commit still stops the install and the merge. A cancelled one on that commit does not. Where GitHub cuts a list short, nothing is proven. After a read that fails, the next tick asks again.

The checks of the PR ran on a merge with the base as it was then. Equal trees can't show that the base was the same.

Each install, by the tick or by hand, prints whether the commit was proven or waited for its checks.

### What waits

The tick waits while any of these is true, and you get no notice:

- A check on `main` is red.
- The commit is not [proven](#a-proven-commit), and lacks a passed `test` check. That is the job `test` in `ci.yml`. Each result of that name must be `SUCCESS`. Workshop names it in its own code, which saves a read that can fail.
- The commit is not proven, and another check on it hasn't passed. Here `SKIPPED` and `NEUTRAL` count as passed.
- GitHub is offline, or gives an error on the checks.
- A host that workshop reads does not resolve.
- The fetch fails or runs past its limit.
- Another command holds the lock, or git meets one such as `index.lock`.

The tick waits up to 3 minutes for the lock of workshop. Past that it prints one line and leaves the commit to the next tick.

The tick leaves the clone as it was when git meets a lock. A crashed git can leave one behind, and the board then says workshop is behind `main`. Find the `.lock` path in [the journal](../../../../docs/how-to/run-on-a-schedule.md#running-it-on-a-schedule) and delete the file once no git command runs.

Git can move the files and then stop at its own lock. The tick puts the files back. It leaves them alone where `HEAD` has moved, say by your own `git pull`.

### A fault on the machine

A dead GitHub token is a fault on the machine. It fails the doctor on any commit.

After a failed doctor, the tick puts the old commit back. It then runs `workshop doctor --no-launch` on it. The new commit waits where the old one prints all its `FAIL` lines.

Lines match in any order. Any two words with a digit match, unless they hold a `/`. With no `FAIL` line, the two doctors must say the same.

- You get one notice with the `FAIL` lines. The log gets one `check_failed` event.
- While it waits, each tick runs the doctor of the installed version. It installs nothing.
- Once that doctor passes, the same tick tries the newest commit on `main`.
- Anything under [What waits](#what-waits) can still hold that commit, such as a red check. `workshop focus` then gives no reason, as the fault is over.

Take `install` out of `[operator] act` and the tick skips both the doctor and the install. `workshop focus` then leaves out the reason for a waiting commit.

The installed doctor can be wrong itself. While a commit waits, a fix for that doctor waits too. Run `workshop update` by hand to install the fix.

### What fails

A failed install or doctor puts the clone back. A clone the tick can't move fails too, and stays as it is. That covers local changes, a detached `HEAD`, another branch and commits of its own.

A git lock can end here too. That takes an undo that fails, or a `HEAD` that moves during it.

The clone is not put back where `HEAD` holds a commit that the tried commit lacks. A commit of your own is one. So is an amend, or a newer `main` that you pulled. Workshop then runs the code at `HEAD`.

The notice or error then gives the commit at `HEAD` and one command. Run it to go back by hand. It keeps your work on a `kept-` branch. Then it resets the clone and runs its `install.sh`.

The tick marks a failed commit and leaves it alone, unless that commit waits. A waiting commit is marked once it fails in some other way.

You get one notice with the commit and the reason. The log gets one `check_failed` event. The tick [hides tokens](hide_tokens.md) in the saved reason, the event and the notice.

The tick leaves a commit marked as failed alone until `main` has a newer one. You can still try it with `workshop update`. [`workshop focus`](focus.md#the-lines-worst-first) gives the reason [in quotes](principal_wait.md#quotes-mark-text-from-an-agent), cut at 500 characters.

### Two crashes in a row

A fault can first show after the install. Workshop goes back once two ticks crash in a row on a commit the tick installed. It installs the newest earlier commit that had a good tick. With none on record, it installs the one that was in place before.

A good tick starts the count again. These leave the count as it is:

- A `ToolError` or an `OSError`, such as a failed command, a full disk or an empty reply from Jira
- An `HTTPException` or a `UnicodeDecodeError`, such as a reply that the network cut short
- A `Stop`, a `PipelineError`, a time limit or an answer that is no JSON
- Any error raised from one of those, or while handling one
- A tick with no lock or no DNS

You get one notice with both commits and the error. The log gets one `check_failed` event. On the way back, the tick marks the bad commit as failed. A newer failed commit on `main` keeps that mark instead.

### When the commit stays

A crashed tick still tries a newer `main` first. Where that installs, nothing goes back. Nothing goes back either where you moved the clone. Where the lock stays taken, the next crash tries again.

Workshop goes back once for each install by the tick. It leaves a commit from `workshop update` or a pull by hand. It also leaves one with no record that the tick installed it.

The bad commit also stays where the older one can't read the run files. Going back can fail too, and the notice then names the commit in place. Workshop tries neither case again.

The count is in `workshop-tick-crashes.json`. Where that file is damaged or can't be written, the crash doesn't count.

### What two crashes can't catch

- A fault that stops workshop before the tick starts. The doctor looks for that during the install.
- A fault in the code that goes back. That code comes from the bad commit.
- A fault the tick catches for one run or one feature.
- A crash of the board, `advance` or any other command.
- A state file whose meaning changed. The older commit can misread it, as workshop checks only run files.

### A cut-off install

The tick marks the commit in `workshop-install-failed.json` before the clone moves. A stopped machine or a killed tick leaves that mark.

The next tick then installs that commit once more, even where `main` has a newer one. Anything under [What waits](#what-waits) leaves that try unused. While it holds the commit, the tick goes on to the newer one.

Where that try is cut off too, a later tick sends one notice. It won't try that commit again, so run `workshop update`.

A stop during the git merge can leave changed files or an `index.lock`. The new try then fails or waits, as above. You can pull past the marked commit by hand. The tick then installs only a newer one.

A force-push can drop the marked commit from `main`. The tick then installs what `main` holds instead. A new try of a dropped or passed commit would hold up newer ones.

## A trial of finished PRs together

Workshop can test up to four finished PRs on one CI run. It opens a trial PR that holds them all. Once CI passes, workshop merges that PR and they all land.

Turn it on with `merge_together = true` in `[repos.<name>]`. It is off by default. A trial also needs [the settings that let the tick merge](merge_by_tick.md#merges-by-the-tick).

A trial puts a merge commit on the base, whatever else the repo allows. Each PR in it is one commit on the way there, titled like a squash. An example is `Fix the clock (#12)`.

## Which PRs go in

A PR with [your own go](merge_by_tick.md#your-own-go) goes in first. The PRs the tick can merge come next, in its order. The trial takes the first four. A PR stays out in each of these cases:

- A rule of the tick holds it. A PR with your go follows the rules for a go instead. A key file doesn't keep that one out.
- You marked it ready yourself and gave no go.
- The Principal gave the go. That PR merges alone.
- It is in a stack on GitHub.
- It goes into another branch than the `base` of the repo.
- It conflicts with the base, or with a PR before it in the trial.

These keep a PR out too:

- It was in a failed trial and has no new commit since.
- It has the commits of another PR with [a `merge-after` order](../../../../docs/reference/commands.md).
- The tick gave it up.

A trial starts once two or more PRs can go in. No branch then gets an update from the base. One PR on its own merges alone. PRs also wait for a trial while the base has yet to pass.

### Where no trial starts

PRs merge one at a time in each of these cases. The event log says why once:

- The repo or the rules of its base allow no merge commit.
- The base has a merge queue.
- The base needs an approval, and a PR in line has no admin override. The trial PR has no approval of its own.
- Workshop can't read whether the base allows a merge commit.
- `commands.touched` is set, and workshop finds no check that the base needs. Only such a check proves that CI ran the full suite.

## While a trial runs

No other merge starts in that repo, and other repos go on. `workshop status` says which PRs the trial has. Workshop saves a merge by you or the Principal. The reply says so. That merge goes in after the trial.

`workshop merge-cancel` on a PR in the trial ends the trial. The others go into a new one. Once workshop has asked GitHub for the merge, it refuses a cancel.

## The trial PR

Workshop marks each PR in the trial ready for review. This can start checks on each PR. They run at the same time as those of the trial. Workshop then joins the PRs on top of the newest commit of the base. It does so in the checkout at `path`. The files in that checkout, its index and its local branches stay as they are.

It pushes the result to a new branch and opens a PR for it. The branch name starts with `merge-trial/`. A push hook in that checkout runs on the push.

`workshop merge` and `M` refuse a trial PR, for you and for the Principal. It never shows under Needs you.

## Right before the merge

Once CI passes on the trial, workshop reads all of this again:

1. Each PR passes its own rules, as for a merge alone.
2. The base is at the commit the trial started from.
3. Each PR is at the commit the trial holds.

Where one of these fails, nothing merges. A new trial starts with the PRs that can still go in.

The merge waits where a check still runs on one of the PRs. It also waits where GitHub has yet to show a merge with shared files. The 60-minute limit of the trial still holds.

Workshop takes a new look at CI on the base too. A [red base](../../../../docs/how-to/deploy.md#deploy) ends your go, as it does for a merge alone. A trial with no go in it waits for the base to pass.

Workshop then holds the trial PR to rules of its own. Where one fails, the trial ends. Its PRs then merge one at a time:

- It still goes into the `base` of the repo.
- Nobody asks for changes on it.
- It has no open thread.
- With `commands.touched` set, the base still needs a check.
- The base asks for no approval, or the admin override skips it.

Changes asked for on the trial PR end the trial. Each PR in it can still merge alone. To stop one of them, ask for changes on that PR.

Workshop uses the admin override where each PR in the trial could use it alone.

GitHub can answer the merge with an error. Workshop then reads the trial PR. Where the trial PR did merge, the PRs count as merged. A refusal ends the trial, and its PRs merge one at a time. With no answer, the next look tries again. The time limit then waits until GitHub says if the trial PR merged.

## After the merge

Each PR ends its run as any merged PR does. A push in the last second leaves that PR open, and it goes back in line. GitHub can still show a PR as open 10 minutes later, with no new commit. You then get one notice, and workshop leaves that PR to you.

GitHub can name one merge commit for all of these PRs. The [proof of the new base](install.md#a-proven-commit) then goes by the trial PR.

## Results

| Result | When |
|---|---|
| `passed` | CI passed, and the trial merged |
| `failed` | A check failed twice, or failed once and can't run again |
| `ended` | Nothing merged for another reason. `why` in the event says which |

Workshop runs failed checks once more. Each of them must be a GitHub Actions run, or none runs again.

After `failed`, the PRs merge one at a time. No trial takes a PR again while it is open at that commit. The PR at fault then fails [on its own update](merge_by_tick.md#an-update-whose-checks-fail), and the tick gives it up.

These also send the PRs to merge one at a time:

- CI has no full result 60 minutes after the trial PR opened. A rerun starts a new 60 minutes.
- A step before the result still fails after 60 minutes. Until then, each tick tries it again.
- GitHub or a push hook refuses the trial.
- Someone pushes to its branch, or closes or merges its PR.
- GitHub won't say which checks the base needs.

Where CI skips a check the base needs, the trial ends at the time limit. The same goes where CI skips every check. Any other skipped check counts as passed.

### What stays on GitHub

Where a trial doesn't merge, workshop closes its PR. It deletes the branch after any result. It leaves a branch where someone else added a commit. GitHub can also refuse to close the PR or to delete the branch. Where it gives no answer, workshop keeps trying for 60 minutes. `why` in the event says what stays.

## The event

Each trial logs one `merge_trial` event. `workshop events` lists its fields. Where the trial merges, each PR the tick put in also gets a `merged_by_tick` event.

`moved` is about a trial that didn't merge. It is true where the base or a PR had moved. It is also true where GitHub refuses to show one of them.

`minutes` runs from the start of the trial to the end of its last check.

## Minutes for each merge

`workshop stats` prints the median minutes for each merge with PRs in line. It gives one line for each week, with the number of merges.

The time for a merge starts at the merge before it in that repo. It counts only where the run of its PR ended before that. A trial shares its time evenly over the PRs it merged. A PR that merged 10 or more minutes after the others counts alone. A merge whose clock moved back doesn't count.

## Two installs on one repo

You and a colleague can each run workshop on the same repo. Each install puts a mark of its own in the names of its trial branches. It never closes or deletes a trial with another mark.

The mark is in `merge-trial-mark.json` in the state folder. An install that loses this file gets a new mark. Where [the saved trial](#after-a-tick-that-stopped-halfway) goes too, its PR stays open. Close that PR and delete its branch yourself.

## After a tick that stopped halfway

Workshop keeps the trial in `merge-trials.json` in the state folder. It saves the trial before each step. The next tick goes on from there. After a stop in the merge itself, it first reads whether the trial PR merged.

A trial saved by a version that only tested never merges. Workshop closes it and starts a new one.

A lost or damaged file counts as no trial. Before the next trial, workshop looks for old branches with [its own mark](#two-installs-on-one-repo). It closes the PR of each and deletes the branch. A branch where someone else added a commit stays. The lost trial logs no event.

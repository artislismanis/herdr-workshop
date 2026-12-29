## A trial of finished PRs together

Workshop can test up to four finished PRs on one CI run. It opens a trial PR that holds them all. Then it logs the result of the checks.

Nothing merges on a trial. Each PR still merges by [the rules of the tick](merge_by_tick.md#merges-by-the-tick), beside the trial.

Turn it on with `merge_together = true` in `[repos.<name>]`. It is off by default. A trial also needs [the settings that let the tick merge](merge_by_tick.md#merges-by-the-tick).

## Which PRs go in

The trial takes the first four PRs in the order the tick merges them. A PR stays out in each of these cases:

- A rule of the tick holds it.
- You marked it ready yourself, or gave the go to merge it.
- The tick started its merge, or gave it up.
- It is in a stack on GitHub.
- It goes into another branch than the `base` of the repo.
- It conflicts with the base, or with a PR before it in the trial.

Fewer than two PRs start no trial. Each repo runs one trial at a time. Workshop tests the same PRs again only after one gets a new commit.

## The trial PR

Workshop joins the PRs on top of the newest commit of the base. It does so in the checkout at `path`. The files in that checkout, its index and its local branches stay as they are.

It pushes the result to a new branch and opens a draft PR for it. The branch name starts with `merge-trial/`. A push hook in that checkout runs on the push.

The trial leaves the PRs in it alone. It never pushes to one, merges it, approves it or comments on it.

`workshop merge` and `M` refuse a trial PR, for you and for the Principal. The Review tab lists it as a draft of yours.

## Results

| Result | When |
|---|---|
| `passed` | No check failed, and each one the base needs ran and passed |
| `failed` | A check failed twice, or failed once and can't run again |
| `ended` | There is no result, and `why` in the event says the reason |

Workshop runs failed checks once more. Each of them must be a GitHub Actions run, or none runs again.

These end a trial with no result:

- Its checks have no full result 60 minutes after its PR opened. A rerun starts a new 60 minutes.
- GitHub or a push hook refuses it. Where GitHub gives no answer, the next tick tries again.
- Someone pushes to its branch, or closes or merges its PR.
- GitHub won't say which checks the base needs.
- Someone turns the setting off.

After any result, workshop closes the trial PR and deletes its branch. It leaves a branch where someone else added a commit. GitHub can also refuse to close the PR or to delete the branch. `why` in the event says what stays.

Some repos have CI that skips drafts. A trial there gets no checks and ends at the time limit. It ends that way too where GitHub skips each check, or one the base needs. A trial can pass with any other check skipped.

## The event

Each trial logs one `merge_trial` event. `workshop events` lists its fields.

A new commit on the base or a PR leaves the trial running. `moved` in the event is then true. `moved` is also true where GitHub refuses to show the base or a PR.

`minutes` runs from the start of the trial to the end of its last check.

## Two installs on one repo

You and a colleague can each run workshop on the same repo. Each install puts a mark of its own in the names of its trial branches. It never closes or deletes a trial with another mark.

The mark is in `merge-trial-mark.json` in the state folder. An install that loses this file gets a new mark. Where [the saved trial](#after-a-tick-that-stopped-halfway) goes too, its PR stays open. Close that PR and delete its branch yourself.

## After a tick that stopped halfway

Workshop keeps the trial in `merge-trials.json` in the state folder. It saves the trial before each step. The next tick goes on from there.

A lost or damaged file counts as no trial. Before the next trial, workshop looks for old branches with [its own mark](#two-installs-on-one-repo). It closes the PR of each and deletes the branch. A branch where someone else added a commit stays. The lost trial logs no event.

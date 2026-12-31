# Waiting for the base to be green

The base of a PR, such as `main`, can be red. A run that builds a work item waits at `ci` where every failed test also fails on the base. Where one failed test passes on the base, the run goes back to `build`.

A wait uses up no round and no slot, and no agent works on it. While it waits, `workshop status` lists the run as `held`. The line has the first failed test and the age of the wait.

## When it waits

Workshop matches tests by full name, whichever CI job ran them. It reads names from `pytest` and from the `not ok` lines of `bats`.

A failed `subTest` counts as its whole test. The full name of a `bats` test is its file and title.

- At least one failed test must have a name. A red lint alone sends the work back.
- The run can also wait where a failed step beside that test has no test name. The base must fail that step of that job, with no name there either. Workshop doesn't compare the words of the two logs. Where `gh` gives no step name, the job alone decides.
- Each check of the PR must end inside the time limit of `ci`.
- A run stacked on the PR of another run never waits.

A job with no test name can hide a fault of the branch. That fault comes out once workshop merges the base in. The work goes back then.

### Which commit of the base decides

A green newest commit on the base sends the work back to `build`. Otherwise the last commit whose checks have all ended decides. It must list each required check too.

- A required check can run only on PRs, such as one on the PR title. Workshop leaves it out where none of the last ten commits has it.
- Workshop skips a commit with no checks. The one before it then counts as the newest.
- A cancelled check counts as ended. Workshop reads no failed test from it.
- While the newest commit runs, its failures can start the wait too. `ci` looks again until they do or its checks end. At the time limit of `ci`, the work goes back to `build`.

### What workshop can't read

The work goes back where workshop can't read what failed, and `events.jsonl` says why:

- a failed step with neither a test name nor an error line
- `pytest` errors, or names of failed tests that don't match the count
- a `bats` failure with no file
- a red check from outside GitHub Actions, as workshop can't read its log
- a base where none of the last ten commits can decide, once the newest has ended

### Beside the reviews

A PR can open before the reviews. Workshop then compares it with the base as they end, by the same rules. No wait starts there.

- Findings go back alone where the base fails the same tests. No round of `ci` counts.
- Where the base fails the same tests and the reviews pass, the run goes on. `ci` starts the wait.
- Findings wait while running checks can still change that answer. They wait no longer than the time limit of `ci`.

## How it ends

Each tick looks for a green base, where the required checks pass. With none required, every check must pass. Until then, the wait goes on while the newest commit has checks running.

- Workshop merges a green base in, pushes and waits for the new checks. A PR out of draft waits for your go before that push.
- Where the branch already has the newest commit of the base, workshop reruns the failed checks of the PR. It reruns only [GitHub Actions runs](../../../../docs/reference/pipelines.md#a-red-check-the-base-doesnt-require) in the repo of the PR, on its newest commit. Any other red check needs a rerun by hand, such as one on Azure Pipelines. Until that passes, `ci` counts the check as red.
- Where the merge clashes, see [a clash at `ci`](../../../../docs/reference/pipelines.md#a-clash-at-ci).
- A newer commit on a red base can pass one of the failed tests. That ends the wait, and going back counts as a round. So can a cancelled check, where no other check there fails that test.
- The wait has no time limit. `workshop drop` ends the run.

Some runs get [the base before a push](early_update.md). In those, a pass of a review holds over the merge of the green base. A `safe` second check holds too.

In any other run, that merge makes the reviews start again. That goes for [the runs with no update](early_update.md#runs-with-no-update). It also goes for a repo with no rule that a branch must be up to date. A failed read of that rule counts as no rule, and workshop logs `check_failed`.

Workshop reads the PR again once the wait ends. A push by someone else stops the run then. Where the base is green, a closed PR stops it too.

Count the waits by the `base_wait` events in `events.jsonl`.

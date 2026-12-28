# Waiting for the base to be green

A broken base can fail the CI of a PR. The `ci` step of a run that builds a work item can then wait. The work stays at `ci`. A wait starts no agent and takes up zero slots.

While it waits, `workshop status` lists the run as `held`. The line has the first failed test or job. It also has the age of the wait.

## When it waits

The base must fail each thing that failed on the PR. Workshop matches tests by full name, whichever CI job ran them. It reads names from `pytest` and from the `not ok` lines of `bats`.

- A job with no test name needs the same job red on the base. It must fail at the same step, with the same log apart from times.
- A green newest commit on the base sends the work back. Otherwise the last commit with all checks ended decides. A commit with a cancelled check doesn't count.
- Each check of the PR must end inside the time limit of `ci`.
- A run stacked on the PR of another run never waits.

The work also goes back where workshop can't read a log. That includes a `pytest` or `bats` log whose names don't add up to its count. `events.jsonl` says why.

## How it ends

The tick reads the base until it is green. That means a pass on the checks it requires. A base with no such list must pass each check.

- Workshop merges a green base in, pushes and waits for the new checks. A PR out of draft waits for your go before that push.
- The branch may already have that commit. Workshop then reruns the failed checks of the PR.
- Where the merge clashes, see [a clash at `ci`](../../../../docs/reference/pipelines.md#a-clash-at-ci).
- The wait has no time limit. `workshop drop` ends the run.

Workshop reads the PR again once the base is green. A push by someone else or a closed PR stops the run then. Count the waits by the `base_wait` events in `events.jsonl`.

# Waiting for the base to be green

The base of a PR, such as `main`, can be red. A run that builds a work item waits at `ci` where every failed test also fails on the base. Where one failed test passes on the base, the run goes back to `build`.

A wait uses up no round and no slot, and no agent works on it. While it waits, `workshop status` lists the run as `held`. The line has the first failed test or job. It also has the age of the wait.

## When it waits

Workshop matches tests by full name, whichever CI job ran them. It reads names from `pytest` and from the `not ok` lines of `bats`.

A failed `subTest` counts as its whole test. The full name of a `bats` test is its file and title.

- A job with no test name needs the same job red on the base. It must fail at the same step, with the same log apart from times. Where `gh` gives no step name, the job and the log decide.
- A green newest commit on the base sends the work back to `build`. Otherwise workshop compares with the last commit whose checks have all ended. A commit with a cancelled check doesn't count.
- Each check of the PR must end inside the time limit of `ci`.
- A run stacked on the PR of another run never waits.

The work also goes back where workshop can't read a log. That includes a `pytest` or `bats` log whose names don't add up to its count. It also includes a log that gives no file for a `bats` failure.

A red check from outside GitHub Actions has no log to read, so the work goes back there too. `events.jsonl` says why.

## How it ends

Each tick reads the base. It is green once the checks it requires pass. Where it requires none, every check must pass.

- Workshop merges a green base in, pushes and waits for the new checks. A PR out of draft waits for your go before that push.
- Where the branch already has the newest commit of the base, workshop reruns the failed checks of the PR.
- Where the merge clashes, see [a clash at `ci`](../../../../docs/reference/pipelines.md#a-clash-at-ci).
- A newer commit on a red base can pass one of the failed tests. That ends the wait, and going back counts as a round.
- The wait has no time limit. `workshop drop` ends the run.

Workshop reads the PR again once the wait ends. A push by someone else stops the run then. Where the base is green, a closed PR stops it too.

Count the waits by the `base_wait` events in `events.jsonl`.

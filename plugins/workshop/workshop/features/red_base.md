# Waiting for the base to be green

The base of a PR, such as `main`, can be red. A run that builds a work item waits at `ci` where every failed test also fails on the base. Where one failed test passes on the base, the run goes back to `build`.

A wait uses up no round and no slot, and no agent works on it. While it waits, `workshop status` lists the run as `held`. The line has the first failed test or job. It also has the age of the wait.

## When it waits

Workshop matches tests by full name, whichever CI job ran them. It reads names from `pytest` and from the `not ok` lines of `bats`.

A failed `subTest` counts as its whole test. The full name of a `bats` test is its file and title.

- A failed step with no test name needs the same step of the same job to fail on the base. That step must name no test either. Workshop doesn't compare the words of the two logs. Where `gh` gives no step name, the job alone decides.
- A green newest commit on the base sends the work back to `build`. Otherwise workshop compares with the last commit whose checks have all ended. A commit with a cancelled check doesn't count.
- That older commit can give no reason to wait while the newest still runs. `ci` then looks again until the newest gives a reason or its checks end. At the time limit of `ci`, the work goes back to `build`.
- Each check of the PR must end inside the time limit of `ci`.
- A run stacked on the PR of another run never waits.

A job with no test name can hide a fault of the branch. That fault comes out once workshop merges the base in. The work goes back then.

The work also goes back where workshop can't read a log. One case is a step with no test name and no error line. Others are names that don't add up to the count, or a `bats` failure with no file.

A red check from outside GitHub Actions has no log to read, so the work goes back there too. `events.jsonl` says why.

### Beside the reviews

A PR can open before the reviews. Workshop then compares it with the base as they end, by the same rules. No wait starts there.

- Findings go back alone where the base fails the same tests. No round of `ci` counts.
- Where the base fails the same tests and the reviews pass, the run goes on. `ci` starts the wait.
- Findings wait while running checks can still change that answer. They wait no longer than the time limit of `ci`.

## How it ends

Each tick looks for a green base, where the required checks pass. With none required, every check must pass. Until then, the wait goes on while the newest commit has checks running.

- Workshop merges a green base in, pushes and waits for the new checks. A PR out of draft waits for your go before that push.
- Where the branch already has the newest commit of the base, workshop reruns the failed checks of the PR.
- Where the merge clashes, see [a clash at `ci`](../../../../docs/reference/pipelines.md#a-clash-at-ci).
- A newer commit on a red base can pass one of the failed tests. That ends the wait, and going back counts as a round.
- The wait has no time limit. `workshop drop` ends the run.

Workshop reads the PR again once the wait ends. A push by someone else stops the run then. Where the base is green, a closed PR stops it too.

Count the waits by the `base_wait` events in `events.jsonl`.

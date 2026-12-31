---
type: How-to
title: "Write a qa command"
description: "Write the command a repo's qa step runs."
tags: ["qa"]
status: draft
---
## Writing a qa command

`qa` is worth most when it runs what CI runs, including checks against your warehouse or cloud, so a run fixes its own failures before you see them. One line is fine for a small repo. Past that, put a script in `~/.config/workshop/qa/` and point `commands.qa` at it. What a run expects of it:

- **Leave the worktree as it found it.** After `qa`, workshop compares the files with how they were before it, ignored ones aside, and fails the step on any change, naming the files in `qa.md`, as they'd land in the PR. It lists them for a `qa` stopped at its time limit too, where the list may include temporary files its cleanup then removes. It doesn't put them back. A run that stops with such files waits for you, and the Operator leaves it alone. A review stops instead if `qa` changed tracked files. Run tools that rewrite files, such as `terraform init` and its lock file, in a temporary copy.
- **Check logins first.** Set `preflight` beside `qa` to a cheap command that fails on an expired login and says how to renew it:

  ```toml
  [repos.my-app.commands]
  preflight = "aws sts get-caller-identity"
  qa = ["npm run lint", "npm test"]
  ```

  It runs before `qa`, and its output is the report until `qa` starts. If it fails, or hasn't finished in 2 minutes, as a login waiting for you in a browser won't, the run stops as `login` without running `qa` or sending any work back. Renew the login, then `retry`. `workshop doctor` runs it too. A restart of the machine can kill a preflight before it exits. The step then starts again once, after 10 minutes. It doesn't where files changed. See the [`process died` rule](../reference/operator.md).
- **Clean up what it builds.** Drop schemas, stop clusters, remove temp files in a `trap … EXIT`. Add `trap "exit 143" TERM INT`: a `qa` past its time limit gets `SIGTERM` (to its whole process group), and without that line the cleanup doesn't run. Whatever is still running 30 seconds later is killed. In a list, each item needs its own traps.
- **Keep runs apart.** Two runs can test at once, so name anything shared by the worktree, such as a schema suffix from `basename "$PWD"`.
- **Expect a wait.** `qa` runs one at a time with every [other full suite](../reference/commands.md) on the machine. It can also wait for [cores from the pool](../reference/commands.md#sharing-the-cores). Neither wait counts against its limit. No config is needed. `workshop status` says which run has the line. It also lists each `qa` that waits, and for how long. Workshop stops a `qa` that [makes no progress](../reference/commands.md#this-machine) for 3 minutes. It counts as past its time limit, and its traps still run. If yours waits longer on a silent remote service, make it print meanwhile.
- **Fit the time limit.** `qa_minutes` under `[repos.<name>]`, else the step's `minutes`, else 45. It covers the whole of `qa`, a list included. A `qa` stopped there that changed no files runs once more, a minute later, before the run stops for you, so a hang can take twice the limit to reach you. One that dies with no exit code and changed no files runs once more after 10 minutes. A new `qa_minutes` counts for a `qa` already running, but workshop wakes itself only at the limit `qa` started with, so after raising it, a hang past the new limit waits for the next `tick` or agent event to be stopped. Build or test less than CI if needed, such as changed models and their direct children, and leave the rest to CI. For pytest, workshop sets `faulthandler_timeout` in `PYTEST_ADDOPTS` to a quarter of the limit, at most 120 seconds, so a test stuck that long leaves a stack dump in `qa.md`. That beats the repo's own ini setting, and one on the command line beats it.
- **Settings arrive through `.worktreeinclude`.** A gitignored `.env` reaches the worktree only if the repo's `.worktreeinclude` lists it, and nothing loads it for you: `set -a; . ./.env; set +a`. In a list, load it in each item that needs it.
- **Decide how it fails.** One string stops where your script does. A list runs every item and fails at the end, so one report shows every problem. Items share nothing, so a `cd` or a variable in one doesn't reach the next.
- **Check values copied by hand.** Where two files hold the same value, such as a route, add `workshop pairs` to `qa`. It checks only the [pairs you list](../../plugins/workshop/workshop/features/pairs.md) in `.workshop/pairs.toml` or in your config folder.

The `proof` step, and [tests for blocking findings](../reference/pipelines.md#tests-for-blocking-findings), need a second command, `test`, which runs one test, such as `test = "uv run pytest \"$TEST\""`. It's one string, and the builder's test id, or a hidden test's, arrives in `$TEST`. Keep the quotes, as the id comes from an agent. It must exit non-zero when the test fails, and leave the files as they were, so send any output it writes to an ignored path.

## Testing only what a change touches

Set `touched` where CI runs the full suite on each PR. Keep the quick checks in `qa`. In `touched`, give each pattern of test files the command that runs them:

```toml
[repos.my-app.commands]
qa = "./lint.sh"
touched = { "tests/*.bats" = "bats {files}", "tests/**/test_*.py" = "uv run pytest -n 4 {files}" }
```

Patterns and file names start at the repo root, and `**` crosses folders. Workshop quotes each name, so leave `{files}` bare.

A changed test file runs if a pattern finds it and there is room to name it. Up to 30 more run because they cover changed code, closest first. A test covers a changed file if it shares its name, mentions it or imports it.

All your `touched` commands share 100,000 bytes of file names, with changed test files first. Workshop passes the whole `qa` command as one argument, which Linux caps at 128 KiB. CI runs the files that get no room.

If a test only imports something else that uses the file, CI alone runs it. The same goes for a test that scans every file, as nothing links it to the file you changed. Name those in [`whole_repo`](#tests-that-read-the-whole-repo).

With `touched` set or not, the builder runs less than `qa` does. It leaves the rest to `qa` and CI. It runs:

- the tests it wrote or changed
- the tests named after the files it changed
- any test that a report says failed
- your [`whole_repo`](#tests-that-read-the-whole-repo) command, before it ends a turn that changed files

This holds wherever the builder changes code or looks into a failed fix. `workshop stats` lists [test minutes](../../plugins/workshop/workshop/features/test_minutes.md) by step.

With `touched` set, `qa` runs outside the line for full suites. Several can run at once, each on its own [cores](../reference/commands.md#sharing-the-cores). With `-n 4`, a command asks for 4 cores. It never gets more workers than cores. Keep any command that takes the line itself out of it: here, `LINT_IN_LINE=1 ./lint.sh`.

- In `qa.md` you find a count of the test files. For changed or covering ones that don't run, you get a count and up to ten paths. A list of them all can be too long to start `qa`. A command with no files is skipped, and `qa.md` says that too.
- Prompts tell agents to run test files by name, through `workshop suite --files`, and never the full suite.
- The builder gets your `touched` commands. It puts its own test files in `{files}`.
- A work item won't start on a pipeline with no `ci` step after `qa`.
- The `ci` step waits for each check the base requires. A PR with no checks, or only skipped ones, stops the run.
- `workshop merge` needs at least one required check that it can read, and a pass from each. In a GitHub stack, the branch under the bottom PR sets those checks. Each open PR below must pass them too.

## Tests that read the whole repo

Some tests read every module, prompt or doc page. A change anywhere can break them. Set `whole_repo` to one command that runs them all:

```toml
[repos.my-app.commands]
qa = "./lint.sh"
whole_repo = "uv run pytest -n 4 @tests/whole_repo.txt"
```

To find them, search for calls that list folders, such as `glob` or `os.walk`. Keep the tests that list your code, prompts or docs. Check helpers and child processes too.

List them in a text file, one path a line, from the repo root. Pytest reads it as `@tests/whole_repo.txt`. A blank line or an empty file makes pytest run every test.

Add a test that fails on those. It fails on a path that is gone too. Workshop has [one](../../plugins/workshop/tests/test_whole_repo.py). Without pytest, use any shell command, such as your own script.

- `qa` runs it after its own commands and before the `touched` ones.
- A command that `qa` already lists runs once.
- The builder runs `whole_repo` through `workshop suite --files`, on [cores from the pool](../reference/commands.md#sharing-the-cores).
- `whole_repo` needs a `qa` command beside it.
- Each build and `qa` waits for it, so leave a slow test to CI.

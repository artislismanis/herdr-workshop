---
type: How-to
title: "Troubleshooting"
description: "Look up a stopped run or a `FAIL` line of `workshop doctor`: what it means, why workshop stops and the fix."
tags: ["stops", "doctor"]
status: draft
---
## Stops

`workshop explain <key>` prints why a run stopped. Search this page for words from that reason. [Answering a stop](../reference/commands.md#answering-a-stop) lists the commands each stop takes.

### `agent gone`

`Agent <name> has gone, so <step> didn't finish.` The pane or its agent closed. Workshop can't tell that the step is done. Run `workshop retry <key>` to start it again.

### `quiet`, `deadline`, `time limit`

`showed nothing new for`, `passed its deadline of` or `ran past its time limit`. A hung agent would keep its slot, so workshop stops. Look in its pane. Run `workshop retry <key> "<note>"`, or `workshop override <key>` where the work is done.

### `command died`

`<step> process died without an exit code.` A restart of the machine can do this. With no exit code, workshop can't say the step passed. Read the report, then run `workshop retry <key>`.

The [`process died` rule](../reference/operator.md) restarts four things after 10 minutes. They are `qa`, its preflight, the proof and the hidden tests. Each step gets one restart. A second death stops the run.

The run stops at once where the dead command changed files. It does too where an edit was lost or nothing can be checked. An edit is lost when a file changes under the base run.

### `permission prompt`

`Agent <name> is waiting for an answer in its pane.` Workshop can't type at a prompt. Answer it in the pane, and the run carries on. Check with `workshop explain <key>`. Where the prompt has gone and the run stays stopped, run `workshop retry <key>`. See [a prompt in the pane](../reference/commands.md#a-prompt-in-the-pane).

### `trust prompt`

`<step> is blocked at Claude Code's trust prompt, so it can't start.` Only you can trust a folder. Run `cd <repo> && claude`, accept, then `/exit`. Then run `workshop retry <key>`.

### `question`, `denied`, `blocked`

`<step> asks:`, `The work item needs clarifying`, `The AI review needs your call` or `No tests could be written`. An agent can't go on without you. Run `workshop answer <key> "<text>"`.

`The app couldn't be run` is a failure and takes no answer. Read the report and fix what kept the app from running. Then run `workshop retry <key>`.

A `denied` question is about a refused command. A yes doesn't lift the refusal. Run the command yourself or name another way in your answer.

### `gate`, `rejected`

`needs your approval` or `The report needs your go` is a planned wait. Run `workshop approve <key>`, or `workshop send-to <key> <step> "<note>"` for a change.

`Rejected at <step>` means you said no and the step has nowhere to send it. Run `workshop send-to <key> <step> "<note>"` or `workshop drop <key>`.

### `rounds`, `round cap`

`<step> still says <verdict> after`, `CI still fails` or `sent <n> bad diffs for protected files`. Agents could loop without end, so workshop caps the tries. Read the findings. Then pick one:

- `workshop retry <key> "<note>"` tries again with your advice.
- `workshop rethink <key> "<note>"` builds another way, at the round cap of a review.
- `workshop override <key>` accepts the step as it is.

### `fresh-read`, `fresh read`

`The fresh read of this run advises to` or `failed, so there is no advice`. Steps sent the work back three times, and a [new agent read it](../../plugins/workshop/workshop/features/fresh_read.md). Read its report, where it wrote one. Then run `workshop retry <key>` or `workshop send-to <key> tasks "<note>"`, or drop the run.

### `CI`, `watch`

`CI hasn't finished after`, `No checks ran`, `GitHub still has the old head`, `CI needs`, `ci failed:` or `watch: three pushes haven't settled CI`. Workshop can't call the PR green. Fix CI on GitHub, then run `workshop retry <key>`.

For `No checks ran`, start CI. Then run `workshop retry <key>`. Or, where the reason names `touched`, take it out of the commands of the repo. That needs `workshop start <repo> <key> --restart`, which builds again.

### `Copilot`

`Copilot left`, `Copilot threads still open`, `Copilot hasn't reviewed`, `copilot failed:` or `GitHub didn't request a Copilot review`. The review isn't settled. For the first four, reply to any open threads on the PR. Then run `workshop retry <key>`.

For `GitHub didn't request a Copilot review`, turn that review on for the repo on GitHub. Then run `workshop retry <key>`. To go without it, set `copilot = false` under `[review]` for the repo. A run reads the setting only as it starts, so a retry stops again. Run `workshop start <repo> <key> --restart`, which builds again.

### `budget`

`It has spent $<n>, at least twice its first budget of $<n>`. The run waits, so it can't spend more without you. Run `workshop override <key>` to carry on, or `workshop retry <key>` to run the step again. The run won't stop for spend again.

Where those words follow another reason, the step failed too. Look that reason up first, as `override` passes the failed step. Only you can clear the stop.

### `throttle hold`, `usage`

`The 5h limit is <n>% used`, `The usage limit cut <step> off` or `Usage data is missing or old`. Workshop keeps some of your Claude limit for you. The hold lifts by itself. `workshop status` says why it holds.

`workshop start <repo> <key>` starts a new work item past the hold on new work. Its agent steps can still wait. To change the limits, set `hold_new_at`, `hold_steps_at` or `reserve` under `[throttle]`. See [limits](../reference/safety.md#limits).

### `weekly pace`

`The weekly limit is <n>% used with <time> to go, faster than it can last.` The hold lifts by itself, as `workshop status` shows. `workshop start <repo> <key>` starts a new work item anyway, but its agent steps can wait. Set `weekly_pace_margin` or `weekly_pace_stop` under `[throttle]` for a different pace.

### `github`

`GitHub's hourly limit holds it`. GitHub refuses calls, so workshop waits and then goes on by itself. Run `workshop status` for the latest end of the wait. See [the hourly limit](../../plugins/workshop/workshop/features/github_limit.md).

### `files`

`Waits for <key>, which plans to change <path> too`. Two runs would change one file at once. This run goes on by itself, as `workshop status` shows. The `priority` label on the work item skips the wait.

### `base`

`Waits for <base> to be green. It fails there too`. The base of the PR fails the same tests. A new build has nothing to fix. `workshop status` lists the wait.

Fix the base. Workshop then merges in what is new there and runs CI again. A PR out of draft waits for your `workshop approve <key>` before that push. To end the run, use `workshop drop <key>`. See [waiting for the base](../../plugins/workshop/workshop/features/red_base.md).

### `clash`

`Waits for the Principal to weigh a clash with the plan of`. Two plans set opposite rules, so workshop holds the build. `workshop status` shows the wait. Where it asks you, run `workshop answer <key> "<text>"`. See [when two plans clash](../../plugins/workshop/workshop/features/plan_clash.md).

### `on-hold`, `your note`

You set the run aside. After `workshop hold`, run `workshop hold off <key>`. Where the reason says `You stopped it at <step>`, run `workshop retry <key> "<note>"`. Where it says `Done line <n> is saved, but`, run the command it gives.

### `conflict`

`A conflict needs your call`, `A merge is still in progress` or `fix-conflict failed:`. Workshop won't guess which side wins. Settle it in the worktree, as the reason says. Then run `workshop retry <key>`.

### `stack`

`The PR for <key> below it`, `has commits of its own on` or `Moving onto`. Moving the branch could lose work.

- Where the reason gives a `git rebase`, run it. Then run `workshop retry <key>`.
- Where the reason says `Rename the branch`, do that. Then run `workshop start <repo> <key> --restart`.
- Where the reason says `Move it by hand`, a new name doesn't help. Run `git fetch origin` and `git rebase --onto origin/<new base> origin/<old base>` in the worktree. The reason has the old base after `of its own on` and the new one after `onto`. Then run `workshop start <repo> <key> --restart`.
- For a closed PR below, run `workshop drop <key>`, or move the branch by hand.

### `stale base`

The base has commits the branch lacks. Workshop won't push or merge over them.

- `origin/<base> isn't merged into this branch`: run `git merge origin/<base>` in the worktree and commit. Then run `workshop retry <key>`.
- `<PR> isn't merged: <lower PR>, below it in the stack, is <n> commits behind`: run `workshop merge <lower PR link>` first.

### `commit refused`, `refused commit`

A commit or a move of the branch failed. `git commit failed:` means a hook of the repo said no. In a run with a `build` step, `build` gets two tries at it first. `Couldn't move`, `Merging the PR's head` and `glossary` name their own cause. Fix it in the worktree, then run `workshop retry <key>`. See also `stale base`.

### `push refused`

`Someone else pushed`, `The PR's head is`, `The PR is <state>`, `The worktree is on`, `The fixes in`, `Its checkout is at` or `GitHub has`. A push could drop or miss work. Look at the PR and do what the reason says. Then run `workshop retry <key>`, or `workshop drop <key>` for a merged or closed PR.

### `safety`, `rule`

A guard on the diff, the files or the commands stopped the run. See [safety](../reference/safety.md#safety).

- `committed what looks like a secret`: rewrite the commits in the worktree. The `git reset --soft` command in the reason is one way. Commit again without the secret, and only then run `workshop retry <key>`. A retry or `workshop override <key>` before that keeps the secret. If the agent pushed the secret, change the secret too. A rewrite doesn't take it back.
- `went against the diff rules`: undo it, or take it with `workshop override <key>`.
- `adds or changes hooks`: restore the file, or accept the hooks with your own `workshop retry <key>`.
- `changed tracked files`, `is read-only but changed files` or `changed lockfiles`: restore them, then `workshop retry <key>`.
- `left processes running`: stop them, then `workshop retry <key>`.

### `report`

`finished without writing`, `gave no valid verdict`, `has no readable`, `was cut off by the usage limit`, `was cut off by an API error`, `was cut off by a passing API error` or `The line`. Workshop acts only on a whole report it can read. Fix the line the reason names, if any. Then run `workshop retry <key>`. After a usage limit, wait for the reset first.

### `proof`

`The proof's`, `A hidden test's run`, `The hidden tests go where` or `The check says a hidden test`. Workshop can't trust the test run, or won't write over your files. A run of the proof or a hidden test with no exit code starts again once. See [`command died`](#command-died). A test run of a finding never does. Do what the reason says, then run `workshop retry <key>`. To have the tests written again, run `workshop send-to <key> acceptance-tests "<note>"`.

### `step failed`, `tool error`

`<step> failed. See`, `<step> failed: <error>`, `GitHub didn't merge` or `Publishing to`. A check or a tool failed, so the step has nothing to hand on. Read the report and fix the cause. Then run `workshop retry <key>`, or `workshop send-to <key> build "<note>"`.

### `login`

`login: preflight failed` or `didn't finish`. The login check of the repo failed, so the step would too. Read the report and sign in again. Then run `workshop retry <key>`.

### `setup`

`Set git user`, `no prompt called`, `is checked out in`, `has gone`, `holds no work` or `has changed since the last review`. The checkout or the config isn't ready. Do what the reason says, then run `workshop retry <key>`. For lost commits, run `workshop start <repo> <key> --restart`.

### `nothing to do`

`The agents changed nothing`, `has no new commits` or `This run works on a PR that exists`. No step has work left. Run `workshop drop <key>` to end it.

`hasn't stopped` is what `workshop talk` says of a run that is still going or has ended. There is nothing to fix, so don't drop the run. `workshop status` lists the runs still going.

### `broken`, `changed`, `failed`

Each of these names covers many stops. `broken` means something died, hung or can't start. `changed` means the branch, PR or checkout moved. `failed` means a test or a command failed. Run `workshop explain <key>` and find its words above. Then run the command there, such as `workshop retry <key>`.

### `other`, `unknown`

Workshop has no closer name for the stop. Run `workshop explain <key>` and read the report it names. Fix the cause, then run `workshop retry <key>`. `workshop override <key>` accepts the step. `workshop send-to <key> <step> "<note>"` moves the run. A command that doesn't fit changes nothing and prints those that do.

### `quarantine`

`quarantined after repeated failed runs`. The work item failed too often, so workshop won't start it. `workshop doctor` lists these. Fix the cause, remove the `ai-quarantined` label and run `workshop start <repo> <key>`. `--over-cap` starts it with the label on. See [a work item that keeps failing](send-work-back.md#a-work-item-that-keeps-failing).

### `isn't approved`

`<PR> isn't approved`. `workshop merge` won't merge without the approval. An update of the branch can dismiss one. Approve the PR on GitHub, then run `workshop merge <PR link>`.

### `not a PR link`

`not a PR link: <text>`. The command takes the full address, `https://github.com/<owner>/<repo>/pull/<number>`. Run it again, such as `workshop pr <PR link>`.

## `workshop doctor` checks

Each failed check prints `FAIL`, its name and why. A `warning:` passes, so it has no entry here. Most warnings say their own fix.

### `tool`

A tool is missing or too old. A run would fail part way. Install the version the line names, from [tools](../reference/install.md#tools). Then run `workshop doctor --no-launch`.

### `tool workshop`

The link at `~/.local/bin/workshop` is missing or broken. The guard hooks of the agents run it. Without it, they refuse each Bash call. The line has two ways to install again. In a clone, run `./install.sh`. For the plugin alone, run the `herdr` command. Then run `workshop doctor --no-launch`.

### `config`

You have no config file yet. The command on the line copies the example. Run it and add your repos. Then run `workshop doctor --no-launch`.

### `herdr server`, `gh login`, `name resolution`

Workshop runs agents through herdr and reads GitHub through `gh`. Start herdr, run `gh auth login` or fix your DNS, as the line says. Then run `workshop doctor --no-launch`.

### `checkout`, `git identity`, `base branch`

A run can't make its worktree or commit. Fix `path` or `base` in the table of the repo. Or set `git config user.name` and `user.email`. For a missing base, run `git fetch origin`. Then run `workshop doctor --no-launch`.

### `checkout trusted`, `run folder trusted`

Claude Code would ask to trust the folder, which stops a run. Run the command on the line, accept, then `/exit`. Then run `workshop doctor --no-launch`.

### `auto_approve`, `pipelines`, `profiles`, `prompts`

Workshop can't use a setting or a file of yours. A run would ignore it or stop. The line names it. Edit it, then run `workshop doctor --no-launch`. See [change a pipeline](change-a-pipeline.md).

### `old names`

A pipeline file of yours has old names, and workshop refuses it. The line has each old name with the new one. Change them in the file, or rename the file where the line says so. Old names in `config.toml` fail as `config`, with the same fix. Then run `workshop doctor --no-launch`. If `saved files` fails too, [move the saved files](move-saved-files.md).

### `saved files`

Workshop can't use a file in its state folder. Where the line says `The saved files have old names`, follow [move the saved files](move-saved-files.md). Where it says `can't be read`, mend that file or put back a copy of it. Then run `workshop doctor --no-launch`. A bad run file also stops [new runs and merges](../reference/run-files.md#a-run-file-that-cant-be-read) in every repo.

### `diff rules`, `feature`, `scorer`, `publisher`

An add-on can't load or its settings are wrong. Workshop would skip a guard or a result. Fix what the line names, then run `workshop doctor --no-launch`.

### `agents_skip_memory`

A file on your list is gone or still loads, or `claude -p /context` gave no context report. Until you fix it, agents can load what you meant to leave out. Fix the file or your list as the line says. Where there is no report, run `claude -p /context` yourself to see why. Then run `workshop doctor --no-launch`. See [memory files](../../plugins/workshop/workshop/features/agents_skip_memory.md).

### `source`

Workshop can't read work items, so none would start. The line says why. Check the settings and login of the source, then run `workshop doctor --no-launch`. See [work items](../reference/work-items.md#work-items).

### `preflight`

The login check of the repo failed or ran too long. Steps that need it would stop. Sign in again, then run `workshop doctor --no-launch`.

### `required checks`

No check guards the base, so `merge = "admin"` would merge a red PR. Add a check on the base, or drop that setting. Then run `workshop doctor --no-launch`.

### `agent token file`, `read-only token file`, `Principal token file`

Workshop can't read the file, so agents can't get that token. Fix the path in the config or make the file. Run `chmod 600` on it. Then run `workshop doctor --no-launch`.

### `token reads`, `read-only token reads`, `Principal token reads`, `token pushes`, `Principal token pushes`, `git uses the token`

The token can't do its job, so agents would fail or use your login. Check its access to the repo and the push URL of `origin`. Then run `workshop doctor --no-launch`. See [a token that can't act as you](../reference/safety.md#a-token-that-cant-act-as-you).

### `token writes`, `read-only token push refused`

The token can do more than it should, or doctor can't prove otherwise. Cut its access on GitHub. Then run `workshop doctor --no-launch`.

### `launch`, `probe`

A test agent didn't get through, so a real one would stop too. The line holds what was on screen. Clear it, then run `workshop doctor`, with `--probe` for a `probe` line.

### `model`

You can't use a model a step names. Claude Code would pick another. Change the model of the step, then run `workshop doctor`.

### `work item writes`

A comment or a move never reached the work item. Fix the login of the source, or the file the line names. The next write of the work item tries again. Check with `workshop doctor --no-launch`.

### `dashboards upload to Grafana`

A key in `[dashboards]` is missing or in the wrong form. Or workshop can't use the token file or `ca_file`. It uploads nothing until you fix that. Fix what the line names. The check also fails where others can read the token file. Run `chmod 600` on it. Then run `workshop doctor --no-launch`. See [set up the upload](../../plugins/workshop/workshop/features/dashboards.md#set-it-up).

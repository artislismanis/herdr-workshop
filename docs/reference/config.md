---
type: Reference
title: "Config keys"
description: "Each key workshop reads from `config.toml`, with what it does and its default."
tags: ["config", "settings"]
status: draft
---
# Config keys

Workshop reads its keys from `~/.config/workshop/config.toml`. Each part of this page is one table in the file. A name in `<angle brackets>` is yours to pick.

Copy [`config.example.toml`](../../plugins/workshop/config.example.toml) to start, or [an example for your setup](../how-to/config-examples.md). After a change, run `workshop doctor --no-launch`.

`workshop doctor` warns of each key it doesn't know, and a warning fails nothing. It checks the top level, `[repos.<name>]` and `[operator]`. The warning names a known key there that is close to yours.

A command also stops at its start where one of these is wrong. `max_active` and `max_waiting` take a whole number, 0 or more. `done_hours`, `operator.stops_usd` and `operator.daily_usd` take a number, 0 or more.

## Top-level keys

Put these at the top of the file, above each table.

| Key | What it does | Default |
|---|---|---|
| `max_active` | The most agent runs at work at one time | `2` |
| `max_waiting` | With this number of items waiting on you, no new work starts | `0`, off |
| `max_load` | With the load on the machine above this, no new work starts | `0`, off |
| `done_hours` | How long done work stays on the [board](board.md) | `24` |
| `test_cores` | The cores that [all test runs share](commands.md#sharing-the-cores). A whole number from 1 to the cores of the machine | three quarters of them, rounded down, at least 1 |
| `comment_prefix` | Starts each comment workshop posts. It can't be blank | `"[ai]"` |
| `max_usd` | The budget of one run. At 80% and 100% of it you get a [notice](cost-and-trust.md#cost). At 200% the run stops for you, once. `0` is off | the budget of the [profile cell](#reposnameprofilescell) for a delivery, else none |
| `budget_stop` | `false` takes away the stop at twice the budget. The notices stay | `true` |
| `prose_skill` | The skill agents load to write cards, PR text and replies | `"say-less:prose"` |
| `update_checkouts` | `false` [leaves your main checkouts](../how-to/run-on-a-schedule.md#keep-checkouts-level) where they are | `true` |
| `quiet_minutes` | An agent that shows nothing new for this long gets told to go on | `20` |
| `herdr_socket` | The herdr server workshop runs on. Change it with no run live | `"~/.config/herdr/herdr.sock"` |
| `prompt_minutes` | An agent at a prompt for this long stops the run for you | `10` |
| `stall_minutes` | An agent with no commit for this long gets a mark on the board | `45` |
| `agents_skip_memory` | [Memory files](../../plugins/workshop/workshop/features/agents_skip_memory.md) that the agents of a run leave out. What each imports with `@` goes too. Each is a full path or starts with `~/` | `[]` |

## `[focus]`

The limits of [`workshop focus`](../../plugins/workshop/workshop/features/focus.md). Past a limit, it lists the item.

| Key | What it does | Default |
|---|---|---|
| `send_backs` | Times one step sent the work back | `2` |
| `quiet` | Minutes an agent shows nothing new | `15` |
| `held` | Minutes a run waits on a file | `10` |
| `stopped` | Minutes a run stands stopped | `10` |
| `on_hold` | Minutes a run stays on hold | `240` |
| `lost` | Minutes a taken work item is seen with no run | `10` |
| `top_item` | Minutes the run of the top item stands still | `10` |
| `slow_step` | Minutes for one step | `30` |
| `ready` | Minutes a PR is ready to merge | `5` |
| `rework` | Send-backs in the last hour, in all runs | `6` |
| `growing` | Blocking faults in one send-back | `6` |

## `[repos.<name>]`

One table for each repo. Workshop and the board call the repo by `<name>`.

| Key | What it does | Default |
|---|---|---|
| `path` | The git checkout | needed |
| `source` | Where [work items](work-items.md) come from: `github`, `jira` or `markdown` | needed, or list `sources` |
| `label` | The label that queues a work item | `"ai"` |
| `base` | The branch work starts from and PRs go to | `"main"` |
| `needs_labels` | A work item needs a size label and a risk label to start | `true` for `github`, else `false` |
| `skip_statuses` | Jira statuses workshop never picks up | `[]` |
| `intents` | The folder of Markdown work items | needed for `markdown` |
| `sweep_into` | The prefix of the source that sweeps file into | the first source |
| `scratch` | `true` lets a [live check](../how-to/deploy.md) run here. Keep real work out | off |
| `sweeps.<sweep>` | How often a [sweep](../how-to/run-on-a-schedule.md#maintain) runs: `weekly`, `monthly` or `manual` | none |
| `environments.<branch>` | The [place a merge to the branch goes to](../how-to/deploy.md), `prod` or `preprod`. Set it and the whole default goes, so list each branch | `prod` for `main` and `master`. `preprod` for `dev` and `preprod` |
| `max_usd` | The budget of one run here. `0` is off | the top-level `max_usd` |
| `budget_stop` | The same as the top-level key, for this repo | the top-level `budget_stop` |
| `prose_skill` | The same as the top-level key, for this repo | the top-level `prose_skill` |
| `quarantine_after` | Failed runs in a row before workshop [sets a work item aside](../how-to/send-work-back.md#a-work-item-that-keeps-failing). `0` is off | `3` |
| `max_open_prs` | With this number of PRs open, the timer starts no new work here | `0`, off |
| `overlap_waits_for` | If two work items share a file, the next one waits for the `pr` or the `merge` | `"pr"` |
| `never_holds` | Files and parts that never make a work item wait | `[]` |
| `qa_minutes` | How long `qa` may take | the limit of the step, else `45` |
| `break_minutes` | Turns on the script that [breaks the changed code](../../plugins/workshop/workshop/features/breaks.md) of a high-risk run. Sets its time limit, in whole minutes | `0`, off |
| `flaky_checks` | Checks to run once more before the builder looks | `[]` |
| `test_runners` | More commands that run tests here, such as `["npx jest", "go test"]`. A hook [refuses an agent each one](safety.md#an-agents-test-commands) outside `workshop suite` | `[]` |
| `merge` | `"admin"` lets you merge a PR with no review | off |
| `merge_together` | `true` [tests up to four finished PRs](../../plugins/workshop/workshop/features/merge_together.md) on one CI run and merges them at once. It puts a merge commit on the base | `false` |
| `key_files` | Paths and patterns of [key files](../../plugins/workshop/workshop/features/key_files.md). A PR that changes one waits for you, not the Principal. Files that set rules or change checks always count | `[]` |
| `second_check` | A [fresh agent checks the PR](../../plugins/workshop/workshop/features/second_check.md) at each risk you list. It takes `medium` and `high` | `[]`, no check |
| `decisions` | `true` keeps a [glossary and ADRs](glossary-and-adrs.md) | `false` |
| `watch` | `true` [fixes clashes and red CI](../how-to/review-a-pr.md#keeping-a-pr-green) on the PRs it opened. It starts replies to new comments too | `false` |
| `watch_days` | For how long it watches each PR, in days | `7` |
| `bots` | Bots whose PR comments get a reply | `[]` |
| `steers` | The logins [whose comments steer](safety.md#whose-comments-steer-a-build) a build, replies and ratings. On Jira add account IDs | `[]`: a build reads the login workshop runs as |
| `other_comments` | `suggest` [sums up each work item comment](safety.md#whose-comments-steer-a-build) from someone off `steers`, for your yes. `ignore` reads none | `suggest` |
| `analysis_mcp` | Connectors for the `investigate` step of an [analysis](pipelines.md#analysis-work-items) | `[]` |
| `analysis_deny.<connector>` | The write tools of that connector, which the step never gets | none |
| `analysis_deny_commands` | Commands the step never runs | `[]` |
| `stack` | `true` starts a blocked work item on top of the PR it waits for | off |
| `auto_approve` | The sources whose drafts workshop may [mark ready](cost-and-trust.md#auto-approve-eligibility) | `[]` |
| `pipeline` | One [pipeline](pipelines.md#pipelines) for all work here, in place of the profile cells | none |
| `review_pipeline` | The pipeline to review a PR | `"review"` |
| `reply_pipeline` | The pipeline to answer comments on your PR | `"reply"` |
| `ci_pipeline` | The pipeline to fix CI on your PR | `"fix-ci"` |
| `conflict_pipeline` | The pipeline to fix a merge conflict | `"fix-conflict"` |
| `prepare_pipeline` | The pipeline to prepare a large work item | `"large"` |
| `medium_pipeline` | The pipeline to prepare a medium work item | `"medium"` |

## `[repos.<name>.commands]`

Commands workshop runs [as you](pipelines.md#pipelines), with no agent. Each one is off until you set it.

| Key | What it does | Default |
|---|---|---|
| `<step>` | The command for a step of kind `command`, by its id | off |
| `qa` | The [checks of the repo](../how-to/write-a-qa-command.md), as text or a list | off, and workshop skips `qa` |
| `touched.<pattern>` | The command for [tests that match](../how-to/write-a-qa-command.md#testing-only-what-a-change-touches), with `{files}` in it | off |
| `whole_repo` | One command for [the tests that read the whole repo](../how-to/write-a-qa-command.md#tests-that-read-the-whole-repo). The builder and `qa` run it. Needs `qa` | off |
| `test` | Runs one test, with its id in `$TEST` | off |
| `preflight` | Runs before `qa`. If it fails, the run stops | off |
| `logs` | Prints the logs for the `logs` sweep | off |
| `ci` | Starts CI on a draft, where CI skips drafts | off |
| `ci_by_hand` | The same, but it waits for `workshop ci` | off |
| `ci_status` | Prints CI runs that GitHub doesn't list | off |

## `[[repos.<name>.sources]]`

One table for each source, where a repo has [more than one](work-items.md#several-sources).

| Key | What it does | Default |
|---|---|---|
| `provider` | `github`, `jira`, `markdown` or `command` | needed |
| `intents` | The folder of Markdown work items | the `intents` of the repo |
| `prefix` | Starts the key of each work item | `gh`, `jira`, `md` or `cmd` |
| `pipeline` | The pipeline for work from this source | the `pipeline` of the repo |
| `label` | The label that queues a work item | the `label` of the repo |
| `skip_statuses` | Jira statuses workshop never picks up | those of the repo |
| `command` | The script to run, as a list that starts with a full path | needed for `command` |
| `trusted` | For a `command` source. Workshop refuses its items without `true`, as other people wrote them | `false` |

## `[repos.<name>.without_me]`

What goes on [without you](../../plugins/workshop/workshop/features/without_me.md). Each list holds a size with a risk, such as `S-low`.

| Key | What it does | Default |
|---|---|---|
| `queue` | What talks and the Principal may queue | `[]` |
| `merge` | What workshop merges. `[operator] act` needs `merge` and `merge-finished` too | `[]` |
| `admin` | Which of those skip the review by others | `[]` |

## `[repos.<name>.review]`

The [`[review]`](#review) keys for one repo.

| Key | What it does | Default |
|---|---|---|
| `mode` | When your claim goes out | the one in `[review]` |
| `claim` | How you claim a review | the one in `[review]` |
| `after_post` | What happens once you post | the one in `[review]` |
| `block_failing_ci` | No approval while CI fails | the one in `[review]` |
| `copilot` | A Copilot review of each draft | the one in `[review]` |

## `[repos.<name>.profiles.<cell>]`

Replaces one [cell of the profile table](pipelines.md#pipelines), such as `S-low`. You replace the whole cell, so copy the keys you want to keep.

| Key | What it does | Default |
|---|---|---|
| `prepare` | The pipeline that prepares the work item, or `none` | the `prepare` of the cell you replace |
| `pipeline` | The pipeline the cell starts from | `"delivery"` |
| `steps` | A new list of steps | the steps of the pipeline |
| `drop` | Steps to take out | `[]` |
| `insert.<step>` | A step to add, with the step it goes after | none |
| `rounds` | Times the work can go back to `build` | the limits of the pipeline |
| `max_usd` | The budget of a run. A `max_usd` in the repo or at the top level goes first | off |
| `ladder` | The [efforts and models](../../plugins/workshop/workshop/features/ladder.md) a build climbs as it comes back | none |
| `second_ai_review` | `true` has a fresh agent read each draft PR | `false` |
| `reviewers` | The number of agents that [read the change](../../plugins/workshop/workshop/features/panel.md), from 1 to 3 | `1` |
| `reviewer_models` | A model for each reviewer after the first | `[]` |

## `[repos.<name>.profiles.<cell>.step.<step>]`

Settings for one step in that cell. A key you leave out keeps its value from the pipeline or [`steps.toml`](../../plugins/workshop/steps.toml). A new `verdict` drops the `then` rules of `steps.toml`, and a new `kind` drops all its values. Write each `then` rule and `trial` table whole, as workshop doesn't fill the gaps. The defaults below are for a step you add. [Change a pipeline](../how-to/change-a-pipeline.md#changing-a-pipeline) has examples.

An `agent` step takes most keys, and workshop refuses a key its kind can't take:

- `gate` takes `stage`, `kind`, `report`, `section`, `label`, `proposals`, `ask`, `go`, `change` and `then`.
- `command` takes `stage`, `kind`, `minutes`, `verdict` and `then`.
- `proof`, `ci` and `copilot` take `stage`, `kind`, `minutes` and `then`.
- `draft_pr` takes `stage` and `kind`.

| Key | What it does | Default |
|---|---|---|
| `kind` | `agent`, `gate`, `command`, `proof`, `draft_pr`, `ci` or `copilot` | `"agent"` |
| `stage` | The heading for the step on the board | none |
| `prompt` | The file with the work for the agent | needed for `agent` |
| `again` | The prompt for later rounds | the `prompt` |
| `model` | The model of the agent | your default in Claude Code |
| `effort` | `low`, `medium`, `high` or `xhigh` | `"medium"` |
| `advisor` | The model behind the advisor in Claude Code | the `advisorModel` in your Claude Code settings or those of the repo |
| `subagent_model` | The model of its own sub-agents | `"sonnet"` |
| `minutes` | How long the step can run. For `qa`, the `qa_minutes` of the repo goes first | `45`. For `ci` it is `60` and for `copilot` `20`. For `proof` it is the `qa_minutes` of the repo, or else `45` |
| `soft_minutes` | How long before workshop asks an agent to [finish](../../plugins/workshop/workshop/features/soft_limit.md) | `30` |
| `tools` | The tools the agent gets | the set Claude Code gives |
| `skills` | `true` turns skills on | `false`, but on where a prompt, the repo or your `workflow.md` needs them |
| `mcp` | The connectors the agent gets. Needs `fresh`, except on the first step that shares an agent | none |
| `workshop_commands` | Commands that act for you, which this agent may run. Needs `fresh` | none |
| `fresh` | `true` starts a new agent for the step | `false`, and steps share an agent |
| `read_only` | `true` stops the agent changing any file but its report | `false` |
| `no_writes` | `true` also refuses each push and each `gh` write | `false` |
| `interactive` | `true` makes the step a talk with you. Needs a `verdict` | `false` |
| `verdict` | The words the report can end on. A `command` step needs `["PASS", "FAILED"]` | none |
| `then.<verdict>.goto` | The step to go to on that verdict | the next step |
| `then.<verdict>.max` | Times it can go back there before the run stops | needed with `goto` |
| `then.<verdict>.prompt` | The prompt for the step it goes to | the `prompt` of that step |
| `then.<verdict>.stop` | Stops the run, with this as the reason | none |
| `then.<verdict>.last` | The step the run ends on | the last step |
| `output` | The name of the report file | `<step>.md` |
| `publish` | `"pr"` puts the report in the PR, and `"work_item"` posts it on the work item | none |
| `parts` | The parts of a work item to prepare: `requirements`, `design` or both. For `interview-work-item` and `write-work-item` alone, where it sets `stage`, `section`, `label` and `queues` | both |
| `section` | The part of the work item the step writes: `Requirements` or `Design` | none |
| `label` | The label that goes with `section`: `planned` or `designed` | none |
| `queues` | `true` lets the talk queue work | `false` |
| `report` | For a gate, the step whose report you approve | needed for `gate` |
| `ask` | The question at a gate | `<report> needs your approval.` |
| `go` | The words for yes at a gate | `"Accept it"` |
| `change` | The words for no at a gate | `"Say what to change"` |
| `proposes` | `true` has the step write proposals for you | `false` |
| `learns` | `true` gives the step what past runs taught. Needs `proposes` | `false` |
| `proposals` | `true` puts each proposal to you at a gate | `false` |
| `rubric` | `"high-risk"` holds a reviewer to a stricter bar | none |
| `trial` | A [trial](../../plugins/workshop/workshop/features/trial.md) of a second model, effort or prompt. Needs `fresh` and at least one of the three | none |
| `trial.share` | The percent of runs that try it | needed in `trial` |
| `trial.model` | The model to try | the one of the step |
| `trial.effort` | The effort to try | the one of the step |
| `trial.prompt` | The prompt to try | the one of the step |
| `trial.again` | The prompt to try in later rounds | needed if the step has `again` and the trial has `prompt` |
| `trial.runs` | Runs you leave unread before `workshop doctor` warns | `50` |
| `trial.later` | `true` starts the trial at the second round | `false` |
| `trial.decides` | The figure that decides it | `"cost"` |
| `trial.guards` | The figures that must not get worse | `["later_bugs", "ci_failures"]` |
| `trial.why` | One line on why you run it, of 200 characters at most. [It goes to your telemetry store](../../plugins/workshop/workshop/features/otel.md#which-fields-leave-your-machine) | none |

## `[jira]`

You need this table if a repo has `source = "jira"`.

| Key | What it does | Default |
|---|---|---|
| `base_url` | The address of your Jira | needed |
| `email` | Your Jira login | needed |
| `token` | Your API token. `JIRA_TOKEN` in the shell goes first, but the timer can't see it | needed |
| `route` | Your columns in order, where a move can go one column at a time | `[]` |
| `project` | The project new work items go in | none |
| `unblocked` | Statuses in which a blocker holds nothing back | `[]` |
| `estimate` | The name of the field for the estimate of the team | none |

## `[jira.moves]`

The Jira status for each point of a run. With a move left out, the work item stays where it is. If a status needs a resolution, write any move as a table: `{ status = "Done", resolution = "Done" }`.

| Key | When the work item moves | Default |
|---|---|---|
| `designed` | You said yes to the design | no move |
| `queued` | You queued it | no move |
| `working` | The run started | no move |
| `blocked` | The run stopped on a problem | no move |
| `review` | You marked the PR ready | no move |
| `approved` | Someone approved the PR | no move |
| `preprod` | The PR merged to a branch that is `preprod` in `environments` | no move |
| `merged` | The PR merged to a branch that is `prod` in `environments` | no move |
| `merged.status` | The status, where `merged` is a table | needed in the table |
| `merged.resolution` | The resolution that goes with it | none |
| `dropped` | You dropped the run or a sweep closed the work item | no move |
| `dropped.status` | The status, where `dropped` is a table | needed in the table |
| `dropped.resolution` | The resolution that goes with it | none |
| `done` | An analysis posted its report | no move |

## `[prs]`

| Key | What it does | Default |
|---|---|---|
| `search` | GitHub search terms for the [PRs tab](work-items.md#prs) | your repos |
| `intake` | `"chat"` lists the reviews people ask for in chat and no others | GitHub requests |

## `[review]`

How your [reviews](../how-to/review-a-pr.md) look to others.

| Key | What it does | Default |
|---|---|---|
| `mode` | `"silent"` claims as you post, and `"claimed"` as the review starts | `"silent"` |
| `claim` | `none`, `github-reviewer`, `github-assignee` or `chat-reaction` | `"none"` |
| `after_post` | `"chat-reply"` offers a reply in the thread | `"none"` |
| `block_failing_ci` | `true` stops you from approving while CI fails | `false` |
| `copilot` | `true` asks Copilot to review each draft | `false` |

## `[github]`

[Tokens for agents](safety.md#a-token-that-cant-act-as-you). Each key is the path of a file, never the token.

| Key | What it does | Default |
|---|---|---|
| `agent_token_file` | The token of agents that build | your `gh` login |
| `read_only_token_file` | The token of agents that read and never write | the `agent_token_file` one, else your `gh` login |
| `lead_token_file` | The token of the Principal and the Leads | your `gh` login |

## `[chat]`

[Slack or another chat](../how-to/connect-chat.md). Leave the table out for no chat.

| Key | What it does | Default |
|---|---|---|
| `channels` | The channels to read | needed |
| `read_tools` | The tools that read them | needed |
| `react_tool` | The tool that adds a reaction | needed for `chat-reaction` and `chat-reply` |
| `reply_tool` | The tool that posts a reply | needed for `chat-reply` |
| `check_minutes` | How often to look, in your work hours | `30` |
| `model` | The model that reads chat | `"claude-haiku-5-5"` |

## `[chat.reactions]`

The name of the emoji to use at each point. All but `claim` need `after_post = "chat-reply"`.

| Key | When workshop adds it | Default |
|---|---|---|
| `claim` | You claim a review | `"eyes"` |
| `approved` | You approve | off |
| `comments` | You ask for changes | off |
| `ci` | CI fails | off |
| `copilot` | Comments by Copilot are still open | off |

## `[design_note]`

| Key | What it does | Default |
|---|---|---|
| `rounds` | Times one step sends the work back before the builder writes a [design note](../../plugins/workshop/workshop/features/design_note.md) | `2` |

## `[dashboards]`

[The upload of the dashboards](../../plugins/workshop/workshop/features/dashboards.md) in `telemetry/`. Leave the table out for no upload.

| Key | What it does | Default |
|---|---|---|
| `url` | The address of Grafana | needed |
| `folder` | The uid of the folder the dashboards are in | needed |
| `token_file` | The path of the file with the token, never the token | needed |
| `ca_file` | The certificate of a private authority | none |

## `[throttle]`

How workshop keeps some of your Claude limits for you. The figures are percent, apart from the hours and days.

| Key | What it does | Default |
|---|---|---|
| `work_hours` | Your hours, from start to end | `[8, 18]` |
| `work_days` | The days you work | `mon` to `fri` |
| `hours.<day>` | Your hours on one day. This table replaces the two keys above | none |
| `hold_new_at` | In your hours, no new work items past this much of the five-hour limit | `80` |
| `hold_steps_at` | At any hour, no new steps or work items past this much of the limit | `90` |
| `reserve` | How much of the five-hour limit to save for you | `10` |
| `weekly_pace_margin` | No new work items this far ahead of an even week | `5` |
| `weekly_pace_stop` | No new steps this far ahead of an even week | `15` |

## `[[publishers]]`

One table for each place an [approved report](pipelines.md#analysis-work-items) can go. Each takes one of `command`, `agent` and `lead`.

| Key | What it does | Default |
|---|---|---|
| `name` | What a work item calls it | needed |
| `command` | The script that posts the report, as a list | none |
| `agent` | What an agent does to post it, in words | none |
| `lead` | `true` has the [Principal publish it](../../plugins/workshop/workshop/features/published.md) | none |
| `tools` | The tools the agent may use | needed for `agent` |
| `model` | The model of the agent | `"claude-sonnet-5-5"` |
| `max_usd` | What the agent may spend | `1` |

## `[[scorers]]`

One table for each [scorer](cost-and-trust.md#scorers), which grades some of the work.

| Key | What it does | Default |
|---|---|---|
| `name` | The name in `workshop stats` | needed |
| `labels.<label>` | The score each label gives | needed |
| `pass_mark` | The least score that passes | needed |
| `rubric` | The file to grade by | the standards of the repo |
| `target` | `"run"`, or the id of one step | `"run"` |
| `sampling` | The percent of runs to grade | `20` |
| `max_usd` | What one grade may cost | `0.5` |
| `model` | The model that grades | `"claude-haiku-5-5"` |

## `[operator]`

Sets up the [Operator](operator.md), which looks at runs that stop for you.

| Key | What it does | Default |
|---|---|---|
| `enabled` | `false` turns the Operator off | `true` |
| `model` | The model of the Operator | `"claude-opus-5-5"` |
| `daily_usd` | What its looks may cost in a day. Stops and follow-up work items have their own caps | `5` |
| `stops_usd` | What its looks at stops may cost in a day | `5` |
| `follow_ups_usd` | What [follow-up work items](operator.md#follow-up-work-items) may cost in a day. They come from `security` findings and `pre-existing` findings of `ai-review`. `0` makes none | `2` |
| `act` | [Chores done alone](operator.md#chores-the-operator-does-alone): `fix`, `merge`, `resume`, `work_items`, `merge-finished` and `install` | `[]` |

## `[principal]`

Sets up the [Principal](operator.md#talk-to-the-principal), the one you talk to.

| Key | What it does | Default |
|---|---|---|
| `name` | The name of the session of the Principal | `"Principal"` |
| `mcp` | Connectors for the Principal | `[]` |
| `allow` | Deny rules the Principal may skip | `[]` |
| `block_questions` | `false` lets the Principal [open a question box](../../plugins/workshop/workshop/features/question_guard.md) while a run is live | `true` |
| `remote_control` | `true` lets you reach the Principal from a phone | `false` |
| `first_use_trial` | `true` [takes turns](../../plugins/workshop/workshop/features/first_use_trial.md) between the first-use hook and a lighter one | `false` |
| `short_start_trial` | `true` [takes turns](../../plugins/workshop/workshop/features/short_start.md) between the start of the chat and a shorter one | `false` |

## `[reconcile]`

The [look at linked work](operator.md#reconcile-on-merge) after a merge.

| Key | What it does | Default |
|---|---|---|
| `enabled` | `false` turns it off | `true` |
| `model` | The model that looks | `"claude-sonnet-5-5"` |
| `daily_usd` | What it may spend in a day | `5` |

## `[live_check]`

| Key | What it does | Default |
|---|---|---|
| `max_usd` | The most one [live check](../how-to/deploy.md) may ask for | `10` |
| `inside` | Workshop sets this itself, in the config of a check. Do not set it | off |

## `[agents]`

| Key | What it does | Default |
|---|---|---|
| `allow` | Deny rules the agents of every run may skip | `[]` |

## `[backlog]`

The labels on a [work item](work-items.md#backlog) as you prepare it.

| Key | What the label says | Default |
|---|---|---|
| `planned` | It has a plan | `"planned"` |
| `designed` | It has a design | `"designed"` |
| `small` | Its size is S | `"size-s"` |
| `medium` | Its size is M | `"size-m"` |
| `large` | Its size is L | `"size-l"` |
| `low_risk` | Its risk is low | `"risk-low"` |
| `medium_risk` | Its risk is medium | `"risk-medium"` |
| `high_risk` | Its risk is high | `"risk-high"` |
| `analysis` | It ends in a report | `"analysis"` |

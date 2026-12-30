---
type: Explanation
title: "Controls: what workshop can do on its own"
description: "One table of what workshop can and can't do without you, with the default, the setting and the log for each."
tags: ["design"]
status: draft
---
| Control | What it guards | Where it's enforced | Default | How to change it | What's logged |
|---|---|---|---|---|---|
| [Your work items only](../reference/safety.md#safety) | Who steers an agent | `guard.py` | On | `--over-cap`, `<label>-override` | `claimed` has `override` |
| [Other people's items](../reference/work-items.md#several-sources) | Text from a script | `sources.py` | Refused | `trusted = true` | nothing |
| [Blockers](../reference/safety.md#safety) | Work order | `sources.py` | Waits | `stack = true` | only stacks: `restacked`, `conflict` |
| [Preparing sign-off](../reference/work-items.md#backlog) | What gets written on the work item | `engine_planning.py` | Your go | `prepare_pipeline`, `medium_pipeline`, cell `prepare` | `signed_off` |
| [Approve gate](../reference/pipelines.md#pipelines) | A plan before the build | `engine.py` | `M-high` and `L-high` | `pipeline = "gated"`, profile cell | `approved`, `rejected` |
| [Report sign-off](../reference/pipelines.md#analysis-work-items) | Where a report goes | `engine.py` | Your go | No setting | `approved`, `placed` |
| [Release steps](../how-to/deploy.md#deploy) | Steps by hand at release | `engine_after_merge.py` | Your yes, or proof from the Principal | No setting | `approved`, `gate_proved` |
| [Rework from comments](../../plugins/workshop/workshop/features/own_rework.md#rework-that-starts-with-no-yes) | Bigger changes to a PR | `features/own_rework.py` | Your yes, bar low risk drafts | No setting | `own_rework` |
| [Fixes to open PRs](../how-to/review-a-pr.md#fixing-ci-on-your-pr) | A push your team sees | `engine_keeping.py` | Your go, bar most fixes on a draft | `fix` in `[operator] act`, for conflict fixes outside a stack | `pushed`, `operator_acted` |
| [Queue label](../reference/work-items.md#backlog) | What runs on a timer | `sources.py` | `ai`, sized and rated on GitHub | `label`, `needs_labels`, [`skip_statuses`](../reference/work-items.md#work-items) | nothing |
| [CI by hand](../reference/commands.md#merging-and-prs) | When CI starts | `engine_after_merge.py` | Off | `commands` `ci`, `ci_by_hand` | `ci_started` |
| [Queueing without you](../../plugins/workshop/workshop/features/without_me.md#queueing-and-merging-without-a-person) | What gets started | `without_me.py` | Nothing | `without_me.queue` | `queued` from a talk, `queued_by_go` on your click, else nothing |
| [Your review](../reference/workflow.md#the-path-of-a-work-item) | Each draft | `engine_reviews.py` | On | `auto_approve` | `intervened`, `rework` |
| [Auto-approve](../reference/cost-and-trust.md#auto-approve-eligibility) | Ready without your review | `autoapprove.py` | Off | `auto_approve`, `workshop reset-auto` | `auto_approved`, `auto_reset` |
| [Sweep proposals](../how-to/run-on-a-schedule.md#maintain) | Work items made or closed | `engine_planning.py` | None set, and each needs your go | `sweeps` | `created`, `skipped` |
| [Old faults](../../plugins/workshop/workshop/features/pre_existing.md#the-check-of-pre-existing-findings) | Work items filed for you | `features/pre_existing.py` | On, with a `test` command and a `qa` step | No setting | `follow_up_filed`, `blamed` |
| [Diff rules](../../plugins/workshop/workshop/features/diff_rules.md#diff-rules) | Risky files and commands | `features/diff_rules.py` | Off | `diff-rules.toml` | `rule_hit` |
| [Protected files](../../plugins/workshop/workshop/features/protected_edit.md#changing-a-protected-file) | The rights of an agent | `features/protected_edit.py` | Your yes | No setting | `protected_edit_applied` |
| [Rules and checks list](../reference/safety.md#safety) | Weakened rules or tests | `engine_safety.py` | On | No setting | `committed` |
| [Your merge](../../plugins/workshop/workshop/features/merge_by_tick.md#your-own-go) | Unreviewed merges | `merging.py`, `without_me.py` | Needs approval where the base asks for it | `merge = "admin"` | `merged`, `merge_refused`, `merge_held` |
| [Merge without you](../../plugins/workshop/workshop/features/merge_by_tick.md#merges-by-the-tick) | Who merges | `features/merge_by_tick.py` | Off | `without_me.merge`, `admin`, `[operator] act` | `merged_by_tick`, `operator_acted` |
| [Second check](../../plugins/workshop/workshop/features/second_check.md#the-second-check) | Risky merges | `features/second_check.py` | Off | `second_check` | `second_ai_verdict` |
| [Red base](../how-to/deploy.md#deploy) | Merging onto a broken base | `basewatch.py` | On | No setting | `base_red` |
| [Drafts only](../reference/safety.md#safety) | What your team sees | `tools.py` | On | No setting | `finished` |
| [Work of others](../reference/safety.md#work-of-others-on-a-branch) | Lost commits on a force push | `tools.py` | On | No setting | `held`, `check_failed` |
| [PR watch](../how-to/review-a-pr.md#keeping-a-pr-green) | Fixes pushed while you're away | `keep.py` | Off | `watch`, `watch_days`, `bots` | `watching`, `pushed`, `watch_stopped` |
| [Flaky checks](../how-to/review-a-pr.md#fixing-ci-on-your-pr) | Reruns | `engine_keeping.py` | One rerun a push for [optional checks](../reference/pipelines.md#a-red-check-the-base-doesnt-require), if the base also has required ones | `flaky_checks` adds others | `rule_retried` |
| [Work item comments](../reference/work-items.md#work-items) | What is said for you | `engine_writes.py` | On | No setting | only failures: `report_failed` |
| [Comment tag](../reference/safety.md#safety) | Your words apart from workshop's | `engine.py`, `engine_reviews.py` | `[ai]` | `comment_prefix` | nothing |
| [Work item moves](../reference/work-items.md#work-items) | Status your team sees | `sources.py` | Labels on GitHub, none on Jira | `[jira.moves]`, `skip_statuses` | only failures: `move_failed` |
| [Reviews of others](../how-to/review-a-pr.md#reviewing-a-pr) | What gets posted | `engine_reviews.py` | Your key, silent | `[review]` `mode`, `claim` | `posted`, `claimed_review` |
| [Replies](../how-to/review-a-pr.md#answering-comments-on-your-pr) | Answers in your name | `engine_reviews.py` | Your go, bar most fixes on a draft and [some drafted descriptions](../../plugins/workshop/workshop/features/late_findings.md#when-the-tick-posts-the-drafted-description) at low risk | `without_me.merge`, for drafted descriptions alone | `replied`, `pr_body_updated`, `pushed`, `review_waits` |
| [Late findings](../../plugins/workshop/workshop/features/late_findings.md) | What a second AI review found, in one comment on your PR | `features/late_findings.py` | On, with no go. Replies still need one | No setting | only failures: `report_failed`, `write_gave_up` |
| [Key files](../../plugins/workshop/workshop/features/key_files.md#key-files) | Merges of files that set rules or checks | `features/key_files.py` | On | `key_files` adds files | `key_files_held` |
| [Copilot threads](../how-to/connect-chat.md#chat) | Replies to a bot | `engine_keeping.py` | Off | `[review] copilot` | `step` |
| [Chat](../how-to/connect-chat.md#chat) | Messages and reactions | `chat.py` | Off | `[chat]`, `after_post`, `claim` | `spent` |
| [Publishers](../reference/pipelines.md#analysis-work-items) | Reports posted elsewhere | `publishers.py` | Off | `[[publishers]]` | `published` |
| [Principal comments](../reference/operator.md#chores-the-operator-does-alone) | Comments and closes | `tools.py` | Refused | `work_items` in `[operator] act` | nothing |
| [Worktrees](../reference/workflow.md#the-path-of-a-work-item) | Your main checkout | `launch.py` | On | No setting | `worktree` |
| [Leftovers](../../plugins/workshop/workshop/features/leftovers.md#leftovers) | Stopped runs and old worktrees | `features/leftovers.py` | On, hourly | No setting | `dropped`, `tidied`, `copy_removed` |
| [Main checkout](../how-to/run-on-a-schedule.md#keep-checkouts-level) | Your files | `checkouts.py` | Fast-forward only | `update_checkouts` | `checkout_moved`, `checkout_left` |
| [Read-only steps](../reference/operator.md#changes-left-by-a-read-only-step) | Edits by a reviewer | `engine_steps.py` | On | [`read_only`](../how-to/change-a-pipeline.md#changing-a-pipeline) on a step | `discarded`, `held` |
| [Deny list](../reference/safety.md#what-an-agent-is-kept-from) | Commands an agent runs | `tools.py`, `spacing.py` | On | `[agents] allow`, `[principal] allow`, `workshop_commands` | `denied` |
| [Checks at the act](../reference/safety.md#checks-where-the-act-happens) | Acting for you, base pushes | `acting.py`, `pushes.py` | On | `[agents] allow`, but not for base pushes | nothing |
| [Agent tokens](../reference/safety.md#a-token-that-cant-act-as-you) | Your `gh` login | `gh_login.py` | Off: your login | `agent_token_file`, `read_only_token_file`, `lead_token_file` | nothing |
| [Hidden tokens](../reference/safety.md#tokens-in-what-a-tool-prints) | Tokens Claude reads | `features/hide_tokens.py` | On | No setting | only misses: `output_unhidden` |
| [Secret files](../reference/safety.md#safety) | Secrets in commits | `leaks.py`, `engine_safety.py` | On | No setting | `committed`, `held` |
| [Changed hooks](../reference/safety.md#safety) | Code that runs unasked | `engine_safety.py` | Stops the run | Your retry | `held`, `hooks_accepted` |
| [Connectors](../reference/pipelines.md#analysis-work-items) | Outside services | `tools.py` | None | step [`mcp`](../reference/safety.md#a-token-that-cant-act-as-you), `analysis_mcp`, `analysis_deny`, [`[principal] mcp`](../reference/operator.md#talk-to-the-principal) | only refusals: `denied` |
| [Hidden tests](../how-to/change-a-pipeline.md#changing-how-a-step-works) | Tests the builder can't see | `hidden.py` | `M` and `L` at medium and high risk | profile cell | `hidden_touched`, `hidden_checked`, `hidden_reasons` |
| [AI review](../reference/pipelines.md#pipelines) | Faults before you look | `engine.py` | On | pipeline, `rounds` | `finding`, `checked`, `blamed` |
| [Security review](../reference/pipelines.md#pipelines) | Security faults | `profiles.toml`, `engine.py` | Medium and high risk | profile cell | `finding` |
| [High-risk rubric](../how-to/change-a-pipeline.md#changing-how-a-step-works) | The bar for high risk | `profiles.toml` | High cells | `REVIEW.md` | nothing |
| [Tests and proof](../reference/pipelines.md#tests-for-blocking-findings) | Claims of done | `engine_proof.py` | On | `commands` `qa`, `test`, [`touched`](../how-to/write-a-qa-command.md#testing-only-what-a-change-touches) | `proof` |
| [Extra reviewers](../../plugins/workshop/workshop/features/panel.md#the-reviewer-panel) | Nothing yet: log only | `features/panel.py` | High cells | `reviewers` | `panel` |
| [Second AI review](../reference/workflow.md#the-path-of-a-work-item) | A fresh read of the PR | `engine_reviews.py` | All cells but `S-low` | `second_ai_review` | `second_ai_review`, `second_ai_verdict` |
| [Shadow verdict](../reference/cost-and-trust.md#shadow-verdict) | Trust in auto-approve | `shadow.py` | On | `approvals.toml` | `shadow` |
| [Scorers](../reference/cost-and-trust.md#scorers) | Drift in quality | `scoring.py` | Off | `[[scorers]]` with `sampling`, `max_usd` | `scored` |
| [Run budget](../reference/cost-and-trust.md#cost) | Spend on a run | `engine_safety.py` | The cell's, `$4` to `$50`. None where the repo sets `pipeline` | `max_usd`, `budget_stop` | `budget`, `held` |
| [Throttle](../reference/safety.md#limits) | Your Claude limits | `throttle.py` | Holds at 80%, 90% or ahead of the weekly pace | `[throttle]` | `held` |
| [Runs at once](../reference/commands.md#json-output) | Load on you and the machine | `launch.py` | 2 | `max_active`, `max_waiting`, `max_load` | `slots` |
| [Open PRs](../reference/commands.md#json-output) | A pile of drafts | `launch.py` | No cap | `max_open_prs` | nothing |
| [Overlapping runs](../reference/commands.md#json-output) | Clashing edits | `engine_steps.py` | Waits for the PR | `overlap_waits_for`, `never_holds` | `files_held` |
| [Rounds](../reference/pipelines.md#pipelines) | Endless send-backs | `engine.py` | 1 to 3 | cell `rounds` | `held` |
| [Effort ladder](../../plugins/workshop/workshop/features/ladder.md#set-a-ladder) | A dearer model on retry | `features/ladder.py` | On in the cells | cell `ladder` | `stepped_up` |
| [Operator budget](../reference/operator.md#the-operator) | Spend on looks | `operator.py` | `$5` a day each, `$2` for follow-up work items | `daily_usd`, `stops_usd`, `follow_ups_usd` | `spent` |
| [Reconcile looks](../reference/operator.md#reconcile-on-merge) | Spend on stacks and splits | `reconcile.py` | On, `$5` a day | `[reconcile]` `enabled`, `daily_usd` | `spent`, `reconciled` |
| [Live checks](../how-to/deploy.md#deploy) | Spend on a scratch repo | `livecheck.py`, `engine_after_merge.py` | Off. Once on, `$10` a live check at most | `scratch`, `[live_check] max_usd` | `live_check` |
| [Quarantine](../how-to/send-work-back.md#a-work-item-that-keeps-failing) | A work item that keeps failing | `quarantine.py` | After 3 runs | `quarantine_after` | `quarantined`, `released` |
| [Stops](../how-to/send-work-back.md#concluding-a-stopped-run) | A failed step | `engine.py`, `engine_rules.py` | A rule or the Operator retries some, the rest wait for you | `workshop retry`, `override`, `drop` | `held`, `rule_retried`, `operator_retried`, `dropped` |
| [Test time limit](../how-to/write-a-qa-command.md#writing-a-qa-command) | Hung tests | `engine_steps.py` | `qa` 45 minutes | `qa_minutes` | `held`, `rule_retried` |
| [Agent time limits](../reference/operator.md#what-it-keeps-and-what-it-proposes) | Hung agents | `engine_steps.py` | Quiet 20, prompt 10 minutes | `quiet_minutes`, `prompt_minutes` | `held`, `rule_retried` |
| [Preflight](../how-to/write-a-qa-command.md#writing-a-qa-command) | An expired login | `engine_steps.py` | None | `commands.preflight` | `held` |
| [Operator](../reference/operator.md#the-operator) | Answers and retries | `operator.py` | On | `[operator] enabled`, standing decisions | `operator_answered`, `operator_retried`, `operator_left` |
| [Operator chores](../reference/operator.md#chores-the-operator-does-alone) | Pushes, merges, retries, installs, closes by the Principal | `operator.py`, `merging.py`, `tools.py` | None | `[operator] act` | `operator_acted`, `merged_by_tick`, nothing for closes |
| [Event log](../reference/events.md#events) | What happened | `store.py` | On | No setting | each event |
| [Run folders](../reference/run-files.md#run-files) | Reports and notes | `store.py` | On | No setting | nothing |
| [Decision log](../../plugins/workshop/workshop/features/audit.md#the-decision-log) | Who approved what | `features/audit.py` | On | No setting | `audit.jsonl` |
| [Cost records](../reference/cost-and-trust.md#cost) | Spend by step | `cost.py` | On | No setting | `spent` |
| [Shared stats](../reference/cost-and-trust.md#cost) | What you share | `share.py` | A local file, only when you run it | `stats --share` | nothing |
| [Telemetry](../../plugins/workshop/workshop/features/otel.md#events-in-the-telemetry-store) | What leaves the machine | `features/otel.py` | Follows Claude Code telemetry | `env` in your Claude settings | nothing |

Paths in the third column start at `plugins/workshop/workshop/`. `profiles.toml` sits one folder up. A cell is the set of settings for one size and risk. The event log is `events.jsonl`, and `workshop events` lists what each event holds. Keys and tables with no file of their own go in `config.toml`. [`config.example.toml`](../../plugins/workshop/config.example.toml) shows them.

## Gates and approvals

Workshop waits for your sign-off on a design and your yes to a sweep proposal. A plan waits for you only at an approve gate. By default no agent can queue work or skip your review by itself. You answer a gate on the board, in your terminal or by a click in a Claude session. The Principal needs no click to settle [a gate after the merge](../../plugins/workshop/workshop/features/release_steps.md#the-principal-settles-a-gate). That is at low or medium risk, with proof of each step. A comment on a work item settles no gate.

With no go from you, an agent edits and commits in its worktree. It can push its own branch on a delivery. Workshop opens the PR. On a draft, it also pushes fixes for CI, conflicts and review comments. Some fixes [still wait for you](../how-to/review-a-pr.md#answering-comments-on-your-pr), such as one that changes check config.

Workshop files a work item for an old fault that a test proves. A builder can file one for work left out, with [`workshop follow-up`](../reference/commands.md#starting-work). It is told to do that only when you ask, but nothing checks. Neither goes in the queue. A [run on an old fault](../../plugins/workshop/workshop/features/pre_existing.md#a-run-on-an-old-fault-files-no-new-work-item) files no work item for another one. Workshop drafts that one after the merge, and you choose whether to file it.

## Merging

Workshop opens every PR as a draft. You merge, unless `without_me` and `[operator] act` both say otherwise. A merge without you waits for green checks.

A merge needs an approval where the base asks for one. It also needs one where workshop can't read that rule. Where the base asks for none, your own merge goes through unapproved. Two settings skip a missing approval:

- `without_me.admin`, on a merge without you.
- `merge = "admin"`, on your own merge. It skips requested changes too.

## Speaking for you

Workshop comments on your work items when a run starts, stops or has a draft. Replies on a PR wait for your go, and it posts no review without your key. Once on, Copilot replies need no go. Nor do comments and closes by the Principal with `work_items`. Workshop tags its own comments. Nothing checks the tag on those of the Principal.

## Agent isolation

Each run has its own worktree, and workshop checks each read-only step for edits. The deny list and the hooks stop mistakes and plain injected orders. An agent still runs as you, so a script can get past them. Only a separate user or a sandbox would stop that.

Agents use your `gh` login unless you name tokens. A token limits what `gh` does by default. They don't take your own login off the disk.

## Review

`qa`, `proof` and a fresh reviewer each check the build. Riskier work gets a security review. Some cells add hidden tests or a high-risk rubric. The shadow verdict records what auto-approve would say.

## Spend

A delivery takes its budget from `max_usd`, else from its cell. Where a repo sets `pipeline`, there is no budget until you set `max_usd`. Workshop checks the spend as each agent step ends, well or badly. It tells you at the budget. At twice the budget it stops the run, one time only. One long step can overshoot before workshop sees it.

A cap on rounds stops endless send-backs. A delivery with a plan also gets a [fresh read](../../plugins/workshop/workshop/features/fresh_read.md) at its third one. Reconcile looks check stacks and split designs, under their own daily cap.

The throttle holds new work and new steps near your Claude limits. It also holds them where you use up the week too fast. Running steps still finish.

## Failure handling

A run that can't go on stops and waits. Rules and the Operator retry some stops first. You can drop a stopped run. A label holds back a work item that keeps failing.

Each hour, workshop ends a stopped or waiting run whose work item is closed. It removes the worktree and keeps the branch. [Some things keep both](../../plugins/workshop/workshop/features/leftovers.md#what-keeps-a-worktree), such as an open PR. It also removes [a merged worktree that stayed](../../plugins/workshop/workshop/features/leftovers.md#merged-worktrees-that-stayed). That run does not end.

## Audit trail

Workshop writes events, reports and costs to your own machine. With [telemetry set up](../../plugins/workshop/workshop/features/otel.md#events-in-the-telemetry-store), each tick also sends new events to your telemetry store. They hold repo names and work item keys. [The only free text sent](../../plugins/workshop/workshop/features/otel.md#which-fields-leave-your-machine) is `why`, your reason for a trial.

`stats --share` writes a file with no names in it. The decision log chains its entries, and an edit breaks the chain. It [can't prove](../../plugins/workshop/workshop/features/audit.md#what-it-cant-prove) that no one rebuilt it.

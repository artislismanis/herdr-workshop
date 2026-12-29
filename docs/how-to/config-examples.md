---
type: How-to
title: "Copy a config for your setup"
description: "Find a setup like yours, copy its `config.toml` and change the names."
tags: ["config", "setup"]
status: draft
---
## Copy an example

Pick the setup closest to yours. Copy it to `~/.config/workshop/config.toml`, then change the names, paths and commands. Each repo needs a checkout at its `path`.

Check it with `workshop doctor --no-launch`. The doctor misses most misspelt keys. Compare yours with the full list in [`config.example.toml`](../../plugins/workshop/config.example.toml).

To join two examples, put the lines with no `[table]` above them first. Write each table once.

## A GitHub repo with labels and checks

Use it when your work items are GitHub issues.

An issue starts once it has the label `ai`, one size label and one risk label.

[`github.toml`](../../plugins/workshop/examples/github.toml)

```toml
[repos.my-app]
path = "~/src/my-app"
source = "github"
label = "ai"
needs_labels = true

[repos.my-app.commands]
preflight = "gh auth status"
qa = ["npm run lint", "npm test"]
test = "npm test -- \"$TEST\""
```

`qa` runs your checks on each change. [Write a qa command](write-a-qa-command.md) says what it must do.

## A Jira project with estimates and moves

Use it when your team plans in Jira and wants each status up to date.

Workshop picks up a work item assigned to you with two labels. One is `ai`, and the other is the name of the repo table, here `my-service`.

[`jira.toml`](../../plugins/workshop/examples/jira.toml)

```toml
[repos.my-service]
path = "~/src/my-service"
source = "jira"
label = "ai"
skip_statuses = ["Backlog"]

[repos.my-service.commands]
qa = "uv run pytest"

[jira]
base_url = "https://example.atlassian.net"
email = "you@example.com"
token = ""
project = "ABC"
route = ["Backlog", "Refined", "To Do", "In Progress", "Code Review", "Dev Done", "Ready for Release"]
estimate = "T-Shirt Size"

[jira.moves]
designed = "Refined"
queued = "To Do"
working = "In Progress"
blocked = "Pause/Blocked"
review = "Code Review"
approved = "Dev Done"
merged = "Ready for Release"
dropped = "Won't Do"
```

Put your API token in `token`. Then run `chmod 600 ~/.config/workshop/config.toml`, and never commit the file. Use the exact names of your own statuses. List your columns in `route`, in board order.

## Markdown work items with sweeps

Use it when you keep work as Markdown files in a folder, with no tracker.

Each `*.md` in `intents` is ready to build, and sweeps add ideas of their own.

[`markdown-sweeps.toml`](../../plugins/workshop/examples/markdown-sweeps.toml)

```toml
[repos.my-notes]
path = "~/src/my-notes"
source = "markdown"
intents = "~/intents/my-notes"
sweeps = { docs = "monthly", backlog = "weekly" }

[repos.my-notes.commands]
qa = "./lint.sh"
```

A sweep puts each proposal you approve in the `held/` folder inside `intents`. Move a file up into `intents` to have it built. Sweeps need the timer, so [run workshop on a schedule](run-on-a-schedule.md).

## A UI repo with the evidence step

Use it when a change shows on screen and you want captures of it.

After the `proof` step, an agent starts the app and saves captures of the change.

[`ui-evidence.toml`](../../plugins/workshop/examples/ui-evidence.toml)

```toml
[repos.my-site]
path = "~/src/my-site"
source = "github"
label = "ai"

[repos.my-site.commands]
qa = ["npm run lint", "npm test"]

# This table replaces the whole cell, so it repeats the settings of workshop's own.
[repos.my-site.profiles.M-low]
prepare = "medium"
insert = { evidence = "proof" }
max_usd = 10
ladder = ["medium", "high", "opus"]
second_ai_review = true
```

Here the step runs on work items of size M and low risk. For another size or risk, copy its cell from [`profiles.toml`](../../plugins/workshop/profiles.toml) and add `evidence` to `insert`. [Pipelines](../reference/pipelines.md#pipelines) says how workshop picks a cell.

## A repo with Azure CI

Use it when Azure Pipelines runs your checks and skips draft PRs.

`ci` starts the pipeline on each draft PR, so its checks have run before you read it.

[`azure-ci.toml`](../../plugins/workshop/examples/azure-ci.toml)

```toml
[repos.my-api]
path = "~/src/my-api"
source = "github"
label = "ai"

[repos.my-api.commands]
preflight = "az account show"
qa = "uv run pytest"
ci = "az pipelines run --id 12 --branch \"$BRANCH\""
ci_status = "az pipelines runs list --branch \"refs/heads/$BRANCH\" --top 3 -o table"
```

Change `12` to the id of your pipeline. To start it by hand with `workshop ci`, name the key `ci_by_hand` instead of `ci`. `ci_status` lists runs that GitHub doesn't show.

## One repo with several sources

Use it when work for one repo comes from more than one place.

For each Markdown file, workshop asks for your yes after planning. A GitHub issue follows the usual rules for its size and risk.

[`several-sources.toml`](../../plugins/workshop/examples/several-sources.toml)

```toml
[repos.my-tool]
path = "~/src/my-tool"
sweep_into = "md"
sweeps = { deps = "weekly" }

[[repos.my-tool.sources]]
provider = "github"

[[repos.my-tool.sources]]
provider = "markdown"
intents = "~/intents/my-tool"
prefix = "md"
pipeline = "gated"

[repos.my-tool.commands]
qa = "npm test"
```

The key of each work item starts with the prefix of its source, such as `gh:301` or `md:dark-mode`. Finish the live runs of a repo before you move it from `source` to `sources`. The sweep needs [the timer](run-on-a-schedule.md). [Several sources](../reference/work-items.md#several-sources) has the rest.

## Stacks in a repo you merge alone

Use it where no one else reviews your PRs.

With `merge = "admin"`, your merge needs no approval and requested changes don't stop it.

[`solo-stacks.toml`](../../plugins/workshop/examples/solo-stacks.toml)

```toml
[repos.my-project]
path = "~/src/my-project"
source = "github"
label = "ai"
stack = true
merge = "admin"

[repos.my-project.commands]
qa = "npm test"
```

`stack = true` starts a work item with one blocker on top of the open PR of that blocker. Where the repo has GitHub workflows, set a required check on `main`. The doctor fails without one, as a red PR would merge.

## A tight budget

Use it when workshop shares a small Claude plan with your own work.

It lowers the budget of one kind of run. In work hours it keeps more of your limit for you.

[`tight-budget.toml`](../../plugins/workshop/examples/tight-budget.toml)

```toml
max_active = 1

[repos.my-app]
path = "~/src/my-app"
source = "github"
label = "ai"

[repos.my-app.commands]
qa = "npm test"

# This table replaces the whole cell, so it repeats the settings of workshop's own.
[repos.my-app.profiles.M-medium]
prepare = "medium"
insert = { acceptance-tests = "tasks", security = "ai-review" }
rounds = 2
max_usd = 8
ladder = ["medium", "high", "opus"]
second_ai_review = true

[throttle]
work_hours = [8, 18]
work_days = ["mon", "tue", "wed", "thu", "fri"]
hold_new_at = 60
reserve = 20
```

The cap of `8` dollars holds for work items of size M and medium risk. Copy other cells from [`profiles.toml`](../../plugins/workshop/profiles.toml) to lower theirs. Leave out `max_usd` at the top and on the repo, as workshop reads those first. [Cost](../reference/cost-and-trust.md#cost) says what a run does at its cap.

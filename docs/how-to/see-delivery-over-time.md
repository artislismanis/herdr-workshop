---
type: How-to
title: "See delivery over time"
description: "Import the Delivery over time dashboard in Grafana, to see speed, waits, spend by step, review results and what changed."
tags: ["telemetry", "delivery", "cost"]
status: draft
---
Each part of the **Delivery over time** dashboard asks one question. All its figures come from the events of workshop.

![The page, with a week of real figures](see-delivery-over-time.png)

This picture has the marks for merges on. The page opens with them off. The picture leaves out **Late faults per merged item**. It also leaves out [How much can a machine take?](#how-much-can-a-machine-take).

## Import it

1. Set up the telemetry store, as in [Track Claude Code spend](track-claude-code-spend.md).
2. In Grafana, pick **Dashboards** → **New** → **Import**.
3. Upload `telemetry/delivery-dashboard.json`.

With [`[dashboards]`](../../plugins/workshop/workshop/features/dashboards.md) set up, the tick uploads each change to the file. Write no release step for it. Without the table, upload it again after each change. Grafana doesn't read the repo.

Pick machines with `host`, as on the **Claude Code usage** dashboard. Days are in UTC. The first day of the range is a part day.

## Are we faster this week?

Each figure is for the last 7 whole days. Beside it is the change from the 7 days before. Green is better and orange is worse. All but the late faults are on the [Six questions dashboard](see-what-to-fix-next.md) too. [Week figures](../../plugins/workshop/workshop/features/week_figures.md) has the rules.

- **Work items merged** counts each work item once.
- **Median hours from start to merge** counts from the first time a run took the work item.
- **Times sent back per merged item** takes every time a step sent work back in the week. It divides that by the work items merged. It leaves out your own rejections.
- **Late faults per merged item** takes faults found after the AI review passed. [What counts as a late fault](#what-counts-as-a-late-fault) lists them.
- **Spend per merged item** leaves out runs that you dropped or that are still going.

### What counts as a late fault

It adds up these, logged in the week, and divides by the work items merged:

- A send-back by [the second check](../../plugins/workshop/workshop/features/second_check.md).
- A revert of a merged PR.
- A follow-up fix of a merged PR.

The log traces a bug by a revert or a follow-up fix alone. Either one must come within 14 days of the merge. Other bugs are not counted. A reopened work item is left out too. The merge can be older than the week.

A second check can say not safe and send nothing back. That happens on a PR out of draft, or past the round limit. The figure misses that fault.

**Times sent back per merged item** counts the second check send-backs too. Read the two together. Both down means better code. Send-backs down with late faults up means the review got softer.

### When it says No figure

Workshop logs these figures once a day. A longer range, such as 30 days, doesn't change them. The change is blank where the week before has no figure.

You see `No figure` in these cases:

- No figures came in the last 2 days.
- You picked fixed dates that end before the oldest figures of the last 2 days.
- More than one machine sent figures. Medians don't add up, so pick one `host`.
- Nothing merged in the week. **Work items merged** is 0 then, and the other four have `No figure`.

## Where do the hours go?

**Hours of all runs by day** has four parts. An hour of one run counts once. An hour that fits two parts goes to the first of them in this list:

- `Waiting on you`: from a stop until the run goes on or ends.
- `Waiting on another run`: from the first `files_held` event until the run goes on.
- `Waiting to merge`: from the last pass of `ci` to the merge.
- `Agents at work`: the rounds of agent steps.

### How the chart counts a wait

A wait or a round that runs over midnight counts on the day it began. A wait with no end yet runs to the last event in the range.

- The chart leaves out a wait that began before the range.
- It leaves out time under a usage limit, and the time `qa`, `proof` and `ci` take.
- `Waiting to merge` leaves out a pass of `ci` that led to no merge. It also leaves out a run that skipped `ci`.
- The time of your review counts as a wait, never as `Agents at work`.

## Which step costs us most?

**Steps by spend** has a row for each step, dearest first. The `Spend` column adds up to all the spend in the range. The `Rounds` column adds up to all the agent rounds. `Change in spend` compares with the same length of time before the range. At 7 days, that is the week before. It is blank for a step with no spend then.

- `Total hours`, `Median minutes` and `Rounds` count agent rounds alone. Your review, the Principal and the Operator have spend and no hours.
- A second look at the findings of a review adds to the spend of its step. It is no round.
- `other` holds the spend of `chat-find`, `score`, `panel` and anything with no step name.
- A round with no price counts as $0, so the real spend is higher.
- [Claude Code usage](track-claude-code-spend.md) takes the spend of each past day from your transcripts, your own sessions included. Its totals differ from these.

## Do reviews find real faults?

**Share of reviews that sent work back** has one line, for all review steps together. Each round counts on the day it began. **Reviews by step and model** splits the same rounds. The review steps are `ai-review`, `security`, `second-check` and `second-ai-review`.

A review sent work back where it ended in `CHANGES_NEEDED`, `NOT_SAFE` or `NOT_SHOWN`. That is a sign of a fault and no proof of one. Your own rejections don't count. Read it with [the late faults](#what-counts-as-a-late-fault). Both down means better code. Send-backs down with late faults up means the review got softer.

## How much can a machine take?

**Runs and load on $host** has a chart for each machine you pick. It draws these figures of [the `machine` events](../reference/events.md#machine):

- The live runs, on the right axis.
- Processor use, on the left axis.
- The share of time some task waited, one line each for processor, memory and disk.

A gap means no figure came. The list of `host` comes from the telemetry of Claude Code. A machine with no `host` tag there isn't in the list. [Choose how many runs go at once](choose-run-limits.md) says how to read the chart.

## What changed?

Each chart over time has two sorts of mark. **The marks on the charts** is a short key to them. Each sort has a switch at the top. The marks for merges are off at first, so turn on `Merges to herdr-workshop` to see them.

- Pale blue is a merge to `herdr-workshop`, at the time workshop saw it. Your config must give the repo that name.
- Red is [a model new to a step](../../plugins/workshop/workshop/features/model_mark.md). Workshop marks a new model from its `new_model` event, so older rounds have no mark.

## Long ranges

**Hours of all runs by day** puts its events into one SQL query. By default, Grafana takes at most 100,000 cells for each query. A cell is one column of one row, and 7 busy days pass that.

`telemetry/compose.yaml` raises the limit with `GF_EXPRESSIONS_SQL_EXPRESSION_CELL_LIMIT`, set to 1,000,000. Where Grafana runs from another compose file, add the same line.

Over a long range, a query can also need more series than `max_query_series` allows. Loki then refuses it.

**Hours of all runs by day** hits that limit first. The `loki` config in `telemetry/compose.yaml` sets it to 20,000.

**Runs and load on $host** takes about 4,000 series for two weeks of one machine.

After you change a limit in `compose.yaml`, [replace it and recreate the containers](track-claude-code-spend.md#change-the-set-up).

---
type: How-to
title: "Run an experiment"
description: "Say what a change to workshop should improve, then test it."
tags: ["evals", "trial", "stats"]
status: draft
---
Treat a change to the prompts, models, steps or board of workshop as a guess. Keep it where a test shows it gains more than it costs. A bug fix needs no experiment where it restores documented behaviour and no more. Its test, which fails without the fix, is the proof.

## Write it down first

Copy this into the plan or the PR. Set the bar before the first run, so the result can't move it.

```markdown
## Experiment

- Story: as <who>, I <see or do what>, so <why>.
- Hypothesis: <the change> will <move what>, with no harm to <what>.
- Measure: <the number>, and what it reads today.
- Test: <offline or field>, and how many runs.
- Bar: keep it if <result>. Otherwise <reword or drop it>.
```

## Test agent output offline

Use the paid eval lane for anything an agent writes. It runs the cases of a step against a real model. Each case grades the output against its rubric, in `graders/`. It costs real usage. A command stops at $8 unless you pass `--max-cost-usd`. The votes of the judge cost extra. Some steps have no cases in `plugins/workshop/evals/`. Add a case for one first, or test it in the field.

```bash
plugins/workshop/evals/run.sh --step tasks --runs 3 --out ~/experiment-before   # on main
plugins/workshop/evals/run.sh --step tasks --runs 3 --out ~/experiment-after    # on your branch
```

Run both from the repo root. Use at least three runs, as one run of a case can flip on its own. To grade two sets of prompts blind, use the [promotion lane](../../plugins/workshop/evals/README.md#promotion-lane). It takes `tasks` and `ai-review`, and needs held-out cases first.

## Test in the field

| Test | Fits | Read it with |
| --- | --- | --- |
| Before and after | a prompt, model or step | [`workshop stats --by-version`](../../plugins/workshop/workshop/features/versions.md) |
| Two arms | a model, an effort or a prompt, on a step with `fresh = true` | [`workshop stats --by-arm`](../../plugins/workshop/workshop/features/trial.md) |

A trial sends some runs to each arm over the same weeks. Name your figures in the trial before the first run. `decides` names your measure, and `guards` lists what to check for harm. `--by-arm` then ends with [one verdict](../../plugins/workshop/workshop/features/trial.md#read-the-verdict).

`--by-version` has a group for each change to one part, such as a prompt. It sets the runs before the change beside those after it. It can't compare a change to the code of workshop.

### Compare a change to code by date

For figures on work items, make two exports. Each prints the path of its JSON file. [Field stats](../reference/field-stats.md) explains the fields.

1. Before your workshop takes the change, run `workshop stats --share --since <first day to count>`. Copy the file elsewhere, as another export that day replaces it.
2. Let all runs that began on the old code finish. A work item counts on the day it finishes, with all its spend.
3. Some weeks later, run `workshop stats --share --since <day after the last old run finished>`.
4. Compare the field that holds your measure.

Those files hold no figures for the board. Read its `board_ask` and `board_session` events instead. `workshop events` prints what each one holds. Here are the reports opened per answer, before and after a day in UTC:

```bash
jq -s --arg day '<first full day on the new code, as YYYY-MM-DD>' '
  map(select(.type == "board_ask" and .what == "answered"))
  | group_by(.at[:10] >= $day)[]
  | {from: .[0].at[:10], answers: length,
     reports_per_answer: (map(.reports) | add / length)}
' ~/.local/state/workshop/events.jsonl
```

### The lighter first-use hook

[This trial](../../plugins/workshop/workshop/features/first_use_trial.md) sets the first-use hook of today against a lighter one in the Principal chat. They take turns, one for each stretch between two summaries. To turn it on, put this in `config.toml`:

```toml
[principal]
first_use_trial = true
```

It starts at the next summary of the chat, or at the next new chat.

Read it with `workshop stats`, or `workshop stats --json`. Wait until each version has 20 stretches. `lighter` wins where it meets your bar with no rise in refused calls or commands taken back.

To end it, take the line out. The hook of today is back at the next call. Making `lighter` the only hook takes a code change.

### A shorter start of the Principal chat

[This trial](../../plugins/workshop/workshop/features/short_start.md) tests a shorter start of the Principal chat. Some rules of its brief move to files that the chat reads when a job needs them. It runs with or without the trial above. To turn it on, put this in `config.toml`:

```toml
[principal]
short_start_trial = true
```

Then close the Principal tab and open it again. Claude Code then sees the new skills. The two versions take turns, one for each stretch.

Read it with `workshop stats`, or `workshop stats --json`. After four stretches, check that both `today` and `shorter` have some. The stretch after a first summary [can go unlogged](../../plugins/workshop/workshop/features/short_start.md#the-stretch-after-a-first-summary-can-go-unlogged). Where one version has none, look for a `workshop label-check` line in the chat. It says why a stretch was not logged.

Wait for 20 stretches of each. `shorter` wins where `tokens at the start` falls by your bar. Refused calls must not rise.

To end it, take the line out. Your full brief and settings are back at the next summary or new chat. Making `shorter` the only start takes a code change.

## Stop when more stops helping

For anything with passes or rounds, test 0, 1 and 2 of them. Keep the lowest count that no higher one beats.

## Record the result

Put the figures and the call in the PR that keeps or drops the change. A lasting finding also gets a page in `docs/explanation/`, listed in its `index.md`.

- Kept: [Review on Sonnet outside the high-risk cells](https://github.com/artislismanis/herdr-workshop/pull/740). Its PR holds the offline figures and what to watch.
- Dropped: [a hook for big tool output](../explanation/tool-output.md). It saved about 5% of the cost of `build`. The bar was 10%, set before the runs.

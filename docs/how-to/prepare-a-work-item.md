---
type: How-to
title: "Prepare a work item"
description: "Agree what to build before a run starts."
tags: ["prepare", "backlog", "talks"]
status: draft
generated: { by: claude-code/sonnet-5.6, at: "2026-12-27T02:13:32Z" }
---
To prepare a work item is to agree what to build. You do it before a run starts, so the run has your answers.

## What it is for

- Set its size and risk. They pick its [cell](../reference/pipelines.md#pipelines), which sets the steps, models and budget.
- Agree what you need and how to build it.
- Agree whether the work is one PR or [more than one](split-and-stack.md).
- Put it in the queue.

## When to do it

Prepare a work item with an open choice in it. A big or risky one gains most. You can't prepare an item from a `command` source.

## How to do it

A talk is a chat with an agent about what to build. With two talks, the first covers what you need and the second the design.

1. Press `p` on the Backlog tab of the board, or run `workshop prepare <key>`.
2. Pick the size and the risk on the board, or give them as flags.
3. Answer the questions in the talk. `g` on the board takes you there.
4. Say yes to the summary. Your yes writes the agreed text into the work item.
5. For two talks, press `p` again to start the design talk.

```bash
workshop prepare 301 --medium --low-risk
workshop prepare "Add a dark mode" --small --low-risk
workshop queue my-app/301
```

Give plain words in place of a key, and workshop files a new work item. Where `needs_labels` is on, those words need both flags.

That setting is on for GitHub and off for the rest. Where it is off, the default is L at low risk.

Size and risk decide the talks:

| Size | Low risk | Medium risk | High risk |
| --- | --- | --- | --- |
| S | No talk | No talk | One talk |
| M | One talk | One talk | Two talks |
| L | Two talks | Two talks | Two talks |

A repo that sets `[repos.my-app] pipeline` goes by size alone. With no talk, the work item goes straight to the queue.

The last talk ends with a question about the queue. Your answer can queue a work item where `without_me.queue` has its size and risk, such as `M-low`.

That list starts empty, so press `Q` on the Backlog row. For a folder of Markdown files, run `workshop queue`.

```toml
[repos.my-app]
needs_labels = true
without_me = { queue = ["S-low", "M-low"] }
pipeline = "gated"
medium_pipeline = "prepare-draft"
prepare_pipeline = "prepare-staged"
```

Each line is optional. `medium_pipeline` here swaps the one talk for [a draft you mark up](../reference/work-items.md#a-draft-instead-of-the-talk). `prepare_pipeline` here works through [one sub-topic at a time](../reference/work-items.md#a-large-work-item-in-parts).

## What it costs

- S at low or medium risk runs no agent.
- One talk runs on Sonnet.
- Two talks run on Opus.
- At `p`, Haiku suggests a size or risk that has no label.
- Each talk waits for your answers.

A repo can set other models. Preparing takes no slot. To see what it costs you, run `workshop stats` and read `Prepare cost by size`.

## Where to go next

- [Work items](../reference/work-items.md#backlog): each rule of preparing.
- [Split and stack work](split-and-stack.md): when one PR is too small for the design.
- [Queueing without you](../../plugins/workshop/workshop/features/without_me.md): what a talk can queue.

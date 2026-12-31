---
type: Tutorial
title: "Getting started"
description: "Take one small GitHub issue to a draft PR you have read."
tags: ["first-run", "github"]
status: draft
generated: { by: claude-code/opus-5.6, at: "2026-12-27T15:22:11Z" }
---
You write one small issue, and workshop turns it into a draft PR. The agents use your Claude plan. A small issue uses less of it.

You need workshop and a repo on GitHub that is in its config. For the tools, see [Install](../reference/install.md). Steps 1 and 2 of [the README](../../README.md#get-your-first-pull-request) install workshop and add your repo.

Type each command in a herdr pane of your own. In a Claude session, workshop turns down `workshop start`.

## 1. Check your setup

```bash
workshop doctor
```

This starts a real agent, which costs a little.

You see a list of checks, and no line starts with `FAIL`. If one does, find its fix in [Troubleshooting](../how-to/troubleshooting.md).

## 2. Make the two labels

By default, a GitHub issue needs one size label and one risk label to start. They set how much care the work gets. Go to the folder of your repo, then make both:

```bash
gh label create size-s
gh label create risk-low
```

If a label is there already, `gh` says so and fails. That is fine, so go on.

You see `size-s` and `risk-low` on the Labels page of your repo on GitHub.

## 3. Write a small issue

Pick something you can check in a minute. Here is one to copy. If your README says this already, put in a small fix of your own:

```bash
gh issue create --title "Say how to run the tests in the README" \
  --body "Done when the README has the command that runs the tests." \
  --label size-s --label risk-low
```

Use an issue that no one else edits or comments on. Its text steers the agent. Workshop refuses it if someone else was the last to change it.

You see a link to the new issue. The number at its end is your issue number.

## 4. Start the work

Your repo has a table such as `[repos.my-app]` in `~/.config/workshop/config.toml`. The name here is `my-app`. Put in your own name and your issue number:

```bash
workshop start <repo> <issue number>
```

You see your issue number, the name of your repo and the step. Workshop also comments on the issue.

If you run this again for the same issue, workshop refuses. The issue has a run already, and that run goes on.

## 5. Watch it on the board

```bash
workshop open-board
```

You see the board, with your issue on a row under With agents. The [Principal chat](../reference/operator.md#talk-to-the-principal) and a shell open in the tabs beside it. Press `enter` on the row to see each step of the run.

An agent plans the change, and a fresh one builds it. Then your tests run, and another agent reviews the work. Workshop opens a draft PR and waits for CI.

The timer for workshop is off by default. With it off, nothing wakes a run that waits for CI. In another pane, run this every five minutes until the row says `check`:

```bash
workshop advance
```

If your repo has no CI, the run still waits 10 minutes for it. With [the timer](../how-to/run-on-a-schedule.md) on, you can skip this command.

If the row says `held`, the run has stopped and needs you. Open the row to read the reason, then look it up in [Troubleshooting](../how-to/troubleshooting.md#stops).

## 6. Review the draft

Pick the row on the board and press `g`.

You see your change in hunk, with the notes of the reviewer beside it. The agent that planned the work is in the next pane.

If you don't use hunk, press `o` to open the PR on GitHub.

Read the change against your issue. Stop there, and leave the PR as a draft.

## Where to go next

- [Review a PR](../how-to/review-a-pr.md): ask for changes, or mark the draft ready.
- [Workflow](../reference/workflow.md): what happens to a work item at each stage.
- [Prepare a work item](../how-to/prepare-a-work-item.md): agree what to build when the work is bigger.
- [Terms](../reference/terms.md): what each word on the board means.

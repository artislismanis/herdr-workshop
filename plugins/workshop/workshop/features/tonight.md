# The list for the night

`workshop needs-you --tonight` gives one list to clear before you stop for the day. It has three parts:

- `Waits on you now` holds each [open decision](asks.md) the Principal does not settle. Each has the number it has in `workshop needs-you`. Answer with `workshop decide <number> <choice>`. Where no answer clears one, `decide` names the key or command. Each merge has its full link.
- `With the Principal` holds each decision [the Principal settles](asks.md#who-settles-each-one). With no Principal chat, those are under `Waits on you now`.
- `Will wait on you` holds live runs and queued work items. Each has a step ahead that needs you, and the list names it. Under each are its title and full link, where workshop has saved them.

The list leaves out [settled runs](../../../../docs/reference/board.md#settled-and-snoozed-runs). The command starts nothing and answers nothing. `--json` gives the same list under `decisions` and `ahead`. The Principal brings you the list each evening.

## Steps that need you

| Name in the list | What waits for you |
|---|---|
| The name of a gate, such as `approve` | Your yes at that gate |
| The name of a talk, such as `interview-work-item` | Your answers in the talk |
| `merge` | Your go on the PR. The tick [merges some PRs](merge_by_tick.md) by the size and risk of their work item. The list leaves those out, unless the PR has an [order to merge in](../../../../docs/reference/commands.md#merging-and-prs) |
| `post-review` | Your go to post the review |
| `post-replies` | Your go to post the replies |
| `push` | Your go to push a CI or conflict fix. Always `(may)`, as a draft PR needs no go |

`(may)` marks a step that some runs skip. One is the yes on the rework in a reply run. In `--json`, `may` names those steps.

A run that waits at a step now has that step under `Waits on you now`. Its later steps are still listed as ahead.

Some steps go from the list once a PR has ended:

- `merge`, `post-review` and `post-replies` go once it has merged or closed. These come after the last step of a run. An ended PR needs none of them, with one exception below.
- A run whose PR closed keeps its `merge` where it opens a new PR later. The list gives no link until that PR is open.
- A review, reply or fix run has gates or a `push`. These go once the PR has merged. On a closed PR the run waits there for you. The list names that step.
- A live run that built the PR keeps its gates.

## Work items in the queue

Workshop finds the steps from the pipeline each work item would start with. It reads the size and risk you chose at prepare, or else the labels. Some work items can't start, as they lack a size or a risk. The list leaves those out.

## What it can't see

The list reads saved files alone and never calls GitHub or Jira. A quiet list is no promise of a quiet night:

- A step can fail or stop with a question. A budget can run out.
- A run can gain a gate, such as one for release steps.
- The tick can hand you its merge, such as on a conflict.
- [A floor](../../../../docs/reference/pipelines.md) in the text of a queued work item can add a gate.
- Labels are as old as the last look at the backlog. `workshop refresh` looks again.

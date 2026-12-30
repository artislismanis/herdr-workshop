# The question first

A row under `Needs you` opens on what it asks.

On a window of 130 columns or more, the detail is on the right. It follows the row you pick. `enter` opens it at full width.

It has these parts, in this order:

- [The short text](#the-short-text) of the decision.
- A line with the rows that only the card on `a` has, such as `Drop it`. Then the work item.
- Why workshop can't tell whose the row is, so it is yours.
- The keys.
- A line marked `Steps, log and cost`. The rest of the detail is folded under it.

`f` opens and folds that part, and so does a click on its line. It folds again when you pick another row. Where the short text is cut, the whole text comes first in there.

A stop can have more than one question. They come in order, each with its options. A red base or a draft has no options.

## The short text

`short.py` makes one short text for each question. The question box, the board and `workshop needs-you` all use it, so they say the same.

It comes in this order:

1. The question. A line by it has the `<repo>/<key>`, a reference in brackets, a place such as `2 of 3` and the title.
2. Why it matters, with what waits on it.
3. The background. At a gate the risk is next, where [workshop finds one](question_guard.md#the-risk-at-a-gate). The box can have another risk than the list. Then comes each release step.
4. The options. Each is one line that says what it does and what it costs.
5. The recommendation, where there is a reason for one.

All that comes from the question to the options has 60 words at most. The number from the list counts too, and so does the line with the reference. So do lines that a box alone has there, such as a recommendation that names no option. The release steps don't. Nor do the title and the `decision 42` in the first line of a box.

A gate box can add [two lines of its own](question_guard.md#the-pick-in-a-gate-box). Those two are free of the 60 words. The board and `workshop needs-you` have neither.

Where the text is too long, these give way in this order:

- The question, down to 20 words. Anyone can write the title in it, and a long one must hide no fact.
- The background, from its last line. A question on the queue keeps every fact. Workshop first cuts each one to 12 words.
- The reasons.

A cut ends at a whole word with `…`. No release step is ever cut, and neither is the risk.

A sweep can ask to add or remove a standing decision. You get the exact line that your yes adds or removes. It is in the question where it fits. A longer line is whole in the option `Write it` or `Remove it`. The question has the name of that option. On the card from `a`, move to that option to read it all. `workshop page` has no options, so it gives the whole question.

Workshop alone writes the question of a proposal. A line that starts `Ask:` in the reasons of the agent never takes its place. Workshop never writes a standing decision with a character that no screen draws. A sweep stops where the line it proposes has such a character.

The `Into:` line gives the path of the file that your yes changes. It says if every repo reads that file, or if there is no file to change. Workshop leaves out other facts before the question or this line.

The labels `Why it matters:` and `Background:` are left off where they would take the text past 60 words.

Workshop hides each token before it cuts a line. It leaves out a fact it can't read, unless you need to know that.

An option has the `(recommended)` mark only with a reason. A sweep proposal gets one where its `Bottom line` starts with the name of an option. A reason must follow, after punctuation or `as`, `because` or `since`. Take the option `Close it`. `Close it, as nobody uses it` gives it the mark. Workshop leaves out a bare `Close it`. It gives `Close it only if Ana agrees` in full, with no mark. With no mark, `yes` still takes the first option of a stop, except on [a stop a guard made](#a-stop-a-guard-made).

A card says why its run stopped, where workshop saved that:

- A reason can name a report of the run. You then get the first two lines of its `## Needs you` part. With no such part, the card says so. A decision card that parses gives its own `Why now` lines and no report lines.
- The second and third lines of the reason follow. With no report and a reason of one line, the card adds nothing.
- Advice from the Operator starts `The Operator:`. It shows on a stop and on a question from an agent. You never get advice saved for an earlier one.

Where words run short, the advice and the first reason share the room. Each can be cut. The second line of a report gives way first. Lines cut for room are in the whole text.

What a pick sends comes from the full card. So does the check that [holds a merge](question_guard.md#the-background-of-a-gate).

A row under `On hold` or `Merging by itself` asks nothing. Its detail has no question.

## Two runs on one PR

The keys on a PR act on one run. A fix, reply or review comes before the work item. You see the question of that run and never of another. The row has the number of that same question.

That run can have no question. You then see its state without options. The row still has the number of the decision that waits on that PR. This happens in two cases:

- The run is at work. No keys show.
- The run is a fix, and you gave your go on the PRs it lists. `a` still opens its card. The keys show at the top.

In both cases one other run can still wait for you. `workshop needs-you` lists its question. Where two or more runs wait, [each has its own row](../../../../docs/reference/board.md#a-row-for-each-decision).

A drafted reply has a question and no keys. A red base is the one exception. Its row has the question on the base. A run that waits on the PR doesn't change that.

## Its keys

Each key works by a click too. `v` shows where there is a report. `ctrl+d` shows where the run has a workspace.

| Key | What it does |
| --- | --- |
| `a` | Opens the card |
| `t` | Opens the card with the talk picked. `enter` starts it |
| `v` | Opens the report of the stopped step. `esc` goes back |
| `ctrl+d` | Opens the diff in hunk, as from the card |
| `f` | Opens or folds the steps, the log and the cost |

`d` drops the run.

The board asks git for a diff when you press `ctrl+d`. Where there is none, it says so. The keys go away while you type in a card or a filter.

## A stop a guard made

A guard stops a run for one of three things. They are changed hooks, a committed secret and a push by someone else.

To go on is to accept what the guard found. That has to be your own call.

- No row has the `(recommended)` mark. The option to go on says what you accept.
- The question is the reason of the stop. The card leaves out what any agent wrote. It has no advice and no report text. It can still say the Operator retried the step.
- `workshop needs-you` gives no recommended option. `workshop decide <number> yes` is refused.
- One stop accepts nothing: `Someone else pushed to` the branch. A retry there stops the run again until the worktree has their work. Merge their commits into it. Where the stop gives a command, run that instead.

## A card the board can't read

You get the reason of the stop and a line that says the card can't be read. The board still draws. `a` says what went wrong.

## Clicks that count

On a wide window, a click can pick another row. Where its run has a question, the board logs a `board_ask` event with `peeked`.

A click on the row shown on the right logs nothing. As the board opens, that is the top row. A move by key logs nothing either.

`workshop events` lists the fields.
